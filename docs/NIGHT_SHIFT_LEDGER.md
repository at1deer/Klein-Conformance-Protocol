# Night shift ledger

Worktree: `D:\Klein-Conformance-Protocol-kcp-platform`

Branch: `development/kcp-platform`

Starting commit: `79191c0485ff4ad15a4601defab5ea1c96be73fb`

Pull request: https://github.com/at1deer/Klein-Conformance-Protocol/pull/1

The research worktree, the published `v1.0.0a2` tag, and `main` are untouched.

## NIGHT-001 — The examiner must not inherit the controller's knowledge

Status: COMPLETE

Commit: recorded after this checkpoint is created.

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

- The primary search can still return the first locally recoverable policy. The certificate then reports the merged examiner view. It does not enumerate every alternative primary policy.
- Optimality remains `feasible_not_optimal`. Infeasibility remains unproved.

## NIGHT-002 through NIGHT-018

Status: NOT STARTED
