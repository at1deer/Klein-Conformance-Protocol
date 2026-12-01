"""Versioned finite transition contracts and planning certificates.

A contract is a planning model. Nothing in this module records physical
execution or authorizes a device.
"""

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

CONTRACT_VERSION = "klein.transition.contract.v1"
CERT_VERSION = "klein.transition.certificate.v1"
EXEC_VERSION = "klein.executable_contract.v1"
IMPL_VERSION = "klein.transition.implementation.v1"
MAX_INPUT_BYTES = 1 << 20
MAX_STATES = 48
MAX_ACTIONS = 64

Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")]
Controller = Literal["primary", "examiner"]
DisclosedChannel = Literal["examiner_observation", "controller_observation", "action_trace"]
Realization = Literal["none", "simulated", "emulated", "hardware_unvalidated"]
PlanStatus = Literal[
    "feasible",
    "infeasible",
    "resource_limit",
    "ambiguous",
    "feasible_recovery_infeasible",
]
RecoveryRequirement = Literal["not_required", "report_only", "required"]
TerminationReason = Literal[
    "found",
    "exhausted",
    "belief_limit",
    "expansion_limit",
    "time_limit",
    "deadline_exhausted",
]


class TransitionModelError(ValueError):
    """The contract text is not a usable planning model."""

    def __init__(self, message: str):
        super().__init__(message)
        self.error_code = "TRANSITION_MODEL_INVALID"


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


def _nonneg_map(values: dict[str, int], label: str) -> dict[str, int]:
    for key, value in values.items():
        if type(value) is not int or value < 0:
            raise ValueError(f"{label}.{key} must be a non-negative integer")
    return values


class Variable(_Strict):
    name: Name
    kind: Literal["enum", "int", "bool"]
    domain: list[Name] | None = None
    minimum: int | None = None
    maximum: int | None = None

    @model_validator(mode="after")
    def _shape(self) -> Variable:
        if self.kind == "enum" and not self.domain:
            raise ValueError(f"enum variable {self.name} requires a domain")
        if self.kind != "enum" and self.domain is not None:
            raise ValueError(f"variable {self.name} does not use an enum domain")
        if self.kind == "int" and self.minimum is not None and self.maximum is not None:
            if self.minimum > self.maximum:
                raise ValueError(f"variable {self.name} has an empty integer range")
        return self


class StateSpec(_Strict):
    id: Name
    values: dict[Name, str | int | bool]
    tags: list[Name] = Field(default_factory=list)
    controller_observation: Name
    examiner_observation: Name


class Outcome(_Strict):
    to: Name
    observation: Name
    fault: Name | None = None
    disables: list[Name] = Field(default_factory=list)
    enables: list[Name] = Field(default_factory=list)


class TransitionSpec(_Strict):
    source: Name
    outcomes: Annotated[list[Outcome], Field(min_length=1, max_length=8)]


class ActionSpec(_Strict):
    name: Name
    controller: Controller
    deterministic: bool
    idempotent: bool = False
    safe_to_retry: bool = False
    cost: dict[Name, int] = Field(default_factory=dict)
    transitions: Annotated[list[TransitionSpec], Field(min_length=1, max_length=MAX_STATES)]

    @field_validator("cost")
    @classmethod
    def _cost(cls, value: dict[str, int]) -> dict[str, int]:
        return _nonneg_map(value, "cost")


class GoalCondition(_Strict):
    id: Name
    states: list[Name] = Field(default_factory=list)
    tags: list[Name] = Field(default_factory=list)


class Invariant(_Strict):
    id: Name
    forbidden_states: list[Name] = Field(default_factory=list)
    forbidden_tags: list[Name] = Field(default_factory=list)


def _default_channels() -> list[DisclosedChannel]:
    return ["examiner_observation"]


class ExaminerInterface(_Strict):
    examiner_id: Name
    actions: Annotated[list[Name], Field(min_length=1, max_length=MAX_ACTIONS)]
    goal_states: Annotated[list[Name], Field(min_length=1, max_length=MAX_STATES)]
    regions: list[Name] = Field(default_factory=list)
    credentials: list[Name] = Field(default_factory=list)
    observable_symbols: Annotated[list[Name], Field(min_length=1)]
    budget: dict[Name, int]
    deadline: Annotated[int, Field(ge=1, le=32)]
    post_success_actions: list[Name] = Field(default_factory=list)
    disclosed_channels: list[DisclosedChannel] = Field(default_factory=_default_channels)

    @field_validator("budget")
    @classmethod
    def _budget(cls, value: dict[str, int]) -> dict[str, int]:
        if not value:
            raise ValueError("examiner budget must name at least one resource")
        return _nonneg_map(value, "examiner.budget")

    @field_validator("disclosed_channels")
    @classmethod
    def _channels(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("disclosed channels must be unique")
        if "examiner_observation" not in value:
            raise ValueError("the examiner observation is always part of its transcript")
        return value


class RelapseSpec(_Strict):
    enabled: bool = False
    transitions: dict[Name, Name] = Field(default_factory=dict)


class SearchLimits(_Strict):
    max_beliefs: Annotated[int, Field(ge=1, le=20_000)] = 2_000
    max_expansions: Annotated[int, Field(ge=1, le=200_000)] = 20_000
    max_milliseconds: Annotated[int, Field(ge=1, le=120_000)] = 5_000


class _PlanningOnly(_Strict):
    jurisdiction: Literal["PLANNING_MODEL"]
    physical_execution_proved: Literal[False]

    @field_validator("physical_execution_proved", mode="before")
    @classmethod
    def _false(cls, value: Any) -> Any:
        if value is not False:
            raise ValueError("physical_execution_proved must be boolean false")
        return value


class TransitionContract(_PlanningOnly):
    schema_version: Literal["klein.transition.contract.v1"]
    contract_id: Name
    profile: Name
    variables: list[Variable] = Field(default_factory=list)
    states: Annotated[list[StateSpec], Field(min_length=1, max_length=MAX_STATES)]
    actions: Annotated[list[ActionSpec], Field(min_length=1, max_length=MAX_ACTIONS)]
    initial: Annotated[list[Name], Field(min_length=1, max_length=16)]
    goal_mode: Literal["any", "all"] = "any"
    goals: Annotated[list[GoalCondition], Field(min_length=1, max_length=16)]
    invariants: list[Invariant] = Field(default_factory=list)
    protected_distinctions: list[list[Name]] = Field(default_factory=list)
    protection_stage: Literal["terminal", "corrected"] = "terminal"
    partial_observability: bool = True
    examiner: ExaminerInterface | None = None
    relapse: RelapseSpec = Field(default_factory=RelapseSpec)
    deadline: Annotated[int, Field(ge=1, le=32)]
    budget: dict[Name, int]
    preparation_cost: dict[Name, int] = Field(default_factory=dict)
    fault_families: list[Name] = Field(default_factory=list)
    recovery_requirement: RecoveryRequirement = "report_only"
    search_limits: SearchLimits = Field(default_factory=SearchLimits)
    notes: Annotated[str, StringConstraints(max_length=2_000)] = ""

    @field_validator("budget", "preparation_cost")
    @classmethod
    def _maps(cls, value: dict[str, int]) -> dict[str, int]:
        return _nonneg_map(value, "resource")

    @model_validator(mode="after")
    def _wellformed(self) -> TransitionContract:
        if not self.budget:
            raise ValueError("budget must name at least one resource")
        states = {state.id: state for state in self.states}
        if len(states) != len(self.states):
            raise ValueError("state ids must be unique")
        actions = {action.name: action for action in self.actions}
        if len(actions) != len(self.actions):
            raise ValueError("action names must be unique")
        variables = {variable.name: variable for variable in self.variables}
        if len(variables) != len(self.variables):
            raise ValueError("variable names must be unique")
        for state in self.states:
            if set(state.values) != set(variables):
                raise ValueError(f"state {state.id} must assign every declared variable")
            for name, value in state.values.items():
                _check_value(variables[name], value)
        if len(set(self.initial)) != len(self.initial) or not set(self.initial) <= set(states):
            raise ValueError("initial states must be unique and declared")
        if not self.partial_observability and len(self.initial) != 1:
            raise ValueError("full observability requires a single initial state")
        faults = set(self.fault_families)
        if len(faults) != len(self.fault_families):
            raise ValueError("fault family names must be unique")
        for action in self.actions:
            unknown = set(action.cost) - set(self.budget)
            if action.controller == "examiner" and self.examiner is not None:
                unknown = set(action.cost) - set(self.examiner.budget)
            if unknown:
                raise ValueError(f"action {action.name} spends an undeclared resource")
            seen_sources: set[str] = set()
            for edge in action.transitions:
                if edge.source in seen_sources:
                    raise ValueError(f"action {action.name} repeats source {edge.source}")
                seen_sources.add(edge.source)
                if edge.source not in states:
                    raise ValueError(f"action {action.name} names an unknown source")
                if action.deterministic and len(edge.outcomes) != 1:
                    raise ValueError(f"deterministic action {action.name} has multiple outcomes")
                observations: set[str] = set()
                for outcome in edge.outcomes:
                    if outcome.to not in states:
                        raise ValueError(f"action {action.name} names an unknown destination")
                    if outcome.fault is not None and outcome.fault not in faults:
                        raise ValueError(f"undeclared fault family {outcome.fault}")
                    for changed in (*outcome.disables, *outcome.enables):
                        if changed not in actions:
                            raise ValueError(f"action {action.name} changes an unknown action")
                    dest = states[outcome.to]
                    expected = (
                        dest.examiner_observation
                        if action.controller == "examiner"
                        else dest.controller_observation
                    )
                    if outcome.observation != expected:
                        raise ValueError(
                            f"action {action.name} observation does not match the destination sensor"
                        )
                    observations.add(outcome.observation)
                if not action.deterministic and len(observations) != len(edge.outcomes):
                    raise ValueError(
                        f"nondeterministic action {action.name} must give each outcome a distinct observation"
                    )
        for goal in self.goals:
            if not goal.states and not goal.tags:
                raise ValueError(f"goal {goal.id} names neither states nor tags")
            if not set(goal.states) <= set(states):
                raise ValueError(f"goal {goal.id} names an unknown state")
        for invariant in self.invariants:
            if not set(invariant.forbidden_states) <= set(states):
                raise ValueError(f"invariant {invariant.id} names an unknown state")
        for pair in self.protected_distinctions:
            if len(pair) != 2 or pair[0] == pair[1] or not set(pair) <= set(states):
                raise ValueError("protected distinctions must be pairs of distinct declared states")
        extra_prep = set(self.preparation_cost) - set(self.budget)
        if extra_prep:
            raise ValueError("preparation cost names a resource outside the primary budget")
        for name, cost in self.preparation_cost.items():
            if cost > self.budget[name]:
                raise ValueError(f"preparation cost exceeds the budget for {name}")
        if self.recovery_requirement == "required" and self.examiner is None:
            raise ValueError("required recovery needs an examiner interface")
        if self.examiner is not None:
            if self.protection_stage == "corrected" and not self.examiner.observable_symbols:
                raise ValueError("corrected protection needs examiner observations")
            known = set(self.examiner.observable_symbols)
            for state in self.states:
                if state.examiner_observation not in known:
                    raise ValueError(f"state {state.id} has an examiner observation outside the interface")
            for name in self.examiner.actions:
                action = actions.get(name)
                if action is None or action.controller != "examiner":
                    raise ValueError(f"examiner action {name} is not an examiner-controlled action")
            if not set(self.examiner.post_success_actions) <= set(self.examiner.actions):
                raise ValueError("post-success actions must belong to the examiner")
            if not set(self.examiner.goal_states) <= set(states):
                raise ValueError("examiner goals must be declared states")
        if self.relapse.enabled:
            for source, dest in self.relapse.transitions.items():
                if source not in states or dest not in states:
                    raise ValueError("relapse transitions must name declared states")
        return self

    def digest(self) -> str:
        return canonical_json_sha256_ref(self.model_dump(mode="json"))

    def state_map(self) -> dict[str, StateSpec]:
        return {state.id: state for state in self.states}

    def action_map(self) -> dict[str, ActionSpec]:
        return {action.name: action for action in self.actions}

    def resource_order(self) -> list[str]:
        return sorted(self.budget)

    def examiner_resource_order(self) -> list[str]:
        if self.examiner is None:
            return []
        return sorted(self.examiner.budget)

    def forbidden(self) -> set[str]:
        blocked = {state for invariant in self.invariants for state in invariant.forbidden_states}
        tagged = {tag for invariant in self.invariants for tag in invariant.forbidden_tags}
        for state in self.states:
            if tagged.intersection(state.tags):
                blocked.add(state.id)
        return blocked

    def is_goal_state(self, state_id: str) -> bool:
        state = self.state_map()[state_id]
        hits = [
            state_id in goal.states or bool(set(goal.tags).intersection(state.tags)) for goal in self.goals
        ]
        return all(hits) if self.goal_mode == "all" else any(hits)


class PolicyNode(_Strict):
    belief: Annotated[list[str], Field(min_length=1, max_length=64)]
    terminal: bool = False
    action: Name | None = None
    controller: Controller | None = None
    branches: dict[Name, PolicyNode] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _shape(self) -> PolicyNode:
        if self.terminal:
            if self.action is not None or self.branches or self.controller is not None:
                raise ValueError("a terminal policy node cannot name an action")
        elif self.action is None or self.controller is None or not self.branches:
            raise ValueError("a nonterminal policy node requires an action and branches")
        return self


class ExaminerCase(_Strict):
    terminal_belief: list[str]
    examiner_observation: Name
    information: list[Annotated[str, StringConstraints(min_length=1, max_length=256)]] = Field(
        default_factory=list
    )
    status: Literal["feasible", "infeasible", "ambiguous"]
    policy: PolicyNode | None = None
    remaining_worst: dict[Name, int] = Field(default_factory=dict)
    singleton_feasible: bool = False


class ReserveLedger(_Strict):
    preparation: dict[Name, int]
    primary_initial: dict[Name, int]
    primary_remaining_worst: dict[Name, int]
    examiner_initial: dict[Name, int]
    examiner_after_recovery_worst: dict[Name, int]
    examiner_after_second_recovery_worst: dict[Name, int] | None = None
    depleted: list[Name] = Field(default_factory=list)


class TransitionCertificate(_PlanningOnly):
    schema_version: Literal["klein.transition.certificate.v1"]
    contract_digest: str
    status: PlanStatus
    optimality: Literal["feasible_not_optimal", "not_applicable"]
    search_complete: bool
    explored_beliefs: Annotated[int, Field(ge=0)]
    expansions: Annotated[int, Field(ge=0)]
    termination_reason: TerminationReason
    policy: PolicyNode | None = None
    examiner_status: Literal["not_required", "feasible", "infeasible", "ambiguous", "not_evaluated"]
    examiner_cases: list[ExaminerCase] = Field(default_factory=list)
    second_recovery_cases: list[ExaminerCase] = Field(default_factory=list)
    second_recovery_status: Literal["not_applicable", "feasible", "infeasible", "ambiguous"]
    protection_status: Literal["preserved", "violated", "not_applicable"]
    reserve: ReserveLedger
    witness_leaves: Annotated[int, Field(ge=0)]
    infeasibility_independently_proved: Literal[False] = False

    @field_validator("infeasibility_independently_proved", mode="before")
    @classmethod
    def _not_proved(cls, value: Any) -> Any:
        if value is not False:
            raise ValueError("infeasibility is not an independently proved claim of this certificate")
        return value

    @field_validator("contract_digest")
    @classmethod
    def _digest(cls, value: str) -> str:
        if not value.startswith("sha256:") or len(value) != 7 + 64:
            raise ValueError("contract_digest must be a sha256 reference")
        return value


class Binding(_Strict):
    action: Name
    operation: Name
    args: dict[Name, str | int | bool] = Field(default_factory=dict)


class ImplementationMap(_Strict):
    schema_version: Literal["klein.transition.implementation.v1"]
    profile: Name
    backend_id: Name
    physical_realization: Realization
    bindings: list[Binding]


class RunbookStep(_Strict):
    belief: list[str]
    action: Name
    controller: Controller
    operation: Name
    args: dict[Name, str | int | bool]
    idempotent: bool
    safe_to_retry: bool
    observations: list[Name]


class ExecutableContract(_Strict):
    schema_version: Literal["klein.executable_contract.v1"]
    contract_digest: str
    certificate_digest: str
    implementation_digest: str
    policy_digest: str
    profile: Name
    backend_id: Name
    physical_realization: Realization
    physical_validation: Literal["not_applicable", "outstanding"]
    policy: PolicyNode
    examiner_cases: list[ExaminerCase] = Field(default_factory=list)
    steps: list[RunbookStep]
    jurisdiction: Literal["PLANNING_MODEL"] = "PLANNING_MODEL"
    physical_execution_proved: Literal[False] = False

    @field_validator("physical_execution_proved", mode="before")
    @classmethod
    def _execution_false(cls, value: Any) -> Any:
        if value is not False:
            raise ValueError("physical_execution_proved must be boolean false")
        return value


def _check_value(variable: Variable, value: str | int | bool) -> None:
    if variable.kind == "bool":
        if type(value) is not bool:
            raise ValueError(f"variable {variable.name} requires a boolean")
        return
    if variable.kind == "int":
        if type(value) is not int:
            raise ValueError(f"variable {variable.name} requires an integer")
        if variable.minimum is not None and value < variable.minimum:
            raise ValueError(f"variable {variable.name} is below its minimum")
        if variable.maximum is not None and value > variable.maximum:
            raise ValueError(f"variable {variable.name} is above its maximum")
        return
    if type(value) is not str or variable.domain is None or value not in variable.domain:
        raise ValueError(f"variable {variable.name} is outside its enum domain")


def world_key(state: str, disabled: frozenset[str]) -> str:
    return state + "|" + ",".join(sorted(disabled))


def parse_world_key(key: str) -> tuple[str, frozenset[str]]:
    state, separator, rest = key.partition("|")
    if separator != "|":
        raise TransitionModelError(f"malformed world key: {key}")
    disabled = frozenset(part for part in rest.split(",") if part)
    return state, disabled


def belief_keys(worlds: frozenset[tuple[str, frozenset[str]]]) -> list[str]:
    return sorted(world_key(state, disabled) for state, disabled in worlds)


def read_json_document(path: str | Path) -> Any:
    file_path = Path(path)
    payload = file_path.read_bytes()
    if len(payload) > MAX_INPUT_BYTES:
        raise TransitionModelError("input exceeds the 1 MiB planning document limit")
    try:
        return parse_ijson(payload.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise TransitionModelError(str(exc)[:300]) from exc


def read_model(path: str | Path, model_type: type[BaseModel]) -> BaseModel:
    try:
        return model_type.model_validate(read_json_document(path))
    except TransitionModelError:
        raise
    except ValueError as exc:
        raise TransitionModelError(str(exc)[:500]) from exc


def read_contract(path: str | Path) -> TransitionContract:
    loaded = read_model(path, TransitionContract)
    if not isinstance(loaded, TransitionContract):
        raise TransitionModelError("document is not a transition contract")
    return loaded


PolicyNode.model_rebuild()
