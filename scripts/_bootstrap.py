from __future__ import annotations

import os
import sys
from pathlib import Path

_REEXEC_ENV = "GRADUS_DEMO_INTERPRETER_CHECKED"


def add_repo_root_to_sys_path() -> None:
    root = Path(__file__).resolve().parents[1]
    candidates = [root, root / "src"]
    for candidate in candidates:
        candidate_str = str(candidate)
        if candidate_str not in sys.path:
            sys.path.insert(0, candidate_str)


def repository_python() -> Path:
    """Path to the repository-local Python interpreter, if present."""
    return Path(__file__).resolve().parents[1] / ".venv" / "bin" / "python"


def current_python_can_run_demo() -> bool:
    """Whether this interpreter can parse MusicXML and import the package deps."""
    try:
        import xml.parsers.expat  # noqa: F401
        from xml.etree import ElementTree

        ElementTree.fromstring(b"<score/>")
        import partitura  # noqa: F401
    except Exception:
        return False
    return True


def ensure_usable_python() -> None:
    """Restart demo entry points under the repo .venv if this Python cannot.

    Some system interpreters have a broken ``pyexpat`` (for example a libexpat
    ABI mismatch) or lack the demo dependencies. Without this guard the browser
    shows a cryptic ``No module named expat`` error instead of the dashboard.
    The re-exec is bounded by an environment marker so it can never loop.
    """
    if os.environ.get(_REEXEC_ENV) == "1":
        return
    os.environ[_REEXEC_ENV] = "1"
    if current_python_can_run_demo():
        return
    interpreter = repository_python()
    if interpreter.is_file() and os.access(interpreter, os.X_OK):
        print(
            "Current Python cannot load MusicXML for the Gradus demo; "
            f"restarting with {interpreter}.",
            flush=True,
        )
        os.execv(str(interpreter), [str(interpreter), *sys.argv])
    raise RuntimeError(
        "This Python interpreter cannot load MusicXML for the Gradus demo "
        "(missing/broken expat or partitura). Use the repository environment: "
        f"{interpreter} scripts/demo.py --no-open"
    )
