"""A certificate status word is not a proof, even when its digest still matches."""

from __future__ import annotations

from klein.transition.checker import ReplayResult, replay_certificate
from klein.transition.examples import recovery_contract
from klein.transition.model import SearchLimits
from klein.transition.planner import solve_contract


def _claim(result: ReplayResult, name: str) -> tuple[str, str]:
    found = [claim for claim in result.claims if claim.name == name]
    assert len(found) == 1
    return found[0].verdict, found[0].reason


def _verdict(result: ReplayResult, name: str) -> str:
    return _claim(result, name)[0]


def _reason(result: ReplayResult, name: str) -> str:
    return _claim(result, name)[1]


def test_an_honest_ambiguous_certificate_rejects_recovery_without_rejecting_the_walk() -> None:
    contract = recovery_contract(separate=False, reserve=1)
    result = replay_certificate(contract, solve_contract(contract).certificate)
    assert result.ok
    assert _verdict(result, "primary_feasibility") == "established"
    assert _verdict(result, "independent_recovery") == "rejected"
    assert _verdict(result, "optimality") == "not_evaluated"
    assert _verdict(result, "exhaustive_infeasibility") == "not_evaluated"
    assert _verdict(result, "search_completeness") == "not_evaluated"
    assert result.reported_search is not None
    assert result.reported_search.independently_witnessed is False
    assert "did not witness the search" in _reason(result, "search_completeness")


def test_a_separated_certificate_establishes_recovery_and_not_optimality() -> None:
    contract = recovery_contract(separate=True, reserve=2)
    result = replay_certificate(contract, solve_contract(contract).certificate)
    assert result.ok
    assert _verdict(result, "primary_feasibility") == "established"
    assert _verdict(result, "independent_recovery") == "established"
    assert _verdict(result, "protected_distinctions") == "established"
    assert _verdict(result, "optimality") == "not_evaluated"
    assert result.infeasibility_independently_proved is False


def test_recomputed_digests_do_not_make_a_forged_status_true() -> None:
    contract = recovery_contract(separate=False, reserve=1)
    certificate = solve_contract(contract).certificate
    forged = certificate.model_copy(update={"status": "feasible", "contract_digest": contract.digest()})
    result = replay_certificate(contract, forged)
    assert forged.contract_digest == contract.digest()
    assert result.ok is False
    assert result.reason == "status_inconsistent"
    assert _verdict(result, "primary_feasibility") == "established"
    assert _verdict(result, "independent_recovery") == "rejected"


def test_an_interrupted_search_does_not_evaluate_feasibility() -> None:
    contract = recovery_contract(separate=True, reserve=2).model_copy(
        update={"search_limits": SearchLimits(max_expansions=1)}
    )
    result = replay_certificate(contract, solve_contract(contract).certificate)
    assert result.ok
    assert result.reason == "inconclusive"
    assert _verdict(result, "primary_feasibility") == "not_evaluated"
    assert _verdict(result, "search_completeness") == "not_evaluated"
    assert result.reported_search is not None
    assert result.reported_search.status == "resource_limit"
    assert result.reported_search.search_complete is False
    assert result.reported_search.independently_witnessed is False
    assert "did not witness the search" in _reason(result, "search_completeness")
    assert _verdict(result, "exhaustive_infeasibility") == "not_evaluated"
