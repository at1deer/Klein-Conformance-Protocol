"""Host execution session.

The session talks to a backend only through acknowledgments and observations.
It does not read the backend's hidden material state.
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path
from typing import Any, Protocol

from klein.common.hashing import canonical_json_sha256_ref, sha256_bytes
from klein.transition.binding import runtime_refusal
from klein.transition.model import ExecutableContract, TransitionContract


class SessionState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    VALIDATED = "validated"
    ARMED = "armed"
    RUNNING = "running"
    PAUSED = "paused"
    RECOVERING = "recovering"
    COMPLETED = "completed"
    FAULTED = "faulted"
    EMERGENCY_STOPPED = "emergency_stopped"
    UNKNOWN = "unknown"


_ALLOWED: dict[SessionState, set[SessionState]] = {
    SessionState.DISCONNECTED: {SessionState.CONNECTED, SessionState.FAULTED},
    SessionState.CONNECTED: {SessionState.VALIDATED, SessionState.DISCONNECTED, SessionState.FAULTED},
    SessionState.VALIDATED: {SessionState.ARMED, SessionState.DISCONNECTED, SessionState.FAULTED},
    SessionState.ARMED: {
        SessionState.RUNNING,
        SessionState.DISCONNECTED,
        SessionState.FAULTED,
        SessionState.EMERGENCY_STOPPED,
    },
    SessionState.RUNNING: {
        SessionState.PAUSED,
        SessionState.RECOVERING,
        SessionState.COMPLETED,
        SessionState.FAULTED,
        SessionState.EMERGENCY_STOPPED,
        SessionState.UNKNOWN,
    },
    SessionState.PAUSED: {SessionState.RUNNING, SessionState.EMERGENCY_STOPPED, SessionState.FAULTED},
    SessionState.RECOVERING: {
        SessionState.COMPLETED,
        SessionState.FAULTED,
        SessionState.EMERGENCY_STOPPED,
        SessionState.UNKNOWN,
    },
    SessionState.COMPLETED: {SessionState.DISCONNECTED},
    SessionState.FAULTED: {SessionState.DISCONNECTED},
    SessionState.EMERGENCY_STOPPED: {SessionState.DISCONNECTED},
    SessionState.UNKNOWN: {SessionState.VALIDATED, SessionState.FAULTED, SessionState.EMERGENCY_STOPPED},
}


class SessionError(RuntimeError):
    def __init__(self, message: str):
        super().__init__(message)
        self.error_code = "SESSION_REJECTED"


class BackendClient(Protocol):
    def connect(self) -> dict[str, Any]: ...
    def capabilities(self) -> dict[str, Any]: ...
    def topology(self) -> dict[str, Any]: ...
    def health(self) -> dict[str, Any]: ...
    def submit(self, message: dict[str, Any]) -> dict[str, Any] | None: ...
    def observation(self) -> dict[str, Any] | None: ...
    def stop(self) -> dict[str, Any]: ...
    def reset(self) -> dict[str, Any]: ...
    def close(self) -> None: ...


class RuntimeSession:
    def __init__(
        self,
        backend: BackendClient,
        executable: ExecutableContract,
        journal: Path,
        contract: TransitionContract | None = None,
    ):
        self.backend = backend
        self.executable = executable
        self.contract = contract
        self.journal_path = journal
        self.state = SessionState.DISCONNECTED
        self.divergence = False
        self.events: list[dict[str, Any]] = []
        self.observations: list[dict[str, Any]] = []
        self.acks: list[dict[str, Any]] = []
        self._corr = 0
        self._paused = False
        self.consumed: dict[str, int] = {}
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text("", encoding="utf-8")

    def connect(self) -> None:
        hello = self.backend.connect()
        if hello.get("selected_protocol") != "kcp.wire.v1":
            raise SessionError("backend did not select kcp.wire.v1")
        self._record("hello", hello)
        self._move(SessionState.CONNECTED)

    def validate(self) -> None:
        self._require(SessionState.CONNECTED)
        if self.contract is not None:
            refusal = runtime_refusal(self.contract, self.executable)
            if refusal is not None:
                self._move(SessionState.FAULTED)
                raise SessionError(refusal)
        capabilities = self.backend.capabilities()
        topology = self.backend.topology()
        health = self.backend.health()
        operations = set(capabilities.get("operations") or [])
        missing = sorted({step.operation for step in self.executable.steps} - operations)
        if missing:
            self._move(SessionState.FAULTED)
            raise SessionError(f"backend is missing operations: {', '.join(missing)}")
        if capabilities.get("profile") != self.executable.profile:
            self._move(SessionState.FAULTED)
            raise SessionError("backend profile does not match the executable contract")
        if capabilities.get("energizes_high_voltage") is True:
            self._move(SessionState.FAULTED)
            raise SessionError("backend declares high-voltage actuation; arming is refused")
        if not health.get("ok"):
            self._move(SessionState.FAULTED)
            raise SessionError("backend health check failed")
        self._record("validated", {"capabilities": capabilities, "topology": topology})
        self._move(SessionState.VALIDATED)

    def arm(self, *, operator_ack: bool, interlock_closed: bool = False) -> None:
        self._require(SessionState.VALIDATED)
        if not operator_ack:
            raise SessionError("arming requires an explicit operator acknowledgement")
        if self.executable.physical_realization == "hardware_unvalidated" and not interlock_closed:
            raise SessionError("hardware-capable execution requires a closed interlock and stays unvalidated")
        self._record("armed", {"operator_ack": True, "interlock_closed": interlock_closed})
        self._move(SessionState.ARMED)

    def run(self) -> SessionState:
        self._require(SessionState.ARMED)
        self._move(SessionState.RUNNING)
        node = self.executable.policy
        while not node.terminal:
            if self._paused:
                self._move(SessionState.PAUSED)
                return self.state
            step = next(
                (item for item in self.executable.steps if item.belief == list(node.belief) and item.action == node.action),
                None,
            )
            if step is None or node.action is None:
                self.divergence = True
                self._move(SessionState.FAULTED)
                return self.state
            self._corr += 1
            exec_id = f"{self.executable.policy_digest[-12:]}-{self._corr}"
            message = {
                "v": 1,
                "type": "submit",
                "corr": self._corr,
                "exec_id": exec_id,
                "operation": step.operation,
                "args": {**step.args, "action": step.action},
                "idempotent": step.idempotent,
                "safe_to_retry": step.safe_to_retry,
                "timeout_ms": 1000,
            }
            self._record("submit", message)
            ack = self.backend.submit(message)
            if ack is None and step.safe_to_retry and step.idempotent:
                ack = self.backend.submit(message)
            if ack is None or ack.get("status") == "uncertain":
                self._record("ack_missing_or_uncertain", {"exec_id": exec_id, "ack": ack})
                self._move(SessionState.UNKNOWN)
                return self.state
            self.acks.append(ack)
            self._record("ack", ack)
            if ack.get("status") != "applied":
                self._move(SessionState.FAULTED)
                return self.state
            if self.contract is not None and step.action is not None:
                spent = self.contract.action_map().get(step.action)
                if spent is not None:
                    for name, amount in spent.cost.items():
                        self.consumed[name] = self.consumed.get(name, 0) + amount
            observation = self.backend.observation()
            self.observations.append(observation or {"quality": "missing"})
            self._record("observation", observation or {"quality": "missing"})
            if observation is None or observation.get("quality") in {"missing", "uncertain"}:
                self._move(SessionState.UNKNOWN)
                return self.state
            symbol = (observation.get("signals") or {}).get("observation")
            if not isinstance(symbol, str) or symbol not in node.branches:
                self.divergence = True
                self._move(SessionState.FAULTED)
                return self.state
            node = node.branches[symbol]
        self._record("completed", {"divergence": False})
        self._move(SessionState.COMPLETED)
        return self.state

    def pause(self) -> None:
        self._paused = True

    def emergency_stop(self) -> None:
        self.backend.stop()
        self._record("emergency_stop", {})
        if self.state in {SessionState.RUNNING, SessionState.PAUSED, SessionState.ARMED, SessionState.RECOVERING}:
            self._move(SessionState.EMERGENCY_STOPPED)

    def evidence(self) -> dict[str, Any]:
        journal = self.journal_path.read_bytes()
        payload = {
            "schema_version": "klein.execution.evidence.v1",
            "contract_digest": self.executable.contract_digest,
            "executable_digest": canonical_json_sha256_ref(self.executable.model_dump(mode="json")),
            "policy_digest": self.executable.policy_digest,
            "session_state": self.state.value,
            "divergence": self.divergence,
            "journal_sha256": sha256_bytes(journal),
            "observations": self.observations,
            "acks": self.acks,
            "physical_execution_proved": False,
            "accepted_observation_quality": "modeled",
            "physical_realization": self.executable.physical_realization,
            "physical_validation": self.executable.physical_validation,
            "resources_consumed": dict(sorted(self.consumed.items())),
        }
        return payload

    def _move(self, target: SessionState) -> None:
        if target not in _ALLOWED[self.state]:
            raise SessionError(f"illegal session transition {self.state.value} -> {target.value}")
        self.state = target
        self._record("state", {"state": target.value})

    def _require(self, expected: SessionState) -> None:
        if self.state != expected:
            raise SessionError(f"session is {self.state.value}, expected {expected.value}")

    def _record(self, kind: str, payload: dict[str, Any] | None) -> None:
        event = {"kind": kind, "payload": payload or {}}
        self.events.append(event)
        with self.journal_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True, default=str) + "\n")


def resume_journal(path: Path) -> SessionState:
    """Decide whether a journal can continue. Ambiguous physical work stays unknown."""

    if not path.exists():
        return SessionState.DISCONNECTED
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return SessionState.DISCONNECTED
    events = [json.loads(line) for line in lines]
    submits = [event for event in events if event["kind"] == "submit"]
    acks = [event for event in events if event["kind"] == "ack"]
    if submits and len(acks) < len(submits):
        last = submits[-1]["payload"]
        if not last.get("safe_to_retry"):
            return SessionState.UNKNOWN
    for event in reversed(events):
        if event["kind"] == "state":
            return SessionState(event["payload"]["state"])
    return SessionState.UNKNOWN
