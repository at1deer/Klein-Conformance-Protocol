# KCP 1.0.0a3 — platform development line

This is a development release on top of v1.0.0a2. It does not replace that
release and it does not certify physical execution.

The software adds a unified command, a general finite transition planner,
independent certificate replay, a host runtime with an in-process simulator
and a separate reference backend, reference DMF, mechanical, and discrete
profiles, examiner decisions, signed simulation bundles, a loopback studio,
and a simulated flagship. High-voltage actuation stays refused. DMF hardware
validation is outstanding. The Rust verifier was not re-run in the authoring
environment because the Rust toolchain was not installed.

## Build

From a Python 3.10–3.12 environment:

```bash
py -3.12 -m pip install -e ".[dev,crypto]"
py -3.12 -m pytest -q
py -3.12 -m build
```

Publish only after those gates pass and only as a new tag. Do not move
`v1.0.0a2`.

## Demo

```bash
klein demo --output flagship-out
```

Read `flagship-out/REPORT.md` first. It states that the run is a simulation.
