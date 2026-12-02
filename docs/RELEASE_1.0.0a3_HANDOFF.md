# 1.0.0a3 publication handoff

Artifact source: `5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5`

Branch: `development/kcp-platform`

Pull request: https://github.com/at1deer/Klein-Conformance-Protocol/pull/1

CI: https://github.com/at1deer/Klein-Conformance-Protocol/actions/runs/46763554274 (success, 22 jobs)

This handoff does not merge the pull request, does not create a tag, and
does not publish a release. The `v1.0.0a2` tag stays where it is.

The previous handoff named `8a61a50abfdbbdc87660b67ac0fb09a023221f35`.
That commit failed CI and is not the sealed source.

## Artifacts

Built by `packaging/release/assemble.ps1` into `dist/release/` from a clean
checkout of the artifact source. These files are gitignored.

| File | SHA-256 |
| --- | --- |
| `klein_protocol-1.0.0a3-py3-none-any.whl` | `46533000ec974a1fc4c47d0a84ced5d57044783778bb0b00539b28a7e587758c` |
| `klein_protocol-1.0.0a3.tar.gz` | `0d520b512655b2a0ddb99a34605e893a7cf14133c45bbfd2467cdb161a41b833` |
| `KleinStudio-1.0.0a3-setup.exe` | `8d66dabbb7c7e72249f0d8d7e7a19039299a9e6edd1a4dc88cbb720c959a318e` |
| `klein-verifier-rs.exe` | `00f1f6e352b48ddf6254f23652469dadbbe6d8b67ee8f07558e06bdb6c8516b1` |
| `kcp-sdk-examples-1.0.0a3.zip` | `6cceae3a882e711c8a3d0f02a28698e8865d5166e29d4cc313dc32c88ce9d124` |
| `kcp-conformance-kit-1.0.0a3.zip` | `2a8db3bc0206d0ef885241251a754712f23d76aab28d7ce0f4adfee06a29ff29` |
| `dependency-inventory.txt` | `00fd2473b03657a8cf6db978053780ffbcef6e19b7707539c5ed29f6664c8126` |
| `SHA256SUMS.txt` | `ff16181a7f05b22cb0374b13a6fac537513ccbb8b1020c66d8cc6996bac4caa9` |

The product list, without the manifest's own digest, is
`docs/RELEASE_1.0.0a3_CHECKSUMS.txt`. Dependency pins are
`docs/RELEASE_1.0.0a3_DEPENDENCIES.md`. The dossier is
`docs/RELEASE_1.0.0a3_DOSSIER.md`. The prerelease text is
`docs/RELEASE_1.0.0a3_ANNOUNCEMENT.md`. The Windows installer is not
code-signed.

## Tests

The release gate is the GitHub matrix above. Locally, on this source,
`py -3.12 -m pytest -q --tb=line --full-conformance` reported 606 passed
and 5 skipped. The five skips are the historical smoke vectors.

Outside the repository, with `PYTHONPATH` unset, the wheel and the unsigned
installer each ran `klein demo` and printed `physical_execution_proved=false`.
The installer was uninstalled afterward.

## Known limitations

- No physical pour has been run. First Contact rehearsal manifests stay `not_run`.
- Pin maps are unassigned. No board was flashed and no device port was opened.
- `idf.py`, `arduino-cli`, PlatformIO, and `ufbt` are not installed here. The firmware reference was compiled as a host program.
- The installer is not code-signed.
- A second `klein demo` into a directory that already holds a journal is refused. The journal is kept.
- A signed `.kcpp` manifest authorizes the package only when the caller supplies an independent trust policy. A valid signature is not authorization by itself.
- ECDSA RFC 3161 tokens are rejected by name. An attestation verifier cannot set `hardware_root`.
- Python dependency ranges are pinned by the recorded resolution, not by a lockfile inside the wheel.
- Uninstall can leave bytecode created at runtime.

## Publication commands

These commands were not run.

The tag must target the artifact source. Do not pass `--target main`. Do
not let GitHub tag the handoff commit or a later merge commit. Include the
checksum manifest and the dependency inventory as assets. Do not upload to
PyPI as part of this prerelease.

```
gh release create v1.0.0a3 dist/release/klein_protocol-1.0.0a3-py3-none-any.whl dist/release/klein_protocol-1.0.0a3.tar.gz dist/release/KleinStudio-1.0.0a3-setup.exe dist/release/klein-verifier-rs.exe dist/release/kcp-sdk-examples-1.0.0a3.zip dist/release/kcp-conformance-kit-1.0.0a3.zip dist/release/SHA256SUMS.txt dist/release/dependency-inventory.txt --repo at1deer/Klein-Conformance-Protocol --prerelease --target 5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5 --title "KCP 1.0.0a3" --notes-file docs/RELEASE_1.0.0a3_ANNOUNCEMENT.md
```

`gh pr merge` is a separate decision and was not run. `twine upload` was
not run.

The release files exist only in the local `dist/release/` directory from
the build of `5f5bb1a`. A later documentation commit does not change those
bytes.
