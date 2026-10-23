from __future__ import annotations

import sys
from pathlib import Path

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

from experiments.omr_pipeline.aspect_trace_plots import main


if __name__ == "__main__":
    raise SystemExit(main())
