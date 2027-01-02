"""Explicit per-save module selection record and cross-lock consistency guard.

Like ``content_pack_lock``, ``modules['module_selection']`` is NOT an eager
``ModuleStateSpec``: legacy saves never gain the slot and a missing slot never
means an explicit empty selection.  An explicit save is recognized by BOTH
``module_selection`` and the matching ``content_pack_lock`` lock marker
(``selection_digest``); evidence on only one side (half-write, torn edit, or a
legacy restamp that dropped the marker) blocks writes without erasing raw data.

The record stores user roots (``requested``, possibly empty by explicit choice),
the resolved closure with reasons, the canonical package id set, composition
policy version, the bound runtime id and cross-check digests.  Package versions
and semantic digests stay owned by ``content_pack_lock`` — they are not
duplicated here.

Reader fence: explicit records are written on ``instance_schema_version >= 49``
(v48->v49 reader fence).  Runtimes <= 48 (including 5.1.2) reject schema 49 at
load, so they cannot silently strip the record or rebind a legacy lock.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from copy import deepcopy
import hashlib
import json
from typing import TYPE_CHECKING, Any

from src.engine import module_hooks
from src.engine.module_state import ModuleStateError
import src.engine.modules.content_pack_lock as lock_mod
import src.engine.modules.ruleset_runtime as _runtime_mod

if TYPE_CHECKING:
    from src.content_modules.module_selection import SelectionResult

MODULE_NAME = "module_selection"
SCHEMA_VERSION = 1
COMPOSITION_POLICY_VERSION = 1
LOCK_MARKER_FIELD = "selection_digest"

_DIGEST_INPUT_KEYS = (
    "schema_version",
    "composition_policy_version",
    "runtime_id",
    "requested",
    "closure",
    "package_ids",
    "lock_fingerprint",
)
REQUIRED_KEYS = frozenset({*_DIGEST_INPUT_KEYS, "record_digest"})
_CLOSURE_ROW_REQUIRED = frozenset({"id", "reason"})
_CLOSURE_ROW_ALLOWED = frozenset({"id", "reason", "required_by"})

MODE_LEGACY = "legacy"
MODE_EXPLICIT = "explicit"
MODE_PROTECTED_INVALID = "protected_invalid"


def _canonical_json_digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def record_digest_of(record: Mapping[str, Any]) -> str:
    """Digest over the seven non-digest fields binding selection to lock."""

    return _canonical_json_digest({key: deepcopy(record[key]) for key in _DIGEST_INPUT_KEYS})


def _string_list_ok(value: Any, *, non_empty_items: bool = True) -> bool:
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        return False
    if non_empty_items and any(not v for v in value):
        return False
    return True


def _closure_shape_ok(rows: Any) -> bool:
    if not isinstance(rows, list):
        return False
    for row in rows:
        if not isinstance(row, dict) or not _CLOSURE_ROW_REQUIRED.issubset(row):
            return False
        if set(row) - _CLOSURE_ROW_ALLOWED:
            return False
        if not isinstance(row["id"], str) or not row["id"]:
            return False
        if not isinstance(row["reason"], str) or not row["reason"]:
            return False
        if "required_by" in row and not _string_list_ok(row["required_by"]):
            return False
    return True


def validate_record(raw: Any) -> list[str]:
    """Pure structural + self-digest validation (does not consult live state)."""

    reasons: list[str] = []

    def add(code: str) -> None:
        if code not in reasons:
            reasons.append(code)

    if not isinstance(raw, dict):
        return ["selection_not_mapping"]
    keys = set(raw)
    if REQUIRED_KEYS - keys:
        add("selection_incomplete")
    if keys - REQUIRED_KEYS:
        add("selection_unknown_field")

    if "schema_version" in raw and (type(raw["schema_version"]) is not int or raw["schema_version"] != SCHEMA_VERSION):
        add("selection_version_unknown")
    if "composition_policy_version" in raw and (
        type(raw["composition_policy_version"]) is not int
        or raw["composition_policy_version"] != COMPOSITION_POLICY_VERSION
    ):
        add("composition_policy_unsupported")

    shape_bad = False
    for key in ("runtime_id", "lock_fingerprint", "record_digest"):
        if key in raw and (not isinstance(raw[key], str) or not raw[key] or (
            key != "runtime_id" and not raw[key].startswith("sha256:")
        )):
            shape_bad = True
            add("selection_field_invalid")

    req_ok = "requested" in raw and _string_list_ok(raw["requested"]) and raw["requested"] == sorted(set(raw["requested"]))
    if "requested" in raw and not req_ok:
        shape_bad = True
        add("selection_field_invalid")

    pids_ok = "package_ids" in raw and _string_list_ok(raw["package_ids"]) and raw["package_ids"] == sorted(set(raw["package_ids"]))
    if "package_ids" in raw and not pids_ok:
        shape_bad = True
        add("selection_field_invalid")

    closure_ok = "closure" in raw and _closure_shape_ok(raw["closure"])
    if "closure" in raw and not closure_ok:
        shape_bad = True
        add("selection_field_invalid")
    if closure_ok:
        ids = [row["id"] for row in raw["closure"]]
        if ids != sorted(set(ids)):
            closure_ok = False
            add("selection_not_canonical")
        elif pids_ok and ids != raw["package_ids"]:
            closure_ok = False
            add("selection_closure_mismatch")

    digest_ready = (
        not shape_bad and closure_ok and req_ok and pids_ok
        and not (REQUIRED_KEYS - keys)
        and raw.get("schema_version") == SCHEMA_VERSION
        and raw.get("composition_policy_version") == COMPOSITION_POLICY_VERSION
    )
    if digest_ready and record_digest_of(raw) != raw["record_digest"]:
        add("selection_credential_mismatch")
    return reasons


def build_explicit_slots(
    *,
    runtime_id: str,
    requested: Sequence[str],
    closure: Iterable[Mapping[str, Any]],
    packages: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Pure builder for a matched ``(module_selection, content_pack_lock)`` pair.

    Never touches an instance or global state; callers write both returned slots
    into an unpublished candidate in one step.  Refuses an empty or mismatched
    lock domain because the legacy lock stamp requires a non-empty package map.
    """

    if not isinstance(runtime_id, str) or not runtime_id:
        raise ModuleStateError("explicit module selection requires a runtime id")
    req_values = list(requested)
    if any(not isinstance(v, str) or not v for v in req_values):
        raise ModuleStateError("requested roots must be non-empty package ids")
    req_sorted = sorted(set(req_values))

    closure_rows: list[dict[str, Any]] = []
    for item in closure:
        if not isinstance(item, Mapping):
            raise ModuleStateError("closure rows must be mappings")
        row: dict[str, Any] = {"id": str(item.get("id") or ""), "reason": str(item.get("reason") or "")}
        if not row["id"] or not row["reason"]:
            raise ModuleStateError("closure rows require non-empty id and reason")
        if "required_by" in item:
            req_by = item["required_by"]
            if not isinstance(req_by, list) or any(not isinstance(v, str) or not v for v in req_by):
                raise ModuleStateError("closure required_by must be a list of package ids")
            row["required_by"] = sorted(set(req_by))
        closure_rows.append(row)
    closure_rows.sort(key=lambda row: row["id"])
    closure_ids = [row["id"] for row in closure_rows]
    if len(closure_ids) != len(set(closure_ids)):
        raise ModuleStateError("closure contains duplicate package ids")

    if not isinstance(packages, Mapping):
        raise ModuleStateError("explicit lock packages must be a mapping")
    norm = lock_mod._normalize_packages(packages)
    if not norm or len(norm) != len(packages) or set(norm) != set(closure_ids):
        raise ModuleStateError(
            "explicit lock domain cannot be represented by a non-empty content_pack_lock stamp"
        )

    lock_fp = lock_mod.fingerprint_of_packages(norm)
    record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "composition_policy_version": COMPOSITION_POLICY_VERSION,
        "runtime_id": runtime_id,
        "requested": req_sorted,
        "closure": closure_rows,
        "package_ids": sorted(closure_ids),
        "lock_fingerprint": lock_fp,
    }
    record["record_digest"] = record_digest_of(record)
    lock_slot = {
        "schema_version": lock_mod.SCHEMA_VERSION,
        "stamp_fingerprint": lock_fp,
        "runtime_id": runtime_id,
        "packages": deepcopy(norm),
        LOCK_MARKER_FIELD: record["record_digest"],
    }
    return {MODULE_NAME: record, lock_mod.MODULE_NAME: lock_slot}


def _evidence_flags(instance: Any) -> tuple[bool, bool]:
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, Mapping):
        return False, False
    lock_slot = modules.get(lock_mod.MODULE_NAME)
    marker_present = isinstance(lock_slot, Mapping) and LOCK_MARKER_FIELD in lock_slot
    return MODULE_NAME in modules, marker_present


def install_explicit_slots(instance: Any, pair: Mapping[str, Any]) -> None:
    """Atomically install a pre-built ``(module_selection, content_pack_lock)`` pair.

    Pure in-memory write into an unpublished candidate: validates the pair shape
    and record BEFORE touching either slot, never consults global inventory.
    Callers persist afterwards through the normal registry transaction.
    """

    if not isinstance(pair, Mapping) or set(pair) != {MODULE_NAME, lock_mod.MODULE_NAME}:
        raise ModuleStateError("explicit slot pair must contain module_selection and content_pack_lock")
    record = pair[MODULE_NAME]
    lock_slot = pair[lock_mod.MODULE_NAME]
    if validate_record(record) or not isinstance(lock_slot, dict) or not lock_mod._valid_stamp(lock_slot):
        raise ModuleStateError("invalid explicit slot pair")
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    modules[MODULE_NAME] = deepcopy(dict(record))
    modules[lock_mod.MODULE_NAME] = deepcopy(lock_slot)


def has_evidence(instance: Any) -> bool:
    sel_present, marker_present = _evidence_flags(instance)
    return sel_present or marker_present


def _status(
    mode: str,
    *,
    reasons: list[str] | None = None,
    record: Mapping[str, Any] | None = None,
    locked: bool = False,
) -> dict[str, Any]:
    rec = record if isinstance(record, Mapping) else {}
    selected_val = rec.get("package_ids")
    requested_val = rec.get("requested")
    selected: list[Any] = selected_val if isinstance(selected_val, list) else []
    requested: list[Any] = requested_val if isinstance(requested_val, list) else []
    return {
        "present": mode != MODE_LEGACY or bool(reasons),
        "mode": mode,
        "explicit": mode == MODE_EXPLICIT,
        "locked": locked,
        "reasons": list(reasons or []),
        "selected_ids": [str(v) for v in selected] if all(isinstance(v, str) for v in selected) else [],
        "requested": [str(v) for v in requested] if all(isinstance(v, str) for v in requested) else [],
        "runtime_id": str(rec.get("runtime_id") or "") if isinstance(rec.get("runtime_id"), str) else "",
        "record_digest": str(rec.get("record_digest") or "") if isinstance(rec.get("record_digest"), str) else "",
    }


def inspect_selection(instance: Any) -> dict[str, Any]:
    """Pure, uncached read of selection + lock consistency (never repairs slots)."""

    sel_present, marker_present = _evidence_flags(instance)
    modules = getattr(instance, "modules", None)
    modules_map: Mapping[str, Any] = modules if isinstance(modules, Mapping) else {}
    raw_sel = modules_map.get(MODULE_NAME)
    lock_slot = modules_map.get(lock_mod.MODULE_NAME)

    if not sel_present and not marker_present:
        return {
            "present": False, "mode": MODE_LEGACY, "explicit": False, "locked": False,
            "reasons": [], "selected_ids": [], "requested": [], "runtime_id": "",
        }

    if not sel_present:
        reasons = ["selection_record_missing"]
        return _status(MODE_PROTECTED_INVALID, reasons=reasons, locked=True)

    reasons = validate_record(raw_sel)
    if not marker_present:
        reasons.append("selection_lock_missing" if lock_slot is None else "selection_lock_marker_missing")

    record: Mapping[str, Any] | None = raw_sel if isinstance(raw_sel, dict) else None
    if record is not None and not reasons:
        # Only reach deep cross-checks when structural validation already passed.
        if not _runtime_mod.bound_runtime_id(instance) or _runtime_mod.bound_runtime_id(instance) != record["runtime_id"]:
            reasons.append("selection_runtime_mismatch")
        if not isinstance(lock_slot, dict):
            reasons.append("selection_lock_missing" if lock_slot is None else "selection_lock_invalid")
        elif not lock_mod._valid_stamp(lock_slot):
            reasons.append("selection_lock_invalid")
        else:
            pkgs = lock_mod._normalize_packages(lock_slot.get("packages"))
            calc_fp = lock_mod.fingerprint_of_packages(pkgs)
            if lock_slot.get("stamp_fingerprint") != calc_fp or record["lock_fingerprint"] != calc_fp:
                reasons.append("selection_lock_fingerprint_mismatch")
            if lock_slot.get(LOCK_MARKER_FIELD) != record["record_digest"]:
                reasons.append("selection_lock_digest_mismatch")
            if set(pkgs) != set(record["package_ids"]):
                reasons.append("selection_lock_packages_mismatch")

    if reasons:
        return _status(MODE_PROTECTED_INVALID, reasons=reasons, record=record, locked=True)
    return _status(MODE_EXPLICIT, record=record, locked=False)


def rebindable_record(instance: Any) -> dict[str, Any] | None:
    """Return a deep copy of the saved record only when the record ITSELF is valid.

    Used by the explicit GM restamp path: a trustworthy saved selection may
    re-bind a drifted or mismatched lock, while an unreadable/missing record can
    never be reconstructed by guessing.
    """

    modules = getattr(instance, "modules", None)
    if not isinstance(modules, Mapping) or MODULE_NAME not in modules:
        return None
    raw = modules[MODULE_NAME]
    if validate_record(raw):
        return None
    if not _runtime_mod.bound_runtime_id(instance) or raw["runtime_id"] != _runtime_mod.bound_runtime_id(instance):
        return None
    return deepcopy(raw)


def closure_matches_selection(record: Mapping[str, Any], result: SelectionResult) -> bool:
    """Whether a saved record carries the same closure and runtime as ``result``."""

    if not result.ok or not isinstance(record, Mapping) or validate_record(record):
        return False
    root_ids = {row["id"] for row in result.ordered if row.get("reason") == "requested"}
    return (
        record.get("package_ids") == sorted(set(result.selected_ids))
        and set(record["requested"]) == root_ids
    )


def require_writable(instance: Any) -> None:
    """Read-only transaction preflight; never repairs or materializes slots."""

    sel = inspect_selection(instance)
    if sel["locked"]:
        raise ModuleStateError(
            "inconsistent module_selection state: " + ",".join(sel["reasons"][:4])
        )


def capture_snapshot(instance: Any) -> dict[str, Any]:
    """Deep-copied snapshot of BOTH selection and lock slots for rollback."""

    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    snap: dict[str, Any] = {}
    for name in (MODULE_NAME, lock_mod.MODULE_NAME):
        snap[name] = {"present": name in modules, "value": deepcopy(modules.get(name))}
    return snap


def restore_snapshot(instance: Any, snapshot: Mapping[str, Any]) -> None:
    """Atomically restore both slots from ``capture_snapshot`` (in memory)."""

    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    if not isinstance(snapshot, Mapping):
        raise ModuleStateError("invalid selection snapshot")
    planned: list[tuple[str, bool, Any]] = []
    for name in (MODULE_NAME, lock_mod.MODULE_NAME):
        entry = snapshot.get(name)
        if (
            not isinstance(entry, Mapping)
            or not isinstance(entry.get("present"), bool)
            or "value" not in entry
        ):
            raise ModuleStateError("invalid selection snapshot entry")
        planned.append((name, entry["present"], deepcopy(entry.get("value"))))
    for name, present, value in planned:
        if present:
            modules[name] = value
        else:
            modules.pop(name, None)


def _write_allowed(instance: Any) -> bool | None:
    return False if inspect_selection(instance)["locked"] else None


lock_mod.set_selection_guard_provider(inspect_selection)
module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, MODULE_NAME, _write_allowed)


__all__ = [
    "COMPOSITION_POLICY_VERSION",
    "LOCK_MARKER_FIELD",
    "MODULE_NAME",
    "SCHEMA_VERSION",
    "build_explicit_slots",
    "capture_snapshot",
    "closure_matches_selection",
    "has_evidence",
    "inspect_selection",
    "install_explicit_slots",
    "rebindable_record",
    "record_digest_of",
    "require_writable",
    "restore_snapshot",
    "validate_record",
]
