"""TAE-008F recovery-only regression tests; no new research claims."""
from dataclasses import replace
import math

import pytest

from klein.tcc.checker import (
    verify_accounting, verify_mic_certificate, verify_pareto_optimality_certificate,
    verify_policy_language_certificate, verify_tcc_certificate,
)
from klein.tcc.engine import (
    build_action_distribution_accounting, build_complete_policy_language_certificate,
    build_pareto_frontier_certificate, solve_scoped_field,
)
from klein.tcc.model import ExaminerSpec, ScopedChangingField, TCCMICCertificate

S, G, E = (0, 's'), (1, 'g'), (2, 'e')


def small_field(examiner=None):
    return ScopedChangingField('008f', ('go',), ((1,),), {(S, 0): ((0, G),)},
                               frozenset({S}), frozenset({S, G}), frozenset({G}), examiner=examiner)


def test_complete_language_rejects_extra_tree_and_false_metadata():
    f = small_field()
    cert = build_complete_policy_language_certificate(f, 1, (0,))
    assert verify_policy_language_certificate(f, cert).valid
    for mutant in (
        replace(cert, accepted_policies=cert.accepted_policies | {(99, ())}),
        replace(cert, is_rectangular_dtta=False),
        replace(cert, field_id='wrong'),
        replace(cert, physical_execution_proved=True),
        replace(cert, schema_version='wrong'),
        replace(cert, horizon=-1),
        replace(cert, obs_alphabet=(1,), accepted_policies=frozenset()),
        replace(cert, protection_scope='unknown'),
    ):
        assert not verify_policy_language_certificate(f, mutant).valid


def test_language_checker_enforces_examiner_and_pareto_alphabet():
    # Initial abort is possible, but recovery after the goal is impossible.
    ex = ExaminerSpec('008f-ex', {(S, 0): ((0, E),)}, ((1,),),
                      frozenset({S, G, E}), frozenset({E}), 1, (1,))
    f = small_field(ex)
    cert = build_complete_policy_language_certificate(f, 1, (0,))
    assert not cert.accepted_policies
    assert verify_policy_language_certificate(f, cert).valid
    forged = replace(cert, accepted_policies=frozenset({(0, ((0, None),))}))
    assert not verify_policy_language_certificate(f, forged).valid
    f2 = small_field()
    pc = build_pareto_frontier_certificate(f2, 1)
    assert verify_pareto_optimality_certificate(f2, pc, (0,)).valid
    assert not verify_pareto_optimality_certificate(f2, replace(pc, member_certificates=()), (1,)).valid
    assert not verify_pareto_optimality_certificate(f2, replace(pc, horizon=-1), (0,)).valid
    with pytest.raises(ValueError):
        build_complete_policy_language_certificate(f2, 1, (1,))
    with pytest.raises(ValueError):
        solve_scoped_field(f, 1, enforce_examiner=False)


def test_aliasing_public_actions_genuine_nonrectangular_example():
    # The examiner sees public action labels even when observations are aliased.
    # Give each terminal state its own recovery action, making *equal* primary
    # choices unrecoverable and mixed choices recoverable (different public actions).
    s0, s1, m0, m1 = (0,'s'),(1,'s'),(0,'m'),(1,'m')
    ts = [(i,'t') for i in range(4)]
    r = (9,'ok')
    initial=frozenset({s0,s1})
    safe=initial | {m0,m1,*ts}
    tab={(s0,0):((0,m0),),(s1,0):((1,m1),),
         (m0,0):((0,ts[0]),),(m0,1):((0,ts[1]),),
         (m1,0):((0,ts[2]),),(m1,1):((0,ts[3]),)}
    rec={(s,0):((0,r),) for s in initial | {m0,m1}}
    rec.update({(s,i+1):((0,r),) for i,s in enumerate(ts)})
    ex=ExaminerSpec('alias',rec,((1,),)*5,frozenset(safe|{r}),frozenset({r}),1,(1,),{0:0,1:0})
    f=ScopedChangingField('alias',('L','R'),((1,),(1,)),tab,initial,frozenset(safe),frozenset(ts),examiner=ex)
    cert=build_complete_policy_language_certificate(f,2,(0,1))
    assert not cert.is_rectangular_dtta
    assert len(cert.accepted_policies)==2
    assert verify_policy_language_certificate(f,cert).valid
    fs=solve_scoped_field(f,2)
    assert len(fs)==1 and verify_tcc_certificate(f,fs[0]).valid
    left=(0,((0,None),))
    colliding=(0,((0,left),(1,left)))
    assert not verify_tcc_certificate(f,replace(fs[0],policy=colliding)).valid


def test_accounting_nan_and_unbound_examiner_metadata_rejected():
    f=small_field()
    cert=solve_scoped_field(f,1)[0]
    acc=build_action_distribution_accounting('cut',1,0.,0.,0.,0.,0.)
    assert verify_accounting(acc)
    forged=replace(acc,required_bits=math.nan)
    assert not verify_accounting(forged)
    assert not verify_tcc_certificate(f,replace(cert,accounting=forged)).valid
    vr=verify_tcc_certificate(f,replace(cert,accounting=acc))
    assert vr.valid and vr.accounting_claim_status=='PARTIAL_ARITHMETIC_REPLAY_ONLY'
    assert not verify_tcc_certificate(f,replace(cert,examiner_reserve_viable=True)).valid
    assert not verify_tcc_certificate(f,replace(cert,protection_scope='garbage')).valid
    assert not verify_mic_certificate(TCCMICCertificate((-1,),{-1:None}),[0],lambda _:None,lambda *_:False)
