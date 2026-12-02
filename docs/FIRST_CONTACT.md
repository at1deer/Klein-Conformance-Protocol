# First Contact preparation

The available boards have not been identified exactly. One board is probably a
Teensy 3.0. Three boards are provisionally ESP32-C6. Those names are not
confirmed, so this repository does not contain pin maps, wiring, or
board-specific firmware.

`firmware/first_contact/emulator_main.c` is a host emulator. It speaks KCP
wire v1, models tipping-bucket orientation, and reports
`physical_execution_proved` false. A modeled orientation is not a measurement.
The process does not open a device port. A bare decimal argument is only a
pulse count: trailing characters and overflow are rejected.

Commissioning still admits only an `emulator:` target. `hardware_session_allowed`
and `energize` stay false. Do not flash the attached boards from this tree.
