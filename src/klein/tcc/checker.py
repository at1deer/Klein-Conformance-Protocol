"""Scoped Transition Contract Calculus (TCC) — STRICTLY INDEPENDENT Certificate Checker.

Architectural invariant (matching KCP's independent verifier boundary):
- ZERO imports from `klein.tcc.engine` or `klein.sim`.
- Never runs a belief-space planner or searches for policies.
- Independently replays claimed primary policies, protected-distinction non-collision
  across all initial states, examiner prefix-belief recovery certificates, PDSW words,
  MIC leave-one-out certificates, and boundary-relative accounting conservation laws.
- Explicit non-claim: a PASS result certifies ONLY model-internal mathematical
  consistency of the planning certificate (`jurisdiction = "PLANNING_MODEL"`).
  It NEVER certifies physical substrate execution or hardware truth.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math
from typing import Any, Callable

from klein.tcc.model import (
    ActionDistributionAccounting,
    ExaminerSpec,
    ScopedChangingField,
    TCCCertificate,
    TCCMICCertificate,
)

STOP = None


@dataclass(frozen=True)
class VerificationResult:
    valid: bool
    reasons: tuple[str, ...]
    computed_budget: tuple[int, ...] | None = None
    jurisdiction: str = "PLANNING_MODEL"
    physical_execution_proved: bool = False


def _vec_plus(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(x + y for x, y in zip(a, b))


def _vec_join(vecs: list[tuple[int, ...]]) -> tuple[int, ...]:
    d = len(vecs[0])
    return tuple(max(v[i] for v in vecs) for i in range(d))


def _replay_policy_traces(
    table: dict[tuple[Any, int], tuple[tuple[Any, Any], ...]],
    costs: tuple[tuple[int, ...], ...],
    initial: frozenset[Any],
    safe: frozenset[Any],
    goal: frozenset[Any],
    policy: Any,
    horizon: int,
) -> tuple[bool, list[tuple[int, ...]], list[tuple[Any, tuple[Any, ...], Any]]]:
    """Trace-by-trace independent policy replay (no belief construction).

    Returns (ok, leaf_cost_vectors, visited_prefix_records) where each prefix record is
    `(initial_state, raw_history, current_state)`.
    """
    dim = len(costs[0])
    zero = (0,) * dim
    leaf_costs: list[tuple[int, ...]] = []
    prefix_records: list[tuple[Any, tuple[Any, ...], Any]] = []

    def walk(s0: Any, state: Any, p: Any, left: int, spent: tuple[int, ...], hist: tuple[Any, ...]) -> bool:
        if state not in safe:
            return False
        prefix_records.append((s0, hist, state))
        if p is STOP:
            if state not in goal:
                return False
            leaf_costs.append(spent)
            return True
        if left == 0:
            return False
        if not isinstance(p, tuple) or len(p) != 2:
            return False
        a, branches = p
        if not isinstance(a, int) or not (0 <= a < len(costs)):
            return False
        branch = dict(branches)
        if len(branch) != len(branches):
            return False
        outcomes = table.get((state, a), ())
        if not outcomes:
            return False
        for obs, nxt in outcomes:
            if obs not in branch:
                return False
            if not walk(s0, nxt, branch[obs], left - 1, _vec_plus(spent, costs[a]), hist + ((a, obs),)):
                return False
        return True

    for s0 in initial:
        if not walk(s0, s0, policy, horizon, zero, ()):
            return False, [], []
    return True, leaf_costs, prefix_records


def verify_tcc_certificate(
    field: ScopedChangingField,
    cert: TCCCertificate,
) -> VerificationResult:
    """Independently verify a TCCCertificate against a ScopedChangingField."""
    reasons: list[str] = []

    if cert.jurisdiction != "PLANNING_MODEL":
        reasons.append(f"invalid jurisdiction: {cert.jurisdiction}")
    if cert.physical_execution_proved is not False:
        reasons.append("certificate illegally claims physical execution proof")
    if cert.field_id != field.field_id:
        reasons.append(f"field_id mismatch: {cert.field_id} != {field.field_id}")
    if reasons:
        return VerificationResult(valid=False, reasons=tuple(reasons))

    # 1. Independently replay primary policy from every initial state
    ok, leaf_costs, prefix_records = _replay_policy_traces(
        field.transitions,
        field.costs,
        field.initial,
        field.safe,
        field.goal,
        cert.policy,
        cert.horizon,
    )
    if not ok or not leaf_costs:
        return VerificationResult(valid=False, reasons=("primary policy failed independent trace replay",))

    computed = _vec_join(leaf_costs)
    if computed != cert.budget_vector:
        return VerificationResult(
            valid=False,
            reasons=(f"budget mismatch: claimed {cert.budget_vector} != replayed {computed}",),
            computed_budget=computed,
        )

    # 2. Independently check protected-distinction non-collision at EVERY prefix history!
    if cert.protected_distinctions_enforced and field.protected_class is not None:
        by_hist_state: dict[tuple[tuple[Any, ...], Any], Any] = {}
        for s0, hist, state in prefix_records:
            cls_id = field.protected_class[s0]
            key = (hist, state)
            if key in by_hist_state and by_hist_state[key] != cls_id:
                return VerificationResult(
                    valid=False,
                    reasons=(f"protected-distinction collision at history {hist}, state {state}",),
                    computed_budget=computed,
                )
            by_hist_state[key] = cls_id

    # 3. Independently check Examiner prefix-level recovery certificates & reserve viability
    if field.examiner is not None:
        ex: ExaminerSpec = field.examiner
        ex_beliefs: dict[tuple[Any, ...], set[Any]] = defaultdict(set)
        for _s0, raw_hist, state in prefix_records:
            ex_hist = tuple((a, ex.disclose(o)) for (a, o) in raw_hist)
            ex_beliefs[ex_hist].add(state)

        for ex_hist, bel in sorted(ex_beliefs.items()):
            if ex_hist not in cert.examiner_recovery_policies:
                return VerificationResult(
                    valid=False,
                    reasons=(f"missing examiner recovery policy for transcript {ex_hist}",),
                    computed_budget=computed,
                )
            rec_pol = cert.examiner_recovery_policies[ex_hist]
            rec_ok, rec_costs, _ = _replay_policy_traces(
                ex.recovery_table,
                ex.recovery_costs,
                frozenset(bel),
                ex.safe,
                ex.recovered,
                rec_pol,
                ex.horizon,
            )
            if not rec_ok or not rec_costs:
                return VerificationResult(
                    valid=False,
                    reasons=(f"examiner recovery policy failed replay on transcript {ex_hist}",),
                    computed_budget=computed,
                )
            rec_budget = _vec_join(rec_costs)
            if ex.budget_cap is not None and any(rec_budget[i] > ex.budget_cap[i] for i in range(len(rec_budget))):
                return VerificationResult(
                    valid=False,
                    reasons=(f"examiner recovery budget {rec_budget} exceeds cap {ex.budget_cap}",),
                    computed_budget=computed,
                )

        if ex.c_max_reserve_drain is not None:
            expected_viable = (
                ex.refill_threshold is not None
                and ex.refill_amount is not None
                and ex.refill_threshold >= ex.c_max_reserve_drain
                and ex.refill_amount >= ex.c_max_reserve_drain
            )
            if cert.examiner_reserve_viable != expected_viable:
                return VerificationResult(
                    valid=False,
                    reasons=("examiner_reserve_viable claim contradicts Theorem 5.3 threshold check",),
                    computed_budget=computed,
                )

    # 4. Independently verify action-distribution conservation if attached
    if cert.accounting is not None:
        if not verify_accounting(cert.accounting):
            return VerificationResult(
                valid=False,
                reasons=("boundary-relative action-distribution accounting failed conservation check",),
                computed_budget=computed,
            )

    return VerificationResult(valid=True, reasons=(), computed_budget=computed)


def verify_pdsw_certificate(
    delta: tuple[tuple[int, ...], ...],
    blocks: tuple[frozenset[int], ...],
    word: tuple[int, ...],
    require_class_preserving: bool = False,
) -> bool:
    """Independent verifier for Protected-Distinction Synchronizing Words (TAE-002)."""
    block_of: dict[int, int] = {}
    for idx, blk in enumerate(blocks):
        for s in blk:
            block_of[s] = idx
    images = []
    for blk in blocks:
        cur = set(blk)
        for a in word:
            if not (0 <= a < len(delta[0])):
                return False
            cur = {delta[s][a] for s in cur}
        if len(cur) != 1:
            return False
        images.append(next(iter(cur)))
    if len(set(images)) != len(blocks):
        return False
    if require_class_preserving and len({block_of[q] for q in images}) != len(blocks):
        return False
    return True


def verify_accounting(acc: ActionDistributionAccounting) -> bool:
    """Independent checker for TAE-003 Conservation Inequality."""
    if acc.kappa_open_rigid is None or acc.kappa_open_rigid < 1:
        return False
    req = math.log2(acc.kappa_open_rigid)
    if acc.required_bits is None or abs(acc.required_bits - req) > 1e-9:
        return False
    if any(x < -1e-12 for x in (acc.b_init, acc.b_mat, acc.b_loc, acc.b_ext, acc.protected_erasure_bits)):
        return False
    total = acc.b_init + acc.b_mat + acc.b_loc + acc.b_ext
    expected_holds = (total >= req - 1e-12) and (acc.protected_erasure_bits == 0.0)
    return acc.conservation_holds == expected_holds and expected_holds


def verify_mic_certificate(
    cert: TCCMICCertificate,
    substrates: list[Any],
    find_common_policy_fn: Callable[[list[Any]], Any | None],
    check_single_fn: Callable[[Any, Any], bool],
) -> bool:
    """Independent verifier for Minimal Incompatibility Core certificates (TAE-004)."""
    if cert.jurisdiction != "PLANNING_MODEL" or not cert.core_indices:
        return False
    if find_common_policy_fn([substrates[i] for i in cert.core_indices]) is not None:
        return False
    for j in cert.core_indices:
        if j not in cert.leave_one_out_witnesses:
            return False
        w = cert.leave_one_out_witnesses[j]
        for i in cert.core_indices:
            if i == j:
                if check_single_fn(substrates[j], w):
                    return False
            else:
                if not check_single_fn(substrates[i], w):
                    return False
    return True
