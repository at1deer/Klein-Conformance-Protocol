"""Runtime, compiler, and composition tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from klein.runtime.backends import InProcessBackend, SubprocessBackend
from klein.runtime.device import DeviceScenario
from klein.runtime.session import RuntimeSession, SessionState, resume_journal
from klein.transition.compiler import CompileError, compile_executable
from klein.transition.compose import CompositionError, compose_contracts
from klein.transition.model import (
    ActionSpec,
    Binding,
    GoalCondition,
    ImplementationMap,
    Outcome,
    StateSpec,
    TransitionContract,
    TransitionSpec,
)
from klein.transition.planner import solve_contract


def _state(state_id: str, observation: str, tags: list[str] | None = None) -> StateSpec:
    return StateSpec(
        id=state_id,
        values={},
        tags=tags or [],
        controller_observation=observation,
        examiner_observation=observation,
    )


def _contract() -> TransitionContract:
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="runtime-demo",
        profile="klein.profile.reference.v1",
        states=[
            _state("full", "full_obs"),
            _state("empty", "empty_obs"),
            _state("shipped", "done"),
            _state("cleared", "done"),
        ],
        actions=[
            ActionSpec(
                name="sense",
                controller="primary",
                deterministic=True,
                idempotent=True,
                safe_to_retry=True,
                cost={"sensing": 1},
                transitions=[
                    TransitionSpec(source="full", outcomes=[Outcome(to="full", observation="full_obs")]),
                    TransitionSpec(source="empty", outcomes=[Outcome(to="empty", observation="empty_obs")]),
                ],
            ),
            ActionSpec(
                name="ship",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[TransitionSpec(source="full", outcomes=[Outcome(to="shipped", observation="done")])],
            ),
            ActionSpec(
                name="clear",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[TransitionSpec(source="empty", outcomes=[Outcome(to="cleared", observation="done")])],
            ),
        ],
        initial=["full", "empty"],
        goals=[GoalCondition(id="finished", states=["shipped", "cleared"])],
        deadline=3,
        budget={"sensing": 1, "actuation": 1},
        recovery_requirement="not_required",
    )


def _executable(contract: TransitionContract, realization: str = "simulated"):
    certificate = solve_contract(contract).certificate
    implementation = ImplementationMap(
        schema_version="klein.transition.implementation.v1",
        profile=contract.profile,
        backend_id="reference",
        physical_realization=realization,  # type: ignore[arg-type]
        bindings=[Binding(action=action.name, operation=action.name) for action in contract.actions],
    )
    return compile_executable(contract, certificate, implementation), certificate


def _run(tmp_path: Path, contract: TransitionContract, scenario: DeviceScenario, backend: str):
    executable, _certificate = _executable(
        contract,
        "emulated" if backend == "subprocess" else "simulated",
    )
    journal = tmp_path / f"{backend}.jsonl"
    if backend == "subprocess":
        path = tmp_path / "scenario.json"
        path.write_text(scenario.model_dump_json(), encoding="utf-8")
        client: InProcessBackend | SubprocessBackend = SubprocessBackend(path)
    else:
        client = InProcessBackend(scenario)
    session = RuntimeSession(client, executable, journal)
    try:
        session.connect()
        session.validate()
        session.arm(operator_ack=True)
        state = session.run()
    finally:
        client.close()
    return session, state


@pytest.mark.parametrize("backend", ["inprocess", "subprocess"])
def test_same_session_runs_on_simulator_and_reference_process(tmp_path: Path, backend: str) -> None:
    contract = _contract()
    scenario = DeviceScenario(
        backend_id="reference",
        profile=contract.profile,
        contract=contract,
        true_initial="full",
    )
    session, state = _run(tmp_path, contract, scenario, backend)
    assert state is SessionState.COMPLETED
    evidence = session.evidence()
    assert evidence["contract_digest"] == contract.digest()
    assert evidence["physical_execution_proved"] is False
    assert evidence["accepted_observation_quality"] == "modeled"
    assert [item["quality"] for item in evidence["observations"]] == ["modeled", "modeled"]


def test_uncertain_ack_is_not_retried_or_counted_as_success(tmp_path: Path) -> None:
    contract = _contract()
    scenario = DeviceScenario(
        backend_id="reference",
        profile=contract.profile,
        contract=contract,
        true_initial="full",
        uncertain_once=True,
    )
    session, state = _run(tmp_path, contract, scenario, "inprocess")
    assert state is SessionState.UNKNOWN
    assert session.backend.device.submit_count == 1
    assert session.evidence()["acks"] == []


def test_idempotent_timeout_retries_the_same_execution_id(tmp_path: Path) -> None:
    contract = _contract()
    scenario = DeviceScenario(
        backend_id="reference",
        profile=contract.profile,
        contract=contract,
        true_initial="full",
        drop_ack_once=True,
    )
    session, state = _run(tmp_path, contract, scenario, "inprocess")
    assert state is SessionState.COMPLETED
    assert session.backend.device.submit_count == 3
    assert len(session.backend.device.applied) == 2


def test_missing_ack_journal_requires_reconciliation(tmp_path: Path) -> None:
    data = _contract().model_dump(mode="json")
    data["actions"][0]["safe_to_retry"] = False
    data["actions"][0]["idempotent"] = False
    contract = TransitionContract.model_validate(data)
    scenario = DeviceScenario(
        backend_id="reference",
        profile=contract.profile,
        contract=contract,
        true_initial="full",
        drop_ack_once=True,
    )
    session, state = _run(tmp_path, contract, scenario, "inprocess")
    assert state is SessionState.UNKNOWN
    assert resume_journal(session.journal_path) is SessionState.UNKNOWN
    assert session.backend.device.submit_count == 1


def test_disturbed_observation_is_divergence_not_hidden_state(tmp_path: Path) -> None:
    planned = TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="nominal-move",
        profile="klein.profile.reference.v1",
        states=[_state("full", "full_obs"), _state("shipped", "done")],
        actions=[
            ActionSpec(
                name="ship",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[TransitionSpec(source="full", outcomes=[Outcome(to="shipped", observation="done")])],
            )
        ],
        initial=["full"],
        goals=[GoalCondition(id="done", states=["shipped"])],
        deadline=2,
        budget={"actuation": 1},
        partial_observability=False,
        recovery_requirement="not_required",
    )
    disturbed = TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="stuck-move",
        profile="klein.profile.reference.v1",
        states=[_state("full", "full_obs"), _state("stuck", "stuck")],
        actions=[
            ActionSpec(
                name="ship",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[TransitionSpec(source="full", outcomes=[Outcome(to="stuck", observation="stuck")])],
            )
        ],
        initial=["full"],
        goals=[GoalCondition(id="stuck", states=["stuck"])],
        deadline=2,
        budget={"actuation": 1},
        partial_observability=False,
        recovery_requirement="not_required",
    )
    scenario = DeviceScenario(
        backend_id="reference",
        profile=planned.profile,
        contract=disturbed,
        true_initial="full",
    )
    session, state = _run(tmp_path, planned, scenario, "inprocess")
    assert state is SessionState.FAULTED
    assert session.divergence
    signals = session.evidence()["observations"][-1]["signals"]
    assert signals["observation"] == "stuck"
    assert "state" not in signals


def test_unmapped_action_is_rejected_and_high_voltage_is_not_armed(tmp_path: Path) -> None:
    contract = _contract()
    certificate = solve_contract(contract).certificate
    implementation = ImplementationMap(
        schema_version="klein.transition.implementation.v1",
        profile=contract.profile,
        backend_id="reference",
        physical_realization="simulated",
        bindings=[Binding(action="sense", operation="sense")],
    )
    with pytest.raises(CompileError):
        compile_executable(contract, certificate, implementation)
    executable, _certificate = _executable(contract)
    scenario = DeviceScenario(
        backend_id="reference",
        profile=contract.profile,
        contract=contract,
        true_initial="full",
        energizes_high_voltage=True,
    )
    session = RuntimeSession(InProcessBackend(scenario), executable, tmp_path / "hv.jsonl")
    session.connect()
    with pytest.raises(Exception, match="high-voltage"):
        session.validate()
    assert session.state is SessionState.FAULTED


def test_composition_preserves_preparation_and_coupling() -> None:
    def component(prefix: str, tag: str | None = None) -> TransitionContract:
        done = f"{prefix}done"
        return TransitionContract(
            schema_version="klein.transition.contract.v1",
            jurisdiction="PLANNING_MODEL",
            physical_execution_proved=False,
            contract_id=f"part-{prefix}",
            profile="klein.profile.reference.v1",
            states=[_state(prefix, prefix), _state(done, done, tags=[tag] if tag else [])],
            actions=[
                ActionSpec(
                    name="go",
                    controller="primary",
                    deterministic=True,
                    cost={"actuation": 1},
                    transitions=[TransitionSpec(source=prefix, outcomes=[Outcome(to=done, observation=done)])],
                )
            ],
            initial=[prefix],
            goals=[GoalCondition(id="done", states=[done])],
            deadline=2,
            budget={"actuation": 2},
            preparation_cost={"actuation": 1},
            partial_observability=False,
            recovery_requirement="not_required",
        )

    left = component("L", tag="ready")
    right = component("R")
    with pytest.raises(CompositionError, match="hides"):
        compose_contracts(left, right, contract_id="bad", budget={"actuation": 2}, preparation_cost={"actuation": 1})
    product = compose_contracts(
        left,
        right,
        contract_id="product",
        budget={"actuation": 4},
        preparation_cost={"actuation": 2},
        couplings=[(0, "ready", 1, "go")],
    )
    result = solve_contract(product)
    assert result.certificate.status == "feasible"
    assert result.certificate.policy is not None
    assert result.certificate.policy.action == "a0-go"
    assert result.certificate.reserve.preparation == {"actuation": 2}
