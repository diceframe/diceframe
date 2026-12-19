"""S0-SP5: persistent spell effects go through the state-effect framework.

One rule, three carriers: a spell's lasting effect is a **state**
(`condition_effects`, `kind: "effect"`). The catalog declares what it means; the
instance carries what it means for *this* target and *this* cast.

* `mage_armor` -- replaces **base** AC with 13 + Dex, so Shield of Faith (+2)
  and Shield (+5) still stack on top;
* `barkskin` -- a **final** AC floor of 17, applied after bonuses. A base 12
  creature with Shield of Faith has AC 17, not 19. Reading either as a flat
  bonus would turn Barkskin into AC+17.
* `acid_arrow` -- 4d4 on hit, then 2d4 at the end of the target's next turn; on
  a miss, half of the initial damage only, with no delayed state.

What is pinned beyond the numbers: two Acid Arrows on one target must both pay
out (the condition map is keyed by code, so the second would otherwise overwrite
the first), and an hour-long buff must have an ending on the world clock -- it
has no turn counter and no maintainer, so without `expires_at_minute` it would
never end (GAP-59).

Barkskin is not on the wizard list, so its AC read is exercised by injecting the
state the application path would write; the *write* path is covered end to end
by Mage Armor. Its own cast is pinned through a druid: Barkskin is a Bonus
Action with no concentration, matching SRD 5.2.1, and it runs an hour on the
world clock.

Two paths apply a spell-made state -- combat's spell resolution and
exploration's buff branch -- and both must stamp the same facts, because every
reader looks at the instance alone. And the world-clock sweep must not turn on
the instance it is asked to keep: a buff that ran out between two fights ends
in the batch that starts the next one, and a recast made in a sweeping intent
survives it.
"""

from __future__ import annotations

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class
from src.rulesets.dnd2024.exploration import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
    monk_instance,
    start_combat,
)

from test_dnd2024_sp2_condition_depth import _cast, _turn_to

FILLER = [
    "spell:shield", "spell:magic_missile", "spell:thunderwave",
    "spell:sleep", "spell:charm_person", "spell:burning_hands",
    "spell:chromatic_orb", "spell:color_spray", "spell:fog_cloud",
    "spell:jump", "spell:longstrider", "spell:acid_arrow", "spell:mage_armor",
    "spell:mirror_image", "spell:misty_step", "spell:detect_magic",
]
CANTRIPS = [
    "spell:fire_bolt", "spell:ray_of_frost", "spell:light", "spell:mage_hand",
]


def _choices(runtime: Dnd2024Runtime, level: int, focus: str) -> dict:
    """Spell choices around one focus spell, never duplicating it.

    ``_choices`` in the SP2 module replaces the last slot with the focus, which
    duplicates it when the focus is already part of the filler list.  This copy
    removes the focus from the filler first.
    """

    selection = Dnd2024SpellSelection(runtime.load_bundle("en"))
    requirements = selection.requirements("class:wizard", level)
    count = int(requirements["prepared_spell_count"])
    minimum = int(requirements["spellbook_minimum"])
    cap = int(requirements["maximum_spell_level"])
    focus_level = int((selection.catalog.get(focus) or {}).get("level", 0))
    filler = [ref for ref in FILLER if ref != focus]
    prepared = list(filler[:count])
    book = list(filler[:minimum])
    if cap >= focus_level:
        prepared[-1] = focus
        book[-1] = focus
    return {
        "cantrip_refs": CANTRIPS[: requirements["cantrip_count"]],
        "prepared_spell_refs": prepared,
        "spellbook_refs": book,
    }


def _sheet(runtime: Dnd2024Runtime, *, focus: str, level: int = 3) -> dict:
    draft = monk_draft(runtime)
    draft.update(
        class_ref="class:wizard",
        class_skill_refs=["skill:arcana", "skill:history"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:wizard_a",
        base_abilities={
            "str": 8, "dex": 13, "con": 14, "int": 15, "wis": 12, "cha": 10,
        },
        class_spell_choices=_choices(runtime, 1, focus),
    )
    sheet = runtime.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < level:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = runtime.preview_advancement(None, sheet, {})
        picks = advancement_choices(preview)
        picks["class_spell_choices"] = _choices(runtime, next_level, focus)
        preview = runtime.preview_advancement(None, sheet, picks)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, picks)
    return sheet


def _combat(*, focus: str, level: int = 3):
    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(
        runtime, _sheet(runtime, focus=focus, level=level), uid="gm",
    )
    # 酸液箭是远程法术攻击：目标放到 5 尺外，只测初始段与持续段。
    start_combat(engine, instance, hp=100, position=30)
    _turn_to(engine, instance, "player:gm")
    return runtime, engine, instance


def _conditions(engine, instance, actor_id: str = "enemy:goblin-1") -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, actor_id)["conditions"]


def _view(engine, instance, actor_id: str) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, actor_id)


def _end_turn(engine, instance, actor_id: str) -> list[dict]:
    intent = {
        "intent_id": f"end:{actor_id}:{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn", "submitted_by": "gm", "actor_id": actor_id,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


def _inject(engine, instance, events: list[dict]) -> None:
    from src.rulesets.events import stable_batch_id

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "srd-5.2.1:p37:sear-undead",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True


def _of_type(events: list[dict], event_type: str, **match) -> list[dict]:
    return [
        event for event in events
        if event["type"] == event_type
        and all(event.get(key) == value for key, value in match.items())
    ]


# --- the AC floor ---------------------------------------------------------

def test_mage_armor_sets_base_ac_to_thirteen_plus_dex() -> None:
    _, engine, instance = _combat(focus="spell:mage_armor")
    target = _view(engine, instance, "player:gm")
    before = effective_armor_class(target)
    dex_mod = (int(target["abilities"]["dex"]) - 10) // 2

    _cast(engine, instance, "spell:mage_armor", 1, ["player:gm"])

    condition = _conditions(engine, instance, "player:gm")["mage_armored"]
    assert int(condition["armor_class_base_min"]) == 13 + dex_mod
    assert effective_armor_class(_view(engine, instance, "player:gm")) == max(
        before, 13 + dex_mod,
    )


def test_barkskin_seventeen_is_a_floor_not_a_bonus() -> None:
    """The catalog value and its resolution agree; a high AC is not lowered."""

    runtime = Dnd2024Runtime()
    effects = runtime.load_bundle("en").get("combat_catalog", "srd_combat_core")[
        "condition_effects"
    ]
    assert effects["barkskinned"]["armor_class_min"] == {"base": 17}

    _, engine, instance = _combat(focus="spell:mage_armor")
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "barkskinned", "armor_class_min": 17,
        "duration": "1_hour", "source_actor_id": "player:gm",
    }])

    view = _view(engine, instance, "player:gm")
    assert effective_armor_class(view) == 17

    # 高于下限时保持原值：17 是"若更低则视为 17"，不是"加 17"。
    view["armor_class"] = 18
    assert effective_armor_class(view) == 18


def test_barkskin_floors_final_ac_while_mage_armor_replaces_the_base() -> None:
    """The two AC effects apply at different points in the order of operations.

    Barkskin's 17 is checked *after* bonuses, so Shield of Faith raises a base
    12 to 14 and the floor lifts it to 17 -- not to 19. Mage Armor's 13 + Dex
    replaces the base, so the same +2 stacks on top of it normally.
    """

    # 旧存档里 `shield_of_faith` 实例是空块（S0-MV S1 之前没有盖章字段）：
    # 生产路径把目录注册表传进来，按声明补回 +2；盖章后的新实例则自带数字。
    registry = {"shield_of_faith": {"armor_class_bonus": 2}}
    bark = {
        "actor_id": "x", "armor_class": 12,
        "conditions": {"barkskinned": {"armor_class_min": 17}},
    }
    assert effective_armor_class(bark) == 17
    bark["conditions"]["shield_of_faith"] = {}
    assert effective_armor_class(bark, registry) == 17
    bark["conditions"]["shield"] = {"armor_class_bonus": 5}
    assert effective_armor_class(bark, registry) == 19

    mage = {
        "actor_id": "y", "armor_class": 12,
        "conditions": {
            "mage_armored": {"armor_class_base_min": 13},
            "shield_of_faith": {},
        },
    }
    assert effective_armor_class(mage, registry) == 15
    mage["conditions"]["shield_of_faith"] = {"armor_class_bonus": 2}
    assert effective_armor_class(mage) == 15


def test_an_hour_long_buff_has_a_world_clock_deadline() -> None:
    """No turn counter, no concentration — without a deadline it never ends."""

    _, engine, instance = _combat(focus="spell:mage_armor")
    _cast(engine, instance, "spell:mage_armor", 1, ["player:gm"])

    condition = _conditions(engine, instance, "player:gm")["mage_armored"]
    assert "turns_remaining" not in condition
    assert isinstance(condition["expires_at_minute"], int)
    assert condition["expires_at_minute"] >= 8 * 60


# --- acid arrow -----------------------------------------------------------

def test_acid_arrow_hits_for_four_d4_and_schedules_two_d4() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow")

    events = _cast(
        engine, instance, "spell:acid_arrow", 2, ["enemy:goblin-1"],
        # d20 15 命中；4d4 = 1+1+1+1 = 4。
        rolls=[15, 1, 1, 1, 1],
    )

    damage = _of_type(events, "resource.changed", damage_type="acid")
    assert [event["amount"] for event in damage] == [4]
    ticks = _conditions(engine, instance)["acid_arrow_acid"]["ticks"]
    assert len(ticks) == 1
    assert ticks[0]["damage"] == "2d4"
    assert ticks[0]["at"] == "holder_turn_end"


def test_acid_arrow_pays_out_at_the_end_of_the_targets_next_turn() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow")
    _cast(
        engine, instance, "spell:acid_arrow", 2, ["enemy:goblin-1"],
        rolls=[15, 1, 1, 1, 1],
    )

    _end_turn(engine, instance, "player:gm")
    assert "acid_arrow_acid" in _conditions(engine, instance), (
        "施法者回合结束不该提前结算"
    )

    events = _end_turn(engine, instance, "enemy:goblin-1")

    tick = _of_type(events, "resource.changed", damage_type="acid")
    # 本次意图的 rng 是新的序列：2d4 各取最小值 1，共 2。
    assert [event["amount"] for event in tick] == [2]
    assert "acid_arrow_acid" not in _conditions(engine, instance)


def test_acid_arrow_miss_halves_the_initial_damage_and_leaves_no_state() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow")

    events = _cast(
        engine, instance, "spell:acid_arrow", 2, ["enemy:goblin-1"],
        # d20 1 必失；初始 4d4 = 4+4+4+4 = 16，折半是 8。
        rolls=[1, 4, 4, 4, 4],
    )

    damage = _of_type(events, "resource.changed", damage_type="acid")
    assert [event["amount"] for event in damage] == [8]
    assert "acid_arrow_acid" not in _conditions(engine, instance), (
        "未命中不生成延迟段"
    )


def test_acid_arrow_miss_that_kills_the_last_enemy_ends_combat() -> None:
    """The splash is still damage: it must feed the same defeat accounting.

    Read as a bare event append, the half-on-miss branch left the last enemy at
    0 HP with no `combat.ended`, so the fight could not finish.
    """

    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(
        runtime, _sheet(runtime, focus="spell:acid_arrow"), uid="gm",
    )
    start_combat(engine, instance, hp=1)
    _turn_to(engine, instance, "player:gm")

    events = _cast(
        engine, instance, "spell:acid_arrow", 2, ["enemy:goblin-1"],
        rolls=[1, 4, 4, 4, 4],
    )

    assert _of_type(events, "dnd2024.combat.ended", reason="victory")


def test_acid_arrow_miss_splash_triggers_a_concentration_save() -> None:
    """Half damage can break concentration even though the attack missed."""

    from src.rulesets.dnd2024.combat.primitives import canonical

    _, engine, instance = _combat(focus="spell:acid_arrow")
    canonical(instance.get_character_sheet("gm"))["spellcasting"]["class"][
        "concentration"
    ] = {"spell_ref": "spell:bless"}
    combat = ruleset_runtime.state(instance)["combat"]
    events = engine._spell_events(instance, combat, {
        "intent_id": "splash-concentration", "type": "cast_spell",
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:acid_arrow", "slot_level": 2,
        "target_ids": ["player:gm"],
    }, SequenceRng([1, 4, 4, 4, 4, 10]))

    check = _of_type(events, "check.resolved", kind="concentration")
    assert len(check) == 1
    # 8 damage -> DC max(10, 8 // 2) == 10.
    assert check[0]["target"] == 10


def test_a_persistent_tick_triggers_the_holders_concentration_save() -> None:
    from src.rulesets.dnd2024.combat.primitives import canonical

    _, engine, instance = _combat(focus="spell:acid_arrow")
    canonical(instance.get_character_sheet("gm"))["spellcasting"]["class"][
        "concentration"
    ] = {"spell_ref": "spell:bless"}
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "acid_arrow_acid", "source_actor_id": "player:gm",
        "source_spell_ref": "spell:acid_arrow",
        "duration": "target_turn_end",
        "ticks": [{
            "at": "holder_turn_end", "damage": "2d4", "damage_type": "acid",
            "upcast_damage": "1d4", "slot_level": 2, "spell_level": 2,
            "source_actor_id": "player:gm",
        }],
    }])

    events = _end_turn(engine, instance, "player:gm")

    check = _of_type(events, "check.resolved", kind="concentration")
    assert len(check) == 1
    # 2 damage (the fixture's rng floor) -> DC max(10, 1) == 10.
    assert check[0]["target"] == 10


def test_a_second_acid_arrow_appends_instead_of_overwriting() -> None:
    """The condition map is keyed by code; a second hit must not replace it.

    Two casters can put Acid Arrow on one target in the same round, and the
    second ``condition.applied`` overwrites the first in the reducer. So the
    pending list is accumulated when the state is stamped, not left to the
    reducer to merge -- which is what this pins.
    """

    _, engine, instance = _combat(focus="spell:acid_arrow")
    _cast(
        engine, instance, "spell:acid_arrow", 2, ["enemy:goblin-1"],
        rolls=[15, 1, 1, 1, 1],
    )
    target = _view(engine, instance, "enemy:goblin-1")
    assert len(target["conditions"]["acid_arrow_acid"]["ticks"]) == 1

    applied: dict = {
        "condition": "acid_arrow_acid", "source_actor_id": "player:gm",
        "source_spell_ref": "spell:acid_arrow",
    }
    engine._stamp_persistent_effect(
        instance, applied, engine.catalog.effects["acid_arrow_acid"], target,
        "", 2, 2,
    )

    assert len(applied["ticks"]) == 2


def test_acid_arrow_upcast_records_the_slot_for_both_segments() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow", level=5)

    events = _cast(
        engine, instance, "spell:acid_arrow", 3, ["enemy:goblin-1"],
        # 3 环：初始 5d4 = 5 点。
        rolls=[15, 1, 1, 1, 1, 1],
    )

    damage = _of_type(events, "resource.changed", damage_type="acid")
    assert [sum(event["rolls"]) for event in damage] == [5]
    tick = _conditions(engine, instance)["acid_arrow_acid"]["ticks"][0]
    assert tick["slot_level"] == 3
    assert tick["upcast_damage"] == "1d4"


def test_acid_arrow_upcast_tick_rolls_the_extra_die() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow", level=5)
    _cast(
        engine, instance, "spell:acid_arrow", 3, ["enemy:goblin-1"],
        rolls=[15, 1, 1, 1, 1, 1],
    )

    _end_turn(engine, instance, "player:gm")
    events = _end_turn(engine, instance, "enemy:goblin-1")

    tick = _of_type(events, "resource.changed", damage_type="acid")
    assert len(tick) == 1
    # 3 环的延迟段是 3d4（2d4 + 1d4），全部取 1 → 3 点。
    assert tick[0]["amount"] == 3
    assert len(tick[0]["rolls"]) == 3


# --- load-time refusal ----------------------------------------------------

def test_a_tick_trigger_that_nothing_consumes_is_refused() -> None:
    """Declaring `caster_turn_start` would be damage that never lands."""

    import pytest

    from src.rulesets.dnd2024.combat.catalog import (
        CombatCatalogError,
        Dnd2024CombatCatalog,
    )

    with pytest.raises(CombatCatalogError):
        Dnd2024CombatCatalog._validated_conditions({
            "bad": {
                "kind": "effect", "source_ref": "spell:acid_arrow",
                "tick": {"at": "caster_turn_start", "damage": "2d4",
                         "damage_type": "acid"},
            },
        })


def test_an_ac_floor_without_a_base_is_refused() -> None:
    import pytest

    from src.rulesets.dnd2024.combat.catalog import (
        CombatCatalogError,
        Dnd2024CombatCatalog,
    )

    with pytest.raises(CombatCatalogError):
        Dnd2024CombatCatalog._validated_conditions({
            "bad": {
                "kind": "effect", "source_ref": "spell:barkskin",
                "armor_class_min": {"plus_dex": True},
            },
        })


def test_a_tick_with_an_unknown_damage_type_is_refused() -> None:
    import pytest

    from src.rulesets.dnd2024.combat.catalog import (
        CombatCatalogError,
        Dnd2024CombatCatalog,
    )

    with pytest.raises(CombatCatalogError):
        Dnd2024CombatCatalog._validated_conditions({
            "bad": {
                "kind": "effect", "source_ref": "spell:acid_arrow",
                "tick": {
                    "at": "holder_turn_end", "damage": "2d4",
                    # `sonic` is not a 2024 damage type; without a load-time
                    # check the resistance path would silently treat it as
                    # untyped at the holder's turn end.
                    "damage_type": "sonic",
                },
            },
        })


def test_a_tick_upcast_die_must_match_the_base_die() -> None:
    import pytest

    from src.rulesets.dnd2024.combat.catalog import (
        CombatCatalogError,
        Dnd2024CombatCatalog,
    )

    with pytest.raises(CombatCatalogError):
        Dnd2024CombatCatalog._validated_conditions({
            "bad": {
                "kind": "effect", "source_ref": "spell:acid_arrow",
                "tick": {
                    "at": "holder_turn_end", "damage": "2d4",
                    "damage_type": "acid", "upcast_damage": "1d6",
                },
            },
        })


# --- the second cast path, and the sweep -----------------------------------


def _exploration_cast(instance, spell_ref: str, slot_level: int, targets: list[str]) -> None:
    """Cast through the exploration engine, the way a buff is cast on the road."""

    runtime = Dnd2024Runtime()
    exploration = Dnd2024ExplorationEngine(runtime.load_bundle("en"), locale="en")
    result = exploration.resolve_intent(instance, {
        "intent_id": f"explore:{spell_ref}", "type": "exploration.cast_spell",
        "submitted_by": "gm", "actor_id": "player:gm", "spell_ref": spell_ref,
        "slot_level": slot_level, "target_ids": targets,
        "expected_version": int((ruleset_runtime.state(instance) or {}).get("version", 0) or 0),
    }, SequenceRng([]))
    assert result["ok"], result
    assert exploration.apply_batch(instance, result["event_batch"])["applied"]


def _start_fight(engine, instance, *, intent_id: str) -> list[dict]:
    """Start a fight at whatever version the state has reached."""

    started = engine.resolve_intent(instance, {
        "intent_id": intent_id, "type": "combat.start", "submitted_by": "gm",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "enemies": [goblin(position=5, hp=100)],
    }, SequenceRng([20, 1]))
    assert started["ok"], started
    assert engine.apply_batch(instance, started["event_batch"])["applied"]
    return started["event_batch"]["events"]


def test_a_buff_cast_while_exploring_carries_its_facts_into_combat() -> None:
    """Mage Armor lasts eight hours and is normally cast while travelling.

    The AC floor lives on the instance and the combat AC read never consults the
    catalog, so a cast that does not stamp it leaves a condition that does
    nothing in the fight it was prepared for.
    """

    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(
        runtime, _sheet(runtime, focus="spell:mage_armor"), uid="gm",
    )
    instance.world_state = {"clock": {"day": 1, "minute": 0}}

    _exploration_cast(instance, "spell:mage_armor", 1, ["player:gm"])

    _start_fight(engine, instance, intent_id="road-then-fight")
    view = _view(engine, instance, "player:gm")
    dex_mod = (int(view["abilities"]["dex"]) - 10) // 2
    condition = _conditions(engine, instance, "player:gm")["mage_armored"]
    assert int(condition["armor_class_base_min"]) == 13 + dex_mod
    assert int(condition["expires_at_minute"]) == 8 * 60
    assert effective_armor_class(view) == max(int(view["armor_class"]), 13 + dex_mod)


DRUID_PREPARED = [
    "spell:cure_wounds", "spell:entangle", "spell:faerie_fire", "spell:fog_cloud",
    "spell:healing_word", "spell:charm_person", "spell:jump", "spell:longstrider",
    "spell:detect_magic", "spell:goodberry", "spell:animal_friendship",
]


def _druid_choices(runtime: Dnd2024Runtime, level: int) -> dict:
    selection = Dnd2024SpellSelection(runtime.load_bundle("en"))
    requirements = selection.requirements("class:druid", level)
    count = int(requirements["prepared_spell_count"])
    prepared = list(DRUID_PREPARED[:count])
    if int(requirements["maximum_spell_level"]) >= 2:
        prepared[-1] = "spell:barkskin"
    return {
        "cantrip_refs": ["spell:guidance", "spell:starry_wisp"][: requirements["cantrip_count"]],
        "prepared_spell_refs": prepared,
    }


def _druid_sheet(runtime: Dnd2024Runtime) -> dict:
    """A level 3 druid with Barkskin prepared; the wizard fixture cannot cast it."""

    draft = monk_draft(runtime)
    draft.update(
        class_ref="class:druid", class_tool_refs=[],
        equipment_package_ref="equipment_package:druid_a",
        ability_method="point_buy",
        base_abilities={
            "str": 8, "dex": 14, "con": 14, "int": 8, "wis": 15, "cha": 12,
        },
        class_spell_choices=_druid_choices(runtime, 1),
    )
    choices = runtime.builder_choices(None, draft)
    taken = set(draft["species_skill_refs"])
    draft["class_skill_refs"] = [
        item["ref"] for item in choices["class_skills"] if item["ref"] not in taken
    ][: int(choices["class_skill_count"])]
    sheet = runtime.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < 3:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        picks = advancement_choices(runtime.preview_advancement(None, sheet, {}))
        picks["class_spell_choices"] = _druid_choices(runtime, next_level)
        preview = runtime.preview_advancement(None, sheet, picks)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, picks)
    return sheet


def test_barkskin_is_a_bonus_action_and_needs_no_concentration() -> None:
    """The rulebook row: Bonus Action, no concentration, 1 hour.

    An earlier correction followed a shipped row that contradicted SRD 5.2.1.
    This pins the 2024 data: a Bonus Action, a world-clock deadline, and no
    maintainer, so nothing removes it out from under the caster.
    """

    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    effect = bundle.get("combat_catalog", "srd_combat_core")["spell_effects"]["barkskin"]
    assert not effect.get("concentration")
    assert effect["condition_duration"] == "1_hour"
    spell = Dnd2024SpellCatalog.from_bundle(bundle).get("spell:barkskin")
    assert spell["casting_time"] == "Bonus Action"
    assert spell["concentration"] is False
    assert spell["duration"] == "1 hour"

    engine, instance = monk_instance(runtime, _druid_sheet(runtime), uid="gm")
    start_combat(engine, instance, hp=100)
    events = _cast(engine, instance, "spell:barkskin", 2, ["player:gm"])

    assert _of_type(events, "dnd2024.action.spent", resource="bonus_action")
    assert not _of_type(events, "dnd2024.action.spent", resource="action")
    condition = _conditions(engine, instance, "player:gm")["barkskinned"]
    assert not condition.get("concentration_owner")
    # 没有维护者，所以这条一小时的状态必须有自己的世界时钟截止时间；
    # 否则它永远不结束（GAP-59）。
    assert int(condition["expires_at_minute"]) == 60


def _expired_mage_armor(deadline: int = 8 * 60) -> dict:
    # 14 is 13 + this fixture's Dex modifier (+1): the expired floor would
    # change the attack roll's target if resolution did not stage the removal.
    return {
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "mage_armored", "armor_class_base_min": 14,
        "duration": "8_hour", "source_actor_id": "player:gm",
        "expires_at_minute": deadline,
    }


def test_a_buff_that_ran_out_ends_in_the_batch_that_starts_the_next_fight() -> None:
    """No turn order exists yet, so nothing has swept it since the deadline passed.

    Gated on the turn order, the sweep only ran one intent into the new fight,
    and that intent -- here the first attack on the wearer -- was resolved
    against the floor that had already run out.
    """

    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(
        runtime, _sheet(runtime, focus="spell:mage_armor"), uid="gm",
    )
    _inject(engine, instance, [_expired_mage_armor()])
    instance.world_state = {"clock": {"day": 1, "minute": 8 * 60 + 1}}
    assert "mage_armored" in _conditions(engine, instance, "player:gm")

    events = _start_fight(engine, instance, intent_id="first-fight")
    assert _of_type(
        events, "condition.removed",
        target_id="player:gm", condition="mage_armored", reason="duration expired",
    )
    assert "mage_armored" not in _conditions(engine, instance, "player:gm")

    # 第一句真正的意图不再按过期的地板结算。
    _turn_to(engine, instance, "enemy:goblin-1")
    attack = engine.resolve_intent(instance, {
        "intent_id": "late-attack", "type": "attack", "submitted_by": "gm",
        "actor_id": "enemy:goblin-1", "target_id": "player:gm",
        "attack_id": "scimitar",
        "expected_version": ruleset_runtime.state(instance)["version"],
    }, SequenceRng([15, 4]))
    assert attack["ok"], attack
    check = _of_type(attack["event_batch"]["events"], "check.resolved", kind="attack")
    assert [event["target"] for event in check] == [
        int(_view(engine, instance, "player:gm")["armor_class"]),
    ]


def test_an_attack_in_the_sweeping_intent_rolls_against_post_expiry_ac() -> None:
    """The removal event must describe the state the roll actually used.

    The old sweep ran after resolution and only inserted an event: the attack
    still read the expired Mage Armor floor, so the log said "removed" before
    "check.resolved" while the check's target was the pre-removal AC.
    """

    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(
        runtime, _sheet(runtime, focus="spell:mage_armor"), uid="gm",
    )
    start_combat(engine, instance, hp=100)
    _turn_to(engine, instance, "enemy:goblin-1")
    _inject(engine, instance, [_expired_mage_armor()])
    instance.world_state = {"clock": {"day": 1, "minute": 8 * 60 + 1}}

    base_ac = int(_view(engine, instance, "player:gm")["armor_class"])
    assert base_ac < 14, "the fixture must make the expired floor observable"

    result = engine.resolve_intent(instance, {
        "intent_id": "sweep-attack", "type": "attack", "submitted_by": "gm",
        "actor_id": "enemy:goblin-1", "target_id": "player:gm",
        "attack_id": "scimitar",
        "expected_version": ruleset_runtime.state(instance)["version"],
    }, SequenceRng([15, 4]))
    assert result["ok"], result
    events = result["event_batch"]["events"]

    check = _of_type(events, "check.resolved", kind="attack")[0]
    removal = next(
        index for index, event in enumerate(events)
        if event["type"] == "condition.removed"
        and event.get("condition") == "mage_armored"
    )
    # Snapshot and event log agree: the roll's target is the post-expiry AC,
    # and the removal it reports precedes the roll it affected.
    assert check["target"] == base_ac
    assert removal < events.index(check)

    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    assert "mage_armored" not in _conditions(engine, instance, "player:gm")


def test_recasting_in_the_intent_that_sweeps_the_old_cast_keeps_the_new_one() -> None:
    _, engine, instance = _combat(focus="spell:mage_armor")
    _inject(engine, instance, [_expired_mage_armor()])
    instance.world_state = {"clock": {"day": 1, "minute": 8 * 60 + 1}}
    slots_before = dict(_view(engine, instance, "player:gm")["slots"])

    events = _cast(engine, instance, "spell:mage_armor", 1, ["player:gm"])

    removed = [
        index for index, event in enumerate(events)
        if event["type"] == "condition.removed" and event.get("condition") == "mage_armored"
    ]
    applied = [
        index for index, event in enumerate(events)
        if event["type"] == "condition.applied" and event.get("condition") == "mage_armored"
    ]
    # 旧的先走，新的再来：反过来"移除"会按条件码把刚落地的实例一起删掉。
    assert removed and applied, events
    assert max(removed) < min(applied)
    condition = _conditions(engine, instance, "player:gm")["mage_armored"]
    assert int(condition["expires_at_minute"]) == 16 * 60 + 1
    assert _view(engine, instance, "player:gm")["slots"]["1"] == slots_before["1"] - 1
