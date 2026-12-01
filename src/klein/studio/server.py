"""Local Klein Studio.

The browser talks only to this process. Planning and execution go through
the same API as the command line. The server binds to loopback.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from klein.platform import api
from klein.profiles.dmf.laboratory import nominal_line
from klein.profiles.laboratory import (
    dead_electrode,
    locked_transfer,
    occupied_pair,
    uncertain_observation,
)
from klein.profiles.reference import mechanical_contract
from klein.transition.examples import conventional_probe, recovery_contract

STATIC = Path(__file__).resolve().parent / "static"
EXAMPLES = {
    "discrete": conventional_probe,
    "mechanical": mechanical_contract,
    "dmf": nominal_line,
    "recovery-ambiguous": lambda: recovery_contract(separate=False, reserve=1),
    "recovery-corrected": lambda: recovery_contract(separate=True, reserve=2),
    "dmf-dead-electrode": dead_electrode,
    "dmf-uncertain": uncertain_observation,
    "dmf-occupied": occupied_pair,
    "mechanical-lock": locked_transfer,
}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="klein-studio")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--projects", type=Path, default=None)
    args = parser.parse_args(argv)
    StudioHandler.project_dir = args.projects
    server = ThreadingHTTPServer(("127.0.0.1", args.port), StudioHandler)
    print(f"Klein Studio at http://127.0.0.1:{args.port}  (simulation only; hardware actuation is not enabled)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


class StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    project_dir: Path | None = None
    experiment: dict[str, Any] | None = None

    def _loopback(self) -> bool:
        host = self.headers.get("Host", "")
        if host and not host.startswith(("127.0.0.1", "localhost", "[::1]")):
            self._json(403, {"ok": False, "error": "studio accepts only loopback"})
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        if not self._loopback():
            return
        path = urlparse(self.path).path
        if path in {"/", "/index.html"}:
            self._file(STATIC / "index.html", "text/html; charset=utf-8")
            return
        if path == "/first-contact":
            self._file(STATIC / "first-contact.html", "text/html; charset=utf-8")
            return
        if path == "/api/v1/first-contact":
            self._show_experiment()
            return
        if path == "/api/v1/first-contact/export":
            self._export_experiment()
            return
        if path.startswith("/static/"):
            name = path.removeprefix("/static/")
            target = (STATIC / name).resolve()
            if STATIC.resolve() not in target.parents and target != STATIC.resolve():
                self._json(404, {"ok": False, "error": "not found"})
                return
            kind = "text/css; charset=utf-8" if target.suffix == ".css" else "text/javascript; charset=utf-8"
            self._file(target, kind)
            return
        if path == "/api/v1/examples":
            self._json(200, {"ok": True, "examples": sorted(EXAMPLES)})
            return
        if path.startswith("/api/v1/examples/"):
            name = path.removeprefix("/api/v1/examples/")
            builder = EXAMPLES.get(name)
            if builder is None:
                self._json(404, {"ok": False, "error": "unknown example"})
                return
            self._json(200, {"ok": True, "contract": builder().model_dump(mode="json")})
            return
        if path.startswith("/api/v1/projects/"):
            self._read_project(path.removeprefix("/api/v1/projects/"))
            return
        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._loopback():
            return
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0"))
        if length > 1_000_000:
            self._json(413, {"ok": False, "error": "request too large"})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json(400, {"ok": False, "error": "malformed JSON"})
            return
        if path == "/api/v1/validate":
            self._validate(body)
            return
        if path == "/api/v1/design":
            self._design(body)
            return
        if path == "/api/v1/import-table":
            self._import_table(body)
            return
        if path == "/api/v1/plan":
            self._plan(body)
            return
        if path == "/api/v1/simulate":
            self._simulate(body)
            return
        if path == "/api/v1/projects":
            self._write_project(body)
            return
        if path.startswith("/api/v1/first-contact/"):
            self._first_contact(path.removeprefix("/api/v1/first-contact/"), body)
            return
        self._json(404, {"ok": False, "error": "not found"})

    def log_message(self, fmt: str, *args: Any) -> None:
        return None

    def _import_table(self, body: dict[str, Any]) -> None:
        import csv
        import io

        from klein.ingest.fsm import contract_from_rows

        text = body.get("csv")
        if not isinstance(text, str) or not text.strip():
            self._json(400, {"ok": False, "error": "csv is required", "physical_execution_proved": False})
            return
        rows = list(csv.DictReader(io.StringIO(text)))
        try:
            contract = contract_from_rows(
                rows,
                contract_id=str(body.get("contract_id") or "imported-table"),
                profile="klein.profile.imported.v1",
            )
        except (KeyError, ValueError) as exc:
            self._json(200, {"ok": False, "error": str(exc)[:300], "physical_execution_proved": False})
            return
        self._json(
            200,
            {
                "ok": True,
                "contract": contract.model_dump(mode="json"),
                "physical_execution_proved": False,
                "measurement": False,
            },
        )

    def _design(self, body: dict[str, Any]) -> None:
        from klein.ai.generate import generate_design
        from klein.transition.model import TransitionContract

        raw = body.get("contract")
        if not isinstance(raw, dict):
            self._json(400, {"ok": False, "error": "contract is required", "physical_execution_proved": False})
            return
        try:
            report = generate_design(TransitionContract.model_validate(raw))
        except ValueError as exc:
            self._json(200, {"ok": False, "error": str(exc)[:300], "physical_execution_proved": False})
            return
        self._json(200, report)

    def _validate(self, body: dict[str, Any]) -> None:
        from klein.transition.model import TransitionContract

        contract = body.get("contract")
        if not isinstance(contract, dict):
            self._json(400, {"ok": False, "error": "contract is required", "physical_execution_proved": False})
            return
        try:
            TransitionContract.model_validate(contract)
        except ValueError as exc:
            self._json(200, {"ok": False, "error": str(exc)[:300], "physical_execution_proved": False})
            return
        self._json(200, {"ok": True, "physical_execution_proved": False})

    def _plan(self, body: dict[str, Any]) -> None:
        import tempfile

        contract = body.get("contract")
        if not isinstance(contract, dict):
            self._json(400, {"ok": False, "error": "contract is required"})
            return
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contract.json"
            path.write_text(json.dumps(contract), encoding="utf-8")
            result = api.plan_path(path)
        result.pop("certificate", None)
        self._json(200, result)

    def _simulate(self, body: dict[str, Any]) -> None:
        import tempfile

        from klein.profiles.reference import discrete_implementation
        from klein.transition.compiler import compile_executable
        from klein.transition.model import (
            ImplementationMap,
            TransitionCertificate,
            TransitionContract,
        )
        from klein.transition.planner import solve_contract

        if body.get("operator_ack") is not True:
            self._json(400, {"ok": False, "error": "simulation requires operator_ack"})
            return
        if body.get("realization") not in {None, "simulated"}:
            self._json(400, {"ok": False, "error": "Studio simulation does not arm hardware"})
            return
        recover = body.get("recover") is True
        disturb = recover and body.get("disturb") is True
        try:
            contract = TransitionContract.model_validate(body["contract"])
            solved = solve_contract(contract)
            implementation = discrete_implementation(contract)
            if contract.profile != implementation.profile:
                implementation = ImplementationMap.model_validate(
                    {**implementation.model_dump(mode="json"), "profile": contract.profile, "backend_id": "studio-simulator"}
                )
            executable = compile_executable(contract, TransitionCertificate.model_validate(solved.certificate.model_dump(mode="json")), implementation)
        except (ValueError, KeyError) as exc:
            self._json(200, {"ok": False, "exit_code": 1, "error": str(exc)[:300]})
            return
        with tempfile.TemporaryDirectory() as directory:
            result = api.execute(
                contract,
                executable,
                Path(directory),
                backend="inprocess",
                true_initial=str(body.get("initial") or contract.initial[0]),
                operator_ack=True,
                certificate=solved.certificate,
                recover=recover,
                disturb=disturb,
            )
        self._json(200, result)

    def _project_path(self, name: str) -> Path | None:
        if self.project_dir is None:
            self._json(400, {"ok": False, "error": "project directory is not configured"})
            return None
        if not name or any(character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for character in name):
            self._json(400, {"ok": False, "error": "project name is not portable"})
            return None
        return self.project_dir / f"{name}.json"

    def _write_project(self, body: dict[str, Any]) -> None:
        path = self._project_path(str(body.get("name", "")))
        if path is None:
            return
        contract = body.get("contract")
        if not isinstance(contract, dict):
            self._json(400, {"ok": False, "error": "contract is required"})
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(contract, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self._json(200, {"ok": True, "path": path.name, "physical_execution_proved": False})

    def _read_project(self, name: str) -> None:
        path = self._project_path(name)
        if path is None:
            return
        if not path.is_file():
            self._json(404, {"ok": False, "error": "project not found"})
            return
        self._json(200, {"ok": True, "contract": json.loads(path.read_text(encoding="utf-8"))})

    def _file(self, path: Path, content_type: str) -> None:
        if not path.exists():
            self._json(404, {"ok": False, "error": "missing studio file"})
            return
        payload = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _show_experiment(self) -> None:
        record = StudioHandler.experiment
        if record is None:
            self._json(
                200,
                {
                    "ok": True,
                    "record": None,
                    "physical_execution_proved": False,
                    "verified_physical_execution": False,
                    "hardware_attested": False,
                },
            )
            return
        self._publish(record)

    def _export_experiment(self) -> None:
        record = StudioHandler.experiment
        if record is None:
            self._json(404, {"ok": False, "error": "no experiment is open", "physical_execution_proved": False})
            return
        from klein.first_contact.physical import assess

        self._json(200, {"record": record, "assessment": assess(record)}, attachment="first-contact-record.json")

    def _first_contact(self, action: str, body: dict[str, Any]) -> None:
        from klein.first_contact.physical import (
            CRITERION_SCHEMA,
            PhysicalRecordError,
            add_gap,
            add_initial_orientation,
            add_observation,
            add_recovery,
            close_record,
            declare_instrument,
            mark_interrupted,
            new_session,
        )

        try:
            record = self._apply_first_contact(
                action,
                body,
                criterion_schema=CRITERION_SCHEMA,
                new_session=new_session,
                add_initial_orientation=add_initial_orientation,
                add_observation=add_observation,
                add_gap=add_gap,
                add_recovery=add_recovery,
                close_record=close_record,
                declare_instrument=declare_instrument,
                mark_interrupted=mark_interrupted,
            )
        except PhysicalRecordError as exc:
            self._json(
                200,
                {
                    "ok": False,
                    "error": str(exc),
                    "physical_execution_proved": False,
                    "verified_physical_execution": False,
                    "hardware_attested": False,
                },
            )
            return
        if record is None:
            return
        StudioHandler.experiment = record
        self._publish(record)

    def _apply_first_contact(self, action: str, body: dict[str, Any], **ops: Any) -> dict[str, Any] | None:
        from klein.first_contact.physical import PhysicalRecordError

        def produced(value: Any) -> dict[str, Any]:
            if not isinstance(value, dict):
                raise PhysicalRecordError("the physical record was not produced")
            return value

        if action == "start":
            statement = body.get("statement")
            count = body.get("pulse_count")
            if not isinstance(statement, str) or not statement.strip():
                raise PhysicalRecordError("the criterion statement must be declared")
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise PhysicalRecordError("criterion pulse_count must be a non-negative integer")
            agree = body.get("orientation_must_agree")
            synthetic = body.get("synthetic")
            if not isinstance(agree, bool) or not isinstance(synthetic, bool):
                raise PhysicalRecordError("synthetic and orientation_must_agree must be declared")
            return produced(ops["new_session"](
                apparatus_id=str(body.get("apparatus_id") or "tipping-bucket"),
                session_id=str(body.get("session_id") or ""),
                synthetic=synthetic,
                criterion={
                    "schema_version": ops["criterion_schema"],
                    "statement": statement.strip(),
                    "pulse_count": count,
                    "orientation_must_agree": agree,
                },
            ))
        record = StudioHandler.experiment
        if record is None:
            self._json(200, {"ok": False, "error": "no experiment is open", "physical_execution_proved": False})
            return None
        if action == "orientation":
            return produced(ops["add_initial_orientation"](record, body.get("observation")))
        if action == "observation":
            return produced(ops["add_observation"](record, body.get("observation")))
        if action == "import":
            rows = body.get("observations")
            if not isinstance(rows, list) or not rows:
                raise PhysicalRecordError("imported observations are required")
            updated = record
            for row in rows:
                updated = produced(ops["add_observation"](updated, row))
            return updated
        if action == "gap":
            return produced(ops["add_gap"](record, body))
        if action == "recovery":
            return produced(ops["add_recovery"](record, body))
        if action == "interrupt":
            return produced(ops["mark_interrupted"](record))
        if action == "evaluate":
            return produced(ops["close_record"](record))
        if action == "instrument":
            return produced(ops["declare_instrument"](record, body.get("instrument")))
        self._json(404, {"ok": False, "error": "not found"})
        return None

    def _publish(self, record: dict[str, Any]) -> None:
        from klein.first_contact.physical import assess

        self._json(200, {"ok": True, "record": record, **assess(record)})

    def _json(self, status: int, payload: dict[str, Any], *, attachment: str | None = None) -> None:
        data = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    raise SystemExit(main())
