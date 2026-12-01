# Daybreak ledger

Worktree: `D:\Klein-Conformance-Protocol-kcp-platform`

Branch: `development/kcp-platform`

Starting commit: `1b9439c5ed60c9cf10d0b2361b19899583d64522`

Pull request: https://github.com/at1deer/Klein-Conformance-Protocol/pull/1

The Night Shift candidate, `main`, the published `v1.0.0a2` tag, and the research history are unchanged.

## DAY-001 — Required recovery tries another continuation under the same root

Status: COMPLETE WITH DECLARED SCOPE

Commit: `c727c4e40b8a9b3391927c4a922b3a53bfe4e6af`

Implementation:

- When recovery is required, the planner enumerates primary policies instead of keeping the first success under a root action.
- A belief with no policy is remembered. A belief with a policy is not treated as having only that policy, because a later continuation can change the examiner's transcript.
- The first policy that preserves merged recovery, protection, and a required relapse is returned. If every enumerated primary success fails those checks, that success is kept and is not called infeasible.
- An expansion limit raises before the iterator finishes. That certificate is `resource_limit` with `search_complete` false. A finished iterator records `search_complete` true. Those are different outcomes.
- `infeasibility_independently_proved` stays false. `optimality` stays `feasible_not_optimal`.

Tests:

- `tests/test_global_policy_search.py` builds a witness whose only legal root is `enter`. `finish` reaches the goals and defeats the examiner. `mark` then `separate` preserves recovery. The planner returns the second continuation.
- The same file's oracle does not import the planner or the information-set helper. Twelve deterministic seeds vary faults, disclosed action traces, relapse, and reserve. The planner agrees with that oracle.
- An exhausted witness without a preserving continuation is `ambiguous`. The same witness with two expansions is `resource_limit`.
- Prior recovery-search tests and the full Python suite: 556 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- This is bounded enumeration, not a claim that every contract is tractable.
- The iterator stops when the expansion meter is exhausted. Completeness refers only to the continuations that meter finished.
- A belief-keyed absence cache does not store alternative successes. It also does not store which action trace reached the belief; the yielded policy tree still carries that trace.
- Exhaustive infeasibility is not certified.

Next action: DAY-002, certificate claims that an external checker can accept or reject without trusting the planner's status word.

## DAY-002 — Replay says which planning claims were established

Status: COMPLETE WITH DECLARED SCOPE

Commit: `de0f02ddca92dd5ff6f9827dffdbb99def329e49`

Implementation:

- Every replay now carries eight claims: primary feasibility, independent recovery, repeated recovery, resource accounting, protected distinctions, optimality, exhaustive infeasibility, and search completeness.
- Each claim is `established`, `rejected`, or `not_evaluated`, with a reason.
- A finished policy walk establishes primary feasibility. An ambiguous examiner transcript rejects independent recovery without hiding that the primary walk succeeded.
- Optimality stays `not_evaluated` because `feasible_not_optimal` is not an optimality proof.
- Exhaustive infeasibility stays `not_evaluated`. This certificate version has no losing-belief witness, and `infeasibility_independently_proved` remains false.
- A resource-limit certificate establishes that the bounded search stopped and does not evaluate feasibility.
- A required recovery whose relapse cannot be repeated is no longer allowed to wear the status `feasible`.

Tests:

- `tests/test_certificate_ledger.py` replays an honest ambiguous certificate, a separated recovery, a forged `feasible` status whose contract digest was recomputed, and an interrupted search.
- Examiner, transition, and global-search regressions passed.
- Full Python suite: 560 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- The ledger reports the checker's result. It does not add an independent proof that no policy exists.
- A new certificate field is not accepted as a claim unless the checker has a branch for it. There is no branch that turns a digest match into validity.

Next action: DAY-003, make the Rust verifier consume the same portable artifacts and reject the same forged certificates.

## DAY-003 — Rust replays a certificate instead of trusting its status word

Status: COMPLETE WITH DECLARED SCOPE

Commit: `12a1e8ea0aff7b9033938affa43bd6f8efb5e907`

Implementation:

- `verifiers/rust/src/certificate.rs` reconstructs reachable beliefs from the contract and the supplied policy. It checks the initial belief, action availability, observation branches, goals, deadlines, resource reserves, protected distinctions, merged examiner transcripts, first recovery, and relapsed recovery. It does not read planner memory and it does not call Python.
- A producer's `search_complete`, expansion count, or resource-limit status is copied into `reported_search` with `independently_witnessed: false`. The `search_completeness` claim stays `not_evaluated`. Feasibility is established only by the replay. Optimality and exhaustive infeasibility stay unevaluated. There is still no losing-belief witness, and `infeasibility_independently_proved` stays false.
- The Rust CLI now accepts the documents themselves: `verify-certificate`, `verify-binding`, and `verify-execution`. Strict JSON parsing rejects a repeated object key before replay. An unsupported schema or a physical-execution claim is refused.
- The same artifacts are submitted to both implementations. Forged statuses, missing branches, unknown actions, false reserves, a hidden protection failure, omitted relapse cases, a lied search-completion flag, duplicate keys, an unknown schema, and a non-zip archive are rejected. Eight seeded false reserves are rejected. Where both sides agree, the pinned cases also name the reason that the replay actually supports.

Tests:

- `tests/test_certificate_parity.py`
- `tests/test_certificate_ledger.py`
- `cargo test --locked` from `verifiers/rust`: 13 library tests and 13 cross-language tests.
- Full Python suite: 565 passed, 3 historical skips, on Windows/Python 3.12.

Limitations:

- The historical `.kcprun` verifier still checks archive structure, digests, and trust policy. It does not run this policy replay, because that older bundle is not a transition certificate.
- A lied expansion count does not become a proof, and it also does not by itself fail the replay. The checker did not witness the search, so it cannot know the true count.
- Exhaustive infeasibility is not certified.
- This is not a claim that every contract is tractable, or that the two verifiers agree on schemas neither one implements.

Next action: DAY-004, one versioned execution package whose records are bound to the same execution rather than merely cited as files.

## DAY-004 — One package binds records to the same execution

Status: COMPLETE WITH DECLARED SCOPE

Commit: `9b50a4acafe28704cabc971ca78cceb88236af49`

Implementation:

- `klein.execution.package.v1` is a new `.kcpp` archive. It can carry the contract, certificate, implementation, executable, journal, evidence, project, capabilities, observations, HAIL note, examiner journal, recovery receipt, timestamp file, attestation file, and raw log.
- Verification checks member digests, then the semantic links: the certificate names this contract, the executable and evidence bind this journal, and the journal, evidence, HAIL note, and recovery receipt share one session id. A file that is present without that identity is rejected. Two files existing is not enough.
- Each claim is `established`, `rejected`, or `not_evaluated`. Certificate replay claims are reported separately. Search completeness stays unevaluated.
- A trust policy packed inside the archive does not authorize it. `authorized` stays false. `physical_execution_proved` stays false. A carried attestation that sets `hardware_root` is rejected rather than promoted.
- `.kcpb` and `.kcprun` are refused by this verifier. Their existing verifiers are unchanged. `klein export-package` writes the new archive, and `klein verify` on a `.kcpp` file uses it.

Tests:

- `tests/test_execution_package.py`
- Existing `.kcpb` bundle tests still pass.

Limitations:

- The Rust verifier does not implement this package. A `.kcpp` file is not a `.kcprun`, so the Rust bundle command rejects the extension instead of accepting it.
- Packed timestamp and attestation files are classified, not validated. Trusted time and hardware attestation remain later work.
- A raw log is carried and is not treated as an observation.
- Absent optional records are `not_evaluated`. That is not a claim that the execution had no examiner, no HAIL stream, or no device log.

Next action: DAY-005, a backend developer kit and an independent backend that does not import the Klein simulator.

## DAY-005 — A backend can be written from the public template

Status: COMPLETE WITH DECLARED SCOPE

Commit: `0ccf12f7e601617af43c52774b70ddf7497a7445`

Implementation:

- `examples/sdk/kcp_backend.py` speaks KCP wire v1 and applies declared edges itself. It imports only the Python standard library.
- `schemas/kcp-wire-v1.schema.json` lists the message types. `examples/sdk/README.md` is the developer guide. `examples/sdk/diagnose.py` counts a journal and does not treat a modeled observation as a measurement.
- The conformance host runs the template as a subprocess. On the separated recovery contract it reaches the same examiner symbol as the in-process reference. An uncertain first acknowledgment does not complete. A repeated `exec_id` returns the stored acknowledgment and does not apply the second action. Version 2, a duplicate JSON key, and a hello that does not offer `kcp.wire.v1` are rejected.
- The existing Rust `serve-backend` command remains the Rust interoperability example. The guide points at it. It does not call this template.

Tests:

- `tests/test_sdk_backend.py`
- `tests/test_backend_interoperability.py` still passes for the in-process, Python agent, and Rust backends.

Limitations:

- Negotiation is the stdio hello and capabilities exchange. There is no network discovery service.
- The template qualifies on the declared finite contract used by the conformance host. It is not a second implementation of every Klein profile.
- Scenario fault flags withhold an acknowledgment, mark one result uncertain, or omit one observation. They are not physical faults.
- A clean-room project outside this repository is DAY-006.

Next action: DAY-006, run the public interfaces from an empty directory and a clean installation.

## DAY-006 — An outside project can execute its own correction

Status: COMPLETE

Commit: `f6d8a60acb8284e04ecca238f9f3f37963b10d99`

Implementation:

- `klein init` writes `implementation.json` and `contract_id`. `klein simulate --uncertain-once` ends `unknown`. The backend template is installed at `klein/sdk/kcp_backend.py`.
- `klein run --backend-command` keeps one external process open. `--recover` executes the certified examiner policy on that process. `--disturb` sends the declared relapse and executes the second correction. The device accepts `disturb` only when the scenario sets `allow_disturbance`.
- Examiner journal payloads carry the primary session id. The run writes `recovery_receipt.json` with the consumed recovery resources and the execution receipts.
- A clean virtual environment, with `PYTHONPATH` unset, installed the working tree (local wheel `klein_protocol-1.0.0a3`, sha256 `9badf16d8352548c8dca36105803d4e42b1d81932ec8892ddcc6a208a8f0cbd8`, not a published artifact). In `%TEMP%\kcp-day006-ext-lab` the exercise authored a parcel-latch contract, copied the installed template to `latch_backend.py`, planned, verified, compiled, executed through that backend, disturbed `freed` back to `seated`, executed `free` a second time, exported `latch.kcpp`, and verified it in a separate process.
- That package established archive, member digests, contract/certificate link, certificate replay, implementation binding, execution, session identity, examiner record, and recovery link. Recovery consumed 2 and both `free` receipts were present. `authorized` stayed false and `physical_execution_proved` stayed false.

Tests:

- `tests/test_external_latch.py`
- `tests/test_sdk_backend.py`
- `tests/test_public_cli_exercise.py`
- `tests/test_execution_package.py`
- `tests/test_examiner_runtime.py`
- Clean environment `%TEMP%\kcp-day006-ext-venv`. Earlier built-in recovery lab: `%TEMP%\kcp-day006-venv` and `%TEMP%\kcp-day006-lab`.

Counterexample:

- A `disturb` message is an error, and the state does not change, when `allow_disturbance` is not true.

Limitations:

- Capability, HAIL, observation-file, timestamp, attestation, and raw-log records were absent and `not_evaluated`.
- The disturbance is the contract's declared relapse map. It is not a physical disturbance, and the observations stayed `modeled`.
- The clean install was a local virtual environment, not a published wheel.
- Rust still cannot open a `.kcpp` package. That is DAY-004R.

Next action: DAY-004R, independent Rust verification of `.kcpp` packages.

## DAY-004R — Rust verifies a portable execution package

Status: COMPLETE

Commit: `424219e56e046ea475fec3c2909cb098aee4e6ab`

Implementation:

- `klein-verifier-rs verify-package` opens a `.kcpp` archive under the same size, member, compression, and path limits as the Python package reader. It checks the manifest digests, fills the documented model defaults, and then replays the certificate and the execution binding.
- Examiner journals and recovery receipts are accepted only when they name the evidence session. A trust anchor packed in the archive is rejected and does not authorize the package. An external trust policy is read when one is supplied, and it cannot authorize a package that has no signed manifest.
- Timestamp and attestation members stay `not_evaluated`, including when they do not claim physical execution. A member that sets `hardware_root` or `physical_execution_proved` true is rejected. It is not verified evidence.
- `.kcprun` and `.kcpb` are refused by this command. `verify-bundle` still requires `.kcprun` and does not read a `.kcpp` file.
- A hostile JSON member or journal line is a rejected claim in Python as well, instead of an uncaught parser exception.

Tests:

- `tests/test_package_parity.py` compares Python and Rust on a package whose contract and implementation omit default fields, on a journal whose bytes do not match the manifest, on a replaced session id, on an evidence file whose journal hash was changed, on a timestamp and attestation that claim physical authority, on a duplicate JSON key, and on a packed trust anchor.
- The same test gives Rust an external trust policy and checks that `authorized` stays false and that timestamp and attestation stay `not_evaluated`.
- `cargo test --locked --offline --manifest-path verifiers/rust/Cargo.toml`: 13 library tests and 13 cross-language fixture tests passed.

Counterexample:

- A `.kcpp` renamed to `.kcprun` is rejected as a historical format. A `.kcpp` passed to `verify-bundle` fails with `RUN_BUNDLE_UNSUPPORTED_FORMAT`.

Limitations:

- Rust fills the defaults the planner's model dump includes. It does not reimplement every pydantic constraint, so a document Python rejects for a constraint that is not part of the canonical dump can still reach replay.
- An external trust policy cannot authorize a `.kcpp` package because the package has no signed manifest. Authorization stays false.
- Timestamp and attestation files are not validated as trusted time or hardware attestation.

Next action: DAY-007, visual substrate engineering in Studio.

## DAY-007 — Visual substrate engineering

Status: COMPLETE

Commit: `56a031c485fcaf71bd7d5adf457d9649bf7df9c0`

Implementation:

- Studio draws the contract as a graph. A DMF profile is drawn as electrodes and a mechanical profile as modules. The view can be switched without changing the contract.
- A state can be selected and dragged. The inspector shows that state's observations, tags, and outgoing actions. Positions belong to the view. They are not written into the contract and they are not measurements.
- Zoom is 50% to 250%. Budget edits and edge removals are sent to `/api/v1/validate` and kept only when the contract still validates. A rejected edit is restored.
- The page states that hardware actuation is not enabled. A hardware realization is still refused.

Tests:

- `tests/test_platform_surfaces.py` checks the canvas, the validation endpoint, a rejected contract, and the existing hardware refusal.
- The workspace was opened at `http://127.0.0.1:8772/`. The DMF example rendered five electrodes, the selected electrode showed only its disclosed observations, zoom displayed 125%, a budget increase was kept, and a negative budget was rejected and restored.

Limitations:

- Dragging updates the view. It does not create or delete a transition.
- The editor does not import geometry. A later ticket owns scientific-model ingestion.
- Studio simulation still does not execute the examiner correction. That workspace is DAY-008.

Next action: DAY-008, execution timeline and examiner workspace.

## DAY-008 — Execution timeline and examiner workspace

Status: COMPLETE

Commit: `68fc0ca88e85b6c0a7cdc76818b2e1c4d0c23798`

Implementation:

- After a simulation, Studio lists the controller timeline and a separate examiner view. The examiner view shows the disclosed examiner observation and its quality. It does not show the hidden state.
- The operator can execute the certified correction and, separately, inject the declared relapse and correct again. The result reports the recovery resources consumed and the resources that were depleted.
- An imported evidence file is rendered in those two views. The import does not execute the file again.
- Observations stay labeled with the quality the backend reported. The recovery-corrected example consumed 2 recovery units, reported that reserve depleted, and kept `physical_execution_proved` false.

Tests:

- `tests/test_platform_surfaces.py`
- `tests/test_external_latch.py`
- The workspace at `http://127.0.0.1:8773/` loaded the recovery example and rendered `mark_l` / `arrived_l` on the controller timeline and `side_l` on the examiner view. The correction executed and consumed 2.

Limitations:

- The session is closed when the result is shown, so a later emergency stop has no live device to reach.
- Imported evidence is not rechecked against a contract in the browser. The package verifier remains the checker.
- The disturbance is the declared relapse, not a physical event.

Next action: DAY-009, an installable Windows application that opens Studio without a terminal.

## DAY-009 — Installable Windows application

Status: COMPLETE

Commit: `98241ef8cf97127d070aacf968e4ab18cdba5d58` completes `d34dd34ddf8583060a73bcc9dd69aad18f3bfe6f`

Implementation:

- Inno Setup 7.1.1 is installed for the user. `ISCC.exe` is at `%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe`.
- `packaging/windows/build.ps1` stages the official Python 3.12.10 embeddable runtime, installs the Klein wheel and the crypto libraries into it, and adds the release Rust verifier, the SDK, and the examples. The embedded `python.exe` is a real interpreter, so the backend subprocess is not a frozen executable calling itself.
- A frozen executable, if one is used later, looks for a sibling `klein-backend` and does not call `sys.executable -m`.
- The installer creates Start menu shortcuts, an optional desktop shortcut, and `%LOCALAPPDATA%\Klein\projects`. That projects directory is marked `uninsneveruninstall`.
- The built setup was installed to a temporary directory, used with `PYTHONPATH` unset, planned a contract, ran the SDK backend as a subprocess, and served Studio on loopback. Uninstall removed the application and left the project file in place.

Licenses checked, none purchased: Klein MIT, Python PSF, pydantic and networkx and packaging MIT or BSD as published by those projects, cryptography Apache-2.0, rfc3161ng MIT, the Rust crates MIT or Apache-2.0, and Inno Setup's free license. The installer binary, payload, and download cache are not committed.

Tests:

- `tests/test_agent_command.py`
- Installed application at `%TEMP%\kcp-day009-app`, then removed.

Limitations:

- The installer is unsigned. Windows SmartScreen can warn.
- The script builds an amd64 installer. It does not build an arm64 installer.

Next action: DAY-010 is already complete. Continue at DAY-011.

## DAY-010 — Generalized substrate design search

Status: COMPLETE

Commit: `b83180c981856c1528c9d7f28b3cea0ff98d9a54` strengthens `affbb2242b43fa733afe79fa0602d8c6480d55d5`

Implementation:

- `search_contracts` plans each contract it is given and executes the first whose certificate says the primary plan and the repeated recovery are both feasible. It does not contain the recovery family.
- `run_design_loop` is now one caller of that search. It still supplies the four recovery variants, and it still requires the first of those variants not to be feasible.
- A search given the conventional probe and then the separated recovery contract skips the probe, because its repeated recovery is `not_applicable`, and executes `recovery-separated`.

Tests:

- `tests/test_platform_surfaces.py`

Limitations:

- Feasible repeated recovery is the selection rule. It is not an optimality proof.
- The edits are the declared budget increase and protected-pair distinction. The search does not invent new actions or geometry.

Strengthened in `b83180c981856c1528c9d7f28b3cea0ff98d9a54`:

- `generate_design` starts from the supplied contract and applies those admissible edits. A deficient recovery contract, with shared examiner observations and one recovery unit, is rejected. A later edit is accepted only after the certificate says repeated recovery is feasible.
- The accepted edits are reported. The generator does not contain the separated recovery contract.
- Studio's Search edits button and the MCP `generate_design` tool call the same generator.

Tests:

- `tests/test_design_generation.py`
- `tests/test_platform_surfaces.py`

Next action: DAY-011, the AI designer SDK and MCP.

## DAY-011 — AI designer SDK and MCP

Status: COMPLETE

Commit: `c2548ddcfd1e7bba0a743013ea08de5bbac3525c`

Implementation:

- `specs/ai/design-api.v1.md` names `klein.design.api.v1`. The MCP tools are `list_profiles`, `plan_contract`, `revise_recovery`, and `generate_design`.
- `generate_design` uses the admissible-edit search. It does not name a winning arrangement.
- `arm_hardware` and `energize` are not tools.

Tests:

- `tests/test_platform_surfaces.py` calls `generate_design` and checks that actuation is absent.

Limitations:

- The server does not call an external language model. A caller can use the tools. The protocol does not depend on one commercial model.

Next action: DAY-012, geometry and external-model ingestion.

## DAY-012 — Geometry and external-model ingestion

Status: COMPLETE

Commit: `4c63c923a1c95898b0e1a3232c66aaba496ae3be`

Implementation:

- `klein.ingest.fsm` turns a CSV or JSON transition table into a planning contract. The notes say the table is not a measurement and does not determine physical dynamics.
- `examples/ingest/latch.csv` and `examples/ingest/latch.fsm.json` are the working example.
- Studio accepts the same CSV at `/api/v1/import-table`.

Tests:

- `tests/test_fsm_import.py` plans both files and imports the CSV through Studio.

Limitations:

- The importer does not read CAD, meshes, or SVG geometry. A drawing is not treated as a dynamic model.

Next action: DAY-013, Rust ML-DSA interoperability.

## DAY-013 — Rust ML-DSA interoperability

Status: COMPLETE

Commit: `1972ec398707e60993bf0613bad7500c359552b3`

Implementation:

- `klein-verifier-rs verify-mldsa` checks an ML-DSA-44 signature with `fips204` 0.5.0. A bad signature stays a failure. No other algorithm is tried.
- A Python `cryptography` signature over canonical JSON verifies in Rust. A changed message does not.

Tests:

- `tests/test_rust_mldsa.py`
- `cargo test --locked --offline --manifest-path verifiers/rust/Cargo.toml`: 14 library tests and 13 cross-language fixture tests passed.

Limitations:

- The command verifies a raw message file. It does not select a key from a trust policy.

Next action: DAY-014, RFC 3161 verification.

## DAY-014 — RFC 3161 verification

Status: COMPLETE

Commit: `c1668cd8894c2bc78b6468313e34022717f2477a`

Implementation:

- RSA PKCS#1 v1.5 SHA-256 tokens continue to verify through `rfc3161ng` 2.1.3.
- A token that carries the ECDSA-with-SHA256 algorithm identifier is rejected with `rfc3161_ecdsa_not_in_profile`. The maintained library does not verify that algorithm, so the profile is not widened.

Tests:

- `tests/test_assurance_boundary.py`
- `tests/test_rfc3161.py` remained green in the full suite.

Limitations:

- ECDSA timestamps are identified and refused. They are not verified.

Next action: DAY-015, hardware-attestation verification.

## DAY-015 — Hardware-attestation verification

Status: COMPLETE

Commit: `c1668cd8894c2bc78b6468313e34022717f2477a`

Implementation:

- `register_attestation_verifier` accepts an additional statement kind.
- The result always has `hardware_root` false and `physical_execution_proved` false, including when the registered function tries to set a hardware root.
- A statement whose kind is `hardware_root` is still rejected. No verifier is configured for it.

Tests:

- `tests/test_assurance_boundary.py`

Limitations:

- There is no TPM, SPDM, or measured-boot verifier. The boundary is extensible. It does not create a hardware root.

Next action: DAY-016, hardware commissioning infrastructure.

## DAY-016 — Hardware commissioning infrastructure

Status: COMPLETE

Commit: `ec3f1275e8692c775cb8d47702a12e995944b877`

Implementation:

- `firmware/first_contact/emulator_main.c` is a host program. It reports a software pulse count and `physical_execution_proved` false. It has no pin map and does not open a port.
- `docs/FIRST_CONTACT.md` records the provisional Teensy and ESP32-C6 identities as unconfirmed.
- `assess_commissioning` is unchanged: an emulator session can be admitted, and `hardware_session_allowed` and `energize` stay false.

Blocker for compilation:

- `winget install --id LLVM.LLVM --exact --source winget --scope user` failed with "No applicable installer found." The published installer is an MSI, which requires administrator approval. No compiler was installed and the emulator was not compiled. No device was flashed.

Tests:

- Existing commissioning tests in the full suite. The new C file was not compiled.

Limitations:

- Board-specific firmware is not written until the boards are identified.
- The host emulator source is present and has not been compiled on this machine.

Next action: DAY-017, the Grand Demonstration.

## DAY-017 — Grand Demonstration

Status: COMPLETE

Commit: `a1ea9f39fe44b5c3bcdb37f093ccae06ff964c54`

Implementation:

- `grand_demonstration` starts from `recovery_contract(separate=False, reserve=1)`, generates admissible edits, and keeps the first contract whose certificate says repeated recovery is feasible.
- It executes that contract through `kcp_backend.py` as a separate process, with the certified correction and the declared relapse, then exports and verifies a `.kcpp` package.
- The report says `simulation` true, `authorized` false, and `physical_execution_proved` false.

Tests:

- `tests/test_grand_demonstration.py`

Limitations:

- This is a simulation. It is not a physical experiment.
- The Rust package check runs when `verifiers/rust/target/release/klein-verifier-rs.exe` is already built. The test run found that binary and required its verdict to agree.

Next action: DAY-018, full adversarial qualification.

## DAY-018 — Full adversarial qualification

Status: COMPLETE

Commit: recorded with the ledger commit. The suite ran on `a1ea9f39fe44b5c3bcdb37f093ccae06ff964c54`.

Commands and results:

- `py -3.12 -m pytest -q --tb=line` with `PYTHONPATH=src`: 594 passed, 3 skipped, 42.72s. The skips are `test_full_positive_vectors`, `test_full_negative_vectors`, and `test_conformance_summary`, which stay skipped unless `--full-conformance` is set.
- `cargo test --locked --offline --manifest-path verifiers/rust/Cargo.toml`: 14 library tests and 13 cross-language fixture tests passed.
- `py -3.12 -m ruff check` on the paths in `.github/workflows/ci.yml`: passed.
- `ruff check src tests` reports existing findings in files outside that CI command, including `src/klein/common/errors.py`. Those findings were not introduced by this queue and were not changed.
- Full `mypy src/klein` was not green before this work and was not used as a new gate.

Limitations:

- GitHub Actions run `46736807177` failed the Linux pytest jobs on Windows-only interpreter and cargo paths. Run `46737745423` then failed because the ML-DSA test looked for `klein-verifier-rs.exe` on Linux. The test now uses the platform binary and builds it only when `KLEIN_BUILD_VERIFIER=1`.
- GitHub Actions run `46739254647` completed with success: https://github.com/at1deer/Klein-Conformance-Protocol/actions/runs/46739254647
- The three conformance skips are the historical full-suite gates.

Next action: DAY-019, the release candidate.

## DAY-019 — Final release candidate

Status: COMPLETE

Commit: `cc671c0ccf4003de4dcfef46e9a9370c9403ec5d`

Implementation:

- `docs/RELEASE_1.0.0a3.md` describes the candidate, the build, and the Windows installer. It does not replace `RELEASE_NOTES.md` or move `v1.0.0a2`.
- A setup built from the committed tree was installed with `PYTHONPATH` unset. The installed tree imported the design generator, the table importer, and the grand demonstration, and the packaged Rust verifier accepted `verify-mldsa`. Uninstall left `%LOCALAPPDATA%\Klein\projects\preserved.txt` in place.
- The local setup SHA-256 is `537eb28f465604fbf2b2e6be59b77db3e6ea18c948a60d2f1dfabed84cfc5a25`. The binary is not in git.
- Pull request #1 is updated and left open. It is not merged.

Limitations:

- The author decides merge and publication. No tag was created.
- The installer is unsigned.
- Bytecode created by the embedded interpreter can remain after uninstall. The installed files and the application directory's tracked payload are removed.
- The First Contact emulator source is not compiled, because the LLVM installer requires administrator approval.
- The checksums in `docs/A3_CANDIDATE_CHECKSUMS.txt` still describe archives built from `970d6e7`. They are not the checksums of this commit.

Next action: author review. Do not merge to main and do not publish a release until that review.
