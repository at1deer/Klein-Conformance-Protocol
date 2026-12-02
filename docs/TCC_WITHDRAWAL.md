# Make a finite preparation plan with Klein TCC

This interface checks a bounded finite model. It does not observe or actuate a
substrate, infer a fault model, certify hardware, or prove a physical execution.
A useful certificate means the supplied plan succeeds for **every** declared
initial state and fault world under the stated observation and correction rules.

## Install and run

From the repository, with supported Python (3.10–3.12):

```sh
python -m pip install .
klein-tcc plan examples/tcc/correctable-blind.json -o /tmp/klein-witness.json
klein-tcc verify examples/tcc/correctable-blind.json /tmp/klein-witness.json
```

Use a new output filename (the tool never overwrites an existing certificate).
The equivalent source-tree entry point is
`PYTHONPATH=src python -m klein.tools.tcc`. Each command emits JSON on success.
Errors go to stderr for invalid documents/arguments. Verification exits with
0 for verified feasibility, 1 for a rejected or invalid input. Planning exits
with 0 for a found witness, 1 for invalid input, 2 for `not_found` (completed
bounded search), and 3 for `resource_limit` (inconclusive). A missing witness
does not create an impossibility certificate.

Two checked-in JSON Schemas describe the wire formats:
[problem](../schemas/tcc_withdrawal_problem.schema.json) and
[certificate](../schemas/tcc_withdrawal_certificate.schema.json). The installed
CLI can also print them:

```sh
klein-tcc schema problem
klein-tcc schema certificate
```

Additional semantic checks (e.g. permutation shape and state ranges relative to
`state_count`) run regardless of whether the JSON Schema was used.

## Semantics

- States are numbered `0 .. state_count-1`. The nonempty `initial` list
  declares the uncertainty set; none of those possibilities is silently
  dropped. Its order identifies checked witness output positions.
- Each named material generator is one declared, total permutation, encoded
  as a row where index is input and value is output. Choose only generators
  admitted by your model: supplying all permutations would remove the
  locality restriction. Each invocation costs one material unit. The
  certificate declares **one fixed word** chosen before execution, applied
  left to right to every initial state. Nothing re-selects the word based on
  hidden state or a fault world. A real actuator used to execute the word is
  not physically free; this release reports word length, not energy,
  elapsed physical time, or actual actuation effort.
- A candidate controller is a mapping from observed **prepared-state
  labels** to single external programs. With `controller_observations:
  null`, the only possible observation label is `blind`, and no
  primary observation is modeled. With a table, state access is limited to
  that label; states with the same label cannot secretly choose different
  programs. `max_programs` counts distinct chosen programs across the
  map, not per-execution calls: one selected program is called per trial.
- Every named fault world supplies a deterministic row for each program.
  World selection is not visible to the controller. A null outcome is
  unsafe/unavailable; otherwise the terminal state must be a member of the
  explicit `goal`. These tables are assumptions, not learned models.
- `protected_pairs` contain distinct original initial state numbers
  (smaller first). At the declared `protection_stage`, possible states
  for each member of each protected pair must be disjoint **across all
  worlds**. The preparation stage always preserves state distinction since
  the generators are permutations. Terminal protection is often stronger.
  Corrected protection checks recovery; it does not promise the same
  distinction was readable at the uncorrected intermediate stage.
- If an `examiner` is supplied, it gets only its disclosed terminal sensor
  label, not the initial identity, fault label, or controller action. For
  each possible observed label it must choose exactly one command from the
  separately declared examiner actions. Across all executions that
  compute that label, the chosen command must restore the specific
  prepared state for that execution. Commands apply to the terminal state.
  The model assumes that separately budgeted command resource is available;
  it does not attest an independently built or powered physical device.
- The explicit search constraints are the material word budget, the
  distinct-program budget, the selected protection stage and pairs, and
  the examiner's one-command limit if required. JSON inputs are at most
  1 MiB each; the implementation admits up to 64 states, 16 initial
  states, 64 generators, 32 programs/examiner actions, 16 worlds, and
  256 material commands. Search stops at 100,000 discovered placements or
  approximately six million bounded work units. The finite replay checker
  has no search step and checks only the validated witness and model.

Model stamps use RFC 8785 JCS and prefix `sha256:`. The digest binds the complete
typed problem, including generators, uncertainty, budgets, goals, faults,
observations, protected pairs and all examiner assumptions. It is not a
signature or a source of trust. Supply your original model separately. A
certificate can be valid for one declared problem and irrelevant to another.

`FEASIBILITY` is the **only** certificate kind. The solver searches in
nondecreasing unit material-word length. A complete finite search justifies
that ordering under its assumptions, but the replay verifier verifies
neither optimality, enumeration completeness, nor impossibility. Research
routines for other certificate types are not this public wire format.

## Reproduce the channel-line simulation

```sh
for case in rigid-observed nominal-blind robust-blind correctable-blind; do
    klein-tcc plan "examples/tcc/${case}.json" -o "/tmp/${case}.cert.json"
    klein-tcc verify "examples/tcc/${case}.json" "/tmp/${case}.cert.json"
done
```

The 20-cell channel line is a substrate **model**. Material preparation
permits adjacent swaps. Gate A accepts sites 0–1, B accepts 2–3, and C
accepts 5–17. For the two robust cases, the finite worlds shift the prepared
site by −1, 0, or +1 before the chosen gate. The examiner, when required,
sees the resulting site but not the shift and can command a one-cell
correction or hold.

| Condition | Prepared sites | Material operations | Controller observation per trial | Program support | Examiner commands per trial | Replay cases |
|---|---|---:|---:|---:|---:|---:|
| Rigid external | 0, 1, 2, 3 | 0 | 1 | 2 | 0 | 4 |
| Prepared nominal | 5, 6, 7, 8 | 20 | 0 | 1 | 0 | 4 |
| Prepared under faults | 6, 7, 8, 9 | 24 | 0 | 1 | 0 | 12 |
| Prepared with correction | 6, 9, 12, 15 | 36 | 0 | 1 | 1 | 12 |

Each condition invokes one primary gate program per trial. The examiner
runs separately from the primary gate. Examiner sensing, computation,
recovery steps, and material work have not vanished. These are four scoped
conditions, not four claims of identical conditions: the rigid and nominal
cases do not assert robustness to the additional faults. Measured research
timings, the independent oracle and narrower proof are separate from the
feasibility replay; see [TAE-009](../research/tae/TAE-009.md) when present.
The examples do not assert a real reversible field or charge an energy
equivalence.

## Migration from the original Transition Action Equation

Keep the legacy scalar planner for its existing weighted path-routing
problem. A finite preparation problem cannot in general be reproduced by
plugging a different number into that same graph: the model needs all
initial alternatives, which generator words are admissible, observable
information, what actions succeed under faults, and what must remain
correctable. Start by exporting those as explicit tables; the public
planner does not infer them from old edge weights. Preserve legacy units
and costs separately. Neither migration nor a planning certificate promotes
an intention, plan or simulation to a KCP execution or conformance claim.
