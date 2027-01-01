"""Signal checks and an optional cross-project round trip on the shipped recordings."""
import argparse
import array
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--asr','--ssr', type=Path, help='Path to an initialized NamakASR checkout')
args = parser.parse_args()
examples = Path(__file__).resolve().parents[1] / 'examples'
reference = (examples / 'hello.txt').read_text().strip()
rows = {}
for file in sorted(examples.glob('*.wav')):
    with wave.open(str(file)) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (24000, 1, 2)
        raw = wav.readframes(wav.getnframes())
        pcm = array.array('h', raw)
        if sys.byteorder == 'big':
            pcm.byteswap()
        assert len(pcm) == wav.getnframes() and any(pcm)
    row = dict(seconds=round(len(pcm) / 24000, 3),
               full_scale_samples=sum(v in (-32768,32767) for v in pcm),
               pcm_sha256=hashlib.sha256(raw).hexdigest())
    if args.asr:
        with tempfile.TemporaryDirectory() as tmp:
            down = Path(tmp) / 'clip.wav'
            subprocess.run(['ffmpeg','-loglevel','error','-i',file,'-ar','16000',
                            '-ac','1','-c:a','pcm_s16le',down],check=True)
            text = subprocess.check_output([args.asr / 'bin/namakssr-avx2',
                args.asr / 'models/namakssr-65m.q8',down], text=True).strip()
            row.update(transcript=text, exact=text == reference)
    rows['natural' if file.stem == 'hello' else file.stem] = row
assert len(set(row['pcm_sha256'] for row in rows.values())) == 9
print(json.dumps(dict(reference=reference, styles=rows),indent=2))
