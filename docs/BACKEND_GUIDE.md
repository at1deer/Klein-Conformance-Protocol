# Backend development

A backend implements KCP wire v1. It does not import the planner. The
reference process is:

```bash
py -3.12 -m klein.runtime.agent scenario.json
```

The host runtime speaks the same session code to that process and to the
in-process simulator. The wire is UTF-8 JSON lines, version `1`, protocol id
`kcp.wire.v1`.

## Required exchange

1. Host sends `hello` with `protocols: ["kcp.wire.v1"]`.
2. Backend sends `hello_ack` and `selected_protocol`, or `error` if it cannot.
3. Host queries `capabilities_query`, `topology_query`, and `health_query`.
4. Host sends `submit` with `corr`, `exec_id`, `operation`, `args`,
   `idempotent`, and `safe_to_retry`.
5. Backend sends `ack` with the same `corr` and `exec_id` and a status of
   `applied`, `rejected`, or `uncertain`.
6. Host sends `observe_query`. Backend sends `observation` with `quality`
   `modeled`, `measured`, `missing`, or `uncertain`. The reference device
   emits `modeled`. It does not emit the hidden state id.
7. `stop` and `reset` are explicit.

A repeated `exec_id` returns the original acknowledgment and does not apply
the operation again. A missing acknowledgment is not success. An `uncertain`
acknowledgment of an operation that is not marked safe to retry must not be
sent again by the host.

## What a new backend must declare

- `backend_id` and `profile`
- the operation names it can execute
- `energizes_high_voltage`. The host refuses to arm a backend that reports true
- how it identifies executions (`exec_id` for the reference)

Network transport is not part of this reference. The reference process uses
local standard streams. A serial or socket transport has to add its own
authentication and must not assume the dry-run OpenDrop stream is a device
protocol. Physical DMF validation is outstanding. See
`klein.profiles.dmf.laboratory.hardware_target_allowed`.

## Conformance without modifying Klein

Point the host at your process with a scenario whose profile and operations
match an implementation map. `klein run --backend subprocess` is the host.
Negative wire behavior is covered by the runtime tests: dropped acknowledgments,
uncertain results, and observations that disagree with the policy.
