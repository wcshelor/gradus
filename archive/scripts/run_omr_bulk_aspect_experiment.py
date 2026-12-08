from __future__ import annotations

import sys
from pathlib import Path

# Ensure repo root is on sys.path regardless of invocation:
# - `python -m scripts...` from .
# - `python scripts/...` from any cwd
# - `python scripts/...` from repo root
_root = Path(__file__).resolve().parents[1]
for _cand in (_root, _root / "src"):
    _s = str(_cand)
    if _s not in sys.path:
        sys.path.insert(0, _s)

try:
    from scripts._bootstrap import add_repo_root_to_sys_path  # type: ignore

    add_repo_root_to_sys_path()
except Exception:
    pass

from experiments.omr_pipeline.omr_bulk_aspect_experiment import main


if __name__ == "__main__":
    raise SystemExit(main())
