"""Hostile transport behavior must not become a completed execution."""

from __future__ import annotations

from pathlib import Path

import pytest

from klein.platform import api
from klein.runtime.backends import InProcessBackend
from klein.runtime.codec import WireError, encode
from klein.runtime.device import DeviceScenario
from klein.runtime.faulty import FaultyBackend
from klein.runtime.session import RuntimeSession, SessionError, SessionState, resume_journal
from klein.transition.compiler import compile_executable
from klein.transition.model import (
    Binding,
    ImplementationMap,
    TransitionContract,
)
from klein.transition.planner import solve_contract
from tests.test_runtime_session import _contract, _executable


def _scenario(contract: TransitionContract) -> DeviceScenario:
    return DeviceScenario(
        backend_id="reference",
        profile=contract.profile,
        contract=contract,
        true_initial="full",
    )


def _drive(tmp_path: Path, backend: FaultyBackend, contract: TransitionContract | None = None) -> RuntimeSession:
    contract = contract or _contract()
    executable, _certificate = _executable(contract)
    session = RuntimeSession(backend, executable, tmp_path / "journal.jsonl", contract=contract)
    session.connect()
    session.validate()
    session.arm(operator_ack=True)
    session.run()
    return session


def test_wrong_stale_and_malformed_acknowledgments_do_not_retry(tmp_path: Path) -> None:
    contract = _contract()
    for fault in ("wrong_exec", "stale_corr", "malformed"):
        inner = InProcessBackend(_scenario(contract))
        backend = FaultyBackend(inner, [fault])
        session = _drive(tmp_path / fault, backend, contract)
        assert session.state is SessionState.UNKNOWN
        assert backend.submit_count == 1
        assert inner.device.submit_count == (0 if fault == "malformed" else 1)
        assert resume_journal(session.journal_path) is SessionState.UNKNOWN


def test_timeout_of_an_unsafe_action_is_not_resent(tmp_path: Path) -> None:
    data = _contract().model_dump(mode="json")
    data["actions"][0]["safe_to_retry"] = False
    data["actions"][0]["idempotent"] = False
    contract = TransitionContract.model_validate(data)
    backend = FaultyBackend(InProcessBackend(_scenario(contract)), ["timeout"])
    session = _drive(tmp_path, backend, contract)
    assert session.state is SessionState.UNKNOWN
    assert backend.submit_count == 1


def test_stale_observation_is_unknown(tmp_path: Path) -> None:
    contract = _contract()
    backend = FaultyBackend(InProcessBackend(_scenario(contract)), ["stale_observation"])
    session = _drive(tmp_path, backend, contract)
    assert session.state is SessionState.UNKNOWN
    assert session.evidence()["physical_execution_proved"] is False


def test_contradictory_health_and_topology_fail_closed(tmp_path: Path) -> None:
    contract = _contract()
    executable, _certificate = _executable(contract)
    sick = FaultyBackend(InProcessBackend(_scenario(contract)), ["sick"])
    session = RuntimeSession(sick, executable, tmp_path / "sick.jsonl", contract=contract)
    session.connect()
    with pytest.raises(SessionError, match="health"):
        session.validate()
    assert session.state is SessionState.FAULTED

    empty = FaultyBackend(InProcessBackend(_scenario(contract)), ["empty_topology"])
    refused = RuntimeSession(empty, executable, tmp_path / "topology.jsonl", contract=contract)
    refused.connect()
    with pytest.raises(SessionError, match="topology"):
        refused.validate()

    later = FaultyBackend(InProcessBackend(_scenario(contract)), ["rewind_later"])
    running = RuntimeSession(later, executable, tmp_path / "rewind.jsonl", contract=contract)
    running.connect()
    running.validate()
    running.arm(operator_ack=True)
    assert running.run() is SessionState.FAULTED
    assert later.submit_count == 0


def test_pause_resume_and_cancel(tmp_path: Path) -> None:
    contract = _contract()
    inner = InProcessBackend(_scenario(contract))
    executable, _certificate = _executable(contract)

    class _Pause:
        def __init__(self) -> None:
            self.session: RuntimeSession | None = None

        def connect(self) -> dict[str, object]:
            return inner.connect()

        def capabilities(self) -> dict[str, object]:
            return inner.capabilities()

        def topology(self) -> dict[str, object]:
            return inner.topology()

        def health(self) -> dict[str, object]:
            return inner.health()

        def submit(self, message: dict[str, object]) -> dict[str, object] | None:
            ack = inner.submit(message)
            args = message.get("args")
            if isinstance(args, dict) and args.get("action") == "sense" and self.session is not None:
                self.session.pause()
            return ack

        def observation(self) -> dict[str, object] | None:
            return inner.observation()

        def stop(self) -> dict[str, object]:
            return inner.stop()

        def reset(self) -> dict[str, object]:
            return inner.reset()

        def close(self) -> None:
            inner.close()

    pausing = _Pause()
    session = RuntimeSession(pausing, executable, tmp_path / "pause.jsonl", contract=contract)
    pausing.session = session
    session.connect()
    session.validate()
    session.arm(operator_ack=True)
    assert session.run() is SessionState.PAUSED
    assert session.resume() is SessionState.COMPLETED

    inner_two = InProcessBackend(_scenario(contract))
    pausing_two_inner = inner_two

    class _PauseTwo(_Pause):
        def submit(self, message: dict[str, object]) -> dict[str, object] | None:
            ack = pausing_two_inner.submit(message)
            args = message.get("args")
            if isinstance(args, dict) and args.get("action") == "sense" and self.session is not None:
                self.session.pause()
            return ack

        def connect(self) -> dict[str, object]:
            return pausing_two_inner.connect()

        def capabilities(self) -> dict[str, object]:
            return pausing_two_inner.capabilities()

        def topology(self) -> dict[str, object]:
            return pausing_two_inner.topology()

        def health(self) -> dict[str, object]:
            return pausing_two_inner.health()

        def observation(self) -> dict[str, object] | None:
            return pausing_two_inner.observation()

        def stop(self) -> dict[str, object]:
            return pausing_two_inner.stop()

        def reset(self) -> dict[str, object]:
            return pausing_two_inner.reset()

        def close(self) -> None:
            pausing_two_inner.close()

    holder = _PauseTwo()
    cancelled = RuntimeSession(holder, executable, tmp_path / "cancel.jsonl", contract=contract)
    holder.session = cancelled
    cancelled.connect()
    cancelled.validate()
    cancelled.arm(operator_ack=True)
    assert cancelled.run() is SessionState.PAUSED
    cancelled.cancel()
    assert cancelled.state is SessionState.FAULTED
    with pytest.raises(SessionError, match="cancelled"):
        cancelled.resume()


def test_emergency_stop_requires_an_applied_acknowledgment(tmp_path: Path) -> None:
    contract = _contract()
    executable, _certificate = _executable(contract)
    good = FaultyBackend(InProcessBackend(_scenario(contract)), [])
    session = RuntimeSession(good, executable, tmp_path / "stop.jsonl", contract=contract)
    session.connect()
    session.validate()
    session.arm(operator_ack=True)
    session.emergency_stop()
    assert session.state is SessionState.EMERGENCY_STOPPED

    bad = FaultyBackend(InProcessBackend(_scenario(contract)), ["stop_rejected"])
    refused = RuntimeSession(bad, executable, tmp_path / "stop-bad.jsonl", contract=contract)
    refused.connect()
    refused.validate()
    refused.arm(operator_ack=True)
    refused.emergency_stop()
    assert refused.state is SessionState.UNKNOWN


def test_existing_journal_is_not_truncated(tmp_path: Path) -> None:
    contract = _contract()
    executable, _certificate = _executable(contract)
    journal = tmp_path / "journal.jsonl"
    first = RuntimeSession(InProcessBackend(_scenario(contract)), executable, journal, contract=contract)
    first.connect()
    preserved = journal.read_bytes()
    assert preserved
    with pytest.raises(SessionError, match="truncate"):
        RuntimeSession(InProcessBackend(_scenario(contract)), executable, journal, contract=contract)
    assert journal.read_bytes() == preserved


def test_failure_still_writes_partial_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    contract = _contract()
    certificate = solve_contract(contract).certificate
    implementation = ImplementationMap(
        schema_version="klein.transition.implementation.v1",
        profile=contract.profile,
        backend_id="reference",
        physical_realization="simulated",
        bindings=[Binding(action=action.name, operation=action.name) for action in contract.actions],
    )
    executable = compile_executable(contract, certificate, implementation)

    def boom(self: InProcessBackend) -> dict[str, object]:
        raise ConnectionError("transport died after the session was opened")

    monkeypatch.setattr(InProcessBackend, "connect", boom)
    output = tmp_path / "run"
    result = api.execute(
        contract,
        executable,
        output,
        backend="inprocess",
        true_initial="full",
        operator_ack=True,
    )
    assert result["ok"] is False
    assert result["exit_code"] == api.EXIT_FAULT
    assert result["evidence"]["session_state"] == "disconnected"
    assert result["evidence"]["physical_execution_proved"] is False
    assert (output / "evidence.json").is_file()
    assert (output / "journal.jsonl").is_file()


def test_oversized_wire_message_is_rejected() -> None:
    with pytest.raises(WireError, match="65536"):
        encode({"v": 1, "type": "submit", "blob": "x" * 70_000})
