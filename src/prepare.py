"""Apply the reviewed Atlas delta to a verified clean source tree."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'namak'))
from tensor.depth3 import emit as depth_kernel


def digest(folder):
    total = hashlib.sha256()
    for path in sorted(folder.rglob('*')):
        if path.is_file():
            total.update(path.relative_to(folder).as_posix().encode() + b'\0')
            total.update(hashlib.sha256(path.read_bytes()).digest())
    return total.hexdigest()


def prepare(upstream, output):
    if digest(upstream) != 'd6dd0fe9d3cb50e23d112bcea034ef5cd432d3366b1d33ae8cc028f613e95657':
        raise ValueError('Atlas source changed. Review src/atlas.patch before updating the pin.')
    kernels = {
        'VOICE': (ROOT / 'voice.h').read_text(),
        'BULK': (ROOT / 'src/bulk.c').read_text(),
        'INTENT': (ROOT / 'src/intent.blood').read_text(),
        'DEPTH': depth_kernel(),
    }
    for name in ('ring6', 'overlap', 'osc3', 'grid7', 'frames8'):
        kernels[name.upper()] = (ROOT / 'namak/tensor' / (name + '.h.in')).read_text()

    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        stage = Path(tmp) / 'source'
        shutil.copytree(upstream, stage)
        subprocess.run(['git', 'apply', '--whitespace=nowarn',
                        '--directory=' + stage.relative_to(ROOT).as_posix(),
                        'src/atlas.patch'], cwd=ROOT, check=True)
        for target in ('cpu/x86.c', 'front/clause.blood'):
            path = stage / target
            text = path.read_text()
            for key in list(kernels):
                marker = '@@NAMAK_' + key + '@@'
                if marker in text:
                    if text.count(marker) != 1:
                        raise ValueError('Duplicate insertion point for ' + key)
                    text = text.replace(marker, kernels.pop(key).removesuffix("\n"))
            if '@@NAMAK_' in text:
                raise ValueError('Unresolved kernel in ' + target)
            path.write_text(text)
        if kernels:
            raise ValueError('Missing insertion points: ' + ', '.join(kernels))
        if output.exists():
            shutil.rmtree(output)
        stage.rename(output)


if __name__ == '__main__':
    prepare(ROOT / 'atlas/engine', ROOT / 'generated')
