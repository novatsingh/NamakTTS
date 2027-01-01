#!/usr/bin/env python3
"""CLI entry point and public interface for the Namak compiler."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "compiler"))
from compiler.namak import *

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
