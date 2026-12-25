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
from src.rulesets.dnd2024.combat import apex, spatial
from src.rulesets.dnd2024.combat.area_settlement import (
    SettlementCast, cast_area_events, settle_area_on_create,
)
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class  # noqa: F401
from src.rulesets.dnd2024.combat.view import preview_affected
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
    monk_instance,
    monk_sheet,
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


def _advance(engine, instance, rolls=()) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    intent = {
        "intent_id": f"end:{actor}:{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn", "submitted_by": "gm", "actor_id": actor,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    result = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


def _cast(
    engine, instance, *, rolls: list[int], spell_ref: str = FOCUS,
    slot_level: int = 3, targets: list[str] | None = None,
    **extra: object,
) -> list[dict]:
    intent = {
        "intent_id": f"cast:{ruleset_runtime.state(instance)['version']}",
        "type": "cast_spell", "submitted_by": "gm", "actor_id": PLAYER,
        # 区域暂时以"某个生物所在格"为锚点：任意点放置要 targeting，
        # `fog_cloud` 的 target_count 也是 1。
        "spell_ref": spell_ref, "slot_level": slot_level,
        "target_ids": list(targets) if targets is not None else [ENEMY],
        "expected_version": ruleset_runtime.state(instance)["version"],
        **extra,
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
        "at": "holder_turn_start", "subject": "all", "save": "con",
        "effect_items": [
            {"condition": {"code": "poisoned"},
             "lifetime": {"duration": "target_turn_end"}},
        ],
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


def test_a_settlement_condition_carries_its_repeat_save_snapshot() -> None:
    """结算落下的条件必须能自己结束。

    施法路径会给 `condition.applied` 写 `save_repeat = {ability, dc}`（DC 是
    施放那一刻的快照，之后施法者换装备也不该变），`saving_throws` 就是按这个
    键做重复豁免的。结算漏掉它，条件就只剩"专注结束"一条路。

    目录里暂时没有区域法术用 `save_repeat`（`sleep` 还是 `saving_throw`），
    所以这里直接给区域塞一份声明：白名单由 catalog 的用例管，这条只管发射点。
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])

    zone = _zone(instance)
    zone["settlements"] = [{
        "at": "holder_turn_start", "subject": "all", "save": "con",
        "effect_items": [{
            "condition": {"code": "poisoned"},
            "lifetime": {"duration": "target_turn_end"},
            "upkeep": {"repeat_save": "con"},
        }],
    }]

    events = _advance(engine, instance)  # 玩家结束回合 -> 敌人回合开始

    applied = _of(events, "condition.applied", condition="poisoned")
    assert applied[0]["save_repeat"] == {"ability": "con", "dc": zone["save_dc"]}


def test_a_settlement_condition_names_the_spell_that_made_it() -> None:
    """结算落下的状态要有**来源法术**，否则 `dispel_magic` 找不到它。

    施放路径给 `condition.applied` 写 `source_spell_ref` / `source_spell_level`
    这两把钥匙；结算以前只写 `source_actor_id`，于是同一条状态由法术落下和由
    区域落下时，能不能被解除魔法清掉是两回事。区域是法术造成的战场事实，
    不是它自己的裁决，所以这两把钥匙必须有。
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)

    events = _advance(engine, instance)

    applied = _of(events, "condition.applied", condition="poisoned")
    assert applied[0]["source_spell_ref"] == "spell:stinking_cloud"
    assert applied[0]["source_spell_level"] == zone["slot_level"] == 3


def test_a_concentration_condition_end_is_written_where_the_reducer_reads_it() -> None:
    """专注写 `concentration_owner`，不是布尔。

    `_remove_concentration_conditions` 按 `concentration_owner == <断专注的人>`
    清状态。写成 `concentration_ended: true` 之类的布尔，那条状态就只会在
    目标自己回合结束时消失——专注断了它还留着，等于专注这件事对区域无效。

    区域把专注记在**区域**上（结算的每一项都不重复写），所以维护者只能由
    区域结算自己填进事件。
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)
    assert zone["concentration"] is True

    events = _advance(engine, instance)

    applied = _of(events, "condition.applied", condition="poisoned")
    assert applied[0]["concentration_owner"] == PLAYER


def test_a_settlement_pushes_through_the_shared_renderer() -> None:
    """推挤也走同一个渲染器：`away_from` 与 `feet` 是几何输入，`distance` 是旧字段。

    结算自己拼过一份推挤事件（少 `source_rider`），于是"区域的推挤"和
    "施法的推挤"在下游看起来是两种事件。改成渲染器后同一份载荷只有一个形状。
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)
    zone["settlements"] = [{
        "at": "holder_turn_start", "subject": "all", "save": "con",
        "effect_items": [{"push": {"feet": 10}}],
    }]

    events = _advance(engine, instance)

    moved = _of(events, "dnd2024.position.changed")
    assert len(moved) == 1, events
    # 敌人在 40、玩家在 0：一维上"远离施法者"是 +10。
    assert moved[0]["feet"] == 10 and moved[0]["distance"] == 10
    assert moved[0]["away_from"] == PLAYER
    assert moved[0]["source_rider"] == "push"


def test_a_settlement_push_lands_on_a_computed_cell() -> None:
    """棋盘上的推挤不需要施放时先算格：`forced_target_cell` 按"离源 N 尺"推。

    早先这里拒绝过（"push on a grid needs a target cell"），但目的格早就有：
    逐格前进、遇墙或占位即停。区域推挤沿用的就是普通推挤的这条路径。
    """

    engine, instance = _combat(grid=True)
    combat = ruleset_runtime.state(instance)["combat"]
    # 敌人挪到施法者东侧一格（(1,1) → (2,1)），区域也就锚在这里；推 10 尺＝两格。
    combat["spatial_position"][ENEMY] = {
        "x": 2, "y": 1, "footprint": {"w": 1, "h": 1},
    }
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)
    zone["settlements"] = [{
        # "others"：施法者不推自己。用 "all" 会让玩家也被推，而"离自己多远"
        # 没有方向，正好撞上 `GRID_FORCED_NO_DIRECTION`。
        "at": "holder_turn_start", "subject": "others", "save": "con",
        "effect_items": [{"push": {"feet": 10}}],
    }]

    events = _advance(engine, instance)

    moved = _of(events, "dnd2024.position.changed")
    assert len(moved) == 1, events
    assert moved[0]["feet"] == 10 and moved[0]["away_from"] == PLAYER
    after = ruleset_runtime.state(instance)["combat"]["spatial_position"][ENEMY]
    assert (after["x"], after["y"]) == (4, 1), "10 尺＝两格，朝远离施法者的一侧"


def test_a_settlement_refuses_ends_on() -> None:
    """`ends_on` 在区域里会断施法者的整段专注，所以拒绝而不是照写。

    `spell_resolution` 读 `ends_on` 的方式是"结束那个人的专注"，于是圈里任何一个
    人踩中触发条件都会把施法者的专注一次拔掉，连带清掉同一专注下的其他状态。
    装运数据里没有这样的区域，这里拒绝的是"一旦有人这么写"——要先决定区域状态
    到期该不该替施法者断专注，那是个设计问题。
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)
    zone["settlements"] = [{
        "at": "holder_turn_start", "subject": "all", "save": "con",
        "effect_items": [{
            "condition": {"code": "poisoned"},
            "lifetime": {"duration": "target_turn_end", "ends_on": ["damage_dealt"]},
        }],
    }]

    with pytest.raises(ValueError, match="ends_on"):
        _advance(engine, instance)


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

def _why(raw: dict) -> str:
    """装载期拒绝的**理由**，不是"被拒了"这个事实。

    只断言"有东西报错"会让一条因为别的原因被你拒的用例一直绿着——迁移结算
    词汇时，旧的扁平声明正是这样被新校验顺手挡掉的。
    """

    from src.rulesets.dnd2024.combat.catalog import CombatCatalogError, Dnd2024CombatCatalog

    try:
        Dnd2024CombatCatalog._validate_area_effect(raw, "spell:test")
    except CombatCatalogError as error:
        return str(error)
    return ""


def _area(settlements: list[dict], **extra) -> dict:
    return {
        "mode": "area", "shape": "sphere", "size_ft": 20,
        "settlements": settlements, **extra,
    }


def test_a_trigger_nothing_evaluates_is_refused() -> None:
    bad = _area([{
        "at": "caster_turn_start", "subject": "all", "save": "dex",
        "effect_items": [{"condition": {"code": "prone"}}],
    }])
    assert "trigger is not implemented" in _why(bad)


def test_an_area_key_the_vocabulary_does_not_know_is_refused() -> None:
    """区域法术在施放路径上不经过归一，所以顶格未知键只能在这里拒。

    拼错的键若被放行，装载期通过、结算时被无视——正是 #905 的形态（丢了 30 个键
    还没人发现）。这条守卫用的是与 `normalize_spell_effect` 同一份词表。
    """

    bad = _area(
        [{"at": "on_create", "subject": "all", "save": "dex",
          "effect_items": [{"condition": {"code": "prone"}}]}],
        settlementz=[],
    )
    assert "unknown field" in _why(bad)


def test_a_shape_the_geometry_does_not_know_is_refused() -> None:
    """S0-GEO5 之后 `cone` / `line` 都能装载了，这条守的是"几何不认识的形状"。

    原文用 `shape="cone"` 当靶子，前提是"锥需要旋转求交，所以装载期拒绝"——那个
    前提在 S0-GEO1 步 3 就不成立了（`spatial._rotated_shape` 早在算锥与线），
    S0-GEO5 把声明也放开了。靶子换成几何真的不画的形状，否则这条会一直红。
    """

    bad = _area(
        [{"at": "holder_turn_start", "subject": "all", "save": "dex",
          "effect_items": [{"condition": {"code": "prone"}}]}],
        shape="beam", size_ft=15,
    )
    assert "shape is invalid" in _why(bad)


def test_a_settlement_still_written_as_a_flat_dict_is_refused() -> None:
    """旧形状整体拒掉，不半读。

    扁平声明里 `save` / `duration` / `push_ft` 各有一套位置，只有一半字段曾经
    被真的读过；留着它兼容，下一次读错就藏在这条兼容分支里。
    """

    bad = _area([{
        "at": "holder_turn_start", "subject": "all",
        "effect_items": {"save": "con", "condition": "poisoned"},
    }])
    assert "needs effect_items" in _why(bad)


def test_a_settlement_payload_the_engine_cannot_render_is_refused() -> None:
    """能写进 item 的载荷，不等于结算会渲染它。"""

    bad = _area([{
        "at": "holder_turn_start", "subject": "all", "save": "dex",
        "effect_items": [{"grant": {"resource": "ki", "amount": 1}}],
    }])
    assert "cannot settle grant" in _why(bad)


# --- entering an area (grease) -------------------------------------------

GREASE = "spell:grease"


def _grease_combat(*, grid: bool) -> tuple:
    engine, instance = _combat(grid=grid, focus=GREASE)
    _cast(
        engine, instance, rolls=[], spell_ref=GREASE, slot_level=1,
        targets=[ENEMY],
    )
    return engine, instance


def _room_to_walk(instance, feet: int = 60) -> None:
    """给格点上的这几条用例足够的移动力。

    它们验的是"落在哪一格才结算"，不是价钱；而油腻术自 S0-TERRAIN1 起本身
    就是困难地形，横穿它要多付一尺一尺。在这里临时放宽预算，是为了让这条
    用例仍然只测它自己的那件事——地形价由 `test_dnd2024_difficult_terrain.py`
    单独钉住。
    """

    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    economy["movement"] = feet
    economy["speed"] = feet


def _move(engine, instance, *, distance: int | None = None,
          target_cell: dict | None = None,
          drag_target_id: str | None = None) -> list[dict]:
    intent = {
        "intent_id": f"move:{ruleset_runtime.state(instance)['version']}",
        "type": "move", "submitted_by": "gm", "actor_id": PLAYER,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    if drag_target_id is not None:
        intent["drag_target_id"] = drag_target_id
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
    ruleset_runtime.state(instance)["combat"]["spatial_position"][PLAYER] = {
        "x": 1, "y": 5, "footprint": {"w": 1, "h": 1},
    }
    _room_to_walk(instance)

    events = _move(engine, instance, target_cell={"x": 4, "y": 5})

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [PLAYER]


# --- instantaneous areas that also deal damage (fireball) -----------------

FIREBALL = "spell:fireball"


def _fireball(*, save_roll: int, d6: int = 6, resist_fire: bool = False):
    """Cast fireball at the goblin and hand back (events, instance).

    `fireball` is the only shipped settlement that is both instantaneous and
    damaging, so it is the one spell that exercises `on_create` + damage.  The
    dice order is the settlement's: the damage is rolled **once**, then the
    save.
    """

    engine, instance = _combat(focus=FIREBALL)
    if resist_fire:
        enemies = ruleset_runtime.state(instance)["combat"]["enemies"]
        enemies["goblin-1"]["resist_damage_types"] = ["fire"]
    events = _cast(
        engine, instance, rolls=[d6] * 8 + [save_roll],
        spell_ref=FIREBALL, slot_level=3, targets=[ENEMY],
    )
    return events, instance


def test_an_instantaneous_area_settles_once_and_leaves_no_zone() -> None:
    """`fireball`：20 尺球，瞬时结算，不建区域。"""

    events, instance = _fireball(save_roll=1)

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY]
    assert checks[0]["success"] is False
    assert not (ruleset_runtime.state(instance)["combat"].get("zones") or {}), \
        "瞬时区域不该留下实例"


def test_a_failed_save_takes_the_full_fireball() -> None:
    events, _ = _fireball(save_roll=1, d6=6)

    damage = _of(events, "resource.changed", resource="hp")
    assert [event["target_id"] for event in damage] == [ENEMY]
    assert damage[0]["amount"] == 48, "8d6 全 6，失败豁免不减免"
    assert damage[0]["rolls"] == [6] * 8


def test_a_successful_save_takes_half_the_fireball() -> None:
    """豁免成功是半伤，不是零伤。

    这条曾经是绿的假象：`_settle_one` 在 `check["success"]` 时整段 `return`，
    `_damage_events` 里的减半分支永远走不到，于是 `half_on_success: true` 的
    法术在成功豁免时变成零伤害。
    """

    events, _ = _fireball(save_roll=20, d6=6)

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert checks[0]["success"] is True
    damage = _of(events, "resource.changed", resource="hp")
    assert [event["amount"] for event in damage] == [24]
    assert not _of(events, "condition.applied"), "成功豁免不落任何条件"


def test_resistance_halves_settlement_damage() -> None:
    """结算伤害必须走 `_resist_damage`，与施法路径同一条裁决。"""

    events, _ = _fireball(save_roll=1, d6=6, resist_fire=True)

    damage = _of(events, "resource.changed", resource="hp")
    assert [event["amount"] for event in damage] == [24]
    assert damage[0]["resisted"] is True
    assert damage[0]["resistance"] == "statblock:resist"


def test_an_upcast_fireball_rolls_the_extra_die() -> None:
    """4 环火球是 9d6：升环骰来自施法路径那棵树，不是结算自己数出来的。

    这条盯的是"事件里有、区域里没有"：`slot_level` / `spell_level` /
    `upcast_damage` 三者任何一个没跟到结算，同一个法术就会在区域里退回
    不升环的骰子——伤害不会报错，只会少一颗。

    卡在 7 级法师上会先被法术书规则挡住（夹具只为 5 级准备），所以这里直接
    走施放这一步：`cast_area_events` 拿到的三个数与真实施放是同一份，区域
    记账的差别正是要证的东西。
    """

    engine, instance = _combat(focus=FIREBALL)
    combat = ruleset_runtime.state(instance)["combat"]
    settlements = [{
        "at": "on_create", "subject": "all", "save": "dex",
        "effect_items": [{
            # 与装运数据同形：火球是共享掷骰，所以骰子先掷一次、再逐人豁免。
            "damage": {
                "dice": "8d6", "type": "fire", "half_on_success": True,
                "shared_roll": True,
            },
        }],
    }]
    effect = {
        "mode": "area", "shape": "sphere", "size_ft": 20, "range": 150,
        "upcast_damage": "1d6", "settlements": settlements,
    }
    events = cast_area_events(
        engine, instance, combat, {"target_ids": [ENEMY]}, effect, PLAYER,
        {"level": 3}, SequenceRng([6] * 9 + [1]),
        target_ids=[ENEMY], spell_ref=FIREBALL, slot_level=4, plan=None,
    )

    damage = _of(events, "resource.changed", resource="hp")
    assert damage[0]["rolls"] == [6] * 9, "8d6 + 1d6(升 1 环)"
    assert damage[0]["amount"] == 54


def test_shared_roll_takes_the_dice_once_for_everyone_in_the_area() -> None:
    """`shared_roll: true` 的伤害：同一次爆炸里两个人读到同一组骰子。

    这是 `fireball`（"each creature … takes 8d6"）那一支，由**载荷**声明
    （`S0SP_EFFECT_ALIGNMENT_CONTRACT` §3），不是区域的固有属性。豁免仍然
    逐目标：共享的只是伤害骰，所以两个人在同一组 8d6 上各自决定全吃还是半吃。
    """

    engine, instance = _combat(focus=FIREBALL)
    # 把玩家放进圈里：球心在哥布林的 40，半径 20，45 也在里面。
    ruleset_runtime.state(instance)["combat"]["positions"][PLAYER] = 45
    events = _cast(
        engine, instance,
        # 8 颗伤害骰（全是 6），然后两个人各自的豁免：哥布林 1（失败）、
        # 玩家 20（成功）。
        rolls=[6] * 8 + [1, 20],
        spell_ref=FIREBALL, slot_level=3, targets=[ENEMY],
    )

    damage = _of(events, "resource.changed", resource="hp")
    assert [event["target_id"] for event in damage] == [ENEMY, PLAYER], \
        "按 id 排序结算：敌人先，玩家后"
    assert {tuple(event["rolls"]) for event in damage} == {(6,) * 8}, \
        "两个人读到的是同一组骰子"
    saves = _of(events, "check.resolved", kind="saving_throw")
    assert [event["success"] for event in saves] == [False, True]
    assert [event["amount"] for event in damage] == [48, 24], "失败全吃、成功半吃"


def test_absent_shared_roll_each_creature_rolls_its_own() -> None:
    """缺省是**每个目标各掷**：没写 `shared_roll` 就不是共享。

    契约把缺省定成 false（`magic_missile` 的每一发、每次单独应用都是各掷），
    共享要显式声明。所以同一条结算落在两个人身上时，两组骰子必须不同——
    把"共享"当成区域默认，等于替内容作者做了他没写过的决定。
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    # 球心在哥布林的 40，半径 20：把玩家放进 45，两个人都被结算。
    ruleset_runtime.state(instance)["combat"]["positions"][PLAYER] = 45
    zone = _zone(instance)
    # 一条**持有者边界**只点名持有者本人（S0-GEO1 N01），所以"两个人各掷"要在
    # 真的会落在所有人身上的触发上验：瞬时区域的 on_create。
    zone["settlements"] = [{
        "at": "on_create", "subject": "all", "save": "con",
        "effect_items": [{"damage": {"dice": "2d6", "type": "poison"}}],
    }]

    events = settle_area_on_create(
        engine, instance, ruleset_runtime.state(instance)["combat"], zone,
        rng=SequenceRng([
            # 每个结算对象"先豁免、再掷自己的伤害"：两人都失败，但骰子不同。
            1, 2, 3,
            1, 5, 5,
        ]),
        settlements=zone["settlements"],
    )
    damage = _of(events, "resource.changed", resource="hp")
    assert [event["target_id"] for event in damage] == [ENEMY, PLAYER]
    assert [event["rolls"] for event in damage] == [[2, 3], [5, 5]], \
        "缺省各掷：两个人各读自己那一组"
    assert [event["amount"] for event in damage] == [5, 10]


# --- a cube that originates from you (thunderwave) -------------------------

THUNDERWAVE = "spell:thunderwave"


def _thunderwave(*, save_roll: int, d8: int = 6, slot_level: int = 1,
                 distance: int = 10, extra: dict | None = None):
    """Cast thunderwave and hand back (events, instance).

    Its cube starts on the caster's own face and reaches 15 ft away, so the
    settlement is anchored on the caster -- the intent names no target at all
    (validation refuses targets: they would move the cube onto someone else).
    The dice order is the settlement's: one shared 2d8 roll, then each save.
    """

    engine, instance = _combat(focus=THUNDERWAVE)
    ruleset_runtime.state(instance)["combat"]["positions"] = {
        PLAYER: 0, ENEMY: distance,
    }
    events = _cast(
        engine, instance,
        rolls=[d8] * (2 + (slot_level - 1)) + [save_roll],
        spell_ref=THUNDERWAVE, slot_level=slot_level, targets=[],
        **(extra or {}),
    )
    return events, instance


def test_thunderwave_damages_and_pushes_away_from_the_caster() -> None:
    """一次 CON 豁免决定两件事：2d8 雷电，以及被推离施法者 10 尺。

    这条是"一豁免两效果"的端到端：伤害与推动写在同一份结算里，共用同一次
    豁免结果。成功豁免只半伤、不推动——推动挂在失败分支上。
    """

    events, instance = _thunderwave(save_roll=1)

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY]
    assert checks[0]["success"] is False
    damage = _of(events, "resource.changed", resource="hp")
    assert [(event["target_id"], event["amount"]) for event in damage] == [(ENEMY, 12)]
    assert damage[0]["damage_type"] == "thunder"
    moved = _of(events, "dnd2024.position.changed")
    assert [(event["actor_id"], event["distance"]) for event in moved] == [(ENEMY, 10)], \
        "一维上远离施法者是 +10，并且有 source_rider"
    assert moved[0]["source_rider"] == "push"
    # 施法者在自己的立方里，但不该挨自己的法术。
    assert PLAYER not in [event["target_id"] for event in damage]


def test_thunderwave_half_damage_on_a_success_and_no_push() -> None:
    """成功豁免：半伤，且**不被推动**（原文的推动只在失败分支）。"""

    events, _ = _thunderwave(save_roll=20)

    damage = _of(events, "resource.changed", resource="hp")
    assert [(event["target_id"], event["amount"]) for event in damage] == [(ENEMY, 6)]
    assert not _of(events, "dnd2024.position.changed")


def test_an_upcast_thunderwave_adds_a_d8() -> None:
    """2 环雷鸣波是 3d8：升环骰来自施法路径那棵树，不是结算自己数出来的。"""

    events, _ = _thunderwave(save_roll=1, d8=6, slot_level=2)

    damage = _of(events, "resource.changed", resource="hp")
    assert damage[0]["rolls"] == [6, 6, 6]
    assert damage[0]["amount"] == 18


def test_a_self_originated_cube_takes_no_targets() -> None:
    """报目标进来会把立方挪到别人脚下，所以在意图层拒绝。"""

    engine, instance = _combat(focus=THUNDERWAVE)
    result = engine.resolve_intent(instance, {
        "intent_id": "tw-targeted", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": THUNDERWAVE, "slot_level": 1,
        "target_ids": [ENEMY],
        "expected_version": ruleset_runtime.state(instance)["version"],
    }, SequenceRng([6, 6, 1]))

    assert result["ok"] is False, result
    assert "takes no targets" in result["error"], result["error"]


# --- the same cube on a board ----------------------------------------------

def _thunderwave_on_board(*, enemy_cell: dict[str, int], direction: int | None = 0):
    engine, instance = _combat(grid=True, focus=THUNDERWAVE)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["spatial_position"][ENEMY] = {
        "x": enemy_cell["x"], "y": enemy_cell["y"],
        "footprint": {"w": 1, "h": 1},
    }
    intent = {
        "intent_id": "tw-grid", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": THUNDERWAVE, "slot_level": 1,
        "target_ids": [], **({"direction_deg": direction} if direction is not None else {}),
        "expected_version": ruleset_runtime.state(instance)["version"],
    }
    return engine, instance, intent


def test_a_face_cube_covers_only_the_side_it_points_at() -> None:
    """施法者在 (1,1)，立方朝东（0°）：东边的敌人挨打，西边的不挨。"""

    engine, instance, intent = _thunderwave_on_board(
        enemy_cell={"x": 2, "y": 1}, direction=0,
    )
    result = engine.resolve_intent(instance, intent, SequenceRng([6, 6, 1]))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    damage = _of(result["event_batch"]["events"], "resource.changed", resource="hp")
    assert [event["target_id"] for event in damage] == [ENEMY]
    moved = ruleset_runtime.state(instance)["combat"]["spatial_position"][ENEMY]
    assert (moved["x"], moved["y"]) == (4, 1), "推 10 尺＝两格，朝东"

    engine, instance, intent = _thunderwave_on_board(
        enemy_cell={"x": 0, "y": 1}, direction=0,
    )
    result = engine.resolve_intent(instance, intent, SequenceRng([6, 6, 1]))
    assert result["ok"], result
    events = result["event_batch"]["events"]
    assert not _of(events, "resource.changed", resource="hp"), \
        "施法者身后不在贴面立方里"


def test_a_face_cube_needs_a_direction_on_a_board() -> None:
    """棋盘上不知道朝哪边，立方覆盖不了任何一格——在扣槽之前就说清。"""

    engine, instance, intent = _thunderwave_on_board(
        enemy_cell={"x": 2, "y": 1}, direction=None,
    )
    result = engine.resolve_intent(instance, intent, SequenceRng([6, 6, 1]))

    assert result["ok"] is False, result
    assert "direction_deg" in result["error"], result["error"]


def test_the_panel_can_see_how_an_area_spell_is_shaped() -> None:
    """区域法术的几何要投影给面板：不说，面板就只能猜「选个目标」。

    这条守的是跨层契约：`shape` / `origin_mode` / `size_ft` 不在法术行里，
    前端无法知道雷鸣波是「从你身上展开的立方」，于是发 `target_id`，
    服务端按贴面立方的规矩拒绝——一条只在真机才现形的断线。
    """

    engine, instance = _combat(focus=THUNDERWAVE)
    action = next(
        row for row in engine.available_intents(instance, "gm")
        if row["type"] == "cast_spell"
    )
    row = next(item for item in action["spells"] if item["spell_ref"] == THUNDERWAVE)

    assert row["mode"] == "area"
    assert row["shape"] == "cube"
    assert row["origin_mode"] == "face"
    assert row["size_ft"] == 15

    # 球形的区域法术不该带贴面标记：默认居中，朝向由施放者决定而不是法术自带。
    engine, instance = _combat(focus=FIREBALL)
    action = next(
        row for row in engine.available_intents(instance, "gm")
        if row["type"] == "cast_spell"
    )
    fireball = next(item for item in action["spells"] if item["spell_ref"] == FIREBALL)
    assert (fireball["shape"], fireball["origin_mode"]) == ("sphere", "center")


# --- S0-GEO3 A：落点与朝向的守门 ------------------------------------------
#
# GEO1-D4 让意图能带 `area_origin`，但只到"被读出来"为止：射程、棋盘边界、
# 方向是不是数字，一概没查；而不带目标列表的区域法术连每目标的射程检查都跳过。
# 这一组钉住"拒绝发生在扣槽之前"，且拒绝的理由可读。

def test_a_point_on_the_board_decides_where_the_zone_lands() -> None:
    """落点被采纳：区域不再锚在"你点的那只怪"身上。"""

    engine, instance = _combat(grid=True, focus="spell:grease")
    _cast(engine, instance, rolls=[], spell_ref="spell:grease", slot_level=1,
          targets=[], area_origin={"x": 8, "y": 3})

    assert _zone(instance)["origin_point"] == {"x": 8.0, "y": 3.0}
    assert _zone(instance)["origin_point"] != {"x": 5.0, "y": 5.0}, "不该回落到目标的格"


def test_a_point_outside_the_board_is_refused() -> None:
    engine, instance = _combat(grid=True, focus="spell:grease")
    combat = ruleset_runtime.state(instance)["combat"]

    with pytest.raises(Exception) as caught:
        _cast(engine, instance, rolls=[], spell_ref="spell:grease", slot_level=1,
              targets=[], area_origin={"x": 40, "y": 3})

    assert "off the board" in str(caught.value).lower() or "AREA_ORIGIN_OFF_BOARD" in str(caught.value)
    assert not combat.get("zones"), "被拒绝的施放不该留下区域"


def test_a_point_beyond_the_range_is_refused_before_any_slot_is_spent(
) -> None:
    """射程用**落点**判，不靠目标列表——没有目标的区域法术本来就没有那道检查。"""

    engine, instance = _combat(grid=True, focus="spell:grease")
    combat = ruleset_runtime.state(instance)["combat"]

    with pytest.raises(spatial.SpatialError) as caught:
        spatial.require_area_placement(
            combat, PLAYER, {"area_origin": {"x": 8, "y": 3}}, 10,
        )

    assert caught.value.code == "AREA_ORIGIN_OUT_OF_RANGE"
    assert "35 ft" in str(caught.value) and "10 ft" in str(caught.value)


def test_a_point_is_refused_in_theater_because_it_means_nothing_there(
) -> None:
    engine, instance = _combat()  # theater
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.require_area_placement(
            ruleset_runtime.state(instance)["combat"], PLAYER,
            {"area_origin": {"x": 2, "y": 2}}, 60,
        )
    assert caught.value.code == "AREA_ORIGIN_OFF_GRID"


def test_a_direction_that_is_not_a_number_is_refused_not_crashed() -> None:
    """坏值要变成 400 而不是 500：`float("sw")` 曾会直接抛出去。"""

    engine, instance = _combat(grid=True, focus="spell:grease")
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.require_area_placement(
            ruleset_runtime.state(instance)["combat"], PLAYER,
            {"direction_deg": "sw"}, 60,
        )
    assert caught.value.code == "INVALID_AREA_DIRECTION"

    # 读取器本身不再抛：它回答"载荷说了什么"，不承担拒绝。
    point, direction = spatial.area_placement(
        {"area_origin": {"x": "nope", "y": 2}, "direction_deg": "sw"},
    )
    assert (point, direction) == (None, None)


def test_a_face_cube_cannot_be_placed_somewhere_else() -> None:
    """贴面立方的源点就是你自己；给落点等于把它挪走。

    这条规则属于**意图层**（它问的是"这个法术允许表达什么"），几何层只回答
    "这个点合法吗"，所以拒绝在这里出现，且发生在扣槽之前。
    """

    engine, instance = _combat(grid=True, focus="spell:thunderwave")
    state = ruleset_runtime.state(instance)
    result = engine.resolve_intent(instance, {
        "intent_id": "face-with-point", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": "spell:thunderwave", "slot_level": 1,
        "target_ids": [], "area_origin": {"x": 2, "y": 1}, "direction_deg": 0,
        "expected_version": state["version"],
    }, SequenceRng([]))

    assert result["ok"] is False, result
    assert "cannot be placed elsewhere" in str(result["error"])
    assert not state["combat"].get("zones")


# --- S0-GEO3 B：自源的三条理由 -------------------------------------------

@pytest.mark.parametrize(
    ("effect", "expected"),
    [
        ({"shape": "cube", "origin_mode": "face"}, "caster"),
        ({"shape": "sphere", "origin_mode": "self"}, "caster"),
        ({"shape": "cone"}, "caster"),
        ({"shape": "line"}, "caster"),
        ({"shape": "sphere"}, "picked"),
    ],
)
def test_only_shapes_that_start_on_you_are_anchored_on_you(
    effect: dict, expected: str,
) -> None:
    """锥与线的源点在**定义上**就在施法者身上，不看 `origin_mode`。

    这张表就是 `_anchor_actor` 的判据：`face`/`self` 是声明的，`cone`/`line` 是
    形状自带的事实；居中的球仍是"锚在你点的那个人"。
    """

    from src.rulesets.dnd2024.combat.area_settlement import _anchor_actor

    area = {"shape": effect.get("shape"), "origin_mode": effect.get("origin_mode")}
    anchor = _anchor_actor(PLAYER, [ENEMY], area)
    assert anchor == (PLAYER if expected == "caster" else ENEMY)


def test_a_cone_originates_from_the_caster_not_from_its_first_target() -> None:
    """端到端：合成一条锥，落在盘上时原点是施法者 footprint 的顶点。

    这条守的是「源点跟着施法者走，不跟着第一个目标走」。S0-GEO6 之后顶点是边中点
    或角，不再是格心；声明里给了 `direction_deg=0`，推导就该按这个方向张开。
    """

    from src.rulesets.dnd2024.combat.area_settlement import area_from_intent

    engine, instance = _combat(grid=True, focus="spell:grease")
    combat = ruleset_runtime.state(instance)["combat"]

    area = area_from_intent(
        engine, combat,
        {"shape": "cone", "size_ft": 15, "direction_deg": 0, "settlements": []},
        {}, PLAYER, [ENEMY],
    )

    position = spatial.position_of(combat, PLAYER)
    origin = (area["origin_point"]["x"], area["origin_point"]["y"])
    assert origin in apex.footprint_apexes(position)
    assert apex.turn_overlap_area(
        {"shape": "cone", "size_ft": 15}, position, origin, 0.0,
    ) == 0.0
    enemy = spatial.position_of(combat, ENEMY)
    assert origin != (enemy["x"], enemy["y"])


def test_the_placement_decides_who_the_zone_contains() -> None:
    """落点不只是"存下来的坐标"：它决定谁在区域里。

    棋盘上玩家在 (1,1)、哥布林在 (5,5)；10 尺立方落在 (8,3) 时够不到它，
    落在它脚下的格时才有它。同一个法术、同一批目标，只有落点不同。
    """

    from src.rulesets.dnd2024.combat.obscurement import zone_members

    engine, instance = _combat(grid=True, focus="spell:grease")
    _cast(engine, instance, rolls=[], spell_ref="spell:grease", slot_level=1,
          targets=[], area_origin={"x": 8, "y": 3})
    assert zone_members(ruleset_runtime.state(instance)["combat"], _zone(instance)) == []

    engine, instance = _combat(grid=True, focus="spell:grease")
    _cast(engine, instance, rolls=[], spell_ref="spell:grease", slot_level=1,
          targets=[], area_origin={"x": 5, "y": 5})
    assert zone_members(ruleset_runtime.state(instance)["combat"], _zone(instance)) == [ENEMY]


def test_a_half_cell_point_uses_the_cell_it_sits_in() -> None:
    """`.5` 的格心与 `.0` 的格交点共享一格，射程判出来相同（与移动同口径）。"""

    engine, instance = _combat(grid=True, focus="spell:grease")
    combat = ruleset_runtime.state(instance)["combat"]

    corner, _ = spatial.require_area_placement(
        combat, PLAYER, {"area_origin": {"x": 8, "y": 3}}, 35,
    )
    centre, _ = spatial.require_area_placement(
        combat, PLAYER, {"area_origin": {"x": 8.5, "y": 3.5}}, 35,
    )
    assert corner == {"x": 8.0, "y": 3.0}
    assert centre == {"x": 8.5, "y": 3.5}
    # 两者都在第 8/3 格里：射程按格算，所以都刚好 35 尺、都通过。
    with pytest.raises(spatial.SpatialError):
        spatial.require_area_placement(
            combat, PLAYER, {"area_origin": {"x": 8, "y": 3}}, 30,
        )


def test_a_huge_number_is_refused_not_crashed() -> None:
    """`float(10**400)` 抛 OverflowError；漏出去就是 500 而不是 400。"""

    engine, instance = _combat(grid=True, focus="spell:grease")
    combat = ruleset_runtime.state(instance)["combat"]

    with pytest.raises(spatial.SpatialError) as caught:
        spatial.require_area_placement(
            combat, PLAYER, {"area_origin": {"x": 10 ** 400, "y": 1}}, 60,
        )
    assert caught.value.code == "INVALID_AREA_ORIGIN"


def test_a_placement_on_a_non_area_spell_is_refused_instead_of_ignored() -> None:
    """遮蔽区那条路现在还不接受落点；接受却静默忽略比拒绝更糟。"""

    engine, instance = _combat(grid=True, focus="spell:fog_cloud")
    state = ruleset_runtime.state(instance)
    result = engine.resolve_intent(instance, {
        "intent_id": "fog-with-point", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": "spell:fog_cloud", "slot_level": 3,
        "target_ids": [], "area_origin": {"x": 3, "y": 3},
        "expected_version": state["version"],
    }, SequenceRng([]))

    assert result["ok"] is False, result
    assert "obscuring zones" in str(result["error"])


# =========================================================================
# S0-GEO1 review N01: a holder boundary belongs to the holder
# =========================================================================

SECOND = "enemy:goblin-2"


def _add_enemy(instance, actor_id: str, *, position: int) -> str:
    """Add one more goblin with its own place on the turn schedule.

    "Only the holder settles" is only observable when somebody else stands in
    the area at the same moment, so these tests need more than the fixture's
    single monster.  The creature is added the way combat state really stores
    it -- an enemy record, an Initiative entry and a turn slot -- so the
    schedule the engine reads is the schedule the test asserted.
    """

    combat = ruleset_runtime.state(instance)["combat"]
    copy = deepcopy(combat["enemies"]["goblin-1"])
    copy.update({"id": actor_id.split(":")[1], "name": actor_id})
    combat["enemies"][actor_id.split(":")[1]] = copy
    combat["initiative"].append(actor_id)
    combat.setdefault("turn_slots", []).append({
        "slot_id": f"{actor_id}#1", "actor_id": actor_id,
        "initiative_total": 0, "kind": "normal",
    })
    combat["positions"][actor_id] = position
    return actor_id


def _holder_rules() -> list[dict]:
    """One start and one end boundary, both "whoever's turn it is"."""

    item = [{"condition": {"code": "poisoned"},
             "lifetime": {"duration": "target_turn_end"}}]
    return [
        {"at": "holder_turn_start", "subject": "all", "save": "con",
         "effect_items": deepcopy(item)},
        {"at": "holder_turn_end", "subject": "all", "save": "con",
         "effect_items": deepcopy(item)},
    ]


def test_a_holder_turn_start_settles_only_the_holder() -> None:
    """A and B stand in the cloud; only A -- whose turn it is -- saves.

    "A creature that starts its turn in the cloud" is about that creature.  The
    old driver applied the subject filter to every member, so B saved on A's
    turn and A's own boundary was indistinguishable from anybody else's.
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    _add_enemy(instance, SECOND, position=45)  # 球心 40、半径 20：两人都在圈里
    zone = _zone(instance)
    zone["settlements"] = _holder_rules()

    events = _advance(engine, instance)  # 玩家结束 -> enemy:goblin-1 开始

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY]
    settled = _of(events, "dnd2024.zone.settled")
    assert [event["actor_id"] for event in settled] == [ENEMY]
    # 记账写在 reducer 的副本上，读它要读落盘后的状态。
    assert set(_zone(instance)["settled_boundaries"]) == {ENEMY}


def test_a_holder_turn_end_settles_only_the_holder() -> None:
    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    _add_enemy(instance, SECOND, position=45)
    zone = _zone(instance)
    zone["settlements"] = _holder_rules()
    _advance(engine, instance)  # 敌人的回合开始（start 边界）

    events = _advance(engine, instance)  # 敌人的回合结束（end 边界）

    # 结束回合的同一批次里也会开始下一个回合：只数 end 边界，这个边界上
    # 只有回合主人自己。
    assert [event["actor_id"] for event in _of(
        events, "dnd2024.zone.settled", boundary="holder_turn_end",
    )] == [ENEMY]
    checks = _of(events, "check.resolved", kind="saving_throw")
    assert ENEMY in [event["actor_id"] for event in checks]
    recorded = _zone(instance)["settled_boundaries"][ENEMY]
    assert set(recorded) == {"holder_turn_start", "holder_turn_end"}
    assert len(set(recorded.values())) == 1, "同一回合的两个边界共用一个回合身份"


def test_a_holder_who_is_outside_the_zone_settles_nothing() -> None:
    """C stands outside: neither C's start nor C's end touches the cloud.

    The caster stays at 0 while the sphere is anchored on the goblin at 40, so
    the first turn boundary belongs to a holder who is not inside the area.
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)
    zone["settlements"] = _holder_rules()
    assert zone["caster_id"] == PLAYER

    events = _advance(engine, instance)  # 玩家(圈外)结束 -> 敌人(圈内)开始

    settled = [event["actor_id"] for event in _of(events, "dnd2024.zone.settled")]
    assert PLAYER not in settled, "圈外的人没有可结算的东西"
    assert settled == [ENEMY]
    assert [event["actor_id"]
            for event in _of(events, "check.resolved", kind="saving_throw")] == [ENEMY]


def test_the_holder_filter_narrows_before_the_subject_filter() -> None:
    """``subject: others`` removes the holding caster -- it never widens.

    Filtering the members first and picking a holder second (the old order)
    settled the whole area at the caster's own boundary.  The trigger has to
    choose the candidate first; the subject filter may only take it away.
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    _add_enemy(instance, SECOND, position=45)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"][PLAYER] = 41  # 施法者也在圈里
    zone = _zone(instance)
    zone["settlements"] = [{
        "at": "holder_turn_end", "subject": "others", "save": "con",
        "effect_items": [{"condition": {"code": "poisoned"},
                          "lifetime": {"duration": "target_turn_end"}}],
    }]

    # 玩家是自己的回合主人，但 "others" 不含施法者：这一次边界一个人都不结算。
    events = _advance(engine, instance)  # 玩家结束（end 边界落在玩家身上）
    assert not _of(events, "dnd2024.zone.settled")
    assert not _of(events, "check.resolved", kind="saving_throw")

    # 敌人的回合结束：它是 "others" 里那个人，而且只有它。
    events = _advance(engine, instance)  # enemy:goblin-1 结束
    assert [event["actor_id"]
            for event in _of(events, "dnd2024.zone.settled")] == [ENEMY]


def test_the_holder_settlement_is_deterministic_across_two_runs() -> None:
    """Same state, same dice, same events: the ledger is not a dice source."""

    runs: list[list[dict]] = []
    for _ in range(2):
        engine, instance = _combat()
        _cast(engine, instance, rolls=[])
        _add_enemy(instance, SECOND, position=45)
        _zone(instance)["settlements"] = _holder_rules()
        runs.append(_advance(engine, instance))

    def settlement(events: list[dict]) -> list[tuple[str, str, dict]]:
        return [
            (event["type"], str(event.get("actor_id") or ""),
             {key: value for key, value in event.items() if key == "rolls"})
            for event in events
            if event["type"] in {"check.resolved", "dnd2024.zone.settled"}
        ]

    assert settlement(runs[0]) == settlement(runs[1])


# =========================================================================
# S0-GEO1 review N02: turn identity, boundaries, and one settlement per batch
# =========================================================================


def _enter_rules() -> list[dict]:
    return [{
        "at": "enter", "subject": "all", "save": "dex",
        "effect_items": [{"condition": {"code": "prone"},
                          "lifetime": {"duration": "until_stand"}}],
    }]


def test_two_declarations_with_the_same_trigger_settle_once() -> None:
    """Two rules listing ``enter`` are one save, not two.

    The persisted ledger is written when the batch is applied, so within one
    batch both declarations read a zone that has not recorded the first one.
    The batch-local staging set is what closes that window.
    """

    engine, instance = _grease_combat(grid=False)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 34, ENEMY: 40}
    zone = _zone(instance)
    zone["settlements"] = [*_enter_rules(), *_enter_rules()]

    events = _move(engine, instance, distance=6)

    assert [event["actor_id"]
            for event in _of(events, "check.resolved", kind="saving_throw")] == [PLAYER]
    assert len(_of(events, "dnd2024.zone.settled")) == 1


def test_two_turns_in_one_round_each_settle_once() -> None:
    """A second turn in the same round is a second boundary (Thief's Reflexes).

    Keying the ledger on the round alone reads that second turn as "already
    settled" and silently drops its save.
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)
    zone["settlements"] = _holder_rules()
    combat = ruleset_runtime.state(instance)["combat"]
    combat["turn_slots"].append({
        "slot_id": f"{ENEMY}#2", "actor_id": ENEMY,
        "initiative_total": 0, "kind": "normal",
    })
    # 第二个回合也是排程里的一格：Initiative 与 turn_slots 同步。
    combat["initiative"].append(ENEMY)

    first = _advance(engine, instance)  # 敌人第一回合开始
    assert [event["actor_id"]
            for event in _of(first, "check.resolved", kind="saving_throw")] == [ENEMY]
    # 结束第一回合的同一批次里第二回合就开始了（同一轮，slot 2）。
    second = _advance(engine, instance)

    assert int(ruleset_runtime.state(instance)["combat"]["round"]) == 1
    started = _of(second, "dnd2024.zone.settled", boundary="holder_turn_start")
    assert [event["actor_id"] for event in started] == [ENEMY]
    turns = _zone(instance)["settled_boundaries"][ENEMY]
    assert started[0]["turn"] == f"1.2:{ENEMY}#2", started
    assert turns["holder_turn_start"] == f"1.2:{ENEMY}#2", turns
    assert turns["holder_turn_end"] == f"1.1:{ENEMY}#1", turns


def test_re_entering_the_area_in_the_same_turn_settles_once() -> None:
    engine, instance = _grease_combat(grid=False)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 34, ENEMY: 40}
    # 走出去会激起借机攻击；用掉哥布林的反应，这一步才是纯粹的"离开"。
    ruleset_runtime.state(instance)["combat"]["reactions"][ENEMY] = 0

    _move(engine, instance, distance=6)  # 34 -> 40，进圈
    _move(engine, instance, distance=-6)  # 40 -> 34，出圈
    assert ruleset_runtime.state(instance)["combat"]["positions"][PLAYER] == 34
    again = _move(engine, instance, distance=6)  # 再进一次，同一回合

    assert not _of(again, "check.resolved", kind="saving_throw")
    zone = _zone(instance)
    assert zone["settled_boundaries"][PLAYER]["enter"].endswith(".0:player:gm#1")


def test_a_cross_round_entry_settles_again() -> None:
    """A new turn is a new boundary: the second walk into the grease saves."""

    engine, instance = _grease_combat(grid=False)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 34, ENEMY: 40}
    ruleset_runtime.state(instance)["combat"]["reactions"][ENEMY] = 0
    _move(engine, instance, distance=6)
    _move(engine, instance, distance=-6)
    assert ruleset_runtime.state(instance)["combat"]["positions"][PLAYER] == 34
    _advance(engine, instance)  # 玩家结束
    _advance(engine, instance)  # 敌人结束 -> 回到玩家（第 2 轮）

    events = _move(engine, instance, distance=6)

    assert [event["actor_id"]
            for event in _of(events, "check.resolved", kind="saving_throw")] == [PLAYER]
    zone = _zone(instance)
    assert zone["settled_boundaries"][PLAYER]["enter"].startswith("2.")


def test_a_legacy_round_snapshot_still_blocks_the_round() -> None:
    """An old save only knows "settled once this round"; honour it.

    Rewriting an old round number into a turn identity would be a guess, and a
    guessed turn would settle a creature the old ledger says is done.
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)
    zone["settlements"] = _holder_rules()
    zone["settled"] = {ENEMY: int(ruleset_runtime.state(instance)["combat"]["round"])}

    events = _advance(engine, instance)

    assert not _of(events, "dnd2024.zone.settled", actor_id=ENEMY)
    assert not _of(events, "check.resolved", kind="saving_throw")
    assert "settled_boundaries" not in _zone(instance), "旧账本不被改写成新形状"


def test_a_boundary_record_takes_over_from_the_legacy_round() -> None:
    """Once a turn-level record exists the round number is no longer the answer."""

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    zone = _zone(instance)
    zone["settlements"] = _holder_rules()
    turn = int(ruleset_runtime.state(instance)["combat"]["round"])
    zone["settled"] = {ENEMY: turn}
    zone["settled_boundaries"] = {ENEMY: {"enter": "0.0:earlier"}}

    events = _advance(engine, instance)

    assert [event["actor_id"]
            for event in _of(events, "check.resolved", kind="saving_throw")] == [ENEMY]


def test_a_duplicate_settlement_event_does_not_double_book() -> None:
    """The ledger is a map keyed by boundary: a replay leaves exactly one entry.

    Two declarations of the same boundary inside one batch, and the whole batch
    replayed afterwards, must all collapse to the same entry -- the ledger is
    what makes "once per boundary" survive a snapshot, so it cannot depend on
    how many times the event was written.
    """

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    _zone(instance)["settlements"] = _holder_rules()
    combat = ruleset_runtime.state(instance)["combat"]
    version = int(ruleset_runtime.state(instance)["version"])
    event = {
        "type": "dnd2024.zone.settled", "zone_id": next(iter(combat["zones"])),
        "actor_id": ENEMY, "round": int(combat["round"]),
        "settlement_version": 2, "boundary": "holder_turn_start", "turn": "1.0:x",
    }
    batch = {
        "batch_id": "batch_replay", "intent_id": "intent:replay",
        "expected_version": version, "result_version": version + 1,
        "events": [deepcopy(event), deepcopy(event)],
    }

    assert engine.apply_batch(instance, deepcopy(batch))["applied"]
    zone = _zone(instance)
    assert zone["settled"] == {ENEMY: int(combat["round"])}
    assert zone["settled_boundaries"] == {ENEMY: {"holder_turn_start": "1.0:x"}}

    # 同一批次再提交一次：ledger 认出它是重放，状态不动。
    replay = engine.apply_batch(instance, deepcopy(batch))
    assert replay["applied"] is False, replay
    assert _zone(instance)["settled_boundaries"] == {
        ENEMY: {"holder_turn_start": "1.0:x"},
    }


# =========================================================================
# S0-GEO1 review N03: the save's damage branch is the cast path's branch
# =========================================================================

from src.rulesets.dnd2024.spells.metamagic import Plan as MetamagicPlan  # noqa: E402

FIXED_DICE = "7d8"  # 全 4 → 28 点，固定到可以手算


def _evasion_combat() -> tuple:
    """A level-7 monk (Evasion on Dexterity saves) inside a 20-ft sphere."""

    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(runtime, monk_sheet(runtime, level=7), uid="gm")
    start_combat(engine, instance, hp=100)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 45, ENEMY: 40}
    return engine, instance


def _settle_area(
    engine, instance, *, rolls: list[int], half: bool = True,
    dice: str = FIXED_DICE, subject: str = "chosen",
    chosen: tuple = (PLAYER,), plan=None, damage_type: str = "fire",
) -> list[dict]:
    """One instantaneous area, settled through the real settlement engine."""

    combat = ruleset_runtime.state(instance)["combat"]
    area = {
        "shape": "sphere", "size_ft": 20, "origin_mode": "center",
        "direction_deg": None, "save_dc": 15, "caster_id": ENEMY,
        "projection": "theater_1d", "origin": 40, "spell_ref": "spell:fireball",
        "slot_level": 3, "spell_level": 3, "upcast_damage": None,
        "concentration": False,
    }
    settlements = [{
        "at": "on_create", "subject": subject, "save": "dex",
        "effect_items": [{"damage": {
            "dice": dice, "type": damage_type, "half_on_success": half,
            "shared_roll": True,
        }}],
    }]
    return settle_area_on_create(
        engine, instance, combat, area, rng=SequenceRng(list(rolls)),
        settlements=settlements, chosen=list(chosen),
        cast=SettlementCast(intent={}, plan=plan),
    )


def _hp_hit(events: list[dict], target_id: str) -> int:
    return sum(
        int(event["amount"]) for event in events
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
        and event["target_id"] == target_id
    )


def _plain_combat() -> tuple:
    """A creature *without* Evasion, standing in the same 20-ft sphere."""

    engine, instance = _combat()
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 45, ENEMY: 40}
    return engine, instance


def test_a_settled_half_on_success_spell_takes_full_or_half() -> None:
    engine, instance = _plain_combat()

    failed = _settle_area(engine, instance, rolls=[4] * 7 + [1])
    passed = _settle_area(engine, instance, rolls=[4] * 7 + [20])

    assert _hp_hit(failed, PLAYER) == 28
    assert _hp_hit(passed, PLAYER) == 14


def test_evasion_takes_nothing_on_a_success_and_half_on_a_failure() -> None:
    """Evasion rewrites the half-on-success branch, not the other way round.

    The settlement used to read Evasion only inside the "succeeded" branch, so
    an Evasion creature that *failed* took the full 28 instead of 14.
    """

    engine, instance = _evasion_combat()

    passed = _settle_area(engine, instance, rolls=[4] * 7 + [20])
    failed = _settle_area(engine, instance, rolls=[4] * 7 + [1])

    assert _hp_hit(passed, PLAYER) == 0
    assert not _of(passed, "resource.changed", resource="hp")
    assert _hp_hit(failed, PLAYER) == 14


def test_evasion_ignores_an_effect_that_does_not_allow_half_damage() -> None:
    engine, instance = _evasion_combat()

    failed = _settle_area(engine, instance, rolls=[4] * 7 + [1], half=False)
    passed = _settle_area(engine, instance, rolls=[4] * 7 + [20], half=False)

    assert _hp_hit(failed, PLAYER) == 28, "不减半的效果，Evasion 不插手"
    assert _hp_hit(passed, PLAYER) == 0


def test_resistance_is_applied_once_after_the_save_rounds_down() -> None:
    engine, instance = _evasion_combat()
    # 27 点：Evasion 半伤 13（向下取整），抗性 6——不是 7，也不是 13。
    sheet = instance.get_character_sheet("gm")["ruleset_character"]
    sheet.setdefault("conditions", {})["fire_ward"] = {
        "source": "test", "resist_damage_types": ["fire"],
    }

    failed = _settle_area(engine, instance, rolls=[3] * 9 + [1], dice="9d6")
    passed = _settle_area(engine, instance, rolls=[3] * 9 + [20], dice="9d6")

    assert _hp_hit(failed, PLAYER) == 6, "Evasion 半伤 13 → 抗性 6"
    assert _hp_hit(passed, PLAYER) == 0
    hit = _of(failed, "resource.changed", resource="hp")[0]
    assert hit["resisted"] is True and hit["resistance"] == "fire_ward"


def test_careful_spell_protects_only_the_chosen_creature() -> None:
    """A paid Careful Spell is "auto-success, and zero where a success halves".

    It is a decision of *this casting*, so it rides in with the settlement that
    happens during the casting rather than being re-derived from the intent.
    """

    engine, instance = _evasion_combat()
    plan = MetamagicPlan(
        applied=("careful_spell",), cost=1, free_used=0,
        _parameters={"careful_spell": (PLAYER,)},
    )

    events = _settle_area(
        engine, instance, rolls=[4] * 7 + [1], subject="all", plan=plan,
    )

    saves = _of(events, "check.resolved", kind="saving_throw")
    # 哥布林先结算（id 序），玩家是 Careful 选中者：不掷骰、自动成功。
    assert [event["actor_id"] for event in saves] == [ENEMY, PLAYER]
    assert saves[1]["auto_succeeded"] is True
    assert saves[1]["metamagic"] == "careful_spell"
    assert saves[1]["rolls"] == []
    assert _hp_hit(events, PLAYER) == 0
    assert _hp_hit(events, ENEMY) == 28, "没被选中的人照常豁免失败吃满"


def test_careful_spell_is_not_paid_for_by_a_later_settlement() -> None:
    """A settlement that triggers later has no plan: it protects nobody."""

    engine, instance = _evasion_combat()
    events = _settle_area(
        engine, instance, rolls=[4] * 7 + [1], subject="all", plan=None,
    )

    assert _hp_hit(events, PLAYER) == 14, "Evasion 仍在，Careful 不在"


# =========================================================================
# S0-GEO1 review N04: every path that moves a creature settles the same way
# =========================================================================

class _NoDice:
    """An RNG that fails the test if anything asks it for a die."""

    def randint(self, minimum: int, maximum: int) -> int:  # pragma: no cover
        raise AssertionError(f"no dice expected here ({minimum}-{maximum})")


def _decide(engine, instance, decision: dict, *, option: str, rolls=()) -> list[dict]:
    state = ruleset_runtime.state(instance)
    result = engine.resolve_intent(instance, {
        "intent_id": f"decide:{option}", "type": "decision.resolve",
        "submitted_by": "gm", "decision_id": decision["decision_id"],
        "option": option, "expected_version": state["version"],
    }, SequenceRng(list(rolls)))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return result["event_batch"]["events"]


def _provoking_entry() -> tuple:
    """Player 52 → 58 walks into the grease at 55..65 while leaving the goblin.

    Grease is cast on the goblin's cell and then moved, so the area sits where
    the *destination* is while the threat sits next to the start: that is the
    only theatre layout where a single step both enters an area and provokes an
    opportunity attack.
    """

    engine, instance = _grease_combat(grid=False)
    combat = ruleset_runtime.state(instance)["combat"]
    _zone(instance)["origin"] = 60
    combat["positions"] = {PLAYER: 52, ENEMY: 48}
    return engine, instance


def test_declining_the_opportunity_attack_still_settles_the_entry() -> None:
    engine, instance = _provoking_entry()
    decision = next(
        event for event in _move(engine, instance, distance=6)
        if event["type"] == "dnd2024.decision.pending"
    )
    assert decision["kind"] == "opportunity_attack"

    events = _decide(engine, instance, decision, option="decline")

    assert [event["actor_id"]
            for event in _of(events, "dnd2024.position.changed")] == [PLAYER]
    assert [event["actor_id"]
            for event in _of(events, "check.resolved", kind="saving_throw")] == [PLAYER]
    assert [event["target_id"]
            for event in _of(events, "condition.applied", condition="prone")] == [PLAYER]


def test_resolving_the_opportunity_attack_still_settles_the_entry() -> None:
    engine, instance = _provoking_entry()
    decision = next(
        event for event in _move(engine, instance, distance=6)
        if event["type"] == "dnd2024.decision.pending"
    )

    events = _decide(engine, instance, decision, option="resolve", rolls=[15, 4])

    assert _of(events, "dnd2024.reaction.spent", actor_id=ENEMY)
    assert [event["actor_id"]
            for event in _of(events, "check.resolved", kind="saving_throw")] == [PLAYER]
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["positions"][PLAYER] == 58
    assert combat["zones"][next(iter(combat["zones"]))]["settled_boundaries"]


def test_an_opportunity_attack_that_drops_the_mover_settles_nothing() -> None:
    """A move that never happens cannot enter an area.

    The opportunity attack lands before the creature leaves, so a mover taken to
    0 HP stays where it was: no position change, no area settlement, and the
    movement it would have spent is not charged either.
    """

    engine, instance = _provoking_entry()
    # 法术反应用光了：借机攻击的伤害直接落账，不再开"命中反应"窗口——这一条
    # 验的是"位移被打断"，不是反应窗口的顺序。
    ruleset_runtime.state(instance)["combat"]["reactions"][PLAYER] = 0
    sheet = instance.get_character_sheet("gm")["ruleset_character"]
    sheet["resources"]["hp"] = 1
    decision = next(
        event for event in _move(engine, instance, distance=6)
        if event["type"] == "dnd2024.decision.pending"
    )

    events = _decide(engine, instance, decision, option="resolve", rolls=[15, 6])

    assert not _of(events, "dnd2024.position.changed")
    assert not _of(events, "check.resolved", kind="saving_throw")
    assert not _of(events, "dnd2024.zone.settled")
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["positions"][PLAYER] == 52
    assert "settled_boundaries" not in (
        combat["zones"][next(iter(combat["zones"]))]
    )


def test_a_dragged_creature_settles_the_area_it_is_dragged_into() -> None:
    """The dragged creature is the one that moved, so it is the one that saves.

    The grappler walks out of the grappled goblin's reach, so the step opens an
    opportunity-attack window; declining it resumes the *same* move, dragged
    creature included.  That is the point: the drag is settled by the resumed
    move, not by a second rule of its own.
    """

    engine, instance = _grease_combat(grid=False)
    combat = ruleset_runtime.state(instance)["combat"]
    _zone(instance)["origin"] = 60  # 55..65
    combat["positions"] = {PLAYER: 57, ENEMY: 52}
    combat["grapples"] = {ENEMY: {"by": PLAYER, "dc": 12, "round": 1, "turn_index": 0}}

    decision = next(
        event for event in _move(engine, instance, distance=6, drag_target_id=ENEMY)
        if event["type"] == "dnd2024.decision.pending"
    )
    assert decision["kind"] == "opportunity_attack"
    events = _decide(engine, instance, decision, option="decline")

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY], \
        "拖人者自己在圈里（57→63），只有被拖者 52→58 进来了"
    assert [event["target_id"]
            for event in _of(events, "condition.applied", condition="prone")] == [ENEMY]
    assert ruleset_runtime.state(instance)["combat"]["positions"] == {
        PLAYER: 63, ENEMY: 58,
    }


def test_leaving_an_area_settles_nothing() -> None:
    """Only *entering* is a transition the zone acts on."""

    engine, instance = _grease_combat(grid=False)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 40, ENEMY: 52}

    events = _move(engine, instance, distance=6)  # 40 -> 46，从圈内走到圈外

    assert not _of(events, "check.resolved", kind="saving_throw")
    assert not _of(events, "condition.applied", condition="prone")


def test_a_step_across_the_area_without_stopping_settles_nothing() -> None:
    """Declared limit: only the two ends of a step are read, not the path.

    A creature whose move starts and finishes outside an area is not settled
    even when the straight line between the ends crosses it.  Pinning the limit
    keeps it a known edge, not an accidental one.
    """

    engine, instance = _grease_combat(grid=False)
    combat = ruleset_runtime.state(instance)["combat"]
    _zone(instance)["origin"] = 45  # 半径 5：40..50
    combat["positions"] = {PLAYER: 30, ENEMY: 140}  # 圈在两步之间，谁也不挨着

    events = _move(engine, instance, distance=25)  # 30 -> 55，跨过 40..50

    assert not _of(events, "check.resolved", kind="saving_throw")
    assert not _of(events, "dnd2024.zone.settled")
    assert ruleset_runtime.state(instance)["combat"]["positions"][PLAYER] == 55


def test_a_board_step_across_the_cube_without_stopping_settles_nothing() -> None:
    """The same limit on a board: the destination cell is what is checked."""

    engine, instance = _grease_combat(grid=True)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["reactions"][ENEMY] = 0
    combat["spatial_position"][PLAYER] = {"x": 3, "y": 4, "footprint": {"w": 1, "h": 1}}
    _room_to_walk(instance)

    events = _move(engine, instance, target_cell={"x": 7, "y": 4})  # 跨过 4..6

    assert not _of(events, "check.resolved", kind="saving_throw")
    assert not _of(events, "dnd2024.zone.settled")


def test_a_forced_push_settles_the_area_it_pushes_into() -> None:
    """A push is a move: the area does not ask why the creature arrived."""

    engine, instance = _grease_combat(grid=False)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 30, ENEMY: 33}
    # 施放油腻术花掉了这个回合的动作；推进到玩家的下一个回合再行动。
    _advance(engine, instance)
    _advance(engine, instance)

    result = engine.resolve_intent(instance, {
        "intent_id": "shove-into-grease", "type": "attack", "submitted_by": "gm",
        "actor_id": PLAYER, "target_id": ENEMY, "weapon_ref": "unarmed_strike",
        "unarmed_option": "shove", "shove_effect": "push",
        "expected_version": ruleset_runtime.state(instance)["version"],
    }, SequenceRng([15, 1]))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]

    events = result["event_batch"]["events"]
    moved = _of(events, "dnd2024.position.changed", actor_id=ENEMY)
    assert moved and moved[0]["forced"] is True
    assert [event["actor_id"]
            for event in _of(events, "check.resolved", kind="saving_throw")] == [ENEMY]
    assert ruleset_runtime.state(instance)["combat"]["positions"][ENEMY] == 38


def test_on_a_board_stepping_out_of_the_cube_settles_nothing() -> None:
    """The board reads the cell the token lands on, in both directions."""

    engine, instance = _grease_combat(grid=True)
    # 反应已用掉：这一步不再开借机攻击窗口，测的是"离开圈不结算"。
    ruleset_runtime.state(instance)["combat"]["reactions"][ENEMY] = 0
    ruleset_runtime.state(instance)["combat"]["spatial_position"][PLAYER] = {
        "x": 1, "y": 5, "footprint": {"w": 1, "h": 1},
    }
    _room_to_walk(instance)
    _move(engine, instance, target_cell={"x": 4, "y": 5})  # 先走进去
    events = _move(engine, instance, target_cell={"x": 7, "y": 4})  # 再走远

    assert not _of(events, "check.resolved", kind="saving_throw")


def test_a_move_that_enters_nothing_rolls_no_dice() -> None:
    """No settlement, no dice: an untouched RNG is what keeps replays aligned."""

    engine, instance = _grease_combat(grid=False)
    ruleset_runtime.state(instance)["combat"]["positions"] = {PLAYER: 10, ENEMY: 40}

    result = engine.resolve_intent(instance, {
        "intent_id": "walk-nowhere", "type": "move", "submitted_by": "gm",
        "actor_id": PLAYER, "distance": 5,
        "expected_version": ruleset_runtime.state(instance)["version"],
    }, _NoDice())

    assert result["ok"], result
    assert not _of(result["event_batch"]["events"], "check.resolved")


# --- S0-GEO4 步 1：dry-run 预览 ------------------------------------------
#
# 预览要回答"会罩住谁"，而这件事在本仓只有一个答案（`area_intersects_position`）。
# 所以它问同一条链：校验、豁免、结算都真跑，只跳过 `apply_batch`。下面钉三件事——
# 不写盘、同载荷同结果、被拒的意图也不会留下痕迹。

from src.webui.services.ruleset_gameplay import _preview_cast  # noqa: E402


def _preview_intent(version: int, **extra: object) -> dict:
    return {
        "intent_id": "preview-fireball", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": "spell:fireball", "slot_level": 3,
        "target_ids": [], "area_origin": {"x": 5, "y": 5},
        "expected_version": version, **extra,
    }


def test_a_preview_shows_who_is_inside_and_writes_nothing() -> None:
    import asyncio
    from copy import deepcopy

    engine, instance = _combat(grid=True, focus="spell:fireball")
    before = deepcopy(ruleset_runtime.state(instance))

    result = asyncio.run(_preview_cast(
        instance, engine, _preview_intent(int(before["version"])), "gm", True,
    ))

    assert result["ok"] is True and result["preview"] is True
    events = result["result"]["resolved_event_batches"][0]["events"]
    # 20 尺球放在 (5,5)：哥布林就在那儿，玩家在 (1,1) 够不着。
    checked = [event["actor_id"] for event in events
               if event["type"] == "check.resolved" and event.get("kind") == "saving_throw"]
    assert checked == [ENEMY]
    # `applied` 明写 False：同一个 handler 的其它响应靠它区分"这次写成了"。
    assert result["result"]["applied"] is False
    # 一个字节都没写：版本、法术位、HP 全都不变。
    assert result["version"] == int(before["version"])
    assert ruleset_runtime.state(instance) == before


def test_an_attack_check_names_the_defender_not_the_attacker() -> None:
    """`check.resolved{kind: attack}` carries the *attacker* in `actor_id`.

    The defender is `target_id`.  Reading `actor_id` for every check would put a
    gold ring on the caster the moment a spell attack is previewed -- the number
    of the board that is definitely not the one being touched.
    """

    affected = preview_affected({"event_batch": {"events": [
        {"type": "check.resolved", "kind": "attack",
         "actor_id": PLAYER, "target_id": ENEMY},
        # 豁免检定不写 target_id：掷骰的人就是受害者，退回 actor_id。
        {"type": "check.resolved", "kind": "saving_throw", "actor_id": ENEMY},
    ]}})

    assert affected == [ENEMY]


def test_two_previews_of_the_same_cast_agree_to_the_letter() -> None:
    import asyncio
    import json

    engine, instance = _combat(grid=True, focus="spell:fireball")
    version = int(ruleset_runtime.state(instance)["version"])

    first = asyncio.run(_preview_cast(instance, engine, _preview_intent(version), "gm", True))
    second = asyncio.run(_preview_cast(instance, engine, _preview_intent(version), "gm", True))

    # 骰子按载荷定种：同一个法术放在同一处，两次预览必须一模一样，否则覆盖层
    # 看起来像在骗人。
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_the_preview_names_the_same_creatures_as_the_real_cast() -> None:
    """预览与真实施放必须给出同一个集合——这是步 3 的验收，也是预览存在的理由。

    骰面不同没关系（预览的骰子是估的），被罩住的人不能不同：两边走的是同一条
    `area_intersects_position`，这条用例把"同一条链"钉成可执行的事实。
    """
    import asyncio

    origin = {"x": 5.5, "y": 5.5}

    preview_engine, preview_instance = _combat(grid=True, focus=FIREBALL)
    preview = asyncio.run(_preview_cast(
        preview_instance, preview_engine,
        _preview_intent(
            int(ruleset_runtime.state(preview_instance)["version"]), area_origin=origin,
        ),
        "gm", True,
    ))
    assert preview["ok"], preview

    cast_engine, cast_instance = _combat(grid=True, focus=FIREBALL)
    real = _cast(
        cast_engine, cast_instance, rolls=[6] * 8 + [1],
        spell_ref=FIREBALL, slot_level=3, targets=[], area_origin=origin,
    )

    def checked(events: list[dict]) -> list[str]:
        return [event["actor_id"] for event in events
                if event["type"] == "check.resolved"
                and event.get("kind") == "saving_throw"]

    assert checked(preview["result"]["resolved_event_batches"][0]["events"]) == checked(real) == [ENEMY]


class _ProjectingRuntime:
    """最小的运行时代理：只回答"预览有没有按观看者投影"。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, bool]] = []

    def resolve_intent(self, instance, intent, rng) -> dict:
        return {"ok": True, "event_batch": {"events": [
            {"type": "intent.submitted", "actor_id": PLAYER},
            # GM-only：`public_event_batch` 会把它整条摘掉。
            {"type": "dnd2024.decision.pending", "assigned_to": "gm", "kind": "reaction"},
        ]}}

    def project_intent_result(
        self, instance, result, viewer_id: str, viewer_is_gm: bool,
    ) -> dict:
        self.calls.append((viewer_id, viewer_is_gm))
        return {"resolved_event_batches": [{"events": [{"type": "projected"}]}], "affected": [ENEMY]}


def test_the_preview_is_projected_for_the_viewer() -> None:
    """非 GM 拿到的预览是投影后的**名单**，而且只有名单。

    写路径从不把原始批次发给非 GM（`visibility.public_intent_result` 摘掉怪物数据
    块与 GM-only 的决策窗口）；预览若绕过它，就是一个"只看不写"的旁路。
    """
    import asyncio

    _engine, instance = _combat(grid=True, focus=FIREBALL)
    runtime = _ProjectingRuntime()

    result = asyncio.run(_preview_cast(instance, runtime, _preview_intent(1), "alice", False))

    assert result["ok"] is True
    assert runtime.calls == [("alice", False)]
    assert result["result"] == {"affected": [ENEMY], "applied": False}


def _runtime_combat(*, focus: str = FIREBALL):
    """A grid combat bound to a real `Dnd2024Runtime`.

    回显名单由 `project_intent_result` 加上，而它只挂在 runtime 上（写路径经 webui
    调它）。传 engine 进去等于关掉投影，所以这几条用例要自己建一个 runtime。
    """

    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(runtime, _sheet(runtime, focus=focus), uid="gm")
    start_combat(engine, instance, hp=100)
    _turn_to_grid(engine, instance)
    return runtime, engine, instance


def test_the_preview_names_who_it_would_touch() -> None:
    """预览回显的名单就是前端要画环的那份，且与真实施放点到名的人一致。

    这是步 3 的验收落在**前端实际读的字段**上：前端只读 `result.affected`，不认
    事件类型。名单与真实批次用同一个 `preview_affected` 算，所以"两处各算一份"
    这种漂移在这里就会红。
    """
    import asyncio

    from src.rulesets.dnd2024.combat.view import preview_affected

    origin = {"x": 5.5, "y": 5.5}
    runtime, _engine, instance = _runtime_combat()

    preview = asyncio.run(_preview_cast(
        instance, runtime,
        _preview_intent(int(ruleset_runtime.state(instance)["version"]), area_origin=origin),
        "gm", True,
    ))

    assert preview["ok"], preview
    assert preview["result"]["affected"] == [ENEMY]

    cast_engine, cast_instance = _combat(grid=True, focus=FIREBALL)
    real = _cast(
        cast_engine, cast_instance, rolls=[6] * 8 + [1],
        spell_ref=FIREBALL, slot_level=3, targets=[], area_origin=origin,
    )
    assert preview_affected({"event_batch": {"events": real}}) == preview["result"]["affected"]


def test_a_player_preview_carries_the_list_and_nothing_else() -> None:
    """玩家预览拿到的是名单，不是批次。

    豁免事件里带着每只怪的豁免加值与法术 DC。属性表是 GM 专属的（`visibility`）；
    真实施放后看到它们是花了法术位的，预览却免费、可重复——批次一出服务端，
    就成了一条零成本的侦察通道。前端本来就只读 `result.affected`。
    """
    import asyncio
    import json

    runtime, _engine, instance = _runtime_combat()
    intent = _preview_intent(
        int(ruleset_runtime.state(instance)["version"]), area_origin={"x": 5.5, "y": 5.5},
    )

    as_player = asyncio.run(_preview_cast(instance, runtime, intent, "alice", False))

    assert as_player["ok"] is True, as_player
    assert as_player["result"] == {"affected": [ENEMY], "applied": False}
    assert "modifier" not in json.dumps(as_player)

    # GM 本来就能看到属性表，批次照旧给。
    as_gm = asyncio.run(_preview_cast(instance, runtime, intent, "gm", True))
    assert as_gm["result"]["resolved_event_batches"][0]["events"]


def test_only_a_preview_carries_the_affected_list() -> None:
    """写路径的响应不带"预测名单"。

    施放之后状态本身已经可读，多一份"会罩住谁"只会变成第二个事实来源；名单只在
    预览上有意义，所以它由 `preview` 标记触发。
    """

    runtime, engine, instance = _runtime_combat()
    events = _cast(engine, instance, rolls=[6] * 8 + [1], spell_ref=FIREBALL, slot_level=3, targets=[])

    projected = runtime.project_intent_result(
        instance, {"event_batch": {"events": events}}, "gm", True,
    )

    assert "affected" not in projected


def test_a_zone_that_settles_later_names_nobody_at_cast_time() -> None:
    """毒云施放时只落一个区域，名单是空的——它在持有者回合开始才结算。

    名单读的是这一批事件。把"区域里的人"提前算进来，等于承诺一次还没发生的
    豁免，而这恰好是预览最不该做的事。
    """
    import asyncio

    runtime, _engine, instance = _runtime_combat(focus="spell:stinking_cloud")

    preview = asyncio.run(_preview_cast(
        instance, runtime,
        {
            **_preview_intent(int(ruleset_runtime.state(instance)["version"])),
            "spell_ref": "spell:stinking_cloud", "target_ids": [ENEMY],
        },
        "gm", True,
    ))

    assert preview["ok"], preview
    assert preview["result"]["affected"] == []
    assert [event["type"] for event in preview["result"]["resolved_event_batches"][0]["events"]][-1] == "dnd2024.zone.created"


def test_a_refused_preview_leaves_no_trace() -> None:
    import asyncio
    from copy import deepcopy

    engine, instance = _combat(grid=True, focus="spell:fireball")
    before = deepcopy(ruleset_runtime.state(instance))
    bad = _preview_intent(int(before["version"]), area_origin={"x": 40, "y": 3})

    result = asyncio.run(_preview_cast(instance, engine, bad, "gm", True))

    assert result["ok"] is False and result["preview"] is True
    assert "board" in str(result["error"]).lower()
    assert ruleset_runtime.state(instance) == before


# --- S0-GEO4 步 2：面板要靠投影知道"这个区域还得点名吗" ----------------------
#
# 火球与睡眠术都是"球"，区别只在结算规则写了 `subject: all` 还是 `chosen`。
# 前端凭形状分不出来，也不能靠法术名硬编码——所以这件事必须由服务端说。

def _spell_rows(engine, instance) -> dict[str, dict]:
    action = next(
        row for row in engine.available_intents(instance, "gm")
        if row["type"] == "cast_spell"
    )
    return {row["spell_ref"]: row for row in action["spells"]}


def test_the_projection_names_which_area_still_needs_chosen_targets() -> None:
    engine, instance = _combat(grid=True, focus="spell:fireball")
    fireball = _spell_rows(engine, instance)["spell:fireball"]
    assert fireball["shape"] == "sphere" and fireball["size_ft"] == 20
    # 火球罩住谁由几何决定（`subject: all`）：面板不该逼玩家点一个生物。
    assert fireball["chosen_subject"] is False

    engine, instance = _combat(grid=True, focus="spell:sleep")
    sleep = _spell_rows(engine, instance)["spell:sleep"]
    # 睡眠术同样有形状，但只影响"你点名的人"（`subject: chosen`）。
    assert sleep["shape"] == "sphere" and sleep["size_ft"] == 5
    assert sleep["chosen_subject"] is True

    # G4-4：没有落点时区域以谁为原点，也是服务端的事。球与立方都可能是
    # `center`，区别在源点——前端凭形状推不出来，卡片上说错就是"说落 A、落 B"。
    assert fireball["area_anchor"] == "target"
    assert sleep["area_anchor"] == "target"
    engine, instance = _combat(grid=True, focus="spell:thunderwave")
    # 贴面立方（"originating from you"）以施法者为源，就算传了目标也不该挪。
    assert _spell_rows(engine, instance)["spell:thunderwave"]["area_anchor"] == "self"


def test_a_fireball_dropped_on_a_point_needs_no_target_at_all() -> None:
    """面板选落点后发出来的载荷：`area_origin` + **没有** `target_id`。

    这是 S0-GEO4 步 2 与引擎之间的契约。以前火球必须点一只怪（拿它所在格当
    锚点），所以"放在两个敌人正中"做不到；现在落点自己就是锚点，目标列表留空。
    """

    engine, instance = _combat(grid=True, focus=FIREBALL)
    events = _cast(
        engine, instance, rolls=[6] * 8 + [1],
        spell_ref=FIREBALL, slot_level=3, targets=[],
        area_origin={"x": 5.5, "y": 5.5},
    )

    # 哥布林在 (5,5)、球心在格心：它在圈里，玩家在 (1,1) 不在。
    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY]
    # 落点落在格心而不是格交点：几何接受任意浮点，不做吸附。
    assert _of(events, "zone.created") == []


def _touched(events: list[dict]) -> list[tuple[str, str, object]]:
    """这次施放"够到了谁、多少"——只看结算里点名与改血的那两件事。"""

    return [
        (event["type"], str(event.get("actor_id") or event.get("target_id")), event.get("amount"))
        for event in events
        if event["type"] in {"check.resolved", "resource.changed"}
    ]


def test_a_cast_without_a_point_anchors_on_the_creature_it_names() -> None:
    """G4-4：没有落点时的回落仍在——球落在被点名那只怪身上，不是施法者脚下。

    这条能区分两种实现：若锚在施法者，(5,5) 的哥布林在 20 尺球外，一次豁免都
    不会掷；只有"锚在 `picked[0]`"才会掷在它身上。现网客户端就是"点一只怪施
    火球"，这条回落是它们不用同时升级的原因。
    """

    engine, instance = _combat(grid=True, focus=FIREBALL)
    events = _cast(
        engine, instance, rolls=[6] * 8 + [1],
        spell_ref=FIREBALL, slot_level=3, targets=[ENEMY],
    )

    checks = _of(events, "check.resolved", kind="saving_throw")
    assert [event["actor_id"] for event in checks] == [ENEMY]


def test_the_fallback_hits_exactly_what_a_point_on_that_cell_hits() -> None:
    """回落与落点是**同一条几何**：球心放在被点中那格的格心，结果逐条相同。

    这是 G4-4 的验收。两条路各自算一套几何时，差别会藏在"格心 `.5` 还是格交
    点 `.0`"这种地方——那正是半格之差能多罩一个人或少罩一个人的地方。
    """

    engine, instance = _combat(grid=True, focus=FIREBALL)
    fallback = _cast(
        engine, instance, rolls=[6] * 8 + [1],
        spell_ref=FIREBALL, slot_level=3, targets=[ENEMY],
    )

    engine, instance = _combat(grid=True, focus=FIREBALL)
    placed = _cast(
        engine, instance, rolls=[6] * 8 + [1],
        spell_ref=FIREBALL, slot_level=3, targets=[],
        area_origin={"x": 5.5, "y": 5.5},
    )

    assert _touched(fallback) == _touched(placed)
    assert _touched(fallback), "两边都空的话，这条用例什么也没证明"


# --- cones and lines that turn (S0-GEO5) -----------------------------------
#
# 装运数据里还没有锥与线，所以这三条把 focus 法术的声明换成锥/线来测。装载能力
# 本身由 `test_dnd2024_area_declarations.py` 盯着；这里要证明的是"声明之后，
# 写路径真的按方向结算"——一个装得进、结算不了的形状比装不进更糟。


def _as_turning(engine, **over: object) -> None:
    """把这个局里的 focus 法术换成一条会转的区域（锥或线）。"""

    effect = {
        "mode": "area",
        "shape": "cone",
        "size_ft": 30,
        "range": 30,
        "settlements": [{
            "at": "on_create", "subject": "others", "save": "dex",
            "effect_items": [{
                "damage": {"dice": "2d6", "type": "fire", "half_on_success": True},
            }],
        }],
    }
    effect.update(over)
    engine.catalog.spell_effects[FOCUS.removeprefix("spell:")] = effect


def test_a_cone_without_an_angle_is_refused_before_the_slot_is_spent() -> None:
    """棋盘上不知道朝哪边，就没有一格被覆盖——在扣槽之前说清缺什么。"""

    engine, instance = _combat(grid=True)
    _as_turning(engine)
    before = ruleset_runtime.state(instance)

    result = engine.resolve_intent(instance, {
        "intent_id": "cone-no-angle", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": FOCUS, "slot_level": 3, "target_ids": [],
        "expected_version": before["version"],
    }, SequenceRng([]))

    assert result["ok"] is False, result
    assert "direction_deg" in result["error"], result["error"]
    # 拒绝发生在预算与槽位之前：版本没动，法术位还在。
    assert ruleset_runtime.state(instance)["version"] == before["version"]
    assert not ruleset_runtime.state(instance)["combat"].get("zones")


def test_a_cone_reaches_along_its_axis_and_not_behind_it() -> None:
    """同一条锥、同一个施法者，只有角度不同：45° 够到哥布林，225° 什么都够不到。"""

    engine, instance = _combat(grid=True)
    _as_turning(engine)
    towards = _cast(
        engine, instance, rolls=[6, 6], spell_ref=FOCUS, slot_level=3,
        targets=[], direction_deg=45,
    )

    engine, instance = _combat(grid=True)
    _as_turning(engine)
    away = _cast(
        engine, instance, rolls=[6, 6], spell_ref=FOCUS, slot_level=3,
        targets=[], direction_deg=225,
    )

    assert _touched(towards), "锥指向哥布林时应该有人被结算"
    assert all(actor == ENEMY for _type, actor, _amount in _touched(towards))
    assert _touched(away) == []


def test_a_line_is_a_strip_not_a_cone() -> None:
    """30×5 的线沿对角够到哥布林；转向 90° 后它从旁边擦过去。"""

    line = {"shape": "line", "size_ft": None, "length_ft": 30, "width_ft": 5}
    engine, instance = _combat(grid=True)
    _as_turning(engine, **line)
    along = _cast(
        engine, instance, rolls=[6, 6], spell_ref=FOCUS, slot_level=3,
        targets=[], direction_deg=45,
    )

    engine, instance = _combat(grid=True)
    _as_turning(engine, **line)
    across = _cast(
        engine, instance, rolls=[6, 6], spell_ref=FOCUS, slot_level=3,
        targets=[], direction_deg=135,
    )

    assert all(actor == ENEMY for _type, actor, _amount in _touched(along))
    assert _touched(along)
    assert _touched(across) == []


def test_the_angle_alone_derives_an_apex_on_the_caster() -> None:
    """锥只给角度时：顶点由方向推导，落在施法者 footprint 的边界上。

    S0-GEO6 之前这里是「顶点恒等于格心」，所以任何一个角度都不移动源点。现在
    顶点本身就是自由度，但**只给角度**时它仍由几何推导，不是任意点：必须是
    施法者 footprint 的边中点或角，而且张不开到自己格子里。
    """

    from src.rulesets.dnd2024.combat.area_settlement import area_from_intent

    engine, instance = _combat(grid=True, focus=FOCUS)
    _as_turning(engine)
    combat = ruleset_runtime.state(instance)["combat"]

    area = area_from_intent(
        engine, combat,
        {"shape": "cone", "size_ft": 30, "settlements": []},
        {"direction_deg": 45}, PLAYER, [ENEMY],
    )

    position = spatial.position_of(combat, PLAYER)
    point = (area["origin_point"]["x"], area["origin_point"]["y"])
    assert point in apex.footprint_apexes(position)
    assert apex.turn_is_clear(
        {"shape": "cone", "size_ft": 30}, position, point, 45.0,
    )
    # 也不再是格心：正东的锥从格心出发必然扫到自己那格。
    assert point != (spatial.zone_origin_point(combat, PLAYER)["x"],
                     spatial.zone_origin_point(combat, PLAYER)["y"])
