//! Signed `.kcpp` manifest checks.
//!
//! A verified signature is not authorization. The supplied trust policy makes
//! that decision, and a failed algorithm is not tried as another algorithm.

use std::collections::BTreeMap;
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

use base64::engine::general_purpose::STANDARD;
use base64::Engine;
use ed25519_dalek::{Signature, Verifier, VerifyingKey};
use serde_json::{json, Value};

use crate::canonical::canonical_json;
use crate::mldsa::verify_mldsa44;
use crate::platform::parse_strict_json;

const SIGNATURE_VERSION: &str = "klein.execution.package.signature.v1";
const PACKED_TRUST: &str = "a trust anchor packed by the producer does not authorize the package";
const UNSIGNED: &str = "the package has no signed manifest";
const NO_POLICY: &str = "no external trust policy was applied";
const NEEDS_SIGNATURE: &str =
    "an external trust policy cannot authorize a package that has no signed manifest";
const POLICY_UNREADABLE: &str = "the external trust policy could not be read";
const POLICY_INVALID: &str = "the external trust policy was not applied";
const PROFILE_MISMATCH: &str =
    "cryptographic profile does not match the signature algorithm; no fallback is applied";
const UNRECOGNIZED: &str = "package signature schema is not recognized";

pub fn apply(
    claims: &mut Vec<Value>,
    files: &BTreeMap<String, Vec<u8>>,
    manifest: &Value,
    trust_policy: Option<&Path>,
) -> bool {
    if files.contains_key("trust_policy.json") {
        let reason = if files.contains_key("signature.json") {
            "a packed trust anchor is not a signature"
        } else {
            UNSIGNED
        };
        push(claims, "signature", "not_evaluated", reason);
        push(claims, "authorization", "rejected", PACKED_TRUST);
        return false;
    }
    let Some(signature_bytes) = files.get("signature.json") else {
        push(claims, "signature", "not_evaluated", UNSIGNED);
        push(
            claims,
            "authorization",
            "not_evaluated",
            if trust_policy.is_none() { NO_POLICY } else { NEEDS_SIGNATURE },
        );
        return false;
    };
    let document = match std::str::from_utf8(signature_bytes).ok().and_then(|text| parse_strict_json(text).ok()) {
        Some(document) if signature_shape(&document) => document,
        _ => {
            push(claims, "signature", "rejected", UNRECOGNIZED);
            push(claims, "authorization", "rejected", UNRECOGNIZED);
            return false;
        }
    };
    let Some(policy) = load_policy(trust_policy, claims) else {
        return false;
    };
    if let Some(reason) = check_signature(&document, manifest, &policy) {
        push(claims, "signature", "rejected", &reason);
        push(claims, "authorization", "rejected", &reason);
        return false;
    }
    push(claims, "signature", "established", "verified");
    let (authorized, reason) = authorize(&policy, &document, claims);
    push(
        claims,
        "authorization",
        if authorized { "established" } else { "rejected" },
        &reason,
    );
    authorized
}

fn load_policy(path: Option<&Path>, claims: &mut Vec<Value>) -> Option<Value> {
    let Some(path) = path else {
        push(claims, "signature", "not_evaluated", NO_POLICY);
        push(claims, "authorization", "not_evaluated", NO_POLICY);
        return None;
    };
    let text = match std::fs::read_to_string(path) {
        Ok(text) => text,
        Err(_) => {
            push(claims, "signature", "not_evaluated", POLICY_UNREADABLE);
            push(claims, "authorization", "not_evaluated", POLICY_UNREADABLE);
            return None;
        }
    };
    match parse_strict_json(&text) {
        Ok(value) if value.is_object() => Some(value),
        _ => {
            push(claims, "signature", "not_evaluated", POLICY_INVALID);
            push(claims, "authorization", "not_evaluated", POLICY_INVALID);
            None
        }
    }
}

fn signature_shape(document: &Value) -> bool {
    document.get("schema_version").and_then(Value::as_str) == Some(SIGNATURE_VERSION)
        && string_field(document, "key_id").is_some()
        && string_field(document, "crypto_profile").is_some()
        && string_field(document, "signature_algorithm").is_some()
        && string_field(document, "signature").is_some()
}

fn check_signature(document: &Value, manifest: &Value, policy: &Value) -> Option<String> {
    let algorithm = string_field(document, "signature_algorithm")?;
    if algorithm == "none" {
        return Some("unsigned or unlabeled signature is rejected".to_string());
    }
    let allowed = policy.get("allowed_algorithms").and_then(Value::as_array);
    let permitted = allowed.is_some_and(|items| items.iter().any(|item| item.as_str() == Some(algorithm.as_str())));
    if !permitted {
        return Some(format!(
            "algorithm {algorithm} is not authorized by the external policy; no fallback is applied"
        ));
    }
    let expected = match algorithm.as_str() {
        "Ed25519" => "klein.crypto.profile.ed25519.v1",
        "ML-DSA-44" => "klein.crypto.profile.mldsa44.v1",
        _ => return Some(PROFILE_MISMATCH.to_string()),
    };
    if string_field(document, "crypto_profile").as_deref() != Some(expected) {
        return Some(PROFILE_MISMATCH.to_string());
    }
    let key_id = string_field(document, "key_id")?;
    let public_key = policy
        .get("trusted_keys")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .find(|item| item.get("key_id").and_then(Value::as_str) == Some(key_id.as_str()))
        .and_then(|item| item.get("public_key").and_then(Value::as_str));
    let Some(public_key) = public_key else {
        return Some("signing key is not in the external trust policy".to_string());
    };
    if verify_math(expected, public_key, &string_field(document, "signature")?, manifest) {
        None
    } else {
        Some("signature did not verify".to_string())
    }
}

fn verify_math(profile: &str, public_key: &str, signature: &str, manifest: &Value) -> bool {
    let Ok(message) = canonical_json(manifest) else {
        return false;
    };
    let Ok(public_key) = STANDARD.decode(public_key) else {
        return false;
    };
    let Ok(signature) = STANDARD.decode(signature) else {
        return false;
    };
    if profile == "klein.crypto.profile.ed25519.v1" {
        if public_key.len() != 32 || signature.len() != 64 {
            return false;
        }
        let mut key_bytes = [0_u8; 32];
        key_bytes.copy_from_slice(&public_key);
        let Ok(key) = VerifyingKey::from_bytes(&key_bytes) else {
            return false;
        };
        let Ok(signature) = Signature::from_slice(&signature) else {
            return false;
        };
        return key.verify(message.as_bytes(), &signature).is_ok();
    }
    verify_mldsa44(&public_key, &signature, message.as_bytes()).unwrap_or(false)
}

fn authorize(policy: &Value, signature: &Value, claims: &[Value]) -> (bool, String) {
    if policy.get("producer_supplied") == Some(&json!(true))
        || policy.get("independent_authority") != Some(&json!(true))
    {
        return (false, "producer_key_not_independent".to_string());
    }
    let key_id = string_field(signature, "key_id").unwrap_or_default();
    if revoked(policy, &key_id) {
        return (false, "key_revoked".to_string());
    }
    if let Some(reason) = lifecycle(policy, &key_id) {
        return (false, reason);
    }
    let Some(required) = policy.get("required_stages").and_then(Value::as_array) else {
        return (false, "required_stages_missing".to_string());
    };
    if required.is_empty() {
        return (false, "required_stages_missing".to_string());
    }
    for stage in required {
        let Some(name) = stage.as_str() else {
            return (false, "required_stage_failed".to_string());
        };
        let passed = claims.iter().any(|claim| {
            claim["name"].as_str() == Some(name) && claim["verdict"].as_str() == Some("established")
        });
        if !passed {
            return (false, "required_stage_failed".to_string());
        }
    }
    (true, "authorized".to_string())
}

fn revoked(policy: &Value, key_id: &str) -> bool {
    policy
        .get("revoked_keys")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .any(|item| {
            item.as_str() == Some(key_id) || item.get("key_id").and_then(Value::as_str) == Some(key_id)
        })
}

fn lifecycle(policy: &Value, key_id: &str) -> Option<String> {
    let item = policy
        .get("trusted_keys")
        .and_then(Value::as_array)?
        .iter()
        .find(|item| item.get("key_id").and_then(Value::as_str) == Some(key_id))?;
    let status = item.get("status").and_then(Value::as_str).unwrap_or("active");
    match status {
        "active" => {}
        "revoked" => return Some("key_revoked".to_string()),
        "retired" => return Some("key_retired".to_string()),
        _ => return Some("key_status_rejected".to_string()),
    }
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map(|duration| duration.as_secs() as i64).unwrap_or(0);
    if let Some(not_before) = item.get("not_before").and_then(Value::as_str).and_then(unix_utc) {
        if now < not_before {
            return Some("key_not_yet_valid".to_string());
        }
    }
    if let Some(not_after) = item.get("not_after").and_then(Value::as_str).and_then(unix_utc) {
        if now > not_after {
            return Some("key_expired".to_string());
        }
    }
    None
}

fn unix_utc(value: &str) -> Option<i64> {
    let (body, offset) = if let Some(body) = value.strip_suffix('Z') {
        (body, 0_i64)
    } else if let Some(body) = value.strip_suffix("+00:00") {
        (body, 0_i64)
    } else {
        return None;
    };
    let body = body.split('.').next()?;
    let (date, time) = body.split_once('T')?;
    let mut dates = date.split('-');
    let year: i32 = dates.next()?.parse().ok()?;
    let month: u32 = dates.next()?.parse().ok()?;
    let day: u32 = dates.next()?.parse().ok()?;
    if dates.next().is_some() || !(1..=12).contains(&month) || !(1..=31).contains(&day) {
        return None;
    }
    let mut times = time.split(':');
    let hour: u32 = times.next()?.parse().ok()?;
    let minute: u32 = times.next()?.parse().ok()?;
    let second: u32 = times.next()?.parse().ok()?;
    if times.next().is_some() || hour > 23 || minute > 59 || second > 60 {
        return None;
    }
    let year = i64::from(if month <= 2 { year - 1 } else { year });
    let era = if year >= 0 { year } else { year - 399 } / 400;
    let year_of_era = (year - era * 400) as u64;
    let month_prime = if month > 2 { month - 3 } else { month + 9 };
    let day_of_year = (153 * month_prime + 2) / 5 + day - 1;
    let day_of_era = year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + u64::from(day_of_year);
    let days = era * 146097 + day_of_era as i64 - 719468;
    Some(days * 86400 + i64::from(hour) * 3600 + i64::from(minute) * 60 + i64::from(second) - offset)
}

fn string_field(value: &Value, field: &str) -> Option<String> {
    value.get(field).and_then(Value::as_str).filter(|text| !text.is_empty()).map(str::to_string)
}

fn push(claims: &mut Vec<Value>, name: &str, verdict: &str, reason: &str) {
    claims.push(json!({"name": name, "verdict": verdict, "reason": reason}));
}
