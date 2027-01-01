// SM 8.9. The build concatenates ops.h first. Each row has its own INT8 scale.
// No cuda runtime, cuDNN, framework or device-side allocator is required.
extern "C" __global__ void maps(Job a){
 int idx=blockIdx.x*blockDim.x+threadIdx.x;
 if(idx<a.rows*a.n)element(&a,idx);
}
extern "C" __global__ void reduce_rows(Job a){
 __shared__ float buf[128];
 int row=blockIdx.x,l=threadIdx.x,n=a.n;
 float *v=(a.op==QUANT?a.x:a.y)+row*n;
 float f=a.op==SOFT?-1.e30f:(a.op==QUANT?1.e-7f:0.f);
 for(int j=l;j<n;j+=128){
  if(a.op==NORM){float x=v[j]-a.z[j];f+=x*x;}
  else f=fmaxf(f,a.op==QUANT?fabsf(v[j]):v[j]);
 }
 buf[l]=f;__syncthreads();
 for(int d=64;d;d>>=1){
  if(l<d)buf[l]=a.op==NORM?buf[l]+buf[l+d]:fmaxf(buf[l],buf[l+d]);
  __syncthreads();
 }
 f=buf[0];
 if(a.op==QUANT){
  if(l==0)a.scale[row]=f/127;
  float g=127.f/f;
  for(int j=l;j<n;j+=128)((signed char *)a.qx)[row*n+j]=(signed char)__float2int_rn(v[j]*g);
  return;
 }
 if(a.op==NORM){
  float s=expf(*a.r)*rsqrtf(fmaxf(f/n,1e-20f));
  for(int j=l;j<n;j+=128)v[j]*=s;
  return;
 }
 float w=0;__syncthreads();
 for(int j=l;j<n;j+=128){float u=expf(v[j]-f);v[j]=u;w+=u;}
 buf[l]=w;__syncthreads();
 for(int d=64;d;d>>=1){if(l<d)buf[l]+=buf[l+d];__syncthreads();}
 float s=1.f/buf[0];for(int j=l;j<n;j+=128)v[j]*=s;
}
// Two adjacent m16n8k32 MMA fragments share an activation panel.
// Weights: [output / 16, input / 4, 16, 4]. One warp covers 16 x 16.
__device__ __forceinline__ void mma4(int *d,unsigned a,unsigned b,unsigned c,unsigned e,unsigned x,unsigned y){
 asm volatile("mma.sync.aligned.m16n8k32.row.col.s32.s8.s8.s32 "
 "{%0,%1,%2,%3},{%4,%5,%6,%7},{%8,%9},{%0,%1,%2,%3};"
 : "+r"(d[0]),"+r"(d[1]),"+r"(d[2]),"+r"(d[3])
 : "r"(a),"r"(b),"r"(c),"r"(e),"r"(x),"r"(y));
}
extern "C" __global__ void project(Job a){
 int lane=threadIdx.x&31,g=lane>>2,c=lane&3;
 int r0=(int)blockIdx.y*32+((threadIdx.x>>5)&1)*16;
 int m0=(int)blockIdx.x*32+(threadIdx.x>>6)*16;
 if(m0>=a.m.n||r0>=a.rows)return;
 int k4=a.m.k/4;
 const unsigned *w=(const unsigned*)(a.model+a.m.w+m0*a.m.k);
 const unsigned *q=(const unsigned*)a.qx;
 int lo[4]={0},hi[4]={0};
 for(int p=0;p<k4;p+=8){
  int j=p+c,row=r0+g;
  unsigned x0=(j<k4&&row<a.rows)?q[row*k4+j]:0;
  unsigned x1=(j<k4&&row+8<a.rows)?q[(row+8)*k4+j]:0;
  unsigned x2=(j+4<k4&&row<a.rows)?q[row*k4+j+4]:0;
  unsigned x3=(j+4<k4&&row+8<a.rows)?q[(row+8)*k4+j+4]:0;
  mma4(lo,x0,x1,x2,x3,j<k4?w[16*j+g]:0,j+4<k4?w[16*(j+4)+g]:0);
  mma4(hi,x0,x1,x2,x3,j<k4?w[16*j+8+g]:0,j+4<k4?w[16*(j+4)+8+g]:0);
 }
 #pragma unroll
 for(int i=0;i<8;i++){
  int row=r0+g+((i&2)?8:0),col=m0+c*2+(i&1)+(i>=4?8:0);
  if(row<a.rows){
   int at=row*a.m.n+col;
   float value=(i>=4?hi[i-4]:lo[i])*a.scale[row]*wt(&a,a.m.s)[col]+wt(&a,a.m.bias)[col];
   // v=1 fuses the left-shifted activation into the projection.
   a.y[at]=a.v?sw(value,1):value+(a.u?a.y[at]:0);
  }
 }
}
// A warp shares a vector of attention weights across an output tile.
extern "C" __global__ void attention_value(Job a){
 int row=blockIdx.x,head=blockIdx.y,dim=a.n/a.h,part=blockIdx.z;
 int t=a.t,b=row/t;
 const float *p=a.z+((b*a.c+head)*t+row%t)*t;
 int d=threadIdx.x+part*128;
 if(d>=dim)return;
 float u=0;
 for(int j=0;j<t;j++)u+=p[j]*a.x[(b*t+j)*a.n+head*dim+d];
 a.y[row*a.n+head*dim+d]=u;
}
