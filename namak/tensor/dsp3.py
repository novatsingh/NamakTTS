"""NAMAK voice target for NamakTTS 0.3 real spectra and overlap. Preserve pair ordering at Nyquist."""
def real(src):
    i=src.index('AVX2 void vDSP_DFT_Execute(')
    j=src.index('\n}',i)+2
    old=src[i:j]
    w=old.replace('AVX2 void vDSP_DFT_Execute','WIDE static inline __attribute__((always_inline)) void namak_real')
    w=w.replace('__m256','__m512').replace('_mm256','_mm512').replace('7, 6, 5, 4, 3, 2, 1, 0','15,14,13,12,11,10,9,8,7,6,5,4,3,2,1,0')
    w=w.replace('k += 8','k += 16').replace(' - k - 7',' - k - 15').replace('_mm512_permutevar8x32_ps','REV')
    w=w.replace('stages(p,','PASS(p,')
    code='''
#define REV(x,y) _mm512_permutexvar_ps(y,x)
#define PASS(p,a,b,c,d,idx) do{if((p)->m==128)namak_fft128(p,a,b,c,d,idx);else namak_fft256(p,a,b,c,d,idx);}while(0)
''' + w + '''
#undef PASS
#undef REV
WIDE static void namaked_dft(const Plan*p,const float*ar,const float*ai,float*br,float*bi){
    namak_real(p,ar,ai,br,bi);
}
static inline int namaktts_wide(void){return namak_width() && __builtin_cpu_supports("avx512dq");}
'''
    old=old.replace('    const Plan *p = plan;', '''    const Plan *p = plan;
    if(namaktts_wide()){namaked_dft(p,in_re,in_im,out_re,out_im);return;}''')
    out=src[:i]+code+old+src[j:]
    # The last 256-point complex stage has unity twiddles. Avoid the
    # identity rotations, retaining the original butterfly add order.
    a=out.index('const __m512 r1 =',out.index('void namak_four('))
    b=out.index('            if (run < 8)',a)
    out=out[:a]+'''if (run==64){
                float *tr=yr+q,*ti=yi+q;
                _mm512_storeu_ps(tr,r0);_mm512_storeu_ps(ti,i0);
                _mm512_storeu_ps(tr+64,hr);_mm512_storeu_ps(ti+64,hi);
                _mm512_storeu_ps(tr+128,gr);_mm512_storeu_ps(ti+128,gi);
                _mm512_storeu_ps(tr+192,kr);_mm512_storeu_ps(ti+192,ki);
                continue;
            }
            '''+out[a:]
    return out
