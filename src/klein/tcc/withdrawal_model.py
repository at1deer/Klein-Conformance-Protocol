"""Versioned public inputs and feasibility witnesses for finite TCC preparation."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from klein.common.hashing import canonical_json_sha256_ref, parse_ijson

MAX_INPUT_BYTES = 1 << 20
MAX_STATES = 64
MAX_INITIAL = 16
MAX_GENERATORS = 64
MAX_PROGRAMS = 32
MAX_WORLDS = 16
MAX_MATERIAL_COST = 256
MAX_SEARCH_STATES = 100_000
MAX_SEARCH_WORK = 6_000_000
MODEL_VERSION = "klein.tcc.withdrawal_problem.v1"
CERT_VERSION = "klein.tcc.withdrawal_certificate.v1"

Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")]
State = Annotated[int, Field(ge=0, lt=MAX_STATES)]
Count = Annotated[int, Field(ge=0, le=MAX_MATERIAL_COST)]
OutcomeRow = Annotated[list[State | None], Field(min_length=1, max_length=MAX_STATES)]
Permutation = Annotated[list[State], Field(min_length=1, max_length=MAX_STATES)]
ObservationRow = Annotated[list[Name], Field(min_length=1, max_length=MAX_STATES)]
StatePair = Annotated[list[State], Field(min_length=2, max_length=2)]
ProgramTable = Annotated[dict[Name, OutcomeRow], Field(min_length=1, max_length=MAX_PROGRAMS)]


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class FaultWorld(_Strict):
    """Every candidate program has a row; null denotes no safe successful outcome."""

    name: Name
    outcomes: ProgramTable


class Examiner(_Strict):
    """One separately budgeted command per terminal observation, restoring preparation."""

    observations: ObservationRow
    actions: ProgramTable
    max_commands_per_execution: Literal[1]

    @field_validator("max_commands_per_execution", mode="before")
    @classmethod
    def _strict_one(cls, value: Any) -> Any:
        if type(value) is not int or value != 1:
            raise ValueError("examiner command budget must be integer 1")
        return value


class _PlanningOnly(_Strict):
    jurisdiction: Literal["PLANNING_MODEL"]
    physical_execution_proved: Literal[False]

    @field_validator("physical_execution_proved", mode="before")
    @classmethod
    def _strict_false(cls, value: Any) -> Any:
        if value is not False:
            raise ValueError("physical_execution_proved must be boolean false")
        return value


class WithdrawalProblem(_PlanningOnly):
    schema_version: Literal["klein.tcc.withdrawal_problem.v1"]
    model_id: Name
    state_count: Annotated[int, Field(ge=1, le=MAX_STATES)]
    initial: Annotated[list[State], Field(min_length=1, max_length=MAX_INITIAL)]
    generators: Annotated[dict[Name, Permutation], Field(max_length=MAX_GENERATORS)]
    max_material_cost: Count
    max_programs: Annotated[int, Field(ge=1, le=MAX_PROGRAMS)]
    controller_observations: ObservationRow | None
    fault_worlds: Annotated[list[FaultWorld], Field(min_length=1, max_length=MAX_WORLDS)]
    goal: Annotated[list[State], Field(min_length=1, max_length=MAX_STATES)]
    protected_pairs: Annotated[list[StatePair], Field(max_length=120)]
    protection_stage: Literal["prepared", "terminal", "corrected"]
    examiner: Examiner | None

    @model_validator(mode="after")
    def _validate_shape(self) -> WithdrawalProblem:
        count = self.state_count
        states = set(range(count))
        starts = set(self.initial)
        if len(starts) != len(self.initial) or not starts <= states:
            raise ValueError("initial states must be unique and in range")
        if len(set(self.goal)) != len(self.goal) or not set(self.goal) <= states:
            raise ValueError("goal states must be unique and in range")
        for name, permutation in self.generators.items():
            if len(permutation) != count or set(permutation) != states:
                raise ValueError(f"generator {name} is not a permutation of the state space")
        if self.controller_observations is not None and len(self.controller_observations) != count:
            raise ValueError("controller observation table length differs from state_count")
        if len({world.name for world in self.fault_worlds}) != len(self.fault_worlds):
            raise ValueError("fault world names must be unique")
        names = set(self.fault_worlds[0].outcomes)
        for world in self.fault_worlds:
            if set(world.outcomes) != names:
                raise ValueError("all fault worlds must declare the same program names")
            _validate_rows(world.outcomes, count)
        if self.max_programs > len(names):
            raise ValueError("control budget exceeds the number of declared programs")
        if self.protection_stage == "corrected" and self.examiner is None:
            raise ValueError("corrected protection requires an examiner")
        pairs: set[tuple[int, int]] = set()
        for pair in self.protected_pairs:
            if len(pair) != 2 or pair[0] >= pair[1] or not set(pair) <= starts:
                raise ValueError("protected pairs must be ordered distinct initial states")
            key = (pair[0], pair[1])
            if key in pairs:
                raise ValueError("protected pairs must be unique")
            pairs.add(key)
        if self.examiner is not None:
            if len(self.examiner.observations) != count:
                raise ValueError("examiner observation table length differs from state_count")
            _validate_rows(self.examiner.actions, count)
        return self

    def binding(self) -> str:
        return canonical_json_sha256_ref(self.model_dump(mode="json"))

    def controller_observation(self, prepared_state: int) -> str:
        return "blind" if self.controller_observations is None else self.controller_observations[prepared_state]


class WithdrawalCertificate(_PlanningOnly):
    schema_version: Literal["klein.tcc.withdrawal_certificate.v1"]
    kind: Literal["FEASIBILITY"]
    model_digest: Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
    material_word: Annotated[list[Name], Field(max_length=MAX_MATERIAL_COST)]
    material_cost: Count
    controller: Annotated[dict[Name, Name], Field(min_length=1, max_length=MAX_INITIAL)]
    examiner: Annotated[dict[Name, Name], Field(max_length=MAX_STATES)] | None


def _validate_rows(table: dict[str, list[int | None]], count: int) -> None:
    for name, row in table.items():
        if len(row) != count or any(value is not None and value >= count for value in row):
            raise ValueError(f"outcome row {name} has the wrong length or an out-of-range state")


def read_document(path: Path) -> Any:
    """Read only bounded regular files; reject duplicates and nonfinite input syntax."""
    if not path.is_file():
        raise ValueError(f"{path} is not a regular file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError(f"JSON document exceeds {MAX_INPUT_BYTES} bytes")
    return parse_ijson(raw.decode("utf-8"))
