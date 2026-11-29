from types import SimpleNamespace
from unittest.mock import patch

from scripts.serve_practice_demo import _open_in_brave


def test_open_in_brave_uses_exact_ready_url():
    with patch("scripts.serve_practice_demo.subprocess.run") as run:
        run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        _open_in_brave("http://127.0.0.1:43210/")

    run.assert_called_once_with(
        ["open", "-a", "Brave Browser", "http://127.0.0.1:43210/"],
        capture_output=True,
        text=True,
        check=False,
    )


def test_open_in_brave_failure_is_nonfatal(capsys):
    with patch("scripts.serve_practice_demo.subprocess.run") as run:
        run.return_value = SimpleNamespace(returncode=1, stdout="", stderr="not installed")
        _open_in_brave("http://127.0.0.1:8765/")

    output = capsys.readouterr().out
    assert "Could not open Brave automatically" in output
    assert "Open this URL manually: http://127.0.0.1:8765/" in output
