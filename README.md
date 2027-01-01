# NamakTTS 0.8.2

Listen to the same sentence in three deliveries. Pay attention to the pause after “morning” and the emphasis on “seven.”

> The train leaves at seven in the morning. Please meet me at the station.

[Play natural](examples/hello.wav) · [Calm](examples/calm.wav) · [Excited](examples/excited.wav) · [Compare two styles blind](https://novatsingh.github.io/Namak/#voice)

NamakTTS renders English text as a 24 kHz mono WAV. It uses one pretrained [Atlas voice](atlas/NOTICE). The nine styles change its delivery. Namak generates synthesis kernels and plans paragraph and sentence boundaries. The Linux worker uses Blood and C, with Python coordinating requests. The [native apps](native/README.md) run offline without Python.

The web demo sends custom text to a public Hugging Face Space. For private scripts, use the offline builds.

## Make a recording

Get the [latest tested package](https://github.com/novatsingh/NamakTTS/releases/latest) for your device. The version in the release title identifies the download. Keep the data files beside the executable.

- **Android 8 or later** — install the preview APK, enter a sentence, choose a style and tap **Generate speech**. The test signing key changes between builds. Save your files before removing an older preview.
- **Windows x64** — extract the ZIP and open `Start.cmd`. You can drop a UTF-8 text file onto the launcher.
- **macOS** — extract the universal ZIP and open `Start.command`.

On a desktop, put a UTF-8 file named `message.txt` in the extracted folder. The native app accepts up to 4,096 bytes. Run this from that folder, using a new output name.

```sh
./namaktts message.txt hello.wav calm
```

Version 0.8.2 also accepts `--style calm` on both desktop platforms. Choose one form. Unknown styles cause an error.

## Linux

Use Python 3.11+, glibc 2.34+ and an x86-64-v3 CPU. The repository includes the worker, dictionary and voice data.

```sh
git clone --depth 1 https://github.com/novatsingh/NamakTTS.git
cd NamakTTS
sha256sum --quiet -c SHA256SUMS
./namaktts --version
./namaktts examples/hello.txt hello.wav --style calm
```

For a script with one line per request, run `./namaktts tests/21.txt batch.wav --lines --jobs 4`. Splitting work across workers can shorten the wait for long scripts. A paragraph gives the renderer more context for phrasing.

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

## How long does one request take?

On an AMD EPYC 9V74, generating the 4.6-second announcement above took **99.1 ms** at the median, including starting the CLI and saving the WAV. A running worker returned its first PCM chunk in **0.62 ms** at the median. Playback buffering is outside that measurement.

| Linux measurement, 25 trials each | Median | p95 |
| --- | ---: | ---: |
| Fresh process to finished file | 99.14 ms | 134.45 ms |
| Warm worker to first PCM chunk | 0.62 ms | 0.79 ms |

[Raw samples](docs/latency.json) · [Timing code](tests/latency.py). Filesystem caches were left enabled. The older 6,651.8× figure measured throughput with nine workers on 21 short prompts, excluding startup and file writing. [Batch methodology](docs/testing.md)

The [listening checks](docs/quality.md) measure signal properties and intelligibility on one sentence. We have no human preference score. Evaluate your own text, especially names, amounts and abbreviations.

## Rebuild or contribute

Run `make test` on Linux with Git, GCC and Python. It checks source preparation, output protection, CLI styles and batch behavior. [Build the worker](docs/testing.md) · [Review the Atlas patch](src/atlas.patch) · [Contribute](CONTRIBUTING.md) · [Changes](CHANGELOG.md)

[License](LICENSE) · [Third-party notices](NOTICE) · [Namak license](namak/LICENSE)
