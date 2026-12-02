"""Digital microfluidics reference scenarios.

The model is a kinematic occupancy grid. It is not a fluid-dynamics solver.
Droplet motion is an explicit declared transition. Observations are modeled
sensor symbols, not measurements from a camera or impedance circuit.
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

PROFILE = "klein.profile.dmf.v1"
ASSUMPTIONS = (
    "Kinematic occupancy only. One droplet occupies one cell. "
    "Adjacent moves are declared, not derived from electrowetting physics. "
    "A command acknowledgment is not a droplet observation. "
    "No voltage, waveform, or viscosity in this scenario is a calibrated device value."
)


def _state(cell: str, hidden: bool) -> StateSpec:
    observation = "unknown" if hidden else cell
    return StateSpec(
        id=("h-" + cell) if hidden else cell,
        values={},
        controller_observation=observation,
        examiner_observation=observation,
        tags=["hidden"] if hidden else ["seen"],
    )


def grid_contract(
    *,
    cells: list[str],
    starts: list[str],
    goal: str,
    moves: list[tuple[str, str]],
    bypass: list[tuple[str, str]] | None = None,
) -> TransitionContract:
    """Build a nominal DMF occupancy contract. `moves` are directed cell pairs."""

    states = [_state(cell, True) for cell in starts]
    states.extend(_state(cell, False) for cell in cells)
    actions = [
        ActionSpec(
            name="sense",
            controller="primary",
            deterministic=True,
            idempotent=True,
            safe_to_retry=True,
            cost={"sensing": 1, "actuation": 0},
            transitions=[
                TransitionSpec(
                    source="h-" + cell,
                    outcomes=[Outcome(to=cell, observation=cell)],
                )
                for cell in starts
            ],
        ),
        ActionSpec(
            name="move",
            controller="primary",
            deterministic=True,
            cost={"sensing": 0, "actuation": 1},
            transitions=[
                TransitionSpec(source=src, outcomes=[Outcome(to=dst, observation=dst)]) for src, dst in moves
            ],
        ),
    ]
    if bypass:
        actions.append(
            ActionSpec(
                name="bypass",
                controller="primary",
                deterministic=True,
                cost={"sensing": 0, "actuation": 2},
                transitions=[
                    TransitionSpec(source=src, outcomes=[Outcome(to=dst, observation=dst)]) for src, dst in bypass
                ],
            )
        )
    return TransitionContract(
        schema_version="klein.transition.contract.v1",
        jurisdiction="PLANNING_MODEL",
        physical_execution_proved=False,
        contract_id="dmf-occupancy",
        profile=PROFILE,
        states=states,
        actions=actions,
        initial=["h-" + cell for cell in starts],
        goals=[GoalCondition(id="goal-cell", states=[goal])],
        deadline=6,
        budget={"sensing": 1, "actuation": 4},
        preparation_cost={"sensing": 0, "actuation": 0},
        partial_observability=True,
        recovery_requirement="not_required",
        notes=ASSUMPTIONS,
    )


def nominal_line() -> TransitionContract:
    return grid_contract(
        cells=["c0", "c1", "c2"],
        starts=["c0", "c1"],
        goal="c2",
        moves=[("c0", "c1"), ("c1", "c2")],
        bypass=[("c0", "c2")],
    )


def stuck_line() -> TransitionContract:
    """Same action names as the nominal line, but c0 does not leave its cell."""

    nominal = nominal_line()
    payload = nominal.model_dump(mode="json")
    payload["contract_id"] = "dmf-stuck"
    for action in payload["actions"]:
        if action["name"] == "move":
            for edge in action["transitions"]:
                if edge["source"] == "c0":
                    edge["outcomes"] = [{"to": "c0", "observation": "stuck", "fault": "stuck", "disables": [], "enables": []}]
    payload["fault_families"] = ["stuck"]
    payload["states"].append(
        {
            "id": "stuck-marker",
            "values": {},
            "tags": [],
            "controller_observation": "stuck",
            "examiner_observation": "stuck",
        }
    )
    # The stuck observation is produced while remaining on c0, whose sensor symbol is c0.
    # Represent the fault observation as its own destination so the declared sensor matches.
    for action in payload["actions"]:
        if action["name"] == "move":
            for edge in action["transitions"]:
                if edge["source"] == "c0":
                    edge["outcomes"] = [
                        {"to": "stuck-marker", "observation": "stuck", "fault": "stuck", "disables": [], "enables": []}
                    ]
    return TransitionContract.model_validate(payload)


def without_direct_move(contract: TransitionContract) -> TransitionContract:
    """Recovery model: the direct move that stuck is removed and the bypass remains."""

    payload = contract.model_dump(mode="json")
    payload["contract_id"] = "dmf-recovery"
    payload["initial"] = ["c0"]
    payload["partial_observability"] = False
    for action in payload["actions"]:
        if action["name"] == "move":
            action["transitions"] = [edge for edge in action["transitions"] if edge["source"] != "c0"]
    return TransitionContract.model_validate(payload)


def hardware_target_allowed(uri: str, *, interlock_closed: bool, operator_ack: bool) -> dict[str, object]:
    """Refuse anything that would address a physical high-voltage controller.

    OpenDrop serial protocols are not treated as verified. Physical validation
    of DMF hardware remains outstanding. An emulator URI is a software peer.
    """

    normalized = uri.strip().lower()
    physical = normalized.startswith(("serial:", "opendrop:", "ewod:", "com:", "tty:"))
    emulator = normalized.startswith("emulator:")
    if physical or not emulator:
        return {
            "allowed": False,
            "physical_validation": "outstanding",
            "energize": False,
            "reason": "no verified DMF device protocol is enabled; hardware actuation stays disarmed",
        }
    if not operator_ack or not interlock_closed:
        return {
            "allowed": False,
            "physical_validation": "outstanding",
            "energize": False,
            "reason": "emulator arming still requires an operator acknowledgement and a closed interlock",
        }
    return {
        "allowed": True,
        "physical_validation": "outstanding",
        "energize": False,
        "reason": "emulator only; this is not physical device validation",
    }
