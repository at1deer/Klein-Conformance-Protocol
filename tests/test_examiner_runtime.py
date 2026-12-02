"""Recovery is an execution, with its own authority and its own reserve."""

from __future__ import annotations

import json
from pathlib import Path

from klein.examiner.runtime import ExaminerError, ExaminerRuntime
from klein.profiles.reference import discrete_implementation
from klein.runtime.backends import InProcessBackend
from klein.runtime.device import DeviceScenario
from klein.runtime.session import RuntimeSession
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.planner import solve_contract


def _primary(tmp_path: Path, *, separate: bool, reserve: int):
    contract = recovery_contract(separate=separate, reserve=reserve)
    certificate = solve_contract(contract).certificate
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, certificate, implementation)
    scenario = DeviceScenario(
        backend_id=implementation.backend_id,
        profile=contract.profile,
        contract=contract,
        true_initial="ready_l",
    )
    backend = InProcessBackend(scenario)
    session = RuntimeSession(backend, executable, tmp_path / "primary.jsonl", contract=contract)
    session.connect()
    session.validate()
    session.arm(operator_ack=True)
    assert session.run().value == "completed"
    symbol = session.evidence()["observations"][-1]["signals"]["examiner_observation"]
    return contract, certificate, backend, symbol


def test_ambiguous_recovery_does_not_execute(tmp_path: Path) -> None:
    contract, certificate, backend, symbol = _primary(tmp_path, separate=False, reserve=1)
    before = backend.device.submit_count
    examiner = ExaminerRuntime(
        contract,
        certificate,
        backend,
        tmp_path / "examiner.jsonl",
        credential="examiner-key",
    )
    result = examiner.recover(symbol)
    assert result["executed"] is False
    assert result["status"] == "ambiguous"
    assert result["consumed"]["recovery"] == 0
    assert backend.device.submit_count == before
    assert result["physical_execution_proved"] is False
    journal = (tmp_path / "examiner.jsonl").read_text(encoding="utf-8")
    assert "state" not in journal


def test_successful_recovery_depletes_the_reserve(tmp_path: Path) -> None:
    contract, certificate, backend, symbol = _primary(tmp_path, separate=True, reserve=1)
    examiner = ExaminerRuntime(
        contract,
        certificate,
        backend,
        tmp_path / "examiner.jsonl",
        credential="examiner-key",
    )
    first = examiner.recover(symbol)
    assert first["executed"] is True
    assert first["consumed"]["recovery"] == 1
    assert first["predicted_after_recovery"]["recovery"] == 0
    assert first["consumed"] != first["predicted_after_recovery"]
    before = backend.device.submit_count
    disturbed = backend.device.disturb(contract.relapse.transitions)
    second = examiner.recover_again(disturbed["signals"]["examiner_observation"])
    assert second["executed"] is False
    assert second["status"] == "infeasible"
    assert second["consumed"]["recovery"] == 1
    assert backend.device.submit_count == before
    ledger = json.loads((tmp_path / "examiner.reserve.json").read_text(encoding="utf-8"))
    assert ledger["consumed"]["recovery"] == 1
    assert ledger["depleted"] == ["recovery"]


def test_funded_second_recovery_spends_only_the_remaining_reserve(tmp_path: Path) -> None:
    contract, certificate, backend, symbol = _primary(tmp_path, separate=True, reserve=2)
    examiner = ExaminerRuntime(
        contract,
        certificate,
        backend,
        tmp_path / "examiner.jsonl",
        credential="examiner-key",
    )
    first = examiner.recover(symbol)
    assert first["executed"] is True
    assert first["predicted_after_recovery"]["recovery"] == 1
    disturbed = backend.device.disturb(contract.relapse.transitions)
    second = examiner.recover_again(disturbed["signals"]["examiner_observation"])
    assert second["executed"] is True
    assert second["consumed"]["recovery"] == 2
    assert second["predicted_after_second"]["recovery"] == 0
    assert len(second["receipts"]) == 2
    assert {item["action"] for item in second["receipts"]} <= {"fix_left", "fix_right"}


def test_wrong_credential_cannot_submit(tmp_path: Path) -> None:
    contract, certificate, backend, _symbol = _primary(tmp_path, separate=True, reserve=2)
    try:
        ExaminerRuntime(contract, certificate, backend, tmp_path / "no.jsonl", credential="intruder")
    except ExaminerError as exc:
        assert "credential" in str(exc)
    else:
        raise AssertionError("an intruder credential was accepted")
