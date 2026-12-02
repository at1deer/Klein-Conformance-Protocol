"""Compile a replayed transition policy into backend operations.

An abstract action with no declared binding is rejected. The compiler does
not invent a physical device that the contract never named.
"""

from __future__ import annotations

from klein.common.hashing import canonical_json_sha256_ref
from klein.transition.binding import check_binding
from klein.transition.checker import replay_certificate
from klein.transition.model import (
    Binding,
    ExecutableContract,
    ImplementationMap,
    PolicyNode,
    RunbookStep,
    TransitionCertificate,
    TransitionContract,
)


class CompileError(ValueError):
    def __init__(self, message: str):
        super().__init__(message)
        self.error_code = "COMPILE_UNSUPPORTED"


def compile_executable(
    contract: TransitionContract,
    certificate: TransitionCertificate,
    implementation: ImplementationMap,
) -> ExecutableContract:
    if certificate.contract_digest != contract.digest():
        raise CompileError("certificate is not bound to the supplied contract")
    if implementation.profile != contract.profile:
        raise CompileError(
            f"no implementation mapping for profile {contract.profile}; "
            f"the supplied map is {implementation.profile}"
        )
    if certificate.policy is None or certificate.status not in {
        "feasible",
        "ambiguous",
        "feasible_recovery_infeasible",
    }:
        raise CompileError("compilation requires a witnessed policy; an inconclusive search is not a plan")
    replay = replay_certificate(contract, certificate)
    if not replay.ok:
        raise CompileError(f"independent replay rejected the certificate: {replay.reason}")
    bindings = {binding.action: binding for binding in implementation.bindings}
    if len(bindings) != len(implementation.bindings):
        raise CompileError("implementation bindings repeat an action")
    steps: list[RunbookStep] = []
    _walk(contract, certificate.policy, bindings, steps)
    for case in certificate.examiner_cases:
        if case.policy is not None:
            _walk(contract, case.policy, bindings, steps)
    for case in certificate.second_recovery_cases:
        if case.policy is not None:
            _walk(contract, case.policy, bindings, steps)
    if certificate.policy is None:
        raise CompileError("compilation requires a witnessed policy; an inconclusive search is not a plan")
    executable = ExecutableContract(
        schema_version="klein.executable_contract.v1",
        contract_digest=contract.digest(),
        certificate_digest=canonical_json_sha256_ref(certificate.model_dump(mode="json")),
        implementation_digest=canonical_json_sha256_ref(implementation.model_dump(mode="json")),
        policy_digest=canonical_json_sha256_ref(certificate.policy.model_dump(mode="json")),
        profile=contract.profile,
        backend_id=implementation.backend_id,
        physical_realization=implementation.physical_realization,
        physical_validation=(
            "outstanding" if implementation.physical_realization == "hardware_unvalidated" else "not_applicable"
        ),
        policy=certificate.policy,
        examiner_cases=list(certificate.examiner_cases),
        steps=steps,
    )
    bound = check_binding(contract, certificate, executable, implementation)
    if not bound.ok:
        raise CompileError(f"compiled executable failed its own binding check: {bound.reason}")
    return executable


def _walk(
    contract: TransitionContract,
    node: PolicyNode,
    bindings: dict[str, Binding],
    steps: list[RunbookStep],
) -> None:
    if node.terminal or node.action is None or node.controller is None:
        return
    binding = bindings.get(node.action)
    if binding is None:
        raise CompileError(f"no valid implementation mapping for abstract action {node.action}")
    action = contract.action_map().get(node.action)
    if action is None:
        raise CompileError(f"policy names an action that is not in the contract: {node.action}")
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
