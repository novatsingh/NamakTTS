# Changelog

## 0.8.2

- Accept both style argument forms on Linux and desktop and reject unknown styles.
- Check the Atlas input tree and adapted source digest during tests.
- Measure first audio and fresh CLI time separately. Preserve the pretrained voice.

## 0.8.1 · Windows, macOS and Android

- Ported the 0.8 voice frontend and phrase shaping with Namak 0.31.0 and the existing English model.
- Added checks for 21 scripts and nine styles on both desktop builds and the installed Android app.
- Added version reporting in the desktop CLI and the Android interface.

## 0.8.0 · Linux

- Updated the embedded Namak compiler to 0.31.0. The English voice weights are unchanged.
- Added a voiced onset envelope and a 128-channel AVX-512 normalization kernel with the existing fallback.
- Fixed empty requests in mixed batches, adjusted scheduling when the driver shares a CPU and added bounded streaming batches through `service.Service`.
- Refreshed the WAV examples, checksums and benchmark results.

## 0.7.1

- Added standalone Windows x64 and universal macOS command-line packages with sample launchers.
- Added an offline Android preview for ARM64 and x86-64 with local file export.
- Added native sample checks and emulator UI tests.

## 0.7.0

- Rebuilt the native voice worker and planners under the NamakTTS name with the Namak 0.19.0 compiler and voice generator.
- Added a 24 kHz sample, an offline test and a warm throughput benchmark.
- Fixed the command-line line splitting option and rejected invalid worker counts.
