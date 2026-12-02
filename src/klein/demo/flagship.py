"""One repeatable simulation that exercises planning, recovery, execution, and verification.

This demonstration is a simulation. It does not validate physical hardware.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from klein.examiner.runtime import run_recovery_campaign
from klein.platform.api import compile_paths, execute, export_run, plan_path, recover, verify_bundle
from klein.profiles.reference import discrete_implementation
from klein.transition.examples import conventional_probe, recovery_contract
from klein.transition.planner import solve_contract


def run_flagship(output: Path) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    conventional = _planned(output / "conventional", conventional_probe())
    ambiguous_contract = recovery_contract(separate=False, reserve=1)
    ambiguous = _executed(output / "ambiguous", ambiguous_contract, true_initial="ready_l", backend="inprocess")
    ambiguous_decision = recover(
        output / "ambiguous" / "certificate.json",
        _examiner_symbol(ambiguous["evidence"]),
    )
    corrected_contract = recovery_contract(separate=True, reserve=1)
    corrected = _executed(output / "corrected", corrected_contract, true_initial="ready_l", backend="subprocess")
    corrected_decision = recover(
        output / "corrected" / "certificate.json",
        _examiner_symbol(corrected["evidence"]),
    )
    repeated = _planned(output / "repeated", recovery_contract(separate=True, reserve=2))
    campaign = run_recovery_campaign(output / "examiner")
    exported = export_run(output / "corrected", output / "flagship.kcpb", sign=True)
    verified = verify_bundle(output / "flagship.kcpb", Path(str(exported["trust_policy"])))
    report = {
        "title": "Klein flagship demonstration",
        "simulation": True,
        "physical_execution_proved": False,
        "physical_validation": "outstanding",
        "conventional": _resources(conventional),
        "ambiguous_primary": {
            "session_state": ambiguous["session_state"],
            "examiner": ambiguous_decision,
            "resources": _resources(ambiguous),
        },
        "corrected_primary": {
            "session_state": corrected["session_state"],
            "backend": "subprocess",
            "examiner": corrected_decision,
            "second_recovery_status": corrected["plan"]["second_recovery_status"],
            "depleted": corrected["plan"]["reserve"]["depleted"],
            "resources": _resources(corrected),
        },
        "repeated_recovery": {
            "second_recovery_status": repeated["second_recovery_status"],
            "resources": _resources(repeated),
        },
        "examiner_execution": campaign,
        "verification": verified,
    }
    (output / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (output / "REPORT.md").write_text(_markdown(report), encoding="utf-8")
    ok = (
        ambiguous["session_state"] == "completed"
        and ambiguous_decision["status"] != "feasible"
        and corrected["session_state"] == "completed"
        and corrected_decision["status"] == "feasible"
        and corrected["plan"]["second_recovery_status"] == "infeasible"
        and repeated["second_recovery_status"] == "feasible"
        and campaign["ambiguous"]["executed"] is False
        and campaign["depleted"]["executed"] is True
        and campaign["depleted"]["second_status"] == "infeasible"
        and campaign["repeated"]["executed"] is True
        and campaign["repeated"]["second_status"] == "executed"
        and verified["structural_ok"] is True
        and verified["authorized"] is False
    )
    report["ok"] = ok
    return report


def _planned(directory: Path, contract: Any) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "contract.json"
    path.write_text(json.dumps(contract.model_dump(mode="json"), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    planned = plan_path(path)
    (directory / "certificate.json").write_text(
        json.dumps(planned["certificate"], indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return planned


def _executed(directory: Path, contract: Any, *, true_initial: str, backend: str) -> dict[str, Any]:
    planned = _planned(directory, contract)
    implementation = discrete_implementation(contract, "emulated" if backend == "subprocess" else "simulated")
    (directory / "implementation.json").write_text(
        json.dumps(implementation.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    compiled = compile_paths(directory / "contract.json", directory / "certificate.json", directory / "implementation.json")
    (directory / "executable.json").write_text(
        json.dumps(compiled["executable"], indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    from klein.transition.model import ExecutableContract, TransitionContract

    ran = execute(
        TransitionContract.model_validate(json.loads((directory / "contract.json").read_text(encoding="utf-8"))),
        ExecutableContract.model_validate(compiled["executable"]),
        directory,
        backend=backend,
        true_initial=true_initial,
        operator_ack=True,
    )
    if not isinstance(ran.get("evidence"), dict):
        raise RuntimeError(str(ran.get("error") or "execution produced no evidence"))
    ran["plan"] = planned
    return ran


def _examiner_symbol(evidence: dict[str, Any]) -> str:
    for observation in reversed(evidence.get("observations") or []):
        symbol = (observation.get("signals") or {}).get("examiner_observation")
        if isinstance(symbol, str):
            return symbol
    return ""


def _resources(planned: dict[str, Any]) -> dict[str, Any]:
    reserve = planned.get("reserve") or planned.get("plan", {}).get("reserve") or {}
    return {
        "preparation": reserve.get("preparation"),
        "primary_initial": reserve.get("primary_initial"),
        "primary_remaining_worst": reserve.get("primary_remaining_worst"),
        "examiner_initial": reserve.get("examiner_initial"),
        "examiner_after_recovery_worst": reserve.get("examiner_after_recovery_worst"),
        "computation_expansions": planned.get("expansions") or planned.get("plan", {}).get("expansions"),
        "optimality": planned.get("optimality") or planned.get("plan", {}).get("optimality"),
    }


def _markdown(report: dict[str, Any]) -> str:
    conventional = report["conventional"]
    corrected = report["corrected_primary"]["resources"]
    return "\n".join(
        [
            "# Klein flagship demonstration",
            "",
            "**This is a simulation.** It is not physical device validation and it does not prove that a material substrate did what the model says.",
            "",
            "The conventional probe spends its budget on external sensing and declares no preparation.",
            "The corrected design pays an explicit preparation cost so the examiner can tell the two finished states apart.",
            "A successful primary run of the unmarked design leaves independent recovery ambiguous.",
            "The marked design makes one recovery feasible and records that the recovery reserve is then depleted.",
            "A further revision with a larger reserve makes a second recovery feasible. The first success does not hide that cost.",
            "",
            "## Resource comparison",
            "",
            "| Design | Preparation | Primary budget after preparation | Expansions |",
            "| --- | --- | --- | --- |",
            f"| Conventional probe | `{conventional['preparation']}` | `{conventional['primary_initial']}` | {conventional['computation_expansions']} |",
            f"| Marked, one recovery | `{corrected['preparation']}` | `{corrected['primary_initial']}` | {corrected['computation_expansions']} |",
            "",
            f"Ambiguous examiner result: `{report['ambiguous_primary']['examiner']['status']}`.",
            f"Corrected examiner result: `{report['corrected_primary']['examiner']['status']}`.",
            f"Reserve after that recovery: `{report['corrected_primary']['depleted']}` depleted; second recovery `{report['corrected_primary']['second_recovery_status']}`.",
            f"With a larger reserve, second recovery is `{report['repeated_recovery']['second_recovery_status']}`.",
            "",
            f"Independent bundle verification: `{report['verification']['reason']}`.",
            "",
            "Execution used the host runtime against an in-process simulator and a separate reference backend process.",
            "Observations are modeled. Acknowledgments are not treated as physical truth.",
            "",
        ]
    )


def _self_check() -> None:
    """Imported by tests. Solving here keeps the demo from depending on a hidden oracle."""

    assert solve_contract(conventional_probe()).certificate.status == "feasible"
