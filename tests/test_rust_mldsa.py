"""Rust verifies an ML-DSA-44 signature produced by Python. There is no second algorithm."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA44PrivateKey

from klein.common.hashing import canonical_json_bytes
from klein.crypto.agility import MLDSA44, public_key_b64, sign_payload

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / "verifiers" / "rust" / "target" / "release" / "klein-verifier-rs.exe"
PAYLOAD = {"schema_version": "klein.crypto.payload.v1", "text": "daybreak"}


def test_rust_accepts_a_python_mldsa44_signature_and_rejects_a_mutation(tmp_path: Path) -> None:
    if not VERIFIER.is_file():
        cargo = shutil.which("cargo")
        if cargo is None:
            pytest.skip("cargo is not available")
        subprocess.run(
            [
                cargo,
                "build",
                "--release",
                "--locked",
                "--offline",
                "--manifest-path",
                str(ROOT / "verifiers" / "rust" / "Cargo.toml"),
            ],
            check=True,
        )
    private = MLDSA44PrivateKey.generate()
    public = public_key_b64(MLDSA44, private)
    signed = sign_payload(MLDSA44, private, PAYLOAD)
    message = tmp_path / "message.bin"
    message.write_bytes(canonical_json_bytes(PAYLOAD))
    accepted = _verify(public, signed["signature"], message)
    assert accepted["ok"] is True
    assert accepted["fallback"] is False
    assert accepted["algorithm"] == "ML-DSA-44"
    broken = tmp_path / "broken.bin"
    broken.write_bytes(canonical_json_bytes({**PAYLOAD, "text": "changed"}))
    rejected = _verify(public, signed["signature"], broken)
    assert rejected["ok"] is False
    assert rejected["fallback"] is False


def _verify(public: str, signature: str, message: Path) -> dict[str, object]:
    completed = subprocess.run(
        [str(VERIFIER), "verify-mldsa", public, signature, str(message)],
        check=False,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)
