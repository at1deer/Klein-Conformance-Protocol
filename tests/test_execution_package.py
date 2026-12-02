"""A package must show that its records belong to one execution."""

from __future__ import annotations

import json
from pathlib import Path

from klein.platform.api import execute, export_package, verify_package
from klein.platform.bundle import write_bundle
from klein.platform.package import verify_package as verify_document
from klein.profiles.reference import discrete_implementation
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.planner import solve_contract


def _claim(report: dict[str, object], name: str) -> str:
    claims = report["claims"]
    assert isinstance(claims, list)
    found = [claim["verdict"] for claim in claims if claim["name"] == name]
    assert len(found) == 1
    return str(found[0])


def _prepare(tmp_path: Path) -> tuple[Path, str]:
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, certificate, implementation)
    run = tmp_path / "run"
    execute(contract, executable, run, backend="inprocess", true_initial="ready_l", operator_ack=True)
    for name, value in (
        ("contract.json", contract),
        ("certificate.json", certificate),
        ("implementation.json", implementation),
        ("executable.json", executable),
    ):
        (run / name).write_text(json.dumps(value.model_dump(mode="json")), encoding="utf-8")
    evidence = json.loads((run / "evidence.json").read_text(encoding="utf-8"))
    session = str(evidence["session_id"])
    (run / "project.json").write_text(
        json.dumps({"schema_version": "klein.project.v1", "contract_id": contract.contract_id}),
        encoding="utf-8",
    )
    (run / "capabilities.json").write_text(json.dumps({"profile": contract.profile}), encoding="utf-8")
    (run / "observations.json").write_text(json.dumps(evidence["observations"]), encoding="utf-8")
    (run / "hail.json").write_text(json.dumps({"session_id": session, "events": []}), encoding="utf-8")
    (run / "recovery_receipt.json").write_text(
        json.dumps({"session_id": session, "executed": False}),
        encoding="utf-8",
    )
    (run / "timestamp.json").write_text(json.dumps({"kind": "not-validated"}), encoding="utf-8")
    (run / "attestation.json").write_text(json.dumps({"hardware_root": False}), encoding="utf-8")
    return run, session


def test_one_package_links_the_design_to_the_execution(tmp_path: Path) -> None:
    run, _session = _prepare(tmp_path)
    destination = tmp_path / "run.kcpp"
    exported = export_package(run, destination)
    assert exported["ok"] is True
    assert exported["authorized"] is False
    report = verify_package(destination)
    assert report["ok"] is True
    assert report["physical_execution_proved"] is False
    assert report["authorized"] is False
    assert _claim(report, "contract_certificate_link") == "established"
    assert _claim(report, "certificate_replay") == "established"
    assert _claim(report, "implementation_binding") == "established"
    assert _claim(report, "execution") == "established"
    assert _claim(report, "session_identity") == "established"
    assert _claim(report, "observation_link") == "established"
    assert _claim(report, "hail_link") == "established"
    assert _claim(report, "project_link") == "established"
    assert _claim(report, "timestamp") == "not_evaluated"
    assert _claim(report, "attestation") == "not_evaluated"
    assert _claim(report, "authorization") == "not_evaluated"
    replayed = [claim for claim in report["certificate_claims"] if claim["name"] == "search_completeness"]
    assert replayed[0]["verdict"] == "not_evaluated"


def test_a_file_citation_is_not_the_same_execution(tmp_path: Path) -> None:
    run, _session = _prepare(tmp_path)
    hail = json.loads((run / "hail.json").read_text(encoding="utf-8"))
    del hail["session_id"]
    (run / "hail.json").write_text(json.dumps(hail), encoding="utf-8")
    destination = tmp_path / "unlinked.kcpp"
    export_package(run, destination)
    report = verify_document(destination)
    assert report["ok"] is False
    assert _claim(report, "member_digests") == "established"
    assert _claim(report, "hail_link") == "rejected"
    assert _claim(report, "session_identity") == "established"


def test_a_packed_trust_anchor_does_not_authorize(tmp_path: Path) -> None:
    run, _session = _prepare(tmp_path)
    destination = tmp_path / "anchored.kcpp"
    export_package(run, destination)
    import io
    import zipfile

    buffer = io.BytesIO(destination.read_bytes())
    with zipfile.ZipFile(buffer, "a") as archive:
        archive.writestr("trust_policy.json", json.dumps({"independent_authority": True}))
    destination.write_bytes(buffer.getvalue())
    report = verify_document(destination)
    assert report["authorized"] is False
    assert _claim(report, "authorization") == "rejected"


def test_historical_bundles_are_not_read_as_packages(tmp_path: Path) -> None:
    historical = tmp_path / "old.kcpb"
    write_bundle(historical, {"contract.json": b"{}", "certificate.json": b"{}", "implementation.json": b"{}", "executable.json": b"{}", "evidence.json": b"{}", "journal.jsonl": b""})
    renamed = tmp_path / "old.kcpp"
    renamed.write_bytes(historical.read_bytes())
    report = verify_document(renamed)
    assert report["ok"] is False
    assert _claim(report, "archive") == "rejected"
    kept = verify_document(historical)
    assert kept["ok"] is False
    assert _claim(kept, "archive") == "rejected"
    assert "not reinterpreted" in next(claim["reason"] for claim in kept["claims"] if claim["name"] == "archive")


def test_self_promoted_hardware_evidence_is_rejected(tmp_path: Path) -> None:
    run, _session = _prepare(tmp_path)
    (run / "attestation.json").write_text(json.dumps({"hardware_root": True}), encoding="utf-8")
    destination = tmp_path / "hardware.kcpp"
    export_package(run, destination)
    report = verify_document(destination)
    assert report["physical_execution_proved"] is False
    assert _claim(report, "attestation") == "rejected"
