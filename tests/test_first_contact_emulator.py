"""The First Contact host emulator is a labeled wire backend, not a device."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from klein.profiles.reference import discrete_implementation
from klein.runtime.device import DeviceScenario
from klein.tools.backend_conformance import execute_scenario
from klein.transition.model import (
    ActionSpec,
    GoalCondition,
    Outcome,
    StateSpec,
    TransitionContract,
    TransitionSpec,
)

SOURCE = Path("firmware/first_contact/emulator_main.c")


def _compile(tmp_path: Path) -> Path:
    source = SOURCE.resolve()
    gcc = shutil.which("gcc") or shutil.which("cc")
    if gcc is not None:
        dest = tmp_path / ("emulator.exe" if sys.platform == "win32" else "emulator")
        subprocess.run(
            [gcc, "-std=c11", "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-o", str(dest), str(source)],
            check=True,
        )
        return dest
    if sys.platform != "win32":
        pytest.skip("no C compiler")
    vswhere = Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        pytest.skip("no C compiler")
    install = subprocess.check_output(
        [
            str(vswhere),
            "-latest",
            "-products",
            "*",
            "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property",
            "installationPath",
        ],
        text=True,
    ).strip()
    bat = Path(install) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    dest = tmp_path / "emulator.exe"
    command = f'call "{bat}" && cl /nologo /std:c11 /W4 /WX /D_CRT_SECURE_NO_WARNINGS "{source}" /Fe:"{dest}"'
    subprocess.run(command, cwd=tmp_path, check=True, shell=True)
    return dest


def _state(state_id: str) -> StateSpec:
    return StateSpec(
        id=state_id,
        values={},
        controller_observation=state_id,
        examiner_observation=state_id,
    )


def _edge(source: str, dest: str) -> TransitionSpec:
    return TransitionSpec(source=source, outcomes=[Outcome(to=dest, observation=dest)])


def _contract(initial: str, actions: list[ActionSpec]) -> TransitionContract:
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="first-contact-bucket",
        profile="klein.first-contact.emulator.v1",
        states=[_state("unknown"), _state("left"), _state("right"), _state("recorded")],
        actions=actions,
        initial=[initial],
        goals=[GoalCondition(id="recorded", states=["recorded"])],
        partial_observability=False,
        deadline=4,
        budget={"sensing": 1, "actuation": 1, "recovery": 1},
        recovery_requirement="not_required",
        notes="Host emulator model. Orientation is not a measurement.",
    )


def _pulse_action() -> ActionSpec:
    return ActionSpec(
        name="pulse",
        controller="primary",
        deterministic=True,
        cost={"actuation": 1},
        transitions=[_edge("left", "right"), _edge("right", "left")],
    )


def _sight_action() -> ActionSpec:
    return ActionSpec(
        name="sight",
        controller="primary",
        deterministic=True,
        idempotent=True,
        safe_to_retry=True,
        cost={"sensing": 1},
        transitions=[_edge("unknown", "left")],
    )


def _recover_action(*sources: str) -> ActionSpec:
    return ActionSpec(
        name="recover",
        controller="primary",
        deterministic=True,
        idempotent=True,
        safe_to_retry=True,
        cost={"recovery": 1},
        transitions=[_edge(source, "recorded") for source in sources],
    )


def _observations(directory: Path) -> list[dict[str, object]]:
    found = []
    for line in (directory / "journal.jsonl").read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event["kind"] == "observation":
            found.append(event["payload"])
    return found


def test_malformed_pulse_text_is_rejected(tmp_path: Path) -> None:
    binary = _compile(tmp_path)
    accepted = subprocess.run([str(binary), "12"], capture_output=True, text=True, check=False)
    assert accepted.returncode == 0
    assert json.loads(accepted.stdout) == {
        "emulator": True,
        "physical_execution_proved": False,
        "profile": "klein.first-contact.emulator.v1",
        "pulses": 12,
    }
    for text in ("12abc", "-1", " 12", "+12", "1.5"):
        refused = subprocess.run([str(binary), text], capture_output=True, text=True, check=False)
        assert refused.returncode == 2
        assert "without extra characters" in refused.stderr
    overflow = subprocess.run([str(binary), "999999999999999999999"], capture_output=True, text=True, check=False)
    assert overflow.returncode == 2
    assert "overflows" in overflow.stderr


def test_the_runtime_drives_orientation_recovery_and_pulses(tmp_path: Path) -> None:
    binary = _compile(tmp_path)
    implementation = discrete_implementation(_contract("unknown", [_sight_action(), _recover_action("left")]))
    unknown = DeviceScenario(
        backend_id=implementation.backend_id,
        profile="klein.first-contact.emulator.v1",
        contract=_contract("unknown", [_sight_action(), _recover_action("left")]),
        true_initial="unknown",
    )
    recovered = execute_scenario(unknown, tmp_path / "recover", [str(binary)])
    assert recovered["state"] == "completed"
    assert recovered["physical_execution_proved"] is False
    observations = _observations(tmp_path / "recover")
    assert observations[0]["signals"]["orientation"] == "left"
    assert observations[0]["signals"]["emulator"] == "host"
    assert observations[0]["quality"] == "modeled"
    assert observations[0]["physical_execution_proved"] is False
    assert observations[-1]["signals"]["observation"] == "recorded"

    pulsed = DeviceScenario(
        backend_id=implementation.backend_id,
        profile="klein.first-contact.emulator.v1",
        contract=_contract("left", [_pulse_action(), _recover_action("right")]),
        true_initial="left",
    )
    assert execute_scenario(pulsed, tmp_path / "pulse", [str(binary)])["state"] == "completed"
    pulse_observations = _observations(tmp_path / "pulse")
    assert pulse_observations[0]["signals"]["orientation"] == "right"
    assert pulse_observations[0]["signals"]["pulse_count"] == 1

    missed = DeviceScenario(
        backend_id=implementation.backend_id,
        profile="klein.first-contact.emulator.v1",
        contract=_contract("unknown", [_sight_action(), _recover_action("left")]),
        true_initial="unknown",
        missing_observation_once=True,
    )
    assert execute_scenario(missed, tmp_path / "missed", [str(binary)])["state"] == "unknown"


def test_reconnection_reconciles_a_pulse_and_interruption_is_exported(tmp_path: Path) -> None:
    binary = _compile(tmp_path)
    scenario = {
        "backend_id": "bucket",
        "profile": "klein.first-contact.emulator.v1",
        "true_initial": "left",
        "contract": {
            "states": [
                {"id": "left", "examiner_observation": "left"},
                {"id": "right", "examiner_observation": "right"},
                {"id": "unknown", "examiner_observation": "unknown"},
            ],
            "actions": [
                {
                    "name": "pulse",
                    "transitions": [
                        {"source": "left", "outcomes": [{"to": "right", "observation": "right"}]},
                        {"source": "unknown", "outcomes": [{"to": "unknown", "observation": "missed"}]},
                    ],
                },
                {
                    "name": "sight",
                    "transitions": [{"source": "unknown", "outcomes": [{"to": "left", "observation": "left"}]}],
                },
            ],
        },
    }
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(scenario), encoding="utf-8")
    hello = {"v": 1, "type": "hello", "protocols": ["kcp.wire.v1"]}
    submit = {"v": 1, "type": "submit", "corr": 1, "exec_id": "pulse-1", "operation": "pulse", "args": {"action": "pulse"}}
    first = _exchange(binary, path, [hello, submit, {"v": 1, "type": "observe_query", "corr": 2}])
    assert first[0]["label"] == "emulator"
    assert first[0]["resumed"] is False
    assert first[1]["status"] == "applied"
    assert first[2]["signals"]["orientation"] == "right"
    assert first[2]["signals"]["pulse_count"] == 1
    session_id = first[0]["session_id"]

    second = _exchange(binary, path, [hello, submit, {"v": 1, "type": "observe_query", "corr": 2}])
    assert second[0]["resumed"] is True
    assert second[0]["session_id"] == session_id
    assert second[1]["status"] == "applied"
    assert second[2]["signals"]["pulse_count"] == 1

    unknown = dict(scenario)
    unknown["true_initial"] = "unknown"
    missed_path = tmp_path / "missed.json"
    missed_path.write_text(json.dumps(unknown), encoding="utf-8")
    missed = _exchange(
        binary,
        missed_path,
        [hello, submit, {"v": 1, "type": "observe_query", "corr": 2}, {"v": 1, "type": "submit", "corr": 3, "exec_id": "sight-1", "args": {"action": "sight"}}, {"v": 1, "type": "observe_query", "corr": 4}],
    )
    assert missed[2]["signals"]["orientation"] == "unknown"
    assert missed[2]["signals"]["missed_pulses"] == 1
    assert missed[2]["quality"] == "modeled"
    assert missed[4]["signals"]["orientation"] == "left"

    events = tmp_path / "cut.json"
    events.write_text(json.dumps(scenario), encoding="utf-8")
    proc = subprocess.Popen(
        [str(binary), str(events)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None
    proc.stdin.write('{"v":1')
    proc.stdin.close()
    _stdout, stderr = proc.communicate(timeout=5)
    assert proc.returncode == 3
    assert "interrupted" in stderr
    assert "! interrupted" in (events.with_name(events.name + ".events.jsonl")).read_text(encoding="utf-8")


def _exchange(binary: Path, scenario: Path, messages: list[dict[str, object]]) -> list[dict[str, object]]:
    payload = "".join(json.dumps(message) + "\n" for message in messages)
    completed = subprocess.run(
        [str(binary), str(scenario)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )
    assert completed.returncode == 0, completed.stderr
    return [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
