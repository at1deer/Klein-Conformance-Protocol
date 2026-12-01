# Assemble the 1.0.0a3 candidate from one committed source tree.
# Run from a clean checkout of the commit being qualified.
# Products land in dist/release and are not committed.

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root
$Release = Join-Path $Root "dist\release"
$Version = "1.0.0a3"

git diff --quiet
if ($LASTEXITCODE -ne 0) { throw "The source tree has uncommitted changes." }
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) { throw "The source tree has staged changes." }
$Commit = (git rev-parse HEAD).Trim()

if (Test-Path $Release) { Remove-Item -Recurse -Force $Release }
New-Item -ItemType Directory -Force -Path $Release | Out-Null

$env:PYTHONPATH = $null
py -3.12 -m pip install --disable-pip-version-check build
py -3.12 -m build --outdir $Release

$Cargo = Join-Path $env:USERPROFILE ".cargo\bin\cargo.exe"
$env:PATH = "$(Split-Path $Cargo);$env:PATH"
& $Cargo build --release --locked --offline --manifest-path (Join-Path $Root "verifiers\rust\Cargo.toml")
Copy-Item (Join-Path $Root "verifiers\rust\target\release\klein-verifier-rs.exe") (Join-Path $Release "klein-verifier-rs.exe")

$SdkStage = Join-Path $Release "sdk-stage"
New-Item -ItemType Directory -Force -Path $SdkStage | Out-Null
Copy-Item -Recurse (Join-Path $Root "examples") (Join-Path $SdkStage "examples")
Copy-Item -Recurse (Join-Path $Root "src\klein\sdk") (Join-Path $SdkStage "sdk")
Compress-Archive -Path (Join-Path $SdkStage "*") -DestinationPath (Join-Path $Release "kcp-sdk-examples-$Version.zip")
Remove-Item -Recurse -Force $SdkStage

$KitStage = Join-Path $Release "kit-stage"
New-Item -ItemType Directory -Force -Path $KitStage | Out-Null
Copy-Item -Recurse (Join-Path $Root "tests\vectors") (Join-Path $KitStage "vectors")
Copy-Item -Recurse (Join-Path $Root "schemas") (Join-Path $KitStage "schemas")
@"
KCP conformance kit $Version
Source commit: $Commit

This kit is the historical vector catalog and the schemas. Run the gates
from a checkout of the same commit:

  py -3.12 -m pytest -q --full-conformance

The kit does not contain experimental measurements.
"@ | Set-Content -Path (Join-Path $KitStage "README.txt") -Encoding utf8
Compress-Archive -Path (Join-Path $KitStage "*") -DestinationPath (Join-Path $Release "kcp-conformance-kit-$Version.zip")
Remove-Item -Recurse -Force $KitStage

& (Join-Path $Root "packaging\windows\build.ps1")
Copy-Item (Join-Path $Root "packaging\windows\output\KleinStudio-$Version-setup.exe") (Join-Path $Release "KleinStudio-$Version-setup.exe")

$Inventory = Join-Path $Release "dependency-inventory.txt"
@(
    "source_commit=$Commit"
    "python=$(py -3.12 -c 'import sys; print(sys.version)')"
    "rustc=$(rustc --version)"
    "cargo=$(cargo --version)"
    "embed_python=3.12.10"
    "embed_url=https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
    "inno_setup=user-scope Inno Setup 7"
    "installer_code_signed=false"
    "cargo_lock=verifiers/rust/Cargo.lock"
    ""
    "pip_freeze:"
) | Set-Content -Path $Inventory -Encoding utf8
py -3.12 -m pip freeze | Add-Content -Path $Inventory -Encoding utf8

$Embed = Join-Path $Root "packaging\windows\.cache\python-3.12.10-embed-amd64.zip"
if (Test-Path $Embed) {
    $EmbedHash = (Get-FileHash -Algorithm SHA256 $Embed).Hash.ToLower()
    Add-Content -Path $Inventory -Value "embed_zip_sha256=$EmbedHash" -Encoding utf8
}

$Sums = Join-Path $Release "SHA256SUMS.txt"
Get-ChildItem $Release -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" } | ForEach-Object {
    $Hash = (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower()
    "{0}  {1}" -f $Hash, $_.Name
} | Set-Content -Path $Sums -Encoding ascii
Write-Output "assembled $Commit"
