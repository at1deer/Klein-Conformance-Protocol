"""Synthetic physical-experiment records. None of these observations were measured."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.request import Request, urlopen

import jsonschema
import pytest

from klein.first_contact.physical import (
    PhysicalRecordError,
    add_gap,
    add_initial_orientation,
    add_observation,
    add_recovery,
    assess,
    close_record,
    declare_instrument,
    mark_interrupted,
    new_session,
    not_run_record,
)

SCHEMA = json.loads(Path("schemas/first_contact_physical.schema.json").read_text(encoding="utf-8"))
CRITERION = {
    "schema_version": "klein.first-contact.criterion.v1",
    "statement": "One recorded tip reverses the bucket orientation.",
    "pulse_count": 1,
    "orientation_must_agree": True,
}


def _human(role: str, sequence: int, value: str, instrument: str, method: str = "manual") -> dict:
    return {
        "sequence": sequence,
        "instrument_id": instrument,
        "role": role,
        "method": method,
        "source": "human",
        "local_timestamp": "2026-12-01T16:00:00",
        "raw_file": "notes.txt" if method == "video_annotation" else None,
        "quality": "recorded",
        "value": value,
    }


def _started() -> dict:
    return new_session(
        apparatus_id="tipping-bucket",
        session_id="synthetic-session",
        criterion=CRITERION,
        synthetic=True,
    )


def _satisfied() -> dict:
    record = add_initial_orientation(
        _started(),
        _human("orientation", 0, "left", "independent-orientation"),
    )
    record = add_observation(record, _human("pulse", 1, "tip", "dry-contact"))
    record = add_observation(record, _human("orientation", 1, "right", "independent-orientation"))
    return close_record(record)


def test_a_declared_criterion_can_be_satisfied_without_proving_execution() -> None:
    record = _satisfied()
    report = assess(record)
    jsonschema.validate(record, SCHEMA)
    assert record["status"] == "criterion_satisfied"
    assert report["internally_consistent"] is True
    assert report["verified_physical_execution"] is False
    assert report["physical_execution_proved"] is False
    assert report["hardware_attested"] is False
    assert report["human_observations"] == 3
    assert report["instrument_observations"] == 0
    assert report["evaluation"]["criterion"]["statement"] == CRITERION["statement"]
    assert report["timeline"]["reconciled"] is False


def test_disagreement_stays_visible_when_a_later_recovery_reconciles() -> None:
    record = add_initial_orientation(_started(), _human("orientation", 0, "left", "independent-orientation"))
    record = add_observation(record, _human("pulse", 1, "tip", "dry-contact"))
    record = add_observation(record, _human("orientation", 1, "left", "independent-orientation"))
    record = add_gap(record, {"sequence": 1, "instrument_id": "dry-contact", "note": "contact chatter"})
    open_report = assess(record)
    assert record["status"] == "observations_incomplete"
    assert open_report["timeline"]["disagreements"][0]["expected"] == "right"
    record = add_recovery(
        record,
        {"sequence": 2, "action": "reseat the bucket", "result": "restored", "source": "human"},
    )
    report = assess(record)
    assert report["timeline"]["disagreements"]
    assert report["timeline"]["reconciled"] is True
    assert report["verified_physical_execution"] is False


def test_unknown_orientation_is_inconclusive_and_a_video_note_stays_human() -> None:
    record = add_initial_orientation(
        _started(),
        _human("orientation", 0, "unknown", "independent-orientation"),
    )
    record = add_observation(record, _human("pulse", 1, "tip", "dry-contact"))
    video = _human("orientation", 1, "right", "independent-orientation", method="video_annotation")
    record = add_observation(record, video)
    record = close_record(record)
    report = assess(record)
    assert record["status"] == "inconclusive"
    assert report["human_observations"] == 3
    forged = dict(video)
    forged["source"] = "instrument"
    with pytest.raises(PhysicalRecordError, match="video annotation is a human"):
        add_observation(record, forged)


def test_not_run_interruption_and_attestation_claims_stay_distinct() -> None:
    blank = not_run_record(
        apparatus_id="tipping-bucket",
        session_id="synthetic-blank",
        criterion=CRITERION,
        synthetic=True,
    )
    assert blank["status"] == "not_run"
    assert assess(blank)["evaluation"]["outcome"] == "not_run"
    interrupted = mark_interrupted(_started())
    assert interrupted["status"] == "run_interrupted"
    claimed = dict(_satisfied())
    claimed["hardware_attested"] = True
    with pytest.raises(PhysicalRecordError, match="hardware attestation"):
        assess(claimed)
    claimed["hardware_attested"] = False
    claimed["physical_execution_proved"] = True
    with pytest.raises(PhysicalRecordError, match="physical_execution_proved"):
        assess(claimed)
    claimed["physical_execution_proved"] = False
    claimed["verified_physical_execution"] = True
    with pytest.raises(PhysicalRecordError, match="cannot verify physical execution"):
        assess(claimed)


def test_a_low_voltage_path_records_an_instrument_without_opening_a_port() -> None:
    record = declare_instrument(
        _started(),
        {
            "instrument_id": "esp32-c6",
            "role": "pulse",
            "observation_method": "low_voltage_instrument",
            "board": "esp32-c6",
            "commissioned": False,
            "port_opened": False,
            "flashed": False,
        },
    )
    observation = {
        "sequence": 1,
        "instrument_id": "esp32-c6",
        "role": "pulse",
        "method": "low_voltage_instrument",
        "source": "instrument",
        "local_timestamp": "2026-12-01T16:05:00",
        "raw_file": "esp-pulse.json",
        "calibration": {"status": "uncalibrated", "note": "not calibrated"},
        "quality": "recorded",
        "value": "tip",
        "board": "esp32-c6",
        "port_opened": False,
        "flashed": False,
    }
    record = add_observation(record, observation)
    report = assess(record)
    assert report["instrument_observations"] == 1
    assert report["hardware_attested"] is False
    observation["port_opened"] = True
    with pytest.raises(PhysicalRecordError, match="no port is opened"):
        add_observation(record, observation)


def test_the_laboratory_exports_a_synthetic_record_and_refuses_a_port() -> None:
    from http.server import ThreadingHTTPServer
    from threading import Thread

    from klein.studio.server import StudioHandler

    StudioHandler.experiment = None
    server = ThreadingHTTPServer(("127.0.0.1", 0), StudioHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        with urlopen(f"http://127.0.0.1:{port}/first-contact") as response:
            page = response.read().decode("utf-8")
        assert "Record initial orientation" in page
        assert "no board is flashed" in page
        started = _post(port, "start", {
            "session_id": "synthetic-studio",
            "statement": CRITERION["statement"],
            "pulse_count": 1,
            "orientation_must_agree": True,
            "synthetic": True,
        })
        assert started["record"]["status"] == "run_started"
        assert started["synthetic"] is True
        _post(port, "orientation", {"observation": _human("orientation", 0, "left", "independent-orientation")})
        _post(port, "observation", {"observation": _human("pulse", 1, "tip", "dry-contact")})
        agreed = _post(port, "observation", {"observation": _human("orientation", 1, "right", "independent-orientation")})
        assert agreed["timeline"]["pulse"][0]["source"] == "human"
        assert agreed["timeline"]["orientation"][1]["source"] == "human"
        gapped = _post(port, "gap", {"sequence": 2, "instrument_id": "independent-orientation", "note": "look away"})
        assert gapped["record"]["status"] == "observations_incomplete"
        recovered = _post(port, "recovery", {
            "sequence": 3,
            "action": "look again",
            "result": "restored",
            "source": "human",
        })
        assert recovered["timeline"]["reconciled"] is False
        closed = _post(port, "evaluate", {})
        assert closed["record"]["status"] == "observations_incomplete"
        with urlopen(f"http://127.0.0.1:{port}/api/v1/first-contact/export") as response:
            exported = json.load(response)
            disposition = response.headers.get("Content-Disposition")
        assert disposition == 'attachment; filename="first-contact-record.json"'
        assert exported["record"]["synthetic"] is True
        assert exported["assessment"]["verified_physical_execution"] is False
        refused = _post(port, "instrument", {"instrument": {
            "instrument_id": "teensy",
            "role": "pulse",
            "observation_method": "low_voltage_instrument",
            "board": "teensy",
            "commissioned": False,
            "port_opened": True,
            "flashed": False,
        }})
        assert refused["ok"] is False
        assert "no port" in refused["error"]
    finally:
        StudioHandler.experiment = None
        server.shutdown()


def _post(port: int, action: str, body: dict) -> dict:
    request = Request(
        f"http://127.0.0.1:{port}/api/v1/first-contact/{action}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request) as response:
        return json.load(response)
