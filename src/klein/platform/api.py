"""Public workflow used by the CLI, Studio, and the AI client."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from klein.common.hashing import parse_ijson
from klein.platform.bundle import (
    dumps,
    ephemeral_keypair,
    policy_for_key,
    sign_manifest,
    verify_platform_bundle,
    write_bundle,
)
from klein.runtime.backends import InProcessBackend, SubprocessBackend
from klein.runtime.device import DeviceScenario
from klein.runtime.session import RuntimeSession
from klein.transition.binding import runtime_refusal
from klein.transition.checker import replay_certificate
from klein.transition.compiler import CompileError, compile_executable
from klein.transition.model import (
    ExecutableContract,
    ImplementationMap,
    TransitionCertificate,
    TransitionContract,
    TransitionModelError,
)

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_REJECTED = 2
EXIT_LIMIT = 3
EXIT_FAULT = 4


def _load(path: Path) -> Any:
    return parse_ijson(path.read_text(encoding="utf-8"))


def _result(ok: bool, exit_code: int, **payload: Any) -> dict[str, Any]:
    return {"ok": ok, "exit_code": exit_code, "physical_execution_proved": False, **payload}


def init_project(directory: Path, profile: str = "discrete") -> dict[str, Any]:
    from klein.profiles.dmf.laboratory import nominal_line
    from klein.profiles.reference import (
        discrete_cells,
        discrete_implementation,
        mechanical_contract,
    )
    from klein.transition.examples import recovery_contract

    directory.mkdir(parents=True, exist_ok=True)
    if profile == "dmf":
        contract = nominal_line()
    elif profile == "mechanical":
        contract = mechanical_contract()
    elif profile == "recovery":
        contract = recovery_contract(separate=True, reserve=2)
    else:
        contract = discrete_cells()
        profile = "discrete"
    contract_path = directory / "contract.json"
    contract_path.write_text(json.dumps(contract.model_dump(mode="json"), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    implementation = discrete_implementation(contract)
    (directory / "implementation.json").write_text(
        json.dumps(implementation.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    project = {
        "schema_version": "klein.project.v1",
        "profile": contract.profile,
        "contract_id": contract.contract_id,
        "contract": "contract.json",
        "physical_execution_proved": False,
    }
    (directory / "project.json").write_text(json.dumps(project, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return _result(True, EXIT_OK, project=project, path=str(directory))


def validate_path(path: Path) -> dict[str, Any]:
    if path.suffix == ".klein":
        from klein.artifacts import validate_artifact

        try:
            result = validate_artifact(path)
        except (OSError, ValueError) as exc:
            return _result(False, EXIT_INVALID, error=str(exc)[:300])
        return _result(result.ok, EXIT_OK if result.ok else EXIT_INVALID, artifact=result.__dict__)
    try:
        document = _load(path)
    except (OSError, ValueError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:300])
    version = document.get("schema_version") if isinstance(document, dict) else None
    try:
        if version == "klein.transition.contract.v1":
            contract = TransitionContract.model_validate(document)
            return _result(True, EXIT_OK, kind="transition_contract", digest=contract.digest(), profile=contract.profile)
        if version == "klein.tcc.withdrawal_problem.v1":
            from klein.tcc.withdrawal_model import WithdrawalProblem

            WithdrawalProblem.model_validate(document)
            return _result(True, EXIT_OK, kind="withdrawal_problem")
        if version == "klein.project.v1":
            return validate_path(path.parent / str(document["contract"]))
    except (ValueError, OSError, KeyError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:400])
    return _result(False, EXIT_INVALID, error=f"unrecognized document {version}")


def plan_path(path: Path, *, source: str | None = None, sink: str | None = None) -> dict[str, Any]:
    if path.suffix == ".klein":
        return _plan_optical(path, source, sink)
    try:
        document = _load(path)
    except (OSError, ValueError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:300])
    version = document.get("schema_version") if isinstance(document, dict) else None
    if version == "klein.project.v1":
        return plan_path(path.parent / str(document["contract"]), source=source, sink=sink)
    if version == "klein.tcc.withdrawal_problem.v1":
        return _plan_withdrawal(document)
    if version == "klein.transition.contract.v1":
        return _plan_transition(document)
    return _result(False, EXIT_INVALID, error="plan does not recognize this document")


def _plan_transition(document: dict[str, Any]) -> dict[str, Any]:
    from klein.transition.planner import solve_contract

    try:
        contract = TransitionContract.model_validate(document)
        result = solve_contract(contract)
    except (ValueError, TransitionModelError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:400])
    certificate = result.certificate
    code = EXIT_OK
    if certificate.status == "infeasible":
        code = EXIT_REJECTED
    elif certificate.status == "resource_limit":
        code = EXIT_LIMIT
    replay = replay_certificate(contract, certificate)
    if not replay.ok:
        code = EXIT_REJECTED
    return _result(
        code == EXIT_OK and replay.ok,
        code,
        status=certificate.status,
        termination_reason=certificate.termination_reason,
        search_complete=certificate.search_complete,
        explored_beliefs=certificate.explored_beliefs,
        expansions=certificate.expansions,
        optimality=certificate.optimality,
        examiner_status=certificate.examiner_status,
        second_recovery_status=certificate.second_recovery_status,
        protection_status=certificate.protection_status,
        reserve=certificate.reserve.model_dump(mode="json"),
        replay=replay.reason,
        certificate=certificate.model_dump(mode="json"),
    )


def _plan_withdrawal(document: dict[str, Any]) -> dict[str, Any]:
    from klein.tcc.withdrawal_checker import verify_withdrawal
    from klein.tcc.withdrawal_model import WithdrawalProblem
    from klein.tcc.withdrawal_planner import solve_withdrawal

    problem = WithdrawalProblem.model_validate(document)
    result = solve_withdrawal(problem)
    certificate = None if result.certificate is None else result.certificate.model_dump(mode="json")
    checked = None
    if result.certificate is not None:
        checked = verify_withdrawal(problem, result.certificate).ok
    code = {"feasible": EXIT_OK, "not_found": EXIT_REJECTED, "resource_limit": EXIT_LIMIT}[result.status]
    return _result(
        code == EXIT_OK,
        code,
        status=result.status,
        solver="withdrawal",
        examined_states=result.examined_states,
        independently_replayed=checked,
        certificate=certificate,
    )


def _plan_optical(path: Path, source: str | None, sink: str | None) -> dict[str, Any]:
    from klein.sim.physics import solve_geodesic
    from klein.sim.runner import load_project

    if not source or not sink:
        return _result(False, EXIT_INVALID, error="optical planning requires --source and --sink")
    project = load_project(path)
    result = solve_geodesic(project, source, sink)
    return _result(
        result.success,
        EXIT_OK if result.success else EXIT_REJECTED,
        solver="optical_path",
        success=result.success,
        path=result.path,
        total_cost=result.total_cost,
        explored_count=result.explored_count,
        note="Specialized routing instrument. This is not a transition certificate.",
    )


def compile_paths(contract_path: Path, certificate_path: Path, implementation_path: Path) -> dict[str, Any]:
    try:
        contract = TransitionContract.model_validate(_load(contract_path))
        certificate = TransitionCertificate.model_validate(_load(certificate_path))
        implementation = ImplementationMap.model_validate(_load(implementation_path))
        executable = compile_executable(contract, certificate, implementation)
    except (OSError, ValueError, CompileError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:400])
    return _result(True, EXIT_OK, executable=executable.model_dump(mode="json"))


def execute(
    contract: TransitionContract,
    executable: ExecutableContract,
    output: Path,
    *,
    backend: str,
    true_initial: str,
    operator_ack: bool,
    interlock_closed: bool = False,
    scenario_contract: TransitionContract | None = None,
    uncertain_once: bool = False,
    backend_command: list[str] | None = None,
    certificate: TransitionCertificate | None = None,
    recover: bool = False,
    disturb: bool = False,
) -> dict[str, Any]:
    if not operator_ack:
        return _result(False, EXIT_INVALID, error="execution requires an explicit operator acknowledgement")
    refusal = runtime_refusal(contract, executable)
    if refusal is not None:
        return _result(False, EXIT_REJECTED, error=refusal)
    if executable.physical_realization == "hardware_unvalidated" and not interlock_closed:
        return _result(False, EXIT_INVALID, error="hardware-capable execution requires a closed interlock")
    device_contract = scenario_contract or contract
    if recover and certificate is None:
        return _result(False, EXIT_INVALID, error="recovery execution requires the certificate")
    if recover and (contract.examiner is None or not contract.examiner.credentials):
        return _result(False, EXIT_INVALID, error="the contract has no examiner credential")
    scenario = DeviceScenario(
        backend_id=executable.backend_id,
        profile=executable.profile,
        contract=device_contract,
        true_initial=true_initial,
        uncertain_once=uncertain_once,
        allow_disturbance=disturb,
    )
    output.mkdir(parents=True, exist_ok=True)
    journal = output / "journal.jsonl"
    client: InProcessBackend | SubprocessBackend
    if backend == "subprocess" or backend_command:
        scenario_path = output / "scenario.json"
        scenario_path.write_bytes(dumps(scenario.model_dump(mode="json")))
        command = [*backend_command, str(scenario_path)] if backend_command else None
        client = SubprocessBackend(scenario_path, command)
    elif backend == "inprocess":
        client = InProcessBackend(scenario)
    else:
        return _result(False, EXIT_INVALID, error="backend must be inprocess or subprocess")
    session: RuntimeSession | None = None
    recovery: dict[str, Any] | None = None
    try:
        session = RuntimeSession(client, executable, journal, contract=contract)
        session.connect()
        session.validate()
        session.arm(operator_ack=True, interlock_closed=interlock_closed)
        state = session.run()
        evidence = session.evidence()
        if recover and state.value == "completed" and certificate is not None and contract.examiner is not None:
            recovery = _execute_correction(client, contract, certificate, evidence, output, disturb=disturb)
    except (OSError, RuntimeError, TimeoutError, ConnectionError) as exc:
        partial = _partial_evidence(session, output) if session is not None else None
        client.close()
        return _result(False, EXIT_FAULT, error=str(exc)[:400], evidence=partial, recovery=recovery)
    client.close()
    (output / "evidence.json").write_bytes(dumps(evidence))
    code = EXIT_OK if state.value == "completed" else EXIT_FAULT
    if recover and (recovery is None or recovery.get("executed") is not True):
        code = EXIT_FAULT
    return _result(
        code == EXIT_OK,
        code,
        session_state=state.value,
        divergence=session.divergence,
        evidence=evidence,
        recovery=recovery,
    )


def _execute_correction(
    client: InProcessBackend | SubprocessBackend,
    contract: TransitionContract,
    certificate: TransitionCertificate,
    evidence: dict[str, Any],
    output: Path,
    *,
    disturb: bool,
) -> dict[str, Any]:
    """Run the certified examiner policy on the same backend that ran the primary."""

    from klein.examiner.runtime import ExaminerRuntime

    examiner_interface = contract.examiner
    if examiner_interface is None:
        raise RuntimeError("the contract has no examiner")
    observations = evidence.get("observations") or []
    last = observations[-1] if observations else {}
    signals = last.get("signals") if isinstance(last, dict) else {}
    symbol = signals.get("examiner_observation") if isinstance(signals, dict) else None
    if not isinstance(symbol, str):
        raise RuntimeError("primary evidence has no examiner observation")
    examiner = ExaminerRuntime(
        contract,
        certificate,
        client,
        output / "examiner_journal.jsonl",
        credential=examiner_interface.credentials[0],
        session_id=str(evidence.get("session_id") or ""),
    )
    first = examiner.recover(symbol)
    second = None
    if disturb and contract.relapse.enabled and first.get("executed") is True:
        observed = client.disturb({str(source): str(dest) for source, dest in contract.relapse.transitions.items()})
        disturbed = observed.get("signals") if isinstance(observed, dict) else {}
        relapsed = disturbed.get("examiner_observation") if isinstance(disturbed, dict) else None
        if not isinstance(relapsed, str):
            raise RuntimeError("disturbance did not disclose an examiner observation")
        second = examiner.recover_again(relapsed)
    latest = second if second is not None else first
    executed = first.get("executed") is True and (second is None or second.get("executed") is True)
    reserve_path = output / "examiner_journal.reserve.json"
    reserve = json.loads(reserve_path.read_text(encoding="utf-8")) if reserve_path.is_file() else {}
    receipt = {
        "session_id": evidence.get("session_id"),
        "executed": executed,
        "consumed": reserve.get("consumed", latest.get("consumed")),
        "depleted": reserve.get("depleted", []),
        "receipts": latest.get("receipts"),
        "physical_execution_proved": False,
    }
    (output / "recovery_receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {
        "executed": executed,
        "first": first,
        "second": second,
        "consumed": receipt["consumed"],
        "depleted": receipt["depleted"],
        "physical_execution_proved": False,
    }


def _partial_evidence(session: RuntimeSession, output: Path) -> dict[str, Any] | None:
    try:
        evidence = session.evidence()
        (output / "evidence.json").write_bytes(dumps(evidence))
    except (OSError, RuntimeError, ValueError):
        return None
    return evidence


def inspect_evidence(path: Path) -> dict[str, Any]:
    try:
        evidence = _load(path)
    except (OSError, ValueError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:300])
    return _result(
        True,
        EXIT_OK,
        session_state=evidence.get("session_state"),
        divergence=evidence.get("divergence"),
        contract_digest=evidence.get("contract_digest"),
        observation_count=len(evidence.get("observations") or []),
        accepted_observation_quality=evidence.get("accepted_observation_quality"),
    )


def recover(certificate_path: Path, observation: str) -> dict[str, Any]:
    from klein.examiner.decide import decide

    try:
        certificate = TransitionCertificate.model_validate(_load(certificate_path))
    except (OSError, ValueError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:300])
    decision = decide(certificate, observation)
    ok = decision["status"] == "feasible"
    return _result(ok, EXIT_OK if ok else EXIT_REJECTED, **decision)


def verify_certificate(contract_path: Path, certificate_path: Path) -> dict[str, Any]:
    try:
        contract = TransitionContract.model_validate(_load(contract_path))
        certificate = TransitionCertificate.model_validate(_load(certificate_path))
    except (OSError, ValueError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:300])
    replay = replay_certificate(contract, certificate)
    reported = replay.reported_search
    return _result(
        replay.ok,
        EXIT_OK if replay.ok else EXIT_REJECTED,
        reason=replay.reason,
        checked_leaves=replay.checked_leaves,
        infeasibility_independently_proved=False,
        claims=[{"name": claim.name, "verdict": claim.verdict, "reason": claim.reason} for claim in replay.claims],
        reported_search=None
        if reported is None
        else {
            "status": reported.status,
            "search_complete": reported.search_complete,
            "termination_reason": reported.termination_reason,
            "explored_beliefs": reported.explored_beliefs,
            "expansions": reported.expansions,
            "independently_witnessed": False,
        },
    )


def verify_package(path: Path, trust_policy: Path | None = None) -> dict[str, Any]:
    from klein.platform.package import verify_package as _verify

    report = _verify(path, trust_policy)
    ok = bool(report.pop("ok"))
    return _result(ok, EXIT_OK if ok else EXIT_REJECTED, **report)


def export_package(source: Path, destination: Path) -> dict[str, Any]:
    from klein.platform.package import PackageError
    from klein.platform.package import export_package as _export

    try:
        _export(source, destination)
    except (OSError, PackageError) as exc:
        return _result(False, EXIT_INVALID, error=str(exc)[:300])
    return _result(True, EXIT_OK, package=str(destination), authorized=False, physical_execution_proved=False)


def verify_bundle(path: Path, trust_policy: Path | None) -> dict[str, Any]:
    from klein.platform.bundle import load_policy

    policy = None
    if trust_policy is not None:
        try:
            policy = load_policy(trust_policy, bundle=path)
        except (OSError, ValueError) as exc:
            return _result(False, EXIT_INVALID, error=str(exc)[:300])
    report = verify_platform_bundle(path, policy)
    ok = bool(report.pop("ok"))
    return _result(ok, EXIT_OK if ok else EXIT_REJECTED, **report)


def export_run(run_dir: Path, destination: Path, *, sign: bool = True) -> dict[str, Any]:
    names = (
        "contract.json",
        "certificate.json",
        "implementation.json",
        "executable.json",
        "evidence.json",
        "journal.jsonl",
    )
    missing = [name for name in names if not (run_dir / name).is_file()]
    if missing:
        return _result(False, EXIT_INVALID, error=f"run directory is missing {', '.join(missing)}")
    files = {name: (run_dir / name).read_bytes() for name in names}
    signature = None
    policy_path = None
    if sign:
        private, public, key_id = ephemeral_keypair()
        from klein.platform.bundle import build_manifest

        signature = sign_manifest(build_manifest(files), private, key_id)
        policy = policy_for_key(public, key_id)
        policy_path = destination.with_suffix(".trust.json")
        policy_path.write_text(json.dumps(policy, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_bundle(destination, files, signature)
    return _result(True, EXIT_OK, bundle=str(destination), trust_policy=None if policy_path is None else str(policy_path))


def doctor() -> dict[str, Any]:
    import importlib
    import platform

    modules = [
        "klein.transition.planner",
        "klein.transition.checker",
        "klein.runtime.session",
        "klein.tcc.withdrawal_planner",
        "klein.sim.physics",
        "klein.verifier",
    ]
    loaded = []
    for name in modules:
        importlib.import_module(name)
        loaded.append(name)
    return _result(
        True,
        EXIT_OK,
        python=platform.python_version(),
        system=platform.platform(),
        modules=loaded,
        high_voltage_actuation="refused",
        physical_validation="outstanding",
        note="Doctor checks that the software stack imports. It does not certify a device.",
    )
