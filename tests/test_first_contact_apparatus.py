"""The First Contact apparatus is prepared and unscored."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from klein.first_contact.importer import ImportError, load_jsonl, validate_records
from klein.first_contact.verify import main, verify


def test_the_blank_apparatus_has_no_result() -> None:
    report = verify(Path("examples/first_contact"))
    assert report["ok"] is True
    assert report["result"] == "not_run"
    assert report["physical_execution_proved"] is False
    assert report["roles_distinct"] is True
    assert report["mechanism"] != report["pulse_instrument"]
    assert set(report["experiments"]) == {"fc-1", "fc-2", "fc-3", "fc-4", "fc-5"}
    assert report["experiments"]["fc-1"]["controller_connected"] is False
    assert main(["examples/first_contact"]) == 0


def test_a_claimed_result_or_a_connected_controller_is_rejected(tmp_path: Path) -> None:
    blank = json.loads(Path("examples/first_contact/fc-1.jsonl").read_text(encoding="utf-8"))
    claimed = dict(blank)
    claimed["result"] = "passed"
    path = tmp_path / "claimed.jsonl"
    path.write_text(json.dumps(claimed) + "\n", encoding="utf-8")
    with pytest.raises(ImportError, match="experimental result"):
        validate_records(load_jsonl(path), name="fc-1")
    connected = dict(blank)
    connected["controller_connected"] = True
    path.write_text(json.dumps(connected) + "\n", encoding="utf-8")
    with pytest.raises(ImportError, match="disconnected"):
        validate_records(load_jsonl(path), name="fc-1")
    proved = dict(blank)
    proved["physical_execution_proved"] = True
    path.write_text(json.dumps(proved) + "\n", encoding="utf-8")
    with pytest.raises(ImportError, match="physical_execution_proved"):
        validate_records(load_jsonl(path), name="fc-1")
