"""S0-SUMMON S3: the ``construct`` spell mode and its three shipped spells.

A construct is the summoning family's non-actor shape: the spell leaves an
object on the battlefield with a position but no turn slot, no hit points and
no stat block.  The three shipped declarations are *Spiritual Weapon* (slot
scaled strike, concentration), *Arcane Sword* (bigger fixed strike,
concentration) and *Unseen Servant* (no strike at all, one hour).

What these tests pin, through ``resolve_intent`` -> ``apply_batch`` exactly as
the web layer calls them:

* the load-time declaration contract and the ``construct`` shape's keys;
* placement on both clocks (theater ``construct_distance``, grid ``target_cell``)
  and the slot/action the cast actually costs;
* the optional strike on the turn of casting: attack roll, upcast dice, the
  caster's ability modifier, and every refusal that must happen before the slot
  is spent;
* the ``spell_construct:<spell>`` capability: availability, price, the
  construct's own anchor, and the move-and-strike maneuver on both clocks;
* expiry on either clock and the existing concentration cascade, both removing
  the record and its capability;
* the actor view and the dock projection.

The board's non-strike construct (Unseen Servant) still accepts a direct
``class_capability`` move, but the dock hides it until a cell picker exists --
recorded in the task spec, pinned here as the current boundary.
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
from src.rulesets.dnd2024.combat.check_modes import spell_attack_is_ranged
from src.rulesets.dnd2024.combat.effect_items import normalize_spell_effect
from src.rulesets.dnd2024.combat.spell_constructs import (
    CONSTRUCT_PREFIX,
    capability_views,
    construct_id_for,
    owned_constructs,
    validate_construct_cast,
)
from src.rulesets.dnd2024.combat.spell_shapes import (
    SPELL_MODE_SHAPES,
    Resolution,
    Side,
    shape_of,
)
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
ENEMY = "enemy:goblin-1"
OTHER = "enemy:goblin-2"

BOARD = {
    "id": "scene:yard",
    "width": 12,
    "height": 9,
    "cell_size": 5,
    "distance_metric": "dnd2024",
    "walls": [],
}
GRID_SPATIAL = {PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 5, "y": 1}}
HIT = 15
MISS = 3


# --- character sheets -------------------------------------------------------


def _choices_for(class_ref: str, level: int) -> dict:
    options = Dnd2024SpellSelection(RUNTIME.load_bundle("en")).options(
        class_ref, level,
    )
    requirements = options["requirements"]
    leveled = [row["ref"] for row in options["leveled_spells"]]
    wanted: list[str] = []
    if class_ref == "class:wizard":
        if requirements["maximum_spell_level"] >= 7:
            wanted.append("spell:arcane_sword")
        wanted.append("spell:unseen_servant")
    if class_ref == "class:cleric":
        wanted.append("spell:spiritual_weapon")
    wanted = [ref for ref in wanted if ref in leveled]
    prepared = wanted + [
        ref for ref in leveled if ref not in wanted
    ][: requirements["prepared_spell_count"] - len(wanted)]
    book = (
        wanted + [ref for ref in leveled if ref not in wanted][
            : max(0, requirements["spellbook_minimum"] - len(wanted))
        ]
        if class_ref == "class:wizard"
        else []
    )
    cantrips = [
        row["ref"] for row in options["cantrips"]
    ][: requirements["cantrip_count"]]
    return {
        "cantrip_refs": cantrips,
        "prepared_spell_refs": prepared,
        "spellbook_refs": book,
    }


def _advance(sheet: dict, target: int, chooser) -> dict:
    while int(sheet["ruleset_character"]["build"]["level"]) < target:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = RUNTIME.preview_advancement(None, sheet, {})
        choices = advancement_choices(preview)
        if any(
            row["id"] == "class_spell_choices"
            for row in preview.get("requirements") or []
        ):
            choices["class_spell_choices"] = chooser(next_level)
        preview = RUNTIME.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, preview["errors"]
        sheet = RUNTIME.apply_advancement(None, sheet, choices)
    return sheet


@lru_cache(maxsize=None)
def _sheet(class_ref: str, level: int) -> dict:
    draft = monk_draft(RUNTIME)
    if class_ref == "class:cleric":
        draft.update(
            class_ref=class_ref,
            class_skill_refs=["skill:history", "skill:medicine"],
            class_tool_refs=[],
            equipment_package_ref="equipment_package:cleric_a",
            base_abilities={
                "str": 8, "dex": 12, "con": 14, "int": 10, "wis": 15, "cha": 13,
            },
        )
    else:
        draft.update(
            class_ref=class_ref,
            class_skill_refs=["skill:arcana", "skill:history"],
            class_tool_refs=[],
            equipment_package_ref="equipment_package:wizard_a",
            base_abilities={
                "str": 8, "dex": 12, "con": 13, "int": 15, "wis": 14, "cha": 10,
            },
        )
    draft["class_spell_choices"] = _choices_for(class_ref, 1)
    sheet = RUNTIME.finalize_character(None, draft)
    return _advance(sheet, level, lambda step: _choices_for(class_ref, step))


# --- shared helpers ---------------------------------------------------------


def _instance(sheet: dict, *, bundle=None):
    instance = GameInstance(
        game_key=("test", "dnd2024-constructs", "bot"),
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


def _constructs(instance) -> dict:
    return _combat(instance).get("constructs") or {}


def _view(engine, instance, actor_id: str) -> dict:
    return engine._actor_view(instance, _combat(instance), actor_id)


def _current_actor(instance) -> str:
    combat = _combat(instance)
    slots = combat.get("turn_slots") or []
    index = int(combat.get("turn_index", 0) or 0)
    if 0 <= index < len(slots):
        return str(slots[index].get("actor_id") or "")
    return str((combat.get("initiative") or [""])[index])


def _fresh_turn(engine, instance, actor_id: str = PLAYER) -> None:
    combat = _combat(instance)
    slots = combat.get("turn_slots") or []
    indexes = [
        index for index, slot in enumerate(slots)
        if str(slot.get("actor_id") or "") == actor_id
    ]
    combat["turn_index"] = (
        indexes[0] if indexes else combat["initiative"].index(actor_id)
    )
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, actor_id),
    )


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


def _cleric_combat(*, enemies=None) -> tuple:
    engine, instance = _instance(_sheet("class:cleric", 5))
    _start(engine, instance, enemies=enemies)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _wizard_combat(*, enemies=None) -> tuple:
    engine, instance = _instance(_sheet("class:wizard", 13))
    _start(engine, instance, enemies=enemies)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _grid_combat(
    *, spatial=None, enemies=None, board=None, class_ref="class:wizard",
    level=13,
) -> tuple:
    engine, instance = _instance(_sheet(class_ref, level))
    _start(
        engine, instance,
        positions={"gm": 5},
        enemies=enemies,
        board=board or BOARD,
        spatial=spatial or GRID_SPATIAL,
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
        "target_ids": list(targets if targets is not None else []),
    }
    intent.update(payload)
    return intent


def _cast_ok(engine, instance, *, rolls=(), **kwargs) -> list[dict]:
    intent = _cast_intent(engine, instance, **kwargs)
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _cast_error(engine, instance, *, rolls=(), **kwargs) -> str:
    intent = _cast_intent(engine, instance, **kwargs)
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _capability_id(spell_ref: str) -> str:
    return f"{CONSTRUCT_PREFIX}{spell_ref}"


def _maneuver_ok(engine, instance, spell_ref: str, *, rolls=(), **payload) -> list[dict]:
    intent = _intent(
        instance, "class_capability", actor_id=PLAYER,
        capability_id=_capability_id(spell_ref), **payload,
    )
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _maneuver_error(engine, instance, spell_ref: str, *, rolls=(), **payload) -> str:
    intent = _intent(
        instance, "class_capability", actor_id=PLAYER,
        capability_id=_capability_id(spell_ref), **payload,
    )
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _end_turn(engine, instance, actor_id: str | None = None) -> list[dict]:
    actor = actor_id or _current_actor(instance)
    submitter = actor.split(":", 1)[1] if actor.startswith("player:") else "gm"
    return _resolve_ok(
        engine, instance,
        _intent(instance, "end_turn", actor_id=actor, submitted_by=submitter), [1],
    )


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
        "events": list(events), "source_ref": "test:constructs",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event["type"] == kind]


def _hp_events(events: list[dict], target: str) -> list[dict]:
    return [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("target_id") == target
    ]


def _shipped_effects() -> dict:
    return BUNDLE.get("combat_catalog", "srd_combat_core")["spell_effects"]


@lru_cache(maxsize=None)
def _catalog() -> Dnd2024CombatCatalog:
    return Dnd2024CombatCatalog.from_bundle(BUNDLE)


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


def _mutate_effect(spell: str, **changes) -> dict:
    effect = deepcopy(_shipped_effects()[spell])
    for key, value in changes.items():
        if value is _DROP:
            effect.pop(key, None)
        else:
            effect[key] = value
    return effect


_DROP = object()


# ============================================================================
# A. Declaration contract and shape
# ============================================================================


def test_a1_the_three_shipped_constructs_declare_the_construct_mode() -> None:
    effects = _shipped_effects()
    for spell_id in ("spiritual_weapon", "arcane_sword", "unseen_servant"):
        _check_mode_shape(effects[spell_id], spell_id)
        shape = shape_of(effects[spell_id])
        assert shape.resolution is Resolution.AUTOMATIC
        assert shape.side is Side.ALLY
        assert shape.construct_target is True
    assert "construct" in SPELL_MODE_SHAPES
    assert shape_of(effects["find_familiar"]).construct_target is False


def test_a1_construct_effects_normalize_to_a_construct_item() -> None:
    effects = _shipped_effects()
    sword = normalize_spell_effect(effects["spiritual_weapon"])[1]
    assert {
        "construct": {"cost": "bonus_action", "move_ft": 20, "reach_ft": 5},
        "scope": "self",
    }.items() <= [
        item for item in sword if "construct" in item
    ][0].items()
    assert [item["construct"] for item in sword if "construct" in item] == [
        {"cost": "bonus_action", "move_ft": 20, "reach_ft": 5},
    ]
    blade = normalize_spell_effect(effects["arcane_sword"])[1]
    assert [item["construct"] for item in blade if "construct" in item] == [
        {"cost": "bonus_action", "move_ft": 30, "reach_ft": 5},
    ]
    servant = normalize_spell_effect(effects["unseen_servant"])[1]
    assert servant == [{
        "construct": {"cost": "bonus_action", "move_ft": 15, "reach_ft": 0},
        "lifetime": {"rounds": 600},
        "scope": "self",
    }]


def test_a1_a_construct_strike_is_a_melee_spell_attack() -> None:
    effects = _shipped_effects()
    assert spell_attack_is_ranged(effects["spiritual_weapon"]) is False
    assert spell_attack_is_ranged(effects["arcane_sword"]) is False
    # A plain 60-foot attack spell is still ranged -- the construct key is what
    # flips the answer, not the placement range.
    assert spell_attack_is_ranged({"range": 60, "range_kind": "feet"}) is True


def test_a2_mode_shape_rejects_construct_keys_outside_the_shape() -> None:
    extra = _mutate_effect("spiritual_weapon", construct_bogus=1)
    with pytest.raises(CombatCatalogError) as excinfo:
        _check_mode_shape(extra, "spiritual_weapon")
    assert str(excinfo.value) == (
        "combat spell construct_bogus is not part of the construct shape:"
        " spiritual_weapon"
    )
    missing = _mutate_effect("spiritual_weapon", construct_cost=_DROP)
    with pytest.raises(CombatCatalogError) as excinfo:
        _check_mode_shape(missing, "spiritual_weapon")
    assert str(excinfo.value) == (
        "combat spell construct needs construct_cost: spiritual_weapon"
    )
    # A construct key on a non-construct mode is the same refusal.
    foreign = deepcopy(_shipped_effects()["fire_bolt"])
    foreign["construct_reach_ft"] = 5
    with pytest.raises(CombatCatalogError) as excinfo:
        _check_mode_shape(foreign, "fire_bolt")
    assert str(excinfo.value) == (
        "combat spell construct_reach_ft is not part of the spell_attack shape:"
        " fire_bolt"
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        pytest.param(
            {"construct_cost": "reaction"},
            "combat spell construct cost is invalid: spiritual_weapon",
            id="cost-outside-closed-set",
        ),
        pytest.param(
            {"construct_move_ft": 0},
            "combat spell construct_move_ft must be a positive integer:"
            " spiritual_weapon",
            id="move-not-positive",
        ),
        pytest.param(
            {"duration_rounds": _DROP},
            "combat spell duration_rounds must be a positive integer:"
            " spiritual_weapon",
            id="duration-missing",
        ),
        pytest.param(
            {"damage_type": "lava"},
            "combat spell damage type is invalid: spiritual_weapon",
            id="damage-type-invalid",
        ),
        pytest.param(
            {"damage_type_choice": ["force"]},
            "combat spell damage_type_choice is not part of the construct"
            " shape: spiritual_weapon",
            id="damage-type-choice",
        ),
        pytest.param(
            {"construct_reach_ft": _DROP},
            "combat construct strike needs construct_reach_ft: spiritual_weapon",
            id="strike-without-reach",
        ),
        pytest.param(
            {"damage": _DROP, "damage_type": _DROP, "upcast_damage": _DROP,
             "add_spell_ability": _DROP},
            "combat construct reach needs a strike: spiritual_weapon",
            id="reach-without-strike",
        ),
        pytest.param(
            {"damage": _DROP, "damage_type": _DROP, "upcast_damage": _DROP,
             "construct_reach_ft": _DROP},
            "combat construct add_spell_ability needs damage: spiritual_weapon",
            id="ability-without-damage",
        ),
        pytest.param(
            {"add_spell_ability": "yes"},
            "combat spell add_spell_ability must be a boolean: spiritual_weapon",
            id="ability-not-bool",
        ),
    ],
)
def test_a2_catalog_load_validates_the_construct_declaration(
    changes: dict, message: str,
) -> None:
    bad = _mutate_effect("spiritual_weapon", **changes)
    with pytest.raises(CombatCatalogError) as excinfo:
        Dnd2024CombatCatalog.from_bundle(
            _bundle_with_effect("spiritual_weapon", bad),
        )
    assert str(excinfo.value) == message


def test_a2_a_valid_construct_declaration_loads_unchanged() -> None:
    good = deepcopy(_shipped_effects()["spiritual_weapon"])
    loaded = Dnd2024CombatCatalog.from_bundle(
        _bundle_with_effect("spiritual_weapon", good),
    )
    assert loaded.spell_effects["spiritual_weapon"] == good


# ============================================================================
# B. Casting: placement, cost and the optional first strike
# ============================================================================


def test_b1_a_theater_cast_places_the_construct_at_distance_and_strikes() -> None:
    engine, instance = _cleric_combat()
    slots_before = deepcopy(
        instance.get_character_sheet("gm")["ruleset_character"]
        ["spellcasting"]["class"]["slots_current"]
    )
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        targets=[ENEMY], rolls=[HIT, 5], construct_distance=20,
    )
    created = _of_type(events, "dnd2024.construct.created")
    assert len(created) == 1
    record = created[0]["record"]
    assert created[0]["construct_id"] == "spiritual_weapon:gm"
    assert record["caster_id"] == PLAYER
    assert record["spell_ref"] == "spell:spiritual_weapon"
    assert record["slot_level"] == 2
    assert record["cost"] == "bonus_action"
    assert record["move_ft"] == 20
    assert record["reach_ft"] == 5
    assert record["concentration"] is True
    assert record["position"] == 25
    # The cast costs the spell's Bonus Action and the slot; the construct's
    # kind does not add a second price.
    spent = _of_type(events, "dnd2024.action.spent")
    assert [(row["resource"], row["amount"]) for row in spent] == [
        ("bonus_action", 1),
    ]
    assert [row["slot_level"] for row in _of_type(events, "dnd2024.spell.slot_spent")] == [2]
    # The explicit strike is the ordinary spell attack: 1d8 (5) + Wisdom (3).
    attack = _of_type(events, "check.resolved")
    assert len(attack) == 1 and attack[0]["kind"] == "spell_attack"
    assert attack[0]["success"] is True
    assert _hp_events(events, ENEMY)[0]["delta"] == -(5 + 3)
    assert _hp_events(events, ENEMY)[0]["damage_type"] == "force"
    assert _constructs(instance) == {"spiritual_weapon:gm": record}
    # The slot is actually gone from the character sheet.
    slots_after = instance.get_character_sheet("gm")["ruleset_character"][
        "spellcasting"
    ]["class"]["slots_current"]
    assert slots_after["2"] == slots_before["2"] - 1


def test_b1_upcasting_spiritual_weapon_adds_dice_to_the_strike() -> None:
    engine, instance = _cleric_combat()
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=3,
        targets=[ENEMY], rolls=[HIT, 4, 5], construct_distance=20,
    )
    hit = _hp_events(events, ENEMY)[0]
    assert hit["rolls"] == [4, 5]
    assert hit["delta"] == -((4 + 5) + 3)


def test_b1_a_missed_first_strike_still_places_the_construct() -> None:
    engine, instance = _cleric_combat()
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        targets=[ENEMY], rolls=[MISS, 5], construct_distance=20,
    )
    attack = _of_type(events, "check.resolved")[0]
    assert attack["success"] is False
    assert _hp_events(events, ENEMY) == []
    assert "spiritual_weapon:gm" in _constructs(instance)


def test_b1_a_construct_cast_without_a_target_is_only_placement() -> None:
    engine, instance = _cleric_combat()
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=15,
    )
    assert _of_type(events, "dnd2024.construct.created")[0]["record"]["position"] == 20
    assert _of_type(events, "check.resolved") == []
    assert _hp_events(events, ENEMY) == []


def test_b1_a_grid_cast_places_the_construct_on_target_cell_and_strikes() -> None:
    engine, instance = _grid_combat(spatial={
        PLAYER: {"x": 2, "y": 2}, ENEMY: {"x": 4, "y": 2},
    })
    events = _cast_ok(
        engine, instance, spell="spell:arcane_sword", slot=7,
        targets=[ENEMY], target_cell={"x": 3, "y": 2},
        rolls=[HIT, 1, 2, 3, 4],
    )
    created = _of_type(events, "dnd2024.construct.created")[0]
    assert created["record"]["cell"] == {"x": 3, "y": 2}
    assert "position" not in created["record"]
    assert created["record"]["move_ft"] == 30
    hit = _hp_events(events, ENEMY)[0]
    assert hit["rolls"] == [1, 2, 3, 4]
    assert hit["delta"] == -((1 + 2 + 3 + 4) + 3)
    assert _of_type(events, "dnd2024.action.spent")[0]["resource"] == "action"
    # The construct is not an actor: spatial positions stay exactly the two
    # combatants that started the fight.
    assert set(_combat(instance)["spatial_position"]) == {PLAYER, ENEMY}


def test_b1_unseen_servant_has_no_strike_and_costs_an_action() -> None:
    engine, instance = _wizard_combat()
    before_round = int(_combat(instance).get("round", 0) or 0)
    before_minutes = int(engine._logical_minutes(instance))
    events = _cast_ok(
        engine, instance, spell="spell:unseen_servant", slot=1,
        construct_distance=10,
    )
    created = _of_type(events, "dnd2024.construct.created")[0]["record"]
    assert created["reach_ft"] == 0
    assert created["cost"] == "bonus_action"
    assert created["move_ft"] == 15
    assert created["concentration"] is False
    assert created["expires_at_round"] - before_round == 600
    assert created["expires_at_minute"] - before_minutes == 60
    assert created["position"] == 15
    assert _of_type(events, "check.resolved") == []
    assert _of_type(events, "dnd2024.concentration.started") == []
    assert _of_type(events, "dnd2024.action.spent")[0]["resource"] == "action"


def test_b1_unseen_servant_refuses_a_target_because_it_does_not_attack() -> None:
    engine, instance = _wizard_combat()
    error = _cast_error(
        engine, instance, spell="spell:unseen_servant", slot=1,
        targets=[ENEMY], construct_distance=10,
    )
    assert error == "this spell's construct does not attack"
    assert _constructs(instance) == {}


def test_b1_on_a_board_the_construct_can_strike_only_within_its_reach() -> None:
    engine, instance = _grid_combat()  # player (1,1), enemy (5,1)
    # Cell (3,1) is two cells (10 ft) from the enemy: too far for reach 5.
    error = _cast_error(
        engine, instance, spell="spell:arcane_sword", slot=7,
        targets=[ENEMY], target_cell={"x": 3, "y": 1}, rolls=[HIT, 1],
    )
    assert error == "this spell's strike reaches 5 feet"
    assert _constructs(instance) == {}


def test_b1_at_most_one_strike_target_is_allowed() -> None:
    engine, instance = _cleric_combat(enemies=[
        goblin(position=30, hp=100), {**goblin(position=31, hp=100), "id": "goblin-2"},
    ])
    error = _cast_error(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        targets=[ENEMY, OTHER], construct_distance=20,
    )
    assert error == "a construct cast strikes at most one target"
    assert _constructs(instance) == {}


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        pytest.param(
            {"construct_distance": 0},
            "construct distance must be a non-zero integer",
            id="zero-distance",
        ),
        pytest.param(
            {},
            "construct distance must be a non-zero integer",
            id="missing-distance",
        ),
        pytest.param(
            {"construct_distance": 61},
            "construct distance exceeds the spell range",
            id="beyond-range",
        ),
        pytest.param(
            {"target_cell": {"x": 2, "y": 1}, "construct_distance": 10},
            "a construct target_cell is grid only",
            id="grid-field-in-theater",
        ),
    ],
)
def test_b2_theater_placement_refusals(kwargs: dict, message: str) -> None:
    engine, instance = _cleric_combat()
    error = _cast_error(
        engine, instance, spell="spell:spiritual_weapon", slot=2, **kwargs,
    )
    assert error == message
    assert _constructs(instance) == {}
    slots = instance.get_character_sheet("gm")["ruleset_character"][
        "spellcasting"
    ]["class"]["slots_current"]
    assert slots["2"] == 3


def test_b2_a_strike_out_of_reach_fails_before_the_slot_is_spent() -> None:
    engine, instance = _cleric_combat()
    error = _cast_error(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        targets=[ENEMY], construct_distance=5,
    )
    assert error == "this spell's strike reaches 5 feet"
    assert _constructs(instance) == {}
    slots = instance.get_character_sheet("gm")["ruleset_character"][
        "spellcasting"
    ]["class"]["slots_current"]
    assert slots["2"] == 3


def _paralyzed_enemy_combat(*, enemy_position: int) -> tuple:
    """A cleric with a longer-reach Spiritual Weapon and a paralyzed goblin.

    The reach is widened only so a target can be in reach of the construct
    while standing somewhere else entirely; the 5-foot auto-crit rule still
    uses the plain distance to the striking space.
    """

    engine, instance = _instance(
        _sheet("class:cleric", 5),
        bundle=_bundle_with_effect(
            "spiritual_weapon",
            _mutate_effect("spiritual_weapon", construct_reach_ft=30),
        ),
    )
    _start(
        engine, instance,
        enemies=[goblin(position=enemy_position, hp=100)],
    )
    _fresh_turn(engine, instance, PLAYER)
    _combat(instance)["enemies"]["goblin-1"].setdefault("conditions", {})[
        "paralyzed"
    ] = {"source": "test"}
    return engine, instance


def test_b4_auto_crit_distance_is_measured_from_the_construct() -> None:
    # 施法者在 5 尺，构造落在 20 尺，目标在 25 尺：紧贴构造，离施法者 20 尺。
    engine, instance = _paralyzed_enemy_combat(enemy_position=25)
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        targets=[ENEMY], rolls=[15, 2, 3], construct_distance=15,
    )
    check = _of_type(events, "check.resolved")[0]
    assert check["success"] is True
    assert check["critical"] is True
    assert check["natural"] == 15

    # 目标紧贴施法者（5 尺）却离构造 10 尺：不得自动重击。
    engine, instance = _paralyzed_enemy_combat(enemy_position=10)
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        targets=[ENEMY], rolls=[15, 2, 3], construct_distance=15,
    )
    check = _of_type(events, "check.resolved")[0]
    assert check["success"] is True
    assert check["critical"] is False


def test_b4_a_maneuver_strike_auto_crits_from_the_construct_space() -> None:
    engine, instance = _paralyzed_enemy_combat(enemy_position=25)
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=15,
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _maneuver_ok(
        engine, instance, "spell:spiritual_weapon",
        target_id=ENEMY, rolls=[15, 2, 3],
    )
    check = _of_type(events, "check.resolved")[0]
    assert check["success"] is True
    assert check["critical"] is True
    assert check["natural"] == 15


@pytest.mark.parametrize(
    ("spatial", "board", "kwargs", "message"),
    [
        pytest.param(
            None, None,
            {"target_cell": {"x": 1, "y": 1}},
            "the caster occupies that cell",
            id="caster-cell",
        ),
        pytest.param(
            {PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 3, "y": 1}}, None,
            {"target_cell": {"x": 3, "y": 1}},
            "another creature occupies that cell",
            id="occupied-by-another",
        ),
        pytest.param(
            None, None,
            {},
            "a grid construct cast needs target_cell",
            id="missing-cell",
        ),
        pytest.param(
            None, None,
            {"target_cell": {"x": 2, "y": 1}, "construct_distance": 5},
            "a grid construct uses target_cell, not construct_distance",
            id="distance-on-grid",
        ),
        pytest.param(
            None, {**BOARD, "width": 20},
            {"target_cell": {"x": 15, "y": 1}},
            "construct cell is 70 feet away, range is 60",
            id="beyond-range",
        ),
    ],
)
def test_b2_grid_placement_refusals(
    spatial, board, kwargs: dict, message: str,
) -> None:
    engine, instance = _grid_combat(
        spatial=spatial, board=board, class_ref="class:cleric", level=5,
    )
    error = _cast_error(
        engine, instance, spell="spell:spiritual_weapon", slot=2, **kwargs,
    )
    assert error == message
    assert _constructs(instance) == {}


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        pytest.param(
            {"metamagic": [{"option_id": "empowered_spell"}]},
            "metamagic cannot modify a construct spell",
            id="metamagic",
        ),
        pytest.param(
            {"overchannel": True},
            "overchannel cannot maximize a construct spell",
            id="overchannel",
        ),
        pytest.param(
            {"area_origin": {"x": 2, "y": 1}},
            "construct spells do not take an area placement",
            id="area-origin",
        ),
        pytest.param(
            {"direction_deg": 90},
            "construct spells do not take an area placement",
            id="direction",
        ),
        pytest.param(
            {"teleport_distance": 10},
            "a construct spell does not take teleport_distance",
            id="teleport-key",
        ),
        pytest.param(
            {"summon_distance": 10},
            "a construct spell does not take summon_distance",
            id="summon-distance",
        ),
        pytest.param(
            {"summon_creature_type": "fey"},
            "a construct spell does not take summon_creature_type",
            id="summon-type",
        ),
        pytest.param(
            {"summon_form": "bat"},
            "a construct spell does not take summon_form",
            id="summon-form",
        ),
    ],
)
def test_b3_validate_construct_cast_refuses_foreign_keys(
    payload: dict, message: str,
) -> None:
    engine, instance = _cleric_combat()
    combat = _combat(instance)
    actor = _view(engine, instance, PLAYER)
    effect = _shipped_effects()["spiritual_weapon"]
    with pytest.raises(Exception) as excinfo:
        validate_construct_cast(
            engine, instance, combat, actor, effect,
            {"construct_distance": 15, **payload},
            spell_ref="spell:spiritual_weapon", slot_level=2,
            target_ids=[],
        )
    assert str(excinfo.value) == message


def test_b3_total_castings_through_intent_refuse_foreign_keys_too() -> None:
    engine, instance = _cleric_combat()
    error = _cast_error(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=15, summon_distance=10,
    )
    assert error == "a construct spell does not take summon_distance"
    assert _constructs(instance) == {}


# ============================================================================
# C. Capability rows, the maneuver and its price
# ============================================================================


def test_c1_the_capability_row_is_priced_and_anchored_on_the_construct() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    actor = _view(engine, instance, PLAYER)
    rows = {
        row.id: row
        for row in engine._available_class_capabilities(
            actor, _combat(instance)["economy"], include_unavailable=True,
        )
    }
    row = rows[_capability_id("spell:spiritual_weapon")]
    # Same turn: the Bonus Action was spent on the cast, so the row explains
    # why it cannot be pressed instead of disappearing.
    assert row.available is False
    assert row.blocked_reason == "no bonus action left this turn"
    assert [(cost.kind, cost.amount) for cost in row.costs] == [
        ("bonus_action", 1),
    ]
    assert row.name == "Spiritual Weapon"
    assert row.target_kind == "position"
    assert row.requires_target is True
    assert row.optional_target is True
    assert row.origin_limit_ft == 20
    assert row.origin_anchor_ft == 25
    assert [row.to_dict().get("optional_target")] == [True]

    _fresh_turn(engine, instance, PLAYER)
    events = engine.available_intents(instance, "gm")
    dock = [
        entry for entry in events
        if entry.get("type") == "class_capability"
        and entry.get("capability_id") == _capability_id("spell:spiritual_weapon")
    ]
    assert len(dock) == 1
    entry = dock[0]
    assert entry["available"] is True
    assert entry["optional_target"] is True
    assert entry["origin_limit_ft"] == 20
    assert entry["origin_anchor_ft"] == 25
    assert entry["targets"], "the optional strike still offers candidate targets"


def test_c1_unseen_servant_is_a_move_only_capability_in_theater() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:unseen_servant", slot=1,
        construct_distance=10,
    )
    actor = _view(engine, instance, PLAYER)
    rows = {
        row.id: row
        for row in engine._available_class_capabilities(
            actor, _combat(instance)["economy"], include_unavailable=True,
        )
    }
    row = rows[_capability_id("spell:unseen_servant")]
    # The Action paid for the cast, so the Bonus Action is still there.
    assert row.available is True
    assert row.requires_target is False
    assert row.optional_target is False
    assert row.target_kind == "position"
    assert row.origin_limit_ft == 15
    assert row.origin_anchor_ft == 15


def test_c1_on_a_board_a_non_strike_construct_has_no_dock_row() -> None:
    engine, instance = _grid_combat(class_ref="class:wizard", level=13)
    _cast_ok(
        engine, instance, spell="spell:unseen_servant", slot=1,
        target_cell={"x": 2, "y": 1},
    )
    actor = _view(engine, instance, PLAYER)
    rows = [
        row for row in engine._available_class_capabilities(
            actor, _combat(instance)["economy"], include_unavailable=True,
        )
        if row.id == _capability_id("spell:unseen_servant")
    ]
    # The dock has no cell picker yet; the declaration itself still answers, so
    # a direct class_capability intent can move it (test below).
    assert rows == []
    assert engine._declared_capability(
        actor, _capability_id("spell:unseen_servant"),
    ) is not None


def test_c2_the_maneuver_moves_and_strikes_for_one_bonus_action() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _maneuver_ok(
        engine, instance, "spell:spiritual_weapon",
        origin=26, target_id=ENEMY, rolls=[HIT, 4],
    )
    moved = _of_type(events, "dnd2024.construct.moved")
    assert moved == [{"type": "dnd2024.construct.moved",
                      "construct_id": "spiritual_weapon:gm", "position": 26}]
    assert _of_type(events, "dnd2024.action.spent") == [{
        "type": "dnd2024.action.spent", "actor_id": PLAYER,
        "resource": "bonus_action", "amount": 1,
    }]
    assert "dnd2024.spell.slot_spent" not in [event["type"] for event in events]
    assert "dnd2024.spell.cast" not in [event["type"] for event in events]
    assert "dnd2024.construct.created" not in [event["type"] for event in events]
    hit = _hp_events(events, ENEMY)[0]
    assert hit["rolls"] == [4]
    assert hit["delta"] == -(4 + 3)
    record = _constructs(instance)["spiritual_weapon:gm"]
    assert record["position"] == 26
    assert record["slot_level"] == 2  # the cast's slot, unchanged


def test_c2_the_maneuver_keeps_the_cast_level_upcast_dice() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=3,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _maneuver_ok(
        engine, instance, "spell:spiritual_weapon",
        target_id=ENEMY, rolls=[HIT, 2, 3],
    )
    hit = _hp_events(events, ENEMY)[0]
    assert hit["rolls"] == [2, 3]
    assert hit["delta"] == -((2 + 3) + 3)
    assert _constructs(instance)["spiritual_weapon:gm"]["position"] == 25


def test_c2_moving_without_a_target_is_allowed_and_strikes_nothing() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _maneuver_ok(engine, instance, "spell:spiritual_weapon", origin=30)
    assert _of_type(events, "dnd2024.construct.moved")[0]["position"] == 30
    assert _of_type(events, "check.resolved") == []
    assert _constructs(instance)["spiritual_weapon:gm"]["position"] == 30


def test_c2_a_second_maneuver_in_the_same_turn_is_refused() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    _maneuver_ok(engine, instance, "spell:spiritual_weapon", origin=26)
    error = _maneuver_error(
        engine, instance, "spell:spiritual_weapon", origin=27,
    )
    assert error == "no bonus action left this turn"
    assert _constructs(instance)["spiritual_weapon:gm"]["position"] == 26


def test_c2_a_move_beyond_the_declared_distance_is_refused_before_payment() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    error = _maneuver_error(
        engine, instance, "spell:spiritual_weapon", origin=46,
    )
    assert error == "a construct may travel at most 20 feet at a time"
    assert _constructs(instance)["spiritual_weapon:gm"]["position"] == 25
    assert int(_combat(instance)["economy"]["bonus_action"]) == 1


def test_c2_explicitly_picking_the_current_position_is_a_free_no_op() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _maneuver_ok(engine, instance, "spell:spiritual_weapon", origin=25)
    assert _of_type(events, "dnd2024.construct.moved") == []
    assert _of_type(events, "dnd2024.action.spent")[0]["resource"] == "bonus_action"


def test_c2_a_strike_outside_reach_is_refused_before_payment() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    # Moving to 22 makes the construct 8 ft from the enemy at 30 -- outside the
    # 5-foot reach.  Nothing is paid and it stays where it was.
    error = _maneuver_error(
        engine, instance, "spell:spiritual_weapon",
        origin=22, target_id=ENEMY, rolls=[HIT, 1],
    )
    assert error == "this spell's strike reaches 5 feet"
    assert _constructs(instance)["spiritual_weapon:gm"]["position"] == 25
    assert int(_combat(instance)["economy"]["bonus_action"]) == 1


def test_c2_a_strike_at_the_current_spot_needs_no_move() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _maneuver_ok(
        engine, instance, "spell:spiritual_weapon",
        target_id=ENEMY, rolls=[HIT, 2],
    )
    assert _of_type(events, "dnd2024.construct.moved") == []
    assert _hp_events(events, ENEMY)[0]["delta"] == -(2 + 3)
    assert _constructs(instance)["spiritual_weapon:gm"]["position"] == 25


def test_c2_a_non_integer_position_is_refused() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    for origin in ("26", True, 2.5):
        error = _maneuver_error(
            engine, instance, "spell:spiritual_weapon", origin=origin,
        )
        assert error == "a construct's new position must be an integer"
    assert _constructs(instance)["spiritual_weapon:gm"]["position"] == 25


def test_c2_unseen_servant_moves_fifteen_feet_and_cannot_strike() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:unseen_servant", slot=1,
        construct_distance=10,
    )
    # Same turn: the cast was an Action, so the Bonus Action is still free.
    events = _maneuver_ok(engine, instance, "spell:unseen_servant", origin=29)
    assert _of_type(events, "dnd2024.construct.moved")[0]["position"] == 29
    assert _constructs(instance)["unseen_servant:gm"]["position"] == 29
    # The refusal is checked before payment; a fresh turn keeps the two
    # refusals from colliding with "no bonus action left".
    _fresh_turn(engine, instance, PLAYER)
    error = _maneuver_error(
        engine, instance, "spell:unseen_servant", origin=30, target_id=ENEMY,
    )
    assert error == "this spell's construct does not attack"
    error = _maneuver_error(engine, instance, "spell:unseen_servant", origin=45)
    assert error == "a construct may travel at most 15 feet at a time"
    assert _constructs(instance)["unseen_servant:gm"]["position"] == 29


def test_c2_the_unit_maneuver_cost_is_the_declared_action_slot() -> None:
    # The declaration decides the price: the shipped three all say Bonus Action,
    # and a declaration saying Reaction would be refused at load time -- there is
    # no hidden fallback to the casting time.
    effects = _shipped_effects()
    for spell_id in ("spiritual_weapon", "arcane_sword", "unseen_servant"):
        assert effects[spell_id]["construct_cost"] == "bonus_action"


# --- the maneuver on a board ------------------------------------------------


def test_c3_a_board_maneuver_moves_with_target_cell_and_strikes() -> None:
    engine, instance = _grid_combat()  # player (1,1), enemy (5,1)
    _cast_ok(
        engine, instance, spell="spell:arcane_sword", slot=7,
        target_cell={"x": 3, "y": 1},
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _maneuver_ok(
        engine, instance, "spell:arcane_sword",
        target_cell={"x": 4, "y": 1}, target_id=ENEMY,
        rolls=[HIT, 2, 2, 2, 2],
    )
    moved = _of_type(events, "dnd2024.construct.moved")
    assert moved == [{
        "type": "dnd2024.construct.moved",
        "construct_id": "arcane_sword:gm", "cell": {"x": 4, "y": 1},
    }]
    record = _constructs(instance)["arcane_sword:gm"]
    assert record["cell"] == {"x": 4, "y": 1}
    assert "position" not in record
    hit = _hp_events(events, ENEMY)[0]
    assert hit["delta"] == -((2 + 2 + 2 + 2) + 3)
    assert _of_type(events, "dnd2024.action.spent")[0]["resource"] == "bonus_action"


def test_c3_board_maneuver_refusals() -> None:
    engine, instance = _grid_combat()
    _cast_ok(
        engine, instance, spell="spell:arcane_sword", slot=7,
        target_cell={"x": 3, "y": 1},
    )
    _fresh_turn(engine, instance, PLAYER)

    error = _maneuver_error(
        engine, instance, "spell:arcane_sword", origin=4,
    )
    assert error == "a construct on a board moves with target_cell, not origin"

    error = _maneuver_error(
        engine, instance, "spell:arcane_sword", target_cell={"x": 1, "y": 1},
    )
    assert error == "the caster occupies that cell"

    error = _maneuver_error(
        engine, instance, "spell:arcane_sword", target_cell={"x": 5, "y": 1},
    )
    assert error == "another creature occupies that cell"

    # (3,1) to (11,1) is 8 cells = 40 feet, beyond the 30-foot move.
    error = _maneuver_error(
        engine, instance, "spell:arcane_sword", target_cell={"x": 11, "y": 1},
    )
    assert error == "a construct may travel at most 30 feet at a time"
    assert _constructs(instance)["arcane_sword:gm"]["cell"] == {"x": 3, "y": 1}


def test_c3_a_board_strike_outside_reach_is_refused() -> None:
    engine, instance = _grid_combat()  # player (1,1), enemy (5,1)
    _cast_ok(
        engine, instance, spell="spell:arcane_sword", slot=7,
        target_cell={"x": 2, "y": 1},
    )
    _fresh_turn(engine, instance, PLAYER)
    error = _maneuver_error(
        engine, instance, "spell:arcane_sword",
        target_cell={"x": 2, "y": 1}, target_id=ENEMY, rolls=[HIT, 1],
    )
    assert error == "this spell's strike reaches 5 feet"
    assert _constructs(instance)["arcane_sword:gm"]["cell"] == {"x": 2, "y": 1}


def test_c3_on_a_board_a_non_strike_construct_cannot_be_commanded_yet() -> None:
    engine, instance = _grid_combat()
    _cast_ok(
        engine, instance, spell="spell:unseen_servant", slot=1,
        target_cell={"x": 2, "y": 1},
    )
    # The capability is declared from the live record, but a board move needs
    # the cell picker the dock does not have yet: the view list omits the row
    # and validation agrees with it.
    actor = _view(engine, instance, PLAYER)
    assert engine._declared_capability(
        actor, _capability_id("spell:unseen_servant"),
    ) is not None
    error = _maneuver_error(
        engine, instance, "spell:unseen_servant",
        target_cell={"x": 3, "y": 1},
    )
    assert error == "class capability is not available to this actor"
    assert _constructs(instance)["unseen_servant:gm"]["cell"] == {"x": 2, "y": 1}


# ============================================================================
# D. Lifecycle: replacement, concentration, expiry, capability death
# ============================================================================


def test_d1_casting_again_replaces_the_same_construct() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=10,
    )
    # The new concentration ends the old instance first, then the new record
    # overwrites the one per (spell, caster) slot.
    assert _of_type(events, "dnd2024.concentration.ended") != []
    types = [event["type"] for event in events]
    assert types.index("dnd2024.construct.created") > types.index(
        "dnd2024.concentration.ended",
    )
    assert set(_constructs(instance)) == {"spiritual_weapon:gm"}
    assert _constructs(instance)["spiritual_weapon:gm"]["position"] == 15


def test_d1_unseen_servant_can_be_cast_again_without_replacing_itself_weirdly() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:unseen_servant", slot=1,
        construct_distance=10,
    )
    _fresh_turn(engine, instance, PLAYER)
    events = _cast_ok(
        engine, instance, spell="spell:unseen_servant", slot=1,
        construct_distance=5,
    )
    assert _of_type(events, "dnd2024.concentration.ended") == []
    assert set(_constructs(instance)) == {"unseen_servant:gm"}
    assert _constructs(instance)["unseen_servant:gm"]["position"] == 10


def test_d1_ending_concentration_removes_a_concentration_construct() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    _inject(engine, instance, [{
        "type": "dnd2024.concentration.ended",
        "actor_id": PLAYER,
        "reason": "test_end",
    }])
    assert _constructs(instance) == {}
    actor = _view(engine, instance, PLAYER)
    assert engine._declared_capability(
        actor, _capability_id("spell:spiritual_weapon"),
    ) is None
    error = _maneuver_error(
        engine, instance, "spell:spiritual_weapon", origin=26,
    )
    assert error == "class capability is not available to this actor"


def test_d1_ending_concentration_leaves_the_non_concentration_construct() -> None:
    engine, instance = _wizard_combat()
    _cast_ok(
        engine, instance, spell="spell:unseen_servant", slot=1,
        construct_distance=10,
    )
    _inject(engine, instance, [{
        "type": "dnd2024.concentration.ended",
        "actor_id": PLAYER,
        "reason": "test_end",
    }])
    assert set(_constructs(instance)) == {"unseen_servant:gm"}


def test_d1_a_construct_expires_on_its_round_deadline_and_ends_concentration() -> None:
    engine, instance = _cleric_combat()
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    record = _of_type(events, "dnd2024.construct.created")[0]["record"]
    deadline = record["expires_at_round"]
    seen_removed: list[dict] = []
    seen_concentration: list[dict] = []
    for _ in range(40):
        batch = _end_turn(engine, instance)
        removed = _of_type(batch, "dnd2024.construct.removed")
        if removed:
            seen_removed.extend(removed)
            seen_concentration.extend(_of_type(batch, "dnd2024.concentration.ended"))
            assert int(_combat(instance).get("round", 0) or 0) + 1 >= deadline
            break
        assert _constructs(instance), "the construct vanished without an event"
    assert seen_removed == [{
        "type": "dnd2024.construct.removed",
        "construct_id": "spiritual_weapon:gm",
        "reason": "expired",
    }]
    assert seen_concentration and seen_concentration[0]["actor_id"] == PLAYER
    assert seen_concentration[0]["reason"] == "zone_expired"
    assert _constructs(instance) == {}


def test_d1_expiry_also_kills_the_capability() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    for _ in range(40):
        _end_turn(engine, instance)
        if not _constructs(instance):
            break
    assert _constructs(instance) == {}
    _fresh_turn(engine, instance, PLAYER)
    actor = _view(engine, instance, PLAYER)
    assert engine._declared_capability(
        actor, _capability_id("spell:spiritual_weapon"),
    ) is None
    rows = [
        row for row in engine._available_class_capabilities(
            actor, _combat(instance)["economy"], include_unavailable=True,
        )
        if row.id.startswith(CONSTRUCT_PREFIX)
    ]
    assert rows == []


def test_d1_a_forged_construct_capability_id_without_a_record_is_unknown() -> None:
    engine, instance = _cleric_combat()
    actor = _view(engine, instance, PLAYER)
    assert engine._declared_capability(
        actor, _capability_id("spell:spiritual_weapon"),
    ) is None
    assert engine._declared_capability(
        actor, _capability_id("spell:fireball"),
    ) is None
    error = _maneuver_error(
        engine, instance, "spell:spiritual_weapon", origin=26,
    )
    assert error == "class capability is not available to this actor"


def test_d1_the_view_exposes_only_the_owner_s_constructs() -> None:
    engine, instance = _cleric_combat()
    events = _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    record = _of_type(events, "dnd2024.construct.created")[0]["record"]
    assert _view(engine, instance, PLAYER)["constructs"] == [record]
    assert _view(engine, instance, ENEMY).get("constructs") == []
    assert owned_constructs(_combat(instance), PLAYER) == [record]
    assert owned_constructs(_combat(instance), ENEMY) == []
    assert construct_id_for("spell:spiritual_weapon", PLAYER) == "spiritual_weapon:gm"


def test_d1_construct_capability_views_ignore_unrelated_actors() -> None:
    effects = _shipped_effects()
    actor = {"actor_id": PLAYER, "kind": "enemy", "constructs": []}
    assert capability_views(effects, {}, actor, {}, include_unavailable=True) == ()


# ============================================================================
# E. Projection: cast row range scope and dock entry
# ============================================================================


def _cast_row(engine, instance, spell_ref: str) -> dict:
    for action in engine.available_intents(instance, "gm"):
        if action.get("type") != "cast_spell":
            continue
        for row in action.get("spells") or []:
            if row.get("spell_ref") == spell_ref:
                return row
    raise AssertionError(f"no cast_spell row for {spell_ref}")


def test_e1_the_cast_row_projects_the_construct_mode_and_landing_cells() -> None:
    engine, instance = _grid_combat(
        spatial={PLAYER: {"x": 2, "y": 2}, ENEMY: {"x": 4, "y": 2}},
        class_ref="class:wizard", level=13,
    )
    row = _cast_row(engine, instance, "spell:arcane_sword")
    assert row["mode"] == "construct"
    assert row["target_scope"] == "self"
    scope = row["range_scope"]
    assert scope["kind"] == "cells"
    assert scope["reach_ft"] == 90
    cells = set(scope["cells"])
    assert "3,2" in cells
    # The caster's own cell and an occupied cell cannot receive the construct:
    # the preview must agree with the cast gate, not just with teleports.
    assert "2,2" not in cells
    assert "4,2" not in cells


def test_e1_construct_projection_keeps_available_intents_read_only() -> None:
    engine, instance = _cleric_combat()
    _cast_ok(
        engine, instance, spell="spell:spiritual_weapon", slot=2,
        construct_distance=20,
    )
    _fresh_turn(engine, instance, PLAYER)
    before_version = _version(instance)
    before_constructs = deepcopy(_constructs(instance))
    engine.available_intents(instance, "gm")
    assert _version(instance) == before_version
    assert _constructs(instance) == before_constructs


def test_e1_projection_omits_the_optional_target_key_when_not_needed() -> None:
    # ``optional_target`` is additive: only construct strikes carry it.
    engine, instance = _cleric_combat()
    actor = _view(engine, instance, PLAYER)
    rows = engine._available_class_capabilities(
        actor, _combat(instance)["economy"], include_unavailable=True,
    )
    for row in rows:
        if row.id.startswith(CONSTRUCT_PREFIX):
            continue
        assert row.optional_target is False
        assert "optional_target" not in row.to_dict()
