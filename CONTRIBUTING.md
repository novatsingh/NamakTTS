# Contributing to NamakTTS

Start with `make test` on a supported Linux machine. Add a small test for the behavior that changes. Keep generated output and local recordings out of your commit.

For a performance change, give the CPU, OS, compiler, input, command, worker count, warm-up policy and median of repeated runs. Check output quality on the same input. Separate preparation time, single-request latency and parallel throughput.

Use a short public or synthetic example in issues. Remove personal speech, API keys and machine-specific paths. For a third-party contribution, identify its source, license and any changes. Use the license for the component you modify.
