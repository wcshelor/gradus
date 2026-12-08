"""Start the polished, user-facing Gradus practice assistant demo."""
from __future__ import annotations

import argparse
import subprocess

try:
    from scripts._bootstrap import add_repo_root_to_sys_path, ensure_usable_python
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path, ensure_usable_python  # type: ignore

add_repo_root_to_sys_path()
ensure_usable_python()


def _open_in_brave(url: str) -> None:
    """Open the ready demo URL in Brave without making startup depend on it."""
    try:
        result = subprocess.run(
            ["open", "-a", "Brave Browser", url],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        print(f"Could not open Brave automatically: {exc}")
        print(f"Open this URL manually: {url}")
        return
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "Brave Browser was not found").strip()
        print(f"Could not open Brave automatically: {detail}")
        print(f"Open this URL manually: {url}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Gradus practice demo server.")
    parser.add_argument("--port", type=int, default=8765, help="port to serve on (default: 8765)")
    parser.add_argument("--provider", default=None, help="LLM provider: fake, openai, anthropic, or local")
    parser.add_argument("--model", default=None, help="LLM model name")
    parser.add_argument("--base-url", default=None, help="Override the provider's API base URL")
    parser.add_argument("--no-open", action="store_true", help="do not open Brave automatically")
    args = parser.parse_args()

    from gradus.app.assistant_server import run_server

    on_ready = None if args.no_open else _open_in_brave

    run_server(
        args.port,
        provider=args.provider,
        model=args.model,
        base_url=args.base_url,
        on_ready=on_ready,
    )


if __name__ == "__main__":
    main()
