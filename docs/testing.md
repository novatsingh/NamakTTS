# Testing NamakTTS

The rebuilt worker produced identical PCM to NovaTTS 0.7 on all 21 prompts in [the regression set](../tests/21.txt) on an AMD EPYC 9V74. Each comparison started a fresh default worker on the same host. The [SHA-256 pairs](parity.json) cover PCM payloads only. Different vector paths or compiler versions may give different hashes. This verifies release continuity on these inputs. It gives no human preference score.

`make test` synthesizes the demo in a temporary directory, verifies the WAV format and a nonempty signal, checks that output files cannot be overwritten, runs a second style with two workers and rejects an invalid worker count.

The benchmark warms a persistent pool once and reports audio seconds divided by the median elapsed time for a complete batch. Loading and WAV writing are outside that timer. It does fresh synthesis on every round.

## Rebuild the worker

A clean Linux checkout needs Python 3.11+, GCC, Bash, Clang 19, LLVM 19, LLD 19 and Blood 0.0.28. Put the tool executables on PATH. The build uses x86-64-v3. Run these commands from the project root.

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
