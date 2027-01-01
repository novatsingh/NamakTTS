#include <stdio.h>
#include <assert.h>
#include "namak_tensor.h"
int main(void){
 enum {M=12,N=48,K=68};
 float x[M*K],w[K*N],bias[N],y[M*N],r[K*N];
 uint16_t h[K*N];int8_t a[M*K],b[K*N],packed[K*N];int32_t z[M*N];
 for(int i=0;i<M*K;i++){x[i]=(i%47-22)/32.f;a[i]=(int8_t)((i*73)%256-128);}
 for(int i=0;i<N*K;i++){w[i]=(i%39-16)/16.f;b[i]=(int8_t)((i*129)%256-128);}
 for(int j=0;j<N;j++)bias[j]=j/64.f;
 namak_pack_f16(h,w,K*N-1);namak_unpack_f16(r,h,K*N-1);
 assert(!memcmp(w,r,(K*N-1)*sizeof(float)));
 namak_pack_f16(h,w,K*N);
 for(int half=0;half<2;half++)for(int add=0;add<2;add++){
  for(int i=0;i<M*N;i++)y[i]=1;
  namak_gemm_f32(M,29,K,x,half?(void*)h:(void*)w,bias,y,half,add);
  for(int i=0;i<M;i++)for(int j=0;j<29;j++){
   float s=bias[j]+add;for(int p=0;p<K;p++)s+=x[i*K+p]*w[p*29+j];
   assert(s==y[i*29+j]);
  }
 }
 assert(namak_i8_nt(M,N,131072,a,b,z)<0);
 assert(!namak_i8_nt(M,N,K,a,b,z));
 for(int i=0;i<M;i++)for(int j=0;j<N;j++){
  int s=0;for(int u=0;u<K;u++)s+=a[i*K+u]*b[j*K+u];
  assert(s==z[i*N+j]);
 }
#ifndef _WIN32
 if(__builtin_cpu_supports("avx512vnni")&&__builtin_cpu_supports("avx512bw")){
  unsigned char q[M*K];int sums[N]={0};float sc[N],row[M];
  for(int i=0;i<M*K;i++)q[i]=i%255;
  for(int i=0;i<M;i++)row[i]=(i+1)/16.f;
  for(int j=0;j<N;j++){
   sc[j]=(j+1)/32.f;
   for(int k=0;k<K;k++){
    sums[j]+=b[j*K+k];
    packed[(j/16)*16*K+(k/4)*64+(j%16)*4+k%4]=b[j*K+k];
   }
  }
  for(int m=8;m<=12;m+=4)for(int n=16;n<=(m==12?32:48);n+=16)for(int add=0;add<2;add++){
   for(int i=0;i<M*N;i++)y[i]=1;
   if(m==12&&n==32)namak_q12x32(q,packed,K,N,sums,sc,bias,row,y,add);
   else if(m==12)namak_q12x16(q,packed,K,N,sums,sc,bias,row,y,add);
   else if(n==48)namak_q8x48(q,packed,K,N,sums,sc,bias,row,y,add);
   else if(n==32)namak_q8x32(q,packed,K,N,sums,sc,bias,row,y,add);
   else namak_q8x16(q,packed,K,N,sums,sc,bias,row,y,add);
   for(int i=0;i<m;i++)for(int j=0;j<n;j++){
    int s=0;for(int k=0;k<K;k++)s+=((int)q[i*K+k]-127)*b[j*K+k];
    assert(fmaf(s,row[i]*sc[j],bias[j])+add==y[i*N+j]);
   }
  }
  puts("VNNI 8x16, 8x32, 8x48, 12x16 and 12x32 projection checks passed");
 }
#endif
 puts("FP16, FP32, signed INT8, tails and residual checks passed");
}
