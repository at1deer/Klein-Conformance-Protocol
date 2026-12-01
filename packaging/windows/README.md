# Windows installer

`build.ps1` produces `output\KleinStudio-1.0.0a3-setup.exe`.

The payload is the official Python 3.12.10 embeddable runtime from python.org,
with this package installed into it, plus the release build of
`klein-verifier-rs`. `runtime\python.exe` is a real interpreter. The host
launches the backend with that interpreter. It does not treat a frozen
executable as Python.

Inno Setup 7 compiles the installer. Install it with:

```text
winget install --id JRSoftware.InnoSetup.7 --exact --source winget --scope user --accept-package-agreements --accept-source-agreements
```

Projects are stored in `%LOCALAPPDATA%\Klein\projects`. Uninstall removes the
application directory and leaves that project folder in place.

## Licenses

The installer is built only from components that can be used without purchase.

- Klein itself is MIT.
- Python is the PSF License.
- pydantic, packaging, and pip are MIT.
- numpy and networkx are BSD.
- cryptography is Apache-2.0 or BSD.
- rfc3161ng is MIT.
- The Rust verifier dependencies in `verifiers/rust/Cargo.toml` are MIT or Apache-2.0 crates.
- Inno Setup is the JRSoftware license, which allows free use including commercial installation programs. No certificate is purchased.

PyInstaller is not used. Its bootloader exception was not needed because the embedded interpreter remains a normal Python executable.
