"""Summarize a KCP journal without importing Klein.

The summary counts messages. It does not decide that an execution succeeded,
and it does not treat a modeled observation as a measurement.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def summarize(path: Path) -> dict[str, Any]:
    kinds: dict[str, int] = {}
    sessions: set[str] = set()
    qualities: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if not isinstance(event, dict):
            continue
        kind = str(event.get("kind") or event.get("type") or "unknown")
        kinds[kind] = kinds.get(kind, 0) + 1
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else event
        if isinstance(payload, dict):
            session = payload.get("session_id")
            if isinstance(session, str):
                sessions.add(session)
            quality = payload.get("quality")
            if isinstance(quality, str):
                qualities[quality] = qualities.get(quality, 0) + 1
    return {
        "events": sum(kinds.values()),
        "kinds": dict(sorted(kinds.items())),
        "session_ids": sorted(sessions),
        "observation_quality": dict(sorted(qualities.items())),
        "measured_observations": qualities.get("measured", 0),
        "physical_execution_proved": False,
    }


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python diagnose.py JOURNAL.jsonl", file=sys.stderr)
        return 2
    print(json.dumps(summarize(Path(sys.argv[1])), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
