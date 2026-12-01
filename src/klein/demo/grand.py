"""Grand demonstration through the design generator and an outside backend.

The result is a simulation. It does not claim a physical experiment.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from klein.ai.generate import generate_design
from klein.platform.api import execute, export_package, verify_certificate, verify_package
from klein.profiles.reference import discrete_implementation
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.model import TransitionCertificate, TransitionContract


def grand_demonstration(output: Path) -> dict[str, Any]:
    """Start from a deficient substrate, generate edits, execute, and verify."""

    output.mkdir(parents=True, exist_ok=True)
    seed = recovery_contract(separate=False, reserve=1)
    generated = generate_design(seed)
    if not generated.get("ok"):
        return {**generated, "simulation": True}
    contract = TransitionContract.model_validate(generated["contract"])
    directory = output / "selected"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "contract.json").write_text(
        json.dumps(contract.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    from klein.platform.api import plan_path

    planned = plan_path(directory / "contract.json")
    (directory / "certificate.json").write_text(
        json.dumps(planned["certificate"], indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    certificate = TransitionCertificate.model_validate(planned["certificate"])
    verified = verify_certificate(directory / "contract.json", directory / "certificate.json")
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, certificate, implementation)
    (directory / "implementation.json").write_text(
        json.dumps(implementation.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (directory / "executable.json").write_text(
        json.dumps(executable.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    backend = Path(__file__).resolve().parents[1] / "sdk" / "kcp_backend.py"
    ran = execute(
        contract,
        executable,
        directory,
        backend="subprocess",
        true_initial=contract.initial[0],
        operator_ack=True,
        backend_command=[sys.executable, str(backend)],
        certificate=certificate,
        recover=True,
        disturb=True,
    )
    packaged = export_package(directory, directory / "demonstration.kcpp")
    package_report = verify_package(directory / "demonstration.kcpp") if packaged["ok"] else packaged
    rust = _rust_package(directory / "demonstration.kcpp")
    ok = bool(
        generated["ok"]
        and verified["ok"]
        and ran["ok"]
        and packaged["ok"]
        and package_report["ok"]
        and package_report.get("authorized") is False
        and rust.get("ok", True)
    )
    return {
        "ok": ok,
        "simulation": True,
        "edits": generated["selected"]["edits"],
        "generated_attempts": len(generated["attempts"]),
        "rejected_before_selection": any(
            item["second_recovery_status"] != "feasible" for item in generated["attempts"][:-1]
        ),
        "recovery_executed": (ran.get("recovery") or {}).get("executed"),
        "package_ok": package_report.get("ok"),
        "authorized": package_report.get("authorized"),
        "rust": rust,
        "physical_execution_proved": False,
    }


def _rust_package(package: Path) -> dict[str, Any]:
    binary = Path(__file__).resolve().parents[3] / "verifiers" / "rust" / "target" / "release" / "klein-verifier-rs.exe"
    if not binary.is_file():
        return {"ok": True, "skipped": True, "reason": "release verifier was not built"}
    completed = subprocess.run(
        [str(binary), "verify-package", str(package)],
        check=False,
        capture_output=True,
        text=True,
    )
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "reason": "rust verifier did not return JSON"}
    return {"ok": report.get("ok") is True and report.get("authorized") is False, "authorized": report.get("authorized")}


def write_report(output: Path) -> dict[str, Any]:
    report = grand_demonstration(output)
    (output / "grand-demonstration.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report
