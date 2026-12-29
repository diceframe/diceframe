"""Validation and settlement for generic trigger windows.

The window is opened by ``trigger_windows.maybe_open_after_damage_window`` in
the reducer.  This module owns the two decision-phase handlers the engine
routes to: resolve-time validation and the event-producing finisher.  Both
stay outside the large hotspot files; the engine keeps only a one-line
dispatch.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.dnd2024.character.builder import ability_modifier
from ..features.errors import ClassFeatureError

from .action_economy import (
    can_pay_action_cost,
    parse_trigger_cost,
    payment_events,
    reaction_gate_reason,
)
from .check_modes import condition_flags
from .primitives import (
    CombatIntentError,
    NDM_DICE_RE,
    TRIGGER_WINDOW_DECISION,
    TRIGGER_WINDOW_RESOLVED_KEY,
)
from .spell_shapes import Window, shape_of
from src.rulesets.dnd2024.character.species_rules import (
    SPECIES_RETALIATE_RANGE_FT,
)
from ..spells.casting import free_cast_resource


def _offer_cost(offer: Mapping[str, Any]):
    try:
        return parse_trigger_cost(dict(offer.get("cost") or {}), "trigger offer cost")
    except ClassFeatureError as exc:
        raise CombatIntentError("the reaction cost is invalid") from exc


def _offer_payload(offer: Mapping[str, Any]) -> Mapping[str, Any]:
    payload = offer.get("payload")
    return payload if isinstance(payload, Mapping) else {}


def _find_offer(decision: Mapping[str, Any], offer_id: str) -> Mapping[str, Any] | None:
    for offer in decision.get("offers") or []:
        if isinstance(offer, Mapping) and str(offer.get("offer_id") or "") == offer_id:
            return offer
    return None


def _intent_field(intent: Mapping[str, Any], key: str, default: Any = None) -> Any:
    """Read one decision field without adding a new literal intent switch.

    The architecture baseline records ``intent.get("literal")``; a keyed
    helper keeps the read visible in one place while GAP-43 retires intent
    switches.  Mirrors ``heroic_windows._intent_field``.
    """

    return intent.get(key, default) if isinstance(intent, Mapping) else default


def _damage_total(event: Mapping[str, Any]) -> int:
    amount = int(event.get("amount", 0) or 0)
    if amount > 0:
        return amount
    delta = int(event.get("delta", 0) or 0)
    return max(0, -delta) if delta < 0 else 0


def _survives_damage(actor: Mapping[str, Any], total: int) -> bool:
    """Whether the held damage leaves the actor able to take a reaction.

    Mirrors the species retaliation 0 HP boundary: temporary HP absorbs first,
    and a defender dropped to 0 HP cannot react after taking the damage.
    """

    hp = int(actor.get("hp", 0) or 0)
    temp_hp = max(0, int(actor.get("temp_hp", 0) or 0))
    hp_loss = max(0, total - min(temp_hp, total))
    return hp - hp_loss > 0


def _event_damage(decision: Mapping[str, Any]) -> dict[str, Any]:
    payload = decision.get("trigger_payload")
    if not isinstance(payload, Mapping):
        raise CombatIntentError("this reaction window has no held event")
    event = payload.get("damage_event")
    if not isinstance(event, Mapping):
        raise CombatIntentError("this reaction window has no held damage")
    return deepcopy(dict(event))


def _spell_slot_refusal(
    defender: Mapping[str, Any], offer: Mapping[str, Any], intent: Mapping[str, Any],
    spell: Mapping[str, Any],
) -> str | None:
    slot_level = _intent_field(intent, "slot_level")
    if isinstance(slot_level, bool) or not isinstance(slot_level, int):
        return "a spell slot choice is required"
    slot_keys = {
        int(row["slot_level"])
        for row in (offer.get("slot_options") or [])
        if isinstance(row, Mapping) and "slot_level" in row
    }
    if slot_level not in slot_keys:
        return "the selected spell slot is not available"
    if slot_level == 0:
        if free_cast_resource(
            dict(defender), str(offer.get("source_ref") or ""),
            int(spell.get("level", 0) or 0),
        ) is None:
            return "the free spell cast is not available"
        return None
    if slot_level < int(spell.get("level", 0) or 0):
        return "slot_level is lower than the spell level"
    slots = defender.get("slots") or {}
    font_slots = defender.get("font_slots") or {}
    if (
        int(slots.get(str(slot_level), 0) or 0) < 1
        and int(font_slots.get(str(slot_level), 0) or 0) < 1
    ):
        return "the selected spell slot is not available"
    return None


def validate_trigger_window(
    engine: Any, instance: Any, combat: dict[str, Any],
    decision: Mapping[str, Any], intent: Mapping[str, Any],
) -> None:
    option = str(_intent_field(intent, "option") or "")
    if option not in {"use", "decline"}:
        raise CombatIntentError("this reaction option is invalid")
    if option != "use":
        return
    offer = _find_offer(decision, str(_intent_field(intent, "offer_id") or ""))
    if offer is None:
        raise CombatIntentError("this reaction has no declared offer")
    defender_id = str(decision.get("actor_id") or "")
    source_id = str(decision.get("source_actor_id") or "")
    defender = engine._actor_view(instance, combat, defender_id)
    reason = reaction_gate_reason(
        combat, defender, engine.catalog.conditions,
    )
    if reason is not None:
        raise CombatIntentError("the reaction is not available")
    cost = _offer_cost(offer)
    if not can_pay_action_cost(
        combat, defender, engine.catalog.conditions, cost,
    ):
        raise CombatIntentError("not enough uses for this reaction")
    kind = str(offer.get("kind") or "")
    payload = _offer_payload(offer)
    if kind == "feature" and payload.get("effect_kind") == "damage_reduction":
        return
    if not source_id or source_id == defender_id:
        raise CombatIntentError("the damage source is missing")
    try:
        source = engine._actor_view(instance, combat, source_id)
    except CombatIntentError as exc:
        raise CombatIntentError("the damage source is missing") from exc
    if int(source.get("hp", 0) or 0) <= 0:
        raise CombatIntentError("the damage source is no longer active")
    damage_event = _event_damage(decision)
    total = _damage_total(damage_event)
    if kind == "feature":
        effect_kind = str(payload.get("effect_kind") or "")
        if effect_kind == "retaliate_damage":
            range_ft = int(
                payload.get("retaliate_range_ft") or SPECIES_RETALIATE_RANGE_FT
            )
            if engine._distance(combat, defender_id, source_id) > range_ft:
                raise CombatIntentError("the attacker is out of retaliation range")
            if not _survives_damage(defender, total):
                raise CombatIntentError(
                    "you cannot react after dropping to 0 hit points"
                )
            return
        raise CombatIntentError("this species reaction is not supported")
    if kind == "spell":
        spell_ref = str(offer.get("source_ref") or payload.get("spell_ref") or "")
        spell = engine.spells.get(spell_ref)
        if spell is None:
            raise CombatIntentError("spell is missing")
        refusal = _spell_slot_refusal(defender, offer, intent, spell)
        if refusal:
            raise CombatIntentError(refusal)
        economy = combat.get("economy") or {}
        if economy.get("actor_id") == defender_id and (
            economy.get("quickened_cast")
            or (economy.get("slot_spell_cast") and _intent_field(intent, "slot_level") > 0)
        ):
            raise CombatIntentError("a spell slot has already been used on this turn")
        if "rage" in (defender.get("conditions") or {}):
            raise CombatIntentError("the reaction is not available")
        if condition_flags(
            engine.catalog.conditions, defender.get("conditions") or {},
        )["blocks_spellcasting"]:
            raise CombatIntentError(
                "you cannot cast spells until you finish a long rest"
            )
        effect = engine.catalog.spell_effects.get(spell_ref.removeprefix("spell:"))
        if effect is None:
            raise CombatIntentError("this reaction spell is not available")
        if shape_of(effect).window is not Window.AFTER_DAMAGE:
            raise CombatIntentError("this spell is not a damage reaction")
        range_ft = int(effect.get("range") or 0)
        if range_ft <= 0 or engine._distance(combat, defender_id, source_id) > range_ft:
            raise CombatIntentError("the attacker is out of spell range")
        if "blinded" in (defender.get("conditions") or {}):
            raise CombatIntentError("you cannot see the creature that damaged you")
        if engine.cover_level(instance, combat, source_id) == "total":
            raise CombatIntentError("the attacker has total cover")
        if not engine._spell_target_visible(instance, combat, defender, source):
            raise CombatIntentError("you cannot see the creature that damaged you")
        if not _survives_damage(defender, total):
            raise CombatIntentError(
                "you cannot react after dropping to 0 hit points"
            )
        return
    raise CombatIntentError("this reaction offer is not supported")


def finish_trigger_window(
    engine: Any, instance: Any, combat: dict[str, Any],
    decision: Mapping[str, Any], intent: Mapping[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    actor_id = str(decision.get("actor_id") or "")
    option = str(_intent_field(intent, "option") or "")
    damage_event = _event_damage(decision)
    events: list[dict[str, Any]] = [{
        "type": "dnd2024.decision.cleared",
        "decision_id": str(decision.get("decision_id") or ""),
        "option": option,
    }]
    if option != "use":
        damage_event[TRIGGER_WINDOW_RESOLVED_KEY] = True
        events.append(damage_event)
        return events
    offer = _find_offer(decision, str(_intent_field(intent, "offer_id") or ""))
    if offer is None:
        raise CombatIntentError("this reaction has no declared offer")
    defender = engine._actor_view(instance, combat, actor_id)
    cost = _offer_cost(offer)
    kind = str(offer.get("kind") or "")
    payload = _offer_payload(offer)
    source_id = str(decision.get("source_actor_id") or "")
    if kind == "feature":
        effect_kind = str(payload.get("effect_kind") or "")
        if effect_kind == "damage_reduction":
            formula = str(payload.get("reduction_dice") or "")
            segments = NDM_DICE_RE.match(formula)
            if segments is None:
                raise CombatIntentError("reduction dice are not an NdM formula")
            count, size = int(segments.group(1)), int(segments.group(2))
            rolls = [int(rng.randint(1, size)) for _ in range(count)]
            ability = str(payload.get("reduction_ability") or "con")
            modifier = ability_modifier(
                int((defender.get("abilities") or {}).get(ability, 10) or 10)
            )
            original = _damage_total(damage_event)
            reduction = max(0, sum(rolls) + modifier)
            final = max(0, original - reduction)
            events.extend(payment_events(
                defender, cost, reason="reaction_feature",
            ))
            events.append({
                "type": "dnd2024.damage.reduced", "actor_id": actor_id,
                "feature_id": str(payload.get("feature_id") or ""),
                "original_amount": original,
                "reduction": reduction, "final_amount": final,
                "dice": formula, "rolls": rolls, "ability": ability,
                "ability_modifier": modifier, "class_level_bonus": 0,
            })
            if final > 0:
                damage_event["amount"] = final
                damage_event["delta"] = -final
                damage_event[TRIGGER_WINDOW_RESOLVED_KEY] = True
                events.append(damage_event)
            return events
        if effect_kind == "retaliate_damage":
            original = _damage_total(damage_event)
            damage_event[TRIGGER_WINDOW_RESOLVED_KEY] = True
            events.append(damage_event)
            choice = {**dict(payload), "attacker_id": source_id}
            retaliation = engine._species_retaliation_after_damage_events(
                instance, combat, defender, original, choice, rng,
                pay_costs=False,
            )
            if retaliation:
                events.extend(payment_events(
                    defender, cost, reason="reaction_feature",
                ))
                events.extend(retaliation)
            return events
        raise CombatIntentError("this species reaction is not supported")
    if kind == "spell":
        total = _damage_total(damage_event)
        damage_event[TRIGGER_WINDOW_RESOLVED_KEY] = True
        events.append(damage_event)
        if not _survives_damage(defender, total):
            return events
        spell_ref = str(offer.get("source_ref") or payload.get("spell_ref") or "")
        spell = engine.spells.get(spell_ref)
        if spell is None:
            raise CombatIntentError("spell is missing")
        slot_level = int(_intent_field(intent, "slot_level") or 0)
        events.extend(payment_events(
            defender, cost, reason="reaction_spell",
            spell=spell, slot_level=slot_level, engine=engine,
        ))
        spell_intent = {
            "intent_id": (
                f"{decision.get('decision_id', '')}:"
                f"{offer.get('offer_id', '')}"
            ),
            "actor_id": actor_id,
            "spell_ref": spell_ref,
            "slot_level": slot_level,
            "target_ids": [source_id],
            "target_id": source_id,
        }
        from ..spells.wish import wish_stress_tail_events

        spell_events = engine._spell_events(
            instance, combat, spell_intent, rng, pay_cost=False,
        )
        events.extend(spell_events)
        events.extend(wish_stress_tail_events(
            engine, instance, combat, defender, [damage_event, *spell_events],
            slot_level=slot_level, base_level=int(spell.get("level") or 0), rng=rng,
        ))
        return events
    raise CombatIntentError("this reaction offer is not supported")


def automatic_trigger_window_intent(
    instance: Any, decision: Mapping[str, Any], version: int,
) -> dict[str, Any] | None:
    """Server-owned players/companions decline; human seats decide themselves."""

    from src.engine.player_control import is_ai_controlled
    from .primitives import actor_kind

    kind, raw_id = actor_kind(str(decision.get("actor_id") or ""))
    if kind == "player" and not is_ai_controlled(instance, raw_id):
        return None
    return {
        "intent_id": (
            f"auto:trigger-window:{version}:{decision.get('decision_id', '')}"
        ),
        "type": "decision.resolve",
        "expected_version": version,
        "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
        "decision_id": str(decision.get("decision_id") or ""),
        "option": "decline",
    }
