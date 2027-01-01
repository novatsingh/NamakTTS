![NamakTTS](docs/banner.svg)

<p align="center"><strong>Turn English text into a 24 kHz WAV file with one voice and nine speaking styles.</strong></p>
<p align="center"><a href="https://colab.research.google.com/github/novatsingh/namaktts/blob/main/demo.ipynb"><b>Open in Colab</b></a> · <a href="#quick-start">Quick start</a> · <a href="#listen">Listen</a> · <a href="docs/testing.md">Tests</a> · <a href="https://github.com/novatsingh/namaktts/releases">Downloads</a> · <a href="LICENSE">License</a></p>

## Listen

> The train leaves at seven in the morning. Please meet me at the station.

Compare the same sentence in three styles. Each link opens a WAV file.

**[▶ Natural](https://raw.githubusercontent.com/novatsingh/namaktts/main/examples/hello.wav)** &nbsp; · &nbsp; **[▶ Calm](https://raw.githubusercontent.com/novatsingh/namaktts/main/examples/calm.wav)** &nbsp; · &nbsp; **[▶ Excited](https://raw.githubusercontent.com/novatsingh/namaktts/main/examples/excited.wav)**

## Quick start

Download the file for your device. **Windows, Mac and Android packages include the model** and work offline without Python or an account.

| Device | Download | First run |
| --- | --- | --- |
| Windows x64 | [Windows ZIP](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/NamakTTS-0.7.1-Windows-x64.zip) | Extract the entire folder and double-click `Start.cmd`. |
| Mac with Apple Silicon or Intel | [Universal ZIP](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/NamakTTS-0.7.1-macOS-Universal.zip) | Extract the folder and open `Start.command`. |
| Android 8+ · ARM64 or x86-64 | [Android APK](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/NamakTTS-0.7.1-Android.apk) | Install the preview, open NamakTTS and tap **Generate speech**. |
| Linux x86-64-v3 | [Optimized build](https://github.com/novatsingh/namaktts/releases/tag/v0.7.0) | Follow the [Linux instructions](#linux-setup). |

[Checksums](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/SHA256SUMS.txt) · [Android screenshot](https://github.com/novatsingh/namaktts/releases/download/v0.7.1/preview.png) · [Build and test results](https://github.com/novatsingh/namaktts/actions/runs/53110750520)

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

## Test and measure throughput

```sh
make test
python3 benchmark.py --jobs 1 --rounds 7
python3 benchmark.py --jobs 4 --rounds 7
```

This measures warm throughput across 21 short prompts. A single interactive request has different costs. [Testing and build instructions](docs/testing.md) describe the native dependencies, transfer controls and the original 0.7 comparison.

## How it works

Namak 0.19.0 compiles the paragraph and sentence planners and generates synthesis kernels. The worker adapts the Atlas English engine using Blood and C. Python coordinates the workers and writes PCM. This release preserves the existing voice weights.

See the [Apache 2.0 license](LICENSE), [notices](NOTICE), [Atlas credits](atlas/NOTICE), [Namak compiler license](namak/LICENSE) and [contribution guidelines](CONTRIBUTING.md).

---

**Explore the Namak projects** &nbsp; [Namak](https://github.com/novatsingh/namak) &nbsp; · &nbsp; **NamakTTS** &nbsp; · &nbsp; [NamakSSR Fast](https://github.com/novatsingh/namakssr)
