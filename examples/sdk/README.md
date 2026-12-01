# Klein backend SDK

The installed template is `klein/sdk/kcp_backend.py` in the Python package.
This directory explains how to use it without editing Klein Core.

The wire is specified in `specs/wire/kcp-wire-v1.md`. The machine-readable
message schema is `schemas/kcp-wire-v1.schema.json`. `kcp_backend.py` is a
working template. It uses only the Python standard library.

## Run it

The host appends the scenario path:

```text
python -m klein.sdk.kcp_backend SCENARIO.json
```

From a Klein checkout, the conformance host can launch that command. The
scenario document is the public input. The backend must not import Klein.

## What the template implements

- Protocol selection. A hello that does not offer `kcp.wire.v1`, or a message
  whose `v` is not 1, is an error.
- Capability, topology, and health replies.
- One acknowledgment per `exec_id`. A repeated id returns the stored
  acknowledgment and does not apply the action again.
- Observations stay `modeled` or `missing`. The template never reports
  `measured`.
- Declared edges only. The hidden state changes when the scenario contract
  has exactly one edge from the current state.

## Qualify it

From the Klein checkout:

```text
python -m klein.tools.backend_conformance --output DIR --command python PATH/kcp_backend.py
```

The Rust interoperability example is the existing `klein-verifier-rs serve-backend` command. It is a separate program and does not call this template or the Python simulator. `diagnose.py` prints journal counts. A measured-quality count above zero did not come from this template.

## Fault flags on the scenario

These fields are the fault-injection switches. They are not physical faults.

- `drop_ack_once`: the first submit is applied and its acknowledgment is withheld.
- `uncertain_once`: the first submit is stored as `uncertain` and is not repeated.
- `missing_observation_once`: the next observation has quality `missing`.
- `prefer_faults`: when an action has a declared fault outcome, choose it.

An uncertain or missing result is not success. High voltage stays off unless
the scenario explicitly sets `energizes_high_voltage`, and this template still
does not energize anything.

## Execute a project that is not a built-in profile

Copy `kcp_backend.py` into an empty directory and author `contract.json`,
`implementation.json`, and `project.json` there. The host can plan, verify,
and compile those files, then run them through the copied backend:

```text
klein run contract.json executable.json --output run --initial STATE --operator-ack --backend-command "python latch_backend.py" --certificate certificate.json --recover --disturb
```

`--backend-command` is the program prefix. The host appends the scenario path
and keeps that process open for the primary execution and the examiner
correction. `--recover` executes the certified examiner policy. `--disturb`
applies the contract's declared relapse and executes the second correction.
The device accepts `disturb` only when the scenario sets `allow_disturbance`
to true, which the host does only because the operator passed `--disturb`.

The run directory then contains `examiner_journal.jsonl` and
`recovery_receipt.json`. Both carry the primary session id. Export that
directory with `klein export-package` and verify the `.kcpp` in another
process. A modeled observation is still not a measurement, and
`physical_execution_proved` stays false.
