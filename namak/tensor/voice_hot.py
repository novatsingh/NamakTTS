"""NAMAK voice target for NamakTTS 0.2 specialization for aligned 32-column panels and 8-row tiles."""
def hot():
    s=['''
// Single-model worker. Only static, immutable model matrices can use this table.
// No text or output buffer is retained.
static const float *namak_panel(const float *src,size_t floats,int transpose32){
    static struct {const float *src;float *dst;size_t n;int k;} map[96];
    static int count;
    if(!transpose32 && !((uintptr_t)src&63))return src;
    for(int i=0;i<count;i++)if(src==map[i].src && floats==map[i].n && transpose32==map[i].k)return map[i].dst;
    if(count==96)abort();
    float *dst=NULL;
    if(posix_memalign((void**)&dst,64,floats*sizeof(float)))abort();
    if(!transpose32)memcpy(dst,src,floats*4);
    else{
        int n=transpose32,k=floats/n;
        for(int j=0;j<n;j+=32)for(int i=0;i<k;i++)memcpy(dst+j*k+i*32,src+i*n+j,128);
    }
    map[count].src=src;map[count].dst=dst;map[count].n=floats;map[count].k=transpose32;count++;
    return dst;
}
__attribute__((target("avx512f,fma"),noinline))
static void namak_hot(int m,int n,int k,const float *restrict a,int lda,const float *restrict packed,const float *bias,float *restrict out,int ldc,int relu){
    for(int j=0;j<n;j+=32){
        const float *panel=packed+j*k;
        for(int r=0;r<m;r+=8){
            const float *base=a+r*lda;
            float *dst=out+r*ldc+j;
            __m512 acc[8][2]={0};
            #pragma clang loop unroll(disable)
            for(int t=0;t<k;t++){
                __m512 x=_mm512_load_ps(panel+32*t),y=_mm512_load_ps(panel+32*t+16);
''']
    for i in range(8):
        s.append(f'''                __m512 a{i}=_mm512_set1_ps(base[t+{i}*lda]);
                acc[{i}][0]=_mm512_fmadd_ps(a{i},x,acc[{i}][0]);
                acc[{i}][1]=_mm512_fmadd_ps(a{i},y,acc[{i}][1]);''')
    s.append('''            }
            for(int h=0;h<2;h++){
                __m512 b=bias?_mm512_loadu_ps(bias+j+h*16):_mm512_setzero_ps();
                for(int i=0;i<8;i++){
                    float *d=dst+i*ldc+h*16;
                    __m512 y=_mm512_add_ps(acc[i][h],bias?b:_mm512_loadu_ps(d));
                    if(relu)y=_mm512_max_ps(y,_mm512_setzero_ps());
                    _mm512_storeu_ps(d,y);
                }
            }
        }
    }
}
static int namak_conv(int m,int n,int k,const float*a,int lda,const float*w,float*out,int ldc){
    if(!namak_width() || m<8 || n!=96 || (k!=96 && k!=128) || (m&7))return 0;
    namak_hot(m,n,k,a,lda,namak_panel(w,(size_t)n*k,n),NULL,out,ldc,0);
    return 1;
}
''')
    return '\n'.join(s)
