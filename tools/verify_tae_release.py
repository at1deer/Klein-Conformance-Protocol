"""Exercise the installed TCC entry point against the independent TAE-009 study."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "rigid-observed": "external_rigid",
    "nominal-blind": "assisted_nominal",
    "robust-blind": "assisted_faults",
    "correctable-blind": "assisted_independent_correction",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="New evidence directory")
    parser.add_argument("--cli", default="klein-tcc", help="Path to the installed Klein CLI")
    args = parser.parse_args()
    cli = shutil.which(args.cli)
    if not cli:
        parser.error("klein-tcc was not found; install the release first")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    commands = []

    def run(name: str, command: list[str], code: int = 0) -> bytes:
        result = subprocess.run(
            command, cwd=ROOT, capture_output=True, timeout=120, check=False,
            env=os.environ | {"PYTHONIOENCODING": "utf-8"},
        )
        (output / (name + ".stdout")).write_bytes(result.stdout)
        (output / (name + ".stderr")).write_bytes(result.stderr)
        commands.append({"name": name, "argv": command, "exit_code": result.returncode})
        (output / "commands.json").write_text(
            json.dumps(commands, indent=2) + "\n", encoding="utf-8"
        )
        if result.returncode != code:
            raise SystemExit(f"{name}: wanted exit {code}, got {result.returncode}")
        return result.stdout

    research = json.loads(run(
        "research", [sys.executable, "research/tae/tae009_local_withdrawal.py"]
    ))
    expected_digest = research.pop("payload_sha256")
    actual_digest = hashlib.sha256(
        json.dumps(research, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if actual_digest != expected_digest:
        raise SystemExit("TAE-009 payload digest mismatch")
    rows = {}
    for fixture, study in CASES.items():
        path = ROOT / "examples" / "tcc" / (fixture + ".json")
        certificate = output / (fixture + ".certificate.json")
        planned = json.loads(run(fixture + "-plan", [cli, "plan", str(path), "-o", str(certificate)]))
        checked = json.loads(run(fixture + "-verify", [cli, "verify", str(path), str(certificate)]))
        reference = research["condition_results"][study]
        cert = json.loads(certificate.read_bytes())
        if (
            planned["status"] != "feasible" or checked["status"] != "verified"
            or planned.get("physical_execution_proved") is not False
            or checked.get("physical_execution_proved") is not False
            or cert["kind"] != "FEASIBILITY"
            or cert["material_cost"] != reference["material_unit_swaps"]
            or len(set(cert["controller"].values())) != reference["primary_program_menu_size"]
            or checked["checked_executions"] != reference["primary_accepts"]
            or sorted(checked["prepared_states"]) != sorted(reference["prepared_sites"])
        ):
            raise SystemExit(f"{fixture}: installed CLI and reference disagree")
        rows[fixture] = {
            "material_cost": cert["material_cost"],
            "prepared": checked["prepared_states"],
            "executions": checked["checked_executions"],
            "planner_states": planned["examined_states"],
            "planner_work_units": planned["work_units"],
            "certificate_sha256": hashlib.sha256(certificate.read_bytes()).hexdigest(),
        }

    cert = output / "correctable-blind.certificate.json"
    mismatch = json.loads(run(
        "wrong-model",
        [cli, "verify", "examples/tcc/robust-blind.json", str(cert)], code=1,
    ))
    if mismatch["status"] != "rejected":
        raise SystemExit("wrong-model witness was not rejected")
    receipt = {
        "research_payload_sha256": expected_digest,
        "jurisdiction": "PLANNING_MODEL",
        "physical_execution_proved": False,
        "cases": rows,
        "mismatched_model_rejected": True,
    }
    (output / "report.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
