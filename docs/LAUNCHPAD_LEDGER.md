# Launchpad ledger

Daybreak is closed at `af7c5f6621c5d52d8d073402568f4fe36256c309`.
This ledger qualifies that platform for publication and prepares the first
physical experiment. It does not open another research campaign.

## LP-001 — Signed portable execution packages

Status: COMPLETE

Commit: `95f3c9cf0d48088daa933a213b4b36acb289ab57`

Implementation:

- `signature.json` is `klein.execution.package.signature.v1`. It signs the canonical package manifest, which already binds every packed record by digest.
- `sign_package` can sign with Ed25519 or ML-DSA-44. Python verifies through `cryptography`. Rust verifies Ed25519 through `ed25519-dalek` and ML-DSA-44 through `fips204`. A rejected algorithm is not tried as another algorithm.
- An external trust policy authorizes the package only when the signature verifies, the key is trusted and unrevoked, the policy is an independent authority, and the policy's required stages passed. `ok` remains structural consistency. `authorized` is separate.
- An unsigned package still verifies. A packed trust anchor still cannot authorize it. `.kcpb` and `.kcprun` stay on their own verifiers.

Tests:

- `tests/test_package_signature.py` covers manifest substitution, member substitution, an unauthorized signer, a revoked key, an algorithm downgrade, and an invalid signature. Python and Rust agree.
- `tests/test_package_parity.py` and `tests/test_execution_package.py` still pass.

Limitations:

- The signature binds the manifest content. It does not bind the archive container's compression bytes.
- Authorization requires the caller to supply the trust policy. The package does not carry one.

Next action: LP-002, release qualification.

## LP-002 — Release qualification

Status: COMPLETE

Qualified source: `a2c753c1e8d958817f515d697f8b19a7dd109ed6`

Tests on that commit, with `PYTHONPATH=src` and Python 3.12.10:

- `py -3.12 -m pytest -q --tb=line --full-conformance`: 598 passed, 5 skipped, 44.58s. The five skips are the historical smoke vectors, which stay skipped while the full positive, negative, and summary gates run.
- `cargo test --locked --offline`: 14 library tests and 13 cross-language tests passed.

Artifacts, built by `packaging/release/assemble.ps1` from that clean commit into `dist/release/`:

- `klein_protocol-1.0.0a3-py3-none-any.whl`
- `klein_protocol-1.0.0a3.tar.gz`
- `KleinStudio-1.0.0a3-setup.exe` (not code-signed)
- `klein-verifier-rs.exe`
- `kcp-sdk-examples-1.0.0a3.zip`
- `kcp-conformance-kit-1.0.0a3.zip`
- `dependency-inventory.txt`
- `SHA256SUMS.txt`

Checksums: `docs/RELEASE_1.0.0a3_CHECKSUMS.txt`.
`docs/A3_CANDIDATE_CHECKSUMS.txt` is superseded. Those older values described commit `970d6e7`.
Dependency pins: `docs/RELEASE_1.0.0a3_DEPENDENCIES.md`.
Rust inputs are pinned by `verifiers/rust/Cargo.lock`. The installer runtime is official CPython 3.12.10 embeddable, SHA-256 `4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3`.

Installed-software checks, both outside this repository and with `PYTHONPATH` unset:

- The wheel, with the crypto extra, ran `klein demo` and printed `physical_execution_proved=false`.
- The unsigned installer was installed to a temporary directory, ran the same demonstration from its embedded interpreter, and was uninstalled.

A second demonstration into a directory that already holds an execution journal is refused. The journal is not truncated. That refusal is commit `a2c753c`.

Limitations:

- The installer is not code-signed.
- Python dependency ranges are pinned by the recorded resolution, not by a lockfile inside the wheel.
- These artifacts are a qualification candidate. They are not a published release.

Next action: LP-003, First Contact host emulator.

## LP-003 — First Contact host emulator

Status: COMPLETE

`firmware/first_contact/emulator_main.c` is a host emulator. It is not firmware for a confirmed board and it does not open a port.

- A pulse argument must be a non-negative decimal. Trailing characters and overflow are rejected. `12` is accepted.
- Given a scenario file, the process negotiates `kcp.wire.v1`, reports capabilities and topology, keeps a session id, acknowledges operations, and deduplicates `exec_id`.
- It models orientation as `left`, `right`, or `unknown`. A pulse flips a known bucket. A pulse from `unknown` counts a missed pulse and does not invent a side. `sight` is an independent modeled observation that can restore a side. `recover` is a modeled recovery operation.
- Closing stdin on a partial line exits 3, leaves the session file unmoved, and appends `! interrupted` to the raw event log (`SCENARIO.events.jsonl`). A later process with the same scenario resumes that session id and does not apply a repeated `exec_id` again.
- Observations are `quality: modeled` and carry `label: emulator`. `physical_execution_proved` stays false.

Compiled with MSVC `/std:c11 /W4 /WX` and, under WSL, GCC `-std=c11 -Wall -Wextra -Wpedantic -Werror`. `tests/test_first_contact_emulator.py` drives the binary through `RuntimeSession`.

Limitations:

- The orientation model follows the supplied contract. It is not a measurement of the physical bucket.
- No board pin map is included.

Next action: LP-004, embedded reference implementation.

## LP-004 — Embedded reference implementation

Status: COMPLETE as a host-compiled reference. No board was flashed.

`firmware/reference/` is the portable core:

- `device.c` handles negotiation, capabilities, session identity, acknowledgments, observation sequence, `exec_id` deduplication, and fault counts.
- Profiles are `klein.profile.led.v1` and `klein.profile.dry-contact.v1`. Neither declares high voltage.
- `pins.h` keeps `kcp_pin_led` and `kcp_pin_dry_contact` unassigned. No GPIO number is recorded.
- `board_main.c` compiles and exits without opening a port. `host_main.c` is the process the tests spawn.

`tests/test_reference_firmware.py` drives the host build through `RuntimeSession` for the LED and dry-contact profiles, then checks duplicate execution identity, a rejected unknown operation, and the unconfirmed board image.

Compiled with MSVC `/std:c11 /W4 /WX` and WSL GCC `-std=c11 -Wall -Wextra -Wpedantic -Werror`. `idf.py`, `arduino-cli`, PlatformIO, and `ufbt` are not on this machine. No board toolchain was installed, because the boards are not identified and no image is allowed to be flashed.

Limitations:

- The host build injects LED and contact events in software. It is not a measurement from a pin.
- ESP32-C6 and Teensy images are not compiled.

Next action: LP-005, First Contact experimental apparatus.

## LP-005 — First Contact experimental apparatus

Status: PREPARED. The pour has not been run. No result is recorded.

The mechanism is `tipping-bucket`. The pulse instrument is `dry-contact`. The orientation instrument is `independent-orientation`. The controller is `kcp-controller`. Those roles are distinct.

- Planning rehearsal: `src/klein/first_contact/apparatus.py`
- Import format: `schemas/first_contact_import.schema.json` and `src/klein/first_contact/importer.py`
- Blank manifests: `examples/first_contact/fc-1.jsonl` through `fc-5.jsonl`
- Attended procedure: `docs/FIRST_CONTACT_COMMISSIONING.md`
- Check: `py -3.12 -m klein.first_contact.verify examples/first_contact`

The five blanks correspond to a disconnected controller, separate pulse and orientation records, a missed observation, an independent look, and a controller gap. `result` stays `not_run`. `physical_execution_proved` stays false. A file that claims a result is rejected.

The pour is gravity-fed from a raised container through a manual clip. No mains pump and no mains voltage. No board is flashed.

Next action: LP-006, release handoff.

## LP-006 — Release handoff

Status: SUPERSEDED by Ignition. The handoff written here named
`8a61a50abfdbbdc87660b67ac0fb09a023221f35`. That commit failed CI.
The sealed source is `5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5`.
See `docs/IGNITION_LEDGER.md`.

Artifact source named at the time: `8a61a50abfdbbdc87660b67ac0fb09a023221f35`

Handoff: `docs/RELEASE_1.0.0a3_HANDOFF.md`

Checksums: `docs/RELEASE_1.0.0a3_CHECKSUMS.txt`

Full conformance on that source: 606 passed, 5 skipped. The skips are the smoke vectors. The wheel and the unsigned installer ran `klein demo` outside the repository and reported `physical_execution_proved=false`.

The publication commands are written in the handoff and were not executed. `v1.0.0a2` was not moved.

Launchpad stops here. The author decides whether to merge pull request 1 and whether to publish.
