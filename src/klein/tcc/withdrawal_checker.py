"""Replay a finite TCC feasibility witness without any search/planner calls."""

from __future__ import annotations

from dataclasses import dataclass

from .withdrawal_model import WithdrawalCertificate, WithdrawalProblem


@dataclass(frozen=True)
class WithdrawalVerification:
    ok: bool
    reason: str
    prepared_states: tuple[int, ...] = ()
    checked_executions: int = 0


def verify_withdrawal(
    problem: WithdrawalProblem, certificate: WithdrawalCertificate,
) -> WithdrawalVerification:
    # Revalidate even objects assembled by Python clients with mutable nested containers.
    try:
        problem = WithdrawalProblem.model_validate(problem.model_dump())
        certificate = WithdrawalCertificate.model_validate(certificate.model_dump())
    except (ValueError, TypeError, AttributeError) as exc:
        return WithdrawalVerification(False, f"malformed problem or certificate: {exc}")
    if certificate.model_digest != problem.binding():
        return WithdrawalVerification(False, "certificate does not bind this problem")
    word = certificate.material_word
    if certificate.material_cost != len(word) or len(word) > problem.max_material_cost:
        return WithdrawalVerification(False, "invalid material cost or material budget exceeded")
    if any(name not in problem.generators for name in word):
        return WithdrawalVerification(False, "unknown material generator")
    prepared = {}
    for start in problem.initial:
        state = start
        for name in word:
            state = problem.generators[name][state]
        prepared[start] = state
    controller = certificate.controller
    observations = {problem.controller_observation(state) for state in prepared.values()}
    if set(controller) != observations or len(set(controller.values())) > problem.max_programs:
        return WithdrawalVerification(False, "controller observation domain or program budget mismatch")
    examiner = problem.examiner
    if (examiner is None) != (certificate.examiner is None):
        return WithdrawalVerification(False, "examiner witness does not match the problem")
    recovery = certificate.examiner or {}
    terminal_observations: set[str] = set()
    outcomes: dict[int, set[int]] = {}
    goals = set(problem.goal)
    executions = 0
    for start, ready in prepared.items():
        outcomes[start] = set()
        name = controller[problem.controller_observation(ready)]
        for world in problem.fault_worlds:
            row = world.outcomes.get(name)
            if row is None or (terminal := row[ready]) is None or terminal not in goals:
                return WithdrawalVerification(False, "selected program does not succeed in every world")
            corrected = None
            if examiner is not None:
                obs = examiner.observations[terminal]
                terminal_observations.add(obs)
                command = recovery.get(obs)
                if command is None or command not in examiner.actions:
                    return WithdrawalVerification(False, "missing or unknown examiner command")
                corrected = examiner.actions[command][terminal]
                if corrected != ready:
                    return WithdrawalVerification(False, "examiner cannot restore every prepared state")
            if problem.protection_stage == "terminal":
                outcomes[start].add(terminal)
            elif problem.protection_stage == "corrected":
                assert corrected is not None
                outcomes[start].add(corrected)
            else:
                outcomes[start].add(ready)
            executions += 1
    if set(recovery) != terminal_observations:
        return WithdrawalVerification(False, "examiner observation domain mismatch")
    for a, b in problem.protected_pairs:
        if not outcomes[a].isdisjoint(outcomes[b]):
            return WithdrawalVerification(False, "protected distinction not preserved across executions")
    return WithdrawalVerification(True, "feasibility witness verified", tuple(prepared.values()), executions)
