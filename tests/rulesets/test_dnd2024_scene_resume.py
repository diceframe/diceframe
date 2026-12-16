"""S10 片 ②：显式续走（``travel.resume``）与停点场景耗时的唯一结算。

守四件事：

1. **普通 ``exploration.travel`` 在停点存在时被拒**（``journey_halted``），
   唯一出口是 GM 的 ``travel.resume``；``travel_options`` / ``request_live`` /
   ``decide_travel`` 同码。
2. **一次续走只收一次时间**：先结算停点场景的 ``scene_minutes``，再走剩余
   的路；同一 ``intent_id`` 重放不双扣，同 seed 同状态重放出同一事件。
3. **默认目的地与改道**：默认目的地必须与 ``remaining_minutes`` 一致，否则
   ``halt_stale``；改道按新路收费，只有与 ``halt.edge`` 同首边才扣已走里程；
   ``transport`` / ``pace`` 由停点决定，客户端改不动。
4. **关场景留痕**：``dnd2024.travel.resumed`` 置 closed、``scene_minutes`` 归零、
   清对应 pending ``encounter_request``；没有自动路径会顺手关掉场景。
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.travel_graph import parse_network
from src.engine.world_state import clock_to_minutes, world_clock
from src.rulesets.dnd2024.exploration.travel_options import travel_options as pure_travel_options
from src.rulesets.dnd2024.resting.journey_camps import plan_leg_camps
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError
from src.webui.services import ruleset_gameplay, ruleset_travel

from tests.rulesets.test_dnd2024_journey_travel import (
    RUNTIME as TRAVEL_RUNTIME,
    _Road,
    _instance as _travel_instance,
    _intent as _travel_intent,
    _map,
)
from tests.rulesets.test_dnd2024_travel_camp_rest import (
    _max_hp,
    _rig,
    _road,
    _sheet,
)
from tests.rulesets.test_dnd2024_travel_halt import (
    _Quiet,
    _Scripted,
    _line,
    _walk,
)
from tests.rulesets.test_dnd2024_travel_request import _HARBOR, _MapDeps

RUNTIME = Dnd2024Runtime()


def _resume_intent(**extra):
    intent = {
        "intent_id": "travel-resume-1",
        "type": "travel.resume",
        "submitted_by": "gm",
        "actor_id": "player:u1",
    }
    intent.update(extra)
    return intent


def _resume(instance, rng=None, travel=None, **extra):
    return ruleset_travel.commit_resume(
        instance, TRAVEL_RUNTIME, _resume_intent(**extra), rng or _Quiet(),
        travel or {"network": _line(), "markers": {}},
    )


def _halted_line(instance):
    result = _walk(instance, "mill", _Scripted([0.0, 0.5]))
    assert result["ok"], result
    halt = result["journey"]["halt"]
    assert halt["at"] == 150 and halt["remaining_minutes"] == 150
    return result


def _state_halt(instance):
    return ruleset_runtime.state(instance)["journey"]["halt"]


def _ledger_events(instance, event_type):
    return [
        event
        for batch in ruleset_runtime.event_ledger(instance)
        for event in batch.get("events") or []
        if event.get("type") == event_type
    ]


# ----------------------------------------------------------------------
# N1：停点存在时普通 travel 全链路被拒
# ----------------------------------------------------------------------


def test_ordinary_travel_is_refused_while_a_halt_stands() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)

    refused = ruleset_travel.commit_travel(
        instance, TRAVEL_RUNTIME,
        _travel_intent("mill", intent_id="travel-2", expected_version=1),
        _Quiet(), {"network": _line(), "markers": {}},
    )

    assert refused["ok"] is False
    assert refused["code"] == "journey_halted"
    assert refused["error_code"] == "journey_halted"
    # 被拒不留下痕迹：时钟、位置、场景都还在停点。
    assert ruleset_runtime.state(instance)["version"] == 1
    assert _state_halt(instance)["scene"]["status"] == "open"


def test_the_travel_readers_answer_with_the_same_code() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)
    travel = {"network": _line(), "markers": {}}

    options = ruleset_travel.travel_options(instance, "u1", TRAVEL_RUNTIME, travel)
    assert options["ok"] is False
    assert options["code"] == "journey_halted"
    assert options["error_code"] == "journey_halted"
    assert options["destinations"] == [] and options["unreachable"] == []
    assert options["request"] is None

    asked = ruleset_travel.request_travel(
        instance, TRAVEL_RUNTIME,
        {
            "type": "exploration.travel", "submitted_by": "u1",
            "actor_id": "player:u1", "destination": "mill",
        },
        travel, _Quiet(), is_gm=False, operation_id="op-1",
    )
    assert asked["ok"] is False and asked["code"] == "journey_halted"

    decided = ruleset_travel.decide_travel(
        instance, TRAVEL_RUNTIME, travel, "", True, "", _Quiet(),
    )
    assert decided["ok"] is False and decided["code"] == "journey_halted"

    engine_options = pure_travel_options(instance, {**travel, "origin": "beacon"})
    assert engine_options["ok"] is False and engine_options["code"] == "journey_halted"

    resolved = TRAVEL_RUNTIME.resolve_intent(
        instance,
        _travel_intent("mill", intent_id="travel-2", expected_version=1),
        _Quiet(),
        travel={"network": _line(), "origin": "beacon", "start_minutes": 150, "markers": {}},
    )
    assert resolved["ok"] is False and "journey_halted" in resolved["error"]


# ----------------------------------------------------------------------
# N2：场景耗时与剩余路程一次收清，重放不双扣
# ----------------------------------------------------------------------


def test_resume_charges_the_scene_then_the_road_left() -> None:
    instance = _travel_instance("u1")
    walked = ruleset_travel.commit_travel(
        instance, TRAVEL_RUNTIME, _travel_intent(), _Road([0.0, 0.5], [80]), _map(),
    )
    assert walked["ok"], walked
    halt = _state_halt(instance)
    assert halt["scene_minutes"] == 240
    at_clock = clock_to_minutes(world_clock(instance.world_state))

    result = _resume(instance)

    assert result["ok"], result
    assert result["travel"]["scene_minutes"] == 240
    assert result["travel"]["minutes"] == halt["remaining_minutes"]
    assert clock_to_minutes(world_clock(instance.world_state)) == at_clock + 240 + halt["remaining_minutes"]
    resumed = _ledger_events(instance, "dnd2024.travel.resumed")
    assert len(resumed) == 1
    assert resumed[0]["occurrence_id"] == halt["scene"]["occurrence_id"]
    assert resumed[0]["scene_minutes"] == 240
    assert resumed[0]["destination"] == "beacon"
    assert resumed[0]["submitted_by"] == "gm"
    # 到达了目的地：新快照没有停点。
    assert ruleset_runtime.state(instance)["journey"]["halt"] is None


def test_replaying_the_same_resume_does_not_charge_twice() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)
    intent = _resume_intent(expected_version=1)

    first = ruleset_travel.commit_resume(
        instance, TRAVEL_RUNTIME, intent, _Quiet(), {"network": _line(), "markers": {}},
    )
    clock_after_first = clock_to_minutes(world_clock(instance.world_state))
    assert first["ok"], first

    second = ruleset_travel.commit_resume(
        instance, TRAVEL_RUNTIME, intent, _Quiet(), {"network": _line(), "markers": {}},
    )

    assert second["ok"] and second.get("replayed") is True
    assert second["event_batch"] == first["event_batch"]
    assert clock_to_minutes(world_clock(instance.world_state)) == clock_after_first


def test_a_resumed_leg_settles_the_camps_it_walks_through() -> None:
    """续走的新一程和普通一程一样：走完的营地换成长休，时间跟随也走同一个钩子。

    停点后还剩 4408 分钟行军（3 个营地），不接营地规划器的话队伍会白走
    三夜、醒来半血；不接 ``advance_adventure_world`` 的话域侧跟随整段缺席。
    """

    class _HaltEarly:
        def random(self) -> float:
            return 0.05

        def randint(self, minimum: int, maximum: int) -> int:
            return 100

    engine, instance = _rig(hp=5)
    road = _road(80)
    stopped = ruleset_travel.commit_travel(
        instance, TRAVEL_RUNTIME,
        {
            "intent_id": "travel-camp-1", "type": "exploration.travel",
            "submitted_by": "gm", "actor_id": "player:gm",
            "expected_version": 0, "destination": "c",
        },
        _HaltEarly(), {"network": road, "markers": {}},
    )
    assert stopped["ok"], stopped
    halt = _state_halt(instance)
    assert halt is not None and halt["scene_minutes"] == 0
    assert _sheet(instance)["resources"]["hp"] == 5
    clock_before = clock_to_minutes(world_clock(instance.world_state))
    seen: list[int] = []

    def follow(target) -> None:
        seen.append(clock_to_minutes(world_clock(target.world_state)))

    resumed = ruleset_travel.commit_resume(
        instance, TRAVEL_RUNTIME,
        {
            "intent_id": "travel-resume-camp", "type": "travel.resume",
            "submitted_by": "gm", "actor_id": "player:gm", "expected_version": 1,
        },
        _Quiet(), {"network": road, "markers": {}},
        advance_adventure_world=follow, plan_camp_rests=plan_leg_camps,
    )

    assert resumed["ok"], resumed
    camps = resumed["journey"]["camps"]
    assert [window["end"] for window in camps["windows"]] == [1440, 2880, 4320]
    assert [row["camp"] for row in camps["settled"]] == [0, 1, 2]
    assert _sheet(instance)["resources"]["hp"] == _max_hp(instance)
    assert seen, "the time follow-up must run inside the resume's clock advance"
    assert clock_to_minutes(world_clock(instance.world_state)) == (
        clock_before + halt["remaining_minutes"]
    )


def test_the_same_seed_and_state_replay_to_the_same_halt() -> None:
    def run():
        instance = _travel_instance("u1")
        _halted_line(instance)
        return _resume(
            instance, _Road([0.0, 0.5], [80]),
            expected_version=1,
        )

    left, right = run(), run()

    assert left["ok"] and right["ok"], (left, right)
    assert left["events"] == right["events"]
    # 新一程也停下来了：事件里带着同一个新停点。
    assert [e["type"] for e in left["events"]] == [
        "intent.submitted", "dnd2024.travel.resumed", "dnd2024.travel.completed",
    ]
    assert left["travel"]["halt"] == right["travel"]["halt"]
    assert left["travel"]["halt"] is not None


# ----------------------------------------------------------------------
# N3：默认目的地、改道与停点一致性
# ----------------------------------------------------------------------


def test_default_destination_is_the_halt_destination() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)

    result = _resume(instance)

    assert result["ok"], result
    assert result["travel"]["to_ref"] == "mill"
    assert result["travel"]["minutes"] == 150


def test_detouring_charges_the_new_road_without_discount() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)

    result = _resume(instance, destination="pier")

    assert result["ok"], result
    # 从 beacon 回 pier 是 3 英里 = 60 分钟：朝 mill 的 4.5 英里不抵账。
    assert result["travel"]["to_ref"] == "pier"
    assert result["travel"]["minutes"] == 60
    assert clock_to_minutes(world_clock(instance.world_state)) == 150 + 60


def test_detouring_on_the_same_first_edge_keeps_the_discount() -> None:
    net = parse_network(
        ["pier", "beacon", "mill", "far"],
        [
            {"from_ref": "pier", "to_ref": "beacon", "miles": 3, "surface": "road"},
            {"from_ref": "beacon", "to_ref": "mill", "miles": 12, "surface": "road"},
            {"from_ref": "mill", "to_ref": "far", "miles": 12, "surface": "road"},
        ],
    )
    instance = _travel_instance("u1")
    walked = ruleset_travel.commit_travel(
        instance, TRAVEL_RUNTIME, _travel_intent("mill"),
        _Scripted([0.0, 0.5]), {"network": net, "markers": {}},
    )
    assert walked["ok"], walked

    result = _resume(instance, travel={"network": net, "markers": {}}, destination="far")

    assert result["ok"], result
    # beacon→mill 已走 4.5 英里：剩 7.5 英里 150 分 + mill→far 12 英里 240 分。
    assert result["travel"]["minutes"] == 390
    assert result["travel"]["to_ref"] == "far"


def test_a_stale_default_destination_is_refused_not_retariffed() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)
    ruleset_runtime.state(instance)["journey"]["halt"]["remaining_minutes"] = 151

    refused = _resume(instance)

    assert refused["ok"] is False
    assert "halt_stale" in refused["error"]
    assert _state_halt(instance)["scene"]["status"] == "open"


def test_a_halt_pointing_at_a_missing_road_is_stale() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)
    shrunk = parse_network(
        ["pier", "beacon"],
        [{"from_ref": "pier", "to_ref": "beacon", "miles": 3, "surface": "road"}],
    )

    refused = _resume(instance, travel={"network": shrunk, "markers": {}})

    assert refused["ok"] is False and "halt_stale" in refused["error"]


def test_a_halt_that_cannot_name_its_scene_is_refused_before_any_write() -> None:
    """关场景的事件靠 ``occurrence_id`` 对账：缺了它要在动世界之前拒，而不是 500。"""

    instance = _travel_instance("u1")
    _halted_line(instance)
    at_clock = clock_to_minutes(world_clock(instance.world_state))
    ruleset_runtime.state(instance)["journey"]["halt"]["scene"]["occurrence_id"] = ""

    refused = _resume(instance)

    assert refused["ok"] is False and "halt_stale" in refused["error"]
    assert clock_to_minutes(world_clock(instance.world_state)) == at_clock
    assert _state_halt(instance)["scene"]["status"] == "open"


def test_the_resume_does_not_take_transport_or_pace_from_the_client() -> None:
    instance = _travel_instance("u1")
    walked = ruleset_travel.commit_travel(
        instance, TRAVEL_RUNTIME,
        _travel_intent("mill", transport="horse", pace="fast"),
        _Scripted([0.0, 0.5]), {"network": _line(), "markers": {}},
    )
    assert walked["ok"], walked
    halt = _state_halt(instance)
    assert (halt["transport"], halt["pace"]) == ("horse", "fast")

    refused = _resume(instance, transport="slow")
    assert refused["ok"] is False
    assert "does not choose transport or pace" in refused["error"]
    refused_pace = _resume(instance, pace="slow")
    assert refused_pace["ok"] is False
    assert "does not choose transport or pace" in refused_pace["error"]

    result = _resume(instance)
    assert result["ok"], result
    completed = next(
        event for event in result["events"]
        if event["type"] == "dnd2024.travel.completed"
    )
    assert (completed["transport"], completed["pace"]) == ("horse", "fast")


# ----------------------------------------------------------------------
# 场景关闭与权限
# ----------------------------------------------------------------------


def test_resume_closes_the_scene_and_clears_its_pending_request() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)
    halt = _state_halt(instance)
    occurrence = halt["scene"]["occurrence_id"]
    state = ruleset_runtime.state(instance)
    state["encounter_request"] = {
        "status": "pending", "source": "narrative",
        "encounter_instance_id": f"wilderness:{occurrence}",
    }
    assert TRAVEL_RUNTIME.gameplay_view(instance, "gm", True)["scene"] is not None
    scene_before = deepcopy(halt["scene"])

    result = _resume(instance)

    assert result["ok"], result
    assert scene_before["status"] == "open"
    assert "encounter_request" not in ruleset_runtime.state(instance)
    # 账本里记下了关场景那一笔；场景状态在旧快照之后被新快照替换（到达 → halt=None）。
    resumed = _ledger_events(instance, "dnd2024.travel.resumed")
    assert resumed[0]["occurrence_id"] == occurrence
    assert resumed[0]["actor_id"] == "player:u1"


def test_a_scene_with_nobody_in_it_still_needs_an_explicit_resume() -> None:
    instance = _travel_instance("u1")
    ruleset_runtime.state(instance)["journey"] = {
        "halt": {
            "at": 150, "at_ref": "beacon", "walked_minutes": 150,
            "remaining_minutes": 150, "destination": "mill",
            "transport": "foot", "pace": "normal", "scene_minutes": 0,
            "edge": {"from": "beacon", "to": "mill", "walked_miles": 4.5, "walked_minutes": 90},
            "scene": {
                "occurrence_id": "adventure:negotiation", "source": "adventure",
                "id": "negotiation", "premise": "Two shepherds block the road.",
                "present": [], "status": "open",
            },
        },
    }

    result = _resume(instance)

    assert result["ok"], result
    assert result["travel"]["minutes"] == 150


def test_a_resume_is_refused_while_combat_is_active() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)
    state = ruleset_runtime.read_state(instance)
    state["combat"] = {"status": "active"}
    ruleset_runtime.replace_state(instance, state)

    refused = _resume(instance)

    assert refused["ok"] is False
    assert "no active combat" in refused["error"]
    assert _state_halt(instance)["scene"]["status"] == "open"


def test_only_the_gm_can_resume_and_only_for_a_party_member() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)

    not_gm = _resume(instance, submitted_by="u1")
    assert not_gm["ok"] is False
    assert "only the GM can resume a journey" in not_gm["error"]

    stranger = _resume(instance, actor_id="player:nobody")
    assert stranger["ok"] is False
    assert "travel.resume requires a party member" in stranger["error"]

    # 被拒不写状态。
    assert _state_halt(instance)["scene"]["status"] == "open"


def test_resume_without_a_halt_is_refused() -> None:
    instance = _travel_instance("u1")

    refused = _resume(instance)

    assert refused["ok"] is False
    assert "no_journey_halt" in refused["error"]
    assert "journey" not in ruleset_runtime.state(instance)


# ----------------------------------------------------------------------
# N9：旧事件兼容与非法值
# ----------------------------------------------------------------------


def test_an_old_completed_event_defaults_the_new_halt_fields() -> None:
    instance = _travel_instance("u1")
    resolved = TRAVEL_RUNTIME.resolve_intent(
        instance, _travel_intent("mill"), _Scripted([0.0, 0.5]),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = next(
        item for item in resolved["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    for key in ("transport", "pace", "scene_minutes"):
        event.pop(key, None)

    applied = TRAVEL_RUNTIME.apply_event_batch(instance, resolved["event_batch"])

    assert applied["applied"] is True
    halt = _state_halt(instance)
    assert (halt["transport"], halt["pace"], halt["scene_minutes"]) == ("foot", "normal", 0)


@pytest.mark.parametrize("bad", [-1, 1441, "240", True, 1.5])
def test_an_invalid_scene_minutes_refuses_the_replay(bad) -> None:
    instance = _travel_instance("u1")
    resolved = TRAVEL_RUNTIME.resolve_intent(
        instance, _travel_intent("mill"), _Scripted([0.0, 0.5]),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = next(
        item for item in resolved["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    event["scene_minutes"] = bad

    with pytest.raises(EventBatchError):
        TRAVEL_RUNTIME.apply_event_batch(instance, resolved["event_batch"])


def test_an_old_hit_halted_snapshot_is_not_an_open_scene() -> None:
    instance = _travel_instance("u1")
    ruleset_runtime.state(instance)["journey"] = {
        "hit": {"segment": 0, "roll": 12},
        "halted": {"at": 60, "at_ref": "beacon"},
    }

    assert TRAVEL_RUNTIME.gameplay_view(instance, "gm", True)["scene"] is None


# ----------------------------------------------------------------------
# 权限边界：通用意图入口与可用动作面
# ----------------------------------------------------------------------


class _Rule:
    template = "dnd2024_srd"
    rule_id = "dnd2024_srd"


class _Registry:
    def resolve(self, template: str) -> Dnd2024Runtime:
        return TRAVEL_RUNTIME


@pytest.mark.asyncio
async def test_the_generic_intent_endpoint_refuses_travel_resume() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)

    async def save(_instance) -> None:
        return None

    dependencies = ruleset_gameplay.RulesetGameplayDependencies(
        get_instance=lambda _key: instance,
        parse_game_key=lambda game_key: ("test", game_key, "bot"),
        load_rule_for_game=lambda _instance: _Rule(),
        ruleset_registry=_Registry(),
        resolve_adventure_binding=lambda *args, **kwargs: {},
        save_instance=save,
        apply_memory_delta=None,
    )
    game_key = "|".join(instance.game_key)

    result = await ruleset_gameplay.submit_intent(
        dependencies, game_key, "gm", True,
        {
            "intent_id": "resume-1", "type": "travel.resume",
            "expected_version": 1, "actor_id": "player:u1",
        },
    )

    assert result["ok"] is False
    assert result["error_code"] == "TRAVEL_REQUIRES_TRAVEL_ENDPOINT"
    assert _state_halt(instance)["scene"]["status"] == "open"


@pytest.mark.asyncio
async def test_resume_live_hands_the_time_followups_to_the_commit(monkeypatch) -> None:
    """live 入口必须把域侧跟随与营地规划器交给事务，与 ``request_live`` 同款。"""

    instance = _travel_instance("u1")
    _halted_line(instance)
    saved: list = []

    async def save(target) -> None:
        saved.append(target)

    def follow(_instance) -> None:
        return None

    deps = ruleset_travel.TravelDependencies(
        map_dependencies=_MapDeps(instance, _HARBOR),
        load_rule_for_game=lambda _instance: _Rule(),
        ruleset_registry=_Registry(),
        save_instance=save,
        after_time_step=follow,
        plan_camp_rests=plan_leg_camps,
    )
    captured: dict = {}

    def fake_commit(instance, runtime, intent, rng, travel, **kwargs):
        captured.update(kwargs)
        captured["intent"] = dict(intent)
        return {"ok": True}

    monkeypatch.setattr(ruleset_travel, "commit_resume", fake_commit)

    result = await ruleset_travel.resume_live(deps, "g1", "gm", {"destination": "beacon"})

    assert result["ok"] is True
    assert saved == [instance]
    assert captured["advance_adventure_world"] is follow
    assert captured["plan_camp_rests"] is plan_leg_camps
    assert captured["intent"]["type"] == "travel.resume"
    assert captured["intent"]["submitted_by"] == "gm"
    assert captured["intent"]["destination"] == "beacon"


def test_the_available_intents_do_not_advertise_resume() -> None:
    instance = _travel_instance("u1")
    _halted_line(instance)

    actions = TRAVEL_RUNTIME.available_intents(instance, "gm")

    assert all(str(action.get("type") or "") != "travel.resume" for action in actions)
