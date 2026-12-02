"""Scoped Transition Contract Calculus (TCC) — Hardened Reference Engine (TAE-008E).

Repairs & enhancements from TAE-008 audit:
1. Full cryptographic `model_digest` binding on every generated certificate.
2. Sound & COMPLETE handling of NON-RECTANGULAR TCC constraints (008B/008E):
   - Global cross-branch protected-distinction non-collision (`protection_scope="global_cross_branch"`)
   - Aliased/redacted independent examiners (where per-branch belief-DP loses rectangularity!)
   When non-rectangular constraints are active, the solver enumerates all locally-safe
   observation-branching policies (preserving tied-cost alternatives!) and filters globally
   before Pareto pruning — eliminating the v1 completeness bug!
3. Repaired 008C boundary-relative accounting separating `delta_H0_contraction` from
   `delta_irrel_reversible`, with actual replayed `b_ext` and `protected_erasure_bits`.
4. Explicit certificate generators for `INDIVIDUAL_FEASIBILITY`, `PARETO_OPTIMALITY`,
   `COMPLETE_POLICY_LANGUAGE`, and `MINIMAL_INCOMPATIBILITY`.

Strict separation: `checker.py` NEVER imports this module.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from functools import lru_cache
from itertools import combinations, product
import math
from typing import Any, Callable

from klein.tcc.model import (
    ActionDistributionAccounting,
    ExaminerSpec,
    ProtectionScope,
    ScopedChangingField,
    TCCCertificate,
    TCCMICCertificate,
    TCCParetoFrontierCertificate,
    TCCPolicyLanguageCertificate,
)

STOP = None


def pareto(vectors: Any) -> frozenset[tuple[int, ...]]:
    vals = set(vectors)
    return frozenset(
        v for v in vals
        if not any(u != v and all(a <= b for a, b in zip(u, v)) for u in vals)
    )


def vec_plus(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(x + y for x, y in zip(a, b))


def vec_join(vectors: list[tuple[int, ...]]) -> tuple[int, ...]:
    d = len(vectors[0])
    return tuple(max(v[i] for v in vectors) for i in range(d))


def _shannon_h(counts: Counter[Any]) -> float:
    tot = sum(counts.values())
    if tot == 0:
        return 0.0
    return -sum((c / tot) * math.log2(c / tot) for c in counts.values() if c > 0)


# =============================================================================
# 1. Examiner Recovery Solver & Reserve Viability (Theorem 5.3)
# =============================================================================

def check_reserve_viability(examiner: ExaminerSpec) -> bool | None:
    if examiner.c_max_reserve_drain is None:
        return None
    if examiner.refill_threshold is None or examiner.refill_amount is None:
        return False
    return (
        examiner.refill_threshold >= examiner.c_max_reserve_drain
        and examiner.refill_amount >= examiner.c_max_reserve_drain
    )


def solve_examiner_recovery(examiner: ExaminerSpec, belief: frozenset[Any]) -> dict[tuple[int, ...], Any]:
    dim = len(examiner.recovery_costs[0]) if examiner.recovery_costs else 3
    zero = (0,) * dim

    @lru_cache(None)
    def visit(b: frozenset[Any], h: int) -> dict[tuple[int, ...], Any]:
        if not b or not b <= examiner.safe:
            return {}
        if b <= examiner.recovered:
            return {zero: STOP}
        if h == 0:
            return {}
        cands: dict[tuple[int, ...], Any] = {}
        for a, cost in enumerate(examiner.recovery_costs):
            if any(not examiner.recovery_table.get((s, a), ()) for s in b):
                continue
            groups: dict[Any, set[Any]] = defaultdict(set)
            for s in b:
                for o, nxt in examiner.recovery_table[(s, a)]:
                    groups[o].add(nxt)
            obs_list = sorted(groups)
            children = [visit(frozenset(groups[o]), h - 1) for o in obs_list]
            if not all(children):
                continue
            for combo in product(*(tuple(d.items()) for d in children)):
                v = vec_plus(cost, vec_join([item[0] for item in combo]))
                if examiner.budget_cap is None or all(v[i] <= examiner.budget_cap[i] for i in range(len(v))):
                    cands[v] = (a, tuple((o, item[1]) for o, item in zip(obs_list, combo)))
        return {v: cands[v] for v in pareto(cands)}

    return visit(frozenset(belief), examiner.horizon)


# =============================================================================
# 2. Sound & Complete Scoped Field Solver (Handles Non-Rectangular Constraints!)
# =============================================================================

def _simulate_policy_full(field: ScopedChangingField, policy: Any, horizon: int):
    """Simulate a candidate policy across ALL initial states and collect:
    (ok, worst_cost, prefix_records, terminal_records, obs_transcripts)
    where prefix_records = list of (s0, step_t, raw_hist, state)
    and terminal_records = list of (s0, terminal_state).
    """
    dim = len(field.costs[0])
    zero = (0,) * dim
    leaf_costs: list[tuple[int, ...]] = []
    prefix_records: list[tuple[Any, int, tuple[Any, ...], Any]] = []
    terminal_records: list[tuple[Any, Any]] = []
    transcripts: set[tuple[Any, ...]] = set()

    def walk(s0: Any, state: Any, p: Any, step: int, left: int, spent: tuple[int, ...], hist: tuple[Any, ...], ohist: tuple[Any, ...]) -> bool:
        if state not in field.safe:
            return False
        prefix_records.append((s0, step, hist, state))
        if p is STOP:
            if state not in field.goal:
                return False
            leaf_costs.append(spent)
            terminal_records.append((s0, state))
            transcripts.add(ohist)
            return True
        if left == 0:
            return False
        a, branches = p
        bmap = dict(branches)
        outs = field.transitions.get((state, a), ())
        if not outs:
            return False
        for o, nxt in outs:
            if o not in bmap:
                return False
            if not walk(s0, nxt, bmap[o], step + 1, left - 1, vec_plus(spent, field.costs[a]), hist + ((a, o),), ohist + (o,)):
                return False
        return True

    for s0 in field.initial:
        if not walk(s0, s0, policy, 0, horizon, zero, (), ()):
            return False, None, [], [], frozenset()
    return True, vec_join(leaf_costs), prefix_records, terminal_records, frozenset(transcripts)


def _check_protection(
    field: ScopedChangingField,
    prefix_records: list[tuple[Any, int, tuple[Any, ...], Any]],
    terminal_records: list[tuple[Any, Any]],
    scope: ProtectionScope,
) -> bool:
    if scope == "none" or field.protected_class is None:
        return True
    pc = field.protected_class
    if scope == "per_branch":
        seen: dict[tuple[tuple[Any, ...], Any], Any] = {}
        for s0, _step, hist, state in prefix_records:
            cls_id = pc[s0]
            key = (hist, state)
            if key in seen and seen[key] != cls_id:
                return False
            seen[key] = cls_id
        return True
    if scope == "global_cross_branch":
        # Check BOTH step-synchronized global non-collision AND terminal global non-collision
        # across ALL execution branches regardless of observation history!
        by_step_state: dict[tuple[int, Any], Any] = {}
        for s0, step, _hist, state in prefix_records:
            cls_id = pc[s0]
            key = (step, state)
            if key in by_step_state and by_step_state[key] != cls_id:
                return False
            by_step_state[key] = cls_id
        by_term_state: dict[Any, Any] = {}
        for s0, tstate in terminal_records:
            cls_id = pc[s0]
            if tstate in by_term_state and by_term_state[tstate] != cls_id:
                return False
            by_term_state[tstate] = cls_id
        return True
    raise ValueError(f"Unknown protection_scope: {scope}")


def _audit_examiner_for_records(
    field: ScopedChangingField,
    prefix_records: list[tuple[Any, int, tuple[Any, ...], Any]],
) -> tuple[bool, dict[tuple[Any, ...], Any], bool | None]:
    if field.examiner is None:
        return True, {}, None
    ex = field.examiner
    ex_beliefs: dict[tuple[Any, ...], set[Any]] = defaultdict(set)
    for _s0, _step, raw_hist, state in prefix_records:
        ex_hist = tuple((a, ex.disclose(o)) for (a, o) in raw_hist)
        ex_beliefs[ex_hist].add(state)
    rec_policies: dict[tuple[Any, ...], Any] = {}
    for ex_hist, bel in sorted(ex_beliefs.items()):
        rf = solve_examiner_recovery(ex, frozenset(bel))
        if not rf:
            return False, {}, check_reserve_viability(ex)
        best_v = sorted(rf)[0]
        rec_policies[ex_hist] = rf[best_v]
    return True, rec_policies, check_reserve_viability(ex)


def _needs_nonrectangular_enumeration(
    field: ScopedChangingField,
    protection_scope: ProtectionScope,
    enforce_examiner: bool,
) -> bool:
    """Detect whether active TCC constraints can destroy subtree-exchange closure (TAE-008B)."""
    if protection_scope == "global_cross_branch" and field.protected_class is not None:
        if len({field.protected_class[s] for s in field.initial}) > 1:
            return True
    if enforce_examiner and field.examiner is not None:
        # Non-injective (aliased/redacted) disclosure couples separate observation branches!
        if field.examiner.disclose_map is not None:
            vals = list(field.examiner.disclose_map.values())
            if len(vals) != len(set(vals)):
                return True
        return True  # conservative: always enumerate all locally-safe policies when examiner active
    return False


def _enumerate_locally_safe_policies(field: ScopedChangingField, horizon: int) -> list[tuple[tuple[int, ...], Any]]:
    """Enumerate ALL locally-safe, goal-reaching horizon-h policies via recursive belief-DP
    WITHOUT prematurely collapsing tied-cost policies (ensuring completeness under
    non-rectangular global protected distinctions and aliased examiners!).
    """
    dim = len(field.costs[0])
    zero = (0,) * dim

    @lru_cache(None)
    def visit(belief: frozenset[tuple[Any, Any]], h: int) -> tuple[tuple[tuple[int, ...], Any], ...]:
        if not belief or not belief <= field.safe:
            return ()
        out: list[tuple[tuple[int, ...], Any]] = []
        if belief <= field.goal:
            out.append((zero, STOP))
        if h == 0:
            return tuple(out)
        for a, cost in enumerate(field.costs):
            if any(not field.transitions.get((st, a), ()) for st in belief):
                continue
            groups: dict[Any, set[tuple[Any, Any]]] = defaultdict(set)
            for st in belief:
                for o, nxt in field.transitions[(st, a)]:
                    groups[o].add(nxt)
            obs_list = sorted(groups)
            child_lists = [visit(frozenset(groups[o]), h - 1) for o in obs_list]
            if not all(child_lists):
                continue
            for combo in product(*child_lists):
                v = vec_plus(cost, vec_join([item[0] for item in combo]))
                pol = (a, tuple((o, item[1]) for o, item in zip(obs_list, combo)))
                out.append((v, pol))
        return tuple(out)

    return list(visit(field.initial, horizon))


def solve_scoped_field(
    field: ScopedChangingField,
    horizon: int,
    protection_scope: ProtectionScope = "global_cross_branch",
    enforce_examiner: bool = True,
    attach_accounting: ActionDistributionAccounting | None = None,
) -> list[TCCCertificate]:
    """Synthesize Pareto-optimal TCCCertificates (each typed `INDIVIDUAL_FEASIBILITY`)
    with cryptographic `model_digest` binding, sound & complete under BOTH rectangular
    and non-rectangular TCC constraints!
    """
    field.validate_model_wellformed()
    if type(horizon) is not int or horizon < 0:
        raise ValueError("horizon must be a non-negative integer")
    if protection_scope not in {"none", "per_branch", "global_cross_branch"} or (field.protected_class is not None and protection_scope == "none"):
        raise ValueError("invalid protection scope for field")
    if field.examiner is not None and not enforce_examiner:
        raise ValueError("cannot omit a declared examiner in a certificate; use a separately scoped model")
    eff_scope: ProtectionScope = "none" if field.protected_class is None else protection_scope
    digest = field.canonical_digest()

    if _needs_nonrectangular_enumeration(field, eff_scope, enforce_examiner):
        # Sound & COMPLETE path for non-rectangular TCC constraints (008B / 008E)!
        raw_candidates = _enumerate_locally_safe_policies(field, horizon)
        valid_by_vec: dict[tuple[int, ...], tuple[Any, dict[tuple[Any, ...], Any], bool | None]] = {}
        for _v, pol in raw_candidates:
            ok, cost_v, pref, term, _tr = _simulate_policy_full(field, pol, horizon)
            if not ok or cost_v is None:
                continue
            if not _check_protection(field, pref, term, eff_scope):
                continue
            if enforce_examiner and field.examiner is not None:
                ex_ok, rec_pols, res_v = _audit_examiner_for_records(field, pref)
                if not ex_ok:
                    continue
            else:
                rec_pols, res_v = {}, None
            if cost_v not in valid_by_vec:
                valid_by_vec[cost_v] = (pol, rec_pols, res_v)
        p_vecs = pareto(valid_by_vec.keys())
        return [
            TCCCertificate(
                schema_version="tcc-cert-v2-research",
                cert_kind="INDIVIDUAL_FEASIBILITY",
                field_id=field.field_id,
                model_digest=digest,
                horizon=horizon,
                budget_vector=v,
                policy=valid_by_vec[v][0],
                protection_scope=eff_scope,
                examiner_recovery_policies=valid_by_vec[v][1],
                examiner_reserve_viable=valid_by_vec[v][2],
                accounting=attach_accounting,
            )
            for v in sorted(p_vecs)
        ]

    # Fast rectangular belief-DP path (provably exact when no cross-branch coupling exists!)
    dim = len(field.costs[0])
    zero = (0,) * dim
    use_per_branch_pd = (eff_scope == "per_branch") and (field.protected_class is not None)
    if use_per_branch_pd:
        assert field.protected_class is not None
        init_tagged = frozenset((field.protected_class[s], s) for s in field.initial)
    else:
        init_tagged = frozenset((0, s) for s in field.initial)

    @lru_cache(None)
    def visit_rect(tagged: frozenset[tuple[Any, tuple[Any, Any]]], h: int) -> dict[tuple[int, ...], Any]:
        if not tagged:
            return {}
        states = {st for _c, st in tagged}
        if not states <= field.safe:
            return {}
        if use_per_branch_pd:
            by_st: dict[Any, Any] = {}
            for c_id, st in tagged:
                if st in by_st and by_st[st] != c_id:
                    return {}
                by_st[st] = c_id
        if states <= field.goal:
            return {zero: STOP}
        if h == 0:
            return {}
        cands: dict[tuple[int, ...], Any] = {}
        for a, cost in enumerate(field.costs):
            if any(not field.transitions.get((st, a), ()) for _c, st in tagged):
                continue
            groups: dict[Any, set[tuple[Any, tuple[Any, Any]]]] = defaultdict(set)
            for c_id, st in tagged:
                for o, nxt in field.transitions[(st, a)]:
                    groups[o].add((c_id, nxt))
            obs_list = sorted(groups)
            children = [visit_rect(frozenset(groups[o]), h - 1) for o in obs_list]
            if not all(children):
                continue
            for combo in product(*(tuple(d.items()) for d in children)):
                v = vec_plus(cost, vec_join([item[0] for item in combo]))
                cands[v] = (a, tuple((o, item[1]) for o, item in zip(obs_list, combo)))
        return {v: cands[v] for v in pareto(cands)}

    frontier = visit_rect(init_tagged, horizon)
    return [
        TCCCertificate(
            schema_version="tcc-cert-v2-research",
            cert_kind="INDIVIDUAL_FEASIBILITY",
            field_id=field.field_id,
            model_digest=digest,
            horizon=horizon,
            budget_vector=v,
            policy=frontier[v],
            protection_scope=eff_scope,
            examiner_recovery_policies={},
            examiner_reserve_viable=None,
            accounting=attach_accounting,
        )
        for v in sorted(frontier)
    ]


def build_pareto_frontier_certificate(
    field: ScopedChangingField,
    horizon: int,
    protection_scope: ProtectionScope = "global_cross_branch",
    enforce_examiner: bool = True,
) -> TCCParetoFrontierCertificate:
    """Explicitly separate Pareto-optimality certification from single-policy feasibility."""
    members = solve_scoped_field(
        field, horizon, protection_scope=protection_scope, enforce_examiner=enforce_examiner
    )
    eff_scope: ProtectionScope = "none" if field.protected_class is None else protection_scope
    return TCCParetoFrontierCertificate(
        schema_version="tcc-pareto-v2-research",
        field_id=field.field_id,
        model_digest=field.canonical_digest(),
        horizon=horizon,
        protection_scope=eff_scope,
        member_certificates=tuple(members),
    )


def build_complete_policy_language_certificate(
    field: ScopedChangingField,
    horizon: int,
    obs_alphabet: tuple[Any, ...],
    protection_scope: ProtectionScope = "global_cross_branch",
    enforce_examiner: bool = True,
) -> TCCPolicyLanguageCertificate:
    """Build a complete policy-language certificate over bounded Pi_h(actions, obs_alphabet)."""
    field.validate_model_wellformed()
    if type(horizon) is not int or horizon < 0:
        raise ValueError("horizon must be a non-negative integer")
    if protection_scope not in {"none", "per_branch", "global_cross_branch"} or (field.protected_class is not None and protection_scope == "none"):
        raise ValueError("invalid protection scope for field")
    if field.examiner is not None and not enforce_examiner:
        raise ValueError("cannot omit a declared examiner in a certificate; use a separately scoped model")
    eff_scope: ProtectionScope = "none" if field.protected_class is None else protection_scope
    n_a = len(field.actions)
    actual = {o for outcomes in field.transitions.values() for o, _ in outcomes}
    if len(set(obs_alphabet)) != len(obs_alphabet) or not actual <= set(obs_alphabet):
        raise ValueError("observation alphabet must cover all model observations without duplicates")

    def enum_all(h: int) -> tuple[Any, ...]:
        if h == 0:
            return (STOP,)
        ch = enum_all(h - 1)
        return (STOP,) + tuple(
            (a, tuple(zip(obs_alphabet, tup)))
            for a in range(n_a)
            for tup in product(ch, repeat=len(obs_alphabet))
        )

    accepted = set()
    for p in enum_all(horizon):
        ok, _cv, pref, term, _tr = _simulate_policy_full(field, p, horizon)
        if not ok:
            continue
        if not _check_protection(field, pref, term, eff_scope):
            continue
        if enforce_examiner and field.examiner is not None:
            ex_ok, _, _ = _audit_examiner_for_records(field, pref)
            if not ex_ok:
                continue
        accepted.add(p)

    # Check subtree-exchange closure (rectangularity / DTTA property, 008B!)
    def is_rect(pset: set[Any], h: int) -> bool:
        if h == 0:
            return True
        for a in range(n_a):
            sub = [p for p in pset if p is not STOP and p[0] == a]
            if not sub:
                continue
            projs = [set() for _ in obs_alphabet]
            tups = set()
            for _a, br in sub:
                bm = dict(br)
                tup = tuple(bm[o] for o in obs_alphabet)
                tups.add(tup)
                for idx, o in enumerate(obs_alphabet):
                    projs[idx].add(bm[o])
            prod_sz = 1
            for pr in projs:
                prod_sz *= len(pr)
            if len(tups) != prod_sz:
                return False
            if not all(is_rect(pr, h - 1) for pr in projs):
                return False
        return True

    return TCCPolicyLanguageCertificate(
        schema_version="tcc-lang-v2-research",
        field_id=field.field_id,
        model_digest=field.canonical_digest(),
        horizon=horizon,
        protection_scope=eff_scope,
        obs_alphabet=obs_alphabet,
        accepted_policies=frozenset(accepted),
        is_rectangular_dtta=is_rect(accepted, horizon),
    )


# =============================================================================
# 3. Polynomial-Time Congruence PDS Solver (TAE-002 Theorem 2.2)
# =============================================================================

def solve_congruence_pds(
    delta: tuple[tuple[int, ...], ...],
    blocks: tuple[frozenset[int], ...],
) -> tuple[bool, tuple[int, ...] | None]:
    block_of: dict[int, int] = {}
    for idx, blk in enumerate(blocks):
        for s in blk:
            block_of[s] = idx
    k = len(blocks)
    n_actions = len(delta[0])
    bij_letters: list[int] = []
    for a in range(n_actions):
        qmap: list[int] = []
        for blk in blocks:
            tgts = {block_of[delta[s][a]] for s in blk}
            if len(tgts) != 1:
                raise ValueError("Partition is not a congruence of delta")
            qmap.append(next(iter(tgts)))
        if len(set(qmap)) == k:
            bij_letters.append(a)

    pairs: list[tuple[int, int]] = []
    for blk in blocks:
        sb = sorted(blk)
        for i in range(len(sb)):
            for j in range(i + 1, len(sb)):
                pairs.append((sb[i], sb[j]))
    if not pairs:
        return True, ()
    if not bij_letters:
        return False, None

    rev_adj: dict[tuple[int, int], list[tuple[tuple[int, int], int]]] = {p: [] for p in pairs}
    dist: dict[tuple[int, int], int] = {}
    parent: dict[tuple[int, int], tuple[int, tuple[int, int] | None]] = {}
    q: deque[tuple[int, int]] = deque()
    for p in pairs:
        u, v = p
        for a in bij_letters:
            nu, nv = delta[u][a], delta[v][a]
            if nu == nv:
                if p not in dist:
                    dist[p] = 1
                    parent[p] = (a, None)
                    q.append(p)
            else:
                np = (nu, nv) if nu < nv else (nv, nu)
                rev_adj[np].append((p, a))

    while q:
        cur = q.popleft()
        d = dist[cur]
        for prev_p, a in rev_adj[cur]:
            if prev_p not in dist:
                dist[prev_p] = d + 1
                parent[prev_p] = (a, cur)
                q.append(prev_p)

    if len(dist) != len(pairs):
        return False, None

    cur_blocks = [set(b) for b in blocks]
    word: list[int] = []
    while any(len(b) > 1 for b in cur_blocks):
        best_p: tuple[int, int] | None = None
        best_d = 10 ** 9
        for b in cur_blocks:
            if len(b) > 1:
                sb = sorted(b)
                for i in range(len(sb)):
                    for j in range(i + 1, len(sb)):
                        p = (sb[i], sb[j])
                        if dist[p] < best_d:
                            best_d = dist[p]
                            best_p = p
        assert best_p is not None
        p_cur: tuple[int, int] | None = best_p
        seg: list[int] = []
        while p_cur is not None:
            a, nxt_p = parent[p_cur]
            seg.append(a)
            p_cur = nxt_p
        for a in seg:
            cur_blocks = [{delta[s][a] for s in b} for b in cur_blocks]
            word.append(a)
    return True, tuple(word)


# =============================================================================
# 4. Repaired 008C Boundary-Relative Action-Distribution Accounting
# =============================================================================

def compute_open_loop_covering_number(
    field: ScopedChangingField,
    horizon: int,
    allowed_actions: tuple[int, ...] | None = None,
) -> int | None:
    acts = allowed_actions if allowed_actions is not None else tuple(range(len(field.actions)))
    init_list = sorted(field.initial)

    def succeeds(s0: tuple[Any, Any], word: tuple[int, ...]) -> bool:
        cur = {s0}
        if not cur <= field.safe:
            return False
        for a in word:
            nxt: set[tuple[Any, Any]] = set()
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

    basins: set[frozenset[tuple[Any, Any]]] = set()
    for length in range(horizon + 1):
        for w in product(acts, repeat=length):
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


def build_action_distribution_accounting(
    cut_id: str,
    kappa_open_rigid: int,
    b_init: float,
    delta_H0_contraction: float,
    delta_irrel_reversible: float,
    b_loc: float,
    b_ext: float,
    protected_erasure_bits: float = 0.0,
    rigid_reference_model_digest: str | None = None,
) -> ActionDistributionAccounting:
    """Construct boundary-relative accounting obeying TAE-008C Theorem 8C.3:
    b_init + delta_H0_contraction + delta_irrel_reversible + b_loc + b_ext >= log2(kappa_open_rigid).
    """
    req = math.log2(kappa_open_rigid) if kappa_open_rigid >= 1 else 0.0
    total = b_init + delta_H0_contraction + delta_irrel_reversible + b_loc + b_ext
    holds = (total >= req - 1e-12) and (protected_erasure_bits == 0.0)
    return ActionDistributionAccounting(
        cut_id=cut_id,
        kappa_open_rigid=kappa_open_rigid,
        required_bits=req,
        b_init=b_init,
        delta_H0_contraction=delta_H0_contraction,
        delta_irrel_reversible=delta_irrel_reversible,
        b_loc=b_loc,
        b_ext=b_ext,
        protected_erasure_bits=protected_erasure_bits,
        conservation_holds=holds,
        rigid_reference_model_digest=rigid_reference_model_digest,
    )


# =============================================================================
# 5. QuickXplain Certified Minimal Incompatibility Core Extractor (TAE-004)
# =============================================================================

def extract_certified_mic(
    substrates: list[Any],
    find_common_policy_fn: Callable[[list[Any]], Any | None],
) -> TCCMICCertificate | None:
    m = len(substrates)
    items = list(range(m))
    if find_common_policy_fn(substrates) is not None:
        return None

    def sat(idxs: list[int]) -> bool:
        return find_common_policy_fn([substrates[i] for i in idxs]) is not None

    def qx(bg: list[int], delta: list[int], cand: list[int]) -> list[int]:
        if delta and not sat(bg):
            return []
        if len(cand) == 1:
            return list(cand)
        mid = len(cand) // 2
        c1, c2 = cand[:mid], cand[mid:]
        d2 = qx(bg + c1, c1, c2)
        d1 = qx(bg + d2, d2, c1)
        return d1 + d2

    core = tuple(sorted(qx([], [], items)))
    witnesses: dict[int, Any] = {}
    for j in core:
        others = [substrates[i] for i in core if i != j]
        w = find_common_policy_fn(others)
        if w is None:
            raise RuntimeError("QuickXplain invariant violated: non-minimal core")
        witnesses[j] = w
    return TCCMICCertificate(core_indices=core, leave_one_out_witnesses=witnesses)


# =============================================================================
# 6. Legacy Scalar Transition Action Equation Degenerate Reduction Adapter
# =============================================================================

def legacy_graph_to_scoped_field(
    nodes: list[str],
    edges: list[tuple[str, str, int]],
    source: str,
    sink: str,
) -> ScopedChangingField:
    actions = tuple(f"{u}->{v}" for u, v, _c in edges) + ("hold_sink",)
    costs = tuple((c,) for _u, _v, c in edges) + ((0,),)
    transitions: dict[tuple[tuple[Any, Any], int], tuple[tuple[Any, tuple[Any, Any]], ...]] = {}
    for idx, (u, v, _c) in enumerate(edges):
        transitions[((u, "static"), idx)] = ((0, (v, "static")),)
    transitions[((sink, "static"), len(edges))] = ((0, (sink, "static")),)
    safe = frozenset((n, "static") for n in nodes)
    return ScopedChangingField(
        field_id=f"legacy-tae-{source}-to-{sink}",
        actions=actions,
        costs=costs,
        transitions=transitions,
        initial=frozenset({(source, "static")}),
        safe=safe,
        goal=frozenset({(sink, "static")}),
        protected_class=None,
        boundary_cut=None,
        examiner=None,
    )
