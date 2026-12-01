"""A journal is checked by rebuilding the run, not by trusting its verdict."""

from __future__ import annotations

import json
from pathlib import Path

from klein.platform.api import execute
from klein.platform.bundle import verify_platform_bundle, write_bundle
from klein.platform.execution_evidence import verify_execution_record
from klein.profiles.dmf.laboratory import nominal_line, stuck_line
from klein.profiles.reference import discrete_implementation
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.model import ExecutableContract, TransitionCertificate, TransitionContract
from klein.transition.planner import solve_contract


def _run(tmp_path: Path, *, scenario: TransitionContract | None = None, true_initial: str = "ready_l"):
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, certificate, implementation)
    ran = execute(
        contract,
        executable,
        tmp_path / "run",
        backend="inprocess",
        true_initial=true_initial,
        operator_ack=True,
        scenario_contract=scenario,
    )
    journal = (tmp_path / "run" / "journal.jsonl").read_bytes()
    return contract, certificate, executable, ran["evidence"], journal, ran


def test_completed_record_is_consistent_and_not_a_physical_proof(tmp_path: Path) -> None:
    contract, certificate, executable, evidence, journal, ran = _run(tmp_path)
    report = verify_execution_record(contract, certificate, executable, evidence, journal)
    assert report["evidence_integrity"] == "pass"
    assert report["execution_consistent"] is True
    assert report["contract_satisfied"] is True
    assert report["recovery_satisfied"] == "not_executed"
    assert report["physical_execution_proved"] is False
    assert report["physical_validation"] == "not_applicable"
    assert ran["session_state"] == "completed"
    assert report["resources_consumed"]["preparation"] == 1
    assert report["resources_consumed"]["actuation"] == 1


def test_faulted_record_stays_a_verifiable_failure(tmp_path: Path) -> None:
    nominal = nominal_line()
    certificate = solve_contract(nominal).certificate
    implementation = discrete_implementation(nominal).model_copy(
        update={"profile": nominal.profile, "backend_id": "dmf-reference"}
    )
    executable = compile_executable(nominal, certificate, implementation)
    ran = execute(
        nominal,
        executable,
        tmp_path / "stuck",
        backend="inprocess",
        true_initial="h-c0",
        operator_ack=True,
        scenario_contract=stuck_line(),
    )
    journal = (tmp_path / "stuck" / "journal.jsonl").read_bytes()
    report = verify_execution_record(nominal, certificate, executable, ran["evidence"], journal)
    assert report["execution_consistent"] is True
    assert report["contract_satisfied"] is False
    assert report["reason"] == "recorded_failure"
    assert ran["session_state"] == "faulted"


def test_invented_completion_missing_ack_wrong_branch_and_receipt_are_rejected(tmp_path: Path) -> None:
    contract, certificate, executable, evidence, journal, _ran = _run(tmp_path)
    events = [json.loads(line) for line in journal.decode("utf-8").splitlines()]
    cut = events[: events.index(next(event for event in events if event["kind"] == "submit")) + 3]
    cut.append({"kind": "completed", "payload": {"divergence": False}})
    cut.append({"kind": "state", "payload": {"state": "completed"}})
    invented_evidence = {
        **evidence,
        "session_state": "completed",
        "divergence": False,
        "observations": evidence["observations"][:1],
        "acks": evidence["acks"][:1],
        "resources_consumed": {"preparation": 1, "actuation": 0},
    }
    assert verify_execution_record(contract, certificate, executable, invented_evidence, _dump(cut))[
        "reason"
    ] == "invented_completion"

    without_ack = [event for event in events if event["kind"] != "ack"]
    assert verify_execution_record(contract, certificate, executable, evidence, _dump(without_ack))["execution_consistent"] is False

    wrong = json.loads(json.dumps(events))
    observation_at = next(index for index, event in enumerate(wrong) if event["kind"] == "observation")
    wrong[observation_at]["payload"]["signals"]["observation"] = "not-a-branch"
    wrong = wrong[: observation_at + 1]
    wrong.append({"kind": "state", "payload": {"state": "faulted"}})
    wrong_evidence = json.loads(json.dumps(evidence))
    wrong_evidence["observations"] = [wrong[observation_at]["payload"]]
    wrong_evidence["acks"] = evidence["acks"][:1]
    wrong_evidence["session_state"] = "faulted"
    wrong_evidence["divergence"] = True
    wrong_evidence["resources_consumed"] = {"preparation": 1, "actuation": 0}
    wrong_report = verify_execution_record(contract, certificate, executable, wrong_evidence, _dump(wrong))
    assert wrong_report["execution_consistent"] is True
    assert wrong_report["contract_satisfied"] is False

    lied = {**evidence, "resources_consumed": {"actuation": 0}}
    assert verify_execution_record(contract, certificate, executable, lied, journal)["reason"] == "resource_receipt"

    truncated = events[:-2]
    claimed = {**evidence, "session_state": "completed"}
    assert verify_execution_record(contract, certificate, executable, claimed, _dump(truncated))["reason"] == "contradictory_final_state"


def test_bundle_keeps_the_verdicts_separate(tmp_path: Path) -> None:
    contract, certificate, executable, evidence, journal, _ran = _run(tmp_path)
    implementation = discrete_implementation(contract)
    run = tmp_path / "run"
    files = {
        "contract.json": _bytes(contract),
        "certificate.json": _bytes(certificate),
        "implementation.json": _bytes(implementation),
        "executable.json": _bytes(executable),
        "evidence.json": json.dumps(evidence, sort_keys=True).encode("utf-8") + b"\n",
        "journal.jsonl": journal,
    }
    bundle = tmp_path / "run.kcpb"
    write_bundle(bundle, files)
    report = verify_platform_bundle(bundle, None)
    assert report["ok"] is True
    assert report["contract_satisfied"] is True
    assert report["recovery_satisfied"] == "not_executed"
    assert report["physical_execution_proved"] is False
    assert report["stages"]["signature"] == "not_requested"
    assert report["stages"]["trust"] == "not_requested"
    assert report["stages"]["execution"] == "pass"
    failed = {**evidence, "session_state": "completed", "divergence": True}
    files["evidence.json"] = json.dumps(failed, sort_keys=True).encode("utf-8") + b"\n"
    write_bundle(tmp_path / "contradiction.kcpb", files)
    contradiction = verify_platform_bundle(tmp_path / "contradiction.kcpb", None)
    assert contradiction["ok"] is False
    assert contradiction["reason"] == "contradictory_final_state"
    assert contradiction["contract_satisfied"] is False
    assert run.is_dir()


def _replace_final(events: list[dict[str, object]], state: str) -> list[dict[str, object]]:
    copied = json.loads(json.dumps(events))
    copied[-1] = {"kind": "state", "payload": {"state": state}}
    return copied


def _dump(events: list[dict[str, object]]) -> bytes:
    return b"".join(json.dumps(event, sort_keys=True).encode("utf-8") + b"\n" for event in events)


def _bytes(model: TransitionContract | TransitionCertificate | ExecutableContract | object) -> bytes:
    dumped = model.model_dump(mode="json")  # type: ignore[attr-defined]
    return json.dumps(dumped, indent=2, sort_keys=True).encode("utf-8") + b"\n"
