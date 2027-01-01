"""Compare the local rebuild and a reference worker on the same CPU."""
import hashlib
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from namaktts import Worker

prompts = [s.strip() for s in (root / 'tests/21.txt').read_text().splitlines() if s.strip()]
if len(prompts) != 21:
    raise ValueError('Expected 21 prompts')
for n, prompt in enumerate(prompts, 1):
    with Worker(exe=Path(sys.argv[1]).resolve()) as reference, Worker() as candidate:
        a = reference.run(prompt)
        b = candidate.run(prompt)
        if not a or a != b:
            raise RuntimeError(f'PCM mismatch on prompt {n}')
        print(n, hashlib.sha256(b).hexdigest())
