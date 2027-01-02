"""Minimal pure-data DTOs, validation limits, and authorization checks for external runtime extension types.

Neutral ruleset-layer contract:
- never trusts a provider's self-reported identity over the host's authoritative binding;
- never lets a provider widen host byte/record/depth limits;
- separates "declared support" (negotiation) from "execution authorization" (per-game/per-call grant);
- forwards only whitelisted pure JSON DTOs — never host file paths, secrets, or live Python objects.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import itertools
import json
import math
from typing import Any

from src.content_modules.refs import (
    CONTENT_KIND_REGISTRY,
    RESERVED_CUSTOM_KIND_NAMES,
    is_custom_kind_name,
    validate_content_record_id,
)
from src.ruleset_contract_version import parse_contract_version

NEGOTIATE_EXTENSION_TYPES_OP = "negotiate_extension_types"
VALIDATE_DEFINITIONS_OP = "validate_definitions"
PREPARE_EXTENSION_CONTEXT_OP = "prepare_extension_context"
RELEASE_EXTENSION_CONTEXT_OP = "release_extension_context"

MAX_NEGOTIATED_KINDS = 32
MAX_DEFINITION_RECORDS = 64
MAX_DEFINITION_BYTES = 32 * 1024
MAX_PAYLOAD_BYTES = 128 * 1024
MAX_JSON_DEPTH = 12
MAX_SOURCE_ID_CHARS = 128
MAX_DIAGNOSTICS = 32
MAX_DIAGNOSTIC_CODE_CHARS = 64
MAX_DIAGNOSTIC_MESSAGE_CHARS = 256
MAX_RECORD_ID_CHARS = 128
MAX_SCOPED_CONTEXTS = 64
MAX_CONTEXT_HANDLE_CHARS = 128
MAX_CONTENT_DIGEST_CHARS = 128
MAX_OVERRIDE_SCAN_DEPTH = 32

_ALLOWED_PREPARE_RESPONSE_KEYS = frozenset({
    "runtime_id",
    "runtime_version",
    "game_scope",
    "content_digest",
    "handle",
})
_RESERVED_CLIENT_EXTENSION_KEYS = frozenset({
    "extension_context",
    "context_handle",
    "definition_payload",
    "extension_records",
    "__extension_definitions__",
})

_ALLOWED_NEGOTIATION_KEYS = frozenset({
    "runtime_id",
    "runtime_version",
    "contract_version",
    "supported",
    "ok",
    "kinds",
    "reason",
})
_ALLOWED_VALIDATION_RESPONSE_KEYS = frozenset({
    "runtime_id",
    "runtime_version",
    "ok",
    "accepted_ids",
    "diagnostics",
})
_ALLOWED_DIAGNOSTIC_KEYS = frozenset({"code", "message", "record_id"})
_ALLOWED_KIND_SPEC_KEYS = frozenset({"kind", "schema_version", "max_records", "max_record_bytes"})
_FORBIDDEN_DATA_KEYS = frozenset({
    "path",
    "file_path",
    "filepath",
    "root_dir",
    "directory",
    "absolute_path",
    "abs_path",
    "local_path",
    "secret",
    "token",
    "api_key",
    "password",
    "credential",
})


@dataclass(frozen=True, slots=True)
class ExtensionKindSpec:
    """Host-clamped specification of one negotiated custom content kind."""

    kind: str
    schema_version: int
    max_records: int = MAX_DEFINITION_RECORDS
    max_record_bytes: int = MAX_DEFINITION_BYTES


@dataclass(frozen=True, slots=True)
class ExternalTypeNegotiation:
    """Result of negotiating optional custom-kind support with a remote runtime."""

    supported: bool
    runtime_id: str
    runtime_version: int
    contract_version: int
    kinds: tuple[ExtensionKindSpec, ...] = ()
    reason: str = ""

    def spec_for(self, kind: str) -> ExtensionKindSpec | None:
        if not self.supported:
            return None
        for spec in self.kinds:
            if spec.kind == kind:
                return spec
        return None


@dataclass(frozen=True, slots=True)
class DefinitionAuthorization:
    """Explicit host-side authorization required before forwarding any extension records."""

    authorized: bool
    target_runtime_id: str
    selected_package_ids: frozenset[str]
    allowed_kinds: frozenset[str]
    source_package_id: str
    owner_runtime_id: str


@dataclass(frozen=True, slots=True)
class ScopedExtensionContext:
    """Bounded host-owned handle binding validated records to one game scope and process generation."""

    game_scope: str
    handle: str
    content_digest: str
    generation: int
    kind: str
    source_package_id: str
    accepted_ids: frozenset[str]


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _validate_custom_kind(raw_kind: Any) -> str | None:
    if not is_custom_kind_name(raw_kind):
        return None
    kind = str(raw_kind)
    if CONTENT_KIND_REGISTRY.supports(kind) or kind in RESERVED_CUSTOM_KIND_NAMES:
        return None
    return kind


def normalize_negotiation_response(
    raw: Any,
    *,
    expected_runtime_id: str,
    expected_runtime_version: int,
    expected_contract_version: int,
) -> ExternalTypeNegotiation:
    """Validate and clamp a remote ``negotiate_extension_types`` result (fail closed)."""

    def _reject(reason: str) -> ExternalTypeNegotiation:
        return ExternalTypeNegotiation(
            supported=False,
            runtime_id=expected_runtime_id,
            runtime_version=expected_runtime_version,
            contract_version=expected_contract_version,
            kinds=(),
            reason=reason,
        )

    if not isinstance(raw, dict):
        return _reject("malformed_response")
    if set(raw) - _ALLOWED_NEGOTIATION_KEYS:
        return _reject("malformed_response")
    if "ok" in raw and raw["ok"] is not True:
        return _reject("malformed_response")
    if "supported" in raw:
        if not isinstance(raw["supported"], bool):
            return _reject("malformed_response")
        if raw["supported"] is not True:
            return _reject("unsupported")

    reported_id = raw.get("runtime_id")
    if not isinstance(reported_id, str) or not reported_id.strip():
        return _reject("malformed_response")
    if reported_id != expected_runtime_id:
        return _reject("identity_mismatch")

    if "runtime_version" not in raw:
        return _reject("malformed_response")
    reported_version = raw.get("runtime_version")
    if not _is_positive_int(reported_version) or reported_version != expected_runtime_version:
        return _reject("identity_mismatch")

    if "contract_version" not in raw:
        return _reject("malformed_response")
    reported_contract = raw.get("contract_version")
    if reported_contract is None:
        return _reject("malformed_response")
    try:
        parsed_contract = parse_contract_version(reported_contract)
    except ValueError:
        return _reject("identity_mismatch")
    if parsed_contract != expected_contract_version:
        return _reject("identity_mismatch")

    raw_kinds = raw.get("kinds")
    if not isinstance(raw_kinds, list):
        return _reject("malformed_response")
    if len(raw_kinds) > MAX_NEGOTIATED_KINDS:
        return _reject("limit_exceeded")

    specs: list[ExtensionKindSpec] = []
    seen: set[str] = set()
    for item in raw_kinds:
        if not isinstance(item, dict):
            return _reject("malformed_response")
        if set(item) - _ALLOWED_KIND_SPEC_KEYS:
            return _reject("malformed_response")
        kind = _validate_custom_kind(item.get("kind"))
        if kind is None or kind in seen:
            return _reject("malformed_response")
        schema_version = item.get("schema_version")
        if not _is_positive_int(schema_version):
            return _reject("malformed_response")
        raw_max_records = item.get("max_records", MAX_DEFINITION_RECORDS)
        raw_max_bytes = item.get("max_record_bytes", MAX_DEFINITION_BYTES)
        if not _is_positive_int(raw_max_records) or not _is_positive_int(raw_max_bytes):
            return _reject("malformed_response")
        seen.add(kind)
        # Host caps always dominate: providers may tighten limits, never widen them.
        specs.append(ExtensionKindSpec(
            kind=kind,
            schema_version=schema_version,
            max_records=min(raw_max_records, MAX_DEFINITION_RECORDS),
            max_record_bytes=min(raw_max_bytes, MAX_DEFINITION_BYTES),
        ))

    if not specs:
        return _reject("no_supported_kinds")
    return ExternalTypeNegotiation(
        supported=True,
        runtime_id=expected_runtime_id,
        runtime_version=expected_runtime_version,
        contract_version=expected_contract_version,
        kinds=tuple(sorted(specs, key=lambda spec: spec.kind)),
        reason="",
    )


def verify_definition_authorization(
    authorization: Any,
    *,
    runtime_id: str,
    kind: str,
) -> str | None:
    """Return an error message if ``authorization`` does not authorize forwarding, else ``None``."""

    if not isinstance(authorization, DefinitionAuthorization):
        return "external definition authorization is required"
    if authorization.authorized is not True:
        return "external definition forwarding is not authorized"
    if authorization.target_runtime_id != runtime_id:
        return "external definition target runtime mismatch"
    if authorization.owner_runtime_id != runtime_id:
        return "external definition owner runtime mismatch"
    source_id = str(authorization.source_package_id or "").strip()
    if not source_id or len(source_id) > MAX_SOURCE_ID_CHARS:
        return "external definition source package id is invalid"
    if source_id not in authorization.selected_package_ids:
        return "external definition source package is not selected for this scope"
    if kind not in authorization.allowed_kinds:
        return "external definition kind is not authorized for this scope"
    return None


def _sanitize_json_value(value: Any, *, depth: int) -> Any:
    if depth > MAX_JSON_DEPTH:
        raise ValueError("external definition nesting depth exceeded")
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("external definition contains non-finite float")
        return value
    if isinstance(value, list):
        return [_sanitize_json_value(item, depth=depth + 1) for item in value]
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise ValueError("external definition object key must be a non-empty string")
            if key.casefold() in _FORBIDDEN_DATA_KEYS:
                raise ValueError(f"external definition contains forbidden host field: {key}")
            clean[key] = _sanitize_json_value(item, depth=depth + 1)
        return clean
    raise ValueError("external definition contains non-JSON value or live object")


def build_definition_validation_payload(
    *,
    kind: str,
    spec: ExtensionKindSpec,
    source_id: str,
    target_runtime_id: str,
    records: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, Any], frozenset[str]]:
    """Build a strictly whitelisted, bounded pure-data payload for ``validate_definitions``."""

    if _validate_custom_kind(kind) != kind:
        raise ValueError(f"invalid external extension kind: {kind!r}")
    if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > MAX_SOURCE_ID_CHARS:
        raise ValueError("external definition source_id is invalid")
    if not isinstance(target_runtime_id, str) or not target_runtime_id.strip():
        raise ValueError("external definition target_runtime_id is invalid")
    if isinstance(records, (str, bytes, Mapping)):
        raise ValueError("external definition records must be a sequence of objects")
    limit = min(MAX_DEFINITION_RECORDS, spec.max_records)
    raw_list = list(itertools.islice(records, limit + 1))
    if len(raw_list) > limit:
        raise ValueError("external definition record count exceeds limit")

    sanitized: list[dict[str, Any]] = []
    submitted_ids: list[str] = []
    seen_ids: set[str] = set()
    max_single = min(MAX_DEFINITION_BYTES, spec.max_record_bytes)

    for raw in raw_list:
        if not isinstance(raw, Mapping):
            raise ValueError("external definition record must be an object")
        raw_id = raw.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip() or len(raw_id) > MAX_RECORD_ID_CHARS:
            raise ValueError("external definition record id is invalid")
        try:
            rec_id = validate_content_record_id(raw_id.strip())
        except Exception as exc:
            raise ValueError("external definition record id is invalid") from exc
        if rec_id in seen_ids:
            raise ValueError(f"duplicate external definition record id: {rec_id}")
        raw_kind = raw.get("kind")
        if raw_kind is not None and raw_kind != kind:
            raise ValueError("external definition record kind mismatch")
        if "source_id" in raw and raw.get("source_id") is not None:
            raw_source = raw.get("source_id")
            if not isinstance(raw_source, str) or raw_source != source_id:
                raise ValueError("external definition record source_id mismatch")
        raw_data = raw.get("data", {})
        if not isinstance(raw_data, Mapping):
            raise ValueError("external definition record data must be an object")
        clean_data = _sanitize_json_value(dict(raw_data), depth=1)
        entry = {
            "id": rec_id,
            "kind": kind,
            "schema_version": spec.schema_version,
            "source_id": source_id,
            "data": clean_data,
        }
        encoded = json.dumps(entry, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > max_single:
            raise ValueError(f"external definition record exceeds byte limit: {rec_id}")
        sanitized.append(entry)
        submitted_ids.append(rec_id)
        seen_ids.add(rec_id)

    payload = {
        "kind": kind,
        "schema_version": spec.schema_version,
        "source_id": source_id,
        "target_runtime_id": target_runtime_id,
        "records": sanitized,
    }
    total_bytes = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if total_bytes > MAX_PAYLOAD_BYTES:
        raise ValueError("external definition payload exceeds byte limit")
    return payload, frozenset(submitted_ids)


def normalize_definition_validation_response(
    raw: Any,
    *,
    expected_runtime_id: str,
    expected_runtime_version: int,
    submitted_ids: frozenset[str],
) -> dict[str, Any]:
    """Validate and bound a remote ``validate_definitions`` response."""

    if not isinstance(raw, dict):
        raise ValueError("external definition validation response must be an object")
    if set(raw) - _ALLOWED_VALIDATION_RESPONSE_KEYS:
        raise ValueError("external definition validation response contains unknown fields")
    reported_id = raw.get("runtime_id")
    if not isinstance(reported_id, str) or not reported_id.strip():
        raise ValueError("external runtime response missing runtime_id")
    if reported_id != expected_runtime_id:
        raise ValueError("external runtime response identity mismatch")
    if "runtime_version" not in raw:
        raise ValueError("external runtime response missing runtime_version")
    reported_version = raw.get("runtime_version")
    if not _is_positive_int(reported_version) or reported_version != expected_runtime_version:
        raise ValueError("external runtime response identity mismatch")
    ok = raw.get("ok")
    if not isinstance(ok, bool):
        raise ValueError("external definition validation ok field must be a boolean")

    raw_accepted = raw.get("accepted_ids", [])
    if not isinstance(raw_accepted, list):
        raise ValueError("external definition validation accepted_ids must be a list")
    accepted_ids: list[str] = []
    seen: set[str] = set()
    for item in raw_accepted:
        if not isinstance(item, str) or item in seen or item not in submitted_ids:
            raise ValueError("external definition validation returned invalid accepted_ids")
        seen.add(item)
        accepted_ids.append(item)

    raw_diags = raw.get("diagnostics", [])
    if not isinstance(raw_diags, list):
        raise ValueError("external definition validation diagnostics must be a list")
    diagnostics: list[dict[str, str]] = []
    for item in raw_diags[:MAX_DIAGNOSTICS]:
        if not isinstance(item, dict) or (set(item) - _ALLOWED_DIAGNOSTIC_KEYS):
            raise ValueError("external definition diagnostic must be a valid object")
        code = item.get("code", "")
        message = item.get("message", "")
        record_id = item.get("record_id", "")
        if not isinstance(code, str) or not isinstance(message, str) or not isinstance(record_id, str):
            raise ValueError("external definition diagnostic fields must be strings")
        diagnostics.append({
            "code": code[:MAX_DIAGNOSTIC_CODE_CHARS],
            "message": message[:MAX_DIAGNOSTIC_MESSAGE_CHARS],
            "record_id": record_id[:MAX_RECORD_ID_CHARS],
        })

    return {
        "ok": ok,
        "accepted_ids": accepted_ids,
        "diagnostics": diagnostics,
    }


def reject_client_extension_overrides(payload: Any, *, max_depth: int = MAX_OVERRIDE_SCAN_DEPTH) -> None:
    """Reject untrusted client payloads attempting to spoof host-owned extension contexts.

    Iteratively traverses ``Mapping`` / ``list`` / ``tuple`` containers up to
    ``max_depth`` and fails closed (raises ``ValueError``) when depth is exceeded.
    """

    stack: list[tuple[Any, int]] = [(payload, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > max_depth:
            raise ValueError("client payload nesting depth exceeded")
        if isinstance(current, Mapping):
            for key, value in current.items():
                if isinstance(key, str) and key.casefold() in _RESERVED_CLIENT_EXTENSION_KEYS:
                    raise ValueError(f"client payload may not supply reserved extension field: {key}")
                if isinstance(value, (Mapping, list, tuple)):
                    stack.append((value, depth + 1))
        elif isinstance(current, (list, tuple)):
            for item in current:
                if isinstance(item, (Mapping, list, tuple)):
                    stack.append((item, depth + 1))


def normalize_prepare_context_response(
    raw: Any,
    *,
    expected_runtime_id: str,
    expected_runtime_version: int,
    expected_game_scope: str,
    expected_content_digest: str,
) -> str:
    """Validate a ``prepare_extension_context`` response and return the bounded opaque handle."""

    if not isinstance(raw, dict):
        raise ValueError("prepare_extension_context response must be an object")
    if set(raw) - _ALLOWED_PREPARE_RESPONSE_KEYS:
        raise ValueError("prepare_extension_context response contains unknown fields")
    reported_id = raw.get("runtime_id")
    if not isinstance(reported_id, str) or reported_id != expected_runtime_id:
        raise ValueError("prepare_extension_context runtime_id mismatch")
    reported_version = raw.get("runtime_version")
    if not _is_positive_int(reported_version) or reported_version != expected_runtime_version:
        raise ValueError("prepare_extension_context runtime_version mismatch")
    if raw.get("game_scope") != expected_game_scope:
        raise ValueError("prepare_extension_context game_scope mismatch")
    if raw.get("content_digest") != expected_content_digest:
        raise ValueError("prepare_extension_context content_digest mismatch")
    handle = raw.get("handle")
    if (
        not isinstance(handle, str)
        or not handle.strip()
        or handle != handle.strip()
        or len(handle) > MAX_CONTEXT_HANDLE_CHARS
    ):
        raise ValueError("prepare_extension_context handle is invalid")
    return handle


__all__ = [
    "DefinitionAuthorization",
    "ExtensionKindSpec",
    "ExternalTypeNegotiation",
    "MAX_CONTEXT_HANDLE_CHARS",
    "MAX_CONTENT_DIGEST_CHARS",
    "MAX_DEFINITION_BYTES",
    "MAX_DEFINITION_RECORDS",
    "MAX_DIAGNOSTICS",
    "MAX_JSON_DEPTH",
    "MAX_NEGOTIATED_KINDS",
    "MAX_OVERRIDE_SCAN_DEPTH",
    "MAX_PAYLOAD_BYTES",
    "MAX_SCOPED_CONTEXTS",
    "NEGOTIATE_EXTENSION_TYPES_OP",
    "PREPARE_EXTENSION_CONTEXT_OP",
    "RELEASE_EXTENSION_CONTEXT_OP",
    "ScopedExtensionContext",
    "VALIDATE_DEFINITIONS_OP",
    "build_definition_validation_payload",
    "normalize_definition_validation_response",
    "normalize_negotiation_response",
    "normalize_prepare_context_response",
    "reject_client_extension_overrides",
    "verify_definition_authorization",
]
