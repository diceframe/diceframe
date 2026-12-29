"""Canonical JSON payload codec and envelope validation (ABI v1 §3, §4).

Only integers are allowed in payloads (no floats, including non-integer
numeric literals such as ``1.0`` / ``1e3``; no ``NaN`` / ``Infinity``).
Objects must not repeat keys, and bytes accepted from a guest must already be
in canonical form (sorted keys, compact separators, no trailing newline).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from ..mechanics_manifest import MECHANICS_HOOKS
from .diagnostics import MechanicsRuntimeError
from .limits import (
    API_VERSION,
    MAX_ACTIONS,
    MAX_EFFECTS,
    MAX_JSON_DEPTH,
    MAX_SAFE_INTEGER,
    MAX_STATE_WRITES,
)

REQUEST_FIELDS = frozenset({"api_version", "hook", "pack", "context", "state", "input"})
RESPONSE_OK_FIELDS = frozenset({"ok", "effects", "state", "view", "derived", "actions"})
RESPONSE_ERROR_FIELDS = frozenset({"ok", "error"})
HOOK_RESPONSE_FIELDS: dict[str, frozenset[str]] = {
    "derive": frozenset({"ok", "derived", "view"}),
    "available_actions": frozenset({"ok", "actions", "view"}),
    "resolve": frozenset({"ok", "effects", "state", "view"}),
    "on_event": frozenset({"ok", "effects", "state", "view"}),
}
GUEST_ERROR_FIELDS = frozenset({"code", "message_key"})
GUEST_ERROR_CODE_RE = re.compile(r"\A[a-z][a-z0-9_]{2,63}\Z")
GUEST_MESSAGE_KEY_RE = re.compile(r"\A[a-z0-9][a-z0-9._:-]{0,127}\Z")


def _payload_invalid(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_payload_invalid", detail)


def _check_json_value(value: Any, depth: int = 0) -> None:
    if depth > MAX_JSON_DEPTH:
        raise _payload_invalid("payload nesting exceeds the depth limit")
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        if value > MAX_SAFE_INTEGER or value < -MAX_SAFE_INTEGER:
            raise _payload_invalid("integer outside the +/- (2^53 - 1) range")
        return
    if isinstance(value, float):
        raise MechanicsRuntimeError(
            "mechanics_payload_float_forbidden",
            "payload contains a floating-point number",
        )
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise _payload_invalid("string is not valid UTF-8") from exc
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _check_json_value(item, depth + 1)
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise _payload_invalid("object keys must be strings")
            try:
                key.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise _payload_invalid("object key is not valid UTF-8") from exc
            _check_json_value(item, depth + 1)
        return
    raise _payload_invalid(f"unsupported payload value type: {type(value).__name__}")


def canonical_json(
    value: Any,
    *,
    max_bytes: int | None = None,
) -> bytes:
    """Encode ``value`` as canonical JSON bytes, enforcing the integer-only rule."""

    _check_json_value(value)
    try:
        text = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise _payload_invalid("value is not JSON-serializable") from exc
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise _payload_invalid("payload is not valid UTF-8") from exc
    if max_bytes is not None and len(data) > max_bytes:
        raise MechanicsRuntimeError(
            "mechanics_payload_too_large",
            f"payload {len(data)} bytes exceeds the {max_bytes} byte limit",
        )
    return data


def _reject_float(text: str) -> Any:
    raise MechanicsRuntimeError(
        "mechanics_payload_float_forbidden",
        "payload contains a non-integer numeric literal",
    )


def _reject_constant(text: str) -> Any:
    raise _payload_invalid(f"non-standard numeric constant is forbidden: {text}")


def _unique_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _payload_invalid("object repeats a key")
        result[key] = value
    return result


def decode_canonical_json(
    data: bytes,
    *,
    max_bytes: int | None = None,
) -> Any:
    """Parse canonical JSON bytes or fail closed with a stable code."""

    if not isinstance(data, (bytes, bytearray)):
        raise _payload_invalid("payload must be bytes")
    raw = bytes(data)
    if not raw:
        raise _payload_invalid("payload is empty")
    if max_bytes is not None and len(raw) > max_bytes:
        raise MechanicsRuntimeError(
            "mechanics_payload_too_large",
            f"payload {len(raw)} bytes exceeds the {max_bytes} byte limit",
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _payload_invalid("payload is not valid UTF-8") from exc
    try:
        value = json.loads(
            text,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
            object_pairs_hook=_unique_object_pairs,
        )
    except MechanicsRuntimeError:
        raise
    except RecursionError as exc:
        raise _payload_invalid("payload nesting exceeds the depth limit") from exc
    except ValueError as exc:
        raise _payload_invalid("payload is not valid JSON") from exc
    canonical = canonical_json(value, max_bytes=max_bytes)
    if canonical != raw:
        raise _payload_invalid("payload is not canonical JSON")
    return value


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise _payload_invalid(f"{label} must be an object")
    return value


def validate_request(value: Any) -> Mapping[str, Any]:
    """Validate the closed request envelope; returns the mapping."""

    request = _require_mapping(value, "request")
    unknown = sorted(set(request) - REQUEST_FIELDS)
    if unknown:
        raise _payload_invalid("request has unknown top-level keys")
    missing = sorted(REQUEST_FIELDS - set(request))
    if missing:
        raise _payload_invalid("request is missing required top-level keys")
    api_version = request.get("api_version")
    if not isinstance(api_version, int) or isinstance(api_version, bool):
        raise _payload_invalid("api_version must be an integer")
    if api_version != API_VERSION:
        raise MechanicsRuntimeError(
            "mechanics_unsupported_api_version",
            f"api_version {api_version} is not supported",
        )
    hook = request.get("hook")
    if not isinstance(hook, str) or hook not in MECHANICS_HOOKS:
        raise MechanicsRuntimeError(
            "mechanics_unknown_hook",
            "hook is not in the closed v1 hook set",
        )
    _require_mapping(request.get("pack"), "pack")
    _require_mapping(request.get("context"), "context")
    _require_mapping(request.get("state"), "state")
    _require_mapping(request.get("input"), "input")
    return request


def _validate_mapping_list(
    response: Mapping[str, Any],
    key: str,
    max_items: int,
) -> None:
    if key not in response:
        return
    items = response[key]
    if not isinstance(items, list):
        raise _payload_invalid(f"response.{key} must be an array")
    if len(items) > max_items:
        raise _payload_invalid(f"response.{key} exceeds the {max_items} item limit")
    for item in items:
        if not isinstance(item, Mapping):
            raise _payload_invalid(f"response.{key} items must be objects")


def validate_response(value: Any) -> Mapping[str, Any]:
    """Validate the closed response envelope (including guest error shape)."""

    response = _require_mapping(value, "response")
    ok = response.get("ok")
    if not isinstance(ok, bool):
        raise _payload_invalid("response.ok must be a boolean")
    if ok:
        unknown = sorted(set(response) - RESPONSE_OK_FIELDS)
        if unknown:
            raise _payload_invalid("response has unknown top-level keys")
        _validate_mapping_list(response, "effects", MAX_EFFECTS)
        _validate_mapping_list(response, "state", MAX_STATE_WRITES)
        _validate_mapping_list(response, "actions", MAX_ACTIONS)
        if "derived" in response and not isinstance(response["derived"], Mapping):
            raise _payload_invalid("response.derived must be an object")
        if "view" in response and not isinstance(response["view"], Mapping):
            raise _payload_invalid("response.view must be an object")
        return response
    if set(response) != RESPONSE_ERROR_FIELDS:
        raise _payload_invalid("error response must contain only ok and error")
    error = _require_mapping(response.get("error"), "error")
    if set(error) - GUEST_ERROR_FIELDS:
        raise _payload_invalid("error has unknown fields")
    code = error.get("code")
    if not isinstance(code, str) or not GUEST_ERROR_CODE_RE.fullmatch(code):
        raise _payload_invalid("error.code does not match the guest code syntax")
    if "message_key" in error:
        message_key = error["message_key"]
        if not isinstance(message_key, str) or not GUEST_MESSAGE_KEY_RE.fullmatch(message_key):
            raise _payload_invalid("error.message_key does not match the message key syntax")
    return response


def validate_hook_response_fields(hook: str, response: Mapping[str, Any]) -> None:
    """Reject response fields outside the hook's closed output set (L3c)."""

    allowed = HOOK_RESPONSE_FIELDS.get(hook)
    if allowed is None:
        raise MechanicsRuntimeError(
            "mechanics_unknown_hook",
            "hook is not in the closed v1 hook set",
        )
    if response.get("ok") is not True:
        return
    unknown = sorted(set(response) - allowed)
    if unknown:
        raise _payload_invalid(
            f"response for hook {hook!r} carries forbidden fields: {', '.join(unknown)}"
        )


__all__ = [
    "GUEST_ERROR_CODE_RE",
    "GUEST_ERROR_FIELDS",
    "GUEST_MESSAGE_KEY_RE",
    "HOOK_RESPONSE_FIELDS",
    "REQUEST_FIELDS",
    "RESPONSE_ERROR_FIELDS",
    "RESPONSE_OK_FIELDS",
    "canonical_json",
    "decode_canonical_json",
    "validate_hook_response_fields",
    "validate_request",
    "validate_response",
]
