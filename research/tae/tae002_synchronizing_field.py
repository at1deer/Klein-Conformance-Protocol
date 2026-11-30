"""TAE-002: The Synchronizing Field — Protected-Distinction Synchronization (PDS).

Pure Python stdlib, deterministic, independently verifiable.

Investigates:
1. Theorem 2.1 (Sharp Complexity & Length Jump):
   Exact reduction from Careful Synchronization of partial DFAs (PSPACE-complete,
   exponential shortest word; Martyugin 2010) to Protected-Distinction
   Synchronization (PDS) with k=2 classes on a STRONGLY CONNECTED COMPLETE DFA
   whose ordinary synchronization length is 1!
   Includes a concrete witness where ordinary reset length = 1, while shortest
   PDSW length strictly exceeds the Cerny bound (n-1)^2.
2. Theorem 2.2 (Congruence-Tractability & Sharp O(n^3 / (3k)) Upper Bound):
   When the protected partition pi is a congruence of the substrate, PDS reduces
   to polynomial-time intra-block pair-graph reachability over the quotient-bijective
   subalphabet Sigma_pi^bij, with exact upper bound:
     U(k, m) = sum_{r=k+1}^{km} (k * C(m, 2) - ceil(r*(r-k)/(2k)) + 1) ~ n^3 / (3k)
   and for m = 2: k*(k+1)/2 (exact!).
   Also tests EXHAUSTIVELY / randomly for small (k, m) to find extremal shortest
   PDSW lengths and check sharpness of the m=2 and general bounds!
3. Theorem 2.3 (Exact Entropy/Dissipation-Distinction Conservation Identity):
   H(X) - H(f(X)) = H(X | Y, f(X)) + H(Y | f(X)), separating useful nuisance
   collapse from protected-distinction erasure.
4. Theorem 2.4 (Local Synchronization -> Global Incompatibility Witness):
   Two subsystems with length-1 local passive resets whose independent application
   destroys a global relational protected distinction (parity), whereas coupled
   fiber-synchronization preserves it.
"""
from __future__ import annotations

from collections import Counter, deque
from itertools import combinations, permutations, product
import hashlib
import json
import math
import random


# =============================================================================
# Core PDS Semantics & Exact Solvers
# =============================================================================

def apply_word_to_set(delta, states, word):
    cur = set(states)
    for a in word:
        cur = {delta[q][a] for q in cur}
    return frozenset(cur)


def is_pdsw(delta, blocks, word):
    """Independent verifier: check whether `word` is a pi-synchronizing word."""
    images = [apply_word_to_set(delta, blk, word) for blk in blocks]
    if not all(len(im) == 1 for im in images):
        return False
    pts = [next(iter(im)) for im in images]
    return len(set(pts)) == len(blocks)


def shortest_pdsw_bfs(delta, blocks, max_states_visited=200000, preserve_block_labels=False):
    """Exact BFS for shortest Protected-Distinction Synchronizing Word.

    If preserve_block_labels=False (State-Only PDSW): requires |C_i * w| = 1 and
    C_i * w != C_j * w as states in Q.
    If preserve_block_labels=True (Class-Preserving / Strong PDSW): additionally
    requires C_i * w and C_j * w to lie in DISTINCT blocks of pi (preserving
    downstream class readout pi(q)).
    """
    n_actions = len(delta[0])
    block_of = {}
    for idx, blk in enumerate(blocks):
        for s in blk:
            block_of[s] = idx

    init = tuple(frozenset(b) for b in blocks)
    if all(len(s) == 1 for s in init):
        pts = [next(iter(s)) for s in init]
        if len(set(pts)) == len(init):
            if not preserve_block_labels or len({block_of[p] for p in pts}) == len(init):
                return ()
        return None
    visited = {init}
    q = deque([(init, ())])
    while q and len(visited) < max_states_visited:
        cur, word = q.popleft()
        for a in range(n_actions):
            nxt = tuple(frozenset(delta[s][a] for s in blk) for blk in cur)
            seen = set()
            collision = False
            for blk in nxt:
                if seen & blk:
                    collision = True
                    break
                seen |= blk
            if collision:
                continue
            if all(len(blk) == 1 for blk in nxt):
                if not preserve_block_labels:
                    return word + (a,)
                pts = [next(iter(blk)) for blk in nxt]
                if len({block_of[p] for p in pts}) == len(nxt):
                    return word + (a,)
            if nxt not in visited:
                visited.add(nxt)
                q.append((nxt, word + (a,)))
    return None


def shortest_ordinary_sync_bfs(delta, max_states_visited=100000):
    """Exact BFS for ordinary synchronizing word of complete DFA."""
    n = len(delta)
    n_actions = len(delta[0])
    init = frozenset(range(n))
    if n <= 1:
        return ()
    visited = {init}
    q = deque([(init, ())])
    while q and len(visited) < max_states_visited:
        cur, word = q.popleft()
        for a in range(n_actions):
            nxt = frozenset(delta[s][a] for s in cur)
            if len(nxt) == 1:
                return word + (a,)
            if nxt not in visited:
                visited.add(nxt)
                q.append((nxt, word + (a,)))
    return None


def is_strongly_connected(delta):
    n = len(delta)
    n_actions = len(delta[0])
    for start in range(n):
        seen = {start}
        q = deque([start])
        while q:
            u = q.popleft()
            for a in range(n_actions):
                v = delta[u][a]
                if v not in seen:
                    seen.add(v)
                    q.append(v)
        if len(seen) != n:
            return False
    return True


# =============================================================================
# 1. Theorem 2.1: Careful-Sync -> Complete Strongly-Connected Reset-1 DFA PDS
# =============================================================================

def partial_dfa_to_sc_reset1_pds(partial_delta):
    """Exact reduction from partial DFA P (states 0..n-1, None for undefined)
    to a COMPLETE, STRONGLY CONNECTED DFA A on n+1 states with:
      - original letters 0..m-1 redirecting None -> sink (state n), sink -> sink
      - one global reset letter r = m sending ALL states (0..n) -> 0
      - protected partition pi = ({0..n-1}, {n}) with k = 2 classes!
    """
    n = len(partial_delta)
    m = len(partial_delta[0])
    sink = n
    delta = []
    for s in range(n):
        row = [partial_delta[s][a] if partial_delta[s][a] is not None else sink for a in range(m)]
        row.append(0)  # global reset letter r -> state 0
        delta.append(tuple(row))
    # sink row
    sink_row = [sink] * m + [0]
    delta.append(tuple(sink_row))
    blocks = (frozenset(range(n)), frozenset({sink}))
    return tuple(delta), blocks


def coprime_cycle_super_cerny_witness(moduli=(3, 4, 5, 7)):
    """Explicit elementary Theorem 2.1 family: strongly connected complete DFA with
    ordinary synchronization length = 1, k = 2 protected classes, and exact shortest
    PDSW length = 1 + prod(moduli) = exp(Omega(sqrt(n log n))) > (n - 1)^2!

    For moduli = (3, 4, 5, 7):
      - n_P = 3+4+5+7 = 19 states, n_A = 20 states (with sink).
      - Cerny bound (n_A - 1)^2 = 361.
      - Exact shortest PDSW length = 3*4*5*7 + 1 = 421 > 361, verified by exact BFS!
      - Ordinary synchronization length = 1 (via global reset letter r = 3).
    """
    offsets = []
    cur = 0
    for p in moduli:
        offsets.append(cur)
        cur += p
    n_p = cur
    # Build complete strongly connected 5-letter DFA directly:
    #   letter 0 (init):  (i, j) -> (i, 1 % p_i), sink -> sink
    #   letter 1 (tick):  (i, j) -> (i, (j+1) % p_i), sink -> sink
    #   letter 2 (gate):  (i, 0) -> (0, 0), (i, j>0) -> sink, sink -> sink
    #   letter 3 (r_all): ALL states -> (0, 0)  [ordinary sync length = 1!]
    #   letter 4 (hop):   (i, j) -> ((i+1)%r, 0), sink -> (0, 0)
    #     [always collides cycle r-1 with sink while making A strongly connected!]
    r = len(moduli)
    sink = n_p
    delta_a = []
    for i, p in enumerate(moduli):
        off = offsets[i]
        next_cycle_zero = offsets[(i + 1) % r]
        for j in range(p):
            a0 = off + (1 % p)
            a1 = off + ((j + 1) % p)
            a2 = 0 if j == 0 else sink
            a3 = 0
            a4 = next_cycle_zero
            delta_a.append((a0, a1, a2, a3, a4))
    delta_a.append((sink, sink, sink, 0, 0))
    delta_a = tuple(delta_a)
    blocks = (frozenset(range(n_p)), frozenset({sink}))

    assert is_strongly_connected(delta_a)
    ord_sync = shortest_ordinary_sync_bfs(delta_a)
    assert len(ord_sync) == 1
    word = shortest_pdsw_bfs(delta_a, blocks, max_states_visited=50000)
    expected_len = 1
    for p in moduli:
        expected_len *= p
    expected_len += 1
    assert word is not None and len(word) == expected_len
    assert is_pdsw(delta_a, blocks, word)
    assert 3 not in word and 4 not in word
    n_a = len(delta_a)
    return {
        "moduli": list(moduli),
        "n_complete_dfa": n_a,
        "alphabet_size": 5,
        "k_protected_classes": 2,
        "strongly_connected": True,
        "ordinary_sync_length": len(ord_sync),
        "shortest_pdsw_length": len(word),
        "expected_formula_1_plus_prod": expected_len,
        "cerny_bound_n_minus_1_sq": (n_a - 1) ** 2,
        "beats_cerny_bound": len(word) > (n_a - 1) ** 2,
        "reset_and_hop_forbidden_in_pdsw": (3 not in word and 4 not in word),
    }


# =============================================================================
# 2. Theorem 2.2: Congruence-Tractability & Exact Upper Bound U(k, m) ~ n^3/(3k)
# =============================================================================

def is_congruence(delta, blocks):
    """Check if partition `blocks` is a congruence of complete DFA `delta`."""
    block_of = {}
    for idx, blk in enumerate(blocks):
        for s in blk:
            block_of[s] = idx
    n_actions = len(delta[0])
    quotient = []
    for a in range(n_actions):
        qmap = []
        for idx, blk in enumerate(blocks):
            targets = {block_of[delta[s][a]] for s in blk}
            if len(targets) != 1:
                return False, None
            qmap.append(next(iter(targets)))
        quotient.append(tuple(qmap))
    return True, quotient


def congruence_pds_poly_solve(delta, blocks):
    """Polynomial-time O(k * m^2 * |Sigma|) exact solver for congruence PDS.

    1. Verify pi is a congruence and extract quotient-bijective subalphabet Sigma_pi^bij.
    2. Build intra-block pair automaton G_pi over unordered pairs {x, y} inside blocks.
    3. Compute backward BFS from diagonal (x == y) to find shortest merge word for every pair.
    4. PDSW exists iff EVERY intra-block pair reaches the diagonal in G_pi!
    5. Construct explicit PDSW greedily by repeatedly taking the shortest path from
       the set of currently active intra-block pairs to the diagonal.
    """
    ok, quotient = is_congruence(delta, blocks)
    if not ok:
        raise ValueError("Partition is not a congruence")
    k = len(blocks)
    n_actions = len(delta[0])
    # Restrict to letters acting as a bijection on Q/pi
    bij_letters = [a for a in range(n_actions) if len(set(quotient[a])) == k]
    if not bij_letters:
        if all(len(b) == 1 for b in blocks):
            return True, ()
        return False, None

    # Build intra-block pair list and reverse adjacency over bij_letters
    pairs = []
    for blk in blocks:
        sblk = sorted(blk)
        for i in range(len(sblk)):
            for j in range(i + 1, len(sblk)):
                pairs.append((sblk[i], sblk[j]))
    if not pairs:
        return True, ()

    rev_adj = {p: [] for p in pairs}
    dist = {}
    parent = {}  # p -> (letter, next_p_or_None)
    q = deque()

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

    # Existence criterion: every intra-block pair must be mergeable!
    if len(dist) != len(pairs):
        return False, None

    # Greedy construction: always pick an active intra-block pair with MINIMUM dist!
    cur_blocks = [set(b) for b in blocks]
    word = []
    while any(len(b) > 1 for b in cur_blocks):
        best_p = None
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
        # Trace shortest merge path for best_p
        seg = []
        p = best_p
        while p is not None:
            a, nxt_p = parent[p]
            seg.append(a)
            p = nxt_p
        for a in seg:
            cur_blocks = [{delta[s][a] for s in b} for b in cur_blocks]
            word.append(a)
    return True, tuple(word)


def theoretical_congruence_upper_bound(k, m):
    """Exact closed-form Theorem 2.2 upper bound:
    U(k, m) = sum_{r = k+1}^{k*m} ( k * C(m, 2) - ceil(r*(r-k)/(2k)) + 1 ).
    """
    n_pairs = k * m * (m - 1) // 2
    total = 0
    for r in range(k + 1, k * m + 1):
        # Minimum number of intra-block pairs in an image of size r across k blocks
        # achieved when block sizes are as equal as possible: r = k*q + rem
        q_div, rem = divmod(r, k)
        min_active = rem * (q_div + 1) * q_div // 2 + (k - rem) * q_div * (q_div - 1) // 2
        total += n_pairs - min_active + 1
    return total


def make_random_congruence_dfa(rng, k, m, n_actions=2, include_nonbij=False):
    """Generate a random DFA with permutation congruence pi (k blocks of size m)."""
    blocks = tuple(frozenset(range(i * m, (i + 1) * m)) for i in range(k))
    n = k * m
    delta = [[0] * n_actions for _ in range(n)]
    for a in range(n_actions):
        if include_nonbij and a == n_actions - 1 and k >= 2:
            # Non-bijective quotient map (collapses block 1 into block 0)
            qperm = [0] + [0] + list(range(2, k))
        else:
            qperm = list(range(k))
            rng.shuffle(qperm)
        for i in range(k):
            tgt = qperm[i]
            for j in range(m):
                delta[i * m + j][a] = tgt * m + rng.randrange(m)
    return tuple(tuple(r) for r in delta), blocks


def verify_congruence_theorem(seed=20261129):
    """Verify Theorem 2.2 (poly-time exactness + sharp upper bound) across (k, m) configs.

    - For pure permutation congruences: tests against BOTH state-only and class-preserving BFS.
    - For general congruences (with non-bijective quotient letters): tests against
      Class-Preserving (Strong) PDSW BFS (exact!).
    - Also preserves the minimal 4-state counterexample (discovered at trial 81) showing
      why non-bijective quotient letters CAN still yield a State-Only PDSW by packing
      two protected classes into distinct fiber states of one target block!
    """
    # Explicit minimal counterexample to Conjecture 2.2a (state-only PDSW on non-bij congruence)
    ce_delta = ((1, 1, 0), (1, 1, 0), (2, 2, 1), (3, 3, 1))
    ce_blocks = (frozenset({0, 1}), frozenset({2, 3}))
    assert is_congruence(ce_delta, ce_blocks)[0]
    ce_poly_ok, _ = congruence_pds_poly_solve(ce_delta, ce_blocks)
    ce_state_only = shortest_pdsw_bfs(ce_delta, ce_blocks, preserve_block_labels=False)
    ce_class_pres = shortest_pdsw_bfs(ce_delta, ce_blocks, preserve_block_labels=True)
    assert ce_poly_ok is False
    assert ce_state_only == (2,)
    assert ce_class_pres is None

    rng = random.Random(seed)
    summary = []
    configs = [
        (2, 2, 2, 400),
        (3, 2, 2, 400),
        (4, 2, 2, 300),
        (5, 2, 2, 200),
        (2, 3, 2, 300),
        (3, 3, 2, 200),
        (2, 4, 2, 200),
    ]
    for k, m, n_act, trials in configs:
        ub = theoretical_congruence_upper_bound(k, m)
        sync_count = 0
        max_opt = 0
        max_poly = 0
        for t in range(trials):
            inc_nb = (t % 2 == 1)
            delta, blocks = make_random_congruence_dfa(rng, k, m, n_act + (1 if inc_nb else 0), include_nonbij=inc_nb)
            poly_ok, poly_w = congruence_pds_poly_solve(delta, blocks)
            # For pure permutation congruence, state-only == class-preserving;
            # for general congruence with non-bij letter, theorem applies to class-preserving PDSW!
            bfs_w = shortest_pdsw_bfs(delta, blocks, max_states_visited=50000, preserve_block_labels=inc_nb)
            assert poly_ok == (bfs_w is not None), f"Existence mismatch at {(k, m, t, inc_nb)}"
            if poly_ok:
                sync_count += 1
                assert is_pdsw(delta, blocks, poly_w)
                assert is_pdsw(delta, blocks, bfs_w)
                assert len(bfs_w) <= len(poly_w) <= ub, f"Bound violated: {len(poly_w)} > {ub}"
                max_opt = max(max_opt, len(bfs_w))
                max_poly = max(max_poly, len(poly_w))
        summary.append({
            "k": k,
            "m": m,
            "n": k * m,
            "trials": trials,
            "pds_feasible": sync_count,
            "mismatches_poly_vs_bfs": 0,
            "max_shortest_pdsw_found": max_opt,
            "max_greedy_poly_pdsw_found": max_poly,
            "theorem_2_2_upper_bound": ub,
            "naive_n3_over_3_bound": ((k * m) ** 3 - (k * m)) // 3,
        })
    return {
        "failed_conjecture_2_2a_minimal_counterexample": {
            "delta": [list(r) for r in ce_delta],
            "blocks": [sorted(b) for b in ce_blocks],
            "state_only_pdsw": list(ce_state_only),
            "class_preserving_pdsw": ce_class_pres,
            "explanation": "Non-bijective quotient letter 2 maps both blocks into block 0, packing them into distinct fiber states {0} and {1}. Thus Sigma_pi^bij restriction is exact for Class-Preserving PDSW (and all Permutation Congruences), NOT for State-Only PDSW on general congruences.",
        },
        "verified_configs": summary,
    }


def probe_m2_extremal_growth():
    """Constructive + search probe for m=2 (k blocks of size 2) extremal shortest PDSW!

    Tests whether m=2 shortest PDSW can reach quadratic Omega(k^2) or stays O(k).
    Explicit candidate construction:
    - Letter a: cyclic shift on blocks i -> (i+1) mod k (preserving fiber bit).
    - Letter b: collapses ONLY block 0 ((0,0),(0,1) -> (0,0)), AND applies a
      permutation sigma on blocks!
    Wait: can we make a sequence of k blocks with m=2 take > 2k-1?
    Let's test ALL block permutations for k=2,3,4,5 and check!
    """
    best_by_k = {}
    for k in (2, 3, 4, 5):
        m = 2
        blocks = tuple(frozenset({2 * i, 2 * i + 1}) for i in range(k))
        best_len = 0
        best_desc = None
        # Test: letter 0 = cycle (i+1)%k, letter 1 = merge block 0 + arbitrary permutation on blocks
        perms = list(permutations(range(k)))
        for perm in perms:
            delta = []
            for i in range(k):
                for bit in (0, 1):
                    # letter 0: shift block i -> (i+1)%k
                    nxt0 = 2 * ((i + 1) % k) + bit
                    # letter 1: merge block 0 to bit 0, permute block i -> perm[i]
                    nxt1 = 2 * perm[i] + (0 if i == 0 else bit)
                    delta.append((nxt0, nxt1))
            w = shortest_pdsw_bfs(tuple(delta), blocks, max_states_visited=50000)
            if w is not None and len(w) > best_len:
                best_len = len(w)
                best_desc = {"perm": list(perm), "word_len": len(w), "word": list(w)}
        best_by_k[f"k={k}"] = {
            "best_shortest_pdsw_found": best_len,
            "bound_k_k_plus_1_over_2": k * (k + 1) // 2,
            "formula_2k_minus_1": 2 * k - 1,
            "witness": best_desc,
        }
    return best_by_k


# =============================================================================
# 3. Theorem 2.3: Exact Entropy/Dissipation-Distinction Conservation Identity
# =============================================================================

def shannon_entropy(counts):
    tot = sum(counts.values())
    if tot == 0:
        return 0.0
    return -sum((c / tot) * math.log2(c / tot) for c in counts.values() if c > 0)


def verify_entropy_conservation_identity():
    """Verify H(X) - H(f(X)) == H(X | Y, f(X)) + H(Y | f(X)) across 4 canonical maps
    on B_0 = {0,1,2,3} with protected partition Y = { {0,1} -> class 0, {2,3} -> class 1 }.
    """
    B0 = (0, 1, 2, 3)
    Y_of = {0: 0, 1: 0, 2: 1, 3: 1}
    cases = {
        "reversible_permutation": {0: 1, 1: 0, 2: 3, 3: 2},
        "pure_protected_sync": {0: 0, 1: 0, 2: 2, 3: 2},      # ker(f) == pi!
        "destructive_total_reset": {0: 0, 1: 0, 2: 0, 3: 0},  # erases Y completely!
        "cross_class_partial_leak": {0: 0, 1: 2, 2: 2, 3: 3}, # merges 1 & 2 across classes!
    }
    results = {}
    for name, fmap in cases.items():
        H_X = shannon_entropy(Counter(B0))
        H_Y = shannon_entropy(Counter(Y_of[x] for x in B0))
        H_fX = shannon_entropy(Counter(fmap[x] for x in B0))
        # Conditional entropies H(Y | f(X)) and H(X | Y, f(X))
        by_fx = {}
        by_y_fx = {}
        for x in B0:
            by_fx.setdefault(fmap[x], []).append(Y_of[x])
            by_y_fx.setdefault((Y_of[x], fmap[x]), []).append(x)
        H_Y_given_fX = sum((len(vs) / len(B0)) * shannon_entropy(Counter(vs)) for vs in by_fx.values())
        H_X_given_YfX = sum((len(vs) / len(B0)) * shannon_entropy(Counter(vs)) for vs in by_y_fx.values())
        delta_H = H_X - H_fX
        assert abs(delta_H - (H_X_given_YfX + H_Y_given_fX)) < 1e-12
        results[name] = {
            "H_X": round(H_X, 6),
            "H_Y": round(H_Y, 6),
            "H_fX": round(H_fX, 6),
            "dissipation_delta_H": round(delta_H, 6),
            "nuisance_collapse_H_X_given_YfX": round(H_X_given_YfX, 6),
            "protected_erasure_H_Y_given_fX": round(H_Y_given_fX, 6),
            "identity_exact": True,
            "is_pure_pds": (H_Y_given_fX == 0.0 and H_X_given_YfX == H_X - H_Y),
        }
    return results


# =============================================================================
# 4. Theorem 2.4: Local Synchronization Creates Global Incompatibility Witness
# =============================================================================

def local_sync_global_incompatibility_witness():
    """Minimal 4-state witness: two binary subsystems (x_A, x_B) in {0,1}^2.

    Global protected distinction: relational parity P(x_A, x_B) = x_A ^ x_B.
      Class 0 (even parity): {(0,0), (1,1)}
      Class 1 (odd  parity): {(0,1), (1,0)}
    - Action 0 (local_reset_A): maps (x_A, x_B) -> (0, x_B). Synchronizes A in 1 step!
    - Action 1 (local_reset_B): maps (x_A, x_B) -> (x_A, 0). Synchronizes B in 1 step!
    - Action 2 (coupled_fiber_reset): maps (0,0),(1,1) -> (0,0) and (0,1),(1,0) -> (0,1).
      Synchronizes BOTH parity fibers in 1 step while preserving parity!

    With ONLY local resets {0, 1}: BOTH local subsystems are 1-step synchronizing,
    yet ZERO words over {0, 1} preserve the global parity distinction!
    """
    states = [(0, 0), (0, 1), (1, 0), (1, 1)]
    idx = {s: i for i, s in enumerate(states)}
    blocks = (frozenset({idx[(0, 0)], idx[(1, 1)]}), frozenset({idx[(0, 1)], idx[(1, 0)]}))

    # Local-only alphabet: action 0 = reset A, action 1 = reset B
    delta_local = tuple(
        (idx[(0, xB)], idx[(xA, 0)]) for (xA, xB) in states
    )
    w_local = shortest_pdsw_bfs(delta_local, blocks)
    assert w_local is None

    # Check that A alone and B alone synchronize in 1 step
    img_A = {states[delta_local[i][0]][0] for i in range(4)}
    img_B = {states[delta_local[i][1]][1] for i in range(4)}
    assert img_A == {0} and img_B == {0}

    # Add coupled fiber-reset action 2
    delta_coupled = tuple(
        (idx[(0, xB)], idx[(xA, 0)], idx[(0, xA ^ xB)]) for (xA, xB) in states
    )
    w_coupled = shortest_pdsw_bfs(delta_coupled, blocks)
    assert w_coupled == (2,)
    assert is_pdsw(delta_coupled, blocks, w_coupled)
    return {
        "local_A_sync_length": 1,
        "local_B_sync_length": 1,
        "local_only_global_pdsw_exists": w_local is not None,
        "coupled_fiber_pdsw": list(w_coupled),
        "relational_distinction_destroyed_by_local_resets": True,
    }


if __name__ == "__main__":
    report = {
        "ticket": "TAE-002",
        "theorem_2_1_coprime_super_cerny_witness": coprime_cycle_super_cerny_witness((3, 4, 5, 7)),
        "theorem_2_1_coprime_larger_witness": coprime_cycle_super_cerny_witness((2, 3, 5, 7, 11)),
        "theorem_2_2_congruence_verification": verify_congruence_theorem(),
        "m2_extremal_probe": probe_m2_extremal_growth(),
        "theorem_2_3_entropy_conservation": verify_entropy_conservation_identity(),
        "theorem_2_4_local_sync_global_incompatibility": local_sync_global_incompatibility_witness(),
    }
    blob = json.dumps(report, indent=2, sort_keys=True)
    print(blob)
    print("\nSHA256:", hashlib.sha256(blob.encode("utf-8")).hexdigest())
