"""8 rows by 48 columns for the 128-to-384 projection."""
def kernel():
    s=['''
static const float* pack48(const float* src){
    static const float *key[32];
    static float *weights[32];
    static int count;
    for(int i=0;i<count;i++)if(src==key[i])return weights[i];
    float *dst;
    if(count==32 || posix_memalign((void**)&dst,64,128*384*sizeof(float)))abort();
    for(int j=0;j<384;j+=48)for(int i=0;i<128;i++)
        memcpy(dst+j*128+i*48,src+i*384+j,48*sizeof(float));
    key[count]=src;weights[count++]=dst;
    return dst;
}
__attribute__((target("avx512f,fma"),noinline))
static void namak48(int m,const float *restrict a,const float *restrict w,const float*b,float *restrict c,int relu){
 for(int j=0;j<384;j+=48){
    const float *p=w+j*128;
    for(int r=0;r<m;r+=8){
        const float *x=a+r*128;
        float *y=c+r*384+j;
        __m512 z[8][3]={0};
        #pragma clang loop unroll(disable)
        for(int t=0;t<128;t++){
            __m512 w0=_mm512_load_ps(p+48*t);
            __m512 w1=_mm512_load_ps(p+48*t+16);
            __m512 w2=_mm512_load_ps(p+48*t+32);
''']
    for i in range(8):
        s.append(f'            __m512 a{i}=_mm512_set1_ps(x[t+128*{i}]);')
        for h in range(3):s.append(f'            z[{i}][{h}]=_mm512_fmadd_ps(a{i},w{h},z[{i}][{h}]);')
    s.append('''        }
        for(int k=0;k<3;k++){
            __m512 bias=_mm512_loadu_ps(b+j+k*16);
            for(int i=0;i<8;i++){
                __m512 v=_mm512_add_ps(z[i][k],bias);
                if(relu)v=_mm512_max_ps(v,_mm512_setzero_ps());
                _mm512_storeu_ps(y+i*384+k*16,v);
            }
        }
    }
 }
}
''')
    return '\n'.join(s)
