"""Host execution session.

The session talks to a backend only through acknowledgments and observations.
It does not read the backend's hidden material state.
"""

from __future__ import annotations

import json
import uuid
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
        SessionState.UNKNOWN,
    },
    SessionState.RUNNING: {
        SessionState.PAUSED,
        SessionState.RECOVERING,
        SessionState.COMPLETED,
        SessionState.FAULTED,
        SessionState.EMERGENCY_STOPPED,
        SessionState.UNKNOWN,
    },
    SessionState.PAUSED: {
        SessionState.RUNNING,
        SessionState.EMERGENCY_STOPPED,
        SessionState.FAULTED,
        SessionState.UNKNOWN,
    },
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
        *,
        resume: bool = False,
    ):
        self.backend = backend
        self.executable = executable
        self.contract = contract
        self.journal_path = journal
        self.session_id = uuid.uuid4().hex
        self.state = SessionState.DISCONNECTED
        self.divergence = False
        self.events: list[dict[str, Any]] = []
        self.observations: list[dict[str, Any]] = []
        self.acks: list[dict[str, Any]] = []
        self._corr = 0
        self._paused = False
        self._cancelled = False
        self._node = executable.policy
        self._last_obs_seq = 0
        self._health_seq: int | None = None
        self._accepted_exec: set[str] = set()
        self.consumed: dict[str, int] = {}
        journal.parent.mkdir(parents=True, exist_ok=True)
        if journal.exists() and journal.stat().st_size > 0:
            if not resume:
                raise SessionError("refusing to truncate an existing execution journal")
        else:
            journal.write_text("", encoding="utf-8")

    def connect(self) -> None:
        hello = self.backend.connect()
        if hello.get("selected_protocol") != "kcp.wire.v1":
            raise SessionError("backend did not select kcp.wire.v1")
        if hello.get("backend_id") != self.executable.backend_id:
            raise SessionError("backend identity does not match the executable")
        self._record("hello", {**hello, "session_id": self.session_id})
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
        if capabilities.get("backend_id") != self.executable.backend_id:
            self._move(SessionState.FAULTED)
            raise SessionError("backend identity does not match the executable")
        if topology.get("profile") != self.executable.profile or not topology.get("states"):
            self._move(SessionState.FAULTED)
            raise SessionError("backend topology does not match the executable profile")
        if capabilities.get("energizes_high_voltage") is True:
            self._move(SessionState.FAULTED)
            raise SessionError("backend declares high-voltage actuation; arming is refused")
        if not self._health_ok(health):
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
        self._node = self.executable.policy
        self._move(SessionState.RUNNING)
        return self._advance()

    def resume(self) -> SessionState:
        if self._cancelled or self.state is SessionState.FAULTED:
            raise SessionError("a cancelled session cannot resume")
        self._require(SessionState.PAUSED)
        self._paused = False
        self._move(SessionState.RUNNING)
        return self._advance()

    def _advance(self) -> SessionState:
        node = self._node
        while not node.terminal:
            if self._cancelled:
                self._record("cancelled", {"session_id": self.session_id})
                self._move(SessionState.FAULTED)
                return self.state
            if self._paused:
                self._node = node
                self._move(SessionState.PAUSED)
                return self.state
            if not self._health_ok(self.backend.health()):
                self._move(SessionState.FAULTED)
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
            exec_id = f"{self.session_id[:12]}-{self._corr}"
            message = {
                "v": 1,
                "type": "submit",
                "session_id": self.session_id,
                "corr": self._corr,
                "exec_id": exec_id,
                "operation": step.operation,
                "args": {**step.args, "action": step.action},
                "idempotent": step.idempotent,
                "safe_to_retry": step.safe_to_retry,
                "timeout_ms": 1000,
            }
            self._record("submit", message)
            try:
                ack = self.backend.submit(message)
            except (TimeoutError, ConnectionError, OSError):
                ack = None
            if ack is None and step.safe_to_retry and step.idempotent:
                try:
                    ack = self.backend.submit(message)
                except (TimeoutError, ConnectionError, OSError):
                    ack = None
            verdict = self._classify_ack(ack, message)
            if verdict != "applied":
                self._record("ack_missing_or_uncertain", {"exec_id": exec_id, "ack": ack, "verdict": verdict})
                if verdict == "rejected":
                    self._move(SessionState.FAULTED)
                else:
                    self._move(SessionState.UNKNOWN)
                return self.state
            assert isinstance(ack, dict)
            self.acks.append(ack)
            self._record("ack", ack)
            if self.contract is not None:
                spent = self.contract.action_map().get(step.action)
                if spent is not None:
                    for name, amount in spent.cost.items():
                        self.consumed[name] = self.consumed.get(name, 0) + amount
            try:
                observation = self.backend.observation()
            except (TimeoutError, ConnectionError, OSError):
                observation = None
            self.observations.append(observation or {"quality": "missing"})
            self._record("observation", observation or {"quality": "missing"})
            if not self._fresh_observation(observation, exec_id):
                self._move(SessionState.UNKNOWN)
                return self.state
            assert observation is not None
            symbol = (observation.get("signals") or {}).get("observation")
            if not isinstance(symbol, str) or symbol not in node.branches:
                self.divergence = True
                self._move(SessionState.FAULTED)
                return self.state
            node = node.branches[symbol]
            self._node = node
        self._record("completed", {"divergence": False, "session_id": self.session_id})
        self._move(SessionState.COMPLETED)
        return self.state

    def pause(self) -> None:
        self._paused = True

    def cancel(self) -> None:
        self._cancelled = True
        self._paused = False
        if self.state is SessionState.PAUSED:
            self._record("cancelled", {"session_id": self.session_id})
            self._move(SessionState.FAULTED)

    def emergency_stop(self) -> None:
        try:
            ack = self.backend.stop()
        except (TimeoutError, ConnectionError, OSError):
            ack = None
        verified = (
            isinstance(ack, dict)
            and ack.get("type") in {None, "ack"}
            and ack.get("status") == "applied"
            and ack.get("operation") == "stop"
        )
        self._record("emergency_stop", {"ack": ack, "verified": verified, "session_id": self.session_id})
        if self.state not in {
            SessionState.RUNNING,
            SessionState.PAUSED,
            SessionState.ARMED,
            SessionState.RECOVERING,
        }:
            return
        self._move(SessionState.EMERGENCY_STOPPED if verified else SessionState.UNKNOWN)

    def _classify_ack(self, ack: dict[str, Any] | None, message: dict[str, Any]) -> str:
        if ack is None:
            return "missing"
        if not isinstance(ack, dict):
            return "malformed"
        if ack.get("corr") != message["corr"] or ack.get("exec_id") != message["exec_id"]:
            return "unrelated"
        if message["exec_id"] in self._accepted_exec:
            return "duplicate"
        status = ack.get("status")
        if status == "applied":
            self._accepted_exec.add(str(message["exec_id"]))
            return "applied"
        if status == "uncertain":
            return "uncertain"
        if status == "rejected":
            return "rejected"
        return "malformed"

    def _fresh_observation(self, observation: dict[str, Any] | None, exec_id: str) -> bool:
        if not isinstance(observation, dict):
            return False
        if observation.get("quality") in {"missing", "uncertain"}:
            return False
        if observation.get("exec_id") != exec_id:
            return False
        sequence = observation.get("seq")
        if not isinstance(sequence, int) or sequence <= self._last_obs_seq:
            return False
        self._last_obs_seq = sequence
        return True

    def _health_ok(self, health: dict[str, Any]) -> bool:
        sequence = health.get("sequence")
        if health.get("ok") is not True or not isinstance(sequence, int) or sequence < 0:
            return False
        if self._health_seq is not None and sequence < self._health_seq:
            return False
        self._health_seq = sequence
        return True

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
            "session_id": self.session_id,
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
    uncertain = [event for event in events if event["kind"] == "ack_missing_or_uncertain"]
    if uncertain:
        return SessionState.UNKNOWN
    if submits and len(acks) < len(submits):
        last = submits[-1]["payload"]
        if not (last.get("safe_to_retry") and last.get("idempotent")):
            return SessionState.UNKNOWN
    for event in reversed(events):
        if event["kind"] == "state":
            return SessionState(event["payload"]["state"])
    return SessionState.UNKNOWN
