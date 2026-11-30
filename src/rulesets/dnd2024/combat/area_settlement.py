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

from typing import Any

from . import spatial
from .obscurement import zone_contains, zone_members

#: Triggers that have a call site today.  ``enter`` and the caster-turn
#: triggers are declared in the spec but rejected at load time until they have
#: one -- a trigger nobody evaluates is damage that silently never lands.
SETTLEMENT_TRIGGERS = frozenset({
    "enter", "holder_turn_start", "holder_turn_end", "on_create",
})
RESERVED_TRIGGERS = frozenset({"caster_turn_start"})
SUBJECTS = frozenset({"all", "others", "designated"})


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
    elif subject == "designated":
        target = str(zone.get("target_id") or "")
        members = [actor for actor in members if actor == target]
    return members


def _already_settled(zone: dict[str, Any], actor_id: str, round_index: int) -> bool:
    settled = zone.get("settled")
    if not isinstance(settled, dict):
        return False
    return int(settled.get(actor_id, -1) or -1) == round_index


def _settle_one(
    engine: Any, instance: Any, combat: dict[str, Any], zone: dict[str, Any],
    rule: dict[str, Any], actor_id: str, rng: Any,
) -> list[dict[str, Any]]:
    effect = rule.get("effect") or {}
    save = str(effect.get("save") or "")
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
    if check.get("success"):
        return events
    condition = str(effect.get("condition") or "")
    if condition:
        events.append({
            "type": "condition.applied", "target_id": actor_id,
            "condition": condition,
            "duration": str(effect.get("duration") or "target_turn_end"),
            "source_actor_id": caster,
        })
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
    rng: Any, settlements: Any,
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
        for actor_id in _subjects(engine, combat, area, rule, "", "on_create"):
            events.extend(_settle_one(engine, instance, combat, area, rule, actor_id, rng))
    return events
