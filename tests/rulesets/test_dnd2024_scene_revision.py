"""S10 片 ③：人类 GM 的场景撤销/替换（留痕、不回滚、不是意图）。

守六件事：

1. **只对 open 的 random 场景生效**：closed → ``scene_not_open``，occurrence
   不匹配 → ``scene_stale``，Adventure 来源 → ``scene_not_random``，无停点 →
   ``no_journey_halt``；被拒不写任何状态。
2. **撤销只关场景**：置 closed、``scene_minutes = 0``、清对应 pending 请求；
   不回滚已写世界事实/时钟/里程；之后 ``travel.resume`` 只收剩余的路。
3. **替换换一行**：同上下文重掷并排除当前行；结果（含 d100）写进事件，
   重放账本不重掷；新 occurrence 序号按账本递增；旧 closed 不计费，新 open
   按新行 ``minutes`` 计费；新 ``world_ops`` 过干跑后应用、旧的不回滚。
4. **权限边界**：通用 ``/intents`` 拒三者；``available_intents`` /
   ``available_actions`` 不出现它们；Agent 工具表没有对应工具；director
   自动意图不产出它们；专用路由非 GM 是 403 ``gm_only``。
5. **留痕**：事件带 operator / 原 occurrence / 原 row / reason / 结果。
6. **重放一致**：从账本逐批重建的快照与当前快照一致。
"""

from __future__ import annotations

import random
from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.world_state import clock_to_minutes, world_clock
from src.rulesets.dnd2024.exploration import scene_revision
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError
from src.webui.services import ruleset_gameplay, ruleset_scene, ruleset_travel
from src.webui.services.assistant_gameplay_tools import (
    GameplayToolDependencies,
    gameplay_tools,
)

from tests.rulesets.test_dnd2024_journey_travel import (
    _instance as _travel_instance,
)
from tests.rulesets.test_dnd2024_travel_halt import (
    _Quiet,
    _Scripted,
    _line,
    _walk,
)

RUNTIME = Dnd2024Runtime()
TRAVEL = {"network": _line(), "markers": {}}
FORBIDDEN_TYPES = {"travel.resume", "scene.revoke", "scene.replace"}


class _Rolls:
    """A d100 source for one replacement draw (and any reroll it forces)."""

    def __init__(self, *rolls: int) -> None:
        self.rolls = list(rolls)
        self.calls = 0

    def randint(self, minimum: int, maximum: int) -> int:
        del minimum, maximum
        self.calls += 1
        if not self.rolls:
            raise AssertionError("replacement rolled more d100 than scripted")
        return self.rolls.pop(0)


def _walk_to(instance, roll: int):
    result = _walk(instance, "mill", _Scripted([0.0, 0.5], [roll]))
    assert result["ok"], result
    return result


def _halt(instance):
    return ruleset_runtime.state(instance)["journey"]["halt"]


def _scene(instance):
    return _halt(instance)["scene"]


def _fact(instance, key: str):
    fact = (instance.world_state.get("facts") or {}).get(key) or {}
    return fact.get("value")


def _recorded_events(instance, event_type: str):
    return [
        event
        for batch in ruleset_runtime.event_ledger(instance)
        for event in batch.get("events") or []
        if event.get("type") == event_type
    ]


def _revise(instance, action: str, rng=None, travel=None, **body):
    request = {
        "occurrence_id": _scene(instance)["occurrence_id"],
        "operator": "gm",
        "reason": "",
    }
    request.update(body)
    return ruleset_scene.commit_scene_revision(
        instance, RUNTIME, action, request, rng or _Quiet(),
        TRAVEL if travel is None else travel,
    )


def _resume(instance, rng=None):
    intent = {
        "intent_id": "resume-1",
        "type": "travel.resume",
        "submitted_by": "gm",
        "actor_id": "player:u1",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
    }
    return ruleset_travel.commit_resume(
        instance, RUNTIME, intent, rng or _Quiet(), TRAVEL,
    )


def _replay(instance):
    fresh = _travel_instance("u1")
    for batch in ruleset_runtime.event_ledger(instance):
        RUNTIME.apply_event_batch(fresh, deepcopy(batch))
    return fresh


def _assert_refused_without_writing(instance, before, result, code: str) -> None:
    assert result["ok"] is False, result
    assert result["code"] == code, result
    assert result.get("error_code") == code
    assert ruleset_runtime.read_state(instance).get("version") == before["version"]
    assert len(ruleset_runtime.event_ledger(instance)) == before["ledger"]
    assert _scene(instance) == before["scene"]
    assert instance.world_state == before["world"]


def _snapshot(instance):
    return {
        "version": ruleset_runtime.read_state(instance).get("version"),
        "ledger": len(ruleset_runtime.event_ledger(instance)),
        "scene": deepcopy(_scene(instance)),
        "world": deepcopy(instance.world_state),
    }


# ----------------------------------------------------------------------
# N4：撤销只关场景、留痕、不回滚
# ----------------------------------------------------------------------


def test_revoke_closes_the_open_random_scene_bookkeeping_only() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    halt = _halt(instance)
    occurrence = halt["scene"]["occurrence_id"]
    assert halt["scene"]["source"] == "random:ford_washed_out"
    assert halt["scene_minutes"] == 240
    assert _fact(instance, "road.ford_washed_out") is True
    clock_before = clock_to_minutes(world_clock(instance.world_state))
    assert clock_before == 150
    ruleset_runtime.state(instance)["encounter_request"] = {
        "status": "pending", "source": "narrative",
        "encounter_instance_id": f"wilderness:{occurrence}",
    }

    result = _revise(instance, "revoke", reason="GM clears the ford")

    assert result["ok"], result
    scene = _scene(instance)
    assert scene["status"] == "closed"
    assert scene["occurrence_id"] == occurrence
    assert scene["source"] == "random:ford_washed_out"
    assert scene["id"] == "ford_washed_out"
    assert scene["premise"]
    assert _halt(instance)["scene_minutes"] == 0
    # 顶层那份账（续走/预览读的出发钟点）同时归零，撤销免收的 240 不会在
    # 下一程被补扣。
    assert ruleset_runtime.state(instance)["journey"]["scene_minutes"] == 0
    assert "encounter_request" not in ruleset_runtime.state(instance)
    # 不回滚：时钟、里程、停点与已写事实都保留。
    assert clock_to_minutes(world_clock(instance.world_state)) == clock_before
    assert _fact(instance, "road.ford_washed_out") is True
    assert _halt(instance)["at_ref"] == "beacon"
    assert _halt(instance)["remaining_minutes"] == 150
    assert _halt(instance)["edge"]["walked_miles"] == 4.5
    # 留痕：operator 取认证身份，保留原 occurrence / row / reason。
    events = _recorded_events(instance, "dnd2024.journey.scene.revoked")
    assert len(events) == 1
    event = events[0]
    assert event["occurrence_id"] == occurrence
    assert event["source"] == "random:ford_washed_out"
    assert event["row_id"] == "ford_washed_out"
    assert event["operator"] == "gm"
    assert event["reason"] == "GM clears the ford"
    assert event["at_ref"] == "beacon"
    assert event["at"] == 150


def test_resume_after_revoke_charges_only_the_road_left() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    before = deepcopy(_halt(instance))
    assert _revise(instance, "revoke")["ok"]

    resumed = _resume(instance)

    assert resumed["ok"], resumed
    assert resumed["travel"]["scene_minutes"] == 0
    assert resumed["travel"]["minutes"] == before["remaining_minutes"] == 150
    assert clock_to_minutes(world_clock(instance.world_state)) == 150 + 150
    events = _recorded_events(instance, "dnd2024.travel.resumed")
    assert len(events) == 1
    assert events[0]["scene_minutes"] == 0
    assert events[0]["occurrence_id"] == before["scene"]["occurrence_id"]
    # 被撤场景写下的世界事实仍在。
    assert _fact(instance, "road.ford_washed_out") is True


# ----------------------------------------------------------------------
# N5：替换重掷排除当前行、结果入事件、重放不重掷
# ----------------------------------------------------------------------


def test_replace_rolls_again_excluding_the_current_row() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    old_occurrence = _scene(instance)["occurrence_id"]
    rng = _Rolls(80, 89)

    result = _revise(instance, "replace", rng=rng, reason="a different moment")

    assert result["ok"], result
    assert rng.calls == 2  # 80 落在当前行，重掷到 89
    scene = _scene(instance)
    assert scene["id"] == "roadside_shrine"
    assert scene["source"] == "random:roadside_shrine"
    assert scene["occurrence_id"] == "random:150:replace:1:roadside_shrine"
    assert scene["status"] == "open"
    assert scene["premise"]
    assert _halt(instance)["scene_minutes"] == 0
    # 新行的 world_ops 已写入世界；旧行的世界事实不回滚。
    assert _fact(instance, "road.shrine_seen") is True
    assert _fact(instance, "road.ford_washed_out") is True
    assert clock_to_minutes(world_clock(instance.world_state)) == 150
    assert _halt(instance)["at_ref"] == "beacon"
    assert _halt(instance)["remaining_minutes"] == 150
    assert _halt(instance)["edge"]["walked_miles"] == 4.5
    # 场景块仍守停点契约（见 ``halted.py``）：地形与天色跟着新场景走，
    # 否则遇战编排选图退回剧院图、昼夜被当成白昼。
    assert set(scene) == {
        "occurrence_id", "source", "id", "premise", "present", "terrain",
        "night", "status",
    }
    assert scene["terrain"] == "default"
    # 原停点是 00:00 掷出的（夜）；替换必须沿用当时记下的天色，而不是拿
    # 出发钟点（150 + 240 = 390 分钟，已是白昼）重算。
    assert scene["night"] is True
    event = _recorded_events(instance, "dnd2024.journey.scene.replaced")[0]
    assert event["occurrence_id"] == old_occurrence
    assert event["source"] == "random:ford_washed_out"
    assert event["row_id"] == "ford_washed_out"
    assert event["operator"] == "gm"
    assert event["reason"] == "a different moment"
    replacement = event["replacement"]
    assert replacement["occurrence_id"] == "random:150:replace:1:roadside_shrine"
    assert replacement["source"] == "random:roadside_shrine"
    assert replacement["id"] == "roadside_shrine"
    assert replacement["premise"] == scene["premise"]
    assert replacement["present"] == scene["present"]
    assert replacement["terrain"] == "default"
    assert replacement["night"] is True
    assert replacement["minutes"] == 0
    assert replacement["roll"] == 89
    assert replacement["world_ops"] == [
        {"op": "set_fact", "key": "road.shrine_seen", "value": True},
    ]


def test_replace_syncs_adventure_gates_after_its_world_ops_land() -> None:
    """新一场景的 world_ops 可能满足 gate：同步必须在它们写入世界之后跑。"""

    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    assert _fact(instance, "road.shrine_seen") is None
    seen: list[object] = []

    def follow(target):
        seen.append(_fact(target, "road.shrine_seen"))
        return None

    request = {
        "occurrence_id": _scene(instance)["occurrence_id"],
        "operator": "gm",
        "reason": "",
    }
    result = ruleset_scene.commit_scene_revision(
        instance, RUNTIME, "replace", request, _Rolls(80, 89), TRAVEL,
        advance_adventure_world=follow,
    )

    assert result["ok"], result
    assert seen == [True]


def test_replace_rolls_back_world_and_progress_when_the_gate_sync_fails() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    before_world = deepcopy(instance.world_state)

    def follow(_target):
        raise RuntimeError("gate sync failed")

    request = {
        "occurrence_id": _scene(instance)["occurrence_id"],
        "operator": "gm",
        "reason": "",
    }
    with pytest.raises(RuntimeError, match="gate sync failed"):
        ruleset_scene.commit_scene_revision(
            instance, RUNTIME, "replace", request, _Rolls(80, 89), TRAVEL,
            advance_adventure_world=follow,
        )

    assert instance.world_state == before_world
    # 事件批尚未应用：替换没有半落地。
    assert _recorded_events(instance, "dnd2024.journey.scene.replaced") == []
    assert _fact(instance, "road.shrine_seen") is None


def test_replace_charges_the_new_rows_minutes_and_clears_the_old_request() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 10)  # distant_smoke: 0 分钟、无 world_ops
    old_occurrence = _scene(instance)["occurrence_id"]
    assert _halt(instance)["scene_minutes"] == 0
    ruleset_runtime.state(instance)["encounter_request"] = {
        "status": "pending", "source": "narrative",
        "encounter_instance_id": f"wilderness:{old_occurrence}",
    }

    result = _revise(instance, "replace", rng=_Rolls(80))

    assert result["ok"], result
    assert _scene(instance)["id"] == "ford_washed_out"
    assert _halt(instance)["scene_minutes"] == 240
    # 换上来的场景耗时同样写进顶层账本，续走才收得到这 240。
    assert ruleset_runtime.state(instance)["journey"]["scene_minutes"] == 240
    assert "encounter_request" not in ruleset_runtime.state(instance)
    assert _fact(instance, "road.ford_washed_out") is True
    assert clock_to_minutes(world_clock(instance.world_state)) == 150

    resumed = _resume(instance)

    assert resumed["ok"], resumed
    assert resumed["travel"]["scene_minutes"] == 240
    assert resumed["travel"]["minutes"] == 150
    assert clock_to_minutes(world_clock(instance.world_state)) == 150 + 240 + 150


def test_replace_samples_under_the_scenes_recorded_night(monkeypatch) -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    assert _scene(instance)["night"] is True
    captured: dict[str, object] = {}
    real = scene_revision.sample_replacement

    def spy(table, environment, tier, rng, *, night=None, exclude=(), seen=()):
        captured["night"] = night
        return real(table, environment, tier, rng, night=night, exclude=exclude, seen=seen)

    monkeypatch.setattr(scene_revision, "sample_replacement", spy)

    assert _revise(instance, "replace", rng=_Rolls(89))["ok"]
    # 同一条合成表、同一时辰：抽样用的天色来自停点掷出时记下的 night，
    # 不是「现在钟点 + 欠下的场景时间」算出来的那个。
    assert captured["night"] is True


def test_replace_numbers_occurrences_by_the_ledger() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)

    first = _revise(instance, "replace", rng=_Rolls(89))
    assert first["ok"] and _scene(instance)["id"] == "roadside_shrine"
    second = _revise(instance, "replace", rng=_Rolls(63))
    assert second["ok"] and _scene(instance)["id"] == "wolf_trail"

    occurrences = [
        event["replacement"]["occurrence_id"]
        for event in _recorded_events(instance, "dnd2024.journey.scene.replaced")
    ]
    assert occurrences == [
        "random:150:replace:1:roadside_shrine",
        "random:150:replace:2:wolf_trail",
    ]
    assert len(set(occurrences)) == 2
    assert _scene(instance)["occurrence_id"] == "random:150:replace:2:wolf_trail"


def test_the_same_seed_and_state_replace_to_the_same_result() -> None:
    def run():
        instance = _travel_instance("u1")
        _walk_to(instance, 80)
        result = _revise(
            instance, "replace", rng=random.Random(7), intent_id="scene-replace:seed",
        )
        assert result["ok"], result
        assert _scene(instance)["id"] != "ford_washed_out"
        return result

    left, right = run(), run()

    assert left["events"] == right["events"]
    assert left["event_batch"] == right["event_batch"]


def test_replaying_the_ledger_does_not_reroll() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    assert _revise(instance, "replace", rng=_Rolls(89))["ok"]
    assert _revise(instance, "replace", rng=_Rolls(63))["ok"]
    journey = deepcopy(ruleset_runtime.state(instance)["journey"])
    ledger = deepcopy(list(ruleset_runtime.event_ledger(instance)))

    replayed = _replay(instance)

    state = ruleset_runtime.state(replayed)
    assert state["journey"] == journey
    assert state["version"] == 3
    assert _scene(replayed)["id"] == "wolf_trail"
    assert list(ruleset_runtime.event_ledger(replayed)) == ledger
    assert len(_recorded_events(replayed, "dnd2024.journey.scene.replaced")) == 2


def test_a_replayed_intent_returns_the_first_receipt_without_rerolling() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    old_occurrence = _scene(instance)["occurrence_id"]
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    first = _revise(
        instance, "replace", rng=_Rolls(89),
        intent_id="scene-replace:retry", expected_version=version,
    )
    assert first["ok"] and not first.get("replayed"), first
    scene_after = deepcopy(_scene(instance))
    ledger_after = deepcopy(list(ruleset_runtime.event_ledger(instance)))
    version_after = ruleset_runtime.read_state(instance).get("version")

    # 重试带着原来的 occurrence、intent_id 与 expected_version：返回原回执，
    # 不走场景校验（场景已被换掉）、不掷骰、不写账本。
    retry = _revise(
        instance, "replace", rng=_Rolls(), occurrence_id=old_occurrence,
        intent_id="scene-replace:retry", expected_version=version,
    )

    assert retry["ok"] and retry["replayed"] is True, retry
    assert retry["events"] == first["events"]
    assert _scene(instance) == scene_after
    assert ruleset_runtime.read_state(instance).get("version") == version_after
    assert list(ruleset_runtime.event_ledger(instance)) == ledger_after

    # 同一个 intent_id 换了内容（原因不同）是硬冲突，不是重放。
    conflict = _revise(
        instance, "replace", rng=_Rolls(), occurrence_id=old_occurrence,
        intent_id="scene-replace:retry", expected_version=version,
        reason="a different reason",
    )
    assert conflict["ok"] is False and conflict["code"] == "INTENT_ID_CONFLICT", conflict


def test_malformed_revision_events_are_refused_by_the_reducer() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    assert _revise(instance, "replace", rng=_Rolls(89))["ok"]
    ledger = list(ruleset_runtime.event_ledger(instance))
    batch = deepcopy(ledger[-1])
    assert batch["events"][0]["type"] == "dnd2024.journey.scene.replaced"
    fresh = _travel_instance("u1")
    for earlier in ledger[:-1]:
        RUNTIME.apply_event_batch(fresh, deepcopy(earlier))

    for mutate in (
        lambda e: e["replacement"].update({"minutes": True}),
        lambda e: e["replacement"].update({"minutes": 1441}),
        lambda e: e["replacement"].update({"present": [{"creature_id": "wolf", "count": 0}]}),
        lambda e: e["replacement"].update({"occurrence_id": e["occurrence_id"]}),
        lambda e: e["replacement"].update({"roll": 101}),
        lambda e: e["replacement"].update({"terrain": 7}),
        lambda e: e["replacement"].update({"night": "dusk"}),
        lambda e: e.pop("replacement"),
    ):
        broken = deepcopy(batch)
        mutate(broken["events"][0])
        with pytest.raises(EventBatchError):
            RUNTIME.apply_event_batch(fresh, broken)
    # 场景已经被换走之后，再拿原来那条 occurrence 去改同一停点是对不上的。
    RUNTIME.apply_event_batch(fresh, deepcopy(batch))
    again = deepcopy(batch)
    again["batch_id"] = "another-batch"
    again["intent_id"] = "another-intent"
    again["expected_version"] = int(ruleset_runtime.state(fresh).get("version", 0) or 0)
    again["result_version"] = again["expected_version"] + 1
    with pytest.raises(EventBatchError):
        RUNTIME.apply_event_batch(fresh, again)


def test_replaying_a_ledger_with_revoke_and_resume_stays_consistent() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    assert _revise(instance, "revoke", reason="table clears it")["ok"]
    resumed = _resume(instance)
    assert resumed["ok"], resumed
    state = ruleset_runtime.state(instance)
    assert state["journey"]["halt"] is None
    ledger = deepcopy(list(ruleset_runtime.event_ledger(instance)))

    replayed = _replay(instance)

    rebuilt = ruleset_runtime.state(replayed)
    assert rebuilt["journey"] == state["journey"]
    assert rebuilt["version"] == state["version"]
    assert list(ruleset_runtime.event_ledger(replayed)) == ledger


def test_a_world_op_failure_restores_the_world_and_writes_no_event(monkeypatch) -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 10)
    world_before = deepcopy(instance.world_state)
    ledger_before = len(ruleset_runtime.event_ledger(instance))
    version_before = ruleset_runtime.read_state(instance).get("version")

    def explode(_instance, _ops):
        raise RuntimeError("world refused the op")

    monkeypatch.setattr(ruleset_scene, "apply_world_ops", explode)

    with pytest.raises(RuntimeError, match="world refused the op"):
        _revise(instance, "replace", rng=_Rolls(80))

    assert instance.world_state == world_before
    assert len(ruleset_runtime.event_ledger(instance)) == ledger_before
    assert ruleset_runtime.read_state(instance).get("version") == version_before
    assert _scene(instance)["id"] == "distant_smoke"


# ----------------------------------------------------------------------
# N10：非法输入拒绝且不写状态
# ----------------------------------------------------------------------


def test_revision_without_a_halt_is_refused() -> None:
    instance = _travel_instance("u1")

    revoked = ruleset_scene.commit_scene_revision(
        instance, RUNTIME, "revoke",
        {"occurrence_id": "random:0:0:wolf_trail", "operator": "gm", "reason": ""},
        _Quiet(), TRAVEL,
    )
    replaced = ruleset_scene.commit_scene_revision(
        instance, RUNTIME, "replace",
        {"occurrence_id": "random:0:0:wolf_trail", "operator": "gm", "reason": ""},
        _Quiet(), TRAVEL,
    )

    for result in (revoked, replaced):
        assert result["ok"] is False
        assert result["code"] == "no_journey_halt"
    assert "journey" not in ruleset_runtime.read_state(instance)
    assert not ruleset_runtime.event_ledger(instance)


def test_a_mismatched_occurrence_is_stale_and_writes_nothing() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    before = _snapshot(instance)

    for action in ("revoke", "replace"):
        result = _revise(instance, action, occurrence_id="random:0:0:something_else")
        _assert_refused_without_writing(instance, before, result, "scene_stale")


def test_a_closed_scene_cannot_be_revised_again() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    assert _revise(instance, "revoke")["ok"]
    before = _snapshot(instance)

    for action in ("revoke", "replace"):
        result = _revise(instance, action)
        _assert_refused_without_writing(instance, before, result, "scene_not_open")


def test_an_adventure_scene_cannot_be_revised() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    scene = _scene(instance)
    scene["occurrence_id"] = "adventure:negotiation"
    scene["source"] = "adventure"
    scene["id"] = "negotiation"
    before = _snapshot(instance)

    for action in ("revoke", "replace"):
        result = _revise(instance, action)
        _assert_refused_without_writing(instance, before, result, "scene_not_random")


def test_occurrence_and_operator_are_required() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    before = _snapshot(instance)

    missing_occurrence = _revise(instance, "revoke", occurrence_id="")
    _assert_refused_without_writing(
        instance, before, missing_occurrence, "occurrence_required",
    )
    missing_operator = _revise(instance, "revoke", operator="")
    _assert_refused_without_writing(
        instance, before, missing_operator, "operator_required",
    )


# ----------------------------------------------------------------------
# N6：权限边界
# ----------------------------------------------------------------------


class _Rule:
    template = "dnd2024_srd"
    rule_id = "dnd2024_srd"


class _Description:
    def to_dict(self) -> dict:
        return {}


class _Registry:
    def resolve(self, template: str) -> Dnd2024Runtime:
        return RUNTIME

    def describe(self, template: str) -> _Description:
        return _Description()


def _gameplay_dependencies(instance):
    async def save(_instance) -> None:
        return None

    return ruleset_gameplay.RulesetGameplayDependencies(
        get_instance=lambda _key: instance,
        parse_game_key=lambda game_key: ("test", game_key, "bot"),
        load_rule_for_game=lambda _instance: _Rule(),
        ruleset_registry=_Registry(),
        resolve_adventure_binding=lambda *args, **kwargs: {},
        save_instance=save,
        apply_memory_delta=None,
    )


@pytest.mark.asyncio
async def test_the_generic_intent_endpoint_refuses_all_three() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    occurrence = _scene(instance)["occurrence_id"]
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    dependencies = _gameplay_dependencies(instance)
    game_key = "|".join(instance.game_key)
    before = _snapshot(instance)

    for intent_type in ("travel.resume", "scene.revoke", "scene.replace"):
        body = {
            "intent_id": f"generic-{intent_type}",
            "type": intent_type,
            "expected_version": version,
            "occurrence_id": occurrence,
        }
        result = await ruleset_gameplay.submit_intent(
            dependencies, game_key, "gm", True, body,
        )
        assert result["ok"] is False, result
        if intent_type == "travel.resume":
            assert result["error_code"] == "TRAVEL_REQUIRES_TRAVEL_ENDPOINT"
        else:
            assert "intent type is not supported" in str(result.get("error") or "")
    assert ruleset_runtime.read_state(instance).get("version") == before["version"]
    assert _scene(instance)["status"] == "open"


@pytest.mark.asyncio
async def test_available_actions_do_not_advertise_the_three() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)
    dependencies = _gameplay_dependencies(instance)
    game_key = "|".join(instance.game_key)

    for actor, is_gm in (("gm", True), ("u1", False)):
        intents = RUNTIME.available_intents(instance, actor)
        assert not ({str(item.get("type") or "") for item in intents} & FORBIDDEN_TYPES)

    result = await ruleset_gameplay.available_actions(
        dependencies, game_key, "gm", True,
    )
    assert result["ok"], result
    actions = result["available_actions"]
    assert not ({str(item.get("type") or "") for item in actions} & FORBIDDEN_TYPES)


@pytest.mark.asyncio
async def test_the_agent_tool_table_has_no_scene_revision_tool() -> None:
    called = []

    async def submit(*args):
        called.append(args)
        return {"ok": True}

    tools = gameplay_tools(GameplayToolDependencies(
        get_game=lambda _key: None,
        viewer_for=lambda _instance, _owner: None,
        submit_ruleset_intent=submit,
    ))
    names = {tool.name for tool in tools}
    assert "submit_ruleset_intent" in names
    assert not any(
        word in name for name in names for word in ("scene", "revoke", "replace")
    )
    assert called == []


def test_director_automatic_intents_never_emit_the_three() -> None:
    instance = _travel_instance("u1")
    _walk_to(instance, 80)

    automatic = RUNTIME.next_automatic_intent(instance)

    assert not isinstance(automatic, dict) or automatic.get("type") not in FORBIDDEN_TYPES


@pytest.mark.asyncio
async def test_scene_live_hands_the_gate_sync_to_the_commit(monkeypatch) -> None:
    """live 入口必须把域侧 gate 同步交给场景事务，与旅程 live 入口同款。"""

    from types import SimpleNamespace

    instance = _travel_instance("u1")
    saved: list = []

    async def save(target) -> None:
        saved.append(target)

    def follow(_instance) -> None:
        return None

    deps = ruleset_travel.TravelDependencies(
        map_dependencies=SimpleNamespace(
            parse_game_key=lambda key: key,
            get_instance=lambda _key: instance,
        ),
        load_rule_for_game=lambda _instance: SimpleNamespace(template="dnd2024"),
        ruleset_registry=SimpleNamespace(resolve=lambda _template: RUNTIME),
        save_instance=save,
        after_time_step=follow,
    )
    captured: dict = {}

    monkeypatch.setattr(
        ruleset_travel, "map_travel_context", lambda *_args, **_kwargs: None,
    )

    def fake_commit(instance, runtime, action, request, rng, travel=None, **kwargs):
        captured.update(kwargs)
        captured["action"] = action
        return {"ok": True}

    monkeypatch.setattr(ruleset_scene, "commit_scene_revision", fake_commit)

    result = await ruleset_scene.replace_live(
        deps, "g1", "gm", {"occurrence_id": "occ-1", "operator": "gm"},
    )

    assert result["ok"] is True
    assert captured["advance_adventure_world"] is follow
    assert captured["action"] == "replace"
    assert saved == [instance]
