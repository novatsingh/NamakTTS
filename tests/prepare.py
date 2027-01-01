"""Verify patch reproducibility and fail closed on changed Atlas sources."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from src.prepare import digest, prepare

with tempfile.TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    for name in ('src', 'namak', 'atlas/engine'):
        shutil.copytree(root / name, sandbox / name)
    shutil.copy(root / 'compile.sh', sandbox)
    subprocess.run(['bash', 'compile.sh', '--prepare-only'], cwd=sandbox, check=True)
    before = digest(sandbox / 'generated')
    expected = (root / 'tests/renderer.sha256').read_text().strip()
    if before != expected:
        raise RuntimeError('Adapted source changed. Inspect the generated renderer.')
    upstream = sandbox / 'atlas/engine'
    with (upstream / 'cpu/model.blood').open('a') as model:
        model.write('// deliberately changed input')
    try:
        prepare(upstream, sandbox / 'generated')
    except ValueError as error:
        assert 'Atlas source changed' in str(error)
    else:
        raise AssertionError('Changed Atlas input was accepted')
    assert digest(sandbox / 'generated') == before
print('Atlas preparation and changed-source rejection passed')
