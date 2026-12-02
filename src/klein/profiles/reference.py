"""Discrete and mechanical reference profiles.

Both are ordinary transition contracts plus implementation maps. The core
runtime does not special-case them.
"""

from __future__ import annotations

from klein.transition.examples import line_modules
from klein.transition.model import Binding, ImplementationMap, TransitionContract


def mechanical_contract() -> TransitionContract:
    return line_modules()


def mechanical_implementation(realization: str = "simulated") -> ImplementationMap:
    contract = mechanical_contract()
    return ImplementationMap(
        schema_version="klein.transition.implementation.v1",
        profile=contract.profile,
        backend_id="mechanical-reference",
        physical_realization=realization,  # type: ignore[arg-type]
        bindings=[Binding(action=action.name, operation=action.name) for action in contract.actions],
    )


def discrete_cells() -> TransitionContract:
    """A two-cell token with a protected destination and an explicit sensing cost."""

    from klein.transition.examples import conventional_probe

    return conventional_probe()


def discrete_implementation(contract: TransitionContract, realization: str = "simulated") -> ImplementationMap:
    return ImplementationMap(
        schema_version="klein.transition.implementation.v1",
        profile=contract.profile,
        backend_id="discrete-reference",
        physical_realization=realization,  # type: ignore[arg-type]
        bindings=[Binding(action=action.name, operation=action.name) for action in contract.actions],
    )
