"""Python and Rust must replay the same certificate, including forged ones.

The comparison is claim by claim. Agreement is not enough when a pinned case
has a known right answer: a shared acceptance of a forged policy is a failure.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from klein.common.hashing import DuplicateJSONKeyError, parse_ijson
from klein.platform.api import execute
from klein.platform.bundle import verify_platform_bundle
from klein.profiles.reference import discrete_implementation
from klein.transition.binding import check_binding
from klein.transition.checker import ReplayResult, replay_certificate
from klein.transition.compiler import compile_executable
from klein.transition.examples import conventional_probe, line_modules, recovery_contract
from klein.transition.model import SearchLimits, TransitionCertificate, TransitionContract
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


def _run(args: list[str], *, allow_failure: bool = False) -> dict[str, object]:
    result = subprocess.run(
        [_cargo(), "run", "--locked", "--quiet", "--manifest-path", str(RUST_MANIFEST), "--", *args],
        check=not allow_failure,
        text=True,
        capture_output=True,
    )
    if allow_failure and result.returncode not in {0, 1}:
        raise subprocess.CalledProcessError(result.returncode, result.args, result.stdout, result.stderr)
    return json.loads(result.stdout)


def _public(result: ReplayResult) -> dict[str, object]:
    reported = result.reported_search
    assert reported is not None
    return {
        "ok": result.ok,
        "reason": result.reason,
        "checked_leaves": result.checked_leaves,
        "infeasibility_independently_proved": False,
        "claims": [
            {"name": claim.name, "verdict": claim.verdict, "reason": claim.reason} for claim in result.claims
        ],
        "reported_search": {
            "status": reported.status,
            "search_complete": reported.search_complete,
            "termination_reason": reported.termination_reason,
            "explored_beliefs": reported.explored_beliefs,
            "expansions": reported.expansions,
            "independently_witnessed": False,
        },
    }


def _write(directory: Path, contract: TransitionContract, certificate: TransitionCertificate) -> dict[str, object]:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "contract.json").write_text(json.dumps(contract.model_dump(mode="json")), encoding="utf-8")
    (directory / "certificate.json").write_text(json.dumps(certificate.model_dump(mode="json")), encoding="utf-8")
    rust = _run(["verify-certificate", str(directory / "contract.json"), str(directory / "certificate.json")])
    python = _public(replay_certificate(contract, certificate))
    assert rust == python
    assert rust["reported_search"]["independently_witnessed"] is False
    return rust


def _verdict(payload: dict[str, object], name: str) -> str:
    claims = payload["claims"]
    assert isinstance(claims, list)
    found = [claim["verdict"] for claim in claims if claim["name"] == name]
    assert len(found) == 1
    return str(found[0])


def test_honest_certificates_agree_and_do_not_prove_search(tmp_path: Path) -> None:
    cases = [
        recovery_contract(separate=False, reserve=1),
        recovery_contract(separate=True, reserve=1),
        recovery_contract(separate=True, reserve=2),
        recovery_contract(separate=True, reserve=2).model_copy(update={"recovery_requirement": "required"}),
        conventional_probe(),
        line_modules(),
        recovery_contract(separate=True, reserve=2).model_copy(update={"search_limits": SearchLimits(max_expansions=1)}),
    ]
    for index, contract in enumerate(cases):
        solved = solve_contract(contract)
        verdict = _write(tmp_path / f"honest-{index}", contract, solved.certificate)
        if solved.certificate.status == "resource_limit":
            assert verdict["reason"] == "inconclusive"
            assert _verdict(verdict, "primary_feasibility") == "not_evaluated"
        elif solved.certificate.status == "feasible":
            assert verdict["reason"] == "replayed"
            assert _verdict(verdict, "primary_feasibility") == "established"
        assert _verdict(verdict, "search_completeness") == "not_evaluated"
        assert _verdict(verdict, "optimality") == "not_evaluated"
        assert _verdict(verdict, "exhaustive_infeasibility") == "not_evaluated"


def test_seeded_false_reserves_are_rejected(tmp_path: Path) -> None:
    for seed in range(8):
        draw = random.Random(seed)
        contract = recovery_contract(separate=draw.choice((False, True)), reserve=draw.choice((1, 2)))
        certificate = solve_contract(contract).certificate
        forged = certificate.model_copy(
            update={
                "contract_digest": contract.digest(),
                "reserve": certificate.reserve.model_copy(
                    update={
                        "primary_remaining_worst": {
                            name: draw.randrange(40, 90) for name in certificate.reserve.primary_remaining_worst
                        }
                    }
                ),
            }
        )
        verdict = _write(tmp_path / f"seed-{seed}", contract, forged)
        assert verdict["ok"] is False
        assert verdict["reason"] == "reserve_mismatch"
        assert _verdict(verdict, "resource_accounting") == "rejected"
        assert _verdict(verdict, "primary_feasibility") == "not_evaluated"
        assert verdict["reported_search"]["independently_witnessed"] is False


def test_forged_policies_fail_after_the_digest_is_recomputed(tmp_path: Path) -> None:
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    forged = certificate.model_copy(update={"status": "ambiguous", "contract_digest": contract.digest()})
    status = _write(tmp_path / "status", contract, forged)
    assert status["ok"] is False
    assert status["reason"] == "status_inconsistent"
    assert _verdict(status, "primary_feasibility") == "established"
    assert _verdict(status, "independent_recovery") == "rejected"

    missing = certificate.model_dump(mode="json")
    _drop_branch(missing["policy"])
    missing_certificate = TransitionCertificate.model_validate(missing)
    missing_verdict = _write(tmp_path / "branch", contract, missing_certificate)
    assert missing_verdict["ok"] is False
    assert missing_verdict["reason"] == "observation_mismatch"

    renamed = certificate.model_dump(mode="json")
    renamed["policy"]["action"] = "missing"
    renamed["contract_digest"] = contract.digest()
    renamed_certificate = TransitionCertificate.model_validate(renamed)
    renamed_verdict = _write(tmp_path / "action", contract, renamed_certificate)
    assert renamed_verdict["ok"] is False
    assert renamed_verdict["reason"] == "unknown_action"

    reserves = certificate.model_copy(
        update={
            "contract_digest": contract.digest(),
            "reserve": certificate.reserve.model_copy(
                update={"primary_remaining_worst": {"actuation": 0, "preparation": 0}}
            ),
        }
    )
    reserve_verdict = _write(tmp_path / "reserve", contract, reserves)
    assert reserve_verdict["ok"] is False
    assert reserve_verdict["reason"] == "reserve_mismatch"
    assert _verdict(reserve_verdict, "resource_accounting") == "rejected"

    hidden = certificate.model_copy(
        update={
            "protection_status": "violated",
            "contract_digest": contract.digest(),
        }
    )
    hidden_verdict = _write(tmp_path / "protection", contract, hidden)
    assert hidden_verdict["ok"] is False
    assert hidden_verdict["reason"] == "protection_mismatch"
    assert _verdict(hidden_verdict, "protected_distinctions") == "rejected"

    omitted = certificate.model_copy(
        update={
            "second_recovery_status": "not_applicable",
            "second_recovery_cases": [],
            "contract_digest": contract.digest(),
        }
    )
    omitted_verdict = _write(tmp_path / "relapse", contract, omitted)
    assert omitted_verdict["ok"] is False
    assert omitted_verdict["reason"] == "second_recovery_view_mismatch"

    lied_contract = recovery_contract(separate=True, reserve=2).model_copy(
        update={"search_limits": SearchLimits(max_expansions=1)}
    )
    limited = solve_contract(lied_contract).certificate
    lied = limited.model_copy(update={"search_complete": True, "contract_digest": lied_contract.digest()})
    lied_verdict = _write(tmp_path / "search", lied_contract, lied)
    assert lied_verdict["ok"] is False
    assert lied_verdict["reason"] == "inconclusive_misreported"
    assert _verdict(lied_verdict, "search_completeness") == "not_evaluated"
    assert lied_verdict["reported_search"]["search_complete"] is True
    assert lied_verdict["reported_search"]["independently_witnessed"] is False


def test_duplicate_keys_and_unsupported_schemas_are_refused(tmp_path: Path) -> None:
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    directory = tmp_path / "duplicate"
    directory.mkdir()
    body = json.dumps(contract.model_dump(mode="json"))
    (directory / "contract.json").write_text(body[:-1] + ',"contract_id":"forged"}', encoding="utf-8")
    (directory / "certificate.json").write_text(json.dumps(certificate.model_dump(mode="json")), encoding="utf-8")
    with pytest.raises(DuplicateJSONKeyError):
        parse_ijson((directory / "contract.json").read_text(encoding="utf-8"))
    rust = _run(["verify-certificate", str(directory / "contract.json"), str(directory / "certificate.json")])
    assert rust["ok"] is False
    assert rust["reason"] == "duplicate_json_key"

    unsupported = tmp_path / "schema"
    unsupported.mkdir()
    dumped = certificate.model_dump(mode="json")
    dumped["schema_version"] = "klein.transition.certificate.v9"
    (unsupported / "contract.json").write_text(json.dumps(contract.model_dump(mode="json")), encoding="utf-8")
    (unsupported / "certificate.json").write_text(json.dumps(dumped), encoding="utf-8")
    with pytest.raises(ValueError):
        TransitionCertificate.model_validate(dumped)
    refused = _run(["verify-certificate", str(unsupported / "contract.json"), str(unsupported / "certificate.json")])
    assert refused["ok"] is False
    assert refused["reason"] == "unsupported_schema"


def test_execution_binding_and_a_bad_archive_are_not_accepted(tmp_path: Path) -> None:
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, certificate, implementation)
    bound = check_binding(contract, certificate, executable, implementation)
    directory = tmp_path / "bound"
    directory.mkdir()
    paths = {}
    for name, value in (
        ("contract.json", contract),
        ("certificate.json", certificate),
        ("implementation.json", implementation),
        ("executable.json", executable),
    ):
        path = directory / name
        path.write_text(json.dumps(value.model_dump(mode="json")), encoding="utf-8")
        paths[name] = path
    rust_bound = _run(
        [
            "verify-binding",
            str(paths["contract.json"]),
            str(paths["certificate.json"]),
            str(paths["executable.json"]),
            str(paths["implementation.json"]),
        ]
    )
    assert rust_bound == {"ok": bound.ok, "reason": bound.reason}

    ran = execute(contract, executable, tmp_path / "run", backend="inprocess", true_initial="ready_l", operator_ack=True)
    evidence_path = directory / "evidence.json"
    evidence_path.write_text(json.dumps(ran["evidence"]), encoding="utf-8")
    journal_path = tmp_path / "run" / "journal.jsonl"
    recorded = _run(
        [
            "verify-execution",
            str(paths["contract.json"]),
            str(paths["certificate.json"]),
            str(paths["executable.json"]),
            str(evidence_path),
            str(journal_path),
        ]
    )
    assert recorded["reason"] != "journal_unreadable"
    assert recorded["physical_execution_proved"] is False
    assert recorded["contract_satisfied"] is True

    archive = tmp_path / "bad.kcprun"
    archive.write_bytes(b"this is not a zip archive")
    python_archive = verify_platform_bundle(archive, None)
    rust_archive = _run(["verify-bundle", str(archive), "--json"], allow_failure=True)
    assert python_archive["ok"] is False
    assert rust_archive["overall_status"] != "pass"


def _drop_branch(node: dict[str, object]) -> None:
    branches = node.get("branches")
    assert isinstance(branches, dict)
    if len(branches) >= 2:
        del branches[next(iter(branches))]
        return
    for child in branches.values():
        assert isinstance(child, dict)
        _drop_branch(child)
