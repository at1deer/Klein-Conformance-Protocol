"""In-process and subprocess backends sharing one host session."""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import IO, Any

from klein.runtime.codec import MAX_MESSAGE_BYTES, decode, encode, hello, hello_ack
from klein.runtime.device import DeviceScenario, ReferenceDevice

MAX_QUEUED_LINES = 32


class InProcessBackend:
    def __init__(self, scenario: DeviceScenario):
        self.device = ReferenceDevice(scenario)
        self.scenario = scenario

    def connect(self) -> dict[str, Any]:
        return hello_ack(self.scenario.backend_id)

    def capabilities(self) -> dict[str, Any]:
        return self.device.capabilities()

    def topology(self) -> dict[str, Any]:
        return self.device.topology()

    def health(self) -> dict[str, Any]:
        return self.device.health()

    def submit(self, message: dict[str, Any]) -> dict[str, Any] | None:
        return self.device.submit(message)

    def observation(self) -> dict[str, Any] | None:
        return self.device.observation()

    def stop(self) -> dict[str, Any]:
        return self.device.stop()

    def reset(self) -> dict[str, Any]:
        return self.device.reset()

    def disturb(self, transitions: dict[str, str]) -> dict[str, Any]:
        return self.device.disturb(transitions)

    def close(self) -> None:
        return None


class _Lines:
    def __init__(self, stream: IO[str]):
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._thread = threading.Thread(target=self._pump, args=(stream,), daemon=True)
        self._thread.start()

    def _pump(self, stream: IO[str]) -> None:
        for line in stream:
            if len(line.encode("utf-8")) > MAX_MESSAGE_BYTES or self._queue.qsize() >= MAX_QUEUED_LINES:
                self._queue.put("")
                break
            self._queue.put(line)
        self._queue.put(None)

    def read(self, timeout: float) -> dict[str, Any]:
        try:
            line = self._queue.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError("backend timed out") from exc
        if line is None:
            raise ConnectionError("backend closed the connection")
        if line == "":
            raise ConnectionError("backend exceeded the message or queue bound")
        return decode(line)


def agent_command(scenario_path: Path) -> list[str]:
    """Command that starts the reference backend.

    A frozen executable is not a Python interpreter, so ``sys.executable -m``
    cannot launch the agent. A real embedded interpreter still can.
    """

    scenario = str(scenario_path)
    if getattr(sys, "frozen", False):
        name = "klein-backend.exe" if sys.platform == "win32" else "klein-backend"
        candidates = [Path(sys.executable).with_name(name)]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / name)
        for candidate in candidates:
            if candidate.is_file():
                return [str(candidate), scenario]
        raise RuntimeError("the frozen application does not contain klein-backend")
    executable = Path(sys.executable)
    if executable.name.lower() not in {"python", "python3", "python.exe", "python3.exe", "pythonw.exe"}:
        for sibling_name in ("python.exe", "python3.exe", "python", "python3"):
            sibling = executable.with_name(sibling_name)
            if sibling.is_file():
                executable = sibling
                break
    return [str(executable), "-m", "klein.runtime.agent", scenario]


class SubprocessBackend:
    def __init__(self, scenario_path: Path, command: list[str] | None = None):
        self.scenario_path = scenario_path
        argv = command if command is not None else agent_command(scenario_path)
        self.proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        if self.proc.stdin is None or self.proc.stdout is None:
            raise ConnectionError("backend pipes were not created")
        self._stdin = self.proc.stdin
        self._lines = _Lines(self.proc.stdout)

    def connect(self) -> dict[str, Any]:
        self._send(hello("kcp-host", "host"))
        reply = self._lines.read(2)
        if reply.get("type") != "hello_ack":
            raise ConnectionError("backend hello was rejected")
        return reply

    def capabilities(self) -> dict[str, Any]:
        return self._request("capabilities_query")

    def topology(self) -> dict[str, Any]:
        return self._request("topology_query")

    def health(self) -> dict[str, Any]:
        return self._request("health_query")

    def submit(self, message: dict[str, Any]) -> dict[str, Any] | None:
        self._send(message)
        try:
            return self._lines.read(message.get("timeout_ms", 1000) / 1000)
        except TimeoutError:
            return None

    def observation(self) -> dict[str, Any] | None:
        return self._request("observe_query")

    def stop(self) -> dict[str, Any]:
        return self._request("stop")

    def reset(self) -> dict[str, Any]:
        return self._request("reset")

    def disturb(self, transitions: dict[str, str]) -> dict[str, Any]:
        self._send({"v": 1, "type": "disturb", "corr": 1, "transitions": transitions})
        reply = self._lines.read(2)
        if reply.get("type") != "ack" or reply.get("status") != "applied":
            raise ConnectionError("backend refused the disturbance")
        observed = self.observation()
        if not isinstance(observed, dict):
            raise ConnectionError("disturbance produced no observation")
        return observed

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def _request(self, kind: str) -> dict[str, Any]:
        self._send({"v": 1, "type": kind, "corr": 1})
        return self._lines.read(2)

    def _send(self, message: dict[str, Any]) -> None:
        self._stdin.write(encode(message))
        self._stdin.flush()
