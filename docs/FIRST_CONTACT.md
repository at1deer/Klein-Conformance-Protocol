# First Contact preparation

The available boards have not been identified exactly. One board is probably a
Teensy 3.0. Three boards are provisionally ESP32-C6. Those names are not
confirmed, so this repository does not contain pin maps, wiring, or
board-specific firmware.

`firmware/first_contact/emulator_main.c` compiles as a host program. It counts
a software pulse and reports `physical_execution_proved` false. It does not
open a device port.

Commissioning still admits only an `emulator:` target. `hardware_session_allowed`
and `energize` stay false. Do not flash the attached boards from this tree.
