"""RFC 3161 token checks through rfc3161ng.

A verified token is a time claim from the named TSA certificate. It is not a
hardware root of trust and it does not prove physical execution. The
certificate must be supplied by the caller. The token is not allowed to
choose its own trust anchor.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any


def verify_rfc3161_token(token: dict[str, Any], policy: dict[str, Any], target_digest: str) -> dict[str, Any]:
    try:
        from rfc3161ng import check_timestamp
    except ImportError:
        return _result(False, "rfc3161_library_unavailable")
    encoded = token.get("token_der")
    certificate = policy.get("trusted_tsa_certificate")
    if not isinstance(encoded, str) or not isinstance(certificate, str):
        return _result(False, "rfc3161_material_missing")
    if token.get("hash_name") not in {None, "sha256"}:
        return _result(False, "rfc3161_hash_not_supported")
    try:
        token_der = base64.b64decode(encoded.encode("ascii"), validate=True)
        certificate_der = base64.b64decode(certificate.encode("ascii"), validate=True)
        digest = binascii.unhexlify(_hex_digest(target_digest))
    except (binascii.Error, UnicodeEncodeError, ValueError):
        return _result(False, "rfc3161_material_invalid")
    if len(digest) != 32:
        return _result(False, "rfc3161_digest_length")
    try:
        checked = check_timestamp(token_der, certificate=certificate_der, digest=digest, hashname="sha256")
    except Exception as exc:
        if _ECDSA_SHA256_OID in token_der:
            return _result(False, "rfc3161_ecdsa_not_in_profile")
        return _result(False, str(exc)[:200] or "rfc3161_rejected")
    if checked is not True:
        return _result(False, "rfc3161_rejected")
    return _result(True, "rfc3161_verified")


_ECDSA_SHA256_OID = bytes.fromhex("06082a8648ce3d040302")


def _hex_digest(value: str) -> str:
    text = value.removeprefix("sha256:")
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise ValueError("digest")
    return text


def _result(ok: bool, reason: str) -> dict[str, Any]:
    return {
        "ok": ok,
        "reason": reason,
        "kind": "rfc3161",
        "evidence_class": "rfc3161_timestamp",
        "hardware_root": False,
        "physical_execution_proved": False,
    }
