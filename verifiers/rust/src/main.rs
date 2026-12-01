use std::path::PathBuf;

use clap::{Parser, Subcommand};
use klein_verifier_rs::backend::{serve, Device};
use klein_verifier_rs::bundle::{
    verification_summary, verify_bundle_result_with_options, VerifyOptions,
};
use klein_verifier_rs::fixtures::verify_fixtures;
use klein_verifier_rs::platform::verify_platform_fixture;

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
            let value: serde_json::Value = serde_json::from_str(&text)?;
            println!(
                "{}",
                serde_json::to_string(&verify_platform_fixture(&value))?
            );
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
