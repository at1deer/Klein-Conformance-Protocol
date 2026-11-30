# TAE Research Ledger — The Last Equation

**Branch:** `research/tae-last-equation-frontier` (based on `research/tae-last-equation` commit `4690aeb2ba4c47dfe479c8ba946d02070229ddac`)
**Date:** 2026-11-29
**Status:** Active research program (TAE-000 through TAE-007 executed; **not merged to `main` or public alpha**).

---

## 1. Program Summary

This research program investigated replacing the original scalar Transition Action Equation $S(P) = \sum_i L_i (Z_i + \epsilon)(1 - \Phi_i)$ across five frontier mathematical problems (`TAE-001`–`TAE-005`), attacked every candidate claim with a 13-vector adversarial suite (`TAE-006`), and integrated the surviving **Scoped Transition Contract Calculus (TCC)** as a research-branch reference implementation (`TAE-007`).

**Headline finding:** No single scalar equation or universal finite-dimensional compositional summary can replace TAE—we proved mathematically why both are impossible (Theorems 1.3, 3.1, 4.1, 5.1). What *does* survive is a non-scalar, boundary-audited, compositional contract calculus (**TCC**) governed by five sharp structural theorems and exact complexity/representation boundaries.

---

## 2. Failed Conjectures & Minimal Counterexamples Preserved

| Failed Conjecture | Ticket | Minimal Counterexample | Mathematical Lesson |
|---|---|---|---|
| **Conjecture 1.1:** Physical decoupling always factors joint belief-DP frontiers | TAE-001 | Two decoupled 4-state modules sharing one broadcast command (`A` needs `(0,1)`, `B` needs `(1,0)`): individual frontiers `[(2,2,0)]`, joint frontier `[]` | Factorization requires independent local actuation OR controller withdrawal on one side (Thm 1.2) |
| **Conjecture 1.3 (implicit):** Separator-Contract Tree is strongly polynomial in $m$ | TAE-001 / TAE-006 | Hansen $2^i$-weighted chain ($m=2..10$) yields exact Pareto size $2^m$; complete graph $K_m$ yields $\Omega(2^{m h})$ separator states | Speedup is exact on **bounded-treewidth** fields with **bounded integer cost range** (pseudo-polynomial in $C_{\max}$) |
| **Conjecture 2.2a:** For *any* congruence $\pi$, State-Only PDSW restricts to $\Sigma_\pi^{\text{bij}}$ | TAE-002 | 4-state DFA (`t=81`): `delta=((1,1,0),(1,1,0),(2,2,1),(3,3,1))`, `blocks=({0,1},{2,3})`. Non-bij letter `2` maps both blocks into `{0,1}` at distinct states `{0}` and `{1}` | Restriction to $\Sigma_\pi^{\text{bij}}$ is exact for **Class-Preserving PDSW** (and all permutation congruences), NOT State-Only PDSW on non-bijective congruences |
| **Conjecture 3.2a:** State-only $\kappa_{\text{open}}(M, B_0, h)$ bounds all nondeterministic substrates | TAE-003 | 5-state nondeterministic fork (`0 -> {(obs=0,1), (obs=1,2)}`, `1` needs act `0`, `2` needs act `1`): closed-loop succeeds (2 transcripts), state-only $\kappa_{\text{open}} = \text{None}$ | Must lift to trajectory/disturbance covering number $\kappa_{\text{open}}^{\text{traj}}(M, B_0 \times \Omega, h)$ (Thm 3.2) |
| **Conjecture 6.0:** A universal scalar equation exists for action in changing coupled fields | TAE-006 | Joint witnesses: `coat/etch` holonomy, antichain cones, identical-frontier composition clash, hidden-MCU I/O identity | Explicitly `REJECTED`; non-scalar contract structure is mathematically forced |

---

## 3. Reproducible Artifacts, Commands & Output SHA-256 Hashes

All research scripts use pure Python stdlib (zero external dependencies) and deterministic seeds (`20261129`, `20261130`):

| Ticket | Script | Script File SHA-256 | Deterministic Output SHA-256 |
|---|---|---|---|
| TAE-000 | `research/tae/tae000.py` | `db8410781633d67f297ac1eadbdcb30409372be7df30de997e7963eb560a3f4c` | exact baseline (`README.md`) |
| TAE-001 | `research/tae/tae001_changing_field.py` | `78d10cdc8665750a37565799375bffc3061a9c372761dcd45b1dbf083bead12b` | includes wall-clock `ms` benchmark fields |
| TAE-002 | `research/tae/tae002_synchronizing_field.py` | `c8aed03e3189f5ef5067769dbe96786541e5de9afde2d0e0d5658962f594e7d7` | `1689ad1e2a63899d7f29a2e96d678c2efd3662ff45fa245c6da171d6ecefa825` |
| TAE-003 | `research/tae/tae003_action_distribution.py` | `56ec1342bc3a69d75805d1d828f45fa0e8301e204efb23d4982e1ac6681db653` | `8c0bf5f7ea7497839fe80a69614be8362d9c372a23985fc91322fa21b8b83965` |
| TAE-004 | `research/tae/tae004_union_of_fields.py` | `662678890b3e37ed595af8b8acb8e5d6ff288463ce098166c752edf5e0a5ed34` | includes wall-clock `ms` benchmark fields |
| TAE-005 | `research/tae/tae005_independent_examiner.py` | `2b0837c9d9bae6d0843864144c2e9a4b85b4f571172aea1bb8c39d8a01cb12cc` | `623f83895d17989aeacfb3e22a629ec34004f370742a703a0e5888360f87052d` |
| TAE-006 | `research/tae/tae006_adversarial_suite.py` | `018fa0eb366fe55935bbce5d5a8177877cebb0ff5c98412ab0e8ce9df6c0159b` | includes wall-clock `ms` benchmark fields |
| TAE-007 | `src/klein/tcc/*.py`, `tests/test_tcc_conformance.py` | see git tree | `PYTHONPATH=src py -3.12 -m pytest tests/test_tcc_conformance.py tests/test_tae_legacy_regression.py -v` (7/7 passed) |

*(Note on full repository test run: `PYTHONPATH=src py -3.12 -m pytest -q` ran 449 tests: 401 passed, 3 skipped, and 45 failed solely on Ed25519 signature tests because the optional `cryptography` dev package is not installed in the local Python 3.12 environment. Zero non-crypto tests regressed.)*

---

## 4. Formal Claim Ledger Index

See `research/tae/TAE-006.md` Section 4 for the complete 24-row Formal Claim Ledger with official rulings (`14 PROVED`, `4 COUNTEREXAMPLE FOUND`, `2 REDUCES TO PRIOR ART`, `1 CONJECTURE`, `1 REJECTED`, plus exact finite verification counts).

---

## 5. Open Frontier Questions for Next Research Cycle

1. **TAE-002 Extremal Binary-Fiber Synchronization:** For $m = 2$ permutation congruences ($n = 2k$), close the gap between our proven upper bound $k(k+1)/2$ (exact at $k=2,3$) and our $3(k-1)$ lower-bound family—is the true worst case $\Theta(k^2)$ or $\Theta(k)$?
2. **TAE-002 Non-Bijective Congruence State-Only PDSW:** Determine the exact complexity (P vs. NP/PSPACE) of State-Only PDSW when fiber-packing into a single congruence block is allowed.
3. **TAE-001/004 $\epsilon$-Pareto Incremental Contracts:** Construct an incremental separator-contract approximation breaking the Hansen $2^m$ barrier while preserving exact policy compatibility and examiner recoverability.
4. **TAE-005 Strategic Primary vs. Independent Examiner Games:** Extend fixed-policy examiner auditing to two-player partial-observation games where a misaligned primary controller actively attempts to blind or exhaust the examiner.
