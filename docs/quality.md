# Listening guide

[Try a blind comparison](https://novatsingh.github.io/Namak/#voice) in the section below the benchmark. Two different styles are picked at random. Both read the same train announcement with one voice. The page keeps your choice private and collects no votes.

1. Use headphones at a comfortable level. Listen to A and B without revealing the styles.
2. Write down any unclear word. Compare how the voice pauses after “morning” and emphasizes “seven.”
3. Decide which is easier to understand and which sounds more natural. Allow a tie. Reveal the labels and try a new pair.

For a broader study, use the [21 prompts](../tests/21.txt), vary the order for each listener and match playback loudness. Report listener count, device, scripts, ties and preference counts. No human preference or mean opinion score has been established yet.

## What we measured

All nine WAVs contain distinct, non-silent 24 kHz mono PCM16 signals. None reached the two full-scale integer values. The NovaASR 2.1 Parakeet reviewer returned the exact reference sentence for each style after 16 kHz conversion. This checks one synthetic sentence and one recognizer. Listeners should still judge naturalness and delivery themselves.

[See all nine transcripts and signal checks](listening.json) · [Check the 0.8 port](testing.md)

Run `python3 tests/listen.py` from the project root for the signal checks. For a separate recognition check with NamakSSR on a compatible x86-64-v3 Linux machine, install FFmpeg, clone [NamakSSR](https://github.com/novatsingh/NamakSSR) next to this checkout and run the following commands.

```sh
make -C ../NamakSSR setup
python3 tests/listen.py --ssr ../NamakSSR
```
