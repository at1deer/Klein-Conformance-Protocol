# Ignition ledger

Launchpad stopped at a handoff that named
`8a61a50abfdbbdc87660b67ac0fb09a023221f35`. That commit failed CI.
Ignition repairs the gate, seals the candidate, and then prepares First
Contact on a separate branch. It does not merge and it does not publish.

## IGN-001 — Repair the failed release CI

Status: COMPLETE

Repair commit: `5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5`

Failed run:
https://github.com/at1deer/Klein-Conformance-Protocol/actions/runs/46753763524

Every failed job in that run stopped in
`tests/test_first_contact_emulator.py::test_reconnection_reconciles_a_pulse_and_interruption_is_exported`
with `ValueError: I/O operation on closed file`. The test closed subprocess
stdin and then called `communicate()`. It now passes the incomplete line as
`communicate(input='{"v":1', timeout=5)`. The partial message still ends at
EOF. The emulator still reports the interruption and writes `! interrupted`.

Passing run:
https://github.com/at1deer/Klein-Conformance-Protocol/actions/runs/46763554274

Conclusion: success. Head: `5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5`.
22 jobs passed, including Validate Examples, Conformance Suite, and Build
Package, which the failed run had skipped.

Local `py -3.12 -m pytest -q --tb=line --full-conformance` on this tree:
606 passed, 5 skipped, 46.37s.

## IGN-002 — Seal the release

Status: SEALED. Not merged. Not tagged. Not published.

Artifact source: `5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5`

The publication tag, when the author creates it, uses
`--target 5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5`.
It does not target `main` and it does not target the handoff commit.

Handoff commit: `bb290404f62d78cb89be718442625395170ae112`

Handoff: `docs/RELEASE_1.0.0a3_HANDOFF.md`

Checksums: `docs/RELEASE_1.0.0a3_CHECKSUMS.txt`

Dossier: `docs/RELEASE_1.0.0a3_DOSSIER.md`

Announcement: `docs/RELEASE_1.0.0a3_ANNOUNCEMENT.md`

`dist/release/SHA256SUMS.txt` is
`ff16181a7f05b22cb0374b13a6fac537513ccbb8b1020c66d8cc6996bac4caa9`.
The prepared `gh release create` command attaches that manifest and
`dependency-inventory.txt` with the other assets. It was not executed.
PyPI upload was not executed.

Outside the repository, the wheel and the unsigned installer each printed
`physical_execution_proved=false`.

Next action: IGN-003 on `development/first-contact`, without changing the
artifact source.

## IGN-003 — Physical experiment records

Status: COMPLETE on `development/first-contact`. The sealed release branch
does not contain this work.

Commit: `0ae4d92d0491492c26d58888a39df0e704ba836b`

`klein.first-contact.physical.v1` is separate from the rehearsal importer.
`examples/first_contact/` still verifies as `not_run`.

The record status is one of: not run, run started, run interrupted,
observations collected, observations incomplete, criterion satisfied,
criterion not satisfied, inconclusive. The criterion is declared on its own
and evaluated from the observations supplied with the record.

Human observations and instrument observations keep different `source`
values. Manual notes and video annotations are human. A low-voltage reading
is an instrument observation. `internally_consistent` is not
`verified_physical_execution`. Both `physical_execution_proved` and
`hardware_attested` stay false. Naming an ESP32-C6 or a Teensy does not
open a port or flash a board.

Tests use records labeled `synthetic: true`.

## IGN-004 — First Contact laboratory

Status: COMPLETE on `development/first-contact`.

Klein Studio serves `/first-contact` on loopback. The operator can initiate
a session, record the initial side, record a tip, import observation JSON,
mark a gap, and record a corrective operation. The page shows the pulse
lane, the orientation lane, disagreements, unknown states, missing events,
and whether a later recovery reconciled them without erasing the earlier
disagreement. Export writes the physical experiment record.

No pour was scored. No port was opened. No board was flashed.

