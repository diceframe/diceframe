"""S0-SUMMON S2: template forms, ranged attacks, riders, condition save actions.

The slice lifts summon templates from one fixed stat block to a template that
declares selectable forms (``giant_insect``: centipede / spider / wasp) and
adds the four primitives a real combat summon still lacked: ranged attacks,
attack riders that apply a condition, a condition-only save action (bonus
action, no damage), and per-form pruning of speeds / attacks / actions.

These tests pin the declaration contract, the derivation per form and slot,
the cast-time form choice (``summon_form``), the record/view shape, the
behaviour of Web Bolt / Venomous Spew / Multiattack, and the existing
condition-expiry sweep now covering summons.  Assertions target events,
stored records and actor views — never only ``resolved["ok"]``.
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
    _check_mode_shape,
)
from src.rulesets.dnd2024.combat.check_modes import effective_speed
from src.rulesets.dnd2024.combat.effect_items import normalize_spell_effect
from src.rulesets.dnd2024.combat.primitives import weapon_attack_is_ranged
from src.rulesets.dnd2024.combat.spell_shapes import Resolution, Side, shape_of
from src.rulesets.dnd2024.combat.summon_templates import (
    derive_template_statblock,
    template_needs_resist_type,
    validate_template,
    validate_template_catalog,
)
from src.rulesets.dnd2024.combat.summoning import validate_summon_declaration
from src.rulesets.dnd2024.combat.validation_multiattack import (
    validate_multiattack_action,
    validate_save_action,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
)

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
SUMMON_ID = "giant_insect:gm"
SUMMON = f"summon:{SUMMON_ID}"
WIZARD_FACTORS = {"spell_attack_bonus": 7, "spell_save_dc": 15, "proficiency_bonus": 4}
PALADIN_FACTORS = {"spell_attack_bonus": 3, "spell_save_dc": 11, "proficiency_bonus": 3}

WIZARD_CANTRIPS = [
    "spell:light", "spell:mage_hand", "spell:ray_of_frost", "spell:fire_bolt",
]
WIZARD_BOOK = [
    "spell:detect_magic", "spell:mage_armor", "spell:magic_missile",
    "spell:shield", "spell:thunderwave", "spell:find_familiar",
    "spell:false_life", "spell:charm_person",
    "spell:misty_step", "spell:hold_person",
    "spell:invisibility", "spell:blur",
    "spell:fireball", "spell:fly",
    "spell:slow", "spell:counterspell",
    "spell:dimension_door", "spell:polymorph",
    "spell:blight", "spell:greater_invisibility",
    "spell:summon_dragon", "spell:hold_monster",
]
WIZARD_PREPARED_BY_LEVEL = {
    1: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield"],
    2: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield",
        "spell:thunderwave"],
    3: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield",
        "spell:thunderwave", "spell:find_familiar"],
    4: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield",
        "spell:thunderwave", "spell:find_familiar", "spell:misty_step"],
    5: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield",
        "spell:thunderwave", "spell:find_familiar", "spell:misty_step",
        "spell:hold_person", "spell:invisibility"],
    6: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield",
        "spell:thunderwave", "spell:find_familiar", "spell:misty_step",
        "spell:hold_person", "spell:invisibility", "spell:fireball"],
    7: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield",
        "spell:thunderwave", "spell:find_familiar", "spell:misty_step",
        "spell:hold_person", "spell:invisibility", "spell:fireball",
        "spell:dimension_door"],
    8: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield",
        "spell:thunderwave", "spell:find_familiar", "spell:misty_step",
        "spell:hold_person", "spell:invisibility", "spell:fireball",
        "spell:dimension_door", "spell:polymorph"],
    9: ["spell:detect_magic", "spell:mage_armor", "spell:magic_missile", "spell:shield",
        "spell:thunderwave", "spell:find_familiar", "spell:misty_step",
        "spell:hold_person", "spell:invisibility", "spell:fireball",
        "spell:dimension_door", "spell:polymorph", "spell:summon_dragon",
        "spell:blight"],
}
PALADIN_BY_LEVEL = {
    1: ["spell:heroism", "spell:cure_wounds"],
    2: ["spell:heroism", "spell:cure_wounds", "spell:bless"],
    3: ["spell:heroism", "spell:cure_wounds", "spell:bless", "spell:shield_of_faith"],
    4: ["spell:heroism", "spell:cure_wounds", "spell:bless", "spell:shield_of_faith",
        "spell:command"],
    5: ["spell:heroism", "spell:cure_wounds", "spell:bless", "spell:shield_of_faith",
        "spell:command", "spell:find_steed"],
}


# --- character sheets -------------------------------------------------------


def _wizard_choices(runtime: Dnd2024Runtime, level: int) -> dict:
    req = Dnd2024SpellSelection(runtime.load_bundle("en")).requirements(
        "class:wizard", level,
    )
    return {
        "cantrip_refs": WIZARD_CANTRIPS[: req["cantrip_count"]],
        "prepared_spell_refs": WIZARD_PREPARED_BY_LEVEL[level],
        "spellbook_refs": WIZARD_BOOK[: req["spellbook_minimum"]],
    }


def _paladin_choices(runtime: Dnd2024Runtime, level: int) -> dict:
    return {
        "cantrip_refs": [],
        "spellbook_refs": [],
        "prepared_spell_refs": PALADIN_BY_LEVEL[level],
    }


def _advance(runtime: Dnd2024Runtime, sheet: dict, target: int, chooser) -> dict:
    while int(sheet["ruleset_character"]["build"]["level"]) < target:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = runtime.preview_advancement(None, sheet, {})
        choices = advancement_choices(preview)
        if any(r["id"] == "class_spell_choices" for r in preview.get("requirements") or []):
            choices["class_spell_choices"] = chooser(runtime, next_level)
        preview = runtime.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, choices)
    return sheet


@lru_cache(maxsize=None)
def _wizard_sheet(level: int = 9) -> dict:
    draft = monk_draft(RUNTIME)
    draft.update(
        class_ref="class:wizard",
        class_skill_refs=["skill:arcana", "skill:history"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:wizard_a",
        base_abilities={"str": 8, "dex": 12, "con": 13, "int": 15, "wis": 14, "cha": 10},
        class_spell_choices=_wizard_choices(RUNTIME, 1),
    )
    sheet = RUNTIME.finalize_character(None, draft)
    sheet = _advance(RUNTIME, sheet, level, _wizard_choices)
    # Fixture-only: ``giant_insect`` is a druid spell; the wizard sheet lists
    # it so the generic cast path can be exercised without a second class.
    canonical = sheet["ruleset_character"]["spellcasting"]["class"]
    canonical["prepared_spell_refs"] = [
        *canonical["prepared_spell_refs"], "spell:giant_insect",
    ]
    canonical["spellbook_refs"] = [*canonical["spellbook_refs"], "spell:giant_insect"]
    return sheet


@lru_cache(maxsize=None)
def _paladin_sheet(level: int = 5) -> dict:
    draft = monk_draft(RUNTIME)
    draft.update(
        class_ref="class:paladin",
        class_skill_refs=["skill:athletics", "skill:intimidation"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:paladin_a",
        class_spell_choices=_paladin_choices(RUNTIME, 1),
    )
    sheet = RUNTIME.finalize_character(None, draft)
    return _advance(RUNTIME, sheet, level, _paladin_choices)


# --- shared helpers ---------------------------------------------------------


def _instance(sheet: dict, *, bundle=None):
    instance = GameInstance(
        game_key=("test", "dnd2024-summons-v2", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Hero", "character_sheet": deepcopy(sheet),
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    engine = Dnd2024CombatEngine(bundle or BUNDLE, EncounterAccess.sandbox())
    return engine, instance


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _version(instance) -> int:
    return int(_state(instance).get("version", 0) or 0)


def _combat(instance) -> dict:
    return _state(instance)["combat"]


def _canonical(instance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _summons(instance) -> dict:
    party = _state(instance).get("party") or {}
    return party.get("summons") or {}


def _view(engine, instance, actor_id: str) -> dict:
    return engine._actor_view(instance, _combat(instance), actor_id)


def _current_actor(instance) -> str:
    combat = _combat(instance)
    slots = combat.get("turn_slots") or []
    index = int(combat.get("turn_index", 0) or 0)
    if 0 <= index < len(slots):
        return str(slots[index].get("actor_id") or "")
    return str((combat.get("initiative") or [""])[index])


def _fresh_turn(engine, instance, actor_id: str = PLAYER, *, refill_slot=None) -> None:
    combat = _combat(instance)
    slots = combat.get("turn_slots") or []
    indexes = [
        i for i, slot in enumerate(slots)
        if str(slot.get("actor_id") or "") == actor_id
    ]
    combat["turn_index"] = indexes[0] if indexes else combat["initiative"].index(actor_id)
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, actor_id),
    )
    if refill_slot is not None:
        kind, raw_id = actor_id.split(":", 1)
        assert kind == "player"
        slots_current = _canonical(instance, raw_id)["spellcasting"]["class"].setdefault(
            "slots_current", {},
        )
        slots_current[str(refill_slot)] = 1


def _start(engine, instance, *, enemies=None, rolls=(3, 20, 2, 15)) -> list[dict]:
    payload = {
        "intent_id": f"start-{_version(instance)}",
        "type": "combat.start",
        "expected_version": _version(instance),
        "submitted_by": "gm",
        "enemies": enemies if enemies is not None else [goblin(position=30, hp=100)],
        "player_positions": {"gm": 5},
    }
    resolved = engine.resolve_intent(instance, payload, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _wizard_combat(*, enemies=None, rolls=(3, 20, 2, 15)) -> tuple:
    engine, instance = _instance(_wizard_sheet(9))
    _start(engine, instance, enemies=enemies, rolls=rolls)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _paladin_combat(*, enemies=None) -> tuple:
    engine, instance = _instance(_paladin_sheet(5))
    _start(engine, instance, enemies=enemies)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _intent(instance, kind: str, **extra) -> dict:
    version = _version(instance)
    return {
        "intent_id": f"{kind}:{version}", "type": kind,
        "expected_version": version, "submitted_by": "gm", **extra,
    }


def _resolve_ok(engine, instance, intent: dict, rolls=()) -> list[dict]:
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _resolve_error(engine, instance, intent: dict, rolls=()) -> str:
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _cast_intent(
    engine, instance, *, spell: str, slot: int, targets=None, rolls=(),
    actor: str = PLAYER, submitted_by: str | None = None, **payload,
) -> dict:
    version = _version(instance)
    if submitted_by is None:
        submitted_by = "gm" if actor == PLAYER else actor.split(":", 1)[1]
    intent = {
        "intent_id": f"cast-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": submitted_by,
        "actor_id": actor, "spell_ref": spell, "slot_level": slot,
        "target_ids": list(targets if targets is not None else [actor]),
    }
    intent.update(payload)
    return engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))


def _cast_ok(engine, instance, *, rolls=(), **kwargs) -> dict:
    resolved = _cast_intent(engine, instance, rolls=rolls, **kwargs)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _cast_error(engine, instance, *, rolls=(), **kwargs) -> str:
    resolved = _cast_intent(engine, instance, rolls=rolls, **kwargs)
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _end_turn(engine, instance, actor_id: str | None = None) -> list[dict]:
    actor = actor_id or _current_actor(instance)
    submitter = actor.split(":", 1)[1] if actor.startswith("player:") else "gm"
    return _resolve_ok(
        engine, instance,
        _intent(instance, "end_turn", actor_id=actor, submitted_by=submitter), [1],
    )


def _goto_turn(engine, instance, actor_id: str) -> None:
    for _ in range(12):
        if _current_actor(instance) == actor_id:
            return
        _end_turn(engine, instance)
    raise AssertionError(f"{actor_id} never got a turn")


def _inject(engine, instance, events: list[dict]) -> None:
    version = _version(instance)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": f"batch_inject_{version}", "intent_id": intent["intent_id"],
        "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:summons-v2",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True


def _events(resolved: dict) -> list[dict]:
    return resolved["event_batch"]["events"]


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event["type"] == kind]


def _hp_events(events: list[dict], target: str) -> list[dict]:
    return [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("target_id") == target
    ]


# --- fixtures ---------------------------------------------------------------


def _shipped_effects() -> dict:
    return BUNDLE.get("combat_catalog", "srd_combat_core")["spell_effects"]


@lru_cache(maxsize=None)
def _catalog() -> Dnd2024CombatCatalog:
    return Dnd2024CombatCatalog.from_bundle(BUNDLE)


def _template(template_id: str) -> dict:
    return deepcopy(_catalog().summon_templates[template_id])


def _giant_derived(form: str, slot: int = 4) -> dict:
    return derive_template_statblock(
        _template("giant_insect"), slot_level=slot, caster=WIZARD_FACTORS,
        creature_type="beast", form_id=form,
    )


def _template_error(mutator, *, template_id: str = "giant_insect") -> str:
    entry = _template(template_id)
    mutator(entry)
    with pytest.raises(CombatCatalogError) as excinfo:
        validate_template(entry, f"summon template {template_id}")
    return str(excinfo.value)


def _giant_block(form: str, *, slot: int = 4) -> dict:
    bonus = 7
    jab_dice = f"1d6+{slot + 3}"
    web_dice = f"1d10+{slot + 3}"
    multi_count = slot // 2
    speeds = {"walk": 40, "climb": 40}
    if form == "wasp":
        speeds["fly"] = 40
    attacks = [{
        "id": "poison_jab", "name": "Poison Jab",
        "description": (
            f"Melee Attack Roll: +{bonus}, reach 10 ft. "
            f"{jab_dice} piercing damage. 1d4 poison damage."
        ),
        "attack_bonus": bonus,
        "damage": [
            {"dice": jab_dice, "type": "piercing"},
            {"dice": "1d4", "type": "poison"},
        ],
        "range": 10, "long_range": 10,
    }]
    if form == "spider":
        attacks.append({
            "id": "web_bolt", "name": "Web Bolt",
            "description": (
                f"Ranged Attack Roll: +{bonus}, range 60 ft. "
                f"{web_dice} bludgeoning damage."
            ),
            "attack_bonus": bonus,
            "damage": [{"dice": web_dice, "type": "bludgeoning"}],
            "range": 60, "long_range": 60,
            "riders": [{
                "kind": "condition", "condition": "web_bolt_slowed",
                "duration": "attacker_next_turn_start",
            }],
        })
    actions = [{
        "id": "multiattack", "name": "Multiattack", "kind": "multiattack",
        "combo": [{"attack_id": "poison_jab", "count": multi_count}],
        "description": f"Makes {multi_count} Poison Jab.",
    }]
    if form == "centipede":
        actions.append({
            "id": "venomous_spew", "name": "Venomous Spew", "kind": "save_action",
            "ability": "con", "dc": 15,
            "on_fail": [{
                "condition": "poisoned", "duration": "attacker_next_turn_start",
            }],
            "cost": "bonus_action", "range_ft": 10, "requires_sight": True,
            "description": (
                "CON Saving Throw: DC 15, one creature within 10 ft. "
                "Failure: The target has the Poisoned condition "
                "until the start of the attacker's next turn."
            ),
        })
    return {
        "name": {
            "centipede": "Giant Centipede",
            "spider": "Giant Spider",
            "wasp": "Giant Wasp",
        }[form],
        "size": "large",
        "creature_type": "beast",
        "subtype": "",
        "armor_class": 11 + slot,
        "hp": 30 + 10 * (slot - 4),
        "max_hp": 30 + 10 * (slot - 4),
        "hit_dice": f"{slot}d10",
        "speeds": speeds,
        "speed": 40,
        "abilities": {"str": 17, "dex": 13, "con": 15, "int": 4, "wis": 14, "cha": 3},
        "saving_throws": {},
        "skills": {},
        "passive_perception": 12,
        "senses": {"passive_perception": 12, "darkvision": 60},
        "languages": [],
        "resist_damage_types": [],
        "immune_damage_types": [],
        "vulnerable_damage_types": [],
        "condition_immunities": [],
        "cr": "",
        "xp": 0,
        "proficiency_bonus": 4,
        "attacks": attacks,
        "actions": actions,
        "traits": [],
        "ability_rules": [],
        "counterspell_dc": 0,
    }


def _giant_record(form: str, *, slot: int = 4) -> dict:
    hp = 30 + 10 * (slot - 4)
    return {
        "summon_id": SUMMON_ID,
        "actor_id": SUMMON,
        "owner_actor_id": PLAYER,
        "source_spell_ref": "spell:giant_insect",
        "effect_id": "giant_insect",
        "summon_kind": "template",
        "form_ref": "",
        "template": "giant_insect",
        "form_id": form,
        "creature_type": "beast",
        "slot_level": slot,
        "initiative_mode": "linked_after",
        "can_attack": True,
        "dismiss_on": ["zero_hp", "spell_end"],
        "derived": _giant_block(form, slot=slot),
        "hp": hp,
        "max_hp": hp,
        "conditions": {},
        "usage": {},
    }


def _cast_giant(engine, instance, form: str, *, slot: int = 4, distance: int = 5) -> dict:
    _fresh_turn(engine, instance, PLAYER, refill_slot=slot)
    return _cast_ok(
        engine, instance, spell="spell:giant_insect", slot=slot,
        summon_form=form, summon_distance=distance,
    )


def _centipede_combat(*, distance: int = 15, enemies=None, rolls=(3, 20, 2, 15)) -> tuple:
    engine, instance = _wizard_combat(enemies=enemies, rolls=rolls)
    _cast_giant(engine, instance, "centipede", distance=distance)
    _goto_turn(engine, instance, SUMMON)
    return engine, instance


def _spider_combat(*, distance: int = 5, enemies=None, rolls=(3, 20, 2, 15)) -> tuple:
    engine, instance = _wizard_combat(enemies=enemies, rolls=rolls)
    _cast_giant(engine, instance, "spider", distance=distance)
    _goto_turn(engine, instance, SUMMON)
    return engine, instance


# ============================================================================
# A. Declaration, catalogue load and template validation
# ============================================================================


def test_a1_giant_insect_declaration_and_normalization() -> None:
    effect = _shipped_effects()["giant_insect"]
    assert effect == {
        "mode": "summon",
        "summon_kind": "template",
        "summon_template": "giant_insect",
        "summon_creature_types": ["beast"],
        "summon_initiative": "linked_after",
        "summon_dismiss_on": ["zero_hp", "spell_end"],
        "summon_replaces": True,
        "range_kind": "feet",
        "range": 60,
        "target_count": 1,
        "target_scope": "self",
        "concentration": True,
        "condition_duration": "concentration",
    }
    validate_summon_declaration(effect, "giant_insect", _catalog().summon_templates)
    _check_mode_shape(effect, "giant_insect")
    shape = shape_of(effect)
    assert shape.resolution is Resolution.AUTOMATIC
    assert shape.side is Side.ALLY
    assert shape.summon_target is True
    procedure, items = normalize_spell_effect(effect)
    assert procedure["procedure"]["mode"] == "summon"
    assert procedure["targeting"] == {
        "range_kind": "feet", "range": 60, "target_count": 1,
    }
    assert items == [{
        "summon": {"kind": "template"},
        "lifetime": {"duration": "concentration"},
        "upkeep": {"concentration": True},
        "scope": "self",
    }]
    assert template_needs_resist_type(_template("giant_insect")) is False


def test_a2_catalog_loads_giant_insect_template_and_web_bolt_slowed() -> None:
    catalog = _catalog()
    assert sorted(catalog.summon_templates) == [
        "draconic_spirit", "giant_insect", "otherworldly_steed",
    ]
    giant = catalog.summon_templates["giant_insect"]
    assert giant["forms"] == [
        {"id": "centipede", "name": "Giant Centipede"},
        {"id": "spider", "name": "Giant Spider"},
        {"id": "wasp", "name": "Giant Wasp"},
    ]
    assert validate_template_catalog(BUNDLE)["giant_insect"] == giant
    assert catalog.effects["web_bolt_slowed"] == {
        "kind": "effect", "source_ref": "spell:giant_insect", "speed_zero": True,
    }
    assert catalog.conditions["web_bolt_slowed"]["speed_zero"] is True
    raw = BUNDLE.get("combat_catalog", "srd_combat_core")
    assert raw["spell_effects"]["giant_insect"]["summon_template"] == "giant_insect"
    assert raw["condition_effects"]["web_bolt_slowed"] == catalog.effects["web_bolt_slowed"]


def test_a3_template_rejects_bad_forms_and_tags() -> None:
    assert _template_error(lambda entry: entry.__setitem__("forms", "x")) == (
        "summon template giant_insect forms must list 2 to 6 choices"
    )
    assert _template_error(
        lambda entry: entry.__setitem__("forms", [{"id": "solo", "name": "Solo"}]),
    ) == "summon template giant_insect forms must list 2 to 6 choices"
    assert _template_error(
        lambda entry: entry.__setitem__(
            "forms",
            [{"id": f"f{i}", "name": f"Form {i}"} for i in range(7)],
        ),
    ) == "summon template giant_insect forms must list 2 to 6 choices"
    assert _template_error(
        lambda entry: entry["forms"].__setitem__(0, {"id": "centipede"}),
    ) == "summon template giant_insect form fields are invalid"
    assert _template_error(
        lambda entry: entry["forms"][0].__setitem__("name", ""),
    ) == (
        "summon template giant_insect form centipede name must be a non-empty string"
    )
    assert _template_error(
        lambda entry: entry["forms"][0].__setitem__("id", "Bad Id"),
    ) == "summon template giant_insect form id is invalid"
    assert _template_error(
        lambda entry: entry["forms"][0].__setitem__("id", "centipede_ref"),
    ) == "summon template giant_insect form id is invalid"
    assert _template_error(
        lambda entry: entry["forms"][1].__setitem__("id", "centipede"),
    ) == "summon template giant_insect form id is duplicated: centipede"
    # A template without forms may not carry a forms tag anywhere.
    assert _template_error(
        lambda entry: entry["attacks"][0].__setitem__("forms", ["wasp"]),
        template_id="otherworldly_steed",
    ) == (
        "summon template otherworldly_steed otherworldly_slam forms tag needs a "
        "template forms list"
    )
    assert _template_error(
        lambda entry: entry["attacks"][0].__setitem__("forms", "spider"),
    ) == "summon template giant_insect poison_jab forms tag is invalid"
    assert _template_error(
        lambda entry: entry["attacks"][0].__setitem__("forms", []),
    ) == "summon template giant_insect poison_jab forms tag is invalid"
    assert _template_error(
        lambda entry: entry["attacks"][0].__setitem__("forms", ["wasp", "wasp"]),
    ) == "summon template giant_insect poison_jab forms tag is invalid"
    assert _template_error(
        lambda entry: entry["attacks"][0].__setitem__("forms", ["dragonfly"]),
    ) == "summon template giant_insect poison_jab forms tag names an unknown form: dragonfly"


def test_a3_template_rejects_bad_attack_shapes_and_riders() -> None:
    assert _template_error(
        lambda entry: entry["attacks"][0].__setitem__("range_ft", 10),
    ) == "summon template giant_insect poison_jab fields are invalid"
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__("reach_ft", 10),
    ) == "summon template giant_insect web_bolt fields are invalid"
    assert _template_error(
        lambda entry: entry["attacks"][0].__setitem__("kind", "beam"),
    ) == "summon template giant_insect poison_jab kind must be melee or ranged"
    assert _template_error(
        lambda entry: entry["attacks"][0].__setitem__("kind", "ranged"),
    ) == "summon template giant_insect poison_jab fields are invalid"
    assert _template_error(
        lambda entry: entry["attacks"][1].pop("range_ft"),
    ) == "summon template giant_insect web_bolt range_ft is invalid"
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__("range_ft", 4),
    ) == "summon template giant_insect web_bolt range_ft is invalid"
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__("range_ft", 301),
    ) == "summon template giant_insect web_bolt range_ft is invalid"
    rider = {
        "kind": "condition", "condition": "web_bolt_slowed",
        "duration": "attacker_next_turn_start",
    }
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__("riders", [rider] * 4),
    ) == "summon template giant_insect web_bolt riders must list 0 to 3 entries"
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__(
            "riders", [{**rider, "kind": "push"}],
        ),
    ) == "summon template giant_insect web_bolt rider kind must be condition"
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__(
            "riders", [{**rider, "save": {"ability": "con"}}],
        ),
    ) == "summon template giant_insect web_bolt rider fields are invalid"
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__(
            "riders", [{**rider, "condition": "Bad-Code"}],
        ),
    ) == "summon template giant_insect web_bolt rider condition is invalid"
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__(
            "riders", [{**rider, "duration": "forever"}],
        ),
    ) == "summon template giant_insect web_bolt rider duration is invalid"
    assert _template_error(
        lambda entry: entry["attacks"][1].__setitem__(
            "riders", [{"kind": "condition", "condition": "web_bolt_slowed"}],
        ),
    ) == "summon template giant_insect web_bolt rider fields are invalid"


def test_a3_template_rejects_bad_save_action_shapes() -> None:
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__(
            "damage", {"dice": "1d6", "type": "poison", "half_on_success": True},
        ),
    ) == (
        "summon template giant_insect venomous_spew save action needs exactly one "
        "of damage or condition"
    )
    assert _template_error(
        lambda entry: entry["actions"][1].pop("condition"),
    ) == (
        "summon template giant_insect venomous_spew save action needs exactly one "
        "of damage or condition"
    )
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__(
            "condition", {"condition": "poisoned"},
        ),
    ) == "summon template giant_insect venomous_spew save action condition is invalid"
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__(
            "area", {"shape": "sphere", "size_ft": 10},
        ),
    ) == "summon template giant_insect venomous_spew save action condition cannot declare area"
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__(
            "condition", {"condition": "Bad-Condition", "duration": "combat"},
        ),
    ) == "summon template giant_insect venomous_spew save action condition code is invalid"
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__(
            "condition", {"condition": "poisoned", "duration": "forever"},
        ),
    ) == "summon template giant_insect venomous_spew save action condition duration is invalid"
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__("cost", "reaction"),
    ) == "summon template giant_insect venomous_spew save action cost is invalid"
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__("range_ft", 4),
    ) == "summon template giant_insect venomous_spew save action range_ft is invalid"
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__("range_ft", 601),
    ) == "summon template giant_insect venomous_spew save action range_ft is invalid"
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__("requires_sight", "yes"),
    ) == "summon template giant_insect venomous_spew save action requires_sight is invalid"
    assert _template_error(
        lambda entry: entry["actions"][1].__setitem__("bogus", 1),
    ) == "summon template giant_insect venomous_spew save action fields are invalid"


def test_a3_template_rejects_bad_speed_objects() -> None:
    assert _template_error(
        lambda entry: entry["speeds"].__setitem__("fly", {"feet": 40, "forms": ["wasp"], "bogus": 1}),
    ) == "summon template giant_insect fly speed is invalid"
    assert _template_error(
        lambda entry: entry["speeds"].__setitem__("fly", {"forms": ["wasp"]}),
    ) == "summon template giant_insect fly speed is invalid"
    assert _template_error(
        lambda entry: entry["speeds"].__setitem__(
            "fly", {"feet": 40, "min_slot_level": 0},
        ),
    ) == "summon template giant_insect fly speed min_slot_level is out of range"
    assert _template_error(
        lambda entry: entry["speeds"].__setitem__(
            "fly", {"feet": 40, "min_slot_level": 21},
        ),
    ) == "summon template giant_insect fly speed min_slot_level is out of range"
    assert _template_error(
        lambda entry: entry["speeds"].__setitem__(
            "fly", {"feet": 40, "forms": ["dragonfly"]},
        ),
    ) == "summon template giant_insect fly forms tag names an unknown form: dragonfly"
    assert _template_error(
        lambda entry: entry["speeds"].__setitem__("walk", {"feet": 40}),
    ) == "summon template giant_insect walk speed must be a plain number"


def test_a3_template_multiattack_visibility_is_form_aware() -> None:
    assert _template_error(
        lambda entry: (
            entry["actions"][0].__setitem__("forms", ["centipede"]),
            entry["actions"][0].__setitem__(
                "parts", [{"attack_id": "web_bolt", "count": 1}],
            ),
        ),
    ) == (
        "summon template giant_insect multiattack multiattack references web_bolt "
        "outside form centipede"
    )
    assert _template_error(
        lambda entry: entry["actions"][0].__setitem__(
            "parts", [{"action_id": "venomous_spew", "count": 1}],
        ),
    ) == (
        "summon template giant_insect multiattack multiattack references "
        "venomous_spew outside form spider"
    )
    assert _template_error(
        lambda entry: entry["actions"][0].__setitem__(
            "parts", [{"attack_id": "bite", "count": 1}],
        ),
    ) == (
        "summon template giant_insect multiattack multiattack names an attack the "
        "template does not have"
    )
    assert _template_error(
        lambda entry: entry["actions"][0].__setitem__("forms", ["dragonfly"]),
    ) == (
        "summon template giant_insect multiattack forms tag names an unknown form: "
        "dragonfly"
    )
    # No forms tag on the template: the existing global message is unchanged.
    assert _template_error(
        lambda entry: entry["actions"][0]["parts"][0].__setitem__("attack_id", "bite"),
        template_id="draconic_spirit",
    ) == (
        "summon template draconic_spirit multiattack multiattack names an attack "
        "the template does not have"
    )


class _CatalogBundleView:
    """A bundle view whose combat catalog is a deep copy we may mutate."""

    def __init__(self, combat_catalog: dict):
        self._combat_catalog = combat_catalog

    def __getattr__(self, name):
        return getattr(BUNDLE, name)

    def get(self, kind, ident=None):
        if kind == "combat_catalog":
            return deepcopy(self._combat_catalog)
        return BUNDLE.get(kind, ident)

    def list(self, kind):
        return BUNDLE.list(kind)

    def derived(self, key, factory):
        cache = self.__dict__.setdefault("_derived", {})
        if key not in cache:
            cache[key] = factory()
        return cache[key]


def test_a4_catalog_cross_checks_template_conditions() -> None:
    raw = deepcopy(BUNDLE.get("combat_catalog", "srd_combat_core"))
    raw["condition_effects"].pop("web_bolt_slowed")
    with pytest.raises(CombatCatalogError) as excinfo:
        Dnd2024CombatCatalog.from_bundle(_CatalogBundleView(raw))
    assert str(excinfo.value) == (
        "summon template condition is not declared: giant_insect/web_bolt -> "
        "web_bolt_slowed"
    )


def test_a4_empty_condition_table_tolerates_template_conditions() -> None:
    raw = deepcopy(BUNDLE.get("combat_catalog", "srd_combat_core"))
    raw.pop("conditions")
    raw.pop("condition_effects")
    catalog = Dnd2024CombatCatalog.from_bundle(_CatalogBundleView(raw))
    assert "giant_insect" in catalog.summon_templates
    assert catalog.conditions == {}


# ============================================================================
# B. Derivation
# ============================================================================


@pytest.mark.parametrize("form", ["centipede", "spider", "wasp"])
def test_b1_forms_derive_their_own_stat_blocks(form: str) -> None:
    derived = _giant_derived(form, 4)
    assert derived == _giant_block(form)
    assert derived["speed"] == 40
    assert derived["hit_dice"] == "4d10"
    assert [attack["id"] for attack in derived["attacks"]] == (
        ["poison_jab", "web_bolt"] if form == "spider" else ["poison_jab"]
    )
    assert [action["id"] for action in derived["actions"]] == (
        ["multiattack", "venomous_spew"] if form == "centipede" else ["multiattack"]
    )
    if form == "wasp":
        assert derived["speeds"] == {"walk": 40, "climb": 40, "fly": 40}
    else:
        assert derived["speeds"] == {"walk": 40, "climb": 40}
    if form == "spider":
        web_bolt = derived["attacks"][1]
        assert web_bolt["range"] == web_bolt["long_range"] == 60
        assert web_bolt["description"].startswith("Ranged Attack Roll: +7, range 60 ft.")
        assert web_bolt["riders"] == [{
            "kind": "condition", "condition": "web_bolt_slowed",
            "duration": "attacker_next_turn_start",
        }]
    # S1 templates never gained a riders key.
    for attack in _giant_derived(form)["attacks"]:
        if attack["id"] == "poison_jab":
            assert "riders" not in attack


def test_b2_slot_scaling_and_slot_floor() -> None:
    for form in ("centipede", "spider", "wasp"):
        assert _giant_derived(form, 5) == _giant_block(form, slot=5)
        assert _giant_derived(form, 6) == _giant_block(form, slot=6)
        assert _giant_derived(form, 9) == _giant_block(form, slot=9)
    assert _giant_derived("spider", 6)["actions"][0]["combo"] == [
        {"attack_id": "poison_jab", "count": 3},
    ]
    assert _giant_derived("spider", 9)["actions"][0]["combo"] == [
        {"attack_id": "poison_jab", "count": 4},
    ]
    with pytest.raises(CombatCatalogError) as excinfo:
        _giant_derived("spider", 3)
    assert str(excinfo.value) == (
        "summon template giant_insect hp needs a spell slot of level 4 or higher"
    )


def test_b3_derivation_rejects_bad_form_arguments() -> None:
    template = _template("giant_insect")
    with pytest.raises(CombatCatalogError) as excinfo:
        derive_template_statblock(
            template, slot_level=4, caster=WIZARD_FACTORS,
            creature_type="beast",
        )
    assert str(excinfo.value) == "summon template giant_insect needs a form"
    with pytest.raises(CombatCatalogError) as excinfo:
        derive_template_statblock(
            template, slot_level=4, caster=WIZARD_FACTORS,
            creature_type="beast", form_id="dragonfly",
        )
    assert str(excinfo.value) == (
        "summon template giant_insect does not declare form 'dragonfly'"
    )
    for template_id, kwargs in (
        ("otherworldly_steed", {"slot_level": 1, "creature_type": "celestial"}),
        ("draconic_spirit", {
            "slot_level": 5, "creature_type": "dragon", "resist_type": "fire",
        }),
    ):
        with pytest.raises(CombatCatalogError) as excinfo:
            derive_template_statblock(
                _template(template_id), caster=WIZARD_FACTORS,
                form_id="wasp", **kwargs,
            )
        assert str(excinfo.value) == (
            f"summon template {template_id} has no forms"
        )


def test_b4_derived_actions_pass_statblock_validation() -> None:
    derived = _giant_derived("centipede", 4)
    attack_ids = {attack["id"] for attack in derived["attacks"]}
    multi = derived["actions"][0]
    validate_multiattack_action(
        multi, "summon template giant_insect multiattack", attack_ids,
        {"venomous_spew": derived["actions"][1]},
    )
    validate_save_action(derived["actions"][1], "summon template giant_insect venomous_spew")
    steed = derive_template_statblock(
        _template("otherworldly_steed"), slot_level=1, caster=WIZARD_FACTORS,
        creature_type="celestial",
    )
    assert steed["name"] == "Otherworldly Steed"
    assert "riders" not in steed["attacks"][0]
    dragon = derive_template_statblock(
        _template("draconic_spirit"), slot_level=5, caster=WIZARD_FACTORS,
        creature_type="dragon", resist_type="fire",
    )
    assert dragon["name"] == "Draconic Spirit"
    assert "riders" not in dragon["attacks"][0]


# ============================================================================
# C. Cast and record
# ============================================================================


def test_c1_spider_cast_records_exact_event_and_view() -> None:
    engine, instance = _wizard_combat()
    before = _version(instance)
    resolved = _cast_ok(
        engine, instance, spell="spell:giant_insect", slot=4,
        summon_form="spider", summon_distance=5,
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created == [{
        "type": "dnd2024.summon.created",
        "summon_id": SUMMON_ID,
        "actor_id": SUMMON,
        "owner_actor_id": PLAYER,
        "source_spell_ref": "spell:giant_insect",
        "effect_id": "giant_insect",
        "record": _giant_record("spider"),
        "replaces": True,
        "placement": {"position": 10},
        "initiative": {
            "mode": "linked_after", "roll": 0, "modifier": 0, "total": 8,
            "joined_late": True,
        },
    }]
    assert _version(instance) > before
    assert _summons(instance)[SUMMON_ID] == _giant_record("spider")
    combat = _combat(instance)
    assert combat["turn_slots"] == [
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 22,
         "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
        {"slot_id": f"{SUMMON}#1", "actor_id": SUMMON, "initiative_total": 8,
         "kind": "linked", "follows_actor_id": PLAYER},
    ]
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == SUMMON] == [{
        "actor_id": SUMMON, "roll": 0, "modifier": 0, "total": 8, "kind": "summon",
        "linked": True, "joined_late": True,
    }]
    targets = engine._all_targets(instance, combat)
    summon_row = [row for row in targets if row["actor_id"] == SUMMON]
    assert summon_row == [{
        "actor_id": SUMMON, "kind": "summon", "side": "party",
        "owner_actor_id": PLAYER, "source_spell_ref": "spell:giant_insect",
        "hp": 30, "max_hp": 30, "position": 10, "name": "Giant Spider", "is_dead": False,
        "conditions": {},
    }]

    view = _view(engine, instance, SUMMON)
    assert view["kind"] == "summon"
    assert view["side"] == "party"
    assert view["name"] == "Giant Spider"
    assert view["form_id"] == "spider"
    assert view["summon_id"] == SUMMON_ID
    assert view["owner_actor_id"] == PLAYER
    assert view["summon_kind"] == "template"
    assert view["can_attack"] is True
    assert view["hp"] == view["max_hp"] == 30
    assert view["armor_class"] == 15
    assert view["speed"] == 40
    assert view["speeds"] == {"walk": 40, "climb": 40}
    assert view["attacks"] == _giant_block("spider")["attacks"]
    assert view["actions"] == _giant_block("spider")["actions"]


def test_c2_recasting_replaces_the_form_and_keeps_one_slot() -> None:
    engine, instance = _wizard_combat()
    _cast_giant(engine, instance, "centipede", distance=5)
    assert _summons(instance)[SUMMON_ID]["form_id"] == "centipede"
    assert _view(engine, instance, SUMMON)["attacks"] == _giant_block("centipede")["attacks"]

    _fresh_turn(engine, instance, PLAYER, refill_slot=4)
    resolved = _cast_ok(
        engine, instance, spell="spell:giant_insect", slot=4,
        summon_form="spider", summon_distance=15,
    )
    events = _events(resolved)
    kinds = [event["type"] for event in events]
    assert kinds.index("dnd2024.concentration.ended") < kinds.index(
        "dnd2024.summon.created",
    )
    created = _of_type(events, "dnd2024.summon.created")
    assert len(created) == 1
    assert created[0]["replaces"] is True
    assert created[0]["placement"] == {"position": 20}
    assert created[0]["record"] == _giant_record("spider")
    summons = _summons(instance)
    assert list(summons) == [SUMMON_ID]
    assert summons[SUMMON_ID]["form_id"] == "spider"
    assert summons[SUMMON_ID]["hp"] == 30
    combat = _combat(instance)
    summon_slots = [
        slot for slot in combat["turn_slots"] if slot["actor_id"] == SUMMON
    ]
    assert len(summon_slots) == 1
    assert summon_slots[0]["kind"] == "linked"
    view = _view(engine, instance, SUMMON)
    assert view["name"] == "Giant Spider"
    assert [attack["id"] for attack in view["attacks"]] == ["poison_jab", "web_bolt"]
    assert [action["id"] for action in view["actions"]] == ["multiattack"]
    assert combat["positions"][SUMMON] == 20


def test_c3_form_choice_is_checked_before_the_slot_is_spent() -> None:
    engine, instance = _wizard_combat()
    _fresh_turn(engine, instance, PLAYER, refill_slot=4)
    version = _version(instance)
    slots_before = deepcopy(
        _canonical(instance)["spellcasting"]["class"]["slots_current"],
    )
    assert _cast_error(
        engine, instance, spell="spell:giant_insect", slot=4,
        summon_distance=5,
    ) == "a form summon needs a summon_form"
    assert _cast_error(
        engine, instance, spell="spell:giant_insect", slot=4,
        summon_form="", summon_distance=5,
    ) == "a form summon needs a summon_form"
    assert _cast_error(
        engine, instance, spell="spell:giant_insect", slot=4,
        summon_form="dragonfly", summon_distance=5,
    ) == "unknown summon form: 'dragonfly'"
    assert _version(instance) == version
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"] == slots_before
    assert _summons(instance) == {}

    _cast_ok(
        engine, instance, spell="spell:giant_insect", slot=4,
        summon_form="wasp", summon_distance=5,
    )
    assert _summons(instance)[SUMMON_ID]["form_id"] == "wasp"


def test_c3_wrong_declaration_kinds_refuse_summon_form() -> None:
    engine, instance = _wizard_combat()
    _fresh_turn(engine, instance, PLAYER, refill_slot=5)
    assert _cast_error(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
        summon_form="wasp",
    ) == "a template without forms does not take a summon_form"
    assert _cast_error(
        engine, instance, spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
        summon_form="wasp",
    ) == "a statblock summon does not take a summon_form"
    assert _cast_error(
        engine, instance, spell="spell:giant_insect", slot=4,
        summon_form="spider", form_ref="bat", summon_distance=5,
    ) == "a template summon does not take a form_ref"
    assert _cast_error(
        engine, instance, spell="spell:magic_missile", slot=1,
        targets=[ENEMY], summon_form="wasp",
    ) == "this spell does not summon"
    assert _summons(instance) == {}

    paladin_engine, paladin_instance = _paladin_combat()
    _fresh_turn(paladin_engine, paladin_instance, PLAYER, refill_slot=2)
    assert _cast_error(
        paladin_engine, paladin_instance, spell="spell:find_steed", slot=2,
        summon_creature_type="celestial", summon_distance=5,
        summon_form="wasp",
    ) == "a template without forms does not take a summon_form"


def test_c4_concentration_end_dismisses_the_summon_and_retires_its_slot() -> None:
    engine, instance = _wizard_combat()
    _cast_giant(engine, instance, "spider", distance=5)
    assert _canonical(instance)["spellcasting"]["class"]["concentration"] == {
        "spell_ref": "spell:giant_insect", "target_ids": [PLAYER],
    }
    _inject(engine, instance, [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER, "reason": "test",
    }])
    assert _summons(instance) == {}
    combat = _combat(instance)
    assert combat["initiative"] == [ENEMY, PLAYER]
    assert SUMMON not in combat["positions"]
    assert combat["turn_slots"][-1] == {
        "slot_id": f"{SUMMON}#1", "actor_id": SUMMON, "initiative_total": 8,
        "kind": "linked", "follows_actor_id": PLAYER, "retired": True,
    }
    assert _canonical(instance)["spellcasting"]["class"]["concentration"] is None


def test_c4_zero_hp_dismisses_and_combat_end_keeps_the_record() -> None:
    engine, instance = _wizard_combat()
    _cast_giant(engine, instance, "centipede", distance=5)
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": SUMMON,
        "delta": -30, "amount": 30, "source_actor_id": ENEMY,
    }])
    assert _summons(instance) == {}
    combat = _combat(instance)
    assert SUMMON not in combat["positions"]
    assert combat["turn_slots"][-1]["retired"] is True

    engine2, instance2 = _wizard_combat()
    _cast_giant(engine2, instance2, "wasp", distance=5)
    _resolve_ok(engine2, instance2, _intent(instance2, "combat.end"))
    assert _combat(instance2)["status"] == "ended"
    assert list(_summons(instance2)) == [SUMMON_ID]


@pytest.mark.parametrize("form", ["centipede", "spider", "wasp"])
def test_c5_each_form_view_reports_its_own_form_id_and_kit(form: str) -> None:
    engine, instance = _wizard_combat()
    _cast_giant(engine, instance, form, distance=5)
    view = _view(engine, instance, SUMMON)
    assert view["form_id"] == form
    assert view["name"] == _giant_block(form)["name"]
    assert view["speeds"] == _giant_block(form)["speeds"]
    assert view["attacks"] == _giant_block(form)["attacks"]
    assert view["actions"] == _giant_block(form)["actions"]


def test_c5_summons_without_forms_have_no_form_id_key() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    assert "form_id" not in _view(engine, instance, "summon:find_familiar:gm")
    assert "form_id" not in _summons(instance)["find_familiar:gm"]
    _cast_giant(engine, instance, "spider", distance=5)
    _fresh_turn(engine, instance, PLAYER, refill_slot=5)
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=10,
    )
    assert "form_id" not in _view(engine, instance, "summon:summon_dragon:gm")
    assert "form_id" not in _summons(instance)["summon_dragon:gm"]


# ============================================================================
# D. Combat behaviour
# ============================================================================


def test_d1_poison_jab_deals_two_damage_parts_and_respects_reach() -> None:
    engine, instance = _centipede_combat(distance=15)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "attack", actor_id=SUMMON, target_id=ENEMY,
                attack_id="poison_jab"),
        [15, 4, 3],
    )
    checks = [
        event for event in events
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    ]
    assert len(checks) == 1
    assert checks[0]["actor_id"] == SUMMON
    assert checks[0]["modifier"] == 7
    assert checks[0]["success"] is True
    assert _hp_events(events, ENEMY) == [
        {
            "type": "resource.changed", "resource": "hp", "target_id": ENEMY,
            "delta": -11, "amount": 11, "damage_type": "piercing",
            "critical": False, "rolls": [4], "source_actor_id": SUMMON,
        },
        {
            "type": "resource.changed", "resource": "hp", "target_id": ENEMY,
            "delta": -3, "amount": 3, "damage_type": "poison",
            "critical": False, "rolls": [3], "source_actor_id": SUMMON,
        },
    ]
    assert _combat(instance)["enemies"]["goblin-1"]["hp"] == 86

    far_engine, far_instance = _centipede_combat(distance=5)
    error = _resolve_error(
        far_engine, far_instance,
        _intent(far_instance, "attack", actor_id=SUMMON, target_id=ENEMY,
                attack_id="poison_jab"),
        [15, 4, 3],
    )
    assert error == "target is out of range (20 > 10 feet)"


def test_d1_multiattack_scales_with_half_slot_level() -> None:
    engine, instance = _centipede_combat(distance=15)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "multiattack", actor_id=SUMMON, target_id=ENEMY,
                action_id="multiattack"),
        [15, 4, 3, 15, 5, 2],
    )
    checks = [
        event for event in events
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    ]
    assert len(checks) == 2
    assert [(row["natural"], row["modifier"], row["total"], row["success"]) for row in checks] == [
        (15, 7, 22, True),
        (15, 7, 22, True),
    ]
    assert [
        (row["amount"], row["damage_type"], row["rolls"])
        for row in _hp_events(events, ENEMY)
    ] == [
        (11, "piercing", [4]),
        (3, "poison", [3]),
        (12, "piercing", [5]),
        (2, "poison", [2]),
    ]
    assert _combat(instance)["enemies"]["goblin-1"]["hp"] == 72
    assert _combat(instance)["economy"]["action"] == 0

    engine5, instance5 = _wizard_combat()
    _cast_giant(engine5, instance5, "centipede", slot=5, distance=15)
    _goto_turn(engine5, instance5, SUMMON)
    events5 = _resolve_ok(
        engine5, instance5,
        _intent(instance5, "multiattack", actor_id=SUMMON, target_id=ENEMY,
                action_id="multiattack"),
        [15, 4, 3, 15, 5, 2],
    )
    assert len([
        event for event in events5
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    ]) == 2
    assert _summons(instance5)[SUMMON_ID]["derived"]["actions"][0]["combo"] == [
        {"attack_id": "poison_jab", "count": 2},
    ]


def test_d2_web_bolt_hits_apply_slowed_and_misses_do_not() -> None:
    engine, instance = _spider_combat(distance=5)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "attack", actor_id=SUMMON, target_id=ENEMY,
                attack_id="web_bolt"),
        [15, 8],
    )
    assert _hp_events(events, ENEMY) == [{
        "type": "resource.changed", "resource": "hp", "target_id": ENEMY,
        "delta": -15, "amount": 15, "damage_type": "bludgeoning",
        "critical": False, "rolls": [8], "source_actor_id": SUMMON,
    }]
    assert _of_type(events, "condition.applied") == [{
        "type": "condition.applied", "target_id": ENEMY,
        "condition": "web_bolt_slowed", "duration": "attacker_next_turn_start",
        "source_actor_id": SUMMON, "source_rider": "condition",
    }]
    assert _combat(instance)["enemies"]["goblin-1"]["conditions"] == {
        "web_bolt_slowed": {
            "source_actor_id": SUMMON, "source_rider": "condition",
            "duration": "attacker_next_turn_start",
        },
    }
    derived_web_bolt = _summons(instance)[SUMMON_ID]["derived"]["attacks"][1]
    assert weapon_attack_is_ranged(derived_web_bolt, 30) is True
    assert weapon_attack_is_ranged(derived_web_bolt, 5) is True

    miss_engine, miss_instance = _spider_combat(distance=5)
    miss_events = _resolve_ok(
        miss_engine, miss_instance,
        _intent(miss_instance, "attack", actor_id=SUMMON, target_id=ENEMY,
                attack_id="web_bolt"),
        [1, 8],
    )
    assert _of_type(miss_events, "condition.applied") == []
    assert _hp_events(miss_events, ENEMY) == []
    assert _combat(miss_instance)["enemies"]["goblin-1"]["conditions"] == {}


def test_d2_web_bolt_range_and_form_restriction() -> None:
    engine, instance = _spider_combat(
        distance=25, enemies=[goblin(position=95, hp=60)],
    )
    assert _combat(instance)["positions"][SUMMON] == 30
    error = _resolve_error(
        engine, instance,
        _intent(instance, "attack", actor_id=SUMMON, target_id=ENEMY,
                attack_id="web_bolt"),
        [15, 8],
    )
    assert error == "target is out of range (65 > 60 feet)"

    long_engine, long_instance = _spider_combat(
        distance=25, enemies=[goblin(position=85, hp=60)],
    )
    events = _resolve_ok(
        long_engine, long_instance,
        _intent(long_instance, "attack", actor_id=SUMMON, target_id=ENEMY,
                attack_id="web_bolt"),
        [15, 8],
    )
    assert len(_hp_events(events, ENEMY)) == 1

    for form in ("centipede", "wasp"):
        other_engine, other_instance = _wizard_combat()
        _cast_giant(other_engine, other_instance, form, distance=15)
        _goto_turn(other_engine, other_instance, SUMMON)
        assert _resolve_error(
            other_engine, other_instance,
            _intent(other_instance, "attack", actor_id=SUMMON, target_id=ENEMY,
                    attack_id="web_bolt"),
            [15, 8],
        ) == "attack profile is not available to the actor"


def test_d3_web_bolt_slowed_zeroes_speed_and_expires_at_insects_next_turn() -> None:
    engine, instance = _spider_combat(distance=5)
    _resolve_ok(
        engine, instance,
        _intent(instance, "attack", actor_id=SUMMON, target_id=ENEMY,
                attack_id="web_bolt"),
        [15, 8],
    )
    enemy_conditions = _combat(instance)["enemies"]["goblin-1"]["conditions"]
    assert set(enemy_conditions) == {"web_bolt_slowed"}
    assert effective_speed(_catalog().conditions, enemy_conditions, 30) == 0

    _end_turn(engine, instance)
    assert _current_actor(instance) == ENEMY
    assert _resolve_error(
        engine, instance, _intent(instance, "move", actor_id=ENEMY, distance=5),
    ) == "an actor with speed zero cannot move"
    _end_turn(engine, instance)
    assert _current_actor(instance) == PLAYER
    assert set(_combat(instance)["enemies"]["goblin-1"]["conditions"]) == {
        "web_bolt_slowed",
    }
    _end_turn(engine, instance)
    assert _current_actor(instance) == SUMMON
    assert _combat(instance)["enemies"]["goblin-1"]["conditions"] == {}
    assert _view(engine, instance, ENEMY)["conditions"] == {}


def test_d4_venomous_spew_failure_applies_poisoned_without_damage() -> None:
    engine, instance = _centipede_combat(distance=15)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "save_action", actor_id=SUMMON, target_ids=[ENEMY],
                action_id="venomous_spew"),
        [3],
    )
    assert [event["type"] for event in events] == [
        "intent.submitted",
        "dnd2024.action.spent",
        "dnd2024.action.used",
        "check.resolved",
        "condition.applied",
    ]
    assert events[1] == {
        "type": "dnd2024.action.spent", "actor_id": SUMMON,
        "resource": "bonus_action", "amount": 1,
    }
    assert events[2] == {
        "type": "dnd2024.action.used", "actor_id": SUMMON,
        "action_id": "venomous_spew", "usage_limits": None,
    }
    save = events[3]
    assert save["kind"] == "saving_throw"
    assert save["actor_id"] == ENEMY
    assert save["source_actor_id"] == SUMMON
    assert save["ability"] == "con"
    assert save["natural"] == 3
    assert save["modifier"] == 0
    assert save["total"] == 3
    assert save["target"] == 15
    assert save["success"] is False
    assert save["source_action"] == "venomous_spew"
    assert events[4] == {
        "type": "condition.applied", "target_id": ENEMY, "condition": "poisoned",
        "duration": "attacker_next_turn_start", "source_actor_id": SUMMON,
        "source_rider": "save_action",
    }
    assert _hp_events(events, ENEMY) == []
    assert _combat(instance)["enemies"]["goblin-1"]["hp"] == 100
    assert _combat(instance)["enemies"]["goblin-1"]["conditions"] == {
        "poisoned": {
            "duration": "attacker_next_turn_start",
            "source_actor_id": SUMMON,
            "source_rider": "save_action",
        },
    }
    economy = _combat(instance)["economy"]
    assert economy["action"] == 1
    assert economy["bonus_action"] == 0
    assert _summons(instance)[SUMMON_ID]["usage"] == {
        "venomous_spew": {"used": 1, "available": True},
    }

    # The poisoned condition expires when the insect's next turn starts.
    _end_turn(engine, instance)
    _end_turn(engine, instance)
    _end_turn(engine, instance)
    assert _current_actor(instance) == SUMMON
    assert _combat(instance)["enemies"]["goblin-1"]["conditions"] == {}


def test_d4_venomous_spew_success_and_bonus_action_gate() -> None:
    engine, instance = _centipede_combat(distance=15)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "save_action", actor_id=SUMMON, target_ids=[ENEMY],
                action_id="venomous_spew"),
        [15],
    )
    save = [
        event for event in events
        if event["type"] == "check.resolved" and event.get("kind") == "saving_throw"
    ]
    assert len(save) == 1
    assert save[0]["total"] == 15
    assert save[0]["target"] == 15
    assert save[0]["success"] is True
    assert _of_type(events, "condition.applied") == []
    assert _hp_events(events, ENEMY) == []
    economy = _combat(instance)["economy"]
    assert economy["action"] == 1
    assert economy["bonus_action"] == 0
    assert _summons(instance)[SUMMON_ID]["usage"] == {
        "venomous_spew": {"used": 1, "available": True},
    }
    assert _resolve_error(
        engine, instance,
        _intent(instance, "save_action", actor_id=SUMMON, target_ids=[ENEMY],
                action_id="venomous_spew"),
        [3],
    ) == "the bonus action has already been spent"
    available = engine.available_intents(instance, "gm")
    assert not any(
        item.get("action_id") == "venomous_spew" for item in available
    )


def test_d4_venomous_spew_range_hostile_and_form_checks() -> None:
    far_engine, far_instance = _centipede_combat(distance=10)
    assert _resolve_error(
        far_engine, far_instance,
        _intent(far_instance, "save_action", actor_id=SUMMON, target_ids=[ENEMY],
                action_id="venomous_spew"),
        [3],
    ) == "save action target enemy:goblin-1 is out of range (15 > 10 feet)"

    friend_engine, friend_instance = _centipede_combat(distance=5)
    assert _resolve_error(
        friend_engine, friend_instance,
        _intent(friend_instance, "save_action", actor_id=SUMMON,
                target_ids=[PLAYER], action_id="venomous_spew"),
        [3],
    ) == "save action target player:gm must be a living hostile actor"

    for form in ("spider", "wasp"):
        other_engine, other_instance = _wizard_combat()
        _cast_giant(other_engine, other_instance, form, distance=15)
        _goto_turn(other_engine, other_instance, SUMMON)
        assert _resolve_error(
            other_engine, other_instance,
            _intent(other_instance, "save_action", actor_id=SUMMON,
                    target_ids=[ENEMY], action_id="venomous_spew"),
            [3],
        ) == "save action profile is not available to the actor"


def test_d4_multiattack_and_venomous_spew_share_a_turn() -> None:
    engine, instance = _centipede_combat(distance=15)
    _resolve_ok(
        engine, instance,
        _intent(instance, "multiattack", actor_id=SUMMON, target_id=ENEMY,
                action_id="multiattack"),
        [15, 4, 3, 15, 5, 2],
    )
    _resolve_ok(
        engine, instance,
        _intent(instance, "save_action", actor_id=SUMMON, target_ids=[ENEMY],
                action_id="venomous_spew"),
        [3],
    )
    economy = _combat(instance)["economy"]
    assert economy["action"] == 0
    assert economy["bonus_action"] == 0
    assert _summons(instance)[SUMMON_ID]["usage"] == {
        "venomous_spew": {"used": 1, "available": True},
    }

    # Reverse order: bonus action first, then the action.
    engine2, instance2 = _centipede_combat(distance=15)
    _resolve_ok(
        engine2, instance2,
        _intent(instance2, "save_action", actor_id=SUMMON, target_ids=[ENEMY],
                action_id="venomous_spew"),
        [3],
    )
    events = _resolve_ok(
        engine2, instance2,
        _intent(instance2, "multiattack", actor_id=SUMMON, target_id=ENEMY,
                action_id="multiattack"),
        [15, 4, 3, 15, 5, 2],
    )
    assert len([
        event for event in events
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    ]) == 2
    economy2 = _combat(instance2)["economy"]
    assert economy2["action"] == 0
    assert economy2["bonus_action"] == 0


def test_d5_condition_on_a_summon_expires_at_its_sources_next_turn() -> None:
    enemy = goblin(position=15, hp=60)
    enemy["attacks"] = [{
        "id": "biter", "name": "Biter", "attack_bonus": 4, "range": 5,
        "damage": [{"dice": "1d6", "type": "piercing"}],
        "riders": [{
            "kind": "condition", "condition": "poisoned",
            "duration": "attacker_next_turn_start",
        }],
    }]
    engine, instance = _wizard_combat(enemies=[enemy])
    _cast_giant(engine, instance, "centipede", distance=5)
    assert _combat(instance)["positions"][SUMMON] == 10
    _goto_turn(engine, instance, ENEMY)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "attack", actor_id=ENEMY, target_id=SUMMON,
                attack_id="biter"),
        [15, 4],
    )
    assert _of_type(events, "condition.applied") == [{
        "type": "condition.applied", "target_id": SUMMON, "condition": "poisoned",
        "duration": "attacker_next_turn_start", "source_actor_id": ENEMY,
        "source_rider": "condition",
    }]
    assert _summons(instance)[SUMMON_ID]["conditions"] == {
        "poisoned": {
            "source_actor_id": ENEMY, "source_rider": "condition",
            "duration": "attacker_next_turn_start",
        },
    }
    assert _summons(instance)[SUMMON_ID]["hp"] == 26

    _end_turn(engine, instance)
    assert _current_actor(instance) == PLAYER
    assert set(_summons(instance)[SUMMON_ID]["conditions"]) == {"poisoned"}
    _goto_turn(engine, instance, ENEMY)
    assert _current_actor(instance) == ENEMY
    assert _summons(instance)[SUMMON_ID]["conditions"] == {}
    assert "poisoned" not in _view(engine, instance, SUMMON)["conditions"]


def test_d6_automatic_intent_and_available_intents_for_summon_forms() -> None:
    engine, instance = _wizard_combat()
    _cast_giant(engine, instance, "centipede", distance=15)
    _goto_turn(engine, instance, SUMMON)
    available = engine.available_intents(instance, "gm")
    by_type = {item["type"]: item for item in available}
    assert by_type["save_action"]["action_id"] == "venomous_spew"
    assert by_type["save_action"]["cost"] == "bonus_action"
    assert by_type["multiattack"]["action_id"] == "multiattack"
    assert [weapon["id"] for weapon in by_type["attack"]["weapons"]] == ["poison_jab"]

    _resolve_ok(
        engine, instance,
        _intent(instance, "multiattack", actor_id=SUMMON, target_id=ENEMY,
                action_id="multiattack"),
        [15, 4, 3, 15, 5, 2],
    )
    auto = engine.next_automatic_intent(instance)
    assert auto is not None
    assert auto["actor_id"] == SUMMON
    assert auto["type"] == "dodge"
    assert auto["intent_id"].endswith(":dodge")

    spider_engine, spider_instance = _spider_combat(distance=5)
    spider_available = spider_engine.available_intents(spider_instance, "gm")
    attack = [item for item in spider_available if item["type"] == "attack"]
    assert len(attack) == 1
    assert [weapon["id"] for weapon in attack[0]["weapons"]] == [
        "poison_jab", "web_bolt",
    ]
    assert not any(item["type"] == "save_action" for item in spider_available)
    spider_view = _view(spider_engine, spider_instance, SUMMON)
    assert spider_view["can_attack"] is True
    assert spider_view["form_id"] == "spider"


def test_e6_available_spells_exposes_summon_form_choices() -> None:
    engine, instance = _wizard_combat()
    rows = [
        row
        for action in engine.available_intents(instance, "gm")
        if action.get("type") == "cast_spell"
        for row in action.get("spells") or []
    ]
    insect = next(row for row in rows if row.get("spell_ref") == "spell:giant_insect")
    assert insect["summon_kind"] == "template"
    assert insect["summon_forms"] == [
        {"id": "centipede", "name": "Giant Centipede"},
        {"id": "spider", "name": "Giant Spider"},
        {"id": "wasp", "name": "Giant Wasp"},
    ]


def test_e7_condition_save_action_description_humanizes_condition_code() -> None:
    template = _template("giant_insect")
    template["actions"][1]["condition"]["condition"] = "web_bolt_slowed"
    derived = derive_template_statblock(
        template, slot_level=4, caster=WIZARD_FACTORS,
        creature_type="beast", form_id="centipede",
    )
    assert "Web Bolt Slowed condition" in derived["actions"][1]["description"]
