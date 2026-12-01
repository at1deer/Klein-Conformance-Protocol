"""A declared table becomes a contract. It does not become a measurement."""

from __future__ import annotations

from pathlib import Path

from klein.ingest.fsm import contract_from_csv, contract_from_fsm
from klein.transition.planner import solve_contract

CSV = Path("examples/ingest/latch.csv")
FSM = Path("examples/ingest/latch.fsm.json")


def test_studio_imports_a_declared_table() -> None:
    import json
    import threading
    from http.server import ThreadingHTTPServer
    from urllib.request import Request, urlopen

    from klein.studio.server import StudioHandler

    server = ThreadingHTTPServer(("127.0.0.1", 0), StudioHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_address[1]}/api/v1/import-table",
            data=json.dumps({"csv": CSV.read_text(encoding="utf-8"), "contract_id": "csv-latch"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request) as response:
            payload = json.load(response)
        assert payload["ok"] is True
        assert payload["measurement"] is False
        assert payload["physical_execution_proved"] is False
        assert payload["contract"]["contract_id"] == "csv-latch"
    finally:
        server.shutdown()


def test_the_latch_table_plans_and_stays_a_model() -> None:
    from_csv = contract_from_csv(CSV, contract_id="csv-latch", profile="klein.profile.imported.v1")
    from_fsm = contract_from_fsm(FSM)
    for contract in (from_csv, from_fsm):
        assert contract.physical_execution_proved is False
        assert "not a measurement" in contract.notes
        solved = solve_contract(contract)
        assert solved.certificate.status == "feasible"
        assert solved.certificate.physical_execution_proved is False
