"""Execute recovery with the examiner's own authority.

The runtime sees disclosed observations and its own journal. It does not read
the simulator's hidden state. Predicted reserve numbers stay distinct from
the resources an execution actually consumed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from klein.examiner.decide import decide
from klein.runtime.session import BackendClient
from klein.transition.information import relapsed_sets
from klein.transition.model import (
    PolicyNode,
    TransitionCertificate,
    TransitionContract,
    belief_keys,
)


def recovery_account(
    budget: dict[str, int],
    predicted: dict[str, int],
    consumed: dict[str, int],
) -> dict[str, Any]:
    """Separate a predicted remainder from the reserve an execution consumed."""

    names = sorted(set(budget) | set(consumed) | set(predicted))
    remaining = {name: budget.get(name, 0) - consumed.get(name, 0) for name in names}
    depleted = sorted(
        name for name, amount in consumed.items() if amount >= budget.get(name, 0) > 0
    )
    return {
        "remaining": remaining,
        "depleted": depleted,
        "predicted_matches_consumed": predicted == consumed,
    }


class ExaminerError(RuntimeError):
    def __init__(self, message: str):
        super().__init__(message)
        self.error_code = "EXAMINER_REJECTED"


class ExaminerRuntime:
    def __init__(
        self,
        contract: TransitionContract,
        certificate: TransitionCertificate,
        backend: BackendClient,
        journal: Path,
        *,
        credential: str,
        session_id: str | None = None,
    ):
        if contract.examiner is None:
            raise ExaminerError("this contract has no examiner")
        if credential not in set(contract.examiner.credentials):
            raise ExaminerError("credential is outside the examiner interface")
        self.contract = contract
        self.certificate = certificate
        self.backend = backend
        self.journal_path = journal
        self.credential = credential
        self.session_id = session_id
        self.consumed: dict[str, int] = dict.fromkeys(contract.examiner.budget, 0)
        self.receipts: list[dict[str, Any]] = []
        self._corr = 0
        self._accepted: set[str] = set()
        journal.parent.mkdir(parents=True, exist_ok=True)
        if journal.exists() and journal.stat().st_size > 0:
            raise ExaminerError("refusing to truncate an examiner journal")
        journal.write_text("", encoding="utf-8")
        self._record("authorized", {"examiner_id": contract.examiner.examiner_id, "credential_accepted": True})

    def recover(self, examiner_observation: str) -> dict[str, Any]:
        decision = decide(self.certificate, examiner_observation)
        self._record("decision", {"observation": examiner_observation, "status": decision["status"]})
        if decision["status"] != "feasible" or not isinstance(decision["policy"], dict):
            return self._result(executed=False, status=str(decision["status"]))
        policy = PolicyNode.model_validate(decision["policy"])
        executed = self._execute(policy)
        return self._result(executed=executed, status="executed" if executed else "incomplete")

    def recover_again(self, examiner_observation: str) -> dict[str, Any]:
        """Second recovery from every relapsed world, not a supplied subset."""

        expected = relapsed_sets(
            self.contract,
            [case for case in self.certificate.examiner_cases if case.policy is not None],
        )
        if not expected:
            self._record("second_decision", {"status": "not_executed", "reason": "no verified first recovery"})
            return self._result(executed=False, status="not_executed")
        trace = "/".join(str(item["action"]) for item in self.receipts) or "-"
        matches = [
            item
            for item in expected
            if item[0] == examiner_observation and f"examiner_action_trace:{trace}" in item[1]
        ]
        if len(matches) != 1:
            self._record("second_decision", {"status": "ambiguous", "observation": examiner_observation})
            return self._result(executed=False, status="ambiguous")
        _observation, information, worlds = matches[0]
        belief = belief_keys(worlds)
        certified = [
            case
            for case in self.certificate.second_recovery_cases
            if case.terminal_belief == belief and case.information == information
        ]
        if len(certified) != 1 or certified[0].policy is None or certified[0].status != "feasible":
            self._record("second_decision", {"status": "infeasible", "belief": belief})
            return self._result(executed=False, status="infeasible")
        executed = self._execute(certified[0].policy)
        return self._result(executed=executed, status="executed" if executed else "incomplete")

    def _execute(self, policy: PolicyNode) -> bool:
        examiner = self.contract.examiner
        assert examiner is not None
        node = policy
        while not node.terminal:
            if node.action is None or node.controller != "examiner" or node.action not in set(examiner.actions):
                self._record("refused", {"reason": "action is outside the examiner interface"})
                return False
            action = self.contract.action_map()[node.action]
            if any(self.consumed.get(name, 0) + cost > examiner.budget[name] for name, cost in action.cost.items()):
                self._record("reserve_exhausted", {"action": node.action, "consumed": dict(self.consumed)})
                return False
            self._corr += 1
            exec_id = f"examiner-{self._corr}"
            message = {
                "v": 1,
                "type": "submit",
                "corr": self._corr,
                "exec_id": exec_id,
                "operation": node.action,
                "args": {"action": node.action},
                "idempotent": action.idempotent,
                "safe_to_retry": False,
                "timeout_ms": 1000,
            }
            self._record("submit", message)
            ack = self.backend.submit(message)
            if not isinstance(ack, dict) or ack.get("exec_id") != exec_id or ack.get("corr") != self._corr:
                self._record("ack_rejected", {"exec_id": exec_id, "ack": ack})
                return False
            if ack.get("status") != "applied" or exec_id in self._accepted:
                self._record("ack_rejected", {"exec_id": exec_id, "ack": ack})
                return False
            self._accepted.add(exec_id)
            for name, cost in action.cost.items():
                self.consumed[name] = self.consumed.get(name, 0) + cost
            observation = self._view(self.backend.observation())
            self._record("observation", observation)
            symbol = observation.get("symbol")
            if not isinstance(symbol, str) or symbol not in node.branches:
                self._record("divergence", {"symbol": symbol})
                return False
            self.receipts.append({"exec_id": exec_id, "action": node.action, "symbol": symbol, "consumed": dict(self.consumed)})
            node = node.branches[symbol]
        self._record("recovery_completed", {"consumed": dict(self.consumed)})
        self._write_reserve()
        return True

    def _view(self, observation: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(observation, dict):
            return {"quality": "missing", "symbol": None}
        raw_signals = observation.get("signals")
        signals: dict[str, Any] = raw_signals if isinstance(raw_signals, dict) else {}
        return {
            "quality": observation.get("quality"),
            "symbol": signals.get("observation"),
            "examiner_observation": signals.get("examiner_observation"),
            "exec_id": observation.get("exec_id"),
            "seq": observation.get("seq"),
        }

    def _result(self, *, executed: bool, status: str) -> dict[str, Any]:
        self._write_reserve()
        return {
            "status": status,
            "executed": executed,
            "consumed": dict(self.consumed),
            "predicted_after_recovery": dict(self.certificate.reserve.examiner_after_recovery_worst),
            "predicted_after_second": self.certificate.reserve.examiner_after_second_recovery_worst,
            "receipts": list(self.receipts),
            "physical_execution_proved": False,
        }

    def _write_reserve(self) -> None:
        budget = dict(self.contract.examiner.budget) if self.contract.examiner is not None else {}
        account = recovery_account(
            budget,
            dict(self.certificate.reserve.examiner_after_recovery_worst),
            dict(self.consumed),
        )
        payload = {
            "predicted_after_recovery": dict(self.certificate.reserve.examiner_after_recovery_worst),
            "predicted_after_second": self.certificate.reserve.examiner_after_second_recovery_worst,
            "consumed": dict(sorted(self.consumed.items())),
            "depleted": account["depleted"],
        }
        self.journal_path.with_name(self.journal_path.stem + ".reserve.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def _record(self, kind: str, payload: dict[str, Any]) -> None:
        body = dict(payload)
        if self.session_id and "session_id" not in body:
            body["session_id"] = self.session_id
        with self.journal_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"kind": kind, "payload": body}, sort_keys=True, default=str) + "\n")


def run_recovery_campaign(directory: Path) -> dict[str, Any]:
    """Execute the three recovery demonstrations. This is a simulation."""

    from klein.profiles.reference import discrete_implementation
    from klein.runtime.backends import InProcessBackend
    from klein.runtime.device import DeviceScenario
    from klein.runtime.session import RuntimeSession
    from klein.transition.compiler import compile_executable
    from klein.transition.examples import recovery_contract
    from klein.transition.planner import solve_contract

    directory.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"simulation": True, "physical_execution_proved": False}
    for name, separate, reserve in (("ambiguous", False, 1), ("depleted", True, 1), ("repeated", True, 2)):
        folder = directory / name
        folder.mkdir(parents=True, exist_ok=True)
        contract = recovery_contract(separate=separate, reserve=reserve)
        certificate = solve_contract(contract).certificate
        implementation = discrete_implementation(contract)
        executable = compile_executable(contract, certificate, implementation)
        scenario = DeviceScenario(
            backend_id=implementation.backend_id,
            profile=contract.profile,
            contract=contract,
            true_initial="ready_l",
        )
        backend = InProcessBackend(scenario)
        session = RuntimeSession(backend, executable, folder / "primary.jsonl", contract=contract)
        session.connect()
        session.validate()
        session.arm(operator_ack=True)
        session.run()
        symbol = session.evidence()["observations"][-1]["signals"]["examiner_observation"]
        examiner = ExaminerRuntime(
            contract,
            certificate,
            backend,
            folder / "examiner.jsonl",
            credential=contract.examiner.credentials[0] if contract.examiner else "",
        )
        first = examiner.recover(str(symbol))
        second_status = "not_requested"
        if separate:
            disturbed = backend.device.disturb(dict(contract.relapse.transitions))
            second = examiner.recover_again(str(disturbed["signals"]["examiner_observation"]))
            second_status = str(second["status"])
        report[name] = {
            "executed": first["executed"],
            "status": first["status"],
            "consumed": first["consumed"],
            "predicted_after_recovery": first["predicted_after_recovery"],
            "second_status": second_status,
            "physical_execution_proved": False,
        }
    return report
