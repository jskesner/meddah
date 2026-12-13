"""Wire protocol versioning, hashing, and JSON-RPC 2.0 codec (ADR-0085 / ADR-0058)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import cast

from pydantic import BaseModel, ValidationError

from app.multiplayer.contracts import (
    FORBIDDEN_GUEST_MUTATION_FIELDS,
    PROTOCOL_VERSION,
    JsonRpcError,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcResponse,
)


def parse_protocol_version(version: str) -> tuple[int, int]:
    """Parse a strict 'MAJOR.MINOR' protocol version string into an integer pair."""
    parts = version.strip().split(".")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise ValueError(
            f"Malformed protocol_version {version!r}; expected 'MAJOR.MINOR' (e.g. '1.0')."
        )
    return int(parts[0]), int(parts[1])


def check_protocol_compatibility(
    client_version: str,
    server_version: str = PROTOCOL_VERSION,
) -> tuple[bool, bool, str]:
    """Check MAJOR.MINOR compatibility returning (accepted, minor_drift, detail)."""
    client_major, client_minor = parse_protocol_version(client_version)
    server_major, server_minor = parse_protocol_version(server_version)
    if client_major != server_major:
        return (
            False,
            False,
            (
                f"Protocol major mismatch: client {client_version} vs server {server_version}; "
                "please upgrade client/server."
            ),
        )
    if client_minor != server_minor:
        return (True, True, "minor version drift tolerated")
    return (True, False, "ok")


def compute_canonical_hash(payload: BaseModel | Mapping[str, object]) -> str:
    """Compute a deterministic SHA-256 hex digest over sorted-key JSON."""
    raw_obj: object = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
    serialized = json.dumps(raw_obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def find_forbidden_guest_fields(params: object) -> tuple[str, ...]:
    """Recursively detect forbidden authoritative state keys inside guest RPC payloads."""
    found: set[str] = set()

    def _walk(node: object) -> None:
        if isinstance(node, Mapping):
            mapping_node = cast(Mapping[object, object], node)
            for raw_key, val in mapping_node.items():
                key = str(raw_key)
                if key in FORBIDDEN_GUEST_MUTATION_FIELDS:
                    found.add(key)
                _walk(val)
        elif isinstance(node, Sequence) and not isinstance(node, (str, bytes, bytearray)):
            for item in node:
                _walk(item)

    _walk(params)
    return tuple(sorted(found))


def decode_jsonrpc_request(raw: str | Mapping[str, object]) -> JsonRpcRequest:
    """Decode and validate a JSON-RPC 2.0 request from JSON text or a mapping."""
    data: object
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Malformed JSON-RPC payload: {exc}") from exc
    else:
        data = dict(raw)

    if not isinstance(data, Mapping):
        raise ValueError("JSON-RPC request must be a JSON object.")

    try:
        return JsonRpcRequest.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Invalid JSON-RPC 2.0 request: {exc}") from exc


def encode_jsonrpc_message(
    message: JsonRpcRequest | JsonRpcResponse | JsonRpcNotification,
) -> str:
    """Serialize a JSON-RPC 2.0 message canonically, omitting unset optional envelopes."""
    payload = message.model_dump(mode="json", exclude_none=True)
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def make_jsonrpc_result(
    req_id: str | int | None,
    result: Mapping[str, object],
) -> JsonRpcResponse:
    """Construct a successful JSON-RPC 2.0 response frame."""
    return JsonRpcResponse(id=req_id, result=dict(result), error=None)


def make_jsonrpc_error(
    req_id: str | int | None,
    code: int,
    message: str,
    *,
    data: Mapping[str, object] | None = None,
) -> JsonRpcResponse:
    """Construct a failed JSON-RPC 2.0 response frame."""
    return JsonRpcResponse(
        id=req_id,
        result=None,
        error=JsonRpcError(
            code=code,
            message=message,
            data=dict(data) if data is not None else None,
        ),
    )


def make_jsonrpc_notification(
    method: str,
    params: Mapping[str, object],
) -> JsonRpcNotification:
    """Construct a one-way JSON-RPC 2.0 notification frame."""
    return JsonRpcNotification(method=method, params=dict(params))
