"""Finite composition of compatible transition contracts.

Local success of a component is not global compatibility. The product is
built explicitly, an oversized product is rejected, and a shared budget
cannot understate either component's declared preparation cost.
"""

from __future__ import annotations

from klein.transition.model import (
    ActionSpec,
    GoalCondition,
    Invariant,
    Outcome,
    RelapseSpec,
    StateSpec,
    TransitionContract,
    TransitionSpec,
)

PRODUCT_LIMIT = 36


class CompositionError(ValueError):
    def __init__(self, message: str):
        super().__init__(message)
        self.error_code = "COMPOSITION_UNSUPPORTED"


def compose_contracts(
    left: TransitionContract,
    right: TransitionContract,
    *,
    contract_id: str,
    budget: dict[str, int],
    preparation_cost: dict[str, int],
    couplings: list[tuple[int, str, int, str]] | None = None,
) -> TransitionContract:
    """Compose two primary contracts.

    A coupling `(source_index, tag, target_index, action)` enables `action`
    on the target only while the other component's current state carries `tag`.
    """

    if left.examiner is not None or right.examiner is not None:
        raise CompositionError(
            "this constructor composes primary dynamics; give the product its own examiner explicitly"
        )
    for contract in (left, right):
        for state in contract.states:
            if "__" in state.id:
                raise CompositionError(f"state id {state.id} cannot contain the product separator")
    _require_budget(left, right, budget, preparation_cost)
    states = [
        StateSpec(
            id=f"{first.id}__{second.id}",
            values={},
            tags=[*first.tags, *second.tags],
            controller_observation=f"{first.controller_observation}.{second.controller_observation}",
            examiner_observation=f"{first.examiner_observation}.{second.examiner_observation}",
        )
        for first in left.states
        for second in right.states
    ]
    if len(states) > PRODUCT_LIMIT:
        raise CompositionError(f"product has {len(states)} states, above the bound of {PRODUCT_LIMIT}")
    rules = couplings or []
    actions = [*_prefixed(left, 0, right, rules), *_prefixed(right, 1, left, rules)]
    if not actions:
        raise CompositionError("the product has no enabled actions")
    goal_states = [
        f"{first.id}__{second.id}"
        for first in left.states
        if left.is_goal_state(first.id)
        for second in right.states
        if right.is_goal_state(second.id)
    ]
    if not goal_states:
        raise CompositionError("the product has no joint goal state")
    forbidden = [
        f"{first.id}__{second.id}"
        for first in left.states
        for second in right.states
        if first.id in left.forbidden() or second.id in right.forbidden()
    ]
    initial = [f"{first}__{second}" for first in left.initial for second in right.initial]
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id=contract_id,
        profile="klein.profile.composed.v1",
        states=states,
        actions=actions,
        initial=initial,
        goals=[GoalCondition(id="joint", states=goal_states)],
        invariants=[Invariant(id="components", forbidden_states=forbidden)] if forbidden else [],
        partial_observability=len(initial) > 1 or left.partial_observability or right.partial_observability,
        relapse=RelapseSpec(enabled=False),
        deadline=left.deadline + right.deadline,
        budget=budget,
        preparation_cost=preparation_cost,
        fault_families=sorted(set(left.fault_families) | set(right.fault_families)),
        recovery_requirement="not_required",
        notes="Explicit product. Component success is not global compatibility.",
    )


def _require_budget(
    left: TransitionContract,
    right: TransitionContract,
    budget: dict[str, int],
    preparation_cost: dict[str, int],
) -> None:
    for name in set(left.budget) | set(right.budget):
        if name not in budget:
            raise CompositionError(f"shared budget omits component resource {name}")
    for name in set(left.preparation_cost) | set(right.preparation_cost):
        declared = left.preparation_cost.get(name, 0) + right.preparation_cost.get(name, 0)
        if preparation_cost.get(name, 0) < declared:
            raise CompositionError(f"composed preparation hides component cost for {name}")


def _prefixed(
    owner: TransitionContract,
    index: int,
    other: TransitionContract,
    couplings: list[tuple[int, str, int, str]],
) -> list[ActionSpec]:
    built: list[ActionSpec] = []
    for action in owner.actions:
        if action.controller != "primary":
            continue
        edges: list[TransitionSpec] = []
        for edge in action.transitions:
            for other_state in other.states:
                if not _allowed(index, action.name, other_state, couplings):
                    continue
                source = f"{edge.source}__{other_state.id}" if index == 0 else f"{other_state.id}__{edge.source}"
                outcomes: list[Outcome] = []
                for outcome in edge.outcomes:
                    destination = owner.state_map()[outcome.to]
                    if index == 0:
                        dest_id = f"{outcome.to}__{other_state.id}"
                        observation = f"{destination.controller_observation}.{other_state.controller_observation}"
                    else:
                        dest_id = f"{other_state.id}__{outcome.to}"
                        observation = f"{other_state.controller_observation}.{destination.controller_observation}"
                    outcomes.append(Outcome(to=dest_id, observation=observation, fault=outcome.fault))
                edges.append(TransitionSpec(source=source, outcomes=outcomes))
        if edges:
            built.append(
                ActionSpec(
                    name=f"a{index}-{action.name}",
                    controller="primary",
                    deterministic=action.deterministic,
                    idempotent=action.idempotent,
                    safe_to_retry=action.safe_to_retry,
                    cost=dict(action.cost),
                    transitions=edges,
                )
            )
    return built


def _allowed(
    index: int,
    action: str,
    other_state: StateSpec,
    couplings: list[tuple[int, str, int, str]],
) -> bool:
    rules = [rule for rule in couplings if rule[2] == index and rule[3] == action and rule[0] != index]
    if not rules:
        return True
    return any(rule[1] in other_state.tags for rule in rules)
