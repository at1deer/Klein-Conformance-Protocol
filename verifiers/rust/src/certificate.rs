//! Independent replay of a transition certificate.
//!
//! The checker applies the supplied policy to the supplied contract. It does
//! not call the Python planner, and it does not treat search metadata as a
//! proof that a search ran.

use std::collections::{BTreeMap, BTreeSet};

use serde_json::{json, Value};

use crate::canonical::canonical_sha256_ref;
use crate::platform::{apply_action, group_histories, protection_holds, relapsed_sets};

const CLAIMS: [&str; 8] = [
    "primary_feasibility",
    "independent_recovery",
    "repeated_recovery",
    "resource_accounting",
    "protected_distinctions",
    "optimality",
    "exhaustive_infeasibility",
    "search_completeness",
];

struct Outcome {
    ok: bool,
    reason: &'static str,
    leaves: i64,
}

pub fn parse_artifact(text: &str) -> Result<Value, &'static str> {
    crate::platform::parse_strict_json(text)
}

pub fn refused(reason: &str) -> Value {
    finish(false, reason, 0, &json!({}), &json!({}))
}

pub fn replay_certificate(contract: &Value, certificate: &Value) -> Value {
    let outcome = replay(contract, certificate);
    finish(outcome.ok, outcome.reason, outcome.leaves, contract, certificate)
}

fn replay(contract: &Value, certificate: &Value) -> Outcome {
    if let Err(reason) = supported(contract, certificate) {
        return Outcome { ok: false, reason, leaves: 0 };
    }
    let digest = match canonical_sha256_ref(contract) {
        Ok(value) => value,
        Err(_) => return Outcome { ok: false, reason: "canonicalization_failed", leaves: 0 },
    };
    if certificate.get("contract_digest").and_then(Value::as_str) != Some(digest.as_str()) {
        return Outcome { ok: false, reason: "digest_mismatch", leaves: 0 };
    }
    if certificate.get("infeasibility_independently_proved") != Some(&json!(false)) {
        return Outcome { ok: false, reason: "infeasibility_claim_rejected", leaves: 0 };
    }
    let Some(status) = certificate.get("status").and_then(Value::as_str) else {
        return Outcome { ok: false, reason: "certificate_shape", leaves: 0 };
    };
    let Some(complete) = certificate.get("search_complete").and_then(Value::as_bool) else {
        return Outcome { ok: false, reason: "certificate_shape", leaves: 0 };
    };
    let policy_absent = certificate.get("policy").is_none_or(Value::is_null);
    if status == "resource_limit" {
        if complete || !policy_absent {
            return Outcome { ok: false, reason: "inconclusive_misreported", leaves: 0 };
        }
        return Outcome { ok: true, reason: "inconclusive", leaves: 0 };
    }
    if status == "infeasible" {
        if !policy_absent || !complete {
            return Outcome { ok: false, reason: "infeasible_shape", leaves: 0 };
        }
        return Outcome { ok: true, reason: "infeasibility_not_independently_proved", leaves: 0 };
    }
    if policy_absent {
        return Outcome { ok: false, reason: "missing_policy", leaves: 0 };
    }
    match examine(contract, certificate) {
        Ok(leaves) => Outcome { ok: true, reason: "replayed", leaves },
        Err(reason) => Outcome { ok: false, reason, leaves: 0 },
    }
}

fn supported(contract: &Value, certificate: &Value) -> Result<(), &'static str> {
    if contract.get("schema_version").and_then(Value::as_str) != Some("klein.transition.contract.v1")
        || certificate.get("schema_version").and_then(Value::as_str) != Some("klein.transition.certificate.v1")
        || contract.get("jurisdiction").and_then(Value::as_str) != Some("PLANNING_MODEL")
        || certificate.get("jurisdiction").and_then(Value::as_str) != Some("PLANNING_MODEL")
    {
        return Err("unsupported_schema");
    }
    if contract.get("physical_execution_proved") != Some(&json!(false))
        || certificate.get("physical_execution_proved") != Some(&json!(false))
    {
        return Err("physical_claim");
    }
    Ok(())
}

fn examine(contract: &Value, certificate: &Value) -> Result<i64, &'static str> {
    let order = resource_order(contract, false)?;
    let budget = budget_vector(&order, contract.get("budget").ok_or("preparation_budget")?)?;
    let preparation = match contract.get("preparation_cost") {
        Some(value) => object_i64(value)?,
        None => BTreeMap::new(),
    };
    let prepared = subtract(&order, &budget, &preparation).ok_or("preparation_budget")?;
    let reserve = certificate.get("reserve").ok_or("certificate_shape")?;
    if preparation != object_i64(reserve.get("preparation").ok_or("certificate_shape")?)? {
        return Err("preparation_hidden");
    }
    if budget_map(&order, &prepared) != object_i64(reserve.get("primary_initial").ok_or("certificate_shape")?)? {
        return Err("reserve_mismatch");
    }
    let worlds = initial_worlds(contract)?;
    let (leaves, traced, remaining) = walk(contract, certificate.get("policy").unwrap(), &worlds, &prepared, 0, "primary", &[])?;
    let claimed_leaves = certificate.get("witness_leaves").and_then(Value::as_i64).ok_or("witness_count")?;
    if leaves != claimed_leaves {
        return Err("witness_count");
    }
    if budget_map(&order, &remaining) != object_i64(reserve.get("primary_remaining_worst").ok_or("certificate_shape")?)? {
        return Err("reserve_mismatch");
    }
    let groups = group_histories(contract, &traced);
    let protection = if protection_holds(contract, &traced, &groups) { "preserved" } else { "violated" };
    if certificate.get("protection_status").and_then(Value::as_str) != Some(protection) {
        return Err("protection_mismatch");
    }
    check_status(contract, certificate, protection)?;
    check_examiner(contract, certificate, &groups)?;
    check_second(contract, certificate)?;
    check_depletion(contract, certificate)?;
    Ok(leaves)
}

fn walk(
    contract: &Value,
    policy: &Value,
    worlds: &BTreeSet<String>,
    budget: &[i64],
    steps: i64,
    controller: &str,
    trace: &[String],
) -> Result<(i64, Vec<(BTreeSet<String>, Vec<String>)>, Vec<i64>), &'static str> {
    if belief_keys(worlds) != string_list(policy.get("belief")) {
        return Err("belief_mismatch");
    }
    let deadline = deadline(contract, controller)?;
    if policy.get("terminal") == Some(&json!(true)) {
        if steps > deadline || !goal(contract, worlds, controller) {
            return Err("goal_missed");
        }
        return Ok((1, vec![(worlds.clone(), trace.to_vec())], budget.to_vec()));
    }
    let action_name = policy.get("action").and_then(Value::as_str);
    if steps >= deadline || action_name.is_none() || policy.get("controller").and_then(Value::as_str) != Some(controller) {
        return Err("policy_shape");
    }
    let action_name = action_name.unwrap();
    let Some(action) = action_named(contract, action_name) else {
        return Err("unknown_action");
    };
    if action.get("controller").and_then(Value::as_str) != Some(controller) {
        return Err("unknown_action");
    }
    let Some(branches) = apply_action(contract, worlds, action_name) else {
        return Err("observation_mismatch");
    };
    let declared = policy.get("branches").and_then(Value::as_object).ok_or("observation_mismatch")?;
    let produced: BTreeSet<&str> = branches.keys().map(String::as_str).collect();
    let claimed: BTreeSet<&str> = declared.keys().map(String::as_str).collect();
    if produced != claimed {
        return Err("observation_mismatch");
    }
    let order = resource_order(contract, controller == "examiner")?;
    let paid = subtract(&order, budget, &object_i64(action.get("cost").unwrap_or(&json!({})))?).ok_or("budget_exceeded")?;
    let mut leaves = 0;
    let mut traced = Vec::new();
    let mut child_budgets = Vec::new();
    let mut next_trace = trace.to_vec();
    next_trace.push(action_name.to_string());
    for observation in branches.keys() {
        let child = &declared[observation];
        let (child_leaves, child_traced, child_budget) = walk(
            contract,
            child,
            &branches[observation],
            &paid,
            steps + 1,
            controller,
            &next_trace,
        )?;
        leaves += child_leaves;
        traced.extend(child_traced);
        child_budgets.push(child_budget);
    }
    Ok((leaves, traced, worst(order.len(), &child_budgets)))
}

fn check_status(contract: &Value, certificate: &Value, protection: &str) -> Result<(), &'static str> {
    let status = certificate.get("status").and_then(Value::as_str).unwrap_or("");
    let examiner = certificate.get("examiner_status").and_then(Value::as_str).unwrap_or("");
    let second = certificate.get("second_recovery_status").and_then(Value::as_str).unwrap_or("");
    let repeated_failed = contract.get("recovery_requirement").and_then(Value::as_str) == Some("required")
        && contract.get("relapse").and_then(|item| item.get("enabled")) == Some(&json!(true))
        && examiner == "feasible"
        && (second == "infeasible" || second == "ambiguous")
        && protection != "violated";
    if status == "feasible" {
        if protection == "violated" || (examiner != "feasible" && examiner != "not_required") || repeated_failed {
            return Err("status_inconsistent");
        }
        return Ok(());
    }
    if status == "ambiguous" {
        if protection != "violated" && examiner != "ambiguous" {
            return Err("status_inconsistent");
        }
        return Ok(());
    }
    if status == "feasible_recovery_infeasible" {
        if protection == "violated" {
            return Err("status_inconsistent");
        }
        if examiner == "infeasible" || repeated_failed {
            return Ok(());
        }
        return Err("status_inconsistent");
    }
    Err("status_inconsistent")
}

fn check_examiner(contract: &Value, certificate: &Value, groups: &[Value]) -> Result<(), &'static str> {
    if contract.get("examiner").is_none() || contract.get("examiner").is_some_and(Value::is_null) {
        if certificate.get("examiner_status").and_then(Value::as_str) != Some("not_required")
            || !certificate.get("examiner_cases").and_then(Value::as_array).is_none_or(|cases| cases.is_empty())
        {
            return Err("examiner_unexpected");
        }
        return Ok(());
    }
    let expected = examiner_rows(groups);
    let cases = certificate.get("examiner_cases").and_then(Value::as_array).ok_or("examiner_view_mismatch")?;
    let mut listed = Vec::new();
    for case in cases {
        listed.push((
            string_list(case.get("terminal_belief")),
            text(case, "examiner_observation"),
            string_list(case.get("information")),
        ));
    }
    listed.sort();
    if expected != listed {
        return Err("examiner_view_mismatch");
    }
    let order = resource_order(contract, true)?;
    let initial = budget_vector(&order, contract["examiner"].get("budget").ok_or("missing_examiner")?)?;
    let mut saw_open = false;
    for case in cases {
        let worlds = string_set(case.get("terminal_belief"));
        if case.get("policy").is_none_or(Value::is_null) {
            saw_open = true;
            if certificate.get("examiner_status").and_then(Value::as_str) == Some("feasible") {
                return Err("examiner_policy_missing");
            }
            continue;
        }
        let (_leaves, _traced, remaining) = walk(contract, &case["policy"], &worlds, &initial, 0, "examiner", &[])?;
        if budget_map(&order, &remaining) != object_i64(case.get("remaining_worst").unwrap_or(&json!({})))? {
            return Err("examiner_reserve_mismatch");
        }
    }
    let protection = certificate.get("protection_status").and_then(Value::as_str).unwrap_or("");
    if certificate.get("examiner_status").and_then(Value::as_str) == Some("ambiguous") && !saw_open && protection != "violated" {
        return Err("ambiguity_not_disclosed");
    }
    let claimed = object_i64(certificate["reserve"].get("examiner_initial").ok_or("certificate_shape")?)?;
    if claimed != object_i64(contract["examiner"].get("budget").ok_or("missing_examiner")?)? {
        return Err("examiner_budget_mismatch");
    }
    Ok(())
}

fn check_second(contract: &Value, certificate: &Value) -> Result<(), &'static str> {
    let relapse = contract.get("relapse").and_then(|item| item.get("enabled")) == Some(&json!(true));
    let feasible = certificate.get("examiner_status").and_then(Value::as_str) == Some("feasible");
    let cases = certificate.get("second_recovery_cases").and_then(Value::as_array).ok_or("second_recovery_shape")?;
    if contract.get("examiner").is_none_or(Value::is_null) || !relapse || !feasible {
        if certificate.get("second_recovery_status").and_then(Value::as_str) != Some("not_applicable") || !cases.is_empty() {
            return Err("second_recovery_shape");
        }
        return Ok(());
    }
    let second_status = certificate.get("second_recovery_status").and_then(Value::as_str).unwrap_or("");
    if second_status == "feasible" && cases.is_empty() {
        return Err("second_recovery_witness_missing");
    }
    let expected = relapsed_rows(&relapsed_sets(contract, &certificate["examiner_cases"]));
    let mut listed = Vec::new();
    for case in cases {
        listed.push((
            text(case, "examiner_observation"),
            string_list(case.get("information")),
            string_list(case.get("terminal_belief")),
        ));
    }
    listed.sort();
    if expected != listed {
        return Err("second_recovery_view_mismatch");
    }
    let order = resource_order(contract, true)?;
    let purse = budget_vector(&order, certificate["reserve"].get("examiner_after_recovery_worst").ok_or("certificate_shape")?)?;
    for case in cases {
        if case.get("policy").is_none_or(Value::is_null) {
            if second_status == "feasible" {
                return Err("second_recovery_witness_missing");
            }
            continue;
        }
        let worlds = string_set(case.get("terminal_belief"));
        let (_leaves, _traced, remaining) = walk(contract, &case["policy"], &worlds, &purse, 0, "examiner", &[])?;
        if budget_map(&order, &remaining) != object_i64(case.get("remaining_worst").unwrap_or(&json!({})))? {
            return Err("second_reserve_mismatch");
        }
    }
    Ok(())
}

fn check_depletion(contract: &Value, certificate: &Value) -> Result<(), &'static str> {
    let depleted = string_list(certificate["reserve"].get("depleted"));
    if contract.get("examiner").is_none_or(Value::is_null) {
        if !depleted.is_empty() {
            return Err("depletion_mismatch");
        }
        return Ok(());
    }
    let after = object_i64(certificate["reserve"].get("examiner_after_recovery_worst").ok_or("certificate_shape")?)?;
    let budget = object_i64(contract["examiner"].get("budget").ok_or("missing_examiner")?)?;
    let mut expected: Vec<String> = after
        .iter()
        .filter(|(name, amount)| **amount == 0 && budget.get(*name).copied().unwrap_or(0) > 0)
        .map(|(name, _)| name.clone())
        .collect();
    expected.sort();
    if expected != depleted {
        return Err("depletion_mismatch");
    }
    let empty_cases = Vec::new();
    let cases = certificate
        .get("examiner_cases")
        .and_then(Value::as_array)
        .unwrap_or(&empty_cases);
    if !cases.is_empty() {
        let order = resource_order(contract, true)?;
        let mut budgets = Vec::new();
        for case in cases {
            if case.get("policy").is_none_or(Value::is_null) {
                continue;
            }
            budgets.push(budget_vector(&order, case.get("remaining_worst").unwrap_or(&json!({})))?);
        }
        if certificate.get("examiner_status").and_then(Value::as_str) == Some("feasible")
            && budget_map(&order, &worst(order.len(), &budgets)) != after
        {
            return Err("examiner_reserve_mismatch");
        }
    }
    Ok(())
}

fn examiner_rows(groups: &[Value]) -> Vec<(Vec<String>, String, Vec<String>)> {
    let mut rows: Vec<(Vec<String>, String, Vec<String>)> = groups
        .iter()
        .map(|group| {
            (
                string_list(group.get("worlds")),
                text(group, "observation"),
                string_list(group.get("information")),
            )
        })
        .collect();
    rows.sort();
    rows
}

fn relapsed_rows(groups: &[Value]) -> Vec<(String, Vec<String>, Vec<String>)> {
    let mut rows: Vec<(String, Vec<String>, Vec<String>)> = groups
        .iter()
        .map(|group| {
            (
                text(group, "observation"),
                string_list(group.get("information")),
                string_list(group.get("worlds")),
            )
        })
        .collect();
    rows.sort();
    rows
}

fn goal(contract: &Value, worlds: &BTreeSet<String>, controller: &str) -> bool {
    if controller == "examiner" {
        let Some(goals) = contract.get("examiner").and_then(|item| item.get("goal_states")).and_then(Value::as_array) else {
            return false;
        };
        let names: BTreeSet<&str> = goals.iter().filter_map(Value::as_str).collect();
        return worlds.iter().all(|world| names.contains(world.split('|').next().unwrap_or("")));
    }
    worlds.iter().all(|world| is_goal_state(contract, world.split('|').next().unwrap_or("")))
}

fn is_goal_state(contract: &Value, state_id: &str) -> bool {
    let tags = state_tags(contract, state_id);
    let Some(goals) = contract.get("goals").and_then(Value::as_array) else {
        return false;
    };
    let hits: Vec<bool> = goals
        .iter()
        .map(|goal| {
            let named = string_set(goal.get("states"));
            let goal_tags = string_set(goal.get("tags"));
            named.contains(state_id) || tags.intersection(&goal_tags).next().is_some()
        })
        .collect();
    if contract.get("goal_mode").and_then(Value::as_str) == Some("all") {
        hits.iter().all(|hit| *hit)
    } else {
        hits.iter().any(|hit| *hit)
    }
}

fn state_tags(contract: &Value, state_id: &str) -> BTreeSet<String> {
    contract
        .get("states")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .find(|state| state.get("id").and_then(Value::as_str) == Some(state_id))
        .map(|state| string_set(state.get("tags")))
        .unwrap_or_default()
}

fn deadline(contract: &Value, controller: &str) -> Result<i64, &'static str> {
    if controller == "examiner" {
        return contract
            .get("examiner")
            .and_then(|item| item.get("deadline"))
            .and_then(Value::as_i64)
            .ok_or("missing_examiner");
    }
    contract.get("deadline").and_then(Value::as_i64).ok_or("policy_shape")
}

fn initial_worlds(contract: &Value) -> Result<BTreeSet<String>, &'static str> {
    let initial = contract.get("initial").and_then(Value::as_array).ok_or("belief_mismatch")?;
    let mut worlds = BTreeSet::new();
    for state in initial {
        worlds.insert(format!("{}|", state.as_str().ok_or("belief_mismatch")?));
    }
    if worlds.is_empty() {
        return Err("belief_mismatch");
    }
    Ok(worlds)
}

fn action_named<'a>(contract: &'a Value, name: &str) -> Option<&'a Value> {
    contract
        .get("actions")
        .and_then(Value::as_array)?
        .iter()
        .find(|action| action.get("name").and_then(Value::as_str) == Some(name))
}

fn resource_order(contract: &Value, examiner: bool) -> Result<Vec<String>, &'static str> {
    let source = if examiner {
        contract.get("examiner").and_then(|item| item.get("budget"))
    } else {
        contract.get("budget")
    };
    let map = object_i64(source.ok_or("certificate_shape")?)?;
    Ok(map.keys().cloned().collect())
}

fn budget_vector(order: &[String], value: &Value) -> Result<Vec<i64>, &'static str> {
    let map = object_i64(value)?;
    Ok(order.iter().map(|name| map.get(name).copied().unwrap_or(0)).collect())
}

fn budget_map(order: &[String], values: &[i64]) -> BTreeMap<String, i64> {
    order.iter().cloned().zip(values.iter().copied()).collect()
}

fn object_i64(value: &Value) -> Result<BTreeMap<String, i64>, &'static str> {
    let object = value.as_object().ok_or("certificate_shape")?;
    let mut map = BTreeMap::new();
    for (key, item) in object {
        map.insert(key.clone(), item.as_i64().ok_or("numeric_limit")?);
    }
    Ok(map)
}

fn subtract(order: &[String], budget: &[i64], cost: &BTreeMap<String, i64>) -> Option<Vec<i64>> {
    let mut updated = Vec::new();
    for (index, name) in order.iter().enumerate() {
        let spent = cost.get(name).copied().unwrap_or(0);
        if spent < 0 || spent > budget[index] {
            return None;
        }
        updated.push(budget[index] - spent);
    }
    Some(updated)
}

fn worst(width: usize, budgets: &[Vec<i64>]) -> Vec<i64> {
    if budgets.is_empty() {
        return vec![0; width];
    }
    (0..width)
        .map(|index| budgets.iter().map(|values| values[index]).min().unwrap_or(0))
        .collect()
}

fn belief_keys(worlds: &BTreeSet<String>) -> Vec<String> {
    worlds.iter().cloned().collect()
}

fn string_list(value: Option<&Value>) -> Vec<String> {
    value
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(|item| item.as_str().map(str::to_string))
        .collect()
}

fn string_set(value: Option<&Value>) -> BTreeSet<String> {
    string_list(value).into_iter().collect()
}

fn text(value: &Value, field: &str) -> String {
    value.get(field).and_then(Value::as_str).unwrap_or("").to_string()
}

fn finish(ok: bool, reason: &str, leaves: i64, contract: &Value, certificate: &Value) -> Value {
    json!({
        "ok": ok,
        "reason": reason,
        "checked_leaves": leaves,
        "infeasibility_independently_proved": false,
        "claims": claim_list(contract, certificate, reason),
        "reported_search": {
            "status": certificate.get("status").cloned().unwrap_or(Value::Null),
            "search_complete": certificate.get("search_complete").cloned().unwrap_or(Value::Null),
            "termination_reason": certificate.get("termination_reason").cloned().unwrap_or(Value::Null),
            "explored_beliefs": certificate.get("explored_beliefs").cloned().unwrap_or(Value::Null),
            "expansions": certificate.get("expansions").cloned().unwrap_or(Value::Null),
            "independently_witnessed": false,
        },
    })
}

fn claim_list(contract: &Value, certificate: &Value, reason: &str) -> Vec<Value> {
    let mut found: BTreeMap<&str, (&str, String)> = BTreeMap::new();
    let mut put = |name: &'static str, verdict: &'static str, why: String| {
        found.insert(name, (verdict, why));
    };
    if reason == "digest_mismatch" {
        for name in CLAIMS {
            put(name, "not_evaluated", "digest_mismatch".to_string());
        }
    } else {
        let reported = if certificate.get("search_complete") == Some(&json!(true)) { "true" } else { "false" };
        let status = certificate.get("status").and_then(Value::as_str).unwrap_or("");
        let termination = certificate.get("termination_reason").and_then(Value::as_str).unwrap_or("");
        put(
            "search_completeness",
            "not_evaluated",
            format!(
                "reported status={status} search_complete={reported} termination={termination}; the checker did not witness the search"
            ),
        );
        put("exhaustive_infeasibility", "not_evaluated", "this certificate carries no losing-belief witness".to_string());
        if certificate.get("optimality").and_then(Value::as_str) == Some("not_applicable") {
            put("optimality", "not_evaluated", "no policy is offered".to_string());
        } else {
            put("optimality", "not_evaluated", "feasible_not_optimal is not an optimality proof".to_string());
        }
        if reason == "inconclusive" || reason == "infeasibility_not_independently_proved" {
            for name in ["primary_feasibility", "independent_recovery", "repeated_recovery", "resource_accounting", "protected_distinctions"] {
                put(name, "not_evaluated", reason.to_string());
            }
        } else if reason == "replayed" {
            put("primary_feasibility", "established", "the policy reaches the declared goals inside the budget".to_string());
            recovery_claims(contract, certificate, &mut put);
            put("resource_accounting", "established", "the recorded reserves match the replay".to_string());
            protection_claim(certificate, &mut put);
        } else if matches!(
            reason,
            "reserve_mismatch"
                | "preparation_hidden"
                | "preparation_budget"
                | "examiner_reserve_mismatch"
                | "examiner_budget_mismatch"
                | "second_reserve_mismatch"
                | "depletion_mismatch"
        ) {
            put("primary_feasibility", "not_evaluated", reason.to_string());
            put("independent_recovery", "not_evaluated", reason.to_string());
            put("repeated_recovery", "not_evaluated", reason.to_string());
            put("resource_accounting", "rejected", reason.to_string());
            put("protected_distinctions", "not_evaluated", reason.to_string());
        } else if reason == "protection_mismatch" {
            put("primary_feasibility", "established", "the policy reaches the declared goals inside the budget".to_string());
            put("independent_recovery", "not_evaluated", reason.to_string());
            put("repeated_recovery", "not_evaluated", reason.to_string());
            put("resource_accounting", "established", "the recorded reserves match the replay".to_string());
            put("protected_distinctions", "rejected", reason.to_string());
        } else if reason == "status_inconsistent" {
            put("primary_feasibility", "established", "the policy reaches the declared goals inside the budget".to_string());
            put("resource_accounting", "established", "the recorded reserves match the replay".to_string());
            protection_claim(certificate, &mut put);
            put("independent_recovery", "rejected", "the status word does not match the examiner result".to_string());
            put("repeated_recovery", "not_evaluated", reason.to_string());
        } else {
            put("primary_feasibility", "rejected", reason.to_string());
            put("independent_recovery", "not_evaluated", reason.to_string());
            put("repeated_recovery", "not_evaluated", reason.to_string());
            put("resource_accounting", "not_evaluated", reason.to_string());
            put("protected_distinctions", "not_evaluated", reason.to_string());
        }
    }
    CLAIMS
        .iter()
        .map(|name| {
            let (verdict, why) = found.get(name).cloned().unwrap_or(("not_evaluated", "missing claim".to_string()));
            json!({"name": name, "verdict": verdict, "reason": why})
        })
        .collect()
}

fn recovery_claims(contract: &Value, certificate: &Value, put: &mut impl FnMut(&'static str, &'static str, String)) {
    if contract.get("examiner").is_none_or(Value::is_null) {
        put("independent_recovery", "not_evaluated", "the contract has no examiner".to_string());
        put("repeated_recovery", "not_evaluated", "the contract has no examiner".to_string());
        return;
    }
    match certificate.get("examiner_status").and_then(Value::as_str).unwrap_or("") {
        "feasible" => put("independent_recovery", "established", "every merged examiner case replays".to_string()),
        "ambiguous" => put("independent_recovery", "rejected", "the merged examiner transcript is ambiguous".to_string()),
        "infeasible" => put("independent_recovery", "rejected", "the merged examiner transcript has no recovery".to_string()),
        other => put("independent_recovery", "not_evaluated", other.to_string()),
    }
    if contract.get("relapse").and_then(|item| item.get("enabled")) != Some(&json!(true)) {
        put("repeated_recovery", "not_evaluated", "relapse is not part of this contract".to_string());
    } else {
        match certificate.get("second_recovery_status").and_then(Value::as_str).unwrap_or("") {
            "feasible" => put("repeated_recovery", "established", "the relapsed cases replay inside the remaining reserve".to_string()),
            "not_applicable" => put("repeated_recovery", "not_evaluated", "repeated recovery was not applicable".to_string()),
            other => put("repeated_recovery", "rejected", other.to_string()),
        }
    }
}

fn protection_claim(certificate: &Value, put: &mut impl FnMut(&'static str, &'static str, String)) {
    match certificate.get("protection_status").and_then(Value::as_str).unwrap_or("") {
        "preserved" => put("protected_distinctions", "established", "protected states stay apart for the relevant observer".to_string()),
        "violated" => put("protected_distinctions", "rejected", "a protected pair shares an observation".to_string()),
        _ => put("protected_distinctions", "not_evaluated", "no protected distinction was decided".to_string()),
    }
}

#[cfg(test)]
mod tests {
    use super::{parse_artifact, replay_certificate};

    #[test]
    fn an_unknown_schema_is_not_accepted() {
        let contract = serde_json::json!({"schema_version": "klein.transition.contract.v9"});
        let certificate = serde_json::json!({"schema_version": "klein.transition.certificate.v1"});
        let verdict = replay_certificate(&contract, &certificate);
        assert_eq!(verdict["ok"], false);
        assert_eq!(verdict["reason"], "unsupported_schema");
        assert_eq!(verdict["infeasibility_independently_proved"], false);
        assert_eq!(verdict["reported_search"]["independently_witnessed"], false);
    }

    #[test]
    fn duplicate_json_keys_fail_before_replay() {
        let error = parse_artifact(r#"{"schema_version":"klein.transition.contract.v1","schema_version":"other"}"#);
        assert_eq!(error, Err("duplicate_json_key"));
    }
}
