# Verify A Bundle

KCP Run Bundle v1 packages evidence into a portable `.kcprun` archive. The independent verifier
checks the evidence and trust bindings without running the simulator or conformance harness.

## Human Output

```bash
klein-verify-bundle tests/fixtures/run_bundle/valid_signed_run_with_capabilities.kcprun
```

Expected shape:

```text
Independent verifier: overall_status=pass format=zip
```

## JSON Output

```bash
klein-verify-bundle tests/fixtures/run_bundle/valid_signed_run_with_capabilities.kcprun --json
```

Use JSON output for automation. It reports verifier status, checks, bindings, and trusted key ids.

## Set the verification scope explicitly

```bash
klein-verify-bundle tests/fixtures/run_bundle/valid_signed_run_with_capabilities.kcprun --require-backend-capabilities --json
klein-verify-bundle MEMBER.kcprun --trust-policy OPERATOR_POLICY.json --json
```

The first command requires an applicable, checked capability declaration. The
second uses an operator-supplied policy for verification rather than relying on
the policy shipped with the archive. The JSON bindings distinguish `bundled`
from `externally_supplied`; choosing a file that merely repeats the supplied
policy does not independently establish trust. The bundled policy remains an
integrity-checked archive member. A failed supporting check cannot be promoted
to an overall pass. Unsupported inputs or required checks that cannot be
evaluated do not prove conformance.

## What Is Checked

The verifier checks:

- bundle schema;
- bundle entry hashes;
- artifact hash binding;
- HAIL canonicalization;
- lifecycle completeness;
- HAIL chain digest;
- Run Manifest signature;
- Trust Policy authorization;
- Backend Identity Registry resolution;
- signed registry provenance;
- signed Backend Capability Declaration;
- conformance level references and dependency closure.

## What Is Not Checked

Current alpha bundle verification does not check:

- physical truth;
- hardware execution;
- real sensor proof;
- trusted timestamp proof;
- hardware attestation proof or TPM/TEE verification.

A passing bundle means the packaged evidence and declared trust bindings are valid under current
alpha rules. It does not mean a physical substrate executed the run.

## Evidence and externally chosen trust

By default, bundled policy data permits a **bundle-relative** integrity and
signature check; it is not a trust anchor chosen independently by the
receiver. The JSON field `bindings.trust_policy_source` distinguishes
`bundled`, `externally_supplied` and `not_evaluated`. For an externally
supplied policy, get it through a separate trusted route and pass it
explicitly:

```bash
klein-verify-bundle evidence.kcprun --trust-policy /trusted/author-policy.json
```

The option replaces the policy used for signature authorization and
capability checks; the original bundled bytes are still integrity checked.
An external policy is not sufficient by itself if it delegates trust to
registry key material supplied by the bundle. Configure independent
registry provenance (including a separately anchored registry authority and
`--require-signed-registry`), or evaluate the policy's direct trust scope.
`--require-backend-capabilities` rejects a bundle with no declaration.
An invalid supplied declaration or asserted unsupported conformance level
also fails. The conformance-level list indicates catalog/reference
validation of the declaration, not hardware tests.

Bundle verification admits unencrypted stored or deflated ZIP entries,
at most 64 scanned members, at most 64 MiB of stored archive or uncompressed
declared content, and a 1 MiB `bundle.json` manifest. Directory form also
rejects nonregular members and symlinks. There is no promise that an
actively changing directory is a stable snapshot; use an immutable archive
for that purpose.
