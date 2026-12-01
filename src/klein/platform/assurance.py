"""External timestamp and software-measurement checks.

Mock tokens stay mock. A software signature is not a hardware root of trust,
and a hardware-root claim without a recognized attestation verifier is rejected.
"""

from __future__ import annotations

from typing import Any

from klein.common.hashing import canonical_json_bytes
from klein.platform.bundle import policy_for_key


def verify_timestamp(token: dict[str, Any], policy: dict[str, Any], target_digest: str) -> dict[str, Any]:
    kind = token.get("kind")
    if kind == "rfc3161":
        from klein.timestamping.rfc3161 import verify_rfc3161_token

        return verify_rfc3161_token(token, policy, target_digest)
    if token.get("target_digest") != target_digest:
        return _stamp(False, "target_mismatch", kind)
    if kind == "local_clock":
        return _stamp(False, "local_clock_is_not_a_timestamp_authority", kind)
    if kind == "mock":
        if policy.get("accept_mock_timestamp") is True:
            return _stamp(True, "mock_accepted_by_policy", kind)
        return _stamp(False, "mock_timestamp_rejected", kind)
    if kind not in {"local_signed", "external_signed"}:
        return _stamp(False, "unknown_timestamp_kind", kind)
    allowed_kinds = policy.get("timestamp_kinds") or ["external_signed"]
    if kind not in allowed_kinds:
        return _stamp(False, "timestamp_kind_not_authorized", kind)
    try:
        _verify_ed25519(token, policy)
    except ValueError as exc:
        return _stamp(False, str(exc), kind)
    return _stamp(True, "timestamp_verified", kind)


_ATTESTATION: dict[str, Any] = {}


def register_attestation_verifier(kind: str, verifier: Any) -> None:
    """Register a verifier. The registry still refuses a hardware-root result."""

    _ATTESTATION[kind] = verifier


def verify_attestation(statement: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    kind = statement.get("kind")
    registered = _ATTESTATION.get(kind) if isinstance(kind, str) else None
    if registered is not None:
        result = dict(registered(statement, policy))
        result["hardware_root"] = False
        result["physical_execution_proved"] = False
        return result
    if kind in {"none", "mock"}:
        if kind == "mock" and policy.get("accept_mock_attestation") is True:
            return {"ok": True, "reason": "mock_accepted_by_policy", "hardware_root": False}
        return {"ok": False, "reason": "mock_or_empty_attestation_rejected", "hardware_root": False}
    if kind == "hardware_root":
        return {
            "ok": False,
            "reason": "no recognized hardware attestation verifier is configured",
            "hardware_root": False,
        }
    if kind != "software_measurement":
        return {"ok": False, "reason": "unknown_attestation_kind", "hardware_root": False}
    if policy.get("accept_software_measurement") is not True:
        return {"ok": False, "reason": "software_measurement_not_authorized", "hardware_root": False}
    try:
        _verify_ed25519(statement, policy)
    except ValueError as exc:
        return {"ok": False, "reason": str(exc), "hardware_root": False}
    return {"ok": True, "reason": "software_measurement_verified", "hardware_root": False}


def _verify_ed25519(document: dict[str, Any], policy: dict[str, Any]) -> None:
    from klein.crypto.keys import decode_base64_raw, public_key_from_raw

    algorithm = document.get("signature_algorithm")
    if algorithm != "Ed25519" or algorithm not in (policy.get("allowed_algorithms") or []):
        raise ValueError("signature algorithm is not authorized")
    keys = {item["key_id"]: item["public_key"] for item in policy.get("trusted_keys") or []}
    key_id = document.get("signer_key_id")
    if not isinstance(key_id, str) or key_id not in keys:
        raise ValueError("timestamp or attestation signer is not trusted")
    payload = {key: value for key, value in document.items() if key != "signature"}
    public = public_key_from_raw(decode_base64_raw(keys[key_id], expected_length=32, label="public_key"))
    raw = decode_base64_raw(str(document.get("signature")), expected_length=64, label="signature")
    try:
        public.verify(raw, canonical_json_bytes(payload))
    except Exception as exc:
        raise ValueError("signature did not verify") from exc


def sign_document(payload: dict[str, Any], private_key: Any, key_id: str) -> dict[str, Any]:
    from klein.crypto.keys import encode_base64_raw

    signed = dict(payload)
    signed["signature_algorithm"] = "Ed25519"
    signed["signer_key_id"] = key_id
    signature = private_key.sign(canonical_json_bytes(signed))
    signed["signature"] = encode_base64_raw(signature)
    return signed


def _stamp(ok: bool, reason: str, kind: object) -> dict[str, Any]:
    return {"ok": ok, "reason": reason, "kind": kind, "hardware_root": False, "physical_execution_proved": False}


__all__ = [
    "policy_for_key",
    "register_attestation_verifier",
    "sign_document",
    "verify_attestation",
    "verify_timestamp",
]
