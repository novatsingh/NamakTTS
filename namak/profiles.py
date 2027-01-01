"""Native build decisions. Never inspect paths, benchmark names or measured results."""
from pathlib import Path
import os,sys,shutil,platform
MODES=('safe','release','turbo','tiny')
def options(q):
    g=q.add_mutually_exclusive_group()
    for name,help_ in zip(MODES,('Conservative checked lowering and stack protection','Optimized checked build (default)','Host tuning and relaxed floating-point traps','Optimize the linked program for size')):
        g.add_argument('--'+name,dest='mode',action='store_const',const=name,help=help_)
    q.set_defaults(mode='release')
def configure(ns):
    if not hasattr(ns,'mode'):return
    if ns.fp=='ieee' and ns.mode in ('safe','tiny'):raise ValueError('this mode requires --fp checked')
    ns.fp=ns.fp or ('ieee' if ns.mode=='turbo' else 'checked')
    if ns.mode=='safe':ns.plain=True
    if ns.cmd=='build':
        ns.cpu=ns.cpu or ('native' if ns.mode=='turbo' else 'portable')
        if ns.o is None:ns.o=ns.file.with_suffix('.exe' if os.name=='nt' else '')
        if ns.cache_objects:ns.incremental=True
        if ns.train_arg:ns.train=(ns.train or [])+ns.train_arg
        if ns.link=='auto' and (ns.incremental or ns.mode in ('tiny','turbo','safe') or ns.train):ns.link='dynamic'
        if ns.link=='musl' and ns.mode!='release':raise ValueError('explicit musl requires --release')
def preferred(ns,emitter,code,default):
    if ns.train or os.name=='nt' or ns.mode in ('safe','tiny'):return 'gcc'
    # Closed floating loops containing checked arithmetic benefit from LLVM's
    # scheduling. Avoid this heuristic for string and integer-only programs.
    body=code[code.rfind('static inline U namak17_load24le'):]
    # LLVM often simplifies serial byte-scanning loops with checked loads.
    # Match actual C calls, not identifiers containing the letters 'at'.
    import re
    main=body.split('int main(int argc')[-1]
    if 'for(;;)' in main and re.search(r'\bat\(',main):
        for c in ('clang-19','clang'):
            if shutil.which(c):return c
    if ns.mode=='turbo':return 'gcc'
    if body.count('finite_result(')>=4 and 'for(' in body:
        for c in ('clang-19','clang'):
            if shutil.which(c):return c
    return default
def tune(ns,cc,code):
    mode=ns.mode;gcc='gcc' in Path(cc).stem
    flags=['-std=c11',dict(tiny='-Os',safe='-O1').get(mode,'-O3'),'-ffp-contract=off','-fno-math-errno']
    if mode=='safe' and os.name!='nt':flags+=['-fstack-protector-strong','-fno-strict-aliasing','-fno-delete-null-pointer-checks']
    if mode=='tiny':
        flags+=['-ffunction-sections','-fdata-sections']
        if sys.platform=='linux':flags+=['-Wl,--gc-sections','-s']
        elif os.name=='nt':flags+=['-s']
    if mode=='turbo':
        flags+=['-funroll-loops']
        if gcc:flags+=['--param','max-completely-peeled-insns=4096','--param','max-peel-times=8','-finline-functions','-fipa-cp-clone']
    if (mode in ('tiny','turbo') and gcc and not ns.incremental and not ns.train):flags+=['-flto']
    return flags

def proven(e,arr,idx):
    if not e.opt or arr.op!='id' or arr.t not in ('bytebuf','farray'):return False
    n=e.fixed.get(arr)
    if idx.op=='lit' and n is not None:return idx.a[0]<n
    bound=e.bounded.get(idx)
    if not bound:return False
    if bound.op=='lit' and n is not None:return bound.a[0]<=n
    if bound.op=='call' and bound.a[0]=='len':return bound.a[1] is arr
    return bound.op=='id' and e.lengths.get(bound) is arr

def vector(e,stmt,sym):
    # farray storage never has an offset view. Identical aliases are safe for
    # pointwise operations, while shifted and cross-index uses stay scalar.
    i,lo,hi,body=stmt.a
    if not hi or lo.op!='lit' or lo.a[0]!=0 or len(body)!=1 or body[0].op!='store':return False
    dst,key,value=body[0].a
    if dst.t!='farray' or key is not i or value.op not in ('+','-','*'):return False
    if not (hi.op=='call' and hi.a[0]=='len' and hi.a[1] is dst):return False
    if any(x.op!='at' or x.a[0].op!='id' or x.a[1] is not i for x in value.a):return False
    a,b=[sym(x.a[0]) for x in value.a]
    op='+-*'.index(value.op)
    e.write(f'namak19_map({sym(dst)},{a},{b},{op},{int(not e.ieee)});')
    e.ir.append(dict(op='pointwise_f64',line=stmt.line))
    e.notes.append(f'line {stmt.line}: pointwise f64, disjoint ranges with scalar tail')
    return True
