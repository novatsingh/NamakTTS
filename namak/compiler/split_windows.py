"""Schedule a closed fused window counter across the native CPU and OpenCL."""
import sys,ctypes as c,subprocess as sp,tempfile,re,statistics as stats,os,argparse,time,json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import namak,passes,optimizer

def analyze(file):
    funcs=namak.Parser(namak.sources(file)).parse()
    e=namak.Emitter(funcs);e.render()
    b=e.funcs['main'][2]
    if len(e.ir)!=1 or e.ir[0]['op'] not in ('fused_window_ssa','change_count','rolling_sum'):
        raise ValueError('expected a window count, absolute change count or running sum count')
    info=dict(e.ir[0]);info.setdefault('loops',1);n=info['loops']
    if len(b)!=1+3*n or b[0].op!='let' or b[0].a[1].op!='call' or b[0].a[1].a[0]!='read' or not optimizer.lit(b[0].a[1].a[1],0):
        raise ValueError('expected input read(0), counters, loops and outputs')
    for j in range(n):
        var,loop,out=b[1+j],b[1+n+j],b[1+2*n+j]
        if var.op!='var' or not optimizer.lit(var.a[1],0) or loop.op!='for' or out.op!='print' or out.a[0] is not var.a[0] or b[0].a[0] is not loop.a[2].a[1] or passes.inc(loop.a[3][-1]) is not var.a[0]:
            raise ValueError('unexpected output or state')
    return e,info,b[n+1].a[1].a[0]

def kernel_text(meta,first):
    n=meta['loops']
    code=['__kernel void scan(__global const uchar *x, uint n, __global uint *out){',
          'uint id=get_global_id(0),stride=get_global_size(0);',f'uint s[{n}]={{0}};',
          f'for(uint i={first}+id;i<n;i+=stride){{']
    if meta['op']=='change_count':
        code.append(f's[0]+=(abs((int)x[i]-(int)x[i-{first}])>{meta["threshold"]}u);')
    if meta['op']=='rolling_sum':
        code.append(f'uint sum=0;for(uint j=0;j<{meta["width"]};j++)sum+=x[i-j];s[0]+=(sum>={meta["threshold"]}UL);')
    for i,node in enumerate(meta.get('values',[])):
        op,j=node[:2]
        if op=='load':rhs=f'x[i-{j}]'
        elif op=='!':rhs=f'!v{j}'
        elif op in ('&&','||'):rhs=f'v{j}{op}v{node[2]}'
        else:rhs=f'v{j}{op}{node[2]}'
        code.append(f'uint v{i}={rhs};')
    for i,j in enumerate(meta.get('roots',[])):code.append(f's[{i}]+=v{j};')
    code.append('}')
    for i in range(n):code.append(f'out[stride*{i}+id]=s[{i}];')
    return '\n'.join(code+['}'])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('file',type=Path);p.add_argument('inputs',type=Path,nargs='+')
    p.add_argument('--device',choices=['auto','gpu','cpu'],default='auto')
    p.add_argument('--emit',action='store_true')
    ns=p.parse_args()
    e,meta,first=analyze(ns.file);n=meta['loops']
    kernel=kernel_text(meta,first)
    if ns.emit:print(kernel);return
    if meta['op']!='fused_window_ssa':
        code=namak.RUNTIME+f'''
void run_windows(const unsigned char *x,U size,U *out){{
    *out=stream_exec((D){{x,size}},{first},{meta["width"]},UINT64_C({meta["threshold"]}),{meta["op"]});
}}'''
    else:
        name=re.search(r'static void (tmp\d+_many)\(',e.helpers[0])[1]
        code=namak.RUNTIME+'\n'+e.helpers[0]+f"""
    void run_windows(const unsigned char *x,U size,U *out){{
        if(size<={first})return;
        Window w={{.data={{x,size}}}};U count=size-{first};
        int jobs=workers(count,2097152);schedule({name},&w,count,jobs);
        for(int k=0;k<jobs;k++)for(int j=0;j<{n};j++)out[j]+=w.partial[k][j];
    }}"""
    with tempfile.TemporaryDirectory() as root,ThreadPoolExecutor(1) as workers:
        lib=Path(root)/'lib.so'
        sp.run([os.getenv('CC','gcc'),'-O3','-march=native','-pthread','-fPIC','-shared','-x','c','-','-o',lib],input=code.encode(),check=True)
        native=c.CDLL(str(lib)).run_windows;native.argtypes=[c.c_void_p,c.c_uint64,c.c_void_p];native.restype=None
        def host(a):
            z=np.zeros(n,dtype=np.uint64);native(a.ctypes.data,len(a),z.ctypes.data);return z
        device=None
        try:
            import pyopencl as cl
            ty=cl.device_type.CPU if ns.device=='cpu' else cl.device_type.GPU
            dev=next(v for p in cl.get_platforms() for v in p.get_devices(device_type=ty))
            ctx=cl.Context([dev]);q=cl.CommandQueue(ctx)
            fun=cl.Program(ctx,kernel).build().scan
            block=8*1024*1024
            inp=cl.Buffer(ctx,cl.mem_flags.READ_ONLY,block+first)
            sums=np.empty((n,16384),dtype=np.uint32)
            buf=cl.Buffer(ctx,cl.mem_flags.WRITE_ONLY,sums.nbytes)
            device=dev.name
        except (ImportError,StopIteration,RuntimeError):
            if ns.device!='auto':raise
        def offload(a):
            z=np.zeros(n,dtype=np.uint64)
            for offset in range(0,len(a)-first,block):
                part=a[offset:offset+block+first]
                cl.enqueue_copy(q,inp,part,is_blocking=True)
                fun(q,(16384,),None,inp,np.uint32(len(part)),buf)
                cl.enqueue_copy(q,sums,buf,is_blocking=True)
                z+=sums.sum(axis=1,dtype=np.uint64)
            return z
        def run(a,fraction):
            if fraction==1:return host(a)
            if fraction==0:return offload(a)
            j=int(max(0,len(a)-first)*fraction)
            task=workers.submit(host,a[:j+first])
            return offload(a[j:])+task.result()
        for path in ns.inputs:
            a=np.memmap(path,dtype=np.uint8,mode='r') if path.stat().st_size else np.empty(0,dtype=np.uint8)
            sample=a[:16*1024*1024];expected=host(sample);times={}
            for fraction in ([1,.75,.5,.25,0] if device else [1]):
                trials=[]
                for _ in range(3):
                    before=time.perf_counter_ns();out=run(sample,fraction)
                    trials.append(time.perf_counter_ns()-before)
                    if not np.array_equal(out,expected):raise RuntimeError('calibration result mismatch')
                times[fraction]=stats.median(trials)
            best=min(times,key=times.get)
            if times[best]>=.90*times[1]:best=1
            before=time.perf_counter_ns();answer=run(a,best)
            duration=time.perf_counter_ns()-before
            if not np.array_equal(answer,host(a)):raise RuntimeError('full result mismatch')
            print(json.dumps(dict(file=path.name,device=device,host_share=best,times_ns=times,execution_ns=duration,output=answer.tolist())))
if __name__=='__main__':main()
