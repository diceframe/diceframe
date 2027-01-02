"""Per-consumer projections over one SceneProjection (R3b-3).

Every AI consumer reads the same objective source projection but only the
sections it owns:

* ``check_planner`` only needs adjudication material (``gm_guidance`` and
  ``resolution`` blocks), never narration prose, recaps or history;
* ``completion`` needs every legal active node's resolution (including
  non-focused active nodes) plus run state;
* ``quality_review`` needs the candidate-relevant source text together with the
  public/GM-only boundary so it can flag leaks or source contradictions.

Plans reuse the R3a-1 ``TurnContextPlan`` shape and never persist anything.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from src.llm.turn_context import (
    LEGACY_SEPARATOR,
    TurnContextPlan,
    TurnContextSection,
    render_turn_context_plan,
    validate_turn_context_plan,
)

CHECK_PLANNER = "check_planner"
COMPLETION = "completion"
QUALITY_REVIEW = "quality_review"

ADJUDICATION_ROLES = frozenset({"gm_guidance", "resolution"})
PUBLIC_ROLES = frozenset({"narration"})
GM_ONLY_ROLES = frozenset({"gm_guidance", "resolution", "reference"})


def _role_list(raw: Any, default: tuple[str, ...] = ()) -> list[str]:
    if isinstance(raw, list):
        return [str(role) for role in raw if str(role)]
    if isinstance(raw, str) and raw:
        return [raw]
    return list(default)


def _source_entries(projection: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalized deduplicated source blocks from inline + resolution."""
    sources = projection.get("sources")
    if not isinstance(sources, Mapping):
        return []
    by_ref: dict[str, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    for bucket, default_roles in (("inline", ("narration",)), ("resolution", ("resolution",))):
        raw_entries = sources.get(bucket)
        if not isinstance(raw_entries, list):
            continue
        for entry in raw_entries:
            if not isinstance(entry, Mapping):
                continue
            text = str(entry.get("text") or "")
            ref = str(entry.get("ref") or "")
            if not text:
                continue
            roles = _role_list(entry.get("roles"), default_roles)
            via = [str(item) for item in entry.get("via") or [] if str(item)]
            existing = by_ref.get(ref) if ref else None
            if existing is not None:
                for role in roles:
                    if role not in existing["roles"]:
                        existing["roles"].append(role)
                for item in via:
                    if item not in existing["via"]:
                        existing["via"].append(item)
                continue
            row = {"ref": ref, "roles": roles, "text": text, "via": via}
            if ref:
                by_ref[ref] = row
            ordered.append(row)
    return ordered


def _section(
    section_id: str,
    kind: str,
    trust: str,
    requirement: str,
    consumer: str,
    text: str,
    *,
    provenance: tuple[str, ...] = (),
    overflow: str = "fail",
) -> TurnContextSection:
    return TurnContextSection(
        id=section_id,
        kind=kind,
        trust=trust,
        requirement=requirement,
        consumer=consumer,
        text=text,
        budget_chars=len(text),
        provenance=provenance,
        overflow=overflow,
        join_before=LEGACY_SEPARATOR,
    )


def _plan(consumer: str, sections: list[TurnContextSection]) -> TurnContextPlan:
    plan = TurnContextPlan(consumer=consumer, recipe="structured", sections=tuple(sections))
    validate_turn_context_plan(plan)
    return plan


def check_planner_source_blocks(projection: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Full adjudication blocks only; narration/reference are excluded."""
    if not isinstance(projection, Mapping):
        return []
    blocks: list[dict[str, Any]] = []
    for entry in _source_entries(dict(projection)):
        roles = [role for role in entry["roles"] if role in ADJUDICATION_ROLES]
        if not roles:
            continue
        blocks.append({
            "ref": entry["ref"],
            "roles": roles,
            "text": entry["text"],
            "via": list(entry["via"]),
        })
    return blocks


def build_check_planner_plan(projection: dict[str, Any] | None) -> TurnContextPlan:
    sections = [
        _section(
            f"source:{entry['ref'] or index}", "module_source", "authored_source", "required",
            CHECK_PLANNER, entry["text"], provenance=(entry["ref"],) if entry["ref"] else (),
        )
        for index, entry in enumerate(check_planner_source_blocks(projection))
    ]
    return _plan(CHECK_PLANNER, sections)


def completion_source_blocks(projection: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every legal active node's resolution from the projection, in order."""
    if not isinstance(projection, Mapping):
        return []
    out: list[dict[str, Any]] = []
    for entry in _source_entries(dict(projection)):
        if "resolution" not in entry["roles"]:
            continue
        out.append({
            "ref": entry["ref"],
            "text": entry["text"],
            "via": list(entry["via"]),
        })
    return out


def build_completion_plan(
    projection: dict[str, Any] | None,
    *,
    run_state: Mapping[str, Any] | None = None,
) -> TurnContextPlan:
    sections = [
        _section(
            f"resolution:{entry['ref'] or index}", "resolution", "authored_source", "required",
            COMPLETION, entry["text"], provenance=(entry["ref"],) if entry["ref"] else (),
        )
        for index, entry in enumerate(completion_source_blocks(projection))
    ]
    if isinstance(run_state, Mapping) and run_state:
        text = json.dumps(dict(run_state), ensure_ascii=False, separators=(",", ":"), default=str)
        sections.append(_section(
            "run_state", "run_state", "authoritative", "required", COMPLETION, text,
        ))
    return _plan(COMPLETION, sections)


def quality_review_payload(projection: dict[str, Any] | None) -> dict[str, Any]:
    """Candidate-relevant source evidence plus the public/GM-only boundary."""
    if not isinstance(projection, Mapping):
        return {"source_evidence": [], "secret_boundary": {"public_refs": [], "gm_only_refs": []}}
    evidence: list[dict[str, Any]] = []
    public_refs: list[str] = []
    gm_only_refs: list[str] = []
    seen_refs: set[str] = set()
    for entry in _source_entries(dict(projection)):
        ref = entry["ref"]
        evidence.append({"ref": ref, "roles": list(entry["roles"]), "text": entry["text"]})
        if not ref or ref in seen_refs:
            continue
        seen_refs.add(ref)
        roles = set(entry["roles"])
        if roles & GM_ONLY_ROLES:
            gm_only_refs.append(ref)
        elif roles & PUBLIC_ROLES:
            public_refs.append(ref)
    sources = projection.get("sources")
    references = sources.get("references") if isinstance(sources, Mapping) else None
    if isinstance(references, list):
        for entry in references:
            if not isinstance(entry, Mapping):
                continue
            ref = str(entry.get("ref") or "")
            if not ref or ref in seen_refs:
                continue
            seen_refs.add(ref)
            if ref not in gm_only_refs:
                gm_only_refs.append(ref)
    return {
        "source_evidence": evidence,
        "secret_boundary": {"public_refs": public_refs, "gm_only_refs": gm_only_refs},
    }


def build_quality_review_plan(projection: dict[str, Any] | None) -> TurnContextPlan:
    payload = quality_review_payload(projection)
    sections: list[TurnContextSection] = []
    if payload["source_evidence"]:
        evidence_text = "\n\n".join(
            f"[{item['ref']}] roles={','.join(item['roles'])}\n{item['text']}"
            for item in payload["source_evidence"]
        )
        sections.append(_section(
            "source_evidence", "module_source", "authored_source", "required",
            QUALITY_REVIEW, evidence_text,
            provenance=tuple(item["ref"] for item in payload["source_evidence"] if item["ref"]),
        ))
    boundary = payload["secret_boundary"]
    if boundary["public_refs"] or boundary["gm_only_refs"]:
        boundary_text = json.dumps(boundary, ensure_ascii=False, separators=(",", ":"))
        sections.append(_section(
            "secret_boundary", "runtime_directive", "runtime_guidance", "required",
            QUALITY_REVIEW, boundary_text,
        ))
    return _plan(QUALITY_REVIEW, sections)


def render_consumer_plan(plan: TurnContextPlan) -> str:
    return render_turn_context_plan(plan)


__all__ = [
    "ADJUDICATION_ROLES",
    "CHECK_PLANNER",
    "COMPLETION",
    "GM_ONLY_ROLES",
    "PUBLIC_ROLES",
    "QUALITY_REVIEW",
    "build_check_planner_plan",
    "build_completion_plan",
    "build_quality_review_plan",
    "check_planner_source_blocks",
    "completion_source_blocks",
    "quality_review_payload",
    "render_consumer_plan",
]
