"""Checked region recognition. Match resolved bindings, widths and operations, never filenames."""
from optimizer import lit
from passes import log

def window(x,idx):
    if x.op!='call' or x.a[0]!='slice':return
    _,source,lo,hi=x.a
    if source.op!='id' or lo.op!='*' or hi.op!='*' or lo.a[0] is not idx:return
    if lo.a[1].op!='lit' or not lit(hi.a[1],lo.a[1].a[0]):return
    end=hi.a[0]
    if end.op!='+' or end.a[0] is not idx or not lit(end.a[1],1):return
    w=lo.a[1].a[0]
    if 0<w<=65536:return source,w

def distance(params,b):
    if [x.t for x in params]!=['bytes','bytes'] or [x.op for x in b]!=['var','for','return']:return False
    dest,init=b[0].a
    i,start,end,body=b[1].a
    if not lit(init,0) or not lit(start,0) or not end or end.op!='call' or end.a!=('len',params[0]):return False
    if b[2].a[0] is not dest or [x.op for x in body]!=['let','set']:return False
    d,x=body[0].a
    if x.op!='-' or any(v.op!='at' or v.a!=(p,i) for v,p in zip(x.a,params)):return False
    a,v=body[1].a
    return a is dest and v.op=='+' and v.a[0] is a and v.a[1].op=='*' and v.a[1].a==(d,d)

def nearest(params,b,dist):
    if [x.t for x in params]!=['bytes','bytes'] or [x.op for x in b]!=['var','var','for','return']:return
    label,zero=b[0].a;best,init=b[1].a
    if not lit(zero,0) or not lit(init,2**64-1) or b[-1].a[0] is not label:return
    k,l,h,t=b[2].a
    if not lit(l,0) or not h or h.op!='lit' or not 0<h.a[0]<=4096:return
    if [x.op for x in t]!=['let','let','if']:return
    center,v=t[0].a;score,c=t[1].a
    shape=window(v,k)
    if not shape or shape[0] is not params[1]:return
    if c.op!='call' or c.a[0] not in dist or c.a[1:]!=(params[0],center):return
    test,actions,other=t[2].a
    if test.op!='<' or test.a!=(score,best) or other:return
    if [x.op for x in actions]==['set','set'] and actions[0].a==(best,score) and actions[1].a[0] is label:
        val=actions[1].a[1]
        if val is k:return h.a[0],shape[1],1
        if val.op=='/' and val.a[0] is k and val.a[1].op=='lit' and 0<val.a[1].a[0]<2**31:
            return h.a[0],shape[1],val.a[1].a[0]

def prepare(e):
    e.dist=set()
    e.word_loads=set()
    e.classifiers={}
    for name,(params,ret,body) in e.funcs.items():
        if len(body)==1 and body[0].op=='return' and len(params)==2 and word_shape(body[0].a[0])==tuple(params):e.word_loads.add(name)
        if distance(params,body):e.dist.add(name)
        shape=nearest(params,body,e.dist)
        if shape:e.classifiers[name]=shape

def infer(s,e,sym):
    row,lo,hi,b=s.a
    if not lit(lo,0) or not hi or hi.op!='id' or [x.op for x in b]!=['let','store']:return False
    image,source=b[0].a
    dest,index,call=b[1].a
    if index is not row or call.op!='call' or call.a[0] not in e.classifiers or call.a[1] is not image:return False
    model=call.a[2]
    shape=window(source,row)
    classes,width,div=e.classifiers[call.a[0]]
    if not shape or shape[1]!=width or model.op!='id' or model is image or dest in e.narrow or dest in e.bits:return False
    # Reject out-of-bounds shapes before starting workers. Only this isolated loop writes dest.
    name=e.fresh()+'_centers'
    e.helpers.append(f"""static void {name}(void *ctx,U from,U end,int worker){{
        Classifier *c=ctx;
        for(U i=from;i<end;i++){{
            U best=UINT64_MAX,winner=0;
            for(U k=0;k<{classes};k++){{
                U v=squared((D){{c->data.p+i*{width},{width}}},(D){{c->model.p+k*{width},{width}}});
                if(v<best){{best=v;winner=k;}}
            }}
            c->out[i]=winner/{div};
        }}
    }}""")
    e.write(f'plan_rows({sym(shape[0])},{sym(model)},{sym(dest)},{sym(hi)},{classes},{width},{div},{name});')
    log(e,'parallel_nearest_centroid',s,width=width,classes=classes,label_divisor=div)
    return True

def word_shape(x):
    # A pure little-endian expansion with exactly four byte reads.
    if x.op!='+':return
    terms=[]
    for size in [16777216,65536,256]:
        if x.op!='+' or x.a[1].op!='*' or not lit(x.a[1].a[0],size):return
        terms.append(x.a[1].a[1]);x=x.a[0]
    if x.op!='at':return
    d,i=x.a
    if d.op!='id' or d.t!='bytes' or i.op!='id':return
    for off,t in enumerate(reversed(terms),1):
        if t.op!='at' or t.a[0] is not d or t.a[1].op!='+':return
        j,v=t.a[1].a
        if j is not i or not lit(v,off):return
    return d,i

def packed(e,x,sym):
    shape=word_shape(x)
    if not shape:return
    d,i=shape
    log(e,'checked_little_endian_load',x)
    return e.local('u64',f'load32({sym(d)},{sym(i)})')

def flags(ident,v,tail):
    if v.op!='call' or v.a[0]!='array' or not lit(v.a[2],0) or v.a[1].op!='lit' or v.a[1].a[0]<4096:return False
    def safe(x):
        if x is ident:return False
        if isinstance(x,(tuple,list)):return all(safe(a) for a in x)
        if not hasattr(x,'op'):return True
        if x.op=='store' and x.a[0] is ident:
            return (lit(x.a[2],0) or lit(x.a[2],1)) and safe(x.a[1])
        if x.op=='at' and x.a[0] is ident:return safe(x.a[1])
        if x.op=='call' and x.a==('len',ident):return True
        return safe(x.a)
    return safe(tail)

def masked(s,e,sym):
    pred,left,right=s.a
    if right or pred.op!='==' or not lit(pred.a[1],1) or not left:return False
    elem=pred.a[0]
    if elem.op!='at' or elem.a[0] not in e.bits:return False
    for a in left:
        if a.op!='set':return False
        dest,x=a.a
        if dest.t!='u64' or x.op!='+' or x.a[0] is not dest or x.a[1].op not in ('lit','id'):return False
    bit=e.expr(elem)
    for a in left:
        dest,x=a.a
        e.write(f'{sym(dest)} += {bit} * {e.expr(x.a[1])};')
    log(e,'masked_unsigned_update',s)
    return True
