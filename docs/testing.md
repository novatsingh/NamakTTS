# Testing NamakTTS

The rebuilt worker produced identical PCM to NovaTTS 0.8 on all 21 prompts in [the regression set](../tests/21.txt) on an AMD EPYC 9V74. Each comparison started a fresh default worker on the same host. The [SHA-256 pairs](parity.json) cover PCM payloads only. Different vector paths or compiler versions may give different hashes. This verifies that the 0.8 port reproduces the reference on these inputs. See the [separate comparison](comparison.md). It gives no human preference score.

`make test` synthesizes the demo in a temporary directory, verifies the WAV format and a nonempty signal, checks that output files cannot be overwritten, runs a second style with two workers and rejects an invalid worker count. It also checks the CLI version, all 21 prompts across streaming and batch modes, mostly empty queues and bounded service windows.

For repeated requests from Python, keep the worker pool alive and choose a worker count that fits the available CPU slots.

```python
from service import Service

with Service(workers=2) as speech:
    for batch in speech.windows(["Welcome.", "Your train is ready."], limit=32):
        for pcm in batch:
            print(len(pcm) / 48000)
```

Each result is a complete mono PCM16 buffer in input order. The window limit ranges from 1 to 256 sentences.

The benchmark warms a persistent pool once and reports audio seconds divided by the median elapsed time for a complete batch. Loading and WAV writing are outside that timer. It does fresh synthesis on every round.

## Rebuild the worker

A clean Linux checkout needs Python 3.11+, GCC, Git, Bash, Clang 19, LLVM 19, LLD 19 and Blood 0.0.28. Put the tool executables on PATH. The build uses x86-64-v3. Run these commands from the project root.

```sh
blood --version
clang --version
bash compile.sh
make test
```

Use `bash compile.sh --prepare-only` to generate the planner binaries, voice header and adapted sources without the final Blood link. The `generated/` folder and `voice.h` are build outputs. The release checksums refer to the packaged build before you rebuild it.

## Optional performance direction

Install NumPy and praat-parselmouth 0.4.7 separately. Provide an authorized, clear speech sample between 0.35 and 30 seconds. Use a new output filename.

```sh
python3 src/performances.py direction.wav direction.bin
./namaktts examples/hello.txt directed.wav --take direction.bin --strength 0.8
```

This extracts relative pitch, energy and voicing over 65 positions. Timing may sound unnatural when the phrases differ substantially. See the [CREMA-D terms](../NOTICE) for the bundled control table.

## Reproduce the 0.8.2 checks

Git is required for `git apply`, including in source archives. Preserve a copy of `bin/namaktts-worker` outside the repository before running `bash compile.sh`. Run `python3 tests/worker_parity.py /path/to/original-worker` to compare raw PCM from fresh workers. On an AMD EPYC 9V74 all 21 prompts matched after changing source preparation. The distributed Linux worker is retained to preserve its checksum.

Run `python3 tests/latency.py` on Linux to repeat the [25 fresh CLI and 25 warm first-chunk measurements](latency.json). Each CLI process renders examples/hello.txt to a new file. The streaming test preloads the worker with one discarded request and drains each response before starting the next. The first chunk may include leading silence. Neither timer includes playback.
