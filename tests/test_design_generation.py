"""Admissible edits have to discover repeated recovery without being told the answer."""

from __future__ import annotations

from klein.ai.generate import generate_design
from klein.transition.examples import recovery_contract


def test_edits_discover_repeated_recovery_from_a_deficient_substrate() -> None:
    seed = recovery_contract(separate=False, reserve=1)
    report = generate_design(seed)
    assert report["ok"] is True
    assert report["physical_execution_proved"] is False
    assert report["attempts"][0]["second_recovery_status"] != "feasible"
    assert any(attempt["second_recovery_status"] != "feasible" for attempt in report["attempts"][:-1])
    selected = report["selected"]
    assert selected["second_recovery_status"] == "feasible"
    assert selected["edits"]
    contract = report["contract"]
    goals = {state["id"]: state["examiner_observation"] for state in contract["states"]}
    assert goals["goal_l"] != goals["goal_r"]
    assert contract["examiner"]["budget"]["recovery"] > 1
    assert "recovery-separated" not in selected["edits"]
