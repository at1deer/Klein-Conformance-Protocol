# Platform commands

Klein 1.0.0a3 adds a single command, `klein`, over the existing tools. The
existing console scripts are unchanged. A result from this layer is a
planning or simulation result unless an evidence record explicitly says
otherwise. `physical_execution_proved` stays false.

## Install

```bash
py -3.12 -m pip install -e ".[dev,crypto]"
```

Python 3.10, 3.11, or 3.12 is required. The author environment used for this
development pass is Windows and Python 3.12.

## Nominal simulation

```bash
klein init demo-project --profile discrete
klein validate demo-project/project.json
klein plan demo-project/contract.json -o certificate.json
```

Write an implementation map whose `profile` matches the contract and whose
`bindings` name every action the planner used. Then:

```bash
klein compile demo-project/contract.json certificate.json implementation.json -o executable.json
klein simulate demo-project/contract.json executable.json --output run --initial left --operator-ack
klein inspect run/evidence.json
klein verify certificate.json --contract demo-project/contract.json
```

Copy `contract.json`, `certificate.json`, and `executable.json` into `run/`
before packing:

```bash
klein export run -o run.kcpb
klein verify run.kcpb --trust-policy run.kcpb.trust.json
```

`--operator-ack` is required. It acknowledges a simulation. It does not arm
high-voltage hardware. `klein doctor` checks that the software stack imports.

## Solvers

`klein plan` dispatches by document:

- `klein.transition.contract.v1` uses the general finite transition planner.
  A feasible certificate is a witness, not an optimality claim. A search limit
  is inconclusive.
- `klein.tcc.withdrawal_problem.v1` keeps the specialized withdrawal planner.
  The twenty-site examples under `examples/tcc/` remain the regression for
  that solver.
- A `.klein` project keeps the optical-path router. Pass `--source` and `--sink`.

`klein recover` selects an examiner action from one disclosed observation.
It does not read simulator state. If the observation does not determine a
single action, the result is ambiguity.

## Flagship simulation

```bash
klein demo --output flagship-out
```

The report in `flagship-out/REPORT.md` is a simulation. It compares an
external probe with a preparation-marked design, shows a primary execution
whose independent recovery is ambiguous, then a revised preparation that
makes one recovery feasible while recording the spent reserve.

## Studio and the local tool server

```bash
py -3.12 -m klein.studio.server
py -3.12 -m klein.ai.loop
py -3.12 -m klein.ai.mcp_server
```

Studio binds to `127.0.0.1` and will not simulate a request whose realization
is anything other than `simulated`. The design loop proposes a contract
change and Klein replans it. Neither one is a license to energize a device.
