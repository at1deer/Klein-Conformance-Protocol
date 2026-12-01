# Night shift ledger

Worktree: `D:\Klein-Conformance-Protocol-kcp-platform`

Branch: `development/kcp-platform`

Starting commit: `79191c0485ff4ad15a4601defab5ea1c96be73fb`

Pull request: https://github.com/at1deer/Klein-Conformance-Protocol/pull/1

The research worktree, the published `v1.0.0a2` tag, and `main` are untouched.

## NIGHT-001 — The examiner must not inherit the controller's knowledge

Status: COMPLETE

Commit: `a62d460b3a9cecfcab63718db3efb1faa0fed8c4`

Implementation:

- Examiner recovery cases are information sets. A set contains every terminal world, across every primary history, that produces the same declared transcript.
- The default transcript is the examiner observation. Controller observations and primary action traces are included only when `examiner.disclosed_channels` names them.
- Corrected-stage protected distinctions use those same sets, so a pair split across primary branches is still unprotected when the examiner cannot tell the states apart.
- Repeated recovery rebuilds every relapsed world from the verified first-recovery policies and merges worlds the examiner still cannot separate. A certificate that lists only a favorable subset is rejected.
- `decide` selects a recovery action only from the supplied transcript. An observation that matches more than one case stays ambiguous.
- A certificate whose recovery is required can no longer be labeled feasible when the merged examiner view is ambiguous.

Tests:

- `tests/test_examiner_information.py` walks the policy with an explicit-trace oracle that does not call the information-set helper. It checks the adversarial shared observation, explicit action-trace disclosure, explicit controller-observation disclosure, required-recovery downgrade, split-case rejection, and a full relapse set.
- Transition, runtime, and platform regressions passed.
- Full Python suite after the repair: 492 passed, 7 skipped, on Windows/Python 3.12. The seven skips are the pre-existing conformance skips and the Rust verifier tests. Rust was not executed.

Findings:

- The previous planner solved each primary terminal belief on its own. Two successful branches with the same examiner observation and incompatible recovery actions were certified as separately feasible.
- Disclosing an action trace or a controller observation restores a feasible recovery only when that channel is declared and the caller supplies it. The examiner does not receive it implicitly.

Limitations:

- NIGHT-017 changed the required-recovery search. It no longer stops at the first locally recoverable primary policy. See that entry.
- Optimality remains `feasible_not_optimal`. Infeasibility remains unproved.

## NIGHT-002 — The certificate must bind the executable

Status: COMPLETE

Commit: `3b4f22aa46ce39595f302ecee88ca322cde81419`

Implementation:

- `check_binding` compares the executable policy, examiner cases, certificate digest, policy digest, implementation digest, profile, backend, and physical-realization claim with the contract, certificate, and implementation map.
- Expected runbook steps are rebuilt from the certified policies and the implementation bindings. A substituted operation, argument, controller, or observation list is `step_mismatch`.
- Recompiling after a real binding change is accepted. A digest that was not recomputed is rejected.
- Hardware-unvalidated executables must keep `physical_validation: outstanding`. Any other realization claim that says the physical result is settled is rejected.
- `runtime_refusal` runs before a session is armed. A different contract digest, a controller that does not match the action, or a recovery command outside the examiner interface is refused.
- Plan replay failure now forces exit status 2. A feasible-looking certificate whose independent replay fails is not reported as success.
- Platform bundles require `implementation.json`. Evidence must carry the contract, policy, and executable digests and the journal hash.

Tests:

- `tests/test_executable_binding.py` mutates the policy, certificate digest, implementation digest, operation, arguments, physical-validation claim, contract identity, examiner interface, plan replay result, executable step, and journal bytes.
- A legitimate recompile with a renamed operation is accepted.
- Full Python suite: 503 passed, 7 skipped, on Windows/Python 3.12. The seven skips are unchanged.

Findings:

- The previous bundle check compared a few contract digests and ignored the policy body, the implementation map, step arguments, and the journal hash.
- Export now fails if the run directory has no implementation map, so a bundle cannot be sealed without that artifact.

Limitations:

- This check establishes agreement among the certified artifacts. It does not yet reconstruct the journal and decide whether the recorded execution followed the policy. That is NIGHT-003.
- Signature authorization without an external trust policy is still a separate result. That is NIGHT-006.

## NIGHT-003 — Build a genuine execution evidence verifier

Status: COMPLETE

Commit: `7323365b8b5a3e1f79fadc7738a34be3a844505a`

Implementation:

- `verify_execution_record` rebuilds the session from `journal.jsonl`. It does not call the simulator and it does not trust `session_state` in the evidence file.
- The rebuilt record must show version negotiation, backend identity, a legal lifecycle, operator arming, correlated submits and acknowledgments, observation order, the policy branch actually taken, and resource totals computed from applied actions.
- Invented completion, a missing acknowledgment, an unsupported action, a truncated history, a contradictory final state, and a false resource receipt are rejected.
- A faithful record of a faulted run stays verifiable. `execution_consistent` can be true while `contract_satisfied` is false.
- Recovery is reported as `not_executed` unless the journal contains examiner commands. Primary success does not count as recovery success.
- `physical_execution_proved` stays false. Physical validation is reported separately.
- Bundle verification keeps signature, trust, execution consistency, contract satisfaction, recovery, and physical validation as separate fields. `ok` means the record is internally consistent. It does not mean the contract succeeded and it does not mean an external trust policy was applied.
- The session now writes `resources_consumed` from applied action costs.

Tests:

- `tests/test_execution_evidence.py` checks a completed run, a faulted DMF run, invented completion, a dropped acknowledgment, a wrong branch, a false resource receipt, a truncated final state, and the split bundle verdicts.
- Full Python suite: 507 passed, 7 skipped, on Windows/Python 3.12. The seven skips are unchanged.

Findings:

- Hash agreement alone accepted a journal that was not a session. The new check rejects that record.
- The runtime still executes only the primary policy, so recovery satisfaction cannot yet be true. That is NIGHT-005.

Limitations:

- The verifier understands the current session journal. It does not yet interpret pause, resume, or emergency-stop acknowledgments as first-class outcomes. Those lifecycle edges exist, and the runtime work is NIGHT-004.
- A bundle with no external trust policy is still marked consistent. Strict authorization is NIGHT-006.

## NIGHT-004 — Close the runtime's failure boundaries

Status: COMPLETE

Commit: `0c2052c20f5bf8437c1658e47d4ae8bed2dd1bf0`

Implementation:

- Each session has its own identifier. Submits carry that identifier, a correlation number, and an execution id.
- Acknowledgments are accepted only when the correlation number and execution id match the outstanding submit. A malformed, stale, duplicate, or unrelated acknowledgment becomes `unknown` and is not retried.
- A missing acknowledgment is retried only when the action declares both `safe_to_retry` and `idempotent`, and the retry reuses the same execution id. An unknown outcome is not permission to send a new operation.
- Observations must name the execution they follow and carry a strictly increasing sequence. A stale or missing observation is `unknown`.
- Backend identity, profile, and a non-empty topology are checked before arming. Health must stay non-negative and must not move backward.
- Wire messages are limited to 65536 bytes and the subprocess queue to 32 lines.
- An existing non-empty journal is not truncated. Opening it again without `resume=True` is refused.
- Pause returns control after the current step. Resume continues the same policy node. Cancel from pause refuses a later resume.
- Emergency stop becomes `emergency_stopped` only when the stop acknowledgment is applied. Otherwise the session is `unknown`.
- A transport failure after the session object exists still writes partial evidence.
- `FaultyBackend` scripts wrong identifiers, stale correlations, malformed replies, timeouts, stale observations, contradictory health, and rejected stops.

Tests:

- `tests/test_runtime_faults.py` covers those cases. Runtime, evidence, binding, and platform regressions passed.
- Full Python suite: 516 passed, 7 skipped, on Windows/Python 3.12.

Limitations:

- Pause is cooperative at step boundaries. It does not preempt an operation that has already been submitted.
- The subprocess queue bound is enforced by the host reader. A peer that ignores the limit is disconnected rather than parsed.
- Crash reconciliation reports `unknown` for an outstanding non-retryable submit. It does not yet restart the backend process automatically.

## NIGHT-005 — The examiner must actually act

Status: COMPLETE

Commit: `8247fddc36a393dc8db4e5ef72710301efb5b40d`

Implementation:

- `ExaminerRuntime` accepts only a credential named by the examiner interface. It keeps a separate journal and a reserve ledger.
- Recovery commands are limited to the examiner's declared actions. The journal records the examiner observation and the branch symbol. It does not record the simulator's hidden state.
- An ambiguous observation executes nothing.
- A separated observation executes the recovery policy. With a reserve of one, the execution consumes that unit and a second disturbance does not execute.
- With a reserve of two, the second recovery is reconstructed from every verified first-recovery case that shares the examiner's own action trace and the observed relapse symbol. A caller cannot pass a shorter case list.
- Predicted remaining reserve and actually consumed reserve are stored as different numbers.
- The flagship demonstration now runs these three executions. They are simulations.

Tests:

- `tests/test_examiner_runtime.py` covers the ambiguous refusal, depletion, funded second recovery, and a rejected credential.
- The flagship workflow passed with the new execution checks.
- Full Python suite: 520 passed, 7 skipped, on Windows/Python 3.12.

Limitations:

- The disturbance between recoveries is injected by the host scenario through `ReferenceDevice.disturb`. The examiner runtime has no method that applies a relapse.
- Second-recovery execution follows the certificate's relapsed information set. It does not search for a new plan at runtime.

## NIGHT-006 — Authorization is not structural consistency

Status: COMPLETE

Commit: `7326017b58cd391cb473887167a4299327ceb74b`

Implementation:

- Platform verification now returns `structural_ok` and `authorized` separately. A consistent record without an external policy stays structurally acceptable and is not authorized.
- A producer-generated key, including the ephemeral demo key, cannot authorize its own bundle. Revoked, expired, and not-yet-valid keys are rejected. Required stages must have passed.
- `.kcpb` reading enforces member count, member size, total uncompressed size, compression ratio, stored or deflate compression, no encryption, exact membership, and JSON nesting depth. Duplicate JSON keys were already rejected.
- Project-relative trust includes cannot escape their directory or cycle. Included files do not add trusted keys. A trust policy path inside the bundle is refused.
- Legacy `.kcprun` verification keeps its historical structural result and adds `authorization_status`. A bundled trust policy is explicitly not authorizing. An externally supplied policy can authorize only when that structural result and the trust check both pass. The same decompression bound applies.

Tests:

- `tests/test_archive_security.py` covers missing policy, producer keys, independent authorization, revocation, expiry, hostile archive members, mutated JSON, include cycles, and both bundle formats.
- Full Python suite: 527 passed, 7 skipped, on Windows/Python 3.12.

Limitations:

- `ok` on a platform bundle still means structural consistency, so older callers do not start treating a missing signature as a failure. Authorization is the `authorized` field.
- Historical `.kcprun` `overall_status` likewise remains the structural and signed-conformance result. External authorization is `authorization_status`.
- Only Ed25519 has a verifier. Other algorithms fail closed with no fallback.

## NIGHT-007 — The locked Rust suite actually ran

Status: COMPLETE

Commit: `a8355d20362acf51c7098d3ebf826b32ce682f7b`

Implementation:

- The official user-level toolchain was already installed at `%USERPROFILE%\.cargo\bin`. `rustc` 1.95.0 was not on `PATH`, so a new install was unnecessary.
- `cargo test --locked --manifest-path verifiers/rust/Cargo.toml` passed: 8 library tests and 13 cross-language tests.
- The Python Rust tests now find that user install, put its directory on the subprocess path, and pass `--locked`.

Tests:

- Locked Cargo suite: 21 passed.
- `tests/test_rust_verifier.py` and `tests/test_rust_python_verifier_parity.py` passed instead of skipping.
- Full Python suite: 531 passed, 3 skipped, on Windows/Python 3.12. The three remaining skips are pre-existing conformance skips.

Limitations:

- This run covers the existing historical verifier. It does not yet verify transition certificates, execution journals, or platform bundles. That is NIGHT-008.
- A machine with no user-level Cargo install still skips these tests. No toolchain was downloaded during this ticket.

## NIGHT-008 — Rust checks the platform decisions itself

Status: COMPLETE WITH DECLARED SCOPE

Commit: `8a0562d6ecf36471d94ddfe068c602864d7644d3`

Implementation:

- `verifiers/rust/src/platform.rs` is a separate implementation of examiner information sets, relapse grouping, external authorization, recovery-reserve accounting, executable binding, and journal reconstruction.
- It does not import or call the Python package. Unknown tasks return `unsupported` rather than a passing verdict.
- `klein-verifier-rs verify-platform` reads one fixture and prints the verdict.
- Python and Rust are compared on ambiguous and separated recovery contracts, producer and independent trust policies, revocation, expiry, a real execution journal, a lied resource receipt, and a digest mismatch.

Tests:

- `tests/test_platform_parity.py` passed.
- Locked Cargo suite: 21 passed, with no compiler warnings from the new module.
- Full Python suite: 534 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- The Rust journal walker agrees with the Python walker on the executed recovery fixture and the resource-receipt mutation. It is not yet a second implementation of every historical `.kcprun` check; those remain in the existing Rust bundle verifier.
- Duplicate JSON keys inside a platform journal are rejected by Python's parser and are not separately detected by the Rust fixture parser, which uses `serde_json`.
- Certificate replay inside the Rust binding check compares digests and step structure. It does not search for another plan.

## NIGHT-009 — One host, three backends

Status: COMPLETE WITH DECLARED SCOPE

Commit: `3774d5fcbb86de3090189a268e03b1c49c092fdd`

Implementation:

- `specs/wire/kcp-wire-v1.md` now states how a third-party process joins the reference host. The scenario path is the final argument. Modeled observations stay modeled.
- `python -m klein.tools.backend_conformance` runs the reference recovery scenario against an in-process device or a command.
- `klein-verifier-rs serve-backend` is a Rust device. It applies the scenario contract and does not call the Python simulator.
- The Python subprocess agent remains a second implementation. The host session code is shared.

Tests:

- `tests/test_backend_interoperability.py` runs the same recovery scenario on the in-process device, the Python agent, and the Rust agent. All three complete and report the same examiner symbol.
- Locked Cargo suite: 22 passed, including the protocol-rejection test.
- Full Python suite: 535 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- The independent backend implements the discrete contract carried in the scenario. It does not emulate DMF electrical faults or a network transport.
- There is no generated client library for languages other than the Rust server and the Python host. The wire specification is the contract those clients must follow.

## NIGHT-010 — Historical records stay historical

Status: COMPLETE WITH DECLARED SCOPE

Commit: `5419ba75ef9f7ec2faeb4846080bfd810492ce9c`

Implementation:

- `klein.evidence.bridge.v1` cites a platform bundle, a `.kcprun` bundle, a HAIL trace, and a signed manifest by project-relative path and raw SHA-256.
- The bridge states four fixed meanings: a certificate is planning, a journal is not a physical measurement, historical files keep their own verifiers, and the bridge proves no physical execution.
- Rewriting those sentences, changing a digest, escaping the project, or claiming physical execution fails the citation check.
- Citation success does not run, replace, or authorize the historical verifier.

Tests:

- `tests/test_evidence_bridge.py` checks a real fixture directory, a digest mismatch, rewritten semantics, and a path escape.
- The same fixture still passes `verify_run_bundle` before and after the citation is built.
- Full Python suite: 537 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- The bridge does not copy HAIL events into a platform bundle or the reverse. The two formats remain separate and are linked only by citation.
- Historical authorization remains the `.kcprun` result. A matching citation is not that authorization.

## NIGHT-011 — Declared laboratories for faults and composition

Status: COMPLETE WITH DECLARED SCOPE

Commit: `3554786e064846b97ee776086a24c763cbf7a116`

Implementation:

- A dead electrode removes the direct DMF edge and leaves the declared bypass. The same planner and runtime execute it.
- An uncertain first reading is a modeled symbol. The policy senses again. It is not a camera or impedance measurement.
- Two droplets have no declared transition into one shared cell.
- A mechanical transfer has no edge until the lock action has opened.
- `concatenate` sequences two laboratories with an explicit handoff. The result stays a planning model.

Tests:

- `tests/test_substrate_laboratory.py` plans each laboratory, executes the dead-electrode case, and checks the composed contract.
- Full Python suite: 541 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- These laboratories are finite declared graphs. They do not simulate electrowetting, contact mechanics, or a shape-changing material.
- Composition sequences two models. It does not solve a geometric layout or a simultaneous multi-body constraint beyond the occupied-pair state encoding.

## NIGHT-012 — Studio edits the contract the planner actually runs

Status: COMPLETE WITH DECLARED SCOPE

Commit: `275ab0941b2c7527aa2059d1a87ac27b875389f4`

Implementation:

- Studio remains a loopback process. A request whose Host header is not loopback is refused. Request bodies over 1 MiB are refused. Hardware realization is refused.
- The example list includes the dead-electrode, uncertain-observation, occupied-pair, and locked-transfer laboratories.
- The page lists every declared edge from the loaded contract. Removing an edge deletes the action when it has no transitions left, then Plan calls the real planner. Removing the bypass makes the dead-electrode model infeasible, and the result still says infeasibility was not independently proved.
- A project can be saved and loaded when the server is given a project directory. Names are restricted to portable characters.
- Browser check: loaded the dead-electrode example, planned it as feasible, removed the bypass, and planned the edited contract as infeasible.

Tests:

- `tests/test_platform_surfaces.py` covers the example, the plan, project save and load, hardware refusal, and a non-loopback Host.
- Full Python suite: 541 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- Topology editing is a list of declared edges, not a spatial canvas.
- There is no separate examiner pane. Examiner results appear in the plan JSON.
- Save uses a project directory supplied at startup. The page asks for a name with the browser prompt.

## NIGHT-013 — The design loop searches, then executes the accepted simulation

Status: COMPLETE WITH DECLARED SCOPE

Commit: `c77fb2cc446c9ce0b390be2956e937b63ff8ff2f`

Implementation:

- The design loop tries a finite family of recovery contracts. It does not assign the separated, two-unit design as the proposal.
- It records the first plan, which is ambiguous, and keeps the first later candidate whose certificate says both the primary plan and the second recovery are feasible.
- That candidate is compiled, executed in process with an operator acknowledgement, exported, and checked. The ephemeral export key does not authorize the bundle.
- The local MCP server exposes `revise_recovery` for that same loop. It still has no hardware-actuation tool.

Tests:

- `tests/test_platform_surfaces.py` checks the search, the completed session, the structural export, the refused authorization, and the MCP tool.
- Full Python suite: 541 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- The family is the four declared recovery variants. This is not a general design generator.
- The exported trust file is an ephemeral demonstration key. Authorization stays false.

## NIGHT-014 — Named signature profiles, including ML-DSA-44

Status: COMPLETE WITH DECLARED SCOPE

Commit: `6e1da61bd1460e2b28a3854692ba4ad5e741552e`

Implementation:

- Profiles are `klein.crypto.profile.ed25519.v1` and `klein.crypto.profile.mldsa44.v1`. Negotiation returns one profile from the intersection, in a declared order. An empty intersection fails.
- ML-DSA-44 signatures use `cryptography` 50.0.2 and its OpenSSL backend. A failed ML-DSA check does not retry Ed25519.
- Key records can be active, retired, or revoked, and can carry not-before and not-after times. The platform trust decision uses that assessment.
- Ed25519 remains the historical algorithm. Unknown algorithms still have no verifier.

Tests:

- `tests/test_crypto_agility.py` covers negotiation, a real ML-DSA-44 signature, a mutated signature, a profile mismatch, and retired or expired keys.
- Full Python suite: 545 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- The Rust verifier does not verify ML-DSA-44. It must keep reporting that profile as unsupported rather than implementing the algorithm itself.
- This is not a claim that every post-quantum algorithm is available.

## NIGHT-015 — RFC 3161 timestamps stay separate from hardware roots

Status: COMPLETE WITH DECLARED SCOPE

Commit: `273d12690d3d8f974677ef63cbb54340244ced83`

Implementation:

- `verify_timestamp` sends a `rfc3161` token to `rfc3161ng` 2.1.3. The caller supplies the TSA certificate. The token cannot select its own trust anchor.
- The committed fixture is a DigiCert SHA-256 RSA timestamp over the bytes `klein-rfc3161-fixture`. A matching imprint verifies. A different imprint or a different certificate does not.
- The result is labeled `rfc3161_timestamp`. `hardware_root` and `physical_execution_proved` stay false. A mock token remains a mock.

Tests:

- `tests/test_rfc3161.py`
- Full Python suite: 548 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- `rfc3161ng` 2.1.3 verifies RSA PKCS#1 v1.5 tokens. An ECDSA timestamp, including the current FreeTSA response, is rejected rather than reinterpreted.
- No recognized hardware-attestation verifier is configured. A `hardware_root` statement is still refused. A software measurement remains a software measurement.

## NIGHT-016 — Commissioning admits an emulator and refuses a device

Status: COMPLETE WITH DECLARED SCOPE

Commit: `26894bc08e17b542c7d77e880b2b6ce1fe8a737d`

Implementation:

- `assess_commissioning` admits an emulator session only when an operator is present, the interlock is closed, the target is an `emulator:` URI, and high voltage is not requested.
- A serial or other physical target is refused. A record that claims a physical protocol is verified is also refused.
- `hardware_session_allowed` and `energize` are false. Physical validation stays outstanding.
- The OpenDrop and generic DMF adapters remain dry-run transports. Their existing tests still reject enabled hardware IO.

Tests:

- `tests/test_device_commissioning.py`
- OpenDrop adapter tests and the platform workflow.
- Full Python suite: 550 passed, 3 skipped, on Windows/Python 3.12.

Limitations:

- This is not a device driver. No port is opened, no high voltage is enabled, and no equipment is purchased.
- OpenDrop command streams remain planning artifacts. The vendor protocol is not treated as verified.

## NIGHT-017 — Required recovery searches past the first primary success

Status: COMPLETE WITH DECLARED SCOPE

Commit: `469405bd958f288e42b4b253cd7d57b977a23174`

Implementation:

- When recovery is required, a primary policy is accepted only if the merged examiner transcript can recover. The check uses the same history grouping as the certificate, not the separate terminal beliefs.
- A rejected policy is remembered. The search tries the next root action. If every primary success fails the examiner, the certificate keeps that result and does not call it infeasible. A search limit stays `resource_limit`.
- The test model has a cheap `finish` that reaches both goals under one examiner observation and a longer `mark` then `separate` policy that preserves recovery. An exhaustive oracle in the test file, which does not import the planner, finds `mark` and rejects `finish`.

Tests:

- `tests/test_recovery_search.py`
- Examiner information tests and the transition engine.
- Full Python suite, including the Rust verifier tests: 553 passed, 3 skipped, on Windows/Python 3.12. The three skips are the existing conformance skips.

Limitations:

- The extra search rejects a completed policy and continues at the next root action. It does not enumerate every continuation under the same root.
- The exhaustive oracle covers this contract. It is not a general randomized fuzzer.
- `infeasibility_independently_proved` remains false.

## NIGHT-018 — The 1.0.0a3 candidate is built and not published

Status: COMPLETE WITH DECLARED SCOPE

Commit: `51d9532ae22822c476c282b56922c8c2b190ae51`

Implementation:

- `py -3.12 -m build` produced the wheel and the source distribution from commit `970d6e7`.
- `cargo build --release --locked` produced `klein-verifier-rs.exe`.
- A clean virtual environment, with the workspace path removed, imported the wheel from site-packages and ran `klein demo`. The report says the run is a simulation. `physical_execution_proved` is false.
- Checksums are in `docs/A3_CANDIDATE_CHECKSUMS.txt`. They describe those local artifacts and are not inside them.
- Pull request #1 is updated and remains unmerged. `v1.0.0a2` is unchanged.

Tests:

- Full Python suite before packaging: 553 passed, 3 skipped, on Windows/Python 3.12.
- The flagship from the installed wheel.

Limitations:

- No GitHub release was published and the branch was not merged.
- The verifier binary is the local Windows build, not a multi-platform release set.
- The Rust verifier does not verify ML-DSA-44. ECDSA RFC 3161 tokens are not accepted. Physical device validation remains outstanding.
