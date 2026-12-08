"""Demo launch guard for broken system Python XML/dependency setups."""
from __future__ import annotations

import os
import sys

import pytest

from scripts import _bootstrap as bootstrap


def test_capable_interpreter_is_left_alone(monkeypatch):
    monkeypatch.delenv(bootstrap._REEXEC_ENV, raising=False)
    monkeypatch.setattr(bootstrap, "current_python_can_run_demo", lambda: True)
    calls: list[tuple] = []
    monkeypatch.setattr(os, "execv", lambda *args: calls.append(args))
    bootstrap.ensure_usable_python()
    assert calls == []


def test_broken_interpreter_reexecs_under_repository_venv(monkeypatch, tmp_path):
    interpreter = tmp_path / "python"
    interpreter.write_text("")
    interpreter.chmod(0o755)
    monkeypatch.delenv(bootstrap._REEXEC_ENV, raising=False)
    monkeypatch.setattr(bootstrap, "current_python_can_run_demo", lambda: False)
    monkeypatch.setattr(bootstrap, "repository_python", lambda: interpreter)
    calls: list[tuple] = []

    def fake_execv(path, argv):
        calls.append((path, argv))
        raise RuntimeError("reexec requested")

    monkeypatch.setattr(os, "execv", fake_execv)
    with pytest.raises(RuntimeError, match="reexec requested"):
        bootstrap.ensure_usable_python()
    assert calls == [(str(interpreter), [str(interpreter), *sys.argv])]


def test_broken_interpreter_without_venv_reports_actionable_error(monkeypatch, tmp_path):
    monkeypatch.delenv(bootstrap._REEXEC_ENV, raising=False)
    monkeypatch.setattr(bootstrap, "current_python_can_run_demo", lambda: False)
    monkeypatch.setattr(bootstrap, "repository_python", lambda: tmp_path / "missing")
    with pytest.raises(RuntimeError, match="cannot load MusicXML"):
        bootstrap.ensure_usable_python()


def test_current_environment_can_parse_musicxml():
    assert bootstrap.current_python_can_run_demo() is True
