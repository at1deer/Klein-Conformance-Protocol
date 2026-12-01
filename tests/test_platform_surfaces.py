"""Studio, design loop, and platform conformance."""

from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from klein.ai.loop import run_design_loop
from klein.ai.mcp_server import handle
from klein.platform.conform import run_platform_conformance
from klein.studio.server import StudioHandler


def test_design_search_accepts_a_contract_that_is_not_in_the_recovery_family(tmp_path: Path) -> None:
    from klein.ai.loop import search_contracts
    from klein.transition.examples import conventional_probe, recovery_contract

    report = search_contracts(tmp_path, [conventional_probe(), recovery_contract(separate=True, reserve=2)])
    assert report["ok"] is True
    assert report["attempts"][0]["contract_id"] == "conventional-probe"
    assert report["attempts"][0]["second_recovery_status"] != "feasible"
    assert report["selected"]["contract_id"] == "recovery-separated"
    assert report["physical_execution_proved"] is False
    assert report["export"]["authorized"] is False


def test_design_loop_revises_an_ambiguous_contract(tmp_path: Path) -> None:
    report = run_design_loop(tmp_path)
    assert report["ok"] is True
    assert report["attempt_1"] == "ambiguous"
    assert report["selected"]["separate"] is True
    assert report["selected"]["reserve"] == 2
    assert report["session_state"] == "completed"
    assert report["export"]["structural_ok"] is True
    assert report["export"]["authorized"] is False
    assert report["physical_execution_proved"] is False
    statuses = [item["second_recovery_status"] for item in report["attempts"]]
    assert "feasible" in statuses
    assert statuses[0] != "feasible"


def test_conformance_does_not_award_hardware() -> None:
    report = run_platform_conformance()
    assert "KCP-Platform-Planning" in report["awarded"]
    assert "KCP-Platform-Hardware" not in report["awarded"]
    assert report["hardware_conformance"] == "not_awarded"


def test_mcp_lists_profiles_and_does_not_expose_actuation() -> None:
    listed = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = [tool["name"] for tool in listed["result"]["tools"]]
    assert "list_profiles" in names
    assert "revise_recovery" in names
    assert "generate_design" in names
    assert "arm_hardware" not in names
    generated = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "generate_design"}})
    generated_body = json.loads(generated["result"]["content"][0]["text"])
    assert generated_body["ok"] is True
    assert generated_body["physical_execution_proved"] is False
    assert generated_body["selected"]["edits"]
    revised = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "revise_recovery"}})
    body = json.loads(revised["result"]["content"][0]["text"])
    assert body["ok"] is True
    assert body["physical_execution_proved"] is False


def test_the_windowless_launcher_stays_on_loopback() -> None:
    from urllib.request import urlopen

    from klein.studio.launch import serve

    server = serve(0, open_browser=False)
    port = server.server_address[1]
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        assert server.server_address[0] == "127.0.0.1"
        with urlopen(f"http://127.0.0.1:{port}/") as response:
            page = response.read().decode("utf-8")
        assert "Hardware actuation is not enabled" in page
    finally:
        server.shutdown()


def test_studio_serves_an_example_and_refuses_hardware(tmp_path: Path) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), StudioHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        with urlopen(f"http://127.0.0.1:{port}/") as response:
            page = response.read().decode("utf-8")
        assert 'id="canvas"' in page
        assert "Arm hardware" not in page
        with urlopen(f"http://127.0.0.1:{port}/static/app.js") as response:
            script = response.read().decode("utf-8")
        assert "/api/v1/validate" in script
        assert "electrodes" in script
        with urlopen(f"http://127.0.0.1:{port}/api/v1/examples/discrete") as response:
            payload = json.load(response)
        checked = Request(
            f"http://127.0.0.1:{port}/api/v1/validate",
            data=json.dumps({"contract": payload["contract"]}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(checked) as response:
            valid = json.load(response)
        assert valid["ok"] is True
        assert valid["physical_execution_proved"] is False
        broken = Request(
            f"http://127.0.0.1:{port}/api/v1/validate",
            data=json.dumps({"contract": {"schema_version": "nope"}}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(broken) as response:
            invalid = json.load(response)
        assert invalid["ok"] is False
        assert payload["contract"]["profile"] == "klein.profile.discrete.v1"
        request = Request(
            f"http://127.0.0.1:{port}/api/v1/simulate",
            data=json.dumps({"contract": payload["contract"], "operator_ack": True, "realization": "hardware_unvalidated"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            urlopen(request)
            raise AssertionError("hardware realization was accepted")
        except HTTPError as exc:
            refused = json.load(exc)
        assert refused["ok"] is False
        with urlopen(f"http://127.0.0.1:{port}/api/v1/examples/dmf-dead-electrode") as response:
            dead = json.load(response)
        planned = Request(
            f"http://127.0.0.1:{port}/api/v1/plan",
            data=json.dumps({"contract": dead["contract"]}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(planned) as response:
            plan = json.load(response)
        assert plan["status"] == "feasible"
        with urlopen(f"http://127.0.0.1:{port}/api/v1/examples/recovery-corrected") as response:
            recovery = json.load(response)
        corrected = Request(
            f"http://127.0.0.1:{port}/api/v1/simulate",
            data=json.dumps({
                "contract": recovery["contract"],
                "operator_ack": True,
                "realization": "simulated",
                "recover": True,
                "disturb": True,
            }).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(corrected) as response:
            executed = json.load(response)
        assert executed["ok"] is True
        assert executed["physical_execution_proved"] is False
        assert executed["recovery"]["executed"] is True
        assert executed["recovery"]["consumed"]["recovery"] == 2
        assert "recovery" in executed["recovery"]["depleted"]
        with urlopen(f"http://127.0.0.1:{port}/") as response:
            workspace = response.read().decode("utf-8")
        assert "disclosed examiner observations only" in workspace
        StudioHandler.project_dir = tmp_path
        saved = Request(
            f"http://127.0.0.1:{port}/api/v1/projects",
            data=json.dumps({"name": "dead-electrode", "contract": dead["contract"]}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(saved) as response:
            project = json.load(response)
        assert project["ok"] is True
        with urlopen(f"http://127.0.0.1:{port}/api/v1/projects/dead-electrode") as response:
            loaded = json.load(response)
        assert loaded["contract"]["contract_id"] == dead["contract"]["contract_id"]
        foreign = Request(f"http://127.0.0.1:{port}/api/v1/examples", headers={"Host": "evil.example"})
        try:
            urlopen(foreign)
            raise AssertionError("a non-loopback host was accepted")
        except HTTPError as exc:
            assert exc.code == 403
    finally:
        StudioHandler.project_dir = None
        server.shutdown()
