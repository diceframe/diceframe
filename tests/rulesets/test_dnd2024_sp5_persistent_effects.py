"""S0-SP5: persistent spell effects go through the state-effect framework.

One rule, three carriers: a spell's lasting effect is a **state**
(`condition_effects`, `kind: "effect"`). The catalog declares what it means; the
instance carries what it means for *this* target and *this* cast.

* `mage_armor` / `barkskin` -- AC **floor**, not a bonus. "AC of 17 if its AC is
  lower" and "base AC becomes 13 plus Dex" are the same shape: take the higher.
  Reading either as a bonus would turn Barkskin into AC+17.
* `acid_arrow` -- 4d4 on hit, then 2d4 at the end of the target's next turn; on
  a miss, half of the initial damage only, with no delayed state.

What is pinned beyond the numbers: two Acid Arrows on one target must both pay
out (the condition map is keyed by code, so the second would otherwise overwrite
the first), and an hour-long buff must have an ending on the world clock -- it
has no turn counter and no maintainer, so without `expires_at_minute` it would
never end (GAP-59).

Barkskin is not on the wizard list, so its AC read is exercised by injecting the
state the application path would write; the *write* path is covered end to end
by Mage Armor, which differs only in its base value.
"""

from __future__ import annotations

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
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
    start_combat(engine, instance, hp=100)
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
    assert int(condition["armor_class_min"]) == 13 + dex_mod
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
        instance, applied, engine.catalog.effects["acid_arrow_acid"], target, "", 2,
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
