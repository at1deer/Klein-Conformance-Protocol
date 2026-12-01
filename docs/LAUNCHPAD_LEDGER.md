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
