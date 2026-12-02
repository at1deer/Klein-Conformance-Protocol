//! Reference device backend.
//!
//! This process speaks KCP wire v1. It applies the scenario contract itself
//! and does not call the Python simulator.

use std::collections::{BTreeMap, BTreeSet};
use std::io::{BufRead, Write};

use serde_json::{json, Value};

use crate::platform::{apply_action, state_field};

pub struct Device {
    scenario: Value,
    state: String,
    disabled: BTreeSet<String>,
    applied: BTreeMap<String, Value>,
    pending_observation: Option<String>,
    pending_examiner: Option<String>,
    sequence: i64,
    clock_ms: i64,
    last_exec_id: Option<String>,
    drop_ack: bool,
    uncertain: bool,
    miss: bool,
}

impl Device {
    pub fn load(scenario: Value) -> Result<Self, String> {
        let state = scenario
            .get("true_initial")
            .and_then(Value::as_str)
            .ok_or("scenario true_initial is missing")?
            .to_string();
        if state_field(&scenario["contract"], &state, "id").is_empty()
            && scenario["contract"]
                .get("states")
                .and_then(Value::as_array)
                .is_none_or(|states| {
                    !states
                        .iter()
                        .any(|item| item.get("id").and_then(Value::as_str) == Some(state.as_str()))
                })
        {
            return Err("scenario true_initial is not a declared state".to_string());
        }
        Ok(Self {
            drop_ack: scenario.get("drop_ack_once") == Some(&json!(true)),
            uncertain: scenario.get("uncertain_once") == Some(&json!(true)),
            miss: scenario.get("missing_observation_once") == Some(&json!(true)),
            scenario,
            state,
            disabled: BTreeSet::new(),
            applied: BTreeMap::new(),
            pending_observation: None,
            pending_examiner: None,
            sequence: 0,
            clock_ms: 0,
            last_exec_id: None,
        })
    }

    pub fn reply(&mut self, message: &Value) -> Option<Value> {
        let kind = message.get("type").and_then(Value::as_str).unwrap_or("");
        match kind {
            "hello" => {
                let offered = message.get("protocols").and_then(Value::as_array);
                let compatible = offered.is_some_and(|items| {
                    items
                        .iter()
                        .any(|item| item.as_str() == Some("kcp.wire.v1"))
                });
                if !compatible {
                    return Some(error("no compatible protocol", 0));
                }
                Some(json!({
                    "v": 1,
                    "type": "hello_ack",
                    "backend_id": self.scenario.get("backend_id").cloned().unwrap_or(Value::Null),
                    "selected_protocol": "kcp.wire.v1",
                    "corr": 0,
                }))
            }
            "capabilities_query" => {
                Some(self.with_corr(message, "capabilities", self.capabilities()))
            }
            "topology_query" => Some(self.with_corr(message, "topology", self.topology())),
            "health_query" => Some(self.with_corr(message, "health", self.health())),
            "submit" => self.submit(message),
            "observe_query" => {
                let mut observation = self.observation();
                observation["corr"] = message.get("corr").cloned().unwrap_or(Value::Null);
                Some(observation)
            }
            "stop" => Some(json!({
                "v": 1,
                "type": "ack",
                "status": "applied",
                "operation": "stop",
                "corr": message.get("corr").cloned().unwrap_or(Value::Null),
            })),
            "reset" => {
                self.state = self
                    .scenario
                    .get("true_initial")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .to_string();
                self.disabled.clear();
                self.pending_observation = None;
                self.pending_examiner = None;
                Some(json!({
                    "v": 1,
                    "type": "ack",
                    "status": "applied",
                    "operation": "reset",
                    "corr": message.get("corr").cloned().unwrap_or(Value::Null),
                }))
            }
            _ => Some(error(
                &format!("unknown message {kind}"),
                corr_number(message),
            )),
        }
    }

    fn capabilities(&self) -> Value {
        let mut operations: Vec<String> = self.scenario["contract"]
            .get("actions")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(|action| {
                action
                    .get("name")
                    .and_then(Value::as_str)
                    .map(str::to_string)
            })
            .collect();
        operations.sort();
        operations.extend([
            "observe".to_string(),
            "stop".to_string(),
            "reset".to_string(),
        ]);
        json!({
            "backend_id": self.scenario.get("backend_id").cloned().unwrap_or(Value::Null),
            "profile": self.scenario.get("profile").cloned().unwrap_or(Value::Null),
            "protocol": "kcp.wire.v1",
            "operations": operations,
            "energizes_high_voltage": self.scenario.get("energizes_high_voltage") == Some(&json!(true)),
            "observation_quality": "modeled",
            "idempotency": "exec_id",
        })
    }

    fn topology(&self) -> Value {
        let states: Vec<&str> = self.scenario["contract"]
            .get("states")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(|state| state.get("id").and_then(Value::as_str))
            .collect();
        json!({
            "profile": self.scenario.get("profile").cloned().unwrap_or(Value::Null),
            "states": states,
            "declared": self.scenario.get("topology").cloned().unwrap_or_else(|| json!({})),
        })
    }

    fn health(&self) -> Value {
        json!({"ok": true, "clock_ms": self.clock_ms, "sequence": self.sequence})
    }

    fn submit(&mut self, message: &Value) -> Option<Value> {
        let exec_id = message
            .get("exec_id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        self.last_exec_id = Some(exec_id.clone());
        if let Some(previous) = self.applied.get(&exec_id) {
            return Some(previous.clone());
        }
        if self.uncertain {
            self.uncertain = false;
            let ack = ack(
                message,
                "uncertain",
                "outcome was not observed; operation was not repeated",
            );
            self.applied.insert(exec_id, ack.clone());
            return Some(ack);
        }
        let operation = message
            .get("operation")
            .and_then(Value::as_str)
            .unwrap_or("");
        let action_name = message
            .get("args")
            .and_then(|args| args.get("action"))
            .and_then(Value::as_str)
            .unwrap_or(operation);
        let applied = self.apply(action_name);
        let status = if applied { "applied" } else { "rejected" };
        let text = if applied {
            "command accepted by the reference device"
        } else {
            "operation rejected"
        };
        let ack = ack(message, status, text);
        self.applied.insert(exec_id, ack.clone());
        if self.drop_ack {
            self.drop_ack = false;
            return None;
        }
        Some(ack)
    }

    fn apply(&mut self, action_name: &str) -> bool {
        let mut worlds = BTreeSet::new();
        worlds.insert(format!(
            "{}|{}",
            self.state,
            self.disabled.iter().cloned().collect::<Vec<_>>().join(",")
        ));
        let Some(branches) = apply_action(&self.scenario["contract"], &worlds, action_name) else {
            self.pending_observation = Some("rejected".to_string());
            self.pending_examiner = None;
            return false;
        };
        let Some((observation, group)) = choose(
            &self.scenario["contract"],
            &branches,
            self.scenario.get("prefer_faults") == Some(&json!(true)),
        ) else {
            self.pending_observation = Some("rejected".to_string());
            self.pending_examiner = None;
            return false;
        };
        let Some(world) = group.iter().next() else {
            return false;
        };
        let state = world.split('|').next().unwrap_or("").to_string();
        self.disabled = world
            .split('|')
            .nth(1)
            .unwrap_or("")
            .split(',')
            .filter(|part| !part.is_empty())
            .map(str::to_string)
            .collect();
        self.pending_examiner = Some(state_field(
            &self.scenario["contract"],
            &state,
            "examiner_observation",
        ));
        self.state = state;
        self.pending_observation = Some(observation);
        true
    }

    fn observation(&mut self) -> Value {
        self.sequence += 1;
        self.clock_ms += 1;
        if self.miss {
            self.miss = false;
            return json!({
                "v": 1,
                "type": "observation",
                "seq": self.sequence,
                "exec_id": self.last_exec_id.clone(),
                "source": "sensor",
                "quality": "missing",
                "signals": {},
            });
        }
        let mut signals = serde_json::Map::new();
        if let Some(symbol) = &self.pending_observation {
            signals.insert("observation".to_string(), json!(symbol));
        }
        if let Some(examiner) = &self.pending_examiner {
            signals.insert("examiner_observation".to_string(), json!(examiner));
        }
        json!({
            "v": 1,
            "type": "observation",
            "seq": self.sequence,
            "exec_id": self.last_exec_id.clone(),
            "source": "sensor",
            "quality": "modeled",
            "signals": signals,
        })
    }

    fn with_corr(&self, message: &Value, kind: &str, mut payload: Value) -> Value {
        if let Some(object) = payload.as_object_mut() {
            object.insert("v".to_string(), json!(1));
            object.insert("type".to_string(), json!(kind));
            object.insert(
                "corr".to_string(),
                message.get("corr").cloned().unwrap_or(Value::Null),
            );
        }
        payload
    }
}

pub fn serve(device: &mut Device) -> std::io::Result<()> {
    let stdin = std::io::stdin();
    let mut stdout = std::io::stdout();
    for line in stdin.lock().lines() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let message: Value = match serde_json::from_str(&line) {
            Ok(value) => value,
            Err(parse_error) => {
                write_message(&mut stdout, &error(&parse_error.to_string(), 0))?;
                continue;
            }
        };
        if let Some(reply) = device.reply(&message) {
            write_message(&mut stdout, &reply)?;
        }
    }
    Ok(())
}

fn write_message(stdout: &mut impl Write, message: &Value) -> std::io::Result<()> {
    serde_json::to_writer(&mut *stdout, message).map_err(std::io::Error::other)?;
    stdout.write_all(b"\n")?;
    stdout.flush()
}

fn ack(message: &Value, status: &str, text: &str) -> Value {
    json!({
        "v": 1,
        "type": "ack",
        "corr": message.get("corr").cloned().unwrap_or(Value::Null),
        "exec_id": message.get("exec_id").cloned().unwrap_or(Value::Null),
        "status": status,
        "message": text,
    })
}

fn error(message: &str, corr: i64) -> Value {
    json!({"v": 1, "type": "error", "message": message, "corr": corr})
}

fn corr_number(message: &Value) -> i64 {
    message.get("corr").and_then(Value::as_i64).unwrap_or(0)
}

fn choose(
    contract: &Value,
    branches: &BTreeMap<String, BTreeSet<String>>,
    prefer_faults: bool,
) -> Option<(String, BTreeSet<String>)> {
    let mut keys: Vec<&String> = branches.keys().collect();
    keys.sort();
    if prefer_faults {
        if let Some(found) = keys
            .iter()
            .copied()
            .find(|observation| faulty(contract, observation))
        {
            return Some((
                found.clone(),
                branches.get(found).cloned().unwrap_or_default(),
            ));
        }
    }
    let key = *keys.first()?;
    Some((key.clone(), branches.get(key).cloned().unwrap_or_default()))
}

fn faulty(contract: &Value, observation: &str) -> bool {
    contract
        .get("actions")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .flat_map(|action| {
            action
                .get("transitions")
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
        })
        .flat_map(|edge| {
            edge.get("outcomes")
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
        })
        .any(|outcome| {
            outcome.get("observation").and_then(Value::as_str) == Some(observation)
                && outcome.get("fault").is_some_and(|fault| !fault.is_null())
        })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hello_without_the_protocol_is_rejected() {
        let mut device = Device::load(json!({
            "backend_id": "reference",
            "profile": "klein.profile.reference.v1",
            "true_initial": "ready",
            "contract": {"states": [{"id": "ready", "examiner_observation": "seen"}], "actions": []}
        }))
        .unwrap();
        let reply = device
            .reply(&json!({"v": 1, "type": "hello", "protocols": ["other"]}))
            .unwrap();
        assert_eq!(reply["type"], "error");
    }
}
