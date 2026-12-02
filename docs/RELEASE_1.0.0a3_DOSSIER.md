# Validation dossier — KCP 1.0.0a3

This dossier records the checks behind the sealed candidate. It is not a
claim that a physical experiment ran.

## Identity

| Field | Value |
| --- | --- |
| Version | 1.0.0a3 |
| Artifact source | `5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5` |
| Branch at the seal | `development/kcp-platform` |
| Pull request | https://github.com/at1deer/Klein-Conformance-Protocol/pull/1 |
| Prior artifact candidate | `8a61a50abfdbbdc87660b67ac0fb09a023221f35` (CI failed; not sealed) |
| `v1.0.0a2` | `a959cfce51329f4fff227bf225154c94a7ca6e08` (not moved) |

The repair on the artifact source sends the emulator's incomplete line
through `communicate(input=..., timeout=...)`. The partial message still
ends at EOF, and the emulator still records the interruption.

## Release gate

GitHub Actions run
[46763554274](https://github.com/at1deer/Klein-Conformance-Protocol/actions/runs/46763554274)
completed with conclusion `success` on the artifact source. All 22 jobs
passed:

- Lint & Type Check
- Validate Schemas
- Test Python 3.10, 3.11, and 3.12 (the platform matrix)
- Linux Python 3.10 / NumPy 1.24, 1.25, and 1.26
- Linux Python 3.11 / NumPy 1.24, 1.25, and 1.26
- Linux Python 3.12 / NumPy 1.26
- Rust Independent Verifier
- Validate Examples
- Conformance Suite
- Build Package

The earlier run
[46753763524](https://github.com/at1deer/Klein-Conformance-Protocol/actions/runs/46753763524)
failed in every failed job on
`tests/test_first_contact_emulator.py::test_reconnection_reconciles_a_pulse_and_interruption_is_exported`
with `ValueError: I/O operation on closed file`. No second failure mode was
present in those logs. Examples, the conformance suite, and the package
build were skipped there because the test job had failed. They ran and
passed on 46763554274.

On the same tree, before that push, local
`py -3.12 -m pytest -q --tb=line --full-conformance` reported 606 passed
and 5 skipped in 46.37s. The five skips are the historical smoke vectors.
The full positive, negative, and summary gates ran. The GitHub matrix is
the release gate.

## Products

Built by `packaging/release/assemble.ps1` from a clean checkout of the
artifact source. Digests are `docs/RELEASE_1.0.0a3_CHECKSUMS.txt`.

`dist/release/SHA256SUMS.txt` itself is
`ff16181a7f05b22cb0374b13a6fac537513ccbb8b1020c66d8cc6996bac4caa9`.

## Installed software

Both checks used a directory outside this repository and left `PYTHONPATH`
unset.

- A clean Python 3.12 virtual environment installed the wheel with the
  `crypto` extra. `python -m klein.platform.cli demo` printed
  `ok  physical_execution_proved=false` and exited 0.
- `KleinStudio-1.0.0a3-setup.exe /VERYSILENT` installed to a temporary
  directory (exit 0). The embedded `runtime\python.exe` printed the same
  demonstration line and exited 0. `unins000.exe /VERYSILENT` exited 0.
- After uninstall, only bytecode created when that interpreter imported
  modules remained. The installed program files were removed.
- The resolved wheel environment matches the isolated pins in
  `docs/RELEASE_1.0.0a3_DEPENDENCIES.md`.
- `klein-verifier-rs.exe` from the same assembly starts and offers
  `verify-package`.

The host `pip freeze` in `dependency-inventory.txt` is the build machine.
It includes an unrelated editable `klein-protocol==1.0.0a0`. The wheel is
built with build isolation and does not import that tree.

## Boundaries

- No pour was run. Rehearsal manifests stay `result=not_run`.
- `physical_execution_proved` is false.
- No hardware attestation is claimed.
- The installer is not code-signed.
- Pin maps stay unassigned. No board was flashed and no device port was opened.
- The pull request was not merged.
- No tag was created by this seal.
- PyPI was not uploaded.

## Publication

When the author approves, create the prerelease from a checkout that still
has `dist/release/` and the announcement file. The tag target is the
artifact source, not `main` and not the handoff commit:

```
gh release create v1.0.0a3 dist/release/klein_protocol-1.0.0a3-py3-none-any.whl dist/release/klein_protocol-1.0.0a3.tar.gz dist/release/KleinStudio-1.0.0a3-setup.exe dist/release/klein-verifier-rs.exe dist/release/kcp-sdk-examples-1.0.0a3.zip dist/release/kcp-conformance-kit-1.0.0a3.zip dist/release/SHA256SUMS.txt dist/release/dependency-inventory.txt --repo at1deer/Klein-Conformance-Protocol --prerelease --target 5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5 --title "KCP 1.0.0a3" --notes-file docs/RELEASE_1.0.0a3_ANNOUNCEMENT.md
```

That command was not run. `gh pr merge` was not run. `twine upload` was not
run and is not part of this prerelease.
