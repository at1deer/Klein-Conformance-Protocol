"""The grand demonstration is a simulation that discovers recovery by search."""

from __future__ import annotations

from pathlib import Path

from klein.demo.grand import grand_demonstration


def test_the_demonstration_finds_recovery_and_stays_a_simulation(tmp_path: Path) -> None:
    report = grand_demonstration(tmp_path)
    assert report["ok"] is True
    assert report["simulation"] is True
    assert report["physical_execution_proved"] is False
    assert report["authorized"] is False
    assert report["edits"]
    assert report["rejected_before_selection"] is True
    assert report["recovery_executed"] is True
    assert "recovery-separated" not in " ".join(report["edits"])
