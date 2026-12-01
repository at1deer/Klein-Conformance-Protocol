"""The public SDK backend must qualify without importing Klein."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from klein.profiles.reference import discrete_implementation
from klein.runtime.device import DeviceScenario
from klein.tools.backend_conformance import execute_scenario
from klein.transition.examples import recovery_contract

BACKEND = Path("src/klein/sdk/kcp_backend.py")


def _backend():
    spec = importlib.util.spec_from_file_location("kcp_sdk_backend", BACKEND)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_diagnostic_does_not_promote_a_modeled_journal(tmp_path: Path) -> None:
    journal = tmp_path / "journal.jsonl"
    journal.write_text(
        "\n".join(
            [
                json.dumps({"kind": "hello", "payload": {"session_id": "s1", "selected_protocol": "kcp.wire.v1"}}),
                json.dumps({"kind": "observation", "payload": {"session_id": "s1", "quality": "modeled"}}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    spec = importlib.util.spec_from_file_location("kcp_sdk_diagnose", Path("src/klein/sdk/diagnose.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    summary = module.summarize(journal)
    assert summary["measured_observations"] == 0
    assert summary["physical_execution_proved"] is False
    assert summary["session_ids"] == ["s1"]


def test_the_template_does_not_import_klein() -> None:
    source = BACKEND.read_text(encoding="utf-8")
    assert "import klein" not in source
    assert "klein." not in source


def test_the_sdk_backend_matches_the_host_reference(tmp_path: Path) -> None:
    contract = recovery_contract(separate=True, reserve=2)
    implementation = discrete_implementation(contract)
    scenario = DeviceScenario(
        backend_id=implementation.backend_id,
        profile=contract.profile,
        contract=contract,
        true_initial="ready_l",
    )
    reference = execute_scenario(scenario, tmp_path / "reference", None)
    external = execute_scenario(
        scenario,
        tmp_path / "sdk",
        [sys.executable, str(BACKEND.resolve())],
    )
    assert reference["state"] == external["state"] == "completed"
    assert reference["symbol"] == external["symbol"]
    assert external["physical_execution_proved"] is False


def test_uncertain_and_repeated_identity_do_not_look_like_success(tmp_path: Path) -> None:
    contract = recovery_contract(separate=True, reserve=2)
    implementation = discrete_implementation(contract)
    scenario = DeviceScenario(
        backend_id=implementation.backend_id,
        profile=contract.profile,
        contract=contract,
        true_initial="ready_l",
        uncertain_once=True,
    )
    result = execute_scenario(scenario, tmp_path / "uncertain", [sys.executable, str(BACKEND.resolve())])
    assert result["state"] != "completed"

    module = _backend()
    device = module.Device({"true_initial": "ready_l", "backend_id": "kit", "contract": contract.model_dump(mode="json")})
    first = device.reply(
        {"v": 1, "type": "submit", "exec_id": "same", "operation": "mark", "args": {"action": "mark"}, "corr": 1}
    )
    assert first["status"] == "applied"
    state = device.state
    second = device.reply(
        {"v": 1, "type": "submit", "exec_id": "same", "operation": "finish", "args": {"action": "finish"}, "corr": 2}
    )
    assert second == first
    assert device.state == state


def test_a_disturbance_is_refused_unless_the_scenario_allows_it() -> None:
    module = _backend()
    device = module.Device({"true_initial": "idle", "backend_id": "kit", "contract": {"actions": [], "states": []}})
    reply = device.reply({"v": 1, "type": "disturb", "corr": 1, "transitions": {"idle": "seated"}})
    assert reply["type"] == "error"
    assert device.state == "idle"


def test_bad_version_duplicate_keys_and_a_foreign_protocol_are_rejected() -> None:
    module = _backend()
    try:
        module.decode('{"v": 2, "type": "hello"}')
    except ValueError as exc:
        assert "version" in str(exc)
    else:
        raise AssertionError("an incompatible version was accepted")
    try:
        module.decode('{"v": 1, "type": "hello", "type": "submit"}')
    except ValueError as exc:
        assert "duplicate" in str(exc)
    else:
        raise AssertionError("a duplicate key was accepted")
    device = module.Device({"true_initial": "ready_l", "backend_id": "kit", "contract": {"actions": [], "states": []}})
    reply = device.reply({"v": 1, "type": "hello", "protocols": ["kcp.wire.v9"]})
    assert reply["type"] == "error"
    completed = subprocess.run(
        [sys.executable, str(BACKEND), "missing-scenario.json"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
