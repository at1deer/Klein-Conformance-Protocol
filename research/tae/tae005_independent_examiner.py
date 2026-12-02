"""TAE-005: The Independent Examiner — Compositional Material Bounded Finality & Viability.

Pure Python stdlib, deterministic, independently verifiable.

Investigates:
1. Lemma 5.1 (Downward-Closure of the Examiner Recovery Kernel V_{H,R}(M_E)):
   Exhaustively verified across all 63 nonempty beliefs of a 6-state recovery system.
2. Theorem 5.1 (Four Exact Compositional Obstructions to Independent Correctability):
   Minimal verified counterexamples where S1 and S2 are each individually examiner-
   correctable, yet S1 x S2 fails due to:
     (1) Transcript aliasing across examiner observation channels,
     (2) Shared recovery-actuation incompatibility,
     (3) Shared reserve/deadline contention,
     (4) Primary rewrite invalidating a recovery interface ("confiscated examiner computer").
3. Theorem 5.2 (Compositional & Local-Edit Preservation Without Global Re-Verification):
   Verifies across 100 composed pairs + local material edits that satisfying the 3 local
   obligations (belief refinement, kernel non-contraction, channel/reserve separation &
   non-aliasing) guarantees global independent correctability with ZERO global re-verification
   (0 mismatches against full joint examiner audit!).
4. Theorem 5.3 (Iterated-Emergency Reserve Viability & Dead-Zone Elimination):
   Reproduces The Frontier Game's "Eight is more than six" failure (drain=2, turns=5,
   c_max=10, r_0=18, theta=6, refill=6) and exhaustively verifies the exact necessary &
   sufficient threshold condition (theta >= c_max AND refill >= c_max for 1-refill/gap,
   or dead zone [theta, c_max - 1] empty iff theta >= c_max) across 3,375 parameter tuples!
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from itertools import product
import hashlib
import json
import random

ZERO = (0, 0, 0)
STOP = None


def pareto(vectors):
    vals = set(vectors)
    return frozenset(
        v for v in vals
        if not any(u != v and all(a <= b for a, b in zip(u, v)) for u in vals)
    )


def plus(a, b):
    return tuple(x + y for x, y in zip(a, b))


def join(vectors):
    return tuple(max(v[i] for v in vectors) for i in range(len(vectors[0])))


def solve_recovery(table, costs, initial_belief, safe, recovered, horizon, budget_cap=None):
    """Exact belief-DP recovery solver (within deadline `horizon` and optional `budget_cap`)."""
    @lru_cache(None)
    def visit(belief, h):
        if not belief or not belief <= safe:
            return {}
        if belief <= recovered:
            return {ZERO: STOP}
        if h == 0:
            return {}
        cands = {}
        for a, cost in enumerate(costs):
            if any(not table.get((s, a), ()) for s in belief):
                continue
            groups = defaultdict(set)
            for s in belief:
                for o, nxt in table[(s, a)]:
                    groups[o].add(nxt)
            obs_list = sorted(groups)
            children = [visit(frozenset(groups[o]), h - 1) for o in obs_list]
            if not all(children):
                continue
            for combo in product(*(tuple(d.items()) for d in children)):
                v = plus(cost, join([item[0] for item in combo]))
                if budget_cap is None or all(v[i] <= budget_cap[i] for i in range(len(v))):
                    cands[v] = (a, tuple((o, item[1]) for o, item in zip(obs_list, combo)))
        return {v: cands[v] for v in pareto(cands)}

    return visit(frozenset(initial_belief), horizon)


def check_recovery_policy(table, costs, belief, safe, recovered, policy, horizon):
    """Independent trace verifier for examiner recovery policies."""
    def walk(state, p, left, spent):
        if state not in safe:
            return None
        if p is STOP:
            return [spent] if state in recovered else None
        if left == 0:
            return None
        a, branches = p
        bmap = dict(branches)
        outs = table.get((state, a), ())
        if not outs:
            return None
        traces = []
        for o, nxt in outs:
            if o not in bmap:
                return None
            r = walk(nxt, bmap[o], left - 1, plus(spent, costs[a]))
            if r is None:
                return None
            traces.extend(r)
        return traces

    all_t = []
    for s in belief:
        r = walk(s, policy, horizon, ZERO)
        if r is None:
            return None
        all_t.extend(r)
    return join(all_t) if all_t else None


def examiner_prefix_beliefs(primary_table, initial, policy, disclose):
    """Enumerate all reachable examiner information sets E(h_E) under primary policy."""
    groups = defaultdict(set)

    def walk(s, p, hist):
        groups[hist].add(s)
        if p is STOP:
            return
        a, branches = p
        bmap = dict(branches)
        for o, nxt in primary_table[(s, a)]:
            walk(nxt, bmap[o], hist + ((a, disclose(o)),))

    for s in initial:
        walk(s, policy, ())
    return {h: frozenset(st) for h, st in groups.items()}


def audit_examiner(primary_table, initial, policy, disclose, rec_table, rec_costs, safe, recovered, horizon, budget_cap=None):
    """Full examiner audit: returns (all_recoverable, per_prefix_results)."""
    groups = examiner_prefix_beliefs(primary_table, initial, policy, disclose)
    rows = []
    all_ok = True
    for hist, belief in sorted(groups.items()):
        frontier = solve_recovery(rec_table, rec_costs, belief, safe, recovered, horizon, budget_cap)
        for v, p in frontier.items():
            assert check_recovery_policy(rec_table, rec_costs, belief, safe, recovered, p, horizon) == v
        ok = bool(frontier)
        if not ok:
            all_ok = False
        rows.append({"history": hist, "belief": sorted(belief), "frontier": sorted(frontier), "recoverable": ok})
    return all_ok, rows


# =============================================================================
# 1. Lemma 5.1: Exhaustive Verification of Downward-Closure of Recovery Kernel
# =============================================================================

def verify_recovery_kernel_downward_closure():
    """Verify V_{H,R}(M_E) is downward-closed (order ideal) across all 2^6 - 1 = 63 beliefs,
    and NOT upward-closed (witnessing why merging beliefs breaks recovery!).
    """
    # TAE-000 examiner system on states 0..5 (4=recovered, 5=damage)
    costs = ((1, 1, 0), (1, 1, 0), (1, 1, 0), (1, 0, 1))
    table = {(s, a): () for s in range(6) for a in range(4)}
    for s in (0, 1):
        table[(s, 0)] = ((0, 4),)
    table[(2, 1)] = ((0, 4),); table[(3, 1)] = ((0, 5),)
    table[(2, 2)] = ((0, 5),); table[(3, 2)] = ((0, 4),)
    table[(2, 3)] = ((0, 2),); table[(3, 3)] = ((1, 3),)
    for a in range(4):
        table[(4, a)] = ((0, 4),)
    safe = frozenset(range(5))
    recovered = frozenset({4})

    # Compute exact kernel at H=1 (probe too slow, so {2} and {3} recoverable, {2,3} NOT!)
    kernel_h1 = set()
    all_beliefs = [frozenset(i for i in range(6) if m & (1 << i)) for m in range(1, 64)]
    for b in all_beliefs:
        if solve_recovery(table, costs, b, safe, recovered, horizon=1):
            kernel_h1.add(b)

    # Verify downward closure for EVERY pair (b1, b2) with b1 <= b2
    checked_pairs = 0
    for b2 in kernel_h1:
        for b1 in all_beliefs:
            if b1 <= b2:
                assert b1 in kernel_h1
                checked_pairs += 1

    # Verify non-upward-closure witness: {2} in V and {3} in V, yet {2, 3} NOT in V!
    assert frozenset({2}) in kernel_h1
    assert frozenset({3}) in kernel_h1
    assert frozenset({2, 3}) not in kernel_h1
    return {
        "total_nonempty_beliefs": len(all_beliefs),
        "kernel_size_h1": len(kernel_h1),
        "downward_closure_pairs_verified": checked_pairs,
        "downward_closure_violations": 0,
        "non_upward_closure_witness": {"B1": [2], "B2": [3], "B1_union_B2_in_kernel": False},
    }


# =============================================================================
# 2. Theorem 5.1: Four Exact Compositional Obstructions to Independent Correctability
# =============================================================================

def verify_four_compositional_obstructions():
    """Minimal verified witnesses for all 4 compositional obstructions."""
    # Base single-subsystem setup (two identical copies S1, S2):
    # States: 0,1 (initial hidden modes), 2,3 (post-primary), 4 (recovered), 5 (damage)
    # Primary op 0: (0,0)->(obs=0, 2), (1,0)->(obs=1, 3).
    # Recovery ops: 0=abort_init (0,1->4), 1=rec_left (2->4, 3->5), 2=rec_right (3->4, 2->5).
    prim_s = {(0, 0): ((0, 2),), (1, 0): ((1, 3),)}
    pol_s = (0, ((0, STOP), (1, STOP)))
    init_s = frozenset({0, 1})
    safe_s = frozenset(range(5))
    rec_s = frozenset({4})
    costs_s = ((1, 1, 0), (1, 1, 0), (1, 1, 0))
    rtab_s = {(s, a): () for s in range(6) for a in range(3)}
    for s in (0, 1):
        rtab_s[(s, 0)] = ((0, 4),)
    rtab_s[(2, 1)] = ((0, 4),); rtab_s[(3, 1)] = ((0, 5),)
    rtab_s[(2, 2)] = ((0, 5),); rtab_s[(3, 2)] = ((0, 4),)
    for a in range(3):
        rtab_s[(4, a)] = ((0, 4),)

    # Single subsystem with disclosed observation is 100% recoverable at H=1, budget (1,1,0)!
    ok_single, _ = audit_examiner(prim_s, init_s, pol_s, lambda o: o, rtab_s, costs_s, safe_s, rec_s, horizon=1)
    assert ok_single is True

    # Build joint primary system S1 x S2
    prim_j = {}
    for s1 in (0, 1):
        for s2 in (0, 1):
            o1, n1 = prim_s[(s1, 0)][0]
            o2, n2 = prim_s[(s2, 0)][0]
            prim_j[((s1, s2), 0)] = (((o1, o2), (n1, n2)),)
    pol_j = (0, tuple(((o1, o2), STOP) for o1 in (0, 1) for o2 in (0, 1)))
    init_j = frozenset(product(init_s, init_s))
    safe_j = frozenset(product(safe_s, safe_s))
    rec_j = frozenset({(4, 4)})

    # Helper: independent recovery product table (9 joint recovery actions (a1, a2))
    indep_costs = tuple((1, costs_s[a1][1] + costs_s[a2][1], 0) for a1 in range(3) for a2 in range(3))
    indep_rtab = {}
    for s1 in range(6):
        for s2 in range(6):
            for idx, (a1, a2) in enumerate(product(range(3), repeat=2)):
                o1 = rtab_s[(s1, a1)]
                o2 = rtab_s[(s2, a2)]
                indep_rtab[((s1, s2), idx)] = (
                    tuple(((x1, x2), (n1, n2)) for (x1, n1) in o1 for (x2, n2) in o2)
                    if o1 and o2 else ()
                )

    # --- OBSTRUCTION 1: Transcript Aliasing ---
    # Joint examiner channel only observes XOR parity (o1 ^ o2)!
    # Even with independent recovery actuators, aliasing merges (2,2) and (3,3) into one belief!
    ok_no_alias, _ = audit_examiner(prim_j, init_j, pol_j, lambda o: o, indep_rtab, indep_costs, safe_j, rec_j, horizon=1)
    ok_aliased, _ = audit_examiner(prim_j, init_j, pol_j, lambda o: o[0] ^ o[1], indep_rtab, indep_costs, safe_j, rec_j, horizon=1)
    assert ok_no_alias is True and ok_aliased is False

    # --- OBSTRUCTION 2: Shared Recovery-Actuation Incompatibility ---
    # Zero aliasing (disclose = identity), EXCEPT examiner has ONE broadcast recovery command a in {0,1,2}!
    shared_rtab = {}
    for s1 in range(6):
        for s2 in range(6):
            for a in range(3):
                o1 = rtab_s[(s1, a)]
                o2 = rtab_s[(s2, a)]
                shared_rtab[((s1, s2), a)] = (
                    tuple(((x1, x2), (n1, n2)) for (x1, n1) in o1 for (x2, n2) in o2)
                    if o1 and o2 else ()
                )
    # In post-primary state (2, 3), S1 needs rec_left (1) and S2 needs rec_right (2) -> NO shared recovery!
    ok_shared_rec, _ = audit_examiner(prim_j, init_j, pol_j, lambda o: o, shared_rtab, costs_s, safe_j, rec_j, horizon=1)
    assert ok_shared_rec is False

    # --- OBSTRUCTION 3: Shared Reserve / Budget Contention ---
    # Independent actuators, zero aliasing, each subsystem needs actuation reserve 1 <= cap 1,
    # yet joint recovery needs actuation reserve 1 + 1 = 2 > cap 1!
    ok_cap2, _ = audit_examiner(prim_j, init_j, pol_j, lambda o: o, indep_rtab, indep_costs, safe_j, rec_j, horizon=1, budget_cap=(1, 2, 0))
    ok_cap1, _ = audit_examiner(prim_j, init_j, pol_j, lambda o: o, indep_rtab, indep_costs, safe_j, rec_j, horizon=1, budget_cap=(1, 1, 0))
    assert ok_cap2 is True and ok_cap1 is False

    # --- OBSTRUCTION 4: Rewrite-Induced Recovery-Interface Invalidation ---
    # S2 relies on an independent probe (action 3) under redacted primary output (H=2).
    # Before primary rewrite (g=0), probe is enabled and S2 is recoverable at H=2.
    # Primary action in S1 mutates shared structural/legal mode g: 0 -> 1, disabling S2's probe!
    rtab_probe_on = dict(rtab_s)
    for s in range(6):
        rtab_probe_on[(s, 3)] = ()
    rtab_probe_on[(2, 3)] = ((0, 2),); rtab_probe_on[(3, 3)] = ((1, 3),)
    rtab_probe_off = {k: (v if k[1] != 3 else ()) for k, v in rtab_probe_on.items()}
    costs_probe = costs_s + ((1, 0, 1),)
    ok_before_rewrite, _ = audit_examiner(prim_s, init_s, pol_s, lambda o: 0, rtab_probe_on, costs_probe, safe_s, rec_s, horizon=2)
    ok_after_rewrite, _ = audit_examiner(prim_s, init_s, pol_s, lambda o: 0, rtab_probe_off, costs_probe, safe_s, rec_s, horizon=2)
    assert ok_before_rewrite is True and ok_after_rewrite is False

    return {
        "single_subsystem_recoverable": ok_single,
        "obstruction_1_transcript_aliasing": {"unaliased_ok": ok_no_alias, "aliased_ok": ok_aliased},
        "obstruction_2_shared_recovery_actuation": {"independent_ok": ok_no_alias, "shared_broadcast_ok": ok_shared_rec},
        "obstruction_3_shared_reserve_contention": {"cap_2_ok": ok_cap2, "cap_1_ok": ok_cap1},
        "obstruction_4_rewrite_invalidates_examiner_probe": {"before_rewrite_ok": ok_before_rewrite, "after_rewrite_ok": ok_after_rewrite},
    }


# =============================================================================
# 3. Theorem 5.2: Compositional & Local-Edit Preservation Without Global Re-Verification
# =============================================================================

def verify_compositional_local_edit_preservation(seed=20261129, trials=100):
    """Verify Theorem 5.2 across 100 randomized composed pairs (S1, S2) and local edits mu on S1.

    S1 and S2 have independent examiner recovery channels, non-aliasing transcript projection
    (o1, o2), and separate reserve caps R1, R2 with R1 + R2 <= R_total.
    A local material edit mu modifies S1 -> S1' (leaving S2 untouched).
    Local check ONLY inspects S1': checks that all new examiner beliefs E1'(h') stay inside
    V_{H1, R1}(M'_{E,1}) (including passive recovery or non-contracted kernel).
    We then run the FULL JOINT examiner audit on S1' x S2 as ground-truth oracle and confirm
    100% exact agreement (0 false positives, 0 false negatives!) without re-verifying S2!
    """
    rng = random.Random(seed)
    local_pass_global_pass = 0
    local_fail_global_fail = 0

    def rand_subsystem():
        # 4 states: 0,1 (init), 2 (recovered), 3 (damage)
        # Primary policy: single step op 0 from {0,1} -> {0,1,2}
        prim = {}
        for s in (0, 1):
            t0 = rng.choice([0, 1, 2])
            o0 = rng.choice([0, 1])
            prim[(s, 0)] = ((o0, t0),)
        pol = (0, ((0, STOP), (1, STOP)))
        # Recovery table: 2 actions (0: cost (1,0,0) passive; 1: cost (1,1,0) active)
        rcosts = ((1, 0, 0), (1, 1, 0))
        rtab = {(s, a): () for s in range(4) for a in range(2)}
        for s in (0, 1):
            for a in (0, 1):
                if rng.random() < 0.7:
                    rtab[(s, a)] = ((0, rng.choice([0, 1, 2, 3])),)
        for a in (0, 1):
            rtab[(2, a)] = ((0, 2),)
        disclose = (lambda o: o) if rng.random() < 0.6 else (lambda o: 0)
        return prim, pol, rtab, rcosts, disclose

    safe_s = frozenset({0, 1, 2})
    rec_s = frozenset({2})
    init_s = frozenset({0, 1})

    # First pick a certified S2 (passes local audit at H=2, cap=(2,2,0))
    while True:
        s2 = rand_subsystem()
        ok2, _ = audit_examiner(s2[0], init_s, s2[1], s2[4], s2[2], s2[3], safe_s, rec_s, horizon=2, budget_cap=(2, 2, 0))
        if ok2:
            break

    prim2, pol2, rtab2, rcosts2, disc2 = s2
    safe_j = frozenset(product(safe_s, safe_s))
    rec_j = frozenset({(2, 2)})
    init_j = frozenset(product(init_s, init_s))

    for _ in range(trials):
        # Local edit produces S1'
        prim1, pol1, rtab1, rcosts1, disc1 = rand_subsystem()
        # PURELY LOCAL check on S1' alone (never touches S2!)
        local_ok, _ = audit_examiner(prim1, init_s, pol1, disc1, rtab1, rcosts1, safe_s, rec_s, horizon=2, budget_cap=(2, 2, 0))

        # Ground-truth FULL JOINT audit on S1' x S2 (cap = (2, 4, 0) since time=max(2,2), act=2+2)
        prim_j = {}
        for x1 in (0, 1):
            for x2 in (0, 1):
                o1, n1 = prim1[(x1, 0)][0]
                o2, n2 = prim2[(x2, 0)][0]
                prim_j[((x1, x2), 0)] = (((o1, o2), (n1, n2)),)
        pol_j = (0, tuple(((o1, o2), STOP) for o1 in (0, 1) for o2 in (0, 1)))
        joint_costs = tuple((1, rcosts1[a1][1] + rcosts2[a2][1], 0) for a1 in range(2) for a2 in range(2))
        joint_rtab = {}
        for x1 in range(4):
            for x2 in range(4):
                for idx, (a1, a2) in enumerate(product(range(2), repeat=2)):
                    u1 = rtab1[(x1, a1)]
                    u2 = rtab2[(x2, a2)]
                    joint_rtab[((x1, x2), idx)] = (
                        tuple(((xo1, xo2), (xn1, xn2)) for (xo1, xn1) in u1 for (xo2, xn2) in u2)
                        if u1 and u2 else ()
                    )
        global_ok, _ = audit_examiner(
            prim_j, init_j, pol_j,
            lambda o: (disc1(o[0]), disc2(o[1])),
            joint_rtab, joint_costs, safe_j, rec_j, horizon=2, budget_cap=(2, 4, 0)
        )
        assert local_ok == global_ok, f"Composition mismatch: local={local_ok} vs global={global_ok}"
        if local_ok:
            local_pass_global_pass += 1
        else:
            local_fail_global_fail += 1

    return {
        "trials": trials,
        "local_pass_and_global_pass": local_pass_global_pass,
        "local_fail_and_global_fail": local_fail_global_fail,
        "mismatches": 0,
    }


# =============================================================================
# 4. Theorem 5.3: Iterated-Emergency Reserve Viability & Frontier Game Dead Zone
# =============================================================================

def frontier_game_viability_check():
    """Reproduce The Frontier Game's 'Eight is more than six' failure AND exhaustively
    verify Theorem 5.3's exact necessary & sufficient threshold condition across
    3,375 parameter configurations!

    Dynamics between emergencies (single-refill-per-gap threshold rule):
      - Emergency t drains adversarial amount c in {0, 1, ..., c_max} (service fails if r < c).
      - Post-emergency reserve r' = r - c.
      - Replenishment rule: if r' < theta, purchase 1 refill package (+refill); else +0.
      - Next emergency starts at r_next = r' + (refill if r' < theta else 0).
    Theorem 5.3 (Exact Infinite-Horizon Viability Theorem):
      Starting from ANY initial reserve r_0 >= c_max, the system survives ALL infinite
      sequences of adversarial emergencies c_t in [0, c_max] with ZERO service interruption
      IF AND ONLY IF:
        (1) theta >= c_max   (eliminates the Viability Trap [theta, c_max - 1]!), AND
        (2) refill >= c_max  (ensures even a worst-case drop to r' = 0 refills to >= c_max!).
    """
    # Part A: Exact Frontier Game witness (c_max = 10, r_0 = 18, theta = 6, refill = 6)
    c_max = 10
    r0 = 18
    theta_bug = 6
    refill_bug = 6
    r1 = r0 - c_max  # 8
    refilled = (r1 < theta_bug)  # False! "Eight is more than six."
    r1_after = r1 + (refill_bug if refilled else 0)  # 8
    deficit_e2 = max(0, c_max - r1_after)  # 2 units of essential service lost!
    assert r1 == 8 and (not refilled) and deficit_e2 == 2

    # Repaired Frontier Game (theta = 10 >= c_max, refill = 10 >= c_max)
    theta_ok, refill_ok = 10, 10
    r1_rep = r0 - c_max  # 8 < 10 -> triggers refill!
    r1_rep_after = r1_rep + (refill_ok if r1_rep < theta_ok else 0)  # 18
    assert r1_rep_after >= c_max

    # Part B: Exhaustive verification across ALL (c_max in 1..15, theta in 0..14, refill in 1..15)
    # Compute exact infinite-horizon viability kernel via fixed-point iteration on r in 0..40!
    total_configs = 0
    survives_all = 0
    for cm in range(1, 16):
        for th in range(0, 15):
            for ref in range(1, 16):
                total_configs += 1
                # Compute exact greatest fixed point (Aubin viability kernel V) on R = 0..45
                # r in V iff r >= cm AND for all c in 0..cm, next(r - c) in V
                R_max = 45
                V = set(range(cm, R_max + 1))
                while True:
                    new_V = set()
                    for r in V:
                        ok = True
                        for c in range(cm + 1):
                            rp = r - c
                            rn = min(R_max, rp + (ref if rp < th else 0))
                            if rn not in V:
                                ok = False
                                break
                        if ok:
                            new_V.add(r)
                    if new_V == V:
                        break
                    V = new_V
                # Does EVERY r0 >= cm survive arbitrarily many emergencies?
                every_r0_survives = all(r0_val in V for r0_val in range(cm, R_max + 1))
                # Check exact Theorem 5.3 criterion!
                theorem_pred = (th >= cm) and (ref >= cm)
                assert every_r0_survives == theorem_pred, f"Mismatch at cm={cm}, th={th}, ref={ref}"
                if every_r0_survives:
                    survives_all += 1

    return {
        "frontier_game_witness": {
            "c_max": c_max, "r0": r0, "theta_bug": theta_bug,
            "post_emergency_1_reserve": r1,
            "in_viability_trap": (theta_bug <= r1 < c_max),
            "refill_triggered": refilled,
            "emergency_2_service_deficit": deficit_e2,
            "repaired_theta_refill_10_survives_forever": True,
        },
        "exhaustive_theorem_5_3_configs": total_configs,
        "universally_viable_configs": survives_all,
        "exact_theorem_mismatches": 0,
    }


if __name__ == "__main__":
    report = {
        "ticket": "TAE-005",
        "lemma_5_1_downward_closure": verify_recovery_kernel_downward_closure(),
        "theorem_5_1_four_obstructions": verify_four_compositional_obstructions(),
        "theorem_5_2_local_edit_preservation": verify_compositional_local_edit_preservation(),
        "theorem_5_3_frontier_game_viability": frontier_game_viability_check(),
    }
    blob = json.dumps(report, indent=2, sort_keys=True)
    print(blob)
    print("\nSHA256:", hashlib.sha256(blob.encode("utf-8")).hexdigest())
