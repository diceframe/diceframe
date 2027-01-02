"""Turn context plan, renderer and trace shape for AI consumers (R3a-1).

The plan is the single assembly structure for consumer-facing context text.
R3a-1 wraps the existing legacy main-narrative assembly into a plan so the
rendered output stays byte-identical; later structured recipes reuse the same
renderer without changing trust or permission boundaries.

This module is ruleset-agnostic and performs no I/O.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

MAIN_NARRATIVE = "main_narrative"
CONSUMERS = frozenset({
    "main_narrative",
    "check_planner",
    "completion",
    "quality_review",
    "actor_planning",
    "npc_dialogue",
})
TRUST_LEVELS = frozenset({
    "authored_source",
    "authoritative",
    "derived_memory",
    "runtime_guidance",
    "untrusted_player",
})
REQUIREMENTS = frozenset({"required", "optional"})
OVERFLOW_POLICIES = frozenset({"fail", "shrink", "summarize_or_omit", "omit"})
RECIPES = frozenset({"legacy", "structured"})
SECTION_KINDS = frozenset({
    "scene",
    "scene_control",
    "scene_projection",
    "module_source",
    "resolution",
    "reference_index",
    "lorebook",
    "recap",
    "confirmed_items",
    "party_backstory",
    "pinned_memories",
    "history",
    "plot",
    "run_state",
    "authoritative_economy",
    "memory",
    "private_perceptions",
    "player_input",
    "runtime_directive",
    "director_steer",
    "overreach_guard",
    "world_state",
    "world_legality",
    "world_events",
    "authoritative_events",
    "authoritative_rolls",
    "scene_reminder",
})
LEGACY_SEPARATOR = "\n\n---\n\n"


@dataclass(frozen=True)
class LegacySectionSpec:
    """Static metadata for one legacy section id (budgets are runtime values)."""

    kind: str
    trust: str
    requirement: str
    overflow: str
    track: bool = True
    join_before: str = LEGACY_SEPARATOR


# Section ids are exactly the legacy ids tracked by context_builder so the
# existing trace ``sections`` list and shrink priorities stay unchanged.
LEGACY_SECTION_SPECS: dict[str, LegacySectionSpec] = {
    "scene_objectives": LegacySectionSpec("scene", "authored_source", "required", "omit"),
    "lorebook": LegacySectionSpec("lorebook", "authored_source", "optional", "omit"),
    "summary": LegacySectionSpec("recap", "derived_memory", "optional", "shrink"),
    "confirmed": LegacySectionSpec("confirmed_items", "derived_memory", "optional", "shrink"),
    "party_backstory": LegacySectionSpec("party_backstory", "derived_memory", "optional", "shrink"),
    "pinned_memories": LegacySectionSpec("pinned_memories", "derived_memory", "optional", "shrink"),
    "history": LegacySectionSpec("history", "derived_memory", "optional", "shrink"),
    "plot": LegacySectionSpec("plot", "derived_memory", "optional", "shrink"),
    "state": LegacySectionSpec("run_state", "authoritative", "required", "shrink"),
    "economy": LegacySectionSpec("authoritative_economy", "authoritative", "required", "shrink"),
    "economy_pending": LegacySectionSpec(
        "authoritative_economy", "authoritative", "required", "fail",
    ),
    "memory": LegacySectionSpec("memory", "derived_memory", "optional", "shrink"),
    "private_perceptions": LegacySectionSpec(
        "private_perceptions", "authoritative", "optional", "shrink",
    ),
    "player_message": LegacySectionSpec(
        "player_input", "untrusted_player", "required", "fail", track=False,
    ),
    "directives": LegacySectionSpec(
        "runtime_directive", "runtime_guidance", "required", "fail",
    ),
    "director_steer": LegacySectionSpec(
        "director_steer", "runtime_guidance", "optional", "fail",
    ),
    "overreach": LegacySectionSpec(
        "overreach_guard", "runtime_guidance", "required", "fail", track=False,
    ),
    "world_state": LegacySectionSpec("world_state", "authoritative", "required", "shrink"),
    "world_legality": LegacySectionSpec("world_legality", "authoritative", "required", "shrink"),
    "world_events": LegacySectionSpec("world_events", "authoritative", "optional", "shrink"),
    "authoritative_events": LegacySectionSpec(
        "authoritative_events", "authoritative", "required", "shrink",
    ),
    "manual_rolls": LegacySectionSpec("authoritative_rolls", "authoritative", "required", "shrink"),
    "scene_reminder": LegacySectionSpec(
        "scene_reminder", "runtime_guidance", "required", "fail", track=False,
    ),
}


def legacy_section_spec(section_id: str) -> LegacySectionSpec:
    try:
        return LEGACY_SECTION_SPECS[section_id]
    except KeyError as exc:
        raise ValueError(f"unknown legacy context section: {section_id}") from exc


def build_legacy_plan(
    *,
    part_ids: list[str],
    parts: list[str],
    original_chars: list[int],
    budgets: list[int],
    trimmed: list[str] | tuple[str, ...],
    max_total: int,
    reminder: str = "",
) -> TurnContextPlan:
    """Wrap legacy parts (already shrunk to budget) into a renderable plan."""
    if not (len(part_ids) == len(parts) == len(original_chars) == len(budgets)):
        raise ValueError("legacy plan inputs must align")
    sections: list[TurnContextSection] = []
    omitted: list[dict[str, str]] = []
    for idx, section_id in enumerate(part_ids):
        spec = legacy_section_spec(section_id)
        original = original_chars[idx]
        text = parts[idx]
        shrunk = len(text) < original
        omitted_reason = "overflow_shrink" if shrunk and not text else ""
        if omitted_reason:
            omitted.append({"id": section_id, "kind": spec.kind, "reason": omitted_reason})
        sections.append(TurnContextSection(
            id=section_id, kind=spec.kind, trust=spec.trust,
            requirement=spec.requirement, consumer=MAIN_NARRATIVE, text=text,
            budget_chars=budgets[idx], provenance=(), overflow=spec.overflow,
            join_before=spec.join_before, omitted_reason=omitted_reason,
            overflow_applied="shrink" if shrunk else "",
        ))
    for entry_id in trimmed:
        omitted.append({"id": entry_id, "kind": "lorebook_entry", "reason": "budget"})
    if reminder:
        sections.append(TurnContextSection(
            id="scene_reminder", kind="scene_reminder", trust="runtime_guidance",
            requirement="required", consumer=MAIN_NARRATIVE, text=reminder,
            budget_chars=max_total, overflow="fail", join_before="\n\n",
        ))
    plan = TurnContextPlan(
        consumer=MAIN_NARRATIVE, recipe="legacy",
        sections=tuple(sections), omitted=tuple(omitted),
    )
    validate_turn_context_plan(plan)
    return plan


@dataclass(frozen=True)
class TurnContextSection:
    """One ordered context block with trust, requirement, budget and provenance."""

    id: str
    kind: str
    trust: str
    requirement: str
    consumer: str
    text: str
    budget_chars: int
    provenance: tuple[str, ...] = ()
    overflow: str = "omit"
    join_before: str = LEGACY_SEPARATOR
    omitted_reason: str = ""
    overflow_applied: str = ""

    @property
    def chars(self) -> int:
        return len(self.text)

    def to_trace_dict(self, token_estimator: Callable[[str], int] | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "trust": self.trust,
            "requirement": self.requirement,
            "consumer": self.consumer,
            "budget_chars": self.budget_chars,
            "chars": len(self.text),
            "tokens": int(token_estimator(self.text)) if token_estimator is not None else None,
            "provenance": list(self.provenance),
            "overflow": self.overflow,
            "join_before": self.join_before,
            "omitted_reason": self.omitted_reason,
            "overflow_applied": self.overflow_applied,
            "text": self.text,
        }


@dataclass(frozen=True)
class TurnContextPlan:
    """Ordered plan for one AI consumer. ``sections`` is rendered verbatim."""

    consumer: str
    recipe: str
    sections: tuple[TurnContextSection, ...] = ()
    omitted: tuple[dict[str, str], ...] = field(default_factory=tuple)

    def section(self, section_id: str) -> TurnContextSection | None:
        for section in self.sections:
            if section.id == section_id:
                return section
        return None


def validate_turn_context_plan(plan: TurnContextPlan) -> None:
    """Fail closed when a plan violates the closed contract enums/shape."""
    if plan.consumer not in CONSUMERS:
        raise ValueError(f"unknown turn context consumer: {plan.consumer}")
    if plan.recipe not in RECIPES:
        raise ValueError(f"unknown turn context recipe: {plan.recipe}")
    seen: set[str] = set()
    for section in plan.sections:
        if not isinstance(section.id, str) or not section.id:
            raise ValueError("turn context section id must be non-empty")
        if section.id in seen:
            raise ValueError(f"duplicate turn context section id: {section.id}")
        seen.add(section.id)
        if section.kind not in SECTION_KINDS:
            raise ValueError(f"unknown turn context section kind: {section.kind}")
        if section.trust not in TRUST_LEVELS:
            raise ValueError(f"unknown turn context trust level: {section.trust}")
        if section.requirement not in REQUIREMENTS:
            raise ValueError(f"unknown turn context requirement: {section.requirement}")
        if section.overflow not in OVERFLOW_POLICIES:
            raise ValueError(f"unknown turn context overflow policy: {section.overflow}")
        if section.consumer != plan.consumer:
            raise ValueError(
                f"turn context section {section.id!r} belongs to {section.consumer!r}, "
                f"not plan consumer {plan.consumer!r}"
            )
        if not isinstance(section.text, str):
            raise ValueError(f"turn context section {section.id!r} text must be str")
        if not isinstance(section.budget_chars, int) or section.budget_chars < 0:
            raise ValueError(f"turn context section {section.id!r} budget_chars must be >= 0")


def render_turn_context_plan(plan: TurnContextPlan) -> str:
    """Render a plan exactly as its ordered sections declare."""
    validate_turn_context_plan(plan)
    chunks: list[str] = []
    for index, section in enumerate(plan.sections):
        if index:
            chunks.append(section.join_before)
        chunks.append(section.text)
    return "".join(chunks)


@dataclass(frozen=True)
class TurnContextTrace:
    """Audit payload stored in the GM-only table chronicle context trace."""

    plan: TurnContextPlan
    legacy_sections: tuple[tuple[str, int, int], ...]
    prompt_tokens: int
    system_tokens: int
    user_tokens: int
    limit_tokens: int
    total_chars: int
    max_chars: int
    lorebook_injected: tuple[str, ...]
    lorebook_trimmed: tuple[str, ...]
    history_rounds: int
    total_log_rounds: int
    recorded_at: str
    execution: dict[str, Any] | None = None

    def to_dict(self, token_estimator: Callable[[str], int] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "prompt_tokens": self.prompt_tokens,
            "system_tokens": self.system_tokens,
            "user_tokens": self.user_tokens,
            "limit_tokens": self.limit_tokens,
            "total_chars": self.total_chars,
            "max_chars": self.max_chars,
            "sections": [
                {"id": section_id, "chars": chars, "tokens": tokens}
                for section_id, chars, tokens in self.legacy_sections
            ],
            "lorebook_injected": list(self.lorebook_injected),
            "lorebook_trimmed": list(self.lorebook_trimmed),
            "history_rounds": self.history_rounds,
            "total_log_rounds": self.total_log_rounds,
            "turn_context": {
                "schema_version": 1,
                "consumer": self.plan.consumer,
                "recipe": self.plan.recipe,
                "sections": [
                    section.to_trace_dict(token_estimator) for section in self.plan.sections
                ],
                "omitted": [dict(item) for item in self.plan.omitted],
            },
            "recorded_at": self.recorded_at,
        }
        if self.execution is not None:
            payload["execution"] = dict(self.execution)
        return payload


__all__ = [
    "CONSUMERS",
    "LEGACY_SEPARATOR",
    "LEGACY_SECTION_SPECS",
    "MAIN_NARRATIVE",
    "OVERFLOW_POLICIES",
    "RECIPES",
    "REQUIREMENTS",
    "SECTION_KINDS",
    "TRUST_LEVELS",
    "LegacySectionSpec",
    "TurnContextPlan",
    "TurnContextSection",
    "TurnContextTrace",
    "build_legacy_plan",
    "legacy_section_spec",
    "render_turn_context_plan",
    "validate_turn_context_plan",
]
