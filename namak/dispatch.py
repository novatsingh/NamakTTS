"""Experimental heterogeneous dispatcher for a closed NAMAK byte predicate.
Usage: python dispatch.py examples/ordinary.namak FILE [FILE ...] [--device gpu].
NumPy required. PyOpenCL optional for auto selection. All paths are local.
"""
import argparse,ctypes as c,json,statistics,sys,time,tempfile,subprocess,os,shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import namak,backends

def device(plan,kind,match):
    import pyopencl as cl
    ty=cl.device_type.CPU if kind=='cpu' else cl.device_type.GPU
    candidates=[d for p in cl.get_platforms() for d in p.get_devices(device_type=ty) if match.lower() in d.name.lower()]
    if not candidates:raise RuntimeError('no matching OpenCL '+kind+' device')
    dev=candidates[0]
    ctx=cl.Context([dev]);q=cl.CommandQueue(ctx)
    mf=cl.mem_flags
    lut=cl.Buffer(ctx,mf.READ_ONLY|mf.COPY_HOST_PTR,hostbuf=backends.truth(plan))
    program=cl.Program(ctx,'''
    __kernel void tally(__global const uchar *p,__constant const uchar *lut,uint n,__global uint *out) {
        uint k=get_global_id(0), v=0;
        for(uint i=k;i<n;i+=get_global_size(0))v+=lut[p[i]];
        out[k]=v;
    }''').build()
    kernel=program.tally
    step=16*1024**2
    a=cl.Buffer(ctx,mf.READ_ONLY,step)
    partial=np.empty(16384,dtype=np.uint32)
    out=cl.Buffer(ctx,mf.WRITE_ONLY,partial.nbytes)
    def evaluate(x):
        total=0
        for i in range(0,len(x),step):
            part=x[i:i+step]
            cl.enqueue_copy(q,a,part,is_blocking=True)
            kernel(q,partial.shape,None,a,lut,np.uint32(len(part)),out)
            cl.enqueue_copy(q,partial,out,is_blocking=True)
            total+=int(partial.sum(dtype=np.uint64))
        return total
    return dev.name,evaluate

def cpu(plan,root):
    win=os.name=='nt'
    source=root/'unit.c';dll=root/('counter.dll' if win else 'counter.so')
    fn='lookup_count(d,lut)' if isinstance(plan,bytes) else f'interval(d,{plan[0]},{plan[1]})'
    code=namak.RUNTIME+'\nstatic const unsigned char lut[]={'+','.join(map(str,backends.truth(plan)))+'};\n'
    if win:code+='__declspec(dllexport) '
    source.write_text(code+'U run_pred(const unsigned char *p,U n){D d={p,n};return '+fn+';}')
    cc=[str(Path(__file__).resolve().parent/'zig'/'zig.exe'),'cc','-mcpu=native'] if win else [os.getenv('CC','gcc'),'-pthread','-march=native','-fPIC']
    subprocess.run([*cc,'-shared','-O3',str(source),'-o',str(dll)],check=True)
    lib=c.CDLL(str(dll));f=lib.run_pred
    f.argtypes=[c.c_void_p,c.c_uint64];f.restype=c.c_uint64
    return lib,lambda a:f(a.ctypes.data,len(a))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('program',type=Path);p.add_argument('inputs',type=Path,nargs='+')
    p.add_argument('--device',choices=['auto','cpu','gpu'],default='auto')
    p.add_argument('--match',default='')
    p.add_argument('--verify',action='store_true',help='check every entire result on the host')
    ns=p.parse_args()
    funcs=namak.Parser(namak.sources(ns.program)).parse()
    plan=backends.shape(funcs,namak.Emitter(funcs),namak.Error)
    host_name='native'
    try:name,accel=device(plan,ns.device,ns.match)
    except Exception as ex:
        if ns.device!='auto':raise
        name=None;accel=None
        print('Native only:',str(ex),file=sys.stderr)
    with tempfile.TemporaryDirectory() as tmp,ThreadPoolExecutor(1) as pool:
        lib,host=cpu(plan,Path(tmp))
        selected={}
        for path in ns.inputs:
            a=np.memmap(path,dtype=np.uint8,mode='r') if path.stat().st_size else np.empty(0,dtype=np.uint8)
            def run(method,x):
                if method=='native':return host(x)
                if method=='device':return accel(x)
                split=int(len(x)*float(method))
                fut=pool.submit(host,x[:split])
                return accel(x[split:])+fut.result()
            key=len(a).bit_length()
            timing={}
            if accel and key not in selected and len(a)>=1<<20:
                sample=a[:16*1024**2]
                ref=host(sample)
                candidates=['native','device','0.25','0.5','0.75']
                for method in candidates:
                    if method=='0.25':
                        # Equal finish-time estimate from transfer-inclusive device time.
                        frac=timing['device']/(timing['native']+timing['device'])
                        extra=str(round(max(.05,min(.95,frac)),2))
                        if extra not in candidates:candidates.append(extra)
                    trials=[]
                    for _ in range(3):
                        start=time.perf_counter_ns()
                        if run(method,sample)!=ref:raise RuntimeError('calibration mismatch')
                        trials.append(time.perf_counter_ns()-start)
                    timing[method]=statistics.median(trials)
                best=min(timing,key=timing.get)
                selected[key]=best if timing[best]<timing['native']*.90 else 'native'
            method=selected.get(key,host_name)
            start=time.perf_counter_ns();answer=run(method,a)
            elapsed=time.perf_counter_ns()-start
            if ns.verify and answer!=host(a):raise RuntimeError('full result mismatch')
            print(json.dumps(dict(verified=ns.verify,file=path.name,bytes=len(a),answer=answer,plan=method,opencl=name,calibration_ns=timing,execution_ns=elapsed)))
        if os.name=='nt':
            import _ctypes
            _ctypes.FreeLibrary(lib._handle)
if __name__=='__main__':main()
