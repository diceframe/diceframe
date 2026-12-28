"""Bounded continuation metadata, project scope guards, and task completion evidence.

Never a source of authority or replayable calls.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from .assistant_agent_contracts import coded_error, safe_data

_PATTERNS_PATH = Path(__file__).with_name("assistant_task_patterns.json")

_CREATOR_PROJECT_SCOPED_EXEMPT = frozenset({
    "creator_project_list",
    "creator_project_create",
})

_CREATOR_READ_EVIDENCE_TOOLS = frozenset({
    "creator_project_read_file",
    "creator_project_inspect",
    "creator_project_read",
})

_CREATOR_VALIDATION_TOOLS = frozenset({
    "creator_project_validate",
    "creator_project_compile",
})


@lru_cache(maxsize=1)
def _load_patterns() -> dict[str, tuple[str, ...]]:
    raw = json.loads(_PATTERNS_PATH.read_text(encoding="utf-8"))
    return {
        key: tuple(str(item).lower() for item in value if isinstance(item, str) and item)
        for key, value in raw.items()
        if isinstance(value, list)
    }


def _contains_any(text_lower: str, phrases: tuple[str, ...]) -> bool:
    for phrase in phrases:
        clean = phrase.strip()
        if not clean:
            continue
        if clean.isascii():
            # Enforce word boundaries for ASCII words so "add"/"fix"/"edit"
            # never match inside "address"/"prefix"/"credit".
            if re.search(rf"(?<![a-z0-9_]){re.escape(clean)}(?![a-z0-9_])", text_lower):
                return True
        elif clean in text_lower:
            return True
    return False


def scoped_creator_project_id(context: dict | None = None, session_data: dict | None = None) -> str:
    """Resolve the authoritative bound Creator project_id for a session or context."""
    if isinstance(context, dict) and context.get("route") == "creator":
        pid = str(context.get("project_id") or "").strip()
        if pid:
            return pid
    if isinstance(session_data, dict):
        scope = session_data.get("scope")
        if isinstance(scope, (list, tuple)) and len(scope) == 2 and scope[0] == "creator":
            pid = str(scope[1] or "").strip()
            if pid:
                return pid
    return ""


def enforce_creator_project_scope(
    tool_name: str,
    tool_domain: str,
    args: dict[str, Any],
    *,
    bound_project_id: str,
) -> None:
    """Reject cross-project reads, proposals, confirms, and resumes in a scoped studio task."""
    if not bound_project_id or tool_domain != "creator" or tool_name in _CREATOR_PROJECT_SCOPED_EXEMPT:
        return
    if "project_id" not in args:
        return
    target_pid = str(args.get("project_id") or "").strip()
    if target_pid != bound_project_id:
        raise coded_error(
            PermissionError,
            "AGENT_PROJECT_SCOPE_MISMATCH",
            f"Current Creator Studio task is bound to project {bound_project_id}; "
            f"cannot operate on {target_pid or 'unknown project'}",
        )


def classify_task_contract(goal: str, context: dict | None) -> dict[str, Any]:
    """Classify the completion contract for a Creator Studio task from goal and context."""
    ctx = context if isinstance(context, dict) else {}
    route = str(ctx.get("route") or "")
    project_id = str(ctx.get("project_id") or "").strip()
    if route != "creator" or not project_id:
        return {
            "kind": "chat_or_read",
            "project_id": project_id,
            "requires_write": False,
            "validation_mode": "none",
            "explicit_validation_requested": False,
        }
    # A shortcut declares the evidence required for completion. It cannot
    # grant authority or replace the registry's permission checks.
    operation = ctx.get("creator_task")
    if operation in ("edit", "fill_manifest", "validate_fix"):
        validate = operation == "validate_fix"
        return {
            "kind": "edit_and_validate" if validate else "edit",
            "project_id": project_id,
            "requires_write": True,
            "validation_mode": "must_pass" if validate else "none",
            "explicit_validation_requested": False,
            "creator_task": operation,
        }
    patterns = _load_patterns()
    lowered = str(goal or "").strip().lower()
    is_readonly_question = (
        lowered.endswith(("?", "？"))
        or _contains_any(lowered, patterns.get("readonly_question_cues", ()))
    )
    has_edit_verb = _contains_any(lowered, patterns["edit_verbs"])
    starts_readonly = any(lowered.startswith(prefix) for prefix in patterns["readonly_only_prefixes"])
    requires_write = has_edit_verb and not is_readonly_question and not starts_readonly
    wants_must_pass = (not is_readonly_question) and _contains_any(lowered, patterns["validate_must_pass"])
    wants_report = _contains_any(lowered, patterns["validate_and_report"])
    explicit_validate = "creator_project_validate" in lowered or wants_report or wants_must_pass

    if wants_must_pass:
        validation_mode = "must_pass"
        requires_write = True
    elif wants_report:
        validation_mode = "must_run_report"
    else:
        validation_mode = "none"

    if requires_write and validation_mode == "must_pass":
        kind = "edit_and_validate"
    elif requires_write and validation_mode == "must_run_report":
        kind = "edit_and_report_validation"
    elif requires_write:
        kind = "edit"
    elif validation_mode == "must_run_report":
        kind = "inspect_and_report"
    else:
        kind = "chat_or_read"

    return {
        "kind": kind,
        "project_id": project_id,
        "requires_write": requires_write,
        "validation_mode": validation_mode,
        "explicit_validation_requested": explicit_validate,
        "named_validation_tool": "creator_project_validate" in lowered,
    }


def begin_task(data: dict, context: dict, continuing: bool, goal: str) -> tuple[dict, dict | None]:
    previous = data.get("task_checkpoint")
    if not continuing:
        data.pop("task_checkpoint", None)
        data.pop("task_plan", None)
        return {
            "goal": safe_data(goal[:8000]),
            "context": context,
            "contract": classify_task_contract(goal, context),
            "reads": {},
            "project_reads": [],
            "writes": [],
            "validations": [],
            "recent_tools": [],
        }, None

    # Older sessions have conversation memory but no saved reading cursor.
    if not previous:
        previous = {
            "goal": safe_data(goal[:8000]),
            "context": context,
            "contract": classify_task_contract(goal, context),
            "reads": {},
            "project_reads": [],
            "writes": [],
            "validations": [],
            "recent_tools": [],
        }
    # Continue the original operation. The browser only resends its scope.
    if "creator_task" in previous["context"]:
        context = {**context, "creator_task": previous["context"]["creator_task"]}
    if previous["context"] != context:
        raise coded_error(ValueError, "AGENT_TASK_CONTEXT_CHANGED", "Task context changed")
    previous.setdefault("contract", classify_task_contract(previous.get("goal", goal), context))
    previous.setdefault("project_reads", [])
    previous.setdefault("validations", [])
    data.pop("task_checkpoint", None)
    available = {a["id"] for a in data.get("attachments", [])}
    for aid, read in previous["reads"].items():
        if aid not in available:
            read.pop("excerpt", None)
            read["unavailable"] = True
    return previous, deepcopy(previous)


def compute_unread_ranges(total_chars: int, ranges: list[list[int]]) -> list[list[int]]:
    """Compute bounded unread [start, end] intervals for an attachment."""
    total = max(0, int(total_chars or 0))
    if total == 0:
        return []
    merged: list[list[int]] = []
    for raw in sorted(ranges):
        if len(raw) != 2:
            continue
        left = max(0, min(total, int(raw[0])))
        right = max(left, min(total, int(raw[1])))
        if right <= left:
            continue
        if merged and left <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], right)
        else:
            merged.append([left, right])
    unread: list[list[int]] = []
    cursor = 0
    for left, right in merged:
        if left > cursor:
            unread.append([cursor, left])
        cursor = max(cursor, right)
    if cursor < total:
        unread.append([cursor, total])
    return unread[:32]


def invalidate_attachment_cursors(
    data: dict[str, Any],
    *,
    name: str,
    old_ids: set[str],
    new_sha256: str,
) -> None:
    """Invalidate stale reading cursors whenever an attachment is replaced."""
    checkpoints: list[dict[str, Any]] = []
    if isinstance(data.get("task_checkpoint"), dict):
        checkpoints.append(data["task_checkpoint"])
    paused = data.get("paused_turn")
    if isinstance(paused, dict) and isinstance(paused.get("checkpoint"), dict):
        checkpoints.append(paused["checkpoint"])
    for cp in checkpoints:
        reads = cp.get("reads")
        if not isinstance(reads, dict):
            continue
        for aid, entry in list(reads.items()):
            if not isinstance(entry, dict):
                continue
            same_name = entry.get("name") == name
            if aid in old_ids or (same_name and entry.get("sha256") != new_sha256):
                entry.pop("excerpt", None)
                entry["ranges"] = []
                entry["next_offset"] = 0
                entry["has_more"] = True
                entry["stale"] = True
                entry["stale_reason"] = "attachment_replaced"


def record_read(task: dict, attachment: dict, start: int, chunk: str) -> list[list[int]]:
    total_chars = int(attachment.get("chars") or 0)
    if not chunk:
        existing = task.get("reads", {}).get(attachment["id"]) if isinstance(task.get("reads"), dict) else None
        if (
            isinstance(existing, dict)
            and not existing.get("stale")
            and (not existing.get("sha256") or existing.get("sha256") == attachment.get("sha256"))
        ):
            return compute_unread_ranges(total_chars, existing.get("ranges") or [])
        return compute_unread_ranges(total_chars, [])
    entry = task["reads"].setdefault(attachment["id"], {
        "name": attachment["name"],
        "chars": attachment["chars"],
        "version": int(attachment.get("version") or 1),
        "sha256": str(attachment.get("sha256") or ""),
        "ranges": [],
    })
    if entry.get("sha256") and attachment.get("sha256") and entry["sha256"] != attachment["sha256"]:
        entry["ranges"] = []
        entry.pop("stale", None)
    entry["version"] = int(attachment.get("version") or 1)
    entry["sha256"] = str(attachment.get("sha256") or "")
    # Parallel requests can finish out of order. Never skip an unread gap.
    ranges: list[list[int]] = []
    end = start + len(chunk)
    for left, right in sorted([*entry["ranges"], [start, end]]):
        if ranges and left <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], right)
        else:
            ranges.append([left, right])
    entry["ranges"] = ranges[:32]
    unread = compute_unread_ranges(int(attachment["chars"]), entry["ranges"])
    cursor = unread[0][0] if unread else int(attachment["chars"])
    entry.update(
        next_offset=cursor,
        has_more=bool(unread),
        unread_ranges=unread,
        last_range=[start, end],
        excerpt=safe_data(chunk[-800:]),
    )
    entry.pop("stale", None)
    return unread


def build_failure_diagnostics(
    session_data: dict[str, Any],
    checkpoint: dict[str, Any],
    *,
    project_id: str,
    reason: str,
) -> dict[str, Any]:
    """Build structured diagnostics on pause/failure so callers know what changed and what remains."""
    writes = [deepcopy(w) for w in (checkpoint.get("writes") or []) if isinstance(w, dict)][-16:]
    unread_attachments: list[dict[str, Any]] = []
    reads = checkpoint.get("reads") if isinstance(checkpoint.get("reads"), dict) else {}
    for att in session_data.get("attachments") or ():
        if not isinstance(att, dict):
            continue
        aid = str(att.get("id") or "")
        total = int(att.get("chars") or 0)
        read_entry = reads.get(aid) if isinstance(reads.get(aid), dict) else None
        if read_entry and not read_entry.get("stale"):
            unread = compute_unread_ranges(total, read_entry.get("ranges") or [])
        else:
            unread = [[0, total]] if total > 0 else []
        if unread:
            unread_attachments.append({
                "id": aid,
                "name": str(att.get("name") or ""),
                "version": int(att.get("version") or 1),
                "unread_ranges": unread,
            })
    pending_steps: list[dict[str, Any]] = []
    plan = session_data.get("task_plan")
    if isinstance(plan, dict) and isinstance(plan.get("steps"), list):
        pending_steps = [
            {"id": s.get("id"), "title": s.get("title"), "status": s.get("status")}
            for s in plan["steps"]
            if isinstance(s, dict) and s.get("status") not in {"done", "skipped"}
        ][:16]
    return safe_data({
        "project_id": project_id or None,
        "reason": str(reason or "stopped"),
        "committed_writes": writes,
        "unread_attachments": unread_attachments,
        "pending_steps": pending_steps,
    })


def _extract_project_and_revision(args: dict, result: dict[str, Any]) -> tuple[str, int | None]:
    inner = result.get("result") if isinstance(result.get("result"), dict) else result
    project = inner.get("project") if isinstance(inner, dict) and isinstance(inner.get("project"), dict) else {}
    project_id = str(
        project.get("id")
        or (inner.get("project_id") if isinstance(inner, dict) else "")
        or args.get("project_id")
        or ""
    ).strip()
    revision = project.get("revision")
    if not isinstance(revision, int) and isinstance(inner, dict) and isinstance(inner.get("revision"), int):
        revision = inner["revision"]
    if not isinstance(revision, int) and isinstance(args.get("expected_revision"), int):
        revision = args["expected_revision"]
    return project_id, revision if isinstance(revision, int) else None


def record_project_observation(task: dict, name: str, args: dict, result: dict[str, Any]) -> None:
    """Record authoritative Creator project reads and explicit validation checks."""
    if not isinstance(result, dict) or result.get("ok") is False:
        if name not in _CREATOR_VALIDATION_TOOLS or not isinstance(result, dict):
            return
    project_id, revision = _extract_project_and_revision(args, result)
    if not project_id:
        return
    if name in _CREATOR_READ_EVIDENCE_TOOLS:
        reads = task.setdefault("project_reads", [])
        entry: dict[str, Any] = {"tool": name, "project_id": project_id}
        if revision is not None:
            entry["revision"] = revision
        path = result.get("path") or args.get("path")
        if isinstance(path, str) and path:
            entry["path"] = path[:240]
        file_hash = result.get("file_hash")
        if isinstance(file_hash, str) and file_hash:
            entry["file_hash"] = file_hash[:120]
        reads.append(safe_data(entry))
        del reads[:-32]
    elif name in _CREATOR_VALIDATION_TOOLS:
        ok_flag = result.get("ok") is True and result.get("valid") is not False
        errors = result.get("errors") if isinstance(result.get("errors"), list) else []
        passed = bool(ok_flag and not errors)
        # creator_project_compile succeeds vacuously on non-manuscript projects
        # without checking plugin.json; never let a vacuous compile(ok=True)
        # mask a failed creator_project_validate or auto_validation result.
        if name == "creator_project_compile" and passed and not result.get("artifacts"):
            return
        validations = task.setdefault("validations", [])
        validations.append(safe_data({
            "tool": name,
            "project_id": project_id,
            "revision": revision,
            "ok": passed,
            "error_count": len(errors),
            "explicit": True,
        }))
        del validations[:-16]


def record_write(task: dict, name: str, args: dict, result: dict[str, Any]) -> None:
    # Only successful mutations arrive here. Keep references, never full tool
    # arguments, file bodies, approval credentials or executable instructions.
    inner = result.get("result") if isinstance(result.get("result"), dict) else result
    project_id, revision = _extract_project_and_revision(args, result)
    item: dict[str, Any] = {"tool": name}
    if project_id:
        item["project_id"] = project_id[:240]
    if revision is not None:
        item["revision"] = str(revision)[:240]
    paths: list[str] = []
    if isinstance(inner, dict):
        changed = inner.get("changed")
        if isinstance(changed, list):
            paths.extend(str(p)[:240] for p in changed if isinstance(p, str) and p)
        if isinstance(inner.get("path"), str) and inner["path"] not in paths:
            paths.append(inner["path"][:240])
    for source in (args, result, inner):
        if isinstance(source, dict):
            for key in ("project_id", "path", "revision", "draft_id"):
                if key not in item and isinstance(source.get(key), (str, int)):
                    item[key] = str(source[key])[:240]
    if paths:
        item["paths"] = paths[:16]
    auto_val = inner.get("auto_validation") if isinstance(inner, dict) else None
    if isinstance(auto_val, dict) and isinstance(auto_val.get("ok"), bool):
        item["auto_validation_ok"] = auto_val["ok"]
        if project_id:
            validations = task.setdefault("validations", [])
            validations.append(safe_data({
                "tool": f"{name}:auto_validation",
                "project_id": project_id,
                "revision": revision,
                "ok": auto_val["ok"],
                "error_count": int(auto_val.get("error_count") or 0),
                "explicit": False,
            }))
            del validations[:-16]
    task["writes"].append(safe_data(item))
    del task["writes"][:-32]


def evaluate_current_project(checkpoint: dict, final_text: str, store: Any, owner: str, pid: str):
    """Read authoritative evidence once, after the last provider response."""
    contract = checkpoint.get("contract") or {}
    current = {}
    if pid and store is not None:
        try:
            current = store.read(owner, pid).get("project") or {}
        except (KeyError, ValueError, PermissionError, OSError):
            pass
    revision = current.get("revision")
    status, evidence = evaluate_task_completion(
        checkpoint, final_text=final_text, current_revision=revision,
    )
    if contract.get("kind") == "chat_or_read" or not pid:
        return status, evidence
    if not isinstance(revision, int):
        evidence.update(verified=False, reason="project_unavailable")
        return "unverified", evidence
    if contract.get("creator_task") == "fill_manifest":
        try:
            doc = json.loads((current.get("files") or {}).get("plugin.json", ""))
        except (ValueError, TypeError):
            doc = None
        if not isinstance(doc, dict) or not all(
            isinstance(doc.get(k), str) and doc[k].strip() for k in ("name", "id", "description")
        ):
            evidence.update(verified=False, reason="incomplete_manifest")
            return "unverified", evidence
    return status, evidence


def evaluate_task_completion(
    checkpoint: dict[str, Any],
    *,
    final_text: str,
    current_revision: int | None = None,
) -> tuple[str, dict[str, Any]]:
    """Separate reply completion, committed writes, and validation results."""
    contract = checkpoint.get("contract") if isinstance(checkpoint.get("contract"), dict) else {}
    target_pid = str(contract.get("project_id") or "")
    requires_write = bool(contract.get("requires_write"))
    validation_mode = str(contract.get("validation_mode") or "none")
    kind = str(contract.get("kind") or "chat_or_read")

    writes = [
        w for w in (checkpoint.get("writes") or [])
        if isinstance(w, dict) and (not target_pid or str(w.get("project_id") or "") == target_pid)
    ]
    def _as_int(val: Any) -> int | None:
        if isinstance(val, bool):
            return None
        if isinstance(val, int):
            return val
        if isinstance(val, str) and val.strip().isdigit():
            return int(val.strip())
        return None

    latest_write_rev = max(
        (rev for w in writes if (rev := _as_int(w.get("revision"))) is not None),
        default=None,
    )
    validations = [
        v for v in (checkpoint.get("validations") or [])
        if isinstance(v, dict) and (not target_pid or str(v.get("project_id") or "") == target_pid)
    ]
    min_rev = current_revision if current_revision is not None else latest_write_rev
    fresh_validations = [
        v for v in validations
        if min_rev is None or (type(v.get("revision")) is int and v["revision"] == min_rev)
    ]
    explicit_validations = [
        v for v in fresh_validations if v.get("explicit") and v.get("tool") == "creator_project_validate"
    ]
    latest_val = (explicit_validations[-1] if explicit_validations else (fresh_validations[-1] if fresh_validations else None))

    reads = [
        r for r in (checkpoint.get("project_reads") or [])
        if isinstance(r, dict) and (not target_pid or str(r.get("project_id") or "") == target_pid)
        and (current_revision is None or r.get("revision") == current_revision)
    ]

    evidence: dict[str, Any] = {
        "contract_kind": kind,
        "project_id": target_pid or None,
        "reply_finished": True,
        "write_committed": bool(writes),
        "write_count": len(writes),
        "latest_write_revision": latest_write_rev,
        "validation_ran": latest_val is not None,
        "validation_ok": latest_val["ok"] if latest_val is not None else None,
        "validation_revision": latest_val.get("revision") if latest_val is not None else None,
        "satisfied_without_write": False,
        "verified": True,
        "reason": None,
    }

    if kind == "chat_or_read":
        return "completed", evidence

    if current_revision is not None and writes and latest_write_rev != current_revision:
        evidence.update(verified=False, reason="project_revision_changed")
        return "unverified", evidence
    needs_report = validation_mode == "must_run_report" and contract.get("explicit_validation_requested")
    if (needs_report or (validation_mode == "must_pass" and contract.get("named_validation_tool"))) and not explicit_validations:
        evidence.update(verified=False, reason="missing_validation_report")
        return "unverified", evidence

    patterns = _load_patterns()
    lowered = str(final_text or "").strip().lower()
    claims_write = _contains_any(lowered, patterns["false_write_claims"])
    notes_already_satisfied = _contains_any(lowered, patterns["already_satisfied_markers"])

    if requires_write:
        if writes:
            if validation_mode == "must_pass":
                if latest_val is None:
                    evidence.update(verified=False, reason="missing_validation_evidence")
                    return "unverified", evidence
                if latest_val["ok"] is not True:
                    evidence.update(verified=False, reason="validation_failed_after_write")
                    return "saved_validation_failed", evidence
                return "completed", evidence
            if validation_mode == "must_run_report":
                if latest_val is None:
                    evidence.update(verified=False, reason="missing_validation_report")
                    return "unverified", evidence
                return "completed", evidence
            return "completed", evidence

        # No write occurred. Only an authoritative read of the current revision
        # without falsely claiming a fresh write can prove the goal is already met.
        if reads and not claims_write and notes_already_satisfied:
            if validation_mode == "must_pass" and (latest_val is None or latest_val["ok"] is not True):
                evidence.update(verified=False, reason="validation_not_passed")
                return "unverified", evidence
            evidence["satisfied_without_write"] = True
            return "completed", evidence

        evidence.update(
            verified=False,
            reason="unverified_claim_without_write" if claims_write else "missing_write_evidence",
        )
        return "unverified", evidence

    if validation_mode == "must_run_report":
        if latest_val is None:
            evidence.update(verified=False, reason="missing_validation_evidence")
            return "unverified", evidence
        return "completed", evidence

    return "completed", evidence
