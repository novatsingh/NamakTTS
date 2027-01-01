"""Optional local accelerator qualification. Run using full Python with PyOpenCL and NumPy."""
import argparse,subprocess as sp,time,sys,json,random,tempfile,statistics,os
from pathlib import Path
a=argparse.ArgumentParser()
a.add_argument('--device',choices=['gpu','cpu'],default='gpu')
a.add_argument('--match',default=None)
a.add_argument('--output',type=Path,default=Path('rtx-results.json'))
n=a.parse_args()
match=n.match if n.match is not None else ('4060' if n.device=='gpu' else '')
root=Path(__file__).resolve().parent
os.chdir(root)
results=[]
def sample(cmd):
    start=time.perf_counter_ns()
    proc=sp.run(cmd,capture_output=True,text=True)
    if proc.returncode:sys.exit(proc.stderr or 'Command failed')
    return int(proc.stdout),time.perf_counter_ns()-start,proc.stderr
with tempfile.TemporaryDirectory() as tmp:
    t=Path(tmp)
    for app in ['ordinary','pixels']:
        exe=t/(app+'.exe' if os.name=='nt' else app)
        source='examples/'+app+'.namak'
        sp.run([sys.executable,'namak.py','build',source,'--cpu','native','-o',exe],check=True)
        for size in (1048576,67108879):
            data=random.Random(49).randbytes(size)
            ref=data.count(b'\n') if app=='ordinary' else data.translate(bytes(int(i>=101) for i in range(256))).count(b'\1')
            f=t/'payload';f.write_bytes(data)
            for trial in range(3):
                c,wall,_=sample([exe,f])
                g,elapsed,log=sample([sys.executable,'namak.py','opencl',source,f,'--device',n.device,'--match',match,'--profile'])
                if c!=ref or g!=ref:sys.exit('CPU / device mismatch')
                device=next(v for v in log.splitlines() if v.startswith('OpenCL device:'))
                kernel=int(next(v.split()[1] for v in log.splitlines() if v.startswith('kernel_ns ')))
                results.append(dict(app=app,size=size,trial=trial,device=device,kind=n.device,answer=ref,cpu_ns=wall,opencl_ns=elapsed,kernel_ns=kernel))
            print(device,app,size,'bytes. Verified median wall ms',*[round(statistics.median(r[k] for r in results[-3:])/1e6,3) for k in ['cpu_ns','opencl_ns']])
with n.output.open('x') as f:json.dump(results,f,indent=2)
