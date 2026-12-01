"""Required recovery must try another continuation under the same root action.

The oracle enumerates policies from the contract. It does not import the
planner or the examiner information-set helper.
"""

from __future__ import annotations

import random
from itertools import product
from typing import Any

from klein.transition.examples import _edge, _state
from klein.transition.model import (
    ActionSpec,
    ExaminerInterface,
    GoalCondition,
    Outcome,
    RelapseSpec,
    SearchLimits,
    TransitionContract,
    TransitionSpec,
)
from klein.transition.planner import solve_contract


def _witness(
    *,
    preserve: bool = True,
    fault: bool = False,
    disclose_trace: bool = False,
    relapse: bool = False,
    reserve: int = 1,
    expansions: int = 20_000,
) -> TransitionContract:
    states = [
        _state("gate_l", "gate", "hidden"),
        _state("gate_r", "gate", "hidden"),
        _state("mid_l", "mid", "hidden"),
        _state("mid_r", "mid", "hidden"),
        _state("marked_l", "mark_l", "side_l"),
        _state("marked_r", "mark_r", "side_r"),
        _state("hidden_l", "arrived_l", "hidden"),
        _state("hidden_r", "arrived_r", "hidden"),
        _state("fault_l", "faulted", "hidden"),
        _state("goal_l", "arrived_l", "side_l"),
        _state("goal_r", "arrived_r", "side_r"),
        _state("safe", "safe", "safe"),
    ]
    finish_left = [Outcome(to="hidden_l", observation="arrived_l")]
    if fault:
        finish_left.append(Outcome(to="fault_l", observation="faulted", fault="stuck"))
    actions: list[ActionSpec] = [
        ActionSpec(
            name="enter",
            controller="primary",
            deterministic=True,
            cost={"actuation": 1},
            transitions=[_edge("gate_l", "mid_l", "mid"), _edge("gate_r", "mid_r", "mid")],
        ),
        ActionSpec(
            name="finish",
            controller="primary",
            deterministic=not fault,
            cost={"actuation": 1},
            transitions=[
                TransitionSpec(source="mid_l", outcomes=finish_left),
                _edge("mid_r", "hidden_r", "arrived_r"),
            ],
        ),
        ActionSpec(
            name="fix_left",
            controller="examiner",
            deterministic=True,
            cost={"recovery": 1},
            transitions=[
                _edge("hidden_l", "safe", "safe"),
                _edge("fault_l", "safe", "safe"),
                _edge("goal_l", "safe", "safe"),
            ],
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
        actions.extend(
            [
                ActionSpec(
                    name="mark",
                    controller="primary",
                    deterministic=True,
                    cost={"actuation": 1, "preparation": 1},
                    transitions=[_edge("mid_l", "marked_l", "mark_l"), _edge("mid_r", "marked_r", "mark_r")],
                ),
                ActionSpec(
                    name="separate",
                    controller="primary",
                    deterministic=True,
                    cost={"actuation": 1},
                    transitions=[_edge("marked_l", "goal_l", "arrived_l"), _edge("marked_r", "goal_r", "arrived_r")],
                ),
            ]
        )
    channels = ["examiner_observation", "action_trace"] if disclose_trace else ["examiner_observation"]
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="shared-root-recovery",
        profile="klein.profile.discrete.v1",
        states=states,
        actions=actions,
        initial=["gate_l", "gate_r"],
        goals=[GoalCondition(id="arrived", states=["hidden_l", "hidden_r", "fault_l", "goal_l", "goal_r"])],
        protected_distinctions=[["hidden_l", "hidden_r"], ["goal_l", "goal_r"], ["fault_l", "hidden_r"]],
        protection_stage="corrected",
        examiner=ExaminerInterface(
            examiner_id="independent-examiner",
            actions=["fix_left", "fix_right"],
            goal_states=["safe"],
            regions=["assembly"],
            credentials=["examiner-key"],
            observable_symbols=["hidden", "side_l", "side_r", "safe"],
            budget={"recovery": reserve},
            deadline=3,
            disclosed_channels=channels,  # type: ignore[arg-type]
        ),
        relapse=RelapseSpec(enabled=relapse, transitions={"safe": "goal_l"} if relapse else {}),
        deadline=5,
        budget={"actuation": 6, "preparation": 2},
        recovery_requirement="required",
        fault_families=["stuck"] if fault else [],
        search_limits=SearchLimits(max_expansions=expansions),
        notes="Every complete primary policy starts with enter. finish defeats the examiner.",
    )


def _step(contract: TransitionContract, belief: frozenset[str], action: ActionSpec) -> dict[str, frozenset[str]] | None:
    groups: dict[str, set[str]] = {}
    for state in belief:
        edge = next((item for item in action.transitions if item.source == state), None)
        if edge is None:
            return None
        for outcome in edge.outcomes:
            groups.setdefault(outcome.observation, set()).add(outcome.to)
    return {key: frozenset(value) for key, value in groups.items()}


def _policies(contract: TransitionContract, belief: frozenset[str], depth: int) -> list[dict[str, Any]]:
    goals = {state for goal in contract.goals for state in goal.states}
    if belief and all(state in goals for state in belief):
        return [{"terminal": True, "belief": belief}]
    if depth == 0:
        return []
    found: list[dict[str, Any]] = []
    primary = [action for action in contract.actions if action.controller == "primary"]
    for action in sorted(primary, key=lambda item: (sum(item.cost.values()), item.name)):
        groups = _step(contract, belief, action)
        if groups is None:
            continue
        options = [_policies(contract, group, depth - 1) for group in groups.values()]
        if any(not item for item in options):
            continue
        for combo in product(*options):
            found.append({"action": action.name, "branches": dict(zip(groups, combo, strict=True))})
    return found


def _terminals(policy: dict[str, Any], trace: tuple[str, ...] = ()) -> list[tuple[str, tuple[str, ...]]]:
    if policy.get("terminal"):
        return [(state, trace) for state in policy["belief"]]
    leaves: list[tuple[str, tuple[str, ...]]] = []
    for child in policy["branches"].values():
        leaves.extend(_terminals(child, trace + (policy["action"],)))
    return leaves


def _label(contract: TransitionContract, state_id: str, trace: tuple[str, ...]) -> tuple[str, ...]:
    state = contract.state_map()[state_id]
    labels: list[str] = []
    assert contract.examiner is not None
    for channel in contract.examiner.disclosed_channels:
        if channel == "examiner_observation":
            labels.append(state.examiner_observation)
        elif channel == "controller_observation":
            labels.append(state.controller_observation)
        elif channel == "action_trace":
            labels.append("/".join(trace) if trace else "-")
    return tuple(labels)


def _covers(contract: TransitionContract, group: set[str]) -> bool:
    goals = set(contract.examiner.goal_states) if contract.examiner is not None else set()
    for action in contract.actions:
        if action.controller != "examiner":
            continue
        if all(
            any(outcome.to in goals for outcome in edge.outcomes)
            for state in group
            for edge in action.transitions
            if edge.source == state
        ) and all(any(edge.source == state for edge in action.transitions) for state in group):
            return True
    return False


def _admissible(contract: TransitionContract, policy: dict[str, Any]) -> bool:
    grouped: dict[tuple[str, ...], set[str]] = {}
    for state, trace in _terminals(policy):
        grouped.setdefault(_label(contract, state, trace), set()).add(state)
    if not grouped or not all(_covers(contract, group) for group in grouped.values()):
        return False
    if not contract.relapse.enabled:
        return True
    reserve = contract.examiner.budget.get("recovery", 0) if contract.examiner is not None else 0
    if reserve < 2:
        return False
    relapsed = {contract.relapse.transitions.get("safe", "safe")}
    return _covers(contract, relapsed)


def _oracle(contract: TransitionContract) -> list[dict[str, Any]]:
    return [policy for policy in _policies(contract, frozenset(contract.initial), contract.deadline) if _admissible(contract, policy)]


def _node_actions(policy: Any) -> list[str]:
    if policy is None or policy.terminal or policy.action is None:
        return []
    nested = [_node_actions(child) for child in policy.branches.values()]
    return [policy.action, *(action for branch in nested for action in branch)]


def test_a_shared_root_still_has_an_admissible_continuation() -> None:
    contract = _witness()
    admissible = _oracle(contract)
    assert admissible
    assert all(policy["action"] == "enter" for policy in admissible)
    assert any(policy["branches"]["mid"]["action"] == "mark" for policy in admissible)
    assert not any(policy["branches"]["mid"]["action"] == "finish" for policy in admissible)
    result = solve_contract(contract)
    assert result.status == "feasible"
    assert result.certificate.search_complete is True
    assert result.certificate.termination_reason == "found"
    assert result.certificate.infeasibility_independently_proved is False
    actions = _node_actions(result.certificate.policy)
    assert actions[0] == "enter"
    assert "mark" in actions
    assert "separate" in actions
    assert "finish" not in actions


def test_an_exhausted_shared_root_is_not_an_interrupted_search() -> None:
    exhausted = solve_contract(_witness(preserve=False))
    interrupted = solve_contract(_witness(expansions=2))
    assert exhausted.status == "ambiguous"
    assert exhausted.certificate.search_complete is True
    assert exhausted.certificate.policy is not None
    assert exhausted.certificate.policy.action == "enter"
    assert interrupted.status == "resource_limit"
    assert interrupted.certificate.search_complete is False
    assert interrupted.certificate.termination_reason == "expansion_limit"
    assert interrupted.status != exhausted.status


def test_randomized_shared_root_cases_match_the_oracle() -> None:
    for seed in range(12):
        rng = random.Random(seed)
        preserve = rng.choice((True, False))
        fault = rng.choice((True, False))
        disclose = rng.choice((True, False))
        relapse = rng.choice((True, False))
        reserve = 2 if relapse and rng.choice((True, False)) else 1
        contract = _witness(
            preserve=preserve,
            fault=fault,
            disclose_trace=disclose,
            relapse=relapse,
            reserve=reserve,
        )
        admissible = _oracle(contract)
        result = solve_contract(contract)
        assert result.certificate.infeasibility_independently_proved is False
        assert result.certificate.physical_execution_proved is False
        if admissible:
            assert result.status == "feasible", seed
            assert result.certificate.search_complete is True
            actions = _node_actions(result.certificate.policy)
            assert actions[0] == "enter"
            assert "mark" in actions
            if relapse:
                assert result.certificate.second_recovery_status == "feasible"
        else:
            assert result.status != "feasible", seed
            assert result.certificate.search_complete is True
            if result.certificate.policy is not None:
                assert result.certificate.policy.action == "enter"
