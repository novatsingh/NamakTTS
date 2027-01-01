"""NAMAK 0.5 whole-program and loop optimizations, after type checking."""
from optimizer import lit, pure

def log(e,op,s,**kwargs):
    e.ir.append(dict(op=op,line=s.line,**kwargs))
    e.notes.append(f'line {s.line}: '+op.replace('_',' '))

def whole(e):
    funcs=e.funcs
    out=type(funcs)()
    out.records=funcs.records
    inline={}
    budget=[4096]
    def visit(x,mapping=None):
        if isinstance(x,list):return [visit(a,mapping) for a in x]
        if not hasattr(x,'op'):return x
        if x.op=='id':return mapping.get(x,x) if mapping else x
        if x.op=='lit':return x
        args=tuple(visit(y,mapping) for y in x.a)
        if x.op in ('+','-','*','/','%','&','|','^','==','!=','>','<','<=','>=') and all(v.op=='lit' and v.t=='u64' for v in args):
            import operator
            fn={'+':operator.add,'-':operator.sub,'*':operator.mul,'/':operator.floordiv,'%':operator.mod,'&':operator.and_,'|':operator.or_,'^':operator.xor,'==':operator.eq,'!=':operator.ne,'>':operator.gt,'<':operator.lt,'>=':operator.ge,'<=':operator.le}[x.op]
            a,b=(v.a[0] for v in args)
            if b or x.op not in ('/','%'):
                val=fn(a,b)
                if x.t=='u64':val&=(1<<64)-1
                log(e,'constant_integer',x)
                return type(x)('lit',(val,),x.t,x.line,x.col)
        if x.op=='if' and args[0].op=='lit':
            log(e,'discard_dead_branch',x)
            return type(x)('if',(args[0],args[1] if args[0].a[0] else [],[] if args[0].a[0] else args[2]),x.t,x.line,x.col)
        if x.op=='call' and args[0] in inline and args[1].op in ('id','lit'):
            param,expr,cost=inline[args[0]]
            if budget[0]>=cost:
                budget[0]-=cost
                log(e,'inline_scalar',x,callee=args[0])
                return visit(expr,{param:args[1]})
        return type(x)(x.op,args,x.t,x.line,x.col)
    def size(x):
        return 1+sum(size(j) for j in x.a if hasattr(j,'op'))
    for name,(params,ret,body) in funcs.items():
        b=visit(body)
        out[name]=params,ret,b
        if len(params)==1 and params[0].t=='u64' and len(b)==1 and b[0].op=='return':
            v=b[0].a[0]
            if pure(v,params[0]) and size(v)<=48:inline[name]=params[0],v,size(v)
    keep=set()
    def mark(name):
        if name in keep:return
        keep.add(name)
        walk(out[name][2])
    def walk(x):
        if isinstance(x,(tuple,list)):
            for item in x:walk(item)
        if hasattr(x,'op'):
            if x.op=='call' and x.a[0] in out:mark(x.a[0])
            if x.op=='serve':mark(x.a[0])
            walk(x.a)
    mark('main')
    for name in list(out):
        if name not in keep:
            del out[name]
            e.notes.append('removed unreachable function '+name)
    return out

def inc(s):
    if s.op!='if' or s.a[2] or len(s.a[1])!=1:return
    then=s.a[1][0]
    if then.op!='set':return
    a,b=then.a
    if b.op=='+' and b.a[0] is a and lit(b.a[1],1):return a

def transitions(s,e,sym):
    x,d,end,b=s.a
    if end or d.op!='id' or d.t!='bytes' or len(b)!=4:return False
    a,w=inc(b[0]),inc(b[2])
    if not a or not w or a is w or b[1].op!='let' or b[3].op!='set':return False
    gap,last=b[3].a
    space,pred=b[1].a
    test=b[2].a[0]
    eq=b[0].a[0]
    if (eq.op!='==' or eq.a[0] is not x or eq.a[1].op!='lit' or eq.a[1].a[0]>255
        or last is not space or test.op!='&&' or test.a[0].op!='!' or test.a[0].a[0] is not space
        or test.a[1] is not gap or gap.t!='bool'):return False
    plan=e.static_range(x,pred)
    if plan is None:return False
    bits=list(plan) if isinstance(plan,bytes) else [int(plan[0]<=i<=plan[1]) for i in range(256)]
    active=[i for i,r in enumerate(bits) if r]
    if not active:return False
    lo=active[0];hi=lo
    while hi<255 and bits[hi+1]:hi+=1
    if len(active)>hi-lo+2:return False
    log(e,'parallel_transitions',s,interval=[lo,hi],extra=active[-1])
    e.write(f'transitions({sym(d)},{eq.a[1].a[0]},{lo},{hi},{active[-1]},&{sym(a)},&{sym(w)},&{sym(gap)});')
    return True

def grouped(s,e,sym):
    item,lo,hi,b=s.a
    if not b or b[-1].op!='store':return False
    dst,key,expr=b[-1].a
    if dst not in e.fixed or e.fixed[dst]!=256:return False
    if expr.op!='+' or expr.a[0].op!='at' or expr.a[0].a!=(dst,key):return False
    value=expr.a[1]
    if hi is None:
        if lo.t!='bytes' or lo.op!='id' or key is not item or not lit(value,1) or len(b)!=1:return False
        log(e,'private_histogram',s)
        e.write(f'frequencies({sym(lo)},{sym(dst)}.p);')
        return True
    if not lit(lo,0) or hi.op!='/' or hi.a[1].op!='lit':return False
    length,stride=hi.a[0],hi.a[1].a[0]
    if not 1<=stride<=256 or length.op!='call' or length.a[0]!='len':return False
    d=length.a[1]
    if d.op!='id' or d.t!='bytes':return False
    locals=set();keys=set()
    def byte(x):
        if x.op!='at' or x.a[0] is not d:return False
        idx=x.a[1]
        if idx.op=='+':
            if idx.a[1].op!='lit' or idx.a[1].a[0]>=stride:return False
            idx=idx.a[0]
        return idx.op=='*' and idx.a[0] is item and lit(idx.a[1],stride)
    def ok(x):
        if x.op=='id':return x in locals
        if x.op=='lit':return x.t=='u64'
        return byte(x) or (x.op in ('+','-','*','&','|','^') and all(ok(y) for y in x.a))
    for stmt in b[:-1]:
        if stmt.op!='let' or not ok(stmt.a[1]):return False
        locals.add(stmt.a[0])
        if byte(stmt.a[1]):keys.add(stmt.a[0])
    if not ok(value) or key not in keys:return False
    # Recover contiguous little-endian fields from byte arithmetic. Only
    # nonoverlapping powers of 256 in one full 8-byte row qualify.
    packed=False
    def field(x):
        if byte(x):return (x.a[1].a[1].a[0] if x.a[1].op=='+' else 0,1)
        if x.op!='+' or x.a[1].op!='*':return
        prev=field(x.a[0])
        if not prev:return
        offset,width=prev
        factor,term=x.a[1].a
        if lit(factor,1<<(8*width)) and byte(term) and field(term)==(offset+width,1):
            return offset,width+1
    def gen(x):
        nonlocal packed
        if x.op=='id':return sym(x)
        if x.op=='lit':return f'UINT64_C({x.a[0]})'
        f=field(x) if stride==8 else None
        if f:
            packed=True
            return f'((packed>>{f[0]*8}) & UINT64_C({(1<<(8*f[1]))-1}))'
        if byte(x):return '((U)row['+str(x.a[1].a[1].a[0] if x.a[1].op=='+' else 0)+'])'
        return '('+gen(x.a[0])+x.op+gen(x.a[1])+')'
    name=e.fresh()+'_group'
    calc=[f'U {sym(t.a[0])}={gen(t.a[1])};' for t in b[:-1]]
    term=gen(value)
    lines=[f'static void {name}(void *ptr,U l,U h,int id){{',
           'Group *g=ptr;U *restrict sums=g->out+id*256;']
    # A single byte key plus the product of two subfields. SIMD multiplication
    # consumes unsigned low 32-bit operands. Wider expressions keep the scalar path.
    bindings={t.a[0]:field(t.a[1]) for t in b[:-1]}
    if packed and value.op=='*':
        terms=[bindings.get(v) if v.op=='id' else field(v) for v in value.a]
        if all(t and t[1]<=4 for t in terms):
            def extract(t):
                offset,width=t
                return f'_mm512_and_si512(_mm512_srli_epi64(rows,{offset*8}),_mm512_set1_epi64({(1<<(8*width))-1}ULL))'
            x,y=map(extract,terms)
            def scalar(t):
                return f'((row>>{t[0]*8})&UINT64_C({(1<<(8*t[1]))-1}))'
            a,b=map(scalar,terms)
            shift=bindings[key][0]*8
            lines.append(f"""#if defined(__AVX512BW__) && !defined(NAMAK_NO_SKEW)
if(h-l>=512){{
    const unsigned char *base=g->data.p;
    unsigned hot=base[l*8+{shift//8}],matched=0;
    for(int j=0;j<32;j++)matched+=base[(l+j*((h-l)/32))*8+{shift//8}]==hot;
    if(matched>=28){{
        __m512i total=_mm512_setzero_si512();
        for(;l+64<=h;l+=64){{
          U bits=0;
          for(unsigned r=0;r<64;r+=8){{
            __m512i rows=_mm512_loadu_si512(base+(l+r)*8);
            __m512i keys=_mm512_and_si512(_mm512_srli_epi64(rows,{shift}),_mm512_set1_epi64(255));
            unsigned cold=_mm512_cmpneq_epi64_mask(keys,_mm512_set1_epi64(hot));
            __m512i products=_mm512_mul_epu32({x},{y});
            total=_mm512_mask_add_epi64(total,(__mmask8)~cold,total,products);
            bits|=(U)cold<<r;
          }}
          /* Only the exceptional lanes need random counter updates. The
             selection sample can be wrong without changing the result. */
          while(bits){{
            U row;memcpy(&row,base+(l+__builtin_ctzll(bits))*8,8);
            sums[(row>>{shift})&255]+={a}*{b};
            bits&=bits-1;
          }}
        }}
        U lanes[8];_mm512_storeu_si512(lanes,total);
        for(int k=0;k<8;k++)sums[hot]+=lanes[k];
    }}
}}
#endif""")
            log(e,'skew_product',s,lanes=8)
    if packed:lines.append('U banks[4][256]={{0}};\n#if defined(__clang__)\n#pragma clang loop unroll_count(4)\n#elif defined(__GNUC__)\n#pragma GCC unroll 4\n#endif')
    lines.append(f'for(U i=l;i<h;i++){{const unsigned char *row=g->data.p+i*{stride};')
    if packed:
        lines.append('U packed;memcpy(&packed,row,8);\n#if defined(__BYTE_ORDER__) && __BYTE_ORDER__==__ORDER_BIG_ENDIAN__\npacked=__builtin_bswap64(packed);\n#endif')
    lines+=calc
    if packed:
        lines.append(f'banks[i&3][{sym(key)}]+={term};}}')
        lines.append('for(int k=0;k<256;k++)sums[k]+=banks[0][k]+banks[1][k]+banks[2][k]+banks[3][k];}')
        log(e,'packed_fields',s,lanes=4)
    else:lines.append(f'sums[{sym(key)}]+={term};}}}}')
    e.helpers.append('\n'.join(lines))
    e.write(f'group_run({sym(d)},{sym(dst)}.p,{stride},{name});')
    log(e,'group_by_byte',s,stride=stride)
    return True

def decimal(s,e,sym,probe=None):
    """Fold the exact dotted base-10 accumulation idiom, preserving unsigned wrapping."""
    c,b,_=s.a
    if c.op!='&&' or len(b)!=2 or b[0].op!='if' or b[1].op!='set':return False
    lt,stop=c.a
    if lt.op!='<' or stop.op!='!=' or stop.a[0].op!='at' or stop.a[1].op!='lit':return False
    i,n=lt.a
    data=e.lengths.get(n)
    if data is None or data.t!='bytes' or stop.a[0].a!=(data,i):return False
    if stop.a[1].a[0]>255 or lit(stop.a[1],46):return False
    step,plus=b[1].a
    if step is not i or plus.op!='+' or plus.a[0] is not i or not lit(plus.a[1],1):return False
    ne,then,other=b[0].a
    if other or len(then)!=1 or then[0].op!='set' or ne.op!='!=' or ne.a[0].op!='at' or ne.a[0].a!=(data,i) or not lit(ne.a[1],46):return False
    a,v=then[0].a
    if a is i or v.op!='-' or not lit(v.a[1],48):return False
    add=v.a[0]
    if add.op!='+' or add.a[0].op!='*' or add.a[0].a[0] is not a or not lit(add.a[0].a[1],10) or add.a[1].op!='at' or add.a[1].a!=(data,i):return False
    if probe is not None:return probe==(data,i,n,a,stop.a[1].a[0])
    e.write(f'decimal_scan({sym(data)},&{sym(i)},&{sym(a)},{stop.a[1].a[0]});')
    log(e,'decimal_scan',s)
    return True

def accepts_file_batch(funcs):
    """Batch tasks have just one positional file. Enforce on the typed AST."""
    found=False
    def visit(x):
        nonlocal found
        if isinstance(x,(tuple,list)):return all(visit(v) for v in x)
        if not hasattr(x,'op'):return True
        if x.op in ('serve','archive','lookup','range_report'):return False
        if x.op=='call':
            if x.a[0]=='number':return False
            if x.a[0] in ('read','read_view'):
                if not lit(x.a[1],0):return False
                found=True
        return visit(x.a)
    return all(visit(stmts) for args,t,stmts in funcs.values()) and found

BATCH_DRIVER=r"""
/* Every iteration gets a new argument scope. All worker jobs have joined
   before the view is released. Empty files have no mapping to release. */
int main(int argc,char **argv){
    if(argc<2)fail("batch requires at least one input path");
    ac=1;
    for(int i=1;i<argc;i++){
        av=argv+i;
        namak_batch_item();
        if(files){
            D d=files[0];
            if(d.n){
#ifdef _WIN32
                if(!UnmapViewOfFile(d.p))fail("unmap failed");
#else
                if(munmap((void*)d.p,d.n)!=0)fail("unmap failed");
#endif
            }
            files[0]=(D){0};
        }
        if(ferror(stdout))return 1;
    }
    return fflush(stdout)||ferror(stdout)?1:0;
}
"""

def equal_ranges(e,params,body,sym):
    """Recognize a short-circuit comparison. Preserve fault order for partial spans."""
    if len(body)!=3 or [s.op for s in body]!=['var','while','return']:return False
    k,start=body[0].a
    test,step=body[1].a[:2]
    if not lit(start,0) or test.op!='&&' or len(step)!=1:return False
    if step[0].op!='set' or step[0].a[0] is not k:return False
    add=step[0].a[1]
    if add.op!='+' or add.a[0] is not k or not lit(add.a[1],1):return False
    bound,eq=test.a
    if bound.op!='<' or bound.a[0] is not k or bound.a[1] not in params:return False
    n=bound.a[1];result=body[2].a[0]
    if eq.op!='==' or result.op!='==' or result.a!=(k,n):return False
    values=[]
    for at in eq.a:
        if at.op!='at':return False
        d,i=at.a
        if d not in params or d.t!='bytes' or i.op!='+' or i.a[0] not in params or i.a[1] is not k:return False
        values.extend([sym(d),sym(i.a[0])])
    e.write('return namak17_equal('+','.join(values+[sym(n)])+');')
    log(e,'zero_copy_compare',body[1])
    return True
