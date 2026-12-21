"""S0-GEO6: a wall is a rectangle, and one of its faces is the hot one.

The rectangle was already there -- ``_rotated_shape``'s ``line`` branch is an
oriented box and the normal it needs is computed there -- so the shape itself
costs almost nothing.  What costs something is that ``Wall of Fire``'s three
triggers do not want the same piece of ground:

* ``on_create``:  "each creature in its area"             -> the wall
* ``enter``:      "enters the wall for the first time"     -> the wall
* ``holder_turn_end``: "within 10 feet of that side
                        or inside the wall"               -> the wall plus 10 ft

``_candidates`` used to run once per zone, so one membership had to answer all
three.  It now runs per rule, and ``wall_side_reach_ft`` is how a rule says how
much more ground it wants.

What this pins:

* the two faces are distinguishable, and the convention is literal: with
  ``direction_deg = 0`` the normal points south, so ``right`` is the south face;
* "within 10 feet of that side" damages, "within 10 feet of the other side"
  does nothing -- and the same creature does **not** trigger ``enter`` merely by
  standing in the 10-foot band;
* the wall is centred on the point it was placed at, not grown from one end;
* a cast that names no side gets the content's default, and one that names an
  impossible side is refused before the slot is spent;
* the wall's turn-end and entry damage carry **no** save: the event stream has
  no d20 for them.  Rolling one and ignoring it would spend entropy and put a
  save that never happened into the log.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import settlement_declarations, spatial
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError, Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
    monk_instance,
)

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
WALL = "spell:wall_of_fire"
FOCUS_LEVEL = 4

FILLER = [
    "spell:shield", "spell:magic_missile", "spell:thunderwave", "spell:sleep",
    "spell:charm_person", "spell:burning_hands", "spell:chromatic_orb",
    "spell:color_spray", "spell:fog_cloud", "spell:jump", "spell:longstrider",
    "spell:mirror_image", "spell:misty_step", "spell:detect_magic",
    "spell:acid_arrow", "spell:mage_armor", "spell:grease", "spell:haste",
    "spell:fireball",
]
CANTRIPS = ["spell:fire_bolt", "spell:ray_of_frost", "spell:light", "spell:mage_hand"]

BOARD = {
    "id": "scene:wall", "width": 16, "height": 12, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}

#: Enough dice for a 5d8 on create, plus one damage roll per turn-end.
ROLLS = [1] * 80


def _choices(runtime: Dnd2024Runtime, level: int, focus: str = WALL) -> dict:
    selection = Dnd2024SpellSelection(runtime.load_bundle("en"))
    requirements = selection.requirements("class:wizard", level)
    count = int(requirements["prepared_spell_count"])
    minimum = int(requirements["spellbook_minimum"])
    cap = int(requirements["maximum_spell_level"])
    filler = [ref for ref in FILLER if ref != focus]
    prepared = list(filler[:count])
    book = list(filler[:minimum])
    if cap >= FOCUS_LEVEL:
        prepared[-1] = focus
        book[-1] = focus
    return {
        "cantrip_refs": CANTRIPS[: requirements["cantrip_count"]],
        "prepared_spell_refs": prepared,
        "spellbook_refs": book,
    }


def _sheet(runtime: Dnd2024Runtime, level: int = 7, focus: str = WALL) -> dict:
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


def _fight(*, goblins: int = 1) -> tuple:
    """A board fight: the wizard first, goblins two to four cells away."""

    engine, instance = monk_instance(RUNTIME, _sheet(RUNTIME), uid="gm")
    roster = [
        {**goblin(position=5), "id": f"goblin-{index}", "name": f"Goblin {index}"}
        for index in range(1, goblins + 1)
    ]
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": roster,
    }, SequenceRng([20] + [1] * (goblins + 1)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = dict(BOARD)
    combat["spatial_position"] = {
        PLAYER: {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
    }
    for index in range(1, goblins + 1):
        combat["spatial_position"][f"enemy:goblin-{index}"] = {
            "x": 5, "y": 5 + index, "footprint": {"w": 1, "h": 1},
        }
    return engine, instance


def _move(instance, actor_id: str, x: int, y: int) -> None:
    """Put one actor on a cell.  Position is input here, not a rule under test."""

    ruleset_runtime.state(instance)["combat"]["spatial_position"][actor_id] = {
        "x": x, "y": y, "footprint": {"w": 1, "h": 1},
    }


def _current(instance) -> str:
    combat = ruleset_runtime.state(instance)["combat"]
    return str(combat["initiative"][int(combat["turn_index"])])


def _end_turn(engine, instance, rolls=()) -> list[dict]:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = _current(instance)
    intent = {
        "intent_id": f"end:{actor}:{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn", "submitted_by": "gm", "actor_id": actor,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


def _turn_to(engine, instance, actor_id: str) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    for _ in range(len(combat["initiative"]) + 1):
        if _current(instance) == actor_id:
            return
        _end_turn(engine, instance)


def _walk(engine, instance, actor_id: str, x: int, y: int) -> list[dict]:
    """A real move, so the entry trigger fires where it actually fires."""

    _turn_to(engine, instance, actor_id)
    intent = {
        "intent_id": f"move:{actor_id}:{ruleset_runtime.state(instance)['version']}",
        "type": "move", "submitted_by": "gm", "actor_id": actor_id,
        "target_cell": {"x": x, "y": y},
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng(ROLLS))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


def _cast(
    engine, instance, *, origin: dict[str, float], direction: float = 0,
    side: str | None = "right", slot_level: int = 4, rolls=None,
) -> list[dict]:
    extra: dict[str, object] = {
        "area_origin": origin, "direction_deg": direction, "target_ids": [],
    }
    if side is not None:
        extra["wall_side"] = side
    intent = {
        "intent_id": f"cast:{ruleset_runtime.state(instance)['version']}",
        "type": "cast_spell", "submitted_by": "gm", "actor_id": PLAYER,
        "spell_ref": WALL, "slot_level": slot_level,
        "expected_version": ruleset_runtime.state(instance)["version"],
        **extra,
    }
    result = engine.resolve_intent(
        instance, intent, SequenceRng(list(ROLLS if rolls is None else rolls)),
    )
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
        if event.get("type") == event_type
        and all(event.get(key) == value for key, value in match.items())
    ]


def _hp(engine, instance, actor_id: str) -> int:
    combat = ruleset_runtime.state(instance)["combat"]
    return int(engine._actor_view(instance, combat, actor_id)["hp"])


def _slots(engine, instance, actor_id: str) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return dict(engine._actor_view(instance, combat, actor_id)["slots"])


# --- geometry -------------------------------------------------------------

def _wall_area(**overrides) -> dict:
    area = {
        "shape": "wall", "length_ft": 60, "width_ft": 1, "direction_deg": 0,
        "origin_point": {"x": 0.5, "y": 0.5},
    }
    area.update(overrides)
    return area


def _hits(area: dict, x: int, y: int) -> bool:
    return spatial.area_intersects_position(
        BOARD, area, {"x": x, "y": y, "footprint": {"w": 1, "h": 1}},
    )


def test_a_wall_is_a_rectangle_centred_on_the_point_it_was_placed_at() -> None:
    """六十尺的墙以落点为心展开，不是从落点往一头长。"""

    area = _wall_area()
    # 落点格心在 feet (2.5, 2.5)；±30 尺 -> x ∈ [-27.5, 32.5]
    assert _hits(area, -1, 0), "落点西侧一格的墙"
    assert _hits(area, 5, 0)
    assert not _hits(area, 7, 0), "32.5 尺之后再没有墙了"


def test_the_normal_points_south_at_zero_degrees_so_right_is_the_south_face() -> None:
    """``right`` = 沿走向前进的右手侧：direction 0 时在网格上就是南。"""

    south = _hits(_wall_area(wall_side="right", wall_reach_ft=10), 0, 1)
    north = _hits(_wall_area(wall_side="right", wall_reach_ft=10), 0, -1)
    assert south and not north

    # 同一堵墙翻一面，答案整个反过来。
    assert _hits(_wall_area(wall_side="left", wall_reach_ft=10), 0, -1)
    assert not _hits(_wall_area(wall_side="left", wall_reach_ft=10), 0, 1)


def test_the_reach_belongs_to_the_named_side_only() -> None:
    """10 尺只加在选定侧；没选侧就不加。"""

    nudged = _wall_area(wall_side="right", wall_reach_ft=10)
    assert _hits(nudged, 0, 2), "南侧第 2 格（10 尺内）"
    assert not _hits(nudged, 0, 3), "南侧第 3 格在 10 尺外"

    closed = _wall_area(wall_side="right")
    assert not _hits(closed, 0, 1), "没有 reach 时只有墙本身"

    # 选定侧缺失（旧存档、或非墙形状）：扩张无效，而不是默认扩到右边。
    assert not _hits(_wall_area(wall_reach_ft=10), 0, 1)


def test_thickness_only_decides_what_counts_as_inside_the_wall() -> None:
    """1 尺厚只罩住落点那一格；邻近格不在墙里，但可能仍在 10 尺内。"""

    area = _wall_area(wall_side="right")
    assert _hits(area, 0, 0)
    assert not _hits(area, 0, 1), "贴边的格不算在墙内（1 尺厚不到 5 尺）"
    assert _hits(_wall_area(wall_side="right", wall_reach_ft=10), 0, 1)


# --- what the cast leaves behind -----------------------------------------

def test_a_cast_stamps_the_chosen_side_onto_the_zone() -> None:
    engine, instance = _fight()
    events = _cast(engine, instance, origin={"x": 3.5, "y": 6.5})

    created = _of(events, "dnd2024.zone.created")
    assert len(created) == 1
    assert created[0]["shape"] == "wall"
    assert created[0]["wall_side"] == "right"
    assert created[0]["length_ft"] == 60 and created[0]["width_ft"] == 1

    zone = _zone(instance)
    assert zone["wall_side"] == "right", "不落盘的话区域一入库就丢了正反面"
    assert zone["shape"] == "wall"


def test_a_cast_that_names_no_side_gets_the_declared_default() -> None:
    engine, instance = _fight()
    _cast(engine, instance, origin={"x": 3.5, "y": 6.5}, side=None)
    assert _zone(instance)["wall_side"] == "right"


def test_an_impossible_side_is_refused_before_the_slot_is_spent() -> None:
    engine, instance = _fight()
    before = _slots(engine, instance, PLAYER)
    intent = {
        "intent_id": "cast-bad-side", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": WALL, "slot_level": 4,
        "area_origin": {"x": 3.5, "y": 6.5}, "direction_deg": 0,
        "wall_side": "middle", "target_ids": [],
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng(ROLLS))
    assert result["ok"] is False
    assert "wall_side" in str(result.get("error") or result)
    assert _slots(engine, instance, PLAYER) == before, "被拒的意图不该扣槽"


def test_a_non_wall_spell_cannot_take_a_side() -> None:
    engine, instance = _fight()
    intent = {
        "intent_id": "cast-sleep-side", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": "spell:sleep", "slot_level": 1,
        "area_origin": {"x": 3.5, "y": 6.5}, "target_ids": [],
        "wall_side": "left",
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng(ROLLS))
    assert result["ok"] is False
    assert "no side to choose" in str(result.get("error") or result)


# --- who the faces damage -------------------------------------------------

def test_the_chosen_face_damages_and_the_other_one_does_not() -> None:
    """核心：同一堵墙，把受害者放在两面，只有选定的那面掉血。"""

    engine, instance = _fight(goblins=2)
    _cast(engine, instance, origin={"x": 3.5, "y": 6.5}, side="right")
    # 墙落在 y ∈ [32, 33] 尺（格 6）。南=right。
    _move(instance, "enemy:goblin-1", 5, 7)   # 南侧 2 尺：吃
    _move(instance, "enemy:goblin-2", 5, 5)   # 北侧 2 尺：不吃
    before = {a: _hp(engine, instance, a) for a in ("enemy:goblin-1", "enemy:goblin-2")}

    _turn_to(engine, instance, "enemy:goblin-1")
    _end_turn(engine, instance)
    _turn_to(engine, instance, "enemy:goblin-2")
    _end_turn(engine, instance)

    assert _hp(engine, instance, "enemy:goblin-1") < before["enemy:goblin-1"]
    assert _hp(engine, instance, "enemy:goblin-2") == before["enemy:goblin-2"], (
        "另一侧不伤害"
    )


def test_the_band_beyond_the_chosen_face_does_not_count_as_entering_the_wall() -> None:
    """站在 10 尺带里走过去：回合末挨打，但不是"进墙"那条触发点。"""

    engine, instance = _fight(goblins=1)
    _cast(engine, instance, origin={"x": 3.5, "y": 6.5}, side="right")
    _move(instance, "enemy:goblin-1", 5, 7)  # 带内、墙外
    before = _hp(engine, instance, "enemy:goblin-1")

    _turn_to(engine, instance, "enemy:goblin-1")
    events = _end_turn(engine, instance)
    settled = _of(events, "dnd2024.zone.settled")
    assert [event["boundary"] for event in settled] == ["holder_turn_end"]
    assert _hp(engine, instance, "enemy:goblin-1") < before


def test_walking_into_the_wall_settles_the_entry() -> None:
    engine, instance = _fight(goblins=1)
    _cast(engine, instance, origin={"x": 3.5, "y": 6.5}, side="right")
    _move(instance, "enemy:goblin-1", 5, 7)

    # 真的走进去：进入触发点在移动意图上，所以这里走一次 move。
    events = _walk(engine, instance, "enemy:goblin-1", 5, 6)
    settled = _of(events, "dnd2024.zone.settled")
    assert "enter" in [event["boundary"] for event in settled]


def _saves(events: list[dict]) -> list[dict]:
    """真正掷出去的那颗 d20：``check.resolved``，不是 ``dnd2024.check``。"""

    return [
        event for event in events
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
    ]


def test_the_creation_burst_rolls_the_declared_dex_save() -> None:
    """``on_create`` 明写 ``save: dex``，这一颗 d20 必须真的掷出去。

    这是「没有豁免」那条用例的对照组：三条触发点里两条无豁免、一条有，所以
    "不掷"必须能被分辨成「原文如此」而不是「豁免被丢掉了」。
    """

    engine, instance = _fight(goblins=1)
    _move(instance, "enemy:goblin-1", 5, 6)  # 先站进墙里，等它出现
    events = _cast(engine, instance, origin={"x": 3.5, "y": 6.5}, side="right")

    saves = _saves(events)
    assert len(saves) == 1, saves
    assert saves[0]["actor_id"] == "enemy:goblin-1"
    assert saves[0]["ability"] == "dex"


def test_the_turn_end_damage_rolls_no_save() -> None:
    """原文没有豁免：事件流里不能出现一颗 d20。"""

    engine, instance = _fight(goblins=1)
    _cast(engine, instance, origin={"x": 3.5, "y": 6.5}, side="right")
    _move(instance, "enemy:goblin-1", 5, 7)

    _turn_to(engine, instance, "enemy:goblin-1")
    events = _end_turn(engine, instance)
    assert _saves(events) == [], "回合末伤害不该掷豁免"
    assert _of(events, "resource.changed", resource="hp", target_id="enemy:goblin-1")


# --- load-time refusal ----------------------------------------------------

def _declaration(**overrides) -> dict:
    effect = {
        "mode": "area", "shape": "wall", "length_ft": 60, "width_ft": 1,
        "range": 120, "wall_side": "right",
        "blocks_movement": False, "blocks_sight": True, "blocks_light": True,
        "settlements": [{
            "at": "holder_turn_end", "subject": "all", "save": "none",
            "wall_side_reach_ft": 10,
            "effect_items": [{"damage": {"dice": "5d8", "type": "fire"}}],
        }],
    }
    effect.update(overrides)
    return effect


@pytest.mark.parametrize("reach, needle", [
    (True, "side reach is invalid"),
    (0, "side reach is invalid"),
])
def test_the_loader_refuses_an_impossible_reach(reach, needle) -> None:
    effect = _declaration()
    effect["settlements"][0]["wall_side_reach_ft"] = reach
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog._validate_area_effect(effect, "probe")
    assert needle in str(caught.value)


def test_the_loader_refuses_a_side_on_a_shape_that_has_none() -> None:
    effect = _declaration(shape="sphere", size_ft=20)
    effect.pop("length_ft")
    effect.pop("width_ft")
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog._validate_area_effect(effect, "probe")
    assert "wall_side only applies" in str(caught.value)


def test_the_loader_refuses_a_side_value_that_is_not_one_of_two() -> None:
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog._validate_area_effect(
            _declaration(wall_side="middle"), "probe",
        )
    assert "wall_side is invalid" in str(caught.value)


def test_the_loader_refuses_a_reach_on_a_wall_with_no_chosen_side() -> None:
    effect = _declaration()
    effect.pop("wall_side")
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog._validate_area_effect(effect, "probe")
    assert "needs a wall_side" in str(caught.value)


def test_a_later_trigger_alone_forms_a_zone_without_a_duration() -> None:
    """"留不留区域"有两种说法，各自独立，不能只让其中一种顶着。

    ``wall_of_fire`` 恰好两种都写了（后续触发点 + 时长），所以只看这个法术
    验不出第二条支路——时长的兜底会把答案替掉。这里直接问判据本身。
    """

    def zone(effect: dict) -> bool:
        return settlement_declarations.forms_a_zone(effect)

    assert zone({"settlements": [{"at": "holder_turn_end"}]}) is True
    assert zone({"settlements": [{"at": "on_create"}]}) is False
    assert zone({"settlements": [{"at": "on_create"}], "duration_rounds": 10}) is True


def test_the_shipped_declaration_passes_the_loader() -> None:
    """控制组：拒绝不是"什么都拒"。"""

    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / (
        "templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json"
    )
    core = json.loads(path.read_text(encoding="utf-8"))
    Dnd2024CombatCatalog._validate_area_effect(
        core["spell_effects"]["wall_of_fire"], "wall_of_fire",
    )
