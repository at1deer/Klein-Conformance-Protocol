# First Contact physical experiment record

This file is on `development/first-contact`. It does not change the sealed
1.0.0a3 candidate. The rehearsal manifests in `examples/first_contact/` stay
`result=not_run`. `py -3.12 -m klein.first_contact.verify examples/first_contact`
still checks those blanks.

Schema: `klein.first-contact.physical.v1` in `schemas/first_contact_physical.schema.json`.

The criterion is a separate object, `klein.first-contact.criterion.v1`.
The record evaluates that declaration against the observations it actually
contains. It does not invent a pulse count.

Statuses:

- `not_run`
- `run_started`
- `run_interrupted`
- `observations_collected`
- `observations_incomplete`
- `criterion_satisfied`
- `criterion_not_satisfied`
- `inconclusive`

A record binds apparatus identity, session identity, instrument identity,
observation method, local timestamps, sequence counters, raw file names,
calibration when the method is a low-voltage instrument, declared faults,
missing observations, operator interventions, orientation observations,
and recovery attempts.

`source` is `human` or `instrument`. Manual notes and video annotations are
human. A low-voltage reading is an instrument observation. One cannot be
relabeled as the other.

`internally_consistent` means the record matches these rules.
`verified_physical_execution` stays false. `physical_execution_proved` stays
false. `hardware_attested` stays false. Naming an ESP32-C6 or a Teensy does
not open a port, flash a board, or attest the hardware.

Klein Studio serves the commissioning workspace at `/first-contact` on
loopback. The operator initiates a session, records the initial side,
records tips, imports observation JSON, marks a gap, and records a
corrective operation. The page shows the pulse lane, the orientation lane,
disagreements, unknown states, missing events, and whether a later recovery
reconciled them. Export writes the record. Synthetic records are labeled
synthetic. A field claim is still not verified physical execution.

No pour has been scored by this software.
