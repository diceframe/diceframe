"""Canonical record encoding, snapshot digest and deterministic snapshot diff."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
import hashlib
import json
import math
from typing import Any

from src.content_modules.composition_types import SpecError

MAX_CANONICAL_DEPTH = 32
MAX_SAFE_INTEGER = 2**53 - 1


def _normalize_json(value: Any, *, depth: int) -> Any:
    if depth > MAX_CANONICAL_DEPTH:
        raise SpecError("snapshot_depth_exceeded", str(depth))
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise SpecError("snapshot_number_out_of_range", str(value))
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SpecError("snapshot_nonfinite_number")
        return 0.0 if value == 0.0 else value
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise SpecError("snapshot_schema_unsupported", "utf8_string") from exc
        return value
    if isinstance(value, (list, tuple)):
        return [_normalize_json(item, depth=depth + 1) for item in value]
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, child in value.items():
            if not isinstance(key, str):
                raise SpecError("snapshot_schema_unsupported", "non_string_key")
            try:
                key.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise SpecError("snapshot_schema_unsupported", "utf8_key") from exc
            result[key] = _normalize_json(child, depth=depth + 1)
        return result
    raise SpecError("snapshot_schema_unsupported", type(value).__name__)


def canonical_record_bytes(value: Any) -> bytes:
    """Serialize JSON-like data deterministically for Python composition snapshots."""
    normalized = _normalize_json(value, depth=0)
    return json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def record_digest(record: Mapping[str, Any]) -> str:
    """Digest one resolved record payload (not its source envelope)."""
    return "sha256:" + hashlib.sha256(canonical_record_bytes(dict(record))).hexdigest()


def compute_snapshot_digest(snapshot: Mapping[str, Any]) -> str:
    payload = {key: deepcopy(value) for key, value in snapshot.items() if key != "snapshot_digest"}
    return "sha256:" + hashlib.sha256(canonical_record_bytes(payload)).hexdigest()


def finalize_snapshot(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    result = {key: deepcopy(value) for key, value in snapshot.items() if key != "snapshot_digest"}
    result["snapshot_digest"] = compute_snapshot_digest(result)
    return result


def snapshot_json(snapshot: Mapping[str, Any]) -> str:
    verified = parse_snapshot(snapshot)
    return canonical_record_bytes(verified).decode("utf-8")


def parse_snapshot(payload: str | bytes | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(payload, (str, bytes)):
        try:
            raw = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SpecError("snapshot_schema_unsupported", "json") from exc
    elif isinstance(payload, Mapping):
        raw = deepcopy(dict(payload))
    else:
        raise SpecError("snapshot_schema_unsupported", "mapping")
    if not isinstance(raw, dict) or raw.get("snapshot_schema_version") != 1:
        raise SpecError("snapshot_schema_unsupported", "snapshot_schema_version")
    digest = raw.get("snapshot_digest")
    if not isinstance(digest, str) or not digest.startswith("sha256:"):
        raise SpecError("snapshot_digest_mismatch", "missing_digest")
    expected = compute_snapshot_digest(raw)
    if digest != expected:
        raise SpecError("snapshot_digest_mismatch", "recomputed")
    return raw


def _ref_dict(source: str, kind: str, record_id: str) -> dict[str, str]:
    source_kind, _, source_id = source.partition(":")
    return {
        "source_kind": source_kind,
        "source_id": source_id,
        "kind": kind,
        "id": record_id,
    }


def _records_index(snapshot: Mapping[str, Any]) -> dict[str, tuple[dict[str, str], Mapping[str, Any], str]]:
    index: dict[str, tuple[dict[str, str], Mapping[str, Any], str]] = {}
    for source in snapshot.get("sources", ()):
        label = str(source.get("source") or "")
        for record in source.get("records", ()):
            kind = str(record.get("kind") or "")
            record_id = str(record.get("id") or "")
            ref = _ref_dict(label, kind, record_id)
            key = f"{label}|{kind}|{record_id}"
            index[key] = (ref, record.get("value", {}), str(record.get("digest") or ""))
    return index


def snapshot_diff(
    old: Mapping[str, Any] | str,
    new: Mapping[str, Any] | str,
    *,
    include_values: bool = False,
) -> dict[str, Any]:
    """Return deterministic definition/order differences between two snapshots."""
    left = parse_snapshot(old)
    right = parse_snapshot(new)
    left_records = _records_index(left)
    right_records = _records_index(right)
    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    for key in sorted(set(right_records) - set(left_records)):
        ref, value, digest = right_records[key]
        item: dict[str, Any] = {"ref": ref, "after_digest": digest}
        if include_values:
            item["after"] = deepcopy(value)
        added.append(item)
    for key in sorted(set(left_records) - set(right_records)):
        ref, value, digest = left_records[key]
        item = {"ref": ref, "before_digest": digest}
        if include_values:
            item["before"] = deepcopy(value)
        removed.append(item)
    for key in sorted(set(left_records) & set(right_records)):
        old_ref, old_value, before_digest = left_records[key]
        new_ref, new_value, after_digest = right_records[key]
        if before_digest == after_digest:
            continue
        old_keys = set(old_value) if isinstance(old_value, Mapping) else set()
        new_keys = set(new_value) if isinstance(new_value, Mapping) else set()
        changed_fields = sorted(
            field
            for field in (old_keys | new_keys)
            if not isinstance(old_value, Mapping)
            or not isinstance(new_value, Mapping)
            or ((field in old_value) != (field in new_value))
            or (field in old_value and canonical_record_bytes(old_value[field]) != canonical_record_bytes(new_value[field]))
        )
        item = {
            "ref": old_ref or new_ref,
            "before_digest": before_digest,
            "after_digest": after_digest,
            "changed_fields": changed_fields,
        }
        if include_values:
            item["before"] = deepcopy(old_value)
            item["after"] = deepcopy(new_value)
        changed.append(item)
    result = {
        "old_snapshot_digest": left["snapshot_digest"],
        "new_snapshot_digest": right["snapshot_digest"],
        "target_changed": left.get("target") != right.get("target"),
        "patch_order_changed": left.get("order", {}).get("applied_patch_order", []) != right.get("order", {}).get("applied_patch_order", []),
        "added": added,
        "removed": removed,
        "changed": changed,
    }
    if include_values and len(canonical_record_bytes(result)) > 32 * 1024 * 1024:
        raise SpecError("composition_budget_exceeded", "snapshot_diff_bytes")
    return result


__all__ = [
    "canonical_record_bytes",
    "compute_snapshot_digest",
    "finalize_snapshot",
    "parse_snapshot",
    "record_digest",
    "snapshot_diff",
    "snapshot_json",
]
