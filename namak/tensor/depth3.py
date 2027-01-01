"""Seven-tap channelwise filters. Each lane uses the same ordered FMAs."""
def emit():
    code=[]
    for bits in (256,512):
        lanes=bits//32
        target='AVX2' if bits==256 else '__attribute__((target("avx512f,fma")))'
        v=f'__m{bits}'
        op=f'_mm{bits}_'
        code.append(f'''{target} static void depth{bits}(int rows,const float*restrict a,const float*restrict w,const float*restrict b,float*restrict out){{
    for(int j=0;j<128;j+={lanes}){{
        {v} bias={op}loadu_ps(b+j);''')
        for k in range(7):code.append(f'        {v} w{k}={op}loadu_ps(w+{128*k}+j);')
        code.append('        for(int r=0;r<rows;r++){')
        code.append(f'            {v} z=bias;')
        for k in range(7):code.append(f'            z={op}fmadd_ps({op}loadu_ps(a+(r+{k})*128+j),w{k},z);')
        code.append(f'            {op}storeu_ps(out+r*128+j,z);')
        code.append('        }\n    }\n}')
    code.append('''void namaktts_depth3(uint64_t rows,const float*a,const float*w,const float*b,float*out){
    if(namak_width())depth512(rows,a,w,b,out);
    else depth256(rows,a,w,b,out);
}''')
    return '\n'.join(code)
