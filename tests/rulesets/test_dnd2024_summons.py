"""S0-SUMMON S1: the ``summon`` spell mode and its three shipped spells.

One mode, two ways of naming the creature (a catalogue stat block and a
slot-scaled template), three ways of joining the turn order (``own``,
``linked_same_count``, ``linked_after``), and three ways to leave (zero HP,
caster death, spell end).  The shipped rows are ``find_familiar`` (a CR 0 beast
stat block that cannot attack), ``find_steed`` (a slot-scaled template that
shares the caster's Initiative count) and ``summon_dragon`` (a concentration
template whose caster gains the chosen damage resistance while it lives).

These tests pin the declaration contract, the template derivation, placement
(both theater ``summon_distance`` and grid ``target_cell``), the lifecycle, the
actor gates and the automatic-intent fallbacks.  They assert on the event
stream, the actor view and the stored state — never only on ``resolved["ok"]``.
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
from src.rulesets.dnd2024.combat.effect_items import normalize_spell_effect
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.spell_shapes import Resolution, Side, shape_of
from src.rulesets.dnd2024.combat.summon_presence import place_grid_summons
from src.rulesets.dnd2024.combat.summon_templates import (
    derive_template_statblock,
    template_needs_resist_type,
    validate_template,
    validate_template_catalog,
)
from src.rulesets.dnd2024.combat.summoning import (
    CREATURE_TYPE_ERROR,
    validate_summon_command,
    validate_summon_declaration,
)
from src.rulesets.dnd2024.combat.validation_multiattack import (
    validate_multiattack_action,
    validate_save_action,
)
from src.rulesets.dnd2024.field import expiry as field_expiry
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from src.rulesets.events import stable_batch_id

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
)

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
PLAYER = "player:gm"
ALLY = "player:ally"
ENEMY = "enemy:goblin-1"
FAMILIAR_ID = "find_familiar:gm"
STEED_ID = "find_steed:gm"
DRAGON_ID = "summon_dragon:gm"
FAMILIAR = f"summon:{FAMILIAR_ID}"
STEED = f"summon:{STEED_ID}"
DRAGON = f"summon:{DRAGON_ID}"
BOARD = {
    "id": "scene:yard",
    "width": 12,
    "height": 9,
    "cell_size": 5,
    "distance_metric": "dnd2024",
    "walls": [],
}
GRID_SPATIAL = {PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 10, "y": 8}}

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
    return _advance(RUNTIME, sheet, level, _wizard_choices)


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
        game_key=("test", "dnd2024-summons", "bot"),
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
    """Put the clock on ``actor_id`` with a fresh action economy."""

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


def _start(
    engine, instance, *, positions=None, enemies=None, rolls=(3, 20, 2, 15),
    board=None, spatial=None,
) -> list[dict]:
    payload = {
        "intent_id": f"start-{_version(instance)}",
        "type": "combat.start",
        "expected_version": _version(instance),
        "submitted_by": "gm",
        "enemies": enemies if enemies is not None else [goblin(position=30, hp=100)],
        "player_positions": positions or {"gm": 5},
    }
    if board is not None:
        payload["board"] = deepcopy(board)
        payload["spatial_positions"] = deepcopy(spatial)
    resolved = engine.resolve_intent(instance, payload, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _party_start(engine, instance, sheet: dict, *, rolls=(5, 15, 2)) -> list[dict]:
    instance.players["ally"] = {
        "character_name": "Ally", "character_sheet": deepcopy(sheet),
    }
    return _start(engine, instance, positions={"gm": 5, "ally": 5}, rolls=rolls)


def _wizard_combat(*, enemies=None, rolls=(3, 20, 2, 15)) -> tuple:
    engine, instance = _instance(_wizard_sheet(9))
    _start(engine, instance, enemies=enemies, rolls=rolls)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _party_wizard_combat() -> tuple:
    sheet = _wizard_sheet(9)
    engine, instance = _instance(sheet)
    _party_start(engine, instance, sheet)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _paladin_combat(*, enemies=None) -> tuple:
    engine, instance = _instance(_paladin_sheet(5))
    _start(engine, instance, enemies=enemies)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _party_paladin_combat() -> tuple:
    sheet = _paladin_sheet(5)
    engine, instance = _instance(sheet)
    _party_start(engine, instance, sheet)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _grid_combat(*, spatial=None, enemies=None) -> tuple:
    engine, instance = _instance(_wizard_sheet(9))
    _start(
        engine, instance, positions={"gm": 5}, enemies=enemies,
        board=BOARD, spatial=spatial or GRID_SPATIAL,
    )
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
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:summons",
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


# --- declaration fixtures ---------------------------------------------------


def _shipped_effects() -> dict:
    return BUNDLE.get("combat_catalog", "srd_combat_core")["spell_effects"]


@lru_cache(maxsize=None)
def _catalog() -> Dnd2024CombatCatalog:
    return Dnd2024CombatCatalog.from_bundle(BUNDLE)


def _template(template_id: str) -> dict:
    return deepcopy(_catalog().summon_templates[template_id])


def _bundle_with_effect(spell_id: str, effect: dict):
    class _Bundle:
        def __getattr__(self, name):
            return getattr(BUNDLE, name)

        def get(self, kind, ident=None):
            if kind == "combat_catalog":
                raw = deepcopy(BUNDLE.get(kind, ident))
                raw["spell_effects"][spell_id] = deepcopy(effect)
                return raw
            return BUNDLE.get(kind, ident)

        def list(self, kind):
            return BUNDLE.list(kind)

        def derived(self, key, factory):
            cache = self.__dict__.setdefault("_derived", {})
            if key not in cache:
                cache[key] = factory()
            return cache[key]

    return _Bundle()


def _mutate_effect(spell: str, mutator) -> dict:
    effect = deepcopy(_shipped_effects()[spell])
    mutator(effect)
    return effect


# --- expected stat blocks (acceptance values, measured on the real engine) ---


def _bat_stat_block() -> dict:
    return {
        "name": "Bat",
        "size": "small",
        "creature_type": "fey",
        "subtype": "",
        "armor_class": 12,
        "hp": 1,
        "max_hp": 1,
        "hit_dice": "1d4-1",
        "speeds": {"walk": 5, "fly": 30},
        "speed": 30,
        "abilities": {"str": 2, "dex": 15, "con": 8, "int": 2, "wis": 12, "cha": 4},
        "saving_throws": {},
        "skills": {},
        "passive_perception": 11,
        "senses": {"blindsight": 60},
        "languages": [],
        "resist_damage_types": [],
        "immune_damage_types": [],
        "vulnerable_damage_types": [],
        "condition_immunities": [],
        "cr": "0",
        "xp": 0,
        "proficiency_bonus": 2,
        "attacks": [{
            "id": "bite-0",
            "name": "Bite",
            "description": "Melee Attack Roll: +4 to hit, reach 5 ft. 1 Piercing damage.",
            "attack_bonus": 4,
            "damage": [{"dice": "1", "type": "piercing"}],
            "range": 5,
            "long_range": 5,
        }],
        "actions": [],
        "traits": [],
        "ability_rules": [],
        "counterspell_dc": 0,
    }


def _bat_record() -> dict:
    return {
        "summon_id": FAMILIAR_ID,
        "actor_id": FAMILIAR,
        "owner_actor_id": PLAYER,
        "source_spell_ref": "spell:find_familiar",
        "effect_id": "find_familiar",
        "summon_kind": "statblock",
        "form_ref": "bat",
        "template": "",
        "creature_type": "fey",
        "slot_level": 1,
        "initiative_mode": "own",
        "can_attack": False,
        "dismiss_on": ["zero_hp"],
        "derived": _bat_stat_block(),
        "hp": 1,
        "max_hp": 1,
        "conditions": {},
        "usage": {},
    }


def _steed_stat_block(*, ac: int, hp: int, hit_dice: str, speeds: dict,
                      dice: str, creature_type: str, damage_type: str) -> dict:
    return {
        "name": "Otherworldly Steed",
        "size": "large",
        "creature_type": creature_type,
        "subtype": "",
        "armor_class": ac,
        "hp": hp,
        "max_hp": hp,
        "hit_dice": hit_dice,
        "speeds": speeds,
        "speed": 60,
        "abilities": {"str": 18, "dex": 12, "con": 14, "int": 6, "wis": 12, "cha": 8},
        "saving_throws": {},
        "skills": {},
        "passive_perception": 11,
        "senses": {"passive_perception": 11},
        "languages": [],
        "resist_damage_types": [],
        "immune_damage_types": [],
        "vulnerable_damage_types": [],
        "condition_immunities": [],
        "cr": "",
        "xp": 0,
        "proficiency_bonus": 3,
        "attacks": [{
            "id": "otherworldly_slam",
            "name": "Otherworldly Slam",
            "description": f"Melee Attack Roll: +3, reach 5 ft. {dice} {damage_type} damage.",
            "attack_bonus": 3,
            "damage": [{"dice": dice, "type": damage_type}],
            "range": 5,
            "long_range": 5,
        }],
        "actions": [],
        "traits": [],
        "ability_rules": [],
        "counterspell_dc": 0,
    }


def _dragon_stat_block(*, ac: int, hp: int, hit_dice: str, dice: str,
                       rend_count: int, damage_type: str = "fire") -> dict:
    return {
        "name": "Draconic Spirit",
        "size": "large",
        "creature_type": "dragon",
        "subtype": "",
        "armor_class": ac,
        "hp": hp,
        "max_hp": hp,
        "hit_dice": hit_dice,
        "speeds": {"walk": 30, "fly": 60, "swim": 30},
        "speed": 60,
        "abilities": {"str": 19, "dex": 14, "con": 17, "int": 10, "wis": 14, "cha": 14},
        "saving_throws": {},
        "skills": {},
        "passive_perception": 12,
        "senses": {"passive_perception": 12, "blindsight": 30, "darkvision": 60},
        "languages": ["language:draconic"],
        "resist_damage_types": ["acid", "cold", "fire", "lightning", "poison"],
        "immune_damage_types": [],
        "vulnerable_damage_types": [],
        "condition_immunities": ["charmed", "frightened", "poisoned"],
        "cr": "",
        "xp": 0,
        "proficiency_bonus": 4,
        "attacks": [{
            "id": "rend",
            "name": "Rend",
            "description": f"Melee Attack Roll: +7, reach 10 ft. {dice} piercing damage.",
            "attack_bonus": 7,
            "damage": [{"dice": dice, "type": "piercing"}],
            "range": 10,
            "long_range": 10,
        }],
        "actions": [
            {
                "id": "multiattack",
                "name": "Multiattack",
                "kind": "multiattack",
                "combo": [
                    {"attack_id": "rend", "count": rend_count},
                    {"action_id": "breath_weapon", "count": 1},
                ],
                "description": f"Makes {rend_count} Rend and Breath Weapon.",
            },
            {
                "id": "breath_weapon",
                "name": "Breath Weapon",
                "kind": "save_action",
                "ability": "dex",
                "dc": 15,
                "on_fail": [{"damage": [{"dice": "2d6", "type": damage_type}]}],
                "on_success": [{
                    "damage": [{"dice": "2d6", "type": damage_type, "half": True}],
                }],
                "description": (
                    "DEX Saving Throw: DC 15, 30-foot cone. "
                    f"Failure: 2d6 {damage_type} damage. Success: Half damage."
                ),
            },
        ],
        "traits": [],
        "ability_rules": [],
        "counterspell_dc": 0,
    }


def _energy_resistant_condition(resist_type: str = "fire") -> dict:
    return {
        "duration": "concentration",
        "source_actor_id": PLAYER,
        "concentration_owner": PLAYER,
        "source_spell_ref": "spell:summon_dragon",
        "source_spell_level": 5,
        "resist_damage_types": [resist_type],
    }


WIZARD_FACTORS = {"spell_attack_bonus": 7, "spell_save_dc": 15, "proficiency_bonus": 4}
PALADIN_FACTORS = {"spell_attack_bonus": 3, "spell_save_dc": 11, "proficiency_bonus": 3}


# ============================================================================
# A. Declaration and data
# ============================================================================


def test_a1_shipped_summon_declarations() -> None:
    effects = _shipped_effects()
    assert effects["find_familiar"] == {
        "mode": "summon",
        "range": 10,
        "range_kind": "feet",
        "summon_can_attack": False,
        "summon_creature_types": ["celestial", "fey", "fiend"],
        "summon_dismiss_on": ["zero_hp"],
        "summon_form_pool": {"cr": "0", "creature_type": "beast"},
        "summon_initiative": "own",
        "summon_kind": "statblock",
        "summon_replaces": True,
        "target_count": 1,
        "target_scope": "self",
    }
    assert effects["find_steed"] == {
        "mode": "summon",
        "range": 30,
        "range_kind": "feet",
        "summon_creature_types": ["celestial", "fey", "fiend"],
        "summon_dismiss_on": ["zero_hp", "caster_death"],
        "summon_initiative": "linked_same_count",
        "summon_kind": "template",
        "summon_replaces": True,
        "summon_template": "otherworldly_steed",
        "target_count": 1,
        "target_scope": "self",
    }
    assert effects["summon_dragon"] == {
        "concentration": True,
        "condition_duration": "concentration",
        "mode": "summon",
        "range": 60,
        "range_kind": "feet",
        "resist_choice": ["acid", "cold", "fire", "lightning", "poison"],
        "summon_creature_types": ["dragon"],
        "summon_dismiss_on": ["zero_hp", "spell_end"],
        "summon_initiative": "linked_after",
        "summon_kind": "template",
        "summon_replaces": True,
        "summon_shares_resist": True,
        "summon_template": "draconic_spirit",
        "target_count": 1,
        "target_scope": "self",
    }


def test_a1_shipped_summon_effects_fit_the_summon_shape() -> None:
    effects = _shipped_effects()
    for spell in ("find_familiar", "find_steed", "summon_dragon"):
        _check_mode_shape(effects[spell], spell)
        shape = shape_of(effects[spell])
        assert shape.resolution is Resolution.AUTOMATIC
        assert shape.side is Side.ALLY
        assert shape.summon_target is True


def test_a1_summon_effects_normalize_to_a_summon_item() -> None:
    effects = _shipped_effects()
    assert normalize_spell_effect(effects["find_familiar"])[1] == [
        {"summon": {"kind": "statblock"}, "scope": "self"},
    ]
    assert normalize_spell_effect(effects["find_steed"])[1] == [
        {"summon": {"kind": "template"}, "scope": "self"},
    ]
    assert normalize_spell_effect(effects["summon_dragon"])[1] == [
        {
            "modifier": {"resistance_choice": ["acid", "cold", "fire", "lightning", "poison"]},
            "lifetime": {"duration": "concentration"},
            "upkeep": {"concentration": True},
            "scope": "self",
        },
        {
            "summon": {"kind": "template"},
            "lifetime": {"duration": "concentration"},
            "upkeep": {"concentration": True},
            "scope": "self",
        },
    ]


def _set(key, value):
    def mutate(effect: dict) -> None:
        effect[key] = value
    return mutate


def _drop(key):
    def mutate(effect: dict) -> None:
        effect.pop(key)
    return mutate


def _update(key, changes):
    def mutate(effect: dict) -> None:
        effect[key] = {**(effect.get(key) or {}), **changes}
    return mutate


def _dragon_without_shares(effect: dict) -> None:
    effect["summon_shares_resist"] = False
    effect.pop("resist_choice", None)


@pytest.mark.parametrize(
    ("spell", "mutator", "message"),
    [
        pytest.param(
            "find_familiar", _set("summon_kind", "weird"),
            "combat spell summon kind is invalid: find_familiar", id="kind-invalid",
        ),
        pytest.param(
            "find_familiar", _set("summon_template", "otherworldly_steed"),
            "combat spell summon statblock kind cannot declare a template: find_familiar",
            id="statblock-with-template",
        ),
        pytest.param(
            "find_steed", _set("summon_form_pool", {"creature_type": "beast", "cr": "0"}),
            "combat spell summon template kind cannot declare a form pool: find_steed",
            id="template-with-pool",
        ),
        pytest.param(
            "find_steed", _set("summon_template", "nope"),
            "combat spell summon template is not in the catalog: nope: find_steed",
            id="unknown-template",
        ),
        pytest.param(
            "find_familiar", _set("summon_form_pool", {"creature_type": "nonsense", "cr": "0"}),
            "combat spell summon form pool creature_type is invalid: find_familiar",
            id="pool-bad-creature-type",
        ),
        pytest.param(
            "find_familiar", _set("summon_form_pool", {"creature_type": "beast"}),
            "combat spell summon form pool must declare creature_type and cr: find_familiar",
            id="pool-missing-cr",
        ),
        pytest.param(
            "find_familiar", _set("summon_initiative", "everyone"),
            "combat spell summon initiative mode is invalid: find_familiar",
            id="initiative-mode",
        ),
        pytest.param(
            "find_familiar", _set("summon_can_attack", "no"),
            "combat spell summon can_attack must be a boolean: find_familiar",
            id="can-attack-not-bool",
        ),
        pytest.param(
            "find_familiar", _set("summon_dismiss_on", []),
            "combat spell summon dismiss causes are invalid: find_familiar",
            id="dismiss-empty",
        ),
        pytest.param(
            "find_familiar", _set("summon_dismiss_on", ["foo"]),
            "combat spell summon dismiss causes are invalid: find_familiar",
            id="dismiss-unknown-cause",
        ),
        pytest.param(
            "find_familiar", _set("summon_dismiss_on", ["zero_hp", "spell_end"]),
            "combat spell summon dismiss on spell_end requires concentration: find_familiar",
            id="spell-end-needs-concentration",
        ),
        pytest.param(
            "find_familiar", _set("summon_replaces", False),
            "combat spell summon multiple summons per caster are not supported yet: find_familiar",
            id="replaces-false",
        ),
        pytest.param(
            "find_familiar", _set("summon_shares_resist", "yes"),
            "combat spell summon shares_resist must be a boolean: find_familiar",
            id="shares-resist-not-bool",
        ),
        pytest.param(
            "find_familiar",
            lambda effect: effect.update(summon_shares_resist=True, resist_choice=["fire"]),
            "combat spell summon shared resistance needs a template: find_familiar",
            id="shares-resist-needs-template",
        ),
        pytest.param(
            "summon_dragon", _drop("resist_choice"),
            "combat spell summon shared resistance needs a resist_choice: summon_dragon",
            id="shares-resist-needs-choice",
        ),
        pytest.param(
            "summon_dragon", _set("resist_choice", ["fire", "cold"]),
            "combat spell summon resist_choice does not match the template resistances: "
            "summon_dragon",
            id="choice-mismatches-template",
        ),
        pytest.param(
            "find_familiar", _set("resist_choice", ["fire"]),
            "combat spell summon resist_choice is not valid without shared resistance: "
            "find_familiar",
            id="choice-without-shares",
        ),
        pytest.param(
            "find_familiar", _set("summon_creature_types", []),
            "combat spell summon creature types are invalid: find_familiar",
            id="creature-types-empty",
        ),
        pytest.param(
            "find_familiar", _set("summon_creature_types", ["nonsense"]),
            "combat spell summon creature types are invalid: find_familiar",
            id="creature-types-unknown",
        ),
        pytest.param(
            "find_familiar", _set("summon_creature_types", ["fey", "fey"]),
            "combat spell summon creature types are invalid: find_familiar",
            id="creature-types-duplicated",
        ),
        pytest.param(
            "find_steed", _set("summon_creature_types", ["dragon"]),
            "combat spell summon creature types are not covered by the template: find_steed",
            id="creature-types-not-covered",
        ),
        pytest.param(
            "find_familiar", _set("range_kind", "touch"),
            "combat spell summon range kind must be feet: find_familiar",
            id="range-kind",
        ),
        pytest.param(
            "find_familiar", _set("range", 0),
            "combat spell summon range must be a positive integer: find_familiar",
            id="range-zero",
        ),
        pytest.param(
            "find_familiar", _set("target_scope", "any"),
            "combat spell summon target scope must be self: find_familiar",
            id="target-scope",
        ),
        pytest.param(
            "find_familiar", _set("target_count", 2),
            "combat spell summon target count must be 1: find_familiar",
            id="target-count",
        ),
    ],
)
def test_a2_invalid_summon_declarations_are_rejected(spell, mutator, message) -> None:
    effect = _mutate_effect(spell, mutator)
    with pytest.raises(CombatCatalogError) as excinfo:
        validate_summon_declaration(effect, spell, _catalog().summon_templates)
    assert str(excinfo.value) == message


def test_a2_template_resist_type_requires_shared_resistance() -> None:
    effect = _mutate_effect("summon_dragon", _dragon_without_shares)
    with pytest.raises(CombatCatalogError) as excinfo:
        validate_summon_declaration(effect, "summon_dragon", _catalog().summon_templates)
    assert str(excinfo.value) == (
        "combat spell summon a template with summon_resist_type needs shared resistance: "
        "summon_dragon"
    )


def test_a2_mode_shape_rejects_summon_keys_outside_the_shape() -> None:
    extra = _mutate_effect("find_familiar", _set("summon_bogus", 1))
    with pytest.raises(CombatCatalogError) as excinfo:
        _check_mode_shape(extra, "find_familiar")
    assert str(excinfo.value) == (
        "combat spell summon_bogus is not part of the summon shape: find_familiar"
    )
    missing = _mutate_effect("find_familiar", _drop("summon_replaces"))
    with pytest.raises(CombatCatalogError) as excinfo:
        _check_mode_shape(missing, "find_familiar")
    assert str(excinfo.value) == "combat spell summon needs summon_replaces: find_familiar"


def test_a2_catalog_load_validates_the_summon_declaration() -> None:
    good = deepcopy(_shipped_effects()["find_familiar"])
    assert Dnd2024CombatCatalog.from_bundle(
        _bundle_with_effect("find_familiar", good),
    ).spell_effects["find_familiar"] == good
    bad = _mutate_effect("find_familiar", _set("summon_replaces", False))
    with pytest.raises(CombatCatalogError) as excinfo:
        Dnd2024CombatCatalog.from_bundle(_bundle_with_effect("find_familiar", bad))
    assert str(excinfo.value) == (
        "combat spell summon multiple summons per caster are not supported yet: find_familiar"
    )


# --- A3: template catalogue, derivation and validation ----------------------


def test_a3_shipped_templates_are_loaded() -> None:
    catalog = _catalog()
    assert sorted(catalog.summon_templates) == [
        "draconic_spirit", "giant_insect", "otherworldly_steed",
    ]
    steed = catalog.summon_templates["otherworldly_steed"]
    dragon = catalog.summon_templates["draconic_spirit"]
    assert template_needs_resist_type(steed) is False
    assert template_needs_resist_type(dragon) is True
    assert validate_template_catalog(BUNDLE)["draconic_spirit"] == dragon


@pytest.mark.parametrize(
    ("slot_level", "creature_type", "ac", "hp", "hit_dice", "speeds", "dice", "damage_type"),
    [
        (2, "celestial", 12, 25, "2d10", {"walk": 60}, "1d8+2", "radiant"),
        (2, "fey", 12, 25, "2d10", {"walk": 60}, "1d8+2", "psychic"),
        (2, "fiend", 12, 25, "2d10", {"walk": 60}, "1d8+2", "necrotic"),
        (4, "celestial", 14, 45, "4d10", {"walk": 60, "fly": 60}, "1d8+4", "radiant"),
        (4, "fey", 14, 45, "4d10", {"walk": 60, "fly": 60}, "1d8+4", "psychic"),
    ],
)
def test_a3_steed_derives_slot_scaled_stats(
    slot_level, creature_type, ac, hp, hit_dice, speeds, dice, damage_type,
) -> None:
    derived = derive_template_statblock(
        _template("otherworldly_steed"), slot_level=slot_level, caster=PALADIN_FACTORS,
        creature_type=creature_type, resist_type="",
    )
    assert derived == _steed_stat_block(
        ac=ac, hp=hp, hit_dice=hit_dice, speeds=speeds, dice=dice,
        creature_type=creature_type, damage_type=damage_type,
    )


@pytest.mark.parametrize(
    ("slot_level", "ac", "hp", "hit_dice", "dice", "rend_count"),
    [
        (5, 19, 50, "5d10", "1d6+9", 2),
        (9, 23, 90, "9d10", "1d6+13", 4),
    ],
)
def test_a3_dragon_derives_slot_scaled_stats(
    slot_level, ac, hp, hit_dice, dice, rend_count,
) -> None:
    derived = derive_template_statblock(
        _template("draconic_spirit"), slot_level=slot_level, caster=WIZARD_FACTORS,
        creature_type="dragon", resist_type="fire",
    )
    assert derived == _dragon_stat_block(
        ac=ac, hp=hp, hit_dice=hit_dice, dice=dice, rend_count=rend_count,
    )
    attack_ids = {item["id"] for item in derived["attacks"]}
    save_actions = {
        item["id"].lower(): item for item in derived["actions"]
        if item["kind"] == "save_action"
    }
    for action in derived["actions"]:
        if action["kind"] == "multiattack":
            validate_multiattack_action(action, "derived", attack_ids, save_actions)
        else:
            validate_save_action(action, "derived")


@pytest.mark.parametrize(
    ("template_id", "kwargs", "message"),
    [
        pytest.param(
            "draconic_spirit",
            {"slot_level": 4, "caster": WIZARD_FACTORS, "creature_type": "dragon",
             "resist_type": "fire"},
            "summon template draconic_spirit hp needs a spell slot of level 5 or higher",
            id="dragon-below-from-level",
        ),
        pytest.param(
            "draconic_spirit",
            {"slot_level": 0, "caster": WIZARD_FACTORS, "creature_type": "dragon",
             "resist_type": "fire"},
            "summon template draconic_spirit needs a positive spell slot level",
            id="slot-zero",
        ),
        pytest.param(
            "otherworldly_steed",
            {"slot_level": 2, "caster": PALADIN_FACTORS, "creature_type": "dragon",
             "resist_type": ""},
            "summon template otherworldly_steed cannot be summoned as dragon",
            id="steed-wrong-creature-type",
        ),
        pytest.param(
            "draconic_spirit",
            {"slot_level": 5, "caster": WIZARD_FACTORS, "creature_type": "dragon",
             "resist_type": "force"},
            "summon template draconic_spirit resist_type must be one of the template's "
            "resistances",
            id="dragon-resist-type-not-on-template",
        ),
        pytest.param(
            "draconic_spirit",
            {"slot_level": 5, "caster": WIZARD_FACTORS, "creature_type": "dragon",
             "resist_type": ""},
            "summon template draconic_spirit resist_type must be one of the template's "
            "resistances",
            id="dragon-resist-type-missing",
        ),
        pytest.param(
            "draconic_spirit",
            {"slot_level": 5, "creature_type": "dragon", "resist_type": "fire",
             "caster": {"spell_attack_bonus": 7, "spell_save_dc": 0, "proficiency_bonus": 4}},
            "summon template draconic_spirit needs a positive caster spell_save_dc",
            id="caster-missing-dc",
        ),
    ],
)
def test_a3_template_derivation_rejects_bad_inputs(template_id, kwargs, message) -> None:
    with pytest.raises(CombatCatalogError) as excinfo:
        derive_template_statblock(_template(template_id), **kwargs)
    assert str(excinfo.value) == message


def _template_field_mutation(template_id: str, mutator):
    entry = _template(template_id)
    mutator(entry)
    return entry


@pytest.mark.parametrize(
    ("template_id", "mutator", "message"),
    [
        pytest.param(
            "otherworldly_steed", _set("bogus", 1),
            "summon template otherworldly_steed has unknown field: bogus",
            id="unknown-field",
        ),
        pytest.param(
            "otherworldly_steed", _drop("name"),
            "summon template otherworldly_steed is missing field: name",
            id="missing-field",
        ),
        pytest.param(
            "otherworldly_steed", _update("armor_class", {"base": -1}),
            "summon template otherworldly_steed armor_class base must be a non-negative integer",
            id="negative-base",
        ),
        pytest.param(
            "otherworldly_steed", _update("hp", {"per_level": "x"}),
            "summon template otherworldly_steed hp per_level must be a non-negative integer",
            id="non-integer-per-level",
        ),
        pytest.param(
            "otherworldly_steed", _update("hp", {"hit_die": 7}),
            "summon template otherworldly_steed hp hit_die is invalid",
            id="hit-die",
        ),
        pytest.param(
            "otherworldly_steed", _update("armor_class", {"extra": 1}),
            "summon template otherworldly_steed armor_class linear formula is invalid",
            id="linear-extra-key",
        ),
        pytest.param(
            "otherworldly_steed", _update("hp", {"per_level": 101}),
            "summon template otherworldly_steed hp linear formula grows too fast",
            id="per-level-too-fast",
        ),
        pytest.param(
            "draconic_spirit", _update("armor_class", {"from_level": 0}),
            "summon template draconic_spirit armor_class from_level must be an integer >= 1",
            id="from-level-too-low",
        ),
        pytest.param(
            "otherworldly_steed", lambda entry: entry["abilities"].pop("cha"),
            "summon template otherworldly_steed abilities must name all six scores",
            id="abilities-missing",
        ),
        pytest.param(
            "otherworldly_steed",
            lambda entry: entry["attacks"][0]["damage"][0].update(dice="1d8+2"),
            "summon template otherworldly_steed otherworldly_slam attack damage dice must be "
            "bare dice",
            id="dice-with-modifier",
        ),
        pytest.param(
            "otherworldly_steed",
            lambda entry: entry["attacks"][0]["damage"][0].update(type="radiant"),
            "summon template otherworldly_steed otherworldly_slam attack damage needs exactly "
            "one of type or type_by_creature_type",
            id="both-damage-type-keys",
        ),
        pytest.param(
            "draconic_spirit",
            lambda entry: entry["actions"][0]["parts"][0].update(attack_id="bite"),
            "summon template draconic_spirit multiattack multiattack names an attack the "
            "template does not have",
            id="multiattack-unknown-attack",
        ),
        pytest.param(
            "draconic_spirit",
            lambda entry: entry["actions"][1].update(dc=15),
            "summon template draconic_spirit breath_weapon save action dc must be spell_save_dc",
            id="save-action-literal-dc",
        ),
        pytest.param(
            "draconic_spirit",
            lambda entry: entry["actions"][1]["damage"].update(half_on_success=False),
            "summon template draconic_spirit breath_weapon save action needs half_on_success "
            "to be true",
            id="save-action-no-half",
        ),
        pytest.param(
            "otherworldly_steed", _set("traits", [{"name": "Charge"}]),
            "summon template otherworldly_steed traits must be an empty list",
            id="traits-not-empty",
        ),
        pytest.param(
            "draconic_spirit", _update("speeds", {"fly": {"feet": 60, "min_slot_level": 0}}),
            "summon template draconic_spirit fly speed min_slot_level is out of range",
            id="speed-min-slot-level",
        ),
    ],
)
def test_a3_template_validation_rejects_bad_templates(template_id, mutator, message) -> None:
    entry = _template_field_mutation(template_id, mutator)
    with pytest.raises(CombatCatalogError) as excinfo:
        validate_template(entry, f"summon template {entry.get('id')}")
    assert str(excinfo.value) == message


# ============================================================================
# B. Placement and cast validation
# ============================================================================


def test_b1_grid_summon_lands_on_the_chosen_free_cell() -> None:
    engine, instance = _grid_combat()
    resolved = _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", target_cell={"x": 3, "y": 1},
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert len(created) == 1
    assert created[0]["placement"] == {"cell": {"x": 3, "y": 1}}
    assert _combat(instance)["spatial_position"][FAMILIAR] == {
        "x": 3, "y": 1, "footprint": {"w": 1, "h": 1},
    }
    assert _summons(instance)[FAMILIAR_ID]["derived"] == _bat_stat_block()


@pytest.mark.parametrize(
    ("spatial", "payload", "message"),
    [
        pytest.param(
            None, {"target_cell": {"x": 1, "y": 1}},
            "GRID_SUMMON_CELL_OCCUPIED: the summoner occupies that cell",
            id="caster-cell",
        ),
        pytest.param(
            {PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 3, "y": 1}},
            {"target_cell": {"x": 3, "y": 1}},
            "GRID_SUMMON_CELL_OCCUPIED: another creature occupies that cell",
            id="occupied-by-another",
        ),
        pytest.param(
            None, {"target_cell": {"x": 12, "y": 1}},
            "POSITION_OUT_OF_BOARD: token does not fit inside the board",
            id="outside-board",
        ),
        pytest.param(
            None, {"target_cell": {"x": 5, "y": 1}},
            "GRID_SUMMON_OUT_OF_RANGE: summon cell is 20 feet away, range is 10",
            id="out-of-range",
        ),
        pytest.param(
            None, {},
            "GRID_MOVE_TARGET_REQUIRED: grid move needs target_cell",
            id="missing-cell",
        ),
        pytest.param(
            None, {"summon_distance": 5, "target_cell": {"x": 3, "y": 1}},
            "a grid summon uses target_cell, not summon_distance",
            id="distance-on-grid",
        ),
    ],
)
def test_b1_grid_summon_rejects_bad_cells(spatial, payload, message) -> None:
    engine, instance = _grid_combat(spatial=spatial)
    error = _cast_error(
        engine, instance, spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", **payload,
    )
    assert error == message
    assert _summons(instance) == {}


def test_b1_precombat_summon_is_placed_next_to_its_owner_on_the_board() -> None:
    engine, instance = _instance(_paladin_sheet(5))
    record = {
        "summon_id": STEED_ID,
        "actor_id": STEED,
        "owner_actor_id": PLAYER,
        "source_spell_ref": "spell:find_steed",
        "effect_id": "find_steed",
        "summon_kind": "template",
        "form_ref": "",
        "template": "otherworldly_steed",
        "creature_type": "celestial",
        "slot_level": 2,
        "initiative_mode": "linked_same_count",
        "can_attack": True,
        "dismiss_on": ["zero_hp", "caster_death"],
        "derived": {
            "name": "Otherworldly Steed", "size": "large", "creature_type": "celestial",
            "armor_class": 12, "hp": 25, "max_hp": 25, "hit_dice": "2d10",
            "speeds": {"walk": 60}, "speed": 60,
            "abilities": {"str": 18, "dex": 12, "con": 14, "int": 6, "wis": 12, "cha": 8},
            "attacks": [], "actions": [], "traits": [],
        },
        "hp": 25,
        "max_hp": 25,
        "conditions": {},
        "usage": {},
    }
    _inject(engine, instance, [{
        "type": "dnd2024.summon.created",
        "summon_id": STEED_ID,
        "actor_id": STEED,
        "owner_actor_id": PLAYER,
        "source_spell_ref": "spell:find_steed",
        "effect_id": "find_steed",
        "record": record,
        "replaces": True,
        "placement": {"position": 10},
        "initiative": {
            "mode": "linked_same_count", "roll": 0, "modifier": 0, "total": 0,
            "joined_late": False,
        },
    }])
    assert list(_summons(instance)) == [STEED_ID]
    _start(
        engine, instance, positions={"gm": 5}, board=BOARD, spatial=GRID_SPATIAL,
        rolls=[3, 20, 2],
    )
    combat = _combat(instance)
    assert combat["spatial_position"][STEED] == {
        "x": 2, "y": 1, "footprint": {"w": 2, "h": 2},
    }
    assert combat["initiative"] == [ENEMY, PLAYER, STEED]
    assert combat["turn_slots"] == [
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 22, "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8, "kind": "normal"},
        {
            "slot_id": f"{STEED}#1", "actor_id": STEED, "initiative_total": 8,
            "kind": "linked", "follows_actor_id": PLAYER,
        },
    ]
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == STEED] == [{
        "actor_id": STEED, "kind": "summon", "modifier": 0, "roll": 0,
        "total": 8, "linked": True,
    }]


def test_b1_place_grid_summons_fails_when_no_free_cell_exists() -> None:
    record = {
        "summon_id": STEED_ID,
        "actor_id": STEED,
        "owner_actor_id": PLAYER,
        "initiative_mode": "linked_same_count",
        "derived": {"size": "large"},
    }
    with pytest.raises(CombatIntentError) as excinfo:
        place_grid_summons({STEED_ID: record}, BOARD, {ENEMY: {"x": 1, "y": 1}})
    assert str(excinfo.value) == (
        "GRID_SUMMON_NO_SPACE: the summoner has no starting position"
    )
    tiny = {"id": "scene:closet", "width": 2, "height": 2, "cell_size": 5,
            "distance_metric": "dnd2024", "walls": []}
    positions = {PLAYER: {"x": 0, "y": 0, "footprint": {"w": 1, "h": 1}}}
    with pytest.raises(CombatIntentError) as excinfo:
        place_grid_summons({STEED_ID: record}, tiny, positions)
    assert str(excinfo.value) == (
        "GRID_SUMMON_NO_SPACE: no free cell next to the summoner"
    )
    assert STEED not in positions


def test_b2_theater_summon_lands_at_owner_plus_distance() -> None:
    engine, instance = _wizard_combat()
    resolved = _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=7,
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created[0]["placement"] == {"position": 12}
    assert _combat(instance)["positions"][FAMILIAR] == 12
    _fresh_turn(engine, instance, PLAYER, refill_slot=1)
    _cast_ok(
        engine, instance, rolls=[6], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=-10,
    )
    assert _combat(instance)["positions"][FAMILIAR] == -5


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        pytest.param(
            {"summon_distance": 0}, "summon distance must be a non-zero integer",
            id="zero",
        ),
        pytest.param(
            {"summon_distance": "5"}, "summon distance must be a non-zero integer",
            id="string",
        ),
        pytest.param(
            {"summon_distance": True}, "summon distance must be a non-zero integer",
            id="bool",
        ),
        pytest.param(
            {}, "summon distance must be a non-zero integer", id="missing",
        ),
        pytest.param(
            {"summon_distance": 11}, "summon distance exceeds the spell range",
            id="over-range",
        ),
        pytest.param(
            {"summon_distance": -11}, "summon distance exceeds the spell range",
            id="over-range-negative",
        ),
        pytest.param(
            {"target_cell": {"x": 1, "y": 1}, "summon_distance": 5},
            "a summon target_cell is grid only", id="cell-on-theater",
        ),
    ],
)
def test_b2_theater_summon_rejects_bad_distances(payload, message) -> None:
    engine, instance = _wizard_combat()
    error = _cast_error(
        engine, instance, spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", **payload,
    )
    assert error == message


def test_b3_multi_type_summon_requires_a_listed_creature_type() -> None:
    engine, instance = _wizard_combat()
    missing = _cast_error(
        engine, instance, spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_distance=5,
    )
    assert missing == CREATURE_TYPE_ERROR
    wrong = _cast_error(
        engine, instance, spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="dragon", summon_distance=5,
    )
    assert wrong == CREATURE_TYPE_ERROR
    assert _summons(instance) == {}


def test_b3_single_type_summon_defaults_and_rejects_other_types() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        resist_type="fire", summon_distance=5,
    )
    record = _summons(instance)[DRAGON_ID]
    assert record["creature_type"] == "dragon"
    _fresh_turn(engine, instance, PLAYER, refill_slot=5)
    error = _cast_error(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="fey", resist_type="fire", summon_distance=5,
    )
    assert error == CREATURE_TYPE_ERROR


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"summon_creature_type": "fey"}, id="creature-type"),
        pytest.param({"summon_distance": 5}, id="distance"),
    ],
)
def test_b4_non_summon_spells_refuse_summon_only_fields(payload) -> None:
    engine, instance = _wizard_combat()
    error = _cast_error(
        engine, instance, spell="spell:magic_missile", slot=1,
        targets=[ENEMY], **payload,
    )
    assert error == "this spell does not summon"
    _fresh_turn(engine, instance, PLAYER)
    _cast_ok(
        engine, instance, spell="spell:magic_missile", slot=1,
        targets=[ENEMY], rolls=[3, 2],
    )


def test_b4_dragon_requires_and_checks_the_resist_type_choice() -> None:
    engine, instance = _wizard_combat()
    missing = _cast_error(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", summon_distance=5,
    )
    assert missing == "spell resist_type choice is required"
    unknown = _cast_error(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="force", summon_distance=5,
    )
    assert unknown == "spell resist_type choice is required"
    assert _summons(instance) == {}


def test_b5_only_the_owner_or_the_gm_can_command_a_summon() -> None:
    engine, instance = _party_wizard_combat()
    _goto_turn(engine, instance, ALLY)
    _fresh_turn(engine, instance, ALLY, refill_slot=1)
    _cast_ok(
        engine, instance, actor=ALLY, spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5, rolls=[9],
    )
    ally_summon = "summon:find_familiar:ally"
    _end_turn(engine, instance, ALLY)
    assert _current_actor(instance) == ally_summon

    _resolve_ok(
        engine, instance,
        _intent(instance, "dodge", actor_id=ally_summon, submitted_by="ally"),
    )
    _fresh_turn(engine, instance, ally_summon)
    rejected = _resolve_error(
        engine, instance,
        _intent(instance, "dodge", actor_id=ally_summon, submitted_by="bob"),
    )
    assert rejected == "you can only command your own summon"
    _fresh_turn(engine, instance, ally_summon)
    _resolve_ok(
        engine, instance,
        _intent(instance, "dodge", actor_id=ally_summon, submitted_by="gm"),
    )
    with pytest.raises(CombatIntentError) as excinfo:
        validate_summon_command(instance, "find_familiar:nobody", "gm", "gm")
    assert str(excinfo.value) == "summon actor does not exist"


def test_b5_a_companion_owned_summon_is_commanded_by_the_gm_only() -> None:
    engine, instance = _wizard_combat()
    actor = "summon:find_familiar:mira"
    record = {
        "summon_id": "find_familiar:mira",
        "actor_id": actor,
        "owner_actor_id": "companion:mira",
        "source_spell_ref": "spell:find_familiar",
        "effect_id": "find_familiar",
        "summon_kind": "statblock",
        "form_ref": "bat",
        "template": "",
        "creature_type": "fey",
        "slot_level": 1,
        "initiative_mode": "own",
        "can_attack": False,
        "dismiss_on": ["zero_hp"],
        "derived": _bat_stat_block(),
        "hp": 1,
        "max_hp": 1,
        "conditions": {},
        "usage": {},
    }
    _inject(engine, instance, [{
        "type": "dnd2024.summon.created",
        "summon_id": "find_familiar:mira",
        "actor_id": actor,
        "owner_actor_id": "companion:mira",
        "source_spell_ref": "spell:find_familiar",
        "effect_id": "find_familiar",
        "record": record,
        "replaces": True,
        "placement": {"position": 10},
        "initiative": {"mode": "own", "roll": 15, "modifier": 2, "total": 17,
                       "joined_late": True},
    }])
    _fresh_turn(engine, instance, actor)
    _resolve_ok(engine, instance, _intent(instance, "dodge", actor_id=actor))
    for submitter in ("ally", "mira"):
        _fresh_turn(engine, instance, actor)
        error = _resolve_error(
            engine, instance,
            _intent(instance, "dodge", actor_id=actor, submitted_by=submitter),
        )
        assert error == "you can only command your own summon"


def _apply_condition(engine, instance, actor_id: str, condition: str, *, remove: bool = False) -> None:
    version = _version(instance)
    if remove:
        event = {
            "type": "condition.removed", "target_id": actor_id,
            "condition": condition, "reason": "test",
        }
    else:
        event = {
            "type": "condition.applied", "target_id": actor_id,
            "condition": condition, "duration": "combat",
        }
    _inject(engine, instance, [event])


def test_b6_an_incapacitated_owner_cannot_command_its_summon() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    _goto_turn(engine, instance, DRAGON)
    _apply_condition(engine, instance, PLAYER, "incapacitated")
    error = _resolve_error(
        engine, instance,
        _intent(instance, "attack", actor_id=DRAGON, target_id=ENEMY, attack_id="rend"),
    )
    assert error == "an incapacitated owner cannot command its summon"
    # 失能不能下令 = 没有动作；移动（躲避）与结束回合仍属于这个回合本身。
    _resolve_ok(
        engine, instance,
        _intent(instance, "move", actor_id=DRAGON, distance=5),
    )
    _end_turn(engine, instance, DRAGON)
    assert _current_actor(instance) != DRAGON
    _fresh_turn(engine, instance, DRAGON)
    assert _resolve_error(
        engine, instance, _intent(instance, "dodge", actor_id=DRAGON),
    ) == "an incapacitated owner cannot command its summon"
    _apply_condition(engine, instance, PLAYER, "incapacitated", remove=True)
    _resolve_ok(engine, instance, _intent(instance, "dodge", actor_id=DRAGON))


def test_b6_gm_submission_does_not_bypass_the_owner_gate() -> None:
    engine, instance = _party_wizard_combat()
    _goto_turn(engine, instance, ALLY)
    _fresh_turn(engine, instance, ALLY, refill_slot=1)
    _cast_ok(
        engine, instance, actor=ALLY, spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5, rolls=[9],
    )
    ally_summon = "summon:find_familiar:ally"
    _end_turn(engine, instance, ALLY)
    assert _current_actor(instance) == ally_summon
    _apply_condition(engine, instance, ALLY, "stunned")
    for submitter in ("ally", "gm"):
        _fresh_turn(engine, instance, ally_summon)
        error = _resolve_error(
            engine, instance,
            _intent(instance, "dodge", actor_id=ally_summon, submitted_by=submitter),
        )
        assert error == "an incapacitated owner cannot command its summon"
    _fresh_turn(engine, instance, ally_summon)
    _resolve_ok(engine, instance, _intent(instance, "end_turn", actor_id=ally_summon))


def test_b6_automatic_summon_turn_ends_when_owner_is_incapacitated() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    _goto_turn(engine, instance, DRAGON)
    before = engine.next_automatic_intent(instance)
    assert before is not None and before["type"] != "end_turn"
    _apply_condition(engine, instance, PLAYER, "incapacitated")
    after = engine.next_automatic_intent(instance)
    assert after is not None
    assert after["actor_id"] == DRAGON
    assert after["type"] == "end_turn"
    _resolve_ok(engine, instance, after)


# ============================================================================
# C. find_familiar end to end
# ============================================================================


def test_c1_familiar_cast_records_the_bat_and_shows_it_as_a_party_actor() -> None:
    engine, instance = _wizard_combat()
    resolved = _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created == [{
        "type": "dnd2024.summon.created",
        "summon_id": FAMILIAR_ID,
        "actor_id": FAMILIAR,
        "owner_actor_id": PLAYER,
        "source_spell_ref": "spell:find_familiar",
        "effect_id": "find_familiar",
        "record": _bat_record(),
        "replaces": True,
        "placement": {"position": 10},
        "initiative": {
            "mode": "own", "roll": 11, "modifier": 2, "total": 13, "joined_late": True,
        },
    }]
    assert _summons(instance)[FAMILIAR_ID] == _bat_record()

    view = _view(engine, instance, FAMILIAR)
    assert view["kind"] == "summon"
    assert view["side"] == "party"
    assert view["name"] == "Bat"
    assert view["hp"] == 1
    assert view["max_hp"] == 1
    assert view["armor_class"] == 12
    assert view["creature_type"] == "fey"
    assert view["size"] == "small"
    assert view["speed"] == 30
    assert view["speeds"] == {"walk": 5, "fly": 30}
    assert view["can_attack"] is False
    assert view["summon_kind"] == "statblock"
    assert view["summon_id"] == FAMILIAR_ID
    assert view["owner_actor_id"] == PLAYER
    assert view["attacks"] == _bat_stat_block()["attacks"]

    targets = engine._all_targets(instance, _combat(instance))
    assert targets == [
        {
            "actor_id": PLAYER, "kind": "player", "side": "party", "hp": 47,
            "max_hp": 47, "position": 5, "name": "Hero", "is_dead": False,
            "conditions": {},
        },
        {
            "actor_id": FAMILIAR, "kind": "summon", "side": "party",
            "owner_actor_id": PLAYER, "source_spell_ref": "spell:find_familiar",
            "hp": 1, "max_hp": 1, "position": 10, "name": "Bat", "is_dead": False,
            "conditions": {},
        },
        {
            "actor_id": ENEMY, "kind": "enemy", "side": "enemy", "hp": 100,
            "max_hp": 100, "position": 30, "name": "Goblin", "is_dead": False,
            "conditions": {},
        },
    ]


def test_c2_mid_battle_creation_joins_the_order_right_after_the_caster() -> None:
    engine, instance = _party_wizard_combat()
    # Turn order at start: gm 20, ally 10, enemy 4.  The caster acts first, so
    # "index turn_index + 1" and "append at the end" are different answers.
    assert _current_actor(instance) == PLAYER
    resolved = _cast_ok(
        engine, instance, rolls=[9], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created[0]["initiative"] == {
        "mode": "own", "roll": 9, "modifier": 2, "total": 11, "joined_late": True,
    }
    combat = _combat(instance)
    assert combat["initiative"] == [PLAYER, ALLY, ENEMY, FAMILIAR]
    assert combat["initiative_rolls"][-1] == {
        "actor_id": FAMILIAR, "kind": "summon", "roll": 9, "modifier": 2,
        "total": 11, "joined_late": True,
    }
    assert combat["turn_slots"] == [
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 20,
         "kind": "normal"},
        {"slot_id": f"{FAMILIAR}#1", "actor_id": FAMILIAR, "initiative_total": 11,
         "kind": "normal"},
        {"slot_id": f"{ALLY}#1", "actor_id": ALLY, "initiative_total": 10,
         "kind": "normal"},
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 4,
         "kind": "normal"},
    ]
    assert combat["turn_index"] == 0
    assert _current_actor(instance) == PLAYER


def test_c3_familiar_cannot_attack_and_its_automatic_turn_is_dodge() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    _goto_turn(engine, instance, FAMILIAR)
    assert _current_actor(instance) == FAMILIAR

    available = engine.available_intents(instance, "gm")
    assert [item["type"] for item in available] == [
        "combat.message", "dash", "dodge", "disengage", "hide", "move",
        "end_turn", "combat.end",
    ]
    auto = engine.next_automatic_intent(instance)
    assert auto is not None
    assert auto["actor_id"] == FAMILIAR
    assert auto["type"] == "dodge"
    assert auto["intent_id"].endswith(":dodge")

    attack = _resolve_error(
        engine, instance,
        _intent(instance, "attack", actor_id=FAMILIAR, target_id=ENEMY,
                attack_id="bite-0"),
    )
    assert attack == "the summon cannot attack"
    multiattack = _resolve_error(
        engine, instance,
        _intent(instance, "multiattack", actor_id=FAMILIAR, target_id=ENEMY,
                action_id="multiattack"),
    )
    assert multiattack == "the summon cannot attack"
    _resolve_ok(engine, instance, _intent(instance, "dodge", actor_id=FAMILIAR))


def test_c4_enemy_kills_the_familiar_and_turn_advance_skips_the_retired_slot() -> None:
    engine, instance = _wizard_combat(enemies=[goblin(position=10, hp=100)])
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    assert _combat(instance)["positions"][FAMILIAR] == 10
    _fresh_turn(engine, instance, ENEMY)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "attack", actor_id=ENEMY, target_id=FAMILIAR,
                attack_id="scimitar"),
        [15, 3],
    )
    checks = [
        event for event in events
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    ]
    assert checks[0]["target_id"] == FAMILIAR
    assert checks[0]["total"] == 19
    assert checks[0]["success"] is True
    hits = _hp_events(events, FAMILIAR)
    assert len(hits) == 1
    assert hits[0]["delta"] == -5
    assert hits[0]["amount"] == 5
    assert hits[0]["damage_type"] == "slashing"

    combat = _combat(instance)
    assert _summons(instance) == {}
    assert combat["initiative"] == [ENEMY, PLAYER]
    assert combat["positions"] == {PLAYER: 5, ENEMY: 10}
    assert FAMILIAR not in combat["reactions"]
    assert combat["turn_slots"] == [
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 22,
         "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
        {"slot_id": f"{FAMILIAR}#1", "actor_id": FAMILIAR, "initiative_total": 13,
         "kind": "normal", "retired": True},
    ]
    with pytest.raises(CombatIntentError) as excinfo:
        _view(engine, instance, FAMILIAR)
    assert str(excinfo.value) == "summon actor does not exist"

    # The clock is on the enemy (slot 0); ending its turn reaches the player
    # (slot 1), then the retired slot 2 is skipped and the round wraps to 0.
    advanced = _end_turn(engine, instance, ENEMY)
    assert "dnd2024.turn.advanced" in [event["type"] for event in advanced]
    assert _current_actor(instance) == PLAYER
    assert _combat(instance)["round"] == 1
    wrapped = _end_turn(engine, instance, PLAYER)
    assert "dnd2024.turn.advanced" in [event["type"] for event in wrapped]
    assert _current_actor(instance) == ENEMY
    assert _combat(instance)["turn_index"] == 0
    assert _combat(instance)["round"] == 2


def test_c5_recasting_the_familiar_replaces_form_type_and_position() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    _fresh_turn(engine, instance, PLAYER, refill_slot=1)
    resolved = _cast_ok(
        engine, instance, rolls=[4], spell="spell:find_familiar", slot=1,
        form_ref="badger", summon_creature_type="celestial", summon_distance=-5,
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert len(created) == 1
    assert created[0]["replaces"] is True
    assert created[0]["placement"] == {"position": 0}

    assert list(_summons(instance)) == [FAMILIAR_ID]
    record = _summons(instance)[FAMILIAR_ID]
    assert record["form_ref"] == "badger"
    assert record["creature_type"] == "celestial"
    assert record["slot_level"] == 1
    assert record["summon_kind"] == "statblock"
    assert record["hp"] == 5
    assert record["max_hp"] == 5
    assert record["derived"]["name"] == "Badger"
    assert record["derived"]["size"] == "small"
    combat = _combat(instance)
    assert combat["positions"][FAMILIAR] == 0
    assert combat["initiative"].count(FAMILIAR) == 1
    assert combat["turn_slots"] == [
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 22,
         "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
        {"slot_id": f"{FAMILIAR}#1", "actor_id": FAMILIAR, "initiative_total": 13,
         "kind": "normal"},
    ]
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == FAMILIAR] == [{
        "actor_id": FAMILIAR, "roll": 11, "modifier": 2, "total": 13,
        "kind": "summon", "joined_late": True,
    }]


def test_c6_familiar_survives_combat_end_and_rejoins_the_next_combat() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    _resolve_ok(engine, instance, _intent(instance, "combat.end"))
    assert _combat(instance)["status"] == "ended"
    assert list(_summons(instance)) == [FAMILIAR_ID]

    fresh = {**goblin(position=30, hp=100), "id": "goblin-2"}
    _start(engine, instance, enemies=[fresh], rolls=[3, 20, 2, 15])
    combat = _combat(instance)
    assert combat["initiative"] == ["enemy:goblin-2", PLAYER, FAMILIAR]
    assert combat["turn_slots"] == [
        {"slot_id": "enemy:goblin-2#1", "actor_id": "enemy:goblin-2",
         "initiative_total": 22, "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
        {"slot_id": f"{FAMILIAR}#1", "actor_id": FAMILIAR, "initiative_total": 4,
         "kind": "normal"},
    ]
    assert combat["positions"] == {
        PLAYER: 5, "enemy:goblin-2": 30, FAMILIAR: 5,
    }
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == FAMILIAR] == [{
        "actor_id": FAMILIAR, "kind": "summon", "modifier": 2, "roll": 2, "total": 4,
    }]


def test_c7_invalid_forms_and_template_form_ref_are_rejected() -> None:
    engine, instance = _wizard_combat()
    _fresh_turn(engine, instance, PLAYER, refill_slot=1)
    outside_pool = _cast_error(
        engine, instance, spell="spell:find_familiar", slot=1,
        form_ref="wolf", summon_creature_type="fey", summon_distance=5,
    )
    assert outside_pool == "the chosen form is not in this summon's form pool"
    unknown = _cast_error(
        engine, instance, spell="spell:find_familiar", slot=1,
        form_ref="nope", summon_creature_type="fey", summon_distance=5,
    )
    assert unknown == "unknown form reference: 'nope'"
    missing = _cast_error(
        engine, instance, spell="spell:find_familiar", slot=1,
        summon_creature_type="fey", summon_distance=5,
    )
    assert missing == "a summoned form needs a form_ref"
    _fresh_turn(engine, instance, PLAYER, refill_slot=5)
    template_ref = _cast_error(
        engine, instance, spell="spell:summon_dragon", slot=5,
        form_ref="bat", summon_creature_type="dragon", resist_type="fire",
        summon_distance=5,
    )
    assert template_ref == "a template summon does not take a form_ref"
    assert _summons(instance) == {}


def test_c7_familiar_can_be_damaged_and_healed_within_its_maximum() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="badger", summon_creature_type="fey", summon_distance=5,
    )
    assert _summons(instance)[FAMILIAR_ID]["hp"] == 5
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": FAMILIAR,
        "delta": -3, "amount": 3, "source_actor_id": ENEMY,
    }])
    assert _summons(instance)[FAMILIAR_ID]["hp"] == 2
    assert _view(engine, instance, FAMILIAR)["hp"] == 2
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": FAMILIAR,
        "delta": 2, "amount": 2, "healing": True, "source_actor_id": PLAYER,
    }])
    assert _summons(instance)[FAMILIAR_ID]["hp"] == 4
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": FAMILIAR,
        "delta": 10, "amount": 10, "healing": True, "source_actor_id": PLAYER,
    }])
    assert _summons(instance)[FAMILIAR_ID]["hp"] == 5


def test_c7_temp_hp_spell_is_refused_on_a_summon() -> None:
    effect = {
        "mode": "temp_hp", "range_kind": "feet", "range": 30, "target_count": 1,
        "temp_hp": "2d4+4",
    }
    engine, instance = _instance(
        _wizard_sheet(9), bundle=_bundle_with_effect("mage_armor", effect),
    )
    _start(engine, instance)
    _fresh_turn(engine, instance, PLAYER)
    _cast_ok(
        engine, instance, rolls=[11], spell="spell:find_familiar", slot=1,
        form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    _fresh_turn(engine, instance, PLAYER, refill_slot=1)
    refused = _cast_error(
        engine, instance, spell="spell:mage_armor", slot=1, targets=[FAMILIAR],
        rolls=[3, 3],
    )
    assert refused == "a summoned creature cannot gain temporary hit points"
    _cast_ok(
        engine, instance, spell="spell:mage_armor", slot=1, targets=[PLAYER],
        rolls=[3, 3],
    )


# ============================================================================
# D. find_steed end to end
# ============================================================================


@pytest.mark.parametrize(
    ("slot_level", "creature_type", "ac", "hp", "hit_dice", "speeds", "dice",
     "damage_type"),
    [
        pytest.param(2, "celestial", 12, 25, "2d10", {"walk": 60}, "1d8+2", "radiant",
                     id="slot2-celestial"),
        pytest.param(2, "fey", 12, 25, "2d10", {"walk": 60}, "1d8+2", "psychic",
                     id="slot2-fey"),
        pytest.param(2, "fiend", 12, 25, "2d10", {"walk": 60}, "1d8+2", "necrotic",
                     id="slot2-fiend"),
        pytest.param(4, "fey", 14, 45, "4d10", {"walk": 60, "fly": 60}, "1d8+4",
                     "psychic", id="slot4-fey"),
    ],
)
def test_d1_steed_cast_derives_slot_scaled_stats(
    slot_level, creature_type, ac, hp, hit_dice, speeds, dice, damage_type,
) -> None:
    engine, instance = _paladin_combat()
    _fresh_turn(engine, instance, PLAYER, refill_slot=slot_level)
    _cast_ok(
        engine, instance, spell="spell:find_steed", slot=slot_level,
        summon_creature_type=creature_type, summon_distance=5,
    )
    record = _summons(instance)[STEED_ID]
    assert record["summon_kind"] == "template"
    assert record["template"] == "otherworldly_steed"
    assert record["form_ref"] == ""
    assert record["creature_type"] == creature_type
    assert record["slot_level"] == slot_level
    assert record["initiative_mode"] == "linked_same_count"
    assert record["can_attack"] is True
    assert record["dismiss_on"] == ["zero_hp", "caster_death"]
    assert record["hp"] == hp
    assert record["max_hp"] == hp
    assert record["derived"] == _steed_stat_block(
        ac=ac, hp=hp, hit_dice=hit_dice, speeds=speeds, dice=dice,
        creature_type=creature_type, damage_type=damage_type,
    )
    view = _view(engine, instance, STEED)
    assert view["kind"] == "summon"
    assert view["side"] == "party"
    assert view["name"] == "Otherworldly Steed"
    assert view["hp"] == hp
    assert view["max_hp"] == hp
    assert view["armor_class"] == ac
    assert view["speed"] == 60
    assert view["speeds"] == speeds
    assert view["size"] == "large"
    assert view["can_attack"] is True
    assert view["summon_kind"] == "template"
    assert view["summon_id"] == STEED_ID
    assert view["owner_actor_id"] == PLAYER


def test_d2_steed_shares_the_owners_turn_and_rolls_nothing() -> None:
    engine, instance = _party_paladin_combat()
    assert _current_actor(instance) == PLAYER
    resolved = _cast_ok(
        engine, instance, spell="spell:find_steed", slot=2,
        summon_creature_type="celestial", summon_distance=5,
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created[0]["initiative"] == {
        "mode": "linked_same_count", "roll": 0, "modifier": 0, "total": 20,
        "joined_late": True,
    }
    assert created[0]["placement"] == {"position": 10}
    combat = _combat(instance)
    assert combat["initiative"] == [PLAYER, ALLY, ENEMY, STEED]
    assert combat["turn_slots"] == [
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 20,
         "kind": "normal"},
        {"slot_id": f"{STEED}#1", "actor_id": STEED, "initiative_total": 20,
         "kind": "linked", "follows_actor_id": PLAYER},
        {"slot_id": f"{ALLY}#1", "actor_id": ALLY, "initiative_total": 10,
         "kind": "normal"},
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 4,
         "kind": "normal"},
    ]
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == STEED] == [{
        "actor_id": STEED, "roll": 0, "modifier": 0, "total": 20, "kind": "summon",
        "linked": True, "joined_late": True,
    }]


def test_d3_caster_death_dismisses_the_steed_but_not_the_familiar() -> None:
    engine, instance = _paladin_combat()
    _cast_ok(
        engine, instance, spell="spell:find_steed", slot=2,
        summon_creature_type="fey", summon_distance=5,
    )
    _inject(engine, instance, [{
        "type": "dnd2024.death_save.resolved", "actor_id": PLAYER,
        "successes": 0, "failures": 1,
    }])
    assert list(_summons(instance)) == [STEED_ID]
    _inject(engine, instance, [{
        "type": "dnd2024.death_save.resolved", "actor_id": PLAYER,
        "successes": 0, "failures": 3, "dead": True,
    }])
    assert _summons(instance) == {}
    combat = _combat(instance)
    assert combat["initiative"] == [ENEMY, PLAYER]
    assert STEED not in combat["positions"]
    assert STEED not in combat["reactions"]
    assert combat["turn_slots"][-1] == {
        "slot_id": f"{STEED}#1", "actor_id": STEED, "initiative_total": 8,
        "kind": "linked", "follows_actor_id": PLAYER, "retired": True,
    }

    wizard_engine, wizard_instance = _wizard_combat()
    _cast_ok(
        wizard_engine, wizard_instance, rolls=[11], spell="spell:find_familiar",
        slot=1, form_ref="bat", summon_creature_type="fey", summon_distance=5,
    )
    _inject(wizard_engine, wizard_instance, [{
        "type": "dnd2024.death_save.resolved", "actor_id": PLAYER,
        "successes": 0, "failures": 3, "dead": True,
    }])
    assert list(_summons(wizard_instance)) == [FAMILIAR_ID]
    wizard_combat = _combat(wizard_instance)
    assert wizard_combat["initiative"] == [ENEMY, PLAYER, FAMILIAR]
    assert all(not slot.get("retired") for slot in wizard_combat["turn_slots"])


def test_d4_recasting_the_steed_upgrades_stats_and_keeps_one_linked_slot() -> None:
    engine, instance = _paladin_combat()
    _cast_ok(
        engine, instance, spell="spell:find_steed", slot=2,
        summon_creature_type="celestial", summon_distance=5,
    )
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": STEED,
        "delta": -5, "amount": 5, "source_actor_id": ENEMY,
    }])
    assert _summons(instance)[STEED_ID]["hp"] == 20
    _fresh_turn(engine, instance, PLAYER, refill_slot=4)
    resolved = _cast_ok(
        engine, instance, spell="spell:find_steed", slot=4,
        summon_creature_type="celestial", summon_distance=10,
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created[0]["replaces"] is True
    assert created[0]["placement"] == {"position": 15}
    assert list(_summons(instance)) == [STEED_ID]
    record = _summons(instance)[STEED_ID]
    assert record["slot_level"] == 4
    assert record["creature_type"] == "celestial"
    assert record["hp"] == 45
    assert record["max_hp"] == 45
    assert record["derived"] == _steed_stat_block(
        ac=14, hp=45, hit_dice="4d10", speeds={"walk": 60, "fly": 60},
        dice="1d8+4", creature_type="celestial", damage_type="radiant",
    )
    combat = _combat(instance)
    assert combat["positions"][STEED] == 15
    assert combat["initiative"].count(STEED) == 1
    assert combat["turn_slots"] == [
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 22,
         "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
        {"slot_id": f"{STEED}#1", "actor_id": STEED, "initiative_total": 8,
         "kind": "linked", "follows_actor_id": PLAYER},
    ]
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == STEED] == [{
        "actor_id": STEED, "roll": 0, "modifier": 0, "total": 8, "kind": "summon",
        "linked": True, "joined_late": True,
    }]


def test_d5_steed_rejoins_the_next_combat_attached_to_its_owner() -> None:
    engine, instance = _paladin_combat()
    _cast_ok(
        engine, instance, spell="spell:find_steed", slot=2,
        summon_creature_type="fey", summon_distance=5,
    )
    _resolve_ok(engine, instance, _intent(instance, "combat.end"))
    assert _combat(instance)["status"] == "ended"
    assert list(_summons(instance)) == [STEED_ID]

    fresh = {**goblin(position=30, hp=100), "id": "goblin-2"}
    _start(engine, instance, enemies=[fresh], rolls=[3, 20, 2, 15])
    combat = _combat(instance)
    assert combat["initiative"] == ["enemy:goblin-2", PLAYER, STEED]
    assert combat["turn_slots"] == [
        {"slot_id": "enemy:goblin-2#1", "actor_id": "enemy:goblin-2",
         "initiative_total": 22, "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
        {"slot_id": f"{STEED}#1", "actor_id": STEED, "initiative_total": 8,
         "kind": "linked", "follows_actor_id": PLAYER},
    ]
    assert combat["positions"] == {PLAYER: 5, "enemy:goblin-2": 30, STEED: 5}
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == STEED] == [{
        "actor_id": STEED, "kind": "summon", "modifier": 0, "roll": 0, "total": 8,
        "linked": True,
    }]
    # 主人先攻在前：linked 槽必须紧跟主人，而不是追加到末尾。
    _resolve_ok(engine, instance, _intent(instance, "combat.end"))
    _start(engine, instance, enemies=[fresh], rolls=[20, 3, 2, 15])
    combat = _combat(instance)
    assert combat["turn_slots"] == [
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 25,
         "kind": "normal"},
        {"slot_id": f"{STEED}#1", "actor_id": STEED, "initiative_total": 25,
         "kind": "linked", "follows_actor_id": PLAYER},
        {"slot_id": "enemy:goblin-2#1", "actor_id": "enemy:goblin-2",
         "initiative_total": 5, "kind": "normal"},
    ]


# ============================================================================
# E. summon_dragon end to end
# ============================================================================


def test_e1_dragon_cast_records_the_l5_stat_block_in_record_and_view() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    expected_block = _dragon_stat_block(
        ac=19, hp=50, hit_dice="5d10", dice="1d6+9", rend_count=2,
    )
    record = _summons(instance)[DRAGON_ID]
    assert record["summon_id"] == DRAGON_ID
    assert record["actor_id"] == DRAGON
    assert record["owner_actor_id"] == PLAYER
    assert record["source_spell_ref"] == "spell:summon_dragon"
    assert record["effect_id"] == "summon_dragon"
    assert record["summon_kind"] == "template"
    assert record["form_ref"] == ""
    assert record["template"] == "draconic_spirit"
    assert record["creature_type"] == "dragon"
    assert record["slot_level"] == 5
    assert record["initiative_mode"] == "linked_after"
    assert record["can_attack"] is True
    assert record["dismiss_on"] == ["zero_hp", "spell_end"]
    assert record["hp"] == 50
    assert record["max_hp"] == 50
    assert record["conditions"] == {}
    assert record["usage"] == {}
    assert record["derived"] == expected_block

    view = _view(engine, instance, DRAGON)
    assert view["kind"] == "summon"
    assert view["side"] == "party"
    assert view["name"] == "Draconic Spirit"
    assert view["hp"] == 50
    assert view["max_hp"] == 50
    assert view["armor_class"] == 19
    assert view["speed"] == 60
    assert view["speeds"] == {"walk": 30, "fly": 60, "swim": 30}
    assert view["size"] == "large"
    assert view["creature_type"] == "dragon"
    assert view["can_attack"] is True
    assert view["summon_kind"] == "template"
    assert view["summon_id"] == DRAGON_ID
    assert view["owner_actor_id"] == PLAYER
    assert view["attacks"] == expected_block["attacks"]
    assert view["actions"] == expected_block["actions"]


def test_e2_cast_applies_energy_resistant_then_creates_the_dragon() -> None:
    engine, instance = _wizard_combat()
    resolved = _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    events = _events(resolved)
    assert [event["type"] for event in events] == [
        "intent.submitted",
        "dnd2024.action.spent",
        "dnd2024.spell.slot_spent",
        "dnd2024.concentration.started",
        "dnd2024.spell.cast",
        "condition.applied",
        "dnd2024.summon.created",
    ]
    assert _of_type(events, "condition.applied") == [{
        "type": "condition.applied",
        "target_id": PLAYER,
        "condition": "energy_resistant",
        "duration": "concentration",
        "source_actor_id": PLAYER,
        "concentration_owner": PLAYER,
        "source_spell_ref": "spell:summon_dragon",
        "source_spell_level": 5,
        "resist_damage_types": ["fire"],
    }]
    caster = _view(engine, instance, PLAYER)
    assert caster["conditions"] == {
        "energy_resistant": _energy_resistant_condition("fire"),
    }
    record = _summons(instance)[DRAGON_ID]
    assert record["conditions"] == {}
    assert record["derived"]["attacks"][0]["damage"] == [
        {"dice": "1d6+9", "type": "piercing"},
    ]


def _spark_enemy(enemy_id: str, action_id: str, damage_type: str) -> dict:
    return {
        "id": enemy_id, "name": "Spark", "hp": 60, "armor_class": 12,
        "speed": 40, "position": 5, "initiative_modifier": 2, "size": "medium",
        "abilities": {"str": 10, "dex": 12, "con": 12, "int": 3, "wis": 12, "cha": 6},
        "saving_throws": {},
        "attacks": [],
        "actions": [
            {
                "id": action_id, "name": action_id.title(), "kind": "save_action",
                "ability": "dex", "dc": 30,
                "on_fail": [{"damage": [{"dice": "1d10", "type": damage_type}]}],
            },
        ],
        "proficiency_bonus": 2,
    }


def test_e2_energy_resistant_halves_only_the_chosen_damage_type() -> None:
    engine, instance = _wizard_combat(
        enemies=[
            _spark_enemy("beast-1", "flame", "fire"),
            _spark_enemy("beast-2", "frost", "cold"),
        ],
        rolls=(3, 5, 2, 15),
    )
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    _fresh_turn(engine, instance, "enemy:beast-1")
    fire_events = _resolve_ok(
        engine, instance,
        _intent(instance, "save_action", actor_id="enemy:beast-1",
                target_ids=[PLAYER], action_id="flame"),
        [2, 8],
    )
    damage = _hp_events(fire_events, PLAYER)
    assert damage == [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": PLAYER,
        "delta": -4,
        "amount": 4,
        "damage_type": "fire",
        "critical": False,
        "rolls": [8],
        "resisted": True,
        "resistance": "energy_resistant",
        "source_actor_id": "enemy:beast-1",
    }]
    _fresh_turn(engine, instance, "enemy:beast-2")
    cold_events = _resolve_ok(
        engine, instance,
        _intent(instance, "save_action", actor_id="enemy:beast-2",
                target_ids=[PLAYER], action_id="frost"),
        [2, 8],
    )
    cold = _hp_events(cold_events, PLAYER)
    assert cold == [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": PLAYER,
        "delta": -8,
        "amount": 8,
        "damage_type": "cold",
        "critical": False,
        "rolls": [8],
        "source_actor_id": "enemy:beast-2",
    }]
    assert "resisted" not in cold[0]


def test_e3_linked_after_dragon_slot_follows_the_caster_and_copies_total() -> None:
    engine, instance = _party_wizard_combat()
    resolved = _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    created = _of_type(_events(resolved), "dnd2024.summon.created")
    assert created[0]["initiative"] == {
        "mode": "linked_after", "roll": 0, "modifier": 0, "total": 20,
        "joined_late": True,
    }
    combat = _combat(instance)
    assert combat["initiative"] == [PLAYER, ALLY, ENEMY, DRAGON]
    assert combat["turn_slots"] == [
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 20,
         "kind": "normal"},
        {"slot_id": f"{DRAGON}#1", "actor_id": DRAGON, "initiative_total": 20,
         "kind": "linked", "follows_actor_id": PLAYER},
        {"slot_id": f"{ALLY}#1", "actor_id": ALLY, "initiative_total": 10,
         "kind": "normal"},
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 4,
         "kind": "normal"},
    ]
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == DRAGON] == [{
        "actor_id": DRAGON, "roll": 0, "modifier": 0, "total": 20, "kind": "summon",
        "linked": True, "joined_late": True,
    }]


def test_e4_dragon_multiattack_combines_rend_and_its_breath() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=25,
    )
    assert _combat(instance)["positions"][DRAGON] == 30
    _goto_turn(engine, instance, DRAGON)
    events = _resolve_ok(
        engine, instance,
        _intent(instance, "multiattack", actor_id=DRAGON, target_id=ENEMY,
                action_id="multiattack"),
        [15, 3, 15, 4, 1, 5],
    )
    attacks = [
        event for event in events
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    ]
    assert [(row["actor_id"], row["target_id"], row["natural"], row["modifier"],
             row["total"], row["success"]) for row in attacks] == [
        (DRAGON, ENEMY, 15, 7, 22, True),
        (DRAGON, ENEMY, 15, 7, 22, True),
    ]
    hits = _hp_events(events, ENEMY)
    assert [(row["amount"], row["delta"], row["damage_type"], row["rolls"],
             row["source_actor_id"]) for row in hits] == [
        (12, -12, "piercing", [3], DRAGON),
        (13, -13, "piercing", [4], DRAGON),
        (6, -6, "fire", [5, 1], DRAGON),
    ]
    saves = [
        event for event in events
        if event["type"] == "check.resolved" and event.get("kind") == "saving_throw"
    ]
    assert len(saves) == 1
    assert saves[0]["actor_id"] == ENEMY
    assert saves[0]["ability"] == "dex"
    assert saves[0]["total"] == 3
    assert saves[0]["target"] == 15
    assert saves[0]["success"] is False
    assert saves[0]["source_action"] == "breath_weapon"
    used = _of_type(events, "dnd2024.action.used")
    assert [(row["actor_id"], row["action_id"]) for row in used] == [
        (DRAGON, "breath_weapon"),
    ]
    combat = _combat(instance)
    assert combat["enemies"]["goblin-1"]["hp"] == 69
    assert combat["economy"]["action"] == 0
    assert _summons(instance)[DRAGON_ID]["usage"] == {
        "breath_weapon": {"used": 1, "available": True},
    }


def test_e4_standalone_breath_uses_the_casters_save_dc_and_halves_on_success() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=20,
    )
    _goto_turn(engine, instance, DRAGON)

    success = _resolve_ok(
        engine, instance,
        _intent(instance, "save_action", actor_id=DRAGON, target_ids=[ENEMY],
                action_id="breath_weapon"),
        [15, 2, 4],
    )
    saved = [
        event for event in success
        if event["type"] == "check.resolved" and event.get("kind") == "saving_throw"
    ]
    assert len(saved) == 1
    assert saved[0]["actor_id"] == ENEMY
    assert saved[0]["ability"] == "dex"
    assert saved[0]["total"] == 17
    assert saved[0]["target"] == 15
    assert saved[0]["success"] is True
    assert saved[0]["source_action"] == "breath_weapon"
    assert _hp_events(success, ENEMY) == [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": ENEMY,
        "delta": -3,
        "amount": 3,
        "damage_type": "fire",
        "critical": False,
        "rolls": [2, 4],
        "source_actor_id": DRAGON,
    }]
    assert _combat(instance)["enemies"]["goblin-1"]["hp"] == 97

    _fresh_turn(engine, instance, DRAGON)
    failed = _resolve_ok(
        engine, instance,
        _intent(instance, "save_action", actor_id=DRAGON, target_ids=[ENEMY],
                action_id="breath_weapon"),
        [3, 2, 4],
    )
    failed_save = [
        event for event in failed
        if event["type"] == "check.resolved" and event.get("kind") == "saving_throw"
    ]
    assert failed_save[0]["total"] == 5
    assert failed_save[0]["target"] == 15
    assert failed_save[0]["success"] is False
    assert _hp_events(failed, ENEMY)[0]["amount"] == 6
    assert _hp_events(failed, ENEMY)[0]["damage_type"] == "fire"
    assert _combat(instance)["enemies"]["goblin-1"]["hp"] == 91

    spent = _resolve_error(
        engine, instance,
        _intent(instance, "save_action", actor_id=DRAGON, target_ids=[ENEMY],
                action_id="breath_weapon"),
        [15, 2, 4],
    )
    assert spent == "the action has already been spent"
    _fresh_turn(engine, instance, DRAGON)
    friendly = _resolve_error(
        engine, instance,
        _intent(instance, "save_action", actor_id=DRAGON, target_ids=[PLAYER],
                action_id="breath_weapon"),
        [15, 2, 4],
    )
    assert friendly == "save action target player:gm must be a living hostile actor"
    assert _summons(instance)[DRAGON_ID]["usage"] == {
        "breath_weapon": {"used": 2, "available": True},
    }


def test_e5_dragon_automatic_intent_moves_attacks_then_dodges() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    _goto_turn(engine, instance, DRAGON)
    approach = engine.next_automatic_intent(instance)
    assert approach is not None
    assert approach["actor_id"] == DRAGON
    assert approach["type"] == "move"
    assert approach["distance"] == 10
    assert approach["intent_id"].endswith(":move")

    engine2, instance2 = _wizard_combat()
    _cast_ok(
        engine2, instance2, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=25,
    )
    _goto_turn(engine2, instance2, DRAGON)
    attack = engine2.next_automatic_intent(instance2)
    assert attack is not None
    assert attack["actor_id"] == DRAGON
    assert attack["type"] == "attack"
    assert attack["target_id"] == ENEMY
    assert attack["attack_id"] == "rend"
    assert attack["intent_id"].endswith(":attack")
    events = _resolve_ok(engine2, instance2, attack, [15, 3])
    assert _hp_events(events, ENEMY)[0]["amount"] == 12
    assert _combat(instance2)["economy"]["action"] == 0
    after = engine2.next_automatic_intent(instance2)
    assert after is not None
    assert after["actor_id"] == DRAGON
    assert after["type"] == "dodge"
    assert after["intent_id"].endswith(":dodge")


def test_e6_breaking_concentration_dismisses_the_dragon_and_its_resistance() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    _inject(engine, instance, [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER, "reason": "test",
    }])
    assert _summons(instance) == {}
    combat = _combat(instance)
    assert combat["initiative"] == [ENEMY, PLAYER]
    assert DRAGON not in combat["positions"]
    assert combat["turn_slots"][-1] == {
        "slot_id": f"{DRAGON}#1", "actor_id": DRAGON, "initiative_total": 8,
        "kind": "linked", "follows_actor_id": PLAYER, "retired": True,
    }
    assert _view(engine, instance, PLAYER)["conditions"] == {}

    # A second concentration spell ends the first through the real engine.
    engine2, instance2 = _wizard_combat()
    _cast_ok(
        engine2, instance2, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    _fresh_turn(engine2, instance2, PLAYER, refill_slot=2)
    resolved = _cast_ok(
        engine2, instance2, spell="spell:invisibility", slot=2, rolls=[3, 3, 3],
    )
    events = _events(resolved)
    ended = _of_type(events, "dnd2024.concentration.ended")
    assert ended == [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "new_concentration_spell",
    }]
    assert _summons(instance2) == {}
    combat2 = _combat(instance2)
    assert combat2["initiative"] == [ENEMY, PLAYER]
    assert combat2["turn_slots"][-1]["retired"] is True
    assert set(_view(engine2, instance2, PLAYER)["conditions"]) == {"invisible"}


def test_e7_dragon_at_zero_hp_leaves_concentration_until_it_naturally_ends() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": DRAGON,
        "delta": -50, "amount": 50, "source_actor_id": ENEMY,
    }])
    assert _summons(instance) == {}
    combat = _combat(instance)
    assert combat["initiative"] == [ENEMY, PLAYER]
    assert DRAGON not in combat["positions"]
    assert combat["turn_slots"][-1]["retired"] is True
    assert _canonical(instance)["spellcasting"]["class"]["concentration"] == {
        "spell_ref": "spell:summon_dragon", "target_ids": [PLAYER],
    }
    assert _view(engine, instance, PLAYER)["conditions"] == {
        "energy_resistant": _energy_resistant_condition("fire"),
    }


def test_e8_recasting_the_dragon_ends_the_old_concentration_first() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=10,
    )
    assert _summons(instance)[DRAGON_ID]["derived"]["actions"][1]["on_fail"] == [
        {"damage": [{"dice": "2d6", "type": "fire"}]},
    ]
    _fresh_turn(engine, instance, PLAYER, refill_slot=5)
    resolved = _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="cold", summon_distance=20,
    )
    events = _events(resolved)
    assert [event["type"] for event in events] == [
        "intent.submitted",
        "dnd2024.action.spent",
        "dnd2024.spell.slot_spent",
        "dnd2024.concentration.ended",
        "dnd2024.concentration.started",
        "dnd2024.spell.cast",
        "condition.applied",
        "dnd2024.summon.created",
    ]
    kinds = [event["type"] for event in events]
    assert kinds.index("dnd2024.concentration.ended") < kinds.index(
        "dnd2024.summon.created",
    )
    assert list(_summons(instance)) == [DRAGON_ID]
    record = _summons(instance)[DRAGON_ID]
    assert record["hp"] == 50
    assert record["derived"] == _dragon_stat_block(
        ac=19, hp=50, hit_dice="5d10", dice="1d6+9", rend_count=2,
        damage_type="cold",
    )
    assert _view(engine, instance, PLAYER)["conditions"] == {
        "energy_resistant": _energy_resistant_condition("cold"),
    }
    combat = _combat(instance)
    assert combat["positions"][DRAGON] == 25
    assert combat["initiative"].count(DRAGON) == 1
    assert combat["turn_slots"] == [
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 22,
         "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
        {"slot_id": f"{DRAGON}#1", "actor_id": DRAGON, "initiative_total": 8,
         "kind": "linked", "follows_actor_id": PLAYER},
    ]
    assert [row for row in combat["initiative_rolls"] if row["actor_id"] == DRAGON] == [{
        "actor_id": DRAGON, "roll": 0, "modifier": 0, "total": 8, "kind": "summon",
        "linked": True, "joined_late": True,
    }]


def test_e9_duration_expiry_dismisses_the_dragon_through_the_field_sweep(
    monkeypatch,
) -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    concentration = _canonical(instance)["spellcasting"]["class"]["concentration"]
    concentration["expires_at_minute"] = 60
    monkeypatch.setattr(type(engine), "_logical_minutes", lambda self, _inst: 60)
    events = field_expiry.field_concentration_expiry_events(
        engine, instance, _combat(instance),
    )
    assert events == [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "duration expired",
    }]
    _inject(engine, instance, events)
    assert _summons(instance) == {}
    assert _canonical(instance)["spellcasting"]["class"]["concentration"] is None
    assert _view(engine, instance, PLAYER)["conditions"] == {}
    combat = _combat(instance)
    assert combat["initiative"] == [ENEMY, PLAYER]
    assert combat["turn_slots"][-1]["retired"] is True


def test_e10_dismissed_dragon_is_absent_from_the_next_combat() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:summon_dragon", slot=5,
        summon_creature_type="dragon", resist_type="fire", summon_distance=5,
    )
    _inject(engine, instance, [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER, "reason": "test",
    }])
    assert _summons(instance) == {}
    _resolve_ok(engine, instance, _intent(instance, "combat.end"))
    fresh = {**goblin(position=30, hp=100), "id": "goblin-2"}
    _start(engine, instance, enemies=[fresh], rolls=[3, 20, 2, 15])
    combat = _combat(instance)
    assert combat["initiative"] == ["enemy:goblin-2", PLAYER]
    assert combat["turn_slots"] == [
        {"slot_id": "enemy:goblin-2#1", "actor_id": "enemy:goblin-2",
         "initiative_total": 22, "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
    ]
    assert combat["positions"] == {PLAYER: 5, "enemy:goblin-2": 30}
    assert [row["actor_id"] for row in combat["initiative_rolls"]] == [
        "enemy:goblin-2", PLAYER,
    ]


# ============================================================================
# F. Regression
# ============================================================================


def test_f1_combat_started_shape_is_unchanged_without_summons() -> None:
    engine, instance = _instance(_wizard_sheet(9))
    events = _start(engine, instance, rolls=[3, 20, 2, 15])
    started = _of_type(events, "dnd2024.combat.started")
    assert len(started) == 1
    assert set(started[0]) == {
        "type", "adventure_binding", "economy", "encounter_instance_id",
        "encounter_preset_id", "enemies", "initiative", "initiative_rolls", "mode",
        "mounted", "origin_step_id", "position_mode", "positions", "reactions",
        "round", "turn_index", "turn_slots",
    }
    assert started[0]["initiative"] == [ENEMY, PLAYER]
    assert started[0]["turn_slots"] == [
        {"slot_id": f"{ENEMY}#1", "actor_id": ENEMY, "initiative_total": 22,
         "kind": "normal"},
        {"slot_id": f"{PLAYER}#1", "actor_id": PLAYER, "initiative_total": 8,
         "kind": "normal"},
    ]
    assert _summons(instance) == {}
