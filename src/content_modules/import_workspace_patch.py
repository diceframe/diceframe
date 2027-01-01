"""Typed authoring workspace operations: source query, asset annotate, plan patch.

Rule-neutral and stdlib-only companion to :mod:`src.content_modules.import_workspace`.
``Plan`` JSON on disk is always the readable source of truth; SQLite is only a
private auxiliary index.  These functions never expose raw SQL, never accept
RFC-6902/JSON-Pointer strings (paths are typed segment lists), and never run
model calls.

Failure contract for ``apply_plan_patch`` and ``annotate_assets``: all inputs,
evidence references, optimistic locks and plan validations run before commit;
``plan.json`` is replaced atomically at the end, and any failure leaves the
original file bytes (or DB rows) completely untouched.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sqlite3
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from src.content_modules.import_workspace import (
    WorkspaceError,
    _connect_rw,
    resolve_evidence,
    search_blocks,
    workspace_digest,
    workspace_writer,
)

PlanValidator = Callable[[dict[str, Any]], Sequence[Mapping[str, Any]] | None]

_MAX_OPS = 100
_MAX_PATH_DEPTH = 16
_MAX_SEGMENT_CHARS = 128
_MAX_VALUE_BYTES = 512 * 1024
_MAX_ANNOTATIONS = 100
_MAX_ANNOTATION_CHARS = 2000
_MAX_TOTAL_EVIDENCE = 100

_QUERY_KEYS = frozenset({"query", "page_from", "page_to", "limit", "offset"})
_OP_REQUIRED_KEYS = {
    "set": frozenset({"op", "path", "value"}),
    "delete": frozenset({"op", "path"}),
    "append": frozenset({"op", "path", "value"}),
}
_BAD_SEGMENTS = frozenset({"", ".", "..", "__proto__", "__class__"})

_PATCH_LOCK = threading.RLock()


class PatchValidationError(WorkspaceError):
    """Plan validation failure carrying spoiler-light blocker locations."""

    def __init__(self, code: str, detail: str = "", *, blockers: Sequence[Mapping[str, Any]] = ()) -> None:
        super().__init__(code, detail)
        # Drop free-text `message` fields which may quote source values/names.
        self.blockers: list[dict[str, str]] = [
            {
                "path": str(item.get("path", ""))[:200],
                "code": str(item.get("code") or "plan_invalid")[:80],
            }
            for item in list(blockers)[:20]
        ]


def plan_content_digest(plan: Mapping[str, Any]) -> str:
    """Canonical content digest (same scheme as ``tools.df_import.plan.plan_digest``)."""

    raw = json.dumps(dict(plan), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_plan_object(plan_path: str | Path) -> dict[str, Any]:
    """Load a JSON object ``plan.json`` or raise a typed ``WorkspaceError``."""

    path = Path(plan_path)
    if not path.is_file():
        raise WorkspaceError("plan_missing", str(path))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkspaceError("plan_invalid", str(path.name)) from exc
    if not isinstance(data, dict):
        raise WorkspaceError("plan_invalid", "plan.json must be a JSON object")
    return data


def current_plan_digest(plan_path: str | Path) -> str:
    """Canonical digest of the current on-disk ``plan.json`` (for optimistic lock)."""

    return plan_content_digest(load_plan_object(plan_path))


def query_source(db_path: str | Path, request: Mapping[str, Any]) -> dict[str, Any]:
    """Typed ``source query`` returning matching blocks with EvidenceRefs (GM-only).

    ``request`` allows only ``query``, ``page_from``, ``page_to``, ``limit``,
    ``offset``.  Returned excerpts are source text for author/GM use and must
    never be embedded in ``report.json`` (use ``index_digest`` in summaries).
    """

    if not isinstance(request, Mapping):
        raise WorkspaceError("invalid_query_request", "request must be a mapping")
    keys = set(request.keys())
    if not keys <= _QUERY_KEYS or "query" not in keys:
        raise WorkspaceError("invalid_query_request", "unexpected or missing query keys")
    result = search_blocks(
        db_path,
        request["query"],
        page_from=request.get("page_from"),
        page_to=request.get("page_to"),
        limit=request.get("limit", 20),
        offset=request.get("offset", 0),
    )
    return {
        **result,
        "private": True,
        "index_digest": workspace_digest(db_path),
    }


def annotate_assets(
    db_path: str | Path,
    items: Sequence[Mapping[str, Any]],
    *,
    expected_index_digest: str | None = None,
) -> dict[str, Any]:
    """Apply typed ``assets annotate`` updates atomically (all-or-nothing).

    ``expected_index_digest`` optionally pins the source index digest (which
    excludes annotations, so writing annotations does not change it).  If any
    ``asset_id`` does not exist, the entire transaction rolls back and zero
    rows are modified.  Returned summary echoes counts and IDs only.
    """

    if (
        isinstance(items, (str, bytes))
        or not isinstance(items, Sequence)
        or not items
        or len(items) > _MAX_ANNOTATIONS
    ):
        raise WorkspaceError("invalid_annotation", "items must be a list of 1..100 entries")
    cleaned: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, Mapping) or set(item.keys()) != {"asset_id", "annotation"}:
            raise WorkspaceError("invalid_annotation", "each item needs exactly asset_id and annotation")
        asset_id = item["asset_id"]
        annotation = item["annotation"]
        if not isinstance(asset_id, str) or not asset_id or len(asset_id) > _MAX_SEGMENT_CHARS:
            raise WorkspaceError("invalid_annotation", "invalid asset_id")
        if not isinstance(annotation, str) or len(annotation) > _MAX_ANNOTATION_CHARS:
            raise WorkspaceError("invalid_annotation", "annotation must be a string <= 2000 chars")
        if asset_id in seen:
            raise WorkspaceError("duplicate_asset_id", asset_id)
        seen.add(asset_id)
        cleaned.append((asset_id, annotation))

    db_file = Path(db_path)
    if db_file.is_symlink():
        raise WorkspaceError("unsafe_path", "database must not be a symlink")
    if db_file.suffix.lower() != ".db" or not db_file.is_file():
        raise WorkspaceError("workspace_db_missing", str(db_file))

    with workspace_writer(db_file):
        if expected_index_digest is not None:
            if not isinstance(expected_index_digest, str) or not expected_index_digest:
                raise WorkspaceError("invalid_digest", "expected_index_digest must be a non-empty string")
            actual_index_digest = workspace_digest(db_path)
            if actual_index_digest != expected_index_digest:
                raise WorkspaceError("index_digest_mismatch", "workspace index changed")

        with _connect_rw(db_file) as conn:
            with conn:
                try:
                    existing = {
                        str(row[0])
                        for row in conn.execute("SELECT asset_id FROM assets").fetchall()
                    }
                except sqlite3.OperationalError as exc:
                    raise WorkspaceError("workspace_db_corrupt", "assets table missing") from exc
                missing = sorted({asset_id for asset_id, _ in cleaned if asset_id not in existing})
                if missing:
                    raise WorkspaceError("asset_not_found", ", ".join(missing[:5]))
                conn.executemany(
                    "UPDATE assets SET annotation = ? WHERE asset_id = ?",
                    [(annotation, asset_id) for asset_id, annotation in cleaned],
                )
    return {
        "ok": True,
        "updated": len(cleaned),
        "asset_ids": sorted(seen),
        "index_digest": workspace_digest(db_path),
    }


def _clean_segment_list(raw: Any) -> list[str | int]:
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        raise WorkspaceError("patch_path_invalid", "path must be a list of str/int segments")
    if not raw or len(raw) > _MAX_PATH_DEPTH:
        raise WorkspaceError("patch_path_invalid", "path length must be 1..16")
    segments: list[str | int] = []
    for seg in raw:
        if isinstance(seg, bool):
            raise WorkspaceError("patch_path_invalid", "boolean segment is not allowed")
        if isinstance(seg, int):
            if seg < 0:
                raise WorkspaceError("patch_path_invalid", "negative list index")
            segments.append(seg)
        elif isinstance(seg, str):
            if (
                seg in _BAD_SEGMENTS
                or len(seg) > _MAX_SEGMENT_CHARS
                or any(ord(ch) < 32 for ch in seg)
            ):
                raise WorkspaceError("patch_path_invalid", "invalid dict key segment")
            segments.append(seg)
        else:
            raise WorkspaceError("patch_path_invalid", "path segments must be str or int")
    return segments


def _normalize_prefixes(prefixes: Sequence[Sequence[str | int]]) -> tuple[tuple[str | int, ...], ...]:
    if isinstance(prefixes, (str, bytes)) or not isinstance(prefixes, Sequence):
        raise WorkspaceError("invalid_protected_prefix", "protected_prefixes must be a sequence")
    cleaned: list[tuple[str | int, ...]] = []
    for prefix in prefixes:
        if isinstance(prefix, (str, bytes)) or not isinstance(prefix, Sequence) or not prefix:
            raise WorkspaceError("invalid_protected_prefix", "each prefix must be a non-empty segment list")
        cleaned.append(tuple(_clean_segment_list(prefix)))
    return tuple(cleaned)


def _paths_overlap(a: tuple[str | int, ...], b: tuple[str | int, ...]) -> bool:
    n = min(len(a), len(b))
    return a[:n] == b[:n]


def _resolve_parent(root: Any, segments: list[str | int]) -> tuple[Any, str | int]:
    node = root
    for seg in segments[:-1]:
        if isinstance(node, dict) and isinstance(seg, str) and seg in node:
            node = node[seg]
        elif isinstance(node, list) and isinstance(seg, int) and 0 <= seg < len(node):
            node = node[seg]
        else:
            raise WorkspaceError("patch_target_missing", "intermediate path does not exist")
    return node, segments[-1]


def _resolve_value(root: Any, segments: list[str | int]) -> Any:
    node = root
    for seg in segments:
        if isinstance(node, dict) and isinstance(seg, str) and seg in node:
            node = node[seg]
        elif isinstance(node, list) and isinstance(seg, int) and 0 <= seg < len(node):
            node = node[seg]
        else:
            raise WorkspaceError("patch_target_missing", "path does not exist")
    return node


def _validate_json_value(value: Any) -> None:
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise WorkspaceError("patch_value_invalid", "value is not strict JSON") from exc
    if len(encoded) > _MAX_VALUE_BYTES:
        raise WorkspaceError("patch_value_invalid", "value exceeds size limit")


def _apply_one_op(candidate: dict[str, Any], item: Any, protected: tuple[tuple[str | int, ...], ...]) -> list[Any]:
    if not isinstance(item, Mapping):
        raise WorkspaceError("invalid_patch_op", "each op must be an object")
    op = item.get("op")
    if not isinstance(op, str) or op not in _OP_REQUIRED_KEYS:
        raise WorkspaceError("invalid_patch_op", "op must be set, delete or append")
    required = _OP_REQUIRED_KEYS[op]
    keys = set(item.keys())
    if not (required <= keys <= (required | {"evidence"})):
        raise WorkspaceError("invalid_patch_op", f"{op} has missing or unexpected keys")

    segments = _clean_segment_list(item["path"])
    seg_tuple = tuple(segments)
    for prefix in protected:
        if _paths_overlap(seg_tuple, prefix):
            raise WorkspaceError("patch_path_protected", "path overlaps protected prefix")

    raw_evidence = item.get("evidence", [])
    if isinstance(raw_evidence, (str, bytes)) or not isinstance(raw_evidence, Sequence):
        raise WorkspaceError("invalid_evidence_ref", "evidence must be a list of evidence refs")
    evidence_list = list(raw_evidence)

    value = item.get("value")
    if op in {"set", "append"}:
        _validate_json_value(value)

    if op == "append":
        target = _resolve_value(candidate, segments)
        if not isinstance(target, list):
            raise WorkspaceError("patch_target_invalid", "append target must be a list")
        target.append(copy.deepcopy(value))
    else:
        parent, last = _resolve_parent(candidate, segments)
        if op == "set":
            if isinstance(parent, dict) and isinstance(last, str):
                parent[last] = copy.deepcopy(value)
            elif isinstance(parent, list) and isinstance(last, int) and 0 <= last < len(parent):
                parent[last] = copy.deepcopy(value)
            else:
                raise WorkspaceError("patch_target_missing", "set target key/index does not exist")
        else:  # delete
            if isinstance(parent, dict) and isinstance(last, str) and last in parent:
                del parent[last]
            elif isinstance(parent, list) and isinstance(last, int) and 0 <= last < len(parent):
                parent.pop(last)
            else:
                raise WorkspaceError("patch_target_missing", "delete target does not exist")
    return evidence_list


def _run_validator(validate_plan: PlanValidator, candidate: dict[str, Any]) -> list[Mapping[str, Any]]:
    try:
        issues = validate_plan(copy.deepcopy(candidate))
    except Exception as exc:  # noqa: BLE001 - caller validators raise domain-specific errors
        raise WorkspaceError("plan_validation_failed", str(exc)[:200]) from exc
    if issues is None:
        return []
    if isinstance(issues, (str, bytes, Mapping)) or not isinstance(issues, Sequence):
        raise WorkspaceError("plan_validator_protocol", "validator must return a sequence of issues or None")
    collected: list[Mapping[str, Any]] = []
    for item in issues:
        if not isinstance(item, Mapping):
            raise WorkspaceError("plan_validator_protocol", "validator issues must be mappings")
        collected.append(item)
    return collected


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    data = (json.dumps(dict(payload), ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        raise WorkspaceError("plan_write_failed", str(exc)[:200]) from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def apply_plan_patch(
    plan_path: str | Path,
    patch: Mapping[str, Any],
    *,
    base_digest: str,
    validate_plan: PlanValidator | None = None,
    db_path: str | Path | None = None,
    protected_prefixes: Sequence[Sequence[str | int]] = (),
) -> dict[str, Any]:
    """Apply typed ``plan patch`` atomically with ``base_digest`` optimistic lock.

    ``patch`` is ``{"ops": [...]}`` with closed ops ``set``/``delete``/``append``
    and typed segment-list ``path`` (never JSON Pointer strings).  Optional
    per-op ``evidence`` (list of EvidenceRef) requires ``db_path`` and is
    resolved before applying ops; evidence is *not* written into ``plan.json``.

    Validation protocol: ``validate_plan(candidate)`` returns a sequence of
    issue mappings (``severity == "warning"`` non-blocking; missing severity
    counts as blocker) or ``None``/``[]``.  Exceptions also reject the patch.
    On any failure ``plan.json`` bytes are never touched.
    """

    if not isinstance(patch, Mapping) or set(patch.keys()) != {"ops"}:
        raise WorkspaceError("invalid_patch", "patch must be an object with only 'ops'")
    ops = patch["ops"]
    if isinstance(ops, (str, bytes)) or not isinstance(ops, Sequence) or not ops or len(ops) > _MAX_OPS:
        raise WorkspaceError("invalid_patch", "ops must be a non-empty list of at most 100 operations")
    if not isinstance(base_digest, str) or not base_digest:
        raise WorkspaceError("base_digest_required", "base_digest is required")
    protected = _normalize_prefixes(protected_prefixes)

    path = Path(plan_path)
    if path.is_symlink():
        raise WorkspaceError("unsafe_path", "plan.json must not be a symlink")

    with _PATCH_LOCK:
        original_plan = load_plan_object(path)
        actual_base = plan_content_digest(original_plan)
        if actual_base != base_digest:
            raise WorkspaceError("base_digest_mismatch", "plan.json has changed since base_digest was read")

        candidate = copy.deepcopy(original_plan)
        all_evidence: list[Any] = []
        for item in ops:
            all_evidence.extend(_apply_one_op(candidate, item, protected))
        if len(all_evidence) > _MAX_TOTAL_EVIDENCE:
            raise WorkspaceError("invalid_evidence_ref", "too many evidence refs in one patch")
        if all_evidence:
            if db_path is None:
                raise WorkspaceError("evidence_db_required", "evidence refs supplied without db_path")
            for ref in all_evidence:
                resolve_evidence(db_path, ref)

        issues = _run_validator(validate_plan, candidate) if validate_plan is not None else []
        blockers = [
            issue for issue in issues
            if str(issue.get("severity", "blocker")) == "blocker"
        ]
        warnings = [
            issue for issue in issues
            if str(issue.get("severity", "")) == "warning"
        ]
        if blockers:
            raise PatchValidationError(
                "plan_validation_failed",
                f"{len(blockers)} plan blocker(s)",
                blockers=blockers,
            )

        new_digest = plan_content_digest(candidate)
        changed = new_digest != actual_base
        if changed:
            # Re-check optimistic lock immediately before atomic replace.
            latest = load_plan_object(path)
            if plan_content_digest(latest) != base_digest:
                raise WorkspaceError("base_digest_mismatch", "plan.json changed during patch")
            _atomic_write_json(path.resolve(), candidate)

    return {
        "ok": True,
        "changed": changed,
        "applied": len(ops),
        "base_digest": actual_base,
        "plan_digest": new_digest,
        "warnings": len(warnings),
        "evidence_verified": len(all_evidence),
        "plan_path": str(path.resolve()),
    }


__all__ = [
    "PatchValidationError",
    "PlanValidator",
    "annotate_assets",
    "apply_plan_patch",
    "current_plan_digest",
    "load_plan_object",
    "plan_content_digest",
    "query_source",
]
