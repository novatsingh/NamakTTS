# Native NamakTTS

The portable engine uses the existing Atlas English weights and frontend, Namak's pitch and rhythm controls, and CPU matrix products and Fourier transforms in C. It runs one request at a time. There is no Python runtime, operating system speech service or web request in the app.

## Build

Use the [Native apps workflow](../.github/workflows/native.yml) for the complete process. The desktop and Android jobs consume objects emitted on Ubuntu by LLVM 19. Run the commands from the repository root.

1. Run `python3 native/build.py objects` with llc-19. This compiles the checked-in compressed bitcode to native target objects.
2. Copy the resulting `build/objects/*.o` files to the same folder on the target build host.
3. Run `python native/build.py windows` with MinGW GCC on Windows or `python3 native/build.py mac` with Apple Clang on macOS.
4. To build the APK, use Linux with the Android NDK, Android SDK 35, build tools 35.0.0 and JDK 17. Set ANDROID_HOME and ANDROID_NDK_HOME. Run `python3 native/build.py android`. The APK is signed with a temporary test key. The key is discarded.

Desktop tests check the installed version, waveform correlation and file overwrite protection. Both desktop executables and the installed Android APK synthesize all 21 scripts from [the test set](../tests/21.txt). The checks validate frame counts, 24 kHz mono PCM, peak levels and nine distinct style outputs. The Android instrumentation package is only used for testing. The UI check then launches the app, taps Generate speech, verifies duration, taps Play and checks that Save WAV is available. Naturalness requires a separate listening test.

## Recreate the compiler output

On a clean checkout, follow the compiler requirements in [testing](../docs/testing.md). Put LLVM 19 commands on PATH and use Blood 0.0.28 on x86-64.

```sh
bash compile.sh --prepare-only
python3 native/emit.py
python3 native/portable.py
python3 native/finalize.py
```

These steps emit a single-request frontend, isolate its runtime from Linux scheduling and allocator services, and lower architecture-specific byte shuffles and numeric conversions to portable LLVM operations. The C host supplies memory, file handling and DSP. The mobile app serializes calls through one worker. The generated module is specific to this compiler version. Rebuild and retest after any change to the voice, frontend, toolchain or host ABI.

[Blood license](BLOOD-LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md) · [Project credits](../NOTICE)
