"""S0-GEO1 step 2: a zone that acts on whoever is inside it.

An area used to be one of two things: a single moment, or an environment fact.
`stinking_cloud` is neither -- it lands a volume and then, at the start of each
occupant's turn, forces a CON save or Poisons them until the end of that turn.

What this pins:

* the settlement fires at the *holder's* turn start, from the zone's own save DC,
  and only for creatures the zone actually contains (per its projection);
* a successful save produces the check and no condition;
* the same zone cannot settle the same creature twice at one boundary;
* load-time refusal for the triggers and shapes this slice does not evaluate,
  because a declaration nobody runs reads like support and does nothing.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class  # noqa: F401
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
    monk_instance,
    start_combat,
)

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
FOCUS = "spell:stinking_cloud"

FILLER = [
    "spell:shield", "spell:magic_missile", "spell:thunderwave", "spell:sleep",
    "spell:charm_person", "spell:burning_hands", "spell:chromatic_orb",
    "spell:color_spray", "spell:fog_cloud", "spell:jump", "spell:longstrider",
    "spell:mirror_image", "spell:misty_step", "spell:detect_magic",
    "spell:acid_arrow", "spell:mage_armor",
]
CANTRIPS = ["spell:fire_bolt", "spell:ray_of_frost", "spell:light", "spell:mage_hand"]


def _choices(runtime: Dnd2024Runtime, level: int, focus: str = FOCUS) -> dict:
    selection = Dnd2024SpellSelection(runtime.load_bundle("en"))
    requirements = selection.requirements("class:wizard", level)
    count = int(requirements["prepared_spell_count"])
    minimum = int(requirements["spellbook_minimum"])
    cap = int(requirements["maximum_spell_level"])
    filler = [ref for ref in FILLER if ref != focus]
    prepared = list(filler[:count])
    book = list(filler[:minimum])
    if cap >= 3:
        prepared[-1] = focus
        book[-1] = focus
    return {
        "cantrip_refs": CANTRIPS[: requirements["cantrip_count"]],
        "prepared_spell_refs": prepared,
        "spellbook_refs": book,
    }


def _sheet(runtime: Dnd2024Runtime, level: int = 5, focus: str = FOCUS) -> dict:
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


def _combat(*, grid: bool = False, focus: str = FOCUS):
    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(runtime, _sheet(runtime, focus=focus), uid="gm")
    start_combat(engine, instance, hp=100)
    if grid:
        _turn_to_grid(engine, instance)
    else:
        # 一维里 20 尺半径会覆盖原点两侧各 20 尺，所以把玩家挪到圈外，
        # 否则"只有圈内的人被结算"这条根本测不出来。
        ruleset_runtime.state(instance)["combat"]["positions"] = {
            PLAYER: 0, ENEMY: 40,
        }
        _turn_to(engine, instance, PLAYER)
    return engine, instance


def _turn_to(engine, instance, actor_id: str) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    for _ in range(len(combat["initiative"]) + 1):
        if combat["initiative"][int(combat["turn_index"])] == actor_id:
            return
        combat = _advance(engine, instance)


def _turn_to_grid(engine, instance) -> None:
    """Put the fight on a board with the goblin two cells from the caster."""

    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:test", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    combat["spatial_position"] = {
        PLAYER: {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
        ENEMY: {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}},
    }


def _advance(engine, instance) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    intent = {
        "intent_id": f"end:{actor}:{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn", "submitted_by": "gm", "actor_id": actor,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


def _cast(
    engine, instance, *, rolls: list[int], spell_ref: str = FOCUS,
    slot_level: int = 3, targets: list[str] | None = None,
) -> list[dict]:
    intent = {
        "intent_id": f"cast:{ruleset_runtime.state(instance)['version']}",
        "type": "cast_spell", "submitted_by": "gm", "actor_id": PLAYER,
        # 区域暂时以"某个生物所在格"为锚点：任意点放置要 targeting，
        # `fog_cloud` 的 target_count 也是 1。
        "spell_ref": spell_ref, "slot_level": slot_level,
        "target_ids": list(targets) if targets is not None else [ENEMY],
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


def _zone(instance) -> dict:
    zones = ruleset_runtime.state(instance)["combat"].get("zones") or {}
    assert len(zones) == 1, zones
    return next(iter(zones.values()))


def _of(events: list[dict], event_type: str, **match) -> list[dict]:
    return [
        event for event in events
        if event["type"] == event_type
        and all(event.get(key) == value for key, value in match.items())
    ]


# --- the zone lands -------------------------------------------------------

def test_the_cloud_lands_a_zone_with_its_settlement_and_dc() -> None:
    engine, instance = _combat()
    _cast(engine, instance, rolls=[])

    zone = _zone(instance)
    assert zone["shape"] == "sphere" and zone["size_ft"] == 20
    assert zone["level"] == "none", "结算区不是遮蔽区，不该参与遮蔽合并"
    assert zone["save_dc"] > 0
    assert zone["settlements"] == [{
        "at": "holder_turn_start", "subject": "all",
        "effect": {"save": "con", "condition": "poisoned", "duration": "target_turn_end"},
    }]


def test_a_failed_save_poisons_the_occupant_at_its_turn_start() -> None:
    engine, instance = _combat()
    _cast(engine, instance, rolls=[])

    events = _advance(engine, instance)  # 玩家结束回合 -> 敌人回合开始

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY]
    assert checks[0]["ability"] == "con"
    # SequenceRng 给最小值 1，必然失败。
    assert checks[0]["success"] is False
    applied = _of(events, "condition.applied", condition="poisoned")
    assert [event["target_id"] for event in applied] == [ENEMY]
    assert applied[0]["duration"] == "target_turn_end"


def test_a_successful_save_leaves_no_condition() -> None:
    engine, instance = _combat()
    _cast(engine, instance, rolls=[])

    # 敌人这次豁免掷 20：SequenceRng 先给出这一颗。
    combat = ruleset_runtime.state(instance)["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    intent = {
        "intent_id": "end-high", "type": "end_turn", "submitted_by": "gm",
        "actor_id": actor, "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng([20]))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]

    events = result["event_batch"]["events"]
    checks = _of(events, "check.resolved", kind="saving_throw")
    assert checks and checks[0]["success"] is True
    assert not _of(events, "condition.applied", condition="poisoned")


def test_the_zone_settles_once_per_boundary() -> None:
    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    _advance(engine, instance)  # 敌人回合开始：结算一次

    zone = _zone(instance)
    round_index = int(ruleset_runtime.state(instance)["combat"]["round"])
    assert zone["settled"][ENEMY] == round_index


# --- projection ----------------------------------------------------------

def test_on_a_board_only_the_occupant_inside_is_settled() -> None:
    engine, instance = _combat(grid=True)
    _cast(engine, instance, rolls=[])

    zone = _zone(instance)
    assert zone["projection"] == "grid_2d"
    assert zone["origin_point"] == {"x": 5.5, "y": 5.5}, "原点取锚点所在格的格心"

    events = _advance(engine, instance)
    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY]
    assert PLAYER not in [event["actor_id"] for event in checks]


# --- load-time refusal ----------------------------------------------------

def _effects(raw: dict) -> dict:
    from src.rulesets.dnd2024.combat.catalog import CombatCatalogError, Dnd2024CombatCatalog

    try:
        Dnd2024CombatCatalog._validate_area_effect(raw, "spell:test")
    except CombatCatalogError as error:
        return {"rejected": str(error)}
    return {}


def test_a_trigger_nothing_evaluates_is_refused() -> None:
    bad = {
        "mode": "area", "shape": "sphere", "size_ft": 20,
        "settlements": [{
            "at": "caster_turn_start", "subject": "all",
            "effect": {"save": "dex", "condition": "prone"},
        }],
    }
    assert "rejected" in _effects(bad)


def test_a_shape_without_rotation_support_is_refused() -> None:
    bad = {
        "mode": "area", "shape": "cone", "size_ft": 15,
        "settlements": [{
            "at": "holder_turn_start", "subject": "all",
            "effect": {"save": "dex", "condition": "prone"},
        }],
    }
    assert "rejected" in _effects(bad)


# --- entering an area (grease) -------------------------------------------

GREASE = "spell:grease"


def _grease_combat(*, grid: bool) -> tuple:
    engine, instance = _combat(grid=grid, focus=GREASE)
    _cast(
        engine, instance, rolls=[], spell_ref=GREASE, slot_level=1,
        targets=[ENEMY],
    )
    return engine, instance


def _move(engine, instance, *, distance: int | None = None,
          target_cell: dict | None = None) -> list[dict]:
    intent = {
        "intent_id": f"move:{ruleset_runtime.state(instance)['version']}",
        "type": "move", "submitted_by": "gm", "actor_id": PLAYER,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    if target_cell is not None:
        intent["target_cell"] = target_cell
    else:
        intent["distance"] = distance
    result = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


def test_walking_into_grease_settles_at_the_moment_of_entry() -> None:
    engine, instance = _grease_combat(grid=False)
    # 油腻区落在敌人所在的 40 尺处，半径 5 尺；玩家从 34 尺走进去。
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 34, ENEMY: 40}

    events = _move(engine, instance, distance=6)

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [PLAYER]
    assert checks[0]["ability"] == "dex"
    applied = _of(events, "condition.applied", condition="prone")
    assert [event["target_id"] for event in applied] == [PLAYER]
    assert applied[0]["duration"] == "until_stand"


def test_walking_past_grease_without_entering_does_not_settle() -> None:
    engine, instance = _grease_combat(grid=False)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 20, ENEMY: 40}

    events = _move(engine, instance, distance=5)  # 20 -> 25，仍在圈外

    assert not _of(events, "check.resolved", kind="saving_throw")
    assert not _of(events, "condition.applied", condition="prone")


def test_on_a_board_stepping_into_the_cube_settles() -> None:
    engine, instance = _grease_combat(grid=True)
    zone = _zone(instance)
    assert zone["shape"] == "cube" and zone["size_ft"] == 10
    assert zone["origin_point"] == {"x": 5.5, "y": 5.5}

    events = _move(engine, instance, target_cell={"x": 6, "y": 5})

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [PLAYER]


# --- instantaneous areas that only carry a condition (sleep) --------------

SLEEP = "spell:sleep"


def test_an_instantaneous_area_settles_once_and_leaves_no_zone() -> None:
    """`sleep`：5 尺球，瞬时结算，不建区域。"""

    engine, instance = _combat(focus=SLEEP)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 0, ENEMY: 40}

    events = _cast(engine, instance, rolls=[], spell_ref=SLEEP, slot_level=1,
                   targets=[ENEMY])

    applied = _of(events, "condition.applied", condition="incapacitated")
    assert [event["target_id"] for event in applied] == [ENEMY]
    assert not (ruleset_runtime.state(instance)["combat"].get("zones") or {}), \
        "瞬时区域不该留下实例"


def test_choosing_nobody_affects_nobody() -> None:
    """`of your choice`：区域里有谁不算数，被选中才算。"""

    engine, instance = _combat(focus=SLEEP)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 0, ENEMY: 40}

    events = _cast(engine, instance, rolls=[], spell_ref=SLEEP, slot_level=1,
                   targets=[])

    assert not _of(events, "condition.applied", condition="incapacitated")


def test_an_instant_area_can_deal_damage_with_half_on_a_success() -> None:
    """`fireball`：20 尺球，DEX 豁免，8d6 火焰，成功半伤。"""

    engine, instance = _combat(focus="spell:fireball")
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 0, ENEMY: 40}
    before = engine._actor_view(instance, ruleset_runtime.state(instance)["combat"],
                               ENEMY)["hp"]

    events = _cast(engine, instance, rolls=[], spell_ref="spell:fireball",
                   slot_level=3, targets=[ENEMY])

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY]
    hits = _of(events, "resource.changed", resource="hp", target_id=ENEMY)
    assert hits, events
    assert hits[0]["damage_type"] == "fire"
    assert hits[0]["amount"] > 0
    after = engine._actor_view(instance, ruleset_runtime.state(instance)["combat"],
                               ENEMY)["hp"]
    assert after == before - hits[0]["amount"]
