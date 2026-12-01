"""An outside project authors its own latch and runs correction through its own backend."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND = Path("src/klein/sdk/kcp_backend.py")

CONTRACT = {
    "schema_version": "klein.transition.contract.v1",
    "jurisdiction": "PLANNING_MODEL",
    "physical_execution_proved": False,
    "contract_id": "parcel-latch",
    "profile": "klein.profile.parcel-latch.v1",
    "states": [
        {"id": "idle", "values": {}, "controller_observation": "idle", "examiner_observation": "hidden"},
        {"id": "shifted", "values": {}, "controller_observation": "shifted", "examiner_observation": "hidden"},
        {"id": "seated", "values": {}, "controller_observation": "seated", "examiner_observation": "seated"},
        {"id": "freed", "values": {}, "controller_observation": "freed", "examiner_observation": "freed"},
    ],
    "actions": [
        {
            "name": "shift",
            "controller": "primary",
            "deterministic": True,
            "cost": {"actuation": 1},
            "transitions": [{"source": "idle", "outcomes": [{"to": "shifted", "observation": "shifted"}]}],
        },
        {
            "name": "seat",
            "controller": "primary",
            "deterministic": True,
            "cost": {"actuation": 1},
            "transitions": [{"source": "shifted", "outcomes": [{"to": "seated", "observation": "seated"}]}],
        },
        {
            "name": "free",
            "controller": "examiner",
            "deterministic": True,
            "cost": {"recovery": 1},
            "transitions": [{"source": "seated", "outcomes": [{"to": "freed", "observation": "freed"}]}],
        },
    ],
    "initial": ["idle"],
    "goals": [{"id": "seated", "states": ["seated"]}],
    "examiner": {
        "examiner_id": "latch-examiner",
        "actions": ["free"],
        "goal_states": ["freed"],
        "observable_symbols": ["hidden", "seated", "freed"],
        "budget": {"recovery": 2},
        "deadline": 2,
        "credentials": ["latch-key"],
        "post_success_actions": ["free"],
    },
    "relapse": {"enabled": True, "transitions": {"freed": "seated"}},
    "deadline": 3,
    "budget": {"actuation": 2},
    "recovery_requirement": "report_only",
    "notes": "A parcel latch authored outside the built-in profiles. This is a planning model.",
}

IMPLEMENTATION = {
    "schema_version": "klein.transition.implementation.v1",
    "profile": "klein.profile.parcel-latch.v1",
    "backend_id": "parcel-latch",
    "physical_realization": "simulated",
    "bindings": [
        {"action": "shift", "operation": "shift"},
        {"action": "seat", "operation": "seat"},
        {"action": "free", "operation": "free"},
    ],
}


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


def test_an_external_latch_executes_correction_through_its_own_backend(tmp_path: Path) -> None:
    project = tmp_path / "parcel-latch"
    project.mkdir()
    (project / "contract.json").write_text(json.dumps(CONTRACT, indent=2) + "\n", encoding="utf-8")
    (project / "implementation.json").write_text(json.dumps(IMPLEMENTATION, indent=2) + "\n", encoding="utf-8")
    (project / "project.json").write_text(
        json.dumps(
            {
                "schema_version": "klein.project.v1",
                "profile": CONTRACT["profile"],
                "contract_id": CONTRACT["contract_id"],
                "contract": "contract.json",
                "physical_execution_proved": False,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    backend = project / "latch_backend.py"
    shutil.copyfile(BACKEND, backend)
    assert "import klein" not in backend.read_text(encoding="utf-8")
    assert _cli(project, "validate", "contract.json")["ok"] is True
    planned = _cli(project, "plan", "contract.json", "--output", "certificate.json")
    assert planned["ok"] is True, planned
    assert _cli(project, "verify", "certificate.json", "--contract", "contract.json")["ok"] is True
    assert _cli(
        project,
        "compile",
        "contract.json",
        "certificate.json",
        "implementation.json",
        "--output",
        "executable.json",
    )["ok"] is True
    command = f"{sys.executable} {backend}"
    ran = _cli(
        project,
        "run",
        "contract.json",
        "executable.json",
        "--output",
        "run",
        "--initial",
        "idle",
        "--operator-ack",
        "--backend-command",
        command,
        "--certificate",
        "certificate.json",
        "--recover",
        "--disturb",
    )
    assert ran["ok"] is True, ran
    assert ran["physical_execution_proved"] is False
    recovery = ran["recovery"]
    assert isinstance(recovery, dict)
    assert recovery["executed"] is True
    assert recovery["consumed"]["recovery"] == 2
    receipt = json.loads((project / "run" / "recovery_receipt.json").read_text(encoding="utf-8"))
    assert receipt["executed"] is True
    assert receipt["session_id"]
    journal = (project / "run" / "examiner_journal.jsonl").read_text(encoding="utf-8")
    assert "recovery_completed" in journal
    assert receipt["session_id"] in journal
    for name in ("contract.json", "certificate.json", "implementation.json", "executable.json", "project.json"):
        shutil.copyfile(project / name, project / "run" / name)
    packed = _cli(project, "export-package", "run", "--output", "latch.kcpp")
    assert packed["ok"] is True
    verified = _cli(project, "verify", "latch.kcpp")
    assert verified["ok"] is True, verified
    assert verified["authorized"] is False
    assert verified["physical_execution_proved"] is False
    claims = {claim["name"]: claim["verdict"] for claim in verified["claims"]}
    assert claims["execution"] == "established"
    assert claims["examiner_record"] == "established"
    assert claims["recovery_link"] == "established"
