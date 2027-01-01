"""NamakTTS 0.8. Local English WAV generation. Python standard library only."""
import mmap, argparse,os,subprocess,struct,sys,tempfile,time,wave,threading,queue
from concurrent.futures import ThreadPoolExecutor,Future
from pathlib import Path
from pronunciation import Dictionary
from contextlib import ExitStack
STYLES=('natural','calm','happy','serious','excited','sad','angry','afraid','disgusted')
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'atlas/atlas_tts/data'
NAMAKTTS=ROOT/'bin/namaktts-worker'
FREQ=24000
def plan(path,paragraphs=False):
    data=path.read_bytes()
    data.decode('utf-8')
    if b'\0' in data:raise ValueError('Expected UTF-8 text without NUL bytes.')
    raw=subprocess.check_output([ROOT/('bin/namaktts-paragraph' if paragraphs else 'bin/namaktts-plan'),path])
    offsets=list(map(int,raw.split()))
    result=[];last=0
    if len(offsets)%2:raise ValueError('Incomplete plan')
    for i,j in zip(offsets[::2],offsets[1::2]):
        if not last<=i<j<=len(data) or data[last:i].strip():raise ValueError('Plan mismatch')
        s=data[i:j].strip()
        if s:result.append(s)
        last=j
    if data[last:].strip():raise ValueError('Truncated plan')
    return result
class Worker:
    def __init__(self,exe=NAMAKTTS,cpu=None,avx2=False,bulk=False,style="natural",dictionary=None):
        env=os.environ.copy()
        if avx2:env['NAMAKTTS_AVX2']='1'
        env.pop('NAMAKTTS_BULK_FD',None)
        env.pop('NAMAKTTS_SECOND_FD',None)
        self.slots=[]
        self.fd=None
        exe=Path(exe).resolve()
        if style not in STYLES:raise ValueError('Unknown voice style')
        env['NAMAKTTS_STYLE']=style
        self.dictionary=Dictionary(dictionary) if exe == NAMAKTTS else None
        if bulk and exe == NAMAKTTS and hasattr(os,'memfd_create'):
            try:
                for _ in range(2):
                    fd=os.memfd_create('namaktts-pcm')
                    try:
                        os.ftruncate(fd,8<<20)
                        mm=mmap.mmap(fd,8<<20,access=mmap.ACCESS_READ)
                    except BaseException:
                        os.close(fd)
                        raise
                    self.slots.append((fd,mm))
            except OSError:
                self._release()
        if self.slots:
            self.fd=self.slots[0][0]
            env['NAMAKTTS_BULK_FD']=str(self.fd)
            if len(self.slots)>1:env['NAMAKTTS_SECOND_FD']=str(self.slots[1][0])
        try:
            self.proc=subprocess.Popen([exe,DATA,DATA/'front.bin'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                       env=env,bufsize=65536,pass_fds=tuple(f for f,_ in self.slots))
        except BaseException:
            self._release()
            raise
        if self.slots and exe==NAMAKTTS:
            self.proc.stdout=self.proc.stdout.detach()
        self.lock=threading.Lock()
        if cpu is not None:os.sched_setaffinity(self.proc.pid,{cpu})
    def read(self,n):
        piece=self.proc.stdout.read(n)
        if len(piece)!=n:raise RuntimeError('Speech worker stopped. Try a shorter line and check the input text.')
        return piece
    def _release(self):
        for f,mm in self.slots:
            mm.close()
            os.close(f)
        self.slots.clear()
        self.fd=None
    @staticmethod
    def encode(text):
        if isinstance(text,str):text=text.encode('utf-8')
        if not text.strip():return b''
        if b'\0' in text:raise ValueError('NUL in text')
        text.decode('utf-8')
        if len(text)>65536:raise ValueError('Input exceeds 64 KiB per request. Use line breaks or enable splitting.')
        return text
    def send(self,text):
        if self.dictionary:text=self.dictionary.apply(text)
        self.proc.stdin.write(struct.pack('<I',len(text))+text)
        self.proc.stdin.flush()
    def receive(self):
        header,=struct.unpack('<I',self.read(4))
        n=header&0x7fffffff
        slot=header>>31
        if n>(1<<30) or n%2 or slot>=len(self.slots):raise RuntimeError('Invalid audio header')
        return (n,slot)
    def collect(self,header,transform):
        n,slot=header
        fd,mm=self.slots[slot]
        if n<=len(mm):
            with memoryview(mm)[:n] as block:
                return transform(block) if transform else bytes(block)
        data=os.pread(fd,n,0)
        if len(data)!=n:raise RuntimeError('Incomplete audio')
        return transform(data) if transform else data
    def stream(self,text):
        yield from self._produce(text,None)
    def _produce(self,text,transform):
        text=self.encode(text)
        if not text:return
        with self.lock:
            self.send(text)
            if self.slots:
                header=self.receive()
                if header[0] or transform:yield self.collect(header,transform)
                return
            try:
                yield from self._frames()
            except GeneratorExit:
                # An abandoned response must never leak into the next request.
                for _ in self._frames():pass
                raise
    def _frames(self):
            while True:
                n,=struct.unpack('<I',self.read(4))
                if not n:return
                if n>8*1024*1024 or n%2:raise RuntimeError('Bad PCM response')
                yield self.read(n)
    def consume(self,b,transform):
        """The callback must finish reading the view before it returns."""
        if self.fd is None:return transform(self.run(b))
        result=list(self._produce(b,transform))
        return result[0] if result else transform(b'')
    def run(self,b):
        return b''.join(self.stream(b))
    def close(self):
        try:self.proc.stdin.close();self.proc.wait(timeout=2)
        except (BrokenPipeError,subprocess.TimeoutExpired):self.proc.kill();self.proc.wait()
        self.proc.stdout.close()
        self._release()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

class Pool:
    """Prioritize long jobs inside a bounded window and emit audio in input order."""
    def __init__(self,n,exe=NAMAKTTS,cores=None,avx2=False,bulk=True,style="natural",dictionary=None):
        if n<1 or n>16:raise ValueError('Choose 1 to 16 workers.')
        self.dispatch=bulk and Path(exe).resolve()==NAMAKTTS
        self.shared_driver=(self.dispatch and cores is not None and n>=2 and len(cores)>=n
                            and os.sched_getaffinity(0)=={cores[n-1]})
        self.pool=ThreadPoolExecutor(n)
        self.workers=[]
        try:
            for i in range(n):
                w=Worker(exe,cores[i] if cores else None,avx2,bulk,style,dictionary)
                self.workers.append(w)
        except Exception:self.close();raise
    def ordered(self,items,transform=None):
        window=[]
        size=0
        for text in items:
            if window and (len(window)>=256 or size+len(text)>96000):
                yield from self._batch(window,transform)
                size=0
                window=[]
            window.append(text)
            size+=len(text)
        if window:yield from self._batch(window,transform)
    @staticmethod
    def _estimate(x):
        # Rough speaking cost. Digits can expand to several spoken syllables.
        return len(x) + 5*sum(x.count(c) for c in (b'.',b'!',b'?',b';')) + 3*sum(48<=c<=57 for c in x) + 12*x.count(b'$')
    def _dispatch(self,items,transform):
        # Dual-slot Linux workers: fill both slots without waiting on the
        # acknowledgement. Slot i can only be re-used after consuming i.
        # Each outstanding response is four bytes, safely below pipe capacity.
        import selectors
        from collections import deque
        jobs=[Worker.encode(x) for x in items]
        out=[None]*len(items)
        for i,x in enumerate(jobs):
            if not x:out[i]=transform(b'') if transform else b''
        q=deque(sorted((i for i,x in enumerate(jobs) if x),key=lambda i:self._estimate(jobs[i]),reverse=True))
        if not q:return out
        workers=self.workers[:len(q)]
        # Empty utterances were returned above. Only real work can fill a slot.
        pipeline=len(q)>=4*len(workers)
        share=self.shared_driver and len(workers)==len(self.workers) and not pipeline
        waiting={w:deque() for w in workers}
        def issue(w,i):
            w.send(jobs[i])
            waiting[w].append(i)
        with ExitStack() as ctx, selectors.DefaultSelector() as poll:
            try:
                # Acquire locks in stable order. On short, shared-core batches
                # submit the driver's worker first to reduce scheduling delay.
                for w in workers:
                    ctx.enter_context(w.lock)
                    poll.register(w.proc.stdout,selectors.EVENT_READ,w)
                if share and len(q)>len(workers)+2:
                    j=q[len(workers)+2]
                    del q[len(workers)+2]
                    issue(workers[-1],j)
                    for w in workers[:-1]:issue(w,q.popleft())
                else:
                    for w in workers:issue(w,q.popleft())
                if pipeline and max(map(len,jobs))<=2048:
                    for w in reversed(workers):
                        issue(w,q.popleft())
                while poll.get_map():
                    for key,_ in poll.select():
                        w=key.data
                        i=waiting[w].popleft()
                        header=w.receive()
                        if not waiting[w] and q:
                            issue(w,q.pop() if share and w is workers[-1] else q.popleft())
                        out[i]=w.collect(header,transform)
                        if pipeline and q and len(waiting[w])<2 and len(q)>len(workers) and len(jobs[q[0]])<=2048:issue(w,q.popleft())
                        if not waiting[w]:poll.unregister(key.fileobj)
            except BaseException:
                for w in workers:
                    while waiting[w]:
                        waiting[w].popleft()
                        try:w.receive()
                        except (OSError,RuntimeError):break
                raise
        return out
    def _batch(self,items,transform):
        if self.dispatch and len(items)>1 and all(len(w.slots)==2 for w in self.workers):
            yield from self._dispatch(items,transform)
            return
        # Process long inputs first. Each worker immediately asks for another
        # job once it has finished, regardless of the consumer's read order.
        done=[Future() for _ in items]
        queue=iter(sorted(range(len(items)),key=lambda i:len(items[i]),reverse=True))
        lock=threading.Lock()
        def take():
            with lock:return next(queue,None)
        def work(w):
            # Two non-overlapping PCM files allow the next utterance to start
            # before the caller finishes reading the one just completed.
            if len(w.slots)<2:
                while (i:=take()) is not None:
                    done[i].set_result(w.run(items[i]) if transform is None else w.consume(items[i],transform))
                return
            def submit():
                while (j:=take()) is not None:
                    text=w.encode(items[j])
                    if text:
                        w.send(text)
                        return j
                    done[j].set_result(transform(b'') if transform else b'')
                return None
            with w.lock:
                i=submit()
                while i is not None:
                    header=w.receive()
                    j=submit()
                    try:
                        done[i].set_result(w.collect(header,transform))
                    except BaseException:
                        if j is not None:w.receive()
                        raise
                    i=j
        tasks=[self.pool.submit(work,w) for w in self.workers]
        # Wait for the window. A failed worker propagates its exception and
        # cannot leave the consumer blocked on an unfinished Future.
        for task in tasks:task.result()
        for f in done:yield f.result()
    def close(self):
        self.pool.shutdown(wait=True,cancel_futures=True)
        for w in self.workers:w.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
def main():
    a=argparse.ArgumentParser(description='NamakTTS 0.8 · Offline English speech')
    a.add_argument('--version', action='version', version='NamakTTS '+(ROOT/'VERSION').read_text().strip())
    a.add_argument('text',type=Path)
    a.add_argument('output',type=Path)
    a.add_argument('--jobs',type=int,default=1,help='Independent sentence workers, 1–16')
    a.add_argument('--whole',action='store_true',help='Single native request, preserves original phrasing up to 64 KiB')
    a.add_argument('--sentences',action='store_true',help='Use fine-grained Namak segmentation instead of paragraph context')
    a.add_argument('--lines',action='store_true',help='One request per nonempty line, preserving paragraph context')
    a.add_argument('--avx2',action='store_true')
    a.add_argument('delivery', nargs='?', choices=STYLES, help='Positional alias for --style')
    a.add_argument('--style', choices=STYLES)
    a.add_argument('--dictionary',type=Path,help='Replacement JSON pronunciation dictionary')
    a.add_argument('--dry',action='store_true',help='Disable added inhalation sounds')
    a.add_argument('--literal',action='store_true',help='Disable automatic emotional cues')
    a.add_argument('--fp32',action='store_true',help='Force full precision on AVX-512 BF16 hosts')
    a.add_argument('--separate',action='store_true',help='Render the noise separately with the finer 0.5 hop')
    a.add_argument('--take',type=Path,help='Relative pitch and energy file made with src/performances.py')
    a.add_argument('--strength',type=float,default=1.,help='Performance transfer strength, 0 to 1.5')
    x=a.parse_args()
    if x.style and x.delivery:
        a.error('Specify a style only once')
    x.style = x.style or x.delivery or 'natural'
    if not 1 <= x.jobs <= 16:a.error('--jobs must be between 1 and 16')
    if not x.text.is_file():a.error('Expected an existing UTF-8 text file')
    if not sys.platform.startswith('linux') or os.uname().machine!='x86_64':a.error('The included worker requires Linux x86-64-v3')
    if not {'avx2','fma','f16c','bmi2'}.issubset(Path('/proc/cpuinfo').read_text().split()):a.error('The included worker requires an x86-64-v3 processor')
    if x.separate:os.environ['NAMAKTTS_SEPARATE']='1'
    if x.take:
        if not x.take.is_file() or x.take.stat().st_size!=780:a.error('Expected a 780-byte performance file')
        os.environ['NAMAKTTS_TAKE']=str(x.take.resolve())
    if not 0<=x.strength<=1.5:a.error('Strength must be between 0 and 1.5')
    os.environ['NAMAKTTS_STRENGTH']=str(x.strength)
    if x.fp32:os.environ['NAMAKTTS_FP32']='1'
    if x.dry:os.environ['NAMAKTTS_DRY']='1'
    if x.literal:os.environ['NAMAKTTS_LITERAL']='1' 
    if x.output.exists():a.error('Output already exists. Choose a new name.')
    if x.whole+x.lines+x.sentences>1:a.error('Choose only one segmentation option')
    if x.whole and x.jobs!=1:a.error('Use one worker with --whole')
    if x.lines:items=[v.strip().encode('utf8') for v in x.text.read_text(encoding='utf-8').splitlines() if v.strip()]
    elif x.whole:items=[x.text.read_text(encoding='utf-8').encode('utf8')]
    else:items=plan(x.text,paragraphs=not x.sentences)
    if not items:raise ValueError('No text')
    start=time.perf_counter()
    temp=tempfile.NamedTemporaryFile(dir=x.output.parent,suffix='.wav',delete=False)
    temp.close();name=Path(temp.name)
    try:
        with wave.open(str(name),'wb') as wav:
            wav.setparams((1,2,FREQ,0,'NONE','NONE'))
            def save(data):
                if (wav.getnframes()*2+len(data))>4294967258:raise ValueError('WAV limit reached. Split the input into chapters.')
                wav.writeframesraw(data)
            if x.jobs==1:
                with Worker(avx2=x.avx2,style=x.style,dictionary=x.dictionary) as w:
                    for line in items:
                        for b in w.stream(line):save(b)
            else:
                with Pool(x.jobs,avx2=x.avx2,style=x.style,dictionary=x.dictionary) as p:
                    for b in p.ordered(items):save(b)
            length=wav.getnframes()/FREQ
            if length==0:raise ValueError('No audible text detected.')
        os.link(name,x.output)
        print(f'{length:.3f} s of audio · {time.perf_counter()-start:.3f} s wall time · {x.output}')
    finally:name.unlink(missing_ok=True)
if __name__=='__main__':
    try:main()
    except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError) as e:
        sys.exit(f'NamakTTS: {e}')
