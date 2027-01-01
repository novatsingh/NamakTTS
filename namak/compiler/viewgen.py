"""Lower the typed UI subset to C++17 for platform hosts."""
from pathlib import Path
import apps

BASE=Path(__file__).with_name('ui')
TYPES={'u64':'U','bool':'bool','str':'Str',None:'void'}
API={'decimal','parse_u64','is_u64','chars','len','contains','starts_with','ends_with','min','max'}|apps.UI.keys()

def string(value):
    return 'Str("'+''.join('\\%03o'%b for b in value)+'",'+str(len(value))+')'

def var(x):return 'v'+str(x.a[0])

def expr(x,funcs):
    op,a=x.op,x.a
    if x.t not in TYPES:x.fail('unsupported UI type '+x.t)
    if op=='lit':
        if x.t=='str':return string(a[0])
        if x.t=='bool':return str(a[0]).lower()
        return 'U('+str(a[0])+'ULL)'
    if op=='id':return var(x)
    if op=='!':return '(!'+expr(a[0],funcs)+')'
    if op in ('call','app'):
        name,*args=a
        if op=='call' and name in funcs:
            fn='fn_'+name
        elif name in API:
            fn={'min':'minimum','max':'maximum'}.get(name,name)
        else:x.fail(name+' is unavailable in native UI programs')
        ts=apps.SIG[name][0] if op=='app' else ['']*len(args)
        values=['fn_'+n.a[0].decode() if t=='handler' else expr(n,funcs) for n,t in zip(args,ts)]
        return fn+'('+','.join(values)+')'
    if op in ('checked_add','checked_sub','checked_mul'):
        return op+'('+expr(a[0],funcs)+','+expr(a[1],funcs)+')'
    if op in ('/','%'):
        return ('divide' if op=='/' else 'modulo')+'('+expr(a[0],funcs)+','+expr(a[1],funcs)+')'
    if op in ('+','-','*','==','!=','<','>','<=','>=','&&','||','&','|','^'):
        return '('+expr(a[0],funcs)+op+expr(a[1],funcs)+')'
    x.fail('unsupported native UI expression '+op)

def block(stmts,funcs):
    lines=[]
    e=lambda x:expr(x,funcs)
    for s in stmts:
        op,a=s.op,s.a
        if op in ('let','var','set'):
            lines.append(('' if op=='set' else 'auto ')+var(a[0])+'='+e(a[1])+';')
        elif op in ('invoke','return'):
            lines.append(('return ' if op=='return' else '')+e(a[0])+';')
        elif op in ('if','while'):
            lines.append(op+'('+e(a[0])+'){'+block(a[1],funcs)+'}')
            if a[2]:lines.append('else{'+block(a[2],funcs)+'}')
        elif op=='for' and a[2]:
            i=var(a[0])
            lines.append('for(U '+i+'='+e(a[1])+',end='+e(a[2])+';'+i+'<end;++'+i+'){'+block(a[3],funcs)+'}')
        else:s.fail('unsupported native UI statement '+op)
    return '\n'.join(lines)

def generate(funcs):
    if not getattr(funcs,'ui',False):raise ValueError('expected a UI program with ui_* controls')
    lines=[(BASE/'core.hpp').read_text(encoding='utf8')]
    for name,(params,ret,body) in funcs.items():
        if ret not in TYPES or any(p.t not in TYPES for p in params):
            raise ValueError('unsupported native signature for '+name)
        args=','.join(TYPES[p.t]+' '+var(p) for p in params)
        lines.append('static '+TYPES[ret]+' fn_'+name+'('+args+'){\n'+block(body,funcs)+'\n}')
    return '\n'.join(lines)+'\n} // namespace namak\n'
