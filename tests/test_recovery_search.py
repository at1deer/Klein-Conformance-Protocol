"""Mandatory recovery must not stop at the first primary success.

The oracle below enumerates primary policies from the contract itself. It does
not import the planner or the examiner information-set helper.
"""

from __future__ import annotations

from itertools import product
from typing import Any

from klein.transition.examples import _edge, _state
from klein.transition.model import (
    ActionSpec,
    ExaminerInterface,
    GoalCondition,
    SearchLimits,
    TransitionContract,
)
from klein.transition.planner import solve_contract


def _contract(*, preserve: bool, expansions: int = 20_000) -> TransitionContract:
    states = [
        _state("ready_l", "sealed", "hidden"),
        _state("ready_r", "sealed", "hidden"),
        _state("marked_l", "mark_l", "side_l"),
        _state("marked_r", "mark_r", "side_r"),
        _state("hidden_l", "arrived_l", "hidden"),
        _state("hidden_r", "arrived_r", "hidden"),
        _state("goal_l", "arrived_l", "side_l"),
        _state("goal_r", "arrived_r", "side_r"),
        _state("safe", "safe", "safe"),
    ]
    actions = [
        ActionSpec(
            name="finish",
            controller="primary",
            deterministic=True,
            cost={"actuation": 1},
            transitions=[_edge("ready_l", "hidden_l", "arrived_l"), _edge("ready_r", "hidden_r", "arrived_r")],
        ),
        ActionSpec(
            name="fix_left",
            controller="examiner",
            deterministic=True,
            cost={"recovery": 1},
            transitions=[_edge("hidden_l", "safe", "safe"), _edge("goal_l", "safe", "safe")],
        ),
        ActionSpec(
            name="fix_right",
            controller="examiner",
            deterministic=True,
            cost={"recovery": 1},
            transitions=[_edge("hidden_r", "safe", "safe"), _edge("goal_r", "safe", "safe")],
        ),
    ]
    if preserve:
        actions.insert(
            1,
            ActionSpec(
                name="mark",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1, "preparation": 1},
                transitions=[_edge("ready_l", "marked_l", "mark_l"), _edge("ready_r", "marked_r", "mark_r")],
            ),
        )
        actions.append(
            ActionSpec(
                name="separate",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("marked_l", "goal_l", "arrived_l"), _edge("marked_r", "goal_r", "arrived_r")],
            )
        )
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="recovery-search",
        profile="klein.profile.discrete.v1",
        states=states,
        actions=actions,
        initial=["ready_l", "ready_r"],
        goals=[GoalCondition(id="arrived", states=["hidden_l", "hidden_r", "goal_l", "goal_r"])],
        protected_distinctions=[["hidden_l", "hidden_r"], ["goal_l", "goal_r"]],
        protection_stage="corrected",
        examiner=ExaminerInterface(
            examiner_id="independent-examiner",
            actions=["fix_left", "fix_right"],
            goal_states=["safe"],
            regions=["assembly"],
            credentials=["examiner-key"],
            observable_symbols=["hidden", "side_l", "side_r", "safe"],
            budget={"recovery": 1},
            deadline=2,
        ),
        deadline=3,
        budget={"actuation": 3, "preparation": 2},
        recovery_requirement="required",
        search_limits=SearchLimits(max_expansions=expansions),
        notes="The cheap finish reaches both goals under one examiner observation.",
    )


def _oracle(contract: TransitionContract) -> list[dict[str, Any]]:
    states = {state.id: state for state in contract.states}
    goals = {state for goal in contract.goals for state in goal.states}
    primary = [action for action in contract.actions if action.controller == "primary"]
    examiner = [action for action in contract.actions if action.controller == "examiner"]

    def step(belief: frozenset[str], action: ActionSpec) -> dict[str, frozenset[str]] | None:
        groups: dict[str, set[str]] = {}
        for state in belief:
            edge = next((item for item in action.transitions if item.source == state), None)
            if edge is None:
                return None
            for outcome in edge.outcomes:
                groups.setdefault(outcome.observation, set()).add(outcome.to)
        return {key: frozenset(value) for key, value in groups.items()}

    def policies(belief: frozenset[str], depth: int) -> list[dict[str, Any]]:
        if belief and all(state in goals for state in belief):
            return [{"terminal": True, "belief": belief}]
        if depth == 0:
            return []
        found: list[dict[str, Any]] = []
        for action in primary:
            groups = step(belief, action)
            if groups is None:
                continue
            options = [policies(group, depth - 1) for group in groups.values()]
            if any(not item for item in options):
                continue
            keys = list(groups)
            for combo in product(*options):
                found.append({"action": action.name, "branches": dict(zip(keys, combo, strict=True))})
        return found

    def terminals(policy: dict[str, Any]) -> list[str]:
        if policy.get("terminal"):
            return list(policy["belief"])
        leaves: list[str] = []
        for child in policy["branches"].values():
            leaves.extend(terminals(child))
        return leaves

    def covers(action: ActionSpec, group: set[str]) -> bool:
        for state in group:
            edge = next((item for item in action.transitions if item.source == state), None)
            if edge is None or any(outcome.to not in {"safe"} for outcome in edge.outcomes):
                return False
        return True

    admissible: list[dict[str, Any]] = []
    for policy in policies(frozenset(contract.initial), contract.deadline):
        leaves = terminals(policy)
        grouped: dict[str, set[str]] = {}
        for state in leaves:
            grouped.setdefault(states[state].examiner_observation, set()).add(state)
        if grouped and all(any(covers(action, group) for action in examiner) for group in grouped.values()):
            admissible.append(policy)
    return admissible


def test_required_recovery_skips_the_first_primary_success() -> None:
    contract = _contract(preserve=True)
    admissible = _oracle(contract)
    roots = {policy["action"] for policy in admissible}
    assert "finish" not in roots
    assert "mark" in roots
    result = solve_contract(contract)
    assert result.status == "feasible"
    assert result.certificate.policy is not None
    assert result.certificate.policy.action == "mark"
    assert result.certificate.examiner_status == "feasible"
    assert result.certificate.infeasibility_independently_proved is False
    assert result.certificate.physical_execution_proved is False


def test_a_primary_success_without_recovery_is_not_called_infeasible() -> None:
    contract = _contract(preserve=False)
    assert _oracle(contract) == []
    result = solve_contract(contract)
    assert result.status != "infeasible"
    assert result.status == "ambiguous"
    assert result.certificate.search_complete is True
    assert result.certificate.policy is not None
    assert result.certificate.policy.action == "finish"


def test_a_search_limit_stays_inconclusive() -> None:
    result = solve_contract(_contract(preserve=True, expansions=1))
    assert result.status == "resource_limit"
    assert result.certificate.infeasibility_independently_proved is False
