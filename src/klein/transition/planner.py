"""Bounded belief-state search for finite transition contracts.

A feasible return is a witness. It is not an optimality claim. Hitting a
search limit is inconclusive and is never reported as infeasibility.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import product
from typing import Literal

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
from klein.transition.information import (
    group_histories,
    policy_terminals,
    protection_holds,
    relapsed_sets,
)
from klein.transition.model import (
    ExaminerCase,
    PolicyNode,
    ReserveLedger,
    TransitionCertificate,
    TransitionContract,
    belief_keys,
)

CaseStatus = Literal["feasible", "infeasible", "ambiguous"]
ExamStatus = Literal["not_required", "feasible", "infeasible", "ambiguous", "not_evaluated"]
SecondStatus = Literal["not_applicable", "feasible", "infeasible", "ambiguous"]
ProtectStatus = Literal["preserved", "violated", "not_applicable"]
StopReason = Literal[
    "found",
    "exhausted",
    "belief_limit",
    "expansion_limit",
    "time_limit",
    "deadline_exhausted",
]
_STOP_REASONS: dict[str, StopReason] = {
    "found": "found",
    "exhausted": "exhausted",
    "belief_limit": "belief_limit",
    "expansion_limit": "expansion_limit",
    "time_limit": "time_limit",
    "deadline_exhausted": "deadline_exhausted",
}

Controller = Literal["primary", "examiner"]


class SearchLimited(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Meter:
    started: float
    expansions: int = 0
    beliefs: set[tuple[str, ...]] = field(default_factory=set)
    hit_deadline: bool = False

    def tick(self, belief: tuple[str, ...], contract: TransitionContract) -> None:
        limits = contract.search_limits
        self.expansions += 1
        if self.expansions > limits.max_expansions:
            raise SearchLimited("expansion_limit")
        if belief not in self.beliefs:
            if len(self.beliefs) >= limits.max_beliefs:
                raise SearchLimited("belief_limit")
            self.beliefs.add(belief)
        elapsed_ms = (time.monotonic() - self.started) * 1000
        if elapsed_ms > limits.max_milliseconds:
            raise SearchLimited("time_limit")


@dataclass(frozen=True)
class SearchResult:
    status: str
    certificate: TransitionCertificate


Memo = dict[tuple[object, ...], PolicyNode | None]


def solve_contract(contract: TransitionContract) -> SearchResult:
    """Search one finite contract and return an explicit certificate."""

    meter = Meter(time.monotonic())
    order = contract.resource_order()
    prepared = subtract(order, budget_tuple(order, contract.budget), contract.preparation_cost)
    if prepared is None:
        return SearchResult("infeasible", _certificate(contract, meter, None, "exhausted", complete=True))
    memo: Memo = {}
    try:
        policy, reason = _primary_policy(contract, prepared, meter, memo)
        certificate = _certificate(contract, meter, policy, reason, complete=True, prepared=prepared)
    except SearchLimited as exc:
        return SearchResult(
            "resource_limit",
            _limit_certificate(contract, meter, exc.reason, prepared),
        )
    return SearchResult(certificate.status, certificate)


def _primary_policy(
    contract: TransitionContract,
    prepared: tuple[int, ...],
    meter: Meter,
    memo: Memo,
) -> tuple[PolicyNode | None, Literal["found", "exhausted", "deadline_exhausted"]]:
    """Search for a primary policy, and keep looking when recovery is mandatory.

    The first policy that reaches the goal can still fail the merged examiner
    requirement. That result is retained as a fallback. It is not reported as
    infeasible while another bounded candidate remains.
    """

    worlds = initial_worlds(contract)
    if contract.recovery_requirement != "required":
        found = _search(contract, worlds, prepared, 0, "primary", meter, memo)
        if found is None and meter.hit_deadline:
            return None, "deadline_exhausted"
        return found, "found" if found is not None else "exhausted"
    fallback: PolicyNode | None = None
    absent: dict[tuple[object, ...], None] = {}
    for found in _iter_primary(contract, worlds, prepared, 0, meter, memo, absent):
        if _recovery_admissible(contract, found, meter, memo):
            return found, "found"
        fallback = found
    if fallback is not None:
        return fallback, "found"
    if meter.hit_deadline:
        return None, "deadline_exhausted"
    return None, "exhausted"


def _recovery_admissible(
    contract: TransitionContract,
    policy: PolicyNode,
    meter: Meter,
    memo: Memo,
) -> bool:
    """Use the merged examiner transcript, not one terminal belief."""

    traced = policy_terminals(contract, policy, initial_worlds(contract))
    if not protection_holds(contract, traced) or contract.examiner is None:
        return False
    order = contract.examiner_resource_order()
    initial = budget_tuple(order, contract.examiner.budget)
    cases: list[ExaminerCase] = []
    spent: list[tuple[int, ...]] = []
    for observation, information, group in group_histories(contract, traced):
        case = _search(contract, group, initial, 0, "examiner", meter, memo)
        status, singleton = _classify(contract, group, initial, case, meter, memo)
        if status != "feasible" or case is None:
            return False
        remaining = _remaining(contract, case, group, initial, "examiner")
        spent.append(remaining)
        cases.append(
            ExaminerCase(
                terminal_belief=belief_keys(group),
                examiner_observation=observation,
                information=information,
                status=status,
                policy=case,
                remaining_worst=budget_dict(order, remaining),
                singleton_feasible=singleton,
            )
        )
    if not contract.relapse.enabled:
        return True
    second, _after, _second_cases = _second_recovery(contract, cases, worst(order, spent), meter)
    return second == "feasible"


def _iter_primary(
    contract: TransitionContract,
    worlds: frozenset[World],
    budget: tuple[int, ...],
    steps: int,
    meter: Meter,
    memo: Memo,
    absent: dict[tuple[object, ...], None],
) -> Iterator[PolicyNode]:
    """Yield primary policies, including later continuations of one action.

    A belief that has no policy is remembered. A belief that has one policy
    is not remembered as the only policy: another continuation can matter to
    the examiner even when it ends in the same states. Raising SearchLimited
    means this iterator did not cover its space.
    """

    encoded = tuple(belief_keys(worlds))
    meter.tick(encoded, contract)
    key = (encoded, budget, steps)
    if key in absent:
        return
    yielded = False
    if _is_goal(contract, worlds, "primary") and _primary_terminal_allowed(contract, worlds, meter, memo):
        yielded = True
        yield PolicyNode(belief=list(encoded), terminal=True)
    if steps >= contract.deadline:
        if not yielded:
            absent[key] = None
        return
    order = contract.resource_order()
    actions = sorted(
        (action for action in contract.actions if action.controller == "primary"),
        key=lambda action: (sum(action.cost.values()), action.name),
    )
    for action in actions:
        branches = apply_action(contract, worlds, action.name)
        if branches is None:
            continue
        if not contract.partial_observability and any(len({item[0] for item in group}) > 1 for group in branches.values()):
            continue
        paid = subtract(order, budget, action.cost)
        if paid is None:
            continue
        per_observation: list[tuple[str, list[PolicyNode]]] = []
        blocked = False
        for observation in sorted(branches):
            children = list(
                _iter_primary(contract, branches[observation], paid, steps + 1, meter, memo, absent)
            )
            if not children:
                blocked = True
                break
            per_observation.append((observation, children))
        if blocked:
            continue
        observations = [observation for observation, _children in per_observation]
        for combo in product(*(children for _observation, children in per_observation)):
            meter.tick(encoded, contract)
            yielded = True
            yield PolicyNode(
                belief=list(encoded),
                terminal=False,
                action=action.name,
                controller="primary",
                branches=dict(zip(observations, combo, strict=True)),
            )
    if not yielded:
        absent[key] = None


def _search(
    contract: TransitionContract,
    worlds: frozenset[World],
    budget: tuple[int, ...],
    steps: int,
    controller: Controller,
    meter: Meter,
    memo: Memo,
) -> PolicyNode | None:
    encoded = tuple(belief_keys(worlds))
    meter.tick(encoded, contract)
    key = (controller, encoded, budget, steps)
    if key in memo:
        return memo[key]
    deadline = contract.deadline if controller == "primary" else _examiner_deadline(contract)
    if _is_goal(contract, worlds, controller):
        if controller == "primary" and not _primary_terminal_allowed(contract, worlds, meter, memo):
            pass
        else:
            node = PolicyNode(belief=list(encoded), terminal=True)
            memo[key] = node
            return node
    if steps >= deadline:
        meter.hit_deadline = True
        memo[key] = None
        return None
    order = contract.resource_order() if controller == "primary" else contract.examiner_resource_order()
    actions = sorted(
        (action for action in contract.actions if action.controller == controller),
        key=lambda action: (sum(action.cost.values()), action.name),
    )
    for action in actions:
        branches = apply_action(contract, worlds, action.name)
        if branches is None:
            continue
        if not contract.partial_observability and any(len({item[0] for item in group}) > 1 for group in branches.values()):
            continue
        paid = subtract(order, budget, action.cost)
        if paid is None:
            continue
        chosen: dict[str, PolicyNode] = {}
        failed = False
        for observation in sorted(branches):
            child = _search(contract, branches[observation], paid, steps + 1, controller, meter, memo)
            if child is None:
                failed = True
                break
            chosen[observation] = child
        if not failed:
            node = PolicyNode(
                belief=list(encoded),
                terminal=False,
                action=action.name,
                controller=controller,
                branches=chosen,
            )
            memo[key] = node
            return node
    memo[key] = None
    return None


def _examiner_deadline(contract: TransitionContract) -> int:
    if contract.examiner is None:
        return 0
    return contract.examiner.deadline


def _is_goal(contract: TransitionContract, worlds: frozenset[World], controller: Controller) -> bool:
    if controller == "examiner":
        if contract.examiner is None:
            return False
        goals = set(contract.examiner.goal_states)
        return all(state in goals for state, _disabled in worlds)
    return all(contract.is_goal_state(state) for state, _disabled in worlds)


def _primary_terminal_allowed(
    contract: TransitionContract,
    worlds: frozenset[World],
    meter: Meter,
    memo: Memo,
) -> bool:
    if contract.protected_distinctions and not _protection_ok(contract, [worlds]):
        if contract.recovery_requirement == "required":
            return False
    if contract.recovery_requirement != "required":
        return True
    return _examiner_status(contract, worlds, meter, memo)[0] == "feasible"


def _protection_ok(contract: TransitionContract, groups: list[frozenset[World]]) -> bool:
    if not contract.protected_distinctions:
        return True
    states = contract.state_map()
    for group in groups:
        present = {state for state, _disabled in group}
        for pair in contract.protected_distinctions:
            left, right = pair
            if left not in present or right not in present:
                continue
            if contract.protection_stage == "terminal":
                same = states[left].controller_observation == states[right].controller_observation
            else:
                same = states[left].examiner_observation == states[right].examiner_observation
            if same:
                return False
    return True


def _examiner_status(
    contract: TransitionContract,
    worlds: frozenset[World],
    meter: Meter,
    memo: Memo,
) -> tuple[ExamStatus, list[ExaminerCase]]:
    if contract.examiner is None:
        return "not_required", []
    cases: list[ExaminerCase] = []
    overall: CaseStatus = "feasible"
    initial = budget_tuple(contract.examiner_resource_order(), contract.examiner.budget)
    for observation, group in sorted(partition_examiner(contract, worlds).items()):
        policy = _search(contract, group, initial, 0, "examiner", meter, memo)
        status, singleton = _classify(contract, group, initial, policy, meter, memo)
        remaining = budget_dict(contract.examiner_resource_order(), initial)
        if policy is not None:
            remaining = budget_dict(
                contract.examiner_resource_order(),
                _remaining(contract, policy, group, initial, "examiner"),
            )
        cases.append(
            ExaminerCase(
                terminal_belief=belief_keys(group),
                examiner_observation=observation,
                status=status,
                policy=policy,
                remaining_worst=remaining,
                singleton_feasible=singleton,
            )
        )
        if status == "infeasible":
            overall = "infeasible"
        elif status == "ambiguous" and overall != "infeasible":
            overall = "ambiguous"
    return overall, cases


def _classify(
    contract: TransitionContract,
    worlds: frozenset[World],
    budget: tuple[int, ...],
    policy: PolicyNode | None,
    meter: Meter,
    memo: Memo,
) -> tuple[CaseStatus, bool]:
    if policy is not None:
        return "feasible", True
    singleton = True
    for world in sorted(worlds):
        if _search(contract, frozenset((world,)), budget, 0, "examiner", meter, memo) is None:
            singleton = False
            break
    if singleton and len(worlds) > 1:
        return "ambiguous", True
    return "infeasible", singleton


def _remaining(
    contract: TransitionContract,
    policy: PolicyNode,
    worlds: frozenset[World],
    budget: tuple[int, ...],
    controller: Controller,
) -> tuple[int, ...]:
    order = contract.resource_order() if controller == "primary" else contract.examiner_resource_order()
    if policy.terminal or policy.action is None:
        return budget
    action = contract.action_map()[policy.action]
    paid = subtract(order, budget, action.cost)
    if paid is None:
        return tuple(0 for _ in order)
    branches = apply_action(contract, worlds, policy.action)
    if branches is None:
        return paid
    child_budgets = [
        _remaining(contract, policy.branches[observation], branches[observation], paid, controller)
        for observation in sorted(branches)
        if observation in policy.branches
    ]
    return worst(order, child_budgets or [paid])


def _certificate(
    contract: TransitionContract,
    meter: Meter,
    policy: PolicyNode | None,
    reason: str,
    *,
    complete: bool,
    prepared: tuple[int, ...] | None = None,
) -> TransitionCertificate:
    order = contract.resource_order()
    examiner_order = contract.examiner_resource_order()
    prepared_budget = prepared if prepared is not None else budget_tuple(order, contract.budget)
    examiner_cases: list[ExaminerCase] = []
    examiner_status: ExamStatus = "not_required" if contract.examiner is None else "not_evaluated"
    second: SecondStatus = "not_applicable"
    second_cases: list[ExaminerCase] = []
    protection: ProtectStatus = "not_applicable"
    leaves = 0
    primary_remaining = prepared_budget
    after_recovery: tuple[int, ...] = budget_tuple(examiner_order, contract.examiner.budget) if contract.examiner else ()
    after_second: tuple[int, ...] | None = None
    if policy is not None:
        leaves = _leaves(policy)
        primary_remaining = _remaining(contract, policy, initial_worlds(contract), prepared_budget, "primary")
        traced = policy_terminals(contract, policy, initial_worlds(contract))
        protection = "preserved" if protection_holds(contract, traced) else "violated"
        if contract.examiner is not None:
            merged_status: CaseStatus = "feasible"
            collected: list[ExaminerCase] = []
            recovery_budgets: list[tuple[int, ...]] = []
            memo: Memo = {}
            initial = budget_tuple(examiner_order, contract.examiner.budget)
            for observation, information, group in group_histories(contract, traced):
                policy_case = _search(contract, group, initial, 0, "examiner", meter, memo)
                status, singleton = _classify(contract, group, initial, policy_case, meter, memo)
                remaining = budget_dict(examiner_order, initial)
                if policy_case is not None:
                    remaining = budget_dict(
                        examiner_order,
                        _remaining(contract, policy_case, group, initial, "examiner"),
                    )
                    recovery_budgets.append(budget_tuple(examiner_order, remaining))
                if status == "infeasible":
                    merged_status = "infeasible"
                elif status == "ambiguous" and merged_status != "infeasible":
                    merged_status = "ambiguous"
                collected.append(
                    ExaminerCase(
                        terminal_belief=belief_keys(group),
                        examiner_observation=observation,
                        information=information,
                        status=status,
                        policy=policy_case,
                        remaining_worst=remaining,
                        singleton_feasible=singleton,
                    )
                )
            examiner_cases = collected
            examiner_status = merged_status
            if recovery_budgets:
                after_recovery = worst(examiner_order, recovery_budgets)
            second, after_second, second_cases = _second_recovery(contract, examiner_cases, after_recovery, meter)
    plan_status = _overall_status(contract, policy, examiner_status, protection, second)
    depleted = [
        name
        for name, amount in budget_dict(examiner_order, after_recovery).items()
        if contract.examiner is not None and amount == 0 and contract.examiner.budget.get(name, 0) > 0
    ]
    reserve = ReserveLedger(
        preparation=dict(sorted(contract.preparation_cost.items())),
        primary_initial=budget_dict(order, prepared_budget),
        primary_remaining_worst=budget_dict(order, primary_remaining),
        examiner_initial=dict(sorted(contract.examiner.budget.items())) if contract.examiner else {},
        examiner_after_recovery_worst=budget_dict(examiner_order, after_recovery) if contract.examiner else {},
        examiner_after_second_recovery_worst=(
            budget_dict(examiner_order, after_second) if after_second is not None else None
        ),
        depleted=sorted(depleted),
    )
    return TransitionCertificate(
        schema_version="klein.transition.certificate.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_digest=contract.digest(),
        status=plan_status,
        optimality="feasible_not_optimal" if policy is not None else "not_applicable",
        search_complete=complete,
        explored_beliefs=len(meter.beliefs),
        expansions=meter.expansions,
        termination_reason=_stop_reason(reason),
        policy=policy,
        examiner_status=examiner_status,
        examiner_cases=examiner_cases,
        second_recovery_cases=second_cases,
        second_recovery_status=second,
        protection_status=protection,
        reserve=reserve,
        witness_leaves=leaves,
        infeasibility_independently_proved=False,
    )


def _second_recovery(
    contract: TransitionContract,
    cases: list[ExaminerCase],
    remaining: tuple[int, ...],
    meter: Meter,
) -> tuple[SecondStatus, tuple[int, ...] | None, list[ExaminerCase]]:
    if contract.examiner is None or not contract.relapse.enabled:
        return "not_applicable", None, []
    if any(case.status != "feasible" or case.policy is None for case in cases):
        return "not_applicable", None, []
    memo: Memo = {}
    overall: CaseStatus = "feasible"
    budgets: list[tuple[int, ...]] = []
    second_cases: list[ExaminerCase] = []
    order = contract.examiner_resource_order()
    for observation, information, group in relapsed_sets(contract, cases):
        policy = _search(contract, group, remaining, 0, "examiner", meter, memo)
        status, singleton = _classify(contract, group, remaining, policy, meter, memo)
        if status == "infeasible":
            overall = "infeasible"
        elif status == "ambiguous" and overall != "infeasible":
            overall = "ambiguous"
        spent = remaining
        if policy is not None:
            spent = _remaining(contract, policy, group, remaining, "examiner")
            budgets.append(spent)
        second_cases.append(
            ExaminerCase(
                terminal_belief=belief_keys(group),
                examiner_observation=observation,
                information=information,
                status=status,
                policy=policy,
                remaining_worst=budget_dict(order, spent),
                singleton_feasible=singleton,
            )
        )
    after = worst(order, budgets) if budgets else remaining
    return overall, after, second_cases


def _limit_certificate(
    contract: TransitionContract,
    meter: Meter,
    reason: str,
    prepared: tuple[int, ...] | None,
) -> TransitionCertificate:
    order = contract.resource_order()
    prepared_budget = prepared if prepared is not None else budget_tuple(order, contract.budget)
    examiner_order = contract.examiner_resource_order()
    examiner_budget = budget_tuple(examiner_order, contract.examiner.budget) if contract.examiner else ()
    reserve = ReserveLedger(
        preparation=dict(sorted(contract.preparation_cost.items())),
        primary_initial=budget_dict(order, prepared_budget),
        primary_remaining_worst=budget_dict(order, prepared_budget),
        examiner_initial=dict(sorted(contract.examiner.budget.items())) if contract.examiner else {},
        examiner_after_recovery_worst=budget_dict(examiner_order, examiner_budget) if contract.examiner else {},
        depleted=[],
    )
    return TransitionCertificate(
        schema_version="klein.transition.certificate.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_digest=contract.digest(),
        status="resource_limit",
        optimality="not_applicable",
        search_complete=False,
        explored_beliefs=len(meter.beliefs),
        expansions=meter.expansions,
        termination_reason=_stop_reason(reason),
        examiner_status="not_evaluated",
        second_recovery_status="not_applicable",
        protection_status="not_applicable",
        reserve=reserve,
        witness_leaves=0,
        infeasibility_independently_proved=False,
    )


def _leaves(policy: PolicyNode) -> int:
    if policy.terminal:
        return 1
    return sum(_leaves(child) for child in policy.branches.values())


def _stop_reason(reason: str) -> StopReason:
    return _STOP_REASONS.get(reason, "exhausted")


def _overall_status(
    contract: TransitionContract,
    policy: PolicyNode | None,
    examiner_status: str,
    protection: str,
    second: str,
) -> Literal["feasible", "infeasible", "ambiguous", "feasible_recovery_infeasible"]:
    if policy is None:
        return "infeasible"
    if protection == "violated" or examiner_status == "ambiguous":
        return "ambiguous"
    if examiner_status == "infeasible":
        return "feasible_recovery_infeasible"
    if (
        contract.recovery_requirement == "required"
        and contract.relapse.enabled
        and second not in {"feasible", "not_applicable"}
    ):
        return "feasible_recovery_infeasible"
    return "feasible"
