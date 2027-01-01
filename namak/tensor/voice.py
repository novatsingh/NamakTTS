"""Namak 0.19.0 extension. Static FP32 row/column tiles with post-sum bias,
optionally fused ReLU, exact reduction order and padded column tails.
The shared pack groups 32 columns of weights. Output is never padded.
"""
def tile(bits,rows):
    lane=bits//32
    v=f'__m{bits}'
    I=f'_mm{bits}_'
    width=2*lane
    target='avx2,fma' if bits==256 else 'avx512f,avx2,fma'
    lines=[f'''__attribute__((target("{target}"),noinline))
static void namak_voice_{bits}_{rows}(int m,int n,int k,const float*restrict a,int lda,
 const float*restrict pack,const float*restrict bias,float*restrict dst,int ldc,int relu){{
 for(int j=0;j<n;j+={width}){{
  const float*panel=pack+(size_t)(j&~31)*k+(j&31);
  for(int r=0;r<m;r+={rows}){{
   const int valid=m-r<{rows}?m-r:{rows};''']
    for i in range(rows):
        lines.append(f'   const float*x{i}=a+(size_t)(r+({i}<valid?{i}:0))*lda;')
        for h in range(2):lines.append(f'   {v} acc{i}_{h}={I}setzero_ps();')
    lines+=['   const float*w=panel;','#ifdef __clang__','#pragma clang loop unroll(disable)','#endif','   for(int t=0;t<k;t++,w+=32){']
    for h in range(2):lines.append(f'    {v} w{h}={I}loadu_ps(w+{h*lane});')
    for i in range(rows):
        lines.append(f'    {v} b{i}={I}set1_ps(x{i}[t]);')
        for h in range(2):lines.append(f'    acc{i}_{h}={I}fmadd_ps(b{i},w{h},acc{i}_{h});')
    lines.append('   }')
    for h in range(2):
        lines.append(f'''   if(j+{h*lane}<n){{
    int offset=j+{h*lane}, left=n-offset;
    float padding[{lane}]={{0}};
    const float*bb=bias+offset;
    if(left<{lane}){{memcpy(padding,bb,4*left);bb=padding;}}
    {v} bias{h}={I}loadu_ps(bb);''')
        for i in range(rows):
            lines.append(f'''    if({i}<valid){{
     {v} result={I}add_ps(acc{i}_{h},bias{h});
     if(relu)result={I}max_ps(result,{I}setzero_ps());
     float*where=dst+(size_t)(r+{i})*ldc+offset;
     if(left>={lane}){I}storeu_ps(where,result);
     else{{{I}storeu_ps(padding,result);memcpy(where,padding,left*4);}}
    }}''')
        lines.append('   }')
    return '\n'.join(lines+['  }',' }','}'])

from .voice_hot import hot
from .dense3 import kernel
from .filter6 import emit as filter6
from .pairs5 import emit as paired5
from .block3 import emit as block3

from pathlib import Path
def emit():
    return '\n'.join([Path(__file__).with_name("envelopes.h").read_text(),Path(__file__).with_name("natural.h").read_text(),tile(256,4),tile(512,8),r"""
// CPU features are tested once per long-lived single-threaded worker.
static int namak_caps=-1;
static int namak_width(void){
 if(namak_caps<0){
  __builtin_cpu_init();
  namak_caps=__builtin_cpu_supports("avx512f") && !getenv("NAMAKTTS_AVX2");
 }
 return namak_caps;
}
__attribute__((target("avx512f,fma,avx2"),noinline))
static void namak_down(int m,const float*a,int lda,const float*w,const float*b,float*out,int ldc){
 // Fixed ReLU input, 384 features to 128. Preserve input order and exact FP32 reduction.
 for(int r=0;r<m;r++){
  __m512 z[8]={0};
  const float*x=a+r*lda;
  for(int i=0;i<384;i+=64){
   uint64_t mask=0;
   for(int off=0;off<64;off+=16){
   __m512 xx=_mm512_loadu_ps(x+i+off);
   mask|=(uint64_t)_mm512_cmp_ps_mask(xx,_mm512_setzero_ps(),_CMP_NEQ_UQ)<<off;
   }
   while(mask){
    int q=i+__builtin_ctzll(mask);mask&=mask-1;
    __m512 v=_mm512_set1_ps(x[q]);
    for(int j=0;j<8;j++)z[j]=_mm512_fmadd_ps(v,_mm512_loadu_ps(w+q*128+j*16),z[j]);
   }
  }
  for(int j=0;j<8;j++)_mm512_storeu_ps(out+r*ldc+j*16,_mm512_add_ps(z[j],_mm512_loadu_ps(b+j*16)));
 }
}

""",hot(),block3(),kernel(),paired5(),filter6(),r"""
AVX2 void voca_mul32(uint64_t m,uint64_t n,uint64_t k,const float*a,uint64_t lda,const float*w,
                     const float*pack,const float*bias,float*out,uint64_t ldc,uint64_t relu){
 if(!m||!n)return;
 if(namak_width() && !relu && n==128 && k==384){namak_down(m,a,lda,namak_panel(w,n*k,0),bias,out,ldc);return;}
 if(!relu && n==128 && k==384 && mostly_zero(a,lda,m,k)){
  for(int r=0;r<m;r++)memcpy(out+r*ldc,bias,n*4);
  sparse(m,n,k,a,lda,w,n,out,ldc);
  return;
 }
 if(namak_width()){
    if(n==270 && k==128 && lda==128 && ldc==270 && !relu){project6(m,a,w,bias,out);return;}
    if(n==384 && k==128 && lda==128 && ldc==384 && relu && namak_has_bf16()){expansion5(m,a,w,bias,out);return;}
    int full=m&~7ULL,cols=n&~31ULL;
    const float*p=namak_panel(pack,((n+31)&~31ULL)*k,0);
    if(full && n==384 && k==128 && lda==128 && ldc==384)
        namak48(full,a,pack48(w),bias,out,relu);
    else if(full && cols)namak_hot(full,cols,k,a,lda,p,bias,out,ldc,relu);
    if(n>cols)namak_rows3(m,n-cols,k,a,lda,p+cols*k,32,bias+cols,out+cols,ldc,0,relu);
    if(m>full)for(int j=0;j<cols;j+=32)
        namak_rows3(m-full,32,k,a+full*lda,lda,p+j*k,32,bias+j,out+full*ldc+j,ldc,0,relu);
    return;
 }
 else namak_voice_256_4(m,n,k,a,lda,pack,bias,out,ldc,relu);
}
"""])
