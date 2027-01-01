from pathlib import Path
import subprocess as sp,re,lzma
s=sp.check_output(['llvm-dis','generated/port.bc','-o','-'],text=True)
s=s.replace(', section ".blood_blame"','')
# Replace x86-only conversions and lane-local byte shuffles with LLVM vectors.
for op,n in [('avx.cvtt.ps2dq.256',8),('sse2.cvttps2dq',4)]:
 s=s.replace('@llvm.x86.'+op+'(',f'@llvm.fptosi.sat.v{n}i32.v{n}f32(')
s=re.sub(r'^declare .*@llvm.x86.avx2.pshuf.b.*$','',s,flags=re.M)
s=s.replace('@llvm.x86.avx2.pshuf.b(', '@shuffle32(')
s+='\ndefine internal <32 x i8> @shuffle32(<32 x i8> %v, <32 x i8> %m) alwaysinline {\n'
prev='poison'
for i in range(32):
 s+=f"""%j{i} = extractelement <32 x i8> %m, i32 {i}
%lo{i} = and i8 %j{i}, 15
%idx{i} = add i8 %lo{i}, {i//16*16}
%value{i} = extractelement <32 x i8> %v, i8 %idx{i}
%hi{i} = icmp slt i8 %j{i}, 0
%z{i} = select i1 %hi{i}, i8 0, i8 %value{i}
%o{i} = insertelement <32 x i8> {prev}, i8 %z{i}, i32 {i}
"""
 prev=f'%o{i}'
s+='ret <32 x i8> %o31\n}\n'
s=re.sub(r'@((?:mmap|munmap|madvise|posix_memalign|bcmp|pthread_self))\(',r'@nmk_\1(',s)
s=re.sub(r' thread_local(?:\(initialexec\))? ', ' ',s)
s=re.sub(r'call (?:align [0-9]+ )?ptr @llvm.threadlocal.address.p0\(ptr ([^)]*)\)',r'getelementptr i8, ptr \1, i64 0',s)
s=s.replace('tail getelementptr','getelementptr')
s=re.sub(r'^(target (?:triple|datalayout) = .*|source_filename = .*)$', '',s,flags=re.M)
s=s.replace(str(Path('generated').resolve())+'/', '')
Path('generated/f.ll').write_text(s)
sp.run(['opt','-passes=globaldce,strip-dead-prototypes,strip','generated/f.ll','-o','generated/engine.bc'],check=True)
Path('native/voice.bc.xz').write_bytes(lzma.compress(Path('generated/engine.bc').read_bytes()))
