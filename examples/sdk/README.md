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
