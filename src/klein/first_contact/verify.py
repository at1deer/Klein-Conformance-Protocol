"""Check the prepared First Contact apparatus. This does not score a pour."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from klein.first_contact.apparatus import MECHANISM, PULSE_INSTRUMENT, bucket_contract, roles
from klein.first_contact.importer import EXPERIMENTS, ImportError, load_jsonl, validate_records
from klein.transition.planner import solve_contract


def verify(directory: Path) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for experiment in EXPERIMENTS:
        path = directory / f"{experiment}.jsonl"
        if not path.is_file():
            raise ImportError(f"{experiment}.jsonl is missing")
        found[experiment] = validate_records(load_jsonl(path), name=experiment)
    rehearsal = solve_contract(bucket_contract())
    distinct = MECHANISM != PULSE_INSTRUMENT and len(set(roles().values())) == 4
    return {
        "ok": distinct and rehearsal.certificate.physical_execution_proved is False,
        "result": "not_run",
        "physical_execution_proved": False,
        "experiments": found,
        "rehearsal_status": rehearsal.certificate.status,
        "mechanism": MECHANISM,
        "pulse_instrument": PULSE_INSTRUMENT,
        "roles_distinct": distinct,
    }


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m klein.first_contact.verify DIRECTORY", file=sys.stderr)
        return 2
    try:
        report = verify(Path(args[0]))
    except (ImportError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] and report["physical_execution_proved"] is False else 2


if __name__ == "__main__":
    raise SystemExit(main())
