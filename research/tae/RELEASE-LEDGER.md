# The Last Equation | TAE-009 / KCP 1.0.0a2

## Provenance

Prior work remains pinned to `d1c8ef6cf48125c63488dffafdf738a192220edd`, the
head of `research/tae-last-equation-frontier` at the start of this work.
The [controlling 008F rulings](TAE-008F-RECOVERY.md) remain in force.
This alpha is separate from `main`; its scope is planning and evidence.

## Claim classification

| Class | Defensible claim |
|---|---|
| PROVED | For fixed admissible destination sites on a path with unit adjacent swaps, the minimum cost is the minimum ordered assignment distance subject to the destination gap. For a robust common program, the one-read, one-correction restoration model under all integer shifts in `[-r,r]` requires and suffices with inter-site gap `2r+1`, under the specified sensing, actuation and target assumptions. |
| EXACT FINITE RESULT | The path solver and independent bitset graph oracle agree on 5,334 exhaustive single-basin cases through six sites, plus 300 seeded multibasin/spacing cases. In the 20-site study, the rigid plan uses two programs and one primary read; three one-program plans independently require 20, 24 and 36 swaps for nominal, fault-robust and correction-ready scopes. |
| COUNTEREXAMPLE FOUND | Perfect primary acceptance need not preserve independent corrective capacity. In the fault-robust 24-swap plan, all 12 primary trials pass but only two admit unambiguous restoration using the specified readout. Rerunning the unchanged nominal assisted plan under those faults passes 11/12, and the unchanged rigid plan passes 8/12. |
| REDUCES TO PRIOR ART | Path transport/colored token swaps, explicit orbit search, and disjoint uncertainty neighborhoods are established ideas. Their combination here is an explicit scoped decision instrument, not a priority claim for a new mathematical law. |
| ENGINEERING VALIDATED | Scope is the exact package, dependency versions, commands and fixtures recorded in the accompanying validation logs. New TCC witnesses establish independently replayed model feasibility only. |
| EMPIRICAL INDICATION | No physical or statistical finding is claimed. Optional CPU measurements are implementation/environment specific; the illustration's stage ticks are model units, not wall time. |
| UNKNOWN | Whether the assumed preparation can be embodied by a specific substrate without transferring the schedule to an undeclared controller; corresponding energy, reliability and hardware conformance; scalability beyond declared limits; general novelty and general fault-correction optimality outside the specified model. |

See [TAE-009](TAE-009.md) for the exact definitions, proofs, paths, costs and
commands. In particular, if the schedule is issued by the external controller,
charge those commands to that controller. No valid report says that the
external burden simply disappeared.

## Release gates

- Supported Linux combinations: Python 3.10 and 3.11 with NumPy 1.24, 1.25
  and 1.26, and Python 3.12 with NumPy 1.26, with cryptographic dependencies.
  Cross-platform CI is provided; distinguish scheduled or available CI from
  tests that actually ran.
- The Rust verifier and Python/Rust parity suite test the existing evidence
  surface. Rust is not a checker for the new TCC witness format.
- Positive and negative v1 vectors, golden freshness and suite integrity
  must be independently checked, not inferred from package installation.
- Eleven historical research executables must run at the source hashes in
  the recovery manifest. Seven deterministic body digests must match;
  timing-bearing outputs are checked for internal digest consistency, not
  historical timing equality.
- Verify the built wheel in a clean environment and run the installed
  executable on all four TCC examples. Compare with the independent research
  transcript and reject a certificate supplied for a different problem.
- Source distribution, wheel, exact commit, logs, and transfer bundle are
  separate artifacts. A local tag or bundle is not evidence of publication.
