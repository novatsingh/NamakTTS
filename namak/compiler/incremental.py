"""Local, content-addressed native build cache for explicit dynamic GCC/Clang builds."""
from pathlib import Path
from hashlib import sha256
import json,os,shutil,sys,platform,subprocess,tempfile
def key(ns,compiler,flags,libs,code):
    if not ns.incremental:return
    if ns.link!='dynamic' or ns.train or Path(compiler).stem=='zig':
        raise ValueError('--incremental requires --link dynamic and a system C compiler without --train')
    identity=subprocess.check_output([compiler,'--version'])
    # Dependency expansion includes headers selected by the target flags.
    headers=subprocess.check_output([compiler,*flags,'-E','-P','-x','c','-'],input=code.encode())
    details=[ns.cache_objects,sys.platform,platform.machine(),platform.release(),compiler,flags,libs,os.environ.get('LIBRARY_PATH'),os.environ.get('PATH')]
    digest=sha256(identity+headers+code.encode()+json.dumps(details).encode()).hexdigest()
    root=Path(os.environ.get('NAMAK_CACHE',Path.home()/'.cache'/'namak'/'0.19'))
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    return root/digest
def copy(src,dst):
    with tempfile.TemporaryDirectory(dir=dst.parent) as d:
        tmp=Path(d)/'output'
        shutil.copyfile(src,tmp);tmp.chmod(0o755);os.replace(tmp,dst)
def restore(k,out):
    if not k or not k.is_file() or not k.with_suffix('.sha256').is_file():return False
    if sha256(k.read_bytes()).hexdigest()!=k.with_suffix('.sha256').read_text():return False
    copy(k,out);print('NAMAK cache hit',file=sys.stderr);return True
def save(k,exe):
    if k:
        copy(exe,k)
        with tempfile.TemporaryDirectory(dir=k.parent) as d:
            p=Path(d)/'stamp';p.write_text(sha256(exe.read_bytes()).hexdigest());os.replace(p,k.with_suffix('.sha256'))

def parts19(ns, cc, flags, libs, code, exe, runtime):
    # Accept only independently compilable scalar helpers without global state.
    import re
    if libs or os.name != 'posix':
        return False
    pattern = r'^static ((?:U|bool|double) fn_\w+\([^\n]*\)) \{\n(.*?)^\}'
    allowed = r'U|bool|double|true|false|for|while|if|else|return|break|continue|local\d+|tmp\d+|UINT64_C|finite_result|least|most|sqrt|nonzero'
    units = []
    def split(match):
        signature, body = match.groups()
        names = re.findall(r'[a-zA-Z_]\w*', re.sub(r'fn_\w+', '', signature) + ' ' + body)
        if not all(re.fullmatch(allowed, x) for x in names):
            return match[0]
        units.append(runtime + '\n' + match[0][7:] + '\n')
        return signature + ';'
    main = re.sub(pattern, split, code, flags=re.M | re.S)
    if not units:
        return False
    # On short sources preprocessing, splitting and linking cost more than
    # compiling one translation unit. Keep only the executable cache there.
    if not ns.cache_objects and len(units)<4 and len(code)-len(runtime)<8192:
        print('NAMAK small program: whole executable cache',file=sys.stderr)
        return False
    runtime_key=key(ns,cc,flags,libs,runtime)
    objects = []
    hits = 0
    for i, unit in enumerate(units + [main]):
        out = exe.parent / ('part%d.o' % i)
        objects.append(str(out))
        # Separate namespace for objects and executables. Include the expanded
        # runtime, compiler identity, flags and generated code in each key.
        # Whitelisted scalar bodies have no includes or preprocessor directives.
        # The shared preprocessed header is sufficient for those bodies.
        if unit is main:
            tag=key(ns,cc,flags,libs,unit)
        else:
            tag=runtime_key.with_name(sha256(runtime_key.name.encode()+unit.encode()).hexdigest())
        tag=tag.with_name('obj19-'+tag.name)
        stamp = tag.with_suffix('.sha256')
        if tag.is_file() and stamp.is_file() and sha256(tag.read_bytes()).hexdigest() == stamp.read_text():
            copy(tag, out)
            hits += 1
        else:
            subprocess.run([cc,*flags,'-c','-x','c','-','-o',str(out)], input=unit.encode(), check=True)
            save(tag, out)
    subprocess.run([cc,*flags,*objects,*libs,'-lm','-o',str(exe)],check=True)
    print(f'NAMAK objects: reused={hits} rebuilt={len(objects)-hits}', file=sys.stderr)
    return True
