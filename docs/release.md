## NamakTTS 0.8.0 for Linux x86-64

Download **NamakTTS-0.8.0.tar.gz** for the offline engine, English model and nine sample recordings. Use Linux x86-64-v3, glibc 2.34+ and Python 3.11 or later.

```sh
tar -xzf NamakTTS-0.8.0.tar.gz
cd NamakTTS-0.8.0
sha256sum --check --quiet SHA256SUMS
python3 namaktts.py examples/hello.txt first.wav
```

This release uses Namak 0.31.0, adjusts the tone of voiced phrases and fixes batches containing many empty lines. The model weights are unchanged. The new worker reproduced all 21 reference recordings exactly on the test CPU.

[Benchmark results](https://github.com/novatsingh/NamakTTS/blob/v0.8.0/docs/comparison.md) · [Windows, macOS and Android packages, version 0.7.1](https://github.com/novatsingh/NamakTTS/releases/tag/v0.7.1)
