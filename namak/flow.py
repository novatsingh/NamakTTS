"""Prove loop fusion, callback independence and checked dense dot products."""
from optimizer import lit
from passes import log,inc
from regions import Graph,Miss
from planner import window

def fusion(body,pos,e,sym):
    if body[pos].op!='for':return 0
    roots=[];outputs=[];graph=None
    for s in body[pos:pos+8]:
        if s.op!='for':break
        i,lo,hi,b=s.a
        if lo.op!='lit' or lo.a[0]>4096 or not hi or hi.op!='call' or hi.a[0]!='len' or len(b)!=1:break
        d=hi.a[1];dest=inc(b[0])
        if d.op!='id' or d.t!='bytes' or not dest or dest in outputs:break
        if not graph:graph=Graph(d,i,lo.a[0])
        if graph.data is not d or graph.first!=lo.a[0]:break
        graph.index=i
        try:r=graph.parse(b[0].a[0])
        except Miss:break
        roots.append(r);outputs.append(dest)
    n=len(roots)
    if n<2:return 0
    fn=e.fresh()+'_many'
    def render(width):
        return graph.emit(width,roots[0],roots)
    e.helpers.append(f"""static void {fn}(void *ptr,U l,U r,int id){{
        Window *w=ptr;const unsigned char *p=w->data.p;
        U i=l+{graph.first},end=r+{graph.first},acc[{n}]={{0}};
#if defined(__AVX512BW__)
        {render(64)}
#elif defined(__AVX2__)
        {render(32)}
#endif
        {render(1)}
        memcpy(w->partial[id],acc,sizeof acc);
    }}""")
    data=sym(graph.data)
    e.begin(f'if({data}.n>{graph.first})')
    e.write(f'Window w={{.data={data}}}; U size={data}.n-{graph.first};int jobs=workers(size,2097152);')
    e.write(f'schedule({fn},&w,size,jobs);')
    for j,dest in enumerate(outputs):e.write(f'for(int k=0;k<jobs;k++){sym(dest)}+=w.partial[k][{j}];')
    e.end()
    log(e,'fused_window_ssa',body[pos],values=graph.values,roots=roots,loops=n)
    return n

def dot(s,e,sym):
    i,lo,hi,b=s.a
    if not lit(lo,0) or not hi or hi.op!='lit' or not 0<hi.a[0]<=16384 or len(b)!=1 or b[0].op!='set':return False
    dest,r=b[0].a
    if dest.t!='u64' or r.op!='+' or r.a[0] is not dest or r.a[1].op!='*':return False
    x,y=r.a[1].a
    if x.op!='at' or x.a[1] is not i or x.a[0].op!='id' or x.a[0].t not in ('bytes','array'):return False
    if y.op!='-' or not lit(y.a[1],128) or y.a[0].op!='at':return False
    model,v=y.a[0].a
    if model.op!='id' or model.t!='bytes' or v.op!='+' or v.a[1] is not i:return False
    start=v.a[0]
    if x.a[0].t=='array':
        if x.a[0] in e.narrow or x.a[0] in e.bits:return False
        mul=start
        if start.op=='+' and start.a[0].op=='lit':mul=start.a[1]
        if mul.op!='*' or mul.a[0].op!='id' or mul.a[0] in (i,dest) or not lit(mul.a[1],hi.a[0]):return False
        offset=e.expr(start)
        e.write(f'{sym(dest)}+=weighted_sum({sym(x.a[0])},{sym(model)},{offset},{hi.a[0]});')
        log(e,'affine_weighted_sum',s,width=hi.a[0])
        return True
    if start.op!='*' or start.a[0].op!='id' or start.a[0] in (i,dest) or not lit(start.a[1],hi.a[0]):return False
    offset=e.expr(start)
    if e.project and e.project[0] is s:
        e.write(f'if(weights) {sym(dest)}+=(U)scores[{sym(e.project[1])}];else')
    e.write(f'{sym(dest)}+=signed_dot({sym(x.a[0])},{sym(model)},{offset},{hi.a[0]});')
    log(e,'unsigned_signed_dot',s,width=hi.a[0])
    return True

def eligible(e,name):
    """Only functions with private stack storage, finite counted loops and no I/O."""
    ps,t,b=e.funcs[name]
    if [p.t for p in ps]!=['bytes','bytes'] or t!='u64':return False
    def local(x,allow_array=False):
        if isinstance(x,(list,tuple)):return all(local(a) for a in x)
        if not hasattr(x,'op'):return True
        if x.op in ('print','serve','text','archive','lookup','range_report','drop','json','print_fixed','while'):return False
        if x.op=='call' and x.a[0] not in ('len','min','max','slice'):
            return allow_array and x.a[0]=='array' and all(local(a) for a in x.a)
        if x.op=='let' and x.a[0].t=='array':
            return x.a[0] in e.fixed and local(x.a[1],True)
        return local(x.a)
    return local(b)

def rows(s,e,sym):
    i,lo,hi,b=s.a
    if not lit(lo,0) or not hi or hi.op!='id' or [x.op for x in b]!=['let','store']:return False
    view,src=b[0].a;dest,idx,call=b[1].a
    if idx is not i or dest in e.bits or dest in e.narrow or call.op!='call' or call.a[0] not in e.funcs:return False
    name=call.a[0]
    if not eligible(e,name) or call.a[1] is not view or call.a[2].op!='id' or call.a[2] is view:return False
    a=window(src,i)
    if not a:return False
    data,width=a
    if name in e.projections and e.projections[name][3]==width:
        n=e.projections[name][2];fn=e.fresh()+'_project'
        e.helpers.append(f"""static U projected_{name}(D,D,const unsigned char *);
static void {fn}(void *ptr,U from,U end,int k){{
    DotBatch *ctx=ptr;Classifier *m=&ctx->rows;
    for(U i=from;i<end;i++)
        m->out[i]=projected_{name}((D){{m->data.p+i*{width},{width}}},m->model,ctx->weights);
}}""")
        e.write(f'dot_batch({sym(data)},{sym(call.a[2])},{sym(dest)},{sym(hi)},{width},{n},{fn});')
        log(e,'packed_dot_bank',s,width=width,outputs=n)
        return True
    fn=e.fresh()+'_map' 
    e.helpers.append(f"""static U fn_{name}(D,D);
static void {fn}(void *ptr,U from,U end,int k){{
    Classifier *m=ptr;
    for(U j=from;j<end;j++)
        m->out[j]=fn_{name}((D){{m->data.p+j*{width},{width}}},m->model);
}}""")
    e.write(f'map_rows({sym(data)},{sym(call.a[2])},{sym(dest)},{sym(hi)},{width},{fn});')
    log(e,'parallel_row_map',s,width=width,callee=name)
    return True

def projection(args,t,body):
    """Find a rectangular bank of independent dot products on function inputs."""
    if t!='u64' or [x.t for x in args]!=['bytes','bytes']:return
    for loop in body:
        if loop.op!='for':continue
        k,lo,hi,b=loop.a
        if not lit(lo,0) or not hi or hi.op!='lit' or not 8<=hi.a[0]<=128 or len(b)<2:continue
        if b[0].op!='var' or b[0].a[1].op!='lit' or b[1].op!='for':continue
        i,start,width,inner=b[1].a
        if not lit(start,0) or not width or width.op!='lit' or not 0<width.a[0]<=16384 or width.a[0]%4:continue
        if len(inner)!=1 or inner[0].op!='set':continue
        dest,r=inner[0].a
        if dest is not b[0].a[0] or r.op!='+' or r.a[0] is not dest or r.a[1].op!='*':continue
        x,y=r.a[1].a
        if x.op!='at' or x.a!=(args[0],i) or y.op!='-' or not lit(y.a[1],128):continue
        if y.a[0].op!='at' or y.a[0].a[0] is not args[1]:continue
        v=y.a[0].a[1]
        if v.op!='+' or v.a[1] is not i or v.a[0].op!='*' or v.a[0].a[0] is not k or not lit(v.a[0].a[1],width.a[0]):continue
        return b[1],k,hi.a[0],width.a[0]

def argmax(s,e,sym):
    """Fuse a bank of affine scores and its stable, strict maximum."""
    c,lo,hi,b=s.a
    if not lit(lo,0) or not hi or hi.op!='lit' or not 1<=hi.a[0]<=128:return False
    if [t.op for t in b]!=['var','for','if']:return False
    acc,bias=b[0].a
    h,l,w,inner=b[1].a
    test,updates,other=b[2].a
    if bias.op!='lit' or not lit(l,0) or not w or not lit(w,32) or len(inner)!=1:return False
    if other or test.op!='>' or test.a[0] is not acc or [u.op for u in updates]!=['set','set']:return False
    best=test.a[1];winner,idx=updates[1].a
    if best.op!='id' or updates[0].a!=(best,acc) or idx is not c or len({acc,c,best,winner})<4:return False
    if inner[0].op!='set' or inner[0].a[0] is not acc:return False
    add=inner[0].a[1]
    if add.op!='+' or add.a[0] is not acc or add.a[1].op!='*':return False
    a,mul=add.a[1].a
    if a.op!='at' or a.a[1] is not h or mul.op!='-' or not lit(mul.a[1],128) or mul.a[0].op!='at':return False
    x=a.a[0];model,offset=mul.a[0].a
    if x.op!='id' or x.t!='array' or x in e.narrow or x in e.bits or model.op!='id' or model.t!='bytes':return False
    if offset.op!='+' or offset.a[1] is not h:return False
    term=offset.a[0];base=0
    if term.op=='+' and term.a[0].op=='lit':base=term.a[0].a[0];term=term.a[1]
    if term.op!='*' or term.a[0] is not c or not lit(term.a[1],32) or base+32*hi.a[0]>=1<<64:return False
    e.write(f'score_max32({sym(x)},{sym(model)},UINT64_C({base}),{hi.a[0]},UINT64_C({bias.a[0]}),&{sym(best)},&{sym(winner)});')
    log(e,'affine_weighted_sum',b[1],width=32)
    log(e,'packed_argmax',s,outputs=hi.a[0],width=32)
    return True
