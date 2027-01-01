"""营地承载一次长休：几何归旅程，恢复归休息引擎。

2024 的「一天」是 8 小时行军 + 16 小时营地，而营地里必然包含那次 8 小时长休
——所以旅程不需要玩家逐营地点「我要长休」。这个模块守五件事：

1. **营地走完 = 长休完成**（后半段口径）。停在营地中间一律不恢复。
2. **每个走完的营地各结算一次，不合并**：力竭 `max(0, -1)` 不幂等。
3. **筛营地用纯旅程分钟**（`halt.walked_minutes`），不是回执的 `minutes`
   ——后者含路上事件耽误的时间，会把停点推后、多算营地。
4. **倒下的队友在长休开始前就醒了**（stable 的 1d4 ≤ 240 < 营地前半段 480），
   所以这次长休对他有效；结算必须发生在时钟推进之后。
5. **一人失败不影响其他人**：死亡、未苏醒、脏卡各自进 `skipped`，不中断旅程。

前四条一半是纯函数（`plan_camp_rests`），一半要走完整条旅行链路，所以文件里
两种用例都有：几何用纯函数钉边界，接线用 `commit_travel` 端到端钉一次。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from src.engine.travel_graph import parse_network
from src.engine.world_legality import actor_location_fact_key
from src.engine.world_state import apply_world_ops, clock_to_minutes, world_clock
from src.rulesets.dnd2024.resting.character_time import settle_character_time
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine, RestError
from src.rulesets.dnd2024.resting.journey_camps import (
    camp_windows,
    plan_camp_rests,
    plan_leg_camps,
    until_walked_minutes,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.engine.modules import ruleset_runtime
from src.webui.services import ruleset_travel

from tests.rulesets.test_dnd2024_combat import _character, _instance

RUNTIME = Dnd2024Runtime()
UID = "gm"


class _Quiet:
    """整条路都不触发遭遇：营地用例要的是几何，不是路上的意外。"""

    def random(self) -> float:
        return 1.0

    def randint(self, minimum: int, maximum: int) -> int:
        return 100  # empty_road


def _road(miles: int, *, legs: int = 2) -> Any:
    """一条总长 ``miles`` 的路，拆成 ``legs`` 段 20 min/mile 的 road。"""

    names = ["a", "b", "c", "d"][: legs + 1]
    each = miles / legs
    return parse_network(
        names,
        [
            {"from_ref": names[i], "to_ref": names[i + 1], "miles": each, "surface": "road"}
            for i in range(legs)
        ],
    )


def _rig(*, hp: int | None = None, exhaustion: int = 0) -> tuple[Any, Any]:
    """一张真卡（走真实的 `complete_rest`）站在 ``a`` 点。"""

    engine, instance = _instance()
    apply_world_ops(instance, [
        {"op": "set_fact", "key": actor_location_fact_key(UID), "value": "a"},
    ])
    canonical = instance.get_character_sheet(UID)["ruleset_character"]
    if hp is not None:
        canonical["resources"]["hp"] = hp
    if exhaustion:
        canonical["conditions"] = {"exhaustion": exhaustion}
    return engine, instance


def _intent(destination: str = "c") -> dict[str, Any]:
    return {
        "intent_id": "travel-1",
        "type": "exploration.travel",
        "submitted_by": UID,
        "actor_id": f"player:{UID}",
        "expected_version": 0,
        "destination": destination,
    }


def _walk(instance: Any, miles: int, *, legs: int = 2, **options: Any) -> dict[str, Any]:
    destination = ["a", "b", "c", "d"][legs]
    return ruleset_travel.commit_travel(
        instance, RUNTIME, _intent(destination), _Quiet(),
        {"network": _road(miles, legs=legs), "markers": {}},
        plan_camp_rests=plan_leg_camps,
        **options,
    )


def _sheet(instance: Any) -> dict[str, Any]:
    return instance.get_character_sheet(UID)["ruleset_character"]


def _max_hp(instance: Any) -> int:
    return int(_sheet(instance)["resources"]["max_hp"])


# ----------------------------------------------------------------------
# 几何：谁走完了、什么时候算完成
# ----------------------------------------------------------------------


def test_a_short_walk_has_no_camp_at_all() -> None:
    """15 英里 = 300 分钟行军，还没走满一个行军日，地图上就不插营地。"""

    engine, instance = _rig(hp=5)
    hp_before = _sheet(instance)["resources"]["hp"]

    result = _walk(instance, 15)

    assert result["ok"], result
    assert result["journey"]["camps"] == {"windows": [], "settled": [], "skipped": []}
    # 「零恢复」比「整张卡不变」更准确：旅行本来就会把投影字段贴上去，
    # 该不动的是血量与操作日志。
    assert _sheet(instance)["resources"]["hp"] == hp_before
    assert "ruleset_operation_log" not in instance.get_character_sheet(UID)


def test_forty_miles_settles_exactly_one_long_rest() -> None:
    """800 分钟行军 → 营地 (480,1440) → 旅程 1760 分钟 → 一次长休。"""

    engine, instance = _rig(hp=5)

    result = _walk(instance, 40)

    assert result["ok"], result
    camps = result["journey"]["camps"]
    assert camps["windows"] == [
        {"index": 0, "start": 480, "end": 1440, "completed": True},
    ]
    assert camps["settled"] == [{"uid": UID, "camp": 0}]
    assert camps["skipped"] == []
    # 一次长休就是回满，不是 +N。
    assert int(_sheet(instance)["resources"]["hp"]) == _max_hp(instance)


def test_six_days_of_road_settle_every_camp_separately() -> None:
    """5 个营地不能合并：力竭 `max(0, -1)` 不幂等，合并会少减 4 级。"""

    engine, instance = _rig(exhaustion=3)

    result = _walk(instance, 144, legs=3)

    assert result["ok"], result
    camps = result["journey"]["camps"]
    assert [window["end"] for window in camps["windows"]] == [
        1440, 2880, 4320, 5760, 7200,
    ]
    assert [row["camp"] for row in camps["settled"]] == [0, 1, 2, 3, 4]
    # 3 → 2 → 1 → 0 → 0 → 0：5 次各减一级，合并成一次只会剩 2。
    assert _sheet(instance).get("conditions", {}).get("exhaustion") == 0


def test_camp_long_rest_registers_overflow_transfer_for_held_inspiration() -> None:
    """营地承载的长休与休息服务共用溢出转赠后续，不能只挂在 WebUI 入口。"""

    engine, instance = _rig(hp=5)
    ally = _character(Dnd2024Runtime(), "curious_arcanist", "Bryn")
    instance.players["ally"] = {"character_name": "Bryn", "character_sheet": ally}
    _sheet(instance)["heroic_inspiration"] = {
        "granted": True, "source": "species:human:resourceful",
    }

    result = _walk(instance, 40)

    assert result["ok"], result
    pending = [
        decision
        for decision in (
            (ruleset_runtime.state(instance) or {}).get("combat") or {}
        ).get("pending_decisions", [])
        if decision.get("kind") == "heroic_inspiration_transfer"
    ]
    assert len(pending) == 1
    assert pending[0]["owner_id"] == UID
    assert pending[0]["eligible_target_ids"] == ["ally"]


def test_stopping_inside_a_camp_does_not_settle_it() -> None:
    """900 分钟停在营地中间：长休 = [960,1440)，没走完就是没睡完。"""

    windows = camp_windows(((480, 1440),), 900)
    assert windows == [{"index": 0, "start": 480, "end": 1440, "completed": False}]


def test_the_camp_end_is_the_boundary_and_one_minute_short_is_not() -> None:
    assert camp_windows(((480, 1440),), 1439)[0]["completed"] is False
    assert camp_windows(((480, 1440),), 1440)[0]["completed"] is True
    assert camp_windows(((480, 1440),), 1760)[0]["completed"] is True


def test_stopping_before_the_camp_settles_nothing() -> None:
    assert camp_windows(((480, 1440),), 479)[0]["completed"] is False


def test_the_stop_minute_is_the_walked_half_not_the_clock_half() -> None:
    """路上事件花了 120 分钟时，回执的 ``minutes`` 会把它算进去，筛营地不能。

    停点 900（走到 900、耽误 120、时钟 1020）在营地里，所以不恢复；若误用
    ``minutes``（1020 也仍在营地内，这条用例因此换成 1440 的边）就会多算。
    这里直接比两个基准的取值：``until_walked_minutes`` 必须给 900。
    """

    leg = {
        "minutes": 1020,
        "halt": {"at": 1020, "walked_minutes": 900, "remaining_minutes": 740},
        "camps": [[480, 1440]],
    }
    assert until_walked_minutes(leg) == 900
    assert plan_camp_rests(
        RUNTIME, {UID: {"ruleset_character": {}}}, leg["camps"], 900,
        operation_prefix="t",
    )["settled"] == []


def test_an_old_leg_without_the_new_field_falls_back_to_its_minutes() -> None:
    """旧事件的 halt 没有 ``walked_minutes``：退化成 halt 的 ``at``，不多算营地。"""

    assert until_walked_minutes({"minutes": 300}) == 300
    assert until_walked_minutes({
        "minutes": 300, "halt": {"at": 300, "remaining_minutes": 0},
    }) == 300


# ----------------------------------------------------------------------
# 接线：一次真正的旅程
# ----------------------------------------------------------------------


def test_a_downed_ally_wakes_on_the_road_and_then_keeps_the_rest() -> None:
    """倒下的队友在营地之前就醒了，所以这次长休对他有效。

    这是把「1d4 小时」和「营地承载长休」缝在一起的那条用例：醒来必须发生在
    时钟推进里（`advance_game_time` 的跟随钩子），营地恢复必须发生在推进之后。
    顺序反了就会把他在结算时点判成 HP 0，跳过整次长休。
    """

    engine, instance = _rig(hp=0)
    canonical = _sheet(instance)
    canonical["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "stable": {"duration": "until_healed", "wakes_at": 120, "wake_roll": 2},
    }

    def follow(target: Any) -> None:
        settle_character_time(
            target, clock_to_minutes(world_clock(getattr(target, "world_state", None))),
        )

    result = _walk(instance, 40, advance_adventure_world=follow)

    assert result["ok"], result
    assert result["journey"]["camps"]["settled"] == [{"uid": UID, "camp": 0}]
    assert int(_sheet(instance)["resources"]["hp"]) == _max_hp(instance)
    assert "stable" not in _sheet(instance)["conditions"]


def test_the_landing_is_followed_by_one_more_gate_sync() -> None:
    """落地位置与已知道路写在时钟推进之后：末尾必须再同步一次 gate。"""

    engine, instance = _rig(hp=5)
    key = actor_location_fact_key(UID)
    seen: list[object] = []

    def follow(target: Any) -> None:
        facts = getattr(target, "world_state", {}).get("facts") or {}
        seen.append((facts.get(key) or {}).get("value"))
        return None

    result = _walk(instance, 40, advance_adventure_world=follow)

    assert result["ok"], result
    landed = ((instance.world_state.get("facts") or {}).get(key) or {}).get("value")
    assert landed and landed != "a"
    # 中途的时钟推进只看到旧位置；最后一次重估是写入落地事实之后的新位置。
    assert seen[0] == "a"
    assert seen[-1] == landed


def test_a_failing_landing_sync_rolls_the_walk_back() -> None:
    from src.engine.modules import adventure_runtime_state

    engine, instance = _rig(hp=5)
    before_world = deepcopy(instance.world_state)
    before_progress = {"active_nodes": ["gate"], "completed_nodes": []}
    adventure_runtime_state.replace_progress(instance, deepcopy(before_progress))
    key = actor_location_fact_key(UID)

    def follow(target: Any) -> None:
        facts = getattr(target, "world_state", {}).get("facts") or {}
        if ((facts.get(key) or {}).get("value")) != "a":
            adventure_runtime_state.progress(target)["active_nodes"].append("vault")
            raise RuntimeError("gate sync failed")

    with pytest.raises(RuntimeError, match="gate sync failed"):
        _walk(instance, 40, advance_adventure_world=follow)

    assert instance.world_state == before_world
    assert adventure_runtime_state.progress(instance) == before_progress


def test_a_dead_member_is_skipped_and_never_healed() -> None:
    engine, instance = _rig(hp=0)
    canonical = _sheet(instance)
    canonical["conditions"] = {"dead": True}
    before = deepcopy(canonical)

    plan = plan_camp_rests(
        RUNTIME, {UID: {**instance.get_character_sheet(UID)}},
        ((480, 1440),), 1760, operation_prefix="travel-camp:t1",
    )

    assert plan["skipped"] == [{"uid": UID, "camp": 0, "reason": "dead"}]
    assert plan["settled"] == []
    assert deepcopy(canonical) == before


def test_a_stable_whose_hour_falls_after_the_camp_is_still_skipped() -> None:
    """反向钉住「跳过条件看结算时点」：这一分钟还没醒，就受益不了这次长休。"""

    engine, instance = _rig(hp=0)
    _sheet(instance)["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "stable": {"duration": "until_healed", "wakes_at": 5000, "wake_roll": 4},
    }

    plan = plan_camp_rests(
        RUNTIME, {UID: instance.get_character_sheet(UID)},
        ((480, 1440),), 1760, operation_prefix="travel-camp:t1",
    )

    assert plan["settled"] == []
    assert plan["skipped"][0]["reason"] == "hp"
    assert "requires at least" in plan["skipped"][0]["error"]


def test_the_hp_floor_comes_from_the_rule_data_not_a_constant() -> None:
    """`minimum_hp` 一直是内容字段，引擎却写死 1；接线后内容能改这条规则。"""

    engine = Dnd2024RestEngine(RUNTIME.load_bundle("en"))
    engine.rules = deepcopy(engine.rules)
    downed = {"resources": {"hp": 0}}

    with pytest.raises(RestError, match="requires at least 1 HP"):
        engine._require_conscious(downed, "long_rest")

    engine.rules["long_rest"]["minimum_hp"] = 0
    engine._require_conscious(downed, "long_rest")


class _NoRest:
    """一个没有长休入口的 ruleset：不该被塞进一套营地恢复。"""

    runtime_id = "core:no_rest"


def test_a_ruleset_without_a_rest_entry_settles_no_camps() -> None:
    plan = plan_camp_rests(
        _NoRest(), {UID: {"ruleset_character": {}}},
        ((480, 1440),), 1760, operation_prefix="travel-camp:t1",
    )

    assert plan["camps"] == [{"index": 0, "start": 480, "end": 1440, "completed": True}]
    assert plan["settled"] == [] and plan["sheets"] == {}


def test_a_character_without_a_canonical_sheet_is_skipped() -> None:
    plan = plan_camp_rests(
        RUNTIME, {UID: {"character_name": "no card"}},
        ((480, 1440),), 1760, operation_prefix="travel-camp:t1",
    )

    assert plan["skipped"] == [{"uid": UID, "camp": 0, "reason": "unbound"}]
    assert plan["sheets"] == {}


def test_replaying_the_same_journey_does_not_rest_again() -> None:
    """重放返回原回执、不碰 sheet：一次旅程只买一次长休。"""

    engine, instance = _rig(hp=5)
    _walk(instance, 40)
    sheet = deepcopy(instance.get_character_sheet(UID))

    again = _walk(instance, 40)

    assert again.get("replayed") is True
    assert instance.get_character_sheet(UID) == sheet


def test_the_rest_lands_once_in_the_operation_log() -> None:
    engine, instance = _rig(hp=5)

    _walk(instance, 40)

    sheet = instance.get_character_sheet(UID)
    log = [
        entry for entry in sheet["ruleset_operation_log"]
        if entry.get("kind") == "journey_rest"
    ]
    assert [entry["operation_id"] for entry in log] == ["travel-camp:travel-1:0"]
    assert log[0]["rest"] == "long" and log[0]["camp"] == 0
