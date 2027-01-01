"""One short prompt per request. Record fresh CLI process and warm first-chunk costs."""
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from namaktts import Worker

text = root / 'examples/hello.txt'
sentence = text.read_bytes().strip()
cli = []
first = []
with tempfile.TemporaryDirectory() as folder:
    for i in range(25):
        output = Path(folder) / f'{i}.wav'
        start = time.perf_counter()
        subprocess.run([root / 'namaktts', text, output], check=True, stdout=subprocess.DEVNULL)
        cli.append(round((time.perf_counter() - start) * 1000, 3))
        assert output.stat().st_size > 44

with Worker() as worker:
    worker.run(sentence)
    for _ in range(25):
        start = time.perf_counter()
        chunks = worker.stream(sentence)
        chunk = next(chunks)
        first.append(round((time.perf_counter() - start) * 1000, 3))
        assert chunk
        for _ in chunks:
            pass

def stats(values):
    return dict(median=statistics.median(values),
                p95=sorted(values)[math.ceil(.95 * len(values)) - 1], trials=values)

cpu = next(line.split(':', 1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines()
           if line.startswith('model name'))
print(json.dumps(dict(cpu=cpu, fresh_process_wav_ms=stats(cli),
                      warm_first_pcm_ms=stats(first)), indent=2))
