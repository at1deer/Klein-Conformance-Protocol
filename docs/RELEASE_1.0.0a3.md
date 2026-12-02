# KCP 1.0.0a3 — platform development line

This is a development release on top of v1.0.0a2. It does not replace that
release and it does not certify physical execution.

The candidate adds a finite transition planner, certificate replay, a host
runtime, reference profiles, examiner recovery, signed simulation bundles, a
loopback studio, and a simulated flagship. It also adds execution-record
checks, external authorization separate from structural consistency, an
independent Rust verifier and backend, evidence citations, declared
laboratories, a bounded recovery-design search, Ed25519 and ML-DSA-44
profiles, RSA RFC 3161 verification, a bounded design generator, declared-table
import, and a Windows installer script.

High-voltage actuation stays refused. DMF hardware validation is outstanding.
A verified RFC 3161 token is a time claim, not a hardware root. ECDSA RFC 3161
tokens are outside the supported profile and are rejected by name. ML-DSA-44
verifies in Python through `cryptography` and in Rust through `fips204`.
Neither path falls back to another algorithm. This candidate is not a published
release. Do not merge it to main or move the `v1.0.0a2` tag without author
review.

## Build

From a Python 3.10–3.12 environment:

```bash
py -3.12 -m pip install -e ".[dev,crypto]"
py -3.12 -m pytest -q
py -3.12 -m build
```

The Windows installer is built by `packaging/windows/build.ps1` after Inno
Setup 7 is installed. It embeds CPython 3.12.10 and does not require a
preexisting Python installation. The setup executable is a build product and
is not stored in git. It is unsigned.

A local setup built from this candidate had SHA-256
`537eb28f465604fbf2b2e6be59b77db3e6ea18c948a60d2f1dfabed84cfc5a25`. Rebuild it
from the reviewed commit before publication. Running the embedded interpreter
writes `__pycache__`, which is not in the uninstall manifest. User projects
under `%LOCALAPPDATA%\Klein\projects` are kept.

Publish only after those gates pass and only as a new tag. Do not move
`v1.0.0a2`.

## Demo

```bash
klein demo --output flagship-out
```

Read `flagship-out/REPORT.md` first. It states that the run is a simulation.
