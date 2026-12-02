"""Platform evidence cites historical records without changing their meaning."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from klein.bundle.verify import verify_run_bundle
from klein.platform.bridge import SEMANTICS, BridgeError, build_bridge, verify_bridge

FIXTURE = Path("tests/fixtures/run_bundle/valid_signed_run_dir")


def test_bridge_cites_historical_files_and_leaves_their_verifier_alone() -> None:
    historical = verify_run_bundle(FIXTURE)
    bridge = build_bridge(
        FIXTURE,
        {
            "run_bundle": "bundle.json",
            "hail": "hail/observables.jsonl",
            "signed_manifest": "manifest/run_manifest.json",
            "platform_bundle": None,
        },
    )
    report = verify_bridge(bridge, FIXTURE)
    assert report["citation_ok"] is True
    assert report["historical_verification"] == "not_performed"
    assert report["platform_authorization"] == "not_performed"
    assert report["physical_execution_proved"] is False
    assert bridge["semantics"] == SEMANTICS
    again = verify_run_bundle(FIXTURE)
    assert historical.ok is True
    assert again.ok is True
    assert again.authorization_status == historical.authorization_status


def test_rewritten_semantics_and_bad_digests_are_rejected() -> None:
    bridge = build_bridge(FIXTURE, {"hail": "hail/observables.jsonl"})
    bridge["citations"]["hail"]["sha256"] = "sha256:" + "0" * 64
    assert verify_bridge(bridge, FIXTURE)["reason"] == "citation digest mismatch"
    bridge = build_bridge(FIXTURE, {"hail": "hail/observables.jsonl"})
    bridge["semantics"]["physical"] = "This bridge proves a laboratory measurement."
    assert "rewritten" in verify_bridge(bridge, FIXTURE)["reason"]
    bridge = build_bridge(FIXTURE, {"hail": "hail/observables.jsonl"})
    bridge["physical_execution_proved"] = True
    assert "physical" in verify_bridge(bridge, FIXTURE)["reason"]
    with pytest.raises(BridgeError):
        build_bridge(FIXTURE, {"hail": "../trust/trust_policy.json"})
    nested = {"schema_version": "klein.evidence.bridge.v1"}
    current: object = nested
    for _ in range(40):
        current = [current]
    document = json.loads(json.dumps(build_bridge(FIXTURE, {})))
    document["nested"] = current
    assert verify_bridge(document, FIXTURE)["citation_ok"] is False
