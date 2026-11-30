# TAE Research Ledger — The Last Equation (Historical record through TAE-008F)

**Branch:** `research/tae-last-equation-frontier` (based on `research/tae-last-equation` commit `4690aeb2ba4c47dfe479c8ba946d02070229ddac`)
**Date:** 2026-11-29
**Status:** Active research program (TAE-000 through TAE-008 replayed; scoped recovery adjudication complete locally; **not merged to `main` or public alpha**).

---

**Successor:** See [TAE-009](TAE-009.md) and the [1.0.0a2 release ledger](RELEASE-LEDGER.md) for the subsequent authorized planning/evidence work. The historical 008F gate below is retained in its original scope.

## 1. Program Summary & TAE-008 Pivot

Independent peer audit by Astra verified all TAE-000..006 scripts and SHA-256 digests, and identified five major theoretical & implementation issues addressed in **TAE-008** ([TAE-008.md](TAE-008.md)):
1. **008A:** Unrestricted-alphabet binary-fiber $k(k+1)/2$ attainment reduces directly to prior art (zero-automaton / partial-injective mortality, Rystsov 1997); fixed-alphabet binary ($|\Sigma|=2$) strictly fails to attain $k(k+1)/2$ at $k=4$ (exact max `9 < 10`) while ternary attains `10`. Theorem 2.1 connectivity repaired without vacuous constant collapse letters.
2. **008B:** Refuted TAE-004's arbitrary-subset claim; proved Astra's exact strong-planning policy-language count $N_0=2,\; N_h = 2[1+(N_{h-1}-1)^r]^a$ (202 summary bits at $a=r=2, h=4$, matching DTTA / path-closed tree languages) and established the exact **non-rectangular TCC boundary** (global cross-branch protected distinctions, aliased examiners, cross-branch relational invariants, cross-branch additive budgets, shared decisions).
3. **008C (Primary Frontier Result):** Refuted mandatory irreversible dissipation in controller withdrawal; proved the **Necessary & Sufficient Basin-Capacity Theorem (Thm 8C.1)**, **Subgroup-Orbit Obstruction Theorem (Thm 8C.2)**, and **Exact Action-Compatibility Conservation Identity (Thm 8C.3)** separating uncertainty destruction ($\Delta H_0$) from **reversible basin/affordance alignment** ($\Delta \text{Irrel}$) and separating model-level Shannon loss from thermodynamic dissipation.
4. **008D:** Reproduced Astra's 2-module non-uniform-interface counterexample; scoped Theorem 1.1 to uniform-interface semantics and proved the **Unrestricted Strategy-Profile Interface Contract Theorem (Thm 8D.1)** matching an unrestricted joint-state oracle 265/265 (0 mismatches) across correlated beliefs, observation-dependent strategies, and adversarially coupled worst-case costs.
5. **008E–008F:** Hardened `src/klein/tcc/` (cryptographic `model_digest` binding, global cross-branch protection, non-rectangular completeness, replay-grounded anti-self-reporting accounting, explicit certificate-kind taxonomy), passed **447 passed / 7 skipped / 0 failed** in default recovery suite; full-conformance mode **445 passed / 9 skipped / 0 failed** (Rust unavailable; unsupported Python/NumPy versions, see recovery report), and replaced overclaimed universal scalar/finite-dimensional impossibility claims with precise representational impossibility results.

---

## 2. Refuted Conjectures & Minimal Counterexamples Preserved

| Refuted Claim / Conjecture | Ticket | Minimal Counterexample | Mathematical Correction |
|---|---|---|---|
| **Conj. 1.1:** Physical decoupling always factors joint belief-DP frontiers | TAE-001 | Two decoupled 4-state modules sharing one broadcast command (`A`: `(0,1)`, `B`: `(1,0)`): individual `[(2,2,0)]`, joint `[]` | Independent product assumptions or universal passive compatibility are sufficient; compatible shared active policies are also possible |
| **Conj. 1.3 (implicit):** `SeparatorContractTree` is strongly polynomial in $m$ | TAE-001 / 006 | Hansen $2^i$-weighted chain ($2^m$ exact Pareto points); $K_m$ ($\Omega(2^{mh})$ separator) | Pseudo-polynomial in cost range on bounded-treewidth fields only |
| **TAE-001 Thm 1.1 (unrestricted scope):** Uniform-interface `SeparatorContractTree` works for arbitrary coupled modules | **TAE-008D** (Astra) | 2-module witness: upstream emits hidden state $u_R = x \in \{0,1\}$, downstream accepts either: old tree & flat baseline erroneously return `()` | Restricted Thm 1.1 to uniform interfaces; built unrestricted **Strategy-Profile Contracts (Thm 8D.1)** matching unrestricted oracle 265/265 |
| **Conj. 2.2a:** State-Only PDSW on any congruence restricts to $\Sigma_\pi^{\text{bij}}$ | TAE-002 | 4-state DFA (`t=81`): non-bijective letter `2` packs both blocks into block 0's fiber `{0}`, `{1}` | Restriction exact for Class-Preserving PDSW and permutation congruences only |
| **TAE-002 Thm 2.1 (strong connectivity):** Adding constant reset letters yields strong connectivity | **TAE-008A** (Astra) | Constant collapse letters supply global strong connectivity vacuously without usable PDS edges | Repaired to 3-letter complete DFA with absorbing sink (0 dead constant letters, ordinary sync length 2, PDSW 421) |
| **Conj. 3.2a:** State-only $\kappa_{\text{open}}(B_0)$ bounds nondeterministic dynamics | TAE-003 | 5-state nondeterministic fork: closed-loop succeeds (2 transcripts), state-only $\kappa_{\text{open}} = \text{None}$ | Lifted to disturbance-realization covering number $\kappa_{\text{open}}^{\text{traj}}(B_0 \times \Omega)$ |
| **TAE-003 Thm 3.3 (mandatory dissipation):** Passive controller withdrawal always requires irreversible state-merging dissipation | **TAE-008C** (Astra) | 4-state bijection $\varphi=(0\leftrightarrow 2)(1\leftrightarrow 3)$ maps $B_0=\{0,1\}$ into basin $S(a_{\text{common}})=\{2,3\}$: $\kappa: 2\to 1$ with $\Delta H = 0$, erasure $= 0$ | Replaced by **Thm 8C.1–8C.3**: $b_{\text{mat}} = \Delta H_0 + \Delta \text{Irrel}$; reversible withdrawal possible iff $|B_0| \le C_k(\mathcal{H})$; Shannon loss $\neq$ heat |
| **TAE-004 Thm 4.1 (arbitrary subsets):** Every subset of $\Pi_h$ is realizable by strong planning ($1{,}045{,}459$ bits at $h=4$) | **TAE-008B** (Astra) | Non-rectangular subset `{(0,(L,R)), (0,(R,L))}` unrealizable by ordinary strong planning (519,288 of 524,288 subsets at $h=2$ unrealizable!) | Proved exact DTTA count $N_h = 2[1+(N_{h-1}-1)^r]^a$ (**202 bits** at $h=4$) + **Thm 8B.2** characterizing non-rectangular TCC constraints |
| **TAE-006 C-600 (overclaimed wording):** "No scalar or finite-dimensional object can represent a finite contract" | **TAE-008F** (Astra) | Arbitrary-precision real / Gödel encoding can encode any finite structure | Replaced by precise algebraic, order-theoretic, and bounded-bit-width impossibility results |

---

## 3. Re-Adjudicated Formal Claim Ledger (Official Rulings through TAE-008)

| Claim ID | Ticket | Concise Claim Statement | Re-Adjudicated Ruling | Notes / Correction |
|---|---|---|---|---|
| **C-000** | TAE-000 | Finite belief-space strong planning with vector Pareto frontiers | `REDUCES TO PRIOR ART` | Bertoli et al. (2006) |
| **C-100** | TAE-001 | Finite unfactored ARF $(X, \mathcal{G})$ exceeds augmented-state expressive power | `REDUCES TO PRIOR ART` | Exact bijection with $Q_{\text{aug}} = X \times \mathcal{G}$ |
| **C-101** | TAE-001 | Physical decoupling always factors joint belief-DP frontiers | `COUNTEREXAMPLE FOUND` | Shared-broadcast counterexample |
| **C-102** | TAE-001 / 008D | Uniform-interface `SeparatorContractTree` gives exact $O(\log m)$ local updates (scoped to uniform interfaces, bounded treewidth, bounded costs) | `PROVED` | Scope narrowed per 008D; 360/360 matches; 97.5× vs. memoized DP at $m=5$ |
| **C-102b** | TAE-008D | Strategy-profile composition, conditionally Cartesian initial states given theta, deterministic feed-forward chain, incoming-signal-history local strategies, fixed horizon, additive module costs and universal safety/goal | `PROVED` under declared model; `EXACT FINITE RESULT` for replay | 265/265 seeded comparisons; no arbitrary correlated uncertainty, feedback or general distributed synthesis claim; O(log m) nodes, not time |
| **C-103** | TAE-001 / 006 | `SeparatorContractTree` is strongly polynomial for arbitrary weights & graphs | `COUNTEREXAMPLE FOUND` | Hansen $2^m$ Pareto blowup + $K_m$ separator blowup |
| **C-104** | TAE-001 | Independent actuation or withdrawal is necessary for factorization | `COUNTEREXAMPLE FOUND` | Compatible shared active words can succeed. Independent product assumptions and universal passive compatibility are sufficient only in their scopes; see recovery report. |
| **C-105** | TAE-001 / 008F | Static commutative additive edge functionals cannot represent non-commuting rewrites; scalar order-embeddings cannot preserve continuation-cone antichains | `PROVED` | Precisely scoped per 008F (distinguished from Gödel/arbitrary-precision encoding) |
| **C-201** | TAE-002 / 008A | Protected-distinction synchronization complexity and lengths | `INDETERMINATE` for full hardness / unrestricted exponential claim; `EXACT FINITE RESULT` for witnesses | 3-letter absorbing-sink coprime construction is not strongly connected and has ordinary reset length 2; 421-step witness replayed. Strong-connectivity variant and original reductions require separate proof/provenance audit. |
| **C-202a** | TAE-002 | State-Only PDSW on general congruences restricts to $\Sigma_\pi^{\text{bij}}$ | `COUNTEREXAMPLE FOUND` | 4-state fiber-packing counterexample (`t=81`) |
| **C-202b** | TAE-002 | Class-preserving PDSW on congruences (state-only on permutation congruences) via pair reachability | `PROVED` within stated pair-graph assumptions | Pair preprocessing O(k m² |Sigma|) is not automatically full word-construction runtime; 2,000 finite matches reported and reproduced. |
| **C-202c** | **TAE-008A** | Binary-fiber ($m=2$) permutation-congruence sync $\cong$ partial-injective (zero) automaton mortality; unrestricted $k(k+1)/2$ attainment | `REDUCES TO PRIOR ART` | Rystsov (1997) $n(n-1)/2$ zero-automaton threshold on $n=k+1$ states; Astra potential proof verified $k=1..7$ |
| **C-202d** | TAE-008A | Fixed binary alphabet partial-injective mortality: k=2,3,4 full maxima 3,6,9; ternary k=4 attains 10 | `EXACT FINITE RESULT` | 28/595/21,945 pairs; k=5,6 total-permutation + one-kill subclass maxima 12,16, not global bounds; fixed-alphabet asymptotics open. |
| **C-203** | TAE-002 | Pure PDS satisfies $\Delta H(X) = H(X \mid Y, f(X)) + H(Y \mid f(X))$ | `PROVED` | Exact Shannon identity (logical entropy, NOT automatically thermodynamic heat!) |
| **C-204** | TAE-002 | Local 1-step passive resets can destroy global relational protected distinctions | `PROVED` | 4-state parity witness |
| **C-301** | TAE-003 | No external I/O-only functional distinguishes concealed local control from genuine passive morphology | `PROVED` | SHA-256 identical external I/O tables |
| **C-302a** | TAE-003 | State-only $\kappa_{\text{open}}(B_0)$ bounds arbitrary nondeterministic substrates | `COUNTEREXAMPLE FOUND` | 5-state nondeterministic fork |
| **C-302b** | TAE-003 | Trajectory covering number $\kappa_{\text{open}}^{\text{traj}}(B_0 \times \Omega, h)$ lower-bounds leaves, transcripts, and external sensing bits | `PROVED` | 0/3,272 violations |
| **C-303-old** | TAE-003 | Passive controller withdrawal necessarily requires irreversible state-merging dissipation | `COUNTEREXAMPLE FOUND` | **REFUTED by Astra (008C)** via bijective withdrawal witness |
| **C-303-new** | TAE-008C | Basin-capacity equivalence for unrestricted permutations; subgroup orbit criterion; covering-number and entropy decompositions | `PROVED` for finite nonempty coverable sets and stated transformations; novelty `INDETERMINATE` | Elementary maximum-coverage / orbit and entropy identities; 600 seeded checks, 447 possible/153 not reversible. No physical attribution, general conservation law, or thermodynamic claim. |
| **C-401-old** | TAE-004 | Every subset of $\Pi_h$ is realizable by ordinary strong planning ($1{,}045{,}459$ bits at $h=4$) | `COUNTEREXAMPLE FOUND` | **REFUTED by Astra (008B)** |
| **C-401-new** | **TAE-008B** | Ordinary strong-planning policy languages are exactly path-closed / DTTA languages of count $N_h = 2[1+(N_{h-1}-1)^r]^a$ (202 summary bits at $h=4, a=r=2$) | `PROVED` (eq. to `REDUCES TO PRIOR ART` DTTA) | Exhaustively verified $N_2 = 5{,}000 / 524{,}288$; Comon et al. / Virágh DTTA equivalence |
| **C-401b** | TAE-008B | Global protected distinctions, aliased examiner transcripts and cross-branch constraints can break rectangularity | `PROVED` by scoped examples; 512 examiner realizability `INDETERMINATE` | Original diagonal examiner example exposed action labels; actual public-action anti-diagonal regression now tested. Arbitrary relational predicate count is not implemented-examiner capacity. |
| **C-402** | TAE-004 | Helly number $\mathcal{H}(\mathcal{C})$ governs local-to-global compatibility; $\mathcal{H}=2, d+1$ & treewidth-$w$ invariants | `PROVED` | Unifies Helly/treewidth prior art; 800/800 + 100/100 verified |
| **C-403** | TAE-004 | QuickXplain extracts certified MICs in $O(|U|\log(m/|U|))$ queries | `PROVED` | Junker (2004) applied to policy compatibility |
| **C-501** | TAE-005 | Four compositional obstructions break independent correctability | `PROVED` | Minimal witnesses |
| **C-502** | TAE-005 | Non-aliasing + separated recovery/reserves + local kernel membership under product assumptions | `PROVED` under stipulated independence; `EXACT FINITE RESULT` for 100 comparisons | Fixed primary policy, declared correction interface and separate reserve; no adversarial synthesis or general local-edit guarantee. |
| **C-503** | TAE-005 | Infinite-emergency reserve viability holds iff $\theta \ge c_{\text{max}} \wedge \Delta R \ge c_{\text{max}}$ | `PROVED` | 3,375/3,375 exhaustive fixed-point matches |
| **C-600-rep** | TAE-008F | Fixed commutative operation-label sum cannot encode reorder-sensitive action; scalar order embedding cannot preserve incomparability; bounded-bit summaries and external I/O non-identifiability | `PROVED` under stated information and context assumptions | No general scalar/finite-dimensional impossibility, no stronger asymptotic lower bound for implemented TCC. |

---

## 4. Reproducible Artifacts & Cryptographic Hashes

| Ticket | Script | Script File SHA-256 | Deterministic Output SHA-256 |
|---|---|---|---|
| TAE-000 | `research/tae/tae000.py` | `db8410781633d67f297ac1eadbdcb30409372be7df30de997e7963eb560a3f4c` | baseline (`README.md`) |
| TAE-001 | `research/tae/tae001_changing_field.py` | `78d10cdc8665750a37565799375bffc3061a9c372761dcd45b1dbf083bead12b` | contains wall-clock `ms` timings |
| TAE-002 | `research/tae/tae002_synchronizing_field.py` | `c8aed03e3189f5ef5067769dbe96786541e5de9afde2d0e0d5658962f594e7d7` | `1689ad1e2a63899d7f29a2e96d678c2efd3662ff45fa245c6da171d6ecefa825` |
| TAE-003 | `research/tae/tae003_action_distribution.py` | `56ec1342bc3a69d75805d1d828f45fa0e8301e204efb23d4982e1ac6681db653` | `8c0bf5f7ea7497839fe80a69614be8362d9c372a23985fc91322fa21b8b83965` |
| TAE-004 | `research/tae/tae004_union_of_fields.py` | `662678890b3e37ed595af8b8acb8e5d6ff288463ce098166c752edf5e0a5ed34` | contains wall-clock `ms` timings |
| TAE-005 | `research/tae/tae005_independent_examiner.py` | `2b0837c9d9bae6d0843864144c2e9a4b85b4f571172aea1bb8c39d8a01cb12cc` | `623f83895d17989aeacfb3e22a629ec34004f370742a703a0e5888360f87052d` |
| TAE-006 | `research/tae/tae006_adversarial_suite.py` | `018fa0eb366fe55935bbce5d5a8177877cebb0ff5c98412ab0e8ce9df6c0159b` | contains wall-clock `ms` timings |
| **TAE-008A** | `research/tae/tae008a_binary_fiber.py` | *(hash recorded in recovery manifest)* | `4463ab3574a010cf079714cf6abb031879a67c391a0b094871a34c2e65ecd8a1` |
| **TAE-008B** | `research/tae/tae008b_policy_languages.py` | *(hash recorded in recovery manifest)* | `372f420a3862ed245530326ef2859ca1b46ea067a349dcf1f30e864eb0406081` |
| **TAE-008C** | `research/tae/tae008c_reversible_withdrawal.py` | *(hash recorded in recovery manifest)* | `0e0fefcd795b63863a93f9b10810a3acd58263809576421393b029f37a68ced8` |
| **TAE-008D** | `research/tae/tae008d_unrestricted_contracts.py` | *(hash recorded in recovery manifest)* | `6a51076ad56031e45c3c24d1d088419be5aaff3f2549a8f3d54e5facb1f9fb9d` |
| **TAE-008E** | `src/klein/tcc/*.py`, `tests/test_tcc_conformance.py` | see git tree | Recovered default: **447 passed, 7 skipped, 0 failed**; full-conformance: **445 passed, 9 skipped, 0 failed**; Rust skipped |

## 5. Recovery adjudication

[TAE-008F-RECOVERY.md](TAE-008F-RECOVERY.md) is controlling for interpretation. Four regression tests repair the recovered TCC checker. No 009 authorization, no novelty certification, no merge.
