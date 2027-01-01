"""Build in the repository root. Each archive is self-contained."""
from pathlib import Path
import sys, os, subprocess as sp, shutil as sh, platform, zipfile, lzma, hashlib
root=Path(__file__).resolve().parents[1]
os.chdir(root)
tts=Path('namaktts.py').exists()
title='NamakTTS' if tts else 'NamakSSR'
exe=title.lower()
ver=Path('VERSION').read_text().strip() if tts else '2.2.1'
model='namakssr-65m.q8'
models=[Path('atlas/atlas_tts/data')/file for file in ('front.bin','weights.bin')] if tts else [Path('models')/model]
sample=Path('examples/hello.txt' if tts else 'examples/train.wav')
target=sys.argv[1]
build=Path('build')/target
dist=Path('dist')
dist.mkdir(exist_ok=True)
build.mkdir(parents=True,exist_ok=True)
def run(*args,**kw):
    print('+',*map(str,args),flush=True)
    sp.run(list(map(str,args)),check=True,**kw)
def packdata(folder):
    folder.mkdir(exist_ok=True,parents=True)
    for p in [*models,sample]:sh.copy(p,folder)
    if tts:
        for p in Path('atlas/licenses').glob('*.txt'):
            sh.copy(p,folder/('atlas-'+p.name))
    for p in ['LICENSE','NOTICE']+(['native/BLOOD-LICENSE','native/THIRD-PARTY-NOTICES.md','native/UNICODE-LICENSE.txt','atlas/NOTICE','atlas/LICENSE'] if tts else ['licenses/SpeedASR.txt','LICENSES.txt']):
        sh.copy(p,folder/('atlas-'+Path(p).name if p.startswith('atlas/') else Path(p).name))
if target=='objects':
    if not tts:sys.exit()
    bitcode=build/'voice.bc'
    bitcode.write_bytes(lzma.decompress(Path('native/voice.bc.xz').read_bytes()))
    for tag,triple in {'windows':'x86_64-w64-windows-gnu','mac':'aarch64-apple-macos11','intel':'x86_64-apple-macos11','arm64-v8a':'aarch64-linux-android26','x86_64':'x86_64-linux-android26'}.items():
        run(os.environ.get('LLC','llc-19'),'-O1','-relocation-model=pic','-filetype=obj','-mtriple='+triple,bitcode,'-o',build/(tag+'.o'))
    sys.exit()
if not tts:
    run(sys.executable,'model.py')
    run(sys.executable,'native/prepare.py',build)
def compile_app(cc,tag,out,flags):
    args=['-std=gnu11','-O3','-fno-strict-aliasing','-Inative','-I'+str(build),*flags,'native/engine.c']
    if tts:args.extend(['-DNAMAKTTS_VERSION="'+ver+'"',Path('build/objects')/(tag+'.o')])
    else:args+=['-iquote','src','src/audio.c','-ffast-math']
    run(cc,*args,'-lm','-o',out)
if target=='android':
    import android
    android.package(title,ver,build,dist,packdata,compile_app)
    sys.exit()
folder=build/title
packdata(folder)
if target=='windows':
    compile_app('gcc','windows',folder/(exe+'.exe'),['-static','-Wl,--stack,16777216','-s'])
elif target=='mac':
    for tag,arch in [('mac','arm64'),('intel','x86_64')]:
        compile_app('clang',tag,build/tag,['-arch',arch,'-mmacosx-version-min=11.0','-Wl,-stack_size,0x1000000'])
    run('lipo','-create',build/'intel',build/'mac','-output',folder/exe)
    run('codesign','--force','-s','-',folder/exe)
else:raise SystemExit('unknown target')
# Smoke test the actual shipping executable in a directory with spaces.
import tempfile, wave, array
with tempfile.TemporaryDirectory(prefix='Namak test ') as tmp:
    test=Path(tmp)/'speech'
    sh.copytree(folder,test)
    app=test.resolve()/(exe+('.exe' if target=='windows' else ''))
    result='output.wav' if tts else 'output.txt'
    run(app,sample.name,result,cwd=test)
    if tts:
        def pcm(path):
            with wave.open(str(path)) as w:
                assert w.getframerate()==24000 and w.getnchannels()==1 and w.getsampwidth()==2
                return array.array('h',w.readframes(w.getnframes()))
        a,b=pcm(test/result),pcm('examples/hello.wav')
        assert len(a)==len(b)
        corr=sum(x*y for x,y in zip(a,b))/(sum(x*x for x in a)*sum(y*y for y in b))**.5
        print('Reference waveform correlation',corr)
        assert corr>.80
        run(app,sample.name,'calm.wav','calm',cwd=test)
        assert pcm(test/'calm.wav')!=a
        import regression
        regression.desktop(app,test,ver)
    else:
        assert (test/result).read_text().strip()==Path('examples/train.txt').read_text().strip()
        print('Transcript matched reference')
    before=(test/result).read_bytes()
    assert sp.run([app,sample.name,result],cwd=test).returncode!=0 and (test/result).read_bytes()==before
    print('Native example sensitivity and file protection checks passed on',platform.platform(),platform.machine())
ext='wav' if tts else 'txt'
if target=='windows':
    launcher=folder/'Start.cmd'
    launcher.write_bytes(('@echo off\ncd /d "%~dp0"\nset "source=%~1"\nif not defined source set "source='+sample.name+'"\nset "out=Result-%RANDOM%-%RANDOM%.'+ext+'"\n'+exe+'.exe "%source%" "%out%"\nif errorlevel 1 (pause) else (start "" "%out%")\n').replace('\n','\r\n').encode())
else:
    launcher=folder/'Start.command'
    launcher.write_text('#!/bin/bash\ncd "$(dirname "$0")" || exit 1\nout="Result-$RANDOM-$RANDOM.'+ext+'"\n./'+exe+' "${1:-'+sample.name+'}" "$out" && open "$out"\n')
    launcher.chmod(0o755)
manual=('Use a plain UTF-8 text file up to 4096 bytes. The output is 24 kHz mono WAV.' if tts else 'Use 16 kHz mono PCM16 WAV or MPEG-1 Layer III MP3. The output is a text file.')
(folder/'START-HERE.txt').write_text(f'{title} {ver}\n\nExtract the complete folder first. Run {launcher.name} to try {sample.name}.\n{manual}\n\nFrom a terminal in this folder, run\n./{exe} {sample.name} result.{ext}\nUse a new output name each time.\n\nhttps://github.com/novatsingh/{exe}\n')
label='Windows-x64' if target=='windows' else 'macOS-Universal'
with zipfile.ZipFile(dist/f'{title}-{ver}-{label}.zip','w',zipfile.ZIP_DEFLATED) as z:
    for file in folder.iterdir():z.write(file,arcname=title+'/'+file.name)
