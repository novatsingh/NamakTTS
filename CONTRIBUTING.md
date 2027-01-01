# Working on the voice renderer

For a pronunciation report, include a short public sentence, expected reading, actual reading, selected style and platform. A timestamp helps locate clicks or abrupt pauses. Avoid private scripts and recordings.

## Changing the engine

Keep the Atlas snapshot intact. Changes to its call sites belong in [src/atlas.patch](src/atlas.patch). Named insertion points connect the generated kernels and local sources. The build checks the upstream digest before patching a temporary copy.

Save a copy of the shipped worker outside the checkout, then follow [the rebuild guide](docs/testing.md). Inspect the generated diff before updating `tests/renderer.sha256`. Compare the two builds on one machine with `python3 tests/worker_parity.py /path/to/original-worker`. If a change intentionally alters PCM, document it and supply a short listening comparison.

Run `make test` and `python3 tests/listen.py`. For mobile or desktop changes, include the [native regression results](native/README.md). Report synthesis time and time to first PCM separately. Follow [the security policy](SECURITY.md) for private reports.
