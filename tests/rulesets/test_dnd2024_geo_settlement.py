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
from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.combat.area_settlement import cast_area_events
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


def test_a_shape_without_rotation_support_is_refused() -> None:
    bad = _area(
        [{"at": "holder_turn_start", "subject": "all", "save": "dex",
          "effect_items": [{"condition": {"code": "prone"}}]}],
        shape="cone", size_ft=15,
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
    zone["settlements"] = [{
        "at": "holder_turn_start", "subject": "all", "save": "con",
        "effect_items": [{"damage": {"dice": "2d6", "type": "poison"}}],
    }]

    events = _advance(engine, instance, rolls=[
        # 每个结算对象"先豁免、再掷自己的伤害"：两人都失败，但骰子不同。
        1, 2, 3,
        1, 5, 5,
    ])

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
    """端到端：合成一条锥，落在盘上时原点是施法者的格心。"""

    from src.rulesets.dnd2024.combat.area_settlement import area_from_intent

    engine, instance = _combat(grid=True, focus="spell:grease")
    combat = ruleset_runtime.state(instance)["combat"]

    area = area_from_intent(
        engine, combat,
        {"shape": "cone", "size_ft": 15, "direction_deg": 0, "settlements": []},
        {}, PLAYER, [ENEMY],
    )

    assert area["origin_point"] == spatial.zone_origin_point(combat, PLAYER)
    assert area["origin_point"] != spatial.zone_origin_point(combat, ENEMY)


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
