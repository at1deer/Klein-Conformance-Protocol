# KCP device wire v1

Protocol id: `kcp.wire.v1`

Transport for the reference agent: one JSON object per line on stdin, one JSON
object per line on stdout. Lines are UTF-8. Duplicate object keys and
non-finite numbers are rejected. `v` must be `1`.

This specification does not define a network binding. A networked device would
need a separate authenticated transport. The message set is intentionally
independent of Python pickling.

## Messages

| type | direction | required fields |
| --- | --- | --- |
| `hello` | host to device | `protocols` |
| `hello_ack` | device to host | `selected_protocol`, `backend_id` |
| `capabilities_query` | host to device | `corr` |
| `capabilities` | device to host | `operations`, `profile`, `energizes_high_voltage` |
| `topology_query` | host to device | `corr` |
| `topology` | device to host | `profile` |
| `health_query` | host to device | `corr` |
| `health` | device to host | `ok` |
| `submit` | host to device | `corr`, `exec_id`, `operation`, `idempotent`, `safe_to_retry` |
| `ack` | device to host | `corr`, `exec_id`, `status` |
| `observe_query` | host to device | `corr` |
| `observation` | device to host | `seq`, `quality`, `signals` |
| `stop` | host to device | `corr` |
| `reset` | host to device | `corr` |
| `disturb` | host to device | `corr`, `transitions` |

`disturb` is a host-injected relapse. A device accepts it only when its
scenario sets `allow_disturbance` to true. Applying it is not a measurement
and does not prove physical execution.
| `error` | device to host | `message` |

`ack.status` is `applied`, `rejected`, or `uncertain`.

`observation.quality` is `modeled`, `measured`, `missing`, or `uncertain`.
The reference implementation only produces `modeled` or `missing`. A modeled
quality must not be relabeled as a measurement.

`signals.observation` is the controller symbol. `signals.examiner_observation`
is the examiner's symbol when the device has one. Neither field is a license
to read the device's hidden state through another channel.

## Identity and failure

`exec_id` is the execution identity. The device stores the first acknowledgment
for an id and returns it for a duplicate. The host may resend that id only
when the operation is both `idempotent` and `safe_to_retry` and the first
acknowledgment was absent. An uncertain result is not resent.

If the host process restarts with a submit that has no acknowledgment, and the
operation was not safe to retry, the session is `unknown` until something
other than the host's last software state reconciles it. The host does not
assume the material returned to the last recorded state.

## Independent implementations

A backend is interchangeable when it speaks this message set and does not need
the Python simulator. The reference host can launch one with:

```text
python -m klein.tools.backend_conformance --output DIR --command BACKEND serve-backend
```

The command receives the scenario path as its final argument. The current
independent implementation is `klein-verifier-rs serve-backend`. It is a Rust
program. The Python process `python -m klein.runtime.agent` and the in-process
device are separate implementations of the same contract. Agreement of those
three on one host session is the conformance check. A modeled observation
remains modeled; this protocol does not turn it into a measurement.
