//! Independent reader for a `.kcpp` execution package.
//!
//! Historical `.kcprun` and `.kcpb` archives stay on the bundle verifier.
//! A trust anchor packed inside the package does not authorize it. Timestamp
//! and attestation files are carried and are not treated as verified.

use std::collections::{BTreeMap, BTreeSet};
use std::fs::File;
use std::io::Read;
use std::path::Path;

use serde_json::{json, Map as JsonMap, Value};
use zip::ZipArchive;

use crate::canonical::{canonical_sha256_ref, sha256_hex};
use crate::certificate::replay_certificate;
use crate::platform::{parse_strict_json, verify_binding_documents, verify_recorded_execution};

const PACKAGE_VERSION: &str = "klein.execution.package.v1";
const MAX_ARCHIVE_BYTES: u64 = 8_000_000;
const MAX_MEMBERS: usize = 16;
const MAX_MEMBER_BYTES: u64 = 2_000_000;
const MAX_UNCOMPRESSED_BYTES: u64 = 8_000_000;
const MAX_COMPRESSION_RATIO: f64 = 100.0;

const ROLES: &[(&str, &str)] = &[
    ("contract", "contract.json"),
    ("certificate", "certificate.json"),
    ("implementation", "implementation.json"),
    ("executable", "executable.json"),
    ("evidence", "evidence.json"),
    ("journal", "journal.jsonl"),
    ("project", "project.json"),
    ("capabilities", "capabilities.json"),
    ("hail", "hail.json"),
    ("observations", "observations.json"),
    ("examiner_journal", "examiner_journal.jsonl"),
    ("recovery_receipt", "recovery_receipt.json"),
    ("timestamp", "timestamp.json"),
    ("attestation", "attestation.json"),
    ("raw_log", "raw.log"),
];

pub fn verify_package(path: &Path, trust_policy: Option<&Path>) -> Value {
    let mut claims = Vec::new();
    let mut certificate_claims = Vec::new();
    if matches!(
        path.extension().and_then(|value| value.to_str()),
        Some("kcpb" | "kcprun")
    ) {
        add(
            &mut claims,
            "archive",
            "rejected",
            "historical bundle formats are not reinterpreted as an execution package",
        );
        return report(&claims, &certificate_claims);
    }
    let files = match read_archive(path) {
        Ok(files) => files,
        Err(reason) => {
            add(&mut claims, "archive", "rejected", &reason);
            return report(&claims, &certificate_claims);
        }
    };
    let manifest = match manifest_of(&files) {
        Ok(manifest) => manifest,
        Err(reason) => {
            add(&mut claims, "archive", "rejected", &reason);
            return report(&claims, &certificate_claims);
        }
    };
    add(
        &mut claims,
        "archive",
        "established",
        "the package opened under the stated size and path limits",
    );
    if let Err(reason) = digest_claim(&manifest, &files) {
        add(&mut claims, "member_digests", "rejected", &reason);
        return report(&claims, &certificate_claims);
    }
    add(
        &mut claims,
        "member_digests",
        "established",
        "every packed record matches the manifest digest",
    );
    let loaded = match load_members(&files) {
        Ok(loaded) => loaded,
        Err(reason) => {
            add(&mut claims, "contract_certificate_link", "rejected", &clip(&reason));
            add(
                &mut claims,
                "certificate_replay",
                "not_evaluated",
                "the records did not validate",
            );
            return report(&claims, &certificate_claims);
        }
    };
    let models_ready = link_contract(&mut claims, &mut certificate_claims, &loaded);
    let executable_ready = if models_ready {
        link_binding(&mut claims, &loaded)
    } else {
        add(
            &mut claims,
            "implementation_binding",
            "not_evaluated",
            "the implementation or the executable is absent",
        );
        false
    };
    if executable_ready {
        link_execution(&mut claims, &loaded, &files);
    } else {
        add(
            &mut claims,
            "execution",
            "not_evaluated",
            "the journal, evidence, or executable is absent",
        );
    }
    link_session(&mut claims, &loaded, &files);
    link_named(
        &mut claims,
        &loaded,
        "project",
        "contract_id",
        "contract",
        "contract_id",
        "project_link",
        "no project record was packed",
    );
    link_named(
        &mut claims,
        &loaded,
        "capabilities",
        "profile",
        "contract",
        "profile",
        "capability_link",
        "no capabilities record was packed",
    );
    link_observations(&mut claims, &loaded);
    link_session_document(&mut claims, &loaded, "hail", "hail_link", "no hail was packed");
    link_session_document(
        &mut claims,
        &loaded,
        "recovery_receipt",
        "recovery_link",
        "no recovery receipt was packed",
    );
    link_examiner(&mut claims, &loaded, &files);
    carried(&mut claims, &loaded, "timestamp", "timestamp", "no timestamp token was packed");
    carried(
        &mut claims,
        &loaded,
        "attestation",
        "attestation",
        "no attestation token was packed",
    );
    if loaded.contains_key("raw_log") {
        add(
            &mut claims,
            "raw_log",
            "not_evaluated",
            "a raw log is carried and is not a verified observation",
        );
    } else {
        add(&mut claims, "raw_log", "not_evaluated", "no raw log was packed");
    }
    if files.contains_key("trust_policy.json") {
        add(
            &mut claims,
            "authorization",
            "rejected",
            "a trust anchor packed by the producer does not authorize the package",
        );
    } else if let Some(policy_path) = trust_policy {
        let reason = match std::fs::read_to_string(policy_path) {
            Ok(text) => match parse_json(&text) {
                Ok(_) => "an external trust policy cannot authorize a package that has no signed manifest",
                Err(_) => "the external trust policy was not applied",
            },
            Err(_) => "the external trust policy could not be read",
        };
        add(&mut claims, "authorization", "not_evaluated", reason);
    } else {
        add(
            &mut claims,
            "authorization",
            "not_evaluated",
            "no external trust policy was applied",
        );
    }
    report(&claims, &certificate_claims)
}

fn report(claims: &[Value], certificate_claims: &[Value]) -> Value {
    let rejected = claims.iter().any(|claim| claim["verdict"] == "rejected");
    json!({
        "ok": !rejected,
        "schema_version": PACKAGE_VERSION,
        "physical_execution_proved": false,
        "authorized": false,
        "claims": claims,
        "certificate_claims": certificate_claims,
    })
}

fn add(claims: &mut Vec<Value>, name: &str, verdict: &str, reason: &str) {
    claims.push(json!({"name": name, "verdict": verdict, "reason": reason}));
}

fn clip(reason: &str) -> String {
    reason.chars().take(160).collect()
}

fn read_archive(path: &Path) -> Result<BTreeMap<String, Vec<u8>>, String> {
    let length = std::fs::metadata(path).map_err(|error| error.to_string())?.len();
    if length > MAX_ARCHIVE_BYTES {
        return Err("archive exceeds the size limit".to_string());
    }
    let file = File::open(path).map_err(|error| error.to_string())?;
    let mut archive = ZipArchive::new(file).map_err(|error| error.to_string())?;
    if archive.len() > MAX_MEMBERS {
        return Err("archive exceeds the member limit".to_string());
    }
    let mut names = BTreeSet::new();
    let mut files = BTreeMap::new();
    let mut total = 0_u64;
    let allowed: BTreeSet<&str> = ROLES
        .iter()
        .map(|(_, name)| *name)
        .chain(["manifest.json", "trust_policy.json"])
        .collect();
    for index in 0..archive.len() {
        let mut member = archive.by_index(index).map_err(|error| error.to_string())?;
        let name = member.name().to_string();
        if !names.insert(name.clone()) {
            return Err("duplicate archive member".to_string());
        }
        if !safe_name(&name) || !allowed.contains(name.as_str()) {
            return Err("unexpected or unsafe archive member".to_string());
        }
        let method = member.compression();
        if member.encrypted()
            || (method != zip::CompressionMethod::Stored && method != zip::CompressionMethod::Deflated)
        {
            return Err("unsupported compression or encryption".to_string());
        }
        if member.size() > MAX_MEMBER_BYTES {
            return Err("archive member exceeds the size limit".to_string());
        }
        let compressed = member.compressed_size().max(1) as f64;
        if member.size() as f64 / compressed > MAX_COMPRESSION_RATIO {
            return Err("archive member exceeds the decompression limit".to_string());
        }
        total += member.size();
        if total > MAX_UNCOMPRESSED_BYTES {
            return Err("archive exceeds the uncompressed size limit".to_string());
        }
        let mut bytes = Vec::new();
        member.read_to_end(&mut bytes).map_err(|error| error.to_string())?;
        files.insert(name, bytes);
    }
    Ok(files)
}

fn safe_name(name: &str) -> bool {
    !name.is_empty()
        && name != "."
        && name != ".."
        && !name.starts_with('/')
        && !name.starts_with('\\')
        && !name.contains(':')
        && !name.split(['/', '\\']).any(|part| part == "..")
}

fn manifest_of(files: &BTreeMap<String, Vec<u8>>) -> Result<Value, String> {
    let bytes = files.get("manifest.json").ok_or("package manifest is missing")?;
    let text = std::str::from_utf8(bytes).map_err(|_| "package schema is not recognized".to_string())?;
    let value = parse_json(text)?;
    if value.get("schema_version").and_then(Value::as_str) != Some(PACKAGE_VERSION) {
        return Err("package schema is not recognized".to_string());
    }
    if value.get("physical_execution_proved") != Some(&json!(false)) {
        return Err("package claims physical execution".to_string());
    }
    if !value.get("members").is_some_and(Value::is_object) {
        return Err("package members are missing".to_string());
    }
    Ok(value)
}

fn parse_json(text: &str) -> Result<Value, String> {
    match parse_strict_json(text) {
        Ok(value) => {
            if json_depth(&value, 0) > 32 {
                return Err("JSON nesting exceeds the limit".to_string());
            }
            Ok(value)
        }
        Err("duplicate_json_key") => Err("duplicate JSON object name".to_string()),
        Err(_) => Err("malformed JSON".to_string()),
    }
}

fn json_depth(value: &Value, depth: usize) -> usize {
    match value {
        Value::Object(object) => object.values().map(|child| json_depth(child, depth + 1)).max().unwrap_or(depth),
        Value::Array(items) => items.iter().map(|child| json_depth(child, depth + 1)).max().unwrap_or(depth),
        _ => depth,
    }
}

fn digest_claim(manifest: &Value, files: &BTreeMap<String, Vec<u8>>) -> Result<(), String> {
    let listed = manifest["members"].as_object().ok_or("package members are missing")?;
    for (role, entry) in listed {
        let Some((_, filename)) = ROLES.iter().find(|(name, _)| *name == role) else {
            return Err("the manifest names a role this package version does not define".to_string());
        };
        let Some(entry) = entry.as_object() else {
            return Err("the manifest names a role this package version does not define".to_string());
        };
        let packed = files.get(*filename);
        let digest = packed.map(|bytes| format!("sha256:{}", sha256_hex(bytes)));
        if entry.get("file").and_then(Value::as_str) != Some(*filename)
            || digest.as_deref() != entry.get("sha256").and_then(Value::as_str)
        {
            return Err(format!("{role} bytes do not match the manifest"));
        }
    }
    let declared: BTreeSet<&str> = listed
        .keys()
        .filter_map(|role| ROLES.iter().find(|(name, _)| name == role).map(|(_, file)| *file))
        .collect();
    let packed: BTreeSet<&str> = files
        .keys()
        .filter(|name| name.as_str() != "manifest.json" && name.as_str() != "trust_policy.json")
        .map(String::as_str)
        .collect();
    if packed != declared {
        return Err("the archive and the manifest do not list the same records".to_string());
    }
    Ok(())
}

fn load_members(files: &BTreeMap<String, Vec<u8>>) -> Result<JsonMap<String, Value>, String> {
    let mut loaded = JsonMap::new();
    for (role, filename) in ROLES {
        let Some(bytes) = files.get(*filename) else {
            continue;
        };
        if matches!(*role, "journal" | "examiner_journal" | "raw_log") {
            loaded.insert((*role).to_string(), Value::Null);
            continue;
        }
        let text = std::str::from_utf8(bytes).map_err(|_| "malformed JSON".to_string())?;
        loaded.insert((*role).to_string(), parse_json(text)?);
    }
    Ok(loaded)
}

fn link_contract(claims: &mut Vec<Value>, certificate_claims: &mut Vec<Value>, loaded: &JsonMap<String, Value>) -> bool {
    let (Some(contract), Some(certificate)) = (loaded.get("contract"), loaded.get("certificate")) else {
        add(claims, "contract_certificate_link", "not_evaluated", "the contract or the certificate is absent");
        add(claims, "certificate_replay", "not_evaluated", "the contract or the certificate is absent");
        return false;
    };
    let contract = normalize_contract(contract);
    let certificate = normalize_certificate(certificate);
    let digest = match canonical_sha256_ref(&contract) {
        Ok(digest) => digest,
        Err(error) => {
            add(claims, "contract_certificate_link", "rejected", &clip(&error.to_string()));
            add(claims, "certificate_replay", "not_evaluated", "the records did not validate");
            return false;
        }
    };
    if certificate.get("contract_digest").and_then(Value::as_str) != Some(digest.as_str()) {
        add(claims, "contract_certificate_link", "rejected", "the certificate names a different contract");
        add(claims, "certificate_replay", "not_evaluated", "the certificate names a different contract");
        return false;
    }
    add(
        claims,
        "contract_certificate_link",
        "established",
        "the certificate digest points at this contract",
    );
    let replay = replay_certificate(&contract, &certificate);
    if let Some(items) = replay.get("claims").and_then(Value::as_array) {
        certificate_claims.extend(items.iter().cloned());
    }
    if replay.get("ok") == Some(&json!(true)) {
        add(claims, "certificate_replay", "established", replay["reason"].as_str().unwrap_or("replayed"));
    } else {
        add(
            claims,
            "certificate_replay",
            "rejected",
            replay["reason"].as_str().unwrap_or("rejected"),
        );
    }
    true
}

fn link_binding(claims: &mut Vec<Value>, loaded: &JsonMap<String, Value>) -> bool {
    let (Some(contract), Some(certificate), Some(implementation), Some(executable)) = (
        loaded.get("contract"),
        loaded.get("certificate"),
        loaded.get("implementation"),
        loaded.get("executable"),
    ) else {
        add(claims, "implementation_binding", "not_evaluated", "the implementation or the executable is absent");
        return false;
    };
    let contract = normalize_contract(contract);
    let certificate = normalize_certificate(certificate);
    let implementation = normalize_implementation(implementation);
    let executable = normalize_executable(executable);
    if executable.get("contract_digest").and_then(Value::as_str)
        != canonical_sha256_ref(&contract).ok().as_deref()
    {
        add(claims, "implementation_binding", "rejected", "the executable names a different contract");
        return false;
    }
    let binding = verify_binding_documents(&contract, &certificate, &executable, &implementation);
    if binding.get("ok") == Some(&json!(true)) {
        add(claims, "implementation_binding", "established", "bound");
    } else {
        add(
            claims,
            "implementation_binding",
            "rejected",
            binding["reason"].as_str().unwrap_or("rejected"),
        );
    }
    true
}

fn link_execution(claims: &mut Vec<Value>, loaded: &JsonMap<String, Value>, files: &BTreeMap<String, Vec<u8>>) {
    let (Some(evidence), Some(journal), Some(executable)) = (
        loaded.get("evidence"),
        files.get("journal.jsonl"),
        loaded.get("executable"),
    ) else {
        add(claims, "execution", "not_evaluated", "the journal, evidence, or executable is absent");
        return;
    };
    let Some(contract) = loaded.get("contract") else {
        add(claims, "execution", "not_evaluated", "the journal, evidence, or executable is absent");
        return;
    };
    let Some(certificate) = loaded.get("certificate") else {
        add(claims, "execution", "not_evaluated", "the journal, evidence, or executable is absent");
        return;
    };
    let contract = normalize_contract(contract);
    let certificate = normalize_certificate(certificate);
    let executable = normalize_executable(executable);
    let executable_digest = canonical_sha256_ref(&executable).unwrap_or_default();
    let contract_digest = canonical_sha256_ref(&contract).unwrap_or_default();
    let linked = evidence.get("contract_digest").and_then(Value::as_str) == Some(contract_digest.as_str())
        && evidence.get("policy_digest") == executable.get("policy_digest")
        && evidence.get("executable_digest").and_then(Value::as_str) == Some(executable_digest.as_str())
        && evidence.get("journal_sha256").and_then(Value::as_str) == Some(sha256_hex(journal).as_str())
        && evidence.get("physical_execution_proved") == Some(&json!(false));
    if !linked {
        add(claims, "execution", "rejected", "the evidence does not bind this journal and executable");
        return;
    }
    let journal_text = match std::str::from_utf8(journal) {
        Ok(text) => text,
        Err(_) => {
            add(claims, "execution", "rejected", "journal_unreadable");
            return;
        }
    };
    let record = verify_recorded_execution(&contract, &certificate, &executable, evidence, journal_text);
    let reason = record["reason"].as_str().unwrap_or("rejected");
    if record.get("execution_consistent") == Some(&json!(true)) {
        add(claims, "execution", "established", reason);
    } else {
        add(claims, "execution", "rejected", reason);
    }
}

fn link_session(claims: &mut Vec<Value>, loaded: &JsonMap<String, Value>, files: &BTreeMap<String, Vec<u8>>) {
    let (Some(journal), Some(evidence)) = (files.get("journal.jsonl"), loaded.get("evidence")) else {
        add(claims, "session_identity", "not_evaluated", "the journal or the evidence is absent");
        return;
    };
    let ids = match session_ids(journal) {
        Ok(ids) => ids,
        Err(reason) => {
            add(claims, "session_identity", "rejected", &clip(&reason));
            return;
        }
    };
    let evidence_id = evidence.get("session_id").and_then(Value::as_str);
    if ids.len() != 1 || evidence_id.is_none_or(|session| !ids.contains(session)) {
        add(claims, "session_identity", "rejected", "the journal and the evidence do not share one session");
        return;
    }
    add(claims, "session_identity", "established", "the journal and the evidence name the same session");
}

fn link_observations(claims: &mut Vec<Value>, loaded: &JsonMap<String, Value>) {
    let Some(observations) = loaded.get("observations") else {
        add(claims, "observation_link", "not_evaluated", "no separate observation record was packed");
        return;
    };
    if loaded.get("evidence").and_then(|evidence| evidence.get("observations")) != Some(observations) {
        add(claims, "observation_link", "rejected", "the observation record is not the evidence observation list");
        return;
    }
    add(claims, "observation_link", "established", "the packed observations are the evidence observations");
}

fn link_examiner(claims: &mut Vec<Value>, loaded: &JsonMap<String, Value>, files: &BTreeMap<String, Vec<u8>>) {
    let Some(journal) = files.get("examiner_journal.jsonl") else {
        add(claims, "examiner_record", "not_evaluated", "no examiner journal was packed");
        return;
    };
    let ids = match session_ids(journal) {
        Ok(ids) => ids,
        Err(reason) => {
            add(claims, "examiner_record", "rejected", &clip(&reason));
            return;
        }
    };
    let session = loaded
        .get("evidence")
        .and_then(|evidence| evidence.get("session_id"))
        .and_then(Value::as_str);
    if ids.len() != 1 || session.is_none_or(|value| !ids.contains(value)) {
        add(claims, "examiner_record", "rejected", "the examiner journal is not this execution");
        return;
    }
    add(claims, "examiner_record", "established", "the examiner journal names this session");
}

fn link_session_document(claims: &mut Vec<Value>, loaded: &JsonMap<String, Value>, role: &str, claim: &str, absent: &str) {
    let Some(document) = loaded.get(role) else {
        add(claims, claim, "not_evaluated", absent);
        return;
    };
    let session = document.get("session_id").and_then(Value::as_str);
    let expected = loaded
        .get("evidence")
        .and_then(|evidence| evidence.get("session_id"))
        .and_then(Value::as_str);
    if session.is_none() || session != expected {
        let label = role.replace('_', " ");
        add(claims, claim, "rejected", &format!("the {label} does not name this execution"));
        return;
    }
    let label = role.replace('_', " ");
    add(claims, claim, "established", &format!("the {label} names this session"));
}

fn link_named(
    claims: &mut Vec<Value>,
    loaded: &JsonMap<String, Value>,
    role: &str,
    field: &str,
    other: &str,
    other_field: &str,
    claim: &str,
    absent: &str,
) {
    let Some(document) = loaded.get(role) else {
        add(claims, claim, "not_evaluated", absent);
        return;
    };
    let source = loaded.get(other);
    if !document.is_object() || !source.is_some_and(Value::is_object) {
        add(claims, claim, "rejected", &format!("the {role} record does not name the {other}"));
        return;
    }
    if document.get(field) != source.and_then(|item| item.get(other_field)) {
        add(claims, claim, "rejected", &format!("the {role} record names a different {other_field}"));
        return;
    }
    add(claims, claim, "established", &format!("the {role} record names this {other_field}"));
}

fn carried(claims: &mut Vec<Value>, loaded: &JsonMap<String, Value>, role: &str, claim: &str, absent: &str) {
    let Some(document) = loaded.get(role) else {
        add(claims, claim, "not_evaluated", absent);
        return;
    };
    if document.get("physical_execution_proved") == Some(&json!(true)) || document.get("hardware_root") == Some(&json!(true))
    {
        add(
            claims,
            claim,
            "rejected",
            &format!("a packed {role} file cannot promote itself into physical evidence"),
        );
        return;
    }
    add(
        claims,
        claim,
        "not_evaluated",
        &format!("the packed {role} file was not validated as trusted time or hardware attestation"),
    );
}

fn session_ids(payload: &[u8]) -> Result<BTreeSet<String>, String> {
    let text = std::str::from_utf8(payload).map_err(|_| "malformed JSON".to_string())?;
    let mut found = BTreeSet::new();
    for line in text.split(['\n', '\r']) {
        if line.trim().is_empty() {
            continue;
        }
        let event = parse_json(line)?;
        if let Some(session) = event
            .get("payload")
            .and_then(|body| body.get("session_id"))
            .and_then(Value::as_str)
        {
            found.insert(session.to_string());
        }
    }
    Ok(found)
}

fn normalize_contract(value: &Value) -> Value {
    let mut contract = object(value);
    fill(&mut contract, "variables", json!([]));
    fill(&mut contract, "goal_mode", json!("any"));
    fill(&mut contract, "invariants", json!([]));
    fill(&mut contract, "protected_distinctions", json!([]));
    fill(&mut contract, "protection_stage", json!("terminal"));
    fill(&mut contract, "partial_observability", json!(true));
    fill(&mut contract, "examiner", Value::Null);
    fill(&mut contract, "relapse", json!({"enabled": false, "transitions": {}}));
    fill(&mut contract, "preparation_cost", json!({}));
    fill(&mut contract, "fault_families", json!([]));
    fill(&mut contract, "recovery_requirement", json!("report_only"));
    fill(
        &mut contract,
        "search_limits",
        json!({"max_beliefs": 2000, "max_expansions": 20000, "max_milliseconds": 5000}),
    );
    fill(&mut contract, "notes", json!(""));
    if let Some(states) = contract.get("states").cloned() {
        contract.insert("states".to_string(), map_array(&states, normalize_state));
    }
    if let Some(actions) = contract.get("actions").cloned() {
        contract.insert("actions".to_string(), map_array(&actions, normalize_action));
    }
    if let Some(goals) = contract.get("goals").cloned() {
        contract.insert("goals".to_string(), map_array(&goals, normalize_goal));
    }
    if let Some(invariants) = contract.get("invariants").cloned() {
        contract.insert("invariants".to_string(), map_array(&invariants, normalize_invariant));
    }
    if let Some(variables) = contract.get("variables").cloned() {
        contract.insert("variables".to_string(), map_array(&variables, normalize_variable));
    }
    if let Some(examiner) = contract.get("examiner").cloned().filter(|item| item.is_object()) {
        contract.insert("examiner".to_string(), normalize_examiner(&examiner));
    }
    if let Some(relapse) = contract.get("relapse").cloned() {
        let mut relapse = object(&relapse);
        fill(&mut relapse, "enabled", json!(false));
        fill(&mut relapse, "transitions", json!({}));
        contract.insert("relapse".to_string(), Value::Object(relapse));
    }
    if let Some(limits) = contract.get("search_limits").cloned() {
        let mut limits = object(&limits);
        fill(&mut limits, "max_beliefs", json!(2000));
        fill(&mut limits, "max_expansions", json!(20000));
        fill(&mut limits, "max_milliseconds", json!(5000));
        contract.insert("search_limits".to_string(), Value::Object(limits));
    }
    Value::Object(contract)
}

fn normalize_state(value: &Value) -> Value {
    let mut state = object(value);
    fill(&mut state, "tags", json!([]));
    Value::Object(state)
}

fn normalize_action(value: &Value) -> Value {
    let mut action = object(value);
    fill(&mut action, "idempotent", json!(false));
    fill(&mut action, "safe_to_retry", json!(false));
    fill(&mut action, "cost", json!({}));
    if let Some(transitions) = action.get("transitions").cloned() {
        action.insert("transitions".to_string(), map_array(&transitions, normalize_transition));
    }
    Value::Object(action)
}

fn normalize_transition(value: &Value) -> Value {
    let mut edge = object(value);
    if let Some(outcomes) = edge.get("outcomes").cloned() {
        edge.insert("outcomes".to_string(), map_array(&outcomes, normalize_outcome));
    }
    Value::Object(edge)
}

fn normalize_outcome(value: &Value) -> Value {
    let mut outcome = object(value);
    fill(&mut outcome, "fault", Value::Null);
    fill(&mut outcome, "disables", json!([]));
    fill(&mut outcome, "enables", json!([]));
    Value::Object(outcome)
}

fn normalize_goal(value: &Value) -> Value {
    let mut goal = object(value);
    fill(&mut goal, "states", json!([]));
    fill(&mut goal, "tags", json!([]));
    Value::Object(goal)
}

fn normalize_invariant(value: &Value) -> Value {
    let mut invariant = object(value);
    fill(&mut invariant, "forbidden_states", json!([]));
    fill(&mut invariant, "forbidden_tags", json!([]));
    Value::Object(invariant)
}

fn normalize_variable(value: &Value) -> Value {
    let mut variable = object(value);
    fill(&mut variable, "domain", Value::Null);
    fill(&mut variable, "minimum", Value::Null);
    fill(&mut variable, "maximum", Value::Null);
    Value::Object(variable)
}

fn normalize_examiner(value: &Value) -> Value {
    let mut examiner = object(value);
    fill(&mut examiner, "regions", json!([]));
    fill(&mut examiner, "credentials", json!([]));
    fill(&mut examiner, "post_success_actions", json!([]));
    fill(&mut examiner, "disclosed_channels", json!(["examiner_observation"]));
    Value::Object(examiner)
}

fn normalize_certificate(value: &Value) -> Value {
    let mut certificate = object(value);
    fill(&mut certificate, "policy", Value::Null);
    fill(&mut certificate, "examiner_cases", json!([]));
    fill(&mut certificate, "second_recovery_cases", json!([]));
    fill(&mut certificate, "infeasibility_independently_proved", json!(false));
    if let Some(policy) = certificate.get("policy").cloned().filter(|item| item.is_object()) {
        certificate.insert("policy".to_string(), normalize_policy(&policy));
    }
    if let Some(cases) = certificate.get("examiner_cases").cloned() {
        certificate.insert("examiner_cases".to_string(), map_array(&cases, normalize_case));
    }
    if let Some(cases) = certificate.get("second_recovery_cases").cloned() {
        certificate.insert("second_recovery_cases".to_string(), map_array(&cases, normalize_case));
    }
    if let Some(reserve) = certificate.get("reserve").cloned() {
        let mut reserve = object(&reserve);
        fill(&mut reserve, "examiner_after_second_recovery_worst", Value::Null);
        fill(&mut reserve, "depleted", json!([]));
        certificate.insert("reserve".to_string(), Value::Object(reserve));
    }
    Value::Object(certificate)
}

fn normalize_case(value: &Value) -> Value {
    let mut case = object(value);
    fill(&mut case, "information", json!([]));
    fill(&mut case, "policy", Value::Null);
    fill(&mut case, "remaining_worst", json!({}));
    fill(&mut case, "singleton_feasible", json!(false));
    if let Some(policy) = case.get("policy").cloned().filter(|item| item.is_object()) {
        case.insert("policy".to_string(), normalize_policy(&policy));
    }
    Value::Object(case)
}

fn normalize_policy(value: &Value) -> Value {
    let mut node = object(value);
    fill(&mut node, "terminal", json!(false));
    fill(&mut node, "action", Value::Null);
    fill(&mut node, "controller", Value::Null);
    fill(&mut node, "branches", json!({}));
    if let Some(branches) = node.get("branches").cloned().and_then(|item| item.as_object().cloned()) {
        let mut normalized = JsonMap::new();
        for (key, child) in branches {
            normalized.insert(key, normalize_policy(&child));
        }
        node.insert("branches".to_string(), Value::Object(normalized));
    }
    Value::Object(node)
}

fn normalize_implementation(value: &Value) -> Value {
    let mut implementation = object(value);
    if let Some(bindings) = implementation.get("bindings").cloned() {
        implementation.insert(
            "bindings".to_string(),
            map_array(&bindings, |binding| {
                let mut binding = object(binding);
                fill(&mut binding, "args", json!({}));
                Value::Object(binding)
            }),
        );
    }
    Value::Object(implementation)
}

fn normalize_executable(value: &Value) -> Value {
    let mut executable = object(value);
    fill(&mut executable, "examiner_cases", json!([]));
    fill(&mut executable, "jurisdiction", json!("PLANNING_MODEL"));
    fill(&mut executable, "physical_execution_proved", json!(false));
    if let Some(policy) = executable.get("policy").cloned() {
        executable.insert("policy".to_string(), normalize_policy(&policy));
    }
    if let Some(cases) = executable.get("examiner_cases").cloned() {
        executable.insert("examiner_cases".to_string(), map_array(&cases, normalize_case));
    }
    Value::Object(executable)
}

fn object(value: &Value) -> JsonMap<String, Value> {
    value.as_object().cloned().unwrap_or_default()
}

fn fill(object: &mut JsonMap<String, Value>, key: &str, default: Value) {
    object.entry(key.to_string()).or_insert(default);
}

fn map_array(value: &Value, map: impl Fn(&Value) -> Value) -> Value {
    Value::Array(value.as_array().map(|items| items.iter().map(map).collect()).unwrap_or_default())
}
