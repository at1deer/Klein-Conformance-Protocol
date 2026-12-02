"""Fault-aware reference laboratories.

Every transition below is declared. None of these contracts is a measurement
of a fluid, a mechanism, or a reconfigurable material.
"""

from __future__ import annotations

from klein.profiles.dmf.laboratory import PROFILE as DMF_PROFILE
from klein.profiles.dmf.laboratory import grid_contract
from klein.transition.model import (
    ActionSpec,
    GoalCondition,
    Outcome,
    StateSpec,
    TransitionContract,
    TransitionSpec,
)


def _state(state_id: str, observation: str) -> StateSpec:
    return StateSpec(
        id=state_id,
        values={},
        tags=[],
        controller_observation=observation,
        examiner_observation=observation,
    )


def _contract(
    *,
    contract_id: str,
    profile: str,
    states: list[StateSpec],
    actions: list[ActionSpec],
    initial: list[str],
    goal: str,
    budget: dict[str, int],
    notes: str,
    deadline: int = 6,
) -> TransitionContract:
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id=contract_id,
        profile=profile,
        states=states,
        actions=actions,
        initial=initial,
        goals=[GoalCondition(id="goal", states=[goal])],
        deadline=deadline,
        budget=budget,
        preparation_cost=dict.fromkeys(budget, 0),
        partial_observability=True,
        recovery_requirement="not_required",
        notes=notes,
    )


def dead_electrode() -> TransitionContract:
    """The direct electrode is absent. The declared bypass remains."""

    return grid_contract(
        cells=["c0", "c1", "c2"],
        starts=["c0"],
        goal="c2",
        moves=[("c1", "c2")],
        bypass=[("c0", "c2")],
    ).model_copy(
        update={
            "contract_id": "dmf-dead-electrode",
            "notes": (
                "Cell c1 cannot be entered from c0 because that electrode is declared dead. "
                "The bypass is a declared kinematic edge, not an electrical measurement."
            ),
        }
    )


def uncertain_observation() -> TransitionContract:
    """A first reading may be uncertain. A second declared reading can resolve it."""

    return _contract(
        contract_id="dmf-uncertain-observation",
        profile=DMF_PROFILE,
        states=[_state("hidden", "unknown"), _state("blur", "uncertain"), _state("cell", "cell")],
        actions=[
            ActionSpec(
                name="sense",
                controller="primary",
                deterministic=False,
                idempotent=True,
                safe_to_retry=True,
                cost={"sensing": 1},
                transitions=[
                    TransitionSpec(
                        source="hidden",
                        outcomes=[
                            Outcome(to="cell", observation="cell"),
                            Outcome(to="blur", observation="uncertain"),
                        ],
                    ),
                    TransitionSpec(source="blur", outcomes=[Outcome(to="cell", observation="cell")]),
                ],
            )
        ],
        initial=["hidden"],
        goal="cell",
        budget={"sensing": 2},
        notes="Uncertain is a modeled sensor symbol. It is not a camera frame or an impedance measurement.",
    )


def occupied_pair() -> TransitionContract:
    """Two droplets. A transition into one shared cell is not declared."""

    return _contract(
        contract_id="dmf-occupied-pair",
        profile=DMF_PROFILE,
        states=[_state("d1a-d2c", "apart"), _state("d1b-d2c", "separated")],
        actions=[
            ActionSpec(
                name="move-d1",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[
                    TransitionSpec(source="d1a-d2c", outcomes=[Outcome(to="d1b-d2c", observation="separated")])
                ],
            )
        ],
        initial=["d1a-d2c"],
        goal="d1b-d2c",
        budget={"actuation": 1},
        notes="No state encodes both droplets in one cell. Occupancy is enforced by omitting that transition.",
    )


def locked_transfer() -> TransitionContract:
    """A mechanism cannot move until its declared lock has been opened."""

    return _contract(
        contract_id="mechanical-locked-transfer",
        profile="klein.profile.mechanical.v1",
        states=[_state("locked", "locked"), _state("open", "open"), _state("moved", "moved")],
        actions=[
            ActionSpec(
                name="unlock",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[TransitionSpec(source="locked", outcomes=[Outcome(to="open", observation="open")])],
            ),
            ActionSpec(
                name="transfer",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[TransitionSpec(source="open", outcomes=[Outcome(to="moved", observation="moved")])],
            ),
        ],
        initial=["locked"],
        goal="moved",
        budget={"actuation": 2},
        notes="The lock is a declared state. Opening it in this model does not apply a physical force.",
    )


def concatenate(first: TransitionContract, second: TransitionContract) -> TransitionContract:
    """Place two declared laboratories in sequence. This is not a physical assembly."""

    def prefixed(contract: TransitionContract, mark: str) -> TransitionContract:
        payload = contract.model_dump(mode="json")
        mapping = {state["id"]: f"{mark}-{state['id']}" for state in payload["states"]}

        def rename(value: object) -> object:
            if isinstance(value, str) and value in mapping:
                return mapping[value]
            if isinstance(value, list):
                return [rename(item) for item in value]
            if isinstance(value, dict):
                return {key: rename(item) for key, item in value.items()}
            return value

        renamed = rename(payload)
        if not isinstance(renamed, dict):
            raise ValueError("contract rename failed")
        return TransitionContract.model_validate(renamed)

    left = prefixed(first, "a")
    right = prefixed(second, "b")
    left_goals = [state for goal in left.goals for state in goal.states]
    destination = right.initial[0]
    observed = right.state_map()[destination].controller_observation
    handoff = ActionSpec(
        name="handoff",
        controller="primary",
        deterministic=True,
        cost={"actuation": 1},
        transitions=[
            TransitionSpec(source=source, outcomes=[Outcome(to=destination, observation=observed)])
            for source in left_goals
        ],
    )
    names = set(left.budget) | set(right.budget)
    budget = {name: left.budget.get(name, 0) + right.budget.get(name, 0) for name in names}
    budget["actuation"] = budget.get("actuation", 0) + 1
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="composed-laboratories",
        profile="klein.profile.composed.v1",
        states=[*left.states, *right.states],
        actions=[*left.actions, *right.actions, handoff],
        initial=list(left.initial),
        goals=list(right.goals),
        deadline=min(32, left.deadline + right.deadline + 1),
        budget=budget,
        preparation_cost=dict.fromkeys(budget, 0),
        partial_observability=True,
        recovery_requirement="not_required",
        notes="Composition only sequences declared models. It does not claim the materials were coupled.",
    )
