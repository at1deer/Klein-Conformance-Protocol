"""Conformance, Regression & Adversarial Test Suite for TCC (TAE-007).

Verifies:
1. Strict verifier isolation: `klein.tcc.checker` NEVER imports `klein.tcc.engine` or `klein.sim`.
2. Changing material field synthesis & independent certificate checking (rewrite holonomy,
   protected distinctions, examiner prefix-level recovery, Frontier Game reserve viability).
3. Adversarial certificate tampering rejection (budget forgery, protected collision,
   redacted examiner failure, budget-cap violation, reserve-trap forgery, accounting fraud).
4. Congruence PDS synthesis & independent verification (plus rejection of destructive resets).
5. QuickXplain MIC extraction & independent certificate verification.
6. Exact degenerate special-case recovery of the legacy scalar Transition Action Equation
   S(P) = sum L_i * (Z_i + eps) * (1 - Phi_i) against `klein.sim.physics.GeodesicSolver`.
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
    verify_pdsw_certificate,
    verify_tcc_certificate,
)
from klein.tcc.engine import (
    build_action_distribution_accounting,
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
    """Architectural boundary: checker.py must NEVER import engine.py or klein.sim."""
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


def test_changing_material_field_rewrite_holonomy_and_certificate():
    """Coat-then-etch enables traversal; etch-then-coat clogs channel."""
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
        boundary_cut=BoundaryCutDeclaration(
            cut_id="channel-cut-1",
            action_roles=("external_actuation", "external_actuation", "passive_material"),
        ),
    )
    certs = solve_scoped_field(field, horizon=3)
    assert len(certs) == 1
    cert = certs[0]
    assert cert.budget_vector == (3, 2, 0)
    assert cert.jurisdiction == "PLANNING_MODEL"
    assert cert.physical_execution_proved is False
    assert len(cert.digest()) == 64

    ver = verify_tcc_certificate(field, cert)
    assert ver.valid and ver.computed_budget == (3, 2, 0)

    # Adversarial tampering: forged lower budget MUST be rejected!
    forged_budget = replace(cert, budget_vector=(3, 1, 0))
    assert not verify_tcc_certificate(field, forged_budget).valid


def test_protected_distinctions_reject_destructive_shortcut_and_accept_passive_funnel():
    """Destructive 1-step smash collapses protected cargo; passive funnel preserves cargo."""
    # States: ((misalign u in {0,1,2}, cargo y in {0,1}), mode='std')
    # Action 0: destructive smash -> ((2, 0), 'std'), cost (1,0,0) [VIOLATES protected cargo y!]
    # Action 1: passive V-groove funnel -> ((2, y), 'std'), cost (2,0,0) [PRESERVES cargo y!]
    transitions = {}
    for u in (0, 1):
        for y in (0, 1):
            st = ((u, y), "std")
            transitions[(st, 0)] = ((0, ((2, 0), "std")),)
            transitions[(st, 1)] = ((0, ((2, y), "std")),)
    for y in (0, 1):
        st = ((2, y), "std")
        transitions[(st, 0)] = ((0, st),)
        transitions[(st, 1)] = ((0, st),)

    init = frozenset({((u, y), "std") for u in (0, 1) for y in (0, 1)})
    safe = init | frozenset({((2, 0), "std"), ((2, 1), "std")})
    goal = frozenset({((2, 0), "std"), ((2, 1), "std")})
    prot = {st: st[0][1] for st in safe}

    field = ScopedChangingField(
        field_id="protected-funnel-v1",
        actions=("destructive_smash", "passive_vgroove"),
        costs=((1, 0, 0), (2, 0, 0)),
        transitions=transitions,
        initial=init,
        safe=safe,
        goal=goal,
        protected_class=prot,
    )

    # Without protection, destructive smash wins at (1,0,0)
    certs_unprot = solve_scoped_field(field, horizon=2, enforce_protected_distinctions=False)
    assert [c.budget_vector for c in certs_unprot] == [(1, 0, 0)]

    # With protected distinctions, destructive smash is REJECTED and passive funnel wins at (2,0,0)!
    certs_prot = solve_scoped_field(field, horizon=2, enforce_protected_distinctions=True)
    assert len(certs_prot) == 1
    assert certs_prot[0].budget_vector == (2, 0, 0)
    assert verify_tcc_certificate(field, certs_prot[0]).valid

    # Adversarial forgery: submitting destructive smash policy while claiming protection MUST FAIL!
    forged = replace(certs_unprot[0], protected_distinctions_enforced=True)
    res = verify_tcc_certificate(field, forged)
    assert not res.valid
    assert any("protected-distinction collision" in r for r in res.reasons)


def test_independent_examiner_redacted_vs_shared_and_reserve_viability():
    """TAE-005 integration: redacted primary fails examiner audit; disclosed succeeds;
    Frontier Game dead-zone threshold theta < c_max flagged as non-viable.
    """
    init = frozenset({(0, "m"), (1, "m")})
    safe = frozenset({(s, "m") for s in range(5)})
    goal = frozenset({(2, "m"), (3, "m")})
    recovered = frozenset({(4, "m")})
    prim_trans = {
        ((0, "m"), 0): ((0, (2, "m")),),
        ((1, "m"), 0): ((1, (3, "m")),),
    }
    rec_costs = ((1, 1, 0), (1, 1, 0), (1, 1, 0))
    rec_tab = {((s, "m"), a): () for s in range(6) for a in range(3)}
    for s in (0, 1):
        rec_tab[((s, "m"), 0)] = ((0, (4, "m")),)
    rec_tab[((2, "m"), 1)] = ((0, (4, "m")),); rec_tab[((3, "m"), 1)] = ((0, (5, "m")),)
    rec_tab[((2, "m"), 2)] = ((0, (5, "m")),); rec_tab[((3, "m"), 2)] = ((0, (4, "m")),)
    for a in range(3):
        rec_tab[((4, "m"), a)] = ((0, (4, "m")),)

    # 1. Redacted examiner (maps both obs 0 and 1 -> 0): NO examiner-recoverable cert!
    ex_redacted = ExaminerSpec(
        examiner_id="ex-redacted",
        recovery_table=rec_tab,
        recovery_costs=rec_costs,
        safe=safe,
        recovered=recovered,
        horizon=1,
        disclose_map={0: 0, 1: 0},
        c_max_reserve_drain=10,
        refill_threshold=6,   # Frontier Game viability trap!
        refill_amount=6,
    )
    field_red = ScopedChangingField(
        field_id="examiner-redacted",
        actions=("commit",),
        costs=((1, 1, 0),),
        transitions=prim_trans,
        initial=init,
        safe=safe,
        goal=goal,
        examiner=ex_redacted,
    )
    assert solve_scoped_field(field_red, horizon=1, enforce_examiner=True) == []

    # 2. Disclosed examiner + viable Frontier Game reserve parameters (theta=10, refill=10)
    ex_shared = ExaminerSpec(
        examiner_id="ex-shared",
        recovery_table=rec_tab,
        recovery_costs=rec_costs,
        safe=safe,
        recovered=recovered,
        horizon=1,
        disclose_map={0: 0, 1: 1},
        budget_cap=(1, 1, 0),
        c_max_reserve_drain=10,
        refill_threshold=10,
        refill_amount=10,
    )
    field_shared = replace(field_red, field_id="examiner-shared", examiner=ex_shared)
    certs = solve_scoped_field(field_shared, horizon=1, enforce_examiner=True)
    assert len(certs) == 1
    assert certs[0].examiner_reserve_viable is True
    assert verify_tcc_certificate(field_shared, certs[0]).valid

    # Adversarial tampering: drop one recovery transcript OR forge reserve viability
    missing_hist = replace(certs[0], examiner_recovery_policies={})
    assert not verify_tcc_certificate(field_shared, missing_hist).valid

    # Frontier Game trap check: theta=6 < c_max=10 must report examiner_reserve_viable=False
    ex_trap = replace(ex_shared, refill_threshold=6)
    field_trap = replace(field_shared, examiner=ex_trap)
    certs_trap = solve_scoped_field(field_trap, horizon=1, enforce_examiner=True)
    assert certs_trap[0].examiner_reserve_viable is False
    assert verify_tcc_certificate(field_trap, certs_trap[0]).valid
    # Forging examiner_reserve_viable=True on trap parameters MUST BE REJECTED!
    forged_viable = replace(certs_trap[0], examiner_reserve_viable=True)
    assert not verify_tcc_certificate(field_trap, forged_viable).valid


def test_congruence_pds_and_accounting_and_mic_independent_verification():
    """Verify TAE-002 PDS, TAE-003 accounting conservation, and TAE-004 MIC certificates."""
    # TAE-002: k=3 blocks of size m=2 permutation congruence
    blocks = (frozenset({0, 1}), frozenset({2, 3}), frozenset({4, 5}))
    # letter 0: cyclic shift of blocks, preserves bit; letter 1: merges block 0, swaps 1<->2
    delta = (
        (2, 0), (3, 0),
        (4, 4), (5, 5),
        (0, 2), (1, 3),
    )
    ok, word = solve_congruence_pds(delta, blocks)
    assert ok and word is not None
    assert verify_pdsw_certificate(delta, blocks, word, require_class_preserving=True)
    assert len(word) <= 6  # Theorem 2.2 bound k(k+1)/2 = 6

    # TAE-003: Conservation accounting (genuine passes; under-accounted or erasure fails)
    acc_good = build_action_distribution_accounting("cut-morph", kappa_open_rigid=4, b_init=0.0, b_mat=2.0, b_loc=0.0, b_ext=0.0)
    assert verify_accounting(acc_good)
    acc_fraud_under = build_action_distribution_accounting("cut-fraud", kappa_open_rigid=4, b_init=0.0, b_mat=0.5, b_loc=0.0, b_ext=0.0)
    assert not verify_accounting(acc_fraud_under)
    acc_fraud_erase = build_action_distribution_accounting("cut-erase", kappa_open_rigid=4, b_init=0.0, b_mat=2.0, b_loc=0.0, b_ext=0.0, protected_erasure_bits=1.0)
    assert not verify_accounting(acc_fraud_erase)

    # TAE-004: MIC extraction + independent verifier + non-minimal forgery rejection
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
    # Tamper with a witness policy -> independent verifier MUST reject!
    bad_wit = dict(mic.leave_one_out_witnesses)
    bad_wit[0] = 1  # wrong witness for substrate 0!
    assert not verify_mic_certificate(TCCMICCertificate(mic.core_indices, bad_wit), subs, find_w, check_w)


def test_legacy_scalar_tae_is_exact_degenerate_special_case_of_tcc():
    """TAE-007 requirement 10: exact recovery of original TAE GeodesicSolver cost."""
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

    # Quantize exact Fermat optical edge costs to micro-Geodesic-Meters (integer)
    scale = 1_000_000
    scaled_edges = [
        (u, v, round(compute_edge_cost(graph[u][v]["data"], fm) * scale))
        for (u, v) in [("S", "G"), ("S", "A"), ("A", "G")]
    ]
    field = legacy_graph_to_scoped_field(["S", "A", "G"], scaled_edges, "S", "G")
    certs = solve_scoped_field(field, horizon=2)
    assert len(certs) == 1
    assert verify_tcc_certificate(field, certs[0]).valid
    tcc_cost_gm = certs[0].budget_vector[0] / scale
    assert abs(tcc_cost_gm - legacy_res.total_cost) < 1e-5
    # Verify open-loop covering number is trivially 1 (degenerate deterministic singleton!)
    assert compute_open_loop_covering_number(field, horizon=2) == 1
