"""Opt-in calibration on trusted file programs. Keep the default if evidence is weak."""
import hashlib,json,os,random,shutil,statistics as st,subprocess as sp,sys,time
from pathlib import Path

def qualify(ns,src,root):
    if not ns.validation or not ns.validation_expected:
        raise ValueError('supply --validation and --validation-expected with --qualify')
    meta=Path(str(ns.o)+'.json')
    if meta.exists() or meta.is_symlink():raise ValueError('metadata path exists')
    samples=[(ns.sample,ns.expected.read_bytes()),(ns.validation,ns.validation_expected.read_bytes())]
    digests=[hashlib.sha256(f.read_bytes()).hexdigest() for f,y in samples]
    if len(set(digests))!=2:raise ValueError('calibration and validation must use different inputs')
    default=root/'default'
    sp.run([sys.executable,str(Path(__file__).with_name('namak.py')),'build',ns.file,'--cpu',ns.cpu,'-o',default],check=True)
    plans={'default':default}
    def add(name,cmd):
        dst=root/name
        attempt=sp.run([*cmd,'-o',dst],capture_output=True)
        if not attempt.returncode and all(dst.read_bytes()!=v.read_bytes() for v in plans.values()):plans[name]=dst
    cflags=['-O3','-s','-pthread','-ffp-contract=off','-std=c11']
    arch='-march='+ns.cpu
    for cc in ('gcc',ns.clang):
        if shutil.which(cc):add(Path(cc).name+'-pie',[cc,arch,*cflags,'-static-pie',src])
    if sys.platform=='linux' and shutil.which('zig') and os.uname().machine=='x86_64':
        flags=['zig','cc','-target','x86_64-linux-musl','-mcpu='+ns.cpu.replace('-','_'),*cflags,'-fPIE','-pie']
        text=src.read_text()
        for key,opts in [('unroll',['-funroll-loops','-mllvm','-unroll-count=4']),('stream',['-DNAMAK_POPULATE']),('simple',['-DNAMAK_FRESH=1','-DNAMAK_NO_COMPACT=1'])]:
            add('zig-'+key,[*flags,*opts,src])
        if '#ifndef NAMAK_NO_SHUFFLE_SETS' in text:
            add('zig-compare',[*flags,'-DNAMAK_NO_SHUFFLE_SETS',src])
        if '+=weighted_sum(' in text:
            add('zig-wide',[*flags,'-DNAMAK_NO_PAIRED_DOT',src])
        if 'NAMAK_LINEAR' in text:
            add('zig-nohint',[*flags,'-DNAMAK_NO_HINT',src])
    rng=random.Random(60731)
    def measure(pair,keys,n):
        f,y=pair;rows={k:[] for k in keys}
        for i in range(-1,n):
            for key in rng.sample(list(keys),len(keys)):
                t=time.perf_counter_ns()
                try:p=sp.run([plans[key],f],capture_output=True,timeout=60)
                except sp.TimeoutExpired:raise ValueError('candidate timeout')
                elapsed=time.perf_counter_ns()-t
                if p.returncode or p.stdout!=y:raise ValueError('output mismatch for '+key)
                if i>=0:rows[key].append(elapsed)
        return rows
    calibration=measure(samples[0],plans,11)
    best=min(plans,key=lambda k:st.median(calibration[k]))
    chosen='default';validation=[];gains=[]
    # The winning candidate is locked before collecting any validation times.
    if best!='default':
        for i in range(2):
            series=measure(samples[1],['default',best],15);validation.append(series)
            gains.append(st.median(series['default'])/st.median(series[best]))
        if min(gains)>1.03 and all(sum(a>b for a,b in zip(q['default'],q[best]))>=11 for q in validation):
            chosen=best
    else:validation.append(measure(samples[1],['default'],15))
    details=dict(selected=chosen,candidate=best,calibration_ns=calibration,validation_ns=validation,gains=gains,sha256=digests)
    if ns.only_faster and chosen=='default':
        print(json.dumps(details));return 3
    with meta.open('x') as f:json.dump(details,f,indent=2)
    os.replace(plans[chosen],ns.o);print('Selected',chosen)
    return 0
