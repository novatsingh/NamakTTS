# Contributing to NamakTTS

Try the [interactive demo](https://novatsingh.github.io/Namak/#voice) or [install the current preview](https://github.com/novatsingh/NamakTTS/releases/latest). Choose a [roadmap item](docs/ROADMAP.md) or [report a problem](https://github.com/novatsingh/NamakTTS/issues/new/choose). Include the version, operating system, CPU or phone model, steps, expected result and what happened.

## Before a pull request

1. Fork this project and branch from `main`. Keep each patch focused on one behavior.
2. Run `make test` on the supported optimized build. For voice changes render the same text before and after. Report style, duration, clipping, and which words changed. For interface changes follow [native builds](native/README.md).
3. Explain how to reproduce the old behavior and verify the fix. List platforms you could check and any you could not. Update the relevant guide with user-facing changes.

For performance work include the command, input, CPU, compiler, thread count, warm-up policy and repeated measurements. Keep cold starts, single requests and batch throughput separate. Confirm output quality on the same input.

Use public or synthetic fixtures. Remove personal recordings, secrets, generated builds and local paths. Identify the license and origin of any new dependency. Preserve upstream notices. Follow the [security policy](SECURITY.md) for private reports.
