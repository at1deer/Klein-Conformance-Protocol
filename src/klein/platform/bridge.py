"""Versioned link between platform evidence and historical run records.

A citation records where a file was and what bytes it had. It does not promote
a planning certificate, a journal, or a historical .kcprun bundle into a
physical measurement, and it does not replace either verifier.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from klein.common.hashing import enforce_json_depth, parse_ijson, sha256_ref

BRIDGE_VERSION = "klein.evidence.bridge.v1"
SEMANTICS = {
    "planning": "A transition certificate is a planning result, not an execution record.",
    "execution": "An execution journal records commands and observations. It is not a physical measurement.",
    "historical_run": "A .kcprun bundle, HAIL trace, and signed manifest keep their own verification rules.",
    "physical": "This bridge does not prove physical execution.",
}


class BridgeError(ValueError):
    def __init__(self, message: str):
        super().__init__(message)
        self.error_code = "BRIDGE_REJECTED"


def build_bridge(root: Path, citations: dict[str, str | None]) -> dict[str, Any]:
    """Cite files by project-relative path and raw SHA-256."""

    recorded: dict[str, dict[str, str] | None] = {}
    for name in ("platform_bundle", "run_bundle", "hail", "signed_manifest"):
        relative = citations.get(name)
        recorded[name] = None if relative is None else _citation(root, relative)
    return {
        "schema_version": BRIDGE_VERSION,
        "semantics": dict(SEMANTICS),
        "citations": recorded,
        "historical_verification": "not_performed",
        "platform_authorization": "not_performed",
        "physical_execution_proved": False,
    }


def verify_bridge(document: dict[str, Any], root: Path) -> dict[str, Any]:
    """Check citation bytes. Do not run the historical or platform verifier."""

    result = {
        "citation_ok": False,
        "historical_verification": "not_performed",
        "platform_authorization": "not_performed",
        "physical_execution_proved": False,
        "reason": "bridge_rejected",
    }
    try:
        enforce_json_depth(document)
        if document.get("schema_version") != BRIDGE_VERSION:
            raise BridgeError("bridge schema is not recognized")
        if document.get("semantics") != SEMANTICS:
            raise BridgeError("bridge semantics were rewritten")
        if document.get("physical_execution_proved") is not False:
            raise BridgeError("bridge claims physical execution")
        citations = document.get("citations")
        if not isinstance(citations, dict):
            raise BridgeError("bridge citations are missing")
        for name, citation in citations.items():
            if name not in {"platform_bundle", "run_bundle", "hail", "signed_manifest"}:
                raise BridgeError("bridge cites an unknown artifact")
            if citation is None:
                continue
            if not isinstance(citation, dict):
                raise BridgeError("bridge citation is malformed")
            actual = _citation(root, str(citation.get("path", "")))
            if actual["sha256"] != citation.get("sha256"):
                raise BridgeError("citation digest mismatch")
    except (BridgeError, ValueError) as exc:
        result["reason"] = str(exc)[:200]
        return result
    result["citation_ok"] = True
    result["reason"] = "citations_match"
    return result


def load_bridge(path: Path, root: Path) -> dict[str, Any]:
    if path.stat().st_size > 1_000_000:
        raise BridgeError("bridge exceeds the size limit")
    document = parse_ijson(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise BridgeError("bridge must be a JSON object")
    return verify_bridge(document, root)


def _citation(root: Path, relative: str) -> dict[str, str]:
    if not relative or relative.startswith(("/", "\\")) or ":" in relative or ".." in Path(relative).parts:
        raise BridgeError("citation path escapes the project")
    target = (root / relative).resolve()
    root_resolved = root.resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise BridgeError("citation path escapes the project")
    if not target.is_file():
        raise BridgeError("citation target is missing")
    if target.stat().st_size > 64 * 1024 * 1024:
        raise BridgeError("citation target exceeds the size limit")
    return {"path": relative.replace("\\", "/"), "sha256": sha256_ref(target.read_bytes())}
