# Launchpad ledger

Daybreak is closed at `af7c5f6621c5d52d8d073402568f4fe36256c309`.
This ledger qualifies that platform for publication and prepares the first
physical experiment. It does not open another research campaign.

## LP-001 — Signed portable execution packages

Status: COMPLETE

Commit: `95f3c9cf0d48088daa933a213b4b36acb289ab57`

Implementation:

- `signature.json` is `klein.execution.package.signature.v1`. It signs the canonical package manifest, which already binds every packed record by digest.
- `sign_package` can sign with Ed25519 or ML-DSA-44. Python verifies through `cryptography`. Rust verifies Ed25519 through `ed25519-dalek` and ML-DSA-44 through `fips204`. A rejected algorithm is not tried as another algorithm.
- An external trust policy authorizes the package only when the signature verifies, the key is trusted and unrevoked, the policy is an independent authority, and the policy's required stages passed. `ok` remains structural consistency. `authorized` is separate.
- An unsigned package still verifies. A packed trust anchor still cannot authorize it. `.kcpb` and `.kcprun` stay on their own verifiers.

Tests:

- `tests/test_package_signature.py` covers manifest substitution, member substitution, an unauthorized signer, a revoked key, an algorithm downgrade, and an invalid signature. Python and Rust agree.
- `tests/test_package_parity.py` and `tests/test_execution_package.py` still pass.

Limitations:

- The signature binds the manifest content. It does not bind the archive container's compression bytes.
- Authorization requires the caller to supply the trust policy. The package does not carry one.

Next action: LP-002, release qualification.

## LP-002 — Release qualification

Status: COMPLETE

Qualified source: `a2c753c1e8d958817f515d697f8b19a7dd109ed6`

Tests on that commit, with `PYTHONPATH=src` and Python 3.12.10:

- `py -3.12 -m pytest -q --tb=line --full-conformance`: 598 passed, 5 skipped, 44.58s. The five skips are the historical smoke vectors, which stay skipped while the full positive, negative, and summary gates run.
- `cargo test --locked --offline`: 14 library tests and 13 cross-language tests passed.

Artifacts, built by `packaging/release/assemble.ps1` from that clean commit into `dist/release/`:

- `klein_protocol-1.0.0a3-py3-none-any.whl`
- `klein_protocol-1.0.0a3.tar.gz`
- `KleinStudio-1.0.0a3-setup.exe` (not code-signed)
- `klein-verifier-rs.exe`
- `kcp-sdk-examples-1.0.0a3.zip`
- `kcp-conformance-kit-1.0.0a3.zip`
- `dependency-inventory.txt`
- `SHA256SUMS.txt`

Checksums: `docs/RELEASE_1.0.0a3_CHECKSUMS.txt`.
`docs/A3_CANDIDATE_CHECKSUMS.txt` is superseded. Those older values described commit `970d6e7`.
Dependency pins: `docs/RELEASE_1.0.0a3_DEPENDENCIES.md`.
Rust inputs are pinned by `verifiers/rust/Cargo.lock`. The installer runtime is official CPython 3.12.10 embeddable, SHA-256 `4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3`.

Installed-software checks, both outside this repository and with `PYTHONPATH` unset:

- The wheel, with the crypto extra, ran `klein demo` and printed `physical_execution_proved=false`.
- The unsigned installer was installed to a temporary directory, ran the same demonstration from its embedded interpreter, and was uninstalled.

A second demonstration into a directory that already holds an execution journal is refused. The journal is not truncated. That refusal is commit `a2c753c`.

Limitations:

- The installer is not code-signed.
- Python dependency ranges are pinned by the recorded resolution, not by a lockfile inside the wheel.
- These artifacts are a qualification candidate. They are not a published release.

Next action: LP-003, First Contact host emulator.
