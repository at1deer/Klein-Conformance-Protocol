"""The same host session must agree across independent wire backends."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from klein.profiles.reference import discrete_implementation
from klein.runtime.device import DeviceScenario
from klein.tools.backend_conformance import execute_scenario
from klein.transition.examples import recovery_contract

RUST_MANIFEST = Path("verifiers/rust/Cargo.toml")


def _rust_backend() -> list[str]:
    cargo = shutil.which("cargo")
    if cargo is None:
        candidate = Path.home() / ".cargo" / "bin" / ("cargo.exe" if sys.platform == "win32" else "cargo")
        if candidate.is_file():
            cargo = str(candidate)
            os.environ["PATH"] = str(candidate.parent) + os.pathsep + os.environ.get("PATH", "")
    if cargo is None:
        pytest.skip("cargo is not available")
    subprocess.run([cargo, "build", "--locked", "--manifest-path", str(RUST_MANIFEST)], check=True, capture_output=True)
    name = "klein-verifier-rs.exe" if sys.platform == "win32" else "klein-verifier-rs"
    binary = Path("verifiers/rust/target/debug") / name
    return [str(binary), "serve-backend"]


def test_inprocess_python_and_rust_backends_reach_the_same_observation(tmp_path: Path) -> None:
    contract = recovery_contract(separate=True, reserve=2)
    implementation = discrete_implementation(contract)
    scenario = DeviceScenario(
        backend_id=implementation.backend_id,
        profile=contract.profile,
        contract=contract,
        true_initial="ready_l",
    )
    commands: list[list[str] | None] = [
        None,
        [sys.executable, "-m", "klein.runtime.agent"],
        _rust_backend(),
    ]
    results = [
        execute_scenario(scenario, tmp_path / str(index), command)
        for index, command in enumerate(commands)
    ]
    assert [item["state"] for item in results] == ["completed", "completed", "completed"]
    assert len({item["symbol"] for item in results}) == 1
    assert results[0]["symbol"]
    assert all(item["physical_execution_proved"] is False for item in results)
