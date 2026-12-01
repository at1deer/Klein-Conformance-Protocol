"""Bounded platform conformance report.

A higher row is not marked passed unless every declared dependency passed
in the same report. This harness does not award hardware conformance.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from klein.profiles.dmf.laboratory import hardware_target_allowed, nominal_line
from klein.profiles.reference import mechanical_contract
from klein.transition.checker import replay_certificate
from klein.transition.examples import conventional_probe, recovery_contract
from klein.transition.planner import solve_contract

LEVELS = [
    {"id": "KCP-Platform-Artifact", "requires": []},
    {"id": "KCP-Platform-Planning", "requires": ["KCP-Platform-Artifact"]},
    {"id": "KCP-Platform-Recovery", "requires": ["KCP-Platform-Planning"]},
    {"id": "KCP-Platform-DMF-Simulation", "requires": ["KCP-Platform-Planning"]},
    {"id": "KCP-Platform-Hardware", "requires": ["KCP-Platform-DMF-Simulation"]},
]


def run_platform_conformance() -> dict[str, Any]:
    checks: dict[str, bool] = {}
    notes: dict[str, str] = {}
    checks["KCP-Platform-Artifact"], notes["KCP-Platform-Artifact"] = _guard(lambda: conventional_probe().digest() != "")
    checks["KCP-Platform-Planning"], notes["KCP-Platform-Planning"] = _guard(
        lambda: solve_contract(mechanical_contract()).certificate.status == "feasible"
    )
    checks["KCP-Platform-Recovery"], notes["KCP-Platform-Recovery"] = _guard(_recovery)
    checks["KCP-Platform-DMF-Simulation"], notes["KCP-Platform-DMF-Simulation"] = _guard(
        lambda: solve_contract(nominal_line()).certificate.status == "feasible"
    )
    allowed = hardware_target_allowed("serial:COM3", interlock_closed=True, operator_ack=True)
    checks["KCP-Platform-Hardware"] = False
    notes["KCP-Platform-Hardware"] = str(allowed["reason"])
    awarded = []
    for level in LEVELS:
        dependencies_ok = all(checks.get(item) is True for item in level["requires"])
        if checks[level["id"]] and dependencies_ok:
            awarded.append(level["id"])
        elif checks[level["id"]] and not dependencies_ok:
            notes[level["id"]] = "not awarded because a dependency failed"
            checks[level["id"]] = False
    return {
        "schema_version": "klein.platform.conformance_report.v1",
        "ok": "KCP-Platform-Hardware" not in awarded,
        "awarded": awarded,
        "checks": checks,
        "notes": notes,
        "physical_execution_proved": False,
        "hardware_conformance": "not_awarded",
    }


def _recovery() -> bool:
    ambiguous = solve_contract(recovery_contract(separate=False, reserve=1))
    corrected = solve_contract(recovery_contract(separate=True, reserve=2))
    return (
        ambiguous.certificate.status == "ambiguous"
        and replay_certificate(recovery_contract(separate=True, reserve=2), corrected.certificate).ok
        and corrected.certificate.status == "feasible"
    )


def _guard(function: Callable[[], bool]) -> tuple[bool, str]:
    try:
        passed = bool(function())
    except (ValueError, RuntimeError) as exc:
        return False, str(exc)[:200]
    return passed, "pass" if passed else "fail"
