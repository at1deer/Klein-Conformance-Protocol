"""Versioned physical-experiment records for First Contact.

A consistent record is not verified physical execution. Human observations
stay labeled human. Instrument observations stay labeled instrument.
hardware_attested cannot be set without a verified attestation, and this
module does not verify one. physical_execution_proved stays false.

The rehearsal importer still accepts only result=not_run. This schema is
separate.
"""

from __future__ import annotations

import copy
import re
from typing import Any

SCHEMA = "klein.first-contact.physical.v1"
CRITERION_SCHEMA = "klein.first-contact.criterion.v1"
STATUSES = (
    "not_run",
    "run_started",
    "run_interrupted",
    "observations_collected",
    "observations_incomplete",
    "criterion_satisfied",
    "criterion_not_satisfied",
    "inconclusive",
)
SOURCES = ("human", "instrument")
METHODS = ("manual", "video_annotation", "low_voltage_instrument")
ROLES = ("pulse", "orientation")
QUALITIES = ("recorded", "missing", "unknown")
BOARDS = ("esp32-c6", "teensy")
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_OPPOSITE = {"left": "right", "right": "left"}


class PhysicalRecordError(ValueError):
    pass


def new_session(
    *,
    apparatus_id: str,
    session_id: str,
    criterion: dict[str, Any],
    synthetic: bool,
    instruments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Open a session. No observation is invented."""

    record = {
        "schema_version": SCHEMA,
        "synthetic": synthetic,
        "apparatus_id": apparatus_id,
        "session_id": session_id,
        "started": True,
        "interrupted": False,
        "closed": False,
        "status": "run_started",
        "physical_execution_proved": False,
        "hardware_attested": False,
        "verified_physical_execution": False,
        "criterion": criterion,
        "initial_orientation": None,
        "instruments": instruments
        or [
            {"instrument_id": "dry-contact", "role": "pulse", "observation_method": "manual"},
            {
                "instrument_id": "independent-orientation",
                "role": "orientation",
                "observation_method": "manual",
            },
        ],
        "observations": [],
        "gaps": [],
        "faults": [],
        "interventions": [],
        "recovery_attempts": [],
    }
    return _store(record)


def not_run_record(*, apparatus_id: str, session_id: str, criterion: dict[str, Any], synthetic: bool) -> dict[str, Any]:
    record = new_session(
        apparatus_id=apparatus_id,
        session_id=session_id,
        criterion=criterion,
        synthetic=synthetic,
    )
    record["started"] = False
    record["status"] = "not_run"
    return _store(record)


def add_initial_orientation(record: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    updated = copy.deepcopy(record)
    if updated.get("initial_orientation") is not None:
        raise PhysicalRecordError("initial orientation is already recorded")
    item = _observation(observation, expected_role="orientation")
    if item["sequence"] != 0:
        raise PhysicalRecordError("initial orientation uses sequence 0")
    updated["initial_orientation"] = item
    return _store(updated)


def add_observation(record: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    updated = copy.deepcopy(record)
    item = _observation(observation)
    if item["sequence"] < 1:
        raise PhysicalRecordError("observation sequence starts at 1")
    updated["observations"].append(item)
    return _store(updated)


def add_gap(record: dict[str, Any], gap: dict[str, Any]) -> dict[str, Any]:
    updated = copy.deepcopy(record)
    updated["gaps"].append(_gap(gap))
    return _store(updated)


def add_fault(record: dict[str, Any], fault: dict[str, Any]) -> dict[str, Any]:
    updated = copy.deepcopy(record)
    sequence = fault.get("sequence")
    if not isinstance(sequence, int) or sequence < 0:
        raise PhysicalRecordError("fault sequence is not a non-negative integer")
    declared = fault.get("declared")
    if not isinstance(declared, str) or not declared.strip():
        raise PhysicalRecordError("a fault must be declared")
    updated["faults"].append(
        {
            "sequence": sequence,
            "instrument_id": _identifier(fault.get("instrument_id"), "instrument"),
            "declared": declared.strip(),
        }
    )
    return _store(updated)


def add_intervention(record: dict[str, Any], intervention: dict[str, Any]) -> dict[str, Any]:
    updated = copy.deepcopy(record)
    action = intervention.get("action")
    if not isinstance(action, str) or not action.strip():
        raise PhysicalRecordError("an intervention needs an action")
    if intervention.get("source") != "human":
        raise PhysicalRecordError("an operator intervention is a human record")
    sequence = intervention.get("sequence")
    if not isinstance(sequence, int) or sequence < 0:
        raise PhysicalRecordError("intervention sequence is not a non-negative integer")
    updated["interventions"].append({"sequence": sequence, "action": action.strip(), "source": "human"})
    return _store(updated)


def add_recovery(record: dict[str, Any], attempt: dict[str, Any]) -> dict[str, Any]:
    updated = copy.deepcopy(record)
    action = attempt.get("action")
    if not isinstance(action, str) or not action.strip():
        raise PhysicalRecordError("a recovery attempt needs an action")
    if attempt.get("result") not in {"restored", "failed", "unknown"}:
        raise PhysicalRecordError("recovery result must be restored, failed, or unknown")
    if attempt.get("source") != "human":
        raise PhysicalRecordError("a recovery result recorded here is a human record")
    sequence = attempt.get("sequence")
    if not isinstance(sequence, int) or sequence < 1:
        raise PhysicalRecordError("recovery sequence is not a positive integer")
    updated["recovery_attempts"].append(
        {
            "sequence": sequence,
            "action": action.strip(),
            "result": attempt["result"],
            "source": "human",
        }
    )
    updated["interventions"].append(
        {"sequence": sequence, "action": action.strip(), "source": "human"}
    )
    return _store(updated)


def mark_interrupted(record: dict[str, Any]) -> dict[str, Any]:
    updated = copy.deepcopy(record)
    if updated.get("started") is not True:
        raise PhysicalRecordError("a run that has not started cannot be interrupted")
    updated["interrupted"] = True
    updated["closed"] = False
    return _store(updated)


def close_record(record: dict[str, Any]) -> dict[str, Any]:
    updated = copy.deepcopy(record)
    if updated.get("started") is not True:
        raise PhysicalRecordError("a run that has not started cannot be evaluated")
    updated["closed"] = True
    return _store(updated)


def declare_instrument(record: dict[str, Any], instrument: dict[str, Any]) -> dict[str, Any]:
    """Record a later low-voltage instrument without opening a port or flashing."""

    updated = copy.deepcopy(record)
    item = _instrument(instrument)
    if any(existing["instrument_id"] == item["instrument_id"] for existing in updated["instruments"]):
        raise PhysicalRecordError("that instrument is already on the record")
    updated["instruments"].append(item)
    return _store(updated)


def assess(record: dict[str, Any]) -> dict[str, Any]:
    """Evaluate the declared criterion against the supplied observations."""

    checked = _check_shape(record)
    evaluation = _evaluate(checked)
    status = _status(checked, evaluation)
    consistent = checked.get("status") == status
    human = _source_count(checked, "human")
    instrument = _source_count(checked, "instrument")
    return {
        "ok": consistent,
        "status": status,
        "internally_consistent": consistent,
        "verified_physical_execution": False,
        "physical_execution_proved": False,
        "hardware_attested": False,
        "synthetic": checked["synthetic"],
        "human_observations": human,
        "instrument_observations": instrument,
        "evaluation": evaluation,
        "timeline": {
            "pulse": _lane(checked, "pulse"),
            "orientation": _lane(checked, "orientation"),
            "disagreements": evaluation["disagreements"],
            "unknown": evaluation["unknown"],
            "missing": evaluation["missing"],
            "reconciled": evaluation["reconciled"],
        },
    }


def _store(record: dict[str, Any]) -> dict[str, Any]:
    status = _status(record, _evaluate(_check_shape(record)))
    record["status"] = status
    record["physical_execution_proved"] = False
    record["hardware_attested"] = False
    record["verified_physical_execution"] = False
    return record


def _check_shape(record: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise PhysicalRecordError("a physical record is an object")
    if record.get("schema_version") != SCHEMA:
        raise PhysicalRecordError(f"schema is not {SCHEMA}")
    if record.get("physical_execution_proved") is not False:
        raise PhysicalRecordError("physical_execution_proved must be false")
    if record.get("verified_physical_execution") is not False:
        raise PhysicalRecordError("an internally recorded flag cannot verify physical execution")
    if record.get("hardware_attested") is not False or record.get("attestation") not in (None,):
        raise PhysicalRecordError("hardware attestation was claimed without a verified attestation")
    if not isinstance(record.get("synthetic"), bool):
        raise PhysicalRecordError("synthetic must be declared")
    _identifier(record.get("apparatus_id"), "apparatus")
    _identifier(record.get("session_id"), "session")
    if record.get("status") not in STATUSES:
        raise PhysicalRecordError("status is not a physical-experiment status")
    for flag in ("started", "interrupted", "closed"):
        if not isinstance(record.get(flag), bool):
            raise PhysicalRecordError(f"{flag} must be boolean")
    if record.get("started") is not True and (
        record.get("observations")
        or record.get("initial_orientation") is not None
        or record.get("gaps")
        or record.get("interrupted") is True
        or record.get("closed") is True
    ):
        raise PhysicalRecordError("a run that has not started has no observations")
    _criterion(record.get("criterion"))
    instruments = record.get("instruments")
    if not isinstance(instruments, list) or not instruments:
        raise PhysicalRecordError("the record names no instrument")
    seen: set[str] = set()
    known: set[str] = set()
    for instrument in instruments:
        item = _instrument(instrument)
        if item["instrument_id"] in seen:
            raise PhysicalRecordError("instrument identities are not unique")
        seen.add(item["instrument_id"])
        known.add(item["instrument_id"])
    initial = record.get("initial_orientation")
    if initial is not None:
        _observation(initial, expected_role="orientation")
        if initial["sequence"] != 0:
            raise PhysicalRecordError("initial orientation uses sequence 0")
        if initial["instrument_id"] not in known:
            raise PhysicalRecordError("observation instrument is not on the record")
    observations = record.get("observations")
    if not isinstance(observations, list):
        raise PhysicalRecordError("observations are a list")
    per_instrument: dict[str, list[int]] = {}
    if initial is not None:
        per_instrument.setdefault(initial["instrument_id"], []).append(0)
    for observation in observations:
        item = _observation(observation)
        if item["instrument_id"] not in known:
            raise PhysicalRecordError("observation instrument is not on the record")
        per_instrument.setdefault(item["instrument_id"], []).append(item["sequence"])
    for instrument_id, sequences in per_instrument.items():
        if sequences != sorted(sequences) or len(sequences) != len(set(sequences)):
            raise PhysicalRecordError(f"{instrument_id} sequences are not strictly increasing")
    gaps = record.get("gaps")
    if not isinstance(gaps, list):
        raise PhysicalRecordError("gaps are a list")
    for gap in gaps:
        _gap(gap)
    if not isinstance(record.get("faults"), list):
        raise PhysicalRecordError("faults are a list")
    if not isinstance(record.get("interventions"), list):
        raise PhysicalRecordError("interventions are a list")
    if not isinstance(record.get("recovery_attempts"), list):
        raise PhysicalRecordError("recovery attempts are a list")
    return record


def _criterion(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PhysicalRecordError("the experimental criterion must be declared")
    if value.get("schema_version") != CRITERION_SCHEMA:
        raise PhysicalRecordError(f"criterion schema is not {CRITERION_SCHEMA}")
    statement = value.get("statement")
    if not isinstance(statement, str) or not statement.strip() or len(statement) > 500:
        raise PhysicalRecordError("the criterion statement must be declared")
    count = value.get("pulse_count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise PhysicalRecordError("criterion pulse_count must be a non-negative integer")
    if not isinstance(value.get("orientation_must_agree"), bool):
        raise PhysicalRecordError("orientation_must_agree must be declared")
    return value


def _observation(value: Any, *, expected_role: str | None = None) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PhysicalRecordError("an observation is an object")
    role = value.get("role")
    if role not in ROLES:
        raise PhysicalRecordError("observation role is not pulse or orientation")
    if expected_role is not None and role != expected_role:
        raise PhysicalRecordError(f"this observation must be {expected_role}")
    method = value.get("method")
    source = value.get("source")
    if method not in METHODS or source not in SOURCES:
        raise PhysicalRecordError("observation method or source is not recognized")
    if method == "video_annotation" and source != "human":
        raise PhysicalRecordError("a video annotation is a human observation")
    if method == "manual" and source != "human":
        raise PhysicalRecordError("a manual observation is a human observation")
    if method == "low_voltage_instrument" and source != "instrument":
        raise PhysicalRecordError("a low-voltage instrument observation is an instrument observation")
    sequence = value.get("sequence")
    if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 0:
        raise PhysicalRecordError("observation sequence is not a non-negative integer")
    timestamp = value.get("local_timestamp")
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise PhysicalRecordError("a local timestamp is required")
    quality = value.get("quality")
    if quality not in QUALITIES:
        raise PhysicalRecordError("observation quality is not recognized")
    raw_file = value.get("raw_file")
    if raw_file is not None and (not isinstance(raw_file, str) or not raw_file.strip()):
        raise PhysicalRecordError("raw_file must name a file or be null")
    allowed = {"left", "right", "unknown"} if role == "orientation" else {"tip", "absent", "unknown"}
    if value.get("value") not in allowed:
        raise PhysicalRecordError("observation value is not recognized for its role")
    calibration = value.get("calibration")
    board = value.get("board")
    if method == "low_voltage_instrument":
        if not isinstance(calibration, dict) or calibration.get("status") not in {"uncalibrated", "recorded"}:
            raise PhysicalRecordError("a low-voltage observation declares its calibration")
        if board not in BOARDS:
            raise PhysicalRecordError("low-voltage board must be esp32-c6 or teensy")
        if value.get("port_opened") is not False or value.get("flashed") is not False:
            raise PhysicalRecordError("no port is opened and no board is flashed from this record")
    elif calibration is not None or board is not None:
        raise PhysicalRecordError("calibration and board apply to a low-voltage instrument observation")
    if value.get("port_opened") is True or value.get("flashed") is True:
        raise PhysicalRecordError("no port is opened and no board is flashed from this record")
    return value


def _instrument(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PhysicalRecordError("an instrument is an object")
    _identifier(value.get("instrument_id"), "instrument")
    if value.get("role") not in ROLES:
        raise PhysicalRecordError("instrument role is not pulse or orientation")
    if value.get("observation_method") not in METHODS:
        raise PhysicalRecordError("instrument observation method is not recognized")
    board = value.get("board")
    if value.get("observation_method") == "low_voltage_instrument":
        if board not in BOARDS:
            raise PhysicalRecordError("low-voltage board must be esp32-c6 or teensy")
        if value.get("commissioned") is not False:
            raise PhysicalRecordError("a low-voltage instrument is not commissioned by this record")
        if value.get("port_opened") is not False or value.get("flashed") is not False:
            raise PhysicalRecordError("no port is opened and no board is flashed from this record")
    elif board is not None or value.get("port_opened") is True or value.get("flashed") is True:
        raise PhysicalRecordError("no port is opened and no board is flashed from this record")
    return value


def _gap(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PhysicalRecordError("a gap is an object")
    sequence = value.get("sequence")
    if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
        raise PhysicalRecordError("gap sequence is not a positive integer")
    note = value.get("note")
    if not isinstance(note, str) or not note.strip():
        raise PhysicalRecordError("a gap must say what is missing")
    return {
        "sequence": sequence,
        "instrument_id": _identifier(value.get("instrument_id"), "instrument"),
        "note": note.strip(),
    }


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise PhysicalRecordError(f"{label} is not a portable identifier")
    return value


def _evaluate(record: dict[str, Any]) -> dict[str, Any]:
    criterion = record["criterion"]
    if record.get("started") is not True:
        return {
            "criterion": {
                "schema_version": criterion["schema_version"],
                "statement": criterion["statement"],
                "pulse_count": criterion["pulse_count"],
                "orientation_must_agree": criterion["orientation_must_agree"],
            },
            "outcome": "not_run",
            "pulse_tips": 0,
            "disagreements": [],
            "unknown": [],
            "missing": [],
            "reconciled": False,
            "physical_execution_proved": False,
        }
    initial = record.get("initial_orientation")
    orientations = {
        item["sequence"]: item
        for item in record["observations"]
        if item["role"] == "orientation"
    }
    disagreements: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    expected = None
    if initial is None:
        if record.get("closed") is True or any(item["role"] == "pulse" for item in record["observations"]):
            missing.append(
                {"sequence": 0, "instrument_id": "independent-orientation", "reason": "initial orientation"}
            )
    elif initial["quality"] != "recorded" or initial["value"] == "unknown":
        unknown.append({"sequence": 0, "instrument_id": initial["instrument_id"], "reason": "initial orientation"})
    else:
        expected = initial["value"]
    tips = 0
    for pulse in sorted(
        (item for item in record["observations"] if item["role"] == "pulse"),
        key=lambda item: item["sequence"],
    ):
        if pulse["quality"] == "missing" or pulse["value"] == "absent":
            missing.append(
                {"sequence": pulse["sequence"], "instrument_id": pulse["instrument_id"], "reason": "pulse"}
            )
            continue
        if pulse["quality"] == "unknown" or pulse["value"] == "unknown":
            unknown.append(
                {"sequence": pulse["sequence"], "instrument_id": pulse["instrument_id"], "reason": "pulse"}
            )
            continue
        tips += 1
        if not criterion["orientation_must_agree"]:
            continue
        if expected is None:
            unknown.append(
                {"sequence": pulse["sequence"], "instrument_id": pulse["instrument_id"], "reason": "no prior orientation"}
            )
            continue
        expected = _OPPOSITE[expected]
        observed = orientations.get(pulse["sequence"])
        if observed is None or observed["quality"] == "missing":
            missing.append(
                {
                    "sequence": pulse["sequence"],
                    "instrument_id": "independent-orientation",
                    "reason": "orientation for this tip",
                }
            )
        elif observed["quality"] == "unknown" or observed["value"] == "unknown":
            unknown.append(
                {
                    "sequence": pulse["sequence"],
                    "instrument_id": observed["instrument_id"],
                    "reason": "orientation",
                }
            )
        elif observed["value"] != expected:
            disagreements.append(
                {"sequence": pulse["sequence"], "expected": expected, "observed": observed["value"]}
            )
    for gap in record["gaps"]:
        missing.append(
            {"sequence": gap["sequence"], "instrument_id": gap["instrument_id"], "reason": gap["note"]}
        )
    count_matches = tips == criterion["pulse_count"]
    if missing:
        outcome = "observations_incomplete"
    elif unknown and criterion["orientation_must_agree"]:
        outcome = "inconclusive"
    elif disagreements or not count_matches:
        outcome = "criterion_not_satisfied"
    else:
        outcome = "criterion_satisfied"
    restored = [item["sequence"] for item in record["recovery_attempts"] if item["result"] == "restored"]
    last_restored = max(restored) if restored else None
    reconciled = bool(disagreements) and last_restored is not None and all(
        item["sequence"] < last_restored for item in disagreements
    ) and all(item["sequence"] <= last_restored for item in missing if item["sequence"] > 0)
    if any(item["result"] == "failed" for item in record["recovery_attempts"]) and not restored:
        reconciled = False
    return {
        "criterion": {
            "schema_version": criterion["schema_version"],
            "statement": criterion["statement"],
            "pulse_count": criterion["pulse_count"],
            "orientation_must_agree": criterion["orientation_must_agree"],
        },
        "outcome": outcome,
        "pulse_tips": tips,
        "disagreements": disagreements,
        "unknown": unknown,
        "missing": missing,
        "reconciled": reconciled,
        "physical_execution_proved": False,
    }


def _status(record: dict[str, Any], evaluation: dict[str, Any]) -> str:
    if record.get("started") is not True:
        return "not_run"
    if record.get("interrupted") is True:
        return "run_interrupted"
    if record.get("closed") is True:
        outcome = evaluation["outcome"]
        if outcome == "criterion_satisfied":
            return "criterion_satisfied"
        if outcome == "criterion_not_satisfied":
            return "criterion_not_satisfied"
        if outcome == "inconclusive":
            return "inconclusive"
        return "observations_incomplete"
    if evaluation["missing"]:
        return "observations_incomplete"
    if record.get("observations") or record.get("initial_orientation") is not None:
        return "observations_collected"
    return "run_started"


def _lane(record: dict[str, Any], role: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    initial = record.get("initial_orientation")
    if role == "orientation" and initial is not None:
        rows.append(_lane_item(initial, initial_flag=True))
    for item in record["observations"]:
        if item["role"] == role:
            rows.append(_lane_item(item, initial_flag=False))
    return rows


def _lane_item(item: dict[str, Any], *, initial_flag: bool) -> dict[str, Any]:
    return {
        "sequence": item["sequence"],
        "value": item["value"],
        "source": item["source"],
        "method": item["method"],
        "quality": item["quality"],
        "local_timestamp": item["local_timestamp"],
        "instrument_id": item["instrument_id"],
        "initial": initial_flag,
        "raw_file": item.get("raw_file"),
    }


def _source_count(record: dict[str, Any], source: str) -> int:
    count = sum(1 for item in record["observations"] if item["source"] == source)
    initial = record.get("initial_orientation")
    if initial is not None and initial["source"] == source:
        count += 1
    return count
