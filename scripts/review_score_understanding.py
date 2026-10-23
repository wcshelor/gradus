"""Generate repository-local musical passage and practice unit reviews."""
from __future__ import annotations

try:
    from scripts._bootstrap import add_repo_root_to_sys_path
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path

add_repo_root_to_sys_path()

from experiments.score_understanding.review import main

if __name__ == "__main__":
    raise SystemExit(main())
