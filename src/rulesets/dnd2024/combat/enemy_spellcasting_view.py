"""Projection rows for enemy spellcasting actions (MC-S2).

Kept out of ``availability.py`` so the availability module stays inside its
size budget; the shape matches the player cast row where the V3 components
already consume it (``mode``/``shape``/``area_aim``/``target_count`` ...) plus
the spellcasting-specific ``available``/``blocked_reason``/``usage``/
``remaining`` fields.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .apex import needs_direction
from .action_adapter import spell_caster_level, spell_target_limit
from .primitives import action_available_in_form, slot_available
from .spell_area_facts import anchored_on_target, takes_chosen_targets
from .spell_shapes import ZoneKind, shape_of
from .spellcasting_intent import (
    spellcasting_slot_level,
    spellcasting_spell_blocker,
)


def _spell_row(
    engine: Any, actor: dict[str, Any], action: Mapping[str, Any],
    action_id: str, entry: Mapping[str, Any], *, cost_available: bool,
) -> dict[str, Any] | None:
    spell_id = str(entry.get("spell") or "")
    if not spell_id:
        return None
    spell_ref = f"spell:{spell_id}"
    spell = engine.spells.get(spell_ref)
    effect = engine.catalog.spell_effects.get(spell_id)
    key = f"{action_id}:{spell_id}"
    if entry.get("usage_limits") is not None:
        usage_available = engine._action_usage(actor, key)["available"]
    else:
        usage_available = True
    blocker = spellcasting_spell_blocker(
        action=action, entry=entry, spell=spell, effect=effect,
        usage_available=usage_available, cost_available=cost_available,
    )
    usage: dict[str, Any] | None = None
    remaining: int | None = None
    limits = entry.get("usage_limits")
    if isinstance(limits, Mapping) and isinstance(limits.get("per_day"), int):
        usage = {"per_day": int(limits["per_day"])}
        used = int(
            ((actor.get("usage") or {}).get(key) or {}).get("used", 0) or 0
        )
        remaining = max(0, usage["per_day"] - used)
    level = int(spell.get("level") or 0) if isinstance(spell, Mapping) else 0
    slot = (
        spellcasting_slot_level(entry, spell)
        if isinstance(spell, Mapping) else None
    )
    row: dict[str, Any] = {
        "spell_ref": spell_ref, "spell_id": spell_id,
        "name": str((spell or {}).get("name") or spell_id),
        "level": level,
        "slot_level": slot if slot is not None else entry.get("slot_level", level),
        "available": blocker == "", "blocked_reason": blocker,
        "usage": usage, "remaining": remaining,
    }
    if isinstance(spell, Mapping) and isinstance(effect, Mapping):
        shape = shape_of(effect)
        row["casting_time"] = str(spell.get("casting_time") or "")
        row["range"] = int(effect.get("range") or 0)
        row["mode"] = str(effect.get("mode") or "")
        row["target_side"] = shape.side.value
        row["target_count"] = spell_target_limit(
            effect, spell, int(slot if slot is not None else level),
            character_level=spell_caster_level(actor),
        )
        row["repeat_targets"] = bool(effect.get("repeat_targets", False))
        scope = entry.get("target_scope") or effect.get("target_scope")
        if scope:
            row["target_scope"] = str(scope)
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
        if effect.get("resist_choice"):
            row["resist_choice"] = list(effect["resist_choice"])
        if effect.get("damage_type_choice"):
            row["damage_type_choice"] = list(effect["damage_type_choice"])
    return row


def spell_profile_row(
    engine: Any, actor: dict[str, Any], action: Mapping[str, Any],
    entry: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Geometry/target row for a fixed spellcasting profile (LA-S2).

    Reuses the exact enemy-spellcasting row projection so a legendary
    spellcasting option and a stat-block Spellcasting entry carry the same
    fields; the caller keeps its own option-level availability.
    """

    return _spell_row(
        engine, actor, action, "legendary_action", entry, cost_available=True,
    )


def enemy_spellcasting_rows(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    economy: dict[str, Any], *, version: int, include_spent: bool = False,
) -> list[dict[str, Any]]:
    if str(actor.get("kind") or "") != "enemy":
        return []
    actor_id = str(actor.get("actor_id") or "")
    targets = engine._all_targets(instance, combat)
    rows: list[dict[str, Any]] = []
    for action in actor.get("actions") or []:
        if not isinstance(action, Mapping) or str(action.get("kind") or "") != "spellcasting":
            continue
        action_id = str(action.get("id") or "")
        if not action_id or not action_available_in_form(dict(action), actor.get("form")):
            continue
        cost = str(action.get("cost") or "action")
        cost_available = slot_available(economy, cost)
        if cost != "bonus_action" and not cost_available and not include_spent:
            continue
        usage_available = engine._action_usage(actor, action_id)["available"]
        if not usage_available and not include_spent:
            continue
        spells = [
            row for row in (
                _spell_row(
                    engine, actor, action, action_id, entry,
                    cost_available=cost_available,
                )
                for entry in action.get("spells") or []
                if isinstance(entry, Mapping)
            )
            if row is not None
        ]
        if not spells:
            continue
        if include_spent:
            for spell in spells:
                if usage_available and (cost_available or cost == "bonus_action"):
                    continue
                spell["available"] = False
                if not spell.get("blocked_reason"):
                    spell["blocked_reason"] = (
                        "usage_spent" if not usage_available else f"{cost}_spent"
                    )
        row: dict[str, Any] = {
            "type": "spellcasting",
            "label": str(action.get("name") or action_id),
            "actor_id": actor_id,
            "expected_version": version,
            "action_id": action_id,
            "cost": cost,
            "targets": targets,
            "spells": spells,
        }
        if action.get("save_dc") is not None:
            row["save_dc"] = int(action["save_dc"])
        if action.get("attack_bonus") is not None:
            row["attack_bonus"] = int(action["attack_bonus"])
        rows.append(row)
    return rows
