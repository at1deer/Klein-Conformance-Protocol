"""Commissioning never arms a physical device."""

from __future__ import annotations

from klein.devices.commissioning import assess_commissioning


def test_an_attended_emulator_session_stays_a_software_session() -> None:
    decision = assess_commissioning(
        {
            "operator_present": True,
            "interlock_closed": True,
            "target": "emulator:lab",
            "high_voltage_requested": False,
        }
    )
    assert decision["emulator_session_allowed"] is True
    assert decision["hardware_session_allowed"] is False
    assert decision["energize"] is False
    assert decision["physical_validation"] == "outstanding"
    assert decision["physical_execution_proved"] is False


def test_serial_high_voltage_and_unattended_targets_are_refused() -> None:
    serial = assess_commissioning({"operator_present": True, "interlock_closed": True, "target": "serial:COM3"})
    voltage = assess_commissioning(
        {"operator_present": True, "interlock_closed": True, "target": "emulator:lab", "high_voltage_requested": True}
    )
    unattended = assess_commissioning({"operator_present": False, "interlock_closed": True, "target": "emulator:lab"})
    claimed = assess_commissioning(
        {
            "operator_present": True,
            "interlock_closed": True,
            "target": "emulator:lab",
            "physical_protocol_verified": True,
        }
    )
    assert serial["emulator_session_allowed"] is False
    assert voltage["energize"] is False
    assert unattended["missing"] == ["operator_present"]
    assert claimed["hardware_session_allowed"] is False
    assert "physical_protocol_not_enabled" in claimed["missing"]
