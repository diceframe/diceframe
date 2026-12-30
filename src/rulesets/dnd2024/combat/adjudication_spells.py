"""Combat-side entry and settlement for spell adjudication declarations.

Open casts declared by ``spell_adjudication`` reuse the same fee, focus,
auto-fact and GM free-text-request pipeline as field casts, but the combat
engine keeps its action economy; only the shapes combat can schedule
(``self``/``object`` targets, Action/Bonus Action) are admitted.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..features.attack_declarations import validate_uses
from ..spells.adjudications import (
    adjudication_entry,
    has_branch,
    project_branch_options,
)
from ..spells.wish import MAX_REPLICATE_LEVEL, WISH_SPELL_ID
from ..spells.wish import (
    GM_TEXT_ROUTE,
    WishRefusal,
    normalize_wish_cast,
    replicate_spell_ref,
    replicated_cast_intent,
    wish_stress_tail_events,
)
from ..spells.casting import free_cast_resource
from ..spells.casting_time_modes import (
    casting_time_mode_rows,
    combat_mode_refusal,
    has_casting_time_modes,
    mode_casting_time,
)
from ..timeunits import casting_time_to_seconds
from .cast_frame import cast_frame_events
from .invocation_effects import cast_route_refusal, free_cast_offered, spell_slot_route
from .obscurement import actor_light_tier
from .primitives import CombatIntentError, slot_available
from .spell_rows import adjudication_base_row, combat_spell_row
from .spell_shapes import Window, shape_of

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
    adjudication_id: str, pay_cost: bool = True, rng: Any = None,
    branch: str = "", wish_text: str = "",
) -> list[dict[str, Any]]:
    """Settle one in-combat adjudication cast through the shared field parts."""

    from ..field.adjudications import adjudication_effect_events
    from ..field.expiry import minutes_for_narrative

    now_minute = int(engine._logical_minutes(instance))
    frame = cast_frame_events(
        engine, actor, spell, spell_ref, slot_level,
        {"concentration": bool(spell.get("concentration"))}, target_ids,
        quickened=False, repeat=False, pay_cost=pay_cost,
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
        if (
            branch
            and event.get("type") == "dnd2024.spell.cast"
            and event.get("actor_id") == str(actor["actor_id"])
        ):
            event["branch"] = str(branch)
    effects = adjudication_effect_events(
        engine, instance, intent,
        actor_id=str(actor["actor_id"]), spell_ref=spell_ref, spell=spell,
        entry=entry, slot_level=int(slot_level), target_ids=list(target_ids),
        adjudication_id=adjudication_id, now_minute=now_minute,
        clock_offset_minutes=0, branch=branch, wish_text=wish_text, rng=rng,
    )
    return [*frame, *effects]


def resolve_combat_adjudication_fallback(
    engine: Any, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    actor: dict[str, Any], *, spell_ref: str, spell: dict[str, Any],
    slot_level: int, intent_id: str, pay_cost: bool = True, rng: Any = None,
) -> list[dict[str, Any]]:
    """Resolve an adjudication-only spell when no deterministic spell effect exists."""

    entry = adjudication_entry(engine.bundle, spell_ref)
    if entry is None:
        raise CombatIntentError("spell is not deterministically automated yet")
    from ..field.adjudications import adjudication_id_for, adjudication_target_ids

    if has_branch(entry):
        return wish_combat_spell_events(
            engine, instance, combat, payload=intent, actor=actor, rng=rng,
            spell_ref=spell_ref, spell=spell, entry=entry, slot_level=slot_level,
            intent_id=intent_id, pay_cost=pay_cost,
        )
    aid = adjudication_id_for(intent_id, spell_ref)
    return combat_adjudication_spell_events(
        engine, instance, combat, intent, actor, spell_ref=spell_ref,
        spell=spell, entry=entry, slot_level=slot_level,
        target_ids=adjudication_target_ids(intent), adjudication_id=aid,
        pay_cost=pay_cost, rng=rng,
    )


def wish_combat_spell_events(
    engine: Any, instance: Any, combat: dict[str, Any], payload: dict[str, Any],
    actor: dict[str, Any], rng: Any, *, spell_ref: str, spell: dict[str, Any],
    entry: dict[str, Any], slot_level: int, intent_id: str, pay_cost: bool = True,
) -> list[dict[str, Any]]:
    """Settle an in-combat Wish cast along its chosen branch."""

    from ..field.adjudications import adjudication_id_for, adjudication_target_ids

    try:
        wish_cast = normalize_wish_cast(payload, entry=entry, spells=engine.spells)
    except WishRefusal as exc:
        raise AdjudicationCombatRefusal(exc.code, exc.message) from None
    actor_id = str(actor["actor_id"])

    if wish_cast.option.get("route") == GM_TEXT_ROUTE:
        return combat_adjudication_spell_events(
            engine, instance, combat, payload, actor, spell_ref=spell_ref,
            spell=spell, entry=entry, slot_level=int(slot_level), target_ids=[],
            adjudication_id=adjudication_id_for(intent_id, spell_ref),
            pay_cost=pay_cost, rng=rng, branch=wish_cast.branch, wish_text=wish_cast.wish_text,
        )

    dup_ref = replicate_spell_ref(wish_cast)
    dup_spell = engine.spells.get(dup_ref)
    if not isinstance(dup_spell, dict):
        raise AdjudicationCombatRefusal(
            "wish_replicate_unsupported", "replicated spell is not available in combat"
        )
    base_level = int(dup_spell["level"])
    dup_intent = replicated_cast_intent(wish_cast, actor_id=actor_id, slot_level=base_level)
    dup_intent["intent_id"] = intent_id

    events: list[dict[str, Any]] = []
    if pay_cost:
        events.extend(engine._spell_cost_events(
            actor, spell, int(slot_level), spend_action=True, quickened=False,
        ))
    events.append({
        "type": "dnd2024.spell.cast", "actor_id": actor_id,
        "spell_ref": spell_ref, "slot_level": int(slot_level),
        "target_ids": adjudication_target_ids(dup_intent),
        "branch": wish_cast.branch, "replicate_spell_ref": dup_ref,
    })

    dup_effect = engine.catalog.spell_effects.get(dup_ref.removeprefix("spell:"))
    if dup_effect is not None:
        events.extend(engine._spell_events(instance, combat, dup_intent, rng, pay_cost=False))
    else:
        dup_entry = adjudication_entry(engine.bundle, dup_ref)
        if not isinstance(dup_entry, dict) or has_branch(dup_entry):
            raise AdjudicationCombatRefusal(
                "wish_replicate_unsupported", "replicated spell is unsupported in combat"
            )
        events.extend(combat_adjudication_spell_events(
            engine, instance, combat, dup_intent, actor, spell_ref=dup_ref,
            spell=dup_spell, entry=dup_entry, slot_level=base_level,
            target_ids=adjudication_target_ids(dup_intent),
            adjudication_id=adjudication_id_for(intent_id, dup_ref),
            pay_cost=False, rng=rng,
        ))
    return events


def resolve_top_level_cast_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    payload: Mapping[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """Top-level ``cast_spell`` settlement plus Wish stress damage and its save."""

    spell_ref = str(payload.get("spell_ref") or "")
    spell = engine.spells.get(spell_ref) or {}
    cast_events = engine._spell_events(instance, combat, dict(payload), rng)
    raw_slot = payload.get("slot_level", spell.get("level") or 0)
    slot_level = (
        int(raw_slot) if isinstance(raw_slot, int) and not isinstance(raw_slot, bool)
        else int(spell.get("level") or 0)
    )
    actor_view = engine._actor_view(instance, combat, str(payload.get("actor_id") or ""))
    tail = wish_stress_tail_events(
        engine, instance, combat, actor_view, cast_events,
        slot_level=slot_level, base_level=int(spell.get("level") or 0), rng=rng,
    )
    return [*cast_events, *tail]


def validate_combat_adjudication_cast(
    engine: Any, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    actor: dict[str, Any], economy: dict[str, Any], spell: dict[str, Any],
    spell_ref: str, entry: dict[str, Any], *, slot_level: int,
    target_ids: list[str], waive_requirements: bool = False,
    gm_request: bool | None = None,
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
    spell_id = spell_ref.removeprefix("spell:")
    mode_refusal = combat_mode_refusal(spell_id, intent)
    if mode_refusal is not None:
        raise AdjudicationCombatRefusal(mode_refusal[0], mode_refusal[1])
    if not adjudication_casting_time_ok(spell) and not casting_time_mode_rows(spell_id, combat_only=True):
        raise AdjudicationCombatRefusal(
            "adjudication_casting_time_not_available_in_combat",
            "this spell adjudication's casting time is not available in combat",
        )
    if not waive_requirements and spell_ref not in (actor.get("spell_refs") or []):
        raise CombatIntentError("spell is not prepared or known by the actor")
    if not waive_requirements:
        error = validate_uses(
            engine.features, engine._feature_character(actor), intent, "cast_spell",
            attack_roll=False,
        )
        if error:
            raise CombatIntentError(error)
    raw_casting_time = mode_casting_time(spell_id, intent) or str(spell.get("casting_time") or "")
    cost = "bonus_action" if raw_casting_time.startswith("Bonus Action") else "action"
    if not waive_requirements and not slot_available(economy, cost):
        raise CombatIntentError(f"the {cost.replace('_', ' ')} has already been spent")
    if isinstance(slot_level, bool) or not isinstance(slot_level, int):
        raise CombatIntentError("slot_level must be an integer")
    spell_level = int(spell["level"])
    if not waive_requirements and economy.get("quickened_cast") and slot_level >= 1:
        raise CombatIntentError(
            "a level 1+ spell cannot be cast after Quickened Spell this turn"
        )
    if not waive_requirements:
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
        validate_adjudication_cast(
            engine.read_state(instance), entry, intent, gm_request=gm_request,
        )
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
    mode_rows = casting_time_mode_rows(spell_ref.removeprefix("spell:"), combat_only=True)
    if not adjudication_casting_time_ok(spell) and not mode_rows:
        return None
    cost_time = str(mode_rows[0]["casting_time"]) if mode_rows else str(spell["casting_time"])
    cost = "bonus_action" if cost_time.startswith("Bonus Action") else "action"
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
    row = adjudication_base_row(spell_ref, spell, entry, available_slots)
    if mode_rows:
        row["casting_time_modes"] = mode_rows
    if has_branch(entry):
        row["branches"] = project_branch_options(entry)
        row["replicate_options"] = combat_wish_replicate_options(engine, instance, actor)
    return row


def combat_wish_replicate_options(
    engine: Any, instance: Any, actor: dict[str, Any],
) -> list[dict[str, Any]]:
    """Direct-castable spells of level <= 8 for combat Wish duplication."""

    catalog_rows = getattr(engine.spells, "spells", None) or {}
    options: list[dict[str, Any]] = []
    for bare in sorted(catalog_rows):
        if bare == WISH_SPELL_ID:
            continue
        spell_ref = f"spell:{bare}"
        spell = engine.spells.get(spell_ref)
        if not isinstance(spell, dict):
            continue
        level = spell.get("level")
        if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= MAX_REPLICATE_LEVEL:
            continue
        effect = engine.catalog.spell_effects.get(bare)
        if isinstance(effect, dict):
            if shape_of(effect).window is not Window.CAST:
                continue
            options.append(combat_spell_row(engine, instance, actor, spell_ref, spell, effect, [0]))
            continue
        entry = adjudication_entry(engine.bundle, bare)
        if (
            isinstance(entry, dict) and not has_branch(entry)
            and not has_casting_time_modes(bare)
            and str((entry.get("targets") or {}).get("kind") or "") in COMBAT_TARGET_KINDS
            and adjudication_casting_time_ok(spell)
        ):
            options.append(adjudication_base_row(spell_ref, spell, entry, [0]))
    options.sort(key=lambda row: (int(row.get("level") or 0), str(row.get("name") or ""), row["spell_ref"]))
    return options
