"""Run one host session against a KCP wire v1 backend command.

The command is a third-party executable prefix. This module appends the
scenario path. An omitted command uses the in-process reference device.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from klein.profiles.reference import discrete_implementation
from klein.runtime.backends import InProcessBackend, SubprocessBackend
from klein.runtime.device import DeviceScenario
from klein.runtime.session import RuntimeSession
from klein.transition.compiler import compile_executable
from klein.transition.examples import recovery_contract
from klein.transition.planner import solve_contract


def execute_scenario(
    scenario: DeviceScenario,
    directory: Path,
    command: list[str] | None = None,
) -> dict[str, Any]:
    directory.mkdir(parents=True, exist_ok=True)
    certificate = solve_contract(scenario.contract).certificate
    implementation = discrete_implementation(scenario.contract)
    if implementation.backend_id != scenario.backend_id:
        raise ValueError("scenario backend_id does not match the reference implementation")
    executable = compile_executable(scenario.contract, certificate, implementation)
    scenario_path = directory / "scenario.json"
    scenario_path.write_text(scenario.model_dump_json(), encoding="utf-8")
    backend: InProcessBackend | SubprocessBackend
    if command is None:
        backend = InProcessBackend(scenario)
    else:
        backend = SubprocessBackend(scenario_path, [*command, str(scenario_path)])
    try:
        session = RuntimeSession(backend, executable, directory / "journal.jsonl", contract=scenario.contract)
        session.connect()
        session.validate()
        session.arm(operator_ack=True)
        final = session.run()
        evidence = session.evidence()
        signals = evidence["observations"][-1]["signals"] if evidence["observations"] else {}
        return {
            "state": final.value,
            "symbol": signals.get("examiner_observation"),
            "physical_execution_proved": False,
        }
    finally:
        backend.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the reference host against one wire backend.")
    parser.add_argument("--command", nargs="*", default=None, help="backend executable and arguments before the scenario path")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    contract = recovery_contract(separate=True, reserve=2)
    implementation = discrete_implementation(contract)
    scenario = DeviceScenario(
        backend_id=implementation.backend_id,
        profile=contract.profile,
        contract=contract,
        true_initial="ready_l",
    )
    result = execute_scenario(scenario, args.output, args.command)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["state"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
