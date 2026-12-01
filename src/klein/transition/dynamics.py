"""Shared transition semantics for planning and independent replay.

This module applies a declared action. It does not search.
"""

from __future__ import annotations

from klein.transition.model import TransitionContract, belief_keys

World = tuple[str, frozenset[str]]


def initial_worlds(contract: TransitionContract) -> frozenset[World]:
    return frozenset((state, frozenset()) for state in contract.initial)


def budget_tuple(order: list[str], values: dict[str, int]) -> tuple[int, ...]:
    return tuple(values.get(name, 0) for name in order)


def budget_dict(order: list[str], values: tuple[int, ...]) -> dict[str, int]:
    return dict(zip(order, values, strict=True))


def subtract(order: list[str], budget: tuple[int, ...], cost: dict[str, int]) -> tuple[int, ...] | None:
    updated: list[int] = []
    for index, name in enumerate(order):
        spent = cost.get(name, 0)
        if spent > budget[index]:
            return None
        updated.append(budget[index] - spent)
    return tuple(updated)


def worst(order: list[str], budgets: list[tuple[int, ...]]) -> tuple[int, ...]:
    if not budgets:
        return tuple(0 for _ in order)
    return tuple(min(values[index] for values in budgets) for index in range(len(order)))


def apply_action(
    contract: TransitionContract,
    worlds: frozenset[World],
    action_name: str,
) -> dict[str, frozenset[World]] | None:
    """Return observation branches, or None when the action is illegal on the belief."""

    action = contract.action_map().get(action_name)
    if action is None or not worlds:
        return None
    order = contract.examiner_resource_order() if action.controller == "examiner" else contract.resource_order()
    if any(name not in order and name in action.cost for name in action.cost):
        return None
    forbidden = contract.forbidden()
    grouped: dict[str, set[World]] = {}
    for state, disabled in sorted(worlds):
        if action_name in disabled:
            return None
        edges = [edge for edge in action.transitions if edge.source == state]
        if len(edges) != 1:
            return None
        for outcome in edges[0].outcomes:
            if outcome.to in forbidden:
                return None
            changed = (disabled | frozenset(outcome.disables)) - frozenset(outcome.enables)
            grouped.setdefault(outcome.observation, set()).add((outcome.to, changed))
    if not grouped:
        return None
    return {observation: frozenset(group) for observation, group in grouped.items()}


def partition_examiner(
    contract: TransitionContract,
    worlds: frozenset[World],
) -> dict[str, frozenset[World]]:
    states = contract.state_map()
    grouped: dict[str, set[World]] = {}
    for world in worlds:
        observation = states[world[0]].examiner_observation
        grouped.setdefault(observation, set()).add(world)
    return {observation: frozenset(group) for observation, group in grouped.items()}


def same_belief(worlds: frozenset[World], encoded: list[str]) -> bool:
    return belief_keys(worlds) == list(encoded)
