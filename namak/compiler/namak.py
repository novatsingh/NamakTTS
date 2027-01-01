#!/usr/bin/env python3
"""NAMAK prototype. Standard-library front end, interpreter and C11 emitter."""
import streams, profiles, apps
import math
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from dataclasses import dataclass
from pathlib import Path

NAME, VERSION = "Namak", "0.31.0"
MASK = (1 << 64) - 1
U, B, D = "u64", "bool", "bytes"
OPS = {"||":1, "&&":2, "|":3, "^":4, "&":5, "==":6, "!=":6,
       "<":7,"<=":7,">":7,">=":7,"+":8,"-":8,"*":9,"/":9,"%":9}
BUILTINS = {"len":((D,), U), "read":((U,), D), "number":((U,), U),
            "slice":((D,U,U), D), "min":((U,U), U), "max":((U,U), U)}
F,S,A = "f64","str","array"
BUILTINS.update({"float":((U,),F),"array":((U,U),A),"starts_with":((S,S),B)})
BUILTINS["read_view"]=((U,U,U),D)
BUILTINS["parse_f64"]=((D,),F)
BUILTINS["column_stats"]=((D,U,U,U),A)
BUILTINS.update(dict(bits64=((F,),U),real64=((U,),F),sqrt64=((F,),F),
    textview=((S,),D),span=((D,U,U),D),pair=((U,U),U),mark=((),U),first=((U,),U),second=((U,),U)))
FA,BB="farray","bytebuf"
BUILTINS.update(dict(farray=((U,F),FA),bytebuf=((U,U),BB),load16le=((D,U),U),load24le=((D,U),U)))
CHECKED={'+':'checked_add','-':'checked_sub','*':'checked_mul'}
WRAPPING={'wrapping_'+fn[8:]:op for op,fn in CHECKED.items()}
ARITH=set(CHECKED.values())|set(WRAPPING)
BUILTINS.update({name:((U,U),U) for name in ARITH})

class Program(dict):
    def __init__(self):
        super().__init__()
        self.records={}
        self.hosted=False
RESERVED = set("struct str f64 fn let var return if else for while in print true false main count u64 bool bytes".split()) | set(BUILTINS)
# Preserve previously valid field, variable and helper names.
EXTENSIONS=set("span pair mark first second textview bits64 real64 sqrt64 load16le load24le".split())
RESERVED-=EXTENSIONS|ARITH
LEX = re.compile(r'\s+|//[^\n]*|"(?:[^"\\\n]|\\.)*"|[a-zA-Z_]\w*|0[xX][0-9a-fA-F]+|[0-9]+\.[0-9]+|[0-9]+|=>|->|\.\.|==|!=|<=|>=|&&|\|\||[.(){}\[\];,:=+*/%<>!&|^-]',re.ASCII)

class Error(Exception): pass

@dataclass(eq=False)
class Node:
    op: str
    a: tuple
    t: str
    line: int
    col: int
    def fail(self, message):
        raise Error(f"{self.line}:{self.col}: {message}")

def lex(s):
    p = 0
    line = col = 1
    while p < len(s):
        m = LEX.match(s,p)
        if not m: raise Error(f"{line}:{col}: unexpected character {s[p]!r}")
        v = m[0]
        if not v.isspace() and not v.startswith('//'): yield (v,line,col)
        p = m.end()
        if '\n' in v:
            line += v.count('\n')
            col = len(v.rsplit('\n',1)[1])+1
        else: col += len(v)
    yield ('<end>',line,col)

class Parser:
    def __init__(self, s, checked=False):
        self.checked=checked
        self.it = lex(s)
        self.tok = next(self.it)
        self.env, self.funcs = {}, Program()
        self.uid = 0
    def error(self, msg):
        _,l,c = self.tok
        raise Error(f"{l}:{c}: {msg}")
    def take(self, expected=None):
        v = self.tok[0]
        if expected is not None and expected!=v: self.error(f"expected {expected!r}, got {v!r}")
        if v=='<end>': self.error('unexpected end of program')
        self.tok = next(self.it)
        return v
    def eat(self,v):
        if self.tok[0]!=v: return False
        self.take()
        return True
    def name(self):
        v = self.tok[0]
        if not re.fullmatch('[a-zA-Z_][a-zA-Z0-9_]*',v) or v in RESERVED:
            self.error('expected a non-reserved identifier')
        return self.take()
    def bind(self,name,t,mutable=False):
        if name in self.env: self.error(f"duplicate binding {name}")
        self.uid+=1
        x=Node('id',(self.uid,name,mutable),t,*self.tok[1:])
        self.env[name]=x
        return x
    @staticmethod
    def need(x,t):
        if x.t!=t: x.fail(f"expected {t}, got {x.t}")
        return x
    def application(self,name,pos):
        self.funcs.hosted=True
        if name in apps.UI:self.funcs.ui=True
        if name in apps.WEB:self.funcs.browser=True
        types,result=apps.SIG[name]
        args=[]
        for i,tp in enumerate(types):
            if i:self.take(',')
            if tp=='handler':
                handler=self.name()
                params,ret,_=self.funcs.get(handler,([],None,None))
                if [p.t for p in params]!=[S] or ret!=S:
                    self.error('define callback fn name(value: str) -> str before use')
                args.append(Node('lit',(handler.encode(),),S,*pos))
            else:args.append(self.need(self.expr(),tp))
        self.take(')')
        return Node('app',(name,*args),result,*pos)
    def expr(self,prec=1):
        pos=self.tok[1:]
        v=self.take()
        def node(op,a,t):return Node(op,a,t,*pos)
        if v=='(':
            x=self.expr()
            self.take(')')
        elif v=='!': x=node('!',(self.need(self.expr(10),B),),B)
        elif v in ('true','false'): x=node('lit',(v=='true',),B)
        elif v.startswith('"'):
            try: value=json.loads(v).encode('utf-8')
            except (ValueError,UnicodeError): self.error("invalid UTF-8 literal")
            x=node('lit',(value,),S)
        elif v=='-':
            x=node('neg',(self.need(self.expr(10),F),),F)
        elif v[0].isdigit() and '.' in v:
            val=float(v)
            if not math.isfinite(val):self.error('invalid f64 literal')
            x=node('lit',(val,),F)
        elif v[0].isdigit():
            try: n=int(v,16 if v.lower().startswith('0x') else 10)
            except ValueError: self.error("invalid integer")
            if n>MASK: self.error('integer outside u64 range')
            x=node('lit',(n,),U)
        elif self.eat('('):
            if v in apps.SIG and v not in self.funcs and v not in self.funcs.records:
                x=self.application(v,pos)
                if x.t is None:self.error(v+' is a statement')
            elif v=='len':
                target=self.expr()
                if target.t not in (A,D,S,FA,BB):self.error('len requires bytes, array or str')
                self.take(')')
                x=node('call',('len',target),U)
            elif v=='count':
                data=self.need(self.expr(),D)
                self.take(',')
                binder=self.name()
                self.take('=>')
                item=self.bind(binder,U)
                pred=self.need(self.expr(),B)
                del self.env[binder]
                self.take(')')
                x=node('count',(data,item,pred),U)
            else:
                if v in BUILTINS and v not in self.funcs and v not in self.funcs.records: ts,t=BUILTINS[v]
                elif v in self.funcs.records:
                    ts,t=list(self.funcs.records[v].values()),v
                elif v in self.funcs and v!='main':
                    args,t,_=self.funcs[v]
                    ts=[p.t for p in args]
                else:
                    import difflib
                    near=difflib.get_close_matches(v,sorted(set(BUILTINS)|set(self.funcs)),n=1)
                    self.error(f"unknown function {v}, "+(f"did you mean {near[0]}?" if near else "define helpers before use"))
                xs=[]
                for j,tp in enumerate(ts):
                    if j: self.take(',')
                    xs.append(self.need(self.expr(),tp))
                self.take(')')
                if v in ARITH and v not in self.funcs and v not in self.funcs.records:
                    x=node(WRAPPING.get(v,v),tuple(xs),U)
                else:
                    x=node('call',(v,*xs),t)
        elif v in self.env: x=self.env[v]
        else: self.error(f"unknown name or expression {v!r}")
        while True:
            if self.eat('.'):
                key=self.name()
                fields=self.funcs.records.get(x.t,{})
                if key not in fields:self.error(f"no field {key} on {x.t}")
                x=node('field',(x,key),fields[key])
                continue
            if self.eat('['):
                i=self.need(self.expr(),U)
                self.take(']')
                if x.t not in (A,D,FA,BB):self.error('index requires array or bytes')
                x=node('at',(x,i),F if x.t==FA else U)
                continue
            op=self.tok[0]
            if OPS.get(op,0)<prec: break
            op_pos=self.tok[1:]
            self.take()
            r=self.expr(OPS[op]+1)
            t=B if op in ('&&','||') else U
            if op=='+' and x.t==S:
                t=S
                self.funcs.hosted=True
            if op in ('==','!=') and x.t in (B,S): t=x.t
            if op in ('+','-','*','/','==','!=','<','>','<=','>=') and x.t==F:t=F
            self.need(x,t)
            self.need(r,t)
            if self.checked and t==U and op in CHECKED:
                x=Node(CHECKED[op],(x,r),U,*op_pos)
                continue
            x=node(op,(x,r),B if op in ('<','>','<=','>=','==','!=','&&','||') else t)
        return x
    def block(self,ret=None,loop=None):
        self.take('{')
        saved=self.env.copy()
        if loop: self.env[loop.a[1]]=loop
        body=[]
        while self.tok[0] not in ('}','return'):
            pos=self.tok[1:]
            op=self.take()
            if op=='move' and op not in self.env and self.tok[0]!='(':
                # An ownership transfer is a lexical rename of the same typed
                # allocation. No runtime alias, extra allocation or copy.
                old=self.name()
                owner=self.env.get(old)
                if not any(s.op=='let' and s.a[0] is owner and owner.t in (A,FA,BB)
                           and s.a[1].op=='call' for s in body):
                    self.error('move requires an array owner in the current block')
                if any(s.op=='let' and s.a[1] is owner for s in body):
                    self.error('cannot move an aliased owner')
                self.take('as')
                new=self.name()
                if new in self.env:self.error('move destination is already bound')
                self.take(';')
                self.env[new]=self.env.pop(old)
                continue
            if op in ('let','var'):
                n=self.name()
                self.take('=')
                value=self.expr()
                if value.t in (A,FA,BB) and op=='var':self.error("use let for array handles, elements are mutable")
                args=(self.bind(n,value.t,op=='var'),value)
            elif op=='print':
                self.take('(')
                value=self.expr()
                if value.t not in (U,B,S,F):self.error('print expects a scalar or string')
                args=(value,)
                self.take(')')
            elif op in ('if','while'):
                cond=self.need(self.expr(),B)
                then=self.block()
                other=self.block() if op=='if' and self.eat('else') else []
                args=(cond,then,other)
            elif op=='for':
                name=self.name()
                self.take('in')
                lo=self.expr()
                if self.eat('..'):
                    self.need(lo,U)
                    hi=self.need(self.expr(),U)
                else:
                    hi=None
                    if lo.t not in (D,A,FA,BB):self.error('expected bytes or array')
                item=self.bind(name,F if lo.t==FA else U)
                del self.env[name]
                args=(item,lo,hi,self.block(loop=item))
            elif op in ('borrow','borrow_mut') and op not in self.env:
                self.take('(')
                owner=self.env.get(self.take())
                self.take(',')
                alias=self.name()
                region=()
                if self.eat(','):
                    begin=self.need(self.expr(),U)
                    self.take(',')
                    count=self.need(self.expr(),U)
                    region=(begin,count)
                self.take(')')
                if not any(x.op=='let' and x.a[0] is owner and x.a[1].op=='call' and x.a[1].a[0] in ('array',FA,BB) for x in body):
                    self.error('borrow requires an array declared in this block')
                if any(x.op=='let' and x.a[1] is owner for x in body):self.error('owner already aliased')
                view=self.bind(alias,owner.t)
                del self.env[alias]
                inner=self.block(loop=view)
                def safe(x):
                    if x is owner or x is view:return False
                    if isinstance(x,(list,tuple)):return all(safe(v) for v in x)
                    if not isinstance(x,Node):return True
                    if op=='borrow_mut' and x.op=='store' and x.a[0] is view:return safe(x.a[1:])
                    if x.op=='at' and x.a[0] is view:return safe(x.a[1])
                    if x.op=='call' and x.a==('len',view):return True
                    if x.op=='for' and x.a[1] is view and x.a[2] is None:return safe(x.a[3])
                    return safe(x.a)
                if not safe(inner):self.error('invalid access or escape during array borrow')
                args=(owner,view,inner,*region)
            elif op=='json' and op not in self.env:
                self.take('(')
                obj=self.expr()
                self.take(')')
                if obj.t not in self.funcs.records:self.error('json expects a struct')
                args=(obj,)
            elif op=='range_report' and op not in self.env:
                self.take('(')
                f=self.need(self.expr(),U)
                self.take(',')
                lo=self.need(self.expr(),U)
                self.take(',')
                hi=self.need(self.expr(),U)
                self.take(')')
                args=(f,lo,hi)
            elif op=='lookup' and op not in self.env:
                self.take('(')
                f=self.need(self.expr(),U)
                self.take(',')
                key=self.need(self.expr(),U)
                self.take(')')
                args=(f,key)
            elif op=='drop' and op not in self.env:
                self.take('(')
                key=self.take()
                ident=self.env.get(key)
                self.take(')')
                owners=[s for s in body if s.op=='let' and s.a[0] is ident and s.a[1].op=='call' and s.a[1].a[0] in ('array',FA,BB)]
                if not owners:self.error("drop requires this block's array owner")
                if any(s.op=='let' and s.a[1] is ident for s in body):self.error('array has a live alias')
                del self.env[key]
                args=(ident,)
            elif op in ('write','write_bytes','rewind','print_real') and op not in self.env:
                self.take('(')
                val=self.expr()
                if op=='write' and val.t not in (S,U):self.error('write expects str or u64')
                if op=='write_bytes' and val.t!=BB:self.need(val,A)
                if op=='rewind':self.need(val,U)
                args=(val,)
                if op=='print_real':
                    self.need(val,F);self.take(',');args=(val,self.need(self.expr(),U))
                self.take(')')
            elif op=='print_fixed' and op not in self.env:
                self.take('(')
                value=self.need(self.expr(),U)
                self.take(',')
                scale=self.need(self.expr(),U)
                self.take(')')
                args=(value,scale)
            elif op=='archive' and op not in self.env:
                self.take('(')
                data=self.need(self.expr(),D)
                self.take(',')
                dest=self.need(self.expr(),U)
                self.take(')')
                args=(data,dest)
            elif op in ('http','serve','async_http') and op not in self.env:
                self.take('(')
                handler=self.name()
                if handler not in self.funcs:self.error("define handler before serve")
                params,t,_=self.funcs[handler]
                if [p.t for p in params]!=[D] or t!=U:self.error('expected a handler (bytes) -> u64')
                self.take(',')
                port=self.need(self.expr(),U)
                self.take(',')
                limit=self.need(self.expr(),U)
                self.take(')')
                if op=='async_http':
                    visited=set()
                    def check(x):
                        if isinstance(x,(tuple,list)):
                            for y in x:check(y)
                        if not isinstance(x,Node):return
                        if x.t in (A,FA,BB) or x.op in ('serve','archive','lookup','range_report','print_fixed','text','json','print','write','rewind','print_real','write_bytes'):
                            self.error('async callback may only use local scalars and input slices')
                        if x.op=='call':
                            name=x.a[0]
                            if name in ('read','number','read_view','pair','mark','first','second'):self.error('async handler cannot access program arguments')
                            if name in self.funcs and name not in visited:
                                visited.add(name);check(self.funcs[name][2])
                        check(x.a)
                    check(self.funcs[handler][2])
                args=(handler,port,limit,op!='serve',op=='async_http')
                op='serve'
            elif op in apps.SIG and op not in self.env and op not in self.funcs and self.tok[0]=='(':
                self.take('(')
                args=(self.application(op,pos),)
                op='invoke'
            elif op in self.env:
                lhs=self.env[op]
                if self.eat('['):
                    if lhs.t not in (FA,BB):self.need(lhs,A)
                    idx=self.need(self.expr(),U)
                    self.take(']')
                    self.take('=')
                    args=(lhs,idx,self.need(self.expr(),F if lhs.t==FA else U))
                    op='store'
                else:
                    if not lhs.a[2]:self.error(f'{op} is immutable')
                    self.take('=')
                    args=(lhs,self.need(self.expr(),lhs.t))
                    op='set'
            else:self.error(f"unexpected statement {op!r}")
            if op not in ('if','while','for','borrow','borrow_mut'):self.take(';')
            body.append(Node(op,args,'void',*pos))
        if ret:
            pos=self.tok[1:]
            self.take('return')
            body.append(Node('return',(self.need(self.expr(),ret),),'void',*pos))
            self.take(';')
        self.take('}')
        self.env=saved
        return body
    def parse(self):
        while self.tok[0]!='<end>':
            if self.eat('struct'):
                name=self.name()
                if name in self.funcs or name in self.funcs.records:self.error('duplicate type or function')
                self.take('{')
                fields={}
                while True:
                    key=self.name()
                    if key in fields:self.error('duplicate field')
                    self.take(':')
                    if self.tok[0] not in (B,U,F,S):self.error('field requires scalar or str')
                    fields[key]=self.take()
                    if not self.eat(','):break
                self.take('}')
                self.funcs.records[name]=fields
                continue
            self.take('fn')
            name='main' if self.eat('main') else self.name()
            if name in self.funcs or name in self.funcs.records:self.error(f'duplicate function {name}')
            self.take('(')
            args=[]
            self.env={}
            if self.tok[0]!=')':
                while True:
                    p=self.name()
                    self.take(':')
                    if self.tok[0] not in (B,D,U,A,FA,BB,F,S,apps.J,*self.funcs.records):self.error('invalid parameter type')
                    if self.tok[0]==apps.J:self.funcs.hosted=True
                    args.append(self.bind(p,self.take()))
                    if not self.eat(','):break
            self.take(')')
            if name=='main':
                if args:self.error('main takes no parameters')
                ret=None
            else:
                self.take('->')
                if self.tok[0] not in (B,U,S,F,apps.J,*self.funcs.records):self.error('expected scalar, string or struct result')
                ret=self.take()
            if ret:self.funcs[name]=(args,ret,[])
            body=self.block(ret)
            def walk(v):
                if isinstance(v,Node):
                    yield v
                    yield from walk(v.a)
                if isinstance(v,(tuple,list)):
                    for w in v:yield from walk(w)
            if any(z.op=='call' and z.a[0]==name for z in walk(body)):
                if any((z.t in (A,FA,BB) and z.op=='call') or z.op=='serve' for z in walk(body)):
                    self.error('recursive functions cannot allocate arrays or use services')
            self.funcs[name]=(args,ret,body)
        if 'main' not in self.funcs:self.error('missing fn main()')
        return self.funcs

class Interpreter:
    def __init__(self,funcs,argv):
        self.funcs,self.argv,self.files=funcs,argv,{}
        self.pairs=[];self.epoch=0
    def eval(self,x,env):
        op,a=x.op,x.a
        ev=lambda n:self.eval(n,env)
        if op=='app':
            values=[ev(j) for j in a[1:]]
            try:return apps.call(self,a[0],values)
            except (TypeError,ValueError,OverflowError,OSError,RecursionError) as e:x.fail(f'{a[0]}: {e}')
        if op=='lit':return a[0]
        if op=='id':return env[x]
        if op=='!':return not ev(a[0])
        if op=='neg':return -ev(a[0])
        if op=='field':return ev(a[0])[a[1]]
        if op=='at':
            data,i=map(ev,a)
            if i>=len(data):x.fail('index out of range')
            return data[i]
        if op=='count':
            data,item,pred=a
            total=0
            for v in ev(data):
                env[item]=v
                total+=ev(pred)
            return total
        if op=='call':
            name=a[0]
            vs=[ev(j) for j in a[1:]]
            if name in ('read','number','read_view'):
                i=vs[0]
                if i>=len(self.argv):x.fail('missing argument')
                s=self.argv[i]
                if name=='number':
                    if not re.fullmatch('[0-9]+',s):x.fail('invalid number')
                    v=int(s.lstrip('0') or '0') if len(s.lstrip('0'))<=20 else MASK+1
                    if v>MASK:x.fail('number out of range')
                    return v
                if i not in self.files:self.files[i]=Path(s).read_bytes()
                if name=='read_view':
                    data=self.files[i]
                    if vs[1]>len(data) or vs[2]>len(data)-vs[1]:x.fail('view out of range')
                    return memoryview(data)[vs[1]:vs[1]+vs[2]]
                return self.files[i]
            if name in self.funcs.records:return dict(zip(self.funcs.records[name],vs))
            if name in EXTENSIONS and name in self.funcs:
                ps,_,body=self.funcs[name]
                return self.execute(body,dict(zip(ps,vs)))
            if name=='textview':return memoryview(vs[0])
            if name in ('load16le','load24le'):
                data,offset=vs
                size=2 if name=='load16le' else 3
                if offset+size>len(data):x.fail("invalid byte span")
                return int.from_bytes(data[offset:offset+size],'little')
            if name in (FA,BB):
                n,v=vs
                if n>(33554432 if name==FA else 268435456) or (name==BB and v>255):x.fail("invalid array")
                return [v]*n if name==FA else bytearray([v])*n
            if name=='span':
                d,s,n=vs
                if s+n>len(d):x.fail("invalid byte span")
                return memoryview(d)[s:s+n]
            if name in ('bits64','real64'):
                import struct
                v=struct.unpack('=Q' if name=='bits64' else '=d',struct.pack('=d' if name=='bits64' else '=Q',vs[0]))[0]
                if not math.isfinite(v if name=='real64' else vs[0]):x.fail('nonfinite real')
                return v
            if name=='sqrt64':
                if not vs[0]>=0:x.fail('sqrt domain')
                return math.sqrt(vs[0])
            if name=='mark':return len(self.pairs)
            if name=='pair':
                if len(self.pairs)>=16777216 or self.epoch>=2**40-1:x.fail('pair limit exceeded')
                self.epoch+=1
                key=(self.epoch<<24)|len(self.pairs)
                self.pairs.append((key,*vs));return key
            if name in ('first','second'):
                i=vs[0]&0xffffff
                if i>=len(self.pairs) or self.pairs[i][0]!=vs[0]:x.fail('invalid or expired pair')
                return self.pairs[i][1 if name=='first' else 2]
            if name=='column_stats':return decimal_stats(*vs)
            if name=='array':
                if vs[0]>33554432:x.fail("array too large")
                return [vs[1]]*vs[0]
            if name=='parse_f64':
                raw=bytes(vs[0])
                if not 0<len(raw)<=1024 or not re.fullmatch(rb'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?',raw):x.fail('invalid decimal')
                result=float(raw)
                if not math.isfinite(result):x.fail('decimal outside f64 range')
                return result
            if name=='float':return float(vs[0])
            if name=='starts_with':return vs[0].startswith(vs[1])
            if name=='len':return len(vs[0])
            if name=='min':return min(vs)
            if name=='max':return max(vs)
            if name=='slice':
                d,l,r=vs
                if not l<=r<=len(d):x.fail('slice out of range')
                return memoryview(d)[l:r]
            ps,_,body=self.funcs[name]
            return self.execute(body,dict(zip(ps,vs)))
        l=ev(a[0])
        if op=='&&':return l and ev(a[1])
        if op=='||':return l or ev(a[1])
        r=ev(a[1])
        if op in ('%','/') and r==0:x.fail('division by zero')
        if x.t==F:
            result=l+r if op=='+' else l-r if op=='-' else l*r if op=='*' else l/r
            if not math.isfinite(result):x.fail('nonfinite result')
            return result
        if op in CHECKED.values():
            v=l+r if op=='checked_add' else l-r if op=='checked_sub' else l*r
            if not 0<=v<=MASK:x.fail(op+': u64 overflow')
            return v
        if op=='+' and x.t==S:return l+r
        if op=='+':return (l+r)&MASK
        if op=='-':return (l-r)&MASK
        if op=='*':return (l*r)&MASK
        if op=='/':return l//r
        if op=='%':return l%r
        if op=='&':return l&r
        if op=='|':return l|r
        if op=='^':return l^r
        if op=='==':return l==r
        if op=='!=':return l!=r
        if op=='<':return l<r
        if op=='<=':return l<=r
        if op=='>':return l>r
        if op=='>=':return l>=r
        raise AssertionError(op)
    def execute(self,body,env):
        ev=lambda n:self.eval(n,env)
        for s in body:
            op,a=s.op,s.a
            if op=='invoke':ev(a[0])
            if op in ('let','var','set'):env[a[0]]=ev(a[1])
            if op=='store':
                arr,i,v=map(ev,a)
                if i>=len(arr):s.fail('index out of range')
                if a[0].t==BB and v>255:s.fail("invalid byte")
                arr[i]=v
            if op=='write':
                v=ev(a[0]);print(v.decode() if a[0].t==S else v,end='')
            if op=='write_bytes':
                sys.stdout.flush();sys.stdout.buffer.write(bytes(ev(a[0])))
            if op=='print_real':
                v,k=map(ev,a)
                if k>18:s.fail('invalid precision')
                print(format(v,f'.{k}f'))
            if op=='rewind':
                m=ev(a[0])
                if m>len(self.pairs):s.fail('invalid pair mark')
                del self.pairs[m:]
            if op=='print':
                v=ev(a[0])
                print(v.decode() if a[0].t==S else format(v,'.17g') if a[0].t==F else str(v).lower())
            if op=='if':self.execute(a[1] if ev(a[0]) else a[2],env)
            if op=='while':
                while ev(a[0]):self.execute(a[1],env)
            if op=='for':
                item,l,h,inner=a
                for v in (range(ev(l),ev(h)) if h else ev(l)):
                    env[item]=v
                    self.execute(inner,env)
            if op=='print_fixed':
                value,places=map(ev,a)
                if places>18:s.fail('invalid decimal places')
                unit=10**places
                print(str(value) if not places else f'{value//unit}.{value%unit:0{places}d}')
            if op in ('borrow','borrow_mut'):
                original=env[a[0]]
                if len(a)==5:
                    begin,count=map(ev,a[3:])
                    if begin>len(original) or count>len(original)-begin:s.fail('borrow out of range')
                    env[a[1]]=original[begin:begin+count]
                else:env[a[1]]=original
                self.execute(a[2],env)
                if len(a)==5 and op=='borrow_mut':original[begin:begin+count]=env[a[1]]
                del env[a[1]]
            if op=='json':
                fields=ev(a[0])
                def encode(x):
                    if isinstance(x,float):return format(x,'.17g')
                    if isinstance(x,bytes):
                        return '"'+''.join(('\\u%04x'%ord(ch)) if ord(ch)<32 else '\\'+ch if ch in ('"','\\') else ch for ch in x.decode('utf8'))+'"'
                    return json.dumps(x)
                print('{'+','.join(json.dumps(k)+':'+encode(v) for k,v in fields.items())+'}')
            if op in ('lookup','range_report'):s.fail('lookup requires a Linux native build')
            if op=='drop':del env[a[0]]
            if op=='archive':s.fail('archive requires a Linux native build')
            if op=='serve':s.fail('serve needs a Linux native build')
            if op=='return':return ev(a[0])
    def run(self):
        try:self.execute(self.funcs['main'][2],{})
        finally:
            if hasattr(self,'services'):self.services.close()

RUNTIME='' if hasattr(__loader__,'archive') else ''.join(Path(__file__).with_name(f).read_text(encoding='utf8') for f in ['runtime.h','fast.h','advanced.h','kernels.h','streams.h','release17.h','release18.h'])
def ct(t):return {U:'U',D:'D',B:'bool',F:'double',S:'D',A:'Array',FA:'FArray',BB:'ByteBuf',None:'void'}.get(t,'type_'+str(t))
def sym(x):return 'local'+str(x.a[0])

sys.path.insert(0,str(Path(__file__).resolve().parent))
import optimizer, passes, planner, regions, flow, scalarssa
class Emitter:
    def __init__(self,funcs,opt=True):
        self.ieee=False
        self.funcs,self.opt=funcs,opt
        self.unit_counts=set()
        self.lines=[RUNTIME]
        self.helpers=[]
        self.fixed={}
        self.bits=set()
        self.allocs={}
        self.stack=0
        self.cached=None
        self.needs_network=False
        self.storage=False
        self.narrow={}
        self.ir=[]
        self.notes=[]
        self.lengths={}
        self.bounded={}
        self.uid=self.level=0
    def write(self,s):self.lines.append('    '*self.level+s)
    def fresh(self):
        self.uid+=1
        return 'tmp'+str(self.uid)
    def local(self,t,rhs):
        n=self.fresh()
        self.write(f'{ct(t)} {n} = {rhs};')
        return n
    def begin(self,s):
        self.write(s+' {')
        self.level+=1
    def end(self):
        self.level-=1
        self.write('}')
    def byte_weights(self,fold):
        # Evaluate only closed, total byte expressions. A trap at any reachable
        # point in the domain keeps the checked source loop intact.
        budget=[128]
        def closed(x):
            budget[0]-=1
            if budget[0]<0 or x.t not in (U,B):return False
            if x.op=='id':return x is fold.item
            if x.op=='lit':return True
            return (x.op in OPS or x.op=='!') and all(map(closed,x.a))
        if not closed(fold.value) or (fold.guard and not closed(fold.guard)):return
        vm=Interpreter(self.funcs,[])
        try:
            weights=[]
            for i in range(256):
                env={fold.item:i}
                w=vm.eval(fold.value,env) if not fold.guard or vm.eval(fold.guard,env) else 0
                if not 0<=w<=65535:return
                weights.append(w)
        except Error:return
        return tuple(weights)
    def static_range(self,item,pred):
        # No I/O, arrays, loops, mutable state or unknown arguments may run at compile time.
        budget=[256]
        def pure(x,scope):
            budget[0]-=1
            if budget[0]<0:return False
            if x.op=='id':return x in scope
            if x.t not in (U,B):return False
            if x.op=='lit':return True
            if x.op=='call':
                name,*xs=x.a
                if not all(pure(z,scope) for z in xs):return False
                if name in ('min','max'):return True
                if name not in self.funcs:return False
                ps,_,body=self.funcs[name]
                return len(body)==1 and body[0].op=='return' and pure(body[0].a[0],set(ps))
            return (x.op in OPS or x.op=='!') and all(pure(z,scope) for z in x.a)
        if not pure(pred,{item}):return None
        vm=Interpreter(self.funcs,[])
        try:vals=[v for v in range(256) if vm.eval(pred,{item:v})]
        except Error:return None
        if not vals:return (256,255)
        if len(vals)==vals[-1]-vals[0]+1:return vals[0],vals[-1]
        return bytes(int(i in vals) for i in range(256))
    def expr(self,x):
        op,a=x.op,x.a
        if op=='id':return sym(x)
        if self.opt and op=='+' and (v:=planner.packed(self,x,sym)):return v
        if op=='field':return self.local(x.t,self.expr(a[0])+'.member_'+a[1])
        if op=='neg':return self.local(F,'-'+self.expr(a[0]))
        if op=='lit' and x.t==F:return repr(a[0])
        if op=='lit' and x.t==S:
            lit=''.join(chr(92)+'%03o'%c for c in a[0])
            return self.local(S,f'(D){{(const unsigned char*)"{lit}",{len(a[0])}}}')
        if op=='lit':return str(a[0]).lower() if x.t==B else f'UINT64_C({a[0]})'
        if op=='count':
            data,item,pred=a
            d=self.expr(data)
            if self.opt:
                pair=self.static_range(item,pred)
                if isinstance(pair,bytes):
                    table=self.fresh()
                    self.write('static const unsigned char '+table+'[256]={'+','.join(map(str,pair))+'};')
                    self.notes.append(f'line {x.line}: compiled noncontiguous predicate to exact byte table')
                    return self.local(U,f'lookup_count({d},{table})')
                if pair:
                    lo,hi=pair
                    self.notes.append(f'line {x.line}: enumerated all 256 byte values, accepted interval [{lo}, {hi}]')
                    return self.local(U,f'interval({d},{lo},{hi})')
                if pred.op=='>=' and pred.a[0] is item and pred.a[1].op=='id' and pred.a[1] is not item:
                    self.notes.append(f'line {x.line}: runtime unsigned threshold scan')
                    return self.local(U,f'interval({d},{sym(pred.a[1])},255)')
            self.notes.append(f'line {x.line}: evaluate predicate in input order')
            result=self.local(U,'0')
            i=self.fresh()
            self.begin(f'for(U {i}=0;{i}<{d}.n;{i}++)')
            self.write(f'U {sym(item)}={d}.p[{i}];')
            self.write(f'{result} += {self.expr(pred)};')
            self.end()
            return result
        if op=='call':
            name=a[0]
            vs=[self.expr(k) for k in a[1:]]
            if name in self.funcs.records:
                args=['.member_'+k+'='+v for k,v in zip(self.funcs.records[name],vs)]
                return self.local(name,'('+ct(name)+'){'+','.join(args)+'}')
            if name=='column_stats':
                slot=self.fresh()
                self.write('static Array '+slot+';')
                self.notes.append(f'line {x.line}: split independent records at newline boundaries')
                return self.local(A,'column_stats(&'+slot+','+','.join(vs)+')')
            if name=='array':
                slot=self.fresh()
                self.write('static Array '+slot+';')
                self.notes.append(f'line {x.line}: reuse array capacity per allocation site')
                return self.local(A,f'make_array(&{slot},{vs[0]},{vs[1]})')
            if name in (FA,BB):
                slot=self.fresh()
                self.write(f'static {ct(name)} {slot};')
                return self.local(name,f'new_{name}(&{slot},{vs[0]},{vs[1]})')
            if self.ieee and name=='sqrt64' and name not in self.funcs:
                return self.local(F,f'sqrt({vs[0]})')
            if name=='float':return self.local(F,'(double)'+vs[0])
            if name=='starts_with':return self.local(B,'starts('+','.join(vs)+')')
            if name=='len':return self.local(U,vs[0]+'.n')
            if name in EXTENSIONS and name not in self.funcs:
                return self.local(x.t,f"namak17_{name}({','.join(vs)})")
            fn={'min':'least' ,'max':'most','read':'input','number':'num','slice':'sub'}.get(name,'fn_'+name)
            return self.local(x.t,f"{fn}({','.join(vs)})")
        l=self.expr(a[0])
        if op=='!':return self.local(B,'!'+l)
        if op in ('&&','||'):
            v=self.local(B,l)
            self.begin('if('+('!' if op=='||' else '')+v+')')
            self.write(f'{v} = {self.expr(a[1])};')
            self.end()
            return v
        r=self.expr(a[1])
        if op=='checked_add' and x in self.unit_counts:
            self.notes.append(f'line {x.line}: proven bounded counter increment')
            return self.local(U,f'{l} + {r}')
        if op in CHECKED.values():
            return self.local(U,f'namak_{op}({l},{r})')
        if op=='at':
            if profiles.proven(self,a[0],a[1]):
                self.notes.append(f'line {x.line}: proven read index')
                return self.local(x.t,f'{l}.p[{r}]')
            fn='fa_read' if a[0].t==FA else 'bb_read' if a[0].t==BB else 'fget' if a[0] in self.bits else 'nget'+str(self.narrow[a[0]]) if a[0] in self.narrow else 'getval' if a[0].t==A else 'at'
            return self.local(x.t,f'{fn}({l},{r})')
        if a[0].t==S:return self.local(B,('!' if op=='!=' else '')+f'equal({l},{r})')
        if x.t==F:
            if self.ieee:return self.local(F,f'({l} {op} {r})')
            if op=='/':r=f'nonzero({r})'
            return self.local(F,f'finite_result({l} {op} {r})')
        if op in ('/','%'):r=f'divsafe({r})'
        return self.local(x.t,f'{l} {op} {r}')
    def batch(self,item,body):
        if len(body)!=1 or body[0].op!='print':return
        v=body[0].a[0]
        if v.op!='count':return
        data,byte,pred=v.a
        if data.op=='id' and pred.op=='>=' and pred.a==(byte,item):return data
    def skip_fields(self,cond,inner):
        # Count delimiter hits until a literal goal, respecting an existing cursor.
        if cond.op!='&&' or len(inner)!=2:return None
        left,right=cond.a
        hit,step=inner
        if left.op!='<' or right.op!='<' or hit.op!='if' or step.op!='set':return None
        i,n=left.a
        col,goal=right.a
        eq,then,other=hit.a
        if i is col or goal.op!='lit' or eq.op!='==' or len(then)!=1 or other:return None
        elem,c=eq.a
        if elem.op!='at' or c.op!='lit' or elem.a[1] is not i:return None
        d=elem.a[0]
        if d.t!=D or self.lengths.get(n) is not d:return None
        for stmt,ident in [(step,i),(then[0],col)]:
            if stmt.op!='set' or stmt.a[0] is not ident:return None
            expr=stmt.a[1]
            if expr.op!='+' or expr.a[0] is not ident or expr.a[1].op!='lit' or expr.a[1].a!=(1,):return None
        if self.cached and self.cached[0] is d:
            return f'cached_fields({sym(d)},&{sym(i)},&{sym(col)},{self.expr(goal)},{self.expr(c)},{self.cached[1]},&window,&found);'
        return f'fields({sym(d)},&{sym(i)},&{sym(col)},{self.expr(goal)},{self.expr(c)});'
    def seek(self,cond,inner):
        # Match the exact unit-increment scan and its immutable, full-length bound.
        if cond.op!='&&' or len(inner)!=1:return None
        lt,ne=cond.a
        if lt.op!='<' or ne.op!='!=' or inner[0].op!='set':return None
        idx,n=lt.a
        access,key=ne.a
        lhs,rhs=inner[0].a
        if access.op!='at' or key.op!='lit' or idx is not lhs:return None
        data,sub=access.a
        if sub is not idx or data.t!=D or self.lengths.get(n) is not data:return None
        if rhs.op!='+' or rhs.a[0] is not idx or rhs.a[1].op!='lit' or rhs.a[1].a!=(1,):return None
        if self.cached==(data,key.a[0]):
            return f'{sym(idx)}=({sym(idx)}>=window && {sym(idx)}<=found)?found:seek_byte({sym(data)},{sym(idx)},{self.expr(key)});'
        return f'{sym(idx)} = seek_byte({sym(data)},{sym(idx)},{self.expr(key)});'
    def bounded_array(self,ident,init,tail):
        limit=255
        def small(x):
            if x.op=='lit':return x.a[0]<=limit
            if x.op in ('%','&') and x.a[1].op=='lit':
                n=x.a[1].a[0]
                return (0<n<=limit+1) if x.op=='%' else n<=limit
            return False
        def safe(x):
            if x is ident:return False
            if isinstance(x,(list,tuple)):return all(safe(v) for v in x)
            if not isinstance(x,Node):return True
            if x.op=='store' and x.a[0] is ident:
                return small(x.a[2]) and safe(x.a[1:])
            if x.op=='at' and x.a[0] is ident:return safe(x.a[1])
            if x.op=='call' and x.a[0]=='len' and x.a[1] is ident:return True
            if x.op=='for' and x.a[1] is ident:return safe(x.a[3])
            return safe(x.a)
        if init.op=='call' and init.a[0]=='array':
            for bits in (8,16,32):
                limit=(1<<bits)-1
                if small(init.a[2]) and safe(tail):return bits

    def reduce(self,s):
        item,lo,hi,body=s.a
        if len(body)!=1 or body[0].op!='set':return False
        acc,expr=body[0].a
        if acc.t!=U or expr.op!='+' or expr.a[0] is not acc:return False
        # Only pure, total operations. The original accumulator cannot occur on the RHS.
        captured=[]
        def translate(x):
            if x.t!=U:return
            if x is item:return 'value'
            if x is acc:return
            if x.op=='lit':return 'UINT64_C('+str(x.a[0])+')'
            if x.op=='id':
                if x not in captured:captured.append(x)
                return 'c->v['+str(captured.index(x))+']'
            if x.op not in ('+','-','*','&','|','^'):return
            l,r=map(translate,x.a)
            if l and r:return f'({l} {x.op} {r})'
        rhs=translate(expr.a[1])
        if not rhs or len(captured)>16:return False
        name=self.fresh()+'_map'
        if hi:
            start=self.local(U,self.expr(lo))
            end=self.local(U,self.expr(hi))
            n=f'({end}>{start}?{end}-{start}:0)'
            source=f'.base={start}'
            load='c->base+i'
        else:
            narrow=lo in self.narrow
            t='Narrow'+str(self.narrow[lo]) if narrow else ct(lo.t)
            data=self.fresh()
            self.write(f'{t} {data}={self.expr(lo)};')
            n=data+'.n'
            field={8:'bytes',16:'half',32:'full'}[self.narrow[lo]] if narrow else 'bytes' if lo.t==D else 'words'
            source=f'.{field}={data}.p'
            load=f'c->{field}[i]'
        self.helpers.append(f'''static void {name}(void *ptr,U from,U to,int k){{
    Reduction *c=ptr;
    U sum=0;
    for(U i=from;i<to;i++){{U value={load};sum+={rhs};}}
    c->sums[k*8]=sum;
}}''')
        v=self.fresh()
        params=','.join(sym(j) for j in captured) or '0'
        self.begin('')
        self.write(f'Reduction {v}={{{source},.v={{{params}}}}};')
        self.write(f'{sym(acc)}+=reduce_range({name},&{v},{n});')
        self.end()
        self.notes.append(f'line {s.line}: parallel unsigned map and sum, serial for small ranges')
        return True

    def block(self,body):
        skip=0
        for ix,s in enumerate(body):
            if ix<skip:continue
            if self.opt and s.op=="let" and streams.join_flags(body[ix:],self,sym):
                skip=ix+5
                continue
            if self.opt and (count:=flow.fusion(body,ix,self,sym)):
                skip=ix+count
                continue
            plan=optimizer.plan(body,ix,self) if self.opt else None
            if plan:
                optimizer.lower(plan,self,sym)
                skip=ix+len(plan.folds)
                continue
            op,a=s.op,s.a
            if op in ('let','var','set'):
                lhs,v=a
                if op=='let' and v.op=='call' and v.a[0] in (FA,BB):
                    size,init=map(self.expr,v.a[1:])
                    slot=self.fresh()
                    if self.opt and v.t==BB and v.a[1].op=='lit' and 0<v.a[1].a[0]<=1024 and self.stack+128<=1024:
                        n=v.a[1].a[0]
                        self.stack+=(n+7)//8
                        self.fixed[lhs]=n
                        self.write(f'_Alignas(64) uint8_t {slot}[{n}]; ByteBuf {sym(lhs)}={{{slot},{n}}};')
                        self.write(f'if({init}>255) fail("invalid byte buffer");memset({slot},(int){init},{n});')
                        passes.log(self,'block_storage',s,bytes=n)
                    elif self.opt and v.t==FA and v.a[1].op=='lit' and 0<v.a[1].a[0]<=128 and self.stack+v.a[1].a[0]<=1024:
                        n=v.a[1].a[0]
                        self.fixed[lhs]=n
                        self.stack+=n
                        self.write(f'_Alignas(64) double {slot}[{n}]; FArray {sym(lhs)}={{{slot},{n}}};')
                        self.write(f'for(U j=0;j<{n};j++) {slot}[j]={init};')
                    else:
                        self.allocs[lhs]=slot
                        self.write(f'static {ct(v.t)} {slot}; {ct(v.t)} {sym(lhs)}=new_{v.t}(&{slot},{size},{init});')
                    continue
                if op=='let' and v.op=='call' and v.a[0]=='len' and v.a[1].op=='id' and not v.a[1].a[2]:
                    self.lengths[lhs]=v.a[1]
                if self.opt and op=='let' and lhs.t==A and planner.flags(lhs,v,body[ix+1:]):
                    self.bits.add(lhs)
                    slot=self.fresh()
                    self.write(f'static Flags {slot}; Flags {sym(lhs)}=make_flags(&{slot},{self.expr(v.a[1])});')
                    passes.log(self,'bit_storage',s,bits=v.a[1].a[0])
                    continue
                if self.opt and op=='let' and lhs.t==A and (bits:=self.bounded_array(lhs,v,body[ix+1:])):
                    self.narrow[lhs]=bits
                    self.ir.append(dict(op='compact_array',line=s.line,name=lhs.a[1],bits=bits))
                    slot=self.fresh()
                    n,init=map(self.expr,v.a[1:])
                    self.write(f'static Narrow{bits} {slot}; Narrow{bits} {sym(lhs)}=narrow_array{bits}(&{slot},{n},{init});')
                    self.notes.append(f'line {s.line}: local array proven '+('byte-wide' if bits==8 else f'u{bits}')+f', {64//bits}x smaller element storage')
                    continue
                if self.opt and op=='let' and v.op=='call' and v.a[0]=='array' and v.a[1].op=='lit' and optimizer.lit(v.a[2],0):
                    n=v.a[1].a[0]
                    if 0<n<=256 and self.stack+n<=1024:
                        # Arrays cannot be returned or put in records. Storage lasts for this lexical block.
                        self.stack+=n
                        self.fixed[lhs]=n
                        slot=self.fresh()
                        self.write(f'_Alignas(64) U {slot}[{n}]={{0}}; Array {sym(lhs)}={{{slot},{n}}};')
                        passes.log(self,'block_storage',s,bytes=8*n)
                        continue
                prefix='' if op=='set'  else ct(lhs.t)+' '
                if op=='let' and v.op=='call' and v.a[0]=='array':
                    size,init=map(self.expr,v.a[1:])
                    slot=self.fresh(); self.allocs[lhs]=slot
                    self.write(f'static Array {slot}; Array {sym(lhs)}=make_array(&{slot},{size},{init});')
                else:self.write(f'{prefix}{sym(lhs)} = {self.expr(v)};')
            elif op in ('borrow','borrow_mut'):
                self.begin('')
                if len(a)==5:
                    start=self.local(U,self.expr(a[3]))
                    size=self.local(U,self.expr(a[4]))
                    if a[0].t==A:
                        self.write(f'Array {sym(a[1])}=borrow_region({sym(a[0])},{start},{size});')
                    else:
                        origin=sym(a[0])
                        self.write(f'if({start}>{origin}.n || {size}>{origin}.n-{start})fail("borrow out of range");')
                        self.write(f'{ct(a[0].t)} {sym(a[1])}={{{start}?{origin}.p+{start}:{origin}.p,{size}}};')
                    passes.log(self,'bounded_view',s)
                else:self.write(f'{ct(a[0].t)} {sym(a[1])}={sym(a[0])};')
                self.block(a[2])
                self.end()
                passes.log(self,'exclusive_borrow' if op=='borrow_mut' else 'readonly_borrow',s)
            elif op=='json':
                ref=self.local(a[0].t,self.expr(a[0]))
                self.write("putchar('{');")
                for pos,(key,t) in enumerate(self.funcs.records[a[0].t].items()):
                    if pos:self.write("putchar(',');")
                    self.write('fputs('+json.dumps(json.dumps(key)+':')+',stdout);')
                    field=ref+'.member_'+key
                    if t==S:self.write(f'json_str({field});')
                    if t==U:self.write('printf("%" PRIu64,'+field+');')
                    if t==B:self.write(f'fputs({field}?"true":"false",stdout);')
                    if t==F:self.write(f'printf("%.17g",{field});')
                self.write('puts("}");')
            elif op=='range_report':
                self.storage=True
                self.write('namak_range('+','.join(self.expr(x) for x in a)+');')
            elif op=='lookup':
                self.storage=True
                self.write(f'namak_lookup({self.expr(a[0])},{self.expr(a[1])});')
            elif op=='drop':
                if a[0] not in self.fixed:
                    slot=self.allocs[a[0]]
                    self.write(f'free({slot}.p);{slot}=({ct(a[0].t)}){{0}};')
                passes.log(self,'end_array_lifetime',s)
            elif op=='print_fixed':
                value=self.expr(a[0]);places=self.expr(a[1])
                self.write(f'fixed_output({value},{places});')
            elif op=='archive':
                self.storage=True
                self.write(f'namak_archive({self.expr(a[0])},{self.expr(a[1])});')
                passes.log(self,'gzip_csv_sqlite_json',s)
            elif op=='serve':
                self.needs_network=True
                port=self.expr(a[1]);limit=self.expr(a[2])
                listener='namak_async' if a[4] else 'namak_http' if a[3] else 'namak_listen'
                self.write(f'{listener}(fn_{a[0]},{port},{limit});')
                passes.log(self,'async_post' if a[4] else 'post_http' if a[3] else 'nonblocking_tcp',s,handler=a[0])
            elif op=='return':self.write('return '+self.expr(a[0])+';')
            elif op=='write':
                v=self.expr(a[0])
                if a[0].t==S:self.write(f'fwrite({v}.p,1,{v}.n,stdout);')
                else:self.write('printf("%" PRIu64,'+v+');')
            elif op in ('write_bytes','rewind','print_real'):
                fn={'write_bytes':'bb_write' if a[0].t==BB else 'namak_bytes','rewind':'namak_rewind','print_real':'namak_format'}[op]
                self.write(fn+'('+','.join(self.expr(z) for z in a)+');')
            elif op=='print':
                v=self.expr(a[0])
                if a[0].t==F:self.write(f'printf("%.17g\\n",{v});')
                elif a[0].t==S:self.write(f'printstr({v});')
                else:self.write(f'output({v});' if a[0].t==U else f'puts({v}?"true":"false");')
            elif op=='store':
                arr,i,v=map(self.expr,a)
                if a[0].t==FA and profiles.proven(self,a[0],a[1]):
                    self.write(f'{arr}.p[{i}]={v};')
                    self.notes.append(f'line {s.line}: proven write index')
                    continue
                fn='fa_save' if a[0].t==FA else 'bb_save' if a[0].t==BB else 'fput' if a[0] in self.bits else 'nset'+str(self.narrow[a[0]]) if a[0] in self.narrow else 'setval'
                self.write(f'{fn}({arr},{i},{v});')
            elif op=='text':
                raw=a[0]+b'\n'
                self.write('fwrite((const unsigned char[]){'+','.join(map(str,raw))+'},1,'+str(len(raw))+',stdout);')
            elif op=='if':
                if self.opt and planner.masked(s,self,sym):continue
                self.begin('if('+self.expr(a[0])+')')
                self.block(a[1])
                self.end()
                if a[2]:
                    self.begin('else')
                    self.block(a[2])
                    self.end()
            elif op=='while':
                if self.opt and passes.decimal(s,self,sym):continue
                if self.opt:optimizer.partition(s,self,sym)
                shortcut=(self.seek(a[0],a[1]) or self.skip_fields(a[0],a[1])) if self.opt else None
                if shortcut:
                    self.notes.append(f'line {s.line}: bounded byte search via memchr')
                    self.write(shortcut)
                    continue
                self.begin('for(;;)')
                self.write('if(!'+self.expr(a[0])+') break;')
                self.block(a[1])
                self.end()
            elif op=='for':
                item,lo,hi,inner=a
                if self.opt and profiles.vector(self,s,sym):continue
                if self.opt and not hi and lo.op=='id' and lo.t==A and lo not in self.narrow and len(inner)==1 and inner[0].op=='print' and inner[0].a[0] is item:
                    self.write(f'print_array({sym(lo)});')
                    passes.log(self,'buffered_unsigned_output',s)
                    continue
                if self.opt and lo.t not in (FA,BB) and (streams.rewrite(s,self,sym) or streams.fill(s,self,sym) or flow.argmax(s,self,sym) or flow.dot(s,self,sym) or regions.probes(s,self,sym) or regions.sliding(s,self,sym) or planner.infer(s,self,sym) or flow.rows(s,self,sym) or passes.transitions(s,self,sym) or passes.grouped(s,self,sym) or self.reduce(s)):continue
                if hi:
                    l=self.local(U,self.expr(lo))
                    h=self.local(U,self.expr(hi))
                    i=sym(item)
                    self.bounded[item]=hi
                    self.begin(f'for(U {i}={l};{i}<{h};{i}++)')
                else:
                    if lo in self.narrow:
                        d=self.fresh()
                        self.write(f'Narrow{self.narrow[lo]} {d}={sym(lo)};')
                    else:d=self.local(lo.t,self.expr(lo))
                    data=self.batch(item,inner) if self.opt and lo.t==D else None
                    if data:
                        self.notes.append(f'line {s.line}: adaptive batch, sampled skew check, tiled SIMD or histogram, affinity-aware scheduling')
                        self.write(f'reports({sym(data)},{d});')
                        continue
                    i=self.fresh()
                    self.begin(f'for(U {i}=0;{i}<{d}.n;{i}++)')
                    self.write(f'{ct(item.t)} {sym(item)} = {d}.p[{i}];')
                self.block(inner)
                self.bounded.pop(item,None)
                self.end()
    def render(self,batch=False):
        if batch and not passes.accepts_file_batch(self.funcs):raise Error("--batch needs a single-file program using only read(0) or read_view(0,...)")
        if self.opt:
            self.funcs=passes.whole(self)
            self.unit_counts=optimizer.bounded_increments(self.funcs)
        planner.prepare(self)
        self.projections={}
        for name,fields in self.funcs.records.items():
            members=list(fields.items())
            if self.opt and sum(t==B for k,t in members)>1:
                order=sorted(members,key=lambda f:f[1]==B)
                if order!=members:
                    members=order
                    self.ir.append(dict(op='group_flags',record=name,fields=[k for k,t in members]))
                    self.notes.append('group boolean fields in internal record '+name)
            defs=''.join(ct(t)+' member_'+k+';' for k,t in members)
            self.write('typedef struct {'+defs+'} '+ct(name)+';')
        for name,(args,ret,body) in self.funcs.items():
            self.project=flow.projection(args,ret,body) if self.opt else None
            if name=='main':
                if batch:self.begin('static void namak_batch_item(void)')
                else:
                    self.begin('int main(int argc,char **argv)')
                    self.write('ac=argc-1; av=argv+1;')
            else:
                params=', '.join(ct(x.t)+' '+sym(x) for x in args) or 'void'
                if self.project:
                    self.projections[name]=self.project
                    _,_,nk,wid=self.project
                    self.begin(f'static U projected_{name}({params},const unsigned char *weights)')
                    self.write(f'_Alignas(64) int32_t scores[128];if(weights)bank({sym(args[0])}.p,weights,scores,{wid},{(nk+15)//16});')
                else:self.begin(f'static {ct(ret)} fn_{name}({params})')
            if self.opt and passes.equal_ranges(self,args,body,sym):pass
            elif self.opt and scalarssa.lower(self,name,sym):pass
            elif self.opt and name in self.dist:
                self.write(f'return squared({sym(args[0])},{sym(args[1])});')
                passes.log(self,'squared_distance',body[1])
            else:self.block(body)
            if name=='main' and not batch:self.write('return fflush(stdout) || ferror(stdout) ? 1 : 0;')
            self.end()
            if self.project:
                self.begin(f'static U fn_{name}({params})')
                self.write(f'return projected_{name}({sym(args[0])},{sym(args[1])},NULL);')
                self.end()
        # For a single top-level byte fold there is no second job to reuse a pool.
        top=self.funcs['main'][2]
        once=(len(self.funcs)==1 and len(self.ir)==1 and self.ir[0]['op'] in ('threshold_batch','byte_count','fused_sum')
              and all(s.op in ('let','var','for','print') for s in top)
              and sum(s.op=='for' for s in top)==len(self.ir[0]['lines']))
        jobs=[r['op'] for r in self.ir if r['op'] in ('adaptive_intersection','parallel_transitions','private_histogram','group_by_byte','checked_partitions','parallel_row_map','packed_dot_bank','fused_window_ssa','parallel_flag_probes','window_ssa','parallel_nearest_centroid','rolling_sum','change_count','prefix_search')]
        if len(jobs)==1 and not any(x.op=='serve' for x in top):
            def depth(xs):
                best=0
                for x in xs:
                    if x.op in ('for','while'):best=max(best,1+depth(x.a[3] if x.op=='for' else x.a[1]))
                    if x.op=='if':best=max(best,depth(x.a[1]),depth(x.a[2]))
                return best
            if depth(top)<=1 or (jobs[0]=='rolling_sum' and depth(top)==2):once=True
        if batch:
            if self.storage or self.needs_network:raise Error('batch does not support service or storage operations')
            self.write(passes.BATCH_DRIVER)
            once=False
        prefix='#if !defined(_WIN32) && !defined(NAMAK_FRESH)\n#define NAMAK_FRESH\n#endif\n' if once else ''
        if len(jobs)==1 and jobs[0] in ('window_ssa','fused_window_ssa','change_count','parallel_transitions','prefix_search'):
            prefix+='#define NAMAK_SHORT_LINEAR 1\n'
        if len(jobs)==1 and jobs[0] in ('rolling_sum','group_by_byte','private_histogram'):
            prefix+='#define NAMAK_BOUNDED_READ 1\n'
        if any(r['op']=='pointwise_f64' for r in self.ir):
            self.lines[0]+=Path(__file__).with_name("release19.h").read_text()
        if self.storage:self.lines[0]+=Path(__file__).with_name("storage.h").read_text()
        if self.needs_network and len(top)==1 and top[0].op=='serve':
            prefix+='#define NAMAK_SERVICE 1\n'
        if self.needs_network:self.lines[0]+=Path(__file__).with_name('network.h').read_text()
        if any(r['op'] in ('checked_partitions','parallel_transitions','fused_window_ssa','window_ssa','prefix_search','threshold_batch','private_histogram','group_by_byte') for r in self.ir):
            prefix+='#define NAMAK_LINEAR 1\n'
        return prefix+'\n'.join([self.lines[0],*self.helpers,*self.lines[1:]])+'\n'

def sources(path,mode='read',locked=False):
    import hashlib
    root=path.resolve().parent
    done,stack,hashes=set(),set(),{}
    def load(p):
        if p in stack:raise Error('circular import: '+p.name)
        if p in done:return ''
        stack.add(p)
        raw=p.read_bytes()
        src=raw.decode('utf-8-sig')
        if p!=path.resolve():hashes[str(p.relative_to(root)).replace(os.sep,'/')]=hashlib.sha256(raw).hexdigest()
        chunks=[]
        for line in src.splitlines():
            m=re.fullmatch(r'\s*import\s+([a-zA-Z_]\w*)\s*;\s*(?://.*)?',line,re.ASCII)
            if m:
                name=m[1]+'.namak'
                found=[k.resolve() for k in (root/name,root/'packages'/name) if k.is_file()]
                if len(found)!=1 or not found[0].is_relative_to(root):raise Error('missing, ambiguous or external module '+name)
                chunks.append(load(found[0]))
            else:chunks.append(line)
        done.add(p)
        stack.remove(p)
        return '\n'.join(chunks)+'\n'
    code=load(path.resolve())
    lock=path.with_suffix(path.suffix+'.lock')
    if locked and hashes and not lock.is_file():
        raise Error('imports require a reviewed .namak.lock file, run namak lock after review')
    if mode=='lock':
        Parser(code).parse()
        lock.write_text(json.dumps(hashes,indent=2,sort_keys=True)+'\n',encoding='utf8')
    elif lock.exists() and json.loads(lock.read_text(encoding='utf8'))!=hashes:
        raise Error('module inputs differ from lock, inspect changes before regenerating')
    return code

def add_package(path,directory):
    if not re.fullmatch(r'[A-Za-z_]\w*\.namak',path.name,re.ASCII):raise Error('expected a named .namak module')
    target=directory/'packages'
    if target.is_symlink():raise Error('package directory must be local')
    raw=path.read_bytes()
    raw.decode('utf8')
    target.mkdir(exist_ok=True)
    with (target/path.name).open('xb') as f:f.write(raw)
    print('Added',path.name)

def decimal_stats(data,sep,col,scale):
    if sep>255 or sep in (10,13) or scale>18:raise Error('invalid column settings')
    out=[0,0,0,0]
    lines=bytes(data).split(b'\n')[1:]
    if lines and not lines[-1]:lines.pop()
    for line in lines:
        fields=line.removesuffix(b'\r').split(bytes([sep]))
        if col>=len(fields):raise Error('missing column')
        f=fields[col]
        if f in (b'',b'?'):out[1]+=1;continue
        whole,dot,frac=f.partition(b'.')
        if not whole.isdigit() or len(frac)!=scale or bool(dot)!=bool(scale) or scale and not frac.isdigit():raise Error('invalid decimal column')
        digits=(whole+frac).lstrip(b'0') or b'0'
        if len(digits)>20 or int(digits)>MASK:raise Error('decimal overflow')
        v=int(digits)
        out[0]+=1;out[2]=(out[2]+v)&MASK;out[3]=max(out[3],v)
    return out

def main():
    if sys.argv[1:2]==["tensor"]:
        from tensor.gen import main as tensors
        return tensors(sys.argv[2:])
    p=argparse.ArgumentParser(prog=NAME.lower(),description=f"{NAME} {VERSION} • native programs and hosted applications")
    p.add_argument('--version',action='version',version=f'{NAME} {VERSION}')
    sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('tensor',help='emit native tensor kernels for x86 or SM89')
    iso=sub.add_parser('isolate',help='run a restricted single-file console program')
    iso.add_argument('file',type=Path)
    iso.add_argument('--engine',choices=('linux','wasm'),default='linux' if sys.platform=='linux' else 'wasm')
    iso.add_argument('--fuel',type=int,help='Wasm instruction budget (default 20000000)')
    iso.add_argument('--seconds',type=int,default=3)
    iso.add_argument('--memory-mib',type=int,default=128)
    add=sub.add_parser('add')
    add.add_argument('file',type=Path)
    add.add_argument('--project',type=Path,default=Path.cwd())
    for name in ['ssa','ptx','cubin','tune','vendor','deps']:
        q=sub.add_parser(name);q.add_argument('file',type=Path)
        if name in ('ssa','ptx','cubin','tune'):q.add_argument('-o',required=True,type=Path)
        if name=='ssa':q.add_argument('--cc',default='clang-19')
        if name=='cubin':q.add_argument('--ptxas',default='ptxas')
        if name=='vendor':q.add_argument('--project',type=Path,default=Path.cwd())
        if name=='tune':
            q.add_argument('--sample',type=Path,required=True)
            q.add_argument('--expected',type=Path,required=True)
            q.add_argument('--clang',default='clang-19')
            q.add_argument('--qualify',action='store_true')
            q.add_argument('--only-faster',action='store_true')
            q.add_argument('--validation',type=Path)
            q.add_argument('--validation-expected',type=Path)
            q.add_argument('--cpu',choices=['native','x86-64-v4'],default='native')
    for cmd in ['ir','run','check','build','emit','explain','lock','llvm','opencl','library']:
        q=sub.add_parser(cmd)
        q.add_argument('file',type=Path)
        if cmd in ('llvm','library'):
            q.add_argument('-o',type=Path,required=True)
            q.add_argument('--cc',default='clang')
        if cmd=='opencl':
            q.add_argument('data',type=Path)
            q.add_argument('--match',default='',help='require a device name substring')
            q.add_argument('--profile',action='store_true')
            q.add_argument('--device',choices=['gpu','cpu'],default='gpu')
        if cmd in ('check','run','emit','build'):
            import policy
            q.add_argument('--allow',choices=sorted(policy.GROUPS),action='append',default=[],
                           help='allow a host capability with --strict, repeat per group')
            q.add_argument('--locked',action='store_true',help='require a matching module lock when importing')
            q.add_argument('--strict',action='store_true',help='check arithmetic and restrict mutable handles and recursion')
            q.add_argument('--checked',action='store_true',help='check unsigned +, - and * for overflow')
        if cmd=='check':q.add_argument('--json',action='store_true',help='print a machine-readable diagnostic')
        if cmd=='run':q.add_argument('arguments',nargs=argparse.REMAINDER)
        if cmd in ('build','emit','explain'):q.add_argument('--plain',action='store_true',help='disable NAMAK-specific optimizations')
        if cmd in ('build','emit'):
            profiles.options(q)
            q.add_argument('--fp',choices=['checked','ieee'])
            q.add_argument('--pairs',choices=['paged','individual'],default='paged',help='select node allocator')
            q.add_argument('--batch',action='store_true',help='process one file per argument in order, reusing workers')
        if cmd=='build':
            q.add_argument('-o',type=Path)
            target=q.add_mutually_exclusive_group()
            target.add_argument('--windows',action='store_true',help='build a Win32 .exe with MSVC')
            target.add_argument('--macos',action='store_true',help='build a universal AppKit .app')
            target.add_argument('--ios',action='store_true',help='build a UIKit app for iOS Simulator')
            target.add_argument('--ios-device',action='store_true',help='build an unprovisioned ARM64 iOS app')
            target.add_argument('--android',action='store_true',help='build a signed native APK')
            q.add_argument('--app-id',help='reverse domain application ID')
            q.add_argument('--title',help='launcher name')
            target.add_argument('--web',action='store_true',help='compile a browser program into a new directory')
            q.add_argument('--template',type=Path,help='HTML shell for --web')
            target.add_argument('--app',action='store_true',help='package a Python 3.11+ application as a .pyz file')
            q.add_argument('--train-arg',action='append',help='single argument for a trusted PGO training run')
            q.add_argument('--show-plan',action='store_true')
            q.add_argument('--cc',default=os.getenv('CC','auto'))
            q.add_argument('--cache-objects',action='store_true',help='force per-function caching for eligible helpers, even in small programs')
            q.add_argument('--incremental',action='store_true',help='cache native compilation with --link dynamic')
            q.add_argument('--link' ,choices=['auto','dynamic','static-pie','musl'],default='auto')
            q.add_argument('--train',type=Path,action='append',help='GCC PGO input (repeatable)')
            q.add_argument('--cpu',choices=['portable','native','x86-64-v3','x86-64-v4'])
    ns=p.parse_args()
    try:
        if ns.cmd=='isolate':
            if ns.engine=='wasm':
                import portable
                return portable.launch(ns.file,ns.seconds,ns.memory_mib,
                                       20000000 if ns.fuel is None else ns.fuel)
            if ns.fuel is not None:
                raise ValueError('--fuel requires --engine wasm')
            import limited
            return limited.launch(ns.file,ns.seconds,ns.memory_mib)
        strict=getattr(ns,'strict',False)
        if strict and (getattr(ns,'mode','')=='turbo' or getattr(ns,'fp','')=='ieee'):
            raise Error('--strict requires checked floating point')
        profiles.configure(ns)
        if ns.cmd in ('ssa','ptx','cubin','tune','vendor','deps'):
            import toolchain
            return toolchain.command(ns,sys.modules[__name__])
        if ns.cmd=='add':
            add_package(ns.file,ns.project)
            return 0
        if getattr(ns,'allow',[]) and not strict:
            raise Error('--allow requires --strict')
        if strict and (getattr(ns,'train',None) or getattr(ns,'incremental',False)):
            raise Error('strict builds exclude profile training and incremental binary caches')
        source=sources(ns.file,ns.cmd,locked=strict or getattr(ns,'locked',False))
        checked=strict or getattr(ns,'checked',False) or getattr(ns,'mode','')=='safe'
        funcs=Parser(source,checked=checked).parse()
        if strict:
            import ownership
            ownership.check(funcs)
            policy.review(funcs,set(ns.allow))
        if ns.cmd=='build' and ns.template and not ns.web:raise Error('--template needs --web')
        if ns.cmd=='build' and (ns.windows or ns.macos or ns.ios or ns.ios_device):
            import platforms
            platforms.build(funcs,ns,VERSION)
            return 0
        if getattr(ns,'android',False):
            import mobile
            mobile.build(funcs,ns,VERSION)
            return 0
        if getattr(funcs,'ui',False) and not getattr(ns,'web',False) and ns.cmd not in ('check','lock'):
            raise Error('choose --android, --web, --windows, --macos, --ios or --ios-device')
        if getattr(ns,'web',False):
            import web
            if not ns.o:raise Error('specify a new output directory with -o')
            web.build(funcs,ns.o,ns.template,ns.title or ns.file.stem.title())
            return 0
        if getattr(ns,'template',None):raise Error('--template needs --web')
        if getattr(funcs,'browser',False) and ns.cmd not in ('check','lock'):raise Error('browser functions require build --web')
        if getattr(ns,'app',False):
            if not ns.o:raise Error("specify an output with -o")
            if ns.o.resolve()==ns.file.resolve():raise Error('output must differ from input')
            apps.bundle(source,ns.o,checked)
            return 0
        if funcs.hosted and ns.cmd not in ('lock','check','run'):
            raise Error('application functions require run or build --app -o app.pyz')
        if ns.cmd=='lock':return 0
        if ns.cmd in ('llvm','opencl','library'):
            sys.path.insert(0,str(Path(__file__).resolve().parent))
            import backends
            return backends.run(ns,funcs,Emitter(funcs),Error)
        if ns.cmd=='check':
            if ns.json:print(json.dumps(dict(ok=True,functions=len(funcs),checked=checked)))
            else:print(f'OK · {len(funcs)} function(s)')
            return 0
        if ns.cmd=='run':
            Interpreter(funcs,ns.arguments).run()
            return 0
        emitter=Emitter(funcs,not getattr(ns,'plain',False))
        if getattr(ns,'batch',False) and getattr(ns,'train',None):raise Error('batch training is unsupported')
        emitter.ieee=getattr(ns,'fp','checked')=='ieee'
        code=emitter.render(batch=getattr(ns,'batch',False))
        if getattr(ns,'pairs','paged')=='individual':
            code=code.replace(Path(__file__).with_name('release17.h').read_text(encoding='utf8'),Path(__file__).with_name('individual.h').read_text(encoding='utf8'))
        if ns.cmd=='ir':print(json.dumps(dict(preferred_backend=streams.recommend(emitter.ir),regions=emitter.ir,decisions=emitter.notes),indent=2))
        elif ns.cmd=='emit':sys.stdout.write(code)
        elif ns.cmd=='explain':print('\n'.join(emitter.notes) or 'No specialized rewrite')
        elif ns.cmd=='build':
            if not ns.o:raise Error("specify an output with -o")
            if ns.o.resolve()==ns.file.resolve() or ns.o.resolve() in (Path(__file__).resolve(),Path(__file__).resolve().parents[1]/"namak.py"):
                raise Error('output must differ from input and compiler')
            bundled=Path(__file__).resolve().parent/'zig'/'zig.exe'
            import platform
            light=(ns.mode=='release' and sys.platform=='linux' and platform.machine()=='x86_64' and ns.cpu in ('native','x86-64-v4') and
                   not ns.train and not emitter.storage and not emitter.needs_network)
            use_light=ns.link=='musl'
            if ns.link=='musl' and (not light or ns.cc not in ('auto','zig')):
                raise Error('musl requires an native or x86-64-v4 Linux file program and Zig')
            if ns.link=='musl':ns.cc='zig'
            if ns.cc=='auto':
                preferred=profiles.preferred(ns,emitter,code,streams.recommend(emitter.ir))
                ns.cc=preferred if shutil.which(preferred) else 'gcc'
            if os.name=='nt' and bundled.exists() and ns.cc=='gcc':ns.cc=str(bundled)
            cc=shutil.which(ns.cc)
            if not cc:raise Error(f"missing C compiler {ns.cc!r}. The run command needs only Python.")
            flags=profiles.tune(ns,cc,code)
            if strict and sys.platform=='linux':
                if ns.link not in ('dynamic','auto') or Path(cc).stem=='zig':
                    raise Error('strict native builds on Linux require dynamic GCC or Clang')
                ns.link='dynamic'
                flags.extend(['-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-fPIE','-pie',
                              '-Wl,-z,relro,-z,now,-z,noexecstack'])
            if os.name!='nt':flags.append('-pthread')
            if Path(cc).stem=='zig':
                flags.append('-DNAMAK_ZIG')
                flags.append('-mcpu='+{'portable':'baseline','native':'native','x86-64-v3':'x86_64_v3','x86-64-v4':'x86_64_v4'}[ns.cpu])
            elif ns.cpu!='portable':flags.append('-march='+ns.cpu)
            if ns.show_plan:
                print(json.dumps(dict(mode=ns.mode,strict=strict,checked=checked,allow=ns.allow,fp=ns.fp,cpu=ns.cpu,cc=cc,flags=flags,pairs=ns.pairs,link=ns.link,
                    musl_attempt=bool(use_light),regions=emitter.ir,notes=emitter.notes)),file=sys.stderr)
            with tempfile.TemporaryDirectory(dir=ns.o.resolve().parent) as tmp:
                src=Path(tmp)/'unit.c'
                exe=Path(tmp)/('program.exe' if os.name=='nt' else 'program')
                src.write_text(code,encoding='utf8')
                libs=['-lz','-l:libsqlite3.so.0'] if emitter.storage else []
                import incremental
                cache=incremental.key(ns,cc,flags,libs,code)
                if incremental.restore(cache,ns.o):return 0
                if cache and not emitter.needs_network and incremental.parts19(ns,cc,flags,libs,code,exe,RUNTIME):
                    incremental.save(cache,exe)
                    os.replace(exe,ns.o)
                    return 0
                if ns.train and (emitter.storage or emitter.needs_network):raise Error('training requires a pure file program')
                if ns.train:
                    if any(isinstance(file,Path) and (not file.is_file() or file.resolve()==ns.o.resolve()) for file in ns.train):raise Error('choose a separate training file')
                    if 'gcc' not in Path(cc).stem:raise Error('training requires GCC')
                    if subprocess.run([cc,*flags,'-fprofile-generate','-fprofile-update=atomic',str(src),'-lm','-o',str(exe)]).returncode:return 1
                    for file in ns.train:
                        if subprocess.run([str(exe),str(file)],stdout=subprocess.DEVNULL).returncode:raise Error('training execution failed')
                    flags+=['-fprofile-use','-fprofile-correction','-Werror=missing-profile']
                auto_link=(ns.link=='auto' and sys.platform=='linux' and ns.cpu!='portable' and
                           not emitter.storage and not emitter.needs_network and not ns.train and
                           Path(cc).stem.startswith(('clang','gcc')))
                cmd=[cc,*(['cc'] if Path(cc).stem=='zig' else []),*flags,str(src),*libs,'-lm','-o',str(exe)]
                if use_light:
                    attempt=subprocess.run(['zig','cc','-target','x86_64-linux-musl','-mcpu='+('native' if ns.cpu=='native' else 'x86_64_v4'),
                        '-O3','-DNAMAK_ZIG','-std=c11','-ffp-contract=off','-pthread','-fPIE','-pie','-s',str(src),'-o',str(exe)],stderr=subprocess.PIPE)
                    if not attempt.returncode:
                        os.replace(exe,ns.o)
                        return 0
                    if ns.link=='musl':
                        sys.stderr.buffer.write(attempt.stderr)
                        return 1
                    print('Zig musl build unavailable. Using system toolchain.',file=sys.stderr)
                if auto_link or ns.link=='static-pie':
                    link=subprocess.run([*cmd,'-static-pie','-s'],stderr=subprocess.PIPE)
                    status=link.returncode
                    if status and auto_link:
                        print('Static PIE unavailable. Retrying with the system linker defaults.',file=sys.stderr)
                        status=subprocess.run(cmd).returncode
                    elif status:sys.stderr.buffer.write(link.stderr)
                else:status=subprocess.run(cmd).returncode
                if status:return status
                incremental.save(cache,exe)
                os.replace(exe,ns.o)
        return 0
    except (Error,subprocess.CalledProcessError,OSError,UnicodeError,RecursionError,ValueError,ImportError,OverflowError) as e:
        if getattr(ns,'json',False):
            loc=re.match(r'(\d+):(\d+): (.*)',str(e))
            print(json.dumps(dict(ok=False,file=str(ns.file),line=int(loc[1]) if loc else None,
                column=int(loc[2]) if loc else None,message=loc[3] if loc else str(e))))
            return 1
        print(f'{ns.file}: {e}',file=sys.stderr)
        loc=re.match(r'(\d+):(\d+):',str(e))
        if loc:
            try:
                lines=ns.file.read_text(encoding='utf8').splitlines()
                if not any(z.strip().startswith("import ") for z in lines):
                    row=lines[int(loc[1])-1]
                    print(row,' '*(int(loc[2])-1)+'^',sep='\n',file=sys.stderr)
            except (IndexError,OSError,UnicodeError):pass
        return 1

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
