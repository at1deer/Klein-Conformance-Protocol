"""Platform workflow, profiles, assurance, and the flagship simulation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from klein.demo.flagship import run_flagship
from klein.platform import api
from klein.platform.assurance import sign_document, verify_attestation, verify_timestamp
from klein.platform.bundle import ephemeral_keypair, policy_for_key
from klein.platform.cli import main
from klein.profiles.dmf.laboratory import (
    hardware_target_allowed,
    nominal_line,
    stuck_line,
    without_direct_move,
)
from klein.profiles.reference import (
    discrete_implementation,
    mechanical_contract,
    mechanical_implementation,
)
from klein.transition.checker import replay_certificate
from klein.transition.compiler import compile_executable
from klein.transition.planner import solve_contract


def test_cli_runs_the_nominal_simulation_workflow(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    assert main(["init", str(project), "--profile", "discrete"]) == 0
    contract = project / "contract.json"
    certificate = tmp_path / "certificate.json"
    executable = tmp_path / "executable.json"
    assert main(["validate", str(project / "project.json")]) == 0
    assert main(["plan", str(contract), "--output", str(certificate)]) == 0
    planned = json.loads(certificate.read_text(encoding="utf-8"))
    from klein.transition.model import TransitionContract

    loaded = TransitionContract.model_validate(json.loads(contract.read_text(encoding="utf-8")))
    implementation = discrete_implementation(loaded)
    implementation_path = tmp_path / "implementation.json"
    implementation_path.write_text(json.dumps(implementation.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
    assert main(["compile", str(contract), str(certificate), str(implementation_path), "--output", str(executable)]) == 0
    run_dir = tmp_path / "run"
    assert main([
        "simulate",
        str(contract),
        str(executable),
        "--output",
        str(run_dir),
        "--initial",
        loaded.initial[0],
        "--operator-ack",
    ]) == 0
    assert main(["inspect", str(run_dir / "evidence.json")]) == 0
    assert main(["verify", str(certificate), "--contract", str(contract)]) == 0
    run_dir.joinpath("contract.json").write_bytes(contract.read_bytes())
    run_dir.joinpath("certificate.json").write_bytes(certificate.read_bytes())
    run_dir.joinpath("implementation.json").write_bytes(implementation_path.read_bytes())
    run_dir.joinpath("executable.json").write_bytes(executable.read_bytes())
    bundle = tmp_path / "run.kcpb"
    exported = api.export_run(run_dir, bundle)
    verified = api.verify_bundle(bundle, Path(exported["trust_policy"]))
    assert verified["ok"]
    assert planned["schema_version"] == "klein.transition.certificate.v1"
    assert main(["doctor"]) == 0


def test_withdrawal_regression_is_reachable_from_the_unified_cli() -> None:
    example = Path("examples/tcc/nominal-blind.json")
    assert main(["plan", str(example), "--json"]) == 0


def test_dmf_stuck_droplet_diverges_and_bypass_replans(tmp_path: Path) -> None:
    nominal = nominal_line()
    planned = solve_contract(nominal)
    assert planned.certificate.status == "feasible"
    assert replay_certificate(nominal, planned.certificate).ok
    stuck = stuck_line()
    executable = compile_executable(
        nominal,
        planned.certificate,
        discrete_implementation(nominal).model_copy(update={"profile": nominal.profile, "backend_id": "dmf-reference"}),
    )
    ran = api.execute(nominal, executable, tmp_path / "stuck", backend="inprocess", true_initial="h-c0", operator_ack=True, scenario_contract=stuck)
    assert ran["session_state"] == "faulted"
    assert ran["divergence"] is True
    recovery = without_direct_move(nominal)
    recovered = solve_contract(recovery)
    assert recovered.certificate.status == "feasible"
    assert recovered.certificate.policy is not None
    assert recovered.certificate.policy.action == "bypass"


def test_mechanical_profile_solves_and_hardware_targets_stay_disarmed() -> None:
    contract = mechanical_contract()
    result = solve_contract(contract)
    assert result.certificate.status == "feasible"
    assert replay_certificate(contract, result.certificate).ok
    assert mechanical_implementation().profile == contract.profile
    refused = hardware_target_allowed("serial:COM3", interlock_closed=True, operator_ack=True)
    assert refused["allowed"] is False
    assert refused["energize"] is False
    emulator = hardware_target_allowed("emulator:lab", interlock_closed=True, operator_ack=True)
    assert emulator["allowed"] is True
    assert emulator["physical_validation"] == "outstanding"


def test_bundle_cannot_promote_itself_or_mock_assurance(tmp_path: Path) -> None:
    private, public, key_id = ephemeral_keypair()
    policy = policy_for_key(public, key_id)
    token = sign_document(
        {
            "schema_version": "klein.timestamp.signed.v1",
            "kind": "external_signed",
            "target_digest": "sha256:" + "ab" * 32,
            "policy_id": policy["policy_id"],
            "gen_time": "2026-12-01T06:00:00Z",
        },
        private,
        key_id,
    )
    assert verify_timestamp(token, policy | {"timestamp_kinds": ["external_signed"]}, token["target_digest"])["ok"]
    local = dict(token)
    local["kind"] = "local_clock"
    local.pop("signature")
    assert not verify_timestamp(local, policy, token["target_digest"])["ok"]
    measurement = sign_document(
        {"schema_version": "klein.attestation.measurement.v1", "kind": "software_measurement", "device_id": "lab", "nonce": "n"},
        private,
        key_id,
    )
    assert verify_attestation(measurement, policy | {"accept_software_measurement": True})["hardware_root"] is False
    assert verify_attestation({"kind": "hardware_root", "signature_algorithm": "Ed25519"}, policy)["ok"] is False
    hostile = dict(policy)
    hostile["allowed_algorithms"] = ["none"]
    assert not verify_timestamp(token, hostile | {"timestamp_kinds": ["external_signed"]}, token["target_digest"])["ok"]
    assert tmp_path.exists()


def test_flagship_simulation_is_repeatable(tmp_path: Path) -> None:
    report = run_flagship(tmp_path)
    assert report["simulation"] is True
    assert report["physical_execution_proved"] is False
    assert report["ok"] is True
    assert "This is a simulation" in (tmp_path / "REPORT.md").read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="existing execution journal"):
        run_flagship(tmp_path)
