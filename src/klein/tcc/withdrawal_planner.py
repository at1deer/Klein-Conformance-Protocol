"""Bounded BFS over ordered preparations; emits witnesses, not proofs of lower bounds."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Literal

from .withdrawal_model import (
    CERT_VERSION,
    MAX_SEARCH_STATES,
    MAX_SEARCH_WORK,
    WithdrawalCertificate,
    WithdrawalProblem,
)

Placement = tuple[int, ...]


@dataclass(frozen=True)
class WithdrawalSearch:
    status: Literal["feasible", "not_found", "resource_limit"]
    certificate: WithdrawalCertificate | None
    examined_states: int
    work_units: int


class _Limit(Exception):
    pass


@dataclass
class _Meter:
    used: int = 0

    def take(self, amount: int = 1) -> None:
        self.used += amount
        if self.used > MAX_SEARCH_WORK:
            raise _Limit


@dataclass
class _Option:
    program: str
    outputs: dict[int, set[int]]
    recovery: dict[str, set[str]]


def _assign(problem: WithdrawalProblem, ready: Placement, meter: _Meter) -> (
    tuple[dict[str, str], dict[str, str] | None] | None
):
    groups: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for start, state in zip(problem.initial, ready, strict=True):
        groups[problem.controller_observation(state)].append((start, state))
    examiner = problem.examiner
    recovery_commands = tuple(sorted(examiner.actions)) if examiner is not None else ()
    programs = sorted(problem.fault_worlds[0].outcomes)
    goals = set(problem.goal)
    choices: list[tuple[str, list[_Option]]] = []
    # Cache policies per observation group for this placement before the global join.
    for obs, states in sorted(groups.items()):
        options: list[_Option] = []
        for program in programs:
            meter.take()
            safe = True
            outputs: dict[int, set[int]] = defaultdict(set)
            recovery: dict[str, set[str]] = {}
            for start, state in states:
                for world in problem.fault_worlds:
                    meter.take()
                    terminal = world.outcomes[program][state]
                    if terminal is None or terminal not in goals:
                        safe = False
                        break
                    if problem.protection_stage == "terminal":
                        outputs[start].add(terminal)
                    if examiner is not None:
                        label = examiner.observations[terminal]
                        meter.take(len(recovery_commands))
                        commands = {
                            command
                            for command in recovery_commands
                            if examiner.actions[command][terminal] == state
                        }
                        if label in recovery:
                            commands &= recovery[label]
                        if not commands:
                            safe = False
                            break
                        recovery[label] = commands
                if not safe:
                    break
            if safe:
                options.append(_Option(program, dict(outputs), recovery))
        if not options:
            return None
        choices.append((obs, options))
    choices.sort(key=lambda item: (len(item[1]), item[0]))

    def join(
        at: int, used: frozenset[str], gate: dict[str, str],
        recovery: dict[str, set[str]], outputs: dict[int, set[int]],
    ) -> tuple[dict[str, str], dict[str, str] | None] | None:
        if at == len(choices):
            return dict(gate), ({obs: min(cs) for obs, cs in recovery.items()} if examiner else None)
        obs, options = choices[at]
        for option in options:
            meter.take(1 + len(option.recovery))
            used_next = used | {option.program}
            if len(used_next) > problem.max_programs:
                continue
            merged = dict(recovery)
            for label, commands in option.recovery.items():
                merged[label] = commands if label not in merged else merged[label] & commands
            if any(not commands for commands in merged.values()):
                continue
            new_outputs = outputs | option.outputs
            if problem.protection_stage == "terminal":
                meter.take(len(problem.protected_pairs))
                if any(
                    a in new_outputs and b in new_outputs and not new_outputs[a].isdisjoint(new_outputs[b])
                    for a, b in problem.protected_pairs
                ):
                    continue
            gate[obs] = option.program
            result = join(at + 1, used_next, gate, merged, new_outputs)
            if result is not None:
                return result
            del gate[obs]
        return None

    return join(0, frozenset(), {}, {}, {})


def solve_withdrawal(problem: WithdrawalProblem) -> WithdrawalSearch:
    """Search all placements up to supplied cost subject to fixed resource caps.

    A not_found result means the finite search exhausted this input's admissible
    placements; it is not a portable impossibility certificate. A resource_limit
    result is inconclusive. An equal-length tie is resolved deterministically.
    """
    problem = WithdrawalProblem.model_validate(problem.model_dump())
    initial = tuple(problem.initial)
    # The identity of starts matters only when specific protected pairs do. The
    # reduced key retains an actual executable representative, never a reordered
    # physical state; other predicate terms depend on the placement set alone.
    needs_order = problem.protection_stage == "terminal" and bool(problem.protected_pairs)

    def visit_key(placement: Placement) -> Placement:
        return placement if needs_order else tuple(sorted(placement))

    queue = deque([(initial, 0)])
    parents: dict[Placement, tuple[Placement, str] | None] = {initial: None}
    visited = {visit_key(initial)}
    ops = tuple(sorted(problem.generators.items()))
    examined = 0
    meter = _Meter()
    try:
        while queue:
            placement, cost = queue.popleft()
            examined += 1
            match = _assign(problem, placement, meter)
            if match is not None:
                trace: list[str] = []
                point = placement
                while (edge := parents[point]) is not None:
                    point, name = edge
                    trace.append(name)
                controller, examiner = match
                witness = WithdrawalCertificate(
                    schema_version=CERT_VERSION,
                    kind="FEASIBILITY",
                    jurisdiction="PLANNING_MODEL",
                    physical_execution_proved=False,
                    model_digest=problem.binding(),
                    material_word=list(reversed(trace)),
                    material_cost=cost,
                    controller=controller,
                    examiner=examiner,
                )
                return WithdrawalSearch("feasible", witness, examined, meter.used)
            if cost >= problem.max_material_cost:
                continue
            for name, permutation in ops:
                meter.take(len(placement))
                child = tuple(permutation[state] for state in placement)
                key = visit_key(child)
                if key in visited:
                    continue
                if len(visited) >= MAX_SEARCH_STATES:
                    raise _Limit
                visited.add(key)
                parents[child] = placement, name
                queue.append((child, cost + 1))
    except _Limit:
        return WithdrawalSearch("resource_limit", None, examined, meter.used)
    return WithdrawalSearch("not_found", None, examined, meter.used)
