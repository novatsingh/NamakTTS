from pathlib import Path
import os,subprocess as sp,shutil as sh, secrets, zipfile
def package(title,ver,build,dist,packdata,compile_app):
    sdk=Path(os.environ['ANDROID_HOME'])
    version='35.0.0'
    tools=sdk/'build-tools'/version
    jar=sdk/'platforms/android-35/android.jar'
    ndk=Path(os.environ['ANDROID_NDK_HOME'])
    def run(*a,**kw):sp.run(list(map(str,a)),check=True,**kw)
    for arch,triple in [('arm64-v8a','aarch64'),('x86_64','x86_64')]:
        lib=build/'lib'/arch
        lib.mkdir(exist_ok=True,parents=True)
        cc=ndk/f'toolchains/llvm/prebuilt/linux-x86_64/bin/{triple}-linux-android26-clang'
        compile_app(cc,arch,lib/'libspeech.so',['-shared','-fPIC','-Wl,-z,max-page-size=16384','-Wl,--no-undefined','-fvisibility=hidden','-Wl,-s'])
    packdata(build/'assets')
    package_id='org.namak.'+title.lower()
    manifest=build/'AndroidManifest.xml'
    manifest.write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package_id}" android:versionCode="1" android:versionName="{ver}">
    <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/>
    <application android:label="{title}" android:allowBackup="false" android:theme="@android:style/Theme.Material.NoActionBar" android:icon="@drawable/icon" android:extractNativeLibs="true">
        <activity android:name=".MainActivity" android:exported="true" android:windowSoftInputMode="adjustResize" android:configChanges="orientation|screenSize|keyboardHidden">
            <intent-filter>
                <action android:name="android.intent.action.MAIN"/>
                <category android:name="android.intent.category.LAUNCHER"/>
            </intent-filter>
        </activity>
    </application>
</manifest>''')
    classes=build/'classes'
    classes.mkdir(exist_ok=True)
    run('javac','--release','11','-classpath',jar,'-d',classes,'native/MainActivity.java')
    run(tools/'d8','--lib',jar,'--min-api','26','--output',build,*classes.rglob('*.class'))
    run(tools/'aapt2','compile','--dir','native/res','-o',build/'resources.zip')
    run(tools/'aapt2','link','-I',jar,'--manifest',manifest,'-A',build/'assets','-o',build/'app.apk',build/'resources.zip')
    with zipfile.ZipFile(build/'app.apk','a',zipfile.ZIP_DEFLATED) as apk:
        for f in [build/'classes.dex',*build.glob('lib/*/*.so')]:apk.write(f,f.relative_to(build))
    run(tools/'zipalign','-f','-p','4',build/'app.apk',build/'aligned.apk')
    # Ephemeral testing certificate. Never store signing keys in artifacts or source.
    import tempfile
    with tempfile.TemporaryDirectory() as keydir:
        key=Path(keydir)/'preview.jks'
        env=dict(os.environ,PREVIEW_PASS=secrets.token_urlsafe(32))
        run('keytool','-genkeypair','-keystore',key,'-keyalg','RSA','-keysize','2048','-validity','3650','-alias','preview','-dname',f'CN={title} preview','-storepass:env','PREVIEW_PASS','-keypass:env','PREVIEW_PASS',env=env)
        apk=dist/f'{title}-{ver}-Android.apk'
        run(tools/'apksigner','sign','--ks',key,'--ks-pass','env:PREVIEW_PASS','--out',apk,build/'aligned.apk',env=env)
        run(tools/'apksigner','verify','--verbose',apk)
