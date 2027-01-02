"""Rule-neutral batch expansion and diff for explicit node ``source_refs`` (R4-1).

Runtime Plans only store per-node explicit references.  This module implements
the editor-side "select targets -> preview expansion -> confirm atomic patch"
algorithm: identity is ``(ref, role)``, existing entries keep their order,
updates stay in place, additions append, and removed entries are matched exactly
so the same ref with another role is never touched.  No runtime inheritance,
``inherited_from`` or ``batch_id`` fields are produced.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from src.adventures.gate_syntax import GateError, validate_gates
from src.adventures.source_blocks import MAX_SOURCE_REFS_PER_NODE, SOURCE_REF_ROLES
from src.content_modules.import_workspace_patch import plan_content_digest
from src.content_modules.source_authoring import (
    BATCH_OPERATIONS,
    MAX_BATCH_CHANGED_NODES,
    MAX_BATCH_TARGET_NODES,
    REFERENCE_ROLE,
    SOURCE_REF_ENTRY_KEYS,
    SOURCE_REF_PREFIXES,
)

PlanValidator = Callable[[dict[str, Any]], Sequence[Mapping[str, Any]] | None]


class BatchRefError(ValueError):
    """Typed batch request failure with stable error code and optional issues."""

    def __init__(
        self, code: str, detail: str = "", *, issues: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        super().__init__(detail or code)
        self.code = code
        self.issues = [dict(item) for item in issues]


def _issue(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "severity": "blocker", "path": path, "message": message}


def _records(value: Any) -> list[dict[str, Any]]:
    return [item for item in (value or []) if isinstance(item, dict)]


def _identity(entry: Mapping[str, Any]) -> tuple[str, str]:
    return (str(entry.get("ref") or ""), str(entry.get("role") or ""))


def _parse_request(
    target_node_ids: Any, operation: Any, entry: Any,
) -> tuple[list[str], str, dict[str, Any]]:
    if operation not in BATCH_OPERATIONS:
        raise BatchRefError("batch_invalid_request", "operation must be upsert or remove")
    if (
        isinstance(target_node_ids, (str, bytes))
        or not isinstance(target_node_ids, Sequence)
        or not target_node_ids
        or len(target_node_ids) > MAX_BATCH_TARGET_NODES
    ):
        raise BatchRefError("batch_invalid_request", "target_node_ids must be a non-empty list")
    node_ids: list[str] = []
    for item in target_node_ids:
        if not isinstance(item, str) or not item.strip() or item in node_ids:
            raise BatchRefError("batch_invalid_request", "target_node_ids must be unique node IDs")
        node_ids.append(item)
    if not isinstance(entry, Mapping):
        raise BatchRefError("batch_invalid_request", "entry must be an object")
    extra = sorted(set(entry) - set(SOURCE_REF_ENTRY_KEYS))
    if extra:
        raise BatchRefError("batch_invalid_request", f"unknown entry field {extra[0]!r}")
    ref = entry.get("ref")
    role = entry.get("role")
    if not isinstance(ref, str) or not ref.strip():
        raise BatchRefError("batch_ref_invalid", "entry.ref must be a non-empty string")
    if not isinstance(role, str) or not role.strip():
        raise BatchRefError("batch_role_invalid", "entry.role must be a non-empty string")
    if "usage_hint" in entry and not isinstance(entry["usage_hint"], str):
        raise BatchRefError("batch_invalid_request", "entry.usage_hint must be a string")
    cleaned = {key: copy.deepcopy(value) for key, value in entry.items() if key in SOURCE_REF_ENTRY_KEYS}
    return node_ids, str(operation), cleaned


def _source_index(plan: Mapping[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    library = plan.get("source_library")
    if not isinstance(library, dict):
        return {}, {}
    blocks = {
        str(row["block_id"]): row
        for row in _records(library.get("blocks"))
        if isinstance(row.get("block_id"), str)
    }
    sections = {
        str(row["section_id"]): row
        for row in _records(library.get("sections"))
        if isinstance(row.get("section_id"), str)
    }
    return blocks, sections


def _section_path(section_id: str, sections: Mapping[str, dict[str, Any]]) -> str:
    titles: list[str] = []
    seen: set[str] = set()
    current = section_id
    while current in sections and current not in seen:
        seen.add(current)
        row = sections[current]
        titles.insert(0, str(row.get("title") or current))
        parent = str(row.get("parent_ref") or "")
        current = parent.partition(":")[2] if parent.startswith("source_section:") else ""
    return " / ".join(titles)


def _validate_entry_semantics(
    entry: Mapping[str, Any],
    blocks: Mapping[str, dict[str, Any]],
    sections: Mapping[str, dict[str, Any]],
    issues: list[dict[str, str]],
    *,
    operation: str,
) -> dict[str, Any] | None:
    ref = str(entry["ref"])
    role = str(entry["role"])
    prefix, _, target_id = ref.partition(":")
    if f"{prefix}:" not in SOURCE_REF_PREFIXES or not target_id:
        issues.append(_issue("batch_ref_unresolved", "entry.ref", f"ref does not resolve: {ref!r}"))
        resolved = None
    elif prefix == "source_block":
        resolved = blocks.get(target_id)
        if resolved is None:
            issues.append(_issue("batch_ref_unresolved", "entry.ref", f"ref does not resolve: {ref!r}"))
        else:
            section_ref = str(resolved.get("section_ref") or "")
            resolved = {
                "ref": ref,
                "name": str(resolved.get("name") or target_id),
                "section_path": _section_path(section_ref.partition(":")[2], sections),
            }
    else:
        section = sections.get(target_id)
        if section is None:
            issues.append(_issue("batch_ref_unresolved", "entry.ref", f"ref does not resolve: {ref!r}"))
            resolved = None
        else:
            resolved = {
                "ref": ref,
                "name": str(section.get("title") or target_id),
                "section_path": _section_path(target_id, sections),
            }
    if role not in SOURCE_REF_ROLES:
        issues.append(_issue("batch_role_invalid", "entry.role", f"role must be one of {SOURCE_REF_ROLES}"))
    if operation == "upsert" and role == REFERENCE_ROLE and not isinstance(entry.get("usage_hint"), str):
        issues.append(_issue("batch_usage_hint_required", "entry.usage_hint", "reference role requires a usage_hint"))
    conditions = entry.get("conditions")
    if conditions not in (None, []):
        try:
            validate_gates(conditions, label="entry.conditions")
        except (GateError, ValueError) as exc:
            issues.append(_issue("batch_conditions_invalid", "entry.conditions", str(exc)))
    return resolved


def _compute_batch(
    plan: Mapping[str, Any],
    *,
    target_node_ids: Sequence[str],
    operation: str,
    entry: Mapping[str, Any],
    base_digest: str | None = None,
) -> dict[str, Any]:
    node_ids, operation, entry = _parse_request(target_node_ids, operation, entry)
    issues: list[dict[str, str]] = []
    blocks, sections = _source_index(plan)
    resolved_ref = _validate_entry_semantics(entry, blocks, sections, issues, operation=operation)

    adv = plan.get("adventure")
    adv = adv if isinstance(adv, dict) else {}
    nodes = _records(adv.get("nodes"))
    positions = {
        str(row["id"]): index
        for index, row in enumerate(nodes)
        if isinstance(row.get("id"), str)
    }
    missing = [node_id for node_id in node_ids if node_id not in positions]
    if missing:
        raise BatchRefError("batch_node_not_found", f"unknown target node: {missing[0]}")

    identity = _identity(entry)
    diffs: list[dict[str, Any]] = []
    ops: list[dict[str, Any]] = []
    candidate = copy.deepcopy(dict(plan))
    candidate_adv = candidate.get("adventure")
    candidate_nodes = _records(
        candidate_adv.get("nodes") if isinstance(candidate_adv, dict) else None,
    )
    affected_chapters: set[str] = set()
    affected_scenes: set[str] = set()

    for node_id in node_ids:
        index = positions[node_id]
        node = nodes[index]
        before = [dict(row) for row in _records(node.get("source_refs"))]
        after = [dict(row) for row in before]
        action = "unchanged"
        previous: dict[str, Any] | None = None
        changed_entry: dict[str, Any] | None = None
        matches = [pos for pos, row in enumerate(before) if _identity(row) == identity]
        if operation == "upsert":
            if matches:
                pos = matches[0]
                previous = dict(before[pos])
                merged = dict(before[pos])
                merged.update(copy.deepcopy(entry))
                if merged != before[pos]:
                    after[pos] = merged
                    action = "update"
                    changed_entry = dict(merged)
            else:
                after.append(copy.deepcopy(entry))
                action = "insert"
                changed_entry = copy.deepcopy(entry)
        else:
            if matches:
                previous = dict(before[matches[0]])
                changed_entry = dict(previous)
                drop = set(matches)
                after = [row for pos, row in enumerate(after) if pos not in drop]
                action = "delete"
        if len(after) > MAX_SOURCE_REFS_PER_NODE:
            issues.append(_issue(
                "batch_ref_limit_exceeded",
                f"adventure.nodes[{index}].source_refs",
                f"node {node_id} exceeds {MAX_SOURCE_REFS_PER_NODE} entries",
            ))
        chapter_id = node.get("chapter_id")
        scene_ref = node.get("scene_ref")
        if isinstance(chapter_id, str) and chapter_id:
            affected_chapters.add(chapter_id)
        if isinstance(scene_ref, str) and scene_ref:
            affected_scenes.add(scene_ref)
        if action != "unchanged":
            diffs.append({
                "node_id": node_id,
                "chapter_id": str(chapter_id or ""),
                "scene_ref": str(scene_ref or ""),
                "status": action,
                "before": before,
                "after": after,
                "entry": changed_entry,
                "previous": previous,
            })
            ops.append({
                "op": "set",
                "path": ["adventure", "nodes", index, "source_refs"],
                "value": after,
            })
        candidate_nodes[index]["source_refs"] = after

    selected = set(node_ids)
    sibling_reasons: dict[str, list[str]] = {}
    for group_key, singular in (("objectives", "objective"), ("milestones", "milestone")):
        for group in _records(adv.get(group_key)):
            raw_members = group.get("node_ids")
            member_ids = [
                item for item in (raw_members or [])
                if isinstance(item, str) and item.strip()
            ]
            if not (selected & set(member_ids)):
                continue
            for member in member_ids:
                if member not in selected and member in positions:
                    reasons = sibling_reasons.setdefault(member, [])
                    if singular not in reasons:
                        reasons.append(singular)
    excluded: list[dict[str, Any]] = []
    for node_id in sorted(sibling_reasons):
        node = nodes[positions[node_id]]
        excluded.append({
            "node_id": node_id,
            "reasons": sibling_reasons[node_id],
            "has_entry": any(
                _identity(row) == identity for row in _records(node.get("source_refs"))
            ),
            "chapter_id": str(node.get("chapter_id") or ""),
            "scene_ref": str(node.get("scene_ref") or ""),
        })

    base_digest_matched = base_digest is None or base_digest == plan_content_digest(plan)
    if not base_digest_matched:
        issues.append(_issue(
            "batch_base_digest_mismatch", "base_digest",
            "plan changed since preview; refresh the preview before confirming",
        ))
    if len(diffs) > MAX_BATCH_CHANGED_NODES:
        issues.append(_issue(
            "batch_too_large", "target_node_ids",
            f"batch would change {len(diffs)} nodes, exceeding {MAX_BATCH_CHANGED_NODES}",
        ))

    return {
        "base_digest": base_digest or "",
        "current_digest": plan_content_digest(plan),
        "base_digest_matched": base_digest_matched,
        "operation": operation,
        "entry": dict(entry),
        "target_node_ids": list(node_ids),
        "candidate": candidate,
        "candidate_digest": plan_content_digest(candidate),
        "reference": resolved_ref,
        "diff": diffs,
        "ops": ops,
        "excluded_targets": excluded,
        "affected_chapters": sorted(affected_chapters),
        "affected_scenes": sorted(affected_scenes),
        "issues": issues,
    }


def _extend_issues(
    issues: list[dict[str, str]],
    validate_plan: PlanValidator | None,
    candidate: dict[str, Any],
) -> list[dict[str, str]]:
    if validate_plan is not None:
        for item in validate_plan(copy.deepcopy(candidate)) or ():
            if isinstance(item, Mapping) and str(item.get("severity", "blocker")) == "blocker":
                issues.append({
                    "code": str(item.get("code") or "plan_invalid"),
                    "severity": "blocker",
                    "path": str(item.get("path") or ""),
                    "message": str(item.get("message") or ""),
                })
    deduped: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in issues:
        key = (str(item.get("code") or ""), str(item.get("path") or ""), str(item.get("message") or ""))
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def preview_source_ref_batch(
    plan: Mapping[str, Any],
    *,
    target_node_ids: Sequence[str],
    operation: str,
    entry: Mapping[str, Any],
    base_digest: str | None = None,
    validate_plan: PlanValidator | None = None,
) -> dict[str, Any]:
    """Return a non-mutating candidate diff plus all validation issues."""

    result = _compute_batch(
        plan,
        target_node_ids=target_node_ids,
        operation=operation,
        entry=entry,
        base_digest=base_digest,
    )
    issues = _extend_issues(result["issues"], validate_plan, result["candidate"])
    result["issues"] = issues
    result["ok"] = not issues
    result["has_changes"] = bool(result["diff"])
    result["changed_node_count"] = len(result["diff"])
    result.pop("candidate", None)
    result.pop("ops", None)
    return result


def build_batch_ops(
    plan: Mapping[str, Any],
    *,
    target_node_ids: Sequence[str],
    operation: str,
    entry: Mapping[str, Any],
    base_digest: str | None = None,
    validate_plan: PlanValidator | None = None,
) -> dict[str, Any]:
    """Compute typed ``source_refs`` replacement ops for confirmed batch apply."""

    result = _compute_batch(
        plan,
        target_node_ids=target_node_ids,
        operation=operation,
        entry=entry,
        base_digest=base_digest,
    )
    issues = _extend_issues(result["issues"], validate_plan, result["candidate"])
    if issues:
        raise BatchRefError(str(issues[0].get("code") or "batch_invalid"), issues=issues)
    return {
        "ops": result["ops"],
        "diff": result["diff"],
        "base_digest": result["base_digest"],
        "candidate_digest": result["candidate_digest"],
        "changed_node_count": len(result["diff"]),
    }


__all__ = ["BatchRefError", "build_batch_ops", "preview_source_ref_batch"]
