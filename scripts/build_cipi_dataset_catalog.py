from __future__ import annotations

try:
    from scripts._bootstrap import add_repo_root_to_sys_path
except ModuleNotFoundError:  # direct execution places scripts/ on sys.path
    from _bootstrap import add_repo_root_to_sys_path

add_repo_root_to_sys_path()

from experiments.cipi_dataset.catalog import catalog_main


if __name__ == "__main__":
    raise SystemExit(catalog_main())

