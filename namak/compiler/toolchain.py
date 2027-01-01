"""Additional offline toolchain commands."""
import sys,subprocess as sp,json,tempfile,random,statistics,os,shutil,time,hashlib
from pathlib import Path

def ptx(bits):
    return """.version 7.8
.target sm_89
.address_size 64
.const .align 4 .b8 lookup[256] = {"""+','.join(map(str,bits))+"""};
.visible .entry namak_count(.param .u64 data, .param .u64 n, .param .u64 result) {
 .reg .pred %p;
 .reg .b32 %r<8>;
 .reg .b64 %d<14>;
 ld.param.u64 %d0,[data];
 ld.param.u64 %d1,[n];
 ld.param.u64 %d2,[result];
 mov.u32 %r0,%ctaid.x;
 mov.u32 %r1,%ntid.x;
 mov.u32 %r2,%tid.x;
 mov.u32 %r3,%nctaid.x;
 mad.lo.u32 %r4,%r0,%r1,%r2;
 cvt.u64.u32 %d3,%r4;
 mul.wide.u32 %d4,%r1,%r3;
 mov.u64 %d5,0;
 mov.u64 %d6,lookup;
again:
 setp.ge.u64 %p,%d3,%d1;
 @%p bra finish;
 add.u64 %d7,%d0,%d3;
 ld.global.u8 %r5,[%d7];
 cvt.u64.u32 %d8,%r5;
 add.u64 %d9,%d6,%d8;
 ld.const.u8 %r6,[%d9];
 cvt.u64.u32 %d10,%r6;
 add.u64 %d5,%d5,%d10;
 add.u64 %d3,%d3,%d4;
 bra again;
finish:
 mul.wide.u32 %d11,%r4,8;
 add.u64 %d12,%d2,%d11;
 st.global.u64 [%d12],%d5;
 ret;
}
"""

def vendor(ns,api):
    spec=json.loads(ns.file.read_text())
    if not isinstance(spec,dict) or not spec:raise ValueError('expected nonempty module map')
    project=ns.project.resolve()
    if not project.is_dir():raise ValueError('missing project')
    dst=project/'packages'
    if dst.is_symlink() or dst.exists():raise ValueError('use a new project without a packages directory')
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        stage=Path(tmp)/'packages';stage.mkdir()
        for name,desc in spec.items():
            if not name.isascii() or not name.isidentifier() or not isinstance(desc,dict):raise ValueError('invalid module')
            path=(ns.file.parent/desc.get('path','')).resolve()
            if not path.is_relative_to(ns.file.parent.resolve()):raise ValueError('external module path')
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=desc.get('sha256'):raise ValueError('digest mismatch for '+name)
            raw.decode('utf8')
            (stage/(name+'.namak')).write_bytes(raw)
        stage.rename(dst)
    print('Installed',len(spec),'verified local modules')
    return 0

def command(ns,api):
    if ns.cmd=='vendor':return vendor(ns,api)
    f=api.Parser(api.sources(ns.file,ns.cmd)).parse()
    if ns.cmd=='deps':
        print(json.dumps(dict(functions=list(f),records=list(f.records),lock=ns.file.with_suffix(ns.file.suffix+'.lock').exists())))
        return 0
    if ns.o.exists() or ns.o.is_symlink():raise ValueError('choose a new output path')
    emit=api.Emitter(f)
    with tempfile.TemporaryDirectory(dir=ns.o.resolve().parent) as t:
        root=Path(t)
        out=root/'out'
        if ns.cmd in ('ptx','cubin'):
            import backends
            code=ptx(backends.truth(backends.shape(f,emit,api.Error)))
            if ns.cmd=='ptx':out.write_text(code)
            else:
                src=root/'kernel.ptx';src.write_text(code)
                if sp.run([ns.ptxas,'-arch=sm_89',str(src),'-o',str(out)]).returncode:return 1
        elif ns.cmd=='ssa':
            # Clang creates LLVM SSA including phi nodes for full NAMAK programs.
            src=root/'unit.c';src.write_text(emit.render())
            opts=[ns.cc,'-O3','-ffp-contract=off','-march=native','-pthread']
            if sp.run(opts+['-emit-llvm','-S',str(src),'-o',str(out)]).returncode:return 1
            if sp.run(opts+['-x','ir','-c',str(out),'-o',str(root/'test.o')]).returncode:return 1
        else:
            src=root/'unit.c';src.write_text(emit.render())
            if emit.needs_network or emit.storage:raise ValueError('tune requires a pure file program')
            if ns.qualify or ns.only_faster:
                import qualify
                return qualify.qualify(ns,src,root)
            return tune(ns,src,root)
        os.replace(out,ns.o)
    return 0

def tune(ns,src,root):
    meta=Path(str(ns.o)+'.json')
    if meta.exists() or meta.is_symlink():raise ValueError('metadata path exists')
    expected=ns.expected.read_bytes()
    choices={}
    for cc in dict.fromkeys(['gcc',ns.clang]):
        if not shutil.which(cc):continue
        for variant,flags in [('auto',[]),('fresh',['-DNAMAK_FRESH=1']),('scalar',['-DNAMAK_SCALAR=1'])]:
            key=Path(cc).name+'-'+variant
            exe=root/key
            if sp.run([cc,'-O3','-ffp-contract=off','-march=native','-pthread',*flags,str(src),'-o',str(exe)]).returncode:continue
            if any(p.read_bytes()==exe.read_bytes() for p in choices.values()):continue
            choices[key]=exe
    if shutil.which('gcc'):
        exe=root/'gcc-profile'
        common=['gcc','-O3','-ffp-contract=off','-march=native','-pthread',str(src),'-o',str(exe)]
        if sp.run(common+['-fprofile-generate','-fprofile-update=atomic']).returncode==0:
            try:r=sp.run([exe,ns.sample],capture_output=True,timeout=60)
            except sp.TimeoutExpired:raise ValueError('profile timeout')
            if r.returncode or r.stdout!=expected:raise ValueError('instrumented result mismatch')
            if sp.run(common+['-fprofile-use','-fprofile-correction','-Werror=missing-profile']).returncode==0:
                if all(p.read_bytes()!=exe.read_bytes() for p in choices.values()):choices[exe.name]=exe
    if not choices:raise ValueError('no available candidate')
    rng=random.Random(660)
    measurements={k:[] for k in choices}
    for b in range(-1,7):
        for key in rng.sample(list(choices),len(choices)):
            start=time.perf_counter_ns()
            try:r=sp.run([str(choices[key]),str(ns.sample)],capture_output=True,timeout=60)
            except sp.TimeoutExpired:raise ValueError('candidate timeout')
            ns_time=time.perf_counter_ns()-start
            if r.returncode or r.stdout!=expected:raise ValueError('training output mismatch: '+key)
            if b>=0:measurements[key].append(ns_time)
    times={k:statistics.median(a) for k,a in measurements.items()}
    best=min(times,key=times.get);first=next(iter(times))
    selected=best if times[best]<.97*times[first] else first
    meta.write_text(json.dumps(dict(selected=selected,timings_ns=measurements,medians_ns=times,
      sample_hash=hashlib.sha256(ns.sample.read_bytes()).hexdigest()),indent=2))
    os.replace(choices[selected],ns.o);print('Selected',selected)
    return 0
