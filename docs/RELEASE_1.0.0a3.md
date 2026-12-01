# KCP 1.0.0a3 — platform development line

This is a development release on top of v1.0.0a2. It does not replace that
release and it does not certify physical execution.

The candidate adds a finite transition planner, certificate replay, a host
runtime, reference profiles, examiner recovery, signed simulation bundles, a
loopback studio, and a simulated flagship. It also adds execution-record
checks, external authorization separate from structural consistency, an
independent Rust verifier and backend, evidence citations, declared
laboratories, a bounded recovery-design search, Ed25519 and ML-DSA-44
profiles, and RSA RFC 3161 verification.

High-voltage actuation stays refused. DMF hardware validation is outstanding.
A verified RFC 3161 token is a time claim, not a hardware root. ML-DSA-44 is
available through the installed `cryptography` package; the Rust verifier does
not check that profile. This candidate is not a published release. Do not
merge it to main or move the `v1.0.0a2` tag without author review.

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
