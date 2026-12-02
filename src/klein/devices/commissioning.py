"""Hardware commissioning gate.

An emulator session can be admitted. A physical session cannot. This module
does not open a port, enable high voltage, or purchase equipment.
"""

from __future__ import annotations

from typing import Any

REQUIREMENTS = (
    "An operator is present. Unattended actuation is refused.",
    "The interlock is closed.",
    "The target is an emulator URI. Serial, OpenDrop, EWOD, COM, and TTY targets stay disarmed.",
    "High voltage is not requested.",
    "No physical device protocol is enabled. A claim that one has been verified does not arm hardware.",
    "Emulator evidence is not physical validation.",
)


def assess_commissioning(record: dict[str, Any]) -> dict[str, Any]:
    """Decide whether a software emulator session may start."""

    missing: list[str] = []
    if record.get("operator_present") is not True:
        missing.append("operator_present")
    if record.get("interlock_closed") is not True:
        missing.append("interlock_closed")
    if record.get("high_voltage_requested") is True:
        missing.append("no_high_voltage")
    target = str(record.get("target") or "")
    if not target.lower().startswith("emulator:"):
        missing.append("emulator_target")
    if record.get("physical_protocol_verified") is True:
        missing.append("physical_protocol_not_enabled")
    return {
        "emulator_session_allowed": not missing,
        "hardware_session_allowed": False,
        "energize": False,
        "physical_validation": "outstanding",
        "missing": missing,
        "requirements": list(REQUIREMENTS),
        "physical_execution_proved": False,
    }
