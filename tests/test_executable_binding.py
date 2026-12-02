"""Mutations of a certified executable must fail closed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from klein.common.hashing import canonical_json_sha256_ref, sha256_bytes
from klein.platform import api
from klein.platform.bundle import verify_platform_bundle, write_bundle
from klein.profiles.reference import discrete_implementation
from klein.runtime.backends import InProcessBackend
from klein.runtime.device import DeviceScenario
from klein.runtime.session import RuntimeSession, SessionError
from klein.transition.binding import check_binding, runtime_refusal
from klein.transition.checker import ReplayResult
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.model import Binding, PolicyNode
from klein.transition.planner import solve_contract


def _compiled(realization: str = "simulated"):
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    implementation = discrete_implementation(contract, realization)
    executable = compile_executable(contract, certificate, implementation)
    return contract, certificate, implementation, executable


def test_matching_executable_is_bound() -> None:
    contract, certificate, implementation, executable = _compiled()
    assert check_binding(contract, certificate, executable, implementation).ok
    assert runtime_refusal(contract, executable) is None


def test_policy_substitution_is_rejected() -> None:
    contract, certificate, implementation, executable = _compiled()
    assert executable.policy is not None
    terminal = PolicyNode(belief=list(executable.policy.belief), terminal=True)
    mutated = executable.model_copy(update={"policy": terminal})
    assert check_binding(contract, certificate, mutated, implementation).reason == "policy_mismatch"


def test_certificate_digest_substitution_is_rejected() -> None:
    contract, certificate, implementation, executable = _compiled()
    mutated = executable.model_copy(update={"certificate_digest": "sha256:" + "11" * 32})
    assert check_binding(contract, certificate, mutated, implementation).reason == "certificate_digest_mismatch"


def test_implementation_digest_substitution_is_rejected() -> None:
    contract, certificate, implementation, executable = _compiled()
    bindings = [
        implementation.bindings[0].model_copy(update={"operation": "substituted-operation"}),
        *implementation.bindings[1:],
    ]
    changed = implementation.model_copy(update={"bindings": bindings})
    assert check_binding(contract, certificate, executable, changed).reason == "implementation_digest_mismatch"


def test_operation_and_argument_substitution_are_rejected() -> None:
    contract, certificate, implementation, _executable = _compiled()
    bindings = [
        Binding(action=implementation.bindings[0].action, operation=implementation.bindings[0].operation, args={"lane": "west"}),
        *implementation.bindings[1:],
    ]
    implementation = implementation.model_copy(update={"bindings": bindings})
    executable = compile_executable(contract, certificate, implementation)
    operation = executable.steps[0].model_copy(update={"operation": "other-operation"})
    assert check_binding(
        contract,
        certificate,
        executable.model_copy(update={"steps": [operation, *executable.steps[1:]]}),
        implementation,
    ).reason == "step_mismatch"
    arguments = executable.steps[0].model_copy(update={"args": {"lane": "east"}})
    assert check_binding(
        contract,
        certificate,
        executable.model_copy(update={"steps": [arguments, *executable.steps[1:]]}),
        implementation,
    ).reason == "step_mismatch"


def test_recompile_accepts_a_legitimate_binding_change() -> None:
    contract, certificate, implementation, _executable = _compiled()
    bindings = [
        implementation.bindings[0].model_copy(update={"operation": "renamed-operation"}),
        *implementation.bindings[1:],
    ]
    changed = implementation.model_copy(update={"bindings": bindings})
    rebuilt = compile_executable(contract, certificate, changed)
    assert check_binding(contract, certificate, rebuilt, changed).ok
    assert rebuilt.steps[0].operation == "renamed-operation"


def test_physical_realization_claim_fails_closed() -> None:
    contract, certificate, implementation, executable = _compiled("hardware_unvalidated")
    assert executable.physical_validation == "outstanding"
    claimed = executable.model_copy(update={"physical_validation": "not_applicable"})
    assert check_binding(contract, certificate, claimed, implementation).reason == "physical_claim"
    assert runtime_refusal(contract, claimed) == "unsupported physical-realization claim"


def test_runtime_refuses_a_different_contract(tmp_path: Path) -> None:
    contract, _certificate, _implementation, executable = _compiled()
    other = contract.model_copy(update={"contract_id": "not-the-bound-contract"})
    assert runtime_refusal(other, executable) == "executable is bound to a different contract"
    result = api.execute(
        other,
        executable,
        tmp_path / "run",
        backend="inprocess",
        true_initial="ready_l",
        operator_ack=True,
    )
    assert result["ok"] is False
    assert result["exit_code"] == api.EXIT_REJECTED


def test_recovery_command_outside_the_examiner_interface_is_refused(tmp_path: Path) -> None:
    contract, _certificate, _implementation, executable = _compiled()
    assert contract.examiner is not None
    narrowed = contract.model_copy(
        update={
            "examiner": contract.examiner.model_copy(
                update={"actions": ["fix_right"], "post_success_actions": ["fix_right"]}
            )
        }
    )
    rebound = executable.model_copy(update={"contract_digest": narrowed.digest()})
    assert runtime_refusal(narrowed, rebound) == "recovery command is outside the examiner interface"
    scenario = DeviceScenario(
        backend_id=executable.backend_id,
        profile=executable.profile,
        contract=narrowed,
        true_initial="ready_l",
    )
    session = RuntimeSession(InProcessBackend(scenario), rebound, tmp_path / "journal.jsonl", contract=narrowed)
    session.connect()
    with pytest.raises(SessionError, match="examiner interface"):
        session.validate()
    assert session.state.value == "faulted"


def test_replay_failure_changes_the_plan_exit_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    contract = recovery_contract(separate=True, reserve=2)
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(contract.model_dump(mode="json")) + "\n", encoding="utf-8")

    def fail(*_args: object, **_kwargs: object) -> ReplayResult:
        return ReplayResult(False, "tampered", 0)

    monkeypatch.setattr(api, "replay_certificate", fail)
    result = api.plan_path(path)
    assert result["ok"] is False
    assert result["exit_code"] == api.EXIT_REJECTED
    assert result["replay"] == "tampered"


def test_bundle_rejects_each_broken_link(tmp_path: Path) -> None:
    contract, certificate, implementation, executable = _compiled()
    journal = b'{"type":"completed"}\n'
    evidence = {
        "schema_version": "klein.execution.evidence.v1",
        "contract_digest": contract.digest(),
        "executable_digest": canonical_json_sha256_ref(executable.model_dump(mode="json")),
        "policy_digest": executable.policy_digest,
        "journal_sha256": sha256_bytes(journal),
        "physical_execution_proved": False,
        "physical_realization": executable.physical_realization,
        "physical_validation": executable.physical_validation,
    }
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
    unsigned = verify_platform_bundle(bundle, None)
    assert not unsigned["ok"]
    assert unsigned["reason"] == "journal_unreadable"

    substituted = executable.model_copy(
        update={"steps": [executable.steps[0].model_copy(update={"operation": "substituted"}), *executable.steps[1:]]}
    )
    broken = dict(files)
    broken["executable.json"] = _bytes(substituted)
    write_bundle(tmp_path / "operation.kcpb", broken)
    operation = verify_platform_bundle(tmp_path / "operation.kcpb", None)
    assert not operation["ok"]
    assert operation["reason"] == "step_mismatch"

    truncated = dict(files)
    truncated["journal.jsonl"] = b""
    write_bundle(tmp_path / "journal.kcpb", truncated)
    journal_report = verify_platform_bundle(tmp_path / "journal.kcpb", None)
    assert not journal_report["ok"]
    assert journal_report["reason"] == "evidence_binding_mismatch"


def _bytes(model: object) -> bytes:
    dumped = model.model_dump(mode="json")  # type: ignore[attr-defined]
    return json.dumps(dumped, indent=2, sort_keys=True).encode("utf-8") + b"\n"
