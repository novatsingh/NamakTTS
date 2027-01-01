"""Rewrite only after the complete loop and every binding match."""
from optimizer import lit
from passes import inc,log

def offset(node,data,i):
    if node.op!='at' or node.a[0] is not data:return None
    j=node.a[1]
    if j is i:return 0
    if j.op=='-' and j.a[0] is i and j.a[1].op=='lit':return j.a[1].a[0]

def rolling(i,first,data,body):
    if [x.op for x in body]!=['var','for','if']:return
    state,v=body[0].a
    j,l,h,inside=body[1].a
    if not lit(v,0) or not lit(l,0) or not h or h.op!='lit' or not 2<=h.a[0]<=65536:return
    if h.a[0]!=first+1 or len(inside)!=1 or inside[0].op!='set':return
    a,x=inside[0].a
    if a is not state or x.op!='+' or x.a[0] is not a:return
    y=x.a[1]
    if y.op!='at' or y.a[0] is not data or y.a[1].op!='-' or y.a[1].a!=(i,j):return
    test=body[-1].a[0]
    if test.op=='>=' and test.a[0] is state and test.a[1].op=='lit':
        return 'rolling_sum',h.a[0],test.a[1].a[0]

def events(i,first,data,test):
    if test.op=='||' and 0<first<=65536:
        def delta(p,l,r):
            if p.op!='<' or p.a[0].op!='+':return
            a,b=p.a[0].a
            if b.op=='lit' and offset(a,data,i)==l and offset(p.a[1],data,i)==r:return b.a[0]
        x=delta(test.a[0],0,first)
        if x is not None and x<256 and delta(test.a[1],first,0)==x:return 'change_count',first,x
    if not 3<=first<=127 or first%2==0:return
    width=(first+1)//2
    pairs=set()
    def collect(p):
        if p.op=='&&':return collect(p.a[0]) and collect(p.a[1])
        if p.op!='==':return False
        lhs,rhs=p.a
        if rhs.op!='at' or rhs.a[0] is not data or rhs.a[1].op!='lit':return False
        pairs.add((offset(lhs,data,i),rhs.a[1].a[0]))
        return True
    if collect(test) and pairs=={(width-1-k,k) for k in range(width)}:
        return 'prefix_search',width,0

def rewrite(s,e,sym):
    i,lo,hi,body=s.a
    if lo.op!='lit' or not hi or hi.op!='call' or hi.a[0]!='len' or not body:return False
    data=hi.a[1]
    if data.op!='id' or data.t!='bytes':return False
    dest=inc(body[-1])
    if not dest or (body[0].op=="var" and body[0].a[0] is dest):return False
    first=lo.a[0]
    spec=events(i,first,data,body[0].a[0]) if len(body)==1 else rolling(i,first,data,body)
    if not spec:return False
    kind,width,cut=spec
    e.write(f'{sym(dest)}+=stream_exec({sym(data)},{first},{width},UINT64_C({cut}),{kind});')
    log(e,kind,s,width=width,threshold=cut)
    return True

def fill(s,e,sym):
    i,lo,hi,body=s.a
    if not hi or len(body)!=2 or body[0].op!='let' or body[1].op!='store':return False
    key,c=body[0].a
    flags,x,v=body[1].a
    if flags not in e.bits or x is not key or not lit(v,1):return False
    if c.op!='call' or c.a[0] not in e.word_loads or c.a[1].op!='id':return False
    off=c.a[2]
    if off.op!='*' or off.a[0] is not i or not lit(off.a[1],4):return False
    if not lit(lo,1) or hi.op!='+' or hi.a[0].op!='id' or not lit(hi.a[1],1):return False
    end=e.local('u64',e.expr(hi))
    e.write(f'fill_bits({sym(c.a[1])},{sym(flags)},{end});')
    log(e,'private_flag_build',s)
    return True

def recommend(ir):
    # AOT heuristic frozen before timing. Never use a case name or test file.
    ops={x['op'] for x in ir}
    return 'clang-19' if ops.intersection({'packed_dot_bank','affine_weighted_sum','rolling_sum'}) else 'gcc'

def join_flags(tail,e,sym):
    """Fuse only a dead, freshly allocated bitmap and two local reductions."""
    if len(tail)<5 or [x.op for x in tail[:5]]!=['let','for','var','var','for']:return False
    flags,v=tail[0].a
    if v.op!='call' or v.a[0]!='array' or v.a[1].op!='lit' or not lit(v.a[2],0):return False
    size=v.a[1].a[0]
    if not 4096<=size<=33554432:return False
    def used(x):
        if x is flags:return True
        if isinstance(x,(tuple,list)):return any(map(used,x))
        return hasattr(x,'op') and used(x.a)
    if used(tail[5:]):return False
    i,l,h,b=tail[1].a
    j,start,end,probe=tail[4].a
    if not h or not end or not lit(l,1) or h.op!='+' or h.a[0].op!='id' or not lit(h.a[1],1):return False
    if start.op!='+' or start.a[0] is not h.a[0] or not lit(start.a[1],1):return False
    if end.op!='/' or not lit(end.a[1],4) or end.a[0].op!='call' or end.a[0].a[0]!='len':return False
    d=end.a[0].a[1]
    if d.op!='id' or d.t!='bytes':return False
    if [t.op for t in b]!=['let','store'] or [t.op for t in probe]!=['let','if']:return False
    for stmt,idx in [(b[0],i),(probe[0],j)]:
        call=stmt.a[1]
        if call.op!='call' or call.a[0] not in e.word_loads or call.a[1] is not d:return False
        off=call.a[2]
        if off.op!='*' or off.a[0] is not idx or not lit(off.a[1],4):return False
    if b[1].a[:2]!=(flags,b[0].a[0]) or not lit(b[1].a[2],1):return False
    key=probe[0].a[0]
    pred,yes,no=probe[1].a
    if no or pred.op!='==' or not lit(pred.a[1],1) or pred.a[0].op!='at' or pred.a[0].a!=(flags,key):return False
    if [t.op for t in yes]!=['set','set'] or not all(lit(t.a[1],0) for t in tail[2:4]):return False
    count,total=tail[2].a[0],tail[3].a[0]
    if yes[0].a[0] is not count or yes[1].a[0] is not total:return False
    x,y=yes[0].a[1],yes[1].a[1]
    if x.op!='+' or x.a[0] is not count or not lit(x.a[1],1) or y.op!='+' or y.a!=(total,key):return False
    e.write(f'U {sym(count)}=0,{sym(total)}=0;')
    e.write(f'intersection({sym(d)},{sym(h.a[0])}+1,{size},&{sym(count)},&{sym(total)});')
    log(e,'adaptive_intersection',tail[1],domain=size,plans=['checked_sparse','range_split','bitmap'])
    return True
