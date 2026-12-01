"""Versioned signature profiles and explicit algorithm negotiation.

A verification failure stays a failure. This module does not try a second
algorithm after the named profile rejects a signature.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from klein.common.hashing import canonical_json_bytes
from klein.crypto.keys import decode_base64_raw, encode_base64_raw

ED25519 = "klein.crypto.profile.ed25519.v1"
MLDSA44 = "klein.crypto.profile.mldsa44.v1"

PROFILES: dict[str, dict[str, Any]] = {
    ED25519: {"algorithm": "Ed25519", "public_length": 32, "signature_length": 64},
    MLDSA44: {"algorithm": "ML-DSA-44", "public_length": 1312, "signature_length": 2420},
}

# Preference is the negotiation order. It is not a fallback after a bad signature.
PREFERENCE = (MLDSA44, ED25519)


def negotiate(local: list[str], remote: list[str]) -> dict[str, Any]:
    """Return the one profile both sides offered, in the declared order."""

    offered = set(local) & set(remote)
    for profile in PREFERENCE:
        if profile in offered:
            return {"ok": True, "profile": profile, "algorithm": PROFILES[profile]["algorithm"], "reason": "negotiated"}
    return {"ok": False, "profile": None, "algorithm": None, "reason": "no_common_profile"}


def sign_payload(profile: str, private_key: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Sign canonical JSON with the named profile."""

    spec = _spec(profile)
    signature = _sign(profile, private_key, canonical_json_bytes(payload))
    if len(signature) != spec["signature_length"]:
        raise ValueError("signer returned an unexpected signature length")
    return {
        "crypto_profile": profile,
        "signature_algorithm": spec["algorithm"],
        "signature": encode_base64_raw(signature),
    }


def verify_payload(profile: str, public_key: str, signature: str, payload: dict[str, Any]) -> None:
    """Verify one named profile. No other profile is consulted."""

    spec = _spec(profile)
    raw_key = decode_base64_raw(public_key, expected_length=int(spec["public_length"]), label="public_key")
    raw_signature = decode_base64_raw(signature, expected_length=int(spec["signature_length"]), label="signature")
    _verify(profile, raw_key, raw_signature, canonical_json_bytes(payload))


def public_key_b64(profile: str, private_key: Any) -> str:
    spec = _spec(profile)
    raw = _public_bytes(profile, private_key)
    if len(raw) != spec["public_length"]:
        raise ValueError("signer returned an unexpected public-key length")
    return encode_base64_raw(raw)


def assess_key(record: dict[str, Any], now: datetime) -> str | None:
    """Return a refusal reason, or None when the key may be used at `now`."""

    status = record.get("status", "active")
    if status == "revoked":
        return "key_revoked"
    if status == "retired":
        return "key_retired"
    if status != "active":
        return "key_status_rejected"
    not_before = _time(record.get("not_before"))
    not_after = _time(record.get("not_after"))
    if not_before is not None and now < not_before:
        return "key_not_yet_valid"
    if not_after is not None and now > not_after:
        return "key_expired"
    return None


def _spec(profile: str) -> dict[str, Any]:
    try:
        return PROFILES[profile]
    except KeyError as exc:
        raise ValueError("cryptographic profile is not supported; no fallback is applied") from exc


def _sign(profile: str, private_key: Any, data: bytes) -> bytes:
    if profile == ED25519:
        return bytes(private_key.sign(data))
    if profile == MLDSA44:
        return bytes(private_key.sign(data))
    raise ValueError("cryptographic profile is not supported; no fallback is applied")


def _verify(profile: str, public_key: bytes, signature: bytes, data: bytes) -> None:
    if profile == ED25519:
        from klein.crypto.keys import public_key_from_raw

        key = public_key_from_raw(public_key)
    elif profile == MLDSA44:
        from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA44PublicKey

        key = MLDSA44PublicKey.from_public_bytes(public_key)
    else:
        raise ValueError("cryptographic profile is not supported; no fallback is applied")
    try:
        key.verify(signature, data)
    except Exception as exc:
        raise ValueError("signature did not verify") from exc


def _public_bytes(profile: str, private_key: Any) -> bytes:
    public = private_key.public_key()
    if profile == ED25519:
        from klein.crypto.keys import raw_public_key

        return raw_public_key(public)
    if profile == MLDSA44:
        return bytes(public.public_bytes_raw())
    raise ValueError("cryptographic profile is not supported; no fallback is applied")


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
