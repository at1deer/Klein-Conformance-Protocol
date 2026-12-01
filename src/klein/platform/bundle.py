"""Signed platform bundles.

The bundle may carry a signature. It may not appoint the trust policy that
examines that signature. External policy is supplied by the verifier.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from klein.common.hashing import (
    canonical_json_bytes,
    canonical_json_sha256_ref,
    parse_ijson,
    sha256_bytes,
)
from klein.platform.execution_evidence import verify_execution_record
from klein.transition.binding import check_binding
from klein.transition.checker import replay_certificate
from klein.transition.model import (
    ExecutableContract,
    ImplementationMap,
    TransitionCertificate,
    TransitionContract,
)

BUNDLE_FILES = (
    "contract.json",
    "certificate.json",
    "implementation.json",
    "executable.json",
    "evidence.json",
    "journal.jsonl",
)


class BundleError(ValueError):
    def __init__(self, message: str):
        super().__init__(message)
        self.error_code = "BUNDLE_REJECTED"


def file_digest(payload: bytes) -> str:
    return f"sha256:{sha256_bytes(payload)}"


def build_manifest(files: dict[str, bytes]) -> dict[str, Any]:
    return {
        "schema_version": "klein.platform.manifest.v1",
        "files": {name: file_digest(payload) for name, payload in sorted(files.items())},
        "physical_execution_proved": False,
    }


def sign_manifest(manifest: dict[str, Any], private_key: Any, key_id: str) -> dict[str, str]:
    from klein.crypto.keys import encode_base64_raw, raw_public_key

    signature = private_key.sign(canonical_json_bytes(manifest))
    public = private_key.public_key()
    return {
        "schema_version": "klein.platform.signature.v1",
        "signature_algorithm": "Ed25519",
        "crypto_profile": "klein.crypto.profile.ed25519.v1",
        "key_id": key_id,
        "public_key": encode_base64_raw(raw_public_key(public)),
        "signature": encode_base64_raw(signature),
    }


def write_bundle(destination: Path, files: dict[str, bytes], signature: dict[str, str] | None = None) -> None:
    manifest = build_manifest(files)
    payload = dict(files)
    payload["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    if signature is not None:
        payload["signature.json"] = json.dumps(signature, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(payload):
            if not _safe_name(name):
                raise BundleError(f"refusing to pack unsafe path {name}")
            archive.writestr(name, payload[name])


def read_bundle(path: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if info.filename in files:
                raise BundleError("duplicate archive member")
            if not _safe_name(info.filename):
                raise BundleError("unsafe archive path")
            if info.file_size > 2_000_000:
                raise BundleError("archive member exceeds the size limit")
            files[info.filename] = archive.read(info)
    return files


def verify_platform_bundle(path: Path, trust_policy: dict[str, Any] | None) -> dict[str, Any]:
    """Verify digests, replay, and an external trust policy.

    A file inside the bundle named trust_policy.json is ignored. A claimed
    verdict inside the evidence is ignored. Missing stages fail the bundle.
    """

    stages: dict[str, str] = {}
    try:
        files = read_bundle(path)
    except (OSError, zipfile.BadZipFile, BundleError) as exc:
        return _reject("archive", str(exc))
    if "trust_policy.json" in files:
        stages["bundled_trust"] = "ignored"
    missing = [name for name in ("manifest.json", *BUNDLE_FILES) if name not in files]
    if missing:
        return _reject("manifest", f"missing {', '.join(missing)}")
    try:
        manifest = parse_ijson(files["manifest.json"].decode("utf-8"))
        for name in BUNDLE_FILES:
            listed = manifest["files"][name]
            actual = file_digest(files[name])
            if listed != actual:
                return _reject("digest", f"{name} digest mismatch")
        stages["digest"] = "pass"
        contract = TransitionContract.model_validate(parse_ijson(files["contract.json"].decode("utf-8")))
        certificate = TransitionCertificate.model_validate(parse_ijson(files["certificate.json"].decode("utf-8")))
        implementation = ImplementationMap.model_validate(parse_ijson(files["implementation.json"].decode("utf-8")))
        executable = ExecutableContract.model_validate(parse_ijson(files["executable.json"].decode("utf-8")))
        evidence = parse_ijson(files["evidence.json"].decode("utf-8"))
    except (UnicodeError, ValueError, KeyError) as exc:
        return _reject("parse", str(exc)[:300])
    replay = replay_certificate(contract, certificate)
    stages["certificate_replay"] = "pass" if replay.ok else "fail"
    if not replay.ok:
        return _result(False, stages, replay.reason)
    binding = check_binding(contract, certificate, executable, implementation)
    stages["binding"] = "pass" if binding.ok else "fail"
    if not binding.ok:
        return _result(False, stages, binding.reason)
    evidence_ok = (
        isinstance(evidence, dict)
        and evidence.get("contract_digest") == contract.digest()
        and evidence.get("policy_digest") == executable.policy_digest
        and evidence.get("executable_digest") == canonical_json_sha256_ref(executable.model_dump(mode="json"))
        and evidence.get("physical_execution_proved") is False
        and evidence.get("physical_realization") == executable.physical_realization
        and evidence.get("physical_validation") == executable.physical_validation
        and evidence.get("journal_sha256") == sha256_bytes(files["journal.jsonl"])
    )
    stages["evidence_binding"] = "pass" if evidence_ok else "fail"
    if not evidence_ok:
        return _result(False, stages, "evidence_binding_mismatch")
    execution = verify_execution_record(contract, certificate, executable, evidence, files["journal.jsonl"])
    stages["execution"] = "pass" if execution["execution_consistent"] else "fail"
    if not execution["execution_consistent"]:
        return _result(False, stages, str(execution["reason"]), execution=execution)
    if trust_policy is None:
        stages["signature"] = "not_requested"
        stages["trust"] = "not_requested"
        return _result(True, stages, "record_consistent_without_signature_check", execution=execution)
    if "signature.json" not in files:
        stages["signature"] = "fail"
        return _result(False, stages, "signature_missing")
    try:
        signature = parse_ijson(files["signature.json"].decode("utf-8"))
        _verify_signature(manifest, signature, trust_policy)
    except (UnicodeError, ValueError) as exc:
        stages["signature"] = "fail"
        return _result(False, stages, str(exc)[:200])
    stages["signature"] = "pass"
    stages["trust"] = "authorized"
    stages["claimed_verdict"] = "ignored"
    return _result(True, stages, "verified", execution=execution)


def _verify_signature(manifest: dict[str, Any], signature: dict[str, Any], policy: dict[str, Any]) -> None:
    from klein.crypto.keys import decode_base64_raw, public_key_from_raw

    algorithm = signature.get("signature_algorithm")
    allowed = policy.get("allowed_algorithms") or []
    if algorithm == "none" or not isinstance(algorithm, str):
        raise ValueError("unsigned or unlabeled signature is rejected")
    if algorithm not in allowed:
        raise ValueError(f"algorithm {algorithm} is not authorized by the external policy")
    if algorithm != "Ed25519":
        raise ValueError(f"algorithm {algorithm} has no verifier in this build; no fallback is applied")
    if signature.get("crypto_profile") != "klein.crypto.profile.ed25519.v1":
        profiles = policy.get("compatibility_profiles") or []
        if signature.get("crypto_profile") not in profiles:
            raise ValueError("cryptographic profile is not authorized")
    keys = {item["key_id"]: item["public_key"] for item in policy.get("trusted_keys") or []}
    key_id = signature.get("key_id")
    if key_id not in keys:
        raise ValueError("signing key is not in the external trust policy")
    public = public_key_from_raw(decode_base64_raw(keys[key_id], expected_length=32, label="public_key"))
    raw = decode_base64_raw(str(signature.get("signature")), expected_length=64, label="signature")
    try:
        public.verify(raw, canonical_json_bytes(manifest))
    except Exception as exc:
        raise ValueError("signature did not verify") from exc


def _safe_name(name: str) -> bool:
    path = Path(name)
    return (
        name not in {"", ".", ".."}
        and not name.startswith(("/", "\\"))
        and ".." not in path.parts
        and ":" not in name
    )


def _reject(stage: str, reason: str) -> dict[str, Any]:
    return _result(False, {stage: "fail"}, reason)


def _result(ok: bool, stages: dict[str, str], reason: str, **extra: Any) -> dict[str, Any]:
    failed = [name for name, status in stages.items() if status == "fail"]
    return {
        "ok": ok and not failed,
        "reason": reason,
        "stages": stages,
        "physical_execution_proved": False,
        "claimed_verdict_ignored": True,
        "contract_satisfied": bool((extra.get("execution") or {}).get("contract_satisfied")),
        "recovery_satisfied": (extra.get("execution") or {}).get("recovery_satisfied", "not_executed"),
        "physical_validation": (extra.get("execution") or {}).get("physical_validation", "unspecified"),
        **extra,
    }


def load_policy(path: Path) -> dict[str, Any]:
    value = parse_ijson(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("schema_version") != "klein.trust.policy.external.v1":
        raise BundleError("external trust policy schema is not recognized")
    if not value.get("allowed_algorithms"):
        raise BundleError("external trust policy has an empty algorithm allow-list")
    return value


def ephemeral_keypair() -> tuple[Any, str, str]:
    """Generate a signing key that the caller must keep out of the source tree."""

    from cryptography.hazmat.primitives.asymmetric import ed25519

    from klein.crypto.keys import encode_base64_raw, raw_public_key

    private = ed25519.Ed25519PrivateKey.generate()
    public = encode_base64_raw(raw_public_key(private.public_key()))
    return private, public, "ephemeral-demo"


def policy_for_key(public_key: str, key_id: str = "ephemeral-demo") -> dict[str, Any]:
    return {
        "schema_version": "klein.trust.policy.external.v1",
        "policy_id": "external-demo",
        "allowed_algorithms": ["Ed25519"],
        "compatibility_profiles": [],
        "trusted_keys": [{"key_id": key_id, "public_key": public_key}],
        "accept_mock_timestamp": False,
        "accept_mock_attestation": False,
        "required_stages": ["digest", "signature", "certificate_replay", "binding"],
    }


def dumps(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, indent=2).encode("utf-8") + b"\n"


def manifest_digest(manifest: dict[str, Any]) -> str:
    return canonical_json_sha256_ref(manifest)
