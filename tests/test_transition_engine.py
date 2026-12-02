"""Independent checks for the general transition-contract engine."""

from __future__ import annotations

from klein.transition.checker import replay_certificate
from klein.transition.model import (
    ActionSpec,
    ExaminerInterface,
    GoalCondition,
    Outcome,
    RelapseSpec,
    SearchLimits,
    StateSpec,
    TransitionContract,
    TransitionSpec,
)
from klein.transition.planner import solve_contract


def _state(state_id: str, observation: str, examiner: str | None = None) -> StateSpec:
    return StateSpec(
        id=state_id,
        values={},
        controller_observation=observation,
        examiner_observation=examiner or observation,
    )


def _edge(source: str, dest: str, observation: str, fault: str | None = None, disables: list[str] | None = None) -> TransitionSpec:
    return TransitionSpec(
        source=source,
        outcomes=[Outcome(to=dest, observation=observation, fault=fault, disables=disables or [])],
    )


def test_observation_conditioned_policy_replays() -> None:
    contract = TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="sense-then-act",
        profile="klein.profile.reference.v1",
        states=[
            _state("full", "full_obs", "full_side"),
            _state("empty", "empty_obs", "empty_side"),
            _state("shipped", "done", "full_side"),
            _state("cleared", "done", "empty_side"),
        ],
        actions=[
            ActionSpec(
                name="sense",
                controller="primary",
                deterministic=True,
                cost={"sensing": 1},
                transitions=[_edge("full", "full", "full_obs"), _edge("empty", "empty", "empty_obs")],
            ),
            ActionSpec(
                name="ship",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("full", "shipped", "done")],
            ),
            ActionSpec(
                name="clear",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("empty", "cleared", "done")],
            ),
        ],
        initial=["full", "empty"],
        goals=[GoalCondition(id="finished", states=["shipped", "cleared"])],
        deadline=3,
        budget={"sensing": 1, "actuation": 1},
        partial_observability=True,
        recovery_requirement="not_required",
    )
    result = solve_contract(contract)
    assert result.certificate.status == "feasible"
    assert result.certificate.optimality == "feasible_not_optimal"
    assert result.certificate.policy is not None
    assert result.certificate.policy.action == "sense"
    assert replay_certificate(contract, result.certificate).ok


def test_slip_fault_budget_is_exact_and_limits_are_inconclusive() -> None:
    def contract(actuation: int, expansions: int) -> TransitionContract:
        return TransitionContract(
            schema_version="klein.transition.contract.v1",
            jurisdiction="PLANNING_MODEL",
            physical_execution_proved=False,
            contract_id="slip",
            profile="klein.profile.reference.v1",
            states=[
                _state("loaded", "loaded"),
                _state("slipped", "slipped"),
                _state("shipped", "done"),
            ],
            actions=[
                ActionSpec(
                    name="ship",
                    controller="primary",
                    deterministic=False,
                    cost={"actuation": 1},
                    transitions=[
                        TransitionSpec(
                            source="loaded",
                            outcomes=[
                                Outcome(to="shipped", observation="done"),
                                Outcome(to="slipped", observation="slipped", fault="slip"),
                            ],
                        ),
                        _edge("slipped", "shipped", "done"),
                    ],
                )
            ],
            initial=["loaded"],
            goals=[GoalCondition(id="done", states=["shipped"])],
            deadline=4,
            budget={"actuation": actuation},
            fault_families=["slip"],
            partial_observability=False,
            recovery_requirement="not_required",
            search_limits=SearchLimits(max_beliefs=50, max_expansions=expansions, max_milliseconds=2000),
        )

    feasible = solve_contract(contract(2, 100))
    assert feasible.certificate.status == "feasible"
    assert feasible.certificate.search_complete
    assert replay_certificate(contract(2, 100), feasible.certificate).ok
    blocked = solve_contract(contract(1, 100))
    assert blocked.certificate.status == "infeasible"
    assert blocked.certificate.search_complete
    assert replay_certificate(contract(1, 100), blocked.certificate).reason == "infeasibility_not_independently_proved"
    limited = solve_contract(contract(2, 1))
    assert limited.certificate.status == "resource_limit"
    assert limited.certificate.termination_reason == "expansion_limit"
    assert not limited.certificate.search_complete
    assert replay_certificate(contract(2, 1), limited.certificate).reason == "inconclusive"


def test_recovery_is_ambiguous_until_preparation_separates_the_examiner_view() -> None:
    ambiguous = solve_contract(_recovery_contract(separate=False, reserve=1))
    assert ambiguous.certificate.status == "ambiguous"
    assert ambiguous.certificate.examiner_status == "ambiguous"
    assert ambiguous.certificate.protection_status == "violated"
    assert replay_certificate(_recovery_contract(separate=False, reserve=1), ambiguous.certificate).ok

    corrected = _recovery_contract(separate=True, reserve=1)
    restored = solve_contract(corrected)
    assert restored.certificate.status == "feasible"
    assert restored.certificate.examiner_status == "feasible"
    assert restored.certificate.second_recovery_status == "infeasible"
    assert restored.certificate.reserve.depleted == ["recovery"]
    assert replay_certificate(corrected, restored.certificate).ok

    repeated = solve_contract(_recovery_contract(separate=True, reserve=2))
    assert repeated.certificate.second_recovery_status == "feasible"
    assert replay_certificate(_recovery_contract(separate=True, reserve=2), repeated.certificate).ok


def test_tampered_policy_and_digest_are_rejected() -> None:
    contract = _recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    forged = certificate.model_copy(update={"contract_digest": "sha256:" + ("ab" * 32)})
    assert replay_certificate(contract, forged).reason == "digest_mismatch"
    assert certificate.policy is not None
    swapped = certificate.policy.model_copy(update={"action": "fix_left"})
    forged_policy = certificate.model_copy(update={"policy": swapped})
    assert not replay_certificate(contract, forged_policy).ok


def test_stateful_action_disables_its_future_use() -> None:
    contract = TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="one-shot",
        profile="klein.profile.reference.v1",
        states=[_state("armed", "armed"), _state("spent", "spent"), _state("done", "done")],
        actions=[
            ActionSpec(
                name="fire",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("armed", "spent", "spent", disables=["fire"])],
            ),
            ActionSpec(
                name="close",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("spent", "done", "done")],
            ),
        ],
        initial=["armed"],
        goals=[GoalCondition(id="closed", states=["done"])],
        deadline=3,
        budget={"actuation": 2},
        partial_observability=False,
        recovery_requirement="not_required",
    )
    result = solve_contract(contract)
    assert result.certificate.status == "feasible"
    assert replay_certificate(contract, result.certificate).ok


def _recovery_contract(*, separate: bool, reserve: int) -> TransitionContract:
    if separate:
        states = [
            _state("ready_l", "sealed", "hidden"),
            _state("ready_r", "sealed", "hidden"),
            _state("marked_l", "mark_l", "side_l"),
            _state("marked_r", "mark_r", "side_r"),
            _state("goal_l", "arrived_l", "side_l"),
            _state("goal_r", "arrived_r", "side_r"),
            _state("safe", "safe", "safe"),
        ]
        actions = [
            ActionSpec(
                name="mark",
                controller="primary",
                deterministic=True,
                cost={"preparation": 1},
                transitions=[
                    _edge("ready_l", "marked_l", "mark_l"),
                    _edge("ready_r", "marked_r", "mark_r"),
                ],
            ),
            ActionSpec(
                name="finish",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[
                    _edge("marked_l", "goal_l", "arrived_l"),
                    _edge("marked_r", "goal_r", "arrived_r"),
                ],
            ),
        ]
    else:
        states = [
            _state("ready_l", "sealed", "hidden"),
            _state("ready_r", "sealed", "hidden"),
            _state("goal_l", "arrived", "hidden"),
            _state("goal_r", "arrived", "hidden"),
            _state("safe", "safe", "safe"),
        ]
        actions = [
            ActionSpec(
                name="finish",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1, "preparation": 0},
                transitions=[
                    _edge("ready_l", "goal_l", "arrived"),
                    _edge("ready_r", "goal_r", "arrived"),
                ],
            )
        ]
    actions.extend(
        [
            ActionSpec(
                name="fix_left",
                controller="examiner",
                deterministic=True,
                cost={"recovery": 1},
                transitions=[_edge("goal_l", "safe", "safe")],
            ),
            ActionSpec(
                name="fix_right",
                controller="examiner",
                deterministic=True,
                cost={"recovery": 1},
                transitions=[_edge("goal_r", "safe", "safe")],
            ),
        ]
    )
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="recovery-separated" if separate else "recovery-ambiguous",
        profile="klein.profile.reference.v1",
        states=states,
        actions=actions,
        initial=["ready_l", "ready_r"],
        goals=[GoalCondition(id="arrived", states=["goal_l", "goal_r"])],
        protected_distinctions=[["goal_l", "goal_r"]],
        protection_stage="corrected",
        examiner=ExaminerInterface(
            examiner_id="examiner-1",
            actions=["fix_left", "fix_right"],
            goal_states=["safe"],
            observable_symbols=["hidden", "side_l", "side_r", "safe"],
            budget={"recovery": reserve},
            deadline=2,
            post_success_actions=["fix_left", "fix_right"],
            regions=["assembly"],
            credentials=["examiner-key"],
        ),
        relapse=RelapseSpec(enabled=True, transitions={"safe": "goal_l"}),
        deadline=3,
        budget={"actuation": 2, "preparation": 1},
        preparation_cost={"preparation": 0, "actuation": 0},
        recovery_requirement="report_only",
    )
