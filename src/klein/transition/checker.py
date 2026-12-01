"""Independent replay of transition-contract certificates.

The checker does not search and does not read planner state. A matching
policy is a witness for the declared model. A timeout or an empty failure
is not a proof that no policy exists.
"""

from __future__ import annotations

from dataclasses import dataclass

from klein.transition.dynamics import (
    World,
    apply_action,
    budget_dict,
    budget_tuple,
    initial_worlds,
    partition_examiner,
    subtract,
    worst,
)
from klein.transition.model import (
    PolicyNode,
    TransitionCertificate,
    TransitionContract,
    belief_keys,
    parse_world_key,
)


class _ReplayError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ReplayResult:
    ok: bool
    reason: str
    checked_leaves: int
    infeasibility_independently_proved: bool = False


def replay_certificate(contract: TransitionContract, certificate: TransitionCertificate) -> ReplayResult:
    """Replay a certificate against the contract that is claimed to support it."""

    if certificate.contract_digest != contract.digest():
        return ReplayResult(False, "digest_mismatch", 0)
    if certificate.infeasibility_independently_proved is not False:
        return ReplayResult(False, "infeasibility_claim_rejected", 0)
    if certificate.status == "resource_limit":
        if certificate.search_complete or certificate.policy is not None:
            return ReplayResult(False, "inconclusive_misreported", 0)
        return ReplayResult(True, "inconclusive", 0)
    if certificate.status == "infeasible":
        if certificate.policy is not None or not certificate.search_complete:
            return ReplayResult(False, "infeasible_shape", 0)
        return ReplayResult(True, "infeasibility_not_independently_proved", 0)
    if certificate.policy is None:
        return ReplayResult(False, "missing_policy", 0)
    try:
        order = contract.resource_order()
        prepared = subtract(order, budget_tuple(order, contract.budget), contract.preparation_cost)
        if prepared is None:
            raise _ReplayError("preparation_budget")
        if certificate.reserve.preparation != dict(sorted(contract.preparation_cost.items())):
            raise _ReplayError("preparation_hidden")
        leaves, terminals, remaining = _walk(
            contract,
            certificate.policy,
            initial_worlds(contract),
            prepared,
            0,
            "primary",
        )
        if leaves != certificate.witness_leaves:
            raise _ReplayError("witness_count")
        if budget_dict(order, remaining) != certificate.reserve.primary_remaining_worst:
            raise _ReplayError("reserve_mismatch")
        protection = "preserved" if _protection_ok(contract, terminals) else "violated"
        if protection != certificate.protection_status:
            raise _ReplayError("protection_mismatch")
        _check_status(contract, certificate, protection)
        _check_examiner(contract, certificate, terminals)
        _check_second(contract, certificate)
        _check_depletion(contract, certificate)
    except _ReplayError as exc:
        return ReplayResult(False, exc.reason, 0)
    return ReplayResult(True, "replayed", leaves)


def _walk(
    contract: TransitionContract,
    policy: PolicyNode,
    worlds: frozenset[World],
    budget: tuple[int, ...],
    steps: int,
    controller: str,
) -> tuple[int, list[frozenset[World]], tuple[int, ...]]:
    if belief_keys(worlds) != list(policy.belief):
        raise _ReplayError("belief_mismatch")
    deadline = contract.deadline if controller == "primary" else _examiner_deadline(contract)
    if policy.terminal:
        if steps > deadline or not _goal(contract, worlds, controller):
            raise _ReplayError("goal_missed")
        return 1, [worlds], budget
    if steps >= deadline or policy.action is None or policy.controller != controller:
        raise _ReplayError("policy_shape")
    action = contract.action_map().get(policy.action)
    if action is None or action.controller != controller:
        raise _ReplayError("unknown_action")
    branches = apply_action(contract, worlds, policy.action)
    if branches is None or set(branches) != set(policy.branches):
        raise _ReplayError("observation_mismatch")
    order = contract.resource_order() if controller == "primary" else contract.examiner_resource_order()
    paid = subtract(order, budget, action.cost)
    if paid is None:
        raise _ReplayError("budget_exceeded")
    leaves = 0
    terminals: list[frozenset[World]] = []
    child_budgets: list[tuple[int, ...]] = []
    for observation in sorted(branches):
        child_leaves, child_terminals, child_budget = _walk(
            contract,
            policy.branches[observation],
            branches[observation],
            paid,
            steps + 1,
            controller,
        )
        leaves += child_leaves
        terminals.extend(child_terminals)
        child_budgets.append(child_budget)
    return leaves, terminals, worst(order, child_budgets)


def _goal(contract: TransitionContract, worlds: frozenset[World], controller: str) -> bool:
    if controller == "examiner":
        if contract.examiner is None:
            return False
        goals = set(contract.examiner.goal_states)
        return all(state in goals for state, _disabled in worlds)
    return all(contract.is_goal_state(state) for state, _disabled in worlds)


def _examiner_deadline(contract: TransitionContract) -> int:
    if contract.examiner is None:
        raise _ReplayError("missing_examiner")
    return contract.examiner.deadline


def _protection_ok(contract: TransitionContract, groups: list[frozenset[World]]) -> bool:
    if not contract.protected_distinctions:
        return True
    states = contract.state_map()
    for group in groups:
        present = {state for state, _disabled in group}
        for left, right in contract.protected_distinctions:
            if left not in present or right not in present:
                continue
            if contract.protection_stage == "terminal":
                same = states[left].controller_observation == states[right].controller_observation
            else:
                same = states[left].examiner_observation == states[right].examiner_observation
            if same:
                return False
    return True


def _check_status(contract: TransitionContract, certificate: TransitionCertificate, protection: str) -> None:
    if certificate.status == "feasible":
        if protection == "violated" or certificate.examiner_status not in {"feasible", "not_required"}:
            raise _ReplayError("status_inconsistent")
        return
    if certificate.status == "ambiguous":
        if protection != "violated" and certificate.examiner_status != "ambiguous":
            raise _ReplayError("status_inconsistent")
        return
    if certificate.status == "feasible_recovery_infeasible":
        if certificate.examiner_status != "infeasible" or protection == "violated":
            raise _ReplayError("status_inconsistent")
        return
    raise _ReplayError("status_inconsistent")


def _check_examiner(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    terminals: list[frozenset[World]],
) -> None:
    if contract.examiner is None:
        if certificate.examiner_status != "not_required" or certificate.examiner_cases:
            raise _ReplayError("examiner_unexpected")
        return
    expected = sorted(
        (tuple(belief_keys(group)), observation)
        for terminal in terminals
        for observation, group in partition_examiner(contract, terminal).items()
    )
    listed = sorted(
        (tuple(case.terminal_belief), case.examiner_observation) for case in certificate.examiner_cases
    )
    if expected != listed:
        raise _ReplayError("examiner_view_mismatch")
    order = contract.examiner_resource_order()
    initial = budget_tuple(order, contract.examiner.budget)
    saw_open = False
    for case in certificate.examiner_cases:
        worlds = frozenset(parse_world_key(key) for key in case.terminal_belief)
        if case.policy is None:
            saw_open = True
            if certificate.examiner_status == "feasible":
                raise _ReplayError("examiner_policy_missing")
            continue
        _leaves, _terminals, remaining = _walk(contract, case.policy, worlds, initial, 0, "examiner")
        if budget_dict(order, remaining) != case.remaining_worst:
            raise _ReplayError("examiner_reserve_mismatch")
    if certificate.examiner_status == "ambiguous" and not saw_open and certificate.protection_status != "violated":
        raise _ReplayError("ambiguity_not_disclosed")
    if certificate.reserve.examiner_initial != dict(sorted(contract.examiner.budget.items())):
        raise _ReplayError("examiner_budget_mismatch")


def _check_second(contract: TransitionContract, certificate: TransitionCertificate) -> None:
    if contract.examiner is None or not contract.relapse.enabled or certificate.examiner_status != "feasible":
        if certificate.second_recovery_status != "not_applicable" or certificate.second_recovery_cases:
            raise _ReplayError("second_recovery_shape")
        return
    if certificate.second_recovery_status == "feasible" and not certificate.second_recovery_cases:
        raise _ReplayError("second_recovery_witness_missing")
    order = contract.examiner_resource_order()
    purse = budget_tuple(order, certificate.reserve.examiner_after_recovery_worst)
    for case in certificate.second_recovery_cases:
        if case.policy is None:
            if certificate.second_recovery_status == "feasible":
                raise _ReplayError("second_recovery_witness_missing")
            continue
        worlds = frozenset(parse_world_key(key) for key in case.terminal_belief)
        _leaves, _terminals, remaining = _walk(contract, case.policy, worlds, purse, 0, "examiner")
        if budget_dict(order, remaining) != case.remaining_worst:
            raise _ReplayError("second_reserve_mismatch")


def _check_depletion(contract: TransitionContract, certificate: TransitionCertificate) -> None:
    if contract.examiner is None:
        if certificate.reserve.depleted:
            raise _ReplayError("depletion_mismatch")
        return
    expected = sorted(
        name
        for name, amount in certificate.reserve.examiner_after_recovery_worst.items()
        if amount == 0 and contract.examiner.budget.get(name, 0) > 0
    )
    if expected != list(certificate.reserve.depleted):
        raise _ReplayError("depletion_mismatch")
    worst_case = certificate.reserve.examiner_after_recovery_worst
    if certificate.examiner_cases:
        affordable = worst(
            contract.examiner_resource_order(),
            [
                budget_tuple(contract.examiner_resource_order(), case.remaining_worst)
                for case in certificate.examiner_cases
                if case.policy is not None
            ],
        )
        if certificate.examiner_status == "feasible" and budget_dict(contract.examiner_resource_order(), affordable) != worst_case:
            raise _ReplayError("examiner_reserve_mismatch")
