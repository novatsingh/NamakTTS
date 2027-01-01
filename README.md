<a href="https://novatsingh.github.io/Namak/#voice"><img src="docs/banner.svg" width="100%" alt="NamakTTS 0.7.1 · Give English text a voice."></a>

<p align="center">
  <a href="https://github.com/novatsingh/NamakTTS/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/novatsingh/NamakTTS?style=flat-square&amp;labelColor=213b32&amp;color=287754"></a>
  <a href="https://github.com/novatsingh/NamakTTS/actions/workflows/test.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/novatsingh/NamakTTS/test.yml?branch=main&amp;style=flat-square&amp;labelColor=213b32&amp;color=287754"></a>
  <a href="https://github.com/novatsingh/NamakTTS/releases"><img alt="Release downloads" src="https://img.shields.io/github/downloads/novatsingh/NamakTTS/total?style=flat-square&amp;labelColor=213b32&amp;color=287754"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache_2.0-23513d?style=flat-square&amp;labelColor=213b32&amp;color=287754"></a>
</p>

<p align="center"><a href="https://novatsingh.github.io/Namak/#voice"><strong>Try all nine styles ↗</strong></a> · <a href="#quick-start">Quick start</a> · <a href="https://github.com/novatsingh/NamakTTS/releases/latest">Downloads</a> · <a href="#measurements">Benchmarks</a> · <a href="docs/ROADMAP.md">Roadmap</a> · <a href="https://colab.research.google.com/github/novatsingh/NamakTTS/blob/main/demo.ipynb">Colab</a></p>

Turn English text into a **24 kHz WAV** with one synthetic voice and nine delivery styles. [Try a sentence](https://novatsingh.github.io/Namak/#voice), press **Generate WAV**, then play or save the result.

The live demo sends custom text to a public Hugging Face Space. Use the offline downloads for private material. The free server may take a moment to wake up.

## Listen

> The train leaves at seven in the morning. Please meet me at the station.

[Natural](https://novatsingh.github.io/Namak/samples/hello.wav) · [Calm](https://novatsingh.github.io/Namak/samples/calm.wav) · [Happy](https://novatsingh.github.io/Namak/samples/happy.wav) · [Serious](https://novatsingh.github.io/Namak/samples/serious.wav) · [Excited](https://novatsingh.github.io/Namak/samples/excited.wav) · [Sad](https://novatsingh.github.io/Namak/samples/sad.wav) · [Angry](https://novatsingh.github.io/Namak/samples/angry.wav) · [Afraid](https://novatsingh.github.io/Namak/samples/afraid.wav) · [Disgusted](https://novatsingh.github.io/Namak/samples/disgusted.wav)

[Compare two styles blind](https://novatsingh.github.io/Namak/#voice) · [Listening protocol](docs/quality.md)

## Quick start

Download the file for your device. **Windows, Mac and Android packages include the model** and work offline without Python or an account.

| Device | Download | First run |
| --- | --- | --- |
| Windows x64 | [Windows ZIP](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/NamakTTS-0.7.1-Windows-x64.zip) | Extract the entire folder and double-click `Start.cmd`. |
| Mac with Apple Silicon or Intel | [Universal ZIP](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/NamakTTS-0.7.1-macOS-Universal.zip) | Extract the folder and open `Start.command`. |
| Android 8+ · ARM64 or x86-64 | [Android APK](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/NamakTTS-0.7.1-Android.apk) | Install the preview, open NamakTTS and tap **Generate speech**. |
| Linux x86-64-v3 | [Optimized build](https://github.com/novatsingh/namaktts/releases/tag/v0.7.0) | Follow the [Linux instructions](#linux-setup). |

[Checksums](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/SHA256SUMS.txt) · [Android screenshot](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/preview.png) · [Build and test results](https://github.com/novatsingh/namaktts/actions/runs/53110750520)

<p align="center"><img src="https://novatsingh.github.io/Namak/tts.png" width="260" alt="NamakTTS Android emulator screenshot from the 0.7.1 release test"></p>

### Use your own text

On Android, edit the text, choose a speaking style and tap **Generate speech**. Play the result or save a WAV. All processing stays on the device.

On a computer, open a terminal in the extracted folder. Supply a UTF-8 text file up to 4,096 bytes and a new output filename. The result is a 24 kHz WAV.

```sh
./namaktts message.txt hello.wav calm
```

The last argument selects an optional style. Choose natural, calm, happy, serious, excited, sad, angry, afraid or disgusted. Keep the data files alongside the executable. Windows also supports dragging your input onto `Start.cmd`.

<details>
<summary>Supported systems, signing and test coverage</summary>

- Windows x64 and Apple Silicon macOS passed native sample tests. The Mac binary also includes an Intel slice. The minimum macOS target is 11.
- The APK passed its sample test in an Android 15 x86-64 emulator. ARM64 is included. Physical Android devices and Intel Macs have not been tested.
- The Windows binary is unsigned. The Mac executable has an ad hoc signature and is not notarized. Your system may flag or block the download. Review the [source and build instructions](native/README.md) before using the preview.
- This Android preview uses a temporary signing certificate. Save your results before uninstalling. An update signed with another certificate will require a fresh install.
- The desktop and Android builds use portable CPU code. Linux-specific options and benchmark numbers below apply to the optimized build. Colab runs remotely.

</details>

The package version is `0.7.1`. The optimized Linux engine retains its original `0.7.0` version.

## Linux setup


The voice and pronunciation dictionary are included. Once you have the files, generation works offline without an API key or GPU.

```sh
git clone --depth 1 https://github.com/novatsingh/namaktts.git
cd namaktts
python3 namaktts.py examples/hello.txt hello.wav
```

Play `hello.wav` in your audio player. Choose a new output name each time. If you used a ZIP download, first run `chmod +x namaktts bin/namaktts-*`.

## Advanced Linux options

```sh
printf '%s\n' 'Good morning. Your coffee is ready.' > message.txt
./namaktts message.txt morning.wav --style calm
./namaktts tests/21.txt batch.wav --lines --jobs 4
```

| Option | Behavior |
| --- | --- |
| `--style` | natural, calm, happy, serious, excited, sad, angry, afraid or disgusted |
| `--jobs 1..16` | Work on independent segments in parallel and preserve order |
| `--whole` | Send one request of up to 64 KiB to one worker |
| `--lines` | Send one request per nonempty line |
| `--sentences` | Use finer segmentation than the paragraph default |
| `--dictionary FILE` | Load your own [pronunciation map](dictionary.json) |
| `--avx2` | Select the AVX2 implementation on a compatible processor |

Use UTF-8 input. Break long documents into paragraphs and split outputs before the WAV size reaches 4 GiB. Delivery styles change one synthetic voice. They do not identify or reproduce a speaker.

## Measurements

![Warm throughput at one and four workers](docs/measurements.svg)

The optimized CPU worker produced 130.955 seconds of audio per batch. The median warm rate was **1,418.2×** with one worker and **4,065.3×** with four. Each round renders the same 21 prompts. Startup and WAV writing are excluded. A single request on a phone or the hosted demo has different costs.

[Round times](docs/throughput.json) · [21 prompts](tests/21.txt) · [Check the voice](docs/quality.md)

## Test and measure throughput

```sh
make test
python3 benchmark.py --jobs 1 --rounds 7
python3 benchmark.py --jobs 4 --rounds 7
```

This measures warm throughput across 21 short prompts. A single interactive request has different costs. [Testing and build instructions](docs/testing.md) describe the native dependencies, transfer controls and the original 0.7 comparison.

## How it works

```mermaid
flowchart LR
    A[English text] --> B[Pronunciation and segmentation]
    B --> C[Style controls]
    C --> D[Atlas synthesis workers]
    D --> E[Ordered PCM]
    E --> F[24 kHz WAV]
```

Namak 0.19.0 compiles the paragraph and sentence planners and generates synthesis kernels. The worker adapts the Atlas English engine using Blood and C. Python coordinates the workers and writes PCM. This release preserves the existing voice weights.

See the [Apache 2.0 license](LICENSE), [notices](NOTICE), [Atlas credits](atlas/NOTICE), [Namak compiler license](namak/LICENSE) and [contribution guidelines](CONTRIBUTING.md).

---

**Explore the Namak projects** &nbsp; [Namak](https://github.com/novatsingh/namak) &nbsp; · &nbsp; **NamakTTS** &nbsp; · &nbsp; [NamakSSR Fast](https://github.com/novatsingh/namakssr)
