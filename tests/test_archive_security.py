"""Structural consistency and authorization are different verdicts."""

from __future__ import annotations

import json
import shutil
import warnings
import zipfile
from pathlib import Path

import pytest

from klein.bundle.archive import load_bundle_source
from klein.bundle.model import RunBundleError
from klein.bundle.verify import verify_run_bundle
from klein.platform.api import execute
from klein.platform.bundle import (
    BundleError,
    build_manifest,
    ephemeral_keypair,
    load_policy,
    policy_for_key,
    sign_manifest,
    verify_platform_bundle,
    write_bundle,
)
from klein.profiles.reference import discrete_implementation
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.planner import solve_contract

FIXTURE = Path("tests/fixtures/run_bundle")


def _files(tmp_path: Path) -> dict[str, bytes]:
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, certificate, implementation)
    ran = execute(contract, executable, tmp_path / "run", backend="inprocess", true_initial="ready_l", operator_ack=True)
    run = tmp_path / "run"
    return {
        "contract.json": (run / "contract.json").read_bytes() if (run / "contract.json").exists() else _dump(contract),
        "certificate.json": _dump(certificate),
        "implementation.json": _dump(implementation),
        "executable.json": _dump(executable),
        "evidence.json": json.dumps(ran["evidence"], sort_keys=True).encode("utf-8") + b"\n",
        "journal.jsonl": (run / "journal.jsonl").read_bytes(),
    }


def _dump(value: object) -> bytes:
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return json.dumps(payload, sort_keys=True).encode("utf-8") + b"\n"


def _signed(tmp_path: Path) -> tuple[Path, dict[str, object], str]:
    files = _files(tmp_path)
    private, public, key_id = ephemeral_keypair()
    signature = sign_manifest(build_manifest(files), private, key_id)
    bundle = tmp_path / "run.kcpb"
    write_bundle(bundle, files, signature)
    policy = policy_for_key(public, key_id)
    policy["independent_authority"] = True
    policy["producer_supplied"] = False
    policy["required_stages"] = [
        "digest",
        "signature",
        "certificate_replay",
        "binding",
        "evidence_binding",
        "execution",
    ]
    return bundle, policy, key_id


def test_missing_policy_is_consistent_and_not_authorized(tmp_path: Path) -> None:
    bundle, _policy, _key = _signed(tmp_path)
    report = verify_platform_bundle(bundle, None)
    assert report["structural_ok"] is True
    assert report["ok"] is True
    assert report["authorized"] is False
    assert report["authorization"] == "not_requested"


def test_producer_key_does_not_authorize(tmp_path: Path) -> None:
    bundle, policy, _key = _signed(tmp_path)
    policy["independent_authority"] = False
    policy["producer_supplied"] = True
    report = verify_platform_bundle(bundle, policy)
    assert report["structural_ok"] is True
    assert report["authorized"] is False
    assert report["authorization"] == "producer_key_not_independent"


def test_independent_policy_authorizes_only_with_required_stages(tmp_path: Path) -> None:
    bundle, policy, key_id = _signed(tmp_path)
    report = verify_platform_bundle(bundle, policy)
    assert report["authorized"] is True
    assert report["authorization"] == "authorized"
    revoked = json.loads(json.dumps(policy))
    revoked["revoked_keys"] = [key_id]
    assert verify_platform_bundle(bundle, revoked)["authorization"] == "key_revoked"
    expired = json.loads(json.dumps(policy))
    expired["trusted_keys"][0]["not_after"] = "2000-01-01T00:00:00Z"
    assert verify_platform_bundle(bundle, expired)["authorization"] == "key_expired"
    incomplete = json.loads(json.dumps(policy))
    incomplete["required_stages"] = ["digest", "signature", "not-a-stage"]
    with pytest.raises(BundleError):
        load_policy(_write(tmp_path / "bad-stages.json", incomplete))


def test_platform_archive_rejects_hostile_members(tmp_path: Path) -> None:
    unsafe = tmp_path / "unsafe.kcpb"
    with zipfile.ZipFile(unsafe, "w") as archive:
        archive.writestr("../escape.json", b"{}")
    assert "unsafe archive path" in verify_platform_bundle(unsafe, None)["reason"]

    duplicate = tmp_path / "duplicate.kcpb"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(duplicate, "w") as archive:
            archive.writestr("manifest.json", b"{}")
            archive.writestr("manifest.json", b"{}")
    assert "duplicate archive member" in verify_platform_bundle(duplicate, None)["reason"]

    crowded = tmp_path / "crowded.kcpb"
    with zipfile.ZipFile(crowded, "w") as archive:
        for index in range(17):
            archive.writestr(f"member-{index}.json", b"{}")
    assert "member limit" in verify_platform_bundle(crowded, None)["reason"]

    extra = tmp_path / "extra.kcpb"
    with zipfile.ZipFile(extra, "w") as archive:
        archive.writestr("notes.txt", b"hello")
    assert "unexpected archive member" in verify_platform_bundle(extra, None)["reason"]

    bomb = tmp_path / "bomb.kcpb"
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("contract.json", b"\0" * 300_000)
    assert "decompression limit" in verify_platform_bundle(bomb, None)["reason"]

    encrypted = tmp_path / "encrypted.kcpb"
    with zipfile.ZipFile(encrypted, "w") as archive:
        archive.writestr("contract.json", b"{}")
    raw = bytearray(encrypted.read_bytes())
    local = raw.find(b"PK\x03\x04")
    central = raw.find(b"PK\x01\x02")
    raw[local + 6 : local + 8] = (1).to_bytes(2, "little")
    raw[central + 8 : central + 10] = (1).to_bytes(2, "little")
    encrypted.write_bytes(raw)
    assert "encryption" in verify_platform_bundle(encrypted, None)["reason"]


def test_mutated_and_nested_json_fail_closed(tmp_path: Path) -> None:
    bundle, _policy, _key = _signed(tmp_path)
    mutated = tmp_path / "mutated.kcpb"
    with zipfile.ZipFile(bundle) as source, zipfile.ZipFile(mutated, "w") as target:
        for info in source.infolist():
            payload = source.read(info)
            if info.filename == "contract.json":
                payload = payload.replace(b"{", b'{"a":1,"a":2,', 1)
            target.writestr(info.filename, payload)
    assert verify_platform_bundle(mutated, None)["structural_ok"] is False

    nested = tmp_path / "nested.kcpb"
    value = 0
    for _ in range(40):
        value = [value]
    with zipfile.ZipFile(nested, "w") as archive:
        archive.writestr("contract.json", json.dumps(value).encode("utf-8"))
        archive.writestr("manifest.json", b'{"schema_version":"klein.platform.manifest.v1","files":{},"physical_execution_proved":false}')
    report = verify_platform_bundle(nested, None)
    assert report["authorized"] is False
    assert report["structural_ok"] is False


def test_project_relative_includes_cannot_escape_or_cycle(tmp_path: Path) -> None:
    policy = policy_for_key("A" * 44, "local")
    policy["includes"] = ["../outside.json"]
    with pytest.raises(BundleError, match="escapes"):
        load_policy(_write(tmp_path / "escape.json", policy))
    loop = tmp_path / "loop.json"
    other = tmp_path / "other.json"
    policy["includes"] = ["other.json"]
    other_policy = {"includes": ["loop.json"]}
    _write(loop, policy)
    _write(other, other_policy)
    with pytest.raises(BundleError, match="cycle"):
        load_policy(loop)


def test_legacy_bundle_keeps_structural_pass_distinct_from_authorization(tmp_path: Path) -> None:
    bundled = verify_run_bundle(FIXTURE / "valid_signed_run.kcprun")
    assert bundled.ok
    assert bundled.structural_status == "pass"
    assert bundled.authorization_status == "bundled_policy_not_authorizing"

    copied = tmp_path / "policy.json"
    shutil.copyfile(FIXTURE / "valid_signed_run_dir/trust/trust_policy.json", copied)
    external = verify_run_bundle(FIXTURE / "valid_signed_run_dir", trust_policy_path=copied)
    assert external.structural_status == "pass"
    assert external.authorization_status == "authorized"

    inside = verify_run_bundle(
        FIXTURE / "valid_signed_run_dir",
        trust_policy_path=FIXTURE / "valid_signed_run_dir/trust/trust_policy.json",
    )
    assert inside.ok is False

    bomb = tmp_path / "bomb.kcprun"
    with zipfile.ZipFile(FIXTURE / "valid_signed_run.kcprun") as source, zipfile.ZipFile(bomb, "w") as target:
        for info in source.infolist():
            target.writestr(info.filename, source.read(info))
        target.writestr("pad.bin", b"\0" * 300_000)
    assert verify_run_bundle(bomb).errors[0]["error_code"] == "RUN_BUNDLE_INVALID"

    deep = tmp_path / "deep"
    deep.mkdir()
    nested: object = 0
    for _ in range(40):
        nested = [nested]
    (deep / "bundle.json").write_text(json.dumps(nested), encoding="utf-8")
    with pytest.raises(RunBundleError):
        load_bundle_source(deep)


def _write(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path
