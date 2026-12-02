# Development ledger — 1.0.0a3

Branch: `development/kcp-platform`

Base: `a959cfce51329f4fff227bf225154c94a7ca6e08` (`v1.0.0a2`)

The research worktree at `D:\Klein-Conformance-Protocol-main` was not reset.

## Implemented

- Unified `klein` command: init, validate, plan, compile, simulate, run,
  inspect, recover, verify, export, doctor, demo.
- Existing console scripts are still registered.
- General finite transition contracts: typed variables, belief-state search,
  nondeterministic faults, deadlines, resource vectors, explicit preparation
  cost, observation-conditioned policies, examiner interface, relapse reserve,
  and finite composition. Search limits return `resource_limit`, not
  infeasibility. Feasible results are labeled `feasible_not_optimal`.
- Independent certificate replay. Infeasibility is not reported as proved. Replay failure is a rejected plan, not a successful exit.
- Executable binding. The policy, implementation map, runbook steps, arguments, examiner interface, and physical-realization claim must agree.
- Execution-evidence reconstruction from the journal, with contract success, recovery, signature, trust, and physical validation reported separately. See `docs/NIGHT_SHIFT_LEDGER.md`.
- Compiler that rejects an action with no implementation binding and keeps
  conditional steps.
- Host runtime with the session states named in KCP-103, journaling, and the
  same session code for an in-process simulator and a subprocess reference
  backend.
- JSON-line wire v1.
- Kinematic DMF occupancy scenario, a mechanical rail, and a discrete probe.
  DMF hardware targets other than `emulator:` stay disarmed. Physical
  validation is outstanding.
- Examiner decision from its declared transcript. Recovery cases are information sets across every compatible primary history. Controller observations and action traces count only when the examiner interface discloses them. See `docs/NIGHT_SHIFT_LEDGER.md`.
- Platform bundles with external trust policy, Ed25519 signatures, and
  rejection of bundled trust and of algorithm `none`.
- Signed external timestamp tokens and software-measurement statements.
  Hardware-root attestation is rejected. Mock tokens are rejected unless a
  policy explicitly accepts them.
- Flagship simulation, loopback Studio, a deterministic design loop, and a
  small local tool server.
- Platform conformance report that does not award a hardware level.

## Validated

- Windows, Python 3.12: `486 passed, 7 skipped`. The skips are three pre-existing
  conformance skips and four Rust verifier tests. `rustc` is not installed,
  so those Rust tests were not executed.
- `klein plan examples/tcc/nominal-blind.json` still uses the withdrawal solver.
- The flagship command completes a simulated primary run, an ambiguous
  recovery, a corrected recovery, subprocess execution, and bundle verification.

## Partially implemented

- Rust verifier parity for the new transition certificates. The a2 Rust
  verifier is unchanged and was not executed here.
- Studio edits budgets and runs the real planner and simulator. It is not a
  full topology drawing tool.
- DMF/OpenDrop remains the existing dry-run adapter plus a separate hardware
  boundary that refuses unverified device URIs.
- RFC 3161 timestamp verification is not implemented. OpenSSL is not
  available in this environment. The implemented timestamp is an Ed25519
  signature over a canonical token, and it is not labeled as RFC 3161.
- ML-DSA is not wired. This build does not fall back to another algorithm.

## Blocked

- No EWOD or other laboratory hardware was attached.
- No publication credentials were used.
- Rust toolchain is absent, so the Rust suite was not run.

## Unsupported

- Physical execution proof.
- High-voltage actuation from tests, Studio, or the design loop.
- Treating a simulator observation as a measurement.
- Treating a search limit as a proof of impossibility.
- Treating a feasible witness as an optimal plan.
- Hardware conformance.

## Deprecated

- No a2 command, schema, or example was removed or reinterpreted.
