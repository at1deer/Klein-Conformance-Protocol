"""Algorithm negotiation and ML-DSA-44 signatures from the installed cryptography library."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA44PrivateKey

from klein.crypto.agility import (
    ED25519,
    MLDSA44,
    assess_key,
    negotiate,
    public_key_b64,
    sign_payload,
    verify_payload,
)
from klein.platform.bundle import _verify_signature

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
PAYLOAD = {"schema_version": "klein.platform.manifest.v1", "physical_execution_proved": False}


def test_negotiation_picks_the_common_profile_and_does_not_invent_one() -> None:
    chosen = negotiate([MLDSA44, ED25519], [ED25519])
    assert chosen["profile"] == ED25519
    refused = negotiate([MLDSA44], [ED25519])
    assert refused["ok"] is False
    assert refused["profile"] is None


def test_mldsa44_signature_verifies_and_a_mutation_does_not() -> None:
    private = MLDSA44PrivateKey.generate()
    public = public_key_b64(MLDSA44, private)
    signed = sign_payload(MLDSA44, private, PAYLOAD)
    verify_payload(MLDSA44, public, signed["signature"], PAYLOAD)
    policy = {
        "allowed_algorithms": ["ML-DSA-44"],
        "trusted_keys": [{"key_id": "pq", "public_key": public}],
    }
    _verify_signature(PAYLOAD, {**signed, "key_id": "pq"}, policy)
    broken = signed["signature"][:-1] + ("A" if signed["signature"][-1] != "A" else "B")
    with pytest.raises(ValueError, match="did not verify|must decode"):
        verify_payload(MLDSA44, public, broken, PAYLOAD)


def test_a_failed_mldsa_signature_is_not_retried_as_ed25519() -> None:
    private = ed25519.Ed25519PrivateKey.generate()
    public = public_key_b64(ED25519, private)
    signed = sign_payload(ED25519, private, PAYLOAD)
    signed["signature_algorithm"] = "ML-DSA-44"
    signed["crypto_profile"] = MLDSA44
    policy = {
        "allowed_algorithms": ["ML-DSA-44", "Ed25519"],
        "trusted_keys": [{"key_id": "ed", "public_key": public}],
    }
    with pytest.raises(ValueError, match="must decode"):
        _verify_signature(PAYLOAD, {**signed, "key_id": "ed"}, policy)
    signed["crypto_profile"] = ED25519
    with pytest.raises(ValueError, match="no fallback"):
        _verify_signature(PAYLOAD, {**signed, "key_id": "ed"}, policy)


def test_retired_and_expired_keys_are_refused() -> None:
    assert assess_key({"status": "retired"}, NOW) == "key_retired"
    assert assess_key({"status": "revoked"}, NOW) == "key_revoked"
    assert assess_key({"not_after": "2026-01-01T00:00:00Z"}, NOW) == "key_expired"
    assert assess_key({"status": "active"}, NOW) is None
