//! Independent checks for platform artifacts.
//!
//! These functions do not call the Python package. A caller compares the JSON
//! verdict with the Python implementation on the same fixture.

use std::collections::{BTreeMap, BTreeSet};

use serde_json::{json, Map, Value};

use crate::canonical::canonical_sha256_ref;

const REALIZATIONS: &[&str] = &["none", "simulated", "emulated", "hardware_unvalidated"];

pub fn verify_platform_fixture(fixture: &Value) -> Value {
    let task = fixture.get("task").and_then(Value::as_str).unwrap_or("");
    match task {
        "information" => information(fixture),
        "authorization" => authorization(fixture),
        "recovery" => recovery(fixture),
        "binding" => binding(fixture),
        "journal" => journal(fixture),
        "unsupported" => json!({
            "status": "unsupported",
            "feature": fixture.get("feature").cloned().unwrap_or(Value::Null),
        }),
        _ => json!({"status": "unsupported", "feature": task}),
    }
}

fn information(fixture: &Value) -> Value {
    let contract = &fixture["contract"];
    let policy = fixture.get("policy").filter(|value| !value.is_null());
    let worlds = string_set(fixture.get("worlds"));
    let traced = policy_terminals(contract, policy, &worlds, &[]);
    let groups = group_histories(contract, &traced);
    let relapsed = relapsed_sets(contract, fixture.get("cases").unwrap_or(&Value::Null));
    json!({
        "groups": groups,
        "protection_holds": protection_holds(contract, &traced, &groups),
        "relapsed": relapsed,
    })
}

fn authorization(fixture: &Value) -> Value {
    let policy = &fixture["policy"];
    let signature = &fixture["signature"];
    let stages = fixture.get("stages").and_then(Value::as_object);
    let now = fixture.get("now").and_then(Value::as_str).unwrap_or("");
    let (authorized, reason) = authorize(policy, signature, stages, now);
    json!({"authorized": authorized, "authorization": reason})
}

fn recovery(fixture: &Value) -> Value {
    let budget = int_map(fixture.get("budget"));
    let predicted = int_map(fixture.get("predicted"));
    let consumed = int_map(fixture.get("consumed"));
    let mut names = BTreeSet::new();
    names.extend(budget.keys().cloned());
    names.extend(predicted.keys().cloned());
    names.extend(consumed.keys().cloned());
    let remaining: Map<String, Value> = names
        .iter()
        .map(|name| {
            let left =
                budget.get(name).copied().unwrap_or(0) - consumed.get(name).copied().unwrap_or(0);
            (name.clone(), json!(left))
        })
        .collect();
    let mut depleted: Vec<&String> = consumed
        .iter()
        .filter(|(name, amount)| {
            **amount >= budget.get(*name).copied().unwrap_or(0)
                && budget.get(*name).copied().unwrap_or(0) > 0
        })
        .map(|(name, _)| name)
        .collect();
    depleted.sort();
    json!({
        "remaining": Value::Object(remaining),
        "depleted": depleted,
        "predicted_matches_consumed": predicted == consumed,
    })
}

fn binding(fixture: &Value) -> Value {
    match check_binding(
        &fixture["contract"],
        &fixture["certificate"],
        &fixture["executable"],
        &fixture["implementation"],
    ) {
        Ok(()) => json!({"ok": true, "reason": "bound"}),
        Err(reason) => json!({"ok": false, "reason": reason}),
    }
}

pub fn verify_recorded_execution(
    contract: &Value,
    certificate: &Value,
    executable: &Value,
    evidence: &Value,
    journal_text: &str,
) -> Value {
    journal(&json!({
        "contract": contract,
        "certificate": certificate,
        "executable": executable,
        "evidence": evidence,
        "journal": journal_text,
    }))
}

pub fn verify_binding_documents(
    contract: &Value,
    certificate: &Value,
    executable: &Value,
    implementation: &Value,
) -> Value {
    binding(&json!({
        "contract": contract,
        "certificate": certificate,
        "executable": executable,
        "implementation": implementation,
    }))
}

fn journal(fixture: &Value) -> Value {
    let evidence = &fixture["evidence"];
    let validation = evidence
        .get("physical_validation")
        .and_then(Value::as_str)
        .filter(|value| *value == "not_applicable" || *value == "outstanding")
        .unwrap_or("unspecified");
    let text = fixture.get("journal").and_then(Value::as_str).unwrap_or("");
    let events = match parse_journal(text) {
        Ok(events) => events,
        Err(_) => {
            return json!({
                "evidence_integrity": "fail",
                "execution_consistent": false,
                "contract_satisfied": false,
                "recovery_satisfied": "not_executed",
                "physical_validation": validation,
                "physical_execution_proved": false,
                "reason": "journal_unreadable",
            });
        }
    };
    match reconstruct(
        &fixture["contract"],
        &fixture["certificate"],
        &fixture["executable"],
        evidence,
        &events,
    ) {
        Ok(mut verdict) => {
            verdict["evidence_integrity"] = json!("pass");
            verdict["physical_execution_proved"] = json!(false);
            verdict
        }
        Err(reason) => json!({
            "evidence_integrity": "pass",
            "execution_consistent": false,
            "contract_satisfied": false,
            "recovery_satisfied": "not_executed",
            "physical_validation": validation,
            "physical_execution_proved": false,
            "reason": reason,
        }),
    }
}

fn authorize(
    policy: &Value,
    signature: &Value,
    stages: Option<&Map<String, Value>>,
    now: &str,
) -> (bool, &'static str) {
    if policy.get("producer_supplied") == Some(&json!(true))
        || policy.get("independent_authority") != Some(&json!(true))
    {
        return (false, "producer_key_not_independent");
    }
    let key_id = signature
        .get("key_id")
        .and_then(Value::as_str)
        .unwrap_or("");
    if revoked(policy, key_id) {
        return (false, "key_revoked");
    }
    if let Some(reason) = lifecycle(policy, key_id, now) {
        return (false, reason);
    }
    let Some(required) = policy.get("required_stages").and_then(Value::as_array) else {
        return (false, "required_stages_missing");
    };
    if required.is_empty() {
        return (false, "required_stages_missing");
    }
    for stage in required {
        let name = stage.as_str().unwrap_or("");
        let passed = stages
            .and_then(|items| items.get(name))
            .and_then(Value::as_str)
            == Some("pass");
        if !passed {
            return (false, "required_stage_failed");
        }
    }
    (true, "authorized")
}

fn revoked(policy: &Value, key_id: &str) -> bool {
    policy
        .get("revoked_keys")
        .and_then(Value::as_array)
        .is_some_and(|items| {
            items.iter().any(|item| {
                item.as_str() == Some(key_id)
                    || item.get("key_id").and_then(Value::as_str) == Some(key_id)
            })
        })
}

fn lifecycle(policy: &Value, key_id: &str, now: &str) -> Option<&'static str> {
    let now = parse_unix(now)?;
    let keys = policy.get("trusted_keys")?.as_array()?;
    for item in keys {
        if item.get("key_id").and_then(Value::as_str) != Some(key_id) {
            continue;
        }
        if let Some(start) = item
            .get("not_before")
            .and_then(Value::as_str)
            .and_then(parse_unix)
        {
            if now < start {
                return Some("key_not_yet_valid");
            }
        }
        if let Some(end) = item
            .get("not_after")
            .and_then(Value::as_str)
            .and_then(parse_unix)
        {
            if now > end {
                return Some("key_expired");
            }
        }
    }
    None
}

fn parse_unix(value: &str) -> Option<i64> {
    let text = value.trim().trim_end_matches('Z');
    let text = text.split('+').next()?;
    let mut parts = text.split(['T', '-', ':', '.']);
    let year = parts.next()?.parse::<i64>().ok()?;
    let month = parts.next()?.parse::<i64>().ok()?;
    let day = parts.next()?.parse::<i64>().ok()?;
    let hour = parts.next()?.parse::<i64>().ok()?;
    let minute = parts.next()?.parse::<i64>().ok()?;
    let second = parts.next()?.parse::<i64>().ok()?;
    Some(civil_unix(year, month, day, hour, minute, second))
}

fn civil_unix(year: i64, month: i64, day: i64, hour: i64, minute: i64, second: i64) -> i64 {
    let year = if month <= 2 { year - 1 } else { year };
    let era = if year >= 0 { year } else { year - 399 } / 400;
    let year_of_era = year - era * 400;
    let month_prime = if month > 2 { month - 3 } else { month + 9 };
    let day_of_year = (153 * month_prime + 2) / 5 + day - 1;
    let day_of_era = year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
    let days = era * 146097 + day_of_era - 719468;
    days * 86400 + hour * 3600 + minute * 60 + second
}

fn check_binding(
    contract: &Value,
    certificate: &Value,
    executable: &Value,
    implementation: &Value,
) -> Result<(), String> {
    let contract_digest = canonical_sha256_ref(contract).map_err(|error| error.to_string())?;
    if certificate.get("contract_digest") != Some(&Value::String(contract_digest.clone()))
        || executable.get("contract_digest") != Some(&Value::String(contract_digest))
    {
        return Err("contract_digest_mismatch".to_string());
    }
    if certificate.get("policy").is_none() || certificate.get("policy").is_some_and(Value::is_null)
    {
        return Err("missing_policy".to_string());
    }
    let certificate_digest =
        canonical_sha256_ref(certificate).map_err(|error| error.to_string())?;
    if executable.get("certificate_digest") != Some(&Value::String(certificate_digest)) {
        return Err("certificate_digest_mismatch".to_string());
    }
    let policy_digest =
        canonical_sha256_ref(&certificate["policy"]).map_err(|error| error.to_string())?;
    if executable.get("policy_digest") != Some(&Value::String(policy_digest)) {
        return Err("policy_digest_mismatch".to_string());
    }
    if executable.get("policy") != certificate.get("policy") {
        return Err("policy_mismatch".to_string());
    }
    if executable.get("examiner_cases") != certificate.get("examiner_cases") {
        return Err("examiner_case_mismatch".to_string());
    }
    let implementation_digest =
        canonical_sha256_ref(implementation).map_err(|error| error.to_string())?;
    if executable.get("implementation_digest") != Some(&Value::String(implementation_digest)) {
        return Err("implementation_digest_mismatch".to_string());
    }
    if implementation.get("profile") != contract.get("profile")
        || executable.get("profile") != contract.get("profile")
    {
        return Err("profile_mismatch".to_string());
    }
    if executable.get("backend_id") != implementation.get("backend_id") {
        return Err("backend_mismatch".to_string());
    }
    let realization = implementation
        .get("physical_realization")
        .and_then(Value::as_str)
        .unwrap_or("");
    if !REALIZATIONS.contains(&realization)
        || executable.get("physical_realization") != implementation.get("physical_realization")
    {
        return Err("realization_mismatch".to_string());
    }
    if physical_claim(
        executable
            .get("physical_realization")
            .and_then(Value::as_str)
            .unwrap_or(""),
        executable
            .get("physical_validation")
            .and_then(Value::as_str)
            .unwrap_or(""),
    ) || executable.get("physical_execution_proved") != Some(&json!(false))
    {
        return Err("physical_claim".to_string());
    }
    let expected = expected_steps(contract, certificate, implementation)?;
    if executable.get("steps") != Some(&Value::Array(expected)) {
        return Err("step_mismatch".to_string());
    }
    Ok(())
}

fn physical_claim(realization: &str, validation: &str) -> bool {
    if !REALIZATIONS.contains(&realization) {
        return true;
    }
    if realization == "hardware_unvalidated" {
        return validation != "outstanding";
    }
    validation != "not_applicable"
}

fn expected_steps(
    contract: &Value,
    certificate: &Value,
    implementation: &Value,
) -> Result<Vec<Value>, String> {
    let mut bindings = BTreeMap::new();
    for binding in implementation
        .get("bindings")
        .and_then(Value::as_array)
        .ok_or("missing_binding")?
    {
        let action = binding.get("action").and_then(Value::as_str).unwrap_or("");
        if bindings.insert(action.to_string(), binding).is_some() {
            return Err("duplicate_binding".to_string());
        }
    }
    let mut steps = Vec::new();
    walk(contract, &certificate["policy"], &bindings, &mut steps)?;
    for case in certificate
        .get("examiner_cases")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        if let Some(policy) = case.get("policy").filter(|value| !value.is_null()) {
            walk(contract, policy, &bindings, &mut steps)?;
        }
    }
    for case in certificate
        .get("second_recovery_cases")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        if let Some(policy) = case.get("policy").filter(|value| !value.is_null()) {
            walk(contract, policy, &bindings, &mut steps)?;
        }
    }
    Ok(steps)
}

fn walk(
    contract: &Value,
    node: &Value,
    bindings: &BTreeMap<String, &Value>,
    steps: &mut Vec<Value>,
) -> Result<(), String> {
    if node.get("terminal") == Some(&json!(true))
        || node.get("action").is_none()
        || node.get("action").is_some_and(Value::is_null)
    {
        return Ok(());
    }
    let action_name = node
        .get("action")
        .and_then(Value::as_str)
        .ok_or("unknown_action")?;
    let action = action_named(contract, action_name).ok_or("unknown_action")?;
    if node.get("controller") != action.get("controller") {
        return Err("controller_mismatch".to_string());
    }
    if action.get("controller").and_then(Value::as_str) == Some("examiner") {
        let allowed = contract
            .get("examiner")
            .and_then(|examiner| examiner.get("actions"))
            .and_then(Value::as_array);
        let named = allowed.is_some_and(|actions| {
            actions
                .iter()
                .any(|item| item.as_str() == Some(action_name))
        });
        if !named {
            return Err("examiner_interface".to_string());
        }
    }
    let Some(binding) = bindings.get(action_name) else {
        return Err("missing_binding".to_string());
    };
    let mut observations: Vec<String> = node
        .get("branches")
        .and_then(Value::as_object)
        .map(|branches| branches.keys().cloned().collect())
        .unwrap_or_default();
    observations.sort();
    steps.push(json!({
        "belief": node.get("belief").cloned().unwrap_or(json!([])),
        "action": action_name,
        "controller": node.get("controller").cloned().unwrap_or(Value::Null),
        "operation": binding.get("operation").cloned().unwrap_or(Value::Null),
        "args": binding.get("args").cloned().unwrap_or_else(|| json!({})),
        "idempotent": action.get("idempotent").cloned().unwrap_or(json!(false)),
        "safe_to_retry": action.get("safe_to_retry").cloned().unwrap_or(json!(false)),
        "observations": observations.clone(),
    }));
    for observation in observations {
        if let Some(child) = node
            .get("branches")
            .and_then(|branches| branches.get(&observation))
        {
            walk(contract, child, bindings, steps)?;
        }
    }
    Ok(())
}

pub(crate) fn policy_terminals<'a>(
    contract: &Value,
    policy: Option<&'a Value>,
    worlds: &BTreeSet<String>,
    trace: &[String],
) -> Vec<(BTreeSet<String>, Vec<String>)> {
    let terminal = policy.is_none_or(|node| {
        node.get("terminal") == Some(&json!(true))
            || node.get("action").is_none()
            || node.get("action").is_some_and(Value::is_null)
    });
    if terminal {
        return vec![(worlds.clone(), trace.to_vec())];
    }
    let node = policy.unwrap();
    let action = node.get("action").and_then(Value::as_str).unwrap_or("");
    let Some(branches) = apply_action(contract, worlds, action) else {
        return Vec::new();
    };
    let mut found = Vec::new();
    let mut next_trace = trace.to_vec();
    next_trace.push(action.to_string());
    for (observation, group) in branches {
        let Some(child) = node.get("branches").and_then(|item| item.get(&observation)) else {
            continue;
        };
        found.extend(policy_terminals(contract, Some(child), &group, &next_trace));
    }
    found
}

pub(crate) fn group_histories(contract: &Value, traced: &[(BTreeSet<String>, Vec<String>)]) -> Vec<Value> {
    let mut buckets: BTreeMap<Vec<String>, BTreeSet<String>> = BTreeMap::new();
    let mut observations: BTreeMap<Vec<String>, String> = BTreeMap::new();
    for (worlds, trace) in traced {
        for world in worlds {
            let state = world.split('|').next().unwrap_or("");
            let key = information_label(contract, state, trace);
            observations.insert(key.clone(), examiner_observation(contract, state));
            buckets.entry(key).or_default().insert(world.clone());
        }
    }
    buckets
        .into_iter()
        .map(|(key, worlds)| {
            json!({
                "observation": observations.get(&key).cloned().unwrap_or_default(),
                "information": key,
                "worlds": worlds.into_iter().collect::<Vec<_>>(),
            })
        })
        .collect()
}

pub(crate) fn protection_holds(
    contract: &Value,
    traced: &[(BTreeSet<String>, Vec<String>)],
    groups: &[Value],
) -> bool {
    let pairs = contract
        .get("protected_distinctions")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    if pairs.is_empty() {
        return true;
    }
    let stage = contract
        .get("protection_stage")
        .and_then(Value::as_str)
        .unwrap_or("terminal");
    let grouped = if stage == "corrected" {
        groups
            .iter()
            .map(|group| string_set(group.get("worlds")))
            .collect::<Vec<_>>()
    } else {
        traced.iter().map(|(worlds, _)| worlds.clone()).collect()
    };
    for group in grouped {
        let present: BTreeSet<&str> = group
            .iter()
            .map(|world| world.split('|').next().unwrap_or(""))
            .collect();
        for pair in &pairs {
            let Some(items) = pair.as_array() else {
                continue;
            };
            if items.len() != 2 {
                continue;
            }
            let left = items[0].as_str().unwrap_or("");
            let right = items[1].as_str().unwrap_or("");
            if !present.contains(left) || !present.contains(right) {
                continue;
            }
            let confused = stage != "terminal"
                || examiner_or_controller(contract, left)
                    == examiner_or_controller(contract, right);
            if confused {
                return false;
            }
        }
    }
    true
}

pub(crate) fn relapsed_sets(contract: &Value, cases: &Value) -> Vec<Value> {
    let examiner = contract.get("examiner");
    let relapse = contract.get("relapse");
    if examiner.is_none() || relapse.and_then(|item| item.get("enabled")) != Some(&json!(true)) {
        return Vec::new();
    }
    let mut buckets: BTreeMap<Vec<String>, BTreeSet<String>> = BTreeMap::new();
    let mut observations: BTreeMap<Vec<String>, String> = BTreeMap::new();
    for case in cases.as_array().into_iter().flatten() {
        let Some(policy) = case.get("policy").filter(|value| !value.is_null()) else {
            continue;
        };
        let worlds = string_set(case.get("terminal_belief"));
        let information = case
            .get("information")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        for (terminal, trace) in policy_terminals(contract, Some(policy), &worlds, &[]) {
            let rendered = if trace.is_empty() {
                "-".to_string()
            } else {
                trace.join("/")
            };
            for world in terminal {
                let state = world.split('|').next().unwrap_or("");
                let next = relapse
                    .and_then(|item| item.get("transitions"))
                    .and_then(|item| item.get(state))
                    .and_then(Value::as_str)
                    .unwrap_or(state);
                let observation = examiner_observation(contract, next);
                let mut key: Vec<String> = information
                    .iter()
                    .filter_map(|item| item.as_str().map(str::to_string))
                    .collect();
                key.push(format!("examiner_action_trace:{rendered}"));
                key.push(format!("relapsed:{observation}"));
                observations.insert(key.clone(), observation);
                let disabled = world.split('|').nth(1).unwrap_or("");
                buckets
                    .entry(key)
                    .or_default()
                    .insert(format!("{next}|{disabled}"));
            }
        }
    }
    buckets
        .into_iter()
        .map(|(key, worlds)| {
            json!({
                "observation": observations.get(&key).cloned().unwrap_or_default(),
                "information": key,
                "worlds": worlds.into_iter().collect::<Vec<_>>(),
            })
        })
        .collect()
}

fn information_label(contract: &Value, state: &str, trace: &[String]) -> Vec<String> {
    let mut labels = Vec::new();
    for channel in disclosed_channels(contract) {
        match channel.as_str() {
            "examiner_observation" => labels.push(format!(
                "examiner_observation:{}",
                examiner_observation(contract, state)
            )),
            "controller_observation" => labels.push(format!(
                "controller_observation:{}",
                state_field(contract, state, "controller_observation")
            )),
            "action_trace" => labels.push(format!(
                "action_trace:{}",
                if trace.is_empty() {
                    "-".to_string()
                } else {
                    trace.join("/")
                }
            )),
            _ => {}
        }
    }
    labels
}

fn disclosed_channels(contract: &Value) -> Vec<String> {
    let mut channels = vec!["examiner_observation".to_string()];
    if let Some(extra) = contract
        .get("examiner")
        .and_then(|examiner| examiner.get("disclosed_channels"))
        .and_then(Value::as_array)
    {
        for channel in extra {
            if channel.as_str() == Some("examiner_observation") {
                continue;
            }
            if let Some(name) = channel.as_str() {
                channels.push(name.to_string());
            }
        }
    }
    channels
}

pub(crate) fn apply_action(
    contract: &Value,
    worlds: &BTreeSet<String>,
    action_name: &str,
) -> Option<BTreeMap<String, BTreeSet<String>>> {
    let action = action_named(contract, action_name)?;
    if worlds.is_empty() {
        return None;
    }
    let examiner = action.get("controller").and_then(Value::as_str) == Some("examiner");
    let order = resource_order(contract, examiner);
    let cost = action.get("cost").and_then(Value::as_object);
    if let Some(cost) = cost {
        if cost.keys().any(|name| !order.contains(name)) {
            return None;
        }
    }
    let forbidden = forbidden(contract);
    let mut grouped: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    for world in worlds {
        let state = world.split('|').next().unwrap_or("");
        let disabled = disabled_set(world);
        if disabled.contains(action_name) {
            return None;
        }
        let edges: Vec<&Value> = action
            .get("transitions")
            .and_then(Value::as_array)?
            .iter()
            .filter(|edge| edge.get("source").and_then(Value::as_str) == Some(state))
            .collect();
        if edges.len() != 1 {
            return None;
        }
        for outcome in edges[0].get("outcomes").and_then(Value::as_array)? {
            let to = outcome.get("to").and_then(Value::as_str)?;
            if forbidden.contains(to) {
                return None;
            }
            let mut changed = disabled.clone();
            if let Some(items) = outcome.get("disables").and_then(Value::as_array) {
                changed.extend(
                    items
                        .iter()
                        .filter_map(|item| item.as_str().map(str::to_string)),
                );
            }
            if let Some(items) = outcome.get("enables").and_then(Value::as_array) {
                for item in items.iter().filter_map(|item| item.as_str()) {
                    changed.remove(item);
                }
            }
            let observation = outcome
                .get("observation")
                .and_then(Value::as_str)?
                .to_string();
            grouped
                .entry(observation)
                .or_default()
                .insert(world_key(to, &changed));
        }
    }
    if grouped.is_empty() {
        None
    } else {
        Some(grouped)
    }
}

fn resource_order(contract: &Value, examiner: bool) -> BTreeSet<String> {
    let source = if examiner {
        contract.get("examiner").and_then(|item| item.get("budget"))
    } else {
        contract.get("budget")
    };
    source
        .and_then(Value::as_object)
        .map(|item| item.keys().cloned().collect())
        .unwrap_or_default()
}

fn forbidden(contract: &Value) -> BTreeSet<String> {
    let mut blocked = BTreeSet::new();
    let mut tags = BTreeSet::new();
    for invariant in contract
        .get("invariants")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        for state in invariant
            .get("forbidden_states")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
        {
            if let Some(name) = state.as_str() {
                blocked.insert(name.to_string());
            }
        }
        for tag in invariant
            .get("forbidden_tags")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
        {
            if let Some(name) = tag.as_str() {
                tags.insert(name.to_string());
            }
        }
    }
    for state in contract
        .get("states")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        let id = state.get("id").and_then(Value::as_str).unwrap_or("");
        let state_tags = state.get("tags").and_then(Value::as_array);
        if state_tags.is_some_and(|items| {
            items
                .iter()
                .any(|tag| tags.contains(tag.as_str().unwrap_or("")))
        }) {
            blocked.insert(id.to_string());
        }
    }
    blocked
}

fn parse_journal(text: &str) -> Result<Vec<Value>, ()> {
    let mut events = Vec::new();
    for line in text.lines() {
        if line.trim().is_empty() {
            continue;
        }
        let value = parse_strict_json(line).map_err(|_| ())?;
        if !value.get("kind").is_some_and(Value::is_string)
            || !value.get("payload").is_some_and(Value::is_object)
        {
            return Err(());
        }
        events.push(value);
    }
    Ok(events)
}

fn reconstruct(
    contract: &Value,
    certificate: &Value,
    executable: &Value,
    evidence: &Value,
    events: &[Value],
) -> Result<Value, String> {
    if evidence.get("physical_execution_proved") != Some(&json!(false)) {
        return Err("physical_claim".to_string());
    }
    let mut cursor = 0;
    let mut state = "disconnected".to_string();
    let mut node = &executable["policy"];
    let mut consumed: BTreeMap<String, i64> = BTreeMap::new();
    let mut observations = Vec::new();
    let mut acks = Vec::new();
    let mut divergence = false;
    let mut recovery_steps = 0;
    let mut seen = BTreeSet::new();
    let saw_hello;
    let armed;

    let hello = take(events, &mut cursor, "hello")?;
    if hello.get("selected_protocol").and_then(Value::as_str) != Some("kcp.wire.v1")
        || hello.get("backend_id") != executable.get("backend_id")
    {
        return Err("session_negotiation".to_string());
    }
    saw_hello = true;
    state = state_after(&state, &take(events, &mut cursor, "state")?)?;
    if next_state(events, cursor) == Some("faulted") {
        state = state_after(&state, &take(events, &mut cursor, "state")?)?;
        return finish(
            evidence,
            &state,
            node,
            &observations,
            &acks,
            &consumed,
            divergence,
            certificate,
            false,
            executable,
            0,
        );
    }
    let validated = take(events, &mut cursor, "validated")?;
    let capabilities = validated
        .get("capabilities")
        .filter(|value| value.is_object())
        .ok_or("capabilities_missing")?;
    if capabilities.get("profile") != executable.get("profile")
        || capabilities.get("backend_id") != executable.get("backend_id")
    {
        return Err("backend_identity".to_string());
    }
    if capabilities.get("protocol").and_then(Value::as_str) != Some("kcp.wire.v1") {
        return Err("session_negotiation".to_string());
    }
    if capabilities.get("energizes_high_voltage") == Some(&json!(true)) {
        return Err("high_voltage_refused".to_string());
    }
    let declared = capabilities
        .get("operations")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let required_ops: Vec<&str> = executable
        .get("steps")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(|step| step.get("operation").and_then(Value::as_str))
        .collect();
    if required_ops
        .iter()
        .any(|operation| !declared.iter().any(|item| item.as_str() == Some(operation)))
    {
        return Err("unsupported_action".to_string());
    }
    state = state_after(&state, &take(events, &mut cursor, "state")?)?;
    let arming = take(events, &mut cursor, "armed")?;
    if arming.get("operator_ack") != Some(&json!(true)) {
        return Err("operator_arming".to_string());
    }
    if executable
        .get("physical_realization")
        .and_then(Value::as_str)
        == Some("hardware_unvalidated")
        && arming.get("interlock_closed") != Some(&json!(true))
    {
        return Err("operator_arming".to_string());
    }
    armed = true;
    state = state_after(&state, &take(events, &mut cursor, "state")?)?;
    state = state_after(&state, &take(events, &mut cursor, "state")?)?;
    if state != "running" {
        return Err("lifecycle".to_string());
    }
    while node.get("terminal") != Some(&json!(true)) {
        if cursor < events.len()
            && matches!(
                events[cursor].get("kind").and_then(Value::as_str),
                Some("completed" | "state")
            )
        {
            break;
        }
        let Some(step) = matching_step(executable, node) else {
            return Err("unsupported_action".to_string());
        };
        if node.get("action").is_none() || node.get("action").is_some_and(Value::is_null) {
            return Err("unsupported_action".to_string());
        }
        let submit = take(events, &mut cursor, "submit")?;
        let args_action = submit.get("args").and_then(|args| args.get("action"));
        if submit.get("operation") != step.get("operation") || args_action != step.get("action") {
            return Err("unsupported_action".to_string());
        }
        let exec_id = submit
            .get("exec_id")
            .and_then(Value::as_str)
            .ok_or("correlation")?;
        if !seen.insert(exec_id.to_string())
            || submit.get("corr") != Some(&json!(seen.len() as i64))
        {
            return Err("correlation".to_string());
        }
        if cursor < events.len()
            && events[cursor].get("kind").and_then(Value::as_str)
                == Some("ack_missing_or_uncertain")
        {
            let missing = take(events, &mut cursor, "ack_missing_or_uncertain")?;
            if missing.get("exec_id").and_then(Value::as_str) != Some(exec_id) {
                return Err("correlation".to_string());
            }
            state = state_after(&state, &take(events, &mut cursor, "state")?)?;
            break;
        }
        let ack = take(events, &mut cursor, "ack")?;
        if ack.get("exec_id").and_then(Value::as_str) != Some(exec_id)
            || ack.get("corr") != submit.get("corr")
        {
            return Err("correlation".to_string());
        }
        acks.push(ack.clone());
        if ack.get("status").and_then(Value::as_str) != Some("applied") {
            state = state_after(&state, &take(events, &mut cursor, "state")?)?;
            break;
        }
        let action_name = step
            .get("action")
            .and_then(Value::as_str)
            .ok_or("unsupported_action")?;
        let action = action_named(contract, action_name).ok_or("unsupported_action")?;
        if let Some(cost) = action.get("cost").and_then(Value::as_object) {
            for (name, amount) in cost {
                let value = amount.as_i64().unwrap_or(0);
                *consumed.entry(name.clone()).or_insert(0) += value;
            }
        }
        if step.get("controller").and_then(Value::as_str) == Some("examiner") {
            recovery_steps += 1;
        }
        let observation = take(events, &mut cursor, "observation")?;
        observations.push(observation.clone());
        let quality = observation.get("quality").and_then(Value::as_str);
        if quality == Some("missing") || quality == Some("uncertain") {
            state = state_after(&state, &take(events, &mut cursor, "state")?)?;
            break;
        }
        let symbol = observation
            .get("signals")
            .and_then(|signals| signals.get("observation"))
            .and_then(Value::as_str);
        let Some(symbol) = symbol else {
            divergence = true;
            state = state_after(&state, &take(events, &mut cursor, "state")?)?;
            break;
        };
        if node
            .get("branches")
            .and_then(|branches| branches.get(symbol))
            .is_none()
        {
            divergence = true;
            state = state_after(&state, &take(events, &mut cursor, "state")?)?;
            break;
        }
        node = &node["branches"][symbol];
    }
    if cursor < events.len()
        && events[cursor].get("kind").and_then(Value::as_str) == Some("completed")
    {
        take(events, &mut cursor, "completed")?;
    }
    if cursor < events.len() && events[cursor].get("kind").and_then(Value::as_str) == Some("state")
    {
        state = state_after(&state, &take(events, &mut cursor, "state")?)?;
    }
    if cursor != events.len() {
        return Err("trailing_events".to_string());
    }
    finish(
        evidence,
        &state,
        node,
        &observations,
        &acks,
        &consumed,
        divergence,
        certificate,
        saw_hello && armed,
        executable,
        recovery_steps,
    )
}

fn finish(
    evidence: &Value,
    state: &str,
    node: &Value,
    observations: &[Value],
    acks: &[Value],
    consumed: &BTreeMap<String, i64>,
    divergence: bool,
    certificate: &Value,
    opened: bool,
    executable: &Value,
    recovery_steps: i64,
) -> Result<Value, String> {
    if !opened && state != "faulted" {
        return Err("session_negotiation".to_string());
    }
    if evidence.get("session_state").and_then(Value::as_str) != Some(state)
        || evidence.get("divergence") != Some(&json!(divergence))
    {
        return Err("contradictory_final_state".to_string());
    }
    if evidence.get("observations") != Some(&Value::Array(observations.to_vec()))
        || evidence.get("acks") != Some(&Value::Array(acks.to_vec()))
    {
        return Err("evidence_disagrees_with_journal".to_string());
    }
    let consumed_value = Value::Object(
        consumed
            .iter()
            .map(|(key, value)| (key.clone(), json!(value)))
            .collect(),
    );
    if evidence.get("resources_consumed") != Some(&consumed_value) {
        return Err("resource_receipt".to_string());
    }
    if state == "completed" && node.get("terminal") != Some(&json!(true)) {
        return Err("invented_completion".to_string());
    }
    let contract_satisfied = state == "completed"
        && node.get("terminal") == Some(&json!(true))
        && !divergence
        && certificate
            .get("policy")
            .is_some_and(|policy| !policy.is_null());
    json_ok(json!({
        "execution_consistent": true,
        "contract_satisfied": contract_satisfied,
        "recovery_satisfied": if recovery_steps > 0 { "executed_unverified" } else { "not_executed" },
        "physical_validation": executable.get("physical_validation").cloned().unwrap_or(json!("unspecified")),
        "session_state": state,
        "resources_consumed": consumed_value,
        "reason": if contract_satisfied { "recorded_execution" } else { "recorded_failure" },
    }))
}

fn json_ok(value: Value) -> Result<Value, String> {
    Ok(value)
}

fn take(events: &[Value], cursor: &mut usize, kind: &str) -> Result<Value, String> {
    if *cursor >= events.len() {
        return Err("truncated_history".to_string());
    }
    if events[*cursor].get("kind").and_then(Value::as_str) != Some(kind) {
        return Err("unexpected_event".to_string());
    }
    let payload = events[*cursor]
        .get("payload")
        .cloned()
        .ok_or("unexpected_event")?;
    *cursor += 1;
    if !payload.is_object() {
        return Err("unexpected_event".to_string());
    }
    Ok(payload)
}

fn next_state(events: &[Value], cursor: usize) -> Option<&str> {
    let event = events.get(cursor)?;
    if event.get("kind").and_then(Value::as_str) != Some("state") {
        return None;
    }
    event
        .get("payload")
        .and_then(|payload| payload.get("state"))
        .and_then(Value::as_str)
}

fn state_after(current: &str, payload: &Value) -> Result<String, String> {
    let target = payload
        .get("state")
        .and_then(Value::as_str)
        .ok_or("lifecycle")?;
    let allowed: &[&str] = match current {
        "disconnected" => &["connected", "faulted"],
        "connected" => &["validated", "disconnected", "faulted"],
        "validated" => &["armed", "disconnected", "faulted"],
        "armed" => &["running", "disconnected", "faulted", "emergency_stopped"],
        "running" => &[
            "paused",
            "recovering",
            "completed",
            "faulted",
            "emergency_stopped",
            "unknown",
        ],
        "paused" => &["running", "emergency_stopped", "faulted"],
        "recovering" => &["completed", "faulted", "unknown", "emergency_stopped"],
        _ => &[],
    };
    if !allowed.contains(&target) {
        return Err("lifecycle".to_string());
    }
    Ok(target.to_string())
}

fn matching_step<'a>(executable: &'a Value, node: &Value) -> Option<&'a Value> {
    executable
        .get("steps")
        .and_then(Value::as_array)?
        .iter()
        .find(|step| {
            step.get("belief") == node.get("belief") && step.get("action") == node.get("action")
        })
}

fn action_named<'a>(contract: &'a Value, name: &str) -> Option<&'a Value> {
    contract
        .get("actions")
        .and_then(Value::as_array)?
        .iter()
        .find(|action| action.get("name").and_then(Value::as_str) == Some(name))
}

fn examiner_observation(contract: &Value, state: &str) -> String {
    state_field(contract, state, "examiner_observation")
}

fn examiner_or_controller(contract: &Value, state: &str) -> String {
    state_field(contract, state, "controller_observation")
}

pub(crate) fn state_field(contract: &Value, state: &str, field: &str) -> String {
    contract
        .get("states")
        .and_then(Value::as_array)
        .and_then(|states| {
            states
                .iter()
                .find(|item| item.get("id").and_then(Value::as_str) == Some(state))
        })
        .and_then(|item| item.get(field))
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string()
}

fn disabled_set(world: &str) -> BTreeSet<String> {
    world
        .split('|')
        .nth(1)
        .unwrap_or("")
        .split(',')
        .filter(|part| !part.is_empty())
        .map(str::to_string)
        .collect()
}

fn world_key(state: &str, disabled: &BTreeSet<String>) -> String {
    format!(
        "{state}|{}",
        disabled.iter().cloned().collect::<Vec<_>>().join(",")
    )
}

fn string_set(value: Option<&Value>) -> BTreeSet<String> {
    value
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(|item| item.as_str().map(str::to_string))
        .collect()
}

pub(crate) fn parse_strict_json(input: &str) -> Result<Value, &'static str> {
    let mut scanner = JsonScanner {
        bytes: input.as_bytes(),
        index: 0,
        failure: "malformed_json",
    };
    if scanner.parse_value().is_err() {
        return Err(scanner.failure);
    }
    scanner.skip_ws();
    if scanner.index != scanner.bytes.len() {
        return Err("malformed_json");
    }
    serde_json::from_str(input).map_err(|_| "malformed_json")
}

struct JsonScanner<'a> {
    bytes: &'a [u8],
    index: usize,
    failure: &'static str,
}

impl JsonScanner<'_> {
    fn parse_value(&mut self) -> Result<(), ()> {
        self.skip_ws();
        match self.peek() {
            Some(b'{') => self.parse_object(),
            Some(b'[') => self.parse_array(),
            Some(b'"') => {
                self.parse_string()?;
                Ok(())
            }
            Some(b't' | b'f' | b'n' | b'-' | b'0'..=b'9') => self.skip_atom(),
            _ => Err(()),
        }
    }

    fn parse_object(&mut self) -> Result<(), ()> {
        self.bump()?;
        let mut keys = BTreeSet::new();
        self.skip_ws();
        if self.peek() == Some(b'}') {
            self.bump()?;
            return Ok(());
        }
        loop {
            self.skip_ws();
            let key = self.parse_string()?;
            if !keys.insert(key) {
                self.failure = "duplicate_json_key";
                return Err(());
            }
            self.skip_ws();
            if self.bump()? != b':' {
                return Err(());
            }
            self.parse_value()?;
            self.skip_ws();
            match self.bump()? {
                b',' => continue,
                b'}' => return Ok(()),
                _ => return Err(()),
            }
        }
    }

    fn parse_array(&mut self) -> Result<(), ()> {
        self.bump()?;
        self.skip_ws();
        if self.peek() == Some(b']') {
            self.bump()?;
            return Ok(());
        }
        loop {
            self.parse_value()?;
            self.skip_ws();
            match self.bump()? {
                b',' => continue,
                b']' => return Ok(()),
                _ => return Err(()),
            }
        }
    }

    fn parse_string(&mut self) -> Result<String, ()> {
        if self.bump()? != b'"' {
            return Err(());
        }
        let mut out = String::new();
        while let Some(byte) = self.peek() {
            self.index += 1;
            match byte {
                b'"' => return Ok(out),
                b'\\' => {
                    let escaped = self.bump()?;
                    out.push(match escaped {
                        b'"' | b'\\' | b'/' => escaped as char,
                        b'b' => '\u{0008}',
                        b'f' => '\u{000c}',
                        b'n' => '\n',
                        b'r' => '\r',
                        b't' => '\t',
                        b'u' => self.read_unicode_escape()?,
                        _ => return Err(()),
                    });
                }
                byte if byte < 0x20 => return Err(()),
                byte if byte < 0x80 => out.push(byte as char),
                _ => {
                    self.index -= 1;
                    let rest = std::str::from_utf8(&self.bytes[self.index..]).map_err(|_| ())?;
                    let ch = rest.chars().next().ok_or(())?;
                    self.index += ch.len_utf8();
                    out.push(ch);
                }
            }
        }
        Err(())
    }

    fn read_unicode_escape(&mut self) -> Result<char, ()> {
        let mut hex = String::new();
        for _ in 0..4 {
            hex.push(self.bump()? as char);
        }
        let code = u32::from_str_radix(&hex, 16).map_err(|_| ())?;
        char::from_u32(code).ok_or(())
    }

    fn skip_atom(&mut self) -> Result<(), ()> {
        while let Some(byte) = self.peek() {
            if byte.is_ascii_alphanumeric() || matches!(byte, b'+' | b'-' | b'.' | b'e' | b'E') {
                self.index += 1;
            } else {
                break;
            }
        }
        Ok(())
    }

    fn skip_ws(&mut self) {
        while let Some(byte) = self.peek() {
            if byte.is_ascii_whitespace() {
                self.index += 1;
            } else {
                break;
            }
        }
    }

    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.index).copied()
    }

    fn bump(&mut self) -> Result<u8, ()> {
        let byte = self.peek().ok_or(())?;
        self.index += 1;
        Ok(byte)
    }
}

fn int_map(value: Option<&Value>) -> BTreeMap<String, i64> {
    value
        .and_then(Value::as_object)
        .into_iter()
        .flatten()
        .filter_map(|(key, item)| item.as_i64().map(|number| (key.clone(), number)))
        .collect()
}

#[cfg(test)]
mod strict_json_tests {
    use super::parse_strict_json;

    #[test]
    fn duplicate_object_keys_are_rejected() {
        assert!(parse_strict_json(r#"{"kind":"hello","kind":"again"}"#).is_err());
        assert!(parse_strict_json(r#"{"kind":"hello","payload":{"a":1,"a":2}}"#).is_err());
    }

    #[test]
    fn a_nested_object_with_distinct_keys_parses() {
        let value = parse_strict_json(r#"{"kind":"hello","payload":{"a":1}}"#).unwrap();
        assert_eq!(value["kind"], "hello");
    }
}
