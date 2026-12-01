"""Bounded generation of substrate edits.

The generator does not know which arrangement succeeds. It applies a declared
set of admissible edits, plans each result, and keeps the first contract whose
certificate says repeated recovery is feasible.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from klein.common.hashing import canonical_json_sha256
from klein.transition.model import TransitionContract
from klein.transition.planner import solve_contract


@dataclass(frozen=True)
class EditBounds:
    max_edits: int = 3
    max_candidates: int = 12
    max_budget: int = 4


def generate_design(seed: TransitionContract, bounds: EditBounds | None = None) -> dict[str, Any]:
    """Search outward from a seed by admissible edits."""

    limits = bounds or EditBounds()
    queue: list[tuple[TransitionContract, tuple[str, ...]]] = [(seed, ())]
    seen: set[str] = set()
    attempts: list[dict[str, Any]] = []
    while queue and len(attempts) < limits.max_candidates:
        contract, edits = queue.pop(0)
        digest = canonical_json_sha256(contract.model_dump(mode="json"))
        if digest in seen:
            continue
        seen.add(digest)
        solved = solve_contract(contract)
        certificate = solved.certificate
        record = {
            "contract_id": contract.contract_id,
            "edits": list(edits),
            "status": certificate.status,
            "second_recovery_status": certificate.second_recovery_status,
        }
        attempts.append(record)
        if certificate.status == "feasible" and certificate.second_recovery_status == "feasible":
            return {
                "ok": True,
                "attempts": attempts,
                "selected": record,
                "contract": contract.model_dump(mode="json"),
                "physical_execution_proved": False,
            }
        if len(edits) >= limits.max_edits:
            continue
        for name, child in _edits(contract, limits):
            queue.append((child, (*edits, name)))
    return {
        "ok": False,
        "attempts": attempts,
        "selected": None,
        "reason": "no admissible edit preserved repeated recovery",
        "physical_execution_proved": False,
    }


def _edits(contract: TransitionContract, bounds: EditBounds) -> list[tuple[str, TransitionContract]]:
    body = contract.model_dump(mode="json")
    found: list[tuple[str, TransitionContract]] = []
    for name, edited in (*_raise_examiner_budget(body, bounds.max_budget), *_distinguish_protected_pair(body)):
        try:
            found.append((name, TransitionContract.model_validate(edited)))
        except ValueError:
            continue
    return found


def _raise_examiner_budget(body: dict[str, Any], maximum: int) -> list[tuple[str, dict[str, Any]]]:
    examiner = body.get("examiner")
    if not isinstance(examiner, dict) or not isinstance(examiner.get("budget"), dict):
        return []
    produced: list[tuple[str, dict[str, Any]]] = []
    for resource, amount in sorted(examiner["budget"].items()):
        if not isinstance(amount, int) or amount >= maximum:
            continue
        edited = copy.deepcopy(body)
        edited["examiner"]["budget"][resource] = amount + 1
        produced.append((f"raise:{resource}", edited))
    return produced


def _distinguish_protected_pair(body: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    states = {state["id"]: state for state in body.get("states") or []}
    examiner = body.get("examiner")
    if not isinstance(examiner, dict):
        return []
    produced: list[tuple[str, dict[str, Any]]] = []
    for pair in body.get("protected_distinctions") or []:
        if not isinstance(pair, list) or len(pair) != 2:
            continue
        left = states.get(pair[0])
        right = states.get(pair[1])
        if left is None or right is None:
            continue
        if left.get("examiner_observation") != right.get("examiner_observation"):
            continue
        edited = copy.deepcopy(body)
        edited_states = {state["id"]: state for state in edited["states"]}
        symbols = set(edited["examiner"].get("observable_symbols") or [])
        for state_id in pair:
            symbol = f"ex_{state_id}"
            edited_states[state_id]["examiner_observation"] = symbol
            symbols.add(symbol)
        edited["examiner"]["observable_symbols"] = sorted(symbols)
        produced.append((f"distinguish:{pair[0]}|{pair[1]}", edited))
    return produced
