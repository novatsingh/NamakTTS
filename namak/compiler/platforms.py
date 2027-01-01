"""Package native UI programs with the host toolchain."""
import os,platform,plistlib,shutil,subprocess as sp,tempfile
from pathlib import Path
from mobile import identity
from viewgen import BASE,generate,string

def source(funcs,title,identifier,target):
    core=generate(funcs)
    constants='static const auto appTitle='+string(title.encode())+';\nstatic const auto appID='+string(identifier.encode())+';\n'
    return core+'using namak::Str;\n'+constants+(BASE/target).read_text(encoding='utf8')

def build(funcs,ns,version):
    identifier,title=identity(ns)
    ext='.exe' if ns.windows else '.app'
    if not ns.o or ns.o.suffix!=ext:raise ValueError('supply a fresh -o path ending with '+ext)
    out=ns.o.resolve()
    if ns.o.exists() or ns.o.is_symlink():raise ValueError('output already exists')
    if ns.windows and os.name!='nt':raise ValueError('build --windows on Windows with MSVC in a developer shell')
    if not ns.windows and platform.system()!='Darwin':raise ValueError('build Apple targets on macOS with Xcode')
    out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        d=Path(tmp)
        if ns.windows:
            f=d/'app.cpp'
            f.write_text(source(funcs,title,identifier,'windows.cpp'),encoding='utf8')
            sp.run(['cl','/nologo','/std:c++17','/EHsc','/utf-8','/O2','/MT',f,'/Fe:app.exe',
                    '/link','/SUBSYSTEM:WINDOWS','user32.lib','gdi32.lib','comctl32.lib'],cwd=d,check=True)
            (d/'app.exe').rename(out)
            return
        bundle=d/out.name
        mac=ns.macos
        base=bundle/'Contents' if mac else bundle
        binary=base/'MacOS/NamakApp' if mac else base/'NamakApp'
        binary.parent.mkdir(parents=True)
        sdk='macosx' if mac else ('iphoneos' if ns.ios_device else 'iphonesimulator')
        f=d/'app.mm'
        f.write_text(source(funcs,title,identifier,'apple.mm'),encoding='utf8')
        info=dict(CFBundleName=title,CFBundleDisplayName=title,CFBundleIdentifier=identifier,
                  CFBundleExecutable='NamakApp',CFBundlePackageType='APPL',CFBundleVersion=version,
                  CFBundleShortVersionString=version,CFBundleInfoDictionaryVersion='6.0')
        if mac:
            target=['-arch','arm64','-arch','x86_64','-mmacosx-version-min=12.0']
            info.update(LSMinimumSystemVersion='12.0',NSHighResolutionCapable=True)
        else:
            arch='arm64' if ns.ios_device else platform.machine()
            target=['-target',arch+'-apple-ios16.0'+('' if ns.ios_device else '-simulator')]
            info.update(UIDeviceFamily=[1,2],MinimumOSVersion='16.0',LSRequiresIPhoneOS=True,
                        UILaunchScreen={},CFBundleSupportedPlatforms=['iPhoneOS' if ns.ios_device else 'iPhoneSimulator'])
        (base/'Info.plist').write_bytes(plistlib.dumps(info))
        sp.run(['xcrun','--sdk',sdk,'clang++','-std=c++17','-fobjc-arc','-Os',*target,f,
                '-framework','Foundation','-framework','AppKit' if mac else 'UIKit',
                '-framework','QuartzCore','-o',binary],check=True)
        if not ns.ios_device:
            sp.run(['codesign','--force','--sign','-',bundle],check=True)
            sp.run(['codesign','--verify','--strict',bundle],check=True)
        bundle.rename(out)
