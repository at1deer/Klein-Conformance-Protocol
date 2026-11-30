"""Scoped Transition Contract Calculus (TCC) — Hardened Independent Certificate Checker (TAE-008E).

Architectural invariants (matching KCP's independent verifier boundary):
- ZERO imports from `klein.tcc.engine` or `klein.sim`.
- NEVER trusts self-declared claims inside certificates without independent recomputation:
  1. Cryptographically verifies `cert.model_digest == field.canonical_digest()`.
  2. Independently replays primary policy traces and verifies exact worst-case budget.
  3. Enforces GLOBAL CROSS-BRANCH protected-distinction non-collision (both at every
     time step `t` AND across terminal states, even across separate observation branches!)
     when `protection_scope == "global_cross_branch"`.
  4. Independently computes ALL reachable examiner information sets under `ex.disclose`,
     requires EXACT transcript-key equality (rejecting both missing and extraneous keys!),
     replays every recovery policy, checks `ex.budget_cap`, AND verifies Theorem 5.3
     reserve viability directly from `field.examiner`.
  5. Independently recomputes `b_ext = log2(|replayed_obs_transcripts|)` and
     `protected_erasure_bits = H(Y | X_term)` from trace replay — REJECTING any
     self-declared accounting that understates external sensing or hides erasure!
     If a `rigid_reference_field` is provided, ALSO independently verifies
     `kappa_open_rigid` and `rigid_reference_model_digest`!
  6. Strictly separates verification of `INDIVIDUAL_FEASIBILITY`, `PARETO_OPTIMALITY`,
     `COMPLETE_POLICY_LANGUAGE`, and `MINIMAL_INCOMPATIBILITY` certificates!
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations, product
import math
from typing import Any, Callable

from klein.tcc.model import (
    ActionDistributionAccounting,
    ExaminerSpec,
    ScopedChangingField,
    TCCCertificate,
    TCCMICCertificate,
    TCCParetoFrontierCertificate,
    TCCPolicyLanguageCertificate,
)

STOP = None


@dataclass(frozen=True)
class VerificationResult:
    valid: bool
    reasons: tuple[str, ...]
    cert_kind: str = "UNKNOWN"
    computed_budget: tuple[int, ...] | None = None
    replayed_b_ext: float | None = None
    replayed_protected_erasure_bits: float | None = None
    rigid_reference_verified: bool = False
    jurisdiction: str = "PLANNING_MODEL"
    physical_execution_proved: bool = False


def _vec_plus(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(x + y for x, y in zip(a, b))


def _vec_join(vecs: list[tuple[int, ...]]) -> tuple[int, ...]:
    d = len(vecs[0])
    return tuple(max(v[i] for v in vecs) for i in range(d))


def _shannon_h(counts: Counter[Any]) -> float:
    tot = sum(counts.values())
    if tot == 0:
        return 0.0
    return -sum((c / tot) * math.log2(c / tot) for c in counts.values() if c > 0)


def _is_strict_nonneg_int(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def _replay_policy_traces(
    table: dict[tuple[Any, int], tuple[tuple[Any, Any], ...]],
    costs: tuple[tuple[int, ...], ...],
    initial: frozenset[Any],
    safe: frozenset[Any],
    goal: frozenset[Any],
    policy: Any,
    horizon: int,
) -> tuple[bool, list[tuple[int, ...]], list[tuple[Any, int, tuple[Any, ...], Any]], list[tuple[Any, Any]], frozenset[tuple[Any, ...]]]:
    """Trace-by-trace independent policy replay (zero belief construction)."""
    if not _is_strict_nonneg_int(horizon) or not costs:
        return False, [], [], [], frozenset()
    dim = len(costs[0])
    zero = (0,) * dim
    leaf_costs: list[tuple[int, ...]] = []
    prefix_records: list[tuple[Any, int, tuple[Any, ...], Any]] = []
    terminal_records: list[tuple[Any, Any]] = []
    obs_transcripts: set[tuple[Any, ...]] = set()

    def walk(
        s0: Any,
        state: Any,
        p: Any,
        step: int,
        left: int,
        spent: tuple[int, ...],
        hist: tuple[Any, ...],
        ohist: tuple[Any, ...],
    ) -> bool:
        if state not in safe:
            return False
        prefix_records.append((s0, step, hist, state))
        if p is STOP:
            if state not in goal:
                return False
            leaf_costs.append(spent)
            terminal_records.append((s0, state))
            obs_transcripts.add(ohist)
            return True
        if left == 0:
            return False
        if not isinstance(p, tuple) or len(p) != 2:
            return False
        a, branches = p
        if not _is_strict_nonneg_int(a) or a >= len(costs):
            return False
        if not isinstance(branches, tuple):
            return False
        branch: dict[Any, Any] = {}
        for item in branches:
            if not isinstance(item, tuple) or len(item) != 2:
                return False
            o_key, child_p = item
            if o_key in branch:
                return False  # reject duplicate observation keys!
            branch[o_key] = child_p
        outcomes = table.get((state, a), ())
        if not outcomes:
            return False
        for obs, nxt in outcomes:
            if obs not in branch:
                return False
            if not walk(s0, nxt, branch[obs], step + 1, left - 1, _vec_plus(spent, costs[a]), hist + ((a, obs),), ohist + (obs,)):
                return False
        return True

    for s0 in initial:
        if not walk(s0, s0, policy, 0, horizon, zero, (), ()):
            return False, [], [], [], frozenset()
    return True, leaf_costs, prefix_records, terminal_records, frozenset(obs_transcripts)


def _compute_terminal_protected_erasure(
    field: ScopedChangingField,
    terminal_records: list[tuple[Any, Any]],
) -> float:
    """Independently compute H(Y | X_term) over replayed terminal executions."""
    if field.protected_class is None or not terminal_records:
        return 0.0
    by_term: dict[Any, list[Any]] = defaultdict(list)
    for s0, tstate in terminal_records:
        by_term[tstate].append(field.protected_class[s0])
    tot = len(terminal_records)
    return sum((len(ys) / tot) * _shannon_h(Counter(ys)) for ys in by_term.values())


def _independent_open_loop_kappa(field: ScopedChangingField, horizon: int) -> int | None:
    """Independent covering-number check on a rigid reference field (deterministic dynamics)."""
    init_list = sorted(field.initial)
    n_a = len(field.actions)

    def succeeds(s0: Any, word: tuple[int, ...]) -> bool:
        cur = {s0}
        if not cur <= field.safe:
            return False
        for a in word:
            nxt: set[Any] = set()
            for s in cur:
                outs = field.transitions.get((s, a), ())
                if not outs:
                    return False
                for _o, ns in outs:
                    if ns not in field.safe:
                        return False
                    nxt.add(ns)
            cur = nxt
        return bool(cur) and cur <= field.goal

    basins: set[frozenset[Any]] = set()
    for length in range(horizon + 1):
        for w in product(range(n_a), repeat=length):
            cov = frozenset(s for s in init_list if succeeds(s, w))
            if cov:
                basins.add(cov)
    if not basins:
        return None
    maximal = [b for b in basins if not any(b < other for other in basins)]
    target = frozenset(init_list)
    if frozenset().union(*maximal) != target:
        return None
    for k in range(1, len(maximal) + 1):
        for combo in combinations(maximal, k):
            if frozenset().union(*combo) == target:
                return k
    return None


def verify_tcc_certificate(
    field: ScopedChangingField,
    cert: TCCCertificate,
    rigid_reference_field: ScopedChangingField | None = None,
) -> VerificationResult:
    """Independently verify a model-bound INDIVIDUAL_FEASIBILITY certificate."""
    reasons: list[str] = []

    if cert.jurisdiction != "PLANNING_MODEL":
        reasons.append(f"invalid jurisdiction: {cert.jurisdiction}")
    if cert.physical_execution_proved is not False:
        reasons.append("certificate illegally claims physical execution proof")
    if cert.cert_kind != "INDIVIDUAL_FEASIBILITY":
        reasons.append(f"verify_tcc_certificate requires cert_kind=INDIVIDUAL_FEASIBILITY, got {cert.cert_kind}")
    if cert.field_id != field.field_id:
        reasons.append(f"field_id mismatch: {cert.field_id} != {field.field_id}")
    expected_digest = field.canonical_digest()
    if cert.model_digest != expected_digest:
        reasons.append("model_digest mismatch: certificate is not bound to this exact ScopedChangingField")
    if not _is_strict_nonneg_int(cert.horizon):
        reasons.append("horizon must be a non-negative integer")
    if any(not _is_strict_nonneg_int(x) for x in cert.budget_vector):
        reasons.append("budget_vector entries must be non-negative integers")
    if reasons:
        return VerificationResult(valid=False, reasons=tuple(reasons), cert_kind=cert.cert_kind)

    # 1. Independently replay primary policy
    ok, leaf_costs, prefix_records, terminal_records, obs_transcripts = _replay_policy_traces(
        field.transitions,
        field.costs,
        field.initial,
        field.safe,
        field.goal,
        cert.policy,
        cert.horizon,
    )
    if not ok or not leaf_costs:
        return VerificationResult(
            valid=False,
            reasons=("primary policy failed independent trace replay",),
            cert_kind=cert.cert_kind,
        )

    computed = _vec_join(leaf_costs)
    if computed != cert.budget_vector:
        return VerificationResult(
            valid=False,
            reasons=(f"budget mismatch: claimed {cert.budget_vector} != replayed {computed}",),
            cert_kind=cert.cert_kind,
            computed_budget=computed,
        )

    replayed_b_ext = math.log2(len(obs_transcripts)) if obs_transcripts else 0.0
    replayed_erasure = _compute_terminal_protected_erasure(field, terminal_records)

    # 2. Independently verify protected-distinction non-collision according to declared scope
    if field.protected_class is not None:
        if cert.protection_scope == "none":
            return VerificationResult(
                valid=False,
                reasons=("field declares protected_class, but certificate sets protection_scope='none'",),
                cert_kind=cert.cert_kind,
                computed_budget=computed,
                replayed_b_ext=replayed_b_ext,
                replayed_protected_erasure_bits=replayed_erasure,
            )
        pc = field.protected_class
        if cert.protection_scope == "per_branch":
            by_hist_state: dict[tuple[tuple[Any, ...], Any], Any] = {}
            for s0, _step, hist, state in prefix_records:
                cls_id = pc[s0]
                key = (hist, state)
                if key in by_hist_state and by_hist_state[key] != cls_id:
                    return VerificationResult(
                        valid=False,
                        reasons=(f"per-branch protected-distinction collision at history {hist}, state {state}",),
                        cert_kind=cert.cert_kind,
                        computed_budget=computed,
                        replayed_b_ext=replayed_b_ext,
                        replayed_protected_erasure_bits=replayed_erasure,
                    )
                by_hist_state[key] = cls_id
        elif cert.protection_scope == "global_cross_branch":
            by_step_state: dict[tuple[int, Any], Any] = {}
            for s0, step, _hist, state in prefix_records:
                cls_id = pc[s0]
                key = (step, state)
                if key in by_step_state and by_step_state[key] != cls_id:
                    return VerificationResult(
                        valid=False,
                        reasons=(f"global cross-branch protected-distinction collision at step {step}, state {state}",),
                        cert_kind=cert.cert_kind,
                        computed_budget=computed,
                        replayed_b_ext=replayed_b_ext,
                        replayed_protected_erasure_bits=replayed_erasure,
                    )
                by_step_state[key] = cls_id
            by_term_state: dict[Any, Any] = {}
            for s0, tstate in terminal_records:
                cls_id = pc[s0]
                if tstate in by_term_state and by_term_state[tstate] != cls_id:
                    return VerificationResult(
                        valid=False,
                        reasons=(f"global cross-branch terminal protected-distinction collision at state {tstate}",),
                        cert_kind=cert.cert_kind,
                        computed_budget=computed,
                        replayed_b_ext=replayed_b_ext,
                        replayed_protected_erasure_bits=replayed_erasure,
                    )
                by_term_state[tstate] = cls_id
            if replayed_erasure > 1e-12:
                return VerificationResult(
                    valid=False,
                    reasons=(f"replayed terminal protected erasure {replayed_erasure} > 0",),
                    cert_kind=cert.cert_kind,
                    computed_budget=computed,
                    replayed_b_ext=replayed_b_ext,
                    replayed_protected_erasure_bits=replayed_erasure,
                )
        else:
            return VerificationResult(valid=False, reasons=(f"invalid protection_scope: {cert.protection_scope}",))

    # 3. Independently verify Examiner prefix-level recovery & Theorem 5.3 reserve viability
    if field.examiner is not None:
        ex: ExaminerSpec = field.examiner
        ex_beliefs: dict[tuple[Any, ...], set[Any]] = defaultdict(set)
        for _s0, _step, raw_hist, state in prefix_records:
            ex_hist = tuple((a, ex.disclose(o)) for (a, o) in raw_hist)
            ex_beliefs[ex_hist].add(state)

        claimed_keys = set(cert.examiner_recovery_policies.keys())
        actual_keys = set(ex_beliefs.keys())
        if claimed_keys != actual_keys:
            missing = sorted(actual_keys - claimed_keys)
            extra = sorted(claimed_keys - actual_keys)
            return VerificationResult(
                valid=False,
                reasons=(f"examiner transcript key mismatch: missing={missing}, extra={extra}",),
                cert_kind=cert.cert_kind,
                computed_budget=computed,
                replayed_b_ext=replayed_b_ext,
                replayed_protected_erasure_bits=replayed_erasure,
            )

        for ex_hist, bel in sorted(ex_beliefs.items()):
            rec_pol = cert.examiner_recovery_policies[ex_hist]
            rec_ok, rec_costs, _, _, _ = _replay_policy_traces(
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
                    cert_kind=cert.cert_kind,
                    computed_budget=computed,
                    replayed_b_ext=replayed_b_ext,
                    replayed_protected_erasure_bits=replayed_erasure,
                )
            rec_budget = _vec_join(rec_costs)
            if ex.budget_cap is not None and any(rec_budget[i] > ex.budget_cap[i] for i in range(len(rec_budget))):
                return VerificationResult(
                    valid=False,
                    reasons=(f"examiner recovery budget {rec_budget} exceeds cap {ex.budget_cap}",),
                    cert_kind=cert.cert_kind,
                    computed_budget=computed,
                    replayed_b_ext=replayed_b_ext,
                    replayed_protected_erasure_bits=replayed_erasure,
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
                    reasons=("examiner_reserve_viable contradicts Theorem 5.3 reserve threshold check",),
                    cert_kind=cert.cert_kind,
                    computed_budget=computed,
                    replayed_b_ext=replayed_b_ext,
                    replayed_protected_erasure_bits=replayed_erasure,
                )

    # 4. Independently verify accounting against ACTUAL replayed b_ext & protected erasure!
    rigid_verified = False
    if cert.accounting is not None:
        acc_ok, acc_reasons, rigid_verified = verify_accounting_against_replay(
            cert.accounting,
            replayed_b_ext=replayed_b_ext,
            replayed_erasure=replayed_erasure,
            field=field,
            horizon=cert.horizon,
            rigid_reference_field=rigid_reference_field,
        )
        if not acc_ok:
            return VerificationResult(
                valid=False,
                reasons=acc_reasons,
                cert_kind=cert.cert_kind,
                computed_budget=computed,
                replayed_b_ext=replayed_b_ext,
                replayed_protected_erasure_bits=replayed_erasure,
                rigid_reference_verified=rigid_verified,
            )

    return VerificationResult(
        valid=True,
        reasons=(),
        cert_kind=cert.cert_kind,
        computed_budget=computed,
        replayed_b_ext=replayed_b_ext,
        replayed_protected_erasure_bits=replayed_erasure,
        rigid_reference_verified=rigid_verified,
    )


def verify_accounting_against_replay(
    acc: ActionDistributionAccounting,
    replayed_b_ext: float,
    replayed_erasure: float,
    field: ScopedChangingField | None = None,
    horizon: int | None = None,
    rigid_reference_field: ScopedChangingField | None = None,
) -> tuple[bool, tuple[str, ...], bool]:
    """Never trust self-declared accounting! Independently check against trace replay
    and (when provided) the rigid reference field's actual covering number!
    """
    reasons: list[str] = []
    if not _is_strict_nonneg_int(acc.kappa_open_rigid) or acc.kappa_open_rigid < 1:
        reasons.append("invalid kappa_open_rigid")
        return False, tuple(reasons), False
    req = math.log2(acc.kappa_open_rigid)
    if abs(acc.required_bits - req) > 1e-9:
        reasons.append(f"required_bits {acc.required_bits} != log2({acc.kappa_open_rigid})")
    if any(x < -1e-12 for x in (acc.b_init, acc.delta_H0_contraction, acc.b_loc, acc.b_ext, acc.protected_erasure_bits)):
        reasons.append("negative non-reversible accounting component")
    # Note: delta_irrel_reversible CAN in general be negative (if a bad transform splits basins),
    # so only check finite real number for it!
    if not math.isfinite(acc.delta_irrel_reversible):
        reasons.append("non-finite delta_irrel_reversible")

    # CRITICAL SECURITY CHECK: compare declared b_ext & erasure against INDEPENDENT REPLAY!
    if abs(acc.b_ext - replayed_b_ext) > 1e-9:
        reasons.append(f"declared b_ext={acc.b_ext} contradicts replayed external transcript bits={replayed_b_ext}")
    if abs(acc.protected_erasure_bits - replayed_erasure) > 1e-9:
        reasons.append(f"declared protected_erasure_bits={acc.protected_erasure_bits} contradicts replayed H(Y|X_term)={replayed_erasure}")

    # Verify cut_id binding if field has a boundary_cut
    if field is not None and field.boundary_cut is not None and acc.cut_id != field.boundary_cut.cut_id:
        reasons.append(f"accounting cut_id {acc.cut_id} != field.boundary_cut.cut_id {field.boundary_cut.cut_id}")

    # If a rigid reference field is supplied, INDEPENDENTLY verify its digest and kappa_open!
    rigid_verified = False
    if rigid_reference_field is not None:
        if horizon is None:
            reasons.append("horizon required to verify rigid_reference_field")
        else:
            ref_digest = rigid_reference_field.canonical_digest()
            if acc.rigid_reference_model_digest != ref_digest:
                reasons.append("rigid_reference_model_digest mismatch")
            actual_kappa = _independent_open_loop_kappa(rigid_reference_field, horizon)
            if actual_kappa != acc.kappa_open_rigid:
                reasons.append(f"claimed kappa_open_rigid={acc.kappa_open_rigid} != independently computed {actual_kappa}")
            else:
                rigid_verified = True

    total = acc.b_init + acc.delta_H0_contraction + acc.delta_irrel_reversible + acc.b_loc + acc.b_ext
    expected_holds = (total >= req - 1e-12) and (acc.protected_erasure_bits <= 1e-12)
    if acc.conservation_holds != expected_holds or not expected_holds:
        reasons.append("action-distribution conservation inequality failed or mismatched")

    return (len(reasons) == 0), tuple(reasons), rigid_verified


def verify_accounting(acc: ActionDistributionAccounting) -> bool:
    """Standalone arithmetic consistency check (ONLY checks internal arithmetic, NOT replay!).
    Prefer `verify_accounting_against_replay` or `verify_tcc_certificate` for full verification.
    """
    if not _is_strict_nonneg_int(acc.kappa_open_rigid) or acc.kappa_open_rigid < 1:
        return False
    req = math.log2(acc.kappa_open_rigid)
    if abs(acc.required_bits - req) > 1e-9:
        return False
    if any(x < -1e-12 for x in (acc.b_init, acc.delta_H0_contraction, acc.b_loc, acc.b_ext, acc.protected_erasure_bits)):
        return False
    total = acc.b_init + acc.delta_H0_contraction + acc.delta_irrel_reversible + acc.b_loc + acc.b_ext
    expected_holds = (total >= req - 1e-12) and (acc.protected_erasure_bits <= 1e-12)
    return acc.conservation_holds == expected_holds and expected_holds


def verify_pareto_optimality_certificate(
    field: ScopedChangingField,
    cert: TCCParetoFrontierCertificate,
    obs_alphabet: tuple[Any, ...],
) -> VerificationResult:
    """Independently verify a PARETO_OPTIMALITY certificate against exhaustive policy
    enumeration over bounded Pi_h(actions, obs_alphabet) (proving BOTH soundness of
    every member certificate AND completeness/non-dominance of the full frontier!).
    """
    if cert.cert_kind != "PARETO_OPTIMALITY" or cert.jurisdiction != "PLANNING_MODEL" or cert.physical_execution_proved is not False:
        return VerificationResult(valid=False, reasons=("invalid Pareto certificate header",), cert_kind=cert.cert_kind)
    if cert.model_digest != field.canonical_digest():
        return VerificationResult(valid=False, reasons=("Pareto certificate model_digest mismatch",), cert_kind=cert.cert_kind)

    claimed_vecs: set[tuple[int, ...]] = set()
    for mc in cert.member_certificates:
        vr = verify_tcc_certificate(field, mc)
        if not vr.valid:
            return VerificationResult(valid=False, reasons=("member feasibility cert failed",) + vr.reasons, cert_kind=cert.cert_kind)
        if mc.horizon != cert.horizon or mc.protection_scope != cert.protection_scope:
            return VerificationResult(valid=False, reasons=("member cert horizon/scope mismatch",), cert_kind=cert.cert_kind)
        claimed_vecs.add(mc.budget_vector)

    # Independently enumerate ALL policies in Pi_h(actions, obs_alphabet) to verify no dominating or missing point exists!
    n_a = len(field.actions)

    def enum_all(h: int) -> tuple[Any, ...]:
        if h == 0:
            return (STOP,)
        ch = enum_all(h - 1)
        return (STOP,) + tuple(
            (a, tuple(zip(obs_alphabet, tup)))
            for a in range(n_a)
            for tup in product(ch, repeat=len(obs_alphabet))
        )

    def examiner_recoverable_independent(ex: ExaminerSpec, bel: frozenset[Any]) -> bool:
        # Independent bounded-horizon check for examiner recoverability
        ex_obs = sorted({o for outs in ex.recovery_table.values() for o, _ in outs} | {0})
        n_ea = len(ex.recovery_costs)

        def enum_ex(h: int) -> tuple[Any, ...]:
            if h == 0:
                return (STOP,)
            ch = enum_ex(h - 1)
            return (STOP,) + tuple(
                (a, tuple(zip(ex_obs, tup)))
                for a in range(n_ea)
                for tup in product(ch, repeat=len(ex_obs))
            )

        for ep in enum_ex(ex.horizon):
            ok_e, costs_e, _, _, _ = _replay_policy_traces(
                ex.recovery_table, ex.recovery_costs, bel, ex.safe, ex.recovered, ep, ex.horizon
            )
            if ok_e and costs_e:
                vb = _vec_join(costs_e)
                if ex.budget_cap is None or all(vb[i] <= ex.budget_cap[i] for i in range(len(vb))):
                    return True
        return False

    all_valid_vecs: set[tuple[int, ...]] = set()
    for p in enum_all(cert.horizon):
        ok, lcosts, pref, term, _tr = _replay_policy_traces(
            field.transitions, field.costs, field.initial, field.safe, field.goal, p, cert.horizon
        )
        if not ok or not lcosts:
            continue
        # Check protection scope
        if field.protected_class is not None and cert.protection_scope == "global_cross_branch":
            pc = field.protected_class
            by_ss: dict[tuple[int, Any], Any] = {}
            by_ts: dict[Any, Any] = {}
            coll = False
            for s0, step, _h, st in pref:
                k = (step, st)
                if k in by_ss and by_ss[k] != pc[s0]:
                    coll = True
                    break
                by_ss[k] = pc[s0]
            if not coll:
                for s0, ts in term:
                    if ts in by_ts and by_ts[ts] != pc[s0]:
                        coll = True
                        break
                    by_ts[ts] = pc[s0]
            if coll:
                continue
        elif field.protected_class is not None and cert.protection_scope == "per_branch":
            pc = field.protected_class
            by_hs: dict[tuple[tuple[Any, ...], Any], Any] = {}
            coll = False
            for s0, _step, hst, st in pref:
                k = (hst, st)
                if k in by_hs and by_hs[k] != pc[s0]:
                    coll = True
                    break
                by_hs[k] = pc[s0]
            if coll:
                continue

        if field.examiner is not None:
            ex = field.examiner
            ex_bels: dict[tuple[Any, ...], set[Any]] = defaultdict(set)
            for _s0, _step, raw_h, st in pref:
                ex_bels[tuple((a, ex.disclose(o)) for a, o in raw_h)].add(st)
            if not all(examiner_recoverable_independent(ex, frozenset(b)) for b in ex_bels.values()):
                continue
        all_valid_vecs.add(_vec_join(lcosts))

    true_pareto = {
        v for v in all_valid_vecs
        if not any(u != v and all(a <= b for a, b in zip(u, v)) for u in all_valid_vecs)
    }
    if claimed_vecs != true_pareto:
        return VerificationResult(
            valid=False,
            reasons=(f"Pareto frontier mismatch: claimed {sorted(claimed_vecs)} != true {sorted(true_pareto)}",),
            cert_kind=cert.cert_kind,
        )
    return VerificationResult(valid=True, reasons=(), cert_kind=cert.cert_kind)


def verify_policy_language_certificate(
    field: ScopedChangingField,
    cert: TCCPolicyLanguageCertificate,
) -> VerificationResult:
    """Independently verify BOTH soundness (every claimed policy passes) AND completeness
    (every omitted policy in Pi_h fails) of a COMPLETE_POLICY_LANGUAGE certificate.
    """
    if cert.cert_kind != "COMPLETE_POLICY_LANGUAGE" or cert.model_digest != field.canonical_digest():
        return VerificationResult(valid=False, reasons=("invalid policy-language certificate header/digest",), cert_kind=cert.cert_kind)
    n_a = len(field.actions)

    def enum_all(h: int) -> tuple[Any, ...]:
        if h == 0:
            return (STOP,)
        ch = enum_all(h - 1)
        return (STOP,) + tuple(
            (a, tuple(zip(cert.obs_alphabet, tup)))
            for a in range(n_a)
            for tup in product(ch, repeat=len(cert.obs_alphabet))
        )

    for p in enum_all(cert.horizon):
        ok, lcosts, pref, term, _tr = _replay_policy_traces(
            field.transitions, field.costs, field.initial, field.safe, field.goal, p, cert.horizon
        )
        valid_p = ok and bool(lcosts)
        if valid_p and field.protected_class is not None and cert.protection_scope == "global_cross_branch":
            pc = field.protected_class
            by_ss: dict[tuple[int, Any], Any] = {}
            by_ts: dict[Any, Any] = {}
            for s0, step, _h, st in pref:
                if (step, st) in by_ss and by_ss[(step, st)] != pc[s0]:
                    valid_p = False
                    break
                by_ss[(step, st)] = pc[s0]
            if valid_p:
                for s0, ts in term:
                    if ts in by_ts and by_ts[ts] != pc[s0]:
                        valid_p = False
                        break
                    by_ts[ts] = pc[s0]
        if valid_p != (p in cert.accepted_policies):
            return VerificationResult(
                valid=False,
                reasons=(f"policy language discrepancy on policy {p}: true={valid_p}, claimed={p in cert.accepted_policies}",),
                cert_kind=cert.cert_kind,
            )
    return VerificationResult(valid=True, reasons=(), cert_kind=cert.cert_kind)


def verify_pdsw_certificate(
    delta: tuple[tuple[int, ...], ...],
    blocks: tuple[frozenset[int], ...],
    word: tuple[int, ...],
    require_class_preserving: bool = False,
) -> bool:
    block_of: dict[int, int] = {}
    for idx, blk in enumerate(blocks):
        for s in blk:
            block_of[s] = idx
    images = []
    for blk in blocks:
        cur = set(blk)
        for a in word:
            if not _is_strict_nonneg_int(a) or a >= len(delta[0]):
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


def verify_mic_certificate(
    cert: TCCMICCertificate,
    substrates: list[Any],
    find_common_policy_fn: Callable[[list[Any]], Any | None],
    check_single_fn: Callable[[Any, Any], bool],
) -> bool:
    if cert.cert_kind != "MINIMAL_INCOMPATIBILITY" or cert.jurisdiction != "PLANNING_MODEL" or cert.physical_execution_proved is not False:
        return False
    if not cert.core_indices or len(set(cert.core_indices)) != len(cert.core_indices):
        return False
    if set(cert.leave_one_out_witnesses.keys()) != set(cert.core_indices):
        return False
    if find_common_policy_fn([substrates[i] for i in cert.core_indices]) is not None:
        return False
    for j in cert.core_indices:
        w = cert.leave_one_out_witnesses[j]
        for i in cert.core_indices:
            if i == j:
                if check_single_fn(substrates[j], w):
                    return False
            else:
                if not check_single_fn(substrates[i], w):
                    return False
    return True
