"""Reference backend process.

Run with ``python -m klein.runtime.agent scenario.json``. The process speaks
KCP wire v1 on stdin and stdout and does not import the planner or simulator.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from klein.runtime.codec import decode, encode, hello_ack
from klein.runtime.device import DeviceScenario, ReferenceDevice


def serve(device: ReferenceDevice) -> None:
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = decode(line)
        except ValueError as exc:
            sys.stdout.write(encode({"v": 1, "type": "error", "message": str(exc)[:200], "corr": 0}))
            sys.stdout.flush()
            continue
        reply = dispatch(device, message)
        if reply is not None:
            sys.stdout.write(encode(reply))
            sys.stdout.flush()


def dispatch(device: ReferenceDevice, message: dict[str, Any]) -> dict[str, Any] | None:
    kind = message["type"]
    if kind == "hello":
        offered = message.get("protocols") or []
        if "kcp.wire.v1" not in offered:
            return {"v": 1, "type": "error", "message": "no compatible protocol", "corr": 0}
        return hello_ack(device.scenario.backend_id)
    if kind == "capabilities_query":
        return {"v": 1, "type": "capabilities", "corr": message.get("corr"), **device.capabilities()}
    if kind == "topology_query":
        return {"v": 1, "type": "topology", "corr": message.get("corr"), **device.topology()}
    if kind == "health_query":
        return {"v": 1, "type": "health", "corr": message.get("corr"), **device.health()}
    if kind == "submit":
        return device.submit(message)
    if kind == "observe_query":
        observation = device.observation()
        observation["corr"] = message.get("corr")
        return observation
    if kind == "stop":
        reply = device.stop()
        reply["corr"] = message.get("corr")
        return reply
    if kind == "reset":
        reply = device.reset()
        reply["corr"] = message.get("corr")
        return reply
    return {"v": 1, "type": "error", "message": f"unknown message {kind}", "corr": message.get("corr")}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m klein.runtime.agent SCENARIO", file=sys.stderr)
        return 2
    scenario = DeviceScenario.model_validate_json(Path(args[0]).read_text(encoding="utf-8"))
    serve(ReferenceDevice(scenario))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
