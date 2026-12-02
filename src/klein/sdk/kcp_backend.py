"""Minimal KCP wire backend.

This file is the public template. It imports only the Python standard library.
It reads a scenario document and applies the declared edges itself. It does
not import Klein, the simulator, or the transition engine.

Run: python kcp_backend.py SCENARIO.json
The process speaks one JSON object per line on stdin and stdout.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python kcp_backend.py SCENARIO.json", file=sys.stderr)
        return 2
    scenario = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    serve(Device(scenario))
    return 0


def serve(device: Device) -> None:
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = decode(line)
        except ValueError as exc:
            emit({"v": 1, "type": "error", "message": str(exc)[:200], "corr": 0})
            continue
        reply = device.reply(message)
        if reply is not None:
            emit(reply)


def decode(line: str) -> dict[str, Any]:
    value = json.loads(line, object_pairs_hook=_pairs)
    if not isinstance(value, dict):
        raise ValueError("message is not an object")
    if value.get("v") != 1:
        raise ValueError("unsupported wire version")
    if not isinstance(value.get("type"), str):
        raise ValueError("message type is missing")
    return value


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _value in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate JSON key")
    return dict(pairs)


def emit(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, sort_keys=True) + "\n")
    sys.stdout.flush()


class Device:
    def __init__(self, scenario: dict[str, Any]) -> None:
        self.scenario = scenario
        self.state = str(scenario["true_initial"])
        self.disabled: set[str] = set()
        self.applied: dict[str, dict[str, Any]] = {}
        self.pending_observation: str | None = None
        self.pending_examiner: str | None = None
        self.sequence = 0
        self.clock_ms = 0
        self.last_exec_id: str | None = None
        self.drop_ack = scenario.get("drop_ack_once") is True
        self.uncertain = scenario.get("uncertain_once") is True
        self.miss = scenario.get("missing_observation_once") is True

    def reply(self, message: dict[str, Any]) -> dict[str, Any] | None:
        kind = message["type"]
        if kind == "hello":
            offered = message.get("protocols") or []
            if "kcp.wire.v1" not in offered:
                return self._error("no compatible protocol", message)
            return {
                "v": 1,
                "type": "hello_ack",
                "backend_id": self.scenario.get("backend_id"),
                "selected_protocol": "kcp.wire.v1",
                "corr": message.get("corr", 0),
            }
        if kind == "capabilities_query":
            return self._with(message, "capabilities", self._capabilities())
        if kind == "topology_query":
            return self._with(message, "topology", self._topology())
        if kind == "health_query":
            return self._with(message, "health", {"ok": True, "clock_ms": self.clock_ms, "sequence": self.sequence})
        if kind == "submit":
            return self._submit(message)
        if kind == "observe_query":
            observation = self._observation()
            observation["corr"] = message.get("corr")
            return observation
        if kind == "stop":
            return self._ack(message, "applied", "stop")
        if kind == "disturb":
            if self.scenario.get("allow_disturbance") is not True:
                return self._error("disturbance is not enabled for this scenario", message)
            raw_transitions = message.get("transitions")
            transitions: dict[str, Any] = raw_transitions if isinstance(raw_transitions, dict) else {}
            nxt = transitions.get(self.state)
            if isinstance(nxt, str) and nxt:
                self.state = nxt
            self.pending_observation = _state_field(self.scenario.get("contract") or {}, self.state, "examiner_observation")
            self.pending_examiner = self.pending_observation
            return self._ack(message, "applied", "disturbance applied")
        if kind == "reset":
            self.state = str(self.scenario["true_initial"])
            self.disabled.clear()
            self.pending_observation = None
            self.pending_examiner = None
            return self._ack(message, "applied", "reset")
        return self._error(f"unknown message {kind}", message)

    def _submit(self, message: dict[str, Any]) -> dict[str, Any] | None:
        exec_id = str(message.get("exec_id") or "")
        self.last_exec_id = exec_id
        previous = self.applied.get(exec_id)
        if previous is not None:
            return previous
        if self.uncertain:
            self.uncertain = False
            ack = self._ack(message, "uncertain", "outcome was not observed; operation was not repeated")
            self.applied[exec_id] = ack
            return ack
        raw_args = message.get("args")
        args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
        action = str(args.get("action") or message.get("operation") or "")
        applied = self._apply(action)
        ack = self._ack(message, "applied" if applied else "rejected", "command accepted" if applied else "operation rejected")
        self.applied[exec_id] = ack
        if self.drop_ack:
            self.drop_ack = False
            return None
        return ack

    def _apply(self, action_name: str) -> bool:
        branches = _branches(self.scenario.get("contract") or {}, self.state, self.disabled, action_name)
        if branches is None:
            self.pending_observation = "rejected"
            self.pending_examiner = None
            return False
        chosen = _choose(self.scenario.get("contract") or {}, branches, self.scenario.get("prefer_faults") is True)
        if chosen is None:
            self.pending_observation = "rejected"
            self.pending_examiner = None
            return False
        observation, outcome = chosen
        disabled = set(self.disabled)
        disabled.update(str(item) for item in outcome.get("disables") or [])
        for item in outcome.get("enables") or []:
            disabled.discard(str(item))
        self.disabled = disabled
        self.state = str(outcome["to"])
        self.pending_observation = observation
        self.pending_examiner = _state_field(self.scenario.get("contract") or {}, self.state, "examiner_observation")
        return True

    def _observation(self) -> dict[str, Any]:
        self.sequence += 1
        self.clock_ms += 1
        if self.miss:
            self.miss = False
            return {
                "v": 1,
                "type": "observation",
                "seq": self.sequence,
                "exec_id": self.last_exec_id,
                "source": "sensor",
                "quality": "missing",
                "signals": {},
            }
        signals: dict[str, str] = {}
        if self.pending_observation is not None:
            signals["observation"] = self.pending_observation
        if self.pending_examiner is not None:
            signals["examiner_observation"] = self.pending_examiner
        return {
            "v": 1,
            "type": "observation",
            "seq": self.sequence,
            "exec_id": self.last_exec_id,
            "source": "sensor",
            "quality": "modeled",
            "signals": signals,
        }

    def _capabilities(self) -> dict[str, Any]:
        names = sorted(
            str(action["name"])
            for action in (self.scenario.get("contract") or {}).get("actions") or []
            if isinstance(action, dict) and isinstance(action.get("name"), str)
        )
        return {
            "backend_id": self.scenario.get("backend_id"),
            "profile": self.scenario.get("profile"),
            "protocol": "kcp.wire.v1",
            "operations": [*names, "observe", "stop", "reset"],
            "energizes_high_voltage": self.scenario.get("energizes_high_voltage") is True,
            "observation_quality": "modeled",
            "idempotency": "exec_id",
        }

    def _topology(self) -> dict[str, Any]:
        states = [
            str(state["id"])
            for state in (self.scenario.get("contract") or {}).get("states") or []
            if isinstance(state, dict) and isinstance(state.get("id"), str)
        ]
        return {"profile": self.scenario.get("profile"), "states": states, "declared": self.scenario.get("topology") or {}}

    def _with(self, message: dict[str, Any], kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"v": 1, "type": kind, "corr": message.get("corr"), **payload}

    def _ack(self, message: dict[str, Any], status: str, text: str) -> dict[str, Any]:
        return {
            "v": 1,
            "type": "ack",
            "corr": message.get("corr"),
            "exec_id": message.get("exec_id"),
            "status": status,
            "message": text,
        }

    def _error(self, text: str, message: dict[str, Any]) -> dict[str, Any]:
        return {"v": 1, "type": "error", "message": text, "corr": message.get("corr", 0)}


def _branches(
    contract: dict[str, Any],
    state: str,
    disabled: set[str],
    action_name: str,
) -> dict[str, list[dict[str, Any]]] | None:
    if action_name in disabled:
        return None
    action = next(
        (item for item in contract.get("actions") or [] if isinstance(item, dict) and item.get("name") == action_name),
        None,
    )
    if action is None:
        return None
    edges = [edge for edge in action.get("transitions") or [] if isinstance(edge, dict) and edge.get("source") == state]
    if len(edges) != 1:
        return None
    grouped: dict[str, list[dict[str, Any]]] = {}
    for outcome in edges[0].get("outcomes") or []:
        if not isinstance(outcome, dict) or not isinstance(outcome.get("observation"), str):
            return None
        if _forbidden(contract, str(outcome.get("to"))):
            return None
        grouped.setdefault(str(outcome["observation"]), []).append(outcome)
    return grouped or None


def _choose(
    contract: dict[str, Any],
    branches: dict[str, list[dict[str, Any]]],
    prefer_faults: bool,
) -> tuple[str, dict[str, Any]] | None:
    names = sorted(branches)
    if prefer_faults:
        for name in names:
            if any(outcome.get("fault") not in {None, ""} for outcome in branches[name]):
                return name, branches[name][0]
    if not names:
        return None
    return names[0], branches[names[0]][0]


def _forbidden(contract: dict[str, Any], state_id: str) -> bool:
    blocked: set[str] = set()
    tags: set[str] = set()
    for invariant in contract.get("invariants") or []:
        if not isinstance(invariant, dict):
            continue
        blocked.update(str(item) for item in invariant.get("forbidden_states") or [])
        tags.update(str(item) for item in invariant.get("forbidden_tags") or [])
    for state in contract.get("states") or []:
        if isinstance(state, dict) and tags.intersection(str(item) for item in state.get("tags") or []):
            blocked.add(str(state.get("id")))
    return state_id in blocked


def _state_field(contract: dict[str, Any], state_id: str, field: str) -> str:
    for state in contract.get("states") or []:
        if isinstance(state, dict) and state.get("id") == state_id:
            value = state.get(field)
            return str(value) if isinstance(value, str) else ""
    return ""


if __name__ == "__main__":
    raise SystemExit(main())
