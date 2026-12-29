"""Combat-side entry and settlement for spell adjudication declarations.

Open casts declared by ``spell_adjudication`` reuse the same fee, focus,
auto-fact and GM free-text-request pipeline as field casts, but the combat
engine keeps its action economy; only the shapes combat can schedule
(``self``/``object`` targets, Action/Bonus Action) are admitted.
"""

from __future__ import annotations

from typing import Any

from ..features.attack_declarations import validate_uses
from ..spells.adjudications import adjudication_entry
from ..spells.casting import free_cast_resource
from ..timeunits import casting_time_to_seconds
from .cast_frame import cast_frame_events
from .invocation_effects import cast_route_refusal, free_cast_offered, spell_slot_route
from .obscurement import actor_light_tier
from .primitives import CombatIntentError, slot_available

COMBAT_TARGET_KINDS = frozenset({"self", "object"})
REFUSAL_MODIFIER_KEYS = ("metamagic", "overchannel", "spend_luck", "retarget_mark")


class AdjudicationCombatRefusal(CombatIntentError):
    """A combat refusal with a stable machine code."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


def adjudication_casting_time_ok(spell: dict[str, Any]) -> bool:
    raw = str(spell.get("casting_time") or "")
    seconds = casting_time_to_seconds(raw)
    head = raw.split(",", 1)[0].strip().lower()
    return bool(
        seconds is not None and 0 < seconds <= 6
        and (head.startswith("action") or head.startswith("bonus action"))
    )


def combat_adjudication_spell_events(
    engine: Any, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    actor: dict[str, Any], *, spell_ref: str, spell: dict[str, Any],
    entry: dict[str, Any], slot_level: int, target_ids: list[str],
    adjudication_id: str,
) -> list[dict[str, Any]]:
    """Settle one in-combat adjudication cast through the shared field parts."""

    from ..field.adjudications import adjudication_effect_events
    from ..field.expiry import minutes_for_narrative

    now_minute = int(engine._logical_minutes(instance))
    frame = cast_frame_events(
        engine, actor, spell, spell_ref, slot_level,
        {"concentration": bool(spell.get("concentration"))}, target_ids,
        quickened=False, repeat=False, pay_cost=True,
        adjudication_id=adjudication_id,
    )
    minutes = minutes_for_narrative(spell)
    for event in frame:
        if (
            event.get("type") == "dnd2024.concentration.started"
            and event.get("actor_id") == str(actor["actor_id"])
        ):
            event["adjudication_id"] = adjudication_id
            if minutes is not None:
                event["expires_at_minute"] = now_minute + int(minutes)
    effects = adjudication_effect_events(
        engine, instance, intent,
        actor_id=str(actor["actor_id"]), spell_ref=spell_ref, spell=spell,
        entry=entry, slot_level=int(slot_level), target_ids=list(target_ids),
        adjudication_id=adjudication_id, now_minute=now_minute,
        clock_offset_minutes=0,
    )
    return [*frame, *effects]


def resolve_combat_adjudication_fallback(
    engine: Any, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    actor: dict[str, Any], *, spell_ref: str, spell: dict[str, Any],
    slot_level: int, intent_id: str,
) -> list[dict[str, Any]]:
    """Resolve an adjudication-only spell when no deterministic spell effect exists."""

    entry = adjudication_entry(engine.bundle, spell_ref)
    if entry is None:
        raise CombatIntentError("spell is not deterministically automated yet")
    from ..field.adjudications import adjudication_id_for, adjudication_target_ids

    aid = adjudication_id_for(intent_id, spell_ref)
    return combat_adjudication_spell_events(
        engine, instance, combat, intent, actor, spell_ref=spell_ref,
        spell=spell, entry=entry, slot_level=slot_level,
        target_ids=adjudication_target_ids(intent), adjudication_id=aid,
    )


def validate_combat_adjudication_cast(
    engine: Any, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    actor: dict[str, Any], economy: dict[str, Any], spell: dict[str, Any],
    spell_ref: str, entry: dict[str, Any], *, slot_level: int,
    target_ids: list[str],
) -> None:
    """Validate one in-combat cast of an adjudication-only spell.

    Intent-key reads (modifiers, slot, targets) stay at the caller so this
    module owns only the adjudication rules; the caller already lives on the
    baseline for those ``intent`` switches.
    """

    from ..field.communications import CommRefusal
    from ..field.adjudications import (
        AdjudicationRefusal,
        validate_adjudication_cast,
        validate_adjudication_declaration_items,
        validate_adjudication_durations,
        validate_adjudication_holders,
    )
    from ..field.expiry import minutes_for_narrative, narrative_is_permanent

    target_kind = str((entry.get("targets") or {}).get("kind") or "")
    if target_kind not in COMBAT_TARGET_KINDS:
        raise AdjudicationCombatRefusal(
            "adjudication_target_kind_not_supported_in_combat",
            "this spell adjudication's target kind is not available in combat",
        )
    if not adjudication_casting_time_ok(spell):
        raise AdjudicationCombatRefusal(
            "adjudication_casting_time_not_available_in_combat",
            "this spell adjudication's casting time is not available in combat",
        )
    if spell_ref not in (actor.get("spell_refs") or []):
        raise CombatIntentError("spell is not prepared or known by the actor")
    error = validate_uses(
        engine.features, engine._feature_character(actor), intent, "cast_spell",
        attack_roll=False,
    )
    if error:
        raise CombatIntentError(error)
    raw_casting_time = str(spell.get("casting_time") or "")
    cost = "bonus_action" if raw_casting_time.startswith("Bonus Action") else "action"
    if not slot_available(economy, cost):
        raise CombatIntentError(f"the {cost.replace('_', ' ')} has already been spent")
    if isinstance(slot_level, bool) or not isinstance(slot_level, int):
        raise CombatIntentError("slot_level must be an integer")
    if economy.get("quickened_cast") and slot_level >= 1:
        raise CombatIntentError(
            "a level 1+ spell cannot be cast after Quickened Spell this turn"
        )
    spell_level = int(spell["level"])
    if spell_level == 0:
        if slot_level != 0:
            raise CombatIntentError("a cantrip does not use a spell slot")
    else:
        if slot_level == 0:
            if free_cast_resource(actor, spell_ref, spell_level) is None:
                raise CombatIntentError("the free spell cast is not available")
        elif economy.get("slot_spell_cast"):
            raise CombatIntentError("only one spell slot can be expended on a turn")
        if slot_level != 0 and slot_level < spell_level:
            raise CombatIntentError("slot_level is lower than the spell level")
        if (
            slot_level != 0
            and int(actor["slots"].get(str(slot_level), 0) or 0) < 1
            and int((actor.get("font_slots") or {}).get(str(slot_level), 0) or 0) < 1
        ):
            raise CombatIntentError("the selected spell slot is not available")
    refusal = cast_route_refusal(
        engine.features, engine._feature_character(actor), actor, slot_level,
        spell_ref, free_cast_resource(actor, spell_ref, spell_level),
        target_ids, str(actor["actor_id"]),
        light_tier=actor_light_tier(combat, str(actor["actor_id"])),
    )
    if refusal:
        raise CombatIntentError(refusal)
    try:
        validate_adjudication_cast(engine.read_state(instance), entry, intent)
        validate_adjudication_durations(entry, spell)
        validate_adjudication_holders(
            instance, entry, actor_id=str(actor.get("actor_id") or ""),
            target_ids=list(target_ids),
        )
        validate_adjudication_declaration_items(
            instance, entry, intent, actor_id=str(actor.get("actor_id") or ""),
        )
    except (AdjudicationRefusal, CommRefusal) as exc:
        raise AdjudicationCombatRefusal(exc.code, exc.message) from None
    if (
        bool(spell.get("concentration"))
        and minutes_for_narrative(spell) is None
        and not narrative_is_permanent(spell)
    ):
        raise CombatIntentError(
            "this concentration spell has no duration in combat"
        )


def adjudication_spell_row(
    engine: Any, instance: Any, actor: dict[str, Any], economy: dict[str, Any],
    spell_ref: str, spell: dict[str, Any],
) -> dict[str, Any] | None:
    """The combat action-dock row for an adjudication-only spell, or ``None``."""

    entry = adjudication_entry(engine.bundle, spell_ref)
    if not isinstance(entry, dict):
        return None
    if str((entry.get("targets") or {}).get("kind") or "") not in COMBAT_TARGET_KINDS:
        return None
    if not adjudication_casting_time_ok(spell):
        return None
    cost = "bonus_action" if str(spell["casting_time"]).startswith("Bonus Action") else "action"
    if not slot_available(economy, cost):
        return None
    spell_level = int(spell["level"])
    available_slots = [
        int(level) for level, count in actor["slots"].items()
        if int(count) > 0 and int(level) >= spell_level and not economy.get("slot_spell_cast")
    ] if spell_level > 0 else [0]
    slot_route = spell_slot_route(actor, spell_ref)
    if spell_level > 0 and not slot_route:
        available_slots = []
    if spell_level > 0 and slot_route and not economy.get("slot_spell_cast"):
        for level, count in (actor.get("font_slots") or {}).items():
            if int(count) > 0 and int(level) >= spell_level:
                available_slots.append(int(level))
    combat = engine.read_state(instance).get("combat") or {}
    if spell_level > 0 and free_cast_offered(
        engine.features, engine._feature_character(actor), actor, spell_ref,
        spell_level, actor_light_tier(combat, str(actor["actor_id"])),
    ):
        available_slots.insert(0, 0)
    available_slots = sorted(set(available_slots))
    if not available_slots:
        return None
    targets = entry.get("targets") or {}
    from ..field.adjudications import has_gm_text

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
