"""A signed package manifest is not the same thing as authorization."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA44PrivateKey

from klein.crypto.agility import ED25519, MLDSA44, public_key_b64
from klein.platform.bundle import file_digest
from klein.platform.package import sign_package, verify_package, write_package
from klein.transition.examples import recovery_contract
from klein.transition.planner import solve_contract

RUST_MANIFEST = Path("verifiers/rust/Cargo.toml")


def _cargo() -> str:
    cargo = shutil.which("cargo")
    if cargo is None:
        candidate = Path.home() / ".cargo" / "bin" / ("cargo.exe" if sys.platform == "win32" else "cargo")
        if candidate.is_file():
            cargo = str(candidate)
    if cargo is None:
        pytest.skip("cargo is not available")
    return cargo


def _rust(path: Path, policy: Path | None = None) -> dict[str, object]:
    command = [_cargo(), "run", "--locked", "--offline", "--quiet", "--manifest-path", str(RUST_MANIFEST), "--", "verify-package", str(path)]
    if policy is not None:
        command.extend(["--trust-policy", str(policy)])
    completed = subprocess.run(command, check=False, text=True, capture_output=True)
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout)
    assert isinstance(report, dict)
    return report


def _agree(path: Path, policy: Path | None = None) -> dict[str, object]:
    python = verify_package(path, policy)
    rust = _rust(path, policy)
    assert rust["ok"] is python["ok"]
    assert rust["authorized"] is python["authorized"]
    assert rust["physical_execution_proved"] is False
    left = {claim["name"]: claim for claim in python["claims"]}
    right = {claim["name"]: claim for claim in rust["claims"]}
    assert left.keys() == right.keys()
    for name, claim in left.items():
        assert right[name]["verdict"] == claim["verdict"], name
        assert right[name]["reason"] == claim["reason"], name
    return python


def _package(tmp_path: Path) -> Path:
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    path = tmp_path / "package.kcpp"
    write_package(
        path,
        {
            "contract": json.dumps(contract.model_dump(mode="json")).encode("utf-8"),
            "certificate": json.dumps(certificate.model_dump(mode="json")).encode("utf-8"),
        },
    )
    return path


def _policy(
    path: Path,
    public_key: str,
    *,
    algorithms: list[str],
    revoked: list[str] | None = None,
    key_id: str = "lab",
    **extra: object,
) -> Path:
    document = {
        "independent_authority": True,
        "producer_supplied": False,
        "allowed_algorithms": algorithms,
        "trusted_keys": [{"key_id": key_id, "public_key": public_key, "status": "active"}],
        "revoked_keys": revoked or [],
        "required_stages": ["member_digests", "signature"],
        **extra,
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _claim(report: dict[str, object], name: str) -> dict[str, str]:
    claims = report["claims"]
    assert isinstance(claims, list)
    found = next(claim for claim in claims if claim["name"] == name)
    assert isinstance(found, dict)
    return found


def test_an_unsigned_package_stays_structurally_checkable_and_unauthorized(tmp_path: Path) -> None:
    report = _agree(_package(tmp_path))
    assert report["ok"] is True
    assert report["authorized"] is False
    assert _claim(report, "signature")["verdict"] == "not_evaluated"
    assert _claim(report, "authorization")["reason"] == "no external trust policy was applied"


def test_ed25519_and_mldsa44_authorize_only_under_an_external_policy(tmp_path: Path) -> None:
    for profile, private in ((ED25519, Ed25519PrivateKey.generate()), (MLDSA44, MLDSA44PrivateKey.generate())):
        package = _package(tmp_path / profile)
        sign_package(package, profile=profile, private_key=private, key_id="lab")
        policy = _policy(tmp_path / f"{profile}.json", public_key_b64(profile, private), algorithms=["Ed25519", "ML-DSA-44"])
        unsigned_policy = _agree(package)
        assert unsigned_policy["authorized"] is False
        assert unsigned_policy["ok"] is True
        report = _agree(package, policy)
        assert report["ok"] is True
        assert report["authorized"] is True
        assert _claim(report, "signature")["verdict"] == "established"
        assert _claim(report, "authorization")["reason"] == "authorized"


def test_manifest_substitution_stays_consistent_and_unauthorized(tmp_path: Path) -> None:
    package = _package(tmp_path)
    private = Ed25519PrivateKey.generate()
    sign_package(package, profile=ED25519, private_key=private, key_id="lab")
    _rewrite_member(package, "contract.json", suffix=b"\n")
    policy = _policy(tmp_path / "policy.json", public_key_b64(ED25519, private), algorithms=["Ed25519"])
    report = _agree(package, policy)
    assert report["ok"] is True
    assert report["authorized"] is False
    assert _claim(report, "member_digests")["verdict"] == "established"
    assert _claim(report, "signature")["reason"] == "signature did not verify"


def test_member_substitution_breaks_the_manifest_binding(tmp_path: Path) -> None:
    package = _package(tmp_path)
    private = Ed25519PrivateKey.generate()
    sign_package(package, profile=ED25519, private_key=private, key_id="lab")
    with zipfile.ZipFile(package) as archive:
        payload = {name: archive.read(name) for name in archive.namelist()}
    payload["contract.json"] = payload["contract.json"] + b"\n"
    _write(package, payload)
    policy = _policy(tmp_path / "policy.json", public_key_b64(ED25519, private), algorithms=["Ed25519"])
    report = _agree(package, policy)
    assert report["ok"] is False
    assert report["authorized"] is False
    assert _claim(report, "member_digests")["verdict"] == "rejected"


def test_an_unauthorized_signer_and_a_revoked_key_are_refused(tmp_path: Path) -> None:
    package = _package(tmp_path)
    private = Ed25519PrivateKey.generate()
    sign_package(package, profile=ED25519, private_key=private, key_id="lab")
    stranger = _policy(
        tmp_path / "stranger.json",
        public_key_b64(ED25519, Ed25519PrivateKey.generate()),
        algorithms=["Ed25519"],
        key_id="other",
    )
    refused = _agree(package, stranger)
    assert refused["ok"] is True
    assert refused["authorized"] is False
    assert _claim(refused, "authorization")["reason"] == "signing key is not in the external trust policy"
    revoked = _policy(
        tmp_path / "revoked.json",
        public_key_b64(ED25519, private),
        algorithms=["Ed25519"],
        revoked=["lab"],
    )
    report = _agree(package, revoked)
    assert report["ok"] is True
    assert report["authorized"] is False
    assert _claim(report, "signature")["verdict"] == "established"
    assert _claim(report, "authorization")["reason"] == "key_revoked"


def test_an_algorithm_downgrade_and_a_bad_signature_do_not_fall_back(tmp_path: Path) -> None:
    package = _package(tmp_path)
    private = Ed25519PrivateKey.generate()
    sign_package(package, profile=ED25519, private_key=private, key_id="lab")
    policy = _policy(tmp_path / "mldsa.json", public_key_b64(ED25519, private), algorithms=["ML-DSA-44"])
    downgraded = _agree(package, policy)
    assert downgraded["authorized"] is False
    assert downgraded["ok"] is True
    assert "no fallback is applied" in _claim(downgraded, "signature")["reason"]
    broken = _package(tmp_path / "broken")
    document = sign_package(broken, profile=ED25519, private_key=private, key_id="lab")
    document["signature"] = ("A" if document["signature"][:1] != "A" else "B") + document["signature"][1:]
    _replace(broken, "signature.json", json.dumps(document).encode("utf-8"))
    matching = _policy(tmp_path / "ed.json", public_key_b64(ED25519, private), algorithms=["Ed25519"])
    report = _agree(broken, matching)
    assert report["ok"] is True
    assert report["authorized"] is False
    assert _claim(report, "signature")["reason"] == "signature did not verify"


def _rewrite_member(package: Path, name: str, *, suffix: bytes) -> None:
    with zipfile.ZipFile(package) as archive:
        payload = {item: archive.read(item) for item in archive.namelist()}
    payload[name] = payload[name] + suffix
    manifest = json.loads(payload["manifest.json"])
    role = next(role for role, entry in manifest["members"].items() if entry["file"] == name)
    manifest["members"][role]["sha256"] = file_digest(payload[name])
    payload["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    _write(package, payload)


def _replace(package: Path, name: str, body: bytes) -> None:
    with zipfile.ZipFile(package) as archive:
        payload = {item: archive.read(item) for item in archive.namelist()}
    payload[name] = body
    _write(package, payload)


def _write(package: Path, payload: dict[str, bytes]) -> None:
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(payload):
            archive.writestr(name, payload[name])
