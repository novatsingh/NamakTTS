"""Experimental lowerings for one pure file-count program."""
import os,shutil,subprocess,tempfile,sys
from pathlib import Path

def shape(funcs,emitter,Error):
    body=funcs['main'][2]
    msg='expected let data=read(0); print(count(data, x => closed_predicate));'
    import optimizer
    if len(body)==4 and body[0].op=='let':
        f=optimizer.single(body[1:])
        d,r=body[0].a
        if f and f.data is d and r.op=='call' and r.a[0]=='read' and optimizer.lit(r.a[1],0):
            pred=emitter.static_range(f.item,f.guard)
            if pred is not None:return pred
    if len(body)!=2 or body[0].op!='let' or body[1].op!='print':raise Error(msg)
    d,read=body[0].a
    if read.op!='call' or read.a[0]!='read' or read.a[1].op!='lit' or read.a[1].a!=(0,):raise Error(msg)
    count=body[1].a[0]
    if count.op!='count' or count.a[0] is not d:raise Error(msg)
    plan=emitter.static_range(*count.a[1:])
    if plan is None:raise Error('predicate is not a total closed byte expression')
    return plan

def truth(plan):
    return plan if isinstance(plan,bytes) else bytes(int(plan[0]<=i<=plan[1]) for i in range(256))

def ir(plan):
    if isinstance(plan,bytes):
        const='@lut = private constant [256 x i8] ['+', '.join(f'i8 {x}' for x in plan)+']'
        body='''%idx = zext i8 %v to i64
  %tableptr = getelementptr [256 x i8], ptr @lut, i64 0, i64 %idx
  %b = load i8, ptr %tableptr
  %z = zext i8 %b to i64'''
    else:
        const=''
        l,h=plan
        body=f'''%u = zext i8 %v to i64
  %ge = icmp uge i64 %u, {l}
  %le = icmp ule i64 %u, {h}
  %ok = and i1 %ge, %le
  %z = zext i1 %ok to i64'''
    return const+'''
define i64 @namak_eval(ptr readonly %p, i64 %n) {
entry:
  %empty = icmp eq i64 %n, 0
  br i1 %empty, label %exit, label %loop
loop:
  %i = phi i64 [0, %entry], [%next, %loop]
  %s = phi i64 [0, %entry], [%total, %loop]
  %a = getelementptr i8, ptr %p, i64 %i
  %v = load i8, ptr %a
  '''+body+'''
  %total = add i64 %s, %z
  %next = add i64 %i, 1
  %done = icmp eq i64 %next, %n
  br i1 %done, label %exit, label %loop
exit:
  %answer = phi i64 [0, %entry], [%total, %loop]
  ret i64 %answer
}
'''

def accelerator(ns,plan,Error):
    import numpy as np
    import pyopencl as cl
    try:
        kind=cl.device_type.GPU if ns.device=='gpu' else cl.device_type.CPU
        devices=[d for p in cl.get_platforms() for d in p.get_devices(device_type=kind)]
        devices=[d for d in devices if ns.match.lower() in d.name.lower()]
        if not devices:raise Error('requested OpenCL device unavailable')
        dev=devices[0]
        print('OpenCL device:',dev.name,file=sys.stderr)
        ctx=cl.Context([dev]);queue=cl.CommandQueue(ctx,properties=cl.command_queue_properties.PROFILING_ENABLE if ns.profile else 0)
        nanoseconds=0
        flags=cl.mem_flags
        table=cl.Buffer(ctx,flags.READ_ONLY|flags.COPY_HOST_PTR,hostbuf=truth(plan))
        # Every work item has a bounded private count. No inter-workgroup race.
        program=cl.Program(ctx,'''
        __kernel void counter(__global const uchar *data, __constant const uchar *lut,
                              uint n, __global uint *totals) {
            uint i=get_global_id(0), total=0;
            for(;i<n;i+=get_global_size(0)) total+=lut[data[i]];
            totals[get_global_id(0)]=total;
        }''').build()
        kernel=program.counter
        partial=np.empty(16384,dtype=np.uint32)
        buf=cl.Buffer(ctx,flags.WRITE_ONLY,partial.nbytes)
        total=0
        with ns.data.open('rb') as f:
            while (chunk:=f.read(32*1024*1024)):
                data=cl.Buffer(ctx,flags.READ_ONLY|flags.COPY_HOST_PTR,hostbuf=chunk)
                event=kernel(queue,partial.shape,None,data,table,np.uint32(len(chunk)),buf)
                cl.enqueue_copy(queue,partial,buf,is_blocking=True)
                total+=int(partial.sum(dtype=np.uint64))
                if ns.profile:nanoseconds+=event.profile.end-event.profile.start
        if ns.profile:print("kernel_ns",nanoseconds,file=sys.stderr)
        print(total)
    except cl.Error as e:raise Error('OpenCL failure: '+str(e)) from e
    return 0

def run(ns,funcs,emit,Error):
    plan=shape(funcs,emit,Error)
    if ns.cmd=='opencl':return accelerator(ns,plan,Error)
    if ns.o.exists():raise Error('choose a new output path for experimental builds')
    if ns.cmd=='llvm' and ns.o.suffix=='.ll':
        ns.o.write_text(ir(plan));return 0
    cc=shutil.which(ns.cc)
    if not cc:raise Error('specify an available Clang with --cc')
    with tempfile.TemporaryDirectory(dir=ns.o.resolve().parent) as tmp:
        src=Path(tmp)/'main.c'
        exe=Path(tmp)/'compiled'
        cmd=[cc,'-O3','-march=native','-pthread']
        rt=emit.lines[0]
        if ns.cmd=='llvm':
            module=Path(tmp)/'loop.ll'
            module.write_text(ir(plan))
            src.write_text(rt+'''
extern U namak_eval(const unsigned char *,U);
int main(int argc,char **argv){ac=argc-1;av=argv+1;D d=input(0);output(namak_eval(d.p,d.n));return 0;}
''')
            cmd.append(str(module))
        else:
            if os.name!='posix':raise Error('library builds require a Unix C compiler')
            cmd+=['-shared','-fPIC']
            if isinstance(plan,bytes):
                rt+='\nstatic const unsigned char lut[256]={'+','.join(map(str,plan))+'};\n'
                call='lookup_count(d,lut)'
            else:call=f'interval(d,{plan[0]},{plan[1]})'
            src.write_text(rt+'\nU namak_eval(const unsigned char *p,U n){D d={p,n};return '+call+';}\n')
        rc=subprocess.run([*cmd,str(src),'-o',str(exe)]).returncode
        if not rc:os.replace(exe,ns.o)
        return rc
