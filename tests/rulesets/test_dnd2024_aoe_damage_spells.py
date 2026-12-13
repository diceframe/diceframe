"""S0-AOE1: the shipped one-shot area damage spells, as data.

What this pins, for each spell added in this slice:

* the declaration says what the rulebook says (shape, size, save, dice, upcast);
* the geometry actually excludes the creatures it should -- a line hits along
  its axis and not across it, a cone starts on the caster and ends at its
  length, a cylinder stops at its radius;
* a self-originated cone or line does **not** damage its own caster;
* in theater (no board) each self-originated area reaches its printed length
  along the one dimension a line has -- the line's length is `length_ft`, and
  reading a size it does not have gave it a reach of 0;
* one shared roll feeds everyone in the area (`shared_roll`), and a successful
  save halves it rather than cancelling it;
* upcasting adds exactly the dice the spell text names, read from the real
  `slot_level`, not "some more damage";
* a placeable candidate exists for every one of them, so the ladder and the
  hosted seat can actually pick them.  Data nobody can select is data that
  reads like support and does nothing at the table.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import apex, obscurement, spatial

from dnd2024_monk_common import SequenceRng

from test_dnd2024_combat import (
    _companion,
    _goblin,
    _instance,
    _seed_companion,
    _set_turn,
)

MIRA = "companion:mira"
GM = "player:gm"
SAVE_DC = 17

#: 每条法术在规则书里的样子。**数字逐条读 `srd_spell_descriptions.json`**，
#: 不凭记忆：`circle_of_death` 在 2024 是 8d8（旧版是 8d6）。
DECLARATIONS: dict[str, dict[str, Any]] = {
    "spell:shatter": {
        "shape": "sphere", "size": 10, "save": "con",
        "damage": [("3d8", "thunder")], "upcast": "1d8", "range": 60, "level": 2,
    },
    "spell:lightning_bolt": {
        "shape": "line", "length": 100, "width": 5, "save": "dex",
        "damage": [("8d6", "lightning")], "upcast": "1d6", "range": 100, "level": 3,
    },
    "spell:flame_strike": {
        "shape": "cylinder", "size": 10, "save": "dex",
        "damage": [("5d6", "fire"), ("5d6", "radiant")],
        "upcast": "1d6", "range": 60, "level": 5,
    },
    "spell:cone_of_cold": {
        "shape": "cone", "size": 60, "save": "con",
        "damage": [("8d8", "cold")], "upcast": "1d8", "range": 60, "level": 5,
    },
    "spell:circle_of_death": {
        "shape": "sphere", "size": 60, "save": "con",
        "damage": [("8d8", "necrotic")], "upcast": "2d8", "range": 150, "level": 6,
    },
    "spell:freezing_sphere": {
        "shape": "sphere", "size": 60, "save": "con",
        "damage": [("10d6", "cold")], "upcast": "1d6", "range": 300, "level": 6,
    },
    "spell:sunburst": {
        # 8 环法术，但 SRD 5.2.1 的描述**没有** higher-level 条目：9 环槽施放
        # 仍是固定 12d6 光耀，不升环。
        "shape": "sphere", "size": 60, "save": "con",
        "damage": [("12d6", "radiant")], "range": 150, "level": 8,
    },
}

#: 自源形状（锥 / 线）在规则里**不包含**源点上的施法者："originating from you"
#: 指的是从你这里出发，不是"从你开始算第一个受害者"。数据用 `subject: others`
#: 表达这件事，和 `thunderwave` 同一写法。
SELF_EXCLUDING = frozenset({"spell:lightning_bolt", "spell:cone_of_cold"})

#: 默认布局：施法者在 (6,10)，目标在正东两格（10 尺）处。落点取 (12.5,10.5)，
#: 方向取 0°。这一个布局对七条法术都成立——射程从 60 尺到 300 尺、半径从 10
#: 尺到 60 尺，全部兜得住，所以用例之间只差"谁站在哪"。
CASTER_CELL = (6, 10)
TARGET_CELL = (12, 10)
ORIGIN = {"x": 12.5, "y": 10.5}


def _placement(spell_ref: str, *, origin: dict[str, float] | None = None) -> dict[str, Any]:
    """One degree of freedom: an angle for a turned shape, a point otherwise."""

    if spell_ref in SELF_EXCLUDING:
        return {"direction_deg": 0.0}
    return {"area_origin": dict(origin or ORIGIN)}


def _engine_and_cast(
    spell_ref: str, *,
    goblin_cells: list[tuple[int, int]],
    caster_cell: tuple[int, int] = CASTER_CELL,
    gm_cell: tuple[int, int] = (0, 0),
    slot_level: int | None = None,
    rolls: list[int] | None = None,
    origin: dict[str, float] | None = None,
    cast: bool = True,
    walls: list[dict[str, Any]] | None = None,
) -> tuple[Any, Any, dict[str, Any] | None, list[dict[str, Any]]]:
    """Set up a board for one area spell, optionally cast it, hand back events.

    ``walls`` is empty by default: the declaration and geometry cases in this
    file are about what a template covers, and E3's line-of-effect cases live
    in ``test_dnd2024_wall_area.py``, which supplies the obstacles.
    """

    engine, instance = _instance()
    level = int(DECLARATIONS[spell_ref]["level"])
    companion = _companion(
        "mira", "Mira", hp=400, slots={slot_level or level: 1}, prepared=[spell_ref],
    )
    # 区域结算拒绝 DC 0 的圈（`area_settlement` 说得很直接：圈没有 DC 就回答
    # 不了"抵抗了没有"），而 `_companion` 夹具不带派生施法值。
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-aoe", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**_goblin(), "id": f"goblin-{index + 1}"}
            for index in range(len(goblin_cells))
        ],
    }, SequenceRng([20] + [1] * 40))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True

    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:aoe", "width": 30, "height": 24, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": list(walls or []),
    }
    positions = {
        MIRA: caster_cell, GM: gm_cell,
        **{
            f"enemy:goblin-{index + 1}": cell
            for index, cell in enumerate(goblin_cells)
        },
    }
    combat["spatial_position"] = {
        actor_id: {"x": x, "y": y, "footprint": {"w": 1, "h": 1}}
        for actor_id, (x, y) in positions.items()
    }
    _set_turn(engine, instance, MIRA)
    if not cast:
        return engine, instance, None, []

    intent = {
        "intent_id": "cast-aoe", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": spell_ref,
        "slot_level": slot_level or level,
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        **_placement(spell_ref, origin=origin),
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng(rolls or [1] * 400))
    return engine, instance, resolved, (
        resolved["event_batch"]["events"] if resolved["ok"] else []
    )


def _hit(events: list[dict[str, Any]]) -> list[tuple[str, int, str, int]]:
    """``(target, amount, type, dice)`` for each creature that took damage."""

    return [
        (event["target_id"], int(event["amount"]),
         str(event.get("damage_type") or ""), len(event.get("rolls") or []))
        for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    ]


def _saved(events: list[dict[str, Any]]) -> dict[str, bool]:
    return {
        str(event["actor_id"]): bool(event.get("success"))
        for event in events
        if event["type"] == "check.resolved" and str(event.get("kind")) == "saving_throw"
    }


# --- the declarations say what the rules say --------------------------------


@pytest.mark.parametrize("spell_ref", sorted(DECLARATIONS))
def test_the_declaration_matches_the_spell_text(spell_ref: str) -> None:
    engine, _, resolved, _ = _engine_and_cast(
        spell_ref, goblin_cells=[TARGET_CELL],
    )
    assert resolved is not None and resolved["ok"] is True, resolved

    declared = DECLARATIONS[spell_ref]
    effect = engine.catalog.spell_effects[spell_ref.removeprefix("spell:")]
    assert effect["mode"] == "area"
    assert effect["shape"] == declared["shape"]
    if declared["shape"] == "line":
        # 线的尺寸是**两个**数，`size_ft` 不参与（`_rotated_shape` 的 line 分支
        # 读的是这两把尺子）；写 `size_ft` 会被装载期拒绝。
        assert effect["length_ft"] == declared["length"]
        assert effect["width_ft"] == declared["width"]
        assert "size_ft" not in effect
    else:
        assert effect["size_ft"] == declared["size"]
    assert effect["range"] == declared["range"]
    # 没有 higher-level 条目的法术（`sunburst`）不声明 `upcast_damage`；
    # 两边都用 `.get`，缺席本身也是要钉住的事实。
    assert effect.get("upcast_damage") == declared.get("upcast")

    rule = effect["settlements"][0]
    assert rule["at"] == "on_create"
    assert rule["save"] == declared["save"]
    # 锥与线从施法者身上出发，源点不含施法者本人。
    assert rule["subject"] == ("others" if spell_ref in SELF_EXCLUDING else "all")
    damage_items = [
        item["damage"] for item in rule["effect_items"] if "damage" in item
    ]
    assert [(item["dice"], item["type"]) for item in damage_items] == declared["damage"]
    # 一次掷骰全区域共用：规则说的是"each creature takes 8d6"，不是"每只各掷"。
    assert all(item["shared_roll"] is True for item in damage_items)
    assert all(item["half_on_success"] is True for item in damage_items)


@pytest.mark.parametrize("spell_ref", sorted(DECLARATIONS))
def test_every_new_area_spell_can_be_placed(spell_ref: str) -> None:
    """能声明不等于能选。没有候选的声明在桌上等于不存在。"""

    # 布局要避开两件事，两件都是**对的设计**而不是数据缺口：
    #   * 只有一只敌对目标时 `area_placements` 返回 `[]`（§8.3：花一个法术位
    #     打一只不如直接挥武器）；
    #   * 半径 60 尺的球，施法者站得比 60 尺近，则每一处落点都把他自己圈进去
    #     ——那就是"没有安全选项"，同样返回 `[]`。所以大球一档要把施法者
    #     退到射程内、半径外的位置。
    radius = int(DECLARATIONS[spell_ref].get("size") or 0)
    if spell_ref in SELF_EXCLUDING or radius <= 10:
        layout: dict[str, Any] = {
            "caster_cell": CASTER_CELL, "goblin_cells": [TARGET_CELL, (14, 10)],
        }
    else:
        layout = {
            "caster_cell": (0, 0), "gm_cell": (0, 2),
            "goblin_cells": [(14, 10), (16, 10)],
        }
    engine, instance, _, _ = _engine_and_cast(spell_ref, cast=False, **layout)
    placements = engine.area_placements(instance, MIRA, spell_ref)
    assert placements, placements
    turned = spell_ref in SELF_EXCLUDING
    for placement in placements:
        # 会转的形状给角度；不转的给落点。S0-GEO6 之后锥与线**还要**给顶点，
        # 因为顶点是它们真正的自由度（边中点或角，见 `apex.footprint_apexes`）。
        assert ("direction_deg" in placement) is turned, placement
        assert "area_origin" in placement, placement


# --- geometry ---------------------------------------------------------------


def test_a_line_hits_along_its_axis_and_not_across_it() -> None:
    _, _, resolved, events = _engine_and_cast(
        "spell:lightning_bolt",
        caster_cell=(4, 4),
        # 正东 6 格在线上；正南 6 格是垂直方向
        goblin_cells=[(10, 4), (4, 10)],
    )
    assert resolved is not None and resolved["ok"] is True, resolved
    assert set(_saved(events)) == {"enemy:goblin-1"}
    assert [row[0] for row in _hit(events)] == ["enemy:goblin-1"]


def test_a_line_does_not_reach_behind_the_caster() -> None:
    _, _, _, events = _engine_and_cast(
        "spell:lightning_bolt", caster_cell=(10, 10), goblin_cells=[(4, 10)],
    )
    # 线从施法者向外只往东；站在西边的怪不在里面。
    assert _saved(events) == {}


def test_a_line_stops_at_its_length() -> None:
    _, _, _, events = _engine_and_cast(
        "spell:lightning_bolt", caster_cell=(0, 4),
        # 20 格 × 5 尺 = 100 尺：刚好在末端；21 格 = 105 尺，超出一格
        goblin_cells=[(20, 4), (21, 4)],
    )
    assert "enemy:goblin-1" in _saved(events)
    assert "enemy:goblin-2" not in _saved(events)


def test_a_cone_starts_on_the_caster_and_ends_at_its_length() -> None:
    _, _, _, events = _engine_and_cast(
        "spell:cone_of_cold", caster_cell=(4, 4),
        # 正东 8 格（40 尺）在 60 尺锥里；正南 8 格不在锥里
        goblin_cells=[(12, 4), (4, 12)],
    )
    assert set(_saved(events)) == {"enemy:goblin-1"}


def test_a_self_originated_cone_does_not_burn_its_own_caster() -> None:
    """锥的顶点在施法者脚下，几何上他自己的格子**总是**与锥相交。

    规则里的 "originating from you" 不含源点上的那个生物，所以数据写
    `subject: others`。写成 `all` 会让每一次锥都烧到自己——而"AI 不会往自己
    脚下丢火球"那条 §8.1 的教训在这里正好反过来：锥没办法不落在自己脚下。
    """

    for spell_ref in sorted(SELF_EXCLUDING):
        _, _, _, events = _engine_and_cast(
            spell_ref, caster_cell=(4, 4), goblin_cells=[(6, 4)],
        )
        assert MIRA not in _saved(events), spell_ref


def test_a_cylinder_stops_at_its_radius() -> None:
    _, _, _, events = _engine_and_cast(
        "spell:flame_strike",
        # 柱心 (12.5,10.5)、半径 10 尺（两格）
        goblin_cells=[(13, 11), (17, 10)],
    )
    # 斜向一格 = √2 格 ≈ 7 尺，在半径内；五格 ≈ 25 尺，在半径外。
    assert "enemy:goblin-1" in _saved(events)
    assert "enemy:goblin-2" not in _saved(events)


# --- theater ----------------------------------------------------------------
#
# 没有棋盘的战斗走一维投影：位置是一条线上的一个数，区域是"源点 + 触及"。
# 这一组钉住每条自源形状在那一维里的触及。线的尺寸是 `length_ft` 而不是
# `size_ft`——读错一个键，闪电束的触及就是 0。

#: 施法环阶，以及规则书印在法术上的那一把尺子。
THEATER_REACH: dict[str, tuple[int, int]] = {
    "spell:lightning_bolt": (3, 100),
    "spell:cone_of_cold": (5, 60),
    "spell:thunderwave": (1, 15),
}


def _theater_cast(spell_ref: str, distances: list[int]) -> dict[str, bool]:
    """Cast in theater (no board), one enemy at each distance; who was judged."""

    slot_level, _ = THEATER_REACH[spell_ref]
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots={slot_level: 1}, prepared=[spell_ref],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-theater", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**_goblin(position=distance), "id": f"goblin-{index + 1}"}
            for index, distance in enumerate(distances)
        ],
    }, SequenceRng([20] + [1] * 40))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    _set_turn(engine, instance, MIRA)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "cast-theater", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": spell_ref, "slot_level": slot_level,
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "direction_deg": 0.0,
    }, SequenceRng([1] * 400))
    assert resolved["ok"] is True, resolved
    return _saved(resolved["event_batch"]["events"])


@pytest.mark.parametrize("spell_ref", sorted(THEATER_REACH))
def test_a_self_originated_area_in_theater_reaches_its_printed_length(
    spell_ref: str,
) -> None:
    """一维投影是"触及"而不是"方向"：长度以内的都在，多出一步的不在。"""

    _, reach = THEATER_REACH[spell_ref]
    saved = _theater_cast(spell_ref, [5, reach, reach + 1])
    assert "enemy:goblin-1" in saved, (spell_ref, saved)
    assert "enemy:goblin-2" in saved, (spell_ref, saved)
    assert "enemy:goblin-3" not in saved, (spell_ref, saved)


def test_a_line_in_theater_never_judges_its_own_caster() -> None:
    saved = _theater_cast("spell:lightning_bolt", [5])
    assert MIRA not in saved
    # 一维说不出"只往前"：与施法者站在同一位置的队友仍在触及之内。这与球、锥
    # 是同一个投影限度，记在这里而不是抹平。
    assert GM in saved


def test_a_stored_line_zone_in_theater_is_measured_by_its_length() -> None:
    combat = {"positions": {"a": 0, "b": 40, "c": 140}}
    zone = {
        "shape": "line", "size_ft": 0, "length_ft": 100, "width_ft": 5,
        "origin": 20, "projection": obscurement.THEATER_PROJECTION,
    }
    assert obscurement.zone_members(combat, zone) == ["a", "b"]


# --- settlement -------------------------------------------------------------


def test_everyone_in_the_area_reads_the_same_shared_roll() -> None:
    _, _, _, events = _engine_and_cast(
        "spell:circle_of_death",
        goblin_cells=[(11, 9), (13, 9)],
    )
    rows = [row for row in _hit(events) if row[0].startswith("enemy:")]
    assert len(rows) == 2
    # 8d8 全 1 = 8 点，两只怪同一组骰：一个共享掷骰，不是各掷一次。
    assert {row[1] for row in rows} == {8}
    assert {row[3] for row in rows} == {8}


def test_a_successful_save_halves_instead_of_cancelling() -> None:
    # 共享掷骰先掷（3d8=3），再给那只怪一颗 20 的豁免。
    _, _, _, events = _engine_and_cast(
        "spell:shatter", goblin_cells=[TARGET_CELL],
        rolls=[1, 1, 1, 20],
    )
    assert _saved(events) == {"enemy:goblin-1": True}
    assert _hit(events) == [("enemy:goblin-1", 1, "thunder", 3)]


def test_flame_strike_deals_both_types_from_one_save() -> None:
    _, _, _, events = _engine_and_cast(
        "spell:flame_strike", goblin_cells=[TARGET_CELL],
    )
    rows = [row for row in _hit(events) if row[0] == "enemy:goblin-1"]
    assert [(row[2], row[3]) for row in rows] == [("fire", 5), ("radiant", 5)]
    # 一次豁免决定两件事，不是两次独立判定。
    assert len(_saved(events)) == 1


@pytest.mark.parametrize(("spell_ref", "slot", "dice"), [
    ("spell:shatter", 6, 7),           # 3d8 + 4×1d8
    ("spell:lightning_bolt", 5, 10),   # 8d6 + 2×1d6
    ("spell:cone_of_cold", 9, 12),     # 8d8 + 4×1d8
    ("spell:circle_of_death", 8, 12),  # 8d8 + 2×2d8
    ("spell:freezing_sphere", 7, 11),  # 10d6 + 1×1d6
    ("spell:sunburst", 9, 12),         # 无 higher-level 条目：9 环槽仍是 12d6
])
def test_upcasting_adds_exactly_the_dice_named(
    spell_ref: str, slot: int, dice: int,
) -> None:
    _, _, resolved, events = _engine_and_cast(
        spell_ref, goblin_cells=[TARGET_CELL], slot_level=slot,
    )
    assert resolved is not None and resolved["ok"] is True, resolved
    rows = [row for row in _hit(events) if row[0] == "enemy:goblin-1"]
    assert rows and rows[0][3] == dice, rows


def test_flame_strike_upcast_grows_both_types() -> None:
    """规则说的是"火焰伤害和光耀伤害各加 1d6"，两个 item 都要长。"""

    _, _, _, events = _engine_and_cast(
        "spell:flame_strike", goblin_cells=[TARGET_CELL], slot_level=7,
    )
    rows = [row for row in _hit(events) if row[0] == "enemy:goblin-1"]
    assert [(row[2], row[3]) for row in rows] == [("fire", 7), ("radiant", 7)]


def test_sunburst_blinds_only_whoever_failed() -> None:
    failed = _engine_and_cast(
        "spell:sunburst", goblin_cells=[TARGET_CELL],
    )[3]
    blinded = [
        event for event in failed
        if event["type"] == "condition.applied"
    ]
    assert blinded, "失败的豁免必须挂上 blinded"
    assert {event["condition"] for event in blinded} == {"blinded"}
    assert {event["duration"] for event in blinded} == {"1_minute"}
    # 条件要能自己结束：重复豁免的 DC 是施放那一刻的快照。
    assert {
        event["target_id"]: event["save_repeat"] for event in blinded
        if event["target_id"] == "enemy:goblin-1"
    } == {"enemy:goblin-1": {"ability": "con", "dc": SAVE_DC}}

    # 成功豁免：半伤、没有 blinded。共享掷骰 12d6 先掷，然后每只怪一颗 d20。
    half = _engine_and_cast(
        "spell:sunburst", goblin_cells=[TARGET_CELL],
        rolls=[1] * 12 + [20] * 4 + [1] * 40,
    )[3]
    assert _saved(half).get("enemy:goblin-1") is True
    assert all(row[1] < 12 for row in _hit(half) if row[0] == "enemy:goblin-1")
    assert not [
        event for event in half
        if event["type"] == "condition.applied"
        and event.get("target_id") == "enemy:goblin-1"
    ]


# --- the projection agrees with the declaration -----------------------------


@pytest.mark.parametrize("spell_ref", sorted(DECLARATIONS))
def test_the_aim_projection_and_the_geometry_use_one_predicate(spell_ref: str) -> None:
    """前端拿到的 `area_aim` 与几何的"要不要角度"必须是同一个判据。

    两边各写一份 `shape in {cone, line}`，就会出现"面板给角度、引擎要落点"。
    """

    engine, instance, _, _ = _engine_and_cast(
        spell_ref, goblin_cells=[TARGET_CELL], cast=False,
    )
    effect = engine.catalog.spell_effects[spell_ref.removeprefix("spell:")]
    turned = apex.needs_direction(effect)
    assert turned is (spell_ref in SELF_EXCLUDING)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, MIRA)
    row = next(
        row for row in engine._available_spells(instance, actor, combat["economy"])
        if row.get("spell_ref") == spell_ref
    )
    assert row["area_aim"] == ("angle" if turned else "point")
    # 锥与线的源点由形状定义在施法者身上；球与柱没有落点时回落到被点名的目标
    # （GEO1-D4 保留的旧行为），所以投影成 `target` 才是对的。
    assert row["area_anchor"] == ("self" if turned else "target")
