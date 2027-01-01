"""Generate AVX-512F/DQ FFT variants from the bundled Atlas AVX2 implementation.
Use the same twiddle tables and arithmetic order. Pin transform sizes for unrolling.
"""
import re
def widen(src):
    i=src.index('AVX2 static inline void deal(')
    j=src.index('AVX2 void vDSP_DFT_Execute(')
    body=src[i:j]
    first=body.index('    _mm256_storeu_ps(to,')
    end=body.index('\n}',first)
    body=body[:first]+'''    __m512 ab0 = _mm512_shuffle_f32x4(a,b,0x44), ab1 = _mm512_shuffle_f32x4(a,b,0xee);
    __m512 cd0 = _mm512_shuffle_f32x4(c,d,0x44), cd1 = _mm512_shuffle_f32x4(c,d,0xee);
    _mm512_storeu_ps(to,    _mm512_shuffle_f32x4(ab0,cd0,0x88));
    _mm512_storeu_ps(to+16, _mm512_shuffle_f32x4(ab0,cd0,0xdd));
    _mm512_storeu_ps(to+32, _mm512_shuffle_f32x4(ab1,cd1,0x88));
    _mm512_storeu_ps(to+48, _mm512_shuffle_f32x4(ab1,cd1,0xdd));'''+body[end:]
    body=body.replace('AVX2 ', 'WIDE ').replace('__m256','__m512').replace('_mm256_','_mm512_')
    body=re.sub(r'_mm512_broadcast_ss\(([^)]+)\)',r'_mm512_set1_ps(*(\1))',body)
    body=body.replace('run < 8 ? 8','run < 8 ? 16').replace('q += 8','q += 16')
    body=body.replace('deal(', 'namak_deal(').replace('four(', 'namak_four(')
    st=body.index('WIDE static void stages')
    core=body[st:]
    w=body[:st]
    for n in (128,256):
        w+=core.replace('stages(',f'namak_fft{n}(').replace('const int m = p->m',f'const int m = {n}').replace('namak_four(p,',f'namak_four(p,{n},')
    w=w.replace('void namak_four(const Plan *p, int run','void namak_four(const Plan *p, int points, int run').replace('quarter = p->m / 4','quarter = points / 4')
    old=src[i:j].replace('static void stages(', 'static void narrow_fft(')
    return src[:i]+old+'\n#define WIDE __attribute__((target("avx512f,avx512dq,fma")))\n'+w+'''
AVX2 static inline void stages(const Plan *p,const float*xr,const float*xi,float*yr,float*yi,int to){
    if(namak_width() && __builtin_cpu_supports("avx512dq")){
        if(p->m==128)namak_fft128(p,xr,xi,yr,yi,to);
        else namak_fft256(p,xr,xi,yr,yi,to);
    }else narrow_fft(p,xr,xi,yr,yi,to);
}
''' + src[j:]
