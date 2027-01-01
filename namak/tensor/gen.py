"""NAMAK native tensor lowering. Generate VNNI kernels with static register tiles."""
import argparse
from pathlib import Path
root=Path(__file__).resolve().parent
def quant(m,b):
    s=[f"""NAMAK512 static void namak_q{m}x{16*b}(const unsigned char*q,const signed char*w,
 int k,int stride,const int*sum,const float*scale,const float*bias,const float*row,float*y,int add){{"""]
    for h in range(b):
        s += [f' __m512i base{h}=_mm512_mullo_epi32(_mm512_set1_epi32(-127),_mm512_loadu_si512(sum+{h*16}));']
        for i in range(m):s+= [f' __m512i v{i}_{h}=base{h};']
    s+=[' for(int j=0;j<k;j+=4){']
    for h in range(b):s+=[f'  __m512i w{h}=_mm512_loadu_si512(w+{h*16}*k+16*j);']
    for i in range(m):
        s += [f'  int u{i};memcpy(&u{i},q+{i}*k+j,4);__m512i x{i}=_mm512_set1_epi32(u{i});']
        for h in range(b):
            s += [f'  __asm__("vpdpbusd %2,%1,%0" : "+v"(v{i}_{h}):"v"(x{i}),"v"(w{h}));']
    s += [' }']
    for h in range(b):
        s += [f' __m512 sc{h}=_mm512_loadu_ps(scale+{16*h}),b{h}=_mm512_loadu_ps(bias+{16*h});']
        for i in range(m):
            s += [f' {{float *dst=y+{i}*stride+{16*h};__m512 z=_mm512_fmadd_ps(_mm512_cvtepi32_ps(v{i}_{h}),_mm512_mul_ps(sc{h},_mm512_set1_ps(row[{i}])),b{h});_mm512_storeu_ps(dst,add?_mm512_add_ps(z,_mm512_loadu_ps(dst)):z);}}']
    return '\n'.join(s+['}'])
def main(argv):
    p=argparse.ArgumentParser(prog='namak tensor')
    p.add_argument('backend',choices=['x86','sm89','voice'])
    p.add_argument('-o',type=Path,required=True)
    a=p.parse_args(argv)
    if a.o.exists():p.error('output exists, supply a fresh path')
    if a.backend=='voice':
        from .voice import emit
        data=emit()+"\n"+(root/"roots.h.in").read_text()
    elif a.backend=='x86':
        data=(root/'ops.h.in').read_text().replace('@INT8@','\n'.join(quant(m,b) for m,b in ((8,1),(8,2),(8,3),(12,2),(12,1))))
    else:data=(root/'sm89.cu').read_text()
    with a.o.open('x') as f:f.write(data)
    return 0
