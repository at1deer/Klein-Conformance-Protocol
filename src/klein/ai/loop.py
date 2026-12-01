"""Bounded design search that uses only Klein's public planning and execution API.

The loop does not name a winning design. It tries a small declared family,
keeps the first contract whose certificate says independent recovery is
feasible, then executes and exports that simulation.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from klein.platform.api import execute, export_run, plan_path, verify_bundle, verify_certificate
from klein.profiles.reference import discrete_implementation
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.model import TransitionCertificate

# A family of designs, not a chosen answer. The certificate decides.
_FAMILY = ((False, 1), (False, 2), (True, 1), (True, 2))


def run_design_loop(output: Path) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    attempts: list[dict[str, Any]] = []
    selected: dict[str, Any] | None = None
    for index, (separate, reserve) in enumerate(_FAMILY, start=1):
        directory = output / f"attempt-{index}"
        contract = recovery_contract(separate=separate, reserve=reserve)
        planned = _plan(directory, contract)
        record = {
            "index": index,
            "separate": separate,
            "reserve": reserve,
            "status": planned.get("status"),
            "second_recovery_status": planned.get("second_recovery_status"),
        }
        attempts.append(record)
        if planned.get("status") == "feasible" and planned.get("second_recovery_status") == "feasible":
            selected = {"directory": directory, "contract": contract, "planned": planned, **record}
            break
    if selected is None:
        return {
            "ok": False,
            "attempts": attempts,
            "reason": "no candidate preserved independent recovery",
            "physical_execution_proved": False,
        }
    directory = selected["directory"]
    certificate = TransitionCertificate.model_validate(selected["planned"]["certificate"])
    verified = verify_certificate(directory / "contract.json", directory / "certificate.json")
    implementation = discrete_implementation(selected["contract"])
    executable = compile_executable(selected["contract"], certificate, implementation)
    (directory / "implementation.json").write_text(
        json.dumps(implementation.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (directory / "executable.json").write_text(
        json.dumps(executable.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    ran = execute(
        selected["contract"],
        executable,
        directory,
        backend="inprocess",
        true_initial="ready_l",
        operator_ack=True,
    )
    exported = export_run(directory, directory / "design.kcpb")
    bundle = verify_bundle(directory / "design.kcpb", Path(str(exported["trust_policy"])))
    ok = (
        attempts[0]["status"] != "feasible"
        and selected["status"] == "feasible"
        and verified["ok"]
        and ran["ok"]
        and bundle["structural_ok"] is True
        and bundle["authorized"] is False
    )
    return {
        "ok": ok,
        "attempts": attempts,
        "attempt_1": attempts[0]["status"],
        "attempt_2": attempts[1]["status"] if len(attempts) > 1 else None,
        "selected": {"separate": selected["separate"], "reserve": selected["reserve"]},
        "verified": verified["reason"],
        "session_state": ran.get("session_state"),
        "export": {"bundle": str(directory / "design.kcpb"), "structural_ok": bundle["structural_ok"], "authorized": bundle["authorized"]},
        "physical_execution_proved": False,
    }


def _plan(directory: Path, contract: Any) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "contract.json"
    path.write_text(json.dumps(contract.model_dump(mode="json"), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    planned = plan_path(path)
    (directory / "certificate.json").write_text(json.dumps(planned["certificate"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return planned
