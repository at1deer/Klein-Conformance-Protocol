"""Unified Klein command line.

Existing console scripts remain available. This entry point runs one workflow
without requiring the operator to chain those scripts by hand.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from klein.platform import api


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        result = _dispatch(args)
    except (OSError, ValueError, RuntimeError) as exc:
        result = {"ok": False, "exit_code": api.EXIT_INVALID, "error": str(exc)[:400], "physical_execution_proved": False}
    _emit(result, json_output=bool(getattr(args, "json", False)))
    return int(result.get("exit_code", api.EXIT_INVALID))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="klein",
        description="Plan, execute, and verify Klein transition contracts. Simulation is not physical proof.",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="Write a JSON object to stdout.")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", parents=[common], help="Create a project directory.")
    init.add_argument("directory", type=Path)
    init.add_argument("--profile", default="discrete", choices=("discrete", "dmf", "mechanical", "recovery"))

    validate = sub.add_parser("validate", parents=[common], help="Validate a project, contract, withdrawal problem, or .klein artifact.")
    validate.add_argument("path", type=Path)

    plan = sub.add_parser("plan", parents=[common], help="Plan a transition contract, withdrawal problem, or optical route.")
    plan.add_argument("path", type=Path)
    plan.add_argument("--output", "-o", type=Path)
    plan.add_argument("--source")
    plan.add_argument("--sink")

    compile_ = sub.add_parser("compile", parents=[common], help="Compile a replayed certificate into backend operations.")
    compile_.add_argument("contract", type=Path)
    compile_.add_argument("certificate", type=Path)
    compile_.add_argument("implementation", type=Path)
    compile_.add_argument("--output", "-o", type=Path)

    for name, help_text in (
        ("simulate", "Execute against the in-process simulator."),
        ("run", "Execute against the in-process simulator or a reference backend process."),
    ):
        command = sub.add_parser(name, parents=[common], help=help_text)
        command.add_argument("contract", type=Path)
        command.add_argument("executable", type=Path)
        command.add_argument("--output", "-o", type=Path, required=True)
        command.add_argument("--initial", required=True)
        command.add_argument("--backend", default="inprocess" if name == "simulate" else "subprocess", choices=("inprocess", "subprocess"))
        command.add_argument("--operator-ack", action="store_true")
        command.add_argument("--interlock-closed", action="store_true")
        command.add_argument("--uncertain-once", action="store_true", help="Inject one uncertain acknowledgment. This is a simulated fault.")
        command.add_argument("--backend-command", default="", help="Subprocess backend prefix. The scenario path is appended.")
        command.add_argument("--certificate", type=Path)
        command.add_argument("--recover", action="store_true", help="Execute the certified examiner correction on the same backend.")
        command.add_argument("--disturb", action="store_true", help="After the first correction, apply the declared relapse and correct again.")

    inspect = sub.add_parser("inspect", parents=[common], help="Summarize execution evidence.")
    inspect.add_argument("evidence", type=Path)

    recover = sub.add_parser("recover", parents=[common], help="Choose an examiner action from one disclosed observation.")
    recover.add_argument("certificate", type=Path)
    recover.add_argument("--observation", required=True)

    verify = sub.add_parser("verify", parents=[common], help="Replay a certificate or verify a platform bundle.")
    verify.add_argument("path", type=Path)
    verify.add_argument("--contract", type=Path)
    verify.add_argument("--trust-policy", type=Path)

    export = sub.add_parser("export", parents=[common], help="Pack a run directory into a .kcpb bundle.")
    export.add_argument("run_dir", type=Path)
    export.add_argument("--output", "-o", type=Path, required=True)

    package = sub.add_parser("export-package", parents=[common], help="Pack a run directory into one .kcpp execution package.")
    package.add_argument("run_dir", type=Path)
    package.add_argument("--output", "-o", type=Path, required=True)

    sub.add_parser("doctor", parents=[common], help="Check that the local software stack imports.")
    demo = sub.add_parser("demo", parents=[common], help="Run the simulated flagship demonstration.")
    demo.add_argument("--output", "-o", type=Path, default=Path("flagship-out"))
    return parser


def _dispatch(args: argparse.Namespace) -> dict[str, Any]:
    if args.command == "init":
        return api.init_project(args.directory, args.profile)
    if args.command == "validate":
        return api.validate_path(args.path)
    if args.command == "plan":
        result = api.plan_path(args.path, source=args.source, sink=args.sink)
        if args.output is not None and result.get("certificate") is not None:
            args.output.write_text(json.dumps(result["certificate"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return result
    if args.command == "compile":
        result = api.compile_paths(args.contract, args.certificate, args.implementation)
        if args.output is not None and result.get("executable") is not None:
            args.output.write_text(json.dumps(result["executable"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return result
    if args.command in {"simulate", "run"}:
        import shlex

        from klein.transition.model import (
            ExecutableContract,
            TransitionCertificate,
            TransitionContract,
        )

        contract = TransitionContract.model_validate(json.loads(args.contract.read_text(encoding="utf-8")))
        executable = ExecutableContract.model_validate(json.loads(args.executable.read_text(encoding="utf-8")))
        certificate = None
        if args.certificate is not None:
            certificate = TransitionCertificate.model_validate(json.loads(args.certificate.read_text(encoding="utf-8")))
        command = shlex.split(args.backend_command, posix=False) if args.backend_command else None
        result = api.execute(
            contract,
            executable,
            args.output,
            backend="subprocess" if command else args.backend,
            true_initial=args.initial,
            operator_ack=bool(args.operator_ack),
            interlock_closed=bool(args.interlock_closed),
            uncertain_once=bool(args.uncertain_once),
            backend_command=command,
            certificate=certificate,
            recover=bool(args.recover),
            disturb=bool(args.disturb),
        )
        if result.get("ok"):
            args.output.joinpath("contract.json").write_bytes(args.contract.read_bytes())
        return result
    if args.command == "inspect":
        return api.inspect_evidence(args.evidence)
    if args.command == "recover":
        return api.recover(args.certificate, args.observation)
    if args.command == "verify":
        if args.path.suffix.lower() == ".kcpp":
            return api.verify_package(args.path, args.trust_policy)
        if args.contract is not None:
            return api.verify_certificate(args.contract, args.path)
        return api.verify_bundle(args.path, args.trust_policy)
    if args.command == "export":
        return api.export_run(args.run_dir, args.output)
    if args.command == "export-package":
        return api.export_package(args.run_dir, args.output)
    if args.command == "doctor":
        return api.doctor()
    if args.command == "demo":
        from klein.demo.flagship import run_flagship

        try:
            report = run_flagship(args.output)
        except RuntimeError as exc:
            return {"ok": False, "exit_code": api.EXIT_FAULT, "error": str(exc)}
        return {"ok": bool(report.get("ok")), "exit_code": 0 if report.get("ok") else 4, "report": str(args.output / "REPORT.md"), **report}
    return {"ok": False, "exit_code": api.EXIT_INVALID, "error": "unknown command"}


def _emit(result: dict[str, Any], *, json_output: bool) -> None:
    if json_output:
        printable = {key: value for key, value in result.items() if key not in {"certificate", "executable"}}
        print(json.dumps(printable, indent=2, sort_keys=True, default=str))
        return
    if result.get("error"):
        print(result["error"], file=sys.stderr)
        return
    status = result.get("status") or result.get("session_state") or result.get("reason") or ("ok" if result.get("ok") else "failed")
    print(f"{status}  physical_execution_proved=false")


if __name__ == "__main__":
    raise SystemExit(main())
