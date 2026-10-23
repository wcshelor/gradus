#!/usr/bin/env python3
"""Thin wrapper to generate Yan-runtime feature gap diagnostic CSV."""

# Support repository workflows without an editable installation or cwd assumptions.
from pathlib import Path as _EntryPath
import sys as _entry_sys
_entry_root = _EntryPath(__file__).resolve().parents[1]
for _entry_path in (_entry_root, _entry_root / "src"):
    if str(_entry_path) not in _entry_sys.path:
        _entry_sys.path.insert(0, str(_entry_path))


import sys
sys.path.insert(0, ".")  # for direct invocation

from experiments.difficulty_prediction.yan_runtime_gap import write_gap_csv

if __name__ == "__main__":
    out = write_gap_csv()
    print(f"Wrote {out}")
