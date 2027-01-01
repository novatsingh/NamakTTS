#!/bin/sh
# Builds the engine for this computer into ../atlas_tts/bin. Needs the Blood compiler (0.0.26) on the PATH.
# The program runs on any Apple silicon Mac, or any x86-64 Linux machine with AVX2.
set -e
cd "$(dirname "$0")"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) cpu=apple-m1; name=macos-arm64;;
  Linux-x86_64) cpu=x86-64-v3; name=linux-x86_64;;
  *) echo "only Apple silicon Macs and x86-64 Linux work for now" >&2; exit 1;;
esac
echo 'Workspace { members: ["live", "front", "cpu"] }' > workspace.blood
mkdir -p ../atlas_tts/bin
BLOOD_CPU=$cpu blood build live.main --opt 3 -o "../atlas_tts/bin/atlas-$name"
