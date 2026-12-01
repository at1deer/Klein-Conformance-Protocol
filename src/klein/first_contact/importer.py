"""Validate a First Contact observation import.

An accepted file is a blank or a log. It is not an experimental result.
physical_execution_proved cannot be true. A result other than not_run is rejected.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from klein.first_contact.apparatus import roles

IMPORT_VERSION = "klein.first-contact.import.v1"
EXPERIMENTS = ("fc-1", "fc-2", "fc-3", "fc-4", "fc-5")
ROLES = ("mechanism", "pulse_instrument", "orientation_instrument", "controller")
KINDS = ("pour", "pulse", "orientation", "missed", "independent_orientation", "controller_gap")


class ImportError(ValueError):
    pass


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ImportError(f"{path.name}:{line_number} is not JSON") from exc
        if not isinstance(value, dict):
            raise ImportError(f"{path.name}:{line_number} is not an object")
        records.append(value)
    if not records:
        raise ImportError(f"{path.name} has no records")
    return records


def validate_records(records: list[dict[str, Any]], *, name: str) -> dict[str, Any]:
    manifests = [record for record in records if record.get("record") == "manifest"]
    events = [record for record in records if record.get("record") == "event"]
    if len(manifests) != 1:
        raise ImportError(f"{name} must contain one manifest")
    if len(manifests) + len(events) != len(records):
        raise ImportError(f"{name} has a record that is neither manifest nor event")
    manifest = manifests[0]
    _require_false(manifest, name)
    experiment = manifest.get("experiment_id")
    if experiment not in EXPERIMENTS:
        raise ImportError(f"{name} names an unknown experiment")
    if manifest.get("schema_version") != IMPORT_VERSION:
        raise ImportError(f"{name} schema is not {IMPORT_VERSION}")
    if manifest.get("result") != "not_run":
        raise ImportError(f"{name} cannot carry an experimental result")
    declared = roles()
    if manifest.get("mechanism") != declared["mechanism"]:
        raise ImportError(f"{name} mechanism is not the tipping bucket")
    if manifest.get("pulse_instrument") != declared["pulse_instrument"]:
        raise ImportError(f"{name} pulse instrument is not distinct")
    if manifest.get("orientation_instrument") != declared["orientation_instrument"]:
        raise ImportError(f"{name} orientation instrument is not distinct")
    if manifest.get("mechanism") == manifest.get("pulse_instrument"):
        raise ImportError(f"{name} uses the mechanism as its own pulse instrument")
    if experiment == "fc-1" and manifest.get("controller_connected") is not False:
        raise ImportError("fc-1 requires the controller to be disconnected")
    sequences: list[int] = []
    for event in events:
        _require_false(event, name)
        if event.get("schema_version") != IMPORT_VERSION or event.get("experiment_id") != experiment:
            raise ImportError(f"{name} event does not match its manifest")
        if event.get("role") not in ROLES or event.get("kind") not in KINDS:
            raise ImportError(f"{name} event role or kind is not recognized")
        if event.get("quality") not in {"imported", "missing"}:
            raise ImportError(f"{name} quality must be imported or missing")
        if event.get("role") == "mechanism" and event.get("kind") != "pour":
            raise ImportError(f"{name} mechanism record is only a pour note")
        if experiment == "fc-1" and event.get("controller_connected") is not False:
            raise ImportError("fc-1 event was recorded while the controller was connected")
        sequence = event.get("sequence")
        if not isinstance(sequence, int) or sequence < 1:
            raise ImportError(f"{name} event sequence is not a positive integer")
        sequences.append(sequence)
    if sequences != sorted(sequences) or len(sequences) != len(set(sequences)):
        raise ImportError(f"{name} event sequences are not strictly increasing")
    return {
        "experiment_id": experiment,
        "events": len(events),
        "result": "not_run",
        "physical_execution_proved": False,
        "controller_connected": manifest.get("controller_connected"),
    }


def _require_false(record: dict[str, Any], name: str) -> None:
    if record.get("physical_execution_proved") is not False:
        raise ImportError(f"{name} physical_execution_proved must be false")
