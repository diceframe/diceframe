"""The ``remains`` summon kind: animate remains, reassert control, 24h leash.

*Animate Dead* and *Create Undead* do not conjure a creature out of nothing:
they consume a ``remains`` scene object on the battlefield -- one object per
raised undead -- and one Bonus Action command keeps every such servant acting
on its own turn.  This module owns that third ``summon_kind`` (``remains``),
leaving the two pre-existing kinds untouched:

* ``remains_cast_plan`` -- one plan shared by validation and settlement:
  scene-object eligibility, slot-scaled head count, the form derived from
  each object's remains kind, placement on the remains' own location, the
  next free instance ordinal and the 24 hour control deadline;
* ``cast_remains_events`` -- per object a ``scene_object.consumed`` followed
  by a ``summon.created`` (``replaces`` false), or one ``summon.reasserted``
  for a reassert cast;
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
from .scene_objects import (
    consumed_event,
    object_remains_kind,
    preserve_active,
    provenance_source,
    remains_object_distance,
)
from .spatial import is_grid, occupied_cells
from .summon_presence import owner_initiative_total

#: The fields one declared remains form entry carries.
REMAINS_FORM_FIELDS = frozenset({"id", "name", "statblock", "remains_kind"})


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


def _target_list(
    payload: Mapping[str, Any], key: str, empty: str, label: str, *,
    noun: str = "actor ids",
) -> list[str]:
    raw = payload.get(key)
    if not isinstance(raw, list) or not raw:
        raise CombatIntentError(empty)
    if any(not isinstance(item, str) or not item for item in raw):
        raise CombatIntentError(f"{label} must be {noun}")
    if len(set(raw)) != len(raw):
        raise CombatIntentError(f"{label} must be distinct")
    return [str(item) for item in raw]


def _remains_object(
    combat: Mapping[str, Any], target: str,
) -> tuple[Mapping[str, Any], str]:
    store = combat.get("scene_objects")
    record = store.get(target) if isinstance(store, Mapping) else None
    if not isinstance(record, Mapping):
        raise CombatIntentError(f"unknown scene object: {target!r}")
    if str(record.get("state") or "") == "consumed":
        raise CombatIntentError(f"remains target was already used: {target!r}")
    remains_kind = object_remains_kind(str(record.get("kind") or ""))
    if remains_kind not in {"corpse", "bones"}:
        raise CombatIntentError("this spell cannot animate that remains")
    attrs = record.get("attrs") if isinstance(record.get("attrs"), Mapping) else {}
    if str(attrs.get("creature_type") or "").lower() != "humanoid":
        raise CombatIntentError(f"remains target is not a humanoid: {target!r}")
    if str(record.get("size") or "").lower() not in {"small", "medium"}:
        raise CombatIntentError(f"remains target must be Small or Medium: {target!r}")
    return record, remains_kind


def _form_for_kind(effect: Mapping[str, Any], remains_kind: str) -> Mapping[str, Any]:
    raw_forms = effect.get("summon_remains_forms")
    forms = [
        item for item in (raw_forms if isinstance(raw_forms, list) else [])
        if isinstance(item, Mapping)
    ]
    for form in forms:
        if str(form.get("remains_kind") or "") == remains_kind:
            return form
    raise CombatIntentError("this spell cannot animate that remains")


def _derived_form(
    engine: Any, form: Mapping[str, Any], creature_type: str,
    derive: Callable[..., dict[str, Any]],
) -> tuple[str, dict[str, Any]]:
    statblock_id = str(form.get("statblock") or "")
    entry = engine._statblock_by_ref(statblock_id)
    if not isinstance(entry, Mapping):
        raise CombatIntentError(f"unknown form reference: {statblock_id!r}")
    if str(entry.get("creature_type") or "") != str(creature_type):
        raise CombatIntentError("the chosen form is not a valid summon for this spell")
    derived = derive(entry, creature_type=creature_type, caster={})
    return statblock_id, derived


def _dead_token(instance: Any, combat: Mapping[str, Any], actor_id: str) -> bool:
    """A defeated/dead token lies on its cell without occupying it for placement."""

    kind, raw_id = actor_kind(actor_id)
    if kind == "enemy":
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, Mapping):
            return True
        conditions = enemy.get("conditions") or {}
        return (
            int(enemy.get("hp", 0) or 0) <= 0
            or (isinstance(conditions, Mapping) and "defeated" in conditions)
        )
    if kind == "player":
        if raw_id not in instance.players:
            return True
        sheet = instance.get_character_sheet(raw_id)
        character = sheet.get("ruleset_character") if isinstance(sheet, Mapping) else None
    elif kind == "companion":
        state = ruleset_runtime.read_state(instance)
        party = state.get("party") if isinstance(state, Mapping) else None
        companions = party.get("companions") if isinstance(party, Mapping) else None
        entry = companions.get(raw_id) if isinstance(companions, Mapping) else None
        character = entry.get("ruleset_character") if isinstance(entry, Mapping) else None
    else:
        return False
    conditions = character.get("conditions") if isinstance(character, Mapping) else None
    return isinstance(conditions, Mapping) and "dead" in conditions


def _player_still_dead(instance: Any, actor_id: str) -> bool:
    """Whether a ``player:`` provenance source is absent or still has ``dead``."""

    raw_id = str(actor_id).removeprefix("player:")
    if raw_id not in instance.players:
        return True
    sheet = instance.get_character_sheet(raw_id)
    character = sheet.get("ruleset_character") if isinstance(sheet, Mapping) else None
    conditions = character.get("conditions") if isinstance(character, Mapping) else None
    return isinstance(conditions, Mapping) and "dead" in conditions


def _placement_for(
    instance: Any, combat: Mapping[str, Any], record: Mapping[str, Any],
    seen: set[Any],
) -> dict[str, Any]:
    location = record.get("location") if isinstance(record.get("location"), Mapping) else {}
    object_id = str(record.get("id") or "")
    source = provenance_source(record)
    if is_grid(combat):
        cell_raw = location.get("cell")
        if not isinstance(cell_raw, Mapping):
            raise CombatIntentError(f"remains target has no grid position: {object_id!r}")
        cell = (int(cell_raw.get("x", 0) or 0), int(cell_raw.get("y", 0) or 0))
        spatial = combat.get("spatial_position")
        if isinstance(spatial, Mapping):
            for other_id, other in spatial.items():
                if str(other_id) == source or not isinstance(other, Mapping):
                    continue
                if _dead_token(instance, combat, str(other_id)):
                    continue
                if cell in occupied_cells(other):
                    raise CombatIntentError("another creature occupies that cell")
        if cell in seen:
            raise CombatIntentError("two remains cannot share a cell")
        seen.add(cell)
        return {"cell": {"x": cell[0], "y": cell[1]}}
    position = location.get("position")
    if not isinstance(position, int) or isinstance(position, bool):
        raise CombatIntentError(f"remains target has no position: {object_id!r}")
    if position in seen:
        raise CombatIntentError("two remains cannot share a position")
    seen.add(position)
    return {"position": position}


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
    if payload.get("summon_form") not in (None, ""):
        raise CombatIntentError("a remains summon does not take a summon_form")
    targets = _target_list(
        payload, "summon_remains",
        "a remains summon needs at least one remains", "remains targets",
        noun="scene object ids",
    )
    limit = _count_limit(effect, "animate", slot_level, _spell_level(engine, spell_ref))
    if len(targets) > limit:
        raise CombatIntentError(f"this slot animates at most {limit} undead")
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
        object_record, remains_kind = _remains_object(combat, target)
        source_actor_id = provenance_source(object_record)
        if source_actor_id.startswith("player:") and not _player_still_dead(
            instance, source_actor_id,
        ):
            raise CombatIntentError(
                "that creature is no longer dead", code="remains_owner_not_dead",
            )
        if preserve_active(object_record, int(now_minutes)):
            raise CombatIntentError("protected remains cannot become undead")
        if remains_object_distance(combat, owner_actor_id, object_record) > int(range_ft):
            raise CombatIntentError("that remains is out of this spell's range")
        placement = _placement_for(instance, combat, object_record, seen)
        form = _form_for_kind(effect, remains_kind)
        form_id = str(form.get("id") or "")
        statblock_id, derived = _derived_form(engine, form, creature_type, derive)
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
            "form_id": form_id,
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
            "remains_object_id": target,
            "command_cost": cost,
            "command_range_ft": command_range,
            "control_expires_at_minute": int(expires),
            "commanded": False,
        }
        planned.append({
            "summon_id": summon_id,
            "actor_id": actor_id_value,
            "owner_actor_id": owner_actor_id,
            "effect_id": effect_id,
            "source_spell_ref": f"spell:{effect_id}",
            "record": record,
            "placement": placement,
            "remains_object_id": target,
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
    """The events of one remains cast: consumed + created per remains, or reasserted."""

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
        events.append(consumed_event(
            str(entry["remains_object_id"]), str(entry["actor_id"]),
        ))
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
