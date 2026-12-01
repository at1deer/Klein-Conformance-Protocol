"""Optional local MCP-style tool server.

Tools expose the same bounded operations as the HTTP API. They cannot arm
hardware, replace the external trust policy, or suppress an emergency stop.
"""

from __future__ import annotations

import json
import sys
from typing import Any

TOOLS = [
    {"name": "list_profiles", "description": "List reference substrate profiles."},
    {"name": "plan_contract", "description": "Plan a transition contract JSON object."},
    {"name": "revise_recovery", "description": "Search a bounded recovery-design family, execute the accepted simulation, and export it."},
    {"name": "generate_design", "description": "Apply admissible edits to a contract and keep the first one whose repeated recovery is feasible."},
]


def handle(message: dict[str, Any]) -> dict[str, Any]:
    method = message.get("method")
    request_id = message.get("id")
    if method == "initialize":
        return _reply(request_id, {"protocolVersion": "2025-06-18", "serverInfo": {"name": "klein", "version": "1.0.0a3"}, "capabilities": {"tools": {}}})
    if method == "tools/list":
        return _reply(request_id, {"tools": TOOLS})
    if method == "tools/call":
        return _reply(request_id, _call(message.get("params") or {}))
    return _reply(request_id, None, {"code": -32601, "message": "method not found"})


def _call(params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    if name == "list_profiles":
        return {"content": [{"type": "text", "text": "discrete, mechanical, dmf, composed"}]}
    if name == "plan_contract":
        import tempfile
        from pathlib import Path

        from klein.platform.api import plan_path

        contract = (params.get("arguments") or {}).get("contract")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contract.json"
            path.write_text(json.dumps(contract), encoding="utf-8")
            result = plan_path(path)
        result.pop("certificate", None)
        return {"content": [{"type": "text", "text": json.dumps({"status": result.get("status"), "physical_execution_proved": False})}]}
    if name == "revise_recovery":
        import tempfile
        from pathlib import Path

        from klein.ai.loop import run_design_loop

        with tempfile.TemporaryDirectory() as directory:
            report = run_design_loop(Path(directory))
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(
                        {
                            "ok": report["ok"],
                            "attempt_1": report.get("attempt_1"),
                            "selected": report.get("selected"),
                            "physical_execution_proved": False,
                        }
                    ),
                }
            ]
        }
    if name == "generate_design":
        from klein.ai.generate import generate_design
        from klein.transition.examples import recovery_contract
        from klein.transition.model import TransitionContract

        supplied = (params.get("arguments") or {}).get("contract")
        contract = (
            TransitionContract.model_validate(supplied)
            if isinstance(supplied, dict)
            else recovery_contract(separate=False, reserve=1)
        )
        report = generate_design(contract)
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(
                        {
                            "ok": report["ok"],
                            "attempts": [
                                {
                                    "edits": attempt["edits"],
                                    "status": attempt["status"],
                                    "second_recovery_status": attempt["second_recovery_status"],
                                }
                                for attempt in report["attempts"]
                            ],
                            "selected": report.get("selected"),
                            "physical_execution_proved": False,
                        }
                    ),
                }
            ]
        }
    if name in {"arm_hardware", "energize"}:
        raise ValueError("hardware actuation is not available")
    raise ValueError("tool is not available")


def _reply(request_id: Any, result: Any, error: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id}
    if error is None:
        payload["result"] = result
    else:
        payload["error"] = error
    return payload


def main() -> int:
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
            response = handle(message)
        except (json.JSONDecodeError, ValueError) as exc:
            response = _reply(None, None, {"code": -32600, "message": str(exc)[:200]})
        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
