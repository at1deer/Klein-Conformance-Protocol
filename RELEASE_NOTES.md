# KCP 1.0.0a2 — The Last Equation

This scoped alpha adds a finite planning instrument for paying for a declared
reversible preparation, choosing a bounded set of primary programs, and
checking an independently budgeted correction channel. It retains the
original route-cost planner. Nothing here certifies hardware or establishes
that physical execution occurred.

From the release source tree, in a Python 3.10–3.12 virtual environment:

```sh
python -m pip install '.[dev,crypto]'
klein-tcc plan examples/tcc/correctable-blind.json --certificate correctable.json
klein-tcc verify examples/tcc/correctable-blind.json correctable.json
python tools/verify_tae_release.py --out ../tae-cli-evidence
python tools/replay_tae.py --out ../tae-historical-evidence
```

The TCC CLI will not overwrite an existing certificate file. Its certificate
proves feasibility in the supplied planning model only; search failure under a
resource cap is inconclusive. The mathematical minimum reported for the
20-site study is a distinct claim, proved and checked by an independent
finite oracle in [TAE-009](research/tae/TAE-009.md), not asserted by a
feasibility witness. The worked system is DMF-inspired, not a physical
microfluidic test or a new device adapter.

The existing independent KCP bundle verifier now carries lower-layer failure
into the final verdict, reports policy provenance, and supports requiring
declared capabilities. A consistent bundle that supplies its own trust
policy is not equivalent to trust selected by the verifier's operator. Rust
parity refers to the existing run-bundle and canonicalization scope, not new
TCC certificate support or equality of every diagnostic.

See [the research ledger](research/tae/LEDGER.md) for historical negative
results, and [the release ledger](research/tae/RELEASE-LEDGER.md) for the
current scope and reproducibility gates.

---

# KCP Core Evidence/Execution Alpha - 1.0.0a0

## Public-alpha mirror patch

Following two fresh-clone reviews of the public mirror, this patch restores release-safe
artifacts that an external reviewer found missing, mis-declared, or under-documented.
No protocol features, HAIL semantics, v1 vector intent, or claim boundaries changed.

- Anchored the setuptools `MANIFEST` entry in `.gitignore` to `/MANIFEST`. The unanchored
  rule was matching every `manifest/` directory on case-insensitive filesystems, so the
  public mirror was shipping without the per-vector signed-manifest fixtures.
- Restored signed-manifest vector fixtures (`manifest/run_manifest_signed.json` and
  `manifest/trust_policy.json`) for `012_hard_signed_run_manifest`,
  `N020_signed_manifest_tampered_payload`, `N021_signed_manifest_untrusted_key`, and
  `N022_signed_manifest_wrong_hail_digest`. Without these, suite integrity reported 8
  issues and v1 conformance reported 49/53, with N020/N021/N022 failing for missing-file
  reasons rather than their intended tamper / untrusted-key / wrong-HAIL-digest semantics.
- Restored `tests/fixtures/run_bundle/valid_signed_run_dir/manifest/run_manifest.json`
  so the directory-format Run Bundle fixture is complete.
- Rewrote stale declared `sha256` references that were CRLF-poisoned during fixture
  generation on Windows. Without this fix, `klein-recorded-run validate` fails on Linux
  fresh clones with `RAW_DEVICE_LOG_HASH_MISMATCH`, and
  `test_run_bundle_verify_zip_and_directory_match_result_schema` fails with
  `RUN_BUNDLE_MISSING_ENTRY`. The Windows `autocrlf=true` smudge was masking these
  mismatches in the working tree only. Fixed fields:
  - `raw_device_logs[0].sha256` in `dmf_dry_run_recorded_run/recorded_run.json`,
    `mock_recorded_run/recorded_run.json`, and `opendrop_dry_run_recorded_run/recorded_run.json`;
  - `hashes.run_manifest` and `hashes.trust_policy` in
    `tests/fixtures/run_bundle/valid_signed_run_dir/bundle.json`.
- Re-normalized affected text fixtures to LF so working-tree byte-level checks match the
  committed blob bytes on every platform.
- Documented the Rust verifier's required toolchain: the committed `Cargo.lock` is
  lockfile v4 and several dependencies require `edition2024`. Validated with
  `cargo 1.95.0`; the Ubuntu 24.04 distro-packaged `cargo 1.75` is too old. See
  `verifiers/rust/README.md`, `docs/VALIDATION_MATRIX.md`, `README.md`,
  `examples/public-alpha/DEMO_COMMANDS.md`, and `examples/public-alpha/EXPECTED_OUTPUTS.md`.

## Summary

This is the first public alpha of the Klein Conformance Protocol evidence and verification stack.
It packages the current KCP core, DMF/EWOD simulator profile, trust/bundle/verifier machinery,
dry-run adapter skeletons, and public demo assets into a release-candidate state.

KCP is an evidence, conformance, and verification protocol stack for physical-substrate execution
attempts under uncertainty. This alpha verifies evidence artifacts and declared bindings. It does
not prove physical execution.

## What Works

- HAIL v1 event validation.
- Canonical JSON/JCS hashing for evidence and artifact binding.
- HAIL chain digests.
- Signed Run Manifest v1.
- Trust Policy v1.
- Backend Identity Registry v1.
- Signed registry provenance.
- Signed Backend Capability Declaration v1.
- Conformance Levels Matrix v1 catalog.
- `.kcprun` Run Bundle v1 packaging and verification.
- Python independent verifier.
- Rust verifier slice over cross-language fixtures and bundle checks.
- DMF/EWOD simulator profile alpha.
- `.klein` Project v1 and `.kleinc` Container v1 artifact schemas.
- Runbook v1 and Execution Trace v1.
- ECRP contract and one simulator-only recovery success path.
- Observation v1 simulator snapshots.
- HIL Readiness v1.
- Recorded Device Run v1.
- Generic DMF dry-run adapter.
- OpenDrop/EWOD dry-run adapter skeleton.
- OpenDrop Transport Planning v1 with disabled transport configs and deterministic dry-run command
  stream fixtures.
- Current-alpha OpenDrop schemas enforce the same no-hardware policy as runtime validators.
- Trusted Timestamp Profile v1 stub with mock/local timestamp profile and token validation.
- Attestation Profile v1 stub with none/mock attestation profile and statement validation.
- Public demo package under `examples/public-alpha/`.

## What Does Not Work / Non-Claims

This alpha does not claim:

- hardware support;
- HIL execution;
- physical truth proof;
- real OpenDrop control;
- OpenDrop serial hardware transport;
- sensor proof;
- trusted timestamp proof or external timestamp authority verification;
- hardware attestation proof, hardware identity proof, or TPM/TEE verification;
- production certification.

These are target or future claims and remain explicit non-claims for this alpha.

## Validation Summary

Current expected validation results:

- Python tests: `439 passed, 3 skipped`.
- V1 conformance: `53 total`, `53 passed`, `0 failed`.
- V1 negative conformance: `32 total`, `32 passed`, `0 failed`.
- Conformance catalog: `39 levels`.
- Rust fixtures: `106 fixtures passed`, `0 failed`.
- Legacy report-only corpus: `120 total`, `2 passed`, `118 failed`, expected exit code `1`.

## Recommended Release Assets

Recommended release assets include:

- source distribution: `dist/klein_protocol-1.0.0a0.tar.gz`;
- wheel: `dist/klein_protocol-1.0.0a0-py3-none-any.whl`;
- clean repo zip generated by `klein-export-clean-repo`;
- demo bundle: `tests/fixtures/run_bundle/valid_signed_run_with_capabilities.kcprun`;
- demo recorded-run package: `tests/fixtures/recorded_run/opendrop_dry_run_recorded_run`;
- OpenDrop transport planning fixtures:
  `tests/fixtures/backends/dmf/opendrop/opendrop_transport_none.json` and
  `tests/fixtures/backends/dmf/opendrop/command_stream_minimal.jsonl`;
- validation transcript: `examples/public-alpha/VALIDATION_TRANSCRIPT.md`;
- Rust verifier source: `verifiers/rust/`;
- fixture index: `tests/fixtures/cross_language/fixtures.json`.

## Known Limitations

- The authoritative v1 suite is under `tests/vectors/v1`; the legacy corpus remains report-only.
- Current trust is local/test trust policy, not global PKI.
- Current observations are simulator-backed snapshots, not hardware sensor evidence.
- Current adapters are dry-run/mock skeletons, not hardware drivers.
- Current recorded runs are mock/dry-run archives with `hardware_claimed: false`.
- OpenDrop transport planning is independently written; KCP does not copy or vendor
  GaudiLabs/OpenDrop firmware or controller code. Future hardware integration requires license
  compatibility review before copying or deriving from GPL-licensed code.
- Future OpenDrop serial hardware transport requires a later schema/profile or explicit unsafe mode;
  the current alpha schema rejects active hardware configuration.
- Trusted timestamp proof and hardware attestation proof are not implemented; only mock/local
  timestamp profile/token and none/mock attestation profile/statement stub validation exists.
- `tests/fixtures/crypto/backend_test_ed25519_private.pem` is an intentional public deterministic
  test fixture key only, not a production signing or backend identity key.

## Future Work Items

- Manual alpha release tag decision.
- External timestamp authority / RFC 3161-like validation beyond the mock/local timestamp stub.
- Real hardware attestation validation beyond the none/mock attestation stub.
- Real OpenDrop transport with hardware access.
- Hardware source semantics.
- Physical proof under an explicit threat model.
