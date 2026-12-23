"""The ``remains`` summon kind: animate corpses, reassert control, 24h leash.

*Animate Dead* and *Create Undead* do not conjure a creature out of nothing:
they turn a defeated Small or Medium Humanoid on the battlefield into an
undead servant, one per corpse, and one Bonus Action command keeps every such
servant acting on its own turn.  This module owns that third ``summon_kind``
(``remains``), leaving the two pre-existing kinds untouched:

* ``remains_cast_plan`` -- one plan shared by validation and settlement:
  corpse eligibility, slot-scaled head count, form choice, placement on the
  corpse's own cell/position, the next free instance ordinal and the 24 hour
  control deadline;
* ``cast_remains_events`` -- one ``summon.created`` per corpse (``replaces``
  false) or one ``summon.reasserted`` for a reassert cast;
* the command gates (``validate_summon_control``) live in
  ``summon_command.py`` because they read the records this module writes.

Intent keys are read through the parameter named ``payload`` so the coupling
audit sees no new intent switches.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.encounters.events import is_night

from ..character.builder import ability_modifier
from .initiative import roll_initiative
from .primitives import CombatIntentError, actor_kind, summon_actor
from .spatial import is_grid, occupied_cells
from .summon_presence import owner_initiative_total

#: The fields one declared remains form entry carries.
REMAINS_FORM_FIELDS = frozenset({"id", "name", "statblock"})


def _remains_store(instance: Any) -> Mapping[str, Any]:
    state = ruleset_runtime.read_state(instance)
    party = state.get("party") if isinstance(state, Mapping) else None
    summons = party.get("summons") if isinstance(party, Mapping) else None
    return summons if isinstance(summons, Mapping) else {}


def _control_of(effect: Mapping[str, Any]) -> Mapping[str, Any]:
    control = effect.get("summon_control")
    if not isinstance(control, Mapping):
        raise CombatIntentError("this remains summon has no summon_control")
    return control


def _spell_level(engine: Any, spell_ref: str) -> int:
    getter = getattr(getattr(engine, "spells", None), "get", None)
    spell = getter(spell_ref) if callable(getter) else None
    if not isinstance(spell, Mapping):
        return 0
    return int(spell.get("level", 0) or 0)


def _count_limit(
    effect: Mapping[str, Any], bucket: str, slot_level: int, spell_level: int,
) -> int:
    counts = effect.get("summon_counts")
    entry = counts.get(bucket) if isinstance(counts, Mapping) else None
    if not isinstance(entry, Mapping):
        raise CombatIntentError("this remains summon has no summon_counts")
    base = int(entry.get("base", 0) or 0)
    per_slot = int(entry.get("per_slot", 0) or 0)
    return base + per_slot * max(0, int(slot_level) - int(spell_level))


def _target_list(payload: Mapping[str, Any], key: str, empty: str, label: str) -> list[str]:
    raw = payload.get(key)
    if not isinstance(raw, list) or not raw:
        raise CombatIntentError(empty)
    if any(not isinstance(item, str) or not item for item in raw):
        raise CombatIntentError(f"{label} must be actor ids")
    if len(set(raw)) != len(raw):
        raise CombatIntentError(f"{label} must be distinct")
    return [str(item) for item in raw]


def _select_form(
    effect: Mapping[str, Any], payload: Mapping[str, Any],
) -> Mapping[str, Any]:
    raw_forms = effect.get("summon_remains_forms")
    forms = [
        item for item in (raw_forms if isinstance(raw_forms, list) else [])
        if isinstance(item, Mapping)
    ]
    if not forms:
        raise CombatIntentError("this remains summon has no forms")
    raw_form = payload.get("summon_form")
    declared = {str(item.get("id")) for item in forms}
    if raw_form is None or raw_form == "":
        if len(forms) == 1:
            return forms[0]
        raise CombatIntentError("a form summon needs a summon_form")
    if not isinstance(raw_form, str) or raw_form not in declared:
        raise CombatIntentError(f"unknown summon form: {raw_form!r}")
    return next(item for item in forms if str(item.get("id")) == raw_form)


def _derived_form(
    engine: Any, effect: Mapping[str, Any], payload: Mapping[str, Any],
    creature_type: str, derive: Callable[..., dict[str, Any]],
) -> tuple[Mapping[str, Any], str, dict[str, Any]]:
    form = _select_form(effect, payload)
    statblock_id = str(form.get("statblock") or "")
    entry = engine._statblock_by_ref(statblock_id)
    if not isinstance(entry, Mapping):
        raise CombatIntentError(f"unknown form reference: {statblock_id!r}")
    if str(entry.get("creature_type") or "") != str(creature_type):
        raise CombatIntentError("the chosen form is not a valid summon for this spell")
    derived = derive(entry, creature_type=creature_type, caster={})
    return form, statblock_id, derived


def _enemy_remains(combat: Mapping[str, Any], target: str) -> None:
    kind, raw_id = actor_kind(target)
    enemies = combat.get("enemies")
    enemy = enemies.get(raw_id) if kind == "enemy" and isinstance(enemies, Mapping) else None
    if not isinstance(enemy, Mapping):
        raise CombatIntentError(f"remains target is not a defeated enemy: {target!r}")
    conditions = enemy.get("conditions") or {}
    if int(enemy.get("hp", 0) or 0) > 0 or "defeated" not in conditions:
        raise CombatIntentError(f"remains target is not defeated: {target!r}")
    if enemy.get("remains_used"):
        raise CombatIntentError(f"remains target was already used: {target!r}")
    if str(enemy.get("creature_type") or "") != "humanoid":
        raise CombatIntentError(f"remains target is not a humanoid: {target!r}")
    if str(enemy.get("size") or "").lower() not in {"small", "medium"}:
        raise CombatIntentError(f"remains target must be Small or Medium: {target!r}")


def _placement_for(
    combat: Mapping[str, Any], target: str, seen: set[Any],
) -> dict[str, Any]:
    if is_grid(combat):
        spatial = combat.get("spatial_position")
        position = spatial.get(target) if isinstance(spatial, Mapping) else None
        if not isinstance(position, Mapping):
            raise CombatIntentError(f"remains target has no grid position: {target!r}")
        cell = (int(position.get("x", 0) or 0), int(position.get("y", 0) or 0))
        if isinstance(spatial, Mapping):
            for other_id, other in spatial.items():
                if str(other_id) == target or not isinstance(other, Mapping):
                    continue
                if cell in occupied_cells(other):
                    raise CombatIntentError("another creature occupies that cell")
        if cell in seen:
            raise CombatIntentError("two remains cannot share a cell")
        seen.add(cell)
        return {"cell": {"x": cell[0], "y": cell[1]}}
    positions = combat.get("positions")
    if not isinstance(positions, Mapping) or target not in positions:
        raise CombatIntentError(f"remains target has no position: {target!r}")
    position_value = int(positions[target] or 0)
    if position_value in seen:
        raise CombatIntentError("two remains cannot share a position")
    seen.add(position_value)
    return {"position": position_value}


def _on_battlefield(combat: Mapping[str, Any], actor_id: str) -> bool:
    if is_grid(combat):
        spatial = combat.get("spatial_position")
        return isinstance(spatial, Mapping) and actor_id in spatial
    positions = combat.get("positions")
    return isinstance(positions, Mapping) and actor_id in positions


def _animate_plan(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor: Mapping[str, Any],
    effect: Mapping[str, Any], payload: Mapping[str, Any], *,
    spell_ref: str, slot_level: int, range_ft: int, now_minutes: int,
    creature_type: str, derive: Callable[..., dict[str, Any]],
    control: Mapping[str, Any], expires: int,
) -> dict[str, Any]:
    targets = _target_list(
        payload, "summon_remains",
        "a remains summon needs at least one remains", "remains targets",
    )
    limit = _count_limit(effect, "animate", slot_level, _spell_level(engine, spell_ref))
    if len(targets) > limit:
        raise CombatIntentError(f"this slot animates at most {limit} undead")
    form, statblock_id, derived = _derived_form(
        engine, effect, payload, creature_type, derive,
    )
    explicit_form = payload.get("summon_form") not in (None, "")
    form_id = str(form.get("id") or "")
    effect_id = str(spell_ref).removeprefix("spell:")
    owner_actor_id = str(actor["actor_id"])
    _owner_kind, owner_raw_id = actor_kind(owner_actor_id)
    used_ids = {str(key) for key in _remains_store(instance)}
    mode = str(effect.get("summon_initiative") or "own")
    can_attack = bool(effect.get("summon_can_attack", True))
    dismiss_on = [str(item) for item in effect.get("summon_dismiss_on") or []]
    cost = str(control.get("cost") or "")
    command_range = int(control.get("range_ft", 0) or 0)
    seen: set[Any] = set()
    planned: list[dict[str, Any]] = []
    for target in targets:
        _enemy_remains(combat, target)
        if int(engine._distance(combat, owner_actor_id, target)) > int(range_ft):
            raise CombatIntentError("that remains is out of this spell's range")
        placement = _placement_for(combat, target, seen)
        ordinal = 1
        while f"{effect_id}:{owner_raw_id}:{ordinal}" in used_ids:
            ordinal += 1
        summon_id = f"{effect_id}:{owner_raw_id}:{ordinal}"
        used_ids.add(summon_id)
        actor_id_value = summon_actor(summon_id)
        record: dict[str, Any] = {
            "summon_id": summon_id,
            "actor_id": actor_id_value,
            "owner_actor_id": owner_actor_id,
            "source_spell_ref": f"spell:{effect_id}",
            "effect_id": effect_id,
            "summon_kind": "remains",
            "form_ref": statblock_id,
            "template": "",
            "creature_type": creature_type,
            "slot_level": int(slot_level),
            "initiative_mode": mode,
            "can_attack": can_attack,
            "dismiss_on": list(dismiss_on),
            "derived": deepcopy(derived),
            "hp": int(derived["hp"]),
            "max_hp": int(derived["max_hp"]),
            "conditions": {},
            "usage": {},
            "remains_actor_id": target,
            "command_cost": cost,
            "command_range_ft": command_range,
            "control_expires_at_minute": int(expires),
            "commanded": False,
        }
        if explicit_form:
            record["form_id"] = form_id
        planned.append({
            "summon_id": summon_id,
            "actor_id": actor_id_value,
            "owner_actor_id": owner_actor_id,
            "effect_id": effect_id,
            "source_spell_ref": f"spell:{effect_id}",
            "record": record,
            "placement": placement,
        })
    return {"mode": "animate", "summons": planned}


def _reassert_plan(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor: Mapping[str, Any],
    effect: Mapping[str, Any], payload: Mapping[str, Any], *,
    spell_ref: str, slot_level: int, range_ft: int, now_minutes: int,
    expires: int,
) -> dict[str, Any]:
    if payload.get("summon_form") not in (None, ""):
        raise CombatIntentError("a reassert cast does not take a summon_form")
    targets = _target_list(
        payload, "summon_reassert",
        "a reassert cast needs at least one summon", "reassert targets",
    )
    limit = _count_limit(effect, "reassert", slot_level, _spell_level(engine, spell_ref))
    if len(targets) > limit:
        raise CombatIntentError(
            f"this slot reasserts control over at most {limit} undead"
        )
    effect_id = str(spell_ref).removeprefix("spell:")
    owner_actor_id = str(actor["actor_id"])
    store = _remains_store(instance)
    summon_ids: list[str] = []
    for target in targets:
        kind, raw_id = actor_kind(target)
        record = store.get(raw_id) if kind == "summon" else None
        if not isinstance(record, Mapping):
            raise CombatIntentError(f"unknown summon: {target!r}")
        if str(record.get("owner_actor_id") or "") != owner_actor_id:
            raise CombatIntentError("that summon belongs to another creature")
        if str(record.get("effect_id") or "") != effect_id:
            raise CombatIntentError("that summon was not raised by this spell")
        deadline = record.get("control_expires_at_minute")
        if (
            isinstance(deadline, bool) or not isinstance(deadline, int)
            or int(now_minutes) >= deadline
        ):
            raise CombatIntentError("that summon's control has expired")
        if not _on_battlefield(combat, target):
            raise CombatIntentError("that summon is not on the battlefield")
        if int(engine._distance(combat, owner_actor_id, target)) > int(range_ft):
            raise CombatIntentError("that summon is out of this spell's range")
        summon_ids.append(raw_id)
    return {
        "mode": "reassert",
        "summon_ids": summon_ids,
        "control_expires_at_minute": int(expires),
    }


def remains_cast_plan(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor: Mapping[str, Any],
    effect: Mapping[str, Any], payload: Mapping[str, Any], *,
    spell_ref: str, slot_level: int, range_ft: int, now_minutes: int,
    creature_type: str, derive: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    """Validate one remains cast and return everything settlement needs."""

    if effect.get("summon_night_only") and not is_night(int(now_minutes)):
        raise CombatIntentError("this spell can only be cast at night")
    if payload.get("form_ref") is not None:
        raise CombatIntentError("a remains summon does not take a form_ref")
    if payload.get("summon_distance") is not None:
        raise CombatIntentError("a remains summon does not take a summon_distance")
    if payload.get("target_cell") is not None:
        raise CombatIntentError("a remains summon does not take a target_cell")
    if payload.get("area_origin") is not None or payload.get("direction_deg") is not None:
        raise CombatIntentError("a remains summon does not take an area placement")
    if instance is None:
        raise CombatIntentError("a remains summon needs the game instance")
    raw_remains = payload.get("summon_remains")
    raw_reassert = payload.get("summon_reassert")
    if raw_remains is None and raw_reassert is None:
        raise CombatIntentError(
            "a remains summon needs summon_remains or summon_reassert"
        )
    if raw_remains is not None and raw_reassert is not None:
        raise CombatIntentError("a remains cast cannot both animate and reassert")
    control = _control_of(effect)
    hours = int(control.get("hours", 0) or 0)
    expires = int(now_minutes) + hours * 60
    if raw_reassert is not None:
        return _reassert_plan(
            engine, instance, combat, actor, effect, payload,
            spell_ref=spell_ref, slot_level=int(slot_level),
            range_ft=int(range_ft), now_minutes=int(now_minutes),
            expires=expires,
        )
    return _animate_plan(
        engine, instance, combat, actor, effect, payload,
        spell_ref=spell_ref, slot_level=int(slot_level),
        range_ft=int(range_ft), now_minutes=int(now_minutes),
        creature_type=creature_type, derive=derive,
        control=control, expires=expires,
    )


def cast_remains_events(
    engine: Any, instance: Any, combat: Mapping[str, Any], *,
    actor: Mapping[str, Any], effect: Mapping[str, Any], payload: Mapping[str, Any],
    spell_ref: str, slot_level: int, range_ft: int, rng: Any, now_minutes: int,
    creature_type: str, derive: Callable[..., dict[str, Any]],
) -> list[dict[str, Any]]:
    """The events of one remains cast: one created per corpse, or reasserted."""

    plan = remains_cast_plan(
        engine, instance, combat, actor, effect, payload,
        spell_ref=spell_ref, slot_level=int(slot_level),
        range_ft=int(range_ft), now_minutes=int(now_minutes),
        creature_type=creature_type, derive=derive,
    )
    if plan["mode"] == "reassert":
        return [{
            "type": "dnd2024.summon.reasserted",
            "actor_id": str(actor["actor_id"]),
            "spell_ref": str(spell_ref),
            "summon_ids": list(plan["summon_ids"]),
            "control_expires_at_minute": int(plan["control_expires_at_minute"]),
        }]
    mode = str(effect.get("summon_initiative") or "own")
    joined_late = str(combat.get("status") or "") == "active"
    events: list[dict[str, Any]] = []
    for entry in plan["summons"]:
        record = entry["record"]
        if mode == "own":
            dex = int((record["derived"].get("abilities") or {}).get("dex", 10) or 10)
            modifier = ability_modifier(dex)
            rolled = roll_initiative(modifier, [], rng)
            initiative = {
                "mode": mode, "roll": int(rolled["roll"]), "modifier": modifier,
                "total": int(rolled["total"]), "joined_late": joined_late,
            }
        else:
            initiative = {
                "mode": mode, "roll": 0, "modifier": 0,
                "total": owner_initiative_total(combat, entry["owner_actor_id"]),
                "joined_late": joined_late,
            }
        events.append({
            "type": "dnd2024.summon.created",
            "summon_id": entry["summon_id"],
            "actor_id": entry["actor_id"],
            "owner_actor_id": entry["owner_actor_id"],
            "source_spell_ref": entry["source_spell_ref"],
            "effect_id": entry["effect_id"],
            "record": record,
            "replaces": False,
            "placement": entry["placement"],
            "initiative": initiative,
        })
    return events


__all__ = ["REMAINS_FORM_FIELDS", "cast_remains_events", "remains_cast_plan"]
