"""A frozen host must not treat its own executable as a Python interpreter."""

from __future__ import annotations

import sys
from pathlib import Path

from klein.runtime.backends import agent_command


def test_a_real_interpreter_uses_the_agent_module(tmp_path: Path) -> None:
    command = agent_command(tmp_path / "scenario.json")
    assert command[1:3] == ["-m", "klein.runtime.agent"]
    assert Path(command[0]).name.lower() in {"python", "python3", "python.exe", "python3.exe", "pythonw.exe"}


def test_a_frozen_host_launches_the_sibling_backend(tmp_path: Path, monkeypatch) -> None:
    suffix = ".exe" if sys.platform == "win32" else ""
    backend = tmp_path / f"klein-backend{suffix}"
    backend.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / f"klein-studio{suffix}"))
    command = agent_command(tmp_path / "scenario.json")
    assert command[0] == str(backend)
    assert command[1].endswith("scenario.json")
    assert "-m" not in command
