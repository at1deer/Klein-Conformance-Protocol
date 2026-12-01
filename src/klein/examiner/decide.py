"""Examiner decisions from disclosed observations only."""

from __future__ import annotations

from collections.abc import Mapping

from klein.transition.model import PolicyNode, TransitionCertificate


def decide(
    certificate: TransitionCertificate,
    observation: str,
    *,
    transcript: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Choose a recovery policy from the examiner's declared transcript.

    The function has no access to a simulator state or to a primary branch
    identity. Extra channels such as an action trace count only when the
    caller supplies them and the certificate recorded them.
    """

    matches = [case for case in certificate.examiner_cases if case.examiner_observation == observation]
    if transcript:
        required = [f"{key}:{value}" for key, value in transcript.items()]
        matches = [case for case in matches if all(item in case.information for item in required)]
    if not matches:
        return {"status": "unavailable", "policy": None, "reason": "examiner has no case for this transcript"}
    if len(matches) > 1 or matches[0].policy is None or matches[0].status != "feasible":
        return {
            "status": "ambiguous" if matches[0].status == "ambiguous" or len(matches) > 1 else matches[0].status,
            "policy": None,
            "reason": "disclosed transcript does not determine a single recovery action",
        }
    policy: PolicyNode = matches[0].policy
    return {
        "status": "feasible",
        "policy": policy.model_dump(mode="json"),
        "action": policy.action,
        "reason": "recovery policy is determined by the disclosed transcript",
    }
