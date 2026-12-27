"""Bounded continuation metadata, project scope guards, and task completion evidence.

Never a source of authority or replayable calls.
"""
from __future__ import annotations

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from .assistant_agent_contracts import safe_data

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
    return any(phrase in text_lower for phrase in phrases)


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
        raise PermissionError(
            f"Current Creator Studio task is bound to project {bound_project_id}; "
            f"cannot operate on {target_pid or 'unknown project'}"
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
    patterns = _load_patterns()
    lowered = str(goal or "").strip().lower()
    has_edit_verb = _contains_any(lowered, patterns["edit_verbs"])
    starts_readonly = any(lowered.startswith(prefix) for prefix in patterns["readonly_only_prefixes"])
    requires_write = has_edit_verb and not (starts_readonly and not any(
        token in lowered for token in ("fix", "edit", "change", "update", "write", "patch", "fill")
    ))
    wants_must_pass = _contains_any(lowered, patterns["validate_must_pass"])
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
    if previous["context"] != context:
        raise ValueError("Task context changed")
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


def record_read(task: dict, attachment: dict, start: int, chunk: str) -> None:
    if not chunk:
        return
    entry = task["reads"].setdefault(attachment["id"], {
        "name": attachment["name"], "chars": attachment["chars"], "ranges": [],
    })
    # Parallel requests can finish out of order. Never skip an unread gap.
    ranges: list[list[int]] = []
    end = start + len(chunk)
    for left, right in sorted([*entry["ranges"], [start, end]]):
        if ranges and left <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], right)
        else:
            ranges.append([left, right])
    entry["ranges"] = ranges[:32]
    cursor = ranges[0][1] if ranges[0][0] == 0 else 0
    entry.update(next_offset=cursor, has_more=cursor < attachment["chars"],
                 last_range=[start, end], excerpt=safe_data(chunk[-800:]))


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
        validations = task.setdefault("validations", [])
        ok_flag = result.get("ok") is True and result.get("valid") is not False
        errors = result.get("errors") if isinstance(result.get("errors"), list) else []
        validations.append(safe_data({
            "tool": name,
            "project_id": project_id,
            "revision": revision,
            "ok": bool(ok_flag and not errors),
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
        item["revision"] = revision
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
                    item[key] = source[key] if isinstance(source[key], int) else str(source[key])[:240]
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
    latest_write_rev = max(
        (int(w["revision"]) for w in writes if isinstance(w.get("revision"), int)),
        default=None,
    )
    validations = [
        v for v in (checkpoint.get("validations") or [])
        if isinstance(v, dict) and (not target_pid or str(v.get("project_id") or "") == target_pid)
    ]
    min_rev = latest_write_rev if latest_write_rev is not None else current_revision
    fresh_validations = [
        v for v in validations
        if min_rev is None or (isinstance(v.get("revision"), int) and v["revision"] >= min_rev)
    ]
    explicit_validations = [v for v in fresh_validations if v.get("explicit")]
    latest_val = (explicit_validations[-1] if explicit_validations else (fresh_validations[-1] if fresh_validations else None))

    reads = [
        r for r in (checkpoint.get("project_reads") or [])
        if isinstance(r, dict) and (not target_pid or str(r.get("project_id") or "") == target_pid)
        and (current_revision is None or not isinstance(r.get("revision"), int) or r["revision"] == current_revision)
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
                if not explicit_validations and latest_val is None:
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
