"""Python and Rust must agree on the platform decisions both implement."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from klein.examiner.runtime import recovery_account
from klein.platform.api import execute
from klein.platform.bundle import authorize_external, policy_for_key
from klein.platform.execution_evidence import verify_execution_record
from klein.profiles.reference import discrete_implementation
from klein.transition.binding import check_binding
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.information import (
    group_histories,
    policy_terminals,
    protection_holds,
    relapsed_sets,
)
from klein.transition.model import PolicyNode, TransitionContract, belief_keys, parse_world_key
from klein.transition.planner import solve_contract

RUST_MANIFEST = Path("verifiers/rust/Cargo.toml")
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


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


def _rust(fixture: dict[str, object], directory: Path) -> dict[str, object]:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "fixture.json"
    path.write_text(json.dumps(fixture), encoding="utf-8")
    result = subprocess.run(
        [_cargo(), "run", "--locked", "--quiet", "--manifest-path", str(RUST_MANIFEST), "--", "verify-platform", str(path)],
        check=True,
        text=True,
        capture_output=True,
    )
    return json.loads(result.stdout)


def _groups(contract: TransitionContract, policy: PolicyNode | None, worlds: list[str]) -> dict[str, object]:
    traced = policy_terminals(contract, policy, frozenset(parse_world_key(key) for key in worlds))
    grouped = [
        {
            "observation": observation,
            "information": list(information),
            "worlds": belief_keys(members),
        }
        for observation, information, members in group_histories(contract, traced)
    ]
    relapsed = [
        {
            "observation": observation,
            "information": list(information),
            "worlds": belief_keys(members),
        }
        for observation, information, members in relapsed_sets(
            contract,
            [case for case in solve_contract(contract).certificate.examiner_cases if case.policy is not None],
        )
    ]
    return {
        "groups": grouped,
        "protection_holds": protection_holds(contract, traced),
        "relapsed": relapsed,
    }


def test_information_sets_match_for_ambiguous_and_separated_recoveries(tmp_path: Path) -> None:
    for separate in (False, True):
        contract = recovery_contract(separate=separate, reserve=2)
        certificate = solve_contract(contract).certificate
        worlds = belief_keys(frozenset(parse_world_key(key) for key in certificate.policy.belief)) if certificate.policy else []
        fixture = {
            "task": "information",
            "contract": contract.model_dump(mode="json"),
            "policy": None if certificate.policy is None else certificate.policy.model_dump(mode="json"),
            "worlds": worlds,
            "cases": [case.model_dump(mode="json") for case in certificate.examiner_cases],
        }
        rust = _rust(fixture, tmp_path / ("separate" if separate else "ambiguous"))
        python = _groups(contract, certificate.policy, worlds)
        assert rust["groups"] == python["groups"]
        assert rust["protection_holds"] is python["protection_holds"]
        assert rust["relapsed"] == python["relapsed"]


def test_authorization_and_recovery_accounting_match(tmp_path: Path) -> None:
    policy = policy_for_key("A", "demo")
    stages = dict.fromkeys(policy["required_stages"], "pass")
    signature = {"key_id": "demo"}
    producer = authorize_external(policy, signature, stages, now=NOW)
    independent = json.loads(json.dumps(policy))
    independent["independent_authority"] = True
    independent["producer_supplied"] = False
    accepted = authorize_external(independent, signature, stages, now=NOW)
    revoked = json.loads(json.dumps(independent))
    revoked["revoked_keys"] = ["demo"]
    expired = json.loads(json.dumps(independent))
    expired["trusted_keys"][0]["not_after"] = "2000-01-01T00:00:00Z"
    for name, document, expected in (
        ("producer", policy, producer),
        ("independent", independent, accepted),
        ("revoked", revoked, authorize_external(revoked, signature, stages, now=NOW)),
        ("expired", expired, authorize_external(expired, signature, stages, now=NOW)),
    ):
        rust = _rust(
            {"task": "authorization", "policy": document, "signature": signature, "stages": stages, "now": NOW.isoformat()},
            tmp_path / name,
        )
        assert (rust["authorized"], rust["authorization"]) == expected

    account = recovery_account({"recovery": 2}, {"recovery": 1}, {"recovery": 2})
    rust_account = _rust(
        {"task": "recovery", "budget": {"recovery": 2}, "predicted": {"recovery": 1}, "consumed": {"recovery": 2}},
        tmp_path / "account",
    )
    assert rust_account["depleted"] == account["depleted"]
    assert rust_account["remaining"] == account["remaining"]
    assert rust_account["predicted_matches_consumed"] is account["predicted_matches_consumed"]
    assert rust_account["predicted_matches_consumed"] is False


def test_binding_and_journal_match_including_negative_cases(tmp_path: Path) -> None:
    contract = recovery_contract(separate=True, reserve=2)
    certificate = solve_contract(contract).certificate
    implementation = discrete_implementation(contract)
    executable = compile_executable(contract, certificate, implementation)
    bound = check_binding(contract, certificate, executable, implementation)
    fixture = {
        "task": "binding",
        "contract": contract.model_dump(mode="json"),
        "certificate": certificate.model_dump(mode="json"),
        "implementation": implementation.model_dump(mode="json"),
        "executable": executable.model_dump(mode="json"),
    }
    assert _rust(fixture, tmp_path / "bound") == {"ok": bound.ok, "reason": bound.reason}

    broken = json.loads(json.dumps(fixture))
    broken["executable"]["contract_digest"] = "sha256:" + "0" * 64
    rust_broken = _rust(broken, tmp_path / "broken")
    assert rust_broken["ok"] is False
    assert rust_broken["reason"] == "contract_digest_mismatch"

    ran = execute(contract, executable, tmp_path / "run", backend="inprocess", true_initial="ready_l", operator_ack=True)
    journal = (tmp_path / "run" / "journal.jsonl").read_text(encoding="utf-8")
    evidence = ran["evidence"]
    python_record = verify_execution_record(contract, certificate, executable, evidence, journal.encode("utf-8"))
    recorded = _rust(
        {
            "task": "journal",
            "contract": contract.model_dump(mode="json"),
            "certificate": certificate.model_dump(mode="json"),
            "executable": executable.model_dump(mode="json"),
            "evidence": evidence,
            "journal": journal,
        },
        tmp_path / "journal",
    )
    for field in ("execution_consistent", "contract_satisfied", "recovery_satisfied", "reason", "resources_consumed"):
        assert recorded[field] == python_record[field]

    lied = json.loads(json.dumps(evidence))
    lied["resources_consumed"] = {"actuation": 0}
    python_lie = verify_execution_record(contract, certificate, executable, lied, journal.encode("utf-8"))
    rust_lie = _rust(
        {
            "task": "journal",
            "contract": contract.model_dump(mode="json"),
            "certificate": certificate.model_dump(mode="json"),
            "executable": executable.model_dump(mode="json"),
            "evidence": lied,
            "journal": journal,
        },
        tmp_path / "lie",
    )
    assert rust_lie["reason"] == python_lie["reason"] == "resource_receipt"
    first, separator, rest = journal.partition("\n")
    duplicated = first[:-1] + ',"kind":"duplicate"}' + separator + rest
    python_duplicate = verify_execution_record(
        contract, certificate, executable, evidence, duplicated.encode("utf-8")
    )
    rust_duplicate = _rust(
        {
            "task": "journal",
            "contract": contract.model_dump(mode="json"),
            "certificate": certificate.model_dump(mode="json"),
            "executable": executable.model_dump(mode="json"),
            "evidence": evidence,
            "journal": duplicated,
        },
        tmp_path / "duplicate",
    )
    assert rust_duplicate["reason"] == python_duplicate["reason"] == "journal_unreadable"
    unsupported = _rust({"task": "unsupported", "feature": "hardware-root"}, tmp_path / "unsupported")
    assert unsupported == {"status": "unsupported", "feature": "hardware-root"}
