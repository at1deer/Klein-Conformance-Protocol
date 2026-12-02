from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from klein.tcc.withdrawal_checker import verify_withdrawal
from klein.tcc.withdrawal_model import WithdrawalCertificate, WithdrawalProblem
from klein.tcc.withdrawal_planner import solve_withdrawal
from klein.tools.tcc import main

EXAMPLES = Path("examples/tcc")


def problem(name: str) -> WithdrawalProblem:
    return WithdrawalProblem.model_validate(json.loads((EXAMPLES / f"{name}.json").read_text()))


@pytest.mark.parametrize(
    ("name", "cost", "prepared", "n"),
    [
        ("rigid-observed", 0, (0, 1, 2, 3), 4),
        ("nominal-blind", 20, (5, 6, 7, 8), 4),
        ("robust-blind", 24, (6, 7, 8, 9), 12),
        ("correctable-blind", 36, (6, 9, 12, 15), 12),
    ],
)
def test_four_conditions_match_oracles(name, cost, prepared, n):
    p = problem(name)
    result = solve_withdrawal(p)
    assert result.status == "feasible" and result.certificate is not None
    assert result.certificate.material_cost == cost
    checked = verify_withdrawal(p, result.certificate)
    assert checked.ok
    assert checked.checked_executions == n and checked.prepared_states == prepared


def test_public_schema_and_cli_run(tmp_path, capsys, monkeypatch):
    problem_path = (EXAMPLES / "nominal-blind.json").resolve()
    p_schema_path = Path("schemas/tcc_withdrawal_problem.schema.json")
    c_schema_path = Path("schemas/tcc_withdrawal_certificate.schema.json")
    p_schema, c_schema = [json.loads(path.read_text()) for path in (p_schema_path, c_schema_path)]
    Draft202012Validator.check_schema(p_schema)
    Draft202012Validator.check_schema(c_schema)
    Draft202012Validator(p_schema).validate(json.loads(problem_path.read_text()))
    certificate = tmp_path / "certificate.json"
    monkeypatch.chdir(tmp_path)
    assert main(["plan", str(problem_path), "--certificate", str(certificate)]) == 0
    planned = json.loads(capsys.readouterr().out)
    Draft202012Validator(c_schema).validate(planned["certificate"])
    assert main(["verify", str(problem_path), str(certificate)]) == 0
    checked = json.loads(capsys.readouterr().out)
    assert checked["status"] == "verified" and not checked["physical_execution_proved"]
    assert main(["plan", str(problem_path), "--certificate", str(certificate)]) == 1
    assert json.loads(certificate.read_text()) == planned["certificate"]


def test_model_binding_covers_faults_goals_protection_and_budgets():
    p = problem("robust-blind")
    w = solve_withdrawal(p).certificate
    assert w is not None
    for edit in (
        {"max_material_cost": 80},
        {"goal": [5]},
        {"protected_pairs": []},
        {"controller_observations": ["different"] * p.state_count},
        {"initial": [0, 1, 2], "protected_pairs": [[0, 1], [0, 2], [1, 2]]},
        {"fault_worlds": [p.fault_worlds[0].model_dump()]},
        {"generators": {}},
    ):
        changed = WithdrawalProblem.model_validate(p.model_dump() | edit)
        assert not verify_withdrawal(changed, w).ok


def test_replay_enforces_global_protection_and_examiner_requirements():
    p = problem("robust-blind")
    w = solve_withdrawal(p).certificate
    assert w is not None
    terminal = WithdrawalProblem.model_validate(p.model_dump() | {"protection_stage": "terminal"})
    checked = verify_withdrawal(terminal, w.model_copy(update={"model_digest": terminal.binding()}))
    assert not checked.ok and "protected distinction" in checked.reason
    p = problem("correctable-blind")
    w = solve_withdrawal(p).certificate
    assert w is not None
    assert not verify_withdrawal(p, w.model_copy(update={"examiner": None})).ok
    command_table = dict(w.examiner or {})
    assert command_table
    sample = next(iter(command_table))
    command_table[sample] = next(c for c in (p.examiner.actions if p.examiner else ()) if c != command_table[sample])
    assert not verify_withdrawal(p, w.model_copy(update={"examiner": command_table})).ok


def test_malformed_and_claim_escalation_are_rejected(tmp_path, capsys):
    p = problem("nominal-blind")
    c = solve_withdrawal(p).certificate
    assert c is not None
    for key, value in [
        ("physical_execution_proved", True), ("physical_execution_proved", 0),
        ("jurisdiction", "PHYSICAL_EXECUTION"), ("kind", "OPTIMALITY"),
        ("material_cost", float("nan")), ("extra", "undeclared"),
    ]:
        with pytest.raises(ValidationError):
            WithdrawalCertificate.model_validate(c.model_dump() | {key: value})
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text('{"schema_version":1,"schema_version":1}')
    assert main(["plan", str(duplicate)]) == 1
    assert "duplicate" in capsys.readouterr().err
    nonfinite = tmp_path / "nonfinite.json"
    nonfinite.write_text('{"max_material_cost": NaN}')
    assert main(["plan", str(nonfinite)]) == 1
    assert "non-finite" in capsys.readouterr().err


def test_limited_search_is_not_an_impossibility_certificate(monkeypatch):
    import klein.tcc.withdrawal_planner as planner

    p = problem("nominal-blind")
    too_little = WithdrawalProblem.model_validate(p.model_dump() | {"max_material_cost": 0})
    exhausted = solve_withdrawal(too_little)
    assert exhausted.status == "not_found" and exhausted.certificate is None
    monkeypatch.setattr(planner, "MAX_SEARCH_WORK", 1)
    interrupted = solve_withdrawal(p)
    assert interrupted.status == "resource_limit" and interrupted.certificate is None
