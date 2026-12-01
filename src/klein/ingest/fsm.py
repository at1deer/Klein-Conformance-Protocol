"""Turn a declared table into a planning contract.

Rows are the author's declared transitions. They are not measurements, and a
drawing does not determine the dynamics.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from klein.transition.model import TransitionContract


def contract_from_rows(rows: list[dict[str, str]], *, contract_id: str, profile: str) -> TransitionContract:
    """Build one deterministic primary contract from source, action, destination, observation."""

    states: dict[str, dict[str, Any]] = {}
    actions: dict[str, dict[str, Any]] = {}
    for row in rows:
        source = row["source"].strip()
        dest = row["destination"].strip()
        action = row["action"].strip()
        observation = row["observation"].strip()
        for state_id in (source, dest):
            states.setdefault(
                state_id,
                {
                    "id": state_id,
                    "values": {},
                    "controller_observation": state_id,
                    "examiner_observation": state_id,
                },
            )
        states[dest]["controller_observation"] = observation
        states[dest]["examiner_observation"] = observation
        bucket = actions.setdefault(
            action,
            {
                "name": action,
                "controller": "primary",
                "deterministic": True,
                "cost": {"actuation": 1},
                "transitions": [],
            },
        )
        bucket["transitions"].append(
            {"source": source, "outcomes": [{"to": dest, "observation": observation}]}
        )
    if not states or not actions:
        raise ValueError("a transition table needs at least one row")
    initial = rows[0]["source"].strip()
    goals = rows[-1]["destination"].strip()
    return TransitionContract.model_validate(
        {
            "schema_version": "klein.transition.contract.v1",
            "jurisdiction": "PLANNING_MODEL",
            "physical_execution_proved": False,
            "contract_id": contract_id,
            "profile": profile,
            "states": list(states.values()),
            "actions": list(actions.values()),
            "initial": [initial],
            "goals": [{"id": "declared", "states": [goals]}],
            "deadline": max(len(rows), 1),
            "budget": {"actuation": max(len(rows), 1)},
            "notes": "Imported from a declared transition table. The table is not a measurement and does not determine physical dynamics.",
        }
    )


def contract_from_csv(path: Path, *, contract_id: str, profile: str) -> TransitionContract:
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    return contract_from_rows(rows, contract_id=contract_id, profile=profile)


def contract_from_fsm(path: Path) -> TransitionContract:
    """Read a JSON finite-state table. The file is a model, not a CAD result."""

    document = json.loads(path.read_text(encoding="utf-8"))
    rows = document.get("transitions")
    if not isinstance(rows, list):
        raise ValueError("an FSM document needs a transitions list")
    return contract_from_rows(
        rows,
        contract_id=str(document.get("contract_id") or "imported-fsm"),
        profile=str(document.get("profile") or "klein.profile.imported.v1"),
    )
