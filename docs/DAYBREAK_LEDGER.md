# Daybreak ledger

Worktree: `D:\Klein-Conformance-Protocol-kcp-platform`

Branch: `development/kcp-platform`

Starting commit: `1b9439c5ed60c9cf10d0b2361b19899583d64522`

Pull request: https://github.com/at1deer/Klein-Conformance-Protocol/pull/1

The Night Shift candidate, `main`, the published `v1.0.0a2` tag, and the research history are unchanged.

## DAY-001 — Required recovery tries another continuation under the same root

Status: COMPLETE WITH DECLARED SCOPE

Commit: recorded after this checkpoint is created.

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

## DAY-002 through DAY-019

Status: NOT STARTED
