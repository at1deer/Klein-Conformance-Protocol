"""Rust must open a .kcpp package and agree with the Python verifier.

Timestamp and attestation records stay unverified in both implementations.
A historical .kcprun or .kcpb archive is not read as this package.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from klein.platform.api import execute, export_package
from klein.platform.package import verify_package, write_package
from klein.profiles.reference import discrete_implementation
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.planner import solve_contract

RUST_MANIFEST = Path("verifiers/rust/Cargo.toml")


def _cargo() -> str:
    cargo = shutil.which("cargo")
    if cargo is None:
        candidate = Path.home() / ".cargo" / "bin" / ("cargo.exe" if sys.platform == "win32" else "cargo")
        if candidate.is_file():
            cargo = str(candidate)
            os.environ["PATH"] = str(candidate.parent) + os.pathsep + os.environ.get("PATH", "")
    if cargo is None:
        pytest.skip("cargo is not available")
    return cargo


def _rust(path: Path, *args: str) -> dict[str, object]:
    completed = subprocess.run(
        [_cargo(), "run", "--locked", "--offline", "--quiet", "--manifest-path", str(RUST_MANIFEST), "--", "verify-package", str(path), *args],
        check=False,
        text=True,
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert isinstance(payload, dict)
    return payload


def _claims(report: dict[str, object]) -> dict[str, dict[str, str]]:
    claims = report["claims"]
    assert isinstance(claims, list)
    return {str(claim["name"]): {"verdict": str(claim["verdict"]), "reason": str(claim["reason"])} for claim in claims}


def _agree(path: Path, *, reasons: bool = True) -> dict[str, dict[str, str]]:
    python = verify_package(path)
    rust = _rust(path)
    assert rust["ok"] is python["ok"]
    assert rust["authorized"] is False
    assert rust["physical_execution_proved"] is False
    assert python["authorized"] is False
    left = _claims(python)
    right = _claims(rust)
    assert left.keys() == right.keys()
    for name, claim in left.items():
        assert right[name]["verdict"] == claim["verdict"], name
        if reasons:
            assert right[name]["reason"] == claim["reason"], name
    python_certificate = {claim["name"]: claim["verdict"] for claim in python["certificate_claims"]}
    rust_certificate = {claim["name"]: claim["verdict"] for claim in rust["certificate_claims"]}
    assert rust_certificate == python_certificate
    return left


def _prepare(tmp_path: Path) -> Path:
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, certificate, implementation)
    run = tmp_path / "run"
    execute(contract, executable, run, backend="inprocess", true_initial="ready_l", operator_ack=True)
    contract_body = contract.model_dump(mode="json")
    for action in contract_body["actions"]:
        action.pop("idempotent", None)
        action.pop("safe_to_retry", None)
        for edge in action["transitions"]:
            for outcome in edge["outcomes"]:
                outcome.pop("fault", None)
                outcome.pop("disables", None)
                outcome.pop("enables", None)
    for key in ("variables", "invariants", "protected_distinctions", "fault_families"):
        if contract_body.get(key) == []:
            contract_body.pop(key)
    if contract_body.get("goal_mode") == "any":
        contract_body.pop("goal_mode")
    if contract_body.get("partial_observability") is True:
        contract_body.pop("partial_observability")
    if contract_body.get("search_limits") == {"max_beliefs": 2000, "max_expansions": 20000, "max_milliseconds": 5000}:
        contract_body.pop("search_limits")
    implementation_body = implementation.model_dump(mode="json")
    for binding in implementation_body["bindings"]:
        binding.pop("args", None)
    (run / "contract.json").write_text(json.dumps(contract_body), encoding="utf-8")
    (run / "certificate.json").write_text(json.dumps(certificate.model_dump(mode="json")), encoding="utf-8")
    (run / "implementation.json").write_text(json.dumps(implementation_body), encoding="utf-8")
    (run / "executable.json").write_text(json.dumps(executable.model_dump(mode="json")), encoding="utf-8")
    evidence = json.loads((run / "evidence.json").read_text(encoding="utf-8"))
    session = str(evidence["session_id"])
    (run / "project.json").write_text(
        json.dumps({"schema_version": "klein.project.v1", "contract_id": contract.contract_id}),
        encoding="utf-8",
    )
    (run / "examiner_journal.jsonl").write_text(
        json.dumps({"kind": "authorized", "payload": {"session_id": session}}) + "\n",
        encoding="utf-8",
    )
    (run / "recovery_receipt.json").write_text(
        json.dumps({"session_id": session, "executed": True, "physical_execution_proved": False}),
        encoding="utf-8",
    )
    (run / "timestamp.json").write_text(json.dumps({"kind": "unverified"}), encoding="utf-8")
    (run / "attestation.json").write_text(json.dumps({"hardware_root": False}), encoding="utf-8")
    destination = tmp_path / "run.kcpp"
    assert export_package(run, destination)["ok"] is True
    return destination


def _members(path: Path) -> dict[str, bytes]:
    roles = {
        "contract.json": "contract",
        "certificate.json": "certificate",
        "implementation.json": "implementation",
        "executable.json": "executable",
        "evidence.json": "evidence",
        "journal.jsonl": "journal",
        "project.json": "project",
        "examiner_journal.jsonl": "examiner_journal",
        "recovery_receipt.json": "recovery_receipt",
        "timestamp.json": "timestamp",
        "attestation.json": "attestation",
    }
    with zipfile.ZipFile(path) as archive:
        present = set(archive.namelist())
        return {roles[name]: archive.read(name) for name in roles if name in present}


def test_rust_agrees_on_a_sparse_contract_package(tmp_path: Path) -> None:
    claims = _agree(_prepare(tmp_path))
    assert claims["execution"]["verdict"] == "established"
    assert claims["examiner_record"]["verdict"] == "established"
    assert claims["recovery_link"]["verdict"] == "established"
    assert claims["timestamp"]["verdict"] == "not_evaluated"
    assert claims["attestation"]["verdict"] == "not_evaluated"
    assert "not validated" in claims["timestamp"]["reason"] or "not validated" in claims["timestamp"]["reason"]
    assert "hardware attestation" in claims["attestation"]["reason"]


def test_rust_rejects_the_same_package_mutations(tmp_path: Path) -> None:
    source = _prepare(tmp_path)
    members = _members(source)
    journal = tmp_path / "journal.kcpp"
    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(journal, "w") as rewritten:
        for name in archive.namelist():
            body = b"not-the-journal\n" if name == "journal.jsonl" else archive.read(name)
            rewritten.writestr(name, body)
    journal_claims = _agree(journal)
    assert journal_claims["member_digests"]["verdict"] == "rejected"

    session = tmp_path / "session.kcpp"
    evidence = json.loads(members["evidence"])
    evidence["session_id"] = "different-session"
    replaced = dict(members)
    replaced["evidence"] = json.dumps(evidence).encode("utf-8")
    write_package(session, replaced)
    session_claims = _agree(session)
    assert session_claims["session_identity"]["verdict"] == "rejected"
    assert session_claims["examiner_record"]["verdict"] == "rejected"

    unbound = tmp_path / "unbound.kcpp"
    unbound_evidence = json.loads(members["evidence"])
    unbound_evidence["journal_sha256"] = "0" * 64
    unbound_members = dict(members)
    unbound_members["evidence"] = json.dumps(unbound_evidence).encode("utf-8")
    write_package(unbound, unbound_members)
    unbound_claims = _agree(unbound)
    assert unbound_claims["execution"]["verdict"] == "rejected"

    promoted = tmp_path / "timestamp.kcpp"
    stamped = dict(members)
    stamped["timestamp"] = json.dumps({"hardware_root": True}).encode("utf-8")
    stamped["attestation"] = json.dumps({"physical_execution_proved": True}).encode("utf-8")
    write_package(promoted, stamped)
    promoted_claims = _agree(promoted)
    assert promoted_claims["timestamp"]["verdict"] == "rejected"
    assert promoted_claims["attestation"]["verdict"] == "rejected"
    assert promoted_claims["timestamp"]["verdict"] != "established"
    assert promoted_claims["attestation"]["verdict"] != "established"

    forged = tmp_path / "duplicate.kcpp"
    duplicate = dict(members)
    duplicate["contract"] = b'{"schema_version":"klein.transition.contract.v1","schema_version":"other"}\n'
    write_package(forged, duplicate)
    forged_claims = _agree(forged, reasons=False)
    assert forged_claims["contract_certificate_link"]["verdict"] == "rejected"
    assert forged_claims["certificate_replay"]["verdict"] == "not_evaluated"


def test_a_packed_trust_anchor_does_not_authorize_either_verifier(tmp_path: Path) -> None:
    source = _prepare(tmp_path)
    packed = tmp_path / "anchored.kcpp"
    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(packed, "w") as rewritten:
        for name in archive.namelist():
            rewritten.writestr(name, archive.read(name))
        rewritten.writestr("trust_policy.json", b'{"trusted_keys":[]}\n')
    claims = _agree(packed)
    assert claims["authorization"]["verdict"] == "rejected"
    assert verify_package(packed)["authorized"] is False
    assert _rust(packed)["authorized"] is False


def test_an_external_policy_does_not_verify_time_or_authorize_the_package(tmp_path: Path) -> None:
    package = _prepare(tmp_path)
    policy = tmp_path / "trust.json"
    policy.write_text(json.dumps({"trusted_keys": [{"key_id": "local", "public_key": "abc"}]}), encoding="utf-8")
    report = _rust(package, "--trust-policy", str(policy))
    claims = _claims(report)
    assert report["authorized"] is False
    assert claims["authorization"]["verdict"] == "not_evaluated"
    assert claims["timestamp"]["verdict"] == "not_evaluated"
    assert claims["attestation"]["verdict"] == "not_evaluated"
    assert "signed manifest" in claims["authorization"]["reason"]


def test_historical_archives_stay_on_their_own_verifier(tmp_path: Path) -> None:
    package = _prepare(tmp_path)
    renamed = tmp_path / "legacy.kcprun"
    renamed.write_bytes(package.read_bytes())
    historical = _agree(renamed)
    assert historical["archive"]["verdict"] == "rejected"
    assert "historical" in historical["archive"]["reason"]
    bundle = subprocess.run(
        [_cargo(), "run", "--locked", "--offline", "--quiet", "--manifest-path", str(RUST_MANIFEST), "--", "verify-bundle", str(package), "--json"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert bundle.returncode == 1
    body = json.loads(bundle.stdout)
    assert body["overall_status"] == "fail"
    assert any(error["error_code"] == "RUN_BUNDLE_UNSUPPORTED_FORMAT" for error in body["errors"])
