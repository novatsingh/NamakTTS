"""NAMAK voice target for NamakTTS 0.3 column tiles. Specialize projection tails, predictors and attention."""
def emit():
    s=['''
__attribute__((target("avx512f,fma"),noinline))
static void namak_rows3(int m,int n,int k,const float *restrict a,int lda,const float *restrict w,int ldw,const float *bias,float *restrict out,int ldc,int add,int relu){
    // Short tiles. The last row alias is read-only. Store only live lanes.
    for(int r=0;r<m;r+=8){
        const int left=m-r;
        __m512 v[8][2]={0};
        const float* src=a+r*lda;
        for(int t=0;t<k;t++){
            __m512 x=_mm512_loadu_ps(w+t*ldw);
            __m512 y=_mm512_loadu_ps(w+t*ldw+16);
''']
    for i in range(8):
        s.append(f'''            __m512 p{i}=_mm512_set1_ps(src[t+({i}<left?{i}:0)*lda]);
            v[{i}][0]=_mm512_fmadd_ps(x,p{i},v[{i}][0]);
            v[{i}][1]=_mm512_fmadd_ps(y,p{i},v[{i}][1]);''')
    s.append('''
        }
        for(int h=0;h<2 && h*16<n;h++){
            int l=n-16*h;
            __mmask16 mask=l>=16?65535:((1u<<l)-1);
            __m512 b=bias?_mm512_maskz_loadu_ps(mask,bias+16*h):_mm512_setzero_ps();
            for(int i=0;i<8 && i<left;i++){
                float *p=out+(r+i)*ldc+16*h;
                __m512 z=_mm512_add_ps(v[i][h],add?_mm512_maskz_loadu_ps(mask,p):b);
                if(relu)z=_mm512_max_ps(z,_mm512_setzero_ps());
                _mm512_mask_storeu_ps(p,mask,z);
            }
        }
    }
}
static int namak_blas3(int trans,int m,int n,int k,const float *a,int lda,const float *w,int ldw,float *out,int ldc,int add){
    if(!namak_width() || !m || !k || !n)return 0;
    if(trans==111 && n==96 && ldw==96 && (k==96 || k==128) && add){
        const float *packed=namak_panel(w,n*k,n);
        int top=m&~7;
        if(top)namak_hot(top,n,k,a,lda,packed,NULL,out,ldc,0);
        if(m>top)for(int j=0;j<n;j+=32)namak_rows3(m-top,32,k,a+top*lda,lda,packed+j*k,32,NULL,out+top*ldc+j,ldc,1,0);
        return 1;
    }
    if(trans==111 && n==32 && !add){
        namak_rows3(m,n,k,a,lda,w,ldw,NULL,out,ldc,0,0);return 1;
    }
    if(trans==112 && k==32 && !add){
        _Alignas(64) float panel[32*32];
        for(int j=0;j<n;j+=32){
            int nn=(n-j>32?32:n-j);
            if(nn<32)memset(panel,0,sizeof(panel));
            for(int q=0;q<nn;q++)for(int t=0;t<32;t++)panel[t*32+q]=w[(j+q)*ldw+t];
            namak_rows3(m,nn,32,a,lda,panel,32,NULL,out+j,ldc,0,0);
        }
        return 1;
    }
    return 0;
}''')
    return '\n'.join(s)
