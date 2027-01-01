"""Offline end-to-end CLI test. All files are temporary."""
from pathlib import Path
import subprocess,sys,wave,tempfile
root=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as tmp:
    out=Path(tmp)/'one.wav'
    command=[sys.executable,root/'namaktts.py',root/'examples/hello.txt',out]
    def read(p):
        with wave.open(str(p)) as w:
            assert (w.getnchannels(),w.getsampwidth(),w.getframerate())==(1,2,24000)
            assert 24000<w.getnframes()<240000
            data=w.readframes(-1)
            assert any(data)
            return data
    subprocess.run(command,check=True)
    single=read(out)
    assert subprocess.run(command,capture_output=True).returncode!=0 and read(out)==single
    other=Path(tmp)/'second.wav'
    subprocess.run(command[:-1]+[other,'--style','calm','--avx2','--jobs','2'],check=True)
    assert read(other)!=single
    assert subprocess.run(command[:-1]+[Path(tmp)/'bad.wav','--jobs','0'],capture_output=True).returncode!=0
    print('Passed default WAV, output protection, two workers, calm style, AVX2 and invalid job count.')

# Regression tests for mixed empty and spoken requests and the bounded service.
from namaktts import Pool, Worker, plan
from service import Service
assert subprocess.check_output([sys.executable,root/'namaktts.py','--version'],text=True).strip()=='NamakTTS '+(root/'VERSION').read_text().strip()
items=plan(root/'tests/21.txt',True)
assert len(items)==21
with Worker() as w, Pool(2) as pool:
    ref=[w.run(t) for t in items]
    assert all(ref) and list(pool.ordered(items))==ref
    assert list(pool.ordered([b' ',b'']*10+items[:2]))==[b'']*20+ref[:2]
    assert list(pool.ordered([b' ',b'']))==[b'',b'']
with Service(1) as svc:
    assert [b for batch in svc.windows(items,limit=8) for b in batch]==ref
    for limit in (0,257):
        try:list(svc.windows(items,limit=limit))
        except ValueError:pass
        else:raise AssertionError('Out-of-range service window was accepted')
print('Passed 21 streaming and batch comparisons, empty requests, window bounds and CLI version.')

with tempfile.TemporaryDirectory() as folder:
    directory = Path(folder)
    base = [root / 'namaktts', root / 'examples/hello.txt']
    positional, named = directory / 'a.wav', directory / 'b.wav'
    subprocess.run(base + [positional, 'calm'], check=True)
    subprocess.run(base + [named, '--style', 'calm'], check=True)
    assert read(positional) == read(named)
    for args in (['unknown'], ['calm', '--style', 'sad']):
        bad = directory / 'bad.wav'
        result = subprocess.run(base + [bad, *args], capture_output=True)
        assert result.returncode == 2 and not bad.exists()
print('Style aliases, conflicts and invalid styles passed')
