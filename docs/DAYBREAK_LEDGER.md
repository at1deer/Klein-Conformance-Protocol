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

## DAY-006 — A clean install can run the public recovery workflow

Status: PARTIAL

Commit: `0f2955577e67007792562f35a27bf321a7f5867d`

Implementation:

- `klein init` now writes `implementation.json` and puts `contract_id` on the project, so a new project can be compiled and packed without hand-written JSON.
- `klein simulate --uncertain-once` injects one uncertain acknowledgment. The session ends `unknown`. It does not become a completed execution.
- The backend template is installed at `klein/sdk/kcp_backend.py`.
- A clean virtual environment, with `PYTHONPATH` unset, installed the working tree and ran outside the repository: init a recovery project, plan, verify the certificate, compile, simulate, export `.kcpp`, verify that package in a second process, reject the uncertain run, and select `fix_left` for the disclosed observation `side_l`. `physical_execution_proved` stayed false and the package was not authorized.

Tests:

- `tests/test_public_cli_exercise.py`
- The clean environment was `%TEMP%\kcp-day006-venv`, and the lab was `%TEMP%\kcp-day006-lab`.

Limitations:

- The lab used the built-in recovery profile. It did not author a new substrate in the empty directory, and it did not execute through a backend the outside directory implemented.
- Capability, HAIL, examiner journal, timestamp, and attestation records were absent from that package and were `not_evaluated`.
- The clean install was a local virtual environment, not a published wheel.

Next action: copy the installed template into an empty project, point the host at it, and author one small contract there instead of only loading the built-in recovery profile.

## DAY-007 through DAY-019

Status: NOT STARTED
