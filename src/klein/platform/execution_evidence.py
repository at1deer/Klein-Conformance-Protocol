"""Rebuild a recorded execution from its journal.

The verifier does not call the simulator and does not trust a session_state
written in the evidence file. A consistent record of failure stays verifiable
as a failure. None of these verdicts is a physical measurement.
"""

from __future__ import annotations

from typing import Any

from klein.common.hashing import parse_ijson
from klein.transition.model import (
    ExecutableContract,
    RunbookStep,
    TransitionCertificate,
    TransitionContract,
)

_EDGES: dict[str, set[str]] = {
    "disconnected": {"connected", "faulted"},
    "connected": {"validated", "disconnected", "faulted"},
    "validated": {"armed", "disconnected", "faulted"},
    "armed": {"running", "disconnected", "faulted", "emergency_stopped"},
    "running": {"paused", "recovering", "completed", "faulted", "emergency_stopped", "unknown"},
    "paused": {"running", "emergency_stopped", "faulted"},
    "recovering": {"completed", "faulted", "unknown", "emergency_stopped"},
    "completed": set(),
    "faulted": set(),
    "emergency_stopped": set(),
    "unknown": set(),
}


def verify_execution_record(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    executable: ExecutableContract,
    evidence: dict[str, Any],
    journal: bytes,
) -> dict[str, Any]:
    """Return separate verdicts for one journal and its evidence file."""

    verdicts = {
        "evidence_integrity": "fail",
        "execution_consistent": False,
        "contract_satisfied": False,
        "recovery_satisfied": "not_executed",
        "physical_validation": evidence.get("physical_validation")
        if evidence.get("physical_validation") in {"not_applicable", "outstanding"}
        else "unspecified",
        "physical_execution_proved": False,
        "reason": "journal_unreadable",
    }
    try:
        events = [_event(line) for line in journal.splitlines() if line.strip()]
    except (UnicodeError, ValueError):
        return verdicts
    verdicts["evidence_integrity"] = "pass"
    try:
        outcome = _reconstruct(contract, certificate, executable, evidence, events)
    except _RecordError as exc:
        verdicts["reason"] = exc.reason
        return verdicts
    verdicts.update(outcome)
    verdicts["evidence_integrity"] = "pass"
    verdicts["physical_execution_proved"] = False
    return verdicts


class _RecordError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _event(line: bytes) -> dict[str, Any]:
    value = parse_ijson(line.decode("utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("kind"), str) or not isinstance(value.get("payload"), dict):
        raise ValueError("journal event is not an object")
    return value


def _reconstruct(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    executable: ExecutableContract,
    evidence: dict[str, Any],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    if evidence.get("physical_execution_proved") is not False:
        raise _RecordError("physical_claim")
    state = "disconnected"
    saw_hello = False
    armed = False
    capabilities: dict[str, Any] | None = None
    cursor = 0
    node = executable.policy
    consumed: dict[str, int] = {}
    observations: list[dict[str, Any]] = []
    acks: list[dict[str, Any]] = []
    divergence = False
    recovery_steps = 0
    seen_exec: set[str] = set()

    def take(kind: str) -> dict[str, Any]:
        nonlocal cursor
        if cursor >= len(events) or events[cursor]["kind"] != kind:
            raise _RecordError("truncated_history" if cursor >= len(events) else "unexpected_event")
        payload = events[cursor]["payload"]
        cursor += 1
        if not isinstance(payload, dict):
            raise _RecordError("unexpected_event")
        return payload

    hello = take("hello")
    if hello.get("selected_protocol") != "kcp.wire.v1" or hello.get("backend_id") != executable.backend_id:
        raise _RecordError("session_negotiation")
    saw_hello = True
    state = _state_after(state, take("state"))
    if _next_state(events, cursor) == "faulted":
        state = _state_after(state, take("state"))
        return _finish(
            evidence,
            state,
            node,
            observations,
            acks,
            consumed,
            divergence,
            certificate,
            False,
            executable,
        )
    validated = take("validated")
    capabilities = validated.get("capabilities") if isinstance(validated.get("capabilities"), dict) else None
    if capabilities is None:
        raise _RecordError("capabilities_missing")
    if capabilities.get("profile") != executable.profile or capabilities.get("backend_id") != executable.backend_id:
        raise _RecordError("backend_identity")
    if capabilities.get("protocol") != "kcp.wire.v1":
        raise _RecordError("session_negotiation")
    if capabilities.get("energizes_high_voltage") is True:
        raise _RecordError("high_voltage_refused")
    declared = set(capabilities.get("operations") or [])
    required = {step.operation for step in executable.steps}
    if not required <= declared:
        raise _RecordError("unsupported_action")
    state = _state_after(state, take("state"))
    arming = take("armed")
    if arming.get("operator_ack") is not True:
        raise _RecordError("operator_arming")
    if executable.physical_realization == "hardware_unvalidated" and arming.get("interlock_closed") is not True:
        raise _RecordError("operator_arming")
    armed = True
    state = _state_after(state, take("state"))
    state = _state_after(state, take("state"))
    if state != "running":
        raise _RecordError("lifecycle")

    while not node.terminal:
        if cursor < len(events) and events[cursor]["kind"] in {"completed", "state"}:
            break
        step = _step(executable, node)
        if step is None or node.action is None:
            raise _RecordError("unsupported_action")
        submit = take("submit")
        if submit.get("operation") != step.operation or (submit.get("args") or {}).get("action") != step.action:
            raise _RecordError("unsupported_action")
        exec_id = submit.get("exec_id")
        if not isinstance(exec_id, str) or exec_id in seen_exec or submit.get("corr") != len(seen_exec) + 1:
            raise _RecordError("correlation")
        seen_exec.add(exec_id)
        if cursor < len(events) and events[cursor]["kind"] == "ack_missing_or_uncertain":
            missing = take("ack_missing_or_uncertain")
            if missing.get("exec_id") != exec_id:
                raise _RecordError("correlation")
            state = _state_after(state, take("state"))
            break
        ack = take("ack")
        if ack.get("exec_id") != exec_id or ack.get("corr") != submit.get("corr"):
            raise _RecordError("correlation")
        acks.append(ack)
        if ack.get("status") != "applied":
            state = _state_after(state, take("state"))
            break
        action = contract.action_map().get(step.action)
        if action is None:
            raise _RecordError("unsupported_action")
        for name, amount in action.cost.items():
            consumed[name] = consumed.get(name, 0) + amount
        if step.controller == "examiner":
            recovery_steps += 1
        observation = take("observation")
        observations.append(observation)
        quality = observation.get("quality")
        if quality in {"missing", "uncertain"} or not observation:
            state = _state_after(state, take("state"))
            break
        symbol = (observation.get("signals") or {}).get("observation")
        if not isinstance(symbol, str) or symbol not in node.branches:
            divergence = True
            state = _state_after(state, take("state"))
            break
        node = node.branches[symbol]

    if cursor < len(events) and events[cursor]["kind"] == "completed":
        take("completed")
    if cursor < len(events) and events[cursor]["kind"] == "state":
        state = _state_after(state, take("state"))
    if cursor != len(events):
        raise _RecordError("trailing_events")
    return _finish(
        evidence,
        state,
        node,
        observations,
        acks,
        consumed,
        divergence,
        certificate,
        saw_hello and armed,
        executable,
        recovery_steps,
    )


def _finish(
    evidence: dict[str, Any],
    state: str,
    node: Any,
    observations: list[dict[str, Any]],
    acks: list[dict[str, Any]],
    consumed: dict[str, int],
    divergence: bool,
    certificate: TransitionCertificate,
    opened: bool,
    executable: ExecutableContract,
    recovery_steps: int = 0,
) -> dict[str, Any]:
    if not opened and state != "faulted":
        raise _RecordError("session_negotiation")
    if evidence.get("session_state") != state or evidence.get("divergence") is not divergence:
        raise _RecordError("contradictory_final_state")
    if evidence.get("observations") != observations or evidence.get("acks") != acks:
        raise _RecordError("evidence_disagrees_with_journal")
    if evidence.get("resources_consumed") != consumed:
        raise _RecordError("resource_receipt")
    if state == "completed" and not node.terminal:
        raise _RecordError("invented_completion")
    contract_satisfied = bool(
        state == "completed" and node.terminal and not divergence and certificate.policy is not None
    )
    recovery = "executed_unverified" if recovery_steps else "not_executed"
    return {
        "execution_consistent": True,
        "contract_satisfied": contract_satisfied,
        "recovery_satisfied": recovery,
        "physical_validation": executable.physical_validation,
        "session_state": state,
        "resources_consumed": consumed,
        "reason": "recorded_execution" if contract_satisfied else "recorded_failure",
    }


def _next_state(events: list[dict[str, Any]], cursor: int) -> str | None:
    if cursor >= len(events) or events[cursor]["kind"] != "state":
        return None
    value = events[cursor]["payload"].get("state")
    return value if isinstance(value, str) else None


def _state_after(current: str, payload: dict[str, Any]) -> str:
    target = payload.get("state")
    if not isinstance(target, str) or target not in _EDGES.get(current, set()):
        raise _RecordError("lifecycle")
    return target


def _step(executable: ExecutableContract, node: Any) -> RunbookStep | None:
    return next(
        (item for item in executable.steps if item.belief == list(node.belief) and item.action == node.action),
        None,
    )
