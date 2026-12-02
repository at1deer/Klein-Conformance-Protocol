"""KCP device wire v1 codecs.

Messages are UTF-8 JSON lines. The codec rejects duplicate keys, non-finite
numbers, and unsupported versions. It does not depend on the planner.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from klein.common.hashing import parse_ijson

WIRE_VERSION = 1
PROTOCOL = "kcp.wire.v1"
MAX_MESSAGE_BYTES = 65_536


class WireError(ValueError):
    def __init__(self, message: str):
        super().__init__(message)
        self.error_code = "WIRE_INVALID"


class _Msg(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    v: int
    type: str
    corr: int | None = None


def encode(message: dict[str, Any]) -> str:
    if message.get("v") != WIRE_VERSION or not isinstance(message.get("type"), str):
        raise WireError("message requires v=1 and a type")
    encoded = json.dumps(message, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    if len(encoded.encode("utf-8")) > MAX_MESSAGE_BYTES:
        raise WireError("message exceeds 65536 bytes")
    return encoded


def decode(line: str) -> dict[str, Any]:
    if len(line.encode("utf-8")) > MAX_MESSAGE_BYTES:
        raise WireError("message exceeds 65536 bytes")
    try:
        value = parse_ijson(line)
    except (UnicodeError, ValueError) as exc:
        raise WireError(str(exc)[:200]) from exc
    if not isinstance(value, dict):
        raise WireError("wire message must be an object")
    try:
        _Msg.model_validate({"v": value.get("v"), "type": value.get("type"), "corr": value.get("corr")})
    except ValidationError as exc:
        raise WireError(str(exc)[:200]) from exc
    if value["v"] != WIRE_VERSION:
        raise WireError(f"unsupported wire version {value['v']}")
    return value


def hello(agent: str, backend_id: str) -> dict[str, Any]:
    return {"v": 1, "type": "hello", "agent": agent, "backend_id": backend_id, "protocols": [PROTOCOL]}


def hello_ack(backend_id: str) -> dict[str, Any]:
    return {
        "v": 1,
        "type": "hello_ack",
        "backend_id": backend_id,
        "selected_protocol": PROTOCOL,
        "corr": 0,
    }


class Submit(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    v: int = 1
    type: str = "submit"
    corr: int = Field(ge=1)
    exec_id: str
    operation: str
    args: dict[str, str | int | bool] = Field(default_factory=dict)
    idempotent: bool = False
    safe_to_retry: bool = False
    timeout_ms: int = Field(default=1000, ge=1, le=60_000)
