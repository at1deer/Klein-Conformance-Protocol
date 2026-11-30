"""Scoped Transition Contract Calculus (TCC) — Hardened Data Models & Canonical Binding (TAE-008E).

Research-branch protocol representation for KCP.
Epistemic boundary: Every TCC object represents a *bounded planning-side model*
(`jurisdiction = "PLANNING_MODEL"`, `physical_execution_proved = False`).
Every certificate cryptographically binds `model_digest` (SHA-256 of the full
canonicalized ScopedChangingField including transitions, protected distinctions,
boundary cut, and independent examiner specification) and explicitly declares its
`cert_kind` (`INDIVIDUAL_FEASIBILITY`, `PARETO_OPTIMALITY`, `COMPLETE_POLICY_LANGUAGE`,
or `MINIMAL_INCOMPATIBILITY`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, Literal

JurisdictionTag = Literal["PLANNING_MODEL"]
ChannelRole = Literal["passive_material", "local_feedback", "external_actuation", "external_sensing"]
ProtectionScope = Literal["global_cross_branch", "per_branch", "none"]
CertificateKind = Literal[
    "INDIVIDUAL_FEASIBILITY",
    "PARETO_OPTIMALITY",
    "COMPLETE_POLICY_LANGUAGE",
    "MINIMAL_INCOMPATIBILITY",
]


def _canon_val(v: Any) -> Any:
    """Recursively convert Python primitives/tuples/frozensets into strictly typed
    canonical JSON structures that never conflate tuples, lists, ints, bools, or strings.
    """
    if v is None:
        return None
    if isinstance(v, bool):
        return {"__type__": "bool", "v": v}
    if isinstance(v, int):
        return {"__type__": "int", "v": v}
    if isinstance(v, float):
        return {"__type__": "float", "v": repr(v)}
    if isinstance(v, str):
        return {"__type__": "str", "v": v}
    if isinstance(v, tuple):
        return {"__type__": "tuple", "v": [_canon_val(x) for x in v]}
    if isinstance(v, list):
        return {"__type__": "list", "v": [_canon_val(x) for x in v]}
    if isinstance(v, (set, frozenset)):
        items = [_canon_val(x) for x in v]
        items.sort(key=lambda x: json.dumps(x, sort_keys=True, separators=(",", ":")))
        return {"__type__": "set", "v": items}
    if isinstance(v, dict):
        pairs = [[_canon_val(k), _canon_val(val)] for k, val in v.items()]
        pairs.sort(key=lambda kv: json.dumps(kv[0], sort_keys=True, separators=(",", ":")))
        return {"__type__": "dict", "v": pairs}
    raise TypeError(f"Unsupported canonicalization type: {type(v)!r}")


def canonical_json_bytes(obj: Any) -> bytes:
    """Deterministic canonical JSON serialization (UTF-8, sorted keys, compact)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def canonical_sha256(obj: Any) -> str:
    """SHA-256 hex digest of canonical JSON representation."""
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


@dataclass(frozen=True)
class BoundaryCutDeclaration:
    """Explicit system-boundary cut beta declaring channel ownership (TAE-003 / 008C)."""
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
    """Independent examiner instrument specification (TAE-005 / Material Bounded Finality)."""
    examiner_id: str
    recovery_table: dict[tuple[Any, int], tuple[tuple[Any, Any], ...]]
    recovery_costs: tuple[tuple[int, ...], ...]
    safe: frozenset[Any]
    recovered: frozenset[Any]
    horizon: int
    budget_cap: tuple[int, ...] | None = None
    disclose_map: dict[Any, Any] | None = None
    c_max_reserve_drain: int | None = None
    refill_threshold: int | None = None
    refill_amount: int | None = None

    def disclose(self, obs: Any) -> Any:
        if self.disclose_map is None:
            return obs
        return self.disclose_map.get(obs, 0)

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "examiner_id": self.examiner_id,
            "recovery_table": _canon_val(self.recovery_table),
            "recovery_costs": _canon_val(self.recovery_costs),
            "safe": _canon_val(self.safe),
            "recovered": _canon_val(self.recovered),
            "horizon": self.horizon,
            "budget_cap": _canon_val(self.budget_cap),
            "disclose_map": _canon_val(self.disclose_map),
            "c_max_reserve_drain": self.c_max_reserve_drain,
            "refill_threshold": self.refill_threshold,
            "refill_amount": self.refill_amount,
        }


@dataclass(frozen=True)
class ScopedChangingField:
    """Finite Scoped Changing Field M = (X, G, Sigma, O, T, rho, c, Safe, Goal, pi, beta, E)."""
    field_id: str
    actions: tuple[str, ...]
    costs: tuple[tuple[int, ...], ...]
    transitions: dict[tuple[tuple[Any, Any], int], tuple[tuple[Any, tuple[Any, Any]], ...]]
    initial: frozenset[tuple[Any, Any]]
    safe: frozenset[tuple[Any, Any]]
    goal: frozenset[tuple[Any, Any]]
    protected_class: dict[tuple[Any, Any], Any] | None = None
    boundary_cut: BoundaryCutDeclaration | None = None
    examiner: ExaminerSpec | None = None
    jurisdiction: JurisdictionTag = "PLANNING_MODEL"

    def validate_model_wellformed(self) -> None:
        if not self.actions or len(self.actions) != len(self.costs):
            raise ValueError("actions and costs must be nonempty and equal length")
        dim = len(self.costs[0])
        if dim == 0:
            raise ValueError("cost vectors must be nonempty")
        for c in self.costs:
            if len(c) != dim or any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in c):
                raise ValueError("all cost entries must be non-negative integers of equal dimension")
        if self.boundary_cut is not None and len(self.boundary_cut.action_roles) != len(self.actions):
            raise ValueError("boundary_cut.action_roles length must match actions length")
        if not self.initial:
            raise ValueError("initial belief must be nonempty")
        if self.examiner is not None:
            ex = self.examiner
            if not isinstance(ex.horizon, int) or isinstance(ex.horizon, bool) or ex.horizon < 0:
                raise ValueError("examiner horizon must be a non-negative integer")
            if not ex.recovery_costs or not ex.recovery_costs[0]:
                raise ValueError("examiner costs must have nonempty dimensions")
            exdim = len(ex.recovery_costs[0])
            if any(len(c) != exdim or any(type(x) is not int or x < 0 for x in c) for c in ex.recovery_costs):
                raise ValueError("invalid examiner cost vectors")
            if ex.budget_cap is not None and (len(ex.budget_cap) != exdim or any(type(x) is not int or x < 0 for x in ex.budget_cap)):
                raise ValueError("invalid examiner budget cap")
            if any(v is not None and (type(v) is not int or v < 0) for v in
                   (ex.c_max_reserve_drain, ex.refill_threshold, ex.refill_amount)):
                raise ValueError("invalid examiner reserve parameters")
        if self.protected_class is not None:
            for s in self.initial:
                if s not in self.protected_class:
                    raise ValueError(f"initial state {s!r} missing from protected_class map")

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "field_id": self.field_id,
            "jurisdiction": self.jurisdiction,
            "actions": list(self.actions),
            "costs": _canon_val(self.costs),
            "transitions": _canon_val(self.transitions),
            "initial": _canon_val(self.initial),
            "safe": _canon_val(self.safe),
            "goal": _canon_val(self.goal),
            "protected_class": _canon_val(self.protected_class),
            "boundary_cut": self.boundary_cut.to_dict() if self.boundary_cut else None,
            "examiner": self.examiner.to_canonical_dict() if self.examiner else None,
        }

    def canonical_digest(self) -> str:
        """Cryptographic SHA-256 binding over the ENTIRE field specification."""
        return canonical_sha256(self.to_canonical_dict())


@dataclass(frozen=True)
class ActionDistributionAccounting:
    """Boundary-relative conservation ledger (repaired per TAE-008C Theorem 8C.3).

    Separates logical uncertainty contraction (`delta_H0_contraction`) from
    reversible basin/affordance alignment (`delta_irrel_reversible`), and never
    equates model-level Shannon loss with physical thermodynamic dissipation.
    """
    cut_id: str
    kappa_open_rigid: int
    required_bits: float
    b_init: float
    delta_H0_contraction: float
    delta_irrel_reversible: float
    b_loc: float
    b_ext: float
    protected_erasure_bits: float
    conservation_holds: bool
    rigid_reference_model_digest: str | None = None

    @property
    def b_mat(self) -> float:
        return self.delta_H0_contraction + self.delta_irrel_reversible

    def to_dict(self) -> dict[str, Any]:
        return {
            "cut_id": self.cut_id,
            "kappa_open_rigid": self.kappa_open_rigid,
            "required_bits": self.required_bits,
            "b_init": self.b_init,
            "delta_H0_contraction": self.delta_H0_contraction,
            "delta_irrel_reversible": self.delta_irrel_reversible,
            "b_mat": self.b_mat,
            "b_loc": self.b_loc,
            "b_ext": self.b_ext,
            "protected_erasure_bits": self.protected_erasure_bits,
            "conservation_holds": self.conservation_holds,
            "rigid_reference_model_digest": self.rigid_reference_model_digest,
        }


@dataclass(frozen=True)
class TCCCertificate:
    """Portable, model-bound, independently checkable planning certificate (TAE-008E).

    Explicitly separates `cert_kind = "INDIVIDUAL_FEASIBILITY"` (does NOT claim
    Pareto optimality or completeness) from stronger certificate classes.
    """
    schema_version: str
    cert_kind: CertificateKind
    field_id: str
    model_digest: str
    horizon: int
    budget_vector: tuple[int, ...]
    policy: Any
    protection_scope: ProtectionScope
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
            return {"a": a, "b": [[_canon_val(o), enc_pol(ch)] for o, ch in branches]}

        rec_pairs = [
            [_canon_val(h), enc_pol(rp)]
            for h, rp in self.examiner_recovery_policies.items()
        ]
        rec_pairs.sort(key=lambda kv: canonical_json_bytes(kv[0]))

        return {
            "schema_version": self.schema_version,
            "cert_kind": self.cert_kind,
            "jurisdiction": self.jurisdiction,
            "physical_execution_proved": self.physical_execution_proved,
            "field_id": self.field_id,
            "model_digest": self.model_digest,
            "horizon": self.horizon,
            "budget_vector": list(self.budget_vector),
            "policy": enc_pol(self.policy),
            "protection_scope": self.protection_scope,
            "examiner_recovery_policies": rec_pairs,
            "examiner_reserve_viable": self.examiner_reserve_viable,
            "accounting": self.accounting.to_dict() if self.accounting else None,
        }

    def digest(self) -> str:
        return canonical_sha256(self.to_portable_dict())


@dataclass(frozen=True)
class TCCParetoFrontierCertificate:
    """Explicit Pareto-optimality certificate (distinguished from individual feasibility!).

    Pairs a set of individually verified feasibility certificates (one per claimed
    Pareto point) with the explicit claim that NO valid policy achieves a strictly
    dominating or missing incomparable budget vector at `(field, horizon, protection_scope)`.
    """
    schema_version: str
    field_id: str
    model_digest: str
    horizon: int
    protection_scope: ProtectionScope
    member_certificates: tuple[TCCCertificate, ...]
    cert_kind: Literal["PARETO_OPTIMALITY"] = "PARETO_OPTIMALITY"
    jurisdiction: JurisdictionTag = "PLANNING_MODEL"
    physical_execution_proved: Literal[False] = False


@dataclass(frozen=True)
class TCCPolicyLanguageCertificate:
    """Explicit Complete Policy-Language certificate (soundness + completeness over Pi_h)."""
    schema_version: str
    field_id: str
    model_digest: str
    horizon: int
    protection_scope: ProtectionScope
    obs_alphabet: tuple[Any, ...]
    accepted_policies: frozenset[Any]
    is_rectangular_dtta: bool
    cert_kind: Literal["COMPLETE_POLICY_LANGUAGE"] = "COMPLETE_POLICY_LANGUAGE"
    jurisdiction: JurisdictionTag = "PLANNING_MODEL"
    physical_execution_proved: Literal[False] = False


@dataclass(frozen=True)
class TCCMICCertificate:
    """Independently checkable Minimal Incompatibility Core certificate (TAE-004)."""
    core_indices: tuple[int, ...]
    leave_one_out_witnesses: dict[int, Any]
    cert_kind: Literal["MINIMAL_INCOMPATIBILITY"] = "MINIMAL_INCOMPATIBILITY"
    jurisdiction: JurisdictionTag = "PLANNING_MODEL"
    physical_execution_proved: Literal[False] = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "cert_kind": self.cert_kind,
            "jurisdiction": self.jurisdiction,
            "physical_execution_proved": self.physical_execution_proved,
            "core_indices": list(self.core_indices),
            "leave_one_out_witnesses": {str(k): v for k, v in sorted(self.leave_one_out_witnesses.items())},
        }
