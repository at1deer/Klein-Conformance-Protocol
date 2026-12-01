"""Planning model for the tipping-bucket rehearsal.

The contract is a model. It does not record a physical pour, and it does not
claim that a modeled orientation was seen.
"""

from __future__ import annotations

from klein.transition.model import (
    ActionSpec,
    GoalCondition,
    Outcome,
    StateSpec,
    TransitionContract,
    TransitionSpec,
)

MECHANISM = "tipping-bucket"
PULSE_INSTRUMENT = "dry-contact"
ORIENTATION_INSTRUMENT = "independent-orientation"
CONTROLLER = "kcp-controller"


def _state(state_id: str) -> StateSpec:
    return StateSpec(
        id=state_id,
        values={},
        controller_observation=state_id,
        examiner_observation=state_id,
    )


def _edge(source: str, dest: str) -> TransitionSpec:
    return TransitionSpec(source=source, outcomes=[Outcome(to=dest, observation=dest)])


def bucket_contract() -> TransitionContract:
    """Software rehearsal of unknown orientation, an independent look, and recovery."""

    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="first-contact-bucket",
        profile="klein.first-contact.emulator.v1",
        states=[_state("unknown"), _state("left"), _state("right"), _state("recorded")],
        actions=[
            ActionSpec(
                name="sight",
                controller="primary",
                deterministic=True,
                idempotent=True,
                safe_to_retry=True,
                cost={"sensing": 1},
                transitions=[_edge("unknown", "left")],
            ),
            ActionSpec(
                name="pulse",
                controller="primary",
                deterministic=True,
                cost={"actuation": 1},
                transitions=[_edge("left", "right"), _edge("right", "left")],
            ),
            ActionSpec(
                name="recover",
                controller="primary",
                deterministic=True,
                idempotent=True,
                safe_to_retry=True,
                cost={"recovery": 1},
                transitions=[_edge("left", "recorded"), _edge("right", "recorded")],
            ),
        ],
        initial=["unknown"],
        goals=[GoalCondition(id="recorded", states=["recorded"])],
        partial_observability=False,
        deadline=4,
        budget={"sensing": 1, "actuation": 1, "recovery": 1},
        recovery_requirement="not_required",
        notes=(
            "Rehearsal model only. The tipping bucket is the mechanism. "
            "The dry contact and the orientation record are separate instruments. "
            "The controller is not either of them."
        ),
    )


def roles() -> dict[str, str]:
    return {
        "mechanism": MECHANISM,
        "pulse_instrument": PULSE_INSTRUMENT,
        "orientation_instrument": ORIENTATION_INSTRUMENT,
        "controller": CONTROLLER,
    }
