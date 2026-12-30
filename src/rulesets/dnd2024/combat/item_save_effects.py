"""IT-28: settle and validate ``activation.effect.mode == "save"`` in combat.

Kept out of ``combat/activation_effects.py``'s ``_MODE_BUILDERS`` on purpose:
that factory is pure and shared with exploration (which has no authoritative
damage settlement -- temp HP absorption, zero-HP unconscious/death-save chain
and concentration all live in combat). Here ``engine`` is the combat mixin and
the only entry from combat activation is ``resolution._activate_item_events``
through ``ENGINE_ACTIVATION_EFFECT_HANDLERS`` (a table, not a mode literal
chain). Exploration refuses ``save`` via ``SUPPORTED_ACTIVATION_MODES``.

Both target validation and effect settlement read only explicit parameters
(never ``intent``), so no new ``intent_switch`` coupling debt is created.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..items.activation_save import activation_save_effect_item
from .effect_items import (
    ORDER_ITEM_SAVE,
    EffectSource,
    declared_condition_codes,
    render_effect,
    stamp_turn_duration_events,
)
from .environment import wall_cover_row
from .primitives import CombatIntentError, world_minutes
from .swallows import swallow_total_cover_row


def validate_item_save_target(
    engine: Any, instance: Any, combat: dict[str, Any], actor: Mapping[str, Any],
    declaration: Mapping[str, Any], *, target_id: str, explicit_target: bool,
) -> None:
    """Validate the target of one ``save`` activation (self or creature)."""

    effect = declaration.get("effect") or {}
    target_mode = str(declaration.get("target") or "self")
    actor_id = str(actor["actor_id"])
    if target_mode == "self":
        if target_id != actor_id:
            raise CombatIntentError("this item can only target its user")
        target = engine._actor_view(instance, combat, target_id)
        if "dead" in (target.get("conditions") or {}):
            raise CombatIntentError("item cannot target a dead actor")
        return

    if not explicit_target:
        raise CombatIntentError("this item requires a target")
    target = engine._actor_view(instance, combat, target_id)
    target_conditions = target.get("conditions") or {}
    if "dead" in target_conditions or "defeated" in target_conditions:
        raise CombatIntentError("item cannot target a dead actor")
    if wall_cover_row(combat, actor_id, target_id) is not None:
        raise CombatIntentError("a wall blocks the line to that target")
    if swallow_total_cover_row(combat, actor_id, target_id) is not None:
        raise CombatIntentError("Total Cover blocks the line to that target")
    if engine.cover_level(instance, combat, target_id) == "total":
        raise CombatIntentError("Total Cover blocks the line to that target")
    engine._require_range(
        combat, actor_id, target_id, int(effect.get("range_ft") or 0),
    )
    if not engine._spell_target_visible(instance, combat, actor, target):
        raise CombatIntentError("you cannot see the creature you are targeting")


def item_save_effect_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    declaration: Mapping[str, Any], *, item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """Roll the save once and emit save-gated damage and/or condition events.

    Order: ``check.resolved`` (saving_throw) -> ``resource.changed`` (if damage
    applies; critical=False, resistance applied once inside the shared builder,
    followed by concentration events when damage lands) -> ``condition.applied``
    (only on a failed save and never blocked by condition immunity; immunity
    annotations go on the check event, exactly like weapon-rider saves).
    """

    effect = declaration["effect"]
    ability = str(effect["ability"])
    dc = int(effect["dc"])
    target_view: dict[str, Any] = dict(target)
    target_view.setdefault("actor_id", target_id)
    out: list[dict[str, Any]] = []

    has_condition = bool(effect.get("condition"))
    full_item = activation_save_effect_item(effect) if has_condition else None
    check = engine._saving_throw_check(
        instance, combat, target_view, target_id, ability, dc, source_actor_id,
        list(out), rng,
        purpose=declared_condition_codes([full_item]) if full_item else "",
    )
    out.append(check)
    success = bool(check.get("success"))

    if effect.get("damage"):
        on_success = str(effect.get("damage_on_success") or "none")
        if success and on_success == "none":
            return out
        dmg_event, dealt = engine._damage_instance_event(
            str(effect["damage"]), str(effect["damage_type"]), target_view,
            False, rng,
        )
        if dmg_event is not None:
            dmg_event["source_actor_id"] = source_actor_id
            relentless = engine._relentless_rage_marker(instance, target_view)
            if relentless:
                dmg_event["relentless"] = relentless
            out.append(dmg_event)
            rule_ctx = engine._ability_rule_context(None)
            post_events = engine._ability_rule_damage_events(
                instance, combat, [dmg_event], rng, ctx=rule_ctx, melee=False,
            )
            predicted_hp = rule_ctx.hp.get(target_id)
            if predicted_hp is None:
                predicted_hp = max(0, int(target_view.get("hp", 0) or 0) - int(dealt))
            reduced_to_zero = int(predicted_hp) <= 0
            if not reduced_to_zero:
                out.extend(engine._concentration_events(
                    instance, combat, target_view, int(dealt), rng,
                ))
            out.extend(post_events)
            if reduced_to_zero and target_view.get("kind") == "enemy":
                if any(
                    int(enemy.get("hp", 0) or 0) > 0
                    for enemy in (combat.get("enemies") or {}).values()
                ):
                    out.extend(engine._ability_victory_events(instance, combat, rule_ctx))
            if reduced_to_zero:
                return out
        if success:
            return out
    elif success:
        return out

    if full_item is None:
        return out
    blocker = engine._condition_immunity_blocker(
        instance, combat, target_view, str(effect["condition"]),
    )
    if blocker is not None:
        scope = str(blocker.get("scope") or "")
        check["blocked_condition"] = str(effect["condition"])
        check[
            "blocked_by_aura" if scope == "aura" else "blocked_by_feature"
        ] = {key: value for key, value in blocker.items() if key != "scope"}
        return out

    minutes = int(effect["duration_minutes"])
    now_minute = world_minutes(instance)
    rendered = render_effect(
        full_item,
        target_id=target_id,
        source_actor_id=source_actor_id,
        source=EffectSource(
            feature_id=item_ref,
            order=ORDER_ITEM_SAVE,
            save_dc=dc,
            extra=(("expires_at_minute", now_minute + minutes),),
        ),
        expires_after=engine._expires_after(
            combat, full_item, target_id, source_actor_id,
        ),
    )
    stamp_turn_duration_events(rendered, now_minute=now_minute)
    out.extend(rendered)
    return out


ENGINE_ACTIVATION_EFFECT_HANDLERS: dict[str, Callable[..., list[dict[str, Any]]]] = {
    "save": item_save_effect_events,
}
