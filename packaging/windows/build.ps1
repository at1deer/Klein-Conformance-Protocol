# Build a self-contained Klein Studio installer.
# Requires Inno Setup 7 (ISCC.exe) and the official Python 3.12 embeddable runtime.
# The embedded interpreter is a real python.exe, so the backend subprocess can
# use it as an interpreter. A frozen executable must not be treated as one.

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Work = Join-Path $PSScriptRoot "build"
$Payload = Join-Path $PSScriptRoot "payload"
$Cache = Join-Path $PSScriptRoot ".cache"
$PythonVersion = "3.12.10"
$EmbedName = "python-$PythonVersion-embed-amd64.zip"
$EmbedUrl = "https://www.python.org/ftp/python/$PythonVersion/$EmbedName"
$GetPipUrl = "https://bootstrap.pypa.io/get-pip.py"
$Iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 7\ISCC.exe"
if (-not (Test-Path $Iscc)) {
    throw "ISCC.exe was not found at $Iscc"
}

New-Item -ItemType Directory -Force -Path $Cache, $Work | Out-Null
if (Test-Path $Payload) { Remove-Item -Recurse -Force $Payload }
New-Item -ItemType Directory -Force -Path $Payload | Out-Null

$EmbedZip = Join-Path $Cache $EmbedName
if (-not (Test-Path $EmbedZip)) {
    Invoke-WebRequest -Uri $EmbedUrl -OutFile $EmbedZip
}
$Runtime = Join-Path $Payload "runtime"
New-Item -ItemType Directory -Force -Path $Runtime | Out-Null
Expand-Archive -Path $EmbedZip -DestinationPath $Runtime -Force

$Pth = Get-ChildItem -Path $Runtime -Filter "python*._pth" | Select-Object -First 1
if (-not $Pth) { throw "The embeddable runtime has no ._pth file." }
@"
python312.zip
.
Lib\site-packages
import site
"@ | Set-Content -Path $Pth.FullName -Encoding ascii

$GetPip = Join-Path $Cache "get-pip.py"
if (-not (Test-Path $GetPip)) {
    Invoke-WebRequest -Uri $GetPipUrl -OutFile $GetPip
}
$Python = Join-Path $Runtime "python.exe"
& $Python $GetPip
if ($LASTEXITCODE -ne 0) { throw "pip installation failed" }
$Wheels = Join-Path $Cache "wheels"
if (Test-Path $Wheels) { Remove-Item -Recurse -Force $Wheels }
New-Item -ItemType Directory -Force -Path $Wheels | Out-Null
py -3.12 -m pip wheel --no-deps -w $Wheels $Root
if ($LASTEXITCODE -ne 0) { throw "wheel build failed" }
$Wheel = Get-ChildItem $Wheels -Filter "klein_protocol-*.whl" | Select-Object -First 1
if (-not $Wheel) { throw "the Klein wheel was not produced" }
& $Python -m pip install --disable-pip-version-check $Wheel.FullName "cryptography>=42" "rfc3161ng>=2.1.3,<3" "jsonschema>=4"
if ($LASTEXITCODE -ne 0) { throw "Klein installation failed" }

$Cargo = Join-Path $env:USERPROFILE ".cargo\bin\cargo.exe"
if (-not (Test-Path $Cargo)) { throw "cargo was not found" }
& $Cargo build --release --locked --manifest-path (Join-Path $Root "verifiers\rust\Cargo.toml")
if ($LASTEXITCODE -ne 0) { throw "Rust verifier build failed" }
$VerifierDir = Join-Path $Payload "verifier"
New-Item -ItemType Directory -Force -Path $VerifierDir | Out-Null
Copy-Item (Join-Path $Root "verifiers\rust\target\release\klein-verifier-rs.exe") $VerifierDir

Copy-Item -Recurse (Join-Path $Root "examples") (Join-Path $Payload "examples")
$Sdk = Join-Path $Payload "sdk"
New-Item -ItemType Directory -Force -Path $Sdk | Out-Null
Copy-Item (Join-Path $Root "src\klein\sdk\*") $Sdk
Copy-Item (Join-Path $Root "specs\wire\kcp-wire-v1.md") $Sdk
Copy-Item (Join-Path $Root "schemas\kcp-wire-v1.schema.json") $Sdk

@"
@echo off
"%~dp0runtime\python.exe" -m klein.platform.cli %*
"@ | Set-Content -Path (Join-Path $Payload "klein.cmd") -Encoding ascii

$Site = Join-Path $Runtime "Lib\site-packages"
Get-ChildItem -Path $Site -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem -Path $Site -Recurse -Directory -Filter "tests" | Remove-Item -Recurse -Force

& $Iscc (Join-Path $PSScriptRoot "klein-studio.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC failed" }
Write-Output "Installer: $(Join-Path $PSScriptRoot 'output\KleinStudio-1.0.0a3-setup.exe')"
