"""Block-local typed loop IR. Identity of resolved bindings, never source names, is used for legality."""
from dataclasses import dataclass

def lit(x,n):
    return x.op=='lit' and x.t=='u64' and x.a==(n,)

@dataclass(frozen=True)
class Fold:
    loop:object
    data:object
    item:object
    dest:object
    value:object
    guard:object

def fold(s):
    if s.op!='for':return
    item,data,end,b=s.a
    if end or data.op!='id' or data.t!='bytes' or len(b)!=1:return
    guard=None
    if b[0].op=='if':
        guard,b,other=b[0].a
        if other or len(b)!=1:return
    if b[0].op!='set':return
    dest,v=b[0].a
    if dest.t!='u64' or v.op!='+' or v.a[0] is not dest:return
    return Fold(s,data,item,dest,v.a[1],guard)

def single(body):
    if len(body)!=3:return
    init,loop,out=body
    f=fold(loop)
    if (f and f.guard and lit(f.value,1) and init.op=='var' and init.a[0] is f.dest
        and lit(init.a[1],0) and out.op=='print' and out.a[0] is f.dest):return f

def pure(x,item):
    if x.op=='id':return x is item
    if x.op=='lit':return x.t in ('u64','bool')
    return x.op in ('+','-','*','|','&','^','==','!=','<','>','>=','<=','&&','||','!') and all(pure(a,item) for a in x.a)

def scalar(x,item):
    if x is item:return 'v'
    if x.op=='lit':return 'UINT64_C('+str(int(x.a[0]))+')'
    if x.op=='!':return '(!'+scalar(x.a[0],item)+')'
    return '('+(' '+x.op+' ').join(scalar(a,item) for a in x.a)+')'

@dataclass(frozen=True)
class Plan:
    op:str
    folds:tuple
    count:object=None
    cuts:object=None
    def describe(self):
        return dict(op=self.op,source=self.folds[0].data.a[1],type='bytes',
                    outputs=[f.dest.a[1] for f in self.folds],lines=[f.loop.line for f in self.folds],
                    arithmetic='u64 wrapping',effect='ordered output' if self.cuts else 'local updates')

def plan(body,i,em):
    s=body[i]
    if s.op!='for':return
    key,cuts,hi,inner=s.a
    if not hi and cuts.t=='bytes' and cuts.op=='id':
        f=single(inner)
        if f and f.guard.op=='>=' and f.guard.a==(f.item,key):
            return Plan('threshold_batch',(f,),cuts=cuts)
    first=fold(s)
    if not first:return
    group=[]
    for other in body[i:i+4]:
        f=fold(other)
        if not f or f.data is not first.data or any(g.dest is f.dest for g in group):break
        if not pure(f.value,f.item) or (f.guard and not pure(f.guard,f.item)):break
        group.append(f)
    if len(group)>1:return Plan('fused_sum',tuple(group))
    if first.guard and lit(first.value,1):
        r=em.static_range(first.item,first.guard)
        if r is not None:return Plan('byte_count',(first,),count=r)

    weights=em.byte_weights(first)
    if weights is not None:return Plan('domain_sum',(first,),count=weights)

def lower(p,e,sym):
    a=p.folds[0]
    d=sym(a.data)
    e.ir.append(p.describe())
    e.notes.append(f'line {a.loop.line}: {p.op} over {a.data.a[1]}')
    if p.cuts:
        e.write(f'reports({d},{sym(p.cuts)});')
    elif p.op=='domain_sum':
        if min(p.count)==max(p.count):
            e.write(f'{sym(a.dest)}+={d}.n*UINT64_C({p.count[0]});')
            return
        def plane(shift):
            k=e.fresh()
            e.write('static const unsigned char '+k+'[256]={'+','.join(str((x>>shift)&255) for x in p.count)+'};')
            return k
        low=plane(0)
        high=plane(8) if max(p.count)>255 else 'NULL'
        e.write(f'{sym(a.dest)}+=lookup_sum({d},{low},{high});')
    elif p.count is not None:
        if isinstance(p.count,bytes):
            k=e.fresh()
            e.write('static const unsigned char '+k+'[256]={'+','.join(map(str,p.count))+'};')
            e.write(f'{sym(a.dest)}+=lookup_count({d},{k});')
        else:
            lo,hi=p.count
            e.write(f'{sym(a.dest)}+=interval({d},{lo},{hi});')
    else:
        name=e.fresh()+'_fusion'
        n=len(p.folds)
        code=[f'static void {name}(void *ptr,U start,U stop,int k){{',
              'Fusion *c=ptr;',f'U sum[{n}]={{0}};',
              'for(U i=start;i<stop;i++){U v=c->data.p[i];']
        for j,f in enumerate(p.folds):
            v=scalar(f.value,f.item)
            if f.guard:v=f'({scalar(f.guard,f.item)}?{v}:0)'
            code.append(f'sum[{j}]+={v};')
        code+=['}',f'for(int j=0;j<{n};j++)c->part[k][j]=sum[j];','}']
        e.helpers.append('\n'.join(code))
        e.begin('')
        e.write(f'Fusion work={{.data={d}}}; int parts=workers({d}.n,1048576);')
        e.write(f'schedule({name},&work,{d}.n,parts);')
        for j,f in enumerate(p.folds):
            e.write(f'for(int k=0;k<parts;k++){sym(f.dest)}+=work.part[k][{j}];')
        e.end()

def partition(stmt,e,sym):
    """Prove forward progress, no trapping operations, and isolated reductions.
    Split at candidate delimiters. Check every worker's actual outgoing cursor."""
    cond,body,_=stmt.a
    if cond.op!='<' or len(body)<2:return False
    cursor,n=cond.a
    data=e.lengths.get(n)
    if data is None or data.t!='bytes' or cursor.op!='id':return False
    def step(s):
        if s.op!='set' or s.a[0] is not cursor:return False
        x=s.a[1]
        return x.op=='+' and x.a[0] is cursor and lit(x.a[1],1)
    if not step(body[0]):return False
    updates={}
    separators=[]
    def expression(x,local,bounded):
        if x.op=='id':return x in local
        if x.op=='lit':return x.t in ('u64','bool')
        if x.op=='at':return bounded and x.a==(data,cursor)
        if x.op=='call' and x.a[0] in ('min','max'):
            return all(expression(a,local,bounded) for a in x.a[1:])
        return x.op in ('+','-','*','|','&','^','==','!=','<','>','>=','<=','&&','||','!') and all(expression(a,local,bounded) for a in x.a)
    def safe(block,local,bounded):
        local=set(local)
        for s in block:
            if s.op in ('let','var'):
                l,r=s.a
                if l.t not in ('u64','bool') or not expression(r,local,bounded):return False
                local.add(l)
            elif s.op=='set':
                l,r=s.a
                if l in local:
                    if not expression(r,local,bounded):return False
                    continue
                if l.t!='u64' or l is cursor:return False
                if r.op=='+' and r.a[0] is l:kind='+'
                elif r.op=='call' and r.a[0]=='max' and r.a[1] is l:kind='max'
                else:return False
                if updates.setdefault(l,kind)!=kind or not expression(r.a[-1],local,bounded):return False
            elif s.op=='if':
                c,left,right=s.a
                check=c.op=='<' and c.a==(cursor,n)
                if not check and not expression(c,local,bounded):return False
                if not safe(left,local,bounded or check) or not safe(right,local,bounded):return False
                bounded=False
            elif s.op=='while':
                c,loop,_=s.a
                if c.op!='&&' or c.a[0].op!='<' or c.a[0].a!=(cursor,n):return False
                pred=c.a[1]
                if not loop or not step(loop[-1]) or not expression(pred,local,True):return False
                if any(x.op=='while' or (x.op=='if' and any(y.op!='set' for y in x.a[1]+x.a[2])) for x in loop[:-1]):return False
                if not safe(loop[:-1],local,True):return False
                if len(loop)==1 and pred.op=='!=' and pred.a[0].op=='at' and pred.a[1].op=='lit':
                    separators.append(pred.a[1].a[0])
                bounded=False
            else:return False
        return True
    if not safe(body[1:],set(),False) or not separators or not 1<=len(updates)<=7:return False
    key=separators[-1]
    if key>255:return False
    name=e.fresh()+'_partition'
    # Emit the original statement semantics inside an isolated worker.
    saved=e.lines,e.level
    e.lines=[];e.level=0
    e.begin(f'static void {name}(void *ptr,U start,U stop,int id)')
    e.write(f'Partitions *p=ptr; D {sym(data)}=p->data; U {sym(n)}={sym(data)}.n;')
    e.write(f'U {sym(cursor)}=start?seek_byte({sym(data)},p->base+start,{key}):p->base;')
    e.write(f'U boundary=seek_byte({sym(data)},p->base+stop,{key});')
    for acc in updates:e.write(f'U {sym(acc)}=0;')
    e.write('U window=1, found=0;')
    e.cached=(data,key)
    e.begin(f'while({sym(cursor)}<boundary)')
    fast_record(body,e,sym,data,cursor,n,key)
    e.block(body)
    e.cached=None
    e.end()
    e.write(f'p->part[id][7]=({sym(cursor)}==boundary);')
    for j,acc in enumerate(updates):e.write(f'p->part[id][{j}]={sym(acc)};')
    e.end()
    e.helpers.append('\n'.join(e.lines))
    e.lines,e.level=saved
    e.ir.append(dict(op='checked_partitions',line=stmt.line,separator=key,reductions={k.a[1]:v for k,v in updates.items()}))
    e.notes.append(f'line {stmt.line}: parallel cursor scan with checked boundaries and serial retry')
    e.begin(f'if({sym(cursor)}<{sym(n)})')
    e.write(f'Partitions job={{.data={sym(data)},.base={sym(cursor)}}};')
    e.write(f'U length={sym(n)}-{sym(cursor)};int parts=workers(length,2097152);')
    e.write(f'schedule({name},&job,length,parts);')
    e.write('bool ok=true;for(int k=0;k<parts;k++)ok=ok && job.part[k][7];')
    e.begin('if(ok)')
    e.begin('for(int k=0;k<parts;k++)')
    for j,(acc,kind) in enumerate(updates.items()):
        v=sym(acc);r=f'job.part[k][{j}]'
        e.write(f'{v}+={r};' if kind=='+' else f'{v}=most({v},{r});')
    e.end()
    e.write(f'{sym(cursor)}={sym(n)};')
    e.end()
    e.end()
    # The original while follows, skipped on success.
    return True

def fast_record(body,e,sym,data,cursor,n,key):
    """Speculate only the prefix ending in a guarded decimal. Replay the
    original reduction and exact final seek when its preconditions hold."""
    import passes
    if [s.op for s in body]!=['set','var','while','if']:return
    col,zero=body[1].a
    cond,steps,_=body[2].a
    if not lit(zero,0) or not e.skip_fields(cond,steps):return
    if cond.a[0].a!=(cursor,n) or cond.a[1].a[0] is not col or not lit(cond.a[1].a[1],2):return
    sep=steps[0].a[0].a[1].a[0]
    check,branch,other=body[3].a
    if other or check.op!='<' or check.a!=(cursor,n) or [x.op for x in branch]!=['if','while']:return
    test,_,positive=branch[0].a
    if test.op!='==' or test.a[0].op!='at' or test.a[0].a!=(data,cursor) or test.a[1].op!='lit':return
    missing=test.a[1].a[0]
    if sep>255 or missing>255 or sep in (46,key):return
    if len(positive)<2 or positive[0].op!='var' or positive[1].op!='while':return
    dest,init=positive[0].a
    if not lit(init,0) or not passes.decimal(positive[1],e,sym,probe=(data,cursor,n,dest,sep)):return
    if any(t.op!='set' or t.a[0] is cursor for t in positive[2:]):return
    scan,step,_=branch[1].a
    if not e.seek(scan,step) or scan.a[0].a!=(cursor,n) or not lit(scan.a[1].a[1],key):return
    e.write('#if defined(__AVX512BW__) && !defined(NAMAK_NO_RECORD)')
    e.begin('')
    e.write('U advance, values[4];')
    e.begin(f'if(boundary-{sym(cursor)}>=288 && record_four({sym(data)}.p+{sym(cursor)}+1,{sep},{key},{missing},&advance,values))')
    e.begin('for(int lane=0;lane<4;lane++)')
    e.write(f'U {sym(col)}=2, {sym(dest)}=values[lane];')
    e.block(positive[2:])
    e.end()
    e.write(f'{sym(cursor)}+=advance;continue;')
    e.end()
    e.write(f'U stop, {sym(dest)};')
    e.begin(f'if(record_value({sym(data)},{sym(cursor)}+1,{sep},{key},{missing},&stop,&{sym(dest)}))')
    e.write(f'U {sym(col)}=2;')
    e.block(positive[2:])
    e.write(f'{sym(cursor)}=stop;continue;')
    e.end();e.end()
    e.write('#endif')
    passes.log(e,'guarded_decimal_record',body[2],skip=2)


def bounded_increments(program):
    """Prove a checked increment cannot exceed the number of loop iterations.

    Only immediately preceding declarations may initialize a candidate. Namak
    passes scalars by value. A single syntactic assignment under conditionals
    and no inner iteration gives at most one increment per trip. Both byte/array
    lengths and exclusive u64 ranges permit at most UINT64_MAX trips.
    """
    proven=set()
    def assignments(body):
        for stmt in body:
            if stmt.op=='set':
                yield stmt.a
            elif stmt.op=='if':
                yield from assignments(stmt.a[1])
                yield from assignments(stmt.a[2])
            elif stmt.op not in ('var','let','print','store'):
                raise ValueError('unhandled control flow')
    for _,_,body in program.values():
        zero=set()
        for stmt in body:
            if stmt.op in ('var','let'):
                var,initial=stmt.a
                if stmt.op=='var' and var.t=='u64' and lit(initial,0):
                    zero.add(var)
                continue
            if stmt.op=='for' and zero:
                try:
                    writes=list(assignments(stmt.a[3]))
                except ValueError:
                    writes=[]
                for var,value in writes:
                    if (var in zero and value.op=='checked_add' and value.a[0] is var
                            and lit(value.a[1],1) and sum(v is var for v,_ in writes)==1):
                        proven.add(value)
            zero.clear()
    return proven
