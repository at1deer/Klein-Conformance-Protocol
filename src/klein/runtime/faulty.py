"""A backend that lies, delays, and contradicts itself.

The host must treat every fault as an unsuccessful or unknown execution.
This double never energizes hardware. It only mutates messages.
"""

from __future__ import annotations

from typing import Any

from klein.runtime.backends import InProcessBackend


class FaultyBackend:
    """Scripted faults applied in front of an otherwise ordinary simulator."""

    def __init__(self, inner: InProcessBackend, script: list[str]):
        self.inner = inner
        self.script = list(script)
        self.health_calls = 0
        self.submit_count = 0

    def connect(self) -> dict[str, Any]:
        hello = self.inner.connect()
        if self._consume("bad_identity"):
            hello["backend_id"] = "someone-else"
        return hello

    def capabilities(self) -> dict[str, Any]:
        reported = self.inner.capabilities()
        if self._consume("foreign_profile"):
            reported["profile"] = "klein.profile.other.v1"
        return reported

    def topology(self) -> dict[str, Any]:
        reported = self.inner.topology()
        if self._consume("empty_topology"):
            reported["states"] = []
        return reported

    def health(self) -> dict[str, Any]:
        self.health_calls += 1
        reported = self.inner.health()
        if self._consume("sick"):
            reported["ok"] = False
        if self._consume("rewind_clock"):
            reported["sequence"] = -1
        if "rewind_later" in self.script and self.health_calls >= 2:
            self.script.remove("rewind_later")
            reported["sequence"] = -1
        return reported

    def submit(self, message: dict[str, Any]) -> dict[str, Any] | None:
        self.submit_count += 1
        fault = self._consume_one({"timeout", "malformed", "wrong_exec", "stale_corr"})
        if fault == "timeout":
            return None
        if fault == "malformed":
            return {"v": 1, "type": "ack"}
        ack = self.inner.submit(message)
        if not isinstance(ack, dict):
            return ack
        if fault == "wrong_exec":
            ack["exec_id"] = "not-the-request"
        elif fault == "stale_corr":
            ack["corr"] = 0
        return ack

    def observation(self) -> dict[str, Any] | None:
        fault = self._consume_one({"no_observation", "stale_observation"})
        if fault == "no_observation":
            return None
        observed = self.inner.observation()
        if fault == "stale_observation":
            observed["seq"] = 0
            observed["exec_id"] = "stale"
        return observed

    def stop(self) -> dict[str, Any]:
        if self._consume("stop_rejected"):
            return {"v": 1, "type": "ack", "status": "rejected", "operation": "stop"}
        if self._consume("stop_timeout"):
            raise TimeoutError("stop acknowledgment did not arrive")
        return self.inner.stop()

    def reset(self) -> dict[str, Any]:
        return self.inner.reset()

    def close(self) -> None:
        self.inner.close()

    def _consume(self, name: str) -> bool:
        if self.script and self.script[0] == name:
            self.script.pop(0)
            return True
        return False

    def _consume_one(self, names: set[str]) -> str:
        if self.script and self.script[0] in names:
            return self.script.pop(0)
        return ""
