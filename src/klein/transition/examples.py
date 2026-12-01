"""Reusable finite contracts. These are planning models, not device proofs."""

from __future__ import annotations

from klein.transition.model import (
    ActionSpec,
    ExaminerInterface,
    GoalCondition,
    Outcome,
    RelapseSpec,
    StateSpec,
    TransitionContract,
    TransitionSpec,
    Variable,
)


def _state(
    state_id: str,
    observation: str,
    examiner: str | None = None,
    tags: list[str] | None = None,
    values: dict[str, str | int | bool] | None = None,
) -> StateSpec:
    return StateSpec(
        id=state_id,
        values=values or {},
        tags=tags or [],
        controller_observation=observation,
        examiner_observation=examiner or observation,
    )


def _edge(source: str, dest: str, observation: str, fault: str | None = None) -> TransitionSpec:
    return TransitionSpec(source=source, outcomes=[Outcome(to=dest, observation=observation, fault=fault)])


def recovery_contract(*, separate: bool, reserve: int) -> TransitionContract:
    """Primary success with an examiner who may or may not be able to tell the sides apart."""

    if separate:
        states = [
            _state("ready_l", "sealed", "hidden"),
            _state("ready_r", "sealed", "hidden"),
            _state("marked_l", "mark_l", "side_l", tags=["marked"]),
            _state("marked_r", "mark_r", "side_r", tags=["marked"]),
            _state("goal_l", "arrived_l", "side_l"),
            _state("goal_r", "arrived_r", "side_r"),
            _state("safe", "safe", "safe"),
        ]
        primary = [
            ActionSpec(
                name="mark",
                controller="primary",
                deterministic=True,
                cost={"preparation": 1, "actuation": 0},
                transitions=[_edge("ready_l", "marked_l", "mark_l"), _edge("ready_r", "marked_r", "mark_r")],
            ),
            ActionSpec(
                name="finish",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1, "preparation": 0},
                transitions=[_edge("marked_l", "goal_l", "arrived_l"), _edge("marked_r", "goal_r", "arrived_r")],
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
        primary = [
            ActionSpec(
                name="finish",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1, "preparation": 0},
                transitions=[_edge("ready_l", "goal_l", "arrived"), _edge("ready_r", "goal_r", "arrived")],
            )
        ]
    primary.extend(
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
        profile="klein.profile.discrete.v1",
        states=states,
        actions=primary,
        initial=["ready_l", "ready_r"],
        goals=[GoalCondition(id="arrived", states=["goal_l", "goal_r"])],
        protected_distinctions=[["goal_l", "goal_r"]],
        protection_stage="corrected",
        examiner=ExaminerInterface(
            examiner_id="independent-examiner",
            actions=["fix_left", "fix_right"],
            goal_states=["safe"],
            regions=["assembly"],
            credentials=["examiner-key"],
            observable_symbols=["hidden", "side_l", "side_r", "safe"],
            budget={"recovery": reserve},
            deadline=2,
            post_success_actions=["fix_left", "fix_right"],
        ),
        relapse=RelapseSpec(enabled=True, transitions={"safe": "goal_l"}),
        deadline=3,
        budget={"actuation": 2, "preparation": 2},
        preparation_cost={"preparation": 1 if separate else 0, "actuation": 0},
        recovery_requirement="report_only",
        notes="Preparation cost is charged before the controller runs. It is not folded into initialization.",
    )


def conventional_probe() -> TransitionContract:
    """External sensing of every uncertain start, with no substrate preparation."""

    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="conventional-probe",
        profile="klein.profile.discrete.v1",
        variables=[Variable(name="token", kind="enum", domain=["left", "right", "done"])],
        states=[
            _state("left", "left", values={"token": "left"}),
            _state("right", "right", values={"token": "right"}),
            _state("done_l", "done", values={"token": "done"}),
            _state("done_r", "done", values={"token": "done"}),
        ],
        actions=[
            ActionSpec(
                name="probe",
                controller="primary",
                deterministic=True,
                cost={"sensing": 2, "actuation": 0},
                transitions=[_edge("left", "left", "left"), _edge("right", "right", "right")],
            ),
            ActionSpec(
                name="act_left",
                controller="primary",
                deterministic=True,
                cost={"sensing": 0, "actuation": 1},
                transitions=[_edge("left", "done_l", "done")],
            ),
            ActionSpec(
                name="act_right",
                controller="primary",
                deterministic=True,
                cost={"sensing": 0, "actuation": 1},
                transitions=[_edge("right", "done_r", "done")],
            ),
        ],
        initial=["left", "right"],
        goals=[GoalCondition(id="done", states=["done_l", "done_r"])],
        deadline=3,
        budget={"sensing": 2, "actuation": 1},
        preparation_cost={"sensing": 0, "actuation": 0},
        recovery_requirement="not_required",
        notes="Conventional external probe. Sensing cost is declared on the probe action.",
    )


def line_modules() -> TransitionContract:
    """Three mechanical modules: unlock, slide, lock. A jam is a declared fault."""

    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="line-modules",
        profile="klein.profile.mechanical.v1",
        variables=[
            Variable(name="place", kind="enum", domain=["home", "end"]),
            Variable(name="locked", kind="bool"),
        ],
        states=[
            _state("locked_home", "locked_home", values={"place": "home", "locked": True}),
            _state("free_home", "free_home", values={"place": "home", "locked": False}),
            _state("free_end", "free_end", values={"place": "end", "locked": False}),
            _state("locked_end", "locked_end", values={"place": "end", "locked": True}),
        ],
        actions=[
            ActionSpec(
                name="unlock",
                controller="primary",
                deterministic=True,
                safe_to_retry=True,
                idempotent=True,
                cost={"actuation": 1},
                transitions=[_edge("locked_home", "free_home", "free_home")],
            ),
            ActionSpec(
                name="slide",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("free_home", "free_end", "free_end")],
            ),
            ActionSpec(
                name="lock",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("free_end", "locked_end", "locked_end")],
            ),
        ],
        initial=["locked_home"],
        goals=[GoalCondition(id="assembled", states=["locked_end"])],
        deadline=4,
        budget={"actuation": 3},
        partial_observability=False,
        recovery_requirement="not_required",
        notes="Finite rail of modules. Connectivity changes only through declared unlock, slide, and lock actions.",
    )
