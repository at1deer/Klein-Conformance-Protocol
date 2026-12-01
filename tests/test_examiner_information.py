"""The examiner's transcript is the only history it may use."""

from __future__ import annotations

from klein.examiner.decide import decide
from klein.transition.checker import replay_certificate
from klein.transition.dynamics import World, apply_action, initial_worlds
from klein.transition.model import (
    ActionSpec,
    DisclosedChannel,
    ExaminerCase,
    ExaminerInterface,
    GoalCondition,
    Outcome,
    PolicyNode,
    RecoveryRequirement,
    RelapseSpec,
    StateSpec,
    TransitionContract,
    TransitionSpec,
)
from klein.transition.planner import solve_contract


def _state(state_id: str, observation: str, examiner: str) -> StateSpec:
    return StateSpec(
        id=state_id,
        values={},
        controller_observation=observation,
        examiner_observation=examiner,
    )


def _edge(source: str, dest: str, observation: str) -> TransitionSpec:
    return TransitionSpec(source=source, outcomes=[Outcome(to=dest, observation=observation)])


def _contract(
    channels: list[DisclosedChannel],
    *,
    protect: bool = True,
    requirement: RecoveryRequirement = "report_only",
) -> TransitionContract:
    """Two successful primary branches share one examiner observation.

    The controller sees saw_l versus saw_r. The examiner sees only "same"
    unless a channel is declared. fix_left and fix_right are incompatible.
    """

    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="examiner-cannot-inherit-the-branch",
        profile="klein.profile.discrete.v1",
        states=[
            _state("sealed_l", "sealed", "hidden"),
            _state("sealed_r", "sealed", "hidden"),
            _state("seen_l", "saw_l", "hidden"),
            _state("seen_r", "saw_r", "hidden"),
            _state("goal_l", "done_l", "same"),
            _state("goal_r", "done_r", "same"),
            _state("safe", "safe", "safe"),
        ],
        actions=[
            ActionSpec(
                name="sense",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("sealed_l", "seen_l", "saw_l"), _edge("sealed_r", "seen_r", "saw_r")],
            ),
            ActionSpec(
                name="finish_left",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("seen_l", "goal_l", "done_l")],
            ),
            ActionSpec(
                name="finish_right",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("seen_r", "goal_r", "done_r")],
            ),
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
        ],
        initial=["sealed_l", "sealed_r"],
        goals=[GoalCondition(id="arrived", states=["goal_l", "goal_r"])],
        protected_distinctions=[["goal_l", "goal_r"]] if protect else [],
        protection_stage="corrected",
        examiner=ExaminerInterface(
            examiner_id="independent-examiner",
            actions=["fix_left", "fix_right"],
            goal_states=["safe"],
            observable_symbols=["hidden", "same", "safe"],
            budget={"recovery": 1},
            deadline=2,
            disclosed_channels=channels,
        ),
        deadline=4,
        budget={"actuation": 2},
        recovery_requirement=requirement,
    )


def _trace_oracle(contract: TransitionContract, policy: PolicyNode) -> dict[str, set[World]]:
    """Enumerate terminal worlds and group them by examiner observation only.

    This walk does not call the planner's information-set helper. A primary
    action trace is recorded and then discarded, which is the examiner's
    default view.
    """

    def walk(node: PolicyNode, worlds: frozenset[World]) -> list[frozenset[World]]:
        if node.terminal or node.action is None:
            return [worlds]
        branches = apply_action(contract, worlds, node.action)
        assert branches is not None
        found: list[frozenset[World]] = []
        for observation, group in branches.items():
            found.extend(walk(node.branches[observation], group))
        return found

    states = contract.state_map()
    grouped: dict[str, set[World]] = {}
    for worlds in walk(policy, initial_worlds(contract)):
        for world in worlds:
            observation = states[world[0]].examiner_observation
            grouped.setdefault(observation, set()).add(world)
    return grouped


def test_examiner_cannot_inherit_primary_branch_identity() -> None:
    contract = _contract(["examiner_observation"])
    result = solve_contract(contract)
    certificate = result.certificate
    assert certificate.policy is not None
    oracle = _trace_oracle(contract, certificate.policy)
    assert {state for state, _disabled in oracle["same"]} == {"goal_l", "goal_r"}
    assert certificate.examiner_status == "ambiguous"
    assert certificate.status == "ambiguous"
    assert certificate.protection_status == "violated"
    same = [case for case in certificate.examiner_cases if case.examiner_observation == "same"]
    assert len(same) == 1
    assert {key.split("|", 1)[0] for key in same[0].terminal_belief} == {"goal_l", "goal_r"}
    assert same[0].policy is None
    assert same[0].information == ["examiner_observation:same"]
    assert replay_certificate(contract, certificate).ok
    decision = decide(certificate, "same")
    assert decision["status"] == "ambiguous"
    assert decision["policy"] is None


def test_required_recovery_cannot_upgrade_an_ambiguous_examiner_view() -> None:
    result = solve_contract(_contract(["examiner_observation"], requirement="required"))
    assert result.certificate.examiner_status == "ambiguous"
    assert result.certificate.status != "feasible"
    assert replay_certificate(_contract(["examiner_observation"], requirement="required"), result.certificate).ok


def test_split_examiner_cases_are_rejected() -> None:
    contract = _contract(["examiner_observation"], protect=False)
    certificate = solve_contract(contract).certificate
    case = certificate.examiner_cases[0]
    fragments = []
    for key in case.terminal_belief:
        fragments.append(case.model_copy(update={"terminal_belief": [key], "status": "feasible"}))
    forged = certificate.model_copy(
        update={
            "status": "feasible",
            "examiner_status": "feasible",
            "protection_status": "preserved",
            "examiner_cases": fragments,
        }
    )
    replay = replay_certificate(contract, forged)
    assert not replay.ok
    assert replay.reason == "examiner_view_mismatch"


def test_disclosed_action_trace_is_explicit_and_not_assumed() -> None:
    hidden = solve_contract(_contract(["examiner_observation"])).certificate
    shown = solve_contract(
        _contract(["examiner_observation", "action_trace"])
    ).certificate
    assert hidden.examiner_status == "ambiguous"
    assert shown.examiner_status == "feasible"
    assert shown.protection_status == "preserved"
    assert shown.status == "feasible"
    assert replay_certificate(_contract(["examiner_observation", "action_trace"]), shown).ok
    assert decide(shown, "same")["status"] == "ambiguous"
    left = decide(shown, "same", transcript={"action_trace": "sense/finish_left"})
    right = decide(shown, "same", transcript={"action_trace": "sense/finish_right"})
    assert left["action"] == "fix_left"
    assert right["action"] == "fix_right"


def test_disclosed_controller_observation_must_be_named() -> None:
    shown = solve_contract(
        _contract(["examiner_observation", "controller_observation"])
    ).certificate
    assert shown.examiner_status == "feasible"
    assert decide(shown, "same")["status"] == "ambiguous"
    assert decide(shown, "same", transcript={"controller_observation": "done_l"})["action"] == "fix_left"


def _relapse_contract() -> TransitionContract:
    """One shared recovery action works, then the relapse is ambiguous.

    Both primary goals are covered by the same examiner action. After the
    declared relapse the two worlds share an examiner observation and need
    incompatible second actions.
    """

    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="repeated-recovery-merges-the-relapse",
        profile="klein.profile.discrete.v1",
        states=[
            _state("sealed_l", "sealed", "hidden"),
            _state("sealed_r", "sealed", "hidden"),
            _state("seen_l", "saw_l", "hidden"),
            _state("seen_r", "saw_r", "hidden"),
            _state("goal_l", "done_l", "same"),
            _state("goal_r", "done_r", "same"),
            _state("safe_l", "held_l", "safe"),
            _state("safe_r", "held_r", "safe"),
            _state("open_l", "open_l", "open"),
            _state("open_r", "open_r", "open"),
        ],
        actions=[
            ActionSpec(
                name="sense",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("sealed_l", "seen_l", "saw_l"), _edge("sealed_r", "seen_r", "saw_r")],
            ),
            ActionSpec(
                name="finish_left",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("seen_l", "goal_l", "done_l")],
            ),
            ActionSpec(
                name="finish_right",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("seen_r", "goal_r", "done_r")],
            ),
            ActionSpec(
                name="cover",
                controller="examiner",
                deterministic=True,
                cost={"recovery": 1},
                transitions=[_edge("goal_l", "safe_l", "safe"), _edge("goal_r", "safe_r", "safe")],
            ),
            ActionSpec(
                name="seal_left",
                controller="examiner",
                deterministic=True,
                cost={"recovery": 1},
                transitions=[_edge("open_l", "safe_l", "safe")],
            ),
            ActionSpec(
                name="seal_right",
                controller="examiner",
                deterministic=True,
                cost={"recovery": 1},
                transitions=[_edge("open_r", "safe_r", "safe")],
            ),
        ],
        initial=["sealed_l", "sealed_r"],
        goals=[GoalCondition(id="arrived", states=["goal_l", "goal_r"])],
        protected_distinctions=[["goal_l", "goal_r"]],
        protection_stage="corrected",
        examiner=ExaminerInterface(
            examiner_id="independent-examiner",
            actions=["cover", "seal_left", "seal_right"],
            goal_states=["safe_l", "safe_r"],
            observable_symbols=["hidden", "same", "safe", "open"],
            budget={"recovery": 2},
            deadline=3,
        ),
        relapse=RelapseSpec(enabled=True, transitions={"safe_l": "open_l", "safe_r": "open_r"}),
        deadline=4,
        budget={"actuation": 2},
        recovery_requirement="report_only",
    )


def _relapse_oracle(contract: TransitionContract, policy: PolicyNode) -> set[str]:
    """States present after every first-recovery terminal relapses.

    The oracle follows the certified first action on the merged belief and
    applies the declared relapse map. It does not drop either world.
    """

    states = contract.state_map()
    merged: set[World] = set()
    for worlds in _trace_oracle(contract, policy).values():
        if states[next(iter(worlds))[0]].examiner_observation == "same":
            merged = worlds
    assert merged
    action = "cover"
    branches = apply_action(contract, frozenset(merged), action)
    assert branches is not None
    relapsed: set[str] = set()
    for group in branches.values():
        for state, _disabled in group:
            relapsed.add(contract.relapse.transitions.get(state, state))
    return relapsed


def test_repeated_recovery_uses_every_relapsed_world() -> None:
    contract = _relapse_contract()
    certificate = solve_contract(contract).certificate
    assert certificate.policy is not None
    assert certificate.examiner_status == "feasible"
    assert certificate.second_recovery_status == "ambiguous"
    assert len(certificate.second_recovery_cases) == 1
    second = certificate.second_recovery_cases[0]
    assert {key.split("|", 1)[0] for key in second.terminal_belief} == {"open_l", "open_r"}
    assert second.policy is None
    assert _relapse_oracle(contract, certificate.policy) == {"open_l", "open_r"}
    assert replay_certificate(contract, certificate).ok
    favorable = ExaminerCase(
        terminal_belief=[key for key in second.terminal_belief if key.startswith("open_l|")],
        examiner_observation=second.examiner_observation,
        information=list(second.information),
        status="feasible",
        policy=PolicyNode(belief=[key for key in second.terminal_belief if key.startswith("open_l|")], terminal=True),
        remaining_worst=dict(second.remaining_worst),
        singleton_feasible=True,
    )
    forged = certificate.model_copy(
        update={"second_recovery_status": "feasible", "second_recovery_cases": [favorable]}
    )
    replay = replay_certificate(contract, forged)
    assert not replay.ok
    assert replay.reason == "second_recovery_view_mismatch"
