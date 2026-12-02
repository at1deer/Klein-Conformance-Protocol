# 1.0.0a3 dependency inventory

Source commit: `5f5bb1a41e75c0d4fc5339082e36c0b4f83a32d5`

The isolated pins below were resolved again for this seal, from the wheel
in a clean virtual environment. They match the earlier resolution. The
build-machine freeze is the sealed `dependency-inventory.txt`.

The wheel and source distribution were built with `py -3.12 -m build`, which
uses an isolated build environment. They do not import the build machine's
editable checkout.

## Pinned build inputs

| Input | Pin |
| --- | --- |
| CPython used to build | 3.12.10 (`tags/v3.12.10:0cc8128`) |
| Embedded installer runtime | official `python-3.12.10-embed-amd64.zip` |
| Embed archive SHA-256 | `4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3` |
| rustc | 1.95.0 (`59807616e`, 2026-04-14) |
| cargo | 1.95.0 (`f2d3ce0bd`, 2026-03-21) |
| Rust crate pin | `verifiers/rust/Cargo.lock`, built `--locked --offline` |
| Inno Setup | user-scope Inno Setup 7. The installer is not code-signed. |
| Python package pins | `pyproject.toml` ranges, resolved below |

## Runtime resolved for the wheel and the installer

A clean virtual environment and the installer's embedded site-packages both resolved:

- `klein-protocol==1.0.0a3`
- `pydantic==2.14.4`
- `pydantic-core==2.50.5`
- `numpy==1.26.4`
- `networkx==3.7`
- `cryptography==50.0.2`
- `jsonschema==4.26.0`
- `rfc3161ng==2.1.3`
- `cffi==2.1.1`
- `pycparser==3.12`
- `pyasn1==0.6.5`
- `pyasn1-modules==0.4.2`
- `python-dateutil==4.0.0`
- `requests==2.34.2`
- `annotated-types==0.8.0`
- `attrs==26.1.0`
- `certifi==2026.11.20`
- `charset-normalizer==3.5.3`
- `idna==3.20`
- `jsonschema-specifications==2025.9.1`
- `referencing==0.37.0`
- `rpds-py==2026.9.1`
- `typing-extensions==4.16.0`
- `typing-inspection==0.4.5`
- `tzdata==2026.6`
- `urllib3==2.8.0`

The installer also contains `pip==26.3`. Cryptography, jsonschema, and rfc3161ng are the `crypto` extra. NumPy is pinned below 2.

## Build-machine freeze

`py -3.12 -m pip freeze` on the machine that ran the assembly script is the list below. It includes tools and packages that are not dependencies of the wheel. `py -3.12 -m build` does not use this environment to compile the package.

```
annotated-types==0.7.0
anyio==4.13.0
ast_serialize==0.3.0
attrs==26.1.0
beautifulsoup4==4.14.3
build==1.5.0
certifi==2026.4.22
cffi==2.1.1
charset-normalizer==3.4.7
colorama==0.4.6
coverage==7.14.0
cryptography==50.0.2
distro==1.9.0
docutils==0.22.4
git-filter-repo==2.47.0
h11==0.16.0
httpcore==1.0.9
httpx==0.28.1
id==1.6.1
idna==3.13
iniconfig==2.3.0
jaraco.classes==3.4.0
jaraco.context==6.1.2
jaraco.functools==4.4.0
jiter==0.14.0
jsonschema==4.26.0
jsonschema-specifications==2025.9.1
keyring==25.7.0
klein-protocol==1.0.0a0 (editable, d:\!klein\klein-conformance)
librt==0.11.0
lxml==6.1.0
markdown-it-py==4.2.0
mdurl==0.1.2
more-itertools==11.0.2
mpmath==1.3.0
mypy==2.1.0
mypy_extensions==1.1.0
networkx==3.6.1
nh3==0.3.5
numpy==1.26.4
openai==2.35.1
packaging==26.2
pathspec==1.1.1
pillow==12.2.0
pluggy==1.6.0
pyasn1==0.6.5
pyasn1_modules==0.4.2
pycparser==3.12
pydantic==2.13.4
pydantic_core==2.46.4
Pygments==2.20.0
pypdf==6.16.1
pyproject_hooks==1.2.0
pytest==9.0.3
pytest-cov==7.1.0
python-dateutil==4.0.0
pywin32-ctypes==0.2.3
PyYAML==6.0.3
readme_renderer==44.0
referencing==0.37.0
requests==2.33.1
requests-toolbelt==1.0.0
rfc3161ng==2.1.3
rfc3986==2.0.0
rich==15.0.0
rpds-py==0.30.0
ruff==0.15.13
sniffio==1.3.1
soupsieve==2.8.3
sympy==1.14.0
tqdm==4.67.3
twine==6.2.0
typing-inspection==0.4.2
typing_extensions==4.15.0
tzdata==2026.6
urllib3==2.6.3
```
