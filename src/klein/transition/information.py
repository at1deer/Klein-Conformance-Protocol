"""Examiner information sets across every compatible execution history.

The examiner does not inherit a primary branch identity. Two worlds belong
to the same information set when they produce the same declared transcript.
The default transcript is the examiner observation. Controller observations
and primary action labels are included only when the examiner interface
discloses those channels.
"""

from __future__ import annotations

from klein.transition.dynamics import World, apply_action
from klein.transition.model import ExaminerCase, PolicyNode, TransitionContract, parse_world_key

History = tuple[frozenset[World], tuple[str, ...]]


def disclosed_channels(contract: TransitionContract) -> tuple[str, ...]:
    """Channels the examiner may use, with its own observation always first."""

    if contract.examiner is None:
        return ("examiner_observation",)
    extra = tuple(
        channel for channel in contract.examiner.disclosed_channels if channel != "examiner_observation"
    )
    return ("examiner_observation", *extra)


def information_label(contract: TransitionContract, state_id: str, trace: tuple[str, ...]) -> tuple[str, ...]:
    """Canonical transcript labels for one world at the end of one history."""

    state = contract.state_map()[state_id]
    labels: list[str] = []
    for channel in disclosed_channels(contract):
        if channel == "examiner_observation":
            labels.append(f"examiner_observation:{state.examiner_observation}")
        elif channel == "controller_observation":
            labels.append(f"controller_observation:{state.controller_observation}")
        elif channel == "action_trace":
            labels.append(f"action_trace:{'/'.join(trace) if trace else '-'}")
        else:
            raise ValueError(f"unknown disclosed channel {channel}")
    return tuple(labels)


def policy_terminals(
    contract: TransitionContract,
    policy: PolicyNode | None,
    worlds: frozenset[World],
    trace: tuple[str, ...] = (),
) -> list[History]:
    """Follow a policy and record the action trace of every terminal belief."""

    if policy is None or policy.terminal or policy.action is None:
        return [(worlds, trace)]
    branches = apply_action(contract, worlds, policy.action)
    if branches is None:
        return []
    found: list[History] = []
    for observation, group in branches.items():
        child = policy.branches.get(observation)
        if child is None:
            continue
        found.extend(policy_terminals(contract, child, group, trace + (policy.action,)))
    return found


def group_histories(
    contract: TransitionContract,
    traced: list[History],
) -> list[tuple[str, list[str], frozenset[World]]]:
    """Union every terminal world that shares the examiner's transcript."""

    buckets: dict[tuple[str, ...], set[World]] = {}
    observations: dict[tuple[str, ...], str] = {}
    states = contract.state_map()
    for worlds, trace in traced:
        for state, disabled in worlds:
            key = information_label(contract, state, trace)
            buckets.setdefault(key, set()).add((state, disabled))
            observations[key] = states[state].examiner_observation
    return [
        (observations[key], list(key), frozenset(buckets[key]))
        for key in sorted(buckets)
    ]


def protection_holds(contract: TransitionContract, traced: list[History]) -> bool:
    """Protected states must not sit in one belief the relevant observer cannot split."""

    if not contract.protected_distinctions:
        return True
    if contract.protection_stage == "corrected":
        groups = [worlds for _observation, _information, worlds in group_histories(contract, traced)]
    else:
        groups = [worlds for worlds, _trace in traced]
    states = contract.state_map()
    for group in groups:
        present = {state for state, _disabled in group}
        for left, right in contract.protected_distinctions:
            if left not in present or right not in present:
                continue
            if contract.protection_stage == "terminal":
                confused = states[left].controller_observation == states[right].controller_observation
            else:
                confused = True
            if confused:
                return False
    return True


def relapsed_sets(
    contract: TransitionContract,
    cases: list[ExaminerCase],
) -> list[tuple[str, list[str], frozenset[World]]]:
    """Every post-relapse world consistent with a verified first recovery.

    The examiner keeps its own recovery transcript. It does not keep a
    primary branch identity that was absent from the first information set.
    """

    if contract.examiner is None or not contract.relapse.enabled:
        return []
    buckets: dict[tuple[str, ...], set[World]] = {}
    observations: dict[tuple[str, ...], str] = {}
    states = contract.state_map()
    for case in cases:
        if case.policy is None:
            continue
        worlds = frozenset(parse_world_key(key) for key in case.terminal_belief)
        for terminal, trace in policy_terminals(contract, case.policy, worlds):
            rendered = "/".join(trace) if trace else "-"
            for state, disabled in terminal:
                nxt = contract.relapse.transitions.get(state, state)
                observation = states[nxt].examiner_observation
                key = (
                    *case.information,
                    f"examiner_action_trace:{rendered}",
                    f"relapsed:{observation}",
                )
                buckets.setdefault(key, set()).add((nxt, disabled))
                observations[key] = observation
    return [
        (observations[key], list(key), frozenset(buckets[key]))
        for key in sorted(buckets)
    ]
