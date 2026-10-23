from _bootstrap import add_repo_root_to_sys_path

add_repo_root_to_sys_path()

from experiments.yan2023.yan2023_feature_inventory import main


if __name__ == "__main__":
    raise SystemExit(main())
