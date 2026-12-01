use std::path::PathBuf;

use clap::{Parser, Subcommand};
use klein_verifier_rs::backend::{serve, Device};
use klein_verifier_rs::bundle::{
    verification_summary, verify_bundle_result_with_options, VerifyOptions,
};
use klein_verifier_rs::certificate::{parse_artifact, refused, replay_certificate};
use klein_verifier_rs::fixtures::verify_fixtures;
use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use klein_verifier_rs::mldsa::verify_mldsa44;
use klein_verifier_rs::package::verify_package;
use klein_verifier_rs::platform::{verify_binding_documents, verify_platform_fixture, verify_recorded_execution};

#[derive(Parser)]
#[command(name = "klein-verifier-rs")]
#[command(about = "Minimal non-Python verifier slice for Klein protocol fixtures.")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    VerifyFixtures {
        fixture_index: PathBuf,
        #[arg(long)]
        json: bool,
    },
    ServeBackend {
        scenario: PathBuf,
    },
    VerifyPlatform {
        fixture: PathBuf,
    },
    VerifyCertificate {
        contract: PathBuf,
        certificate: PathBuf,
    },
    VerifyExecution {
        contract: PathBuf,
        certificate: PathBuf,
        executable: PathBuf,
        evidence: PathBuf,
        journal: PathBuf,
    },
    VerifyBinding {
        contract: PathBuf,
        certificate: PathBuf,
        executable: PathBuf,
        implementation: PathBuf,
    },
    VerifyPackage {
        package: PathBuf,
        #[arg(long)]
        trust_policy: Option<PathBuf>,
    },
    VerifyMldsa {
        public_key: String,
        signature: String,
        message: PathBuf,
    },
    VerifyBundle {
        bundle: PathBuf,
        #[arg(long)]
        json: bool,
        #[arg(long)]
        trust_policy: Option<PathBuf>,
        #[arg(long)]
        require_signed_registry: bool,
        #[arg(long)]
        require_backend_capabilities: bool,
    },
}

fn main() -> anyhow::Result<()> {
    let cli = Cli::parse();
    match cli.command {
        Command::VerifyFixtures {
            fixture_index,
            json,
        } => {
            let summary = verify_fixtures(&fixture_index)?;
            if json {
                println!(
                    "{{\"verifier\":\"klein-verifier-rs\",\"result_version\":\"klein.cross_language_verifier_result.v1\",\"passed\":{},\"failed\":{}}}",
                    summary.passed, summary.failed
                );
            } else {
                println!(
                    "Klein Rust verifier: {} fixtures passed, {} failed",
                    summary.passed, summary.failed
                );
                for result in &summary.results {
                    println!(
                        "  {}: {} ({})",
                        result.fixture_id, result.status, result.message
                    );
                }
            }
            if summary.failed > 0 {
                anyhow::bail!("fixture verification failed");
            }
        }
        Command::ServeBackend { scenario } => {
            let text = std::fs::read_to_string(&scenario)?;
            let value: serde_json::Value = serde_json::from_str(&text)?;
            let mut device = Device::load(value).map_err(anyhow::Error::msg)?;
            serve(&mut device)?;
        }
        Command::VerifyPlatform { fixture } => {
            let text = std::fs::read_to_string(&fixture)?;
            let value = parse_artifact(&text).map_err(|reason| anyhow::anyhow!(reason))?;
            println!(
                "{}",
                serde_json::to_string(&verify_platform_fixture(&value))?
            );
        }
        Command::VerifyCertificate {
            contract,
            certificate,
        } => {
            let verdict = match (load_artifact(&contract), load_artifact(&certificate)) {
                (Ok(contract), Ok(certificate)) => replay_certificate(&contract, &certificate),
                (Err(reason), _) | (_, Err(reason)) => refused(reason),
            };
            println!("{}", serde_json::to_string(&verdict)?);
        }
        Command::VerifyExecution {
            contract,
            certificate,
            executable,
            evidence,
            journal,
        } => {
            let journal_text = std::fs::read_to_string(&journal)?;
            let verdict = match (
                load_artifact(&contract),
                load_artifact(&certificate),
                load_artifact(&executable),
                load_artifact(&evidence),
            ) {
                (Ok(contract), Ok(certificate), Ok(executable), Ok(evidence)) => {
                    verify_recorded_execution(&contract, &certificate, &executable, &evidence, &journal_text)
                }
                _ => refused("malformed_json"),
            };
            println!("{}", serde_json::to_string(&verdict)?);
        }
        Command::VerifyBinding {
            contract,
            certificate,
            executable,
            implementation,
        } => {
            let verdict = match (
                load_artifact(&contract),
                load_artifact(&certificate),
                load_artifact(&executable),
                load_artifact(&implementation),
            ) {
                (Ok(contract), Ok(certificate), Ok(executable), Ok(implementation)) => {
                    verify_binding_documents(&contract, &certificate, &executable, &implementation)
                }
                _ => refused("malformed_json"),
            };
            println!("{}", serde_json::to_string(&verdict)?);
        }
        Command::VerifyPackage {
            package,
            trust_policy,
        } => {
            println!(
                "{}",
                serde_json::to_string(&verify_package(&package, trust_policy.as_deref()))?
            );
        }
        Command::VerifyMldsa {
            public_key,
            signature,
            message,
        } => {
            let verdict = match (STANDARD.decode(public_key), STANDARD.decode(signature)) {
                (Ok(key), Ok(raw)) => {
                    let bytes = std::fs::read(&message)?;
                    match verify_mldsa44(&key, &raw, &bytes) {
                        Ok(true) => serde_json::json!({"ok": true, "reason": "verified", "algorithm": "ML-DSA-44", "fallback": false}),
                        Ok(false) => serde_json::json!({"ok": false, "reason": "signature did not verify", "algorithm": "ML-DSA-44", "fallback": false}),
                        Err(reason) => serde_json::json!({"ok": false, "reason": reason, "algorithm": "ML-DSA-44", "fallback": false}),
                    }
                }
                _ => serde_json::json!({"ok": false, "reason": "base64", "algorithm": "ML-DSA-44", "fallback": false}),
            };
            println!("{}", serde_json::to_string(&verdict)?);
        }
        Command::VerifyBundle {
            bundle,
            json,
            trust_policy,
            require_signed_registry,
            require_backend_capabilities,
        } => {
            let options = VerifyOptions {
                trust_policy: trust_policy.as_deref(),
                require_signed_registry,
                require_backend_capabilities,
            };
            let result = verify_bundle_result_with_options(&bundle, &options);
            if json {
                println!("{}", serde_json::to_string_pretty(&result)?);
                if !result.ok() {
                    anyhow::bail!("bundle verification failed");
                }
            } else {
                let result = verification_summary(result)?;
                println!(
                    "Klein Rust bundle verifier: pass trusted_key_ids={}",
                    result.trusted_key_ids.join(",")
                );
            }
        }
    }
    Ok(())
}

fn load_artifact(path: &std::path::Path) -> Result<serde_json::Value, &'static str> {
    let text = std::fs::read_to_string(path).map_err(|_| "malformed_json")?;
    parse_artifact(&text)
}
