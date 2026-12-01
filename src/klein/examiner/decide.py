"""Examiner decisions from disclosed observations only."""

from __future__ import annotations

from klein.transition.model import PolicyNode, TransitionCertificate


def decide(certificate: TransitionCertificate, observation: str) -> dict[str, object]:
    """Choose a recovery policy from one disclosed symbol.

    The function has no access to a simulator state. If the observation does
    not select exactly one feasible examiner case, the result is ambiguity
    or unavailability rather than a guess.
    """

    matches = [case for case in certificate.examiner_cases if case.examiner_observation == observation]
    if not matches:
        return {"status": "unavailable", "policy": None, "reason": "examiner has no case for this observation"}
    if len(matches) > 1 or matches[0].policy is None or matches[0].status != "feasible":
        return {
            "status": "ambiguous" if matches[0].status == "ambiguous" or len(matches) > 1 else matches[0].status,
            "policy": None,
            "reason": "disclosed observation does not determine a single recovery action",
        }
    policy: PolicyNode = matches[0].policy
    return {
        "status": "feasible",
        "policy": policy.model_dump(mode="json"),
        "action": policy.action,
        "reason": "recovery policy is determined by the disclosed observation",
    }
