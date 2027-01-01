"""IT-28/IT-34/IT-35: settle and validate ``activation.effect.mode == "save"`` in combat.

Kept out of ``combat/activation_effects.py``'s ``_MODE_BUILDERS`` on purpose:
that factory is pure and shared with exploration (which has no authoritative
damage settlement -- temp HP absorption, zero-HP unconscious/death-save chain
and concentration all live in combat). Here ``engine`` is the combat mixin and
the only entry from combat activation is ``resolution._activate_item_events``
through ``ENGINE_ACTIVATION_EFFECT_HANDLERS`` (a table, not a mode literal
chain). Exploration refuses ``save`` via ``SUPPORTED_ACTIVATION_MODES``.

IT-34 widens ``save`` from one target to an area (``target == "area"``: a
self-originated cone or emanation). Geometry is the single implementation the
area spells already use -- ``area_placement.area_from_intent`` for the origin,
``obscurement.zone_members`` for membership and
``line_of_effect.within_line_of_effect`` for walls -- and this module only asks
it who is inside, then settles each member with the same single-target routine
in a stable order. The intent is read *only* for the placement fields geometry
already owns (``direction_deg`` / ``area_origin``) and for guard refusals;
every other decision stays an explicit parameter.

IT-35 adds a third shape, ``target == "creatures"``: the user names the
creatures ("each creature of your choice within 30 feet of you"). The list is
read through ``primitives.save_action_target_ids`` in the order it was named,
each member passes the same single-creature gates as ``target == "creature"``
and is settled with the same routine; geometry fields are refused because a
chosen-target wave has no placement of its own.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..items.activation_save import activation_save_effect_item
from .apex import needs_direction, needs_point_apex, require_turned_apex
from .area_placement import area_from_intent
from .spatial import (
    SpatialError,
    has_placement_input,
    is_grid,
    require_area_placement,
    require_area_side,
)
from .effect_items import (
    ORDER_ITEM_SAVE,
    EffectSource,
    declared_condition_codes,
    render_effect,
    stamp_turn_duration_events,
)
from .environment import wall_cover_row
from .line_of_effect import within_line_of_effect
from .obscurement import zone_members
from .primitives import CombatIntentError, save_action_target_ids, world_minutes
from .swallows import swallow_total_cover_row

_AREA_TARGET = "area"
_CREATURES_TARGET = "creatures"


def _area_shape_effect(declaration: Mapping[str, Any]) -> dict[str, Any]:
    """The shape fields ``area_from_intent`` / ``apex`` read, from a declaration."""

    effect = declaration.get("effect") or {}
    return {
        "shape": str(effect.get("shape") or ""),
        "size_ft": int(effect.get("size_ft") or 0),
        "origin_mode": "center",
    }


def _validate_item_area_save_target(
    combat: dict[str, Any], actor: Mapping[str, Any],
    declaration: Mapping[str, Any], intent: Mapping[str, Any], *,
    target_id: str, explicit_target: bool,
) -> None:
    """Check the placement of one ``target: "area"`` activation.

    Same gates the spell path applies to a self-originated area: owner-facing
    shapes cannot be moved elsewhere, turned ones need a board angle, and a
    cone's explicit apex must be one of the caster's footprint apexes.
    """

    actor_id = str(actor["actor_id"])
    named = save_action_target_ids(intent)
    if explicit_target and target_id != actor_id:
        raise CombatIntentError(
            "an area activation originates from its user and takes no other target"
        )
    if named and (len(named) > 1 or not explicit_target):
        raise CombatIntentError("an area activation takes no target_ids")
    shape_effect = _area_shape_effect(declaration)
    has_point, _has_direction = has_placement_input(intent)
    if has_point and not needs_point_apex(shape_effect):
        raise CombatIntentError(
            "an area that originates from you cannot be placed elsewhere"
        )
    try:
        point, direction = require_area_placement(combat, actor_id, intent, 0)
        require_turned_apex(combat, actor_id, shape_effect, point, direction)
        require_area_side(intent, shape_effect)
    except SpatialError as exc:
        raise CombatIntentError(str(exc)) from None
    if (
        needs_direction(shape_effect) and direction is None
        and is_grid(combat)
    ):
        raise CombatIntentError("an area that turns needs direction_deg on a board")


def _validate_item_creature_target(
    engine: Any, instance: Any, combat: dict[str, Any], actor: Mapping[str, Any],
    target_id: str, effect: Mapping[str, Any],
) -> None:
    """One chosen creature's gates, shared by ``creature`` and ``creatures``."""

    actor_id = str(actor["actor_id"])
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


def _validate_item_creature_save_targets(
    engine: Any, instance: Any, combat: dict[str, Any], actor: Mapping[str, Any],
    declaration: Mapping[str, Any], intent: Mapping[str, Any],
) -> None:
    """Check every creature named by one ``target: "creatures"`` activation."""

    has_point, has_direction = has_placement_input(intent)
    if has_point or has_direction:
        raise CombatIntentError(
            "an activation that targets creatures takes no area placement"
        )
    if "wall_side" in intent:
        raise CombatIntentError(
            "an activation that targets creatures takes no wall side"
        )
    named = save_action_target_ids(intent)
    if not named:
        raise CombatIntentError("this item requires at least one target")
    if any(not target.strip() for target in named):
        raise CombatIntentError("creature targets must be non-empty actor ids")
    if len(set(named)) != len(named):
        raise CombatIntentError("a creature can be chosen only once")
    effect = declaration.get("effect") or {}
    for target in named:
        _validate_item_creature_target(engine, instance, combat, actor, target, effect)


def validate_item_save_target(
    engine: Any, instance: Any, combat: dict[str, Any], actor: Mapping[str, Any],
    declaration: Mapping[str, Any], *, target_id: str, explicit_target: bool,
    intent: Mapping[str, Any] | None = None,
) -> None:
    """Validate the target of one ``save`` activation (self, creature, area or creatures)."""

    effect = declaration.get("effect") or {}
    target_mode = str(declaration.get("target") or "self")
    actor_id = str(actor["actor_id"])
    if target_mode == _AREA_TARGET:
        _validate_item_area_save_target(
            combat, actor, declaration, intent or {},
            target_id=target_id, explicit_target=explicit_target,
        )
        return
    if target_mode == _CREATURES_TARGET:
        _validate_item_creature_save_targets(
            engine, instance, combat, actor, declaration, intent or {},
        )
        return
    if target_mode == "self":
        if target_id != actor_id:
            raise CombatIntentError("this item can only target its user")
        target = engine._actor_view(instance, combat, target_id)
        if "dead" in (target.get("conditions") or {}):
            raise CombatIntentError("item cannot target a dead actor")
        return

    if not explicit_target:
        raise CombatIntentError("this item requires a target")
    _validate_item_creature_target(engine, instance, combat, actor, target_id, effect)


def _area_save_targets(
    engine: Any, combat: dict[str, Any], source_actor_id: str,
    declaration: Mapping[str, Any], intent: Mapping[str, Any],
) -> list[str]:
    """Who is inside the self-originated area, in the engine's stable order."""

    effect = declaration["effect"]
    area = area_from_intent(
        engine, combat, _area_shape_effect(declaration), intent,
        source_actor_id, [],
    )
    members = within_line_of_effect(combat, area, zone_members(combat, area))
    if effect.get("include_self") is not True:
        members = [actor_id for actor_id in members if actor_id != source_actor_id]
    return members


def _item_save_events_for_target(
    engine: Any, instance: Any, combat: dict[str, Any],
    declaration: Mapping[str, Any], *, item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """One creature's save: check -> damage -> condition, in that order."""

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
            False, rng, half=(success and on_success == "half"),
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


def item_save_effect_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    declaration: Mapping[str, Any], *, item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any,
    intent: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Roll the save(s) and emit save-gated damage and/or condition events.

    Single target order: ``check.resolved`` (saving_throw) -> ``resource.changed``
    (if damage applies; critical=False, resistance applied once inside the
    shared builder, followed by concentration events when damage lands) ->
    ``condition.applied`` (only on a failed save and never blocked by condition
    immunity; immunity annotations go on the check event, exactly like
    weapon-rider saves).

    For ``target == "area"`` every creature the geometry reaches gets that same
    sequence, in the roster's stable order; ``target`` / ``target_id`` describe
    the activator and are not used as the victim. For ``target == "creatures"``
    each chosen id is settled in the order the intent named it, once per id.
    """

    target_mode = str(declaration.get("target") or "")
    if target_mode == _AREA_TARGET:
        out: list[dict[str, Any]] = []
        for member_id in _area_save_targets(
            engine, combat, source_actor_id, declaration, intent or {},
        ):
            out.extend(_item_save_events_for_target(
                engine, instance, combat, declaration, item_ref=item_ref,
                target_id=member_id, source_actor_id=source_actor_id,
                target=engine._actor_view(instance, combat, member_id), rng=rng,
            ))
        return out
    if target_mode == _CREATURES_TARGET:
        chosen: list[dict[str, Any]] = []
        for member_id in dict.fromkeys(save_action_target_ids(intent or {})):
            chosen.extend(_item_save_events_for_target(
                engine, instance, combat, declaration, item_ref=item_ref,
                target_id=member_id, source_actor_id=source_actor_id,
                target=engine._actor_view(instance, combat, member_id), rng=rng,
            ))
        return chosen
    return _item_save_events_for_target(
        engine, instance, combat, declaration, item_ref=item_ref,
        target_id=target_id, source_actor_id=source_actor_id,
        target=target, rng=rng,
    )


ENGINE_ACTIVATION_EFFECT_HANDLERS: dict[str, Callable[..., list[dict[str, Any]]]] = {
    "save": item_save_effect_events,
}
