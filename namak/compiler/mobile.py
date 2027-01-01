"""Android SDK/NDK build pipeline. The preview certificate never leaves the temporary folder."""
import os, platform, re, secrets, shutil, subprocess, tempfile, zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr
from viewgen import BASE,generate

def identity(ns):
    app_id=ns.app_id or 'org.namak.'+ns.file.stem.lower()
    if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)+',app_id):
        raise ValueError('supply a dotted application ID with --app-id')
    title=ns.title or ns.file.stem.title()
    if not title.strip() or title[0] in '@?' or any(ord(c)<32 for c in title):
        raise ValueError('invalid application title')
    return app_id,title

def build(funcs,ns,version):
    if not ns.o or ns.o.suffix!='.apk':raise ValueError('use -o new.apk')
    if ns.o.exists():raise ValueError('output already exists')
    app_id,title=identity(ns)
    source=generate(funcs)
    sdk=os.getenv('ANDROID_HOME') or os.getenv('ANDROID_SDK_ROOT')
    ndk=os.getenv('ANDROID_NDK_HOME') or os.getenv('ANDROID_NDK_ROOT')
    if not sdk or not ndk:raise ValueError('set ANDROID_HOME and ANDROID_NDK_HOME')
    sdk=Path(sdk)
    tools=sdk/'build-tools/35.0.0'
    jar=sdk/'platforms/android-35/android.jar'
    host={'Darwin':'darwin','Windows':'windows','Linux':'linux'}.get(platform.system())
    if not host:raise ValueError('unsupported NDK host')
    cc=Path(ndk)/'toolchains/llvm/prebuilt'/(host+'-x86_64')/'bin'/('clang++.exe' if os.name=='nt' else 'clang++')
    def run(*cmd,**kw):
        subprocess.run([str(x) for x in cmd],check=True,**kw)
    def tool(name):
        return tools/(name+('.bat' if name in ('d8','apksigner') else '.exe')) if os.name=='nt' else tools/name
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp)
        src=d/'app.cpp'
        src.write_text(source+(BASE/'bridge.cpp').read_text(),encoding='utf8')
        for abi,triple in [('arm64-v8a','aarch64'),('x86_64','x86_64')]:
            lib=d/'lib'/abi/'libnamak.so'
            lib.parent.mkdir(parents=True)
            run(cc,'--target='+triple+'-linux-android26','-std=c++17','-Oz','-shared','-fPIC',
                '-static-libstdc++','-fvisibility=hidden','-Wl,-z,max-page-size=16384',
                '-Wl,--no-undefined','-Wl,-s',src,'-o',lib)
        manifest=d/'AndroidManifest.xml'
        major,minor,patch=map(int,version.split('.'))
        code=major*1000000+minor*1000+patch
        manifest.write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{app_id}" android:versionCode="{code}" android:versionName="{version}">
    <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/>
    <application android:label={quoteattr(title)} android:allowBackup="false" android:theme="@android:style/Theme.Material.Light.NoActionBar" android:icon="@drawable/icon" android:extractNativeLibs="true">
        <activity android:name="org.namak.runtime.MainActivity" android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN"/>
                <category android:name="android.intent.category.LAUNCHER"/>
            </intent-filter>
        </activity>
    </application>
</manifest>''',encoding='utf8')
        classes=d/'classes'
        classes.mkdir()
        run('javac','-encoding','UTF-8','--release','11','-classpath',jar,'-d',classes,BASE/'MainActivity.java')
        run(tool('d8'),'--lib',jar,'--min-api','26','--output',d,*classes.rglob('*.class'))
        run(tool('aapt2'),'compile','--dir',BASE/'res','-o',d/'resources.zip')
        run(tool('aapt2'),'link','-I',jar,'--manifest',manifest,'-o',d/'app.apk',d/'resources.zip')
        with zipfile.ZipFile(d/'app.apk','a',zipfile.ZIP_DEFLATED) as apk:
            for f in [d/'classes.dex',*d.glob('lib/*/*.so')]:apk.write(f,f.relative_to(d))
        run(tool('zipalign'),'-f','-P','16','4',d/'app.apk',d/'aligned.apk')
        key=d/'preview.p12'
        env=dict(os.environ,NAMAK_PREVIEW_PASS=secrets.token_urlsafe(32))
        run('keytool','-genkeypair','-keystore',key,'-keyalg','RSA','-keysize','2048',
            '-validity','3650','-alias','preview','-dname','CN=Namak local preview',
            '-storepass:env','NAMAK_PREVIEW_PASS','-keypass:env','NAMAK_PREVIEW_PASS',env=env)
        run(tool('apksigner'),'sign','--ks',key,'--ks-pass','env:NAMAK_PREVIEW_PASS','--out',d/'signed.apk',d/'aligned.apk',env=env)
        run(tool('apksigner'),'verify','--verbose','--print-certs',d/'signed.apk')
        ns.o.parent.mkdir(parents=True,exist_ok=True)
        with (d/'signed.apk').open('rb') as src,ns.o.open('xb') as dst:shutil.copyfileobj(src,dst)
