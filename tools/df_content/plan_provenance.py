"""Pure stdlib Plan `provenance` shape rules and JSON Schema fragment (T4).

Kept dependency-free so ``plan_schema`` can import it without touching ``src/``.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

PROVENANCE_KEYS = frozenset({"kind", "reviewed", "source_file_sha256", "source_format", "pack_name"})
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

PROVENANCE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["kind", "reviewed"],
    "properties": {
        "kind": {"const": "foundry-extract"},
        "reviewed": {"type": "boolean"},
        "source_file_sha256": {"type": "string"},
        "source_format": {"type": "string"},
        "pack_name": {"type": "string"},
    },
}


def check_provenance_shape(raw: Any) -> list[dict[str, str]]:
    path = "$.provenance"
    if not isinstance(raw, Mapping):
        return [{"code": "provenance_invalid", "path": path, "message": "provenance must be an object"}]
    errors: list[dict[str, str]] = []
    for key in sorted(set(raw) - PROVENANCE_KEYS):
        errors.append({"code": "plan_unknown_field", "path": f"{path}.{key}", "message": f"unexpected provenance field {key!r}"})
    if raw.get("kind") != "foundry-extract":
        errors.append({"code": "provenance_kind_unsupported", "path": f"{path}.kind", "message": "provenance.kind must be 'foundry-extract'"})
    if "reviewed" not in raw or type(raw["reviewed"]) is not bool:
        errors.append({"code": "provenance_reviewed_invalid", "path": f"{path}.reviewed", "message": "provenance.reviewed must be a boolean (drafts start as false)"})
    if "source_file_sha256" in raw and (not isinstance(raw["source_file_sha256"], str) or not SHA256_RE.fullmatch(raw["source_file_sha256"])):
        errors.append({"code": "provenance_field_invalid", "path": f"{path}.source_file_sha256", "message": "source_file_sha256 must be sha256:<64 lowercase hex>"})
    if "source_format" in raw and (not isinstance(raw["source_format"], str) or raw["source_format"] not in {"json", "jsonl", "yaml"}):
        errors.append({"code": "provenance_field_invalid", "path": f"{path}.source_format", "message": "source_format must be json, jsonl or yaml"})
    if "pack_name" in raw and (not isinstance(raw["pack_name"], str) or len(raw["pack_name"]) > 200):
        errors.append({"code": "provenance_field_invalid", "path": f"{path}.pack_name", "message": "pack_name must be a string <= 200 characters"})
    return errors
