"""NAMAK voice backend. One 128 by 270 FP32 projection for each acoustic pair."""
def emit():
    lines=['''
// Specialize the two filter rows. Five panels of 48 lanes, followed by 30.
// FMA order matches the original. Zero padding is confined to the packed row.
static const float *filters6(const float*src){
    static const float*key;
    static _Alignas(64) float table[128*272];
    if(key==src)return table;
    for(int j=0;j<240;j+=48)for(int r=0;r<128;r++)
        memcpy(table+128*j+r*48,src+270*r+j,48*sizeof(float));
    for(int r=0;r<128;r++)memcpy(table+128*240+r*32,src+270*r+240,30*sizeof(float));
    key=src;return table;
}
__attribute__((target("avx512f,fma"),noinline))
static void project6(int m,const float *restrict a,const float*w,const float*b,float*restrict y){
    const float*ws=filters6(w);
    for(int j=0;j<240;j+=48){
        const float*p=ws+128*j;
        for(int r=0;r<m;r+=8){
            const float*x=a+r*128;
            int left=m-r;
            __m512 c[8][3]={0};
            #pragma clang loop unroll(disable)
            for(int i=0;i<128;i++){
                __m512 t0=_mm512_load_ps(p+i*48),t1=_mm512_load_ps(p+i*48+16),t2=_mm512_load_ps(p+i*48+32);
''']
    for r in range(8):
        lines.append(f'                __m512 u{r}=_mm512_set1_ps(x[i+({r}<left?{r}*128:0)]);')
        for h in range(3):
            lines.append(f'                c[{r}][{h}]=_mm512_fmadd_ps(t{h},u{r},c[{r}][{h}]);')
    lines.append('''            }
            for(int t=0;t<3;t++){
                __m512 bias=_mm512_loadu_ps(b+j+t*16);
                for(int q=0;q<8 && q<left;q++)
                    _mm512_storeu_ps(y+(r+q)*270+j+t*16,c[q][t]+bias);
            }
        }
    }
    namak_rows3(m,30,128,a,128,ws+128*240,32,b+240,y+240,270,0,0);
}
''')
    return '\n'.join(lines)
