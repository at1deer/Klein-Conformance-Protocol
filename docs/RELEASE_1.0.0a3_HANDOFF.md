# 1.0.0a3 publication handoff

Source commit for the artifacts: `8a61a50abfdbbdc87660b67ac0fb09a023221f35`

Branch: `development/kcp-platform`

Pull request: https://github.com/at1deer/Klein-Conformance-Protocol/pull/1

This handoff does not merge the pull request and does not publish a release.
The `v1.0.0a2` tag stays where it is.

## Artifacts

Built by `packaging/release/assemble.ps1` into `dist/release/` on the build machine. These files are gitignored.

| File | SHA-256 |
| --- | --- |
| `klein_protocol-1.0.0a3-py3-none-any.whl` | `692c415db848a12fe250f12942742f760bba9f4e257af9e5d7993590ead80aa4` |
| `klein_protocol-1.0.0a3.tar.gz` | `b8b86bdcc55e84a8adfbf49d4eb38c05bdabea791ee103431ef78d2c39ee56ea` |
| `KleinStudio-1.0.0a3-setup.exe` | `34f8f6d60ac6067253417cb578e510edcc9a4e608b56ec5b0b113f6a1190a682` |
| `klein-verifier-rs.exe` | `00f1f6e352b48ddf6254f23652469dadbbe6d8b67ee8f07558e06bdb6c8516b1` |
| `kcp-sdk-examples-1.0.0a3.zip` | `6cceae3a882e711c8a3d0f02a28698e8865d5166e29d4cc313dc32c88ce9d124` |
| `kcp-conformance-kit-1.0.0a3.zip` | `b58e10509e2a13054ce2330b20e257311ac9be8064e3e1e3a9ad9806218b01ca` |
| `dependency-inventory.txt` | `d5b6e2e8a599c91dcdd2555a7b18ee1746b8a9e15ace4940cae7fd4ccf5ea0ff` |

The same list is `docs/RELEASE_1.0.0a3_CHECKSUMS.txt`. Dependency pins are `docs/RELEASE_1.0.0a3_DEPENDENCIES.md`. The Windows installer is not code-signed.

## Tests

On commit `8a61a50`, Python 3.12.10, `PYTHONPATH=src`:

`py -3.12 -m pytest -q --tb=line --full-conformance` — 606 passed, 5 skipped, 54.39s.

The five skips are the historical smoke vectors. The full positive, negative, and summary gates ran.

The Rust verifier sources are unchanged since the locked `cargo test --offline` run recorded in the Launchpad ledger. The verifier SHA-256 above matches that binary.

Outside the repository, with `PYTHONPATH` unset, the wheel and the unsigned installer each ran `klein demo` and printed `physical_execution_proved=false`. The installer was uninstalled afterward.

## Known limitations

- No physical pour has been run. First Contact manifests stay `not_run`.
- Pin maps are unassigned. No board was flashed and no device port was opened.
- `idf.py`, `arduino-cli`, PlatformIO, and `ufbt` are not installed here. The firmware reference was compiled as a host program.
- The installer is not code-signed.
- A second `klein demo` into a directory that already holds a journal is refused. The journal is kept.
- A signed `.kcpp` manifest authorizes the package only when the caller supplies an independent trust policy. A valid signature is not authorization by itself.
- ECDSA RFC 3161 tokens are rejected by name. An attestation verifier cannot set `hardware_root`.
- Python dependency ranges are pinned by the recorded resolution, not by a lockfile inside the wheel.

## Publication commands

These commands were not run. Run them only after the author approves a merge and a release. Do not move `v1.0.0a2`.

```
gh pr merge 1 --repo at1deer/Klein-Conformance-Protocol --merge

gh release create v1.0.0a3 dist/release/klein_protocol-1.0.0a3-py3-none-any.whl dist/release/klein_protocol-1.0.0a3.tar.gz dist/release/KleinStudio-1.0.0a3-setup.exe dist/release/klein-verifier-rs.exe dist/release/kcp-sdk-examples-1.0.0a3.zip dist/release/kcp-conformance-kit-1.0.0a3.zip --title "KCP 1.0.0a3" --notes-file docs/RELEASE_1.0.0a3_HANDOFF.md --target main

py -3.12 -m twine upload dist/release/klein_protocol-1.0.0a3-py3-none-any.whl dist/release/klein_protocol-1.0.0a3.tar.gz
```

The release files exist only in the local `dist/release/` directory from the build of `8a61a50`. A later documentation commit does not change those bytes.
