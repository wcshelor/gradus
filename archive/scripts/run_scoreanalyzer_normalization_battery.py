from __future__ import annotations

# Support repository workflows without an editable installation or cwd assumptions.
from pathlib import Path as _EntryPath
import sys as _entry_sys
_entry_root = _EntryPath(__file__).resolve().parents[1]
for _entry_path in (_entry_root, _entry_root / "src"):
    if str(_entry_path) not in _entry_sys.path:
        _entry_sys.path.insert(0, str(_entry_path))


from experiments.scoreanalyzer.comparison.scoreanalyzer_normalization_battery import main


if __name__ == "__main__":
    raise SystemExit(main())

