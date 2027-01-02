"""Structured TurnContextPlan recipe for source-library adventure modules (R3a-2).

The structured recipe is the explicit whitelist assembly for new source-backed
modules: required R1 SceneProjection content, all legal active resolutions,
authoritative state and trusted blocks are kept whole; optional recap, reference
index, continuity and history are added only when they fit. It never stacks
with the legacy channels (Lorebook, plot tracker, legacy key facts/confirmed,
duplicated world body or old referenced-entity prose).

Required content that cannot fit the window fails closed with
``TurnContextBudgetError`` before any model call; optional content is omitted
with an explicit reason. The renderer, trust levels and trace shape are shared
with R3a-1.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from src.adventures.scene_context import format_scene_context, format_scene_reminder
from src.engine import module_hooks
from src.engine.modules import progression_state
from src.llm.turn_context import (
    LEGACY_SEPARATOR,
    MAIN_NARRATIVE,
    TurnContextPlan,
    TurnContextSection,
    TurnContextTrace,
    render_turn_context_plan,
    validate_turn_context_plan,
)
from src.llm.turn_policy import (
    ProviderCapabilities,
    classify_turn_work,
    discover_provider_capabilities,
    execution_trace_payload,
    resolve_execution_tier,
    work_profile_for,
)
from src.localization.messages import t as _message_t


class TurnContextBudgetError(ValueError):
    """Required structured context exceeds the model window; the round must pause."""

    error_code = "context_budget_exceeded"
    failure_reason = "context_budget_exceeded"

    def __init__(
        self,
        *,
        required_chars: int,
        max_chars: int,
        consumer: str = MAIN_NARRATIVE,
        reason: str = "required_context_exceeds_window",
    ) -> None:
        super().__init__(
            f"required structured context is {required_chars} chars, window is {max_chars}"
        )
        self.required_chars = int(required_chars)
        self.max_chars = int(max_chars)
        self.consumer = consumer
        self.reason = reason
        self.recovery = (
            "increase_context_window",
            "manual_gm_review",
            "narrow_scene_focus",
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "error_code": self.error_code,
            "required_chars": self.required_chars,
            "max_chars": self.max_chars,
            "reason": self.reason,
            "recovery": list(self.recovery),
        }


class StructuredContextUnavailableError(ValueError):
    """A structured bundle could not resolve its R1 projection; fail closed."""

    error_code = "structured_context_unavailable"
    failure_reason = "structured_context_unavailable"

    def __init__(self, reason: str = "projection_unavailable") -> None:
        super().__init__(f"structured context unavailable: {reason}")
        self.reason = reason
        self.recovery = ("reload_bound_package", "manual_gm_review", "switch_to_inline_bundle")


def _t(key: str, language: str, **params: Any) -> str:
    return _message_t(f"llm.structured_context.{key}", language, **params)


def _section(
    section_id: str,
    kind: str,
    trust: str,
    requirement: str,
    text: str,
    *,
    budget_chars: int,
    provenance: tuple[str, ...] = (),
    overflow: str = "fail",
    join_before: str = LEGACY_SEPARATOR,
) -> TurnContextSection:
    return TurnContextSection(
        id=section_id,
        kind=kind,
        trust=trust,
        requirement=requirement,
        consumer=MAIN_NARRATIVE,
        text=text,
        budget_chars=budget_chars,
        provenance=provenance,
        overflow=overflow,
        join_before=join_before,
    )


def _render_length(sections: list[TurnContextSection]) -> int:
    if not sections:
        return 0
    total = len(sections[0].text)
    for index in range(1, len(sections)):
        total += len(sections[index].join_before) + len(sections[index].text)
    return total


def _scene_control_text(
    scene_view: dict[str, Any] | None,
    language: str,
    *,
    budget_chars: int,
) -> str:
    if not isinstance(scene_view, dict) or not scene_view:
        return ""
    view = dict(scene_view)
    # R1 projection owns base-scene resources; legacy referenced-entity prose
    # and long node descriptions are not duplicated into the structured plan.
    view.pop("referenced_entities", None)
    nodes: list[dict[str, Any]] = []
    for node in view.get("current_nodes") or []:
        if not isinstance(node, dict):
            continue
        copy = dict(node)
        copy.pop("description", None)
        nodes.append(copy)
    if nodes:
        view["current_nodes"] = nodes
    return format_scene_context(view, language, max_chars=budget_chars)


def _scene_projection_text(
    projection: dict[str, Any],
    language: str,
) -> tuple[str, tuple[str, ...]]:
    lines = [_t("scene_projection_heading", language)]
    status = str(projection.get("scene_status") or "unresolved")
    current_scene = projection.get("current_scene")
    provenance: list[str] = []
    if isinstance(current_scene, dict):
        name = str(current_scene.get("name") or current_scene.get("id") or "").strip()
        if name:
            lines.append(_t("current_scene", language, name=name))
        description = str(current_scene.get("description") or "").strip()
        if description:
            lines.append(description)
        scene_ref = str(current_scene.get("ref") or "")
        if scene_ref:
            provenance.append(scene_ref)
    focused = [str(node_id) for node_id in projection.get("focused_node_ids") or [] if str(node_id)]
    if status == "node_focused":
        lines.append(_t("scene_status_node_focused", language, nodes=", ".join(focused)))
    elif status == "free_scene":
        lines.append(_t("scene_status_free_scene", language))
    else:
        lines.append(_t("scene_status_unresolved", language))
    present = [item for item in projection.get("present_resources") or [] if isinstance(item, dict)]
    lines.append(_t("present_resources_heading", language))
    if present:
        for item in present:
            name = str(item.get("name") or item.get("id") or "").strip()
            description = str(item.get("description") or "").strip()
            lines.append(f"- {name}: {description}" if description else f"- {name}")
            ref = str(item.get("ref") or "")
            if ref and ref not in provenance:
                provenance.append(ref)
    else:
        lines.append(_t("no_present_resources", language))
    return "\n".join(lines), tuple(provenance)


def _reference_index_section(
    projection: dict[str, Any],
    language: str,
    *,
    budget_chars: int,
) -> TurnContextSection | None:
    sources = projection.get("sources")
    references = sources.get("references") if isinstance(sources, dict) else None
    if not isinstance(references, list) or not references:
        return None
    separator = _t("reference_path_separator", language)
    lines = [_t("reference_index_heading", language)]
    provenance: list[str] = []
    for entry in references:
        if not isinstance(entry, dict):
            continue
        ref = str(entry.get("ref") or "")
        title = str(entry.get("title") or ref).strip()
        if not title:
            continue
        if ref and ref not in provenance:
            provenance.append(ref)
        path_parts = [str(part) for part in entry.get("section_path") or [] if str(part)]
        line = f"- {title}"
        if path_parts:
            line += f" [{separator.join(path_parts)}]"
        usage_hint = str(entry.get("usage_hint") or "").strip()
        if usage_hint:
            line += f" ({_t('reference_usage_hint', language, hint=usage_hint)})"
        lines.append(line)
    if len(lines) <= 1:
        return None
    return _section(
        "reference_index",
        "reference_index",
        "authored_source",
        "optional",
        "\n".join(lines),
        budget_chars=budget_chars,
        provenance=tuple(provenance),
        overflow="omit",
    )


def _state_section_text(
    instance: Any,
    state_view: dict[str, Any] | None,
    player_message: str,
    history_entries: list[dict[str, Any]],
    language: str,
    *,
    budget_chars: int,
) -> str:
    from src.llm.context_builder import (
        _compact_npcs_view,
        _compact_state_view,
        _drop_narrative_profiles,
    )
    from src.llm.item_view import prepare_item_views

    state = state_view if state_view is not None else instance.to_llm_view()
    prepare_item_views(instance, state, player_message)
    recent_log = history_entries[-3:] if history_entries else []
    from src.engine.round_recovery import canonical_gm_response
    from src.llm.parser import sanitize_narration

    recent_gm_text = "\n".join(
        text
        for entry in recent_log
        if (text := sanitize_narration(canonical_gm_response(entry)))
    )
    active_npc_text = f"{state.get('scene', '')}\n{player_message}\n{recent_gm_text}"
    _compact_npcs_view(state, active_text=active_npc_text)
    state_json = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    if len(state_json) > budget_chars:
        _compact_state_view(state)
        state_json = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    if len(state_json) > budget_chars:
        _drop_narrative_profiles(state)
        state_json = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    return _t("state_heading", language) + f"\n{state_json}"


def _ordered_required_sections(
    *,
    instance: Any,
    projection: dict[str, Any],
    scene_view: dict[str, Any] | None,
    language: str,
    max_total: int,
    state_view: dict[str, Any] | None,
    history_entries: list[dict[str, Any]],
    player_message: str,
    directives_text: str,
    director_steer_text: str,
    overreach_text: str,
    world_state_text: str,
    world_legality_text: str,
    world_events_text: str,
    authoritative_events_text: str,
    manual_rolls_text: str,
) -> tuple[list[TurnContextSection], list[TurnContextSection]]:
    """Return (sections_before_optional, sections_after_optional) both required."""
    before: list[TurnContextSection] = []
    scene_budget = max(400, min(4096, max_total // 5))
    scene_text = _scene_control_text(scene_view, language, budget_chars=scene_budget)
    if scene_text:
        before.append(_section(
            "scene_control", "scene_control", "authored_source", "required",
            scene_text, budget_chars=scene_budget, overflow="fail",
        ))
    projection_text, scene_provenance = _scene_projection_text(projection, language)
    before.append(_section(
        "scene_projection", "scene_projection", "authored_source", "required",
        projection_text, budget_chars=max_total, provenance=scene_provenance, overflow="fail",
    ))
    raw_sources = projection.get("sources")
    sources: dict[str, Any] = raw_sources if isinstance(raw_sources, dict) else {}
    seen_block_refs: set[str] = set()
    for entry in sources.get("inline") or []:
        if not isinstance(entry, dict):
            continue
        ref = str(entry.get("ref") or "")
        text = str(entry.get("text") or "")
        if not text or (ref and ref in seen_block_refs):
            continue
        if ref:
            seen_block_refs.add(ref)
        before.append(_section(
            f"inline:{ref or len(before)}", "module_source", "authored_source", "required",
            text, budget_chars=len(text), provenance=(ref,) if ref else (), overflow="fail",
        ))
    resolutions = [
        entry for entry in sources.get("resolution") or []
        if isinstance(entry, dict) and str(entry.get("ref") or "") not in seen_block_refs
    ]
    if resolutions:
        before.append(_section(
            "resolution_rules", "resolution", "authored_source", "required",
            _t("resolution_heading", language), budget_chars=max_total, overflow="fail",
        ))
        for index, entry in enumerate(resolutions):
            ref = str(entry.get("ref") or "")
            text = str(entry.get("text") or "")
            if not text:
                continue
            before.append(_section(
                f"resolution:{ref or index}", "resolution", "authored_source", "required",
                text, budget_chars=len(text), provenance=(ref,) if ref else (), overflow="fail",
            ))

    after: list[TurnContextSection] = []
    state_text = _state_section_text(
        instance, state_view, player_message, history_entries, language,
        budget_chars=max(400, max_total // 4),
    )
    after.append(_section(
        "state", "run_state", "authoritative", "required", state_text,
        budget_chars=max_total, overflow="fail",
    ))
    if world_state_text:
        after.append(_section(
            "world_state", "world_state", "authoritative", "required",
            world_state_text.strip(), budget_chars=max_total, overflow="fail",
        ))
    if world_legality_text:
        after.append(_section(
            "world_legality", "world_legality", "authoritative", "required",
            world_legality_text.strip(), budget_chars=max_total, overflow="fail",
        ))
    if world_events_text:
        after.append(_section(
            "world_events", "world_events", "authoritative", "required",
            world_events_text.strip(), budget_chars=max_total, overflow="fail",
        ))
    if authoritative_events_text:
        after.append(_section(
            "authoritative_events", "authoritative_events", "authoritative", "required",
            authoritative_events_text.strip(), budget_chars=max_total, overflow="fail",
        ))
    if manual_rolls_text:
        after.append(_section(
            "manual_rolls", "authoritative_rolls", "authoritative", "required",
            manual_rolls_text, budget_chars=max_total, overflow="fail",
        ))
    untrusted_note = _t("player_message_untrusted", language)
    after.append(_section(
        "player_message", "player_input", "untrusted_player", "required",
        _t("player_message_heading", language) + f"\n{player_message}\n{untrusted_note}",
        budget_chars=max_total, overflow="fail",
    ))
    if directives_text:
        after.append(_section(
            "directives", "runtime_directive", "runtime_guidance", "required",
            directives_text.strip(), budget_chars=max_total, overflow="fail",
        ))
    if director_steer_text:
        after.append(_section(
            "director_steer", "director_steer", "runtime_guidance", "required",
            director_steer_text, budget_chars=max_total, overflow="fail",
        ))
    if overreach_text:
        after.append(_section(
            "overreach", "overreach_guard", "runtime_guidance", "required",
            overreach_text.strip(), budget_chars=max_total, overflow="fail",
        ))
    reminder = format_scene_reminder(
        scene_view, language, round_number=progression_state.round_value(instance),
    )
    if reminder:
        after.append(_section(
            "scene_reminder", "scene_reminder", "runtime_guidance", "required",
            reminder, budget_chars=max_total, overflow="fail", join_before="\n\n",
        ))
    return before, after


def _optional_candidates(
    *,
    instance: Any,
    projection: dict[str, Any],
    language: str,
    max_total: int,
    history_entries: list[dict[str, Any]],
    context_recent_rounds: int,
) -> list[TurnContextSection]:
    candidates: list[TurnContextSection] = []
    summary = instance.modules.get("narrative_notes") if isinstance(getattr(instance, "modules", None), dict) else None
    from src.engine import module_hooks as hooks

    narrative_view = hooks.narrative_view(instance)
    summary_text = str((narrative_view.get("summary") or {}).get("narrative") or "").strip()
    if not summary_text and isinstance(summary, dict):
        raw_summary = summary.get("summary")
        if isinstance(raw_summary, dict):
            summary_text = str(raw_summary.get("narrative") or "").strip()
    if summary_text:
        from src.llm.parser import sanitize_narration

        summary_text = sanitize_narration(summary_text)
        if summary_text:
            candidates.append(_section(
                "recap", "recap", "derived_memory", "optional",
                _t("recap_heading", language) + f"\n{summary_text}",
                budget_chars=max_total, overflow="omit",
            ))
    reference = _reference_index_section(projection, language, budget_chars=max_total)
    if reference is not None:
        candidates.append(reference)
    chronicle = hooks.read_value(instance, hooks.TABLE_CHRONICLE_CONTEXT) or {}
    party_bg = str(chronicle.get("party_backstory") or "").strip()
    if party_bg:
        candidates.append(_section(
            "party_backstory", "party_backstory", "derived_memory", "optional",
            _t("party_backstory_heading", language) + f"\n{party_bg}",
            budget_chars=max_total, overflow="omit",
        ))
    pins = chronicle.get("pinned_memories") or []
    if isinstance(pins, list) and pins:
        pin_lines = [
            f"- {str(pin.get('text') or '').strip()}"
            for pin in pins
            if isinstance(pin, dict) and str(pin.get("text") or "").strip()
        ]
        if pin_lines:
            candidates.append(_section(
                "pinned_memories", "pinned_memories", "derived_memory", "optional",
                _t("pinned_memories_heading", language) + "\n" + "\n".join(pin_lines),
                budget_chars=max_total, overflow="omit",
            ))
    if history_entries:
        from src.llm.context_builder import _format_history

        history_budget = max(0, max_total // 2)
        history = _format_history(
            history_entries, history_budget, language,
            auto_tier=not bool(context_recent_rounds),
        )
        if history:
            candidates.append(_section(
                "history", "history", "derived_memory", "optional",
                _t("history_heading", language) + f"\n{history}",
                budget_chars=history_budget, overflow="omit",
            ))
    return candidates


async def build_structured_context(
    instance: Any,
    gm_prompt_filled: str,
    lorebook_entries: list[dict[str, Any]],
    player_message: str,
    *,
    projection: dict[str, Any] | None,
    scene_objective_view: dict[str, Any] | None = None,
    provider_name: str = "",
    provider_capabilities: ProviderCapabilities | None = None,
    execution_tier: str | None = None,
    history_override: list[dict[str, Any]] | None = None,
    directives_text: str = "",
    overreach_text: str = "",
    world_state_text: str = "",
    world_legality_text: str = "",
    world_events_text: str = "",
    state_view: dict[str, Any] | None = None,
    authoritative_events_text: str = "",
    context_recent_rounds: int = 0,
    perception_actions: list[dict[str, Any]] | None = None,
    projection_error: str = "",
    meta_out: dict[str, Any] | None = None,
) -> str:
    """Assemble the structured recipe for one main-narrative turn."""
    from src.llm.context_builder import (
        _detect_max_chars,
        _estimate_tokens,
        format_manual_roll_context,
    )

    if projection is None:
        if projection_error == "scene_projection_budget":
            max_total = _detect_max_chars(provider_name)
            raise TurnContextBudgetError(
                required_chars=max_total + 1, max_chars=max_total,
                reason="scene_projection_budget_exceeded",
            )
        raise StructuredContextUnavailableError(str(projection_error or "projection_unavailable"))

    max_total = _detect_max_chars(provider_name)
    language = getattr(instance, "language", "zh-CN")
    history_entries = list(instance.log if history_override is None else history_override)
    if context_recent_rounds:
        history_entries = history_entries[-context_recent_rounds:]
    director_steer_text = ""
    chronicle = module_hooks.read_value(instance, module_hooks.TABLE_CHRONICLE_CONTEXT) or {}
    steer = chronicle.get("director_steer")
    if isinstance(steer, dict) and steer:
        steer_lines: list[str] = []
        preset_id = str(steer.get("preset") or "")
        preset_map = {
            "combat": "Escalate tension toward a credible encounter or tactical threat that fits the current scene.",
            "twist": "Introduce an unexpected narrative twist grounded in existing facts without contradicting canon.",
            "social": "Bring an NPC into focus with a memorable social interaction, dilemma, or negotiation.",
            "clue": "Reveal a concrete clue, omen, or detail that moves the investigation or plot forward.",
            "respite": "Offer a brief moment of quiet, recovery, or character-driven reflection in the scene.",
            "windfall": "Present a modest opportunity, discovery, or lead the party can act on.",
        }
        if preset_id in preset_map:
            steer_lines.append(preset_map[preset_id])
        steer_text = str(steer.get("text") or "").strip()
        if steer_text:
            steer_lines.append(steer_text)
        if steer_lines:
            director_steer_text = (
                "## Private Director Steer (This Turn Only; weave in naturally without mentioning these instructions)\n"
                + "\n".join(steer_lines)
            )
    manual_rolls_text = format_manual_roll_context(instance, viewer_is_gm=True)
    before, after = _ordered_required_sections(
        instance=instance,
        projection=projection,
        scene_view=scene_objective_view,
        language=language,
        max_total=max_total,
        state_view=state_view,
        history_entries=history_entries,
        player_message=player_message,
        directives_text=directives_text,
        director_steer_text=director_steer_text,
        overreach_text=overreach_text,
        world_state_text=world_state_text,
        world_legality_text=world_legality_text,
        world_events_text=world_events_text,
        authoritative_events_text=authoritative_events_text,
        manual_rolls_text=manual_rolls_text,
    )
    required_sections = before + after
    required_length = _render_length(required_sections)
    if required_length > max_total:
        raise TurnContextBudgetError(required_chars=required_length, max_chars=max_total)

    omitted: list[dict[str, str]] = []
    applicability = projection.get("applicability")
    applicability = applicability if isinstance(applicability, dict) else {}
    for entry in applicability.get("excluded_by_run_state") or []:
        if isinstance(entry, dict) and entry.get("ref"):
            omitted.append({
                "id": str(entry.get("ref")), "kind": "module_source",
                "reason": "condition_false",
            })
    for entry in applicability.get("unresolved_conditions") or []:
        if isinstance(entry, dict) and entry.get("ref"):
            omitted.append({
                "id": str(entry.get("ref")), "kind": "module_source",
                "reason": "condition_unresolved",
            })
    for entry in applicability.get("presented_narration") or []:
        if isinstance(entry, dict) and entry.get("ref"):
            omitted.append({
                "id": str(entry.get("ref")), "kind": "module_source",
                "reason": "already_presented",
            })

    chosen_optional: list[TurnContextSection] = []
    optional_omitted: list[str] = []
    for candidate in _optional_candidates(
        instance=instance, projection=projection, language=language, max_total=max_total,
        history_entries=history_entries, context_recent_rounds=context_recent_rounds,
    ):
        proposal = before + chosen_optional + [candidate] + after
        if _render_length(proposal) <= max_total:
            chosen_optional.append(candidate)
        else:
            optional_omitted.append(candidate.id)
            omitted.append({"id": candidate.id, "kind": candidate.kind, "reason": "budget"})

    sections = before + chosen_optional + after
    plan = TurnContextPlan(
        consumer=MAIN_NARRATIVE,
        recipe="structured",
        sections=tuple(sections),
        omitted=tuple(omitted),
    )
    validate_turn_context_plan(plan)
    context = render_turn_context_plan(plan)

    capabilities = provider_capabilities or discover_provider_capabilities(None)
    tier = resolve_execution_tier(execution_tier)
    work_type = classify_turn_work(
        projection=projection,
        has_rules_action=bool(authoritative_events_text),
        has_authoritative_events=bool(authoritative_events_text),
    )
    profile = work_profile_for(tier, work_type, capabilities=capabilities)
    execution = execution_trace_payload(
        profile, capabilities, recipe="structured", optional_omitted=optional_omitted,
    )
    execution["lorebook_ignored"] = len(lorebook_entries or [])
    est_tokens = _estimate_tokens(context)
    sys_tokens = _estimate_tokens(gm_prompt_filled)
    trace_sections = tuple(
        (section.id, len(section.text), _estimate_tokens(section.text))
        for section in sections
    )
    trace = TurnContextTrace(
        plan=plan,
        legacy_sections=trace_sections,
        prompt_tokens=est_tokens + sys_tokens,
        system_tokens=sys_tokens,
        user_tokens=est_tokens,
        limit_tokens=max(1, max_total // 2),
        total_chars=len(context),
        max_chars=max_total,
        lorebook_injected=(),
        lorebook_trimmed=(),
        history_rounds=len(history_entries),
        total_log_rounds=len(instance.log or []),
        recorded_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        execution=execution,
    )
    module_hooks.record(instance, module_hooks.TABLE_CHRONICLE_TRACE, trace.to_dict(_estimate_tokens))
    if meta_out is not None:
        meta_out.update({
            "recipe": "structured",
            "projection": projection,
            "profile": profile,
            "capabilities": capabilities,
            "execution": execution,
        })
    return context


__all__ = [
    "StructuredContextUnavailableError",
    "TurnContextBudgetError",
    "build_structured_context",
]
