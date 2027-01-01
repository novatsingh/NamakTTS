"""Run the packaged APK via the same visible controls a user taps."""
import re, subprocess as sp, time, xml.etree.ElementTree as ET
from pathlib import Path
def adb(*args):
    return sp.check_output(['adb',*map(str,args)])
tts=Path('namaktts.py').exists()
pkg='org.namak.'+('namaktts' if tts else 'namakssr')
apk=next(Path('dist').glob('*.apk'))
print(adb('install','-r',apk))
if tts:
    version=Path('VERSION').read_text().strip()
    assert 'versionName='+version in adb('shell','dumpsys','package',pkg).decode()
    print(adb('install','-r','build/android/check/test.apk'))
    report=adb('shell','am','instrument','-w',pkg+'.check/.SpeechTests').decode()
    print(report,flush=True)
    if 'NAMAK_TEST_OK' not in report:raise RuntimeError('The on-device synthesis suite failed')
    adb('shell','am','force-stop',pkg)
adb('shell','am','start','-W','-n',pkg+'/.MainActivity')
def press(node):
    x,y,r,b=map(int,re.findall('[0-9]+',node.get('bounds')))
    adb('shell','input','tap',(r+x)//2,(b+y)//2)

def wait(label,tap=False):
    deadline=time.monotonic()+110
    tree=''
    while time.monotonic()<deadline:
        try:
            adb('shell','uiautomator','dump','/sdcard/window.xml')
            tree=adb('exec-out','cat','/sdcard/window.xml').decode()
            nodes=list(ET.fromstring(tree).iter('node'))
            # A cold emulator can put the launcher ANR dialog over the test activity.
            title=next((n.get('text') for n in nodes if n.get('resource-id')=='android:id/alertTitle'),None)
            if title=="Pixel Launcher isn't responding":
                resume=next((n for n in nodes if n.get('resource-id')=='android:id/aerr_wait'),None)
                if resume is not None:
                    print('Waiting for Pixel Launcher',flush=True)
                    press(resume)
                    time.sleep(1)
                    continue
            if title and ("isn't responding" in title or 'keeps stopping' in title):
                raise RuntimeError(title)
            for node in nodes:
                if node.get('package')==pkg and label in node.get('text','') and node.get('enabled')=='true':
                    if tap:press(node)
                    print('Verified',label,flush=True)
                    return
        except (sp.CalledProcessError,ET.ParseError):pass
        time.sleep(1)
    print(tree[-3500:])
    raise RuntimeError('UI did not show '+label)
try:
    wait('Generate speech' if tts else 'Transcribe sample',True)
    wait('4.6 seconds' if tts else Path('examples/train.txt').read_text().strip())
    if tts:wait('Play speech',True)
    wait('Save WAV' if tts else 'Save transcript')
    Path('preview.png').write_bytes(adb('exec-out','screencap','-p'))
finally:
    print(adb('logcat','-b','crash','-d').decode()[-2500:])
