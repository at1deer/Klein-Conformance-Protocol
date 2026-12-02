"""Independent replay of transition-contract certificates.

The checker does not search and does not read planner state. A matching
policy is a witness for the declared model. A timeout or an empty failure
is not a proof that no policy exists.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from klein.transition.dynamics import (
    World,
    apply_action,
    budget_dict,
    budget_tuple,
    initial_worlds,
    subtract,
    worst,
)
from klein.transition.information import group_histories, protection_holds, relapsed_sets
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


Verdict = Literal["established", "rejected", "not_evaluated"]


@dataclass(frozen=True)
class Claim:
    name: str
    verdict: Verdict
    reason: str


@dataclass(frozen=True)
class ReportedSearch:
    """Search metadata copied from the certificate.

    ``independently_witnessed`` stays false. The checker does not re-run the
    search, so a producer's completion or resource-limit flag is not a proof.
    """

    status: str
    search_complete: bool
    termination_reason: str
    explored_beliefs: int
    expansions: int
    independently_witnessed: bool = False


@dataclass(frozen=True)
class ReplayResult:
    ok: bool
    reason: str
    checked_leaves: int
    infeasibility_independently_proved: bool = False
    claims: tuple[Claim, ...] = ()
    reported_search: ReportedSearch | None = None


def replay_certificate(contract: TransitionContract, certificate: TransitionCertificate) -> ReplayResult:
    """Replay a certificate against the contract that is claimed to support it."""

    if certificate.contract_digest != contract.digest():
        return _with_claims(contract, certificate, ReplayResult(False, "digest_mismatch", 0))
    if certificate.infeasibility_independently_proved is not False:
        return _with_claims(contract, certificate, ReplayResult(False, "infeasibility_claim_rejected", 0))
    if certificate.status == "resource_limit":
        if certificate.search_complete or certificate.policy is not None:
            return _with_claims(contract, certificate, ReplayResult(False, "inconclusive_misreported", 0))
        return _with_claims(contract, certificate, ReplayResult(True, "inconclusive", 0))
    if certificate.status == "infeasible":
        if certificate.policy is not None or not certificate.search_complete:
            return _with_claims(contract, certificate, ReplayResult(False, "infeasible_shape", 0))
        return _with_claims(contract, certificate, ReplayResult(True, "infeasibility_not_independently_proved", 0))
    if certificate.policy is None:
        return _with_claims(contract, certificate, ReplayResult(False, "missing_policy", 0))
    try:
        order = contract.resource_order()
        prepared = subtract(order, budget_tuple(order, contract.budget), contract.preparation_cost)
        if prepared is None:
            raise _ReplayError("preparation_budget")
        if certificate.reserve.preparation != dict(sorted(contract.preparation_cost.items())):
            raise _ReplayError("preparation_hidden")
        if budget_dict(order, prepared) != certificate.reserve.primary_initial:
            raise _ReplayError("reserve_mismatch")
        leaves, traced, remaining = _walk(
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
        protection = "preserved" if protection_holds(contract, traced) else "violated"
        if protection != certificate.protection_status:
            raise _ReplayError("protection_mismatch")
        _check_status(contract, certificate, protection)
        _check_examiner(contract, certificate, traced)
        _check_second(contract, certificate)
        _check_depletion(contract, certificate)
    except _ReplayError as exc:
        return _with_claims(contract, certificate, ReplayResult(False, exc.reason, 0))
    return _with_claims(contract, certificate, ReplayResult(True, "replayed", leaves))


_CLAIM_NAMES = (
    "primary_feasibility",
    "independent_recovery",
    "repeated_recovery",
    "resource_accounting",
    "protected_distinctions",
    "optimality",
    "exhaustive_infeasibility",
    "search_completeness",
)


def _with_claims(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    result: ReplayResult,
) -> ReplayResult:
    return ReplayResult(
        result.ok,
        result.reason,
        result.checked_leaves,
        False,
        _claims(contract, certificate, result),
        ReportedSearch(
            status=certificate.status,
            search_complete=certificate.search_complete,
            termination_reason=certificate.termination_reason,
            explored_beliefs=certificate.explored_beliefs,
            expansions=certificate.expansions,
            independently_witnessed=False,
        ),
    )


def _claims(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    result: ReplayResult,
) -> tuple[Claim, ...]:
    """Say which planning claims were established, rejected, or not evaluated."""

    found: dict[str, Claim] = {}

    def put(name: str, verdict: Verdict, reason: str) -> None:
        found[name] = Claim(name, verdict, reason)

    if result.reason == "digest_mismatch":
        for name in _CLAIM_NAMES:
            put(name, "not_evaluated", "digest_mismatch")
        return tuple(found[name] for name in _CLAIM_NAMES)
    reported = "true" if certificate.search_complete else "false"
    put(
        "search_completeness",
        "not_evaluated",
        (
            f"reported status={certificate.status} search_complete={reported} "
            f"termination={certificate.termination_reason}; the checker did not witness the search"
        ),
    )
    put("exhaustive_infeasibility", "not_evaluated", "this certificate carries no losing-belief witness")
    if certificate.optimality == "not_applicable":
        put("optimality", "not_evaluated", "no policy is offered")
    else:
        put("optimality", "not_evaluated", "feasible_not_optimal is not an optimality proof")
    if result.reason in {"inconclusive", "infeasibility_not_independently_proved"}:
        for name in ("primary_feasibility", "independent_recovery", "repeated_recovery", "resource_accounting", "protected_distinctions"):
            put(name, "not_evaluated", result.reason)
    elif result.reason == "replayed":
        put("primary_feasibility", "established", "the policy reaches the declared goals inside the budget")
        _recovery_claims(contract, certificate, put)
        put("resource_accounting", "established", "the recorded reserves match the replay")
        _protection_claim(certificate, put)
    elif result.reason in {"reserve_mismatch", "preparation_hidden", "preparation_budget", "examiner_reserve_mismatch", "examiner_budget_mismatch", "second_reserve_mismatch", "depletion_mismatch"}:
        put("primary_feasibility", "not_evaluated", result.reason)
        put("independent_recovery", "not_evaluated", result.reason)
        put("repeated_recovery", "not_evaluated", result.reason)
        put("resource_accounting", "rejected", result.reason)
        put("protected_distinctions", "not_evaluated", result.reason)
    elif result.reason in {"protection_mismatch"}:
        put("primary_feasibility", "established", "the policy reaches the declared goals inside the budget")
        put("independent_recovery", "not_evaluated", result.reason)
        put("repeated_recovery", "not_evaluated", result.reason)
        put("resource_accounting", "established", "the recorded reserves match the replay")
        put("protected_distinctions", "rejected", result.reason)
    elif result.reason == "status_inconsistent":
        put("primary_feasibility", "established", "the policy reaches the declared goals inside the budget")
        put("resource_accounting", "established", "the recorded reserves match the replay")
        _protection_claim(certificate, put)
        put("independent_recovery", "rejected", "the status word does not match the examiner result")
        put("repeated_recovery", "not_evaluated", result.reason)
    else:
        put("primary_feasibility", "rejected", result.reason)
        put("independent_recovery", "not_evaluated", result.reason)
        put("repeated_recovery", "not_evaluated", result.reason)
        put("resource_accounting", "not_evaluated", result.reason)
        put("protected_distinctions", "not_evaluated", result.reason)
    return tuple(found[name] for name in _CLAIM_NAMES)


def _recovery_claims(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    put: Callable[[str, Verdict, str], None],
) -> None:
    record = put
    if contract.examiner is None:
        record("independent_recovery", "not_evaluated", "the contract has no examiner")
        record("repeated_recovery", "not_evaluated", "the contract has no examiner")
        return
    if certificate.examiner_status == "feasible":
        record("independent_recovery", "established", "every merged examiner case replays")
    elif certificate.examiner_status == "ambiguous":
        record("independent_recovery", "rejected", "the merged examiner transcript is ambiguous")
    elif certificate.examiner_status == "infeasible":
        record("independent_recovery", "rejected", "the merged examiner transcript has no recovery")
    else:
        record("independent_recovery", "not_evaluated", certificate.examiner_status)
    if not contract.relapse.enabled:
        record("repeated_recovery", "not_evaluated", "relapse is not part of this contract")
    elif certificate.second_recovery_status == "feasible":
        record("repeated_recovery", "established", "the relapsed cases replay inside the remaining reserve")
    elif certificate.second_recovery_status == "not_applicable":
        record("repeated_recovery", "not_evaluated", "repeated recovery was not applicable")
    else:
        record("repeated_recovery", "rejected", certificate.second_recovery_status)


def _protection_claim(certificate: TransitionCertificate, put: Callable[[str, Verdict, str], None]) -> None:
    record = put
    if certificate.protection_status == "preserved":
        record("protected_distinctions", "established", "protected states stay apart for the relevant observer")
    elif certificate.protection_status == "violated":
        record("protected_distinctions", "rejected", "a protected pair shares an observation")
    else:
        record("protected_distinctions", "not_evaluated", "no protected distinction was decided")


def _walk(
    contract: TransitionContract,
    policy: PolicyNode,
    worlds: frozenset[World],
    budget: tuple[int, ...],
    steps: int,
    controller: str,
    trace: tuple[str, ...] = (),
) -> tuple[int, list[tuple[frozenset[World], tuple[str, ...]]], tuple[int, ...]]:
    if belief_keys(worlds) != list(policy.belief):
        raise _ReplayError("belief_mismatch")
    deadline = contract.deadline if controller == "primary" else _examiner_deadline(contract)
    if policy.terminal:
        if steps > deadline or not _goal(contract, worlds, controller):
            raise _ReplayError("goal_missed")
        return 1, [(worlds, trace)], budget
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
    traced: list[tuple[frozenset[World], tuple[str, ...]]] = []
    child_budgets: list[tuple[int, ...]] = []
    for observation in sorted(branches):
        child_leaves, child_traced, child_budget = _walk(
            contract,
            policy.branches[observation],
            branches[observation],
            paid,
            steps + 1,
            controller,
            trace + (policy.action,),
        )
        leaves += child_leaves
        traced.extend(child_traced)
        child_budgets.append(child_budget)
    return leaves, traced, worst(order, child_budgets)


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


def _check_status(contract: TransitionContract, certificate: TransitionCertificate, protection: str) -> None:
    repeated_failed = (
        contract.recovery_requirement == "required"
        and contract.relapse.enabled
        and certificate.examiner_status == "feasible"
        and certificate.second_recovery_status in {"infeasible", "ambiguous"}
        and protection != "violated"
    )
    if certificate.status == "feasible":
        if protection == "violated" or certificate.examiner_status not in {"feasible", "not_required"}:
            raise _ReplayError("status_inconsistent")
        if repeated_failed:
            raise _ReplayError("status_inconsistent")
        return
    if certificate.status == "ambiguous":
        if protection != "violated" and certificate.examiner_status != "ambiguous":
            raise _ReplayError("status_inconsistent")
        return
    if certificate.status == "feasible_recovery_infeasible":
        if protection == "violated":
            raise _ReplayError("status_inconsistent")
        if certificate.examiner_status == "infeasible" or repeated_failed:
            return
        raise _ReplayError("status_inconsistent")
    raise _ReplayError("status_inconsistent")


def _check_examiner(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    traced: list[tuple[frozenset[World], tuple[str, ...]]],
) -> None:
    if contract.examiner is None:
        if certificate.examiner_status != "not_required" or certificate.examiner_cases:
            raise _ReplayError("examiner_unexpected")
        return
    expected = sorted(
        (tuple(belief_keys(worlds)), observation, tuple(information))
        for observation, information, worlds in group_histories(contract, traced)
    )
    listed = sorted(
        (tuple(case.terminal_belief), case.examiner_observation, tuple(case.information))
        for case in certificate.examiner_cases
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
    expected = sorted(
        (observation, tuple(information), tuple(belief_keys(worlds)))
        for observation, information, worlds in relapsed_sets(contract, certificate.examiner_cases)
    )
    listed = sorted(
        (case.examiner_observation, tuple(case.information), tuple(case.terminal_belief))
        for case in certificate.second_recovery_cases
    )
    if expected != listed:
        raise _ReplayError("second_recovery_view_mismatch")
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
