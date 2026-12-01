"""RFC 3161 verification against a committed public timestamp token."""

from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding

from klein.platform.assurance import verify_timestamp

ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "rfc3161"
DIGEST = "sha256:" + hashlib.sha256(b"klein-rfc3161-fixture").hexdigest()


def _token() -> dict[str, str]:
    return {"kind": "rfc3161", "hash_name": "sha256", "token_der": base64.b64encode((ROOT / "token.der").read_bytes()).decode("ascii")}


def _policy(certificate: bytes) -> dict[str, str]:
    return {"trusted_tsa_certificate": base64.b64encode(certificate).decode("ascii")}


def test_a_public_rfc3161_token_matches_its_imprint_only() -> None:
    certificate = (ROOT / "tsa.cer").read_bytes()
    verified = verify_timestamp(_token(), _policy(certificate), DIGEST)
    assert verified["ok"] is True
    assert verified["kind"] == "rfc3161"
    assert verified["evidence_class"] == "rfc3161_timestamp"
    assert verified["hardware_root"] is False
    assert verified["physical_execution_proved"] is False
    wrong = verify_timestamp(_token(), _policy(certificate), "sha256:" + ("ab" * 32))
    assert wrong["ok"] is False
    assert wrong["hardware_root"] is False


def test_the_token_does_not_supply_its_own_trust_anchor() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "not-the-tsa")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    refused = verify_timestamp(_token(), _policy(certificate.public_bytes(Encoding.DER)), DIGEST)
    assert refused["ok"] is False
    assert refused["evidence_class"] == "rfc3161_timestamp"


def test_a_mock_timestamp_stays_a_mock() -> None:
    result = verify_timestamp({"kind": "mock", "target_digest": DIGEST}, {}, DIGEST)
    assert result["kind"] == "mock"
    assert result["ok"] is False
