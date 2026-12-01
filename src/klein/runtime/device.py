"""Reference device model used by the in-process simulator and the subprocess agent.

Acknowledgments and observations are separate messages. The device never
reports a missing acknowledgment as success, and it records execution
identity so a repeated exec_id is not applied twice.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from klein.transition.dynamics import apply_action
from klein.transition.model import TransitionContract


class DeviceScenario(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    schema_version: str = "klein.runtime.scenario.v1"
    backend_id: str
    profile: str
    contract: TransitionContract
    true_initial: str
    prefer_faults: bool = False
    drop_ack_once: bool = False
    uncertain_once: bool = False
    missing_observation_once: bool = False
    energizes_high_voltage: bool = False
    allow_disturbance: bool = False
    topology: dict[str, Any] = Field(default_factory=dict)


class ReferenceDevice:
    """Hidden-state executor. Callers outside the device see only messages."""

    def __init__(self, scenario: DeviceScenario):
        if scenario.true_initial not in scenario.contract.state_map():
            raise ValueError("scenario true_initial is not a declared state")
        self.scenario = scenario
        self.state = scenario.true_initial
        self.disabled: set[str] = set()
        self.applied: dict[str, dict[str, Any]] = {}
        self.pending_observation: dict[str, Any] | None = None
        self.sequence = 0
        self.clock_ms = 0
        self._drop_ack = scenario.drop_ack_once
        self._uncertain = scenario.uncertain_once
        self._miss = scenario.missing_observation_once
        self.submit_count = 0
        self.last_exec_id: str | None = None

    def capabilities(self) -> dict[str, Any]:
        operations = sorted(action.name for action in self.scenario.contract.actions)
        operations.extend(["observe", "stop", "reset"])
        return {
            "backend_id": self.scenario.backend_id,
            "profile": self.scenario.profile,
            "protocol": "kcp.wire.v1",
            "operations": operations,
            "energizes_high_voltage": self.scenario.energizes_high_voltage,
            "observation_quality": "modeled",
            "idempotency": "exec_id",
        }

    def topology(self) -> dict[str, Any]:
        return {
            "profile": self.scenario.profile,
            "states": [state.id for state in self.scenario.contract.states],
            "declared": self.scenario.topology,
        }

    def health(self) -> dict[str, Any]:
        return {"ok": True, "clock_ms": self.clock_ms, "sequence": self.sequence}

    def submit(self, message: dict[str, Any]) -> dict[str, Any] | None:
        self.submit_count += 1
        exec_id = str(message["exec_id"])
        self.last_exec_id = exec_id
        if exec_id in self.applied:
            return dict(self.applied[exec_id])
        if self._uncertain:
            self._uncertain = False
            ack = self._ack(message, "uncertain", "outcome was not observed; operation was not repeated")
            self.applied[exec_id] = ack
            return ack
        applied = self._apply(str(message["operation"]), dict(message.get("args") or {}))
        status = "applied" if applied else "rejected"
        ack = self._ack(message, status, "command accepted by the reference device" if applied else "operation rejected")
        self.applied[exec_id] = ack
        if self._drop_ack:
            self._drop_ack = False
            return None
        return ack

    def observation(self) -> dict[str, Any]:
        self.sequence += 1
        self.clock_ms += 1
        if self._miss:
            self._miss = False
            return {
                "v": 1,
                "type": "observation",
                "seq": self.sequence,
                "exec_id": self.last_exec_id,
                "source": "sensor",
                "quality": "missing",
                "signals": {},
            }
        symbol = None if self.pending_observation is None else self.pending_observation.get("observation")
        examiner = None if self.pending_observation is None else self.pending_observation.get("examiner_observation")
        signals: dict[str, Any] = {}
        if symbol is not None:
            signals["observation"] = symbol
        if examiner is not None:
            signals["examiner_observation"] = examiner
        return {
            "v": 1,
            "type": "observation",
            "seq": self.sequence,
            "exec_id": self.last_exec_id,
            "source": "sensor",
            "quality": "modeled",
            "signals": signals,
        }

    def stop(self) -> dict[str, Any]:
        return {"v": 1, "type": "ack", "status": "applied", "operation": "stop"}

    def disturb(self, relapse: dict[str, str]) -> dict[str, Any]:
        """Host-injected disturbance. The examiner runtime cannot call this."""

        self.state = relapse.get(self.state, self.state)
        dest = self.scenario.contract.state_map()[self.state]
        self.pending_observation = {
            "observation": dest.examiner_observation,
            "examiner_observation": dest.examiner_observation,
        }
        return self.observation()

    def reset(self) -> dict[str, Any]:
        self.state = self.scenario.true_initial
        self.disabled.clear()
        self.pending_observation = None
        return {"v": 1, "type": "ack", "status": "applied", "operation": "reset"}

    def _apply(self, operation: str, args: dict[str, Any]) -> bool:
        action_name = str(args.get("action", operation))
        branches = apply_action(
            self.scenario.contract,
            frozenset({(self.state, frozenset(self.disabled))}),
            action_name,
        )
        if branches is None:
            self.pending_observation = {"observation": "rejected"}
            return False
        chosen = _choose(self.scenario.contract, branches, self.scenario.prefer_faults)
        observation, worlds = chosen
        state, disabled = next(iter(worlds))
        self.state = state
        self.disabled = set(disabled)
        self.pending_observation = {
            "observation": observation,
            "examiner_observation": self.scenario.contract.state_map()[state].examiner_observation,
        }
        return True

    def _ack(self, message: dict[str, Any], status: str, text: str) -> dict[str, Any]:
        return {
            "v": 1,
            "type": "ack",
            "corr": message["corr"],
            "exec_id": message["exec_id"],
            "status": status,
            "message": text,
        }


def _choose(
    contract: TransitionContract,
    branches: dict[str, frozenset[tuple[str, frozenset[str]]]],
    prefer_faults: bool,
) -> tuple[str, frozenset[tuple[str, frozenset[str]]]]:
    ordered = sorted(branches)
    if prefer_faults:
        faulty = [
            observation
            for observation in ordered
            if _faulty(contract, observation)
        ]
        if faulty:
            return faulty[0], branches[faulty[0]]
    return ordered[0], branches[ordered[0]]


def _faulty(contract: TransitionContract, observation: str) -> bool:
    for action in contract.actions:
        for edge in action.transitions:
            for outcome in edge.outcomes:
                if outcome.observation == observation and outcome.fault is not None:
                    return True
    return False
