"""CLI for finite, independently replayable TCC preparation plans."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from klein.tcc.withdrawal_model import WithdrawalCertificate, WithdrawalProblem, read_document


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="klein-tcc", description="Plan and verify finite TCC preparation witnesses.")
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="Search the stated finite preparation problem.")
    plan.add_argument("problem", type=Path)
    plan.add_argument("--certificate", "-o", type=Path, help="Write witness JSON to this new file on success.")
    verify = sub.add_parser("verify", help="Replay a feasibility certificate against the original problem.")
    verify.add_argument("problem", type=Path)
    verify.add_argument("certificate", type=Path)
    schema = sub.add_parser("schema", help="Emit the machine-readable public schema.")
    schema.add_argument("kind", choices=("problem", "certificate"))
    return parser


def _print(payload: object) -> None:
    print(json.dumps(payload, sort_keys=True, indent=2, allow_nan=False))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "schema":
            cls = WithdrawalProblem if args.kind == "problem" else WithdrawalCertificate
            _print({"$schema": "https://json-schema.org/draft/2020-12/schema", **cls.model_json_schema()})
            return 0
        problem = WithdrawalProblem.model_validate(read_document(args.problem))
        if args.command == "verify":
            from klein.tcc.withdrawal_checker import verify_withdrawal

            cert = WithdrawalCertificate.model_validate(read_document(args.certificate))
            checked = verify_withdrawal(problem, cert)
            _print({
                "status": "verified" if checked.ok else "rejected",
                "reason": checked.reason,
                "checked_executions": checked.checked_executions,
                "prepared_states": checked.prepared_states,
                "jurisdiction": "PLANNING_MODEL",
                "physical_execution_proved": False,
            })
            return 0 if checked.ok else 1

        from klein.tcc.withdrawal_planner import solve_withdrawal

        result = solve_withdrawal(problem)
        cert = result.certificate.model_dump(mode="json") if result.certificate is not None else None
        if args.certificate is not None and cert is not None:
            with args.certificate.open("x", encoding="utf-8") as stream:
                json.dump(cert, stream, sort_keys=True, indent=2, allow_nan=False)
                stream.write("\n")
        _print({
            "status": result.status,
            "examined_states": result.examined_states,
            "work_units": result.work_units,
            "certificate": cert,
            "jurisdiction": "PLANNING_MODEL",
            "physical_execution_proved": False,
        })
        return {"feasible": 0, "not_found": 2, "resource_limit": 3}[result.status]
    except ValidationError as exc:
        error = exc.errors(include_url=False, include_context=False, include_input=False)[0]
        print(f"invalid input: {error['loc']}: {error['msg']}", file=sys.stderr)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"invalid input: {str(exc)[:300]}", file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
