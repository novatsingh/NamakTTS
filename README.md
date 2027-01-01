![NamakTTS](docs/banner.svg)

<p align="center"><strong>Turn English text into a 24 kHz WAV file with one voice and nine speaking styles.</strong></p>
<p align="center"><a href="https://colab.research.google.com/github/novatsingh/namaktts/blob/main/demo.ipynb"><b>Open in Colab</b></a> · <a href="#quick-start">Quick start</a> · <a href="#listen">Listen</a> · <a href="docs/testing.md">Tests</a> · <a href="https://github.com/novatsingh/namaktts/releases">Downloads</a> · <a href="LICENSE">License</a></p>

## Listen

> The train leaves at seven in the morning. Please meet me at the station.

Compare the same sentence in three styles. Each link opens a WAV file.

**[▶ Natural](https://raw.githubusercontent.com/novatsingh/namaktts/main/examples/hello.wav)** &nbsp; · &nbsp; **[▶ Calm](https://raw.githubusercontent.com/novatsingh/namaktts/main/examples/calm.wav)** &nbsp; · &nbsp; **[▶ Excited](https://raw.githubusercontent.com/novatsingh/namaktts/main/examples/excited.wav)**

## Where can I run it?

| Device | How to try it |
| --- | --- |
| Windows 10 or 11 | Open Ubuntu in WSL2 on a compatible Intel or AMD PC. Run the commands below inside Ubuntu. |
| macOS, Android or iPhone | [Open the notebook in Colab](https://colab.research.google.com/github/novatsingh/namaktts/blob/main/demo.ipynb) and run both cells on a hosted CPU. |
| Linux PC or server | Run locally on an x86-64-v3 processor with Python 3.11+ and glibc 2.34+. |

The packaged voice passed [speech generation tests on Ubuntu 24.04](https://github.com/novatsingh/namaktts/actions/runs/53109253717) and local tests on Debian 13. WSL2 and Colab need a compatible CPU and are unverified here. Colab runs on a remote machine. Keep private material on your own computer. This release has no native Windows, Mac or mobile app.

## Quick start

The voice and pronunciation dictionary are included. Once you have the files, generation works offline without an API key or GPU.

```sh
git clone --depth 1 https://github.com/novatsingh/namaktts.git
cd namaktts
python3 namaktts.py examples/hello.txt hello.wav
```

Play `hello.wav` in your audio player. Choose a new output name each time. If you used a ZIP download, first run `chmod +x namaktts bin/namaktts-*`.

## Try your own words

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
