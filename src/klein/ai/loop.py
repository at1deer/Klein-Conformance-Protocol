"""Example design loop that uses only Klein's public planning API.

This is not a connection to a commercial model. The loop proposes a bounded
change. Klein accepts or rejects it by solving the declared contract.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from klein.platform.api import plan_path, verify_certificate
from klein.transition.examples import recovery_contract


def run_design_loop(output: Path) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    first = recovery_contract(separate=False, reserve=1)
    failed = _plan(output / "attempt-1", first)
    proposal = recovery_contract(separate=True, reserve=2)
    proposal_note = "Add an explicit preparation marker and a second recovery unit."
    revised = _plan(output / "attempt-2", proposal)
    verified = verify_certificate(output / "attempt-2" / "contract.json", output / "attempt-2" / "certificate.json")
    return {
        "ok": failed["status"] == "ambiguous" and revised["status"] == "feasible" and verified["ok"],
        "attempt_1": failed["status"],
        "constraint": "examiner observation does not separate the finished states",
        "proposal": proposal_note,
        "attempt_2": revised["status"],
        "verified": verified["reason"],
        "export": {"exported": False, "reason": "the design loop stops at a verified plan; execution remains an operator action"},
        "physical_execution_proved": False,
    }


def _plan(directory: Path, contract: Any) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "contract.json"
    path.write_text(json.dumps(contract.model_dump(mode="json"), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    planned = plan_path(path)
    (directory / "certificate.json").write_text(json.dumps(planned["certificate"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return planned
