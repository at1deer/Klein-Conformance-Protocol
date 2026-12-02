"""Laboratory contracts stay declared models and remain executable."""

from __future__ import annotations

from pathlib import Path

from klein.platform.api import execute
from klein.profiles.laboratory import (
    concatenate,
    dead_electrode,
    locked_transfer,
    occupied_pair,
    uncertain_observation,
)
from klein.profiles.reference import discrete_implementation
from klein.transition.compiler import compile_executable
from klein.transition.planner import solve_contract


def _actions(contract: object) -> set[str]:
    return {action.name for action in contract.actions}  # type: ignore[attr-defined]


def test_dead_electrode_uses_the_bypass_and_executes(tmp_path: Path) -> None:
    contract = dead_electrode()
    solved = solve_contract(contract)
    assert solved.status == "feasible"
    assert contract.physical_execution_proved is False
    edges = [
        (edge.source, outcome.to)
        for action in contract.actions
        if action.name == "move"
        for edge in action.transitions
        for outcome in edge.outcomes
    ]
    assert ("c0", "c1") not in edges
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, solved.certificate, implementation)
    ran = execute(contract, executable, tmp_path, backend="inprocess", true_initial="h-c0", operator_ack=True)
    assert ran["ok"] is True
    assert ran["evidence"]["physical_execution_proved"] is False


def test_uncertain_reading_has_a_second_declared_sense() -> None:
    contract = uncertain_observation()
    solved = solve_contract(contract)
    assert solved.status == "feasible"
    assert solved.certificate.policy is not None
    assert "uncertain" in solved.certificate.policy.branches
    assert solved.certificate.policy.branches["uncertain"].action == "sense"


def test_occupied_pair_has_no_shared_cell_and_the_lock_must_open() -> None:
    occupied = occupied_pair()
    assert solve_contract(occupied).status == "feasible"
    assert all("-" in state.id and state.id.split("-")[0][-1] != state.id.split("-")[1][-1] for state in occupied.states)
    locked = locked_transfer()
    solved = solve_contract(locked)
    assert solved.status == "feasible"
    assert solved.certificate.policy is not None
    assert solved.certificate.policy.action == "unlock"
    transfer_sources = [
        edge.source
        for action in locked.actions
        if action.name == "transfer"
        for edge in action.transitions
    ]
    assert transfer_sources == ["open"]


def test_concatenated_laboratories_remain_a_planning_model() -> None:
    composed = concatenate(locked_transfer(), occupied_pair())
    solved = solve_contract(composed)
    assert solved.status == "feasible"
    assert composed.profile == "klein.profile.composed.v1"
    assert composed.physical_execution_proved is False
    assert "handoff" in _actions(composed)
    assert "Composition only sequences declared models" in composed.notes
