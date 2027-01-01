"""Linux-only bounded interpreter. No native compiler, project imports or hosted APIs."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

MAX_SOURCE = 65536
MAX_OUTPUT = 32768


def launch(path, seconds, memory):
    if sys.platform != 'linux':
        raise ValueError('isolate requires Linux and libseccomp2')
    if not 1 <= seconds <= 30 or not 64 <= memory <= 1024:
        raise ValueError('choose 1..30 seconds and 64..1024 MiB')
    if not path.is_file():
        raise ValueError('choose a regular source file')
    with path.open('rb') as f:
        source = f.read(MAX_SOURCE + 1)
    if len(source) > MAX_SOURCE:
        raise ValueError('source exceeds 64 KiB')
    with tempfile.TemporaryDirectory() as tmp:
        try:
            proc = subprocess.run([sys.executable, '-I', '-S', '-B', '-X', 'utf8',
                                   str(Path(__file__).resolve()), str(seconds), str(memory)],
                                  input=source, capture_output=True, cwd=tmp, close_fds=True,
                                  env={'LANG':'C'}, timeout=seconds+1)
        except subprocess.TimeoutExpired:
            raise ValueError('wall time limit exceeded') from None
    if proc.returncode < 0:
        raise ValueError('restricted worker stopped by a resource limit or signal')
    if proc.returncode:
        raise ValueError(proc.stderr[:1024].decode('utf8','replace').strip() or 'worker failed')
    sys.stdout.buffer.write(proc.stdout)
    return 0


def restrict():
    """Install a default-deny syscall filter before parsing any user source."""
    import ctypes as c
    import errno
    lib = c.CDLL('libseccomp.so.2')
    ptr = c.c_void_p
    lib.seccomp_init.argtypes = [c.c_uint32]
    lib.seccomp_init.restype = ptr
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_rule_add.argtypes = [ptr,c.c_uint32,c.c_int,c.c_uint]
    lib.seccomp_load.argtypes = [ptr]
    lib.seccomp_release.argtypes = [ptr]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(0x00050000 | errno.EPERM)  # SCMP_ACT_ERRNO
    if not ctx:
        raise RuntimeError('cannot initialize seccomp')
    try:
        names = ('write close exit exit_group brk mmap munmap mremap madvise mprotect '
                 'futex rt_sigreturn rt_sigaction rt_sigprocmask clock_gettime getpid gettid')
        for name in names.split():
            nr = lib.seccomp_syscall_resolve_name(name.encode())
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x7fff0000, nr, 0) != 0:  # SCMP_ACT_ALLOW
                raise RuntimeError('cannot install syscall policy for '+name)
        if lib.seccomp_load(ctx) != 0:
            raise RuntimeError('kernel refused the syscall policy')
    finally:
        lib.seccomp_release(ctx)


class Console:
    def __init__(self):
        self.data = bytearray()

    def write(self, text):
        raw = text.encode('utf8')
        if len(self.data)+len(raw)>MAX_OUTPUT:
            raise ValueError('output exceeds 32 KiB')
        self.data.extend(raw)
        return len(text)


def validate(program):
    allowed = set('id lit let var set print if while for return call at store drop '
                  'borrow borrow_mut neg ! + - * / % ^ & | == != < > <= >= && || '
                  'checked_add checked_sub checked_mul'.split())
    pure = {'min','max','len','array','farray','bytebuf','float','sqrt64'}

    def check(node):
        if isinstance(node,(list,tuple)):
            for item in node:
                check(item)
        elif hasattr(node,'op'):
            if node.op not in allowed:
                node.fail('operation unavailable in isolate: '+node.op)
            if node.op=='call' and node.a[0] not in program and node.a[0] not in pure:
                node.fail('function unavailable in isolate: '+node.a[0])
            check(node.a)

    for _,_,body in program.values():
        check(body)


def worker():
    import contextlib
    import resource
    import difflib  # Load parser dependencies before syscall restrictions.
    import json
    import encodings.utf_8_sig
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import namak
    import ownership
    seconds, mib = map(int, sys.argv[1:])
    for key,limit in [(resource.RLIMIT_CORE,0),(resource.RLIMIT_CPU,seconds),
                      (resource.RLIMIT_AS,mib<<20),(resource.RLIMIT_FSIZE,0)]:
        resource.setrlimit(key,(limit,limit))
    source = sys.stdin.buffer.read(MAX_SOURCE+1)
    if len(source)>MAX_SOURCE:
        raise ValueError('source exceeds 64 KiB')
    restrict()
    program = namak.Parser(source.decode('utf-8-sig'),checked=True).parse()
    validate(program)
    ownership.check(program)
    out = Console()
    with contextlib.redirect_stdout(out):
        namak.Interpreter(program,[]).run()
    os.write(1, out.data)


if __name__=='__main__':
    try:
        worker()
    except Exception as exc:
        msg = str(exc)[:800] or type(exc).__name__
        os.write(2, ('isolate: '+msg+'\n').encode('utf8','replace'))
        os._exit(1)
    os._exit(0)
