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
