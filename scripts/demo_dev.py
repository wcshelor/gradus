"""Launch the lightweight internal test bench for Gradus analysis behavior."""
from __future__ import annotations

import argparse
from urllib.parse import quote

try:
    from scripts._bootstrap import add_repo_root_to_sys_path, ensure_usable_python
    from scripts.demo import _open_in_brave
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path, ensure_usable_python  # type: ignore
    from demo import _open_in_brave  # type: ignore

add_repo_root_to_sys_path()
ensure_usable_python()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Open the lightweight internal Gradus analysis test bench."
    )
    parser.add_argument("--port", type=int, default=8766, help="port to serve on (default: 8766)")
    parser.add_argument("--piece", default="debussy_clair_de_lune", help="reference piece ID (default: debussy_clair_de_lune)")
    parser.add_argument("--no-open", action="store_true", help="do not open Brave automatically")
    args = parser.parse_args()

    from gradus.app.assistant_server import run_server

    def open_legacy_url(url: str) -> None:
        legacy_url = f"{url}?view=legacy-graph&piece={quote(args.piece)}"
        if args.no_open:
            print(f"Legacy graph workshop: {legacy_url}")
        else:
            _open_in_brave(legacy_url)

    on_ready = open_legacy_url
    run_server(args.port, on_ready=on_ready)


if __name__ == "__main__":
    main()
