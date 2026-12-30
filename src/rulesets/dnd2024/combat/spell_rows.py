"""Shared combat spell-row construction (dock rows and Wish replicate options)."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.dnd2024.features.resources import (
    OVERCHANNEL_FEATURE_ID,
    OVERCHANNEL_OWNER,
    OVERCHANNEL_SPELL_CLASS,
)

from .action_adapter import spell_target_limit
from .apex import needs_direction
from .check_windows import LUCKY_RESOURCE
from .invocation_effects import free_cast_scope, spell_slot_route
from .spell_area_facts import anchored_on_target, takes_chosen_targets
from .spell_shapes import SPELL_MODE_SHAPES, Resolution, ZoneKind, shape_of


def target_side(mode: str) -> str:
    return SPELL_MODE_SHAPES[mode].side.value


def adjudication_base_row(
    spell_ref: str, spell: Mapping[str, Any], entry: Mapping[str, Any],
    available_slots: list[int],
) -> dict[str, Any]:
    from ..field.adjudications import has_gm_text

    targets = entry.get("targets") or {}
    return {
        "spell_ref": spell_ref,
        "name": spell["name"],
        "level": spell["level"],
        "casting_time": spell["casting_time"],
        "available_slot_levels": available_slots,
        "mode": "adjudication",
        "adjudication": True,
        "needs_gm_reply": has_gm_text(entry),
        "target_kind": str(targets.get("kind") or "self"),
        "required_targets": bool(targets.get("required")),
        "target_side": "ally",
        "target_count": 1,
        "description": str(spell.get("description") or ""),
        "school": str(spell.get("school") or ""),
        "duration": str(spell.get("duration") or ""),
        "range_text": str(spell.get("range") or ""),
        "components": [str(item) for item in (spell.get("components") or [])],
        "material_text": str(spell.get("material_text") or ""),
        "concentration": bool(spell.get("concentration")),
    }


def combat_spell_row(
    engine: Any, instance: Any, actor: dict[str, Any], ref: str,
    spell: dict[str, Any], effect: dict[str, Any], available_slots: list[int],
) -> dict[str, Any]:
    """The ``RulesetCombatSpell`` row for one already-offered deterministic spell."""

    shape = shape_of(effect)
    character_level = int((actor.get("build") or {}).get("level", 1) or 1)
    spell_range = engine._spell_effective_range(actor, spell, effect)
    row: dict[str, Any] = {
        "spell_ref": ref, "name": spell["name"], "level": spell["level"],
        "casting_time": spell["casting_time"], "range": spell_range,
        "mode": effect["mode"], "available_slot_levels": available_slots,
        "target_side": target_side(effect["mode"]),
        "target_count": spell_target_limit(
            effect, spell, int(spell["level"]),
            character_level=character_level,
        ),
        "upcast_target_count": int(effect.get("upcast_target_count", 0) or 0),
        "repeat_targets": bool(effect.get("repeat_targets", False)),
    }
    if "summon_kind" in effect:
        row["summon_kind"] = str(effect.get("summon_kind") or "")
        if effect.get("summon_creature_types"):
            row["summon_creature_types"] = [
                str(item) for item in effect.get("summon_creature_types") or []
            ]
        if str(effect.get("summon_kind") or "") == "statblock":
            row["summon_forms"] = engine._statblock_summon_forms(effect, actor, ref)
        template_id = str(effect.get("summon_template") or "")
        template = (
            (engine.catalog.summon_templates or {}).get(template_id)
            if template_id else None
        )
        forms = template.get("forms") if isinstance(template, Mapping) else None
        if not isinstance(forms, list) or not forms:
            forms = effect.get("summon_remains_forms")
        if isinstance(forms, list) and forms:
            row["summon_forms"] = [
                {
                    "id": str(item.get("id") or ""),
                    "name": str(item.get("name") or ""),
                    **(
                        {"remains_kind": str(item["remains_kind"])}
                        if "remains_kind" in item else {}
                    ),
                }
                for item in forms if isinstance(item, Mapping)
            ]
        if isinstance(effect.get("summon_control"), Mapping):
            row["summon_control"] = deepcopy(dict(effect["summon_control"]))
        if isinstance(effect.get("summon_counts"), Mapping):
            row["summon_counts"] = deepcopy(dict(effect["summon_counts"]))
    if effect.get("target_scope"):
        row["target_scope"] = effect["target_scope"]
    elif not spell_slot_route(actor, ref):
        scope = free_cast_scope(
            engine.features, engine._feature_character(actor),
            list(actor.get("free_cast_slots") or ()), ref,
        )
        if scope:
            row["target_scope"] = scope
    if shape.zone is ZoneKind.SETTLED:
        row["shape"] = str(effect.get("shape") or "")
        row["origin_mode"] = str(effect.get("origin_mode") or "center")
        row["size_ft"] = int(effect.get("size_ft") or 0)
        row["chosen_subject"] = takes_chosen_targets(effect)
        row["area_anchor"] = "target" if anchored_on_target(effect) else "self"
        row["area_aim"] = "angle" if needs_direction(effect) else "point"
        if effect.get("length_ft"):
            row["length_ft"] = int(effect["length_ft"])
        if effect.get("width_ft"):
            row["width_ft"] = int(effect["width_ft"])
    row["innate_sorcery_applies"] = bool(
        "innate_sorcery" in (actor.get("conditions") or {})
        and engine.is_sorcerer_spell(spell)
    )
    if spell_range != int(effect["range"]):
        row["range_base"] = int(effect["range"])
    if effect.get("resist_choice"):
        row["resist_choice"] = list(effect["resist_choice"])
    if effect.get("damage_type_choice"):
        row["damage_type_choice"] = list(effect["damage_type_choice"])
    if effect.get("remove_condition_choices"):
        row["remove_condition_choices"] = list(effect["remove_condition_choices"])
    if shape.resolution is Resolution.ATTACK:
        row["lucky_advantage_available"] = engine._window_pool_available(
            instance, str(actor["actor_id"]), LUCKY_RESOURCE,
        )
    character = engine._feature_character(actor)
    max_slot = (
        int(engine.features.feature_value(
            character, OVERCHANNEL_FEATURE_ID, "maximum_slot_level", 0,
            owner=OVERCHANNEL_OWNER,
        ) or 0)
        if engine.features.has_feature(
            character, OVERCHANNEL_FEATURE_ID, owner=OVERCHANNEL_OWNER,
        ) else 0
    )
    eligible_slots = [
        level for level in available_slots if 1 <= level <= max_slot
    ]
    row["overchannel_available"] = bool(
        max_slot and effect.get("damage")
        and shape.resolution in {
            Resolution.ATTACK, Resolution.SAVE, Resolution.AUTOMATIC,
        }
        and OVERCHANNEL_SPELL_CLASS in spell["class_refs"]
        and eligible_slots
    )
    return row


__all__ = [
    "adjudication_base_row",
    "combat_spell_row",
    "target_side",
]
