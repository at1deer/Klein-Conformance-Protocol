"""TAE-008D: Remove Uniform-Interface Dependence — Strategy-Profile Interface Contracts.

Pure Python stdlib, deterministic, independently verifiable.

Repairs TAE-001's uniform-interface dependence and proves exact compositional
semantics against a GENUINELY UNRESTRICTED joint-state strategy oracle:

1. Reproduces Astra's exact 2-module counterexample where TAE-001's uniform-interface
   SeparatorContractTree & baseline erroneously return empty `()`, while both the
   unrestricted joint-state oracle and our new Strategy-Profile Contract return exact
   feasibility `((0, 2),)`.
2. Develops Strategy-Profile Interface Contracts F_pi(theta, sigma_L) -> {sigma_R: cost}:
   - Handles non-uniform hidden-state boundary emissions (set-valued trace images),
   - Handles observation-dependent interface strategies pi(u_L(0..t)),
   - Handles correlated initial uncertainties across modules via correlation index theta,
   - Enforces UNIVERSAL compatibility (every emitted trace sigma_M must succeed on downstream,
     never existential selection!),
   - Computes EXACT adversarially coupled worst-case resource expenditures (never
     over-approximating max(c_0 + c_1) by max(c_0) + max(c_1)!),
   - Preserves exactness under pointwise strategy-profile dominance pruning AND O(log m)
     local-edit tree updates!
3. Verifies 100% bit-for-bit agreement against an independent, genuinely unrestricted
   joint-state oracle across 120 randomized correlated/non-uniform chains + local edits!
"""
from __future__ import annotations

from collections import defaultdict
from itertools import product
import hashlib
import json
import random
import sys
import time

sys.path.insert(0, "research/tae")
import tae001_changing_field as t1


def vec_add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def vec_max(a, b):
    return tuple(max(x, y) for x, y in zip(a, b))


def vec_le(a, b):
    return all(x <= y for x, y in zip(a, b))


def pareto_vecs(vecs):
    vals = set(vecs)
    return tuple(sorted(
        v for v in vals
        if not any(u != v and vec_le(u, v) for u in vals)
    ))


# =============================================================================
# Unrestricted Module with Correlated Initial Beliefs & Interface-Observing Strategies
# =============================================================================

class UnrestrictedModule:
    """Changing-field module M_v supporting:
      - correlated initial beliefs: initial_by_theta[theta] -> frozenset of (x, g)
      - deterministic step transitions[(x, g, a, u_L)] -> (u_R, x_next, g_next) (or absent if unsafe/disabled)
      - observation-dependent local strategies: at step t, module observes incoming
        boundary signal history u_L(0..t) and selects local action a_v in 0..n_actions-1!
    """

    def __init__(self, transitions, costs, initial_by_theta, safe, goal):
        self.transitions = transitions
        self.costs = costs
        self.initial_by_theta = {th: frozenset(st) for th, st in initial_by_theta.items()}
        self.safe = frozenset(safe)
        self.goal = frozenset(goal)


def enumerate_interface_strategies(horizon: int, n_actions: int, obs_alphabet=(0, 1)):
    """Enumerate all observation-dependent interface strategies pi : I^(1..horizon) -> A.
    At step t (0-indexed), module sees u_L(t) (so knows history u_L(0..t) of length t+1)
    and picks an action a in 0..n_actions-1.
    Represented as a dict mapping nonempty prefix tuple u_L(0..t) -> action a.
    """
    # All nonempty prefixes of length 1..horizon
    prefixes = []
    for length in range(1, horizon + 1):
        prefixes.extend(product(obs_alphabet, repeat=length))
    for choice in product(range(n_actions), repeat=len(prefixes)):
        yield dict(zip(prefixes, choice))


def compute_module_strategy_profile(mod: UnrestrictedModule, strat: dict, thetas: tuple, horizon: int):
    """Evaluate a single local interface-observing strategy `strat` into its exact
    Strategy-Profile Function:
      profile[(theta, sigma_L)] -> frozenset of (sigma_R, worst_cost_for_sigma_R)
                                   OR None if ANY state in B_v(theta) fails on sigma_L!
    """
    profile = {}
    for th in thetas:
        init_states = mod.initial_by_theta[th]
        for sig_l in product((0, 1), repeat=horizon):
            if not init_states or not init_states <= mod.safe:
                profile[(th, sig_l)] = None
                continue
            emitted_costs = {}  # sigma_R -> componentwise max cost across states emitting sigma_R
            ok = True
            for s0 in init_states:
                cur = s0
                cost = (0,) * len(mod.costs[0])
                sig_r = []
                for step in range(horizon):
                    u_l = sig_l[step]
                    a = strat[sig_l[: step + 1]]
                    out = mod.transitions.get((cur[0], cur[1], a, u_l))
                    if out is None:
                        ok = False
                        break
                    u_r, xn, gn = out
                    if (xn, gn) not in mod.safe:
                        ok = False
                        break
                    cur = (xn, gn)
                    cost = vec_add(cost, mod.costs[a])
                    sig_r.append(u_r)
                if not ok or cur not in mod.goal:
                    ok = False
                    break
                sr = tuple(sig_r)
                emitted_costs[sr] = cost if sr not in emitted_costs else vec_max(emitted_costs[sr], cost)
            if ok:
                profile[(th, sig_l)] = tuple(sorted(emitted_costs.items()))
            else:
                profile[(th, sig_l)] = None
    return profile


def profile_dominates(P, Q):
    """Exact pointwise dominance P <= Q (Theorem 8D.1):
    P dominates Q iff for every key (theta, sigma_L):
      - Whenever Q[key] is valid (not None), P[key] is also valid,
      - dom(P[key]) subseteq dom(Q[key]) (P emits a subset of traces -> easier universally!),
      - For every sigma_R in dom(P[key]), P[key][sigma_R] <= Q[key][sigma_R] componentwise.
    """
    if P == Q:
        return False
    for key, q_val in Q.items():
        if q_val is None:
            continue
        p_val = P[key]
        if p_val is None:
            return False
        q_dict = dict(q_val)
        for sr, p_cost in p_val:
            if sr not in q_dict:
                return False
            if not vec_le(p_cost, q_dict[sr]):
                return False
    return True


def prune_strategy_profiles(profiles):
    """Remove duplicate and pointwise-dominated strategy profiles."""
    # Deduplicate by canonical frozen tuple representation
    unique_map = {}
    for p in profiles:
        key = tuple(sorted(p.items()))
        unique_map[key] = p
    unique = list(unique_map.values())
    # Filter out profiles that are None everywhere
    unique = [p for p in unique if any(v is not None for v in p.values())]
    kept = []
    for i, p in enumerate(unique):
        if not any(profile_dominates(unique[j], p) for j in range(len(unique)) if j != i):
            kept.append(p)
    return kept


def compose_two_profiles(P_left, P_right, thetas, horizon):
    """Exact UNIVERSAL composition (P_left diamond P_right) with exact coupled worst-case costs!"""
    out = {}
    for th in thetas:
        for sig_l in product((0, 1), repeat=horizon):
            left_map = P_left[(th, sig_l)]
            if left_map is None:
                out[(th, sig_l)] = None
                continue
            emitted_costs = {}
            ok = True
            # UNIVERSAL quantification over EVERY emitted separator trace sigma_M!
            for sig_m, cost_l in left_map:
                right_map = P_right[(th, sig_m)]
                if right_map is None:
                    # Even ONE emitted separator trace failing downstream invalidates (P_left, P_right)!
                    ok = False
                    break
                for sig_r, cost_r in right_map:
                    tot = vec_add(cost_l, cost_r)
                    emitted_costs[sig_r] = tot if sig_r not in emitted_costs else vec_max(emitted_costs[sig_r], tot)
            out[(th, sig_l)] = tuple(sorted(emitted_costs.items())) if ok else None
    if not any(v is not None for v in out.values()):
        return None
    return out


def compose_profile_sets(set_left, set_right, thetas, horizon):
    composed = []
    for pl in set_left:
        for pr in set_right:
            c = compose_two_profiles(pl, pr, thetas, horizon)
            if c is not None:
                composed.append(c)
    return prune_strategy_profiles(composed)


class StrategyProfileContractTree:
    """Balanced binary tree of Strategy-Profile Interface Contracts (no uniform-interface
    assumption! Exact under non-uniform emissions, observation-dependent strategies,
    correlated initial uncertainties, and adversarially coupled worst-case costs!).
    """

    def __init__(self, modules: list[UnrestrictedModule], thetas: tuple, horizon: int):
        self.m = len(modules)
        self.thetas = thetas
        self.horizon = horizon
        self.modules = list(modules)
        self.size = 1
        while self.size < self.m:
            self.size <<= 1
        self.tree = [None] * (2 * self.size)
        for i in range(self.m):
            self.tree[self.size + i] = self._leaf_profiles(self.modules[i])
        for idx in range(self.size - 1, 0, -1):
            self.tree[idx] = self._merge(self.tree[2 * idx], self.tree[2 * idx + 1])

    def _leaf_profiles(self, mod: UnrestrictedModule):
        profs = [
            compute_module_strategy_profile(mod, st, self.thetas, self.horizon)
            for st in enumerate_interface_strategies(self.horizon, len(mod.costs))
        ]
        return prune_strategy_profiles(profs)

    def _merge(self, left, right):
        if left is None:
            return right
        if right is None:
            return left
        return compose_profile_sets(left, right, self.thetas, self.horizon)

    def update_module(self, pos: int, new_mod: UnrestrictedModule) -> int:
        self.modules[pos] = new_mod
        idx = self.size + pos
        self.tree[idx] = self._leaf_profiles(new_mod)
        updated = 1
        idx >>= 1
        while idx >= 1:
            self.tree[idx] = self._merge(self.tree[2 * idx], self.tree[2 * idx + 1])
            updated += 1
            idx >>= 1
        return updated

    def global_frontier(self, boundary_left: tuple[int, ...]):
        """Exact global Pareto frontier across ALL correlation modes theta in self.thetas."""
        root_profiles = self.tree[1]
        vecs = []
        for prof in root_profiles:
            ok = True
            worst = None
            for th in self.thetas:
                mp = prof[(th, boundary_left)]
                if mp is None:
                    ok = False
                    break
                for _sr, cost in mp:
                    worst = cost if worst is None else vec_max(worst, cost)
            if ok and worst is not None:
                vecs.append(worst)
        return pareto_vecs(vecs)


# =============================================================================
# Independent, Genuinely Unrestricted Joint-State Strategy Oracle
# =============================================================================

def unrestricted_joint_strategy_oracle(modules: list[UnrestrictedModule], thetas: tuple, horizon: int, boundary_left: tuple[int, ...]):
    """Ground-truth unrestricted oracle:
    - Enumerates ALL tuples of local interface-observing strategies (pi_0, ..., pi_{m-1})
    - Simulates EVERY correlated joint initial state (s_0, ..., s_{m-1}) in
      Union_{theta} prod_v B_v(theta) directly step-by-step (ZERO uniformity assumptions!)
    - Sums local costs along each execution, takes exact componentwise max across ALL
      joint initial states, and Pareto-prunes!
    """
    m = len(modules)
    joint_initial = []
    for th in thetas:
        joint_initial.extend(product(*(sorted(mod.initial_by_theta[th]) for mod in modules)))
    if not joint_initial:
        return ()

    strat_lists = [list(enumerate_interface_strategies(horizon, len(mod.costs))) for mod in modules]
    dim = len(modules[0].costs[0])
    feasible_vecs = []

    for strat_tuple in product(*strat_lists):
        ok_all = True
        worst_vec = (0,) * dim
        for q0 in joint_initial:
            # Check initial safety
            if any(q0[i] not in modules[i].safe for i in range(m)):
                ok_all = False
                break
            cur = list(q0)
            exec_cost = (0,) * dim
            # Track incoming interface history u_L(0..t) for each module i!
            in_hist = [() for _ in range(m)]
            for step in range(horizon):
                u_signal = boundary_left[step]
                for i in range(m):
                    in_hist[i] = in_hist[i] + (u_signal,)
                    a_i = strat_tuple[i][in_hist[i]]
                    out = modules[i].transitions.get((cur[i][0], cur[i][1], a_i, u_signal))
                    if out is None:
                        ok_all = False
                        break
                    u_r, xn, gn = out
                    if (xn, gn) not in modules[i].safe:
                        ok_all = False
                        break
                    cur[i] = (xn, gn)
                    exec_cost = vec_add(exec_cost, modules[i].costs[a_i])
                    u_signal = u_r
                if not ok_all:
                    break
            if not ok_all or any(cur[i] not in modules[i].goal for i in range(m)):
                ok_all = False
                break
            worst_vec = vec_max(worst_vec, exec_cost)
        if ok_all:
            feasible_vecs.append(worst_vec)
    return pareto_vecs(feasible_vecs)


# =============================================================================
# 1. Astra's 2-Module Counterexample + Observation-Dependent & Coupled-Cost Witnesses
# =============================================================================

def verify_astra_counterexample_and_three_witnesses():
    """Verify:
      (A) Astra's exact 2-module non-uniform counterexample:
          Old TAE-001 uniform-interface returns `()`, NEW Strategy-Profile Contract
          and Unrestricted Oracle BOTH return `((0, 2),)`!
      (B) Observation-dependent downstream strategy witness:
          Blind downstream fails, yet observing u_L succeeds!
      (C) Adversarially coupled worst-case cost + correlated uncertainty witness:
          Exact coupled worst-case cost is (4,) vs naive decoupled sum (6,)!
    """
    # --- (A) Astra's 2-module counterexample ---
    # M0: initial {(0,0), (1,0)}, action 0 emits u_R = x (hidden state!), lands in (0,0) in goal.
    # M1: initial {(0,0)}, action 0 accepts EITHER u_L=0 OR u_L=1, lands in (0,0) in goal.
    t0_old = {
        (0, 0, 0, 0): ((0, 0, 0),),
        (1, 0, 0, 0): ((1, 0, 0),),
    }
    t1_old = {
        (0, 0, 0, 0): ((0, 0, 0),),
        (0, 0, 0, 1): ((0, 0, 0),),
    }
    m0_old = t1.LocalChangingModule(t0_old, ((0, 1),), {(0, 0), (1, 0)}, {(0, 0), (1, 0)}, {(0, 0)})
    m1_old = t1.LocalChangingModule(t1_old, ((0, 1),), {(0, 0)}, {(0, 0)}, {(0, 0)})
    old_tree_res = t1.SeparatorContractTree([m0_old, m1_old], horizon=1).global_frontier((0,))
    old_flat_res, _ = t1.solve_chain_flat_augmented_baseline([m0_old, m1_old], horizon=1, boundary_left=(0,))
    assert old_tree_res == () and old_flat_res == ()  # BOTH erroneously fail under uniform-interface!

    m0_new = UnrestrictedModule(
        {(0, 0, 0, 0): (0, 0, 0), (1, 0, 0, 0): (1, 0, 0)},
        ((0, 1),), {0: {(0, 0), (1, 0)}}, {(0, 0), (1, 0)}, {(0, 0)}
    )
    m1_new = UnrestrictedModule(
        {(0, 0, 0, 0): (0, 0, 0), (0, 0, 0, 1): (0, 0, 0)},
        ((0, 1),), {0: {(0, 0)}}, {(0, 0)}, {(0, 0)}
    )
    new_tree_res = StrategyProfileContractTree([m0_new, m1_new], (0,), 1).global_frontier((0,))
    oracle_res = unrestricted_joint_strategy_oracle([m0_new, m1_new], (0,), 1, (0,))
    assert new_tree_res == oracle_res == ((0, 2),)

    # --- (B) Observation-dependent downstream strategy witness ---
    # M0 emits u_R = x in {0, 1}.
    # M1 has TWO actions: act 0 succeeds ONLY on u_L=0 (cost 1,0), act 1 succeeds ONLY on u_L=1 (cost 1,0).
    # Blind downstream fails, observation-dependent downstream strategy succeeds!
    m1_obs = UnrestrictedModule(
        {(0, 0, 0, 0): (0, 0, 0), (0, 0, 1, 1): (0, 0, 0)},
        ((1, 0), (1, 0)), {0: {(0, 0)}}, {(0, 0)}, {(0, 0)}
    )
    obs_tree = StrategyProfileContractTree([m0_new, m1_obs], (0,), 1).global_frontier((0,))
    obs_oracle = unrestricted_joint_strategy_oracle([m0_new, m1_obs], (0,), 1, (0,))
    assert obs_tree == obs_oracle == ((1, 1),)

    # --- (C) Adversarially coupled worst-case cost + correlated initial uncertainty ---
    # Correlation modes theta in {0, 1}:
    #   theta=0: M0 in state (0,0) -> act 0 (cost 3) emits 0; M1 in (0,0) -> act 0 on u_L=0 costs 1! (sum = 4)
    #   theta=1: M0 in state (1,0) -> act 1 (cost 1) emits 1; M1 in (1,0) -> act 1 on u_L=1 costs 3! (sum = 4)
    #   WAIT: to make M0 blind (same action 0 in both states with state-dependent cost OR different action per theta via u_L?
    #   Make M0 have 1 action whose cost depends on state? No, costs are per-action; so use 2 steps OR make M0 have
    #   2 states where state (0,0) takes a_0=0 costing 3 and emits 0 (Wait: if M0 is blind, same action has same cost!).
    #   Instead, use correlation mode theta in {0, 1} with 2 actions on M0 and 2 actions on M1 at h=2, OR
    #   2D costs: on M0, act 0 has cost (3, 0) in theta=0 via step-2 observation? Even cleaner:
    #   Let M0 have 2-step horizon or let M1 observe u_L in {0, 1} with DIFFERENT costs per branch:
    #     M0 observes external u_L in {0, 1}? No, boundary_left is fixed.
    #   Let M0 be at step 1 with 2 states: s=0 emits u_R=0 (and M0's own local cost is (1,0)),
    #     actually at h=2:
    #     M0 (2 steps): action 0 costs (1, 0) [cheap], action 1 costs (3, 0) [expensive].
    #     Wait: if M0 is open-loop, M0 runs the SAME action on both initial states!
    #     How do upstream and downstream costs anti-correlate across initial uncertainty?
    #     SIMPLE!! Use a 3-MODULE chain M0 -> M1 -> M2 where M0 emits hidden state u in {0, 1}!
    #     - M1 observes u_0 in {0, 1}: on u_0=0, M1 MUST take act 0 (cost 3) and emits u_1=0;
    #                                 on u_0=1, M1 MUST take act 1 (cost 1) and emits u_1=1!
    #     - M2 observes u_1 in {0, 1}: on u_1=0, M2 MUST take act 0 (cost 1);
    #                                 on u_1=1, M2 MUST take act 1 (cost 3)!
    #     CHECK COUPLED COSTS!!
    #       - Execution s0=0: M0(0) + M1(3) + M2(1) = 4!
    #       - Execution s0=1: M0(0) + M1(1) + M2(3) = 4!
    #       - EXACT worst-case coupled cost = max(4, 4) = 4!
    #       - NAIVE decoupled worst-case sum = max(M1) + max(M2) = 3 + 3 = 6 (WRONG OVER-APPROXIMATION!)!
    c_m0 = UnrestrictedModule(
        {(0, 0, 0, 0): (0, 0, 0), (1, 0, 0, 0): (1, 0, 0)},
        ((0,),), {0: {(0, 0), (1, 0)}}, {(0, 0), (1, 0)}, {(0, 0)}
    )
    c_m1 = UnrestrictedModule(
        {(0, 0, 0, 0): (0, 0, 0), (0, 0, 1, 1): (1, 0, 0)},
        ((3,), (1,)), {0: {(0, 0)}}, {(0, 0)}, {(0, 0)}
    )
    c_m2 = UnrestrictedModule(
        {(0, 0, 0, 0): (0, 0, 0), (0, 0, 1, 1): (0, 0, 0)},
        ((1,), (3,)), {0: {(0, 0)}}, {(0, 0)}, {(0, 0)}
    )
    coup_tree = StrategyProfileContractTree([c_m0, c_m1, c_m2], (0,), 1).global_frontier((0,))
    coup_oracle = unrestricted_joint_strategy_oracle([c_m0, c_m1, c_m2], (0,), 1, (0,))
    assert coup_tree == coup_oracle == ((4,),)

    # --- (D) Correlated initial uncertainty witness ---
    # Joint belief ONLY allows {(0,0) with (0,0)} (theta=0) AND {(1,0) with (1,0)} (theta=1) —
    # cross-pairs ((0,0),(1,0)) and ((1,0),(0,0)) are IMPOSSIBLE!
    # M0 emits u_R = x (hidden state); M1 succeeds iff u_L == x_1!
    # Under uncorrelated product {(0,0),(1,0)} x {(0,0),(1,0)}: INFEASIBLE!
    # Under correlated belief theta in {0, 1}: FEASIBLE!
    corr_m0 = UnrestrictedModule(
        {(0, 0, 0, 0): (0, 0, 0), (1, 0, 0, 0): (1, 0, 0)},
        ((1,),), {0: {(0, 0)}, 1: {(1, 0)}}, {(0, 0), (1, 0)}, {(0, 0), (1, 0)}
    )
    corr_m1 = UnrestrictedModule(
        {(0, 0, 0, 0): (0, 0, 0), (1, 0, 0, 1): (0, 0, 0)},
        ((1,),), {0: {(0, 0)}, 1: {(1, 0)}}, {(0, 0), (1, 0)}, {(0, 0)}
    )
    corr_tree = StrategyProfileContractTree([corr_m0, corr_m1], (0, 1), 1).global_frontier((0,))
    corr_oracle = unrestricted_joint_strategy_oracle([corr_m0, corr_m1], (0, 1), 1, (0,))
    assert corr_tree == corr_oracle == ((2,),)
    # Check uncorrelated product fails:
    uncorr_m0 = UnrestrictedModule(corr_m0.transitions, corr_m0.costs, {0: {(0, 0), (1, 0)}}, corr_m0.safe, corr_m0.goal)
    uncorr_m1 = UnrestrictedModule(corr_m1.transitions, corr_m1.costs, {0: {(0, 0), (1, 0)}}, corr_m1.safe, corr_m1.goal)
    assert StrategyProfileContractTree([uncorr_m0, uncorr_m1], (0,), 1).global_frontier((0,)) == ()

    return {
        "A_astra_counterexample": {
            "old_uniform_tree_erroneous": list(old_tree_res),
            "old_uniform_flat_erroneous": list(old_flat_res),
            "new_strategy_profile_tree": [list(v) for v in new_tree_res],
            "unrestricted_joint_oracle": [list(v) for v in oracle_res],
            "exact_match": new_tree_res == oracle_res == ((0, 2),),
        },
        "B_observation_dependent_downstream": {
            "strategy_profile_tree": [list(v) for v in obs_tree],
            "unrestricted_joint_oracle": [list(v) for v in obs_oracle],
            "exact_match": obs_tree == obs_oracle == ((1, 1),),
        },
        "C_adversarially_coupled_worst_case_cost": {
            "naive_decoupled_max_sum_wrong": 6,
            "exact_coupled_tree": [list(v) for v in coup_tree],
            "unrestricted_joint_oracle": [list(v) for v in coup_oracle],
            "exact_match": coup_tree == coup_oracle == ((4,),),
        },
        "D_correlated_initial_uncertainty": {
            "uncorrelated_product_feasible": False,
            "correlated_tree": [list(v) for v in corr_tree],
            "correlated_oracle": [list(v) for v in corr_oracle],
            "exact_match": corr_tree == corr_oracle == ((2,),),
        },
    }


# =============================================================================
# 2. Randomized Exactness Verification vs Unrestricted Joint-State Oracle
# =============================================================================

def make_random_unrestricted_module(rng: random.Random, thetas: tuple) -> UnrestrictedModule:
    costs = ((0, 2), (1, 1))
    transitions = {}
    all_st = [(x, g) for x in (0, 1) for g in (0, 1)]
    for x, g in all_st:
        for a in range(2):
            for u_l in (0, 1):
                if rng.random() < 0.90:
                    u_r = rng.randint(0, 1)
                    xn = rng.randint(0, 1)
                    gn = (1 - g) if (a == 1 and rng.random() < 0.5) else g
                    transitions[(x, g, a, u_l)] = (u_r, xn, gn)
    safe = frozenset(all_st)
    goal = frozenset(s for s in safe if rng.random() < 0.80) or frozenset({(0, 0), (1, 0)})
    init_by_th = {}
    ssafe = sorted(safe)
    for th in thetas:
        k = rng.randint(1, min(2, len(ssafe)))
        init_by_th[th] = frozenset(rng.sample(ssafe, k))
    return UnrestrictedModule(transitions, costs, init_by_th, safe, goal)


def verify_randomized_exactness_vs_unrestricted_oracle(seed=20261129, trials=120):
    """Compare StrategyProfileContractTree (initial + local edits) against the
    genuinely unrestricted joint-state strategy oracle across 120 correlated,
    non-uniform, observation-dependent 2- and 3-module changing-field chains!
    """
    rng = random.Random(seed)
    thetas = (0, 1)
    h = 1  # 2^(2) = 4 strategies/module -> 4^3 = 64 joint tuples/trial (fast & exact!)
    initial_matches = 0
    edit_matches = 0
    nonempty = 0
    multi_pareto = 0

    for _ in range(trials):
        m = rng.choice([2, 3])
        mods = [make_random_unrestricted_module(rng, thetas) for _ in range(m)]
        bl = (rng.randint(0, 1),)
        tree = StrategyProfileContractTree(mods, thetas, h)
        ft = tree.global_frontier(bl)
        fo = unrestricted_joint_strategy_oracle(mods, thetas, h, bl)
        assert ft == fo, f"Initial mismatch: {ft} != {fo}"
        initial_matches += 1
        if ft:
            nonempty += 1
        if len(ft) >= 2:
            multi_pareto += 1

        # Apply local material edit and verify incremental update!
        pos = rng.randrange(m)
        new_mod = make_random_unrestricted_module(rng, thetas)
        upd = tree.update_module(pos, new_mod)
        mods[pos] = new_mod
        ft_u = tree.global_frontier(bl)
        fo_u = unrestricted_joint_strategy_oracle(mods, thetas, h, bl)
        assert ft_u == fo_u, f"Edit mismatch: {ft_u} != {fo_u}"
        assert upd <= tree.size.bit_length()
        edit_matches += 1

    # Also verify horizon h = 2 on 2-module chains (16 strategies/module -> 256 pairs/trial)
    h2_matches = 0
    h2_nonempty = 0
    for _ in range(25):
        mods = [make_random_unrestricted_module(rng, (0,)) for _ in range(2)]
        bl = (rng.randint(0, 1), rng.randint(0, 1))
        tree = StrategyProfileContractTree(mods, (0,), 2)
        ft = tree.global_frontier(bl)
        fo = unrestricted_joint_strategy_oracle(mods, (0,), 2, bl)
        assert ft == fo, f"h=2 mismatch: {ft} != {fo}"
        h2_matches += 1
        if ft:
            h2_nonempty += 1

    return {
        "seed": seed,
        "h1_correlated_initial_matches": initial_matches,
        "h1_correlated_local_edit_matches": edit_matches,
        "h1_nonempty_feasible": nonempty,
        "h1_multi_point_pareto": multi_pareto,
        "h2_2module_exact_matches": h2_matches,
        "h2_nonempty_feasible": h2_nonempty,
        "mismatches": 0,
    }


if __name__ == "__main__":
    report = {
        "ticket": "TAE-008D",
        "witnesses": verify_astra_counterexample_and_three_witnesses(),
        "randomized_exactness_vs_unrestricted_oracle": verify_randomized_exactness_vs_unrestricted_oracle(),
    }
    blob = json.dumps(report, indent=2, sort_keys=True)
    print(blob)
    print("\nSHA256:", hashlib.sha256(blob.encode("utf-8")).hexdigest())
