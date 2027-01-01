# NamakTTS 0.8.0 measurements

## Linux release

The shipped worker generated 130.955 seconds of 24 kHz mono audio from the [same 21 scripts](../tests/21.txt). On an AMD EPYC 9V74, one warm-up batch followed by seven timed batches produced the following medians. The clock covers text dispatch through receipt of all PCM buffers. It excludes loading the worker and writing files.

| Workers | Warm throughput |
|---:|---:|
| 1 | 1,535.9× |
| 4 | 5,103.1× |
| 9 | 6,651.8× |

[Round times and binary checksum](throughput.json) · [How to run the tests](testing.md)

## Earlier engine comparison

Before the port to the public NamakTTS command line, the 0.8 engine was benchmarked as NovaTTS 0.8. All 21 output PCM hashes [match the public build](parity.json) on this CPU. That confirms audio parity. Timing results depend on the executable, scheduler and load.

The comparison used nine workers on one AMD EPYC 9V74 host with 72 balanced rounds. It pinned workers and included the output hash in the timer. The test set has been used for development. The automatic scores below use one constant gain per clip to match −23 LUFS.

| Engine | Warm throughput | NISQA-TTS estimate |
|---|---:|---:|
| Atlas with zero-row fix | 4,387× | 4.251 |
| NovaTTS 0.7 | 6,960× | 4.272 |
| NovaTTS 0.8 | 7,180× | 4.272 |

Stock Atlas stopped on prompt 8. A zero-row return in the matrix routine allowed all 21 prompts to finish. The other 20 recordings matched stock exactly. On just those 20, stock Atlas achieved 4,238× and 0.8 achieved 7,171×.

The 0.8 engine finished ahead of patched Atlas on all 72 rounds and ahead of 0.7 on 35. None of the 72 batches reached 10,000×. In a queue of 210 requests, 0.7 had the higher median at 9,035× versus 8,751× for 0.8. No consistent lead over 0.7 was established.

The matched 0.8 score exceeded Atlas on 13 of 21 scripts. A 95% paired bootstrap interval for the mean difference ranged from −0.0023 to +0.0467. This includes zero. Ratings from human listeners are still needed. The model weights are unchanged.

[Comparison timings](comparison/combined.json) · [First block](comparison/speed.json) · [Second block](comparison/replication.json) · [Matched predictions](comparison/matched.json) · [Paired statistics](comparison/summary.json)
