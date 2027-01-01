"""Direct binary Wasm emitter. Strings and JSON use host handles, u64 uses i64."""
import base64
from html import escape
import json
from pathlib import Path
import apps

I32,I64=0x7f,0x7e
TYPES={'u64':I64,'bool':I32,'str':I32,'jsonval':I32}
OPS={'+':0x7c,'-':0x7d,'*':0x7e,'/':0x80,'%':0x82,'&':0x83,'|':0x84,'^':0x85,
     '==':0x51,'!=':0x52,'<':0x54,'>':0x56,'<=':0x58,'>=':0x5a}
UNAVAILABLE={'argc','arg','read_text','write_text','append_text','exists'}
DEFAULT="""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Namak</title><body><pre id="output"></pre></body></html>"""

def leb(n,signed=False):
    out=bytearray()
    while True:
        byte=n&127
        n>>=7
        if (n==0 and (not signed or not byte&64)) or (signed and n==-1 and byte&64):
            return bytes(out)+bytes([byte])
        out.append(byte|128)

def sized(data):return leb(len(data))+data
def string(value):return sized(value.encode())
def vec(items):return leb(len(items))+b''.join(items)
def section(i,items):return bytes([i])+sized(vec(items))

def signature(args,result):
    return b'\x60'+sized(bytes(TYPES[t] for t in args))+sized(bytes([TYPES[result]]) if result else b'')

class Module:
    def __init__(self,funcs):
        self.funcs=funcs
        self.host={}
        self.pool={}
        self.indices={name:i for i,name in enumerate(funcs)}

    def emit(self,op,index=None):
        self.code.append(op)
        if index is not None:self.code.extend(leb(index))

    def host_call(self,name,args,result):
        sig=signature(args,result)
        index,old=self.host.setdefault(name,(len(self.host),sig))
        if old!=sig:raise ValueError('inconsistent import '+name)
        self.emit(0x10,index)

    def local(self,key,t):
        if key not in self.locals:self.locals[key]=(len(self.locals),TYPES[t])
        return self.locals[key][0]

    def expr(self,x):
        op,a=x.op,x.a
        if x.t and x.t not in TYPES:x.fail('unsupported browser type '+x.t)
        if op=='lit':
            v=a[0]
            if x.t=='str':v=self.pool.setdefault(v.decode(),len(self.pool))
            if v>=1<<63:v-=1<<64
            self.emit(0x42 if x.t=='u64' else 0x41)
            self.code.extend(leb(v,True))
        elif op=='id':self.emit(0x20,self.locals[x][0])
        elif op=='!':self.expr(a[0]);self.emit(0x45)
        elif op in ('call','app'):
            name,*args=a
            for arg in args:self.expr(arg)
            if op=='call' and name in self.indices:
                self.emit(0x10,len(self.host)+self.indices[name])
            else:
                if (op=='app' and name in UNAVAILABLE|apps.services.SIG.keys()) or (
                    op=='call' and name not in ('starts_with','len','min','max')):
                    x.fail(name+' is unavailable in a browser')
                self.host_call(name,[arg.t for arg in args],x.t)
        elif op in ('&&','||'):
            self.expr(a[0])
            self.emit(4);self.emit(I32)
            if op=='&&':self.expr(a[1])
            else:self.emit(0x41,1)
            self.emit(5)
            if op=='||':self.expr(a[1])
            else:self.emit(0x41,0)
            self.emit(11)
        elif op in ('checked_add','checked_sub','checked_mul'):
            self.expr(a[0]);self.expr(a[1])
            self.host_call(op,['u64','u64'],'u64')
        elif op in OPS:
            self.expr(a[0]);self.expr(a[1])
            if a[0].t=='str':
                self.host_call('concat' if op=='+' else 'same',['str','str'],x.t)
                if op=='!=':self.emit(0x45)
            elif a[0].t=='bool':self.emit(0x46 if op=='==' else 0x47)
            else:self.emit(OPS[op])
        else:x.fail('unsupported browser expression '+op)

    def block(self,body):
        for s in body:
            op,a=s.op,s.a
            if op in ('let','set','var'):
                self.expr(a[1]);self.emit(0x21,self.local(a[0],a[0].t))
            elif op=='return':self.expr(a[0]);self.emit(15)
            elif op=='invoke':
                self.expr(a[0])
                if a[0].t:self.emit(0x1a)
            elif op=='print':
                self.expr(a[0]);self.host_call('print_'+a[0].t,[a[0].t],None)
            elif op=='if':
                self.expr(a[0]);self.emit(4);self.emit(0x40)
                self.block(a[1]);self.emit(5);self.block(a[2]);self.emit(11)
            elif op in ('for','while'):
                if op=='for':
                    if not a[2]:s.fail('browser loops need a numeric range')
                    i=self.local(a[0],'u64')
                    end=self.local(s,'u64')
                    self.expr(a[1]);self.emit(0x21,i)
                    self.expr(a[2]);self.emit(0x21,end)
                self.code.extend(b'\x02\x40\x03\x40') # block, loop
                if op=='for':
                    self.emit(0x20,i);self.emit(0x20,end);self.emit(0x5a)
                else:self.expr(a[0]);self.emit(0x45)
                self.emit(13,1)
                self.block(a[3] if op=='for' else a[1])
                if op=='for':
                    self.emit(0x20,i);self.emit(0x42,1);self.emit(0x7c);self.emit(0x21,i)
                self.emit(12,0);self.emit(11);self.emit(11)
            else:s.fail('unsupported browser statement '+op)

    def function(self,params,result,body):
        if any(p.t not in TYPES for p in params) or (result and result not in TYPES):
            raise ValueError('unsupported function signature for browser build')
        self.code=bytearray()
        self.locals={}
        for p in params:self.local(p,p.t)
        self.block(body)
        self.emit(11)
        decls=[bytes([1,t]) for i,t in self.locals.values() if i>=len(params)]
        return sized(vec(decls)+self.code)

    def binary(self):
        # Imported functions precede local functions. Discover all imports first.
        for fn in self.funcs.values():self.function(*fn)
        codes=[self.function(*fn) for fn in self.funcs.values()]
        types=[sig for _,sig in self.host.values()]
        imports=[string('namak')+string(n)+b'\0'+leb(i) for n,(i,_) in self.host.items()]
        exports=[]
        funcs=[]
        for name,(params,result,_) in self.funcs.items():
            exports.append(string(name)+b'\0'+leb(len(types)))
            funcs.append(leb(len(types)))
            types.append(signature([p.t for p in params],result))
        return (b'\0asm\x01\0\0\0'+section(1,types)+section(2,imports)+section(3,funcs)
                +section(7,exports)+section(10,codes))

def build(funcs,out,template,title="Namak"):
    module=Module(funcs)
    wasm=module.binary()
    shell=template.read_text(encoding='utf8') if template else DEFAULT
    if '</body>' not in shell:raise ValueError('template needs </body>')
    host=Path(__file__).with_name('web.js').read_text(encoding='utf8')
    if getattr(funcs,'ui',False):
        if template:raise ValueError('ui_* programs supply their own layout')
        base=Path(__file__).with_name('ui')
        shell=(base/'view.html').read_text(encoding='utf8').replace('__TITLE__',escape(title))
        host=host.replace('  const bytes=Uint8Array', (base/'view.js').read_text(encoding='utf8')+'  const bytes=Uint8Array')
    literals=json.dumps(list(module.pool)).replace('<','\\u003c')
    script=host.replace('__BINARY__',base64.b64encode(wasm).decode()).replace('__LITERALS__',literals)
    head,tail=shell.rsplit('</body>',1)
    html=head+'<script>\n'+script+'\n</script></body>'+tail
    out.mkdir(parents=True,exist_ok=False)
    (out/'app.wasm').write_bytes(wasm)
    (out/'index.html').write_text(html,encoding='utf8')
