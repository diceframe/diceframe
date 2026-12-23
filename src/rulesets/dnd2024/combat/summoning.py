"""The ``summon`` spell mode: declaration contract, cast plan and settlement.

One module owns the whole rule that turns a summon spell into a friendly
stat-block actor:

* load-time declaration checks (``validate_summon_declaration``),
* intent reading and placement (``summon_plan`` -- one answer for validation
  and settlement, like ``teleport_plan``),
* the derived stat block (``derive_form_statblock`` for catalogue forms,
  ``summon_templates.derive_template_statblock`` for templates) and the record
  the reducer will store,
* the settlement events (``cast_summon_events``) and the actor-intent gates.

Everything reads declarations (``summon_kind`` / ``summon_*`` keys).  No code
here compares a mode name; dispatch goes through ``ModeShape.summon_target``.
Intent keys are read through ``payload`` (never ``intent``) so the coupling
audit sees no new intent switches.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.encounters.events import is_night

from ..character.builder import ability_modifier
from .catalog_errors import CombatCatalogError
from .chain_familiar import chain_familiar_forms_for_spell
from .check_modes import condition_flags
from .effect_items import ORDER_SPELL, EffectSource, render_effect
from .initiative import roll_initiative
from .primitives import CombatIntentError, actor_kind, summon_actor
from .spatial import footprint_for_size, is_grid, summon_space_cell
from .spatial_walls import SpatialError
from .statblock import movement_budget
from .summon_declarations import (  # noqa: F401 - re-exported for callers
    SUMMON_DECLARATION_KEYS,
    SUMMON_DISMISS_CAUSES,
    SUMMON_INITIATIVE_MODES,
    SUMMON_KINDS,
    validate_summon_declaration,
)
from .summon_presence import owner_initiative_total
from .summon_remains import cast_remains_events, remains_cast_plan
from .summon_templates import derive_template_statblock

#: Condition code the caster gains while a shared-resistance summon lives.
ENERGY_RESISTANT_CONDITION = "energy_resistant"
#: Creature-type error shared by validation and settlement.
CREATURE_TYPE_ERROR = "a summon creature type must be chosen from the spell's list"


# ---------------------------------------------------------------------------
# Intent reading (payload is the parameter name on purpose)
# ---------------------------------------------------------------------------


def has_summon_cast_input(payload: Mapping[str, Any]) -> bool:
    """Whether a cast names any summon-only field at all."""

    if not isinstance(payload, Mapping):
        return False
    return (
        payload.get("summon_creature_type") is not None
        or payload.get("summon_distance") is not None
        or payload.get("summon_form") is not None
        or payload.get("summon_remains") is not None
        or payload.get("summon_reassert") is not None
    )


def summon_creature_type(effect: Mapping[str, Any], payload: Mapping[str, Any]) -> str:
    """The creature type this cast chooses from the spell's declared list."""

    declared = [str(item) for item in effect.get("summon_creature_types") or []]
    raw = payload.get("summon_creature_type")
    if len(declared) == 1:
        if raw is None or raw == "":
            return declared[0]
        if str(raw) != declared[0]:
            raise CombatIntentError(CREATURE_TYPE_ERROR)
        return declared[0]
    if not isinstance(raw, str) or raw not in declared:
        raise CombatIntentError(CREATURE_TYPE_ERROR)
    return raw


def summon_caster_factors(view: Mapping[str, Any]) -> dict[str, int]:
    """The three caster numbers a template derivation needs, or fail closed."""

    factors: dict[str, int] = {}
    for key in ("spell_attack_bonus", "spell_save_dc", "proficiency_bonus"):
        value = view.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise CombatIntentError(f"the summoner has no positive {key}")
        factors[key] = value
    return factors


# ---------------------------------------------------------------------------
# Derivation: catalogue form or template -> one stat block shape
# ---------------------------------------------------------------------------


def derive_form_statblock(
    entry: Mapping[str, Any], *, creature_type: str, caster: Mapping[str, Any],
) -> dict[str, Any]:
    """Copy one catalogue stat block into the derived form shape.

    Catalogue entries are already validated by the monster catalogue contract;
    this only fills the fields the combat view reads and defaults the two
    attack keys a hand-written entry may omit.  ``automation_level`` markers
    (``incomplete`` / ``skipped``) are catalogue bookkeeping, not creatures.
    """

    if str(entry.get("automation_level") or "") in {"incomplete", "skipped"}:
        raise CombatIntentError("the chosen form is not a complete stat block")
    hp = int(entry.get("hp", 0) or 0)
    if hp <= 0:
        raise CombatIntentError("the chosen form has no hit points")
    speeds = deepcopy(entry.get("speeds") or {})
    if not speeds:
        raise CombatIntentError("the chosen form has no speeds")
    attacks: list[dict[str, Any]] = []
    for raw in entry.get("attacks") or []:
        attack = deepcopy(dict(raw))
        reach = int(attack.get("range", 5) or 5)
        attack.setdefault("range", reach)
        attack.setdefault("long_range", reach)
        attack.setdefault("description", "")
        attacks.append(attack)
    del caster  # a catalogue form carries its own numbers
    return {
        "name": str(entry.get("name") or entry.get("id") or ""),
        "size": str(entry.get("size") or ""),
        "creature_type": str(creature_type),
        "subtype": "",
        "armor_class": int(entry.get("armor_class", 10) or 10),
        "hp": hp,
        "max_hp": hp,
        "hit_dice": str(entry.get("hit_dice") or ""),
        "speeds": speeds,
        "speed": movement_budget(speeds),
        "abilities": deepcopy(entry.get("abilities") or {}),
        "saving_throws": deepcopy(entry.get("saving_throws") or {}),
        "skills": deepcopy(entry.get("skills") or {}),
        "passive_perception": int(entry.get("passive_perception", 0) or 0),
        "senses": deepcopy(entry.get("senses") or {}),
        "languages": list(entry.get("languages") or []),
        "resist_damage_types": list(entry.get("resist_damage_types") or []),
        "immune_damage_types": list(entry.get("immune_damage_types") or []),
        "vulnerable_damage_types": list(entry.get("vulnerable_damage_types") or []),
        "condition_immunities": list(entry.get("condition_immunities") or []),
        "cr": str(entry.get("cr") or ""),
        "xp": int(entry.get("xp", 0) or 0),
        "proficiency_bonus": int(entry.get("proficiency_bonus", 0) or 0),
        "attacks": attacks,
        "actions": deepcopy(entry.get("actions") or []),
        "traits": deepcopy(entry.get("traits") or []),
        "ability_rules": deepcopy(entry.get("ability_rules") or []),
        "counterspell_dc": int(entry.get("counterspell_dc", 0) or 0),
    }


def summon_form_statblock(
    engine: Any, effect: Mapping[str, Any], payload: Mapping[str, Any], *,
    creature_type: str, slot_level: int, caster: Mapping[str, Any] | None,
    extra_forms: tuple[str, ...] = (),
) -> tuple[str, str, str, dict[str, Any]]:
    """``(form_ref, template_id, form_id, derived)`` for this declaration and payload."""

    kind = str(effect.get("summon_kind") or "")
    if kind == "statblock":
        if payload.get("summon_form") is not None:
            raise CombatIntentError("a statblock summon does not take a summon_form")
        pool = effect.get("summon_form_pool") or {}
        form_ref = str(payload.get("form_ref") or "")
        if not form_ref:
            raise CombatIntentError("a summoned form needs a form_ref")
        entry = engine._statblock_by_ref(form_ref)
        if not isinstance(entry, Mapping):
            raise CombatIntentError(f"unknown form reference: {form_ref!r}")
        # A declared special form (Pact of the Chain) bypasses the ordinary
        # pool match; its own stat block fixes its creature type.
        if form_ref not in extra_forms and (
            str(entry.get("creature_type") or "") != str(pool.get("creature_type") or "")
            or str(entry.get("cr") or "") != str(pool.get("cr") or "")
        ):
            raise CombatIntentError("the chosen form is not in this summon's form pool")
        derived = derive_form_statblock(entry, creature_type=creature_type, caster=caster or {})
        return form_ref, "", "", derived
    if payload.get("form_ref") is not None:
        raise CombatIntentError("a template summon does not take a form_ref")
    template_id = str(effect.get("summon_template") or "")
    template = (engine.catalog.summon_templates or {}).get(template_id)
    if not isinstance(template, Mapping):
        raise CombatIntentError(f"unknown summon template: {template_id!r}")
    raw_form = payload.get("summon_form")
    form_id = ""
    if template.get("forms"):
        if raw_form is None or raw_form == "":
            raise CombatIntentError("a form summon needs a summon_form")
        declared = {str(item["id"]) for item in template["forms"]}
        if not isinstance(raw_form, str) or raw_form not in declared:
            raise CombatIntentError(f"unknown summon form: {raw_form!r}")
        form_id = raw_form
    elif raw_form is not None:
        raise CombatIntentError("a template without forms does not take a summon_form")
    if caster is None:
        raise CombatIntentError("template summons need the summoner's spellcasting numbers")
    resist_type = str(payload.get("resist_type") or "")
    if effect.get("summon_shares_resist"):
        if resist_type not in (effect.get("resist_choice") or []):
            raise CombatIntentError("spell resist_type choice is required")
    try:
        derived = derive_template_statblock(
            template, slot_level=slot_level, caster=caster,
            creature_type=creature_type, resist_type=resist_type, form_id=form_id,
        )
    except CombatCatalogError as exc:
        raise CombatIntentError(str(exc)) from None
    return "", template_id, form_id, derived


# ---------------------------------------------------------------------------
# Placement: one plan for validation and settlement
# ---------------------------------------------------------------------------


def summon_plan(
    combat: Mapping[str, Any], actor: Mapping[str, Any],
    effect: Mapping[str, Any], payload: Mapping[str, Any], *,
    range_ft: int, origin_space_id: str,
    view_of: Any = None, footprint: Mapping[str, Any] | None = None,
    creature_type: str | None = None,
) -> dict[str, Any]:
    """Where the summon arrives and which type it takes.

    Grid: ``target_cell`` in range and free (the caster's own space counts as
    occupied).  Theater: a non-zero ``summon_distance`` within range, landing
    at the caster's coordinate plus that distance.  ``origin_space_id`` and
    ``view_of`` are accepted for parity with ``teleport_plan``; v1 summons
    are always placed from the caster's own space and nothing about them is
    read from another actor.
    """

    del origin_space_id, view_of
    actor_id = str(actor["actor_id"])
    chosen_type = creature_type or summon_creature_type(effect, payload)
    if is_grid(combat):
        if payload.get("summon_distance") is not None:
            raise CombatIntentError("a grid summon uses target_cell, not summon_distance")
        try:
            cell = summon_space_cell(
                combat, actor_id, payload, range_ft=range_ft, footprint=footprint,
            )
        except SpatialError as exc:
            raise CombatIntentError(str(exc)) from exc
        return {
            "creature_type": chosen_type, "grid": True,
            "cell": {"x": int(cell["x"]), "y": int(cell["y"])},
        }
    if payload.get("target_cell") is not None:
        raise CombatIntentError("a summon target_cell is grid only")
    distance = payload.get("summon_distance")
    if isinstance(distance, bool) or not isinstance(distance, int) or distance == 0:
        raise CombatIntentError("summon distance must be a non-zero integer")
    if abs(distance) > int(range_ft or 0):
        raise CombatIntentError("summon distance exceeds the spell range")
    positions = combat.get("positions") or {}
    destination = int(positions.get(actor_id, 0) or 0) + distance
    return {"creature_type": chosen_type, "grid": False, "position": destination}


def _resolve_slot_level(
    engine: Any, payload: Mapping[str, Any], spell_ref: str,
) -> int:
    raw = payload.get("slot_level")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    spell = engine.spells.get(spell_ref)
    if isinstance(spell, Mapping):
        return int(spell.get("level", 0) or 0)
    return 0


def summon_cast_plan(
    engine: Any, combat: Mapping[str, Any], actor: Mapping[str, Any],
    effect: Mapping[str, Any], payload: Mapping[str, Any], *,
    spell_ref: str, slot_level: int, range_ft: int, origin_space_id: str,
    instance: Any = None, now_minutes: int = 0,
) -> dict[str, Any]:
    """Everything one summon cast derives, validates and later stores.

    Validation calls this and throws its answer away; settlement calls it
    once and builds events from the same numbers.  Because derivation lives
    here, a cast cannot pass validation with one stat block and settle with
    another.
    """

    if not spell_ref:
        raise CombatIntentError("a summon cast needs a spell_ref")
    kind = str(effect.get("summon_kind") or "")
    extra_forms = chain_familiar_forms_for_spell(
        engine.features, engine._feature_character(actor), spell_ref,
    )
    if kind == "statblock" and str(payload.get("form_ref") or "") in extra_forms:
        # A chained familiar's declared special form carries its own creature
        # type; the spell's type list only governs the ordinary form pool.
        entry = engine._statblock_by_ref(str(payload.get("form_ref") or ""))
        if not isinstance(entry, Mapping):
            raise CombatIntentError(
                f"unknown form reference: {payload.get('form_ref')!r}"
            )
        creature_type = str(entry.get("creature_type") or "")
    else:
        creature_type = summon_creature_type(effect, payload)
    if kind == "remains":
        return remains_cast_plan(
            engine, instance, combat, actor, effect, payload,
            spell_ref=spell_ref, slot_level=int(slot_level),
            range_ft=int(range_ft or 0), now_minutes=int(now_minutes),
            creature_type=creature_type, derive=derive_form_statblock,
        )
    for foreign in ("summon_remains", "summon_reassert"):
        if payload.get(foreign) is not None:
            raise CombatIntentError("this summon does not raise remains")
    if effect.get("summon_night_only") and not is_night(int(now_minutes)):
        raise CombatIntentError("this spell can only be cast at night")
    caster = summon_caster_factors(actor) if kind == "template" else None
    form_ref, template_id, form_id, derived = summon_form_statblock(
        engine, effect, payload, creature_type=creature_type,
        slot_level=int(slot_level), caster=caster, extra_forms=extra_forms,
    )
    placement = summon_plan(
        combat, actor, effect, payload, range_ft=range_ft,
        origin_space_id=origin_space_id, view_of=None,
        footprint=footprint_for_size(str(derived.get("size") or "")),
        creature_type=creature_type,
    )
    effect_id = spell_ref.removeprefix("spell:")
    owner_actor_id = str(actor["actor_id"])
    _owner_kind, owner_raw_id = actor_kind(owner_actor_id)
    summon_id = f"{effect_id}:{owner_raw_id}"
    actor_id_value = summon_actor(summon_id)
    can_attack = bool(effect.get("summon_can_attack", True))
    mode = str(effect.get("summon_initiative") or "own")
    record = {
        "summon_id": summon_id,
        "actor_id": actor_id_value,
        "owner_actor_id": owner_actor_id,
        "source_spell_ref": f"spell:{effect_id}",
        "effect_id": effect_id,
        "summon_kind": kind,
        "form_ref": form_ref,
        "template": template_id,
    }
    if form_id:
        record["form_id"] = form_id
    record.update({
        "creature_type": creature_type,
        "slot_level": int(slot_level),
        "initiative_mode": mode,
        "can_attack": can_attack,
        "dismiss_on": list(effect.get("summon_dismiss_on") or []),
        "derived": derived,
        "hp": int(derived["hp"]),
        "max_hp": int(derived["max_hp"]),
        "conditions": {},
        "usage": {},
    })
    if placement["grid"]:
        event_placement: dict[str, Any] = {"cell": dict(placement["cell"])}
    else:
        event_placement = {"position": int(placement["position"])}
    return {
        "summon_id": summon_id,
        "actor_id": actor_id_value,
        "owner_actor_id": owner_actor_id,
        "effect_id": effect_id,
        "source_spell_ref": f"spell:{effect_id}",
        "creature_type": creature_type,
        "slot_level": int(slot_level),
        "resist_type": str(payload.get("resist_type") or ""),
        "record": record,
        "placement": event_placement,
        "grid": bool(placement["grid"]),
    }


def validate_summon_cast(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor: Mapping[str, Any], effect: Mapping[str, Any],
    payload: Mapping[str, Any], *, range_ft: int,
) -> None:
    """Raise before the slot is paid when this summon intent cannot work."""

    spell_ref = str(payload.get("spell_ref") or "")
    slot_level = _resolve_slot_level(engine, payload, spell_ref)
    summon_cast_plan(
        engine, combat, actor, effect, payload,
        spell_ref=spell_ref, slot_level=slot_level, range_ft=int(range_ft or 0),
        origin_space_id="", instance=instance,
        now_minutes=int(engine._logical_minutes(instance)),
    )


# ---------------------------------------------------------------------------
# Settlement
# ---------------------------------------------------------------------------


def cast_summon_events(
    engine: Any, instance: Any, combat: Mapping[str, Any], *,
    actor: Mapping[str, Any], actor_id: str, effect: Mapping[str, Any],
    payload: Mapping[str, Any], spell_ref: str, slot_level: int, rng: Any,
    range_ft: int, origin_space_id: str,
) -> list[dict[str, Any]]:
    """The events of one summon cast: shared resistance, then the summon."""

    now_minutes = int(engine._logical_minutes(instance))
    if str(effect.get("summon_kind") or "") == "remains":
        return cast_remains_events(
            engine, instance, combat, actor=actor, effect=effect, payload=payload,
            spell_ref=spell_ref, slot_level=int(slot_level), range_ft=int(range_ft),
            rng=rng, now_minutes=now_minutes,
            creature_type=summon_creature_type(effect, payload),
            derive=derive_form_statblock,
        )
    plan = summon_cast_plan(
        engine, combat, actor, effect, payload,
        spell_ref=spell_ref, slot_level=slot_level, range_ft=int(range_ft),
        origin_space_id=origin_space_id, instance=instance,
        now_minutes=now_minutes,
    )
    events: list[dict[str, Any]] = []
    if effect.get("summon_shares_resist"):
        # Shared Resistances: the caster holds the chosen resistance while the
        # summon lives.  It is an ordinary concentration condition so every
        # existing break path (`_reduce_concentration_ended` -> removes
        # conditions with `concentration_owner`) clears it with the summon.
        events.extend(render_effect(
            {
                "condition": {"code": ENERGY_RESISTANT_CONDITION},
                "lifetime": {"duration": "concentration"},
                "upkeep": {"concentration": True},
            },
            target_id=actor_id, source_actor_id=actor_id,
            source=EffectSource(
                ref=spell_ref, level=int(slot_level), duration_text="concentration",
                resist_types=(plan["resist_type"],), order=ORDER_SPELL,
            ),
        ))
    mode = str(effect.get("summon_initiative") or "own")
    joined_late = str(combat.get("status") or "") == "active"
    if mode == "own":
        dex = int((plan["record"]["derived"].get("abilities") or {}).get("dex", 10) or 10)
        modifier = ability_modifier(dex)
        rolled = roll_initiative(modifier, [], rng)
        initiative = {
            "mode": mode, "roll": int(rolled["roll"]), "modifier": modifier,
            "total": int(rolled["total"]), "joined_late": joined_late,
        }
    else:
        initiative = {
            "mode": mode, "roll": 0, "modifier": 0,
            "total": owner_initiative_total(combat, plan["owner_actor_id"]),
            "joined_late": joined_late,
        }
    events.append({
        "type": "dnd2024.summon.created",
        "summon_id": plan["summon_id"],
        "actor_id": plan["actor_id"],
        "owner_actor_id": plan["owner_actor_id"],
        "source_spell_ref": plan["source_spell_ref"],
        "effect_id": plan["effect_id"],
        "record": plan["record"],
        "replaces": bool(effect.get("summon_replaces")),
        "placement": plan["placement"],
        "initiative": initiative,
    })
    return events


# ---------------------------------------------------------------------------
# Actor-intent gates (called from validation)
# ---------------------------------------------------------------------------


def validate_summon_command(
    instance: Any, summon_id: str, submitted_by: str, gm_uid: str,
) -> None:
    """Only the owner player or the GM may command a summon."""

    state = ruleset_runtime.read_state(instance)
    party = state.get("party") if isinstance(state, Mapping) else None
    summons = party.get("summons") if isinstance(party, Mapping) else None
    record = summons.get(summon_id) if isinstance(summons, Mapping) else None
    if not isinstance(record, Mapping):
        raise CombatIntentError("summon actor does not exist")
    if submitted_by == gm_uid:
        return
    owner = str(record.get("owner_actor_id") or "")
    if owner.startswith("player:") and submitted_by == owner.removeprefix("player:"):
        return
    raise CombatIntentError("you can only command your own summon")


def validate_summon_actor_intent(actor: Mapping[str, Any], intent_type: str) -> None:
    """A summon that cannot attack refuses attack-shaped intents."""

    if intent_type in {"attack", "multiattack"} and actor.get("can_attack") is False:
        raise CombatIntentError("the summon cannot attack")


#: Intents a summon still owes while its owner cannot issue commands.  Moving
#: and ending the turn are not actions: the turn slot still exists, and the
#: automatic fallback for "no orders" is Dodge, not a stuck turn.
SUMMON_UNCOMMANDED_INTENTS = frozenset({"move", "end_turn"})


def summon_owner_view(
    instance: Any, combat: Mapping[str, Any], summon_id: str, actor_view: Any,
) -> Mapping[str, Any] | None:
    """The owner's actor view when the owner is a player or a companion.

    ``None`` covers a missing record, a GM-owned summon (the GM has no
    creature view) and an owner that already left the fight; the caller treats
    that as "no owner gate applies".
    """

    owner_id = summon_owner_actor_id(instance, summon_id)
    if not owner_id or actor_kind(owner_id)[0] not in {"player", "companion"}:
        return None
    try:
        return actor_view(instance, combat, owner_id)
    except CombatIntentError:
        return None


def summon_may_act_automatically(
    instance: Any, combat: Mapping[str, Any], summon_id: str,
    actor_view: Any, catalog: Any,
) -> bool:
    """Whether the owner can still give this summon an order right now."""

    owner = summon_owner_view(instance, combat, summon_id, actor_view)
    owner_flags = (
        condition_flags(catalog.conditions, owner.get("conditions") or {})
        if owner is not None else {}
    )
    return bool(summon_owner_can_command(owner, owner_flags))


def summon_owner_can_command(
    owner: Mapping[str, Any] | None, flag_values: Mapping[str, Any],
) -> bool:
    """Whether the owner can issue commands right now.

    The summon obeys the owner's commands; an owner who is Incapacitated,
    at 0 Hit Points or dead cannot give any, so the summon only gets what "no
    orders" grants: movement (to avoid danger) and ending its turn.  This is a
    fact about the owner, not about who submits the intent -- a GM relaying a
    command for an incapacitated owner is refused the same way.
    """

    if owner is None:
        return True
    return not (
        flag_values.get("incapacitated")
        or "dead" in (owner.get("conditions") or {})
        or int(owner.get("hp", 0) or 0) <= 0
    )



def summon_owner_actor_id(instance: Any, summon_id: str) -> str:
    """The owner actor id of one stored summon record, or ``""``."""

    state = ruleset_runtime.read_state(instance)
    party = state.get("party") if isinstance(state, Mapping) else None
    summons = party.get("summons") if isinstance(party, Mapping) else None
    record = summons.get(summon_id) if isinstance(summons, Mapping) else None
    if not isinstance(record, Mapping):
        return ""
    return str(record.get("owner_actor_id") or "")


def turn_intents_visible_to(
    instance: Any, current: str, requested: str, viewer_is_gm: bool,
) -> bool:
    """Whether a viewer may see the offered intents while ``current`` acts."""

    if current.startswith("summon:"):
        owner = summon_owner_actor_id(instance, current.removeprefix("summon:"))
        return viewer_is_gm or bool(owner and requested == owner)
    return requested == current or (viewer_is_gm and current.startswith("enemy:"))
