"""Local SSA for pure Boolean expressions in bounded sliding window reductions."""
from optimizer import lit
from passes import log,inc

class Miss(Exception):pass
class Graph:
    def __init__(self,data,index,first):
        self.data=data
        self.index=index
        self.first=first
        self.values=[]
        self.ids={}
    def value(self,key):
        if key not in self.ids:
            self.ids[key]=len(self.values)
            self.values.append(key)
        return self.ids[key]
    def parse(self,x):
        if x.op in ('&&','||'):
            l,r=map(self.parse,x.a)
            if l==r:return l
            return self.value((x.op,min(l,r),max(l,r)))
        if x.op=='!':return self.value(('!',self.parse(x.a[0])))
        if x.op not in ('==','!=','<','<=','>','>='):raise Miss
        read,v=x.a
        if read.op!='at' or read.a[0] is not self.data or v.op!='lit' or v.a[0]>255:raise Miss
        j=read.a[1];offset=0
        if j is not self.index:
            if j.op!='-' or j.a[0] is not self.index or j.a[1].op!='lit':raise Miss
            offset=j.a[1].a[0]
        if offset>self.first:raise Miss
        return self.value((x.op,self.value(('load',offset)),v.a[0]))
    def emit(self,width,root,roots=None):
        # Optional ASCII set membership via lane-local shuffle. A nonmember
        # maps to a different low nibble. High bytes map to zero and cannot match.
        shuffle=None
        if width==64 and self.first==1 and roots is None and self.values[root][0]=='&&':
            # For two equality tests the mask-carry path below loads only
            # the current block, and imports the preceding byte once per range.
            def members(r,offset):
                t=self.values[r]
                if t[0]=='||':return members(t[1],offset)+members(t[2],offset)
                if t[0]=='==' and self.values[t[1]]==('load',offset) and t[2]<128:return [t[2]]
                raise Miss
            def table(r,offset):
                values=set(members(r,offset))
                if len(values)<2 or len({x%16 for x in values})!=len(values):raise Miss
                slots=[(i+1)%16 for i in range(16)]
                for x in values:slots[x%16]=x
                return '_mm512_broadcast_i32x4(_mm_setr_epi8('+','.join(map(str,slots))+'))'
            try:
                _,left,right=self.values[root]
                a,b=table(left,1),table(right,0)
                shuffle=f"""__m512i ta={a},tb={b};
#pragma GCC unroll 4
for(;i+64<=end;i+=64){{__m512i x=_mm512_loadu_si512(p+i-1),y=_mm512_loadu_si512(p+i);
U l=_mm512_cmpeq_epi8_mask(_mm512_shuffle_epi8(ta,x),x);
U r=_mm512_cmpeq_epi8_mask(_mm512_shuffle_epi8(tb,y),y);
total+=__builtin_popcountll(l&r);}}"""
            except Miss:pass
        # One vector load per block for adjacent byte predicates. The high
        # bit from the preceding mask belongs to the next block's first pair.
        if width==64 and self.first==1 and not roots and len({v[2] for v in self.values if v[0]=="=="})<=4 and all(x[0] in ('load','==','&&','||') for x in self.values):
            chars=sorted(set(v[2] for v in self.values if v[0]=='=='))
            prev={v[2] for v in self.values if v[0]=='==' and self.values[v[1]][1]==1}
            before=[f'U last{c}=i<end && p[i-1]=={c};' for c in sorted(prev)]
            out=['__m512i x=_mm512_loadu_si512(p+i);']
            for c in chars:
                out.append(f'U bits{c}=_mm512_cmpeq_epi8_mask(x,_mm512_set1_epi8((char){c}));')
            for k,v in enumerate(self.values):
                if v[0]=='load':continue
                if v[0]=='==':
                    c=v[2];rhs=f'(bits{c}<<1)|last{c}' if self.values[v[1]][1] else f'bits{c}'
                else:rhs=f'v{v[1]} {v[0][0]} v{v[2]}'
                out.append(f'U v{k}={rhs};')
            for j,r in enumerate(roots or [root]):
                dst=f'acc[{j}]' if roots else 'total'
                out.append(f'{dst}+=__builtin_popcountll(v{r});')
            out.extend(f'last{c}=bits{c}>>63;' for c in sorted(prev))
            return '\n'.join(before)+'\n#pragma GCC unroll 4\nfor(;i+64<=end;i+=64){'+'\n'.join(out)+'}'
        out=[]
        for i,t in enumerate(self.values):
            op,j=t[:2];a=f'v{j}';ty='U'
            if op=='load':
                p=f'p+i-{j}'
                if width==64:ty='__m512i';rhs=f'_mm512_loadu_si512({p})'
                elif width==32:ty='__m256i';rhs=f'_mm256_loadu_si256((const __m256i*)({p}))'
                else:rhs=f'p[i-{j}]'
            elif op=='!':rhs=f'({a} ^ '+{1:'1',32:'UINT32_MAX',64:'UINT64_MAX'}[width]+')'
            elif op in ('||','&&'):rhs=f'{a} {op[0]} v{t[2]}'
            elif width==1:rhs=f'({a} {op} {t[2]})'
            elif width==64:
                flag={'==':0,'<':1,'<=':2,'!=':4,'>=':5,'>':6}[op]
                rhs=f'_mm512_cmp_epu8_mask({a},_mm512_set1_epi8((char){t[2]}),{flag})'
            else:
                b=f'_mm256_set1_epi8((char){t[2]})'
                z=a if op in ('==','!=') else f'_mm256_{"min" if op in ("<=",">") else "max"}_epu8({a},{b})'
                rhs=f'(uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi8({z},{a if z!=a else b}))'
                if op in ('!=','<','>'):rhs+=' ^ UINT32_MAX'
            out.append(f'{ty} v{i}={rhs};')
        if roots is not None:
            for j,r in enumerate(roots):
                out.append(f'acc[{j}]+=__builtin_popcountll(v{r});' if width>1 else f'acc[{j}]+=v{r};')
        else:out.append(f'total+=__builtin_popcountll(v{root});' if width>1 else f'total+=v{root};')
        loop=f'for(;i+{width}<=end;i+={width}){{'+'\n'.join(out)+'}'
        if shuffle is not None:
            return '#ifndef NAMAK_NO_SHUFFLE_SETS\n'+shuffle+'\n#else\n'+loop+'\n#endif'
        return loop
def sliding(s,e,sym):
    index,lo,hi,body=s.a
    if lo.op!='lit' or lo.a[0]>4096 or not hi or hi.op!='call' or hi.a[0]!='len' or len(body)!=1:return False
    data=hi.a[1]
    if data.op!='id' or data.t!='bytes':return False
    dest=inc(body[0])
    if not dest:return False
    graph=Graph(data,index,lo.a[0])
    try:root=graph.parse(body[0].a[0])
    except Miss:return False
    name=e.fresh()+'_window'
    e.helpers.append(f"""static void {name}(void *ptr,U start,U stop,int id){{
        Window *w=ptr;const unsigned char *p=w->data.p;
        U i=start+{graph.first},end=stop+{graph.first},total=0;
#if defined(__AVX512BW__)
        {graph.emit(64,root)}
#elif defined(__AVX2__)
        {graph.emit(32,root)}
#endif
        {graph.emit(1,root)}
        w->partial[id][0]=total;
    }}""")
    e.write(f'{sym(dest)}+=window_run({sym(data)},{graph.first},{name});')
    log(e,'window_ssa',s,first=graph.first,values=graph.values,root=root)
    return True

def probes(s,e,sym):
    """Prove the probe is read-only and the two reductions are independent."""
    i,lo,hi,b=s.a
    if not hi or hi.op!='/' or not lit(hi.a[1],4) or [x.op for x in b]!=['let','if']:return False
    length=hi.a[0]
    if length.op!='call' or length.a[0]!='len' or length.a[1].t!='bytes' or length.a[1].op!='id':return False
    data=length.a[1]
    key,call=b[0].a
    if call.op!='call' or call.a[0] not in e.word_loads or call.a[1] is not data:return False
    offset=call.a[2]
    if offset.op!='*' or offset.a[0] is not i or not lit(offset.a[1],4):return False
    test,body,other=b[1].a
    if other or test.op!='==' or not lit(test.a[1],1) or [x.op for x in body]!=['set','set']:return False
    read=test.a[0]
    if read.op!='at' or read.a[0] not in e.bits or read.a[1] is not key:return False
    a,x=body[0].a;c,y=body[1].a
    if a is c or x.op!='+' or x.a[0] is not a or not lit(x.a[1],1) or y.op!='+' or y.a!=(c,key):return False
    first=e.expr(lo)
    e.write(f'probe_flags({sym(data)},{first},{sym(read.a[0])},&{sym(a)},&{sym(c)});')
    log(e,'parallel_flag_probes',s)
    return True
