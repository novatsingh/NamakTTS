"""Interprocedural value numbering for total scalar functions, including conditional joins."""
from passes import log
import operator
fold={'+':operator.add,'-':operator.sub,'*':operator.mul,'&':operator.and_,'|':operator.or_,
      '^':operator.xor,'!':operator.not_,'&&':operator.and_,'||':operator.or_,
      '<':operator.lt,'>':operator.gt,'>=':operator.ge,'<=':operator.le,'==':operator.eq,'!=':operator.ne}
class Miss(Exception):pass
ops={'&','|','^','+','-','*','==','!=','<=','>=','<','>','&&','||','!'}
class Builder:
    def __init__(self,e):
        self.e=e;self.ids={};self.nodes=[];self.budget=600
    def intern(self,key):
        op,t,*args=key
        if op=='select' and self.nodes[args[0]][0]=='lit':
            return args[1] if self.nodes[args[0]][2] else args[2]
        if op in fold:
            nodes=[self.nodes[v] for v in args]
            if all(a[0]=='lit' for a in nodes):
                value=fold[op](*(x[2] for x in nodes))
                return self.intern(('lit',t,int(value)&((1<<64)-1)))
            if len(args)==2 and args[0]==args[1]:
                if op in ('&','|','&&','||'):return args[0]
                if op in ('-','^','<','>','!='):return self.intern(('lit',t,0))
                if op in ('<=','>=','=='):return self.intern(('lit',t,1))
        if key not in self.ids:self.ids[key]=len(self.nodes);self.nodes.append(key)
        return self.ids[key]
    def expr(self,x,env):
        self.budget-=1
        if self.budget<0 or x.t not in ('bool','u64'):raise Miss
        op=x.op
        if op=='lit':return self.intern((op,x.t,int(x.a[0])))
        if op=='id':
            if x not in env:raise Miss
            return env[x]
        if op=='call' and x.a[0] in self.e.funcs:
            args=[self.expr(y,env) for y in x.a[1:]]
            return self.function(x.a[0],args)
        if op not in ops:raise Miss
        args=[self.expr(y,env) for y in x.a]
        if op in ('+','*','|','&','^','==','!=','&&','||'):args.sort()
        return self.intern((op,x.t,*args))
    def block(self,b,env):
        for x in b:
            if x.op in ('let','var','set'):env[x.a[0]]=self.expr(x.a[1],env)
            elif x.op=='if':
                c=self.expr(x.a[0],env)
                a=env.copy();z=env.copy()
                self.block(x.a[1],a);self.block(x.a[2],z)
                for k in env:
                    if a[k]!=z[k]:env[k]=self.intern(('select',k.t,c,a[k],z[k]))
                    else:env[k]=a[k]
            else:raise Miss
    def function(self,name,args):
        params,t,b=self.e.funcs[name]
        if t not in ('bool','u64') or any(p.t not in ('bool','u64') for p in params) or not b or b[-1].op!='return':raise Miss
        env=dict(zip(params,args));self.block(b[:-1],env)
        return self.expr(b[-1].a[0],env)
def lower(e,name,sym):
    if name=='main':return False
    ps,t,b=e.funcs[name]
    if len(b)<2 and len(ps)<2:return False
    g=Builder(e)
    try:result=g.function(name,[g.intern(('arg',x.t,sym(x))) for x in ps])
    except (Miss,RecursionError):return False
    needed={result}
    for i in reversed(range(len(g.nodes))):
        if i in needed and g.nodes[i][0] not in ('arg','lit'):needed.update(g.nodes[i][2:])
    for i,node in enumerate(g.nodes):
        if i not in needed:continue
        op,typ,*args=node
        if op=='arg':v=args[0]
        elif op=='lit':v=f'UINT64_C({args[0]})'
        else:
            a=['v'+str(j) for j in args]
            if op=='select':v=f'{a[0]}?{a[1]}:{a[2]}'
            elif op=='!':v='!'+a[0]
            else:v=op.join(a)
        ty='bool' if typ=='bool' else 'U'
        e.write(f'{ty} v{i}={v};')
    e.write(f'return v{result};')
    log(e,'scalar_ssa',b[-1],function=name,graph=g.nodes,live=sorted(needed),result=result)
    return True
