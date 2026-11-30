"""Scoped Transition Contract Calculus (TCC) — Data Models & Canonical Serialization.

Research-branch protocol representation for KCP (TAE-007).
Epistemic boundary: Every TCC object represents a *bounded planning-side model*
(`jurisdiction = "PLANNING_MODEL"`). Neither a TCC contract nor a verified TCC
certificate proves physical substrate execution, sensor truth, or hardware obedience.
KCP's six-layer separation (Intention != Plan != Execution Attempt != Observed
Evidence != Signed Claim != Independently Verified Claim != Physical Truth) is
strictly preserved.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, Literal

JurisdictionTag = Literal["PLANNING_MODEL"]
ChannelRole = Literal["passive_material", "local_feedback", "external_actuation", "external_sensing"]


def canonical_json_bytes(obj: Any) -> bytes:
    """Deterministic canonical JSON serialization (UTF-8, sorted keys, compact)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def canonical_sha256(obj: Any) -> str:
    """SHA-256 hex digest of canonical JSON representation."""
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


@dataclass(frozen=True)
class BoundaryCutDeclaration:
    """Explicit system-boundary cut beta declaring channel ownership (TAE-003).

    Prevents black-box control-withdrawal laundering by requiring every operation
    to declare its channel role and accounting for init, passive material, local
    feedback, and central controller work separately.
    """
    cut_id: str
    action_roles: tuple[ChannelRole, ...]
    interventional_audit_required: bool = True
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "cut_id": self.cut_id,
            "action_roles": list(self.action_roles),
            "interventional_audit_required": self.interventional_audit_required,
            "notes": self.notes,
        }


@dataclass(frozen=True)
class ExaminerSpec:
    """Independent examiner instrument specification (TAE-005 / Material Bounded Finality).

    The examiner receives ONLY its disclosed transcript (never primary private state)
    and must recover within deadline `horizon`, reserve cap `budget_cap`, and
    iterated-emergency viability parameters `(c_max, refill_threshold, refill_amount)`.
    """
    examiner_id: str
    recovery_table: dict[tuple[Any, int], tuple[tuple[Any, Any], ...]]
    recovery_costs: tuple[tuple[int, ...], ...]
    safe: frozenset[Any]
    recovered: frozenset[Any]
    horizon: int
    budget_cap: tuple[int, ...] | None = None
    disclose_map: dict[Any, Any] | None = None  # maps primary obs -> examiner obs (None = identity)
    c_max_reserve_drain: int | None = None
    refill_threshold: int | None = None
    refill_amount: int | None = None

    def disclose(self, obs: Any) -> Any:
        if self.disclose_map is None:
            return obs
        return self.disclose_map.get(obs, 0)


@dataclass(frozen=True)
class ScopedChangingField:
    """Finite Scoped Changing Field M = (X, G, Sigma, O, T, rho, c, Safe, Goal, pi, beta, E).

    States are `(x, g)` pairs where `x` is physical configuration and `g` is
    active structural/material generator mode (rewritten dynamically by transitions).
    """
    field_id: str
    actions: tuple[str, ...]
    costs: tuple[tuple[int, ...], ...]
    # transitions[((x, g), a)] -> tuple of (obs, (x_next, g_next))
    transitions: dict[tuple[tuple[Any, Any], int], tuple[tuple[Any, tuple[Any, Any]], ...]]
    initial: frozenset[tuple[Any, Any]]
    safe: frozenset[tuple[Any, Any]]
    goal: frozenset[tuple[Any, Any]]
    # Protected-distinction class label per state (x, g) -> class_id (None = no protected distinctions)
    protected_class: dict[tuple[Any, Any], Any] | None = None
    boundary_cut: BoundaryCutDeclaration | None = None
    examiner: ExaminerSpec | None = None
    jurisdiction: JurisdictionTag = "PLANNING_MODEL"

    def validate_model_wellformed(self) -> None:
        if not self.actions or len(self.actions) != len(self.costs):
            raise ValueError("actions and costs must be nonempty and equal length")
        if self.boundary_cut is not None and len(self.boundary_cut.action_roles) != len(self.actions):
            raise ValueError("boundary_cut.action_roles length must match actions length")
        if not self.initial:
            raise ValueError("initial belief must be nonempty")


@dataclass(frozen=True)
class ActionDistributionAccounting:
    """Boundary-relative conservation ledger (TAE-003 Theorem 3.3)."""
    cut_id: str
    kappa_open_rigid: int | None
    required_bits: float | None
    b_init: float
    b_mat: float
    b_loc: float
    b_ext: float
    protected_erasure_bits: float
    conservation_holds: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "cut_id": self.cut_id,
            "kappa_open_rigid": self.kappa_open_rigid,
            "required_bits": self.required_bits,
            "b_init": self.b_init,
            "b_mat": self.b_mat,
            "b_loc": self.b_loc,
            "b_ext": self.b_ext,
            "protected_erasure_bits": self.protected_erasure_bits,
            "conservation_holds": self.conservation_holds,
        }


@dataclass(frozen=True)
class TCCCertificate:
    """Portable, independently checkable planning certificate for a Scoped Changing Field.

    Explicitly stamped `jurisdiction = "PLANNING_MODEL"` and `physical_execution_proved = False`
    to preserve KCP's epistemic boundaries.
    """
    schema_version: str
    field_id: str
    horizon: int
    budget_vector: tuple[int, ...]
    policy: Any  # None (STOP) or (action_idx, tuple((obs, child_policy), ...))
    protected_distinctions_enforced: bool
    examiner_recovery_policies: dict[tuple[Any, ...], Any] = field(default_factory=dict)
    examiner_reserve_viable: bool | None = None
    accounting: ActionDistributionAccounting | None = None
    jurisdiction: JurisdictionTag = "PLANNING_MODEL"
    physical_execution_proved: Literal[False] = False

    def to_portable_dict(self) -> dict[str, Any]:
        def enc_pol(p: Any) -> Any:
            if p is None:
                return None
            a, branches = p
            return {"a": a, "b": [[o, enc_pol(ch)] for o, ch in branches]}

        return {
            "schema_version": self.schema_version,
            "jurisdiction": self.jurisdiction,
            "physical_execution_proved": self.physical_execution_proved,
            "field_id": self.field_id,
            "horizon": self.horizon,
            "budget_vector": list(self.budget_vector),
            "policy": enc_pol(self.policy),
            "protected_distinctions_enforced": self.protected_distinctions_enforced,
            "examiner_recovery_policies": {
                json.dumps(list(h)): enc_pol(rp)
                for h, rp in sorted(self.examiner_recovery_policies.items())
            },
            "examiner_reserve_viable": self.examiner_reserve_viable,
            "accounting": self.accounting.to_dict() if self.accounting else None,
        }

    def digest(self) -> str:
        return canonical_sha256(self.to_portable_dict())


@dataclass(frozen=True)
class TCCMICCertificate:
    """Independently checkable Minimal Incompatibility Core certificate (TAE-004)."""
    core_indices: tuple[int, ...]
    leave_one_out_witnesses: dict[int, Any]
    jurisdiction: JurisdictionTag = "PLANNING_MODEL"

    def to_dict(self) -> dict[str, Any]:
        return {
            "jurisdiction": self.jurisdiction,
            "core_indices": list(self.core_indices),
            "leave_one_out_witnesses": {str(k): v for k, v in sorted(self.leave_one_out_witnesses.items())},
        }
