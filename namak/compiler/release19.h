
/* One index writes only its own location. Sources can alias the destination. */
typedef struct {double *dst,*a,*b; int op,checked;} NamakMap19;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
#include <immintrin.h>
__attribute__((target("avx2")))
static U namak19_vec(NamakMap19 *m,U i,U end){
    for(;end-i>=4;i+=4){
        __m256d x=_mm256_loadu_pd(m->a+i),y=_mm256_loadu_pd(m->b+i);
        __m256d z=m->op==0?_mm256_add_pd(x,y):m->op==1?_mm256_sub_pd(x,y):_mm256_mul_pd(x,y);
        if(m->checked){
            __m256d a=_mm256_andnot_pd(_mm256_set1_pd(-0.0),z);
            if(_mm256_movemask_pd(_mm256_cmp_pd(a,_mm256_set1_pd(INFINITY),_CMP_LT_OQ))!=15) fail("nonfinite result");
        }
        _mm256_storeu_pd(m->dst+i,z);
    }
    return i;
}
#endif
static void namak19_part(void *ctx,U i,U end,int worker){
    NamakMap19 *m=ctx;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
#if defined(__AVX2__)
    i=namak19_vec(m,i,end);
#elif defined(__linux__) && !defined(NAMAK_ZIG)
    if(__builtin_cpu_supports("avx2"))i=namak19_vec(m,i,end);
#endif
#endif
    for(;i<end;i++){
        double x=m->a[i],y=m->b[i];
        double z=m->op==0?x+y:m->op==1?x-y:x*y;
        m->dst[i]=m->checked?finite_result(z):z;
    }
}
static void namak19_map(FArray dst,FArray a,FArray b,int op,int checked){
    if(a.n<dst.n || b.n<dst.n)fail("index out of range");
    NamakMap19 m={dst.p,a.p,b.p,op,checked};
#ifndef NAMAK_SERVICE
    int count=workers(dst.n,131072);
    if(count>1){schedule(namak19_part,&m,dst.n,count);return;}
#endif
    namak19_part(&m,0,dst.n,0);
}
