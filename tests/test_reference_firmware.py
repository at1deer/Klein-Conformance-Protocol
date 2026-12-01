"""Host-compiled firmware reference. It does not open a board port."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from klein.runtime.backends import SubprocessBackend
from klein.runtime.device import DeviceScenario
from klein.runtime.session import RuntimeSession
from klein.transition.compiler import compile_executable
from klein.transition.model import (
    ActionSpec,
    Binding,
    GoalCondition,
    ImplementationMap,
    Outcome,
    StateSpec,
    TransitionContract,
    TransitionSpec,
)
from klein.transition.planner import solve_contract

ROOT = Path("firmware/reference")


def _compile(tmp_path: Path, *sources: str, output: str) -> Path:
    files = [str((ROOT / name).resolve()) for name in sources]
    gcc = shutil.which("gcc") or shutil.which("cc")
    dest = tmp_path / output
    if gcc is not None:
        subprocess.run(
            [gcc, "-std=c11", "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-o", str(dest), *files],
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
    quoted = " ".join(f'"{item}"' for item in files)
    command = f'call "{bat}" && cl /nologo /std:c11 /W4 /WX /D_CRT_SECURE_NO_WARNINGS {quoted} /Fe:"{dest}"'
    subprocess.run(command, cwd=tmp_path, check=True, shell=True)
    return dest


def _contract(profile: str, initial: str, action: str, dest: str) -> TransitionContract:
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="firmware-reference",
        profile=profile,
        states=[
            StateSpec(id=initial, values={}, controller_observation=initial, examiner_observation=initial),
            StateSpec(id=dest, values={}, controller_observation=dest, examiner_observation=dest),
        ],
        actions=[
            ActionSpec(
                name=action,
                controller="primary",
                deterministic=True,
                idempotent=True,
                safe_to_retry=True,
                cost={"actuation": 1},
                transitions=[TransitionSpec(source=initial, outcomes=[Outcome(to=dest, observation=dest)])],
            )
        ],
        initial=[initial],
        goals=[GoalCondition(id="done", states=[dest])],
        partial_observability=False,
        deadline=2,
        budget={"actuation": 1},
        recovery_requirement="not_required",
        notes="Low-voltage firmware reference. The host build is not a measurement.",
    )


def _run(binary: Path, contract: TransitionContract, initial: str, directory: Path) -> dict[str, object]:
    certificate = solve_contract(contract).certificate
    implementation = ImplementationMap(
        schema_version="klein.transition.implementation.v1",
        profile=contract.profile,
        backend_id="firmware-reference",
        physical_realization="emulated",
        bindings=[Binding(action=action.name, operation=action.name) for action in contract.actions],
    )
    executable = compile_executable(contract, certificate, implementation)
    scenario = DeviceScenario(
        backend_id="firmware-reference",
        profile=contract.profile,
        contract=contract,
        true_initial=initial,
    )
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "scenario.json"
    path.write_text(scenario.model_dump_json(), encoding="utf-8")
    backend = SubprocessBackend(path, [str(binary), str(path)])
    try:
        session = RuntimeSession(backend, executable, directory / "journal.jsonl", contract=contract)
        session.connect()
        session.validate()
        session.arm(operator_ack=True)
        final = session.run()
        return {"state": final.value, "evidence": session.evidence()}
    finally:
        backend.close()


def test_led_and_dry_contact_run_through_the_runtime(tmp_path: Path) -> None:
    binary = _compile(tmp_path, "device.c", "host_main.c", output="kcp-reference.exe" if sys.platform == "win32" else "kcp-reference")
    led = _run(binary, _contract("klein.profile.led.v1", "dark", "led_on", "lit"), "dark", tmp_path / "led")
    assert led["state"] == "completed"
    evidence = led["evidence"]
    assert evidence["physical_execution_proved"] is False
    assert evidence["observations"][0]["signals"]["led"] == "lit"
    assert evidence["observations"][0]["quality"] == "modeled"
    contact = _run(
        binary,
        _contract("klein.profile.dry-contact.v1", "open", "contact", "counted"),
        "open",
        tmp_path / "contact",
    )
    assert contact["state"] == "completed"
    assert contact["evidence"]["observations"][0]["signals"]["contact_count"] == 1
    validated = [
        json.loads(line)["payload"]["capabilities"]
        for line in (tmp_path / "led" / "journal.jsonl").read_text(encoding="utf-8").splitlines()
        if json.loads(line)["kind"] == "validated"
    ]
    assert validated[0]["energizes_high_voltage"] is False
    assert validated[0]["label"] == "firmware-reference"


def test_duplicate_execution_identity_and_faults_are_recorded(tmp_path: Path) -> None:
    binary = _compile(tmp_path, "device.c", "host_main.c", output="kcp-reference.exe" if sys.platform == "win32" else "kcp-reference")
    scenario = {
        "backend_id": "firmware-reference",
        "profile": "klein.profile.led.v1",
        "true_initial": "dark",
    }
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(scenario), encoding="utf-8")
    hello = {"v": 1, "type": "hello", "protocols": ["kcp.wire.v1"]}
    turn_on = {"v": 1, "type": "submit", "corr": 1, "exec_id": "led-1", "operation": "led_on", "args": {"action": "led_on"}}
    messages = [
        hello,
        turn_on,
        turn_on,
        {"v": 1, "type": "observe_query", "corr": 2},
        {"v": 1, "type": "submit", "corr": 3, "exec_id": "bad-1", "operation": "overload"},
        {"v": 1, "type": "health_query", "corr": 4},
        {"v": 1, "type": "nope"},
    ]
    payload = "".join(json.dumps(message) + "\n" for message in messages)
    completed = subprocess.run([str(binary), str(path)], input=payload, capture_output=True, text=True, check=False, timeout=5)
    assert completed.returncode == 0, completed.stderr
    replies = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
    assert replies[1]["status"] == "applied"
    assert replies[2]["status"] == "applied"
    assert replies[3]["signals"]["transitions"] == 1
    assert replies[3]["signals"]["led"] == "lit"
    assert replies[4]["status"] == "rejected"
    assert replies[4]["message"].startswith("fault:")
    assert replies[5]["faults"] == 1
    assert replies[6]["type"] == "error"
    malformed = subprocess.run(
        [str(binary), str(path)],
        input='{"v":1,"type":"hello"} trailing\n',
        capture_output=True,
        text=True,
        check=False,
    )
    assert "trailing characters" in malformed.stdout


def test_unconfirmed_board_image_opens_no_port(tmp_path: Path) -> None:
    binary = _compile(tmp_path, "board_main.c", output="kcp-board.exe" if sys.platform == "win32" else "kcp-board")
    completed = subprocess.run([str(binary)], capture_output=True, text=True, check=False)
    assert completed.returncode == 2
    assert "no port was opened" in completed.stderr
    source = "\n".join(path.read_text(encoding="utf-8") for path in ROOT.glob("*.c")) + "\n" + (ROOT / "pins.h").read_text(encoding="utf-8")
    assert "CreateFile" not in source
    assert "/dev/tty" not in source
    assert "kcp_pin_led = KCP_PIN_UNASSIGNED" in source
    assert "kcp_pin_dry_contact = KCP_PIN_UNASSIGNED" in source
