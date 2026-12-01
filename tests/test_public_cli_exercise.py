"""Drive the public CLI through a recovery project.

The child process uses ``python -m klein.platform.cli``. It does not import
Klein itself. A later clean installation uses the same commands.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _cli(directory: Path, *args: str) -> dict[str, object]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path("src").resolve())
    completed = subprocess.run(
        [sys.executable, "-m", "klein.platform.cli", *args, "--json"],
        cwd=directory,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.stdout, completed.stderr
    payload = json.loads(completed.stdout)
    payload["exit_code"] = completed.returncode
    return payload


def test_a_recovery_project_can_be_planned_executed_and_packed(tmp_path: Path) -> None:
    project = tmp_path / "project"
    created = _cli(tmp_path, "init", str(project), "--profile", "recovery")
    assert created["ok"] is True
    assert (project / "implementation.json").is_file()
    assert _cli(project, "validate", "project.json")["ok"] is True
    planned = _cli(project, "plan", "project.json", "--output", "certificate.json")
    assert planned["ok"] is True
    assert planned["physical_execution_proved"] is False
    verified = _cli(project, "verify", "certificate.json", "--contract", "contract.json")
    assert verified["ok"] is True
    compiled = _cli(
        project,
        "compile",
        "contract.json",
        "certificate.json",
        "implementation.json",
        "--output",
        "executable.json",
    )
    assert compiled["ok"] is True
    ran = _cli(
        project,
        "simulate",
        "contract.json",
        "executable.json",
        "--output",
        "run",
        "--initial",
        "ready_l",
        "--operator-ack",
    )
    assert ran["ok"] is True
    assert ran["physical_execution_proved"] is False
    for name in ("contract.json", "certificate.json", "implementation.json", "executable.json", "project.json"):
        shutil.copyfile(project / name, project / "run" / name)
    packed = _cli(project, "export-package", "run", "--output", "run.kcpp")
    assert packed["ok"] is True
    package = _cli(project, "verify", "run.kcpp")
    rejected = [claim for claim in package["claims"] if claim["verdict"] == "rejected"]
    assert package["ok"] is True, rejected
    assert package["authorized"] is False
    disturbed = _cli(
        project,
        "simulate",
        "contract.json",
        "executable.json",
        "--output",
        "disturbed",
        "--initial",
        "ready_l",
        "--operator-ack",
        "--uncertain-once",
    )
    assert disturbed["ok"] is False
    recovered = _cli(project, "recover", "certificate.json", "--observation", "side_l")
    assert recovered["ok"] is True
