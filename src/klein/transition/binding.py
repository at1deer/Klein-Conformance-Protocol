"""Semantic binding between a contract, its certificate, and an executable.

Digest equality is not enough. A changed policy, operation, argument, or
physical-realization claim has to match the artifact that authorizes it.
This module does not search and does not run a backend.
"""

from __future__ import annotations

from dataclasses import dataclass

from klein.common.hashing import canonical_json_sha256_ref
from klein.transition.model import (
    Binding,
    ExecutableContract,
    ImplementationMap,
    PolicyNode,
    RunbookStep,
    TransitionCertificate,
    TransitionContract,
)

_REALIZATIONS = {"none", "simulated", "emulated", "hardware_unvalidated"}


class BindingError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class BindingResult:
    ok: bool
    reason: str


def check_binding(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    executable: ExecutableContract,
    implementation: ImplementationMap,
) -> BindingResult:
    """Reject an executable that does not agree with the verified artifacts."""

    try:
        _check(contract, certificate, executable, implementation)
    except BindingError as exc:
        return BindingResult(False, exc.reason)
    return BindingResult(True, "bound")


def runtime_refusal(contract: TransitionContract, executable: ExecutableContract) -> str | None:
    """Return a refusal reason before a session is allowed to issue commands."""

    if executable.contract_digest != contract.digest():
        return "executable is bound to a different contract"
    if executable.profile != contract.profile:
        return "executable profile does not match the contract"
    claim = _physical_claim(executable.physical_realization, executable.physical_validation)
    if claim is not None:
        return claim
    examiner_actions = set(contract.examiner.actions) if contract.examiner is not None else set()
    for step in executable.steps:
        action = contract.action_map().get(step.action)
        if action is None:
            return f"executable names an unknown action {step.action}"
        if step.controller != action.controller:
            return "executable step controller does not match the contract"
        if step.controller == "examiner" and step.action not in examiner_actions:
            return "recovery command is outside the examiner interface"
    return None


def _check(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    executable: ExecutableContract,
    implementation: ImplementationMap,
) -> None:
    if certificate.contract_digest != contract.digest() or executable.contract_digest != contract.digest():
        raise BindingError("contract_digest_mismatch")
    if certificate.policy is None:
        raise BindingError("missing_policy")
    if canonical_json_sha256_ref(certificate.model_dump(mode="json")) != executable.certificate_digest:
        raise BindingError("certificate_digest_mismatch")
    if canonical_json_sha256_ref(certificate.policy.model_dump(mode="json")) != executable.policy_digest:
        raise BindingError("policy_digest_mismatch")
    if executable.policy.model_dump(mode="json") != certificate.policy.model_dump(mode="json"):
        raise BindingError("policy_mismatch")
    if [case.model_dump(mode="json") for case in executable.examiner_cases] != [
        case.model_dump(mode="json") for case in certificate.examiner_cases
    ]:
        raise BindingError("examiner_case_mismatch")
    if canonical_json_sha256_ref(implementation.model_dump(mode="json")) != executable.implementation_digest:
        raise BindingError("implementation_digest_mismatch")
    if implementation.profile != contract.profile or executable.profile != contract.profile:
        raise BindingError("profile_mismatch")
    if executable.backend_id != implementation.backend_id:
        raise BindingError("backend_mismatch")
    if (
        implementation.physical_realization not in _REALIZATIONS
        or executable.physical_realization != implementation.physical_realization
    ):
        raise BindingError("realization_mismatch")
    claim = _physical_claim(executable.physical_realization, executable.physical_validation)
    if claim is not None:
        raise BindingError("physical_claim")
    if executable.physical_execution_proved is not False:
        raise BindingError("physical_claim")
    bindings = _bindings(implementation)
    expected = _expected_steps(contract, certificate, bindings)
    actual = [step.model_dump(mode="json") for step in executable.steps]
    if actual != [step.model_dump(mode="json") for step in expected]:
        raise BindingError("step_mismatch")


def _physical_claim(realization: str, validation: str) -> str | None:
    if realization not in _REALIZATIONS:
        return "unsupported physical-realization claim"
    if realization == "hardware_unvalidated":
        if validation != "outstanding":
            return "unsupported physical-realization claim"
        return None
    if validation != "not_applicable":
        return "unsupported physical-realization claim"
    return None


def _bindings(implementation: ImplementationMap) -> dict[str, Binding]:
    found: dict[str, Binding] = {}
    for binding in implementation.bindings:
        if binding.action in found:
            raise BindingError("duplicate_binding")
        found[binding.action] = binding
    return found


def _expected_steps(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    bindings: dict[str, Binding],
) -> list[RunbookStep]:
    steps: list[RunbookStep] = []
    if certificate.policy is None:
        raise BindingError("missing_policy")
    _walk(contract, certificate.policy, bindings, steps)
    for case in certificate.examiner_cases:
        if case.policy is not None:
            _walk(contract, case.policy, bindings, steps)
    for case in certificate.second_recovery_cases:
        if case.policy is not None:
            _walk(contract, case.policy, bindings, steps)
    return steps


def _walk(
    contract: TransitionContract,
    node: PolicyNode,
    bindings: dict[str, Binding],
    steps: list[RunbookStep],
) -> None:
    if node.terminal or node.action is None or node.controller is None:
        return
    action = contract.action_map().get(node.action)
    if action is None:
        raise BindingError("unknown_action")
    if node.controller != action.controller:
        raise BindingError("controller_mismatch")
    if action.controller == "examiner" and (
        contract.examiner is None or node.action not in set(contract.examiner.actions)
    ):
        raise BindingError("examiner_interface")
    binding = bindings.get(node.action)
    if binding is None:
        raise BindingError("missing_binding")
    steps.append(
        RunbookStep(
            belief=list(node.belief),
            action=node.action,
            controller=node.controller,
            operation=binding.operation,
            args=dict(binding.args),
            idempotent=action.idempotent,
            safe_to_retry=action.safe_to_retry,
            observations=sorted(node.branches),
        )
    )
    for observation in sorted(node.branches):
        _walk(contract, node.branches[observation], bindings, steps)
