"""What a zone does to whoever is inside it, and when.

An area spell used to be a single moment (cast, resolve, forget) or an
environment fact (obscurement).  A zone that *acts* on its occupants every round
needs a third thing: a declared settlement -- a trigger, a subject filter, and
an effect -- evaluated at the moments the rulebook names.

Three things this module refuses to do:

* it does not decide who is inside; that is ``obscurement.zone_contains`` and
  the zone's own projection (1-D theater vs 2-D board);
* it does not look at "can the caster see this target"; that question belongs to
  ``effective_obscurement``, and answering it here would create a second
  visibility authority;
* it does not roll dice in the reducer.  Settlements run in resolution, where an
  rng exists; the reducer only applies what they emit (GAP-60).
"""

from __future__ import annotations

import re
from typing import Any

from . import spatial
from .effect_items import duration_of
from .obscurement import GRID_PROJECTION, THEATER_PROJECTION, zone_contains, zone_members

#: Triggers that have a call site today.  ``enter`` and the caster-turn
#: triggers are declared in the spec but rejected at load time until they have
#: one -- a trigger nobody evaluates is damage that silently never lands.
SETTLEMENT_TRIGGERS = frozenset({
    "enter", "holder_turn_start", "holder_turn_end", "on_create",
})
RESERVED_TRIGGERS = frozenset({"caster_turn_start"})
SUBJECTS = frozenset({"all", "others", "designated", "chosen"})


def zone_settlement_events(
    engine: Any, instance: Any, combat: dict[str, Any], trigger: str, *,
    rng: Any, holder_id: str = "", zone_ids: Any = None,
) -> list[dict[str, Any]]:
    """Every settlement this trigger fires, as events.

    ``holder_id`` is the creature whose turn boundary this is.  It decides who
    the "holder" triggers apply to and nothing else: membership still comes from
    the zone.
    """

    if not isinstance(combat, dict):
        # 开场第一个回合的 turn-start 在战斗状态建立之前跑（combat is None），
        # 那时场上不可能有区域。
        return []
    events: list[dict[str, Any]] = []
    round_index = int(combat.get("round", 0) or 0)
    only = None if zone_ids is None else {str(item) for item in zone_ids}
    for zone_id, zone in sorted((combat.get("zones") or {}).items()):
        if not isinstance(zone, dict) or (only is not None and zone_id not in only):
            continue
        rules = zone.get("settlements")
        if not isinstance(rules, list):
            continue
        for rule in rules:
            if not isinstance(rule, dict) or str(rule.get("at")) != trigger:
                continue
            for actor_id in _subjects(engine, combat, zone, rule, holder_id, trigger):
                if _already_settled(zone, actor_id, round_index):
                    # "A creature makes this save only once per turn": the same
                    # zone cannot hit the same creature twice at one boundary,
                    # even when two rules list the same trigger.
                    continue
                events.extend(
                    _settle_one(engine, instance, combat, zone, rule, actor_id, rng),
                )
                events.append({
                    "type": "dnd2024.zone.settled", "zone_id": zone_id,
                    "actor_id": actor_id, "round": round_index,
                })
    return events


def _subjects(
    engine: Any, combat: dict[str, Any], zone: dict[str, Any],
    rule: dict[str, Any], holder_id: str, trigger: str,
    chosen: Any = None,
) -> list[str]:
    members = zone_members(combat, zone)
    if trigger == "enter":
        # 进入是一次移动造成的事实：只有移动者本人算"进入"，圈里原来的人
        # 不能因为别人走进来就被再结算一次。
        members = [actor for actor in members if actor == holder_id]
    subject = str(rule.get("subject") or "all")
    if subject == "others":
        caster = str(zone.get("caster_id") or "")
        members = [actor for actor in members if actor != caster]
    elif subject == "chosen":
        # "of your choice"：客户端报的就是被选中者，与区域成员求交——报一个
        # 区域外的人不会因此被法术影响。
        picked = {str(item) for item in chosen or []}
        members = [actor for actor in members if actor in picked]
    elif subject == "designated":
        target = str(zone.get("target_id") or "")
        members = [actor for actor in members if actor == target]
    return members


def _already_settled(zone: dict[str, Any], actor_id: str, round_index: int) -> bool:
    settled = zone.get("settled")
    if not isinstance(settled, dict):
        return False
    return int(settled.get(actor_id, -1) or -1) == round_index


def rule_effects(rule: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """One save, then any number of effect items.

    ``thunderwave`` needs two (8d8 and a 10-ft push) behind one save, so the
    settlement declares a list under ``effect_items`` -- the same v2 shape every
    other producer uses (`{"damage": ...}`, `{"condition": ..., "lifetime": ...}`,
    `{"push": {"feet": n}}`), validated by the same ``validate_effect_item``.
    A flat dict from before the migration is refused rather than half-read: only
    half of its fields were ever read.
    """

    items = rule.get("effect_items")
    if not isinstance(items, list):
        raise ValueError(
            "a settlement declares its effects as a list of items"
            f" (got {type(items).__name__})"
        )
    save = str(rule.get("save") or "")
    return save, [item for item in items if isinstance(item, dict)]


def _settle_one(
    engine: Any, instance: Any, combat: dict[str, Any], zone: dict[str, Any],
    rule: dict[str, Any], actor_id: str, rng: Any,
) -> list[dict[str, Any]]:
    save, effects = rule_effects(rule)
    if not save:
        raise ValueError("a settlement needs a save before it can be settled")
    dc = int(zone.get("save_dc") or 0)
    if dc <= 0:
        # A zone with no DC cannot answer "did they resist?"; refusing here is
        # better than silently saving with DC 0.
        raise ValueError(f"zone has no save DC: {zone.get('spell_ref') or '?'}")
    target = engine._actor_view(instance, combat, actor_id)
    caster = str(zone.get("caster_id") or "")
    check = engine._saving_throw_check(
        instance, combat, target, actor_id, save, dc, caster, [], rng,
        against_spell=True,
    )
    events: list[dict[str, Any]] = [check]
    succeeded = bool(check.get("success"))
    for item in effects:
        # 豁免只否定"条件"与"推动"。伤害不能跟着一起跳过：`half_on_success`
        # 的法术在成功豁免时是半伤，跳过就等于零伤——`_damage_events` 里那条
        # 减半分支曾经是永远走不到的死代码。
        events.extend(_damage_events(
            engine, instance, item, target, actor_id, save, check, rng,
        ))
        if succeeded:
            continue
        condition = item.get("condition")
        code = str((condition or {}).get("code") or "") if isinstance(condition, dict) else ""
        if code:
            applied: dict[str, Any] = {
                "type": "condition.applied", "target_id": actor_id,
                "condition": code,
                "duration": duration_of(item, "target_turn_end"),
                "source_actor_id": caster,
            }
            upkeep = item.get("upkeep")
            repeat = (upkeep or {}).get("repeat_save") if isinstance(upkeep, dict) else None
            if repeat is not None:
                # 与施法路径同一个快照形状（`saving_throws` 读 ability/dc）：
                # 丢掉它，走结算落下的条件就永远不会自己结束。
                applied["save_repeat"] = {"ability": str(repeat), "dc": dc}
            events.append(applied)
        events.extend(_push_events(item, combat, actor_id, caster))
    return events


def entered_zone_events(
    engine: Any, instance: Any, combat: dict[str, Any], actor_id: str, *,
    distance: int, target_cell: dict[str, int] | None, rng: Any,
) -> list[dict[str, Any]]:
    """Zones this move walks into, settled at the moment of entry.

    Entry is a *transition*, so it needs both sides: where the actor was and
    where the move puts them.  The preview is a shallow copy carrying only the
    new coordinate -- nothing is written to state here, the reducer does that
    when it applies the batch.
    """

    if spatial.is_grid(combat):
        if target_cell is None:
            return []
        positions = dict(combat.get("spatial_position") or {})
        current = spatial.position_of(combat, actor_id)
        positions[actor_id] = {
            "x": int(target_cell["x"]), "y": int(target_cell["y"]),
            "footprint": dict(current.get("footprint") or {"w": 1, "h": 1}),
        }
        preview = {**combat, "spatial_position": positions}
    else:
        positions = dict(combat.get("positions") or {})
        positions[actor_id] = int(positions.get(actor_id, 0) or 0) + int(distance)
        preview = {**combat, "positions": positions}
    entered = [
        zone_id
        for zone_id, zone in sorted((combat.get("zones") or {}).items())
        if isinstance(zone, dict)
        and zone_contains(preview, zone, actor_id)
        and not zone_contains(combat, zone, actor_id)
    ]
    if not entered:
        return []
    return zone_settlement_events(
        engine, instance, preview, "enter", rng=rng,
        holder_id=actor_id, zone_ids=entered,
    )


def settle_area_on_create(
    engine: Any, instance: Any, combat: dict[str, Any], area: dict[str, Any], *,
    rng: Any, settlements: Any, chosen: Any = None,
) -> list[dict[str, Any]]:
    """An instantaneous area: one settlement, at cast, and no instance.

    ``area`` is a zone-shaped dict (shape / size_ft / origin / projection /
    origin_point / save_dc / caster_id), so membership goes through the same
    projection-aware path as a persistent zone.  Nothing is stored: there is no
    round to remember, because the area is gone by the next one.
    """

    rules = [rule for rule in settlements or [] if isinstance(rule, dict)]
    if not any(str(rule.get("at")) == "on_create" for rule in rules):
        return []
    events: list[dict[str, Any]] = []
    for rule in rules:
        if str(rule.get("at")) != "on_create":
            continue
        for actor_id in _subjects(
            engine, combat, area, rule, "", "on_create", chosen,
        ):
            events.extend(_settle_one(engine, instance, combat, area, rule, actor_id, rng))
    return events


def area_from_intent(
    engine: Any, combat: dict[str, Any], effect: dict[str, Any],
    payload: Any, actor_id: str, target_ids: list[str],
) -> dict[str, Any]:
    """A zone-shaped area built from a cast, so it can be settled or stored.

    On a board the origin is a **grid intersection** taken from `area_origin`;
    without one it falls back to the anchor's cell, which is the old behaviour
    and is recorded as a limitation.  In theater the origin is the anchor's
    one-dimensional position.
    """

    point, direction = spatial.area_placement(payload)
    area: dict[str, Any] = {
        "shape": str(effect.get("shape") or "sphere"),
        "size_ft": int(effect.get("size_ft") or 0),
        "length_ft": int(effect.get("length_ft") or 0),
        "width_ft": int(effect.get("width_ft") or 0),
        "origin_mode": str(effect.get("origin_mode") or "center"),
        "direction_deg": direction if direction is not None
        else effect.get("direction_deg"),
        # 由 cast_area_events 填：它拿得到 instance 与法术快照。
        "save_dc": 0,
        "caster_id": actor_id,
        "projection": THEATER_PROJECTION,
    }
    if spatial.is_grid(combat):
        if point is not None:
            area["origin_point"] = point
        else:
            anchor = target_ids[0] if target_ids else actor_id
            point = spatial.zone_origin_point(combat, anchor)
            if point is None:
                raise spatial.SpatialError(
                    "MISSING_AREA_ORIGIN",
                    "a grid area needs area_origin or an anchor on the board",
                )
            area["origin_point"] = point
        area["projection"] = GRID_PROJECTION
    else:
        anchor = target_ids[0] if target_ids else actor_id
        area["origin"] = int((combat.get("positions") or {}).get(anchor, 0) or 0)
    return area


def cast_area_events(
    engine: Any, instance: Any, combat: dict[str, Any], payload: Any,
    effect: dict[str, Any], actor_id: str, spell: dict[str, Any] | None, rng: Any,
    target_ids: list[str] | None = None, **zone_kwargs: Any,
) -> list[dict[str, Any]]:
    """Either settle an instantaneous area once, or leave a zone behind."""

    picked = [str(item) for item in target_ids or [] if str(item)]
    area = area_from_intent(engine, combat, effect, payload, actor_id, picked)
    area["save_dc"] = int(engine._spell_save_dc(
        engine._actor_view(instance, combat, actor_id), spell or {},
    ) or 0)
    settlements = effect.get("settlements") or []
    if any(str(rule.get("at")) == "on_create"
           for rule in settlements if isinstance(rule, dict)):
        # 瞬时区域：结算一次，不落盘。它不是"持续到下一回合"，而是这一瞬间
        # 发生的事实，所以没有实例可存。
        return settle_area_on_create(
            engine, instance, combat, area, rng=rng, settlements=settlements,
            chosen=picked,
        )
    return [engine._obscuring_zone_event(
        instance, combat, payload, effect, actor_id, spell=spell,
        target_ids=picked, area=area, **zone_kwargs,
    )]


def apply_area_fields(payload: dict[str, Any], area: dict[str, Any]) -> None:
    """Copy the geometry a cast computed onto the `zone.created` payload."""

    payload.update({
        "shape": area["shape"], "size_ft": area["size_ft"],
        "length_ft": area["length_ft"], "width_ft": area["width_ft"],
        "origin_mode": area["origin_mode"], "direction_deg": area["direction_deg"],
        "projection": area["projection"], "save_dc": area["save_dc"],
    })
    for key in ("origin_point", "origin"):
        if key in area:
            payload[key] = area[key]


_DICE = re.compile(r"(\d+)d(\d+)")


def _damage_events(
    engine: Any, instance: Any, item: dict[str, Any], target: dict[str, Any],
    actor_id: str, save_ability: str, check: dict[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """Damage for one settlement, adjudicated exactly as the cast path does it.

    Only a plain ``NdM`` formula is accepted.  Anything with modifiers belongs to
    the cast path, which owns `spell_formula_node`; accepting it here would be a
    second dice evaluator that drifts from the first.

    The *order* is the cast path's order and matters: roll, then the save's half
    (Evasion rewrites those two branches, it does not halve on its own), then
    resistance once.  Skipping any of them would make a settlement a second
    damage path whose numbers disagree with the same spell cast normally.
    """

    payload = item.get("damage")
    if not isinstance(payload, dict):
        return []
    formula = str(payload.get("dice") or "")
    if not formula:
        return []
    match = _DICE.fullmatch(formula)
    if match is None:
        raise ValueError(f"settlement damage must be plain NdM, got {formula!r}")
    count, sides = int(match.group(1)), int(match.group(2))
    rolls = [int(rng.randint(1, sides)) for _ in range(count)]
    amount = sum(rolls)
    damage_type = str(payload.get("type") or "force")
    if check.get("success"):
        if not payload.get("half_on_success"):
            amount = 0
        elif engine._evasion_applies(target, save_ability):
            # Evasion 改写的是"允许敏捷豁免半伤"的分支：成功 0、失败半伤，
            # 之后抗性仍只应用一次。
            amount = 0
        else:
            amount = amount // 2
    amount, resistance = engine._resist_damage(target, amount, damage_type)
    if amount <= 0:
        return []
    event: dict[str, Any] = {
        "type": "resource.changed", "resource": "hp", "target_id": actor_id,
        "delta": -amount, "amount": amount,
        "damage_type": damage_type,
        "critical": False, "rolls": rolls,
    }
    if resistance:
        event["resisted"] = True
        event["resistance"] = resistance
    relentless = engine._relentless_rage_marker(instance, target)
    if relentless:
        event["relentless"] = relentless
    return [event]


def _push_events(
    item: dict[str, Any], combat: dict[str, Any], actor_id: str, caster: str,
) -> list[dict[str, Any]]:
    """A forced move away from the caster, in the one-dimensional projection.

    On a board this needs a destination *cell* (vector maths plus collision),
    which the forced-move path does not have yet, so it refuses rather than
    pushing along a coordinate the board never used -- the same rule the zone
    membership follows.
    """

    push = item.get("push")
    if not isinstance(push, dict):
        return []
    feet = int(push.get("feet") or 0)
    if feet <= 0:
        return []
    if spatial.is_grid(combat):
        raise ValueError("push on a grid needs a target cell, which is not built yet")
    positions = combat.get("positions") or {}
    target_position = int(positions.get(actor_id, 0) or 0)
    caster_position = int(positions.get(caster, 0) or 0)
    direction = 1 if target_position >= caster_position else -1
    return [{
        "type": "dnd2024.position.changed", "actor_id": actor_id,
        "feet": feet, "away_from": caster,
        "distance": direction * feet, "forced": True,
    }]
