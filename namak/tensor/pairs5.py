"""Mixed precision microkernel only for the acoustic student's 128 to 384 expansion."""
def emit():
    s=['''
// NAMAK voice backend. Convert static coefficients once, activations once per
// group and accumulate in FP32. The final filters and F0 stay in FP32.
static int namak_has_bf16(void){
    static int ok=-1;
    if(ok<0)ok=__builtin_cpu_supports("avx512bf16") && !getenv("NAMAKTTS_FP32");
    return ok;
}
#define V5 __attribute__((target("avx512f,avx512bw,avx512bf16")))
V5 static const uint32_t *pack5(const float *w){
    static const float *key[16]; static uint32_t *panel[16];static int cnt=0;
    for(int z=0;z<cnt;z++)if(key[z]==w)return panel[z];
    uint32_t *result=NULL;
    if(cnt>=16 || posix_memalign((void**)&result,64,64*384*sizeof(uint32_t)))abort();
    for(int c=0;c<384;c+=48)for(int t=0;t<64;t++){
        const float*row=w+c+t*768;
        for(int i=0;i<48;i+=16){
            __m512i x=(__m512i)_mm512_cvtne2ps_pbh(_mm512_loadu_ps(row+384+i),_mm512_loadu_ps(row+i));
            const __m512i ix=_mm512_set_epi32(0x001f000f,0x001e000e,0x001d000d,0x001c000c,0x001b000b,0x001a000a,0x00190009,0x00180008,0x00170007,0x00160006,0x00150005,0x00140004,0x00130003,0x00120002,0x00110001,0x00100000);
            _mm512_store_si512(result+c*64+t*48+i,_mm512_permutexvar_epi16(ix,x));
        }
    }
    key[cnt]=w;panel[cnt++]=result;return result;
}
V5 static void expansion5(int m,const float*restrict x,const float*restrict w,const float*b,float*restrict y){
    const uint32_t*matrix=pack5(w);
    _Alignas(64) uint32_t rows[64*64];
    for(int block=0;block<m;block+=64){
        int h=m-block;if(h>64)h=64;
        for(int r=0;r<h;r++)for(int i=0;i<128;i+=32){
            const float *a=x+(block+r)*128+i;
            __m512bh z=_mm512_cvtne2ps_pbh(_mm512_loadu_ps(a+16),_mm512_loadu_ps(a));
            _mm512_store_si512(rows+r*64+i/2,(__m512i)z);
        }
        if(h%8)memset(rows+h*64,0,(8-h%8)*64*4);
        for(int j=0;j<384;j+=48)for(int r=0;r<h;r+=8){
            __m512 sum[8][3]={0};
            const uint32_t *p=matrix+j*64;
            const uint32_t *q=rows+r*64;
            #pragma clang loop unroll(disable)
            for(int i=0;i<64;i++){
                __m512bh a=(__m512bh)_mm512_load_si512(p+i*48);
                __m512bh b0=(__m512bh)_mm512_load_si512(p+i*48+16);
                __m512bh c=(__m512bh)_mm512_load_si512(p+i*48+32);
''']
    for u in range(8):
        s.append(f'                __m512bh v{u}=(__m512bh)_mm512_set1_epi32(q[{u*64}+i]);')
        for n,k in enumerate(('a','b0','c')):
            s.append(f'                sum[{u}][{n}]=_mm512_dpbf16_ps(sum[{u}][{n}],v{u},{k});')
    s.append('''            }
            for(int i=0;i<8 && i+r<h;i++)for(int t=0;t<3;t++){
                __m512 z=_mm512_add_ps(sum[i][t],_mm512_loadu_ps(b+j+t*16));
                _mm512_storeu_ps(y+(block+r+i)*384+j+t*16,_mm512_max_ps(z,_mm512_setzero_ps()));
            }
        }
    }
}
#undef V5
''')
    return '\n'.join(s)
