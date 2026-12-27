#!/usr/bin/env python3
"""Run the installed pytest with native selection and outcome receipts."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate_reporting.pytest_observer import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
