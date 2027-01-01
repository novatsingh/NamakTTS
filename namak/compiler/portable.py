"""Run a strict console program with a fresh Wasmtime store and no WASI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SOURCE_LIMIT = 64 * 1024
OUTPUT_LIMIT = 32 * 1024
MASK = (1 << 64) - 1


def launch(path, seconds, memory, fuel):
    if not 1 <= seconds <= 30 or not 64 <= memory <= 1024:
        raise ValueError('choose 1..30 seconds and 64..1024 MiB')
    if not 1 <= fuel <= 100_000_000:
        raise ValueError('choose 1..100000000 units of fuel')
    if not path.is_file():
        raise ValueError('choose a regular source file')
    with path.open('rb') as stream:
        source = stream.read(SOURCE_LIMIT + 1)
    if len(source) > SOURCE_LIMIT:
        raise ValueError('source exceeds 64 KiB')
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(LANG='C', TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        if os.name == 'nt':
            env['SystemRoot'] = os.environ['SystemRoot']
        try:
            result = subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                 str(fuel), str(memory)], cwd=tmp, input=source, close_fds=True,
                capture_output=True, env=env, timeout=seconds + 1)
        except subprocess.TimeoutExpired:
            raise ValueError('wall time limit exceeded') from None
    if result.returncode:
        raise ValueError(result.stderr[:1024].decode('utf8', 'replace').strip() or
                         'isolated worker stopped')
    sys.stdout.buffer.write(result.stdout)
    return 0


def execute(source, fuel, memory):
    try:
        import wasmtime as w
    except ImportError:
        raise ValueError('install requirements-isolate.txt in a virtual environment') from None
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import namak
    import ownership
    import policy
    import limited
    import web

    program = namak.Parser(source.decode('utf-8-sig'), checked=True).parse()
    ownership.check(program)
    policy.review(program, set())
    limited.validate(program)
    compiler = web.Module(program)
    binary = compiler.binary()
    literals = tuple(compiler.pool)
    buffer = bytearray()

    def output(value):
        raw = (str(value) + '\n').encode()
        if len(raw) + len(buffer) > OUTPUT_LIMIT:
            raise w.Trap('output exceeds 32 KiB')
        buffer.extend(raw)

    def checked(value):
        if not 0 <= value <= MASK:
            raise w.Trap('unsigned arithmetic overflow')
        return value if value < 1 << 63 else value - (1 << 64)

    def literal(i):
        if not 0 <= i < len(literals):
            raise w.Trap('invalid string index')
        output(literals[i])

    def unsigned(fn):
        return lambda a, b: checked(fn(a & MASK, b & MASK))

    functions = {
        'print_u64': lambda n: output(n & MASK),
        'print_bool': lambda b: output('true' if b else 'false'),
        'print_str': literal,
        'checked_add': unsigned(lambda a, b: a + b),
        'checked_sub': unsigned(lambda a, b: a - b),
        'checked_mul': unsigned(lambda a, b: a * b),
        'min': unsigned(min),
        'max': unsigned(max),
    }
    config = w.Config()
    config.consume_fuel = True
    config.parallel_compilation = False
    engine = w.Engine(config)
    store = w.Store(engine)
    store.set_fuel(fuel)
    store.set_limits(memory_size=memory << 20, table_elements=0,
                     instances=1, tables=0, memories=0)
    module = w.Module(engine, binary)
    linker = w.Linker(engine)
    for imp in module.imports:
        if imp.module != 'namak' or imp.name not in functions:
            raise ValueError('unavailable isolated import ' + imp.name)
        linker.define_func('namak', imp.name, imp.type, functions[imp.name])
    instance = linker.instantiate(store, module)
    instance.exports(store)['main'](store)
    return buffer


if __name__ == '__main__':
    try:
        result = execute(sys.stdin.buffer.read(SOURCE_LIMIT), int(sys.argv[1]), int(sys.argv[2]))
        sys.stdout.buffer.write(result)
    except Exception as exc:
        print('isolate:', (str(exc) or type(exc).__name__)[-800:], file=sys.stderr)
        sys.exit(1)
