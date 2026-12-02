"""Timestamp and attestation boundaries stay narrower than a hardware claim."""

from __future__ import annotations

import base64

from klein.platform.assurance import register_attestation_verifier, verify_attestation
from klein.timestamping.rfc3161 import verify_rfc3161_token


def test_an_ecdsa_timestamp_is_outside_the_supported_profile() -> None:
    token = {
        "kind": "rfc3161",
        "hash_name": "sha256",
        "token_der": base64.b64encode(bytes.fromhex("06082a8648ce3d040302")).decode("ascii"),
    }
    policy = {"trusted_tsa_certificate": base64.b64encode(b"not-a-certificate").decode("ascii")}
    result = verify_rfc3161_token(token, policy, "sha256:" + "ab" * 32)
    assert result["ok"] is False
    assert result["reason"] == "rfc3161_ecdsa_not_in_profile"
    assert result["hardware_root"] is False


def test_a_registered_attestation_verifier_cannot_create_a_hardware_root() -> None:
    register_attestation_verifier(
        "custom-boundary",
        lambda _statement, _policy: {"ok": True, "reason": "checked", "hardware_root": True},
    )
    result = verify_attestation({"kind": "custom-boundary"}, {})
    assert result["ok"] is True
    assert result["reason"] == "checked"
    assert result["hardware_root"] is False
    assert result["physical_execution_proved"] is False
    refused = verify_attestation({"kind": "hardware_root"}, {})
    assert refused["ok"] is False
    assert refused["hardware_root"] is False
