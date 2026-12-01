"""Signed platform bundles.

The bundle may carry a signature. It may not appoint the trust policy that
examines that signature. External policy is supplied by the verifier.
"""

from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from klein.common.hashing import (
    canonical_json_bytes,
    canonical_json_sha256_ref,
    enforce_json_depth,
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
ALLOWED_MEMBERS = set(BUNDLE_FILES) | {"manifest.json", "signature.json", "trust_policy.json"}
MANIFEST_FIELDS = {"schema_version", "files", "physical_execution_proved"}
KNOWN_STAGES = {
    "digest",
    "certificate_replay",
    "binding",
    "evidence_binding",
    "execution",
    "signature",
    "trust",
}
MAX_ARCHIVE_BYTES = 8_000_000
MAX_MEMBERS = 16
MAX_MEMBER_BYTES = 2_000_000
MAX_UNCOMPRESSED_BYTES = 8_000_000
MAX_COMPRESSION_RATIO = 100
MAX_POLICY_BYTES = 1_000_000
MAX_INCLUDES = 8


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
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise BundleError("archive exceeds the size limit")
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_MEMBERS:
            raise BundleError("archive exceeds the member limit")
        if len(infos) != len({info.filename for info in infos}):
            raise BundleError("duplicate archive member")
        total = 0
        for info in infos:
            if not _safe_name(info.filename):
                raise BundleError("unsafe archive path")
            if info.filename not in ALLOWED_MEMBERS:
                raise BundleError("unexpected archive member")
            if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED} or info.flag_bits & 1:
                raise BundleError("unsupported compression or encryption")
            if info.file_size > MAX_MEMBER_BYTES:
                raise BundleError("archive member exceeds the size limit")
            compressed = max(info.compress_size, 1)
            if info.file_size / compressed > MAX_COMPRESSION_RATIO:
                raise BundleError("archive member exceeds the decompression limit")
            total += info.file_size
            if total > MAX_UNCOMPRESSED_BYTES:
                raise BundleError("archive exceeds the uncompressed size limit")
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
        manifest = _parse_member(files["manifest.json"])
        if not isinstance(manifest, dict) or set(manifest) - MANIFEST_FIELDS:
            return _reject("manifest", "manifest schema is not recognized")
        if manifest.get("schema_version") != "klein.platform.manifest.v1":
            return _reject("manifest", "manifest schema is not recognized")
        if manifest.get("physical_execution_proved") is not False:
            return _reject("manifest", "manifest claims physical execution")
        listed_files = manifest.get("files")
        if not isinstance(listed_files, dict) or set(listed_files) != set(BUNDLE_FILES):
            return _reject("manifest", "manifest membership does not match the bundle")
        for name in BUNDLE_FILES:
            listed = listed_files[name]
            actual = file_digest(files[name])
            if listed != actual:
                return _reject("digest", f"{name} digest mismatch")
        stages["digest"] = "pass"
        contract = TransitionContract.model_validate(_parse_member(files["contract.json"]))
        certificate = TransitionCertificate.model_validate(_parse_member(files["certificate.json"]))
        implementation = ImplementationMap.model_validate(_parse_member(files["implementation.json"]))
        executable = ExecutableContract.model_validate(_parse_member(files["executable.json"]))
        evidence = _parse_member(files["evidence.json"])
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
        return _result(
            True,
            stages,
            "record_consistent_without_signature_check",
            authorization="not_requested",
            execution=execution,
        )
    if "signature.json" not in files:
        stages["signature"] = "fail"
        stages["trust"] = "rejected"
        return _result(False, stages, "signature_missing", authorization="rejected")
    try:
        signature = _parse_member(files["signature.json"])
        _verify_signature(manifest, signature, trust_policy)
    except (UnicodeError, ValueError) as exc:
        stages["signature"] = "fail"
        stages["trust"] = "rejected"
        return _result(False, stages, str(exc)[:200], authorization="rejected")
    stages["signature"] = "pass"
    stages["claimed_verdict"] = "ignored"
    authorized, authorization = authorize_external(trust_policy, signature, stages)
    stages["trust"] = "authorized" if authorized else "rejected"
    reason = "verified" if authorized else "record_consistent_authorization_rejected"
    return _result(
        True,
        stages,
        reason,
        authorization=authorization,
        authorized=authorized,
        execution=execution,
    )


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


def _parse_member(payload: bytes) -> Any:
    value = parse_ijson(payload.decode("utf-8"))
    enforce_json_depth(value)
    return value


def authorize_external(
    policy: dict[str, Any],
    signature: dict[str, Any],
    stages: dict[str, str],
    *,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """Decide authorization without treating a valid signature as trust."""

    return _authorize(policy, signature, stages, now or datetime.now(timezone.utc))


def _authorize(
    policy: dict[str, Any],
    signature: dict[str, Any],
    stages: dict[str, str],
    now: datetime | None = None,
) -> tuple[bool, str]:
    """A mathematically valid signature is not authorization."""

    if policy.get("producer_supplied") is True or policy.get("independent_authority") is not True:
        return False, "producer_key_not_independent"
    key_id = signature.get("key_id")
    if _revoked(policy, key_id):
        return False, "key_revoked"
    lifecycle = _lifecycle(policy, key_id, now or datetime.now(timezone.utc))
    if lifecycle is not None:
        return False, lifecycle
    required = policy.get("required_stages")
    if not isinstance(required, list) or not required:
        return False, "required_stages_missing"
    for stage in required:
        if stages.get(str(stage)) != "pass":
            return False, "required_stage_failed"
    return True, "authorized"


def _revoked(policy: dict[str, Any], key_id: Any) -> bool:
    for item in policy.get("revoked_keys") or []:
        if item == key_id or (isinstance(item, dict) and item.get("key_id") == key_id):
            return True
    return False


def _lifecycle(policy: dict[str, Any], key_id: Any, now: datetime) -> str | None:
    for item in policy.get("trusted_keys") or []:
        if not isinstance(item, dict) or item.get("key_id") != key_id:
            continue
        not_before = _time(item.get("not_before"))
        not_after = _time(item.get("not_after"))
        if not_before is not None and now < not_before:
            return "key_not_yet_valid"
        if not_after is not None and now > not_after:
            return "key_expired"
    return None


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _result(ok: bool, stages: dict[str, str], reason: str, **extra: Any) -> dict[str, Any]:
    failed = [name for name, status in stages.items() if status == "fail"]
    authorization = str(extra.pop("authorization", "not_requested"))
    authorized = bool(extra.pop("authorized", False)) and ok and not failed
    structural = ok and not failed
    return {
        "ok": structural,
        "structural_ok": structural,
        "authorized": authorized,
        "authorization": authorization,
        "reason": reason,
        "stages": stages,
        "physical_execution_proved": False,
        "claimed_verdict_ignored": True,
        "contract_satisfied": bool((extra.get("execution") or {}).get("contract_satisfied")),
        "recovery_satisfied": (extra.get("execution") or {}).get("recovery_satisfied", "not_executed"),
        "physical_validation": (extra.get("execution") or {}).get("physical_validation", "unspecified"),
        **extra,
    }


def load_policy(path: Path, *, bundle: Path | None = None) -> dict[str, Any]:
    resolved = path.resolve()
    if bundle is not None:
        archive = bundle.resolve()
        inside = archive.is_dir() and (resolved == archive or archive in resolved.parents)
        if resolved == archive or inside:
            raise BundleError("trust policy must be outside the bundle")
    if path.stat().st_size > MAX_POLICY_BYTES:
        raise BundleError("external trust policy exceeds the size limit")
    value = parse_ijson(path.read_text(encoding="utf-8"))
    enforce_json_depth(value)
    if not isinstance(value, dict) or value.get("schema_version") != "klein.trust.policy.external.v1":
        raise BundleError("external trust policy schema is not recognized")
    if not isinstance(value.get("allowed_algorithms"), list) or not value["allowed_algorithms"]:
        raise BundleError("external trust policy has an empty algorithm allow-list")
    required = value.get("required_stages")
    if not isinstance(required, list) or not required or any(stage not in KNOWN_STAGES for stage in required):
        raise BundleError("external trust policy required stages are not recognized")
    for field in ("independent_authority", "producer_supplied"):
        if field in value and not isinstance(value[field], bool):
            raise BundleError(f"external trust policy {field} must be a boolean")
    if "revoked_keys" in value and not isinstance(value["revoked_keys"], list):
        raise BundleError("external trust policy revoked_keys must be a list")
    if "includes" in value:
        _load_includes(resolved.parent, value["includes"], (resolved,))
    return value


def _load_includes(root: Path, includes: Any, stack: tuple[Path, ...]) -> None:
    """Follow project-relative includes without escaping the root or looping.

    Included files are not a source of trusted keys.
    """

    if not isinstance(includes, list) or len(includes) > MAX_INCLUDES:
        raise BundleError("trust policy includes are invalid")
    for item in includes:
        target = _resolve_project_file(root, item, stack)
        if target.stat().st_size > MAX_POLICY_BYTES:
            raise BundleError("included trust file exceeds the size limit")
        nested = parse_ijson(target.read_text(encoding="utf-8"))
        enforce_json_depth(nested)
        if isinstance(nested, dict) and "includes" in nested:
            _load_includes(target.parent, nested["includes"], stack + (target,))


def _resolve_project_file(root: Path, relative: Any, stack: tuple[Path, ...]) -> Path:
    if not isinstance(relative, str) or not relative or relative.startswith(("/", "\\")) or ":" in relative:
        raise BundleError("project path is not relative")
    parts = PurePosixPath(relative.replace("\\", "/")).parts
    if ".." in parts or not parts:
        raise BundleError("project path escapes the root")
    target = (root / relative).resolve()
    root_resolved = root.resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise BundleError("project path escapes the root")
    if target in stack:
        raise BundleError("project-relative load cycle")
    if not target.is_file():
        raise BundleError("project-relative include is missing")
    return target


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
        "revoked_keys": [],
        "independent_authority": False,
        "producer_supplied": True,
        "accept_mock_timestamp": False,
        "accept_mock_attestation": False,
        "required_stages": ["digest", "signature", "certificate_replay", "binding"],
    }


def dumps(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, indent=2).encode("utf-8") + b"\n"


def manifest_digest(manifest: dict[str, Any]) -> str:
    return canonical_json_sha256_ref(manifest)
