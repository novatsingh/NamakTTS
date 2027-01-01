"""Exercise the shipped desktop program with the same 21 English scripts."""
from pathlib import Path
import array, json, subprocess, wave, sys

def fixtures():
    text = [s.strip() for s in Path('tests/21.txt').read_text(encoding='utf-8').splitlines() if s.strip()]
    frames = json.loads(Path('native/frames.json').read_text())
    assert len(text) == len(frames) == 21
    return list(zip(text, frames))

def desktop(app, folder, version):
    assert subprocess.check_output([app, '--version'], cwd=folder, text=True).strip() == 'NamakTTS ' + version
    sizes = []
    def render(src, dest, style):
        subprocess.run([app, src, dest, style], cwd=folder, check=True, stdout=subprocess.DEVNULL)
        with wave.open(str(folder / dest), 'rb') as f:
            assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (24000,1,2)
            data = array.array('h', f.readframes(f.getnframes()))
            assert len(data) == f.getnframes()
        if sys.byteorder != 'little':
            data.byteswap()
        assert data and 256 < max(map(abs, data)) < 32767
        return data
    for i, (line, count) in enumerate(fixtures(), 1):
        (folder / 'script.txt').write_text(line, encoding='utf-8')
        audio = render('script.txt', f'script-{i}.wav', 'natural')
        assert abs(len(audio)-count) <= 1024, (i, len(audio), count)
        sizes.append(len(audio))
    styles='natural calm happy serious excited sad angry afraid disgusted'.split()
    voices={render('hello.txt', f'style-{s}.wav', s).tobytes() for s in styles}
    assert len(voices)==len(styles)
    print('Passed 21/21 prompts, 9/9 distinct styles, no clipping, 24 kHz mono.',sum(sizes),'frames')
    subprocess.run([app, 'hello.txt', 'flag.wav', '--style', 'calm'], cwd=folder, check=True)
    assert (folder / 'flag.wav').read_bytes() == (folder / 'style-calm.wav').read_bytes()
    bad = subprocess.run([app, 'hello.txt', 'bad.wav', 'unknown'], cwd=folder)
    assert bad.returncode == 2 and not (folder / 'bad.wav').exists()
