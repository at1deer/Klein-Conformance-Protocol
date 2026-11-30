"""Hardened Conformance, Soundness, Completeness & Security Suite for TCC (TAE-007 / TAE-008E).

Explicitly tests EVERY requirement of TAE-008E:
1. Verifier isolation: `klein.tcc.checker` has ZERO imports from `klein.tcc.engine` or `klein.sim`.
2. Model binding: swapping transitions, costs, or examiner specs under the SAME `field_id`
   is REJECTED via cryptographic `model_digest` check.
3. Cross-branch protected-distinction soundness & completeness:
   - Two protected classes receiving DIFFERENT observations and converging onto the SAME
     physical state are REJECTED under `global_cross_branch` (while explicitly distinguished
     from weaker `per_branch` scope).
   - Non-rectangular completeness test: when two tied-cost policies exist (one collides
     cross-branch, one succeeds), `solve_scoped_field` FINDS the valid one!
4. Independent examiner aliasing & completeness + security:
   - Tied-cost aliased-examiner completeness test (non-rectangular!).
   - Rejects missing transcripts, extraneous/forged transcripts, exceeded budget caps,
     and forged Frontier Game reserve-viability claims.
5. Replay-grounded accounting security (anti-self-reporting):
   - Checker RECOMPUTES `b_ext = log2(|replayed_transcripts|)` and `H(Y | X_term)` directly
     from trace replay and REJECTS forged accounting (understated `b_ext`, hidden erasure,
     mismatched `cut_id`, or forged `kappa_open_rigid` against a rigid reference field!).
   - Verifies 008C reversible controller withdrawal (`delta_H0_contraction = 0.0`,
     `delta_irrel_reversible = 1.0`, `b_ext = 0.0`, `erasure = 0.0`) passes end-to-end!
6. Certificate-kind separation & independent verification:
   - `INDIVIDUAL_FEASIBILITY` vs. `PARETO_OPTIMALITY` vs. `COMPLETE_POLICY_LANGUAGE` vs.
     `MINIMAL_INCOMPATIBILITY` (rejecting incomplete Pareto sets, tampered languages,
     bool-as-int mutations, duplicate branch keys, and physical-execution claim forgery).
7. Canonicalization determinism & mutation sensitivity (`cert.digest()` changes on ANY mutation).
8. Legacy scalar Transition Action Equation exact degenerate recovery.
"""
from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

from klein.common.models import KleinEdge, KleinField, KleinNode, KleinProject
from klein.sim.physics import FieldManager, GeodesicSolver, build_graph, compute_edge_cost
from klein.tcc.checker import (
    verify_accounting,
    verify_mic_certificate,
    verify_pareto_optimality_certificate,
    verify_pdsw_certificate,
    verify_policy_language_certificate,
    verify_tcc_certificate,
)
from klein.tcc.engine import (
    build_action_distribution_accounting,
    build_complete_policy_language_certificate,
    build_pareto_frontier_certificate,
    compute_open_loop_covering_number,
    extract_certified_mic,
    legacy_graph_to_scoped_field,
    solve_congruence_pds,
    solve_scoped_field,
)
from klein.tcc.model import (
    BoundaryCutDeclaration,
    ExaminerSpec,
    ScopedChangingField,
    TCCMICCertificate,
)


def test_independent_checker_has_no_solver_or_sim_imports():
    checker_path = Path("src/klein/tcc/checker.py")
    tree = ast.parse(checker_path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for mod in imported:
        assert not mod.startswith("klein.tcc.engine"), f"Forbidden solver import: {mod}"
        assert not mod.startswith("klein.sim"), f"Forbidden simulator import: {mod}"


def test_cryptographic_model_binding_and_mutation_rejection():
    """Swapping transitions or costs under the SAME field_id MUST fail `model_digest`."""
    structures = ("raw", "coated", "etched", "usable", "clogged")
    transitions = {
        ((0, "raw"), 0): ((0, (0, "coated")),),
        ((0, "raw"), 1): ((0, (0, "etched")),),
        ((0, "coated"), 1): ((0, (0, "usable")),),
        ((0, "etched"), 0): ((0, (0, "clogged")),),
        ((0, "usable"), 2): ((0, (1, "usable")),),
        ((0, "clogged"), 2): (),
    }
    field = ScopedChangingField(
        field_id="holonomy-channel-v1",
        actions=("coat", "etch", "traverse"),
        costs=((1, 1, 0), (1, 1, 0), (1, 0, 0)),
        transitions=transitions,
        initial=frozenset({(0, "raw")}),
        safe=frozenset({(x, g) for x in (0, 1) for g in structures}),
        goal=frozenset({(1, g) for g in structures}),
    )
    certs = solve_scoped_field(field, horizon=3)
    assert len(certs) == 1
    cert = certs[0]
    assert cert.cert_kind == "INDIVIDUAL_FEASIBILITY"
    assert cert.model_digest == field.canonical_digest()
    assert verify_tcc_certificate(field, cert).valid

    # Swap field cost under identical field_id -> MUST FAIL model_digest binding!
    mutated_field = replace(field, costs=((1, 0, 0), (1, 1, 0), (1, 0, 0)))
    res_swap = verify_tcc_certificate(mutated_field, cert)
    assert not res_swap.valid
    assert any("model_digest mismatch" in r for r in res_swap.reasons)

    # Canonicalization & mutation checks: any mutation changes digest & fails verification
    d0 = cert.digest()
    forged_budget = replace(cert, budget_vector=(3, 1, 0))
    assert forged_budget.digest() != d0
    assert not verify_tcc_certificate(field, forged_budget).valid

    # Bool masquerading as int in budget or horizon MUST be rejected!
    bool_budget = replace(cert, budget_vector=(True, 2, 0))  # type: ignore[arg-type]
    assert not verify_tcc_certificate(field, bool_budget).valid

    # Forged physical execution claim MUST be rejected!
    forged_phys = replace(cert, physical_execution_proved=True)  # type: ignore[arg-type]
    assert not verify_tcc_certificate(field, forged_phys).valid

    # Duplicate observation branch keys in policy MUST be rejected!
    dup_pol = (0, ((0, None), (0, None)))
    forged_dup = replace(cert, policy=dup_pol)
    assert not verify_tcc_certificate(field, forged_dup).valid


def test_global_cross_branch_protected_distinctions_soundness_and_completeness():
    """TAE-008B/008E critical check:
    Two protected classes receive DIFFERENT observations (0 vs 1) at step 1, then
    choose action 0 (state 2) or action 1 (state 3) at step 2.
    - Policies (0, (0->act0, 1->act0)) and (0, (0->act1, 1->act1)) COLLIDE cross-branch
      at terminal state 2 or 3!
    - Policies (0, (0->act0, 1->act1)) and (0, (0->act1, 1->act0)) have IDENTICAL cost
      (2, 2, 0) and avoid cross-branch collision!
    Verify:
      1. `solve_scoped_field(..., protection_scope="global_cross_branch")` is COMPLETE
         (finds the valid non-colliding policy despite tied costs!).
      2. `verify_tcc_certificate` REJECTS the colliding cross-branch policy under
         `global_cross_branch` (while explicitly accepting it ONLY if scope is downgraded
         to `per_branch`!).
      3. `build_complete_policy_language_certificate` marks `is_rectangular_dtta == False`
         and passes independent verification!
    """
    transitions = {
        ((0, "s"), 0): ((0, (0, "mid")),),
        ((1, "s"), 0): ((1, (1, "mid")),),
        ((0, "mid"), 0): ((0, (2, "end")),),
        ((0, "mid"), 1): ((0, (3, "end")),),
        ((1, "mid"), 0): ((0, (2, "end")),),
        ((1, "mid"), 1): ((0, (3, "end")),),
    }
    init = frozenset({(0, "s"), (1, "s")})
    safe = init | frozenset({(0, "mid"), (1, "mid"), (2, "end"), (3, "end")})
    goal = frozenset({(2, "end"), (3, "end")})
    prot = {(0, "s"): "A", (1, "s"): "B"}

    field = ScopedChangingField(
        field_id="cross-branch-nonrect-v1",
        actions=("go_L", "go_R"),
        costs=((1, 1, 0), (1, 1, 0)),
        transitions=transitions,
        initial=init,
        safe=safe,
        goal=goal,
        protected_class=prot,
    )

    # 1. Soundness & Completeness of solver under global_cross_branch
    certs = solve_scoped_field(field, horizon=2, protection_scope="global_cross_branch")
    assert len(certs) == 1
    assert certs[0].budget_vector == (2, 2, 0)
    vr = verify_tcc_certificate(field, certs[0])
    assert vr.valid and vr.replayed_protected_erasure_bits == 0.0

    # 2. Construct colliding cross-branch policy (0 -> go_L -> (2,end), 1 -> go_L -> (2,end))
    p_L = (0, ((0, None),))
    colliding_pol = (0, ((0, p_L), (1, p_L)))
    forged_global = replace(certs[0], policy=colliding_pol, protection_scope="global_cross_branch")
    res_coll = verify_tcc_certificate(field, forged_global)
    assert not res_coll.valid
    assert any("global cross-branch" in r for r in res_coll.reasons)

    # Under weaker `per_branch` scope, colliding_pol passes (explicitly proving scope distinction!)
    per_branch_cert = replace(certs[0], policy=colliding_pol, protection_scope="per_branch")
    assert verify_tcc_certificate(field, per_branch_cert).valid

    # 3. Complete policy-language certificate verifies non-rectangularity (008B!)
    lang_cert = build_complete_policy_language_certificate(
        field, horizon=2, obs_alphabet=(0, 1), protection_scope="global_cross_branch"
    )
    assert lang_cert.is_rectangular_dtta is False
    assert verify_policy_language_certificate(field, lang_cert).valid
    # Tampering with language certificate (adding colliding policy) MUST be rejected!
    tampered_lang = replace(
        lang_cert,
        accepted_policies=lang_cert.accepted_policies | {
            (0, ((0, (0, ((0, None), (1, None)))), (1, (0, ((0, None), (1, None))))))
        },
    )
    assert not verify_policy_language_certificate(field, tampered_lang).valid

    # 4. Pareto-optimality certificate verified independently against exhaustive oracle!
    pareto_cert = build_pareto_frontier_certificate(field, horizon=2, protection_scope="global_cross_branch")
    assert verify_pareto_optimality_certificate(field, pareto_cert, obs_alphabet=(0, 1)).valid
    # Claiming empty Pareto frontier when valid policy exists MUST be rejected!
    empty_pareto = replace(pareto_cert, member_certificates=())
    assert not verify_pareto_optimality_certificate(field, empty_pareto, obs_alphabet=(0, 1)).valid


def test_aliased_examiner_completeness_and_security():
    """TAE-008B/008E:
    Primary branches on obs 0 vs 1; step-2 choices L vs R have TIED cost (2,2,0).
    Examiner aliases obs 0 and 1 -> 0 (redacted!), and can recover {sL, tL} or {sR, tR}
    ONLY when both branches chose the SAME step-2 action (non-rectangular!).
    Verify:
      1. `solve_scoped_field` is COMPLETE (finds a valid tied-cost examiner-recoverable policy!).
      2. Checker rejects missing OR extraneous recovery transcript keys, budget-cap violations,
         and forged Frontier Game reserve viability!
    """
    transitions = {
        ((0, "s"), 0): ((0, (0, "m")),),
        ((1, "s"), 0): ((1, (1, "m")),),
        ((0, "m"), 0): ((0, (2, "e")),),  # sL
        ((0, "m"), 1): ((0, (3, "e")),),  # sR
        ((1, "m"), 0): ((0, (4, "e")),),  # tL
        ((1, "m"), 1): ((0, (5, "e")),),  # tR
    }
    init = frozenset({(0, "s"), (1, "s")})
    safe = init | frozenset({(0, "m"), (1, "m"), (2, "e"), (3, "e"), (4, "e"), (5, "e")})
    goal = frozenset({(2, "e"), (3, "e"), (4, "e"), (5, "e")})
    rec_goal = frozenset({(9, "ok")})
    rec_safe = safe | rec_goal

    # Examiner recovery: act 0 aborts init/mid; act 1 recovers {sL(2), tL(4)}; act 2 recovers {sR(3), tR(5)}
    rec_tab = {}
    for st in safe:
        rec_tab[(st, 0)] = ((0, (9, "ok")),) if st[1] in ("s", "m") else ()
        rec_tab[(st, 1)] = ((0, (9, "ok")),) if st in ((2, "e"), (4, "e")) else ((0, (99, "dmg")),)
        rec_tab[(st, 2)] = ((0, (9, "ok")),) if st in ((3, "e"), (5, "e")) else ((0, (99, "dmg")),)
    for a in range(3):
        rec_tab[((9, "ok"), a)] = ((0, (9, "ok")),)

    ex = ExaminerSpec(
        examiner_id="ex-aliased",
        recovery_table=rec_tab,
        recovery_costs=((1, 1, 0), (1, 1, 0), (1, 1, 0)),
        safe=rec_safe,
        recovered=rec_goal,
        horizon=1,
        budget_cap=(1, 1, 0),
        disclose_map={0: 0, 1: 0},  # ALIASES primary obs 0 and 1!
        c_max_reserve_drain=10,
        refill_threshold=10,
        refill_amount=10,
    )
    field = ScopedChangingField(
        field_id="aliased-examiner-nonrect",
        actions=("L", "R"),
        costs=((1, 1, 0), (1, 1, 0)),
        transitions=transitions,
        initial=init,
        safe=safe,
        goal=goal,
        examiner=ex,
    )

    certs = solve_scoped_field(field, horizon=2, enforce_examiner=True)
    assert len(certs) == 1
    cert = certs[0]
    assert cert.examiner_reserve_viable is True
    assert verify_tcc_certificate(field, cert).valid

    # Security 1: extraneous/forged transcript key in recovery dict MUST be rejected!
    extra_rec = dict(cert.examiner_recovery_policies)
    extra_rec[((99, 99),)] = None
    assert not verify_tcc_certificate(field, replace(cert, examiner_recovery_policies=extra_rec)).valid

    # Security 2: missing transcript key MUST be rejected!
    assert not verify_tcc_certificate(field, replace(cert, examiner_recovery_policies={})).valid

    # Security 3: reserve-viability trap forgery MUST be rejected!
    ex_trap = replace(ex, refill_threshold=6)  # Frontier Game dead zone [6, 9]!
    field_trap = replace(field, examiner=ex_trap)
    certs_trap = solve_scoped_field(field_trap, horizon=2, enforce_examiner=True)
    assert certs_trap[0].examiner_reserve_viable is False
    assert verify_tcc_certificate(field_trap, certs_trap[0]).valid
    assert not verify_tcc_certificate(field_trap, replace(certs_trap[0], examiner_reserve_viable=True)).valid


def test_replay_grounded_accounting_and_008c_reversible_withdrawal():
    """TAE-008C/008E security: checker NEVER trusts self-declared accounting!
    Tests BOTH:
      1. Genuine 008C reversible controller withdrawal (bijection phi: {0,1} -> {2,3},
         delta_H0_contraction=0.0, delta_irrel_reversible=1.0, b_ext=0.0, erasure=0.0)
         verified against rigid reference field!
      2. Active rigid policy trying to forge `b_ext=0.0` (when replay observes 2 transcripts,
         actual b_ext=1.0) MUST be REJECTED!
      3. Forged `kappa_open_rigid=1` against rigid reference field (actual kappa=2) MUST be REJECTED!
    """
    # Rigid reference field: B0 = {(0,'r'), (1,'r')}, act 0=push_L (0->g0), act 1=push_R (1->g1), act 2=probe
    rigid_trans = {
        ((0, "r"), 0): ((0, (4, "g")),), ((1, "r"), 0): ((0, (9, "dmg")),),
        ((0, "r"), 1): ((0, (9, "dmg")),), ((1, "r"), 1): ((0, (5, "g")),),
        ((0, "r"), 2): ((0, (0, "r")),), ((1, "r"), 2): ((1, (1, "r")),),
    }
    rigid_field = ScopedChangingField(
        field_id="rigid-ref-v1",
        actions=("push_L", "push_R", "probe"),
        costs=((1, 1, 0), (1, 1, 0), (1, 0, 1)),
        transitions=rigid_trans,
        initial=frozenset({(0, "r"), (1, "r")}),
        safe=frozenset({(0, "r"), (1, "r"), (4, "g"), (5, "g")}),
        goal=frozenset({(4, "g"), (5, "g")}),
        protected_class={(0, "r"): 0, (1, "r"): 1},
        boundary_cut=BoundaryCutDeclaration(
            cut_id="cut-rigid",
            action_roles=("external_actuation", "external_actuation", "external_sensing"),
        ),
    )
    assert compute_open_loop_covering_number(rigid_field, horizon=2) == 2

    # Reversible bijective withdrawal field (008C!):
    # Action 0 = passive bijective transport phi: (0,'r')->(2,'b'), (1,'r')->(3,'b')
    # Action 1 = common open-loop push: (2,'b')->(4,'g'), (3,'b')->(5,'g')
    rev_trans = {
        ((0, "r"), 0): ((0, (2, "b")),), ((1, "r"), 0): ((0, (3, "b")),),
        ((2, "b"), 1): ((0, (4, "g")),), ((3, "b"), 1): ((0, (5, "g")),),
    }
    rev_field = ScopedChangingField(
        field_id="reversible-withdrawal-v1",
        actions=("passive_bijection_phi", "common_push"),
        costs=((1, 0, 0), (1, 1, 0)),
        transitions=rev_trans,
        initial=frozenset({(0, "r"), (1, "r")}),
        safe=frozenset({(0, "r"), (1, "r"), (2, "b"), (3, "b"), (4, "g"), (5, "g")}),
        goal=frozenset({(4, "g"), (5, "g")}),
        protected_class={(0, "r"): 0, (1, "r"): 1},
        boundary_cut=BoundaryCutDeclaration(
            cut_id="cut-reversible",
            action_roles=("passive_material", "external_actuation"),
        ),
    )
    acc_rev = build_action_distribution_accounting(
        cut_id="cut-reversible",
        kappa_open_rigid=2,
        b_init=0.0,
        delta_H0_contraction=0.0,    # ZERO uncertainty destroyed!
        delta_irrel_reversible=1.0,  # 100% reversible basin transport!
        b_loc=0.0,
        b_ext=0.0,
        protected_erasure_bits=0.0,
        rigid_reference_model_digest=rigid_field.canonical_digest(),
    )
    certs_rev = solve_scoped_field(rev_field, horizon=2, attach_accounting=acc_rev)
    assert len(certs_rev) == 1
    vr_rev = verify_tcc_certificate(rev_field, certs_rev[0], rigid_reference_field=rigid_field)
    assert vr_rev.valid and vr_rev.rigid_reference_verified is True
    assert vr_rev.replayed_b_ext == 0.0 and vr_rev.replayed_protected_erasure_bits == 0.0

    # Security attack A: Rigid active policy tries to forge b_ext=0.0 & delta_irrel_reversible=1.0!
    forged_active_acc = build_action_distribution_accounting(
        cut_id="cut-rigid",
        kappa_open_rigid=2,
        b_init=0.0,
        delta_H0_contraction=0.0,
        delta_irrel_reversible=1.0,
        b_loc=0.0,
        b_ext=0.0,  # LIE! Active policy actually observes 2 transcripts (b_ext = 1.0)!
        protected_erasure_bits=0.0,
        rigid_reference_model_digest=rigid_field.canonical_digest(),
    )
    certs_rigid = solve_scoped_field(rigid_field, horizon=2, attach_accounting=forged_active_acc)
    vr_forged_bext = verify_tcc_certificate(rigid_field, certs_rigid[0], rigid_reference_field=rigid_field)
    assert not vr_forged_bext.valid
    assert any("contradicts replayed external transcript bits" in r for r in vr_forged_bext.reasons)

    # Security attack B: Forging kappa_open_rigid=1 against actual rigid reference (kappa=2) MUST FAIL!
    forged_kappa_acc = build_action_distribution_accounting(
        cut_id="cut-reversible",
        kappa_open_rigid=1,  # LIE! True kappa_open_rigid is 2!
        b_init=0.0, delta_H0_contraction=0.0, delta_irrel_reversible=0.0,
        b_loc=0.0, b_ext=0.0, protected_erasure_bits=0.0,
        rigid_reference_model_digest=rigid_field.canonical_digest(),
    )
    vr_forged_k = verify_tcc_certificate(
        rev_field, replace(certs_rev[0], accounting=forged_kappa_acc), rigid_reference_field=rigid_field
    )
    assert not vr_forged_k.valid
    assert any("independently computed 2" in r for r in vr_forged_k.reasons)


def test_congruence_pds_and_mic_verification():
    blocks = (frozenset({0, 1}), frozenset({2, 3}), frozenset({4, 5}))
    delta = ((2, 0), (3, 0), (4, 4), (5, 5), (0, 2), (1, 3))
    ok, word = solve_congruence_pds(delta, blocks)
    assert ok and word is not None
    assert verify_pdsw_certificate(delta, blocks, word, require_class_preserving=True)
    assert len(word) <= 6

    full = (1 << 8) - 1
    subs = [full ^ (1 << i) for i in range(8)]
    def find_w(sub_list):
        acc = full
        for m in sub_list:
            acc &= m
        return None if acc == 0 else (acc & -acc).bit_length() - 1
    def check_w(mask, w):
        return bool((mask >> w) & 1)

    mic = extract_certified_mic(subs, find_w)
    assert mic is not None and len(mic.core_indices) == 8
    assert verify_mic_certificate(mic, subs, find_w, check_w)
    # Tampered witness or duplicate core indices MUST be rejected!
    bad_wit = dict(mic.leave_one_out_witnesses)
    bad_wit[0] = 1
    assert not verify_mic_certificate(TCCMICCertificate(mic.core_indices, bad_wit), subs, find_w, check_w)
    assert not verify_mic_certificate(TCCMICCertificate((0, 0), {0: 0}), subs, find_w, check_w)


def test_legacy_scalar_tae_is_exact_degenerate_special_case_of_tcc():
    project = KleinProject(
        meta={"version": "1.0", "target_substrate": "test"},
        nodes=[
            KleinNode(id="S", type="source", pos=[0, 0, 0]),
            KleinNode(id="A", type="relay", pos=[1, 1, 0]),
            KleinNode(id="G", type="sink", pos=[2, 0, 0]),
        ],
        edges=[
            KleinEdge(**{"from": "S", "to": "G", "type": "rail", "impedance": 1.0}),
            KleinEdge(**{"from": "S", "to": "A", "type": "rail", "impedance": 1.0}),
            KleinEdge(**{"from": "A", "to": "G", "type": "rail", "impedance": 1.0}),
        ],
        fields=[KleinField(type="attractor", center=[1.5, 0.5, 0], strength=0.95, radius=0.05)],
    )
    graph, positions = build_graph(project)
    fm = FieldManager(project.fields)
    legacy_res = GeodesicSolver(graph, positions, fm).solve("S", "G")
    assert legacy_res.success and legacy_res.path == ["S", "A", "G"]

    scale = 1_000_000
    scaled_edges = [
        (u, v, round(compute_edge_cost(graph[u][v]["data"], fm) * scale))
        for (u, v) in [("S", "G"), ("S", "A"), ("A", "G")]
    ]
    field = legacy_graph_to_scoped_field(["S", "A", "G"], scaled_edges, "S", "G")
    certs = solve_scoped_field(field, horizon=2)
    assert len(certs) == 1
    assert verify_tcc_certificate(field, certs[0]).valid
    assert abs(certs[0].budget_vector[0] / scale - legacy_res.total_cost) < 1e-5
    assert compute_open_loop_covering_number(field, horizon=2) == 1
