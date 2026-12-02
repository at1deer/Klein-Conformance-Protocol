"""One portable execution package.

A `.kcpp` archive nests the design-to-execution records and checks that they
describe the same execution. A digest that only proves a file exists is not
that check. Historical `.kcpb` and `.kcprun` archives keep their own verifiers;
this module does not reinterpret them. A trust anchor packed inside the
package is ignored.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from klein.common.hashing import enforce_json_depth, parse_ijson
from klein.platform.bundle import (
    MAX_ARCHIVE_BYTES,
    MAX_COMPRESSION_RATIO,
    MAX_MEMBER_BYTES,
    MAX_UNCOMPRESSED_BYTES,
    file_digest,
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

PACKAGE_VERSION = "klein.execution.package.v1"
SIGNATURE_VERSION = "klein.execution.package.signature.v1"
PACKAGE_MAX_MEMBERS = 18
_PACKED_TRUST = "a trust anchor packed by the producer does not authorize the package"
_UNSIGNED = "the package has no signed manifest"
_NO_POLICY = "no external trust policy was applied"
_NEEDS_SIGNATURE = "an external trust policy cannot authorize a package that has no signed manifest"
_POLICY_UNREADABLE = "the external trust policy could not be read"
_POLICY_INVALID = "the external trust policy was not applied"
_PROFILE_MISMATCH = "cryptographic profile does not match the signature algorithm; no fallback is applied"
_SIGNATURE_UNRECOGNIZED = "package signature schema is not recognized"
_PROFILES = {
    "Ed25519": "klein.crypto.profile.ed25519.v1",
    "ML-DSA-44": "klein.crypto.profile.mldsa44.v1",
}
_IGNORED_MEMBERS = {"manifest.json", "trust_policy.json", "signature.json"}
ROLE_FILES = {
    "contract": "contract.json",
    "certificate": "certificate.json",
    "implementation": "implementation.json",
    "executable": "executable.json",
    "evidence": "evidence.json",
    "journal": "journal.jsonl",
    "project": "project.json",
    "capabilities": "capabilities.json",
    "hail": "hail.json",
    "observations": "observations.json",
    "examiner_journal": "examiner_journal.jsonl",
    "recovery_receipt": "recovery_receipt.json",
    "timestamp": "timestamp.json",
    "attestation": "attestation.json",
    "raw_log": "raw.log",
}
_JSON_ROLES = set(ROLE_FILES) - {"journal", "examiner_journal", "raw_log"}
_HISTORICAL = {".kcpb", ".kcprun"}


class PackageError(ValueError):
    pass


def export_package(source: Path, destination: Path, extras: dict[str, bytes] | None = None) -> None:
    """Pack the records in a run directory. Missing optional records are omitted."""

    members: dict[str, bytes] = {}
    for role, name in ROLE_FILES.items():
        path = source / name
        if path.is_file():
            members[role] = path.read_bytes()
    for role, payload in (extras or {}).items():
        if role not in ROLE_FILES:
            raise PackageError(f"unknown package role {role}")
        members[role] = payload
    if "contract" not in members or "certificate" not in members:
        raise PackageError("a package requires the contract and the certificate")
    write_package(destination, members)


def write_package(destination: Path, members: dict[str, bytes]) -> None:
    unknown = set(members) - set(ROLE_FILES)
    if unknown:
        raise PackageError(f"unknown package role {sorted(unknown)[0]}")
    manifest = {
        "schema_version": PACKAGE_VERSION,
        "physical_execution_proved": False,
        "members": {
            role: {"file": ROLE_FILES[role], "sha256": file_digest(payload)}
            for role, payload in sorted(members.items())
        },
    }
    payload = {ROLE_FILES[role]: body for role, body in members.items()}
    payload["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    _write_archive(destination, payload)


def sign_package(path: Path, *, profile: str, private_key: Any, key_id: str) -> dict[str, Any]:
    """Sign the package manifest. The signature does not authorize the package."""

    from klein.crypto.agility import sign_payload

    files = _read(path)
    if "signature.json" in files:
        raise PackageError("the package already carries a signature")
    manifest = _manifest(files)
    document = {
        "schema_version": SIGNATURE_VERSION,
        "key_id": key_id,
        **sign_payload(profile, private_key, manifest),
    }
    files["signature.json"] = json.dumps(document, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    _write_archive(path, files)
    return document


def verify_package(path: Path, trust_policy: Path | None = None) -> dict[str, Any]:
    """Return a separate verdict for each supported package claim."""

    claims: list[dict[str, str]] = []
    certificate_claims: list[dict[str, str]] = []

    def add(name: str, verdict: str, reason: str) -> None:
        claims.append({"name": name, "verdict": verdict, "reason": reason})

    if path.suffix.lower() in _HISTORICAL:
        add("archive", "rejected", "historical bundle formats are not reinterpreted as an execution package")
        return _result(claims, certificate_claims)
    try:
        files = _read(path)
        manifest = _manifest(files)
    except (OSError, PackageError, zipfile.BadZipFile, ValueError) as exc:
        add("archive", "rejected", str(exc)[:200])
        return _result(claims, certificate_claims)
    add("archive", "established", "the package opened under the stated size and path limits")
    _digest_claim(add, manifest, files)
    if claims[-1]["verdict"] != "established":
        return _result(claims, certificate_claims)
    try:
        loaded = _load_members(files)
    except (UnicodeError, ValueError, PackageError) as exc:
        add("contract_certificate_link", "rejected", str(exc)[:160])
        add("certificate_replay", "not_evaluated", "the records did not validate")
        return _result(claims, certificate_claims)
    _link_contract(add, loaded, certificate_claims)
    _link_binding(add, loaded)
    _link_execution(add, loaded, files)
    _link_session(add, loaded, files)
    _link_named_json(add, loaded, "project", "contract_id", "contract", "contract_id", "project_link")
    _link_named_json(add, loaded, "capabilities", "profile", "contract", "profile", "capability_link")
    _link_observations(add, loaded)
    _link_session_document(add, loaded, files, "hail", "hail_link")
    _link_session_document(add, loaded, files, "recovery_receipt", "recovery_link")
    _link_examiner(add, loaded, files)
    _carried_assurance(add, loaded, "timestamp", "timestamp")
    _carried_assurance(add, loaded, "attestation", "attestation")
    if "raw_log" in loaded:
        add("raw_log", "not_evaluated", "a raw log is carried and is not a verified observation")
    else:
        add("raw_log", "not_evaluated", "no raw log was packed")
    authorized = _authorization(add, files, manifest, claims, trust_policy)
    return _result(claims, certificate_claims, authorized=authorized)


def _result(
    claims: list[dict[str, str]],
    certificate_claims: list[dict[str, str]],
    *,
    authorized: bool = False,
) -> dict[str, Any]:
    rejected = any(_structural_rejection(claim) for claim in claims)
    return {
        "ok": not rejected,
        "schema_version": PACKAGE_VERSION,
        "physical_execution_proved": False,
        "authorized": authorized,
        "claims": claims,
        "certificate_claims": certificate_claims,
    }


def _read(path: Path) -> dict[str, bytes]:
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise PackageError("archive exceeds the size limit")
    files: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > PACKAGE_MAX_MEMBERS:
            raise PackageError("archive exceeds the member limit")
        if len(infos) != len({info.filename for info in infos}):
            raise PackageError("duplicate archive member")
        total = 0
        allowed = set(ROLE_FILES.values()) | _IGNORED_MEMBERS
        for info in infos:
            if not _safe_name(info.filename) or info.filename not in allowed:
                raise PackageError("unexpected or unsafe archive member")
            if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED} or info.flag_bits & 1:
                raise PackageError("unsupported compression or encryption")
            if info.file_size > MAX_MEMBER_BYTES:
                raise PackageError("archive member exceeds the size limit")
            compressed = max(info.compress_size, 1)
            if info.file_size / compressed > MAX_COMPRESSION_RATIO:
                raise PackageError("archive member exceeds the decompression limit")
            total += info.file_size
            if total > MAX_UNCOMPRESSED_BYTES:
                raise PackageError("archive exceeds the uncompressed size limit")
            files[info.filename] = archive.read(info)
    return files


def _manifest(files: dict[str, bytes]) -> dict[str, Any]:
    if "manifest.json" not in files:
        raise PackageError("package manifest is missing")
    value = parse_ijson(files["manifest.json"].decode("utf-8"))
    enforce_json_depth(value)
    if not isinstance(value, dict) or value.get("schema_version") != PACKAGE_VERSION:
        raise PackageError("package schema is not recognized")
    if value.get("physical_execution_proved") is not False:
        raise PackageError("package claims physical execution")
    members = value.get("members")
    if not isinstance(members, dict):
        raise PackageError("package members are missing")
    return value


def _digest_claim(add: Any, manifest: dict[str, Any], files: dict[str, bytes]) -> None:
    listed = manifest["members"]
    for role, entry in listed.items():
        if role not in ROLE_FILES or not isinstance(entry, dict):
            add("member_digests", "rejected", "the manifest names a role this package version does not define")
            return
        name = ROLE_FILES[role]
        if entry.get("file") != name or name not in files or entry.get("sha256") != file_digest(files[name]):
            add("member_digests", "rejected", f"{role} bytes do not match the manifest")
            return
    packed = {name for name in files if name not in _IGNORED_MEMBERS}
    declared = {ROLE_FILES[role] for role in listed}
    if packed != declared:
        add("member_digests", "rejected", "the archive and the manifest do not list the same records")
        return
    add("member_digests", "established", "every packed record matches the manifest digest")


def _load_members(files: dict[str, bytes]) -> dict[str, Any]:
    loaded: dict[str, Any] = {}
    for role, name in ROLE_FILES.items():
        if name not in files:
            continue
        if role in _JSON_ROLES:
            value = parse_ijson(files[name].decode("utf-8"))
            enforce_json_depth(value)
            loaded[role] = value
        else:
            loaded[role] = files[name]
    return loaded


def _link_contract(add: Any, loaded: dict[str, Any], certificate_claims: list[dict[str, str]]) -> None:
    if "contract" not in loaded or "certificate" not in loaded:
        add("contract_certificate_link", "not_evaluated", "the contract or the certificate is absent")
        add("certificate_replay", "not_evaluated", "the contract or the certificate is absent")
        return
    try:
        contract = TransitionContract.model_validate(loaded["contract"])
        certificate = TransitionCertificate.model_validate(loaded["certificate"])
    except ValueError as exc:
        add("contract_certificate_link", "rejected", str(exc)[:160])
        add("certificate_replay", "not_evaluated", "the records did not validate")
        return
    if certificate.contract_digest != contract.digest():
        add("contract_certificate_link", "rejected", "the certificate names a different contract")
        add("certificate_replay", "not_evaluated", "the certificate names a different contract")
        return
    add("contract_certificate_link", "established", "the certificate digest points at this contract")
    replay = replay_certificate(contract, certificate)
    for claim in replay.claims:
        certificate_claims.append({"name": claim.name, "verdict": claim.verdict, "reason": claim.reason})
    if replay.ok:
        add("certificate_replay", "established", replay.reason)
    else:
        add("certificate_replay", "rejected", replay.reason)
    loaded["contract_model"] = contract
    loaded["certificate_model"] = certificate


def _link_binding(add: Any, loaded: dict[str, Any]) -> None:
    if not {"contract_model", "certificate_model", "implementation", "executable"} <= set(loaded):
        add("implementation_binding", "not_evaluated", "the implementation or the executable is absent")
        return
    try:
        implementation = ImplementationMap.model_validate(loaded["implementation"])
        executable = ExecutableContract.model_validate(loaded["executable"])
    except ValueError as exc:
        add("implementation_binding", "rejected", str(exc)[:160])
        return
    if executable.contract_digest != loaded["contract_model"].digest():
        add("implementation_binding", "rejected", "the executable names a different contract")
        return
    binding = check_binding(loaded["contract_model"], loaded["certificate_model"], executable, implementation)
    add("implementation_binding", "established" if binding.ok else "rejected", binding.reason)
    loaded["executable_model"] = executable


def _link_execution(add: Any, loaded: dict[str, Any], files: dict[str, bytes]) -> None:
    if "evidence" not in loaded or "journal.jsonl" not in files or "executable_model" not in loaded:
        add("execution", "not_evaluated", "the journal, evidence, or executable is absent")
        return
    evidence = loaded["evidence"]
    executable = loaded["executable_model"]
    from klein.common.hashing import canonical_json_sha256_ref, sha256_bytes

    linked = (
        isinstance(evidence, dict)
        and evidence.get("contract_digest") == loaded["contract_model"].digest()
        and evidence.get("policy_digest") == executable.policy_digest
        and evidence.get("executable_digest") == canonical_json_sha256_ref(executable.model_dump(mode="json"))
        and evidence.get("journal_sha256") == sha256_bytes(files["journal.jsonl"])
        and evidence.get("physical_execution_proved") is False
    )
    if not linked:
        add("execution", "rejected", "the evidence does not bind this journal and executable")
        return
    record = verify_execution_record(
        loaded["contract_model"],
        loaded["certificate_model"],
        executable,
        evidence,
        files["journal.jsonl"],
    )
    add("execution", "established" if record["execution_consistent"] else "rejected", str(record["reason"]))
    loaded["execution_record"] = record


def _link_session(add: Any, loaded: dict[str, Any], files: dict[str, bytes]) -> None:
    if "journal.jsonl" not in files or not isinstance(loaded.get("evidence"), dict):
        add("session_identity", "not_evaluated", "the journal or the evidence is absent")
        return
    try:
        journal_ids = _session_ids(files["journal.jsonl"])
    except (UnicodeError, ValueError) as exc:
        add("session_identity", "rejected", str(exc)[:160])
        return
    evidence_id = loaded["evidence"].get("session_id")
    if len(journal_ids) != 1 or not isinstance(evidence_id, str) or evidence_id not in journal_ids:
        add("session_identity", "rejected", "the journal and the evidence do not share one session")
        return
    add("session_identity", "established", "the journal and the evidence name the same session")
    loaded["session_id"] = evidence_id


def _link_observations(add: Any, loaded: dict[str, Any]) -> None:
    if "observations" not in loaded:
        add("observation_link", "not_evaluated", "no separate observation record was packed")
        return
    evidence = loaded.get("evidence")
    if not isinstance(evidence, dict) or loaded["observations"] != evidence.get("observations"):
        add("observation_link", "rejected", "the observation record is not the evidence observation list")
        return
    add("observation_link", "established", "the packed observations are the evidence observations")


def _link_examiner(add: Any, loaded: dict[str, Any], files: dict[str, bytes]) -> None:
    if "examiner_journal.jsonl" not in files:
        add("examiner_record", "not_evaluated", "no examiner journal was packed")
        return
    try:
        ids = _session_ids(files["examiner_journal.jsonl"])
    except (UnicodeError, ValueError) as exc:
        add("examiner_record", "rejected", str(exc)[:160])
        return
    if len(ids) != 1 or ids.pop() != loaded.get("session_id"):
        add("examiner_record", "rejected", "the examiner journal is not this execution")
        return
    add("examiner_record", "established", "the examiner journal names this session")


def _link_session_document(add: Any, loaded: dict[str, Any], files: dict[str, bytes], role: str, claim: str) -> None:
    filename = ROLE_FILES[role]
    if filename not in files:
        add(claim, "not_evaluated", f"no {role.replace('_', ' ')} was packed")
        return
    document = loaded.get(role)
    session = document.get("session_id") if isinstance(document, dict) else None
    if not isinstance(session, str) or session != loaded.get("session_id"):
        add(claim, "rejected", f"the {role.replace('_', ' ')} does not name this execution")
        return
    add(claim, "established", f"the {role.replace('_', ' ')} names this session")


def _link_named_json(
    add: Any,
    loaded: dict[str, Any],
    role: str,
    field: str,
    other: str,
    other_field: str,
    claim: str,
) -> None:
    if role not in loaded:
        add(claim, "not_evaluated", f"no {role} record was packed")
        return
    document = loaded[role]
    source = loaded.get(other)
    if not isinstance(document, dict) or not isinstance(source, dict):
        add(claim, "rejected", f"the {role} record does not name the {other}")
        return
    if document.get(field) != source.get(other_field):
        add(claim, "rejected", f"the {role} record names a different {other_field}")
        return
    add(claim, "established", f"the {role} record names this {other_field}")


def _carried_assurance(add: Any, loaded: dict[str, Any], role: str, claim: str) -> None:
    if role not in loaded:
        add(claim, "not_evaluated", f"no {role} token was packed")
        return
    document = loaded[role]
    if isinstance(document, dict) and (
        document.get("physical_execution_proved") is True or document.get("hardware_root") is True
    ):
        add(claim, "rejected", f"a packed {role} file cannot promote itself into physical evidence")
        return
    add(claim, "not_evaluated", f"the packed {role} file was not validated as trusted time or hardware attestation")


def _session_ids(payload: bytes) -> set[str]:
    found: set[str] = set()
    for line in payload.splitlines():
        if not line.strip():
            continue
        event = parse_ijson(line.decode("utf-8"))
        body = event.get("payload") if isinstance(event, dict) else None
        if isinstance(body, dict) and isinstance(body.get("session_id"), str):
            found.add(body["session_id"])
    return found


def _write_archive(destination: Path, payload: dict[str, bytes]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(payload):
            if not _safe_name(name):
                raise PackageError(f"refusing to pack unsafe path {name}")
            archive.writestr(name, payload[name])


def _structural_rejection(claim: dict[str, str]) -> bool:
    if claim["verdict"] != "rejected":
        return False
    if claim["name"] in {"authorization", "signature"}:
        return claim["name"] == "authorization" and claim["reason"] == _PACKED_TRUST
    return True


def _authorization(
    add: Any,
    files: dict[str, bytes],
    manifest: dict[str, Any],
    claims: list[dict[str, str]],
    trust_policy: Path | None,
) -> bool:
    if "trust_policy.json" in files:
        add("signature", "not_evaluated", _UNSIGNED if "signature.json" not in files else "a packed trust anchor is not a signature")
        add("authorization", "rejected", _PACKED_TRUST)
        return False
    if "signature.json" not in files:
        add("signature", "not_evaluated", _UNSIGNED)
        add("authorization", "not_evaluated", _NO_POLICY if trust_policy is None else _NEEDS_SIGNATURE)
        return False
    try:
        document = parse_ijson(files["signature.json"].decode("utf-8"))
        enforce_json_depth(document)
    except (UnicodeError, ValueError):
        document = None
    if not _signature_shape(document):
        add("signature", "rejected", _SIGNATURE_UNRECOGNIZED)
        add("authorization", "rejected", _SIGNATURE_UNRECOGNIZED)
        return False
    policy, policy_reason = _load_policy(trust_policy)
    if policy is None:
        add("signature", "not_evaluated", policy_reason)
        add("authorization", "not_evaluated", policy_reason)
        return False
    assert isinstance(document, dict)
    reason = _check_signature(document, manifest, policy)
    if reason is not None:
        add("signature", "rejected", reason)
        add("authorization", "rejected", reason)
        return False
    add("signature", "established", "verified")
    from klein.platform.bundle import authorize_external

    authorized, authorization = authorize_external(
        policy,
        document,
        {claim["name"]: "pass" if claim["verdict"] == "established" else "fail" for claim in claims},
    )
    add("authorization", "established" if authorized else "rejected", authorization)
    return authorized


def _signature_shape(document: Any) -> bool:
    if not isinstance(document, dict) or document.get("schema_version") != SIGNATURE_VERSION:
        return False
    return all(isinstance(document.get(field), str) and document[field] for field in ("key_id", "crypto_profile", "signature_algorithm", "signature"))


def _load_policy(path: Path | None) -> tuple[dict[str, Any] | None, str]:
    if path is None:
        return None, _NO_POLICY
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None, _POLICY_UNREADABLE
    try:
        value = parse_ijson(text)
        enforce_json_depth(value)
    except (UnicodeError, ValueError):
        return None, _POLICY_INVALID
    if not isinstance(value, dict):
        return None, _POLICY_INVALID
    return value, ""


def _check_signature(document: dict[str, Any], manifest: dict[str, Any], policy: dict[str, Any]) -> str | None:
    from klein.crypto.agility import verify_payload

    algorithm = document["signature_algorithm"]
    if not isinstance(algorithm, str) or algorithm == "none":
        return "unsigned or unlabeled signature is rejected"
    allowed = policy.get("allowed_algorithms") or []
    if algorithm not in allowed:
        return f"algorithm {algorithm} is not authorized by the external policy; no fallback is applied"
    expected = _PROFILES.get(algorithm)
    if expected is None or document.get("crypto_profile") != expected:
        return _PROFILE_MISMATCH
    public_key = ""
    found = False
    for item in policy.get("trusted_keys") or []:
        if isinstance(item, dict) and item.get("key_id") == document["key_id"] and isinstance(item.get("public_key"), str):
            public_key = item["public_key"]
            found = True
            break
    if not found:
        return "signing key is not in the external trust policy"
    try:
        verify_payload(str(document["crypto_profile"]), public_key, str(document["signature"]), manifest)
    except ValueError:
        return "signature did not verify"
    return None


def _safe_name(name: str) -> bool:
    path = Path(name)
    return (
        name not in {"", ".", ".."}
        and not name.startswith(("/", "\\"))
        and ".." not in path.parts
        and ":" not in name
    )
