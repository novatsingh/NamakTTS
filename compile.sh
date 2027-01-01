#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p bin
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
python3 namak/namak.py build src/plan.namak --cpu portable --cc gcc -o "$out/namaktts-plan"
install -m755 "$out/namaktts-plan" bin/namaktts-plan
python3 namak/namak.py build src/paragraph.namak --cpu portable --cc gcc -o "$out/namaktts-paragraph"
install -m755 "$out/namaktts-paragraph" bin/namaktts-paragraph
python3 namak/namak.py build src/envelopes.namak --cpu portable --cc gcc -o "$out/envelopes"
"$out/envelopes" | python3 src/contour.py
python3 namak/namak.py tensor voice -o "$out/voice.h"
cp "$out/voice.h" voice.h
python3 src/prepare.py
if [[ ${1:-} == --prepare-only ]]; then exit 0; fi
(cd generated && BLOOD_CPU=x86-64-v3 blood build live.main --opt 3 --lto thin -o "../bin/namaktts-worker")
