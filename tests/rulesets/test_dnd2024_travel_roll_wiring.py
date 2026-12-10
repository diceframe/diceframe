"""J4：掷在旅行事务里，写进权威状态，由 director 消费。

这一层守的是接线，不是判据（判据在 ``rhythm`` 与 ``roll_leg`` 的用例里）：

1. **一次旅行掷满，结果进事件与状态。** 事件里的 ``rolled`` / ``triggered``
   不是给人看的摘要，是 reducer 写 ``journey`` 的唯一来源。
2. **``hit`` 只留最早一段，且形状受控。** 事件可被外部直接构造，一个越界的
   ``segment`` 或字符串 ``danger`` 不许进权威状态。
3. **``hit`` 在落成待确认请求时被消费。** 不清的话，GM 拒绝后下一拍会再问
   同一场。
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.travel_graph import parse_network
from src.rulesets.events import EventBatchError

from tests.rulesets.test_dnd2024_journey_travel import (
    RUNTIME,
    _instance,
    _intent,
    _map,
    _network,
)


class _Always:
    """A gate that always answers the same ``random()`` value.

    ``randint`` is the road-event roll, which J5 added to quiet segments. These
    cases are about the gate and the ledger, so the event roll is pinned to the
    last row (``empty_road``: no time, no writes) instead of being scripted.
    """

    def __init__(self, value: float) -> None:
        self.value = value
        self.calls = 0

    def random(self) -> float:
        self.calls += 1
        return self.value

    def randint(self, minimum: int, maximum: int) -> int:
        return maximum


def _two_day_network():
    """48 hours of road: six travel days once camps are counted, six rolls."""

    return parse_network(
        ["pier", "far"],
        [{"from_ref": "pier", "to_ref": "far", "miles": 144, "surface": "road"}],
    )


def test_the_walk_records_every_roll() -> None:
    from src.webui.services import ruleset_travel

    instance = _instance("u1")
    rng = _Always(0.0)

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("far"), rng, {"network": _two_day_network()},
    )

    assert result["ok"], result
    # 计划是六段，但第一段就命中：旅程停在那里，后面的段没有发生。
    assert result["journey"]["segments"] == 6
    assert result["journey"]["rolled"] == 1
    assert result["journey"]["triggered"] == 1
    # 一次闸门 + 一次段内取点。命中之后的段不掷。
    assert rng.calls == 2

    journey = ruleset_runtime.state(instance)["journey"]
    assert (journey["rolled"], journey["triggered"]) == (1, 1)
    assert journey["hit"]["segment"] == 0
    assert set(journey["hit"]) == {
        "segment", "danger", "chance", "roll", "reason", "at", "at_ref",
    }


def test_a_quiet_walk_leaves_no_hit() -> None:
    from src.webui.services import ruleset_travel

    instance = _instance("u1")
    rng = _Always(0.99)

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("far"), rng, {"network": _two_day_network()},
    )

    assert result["ok"], result
    journey = ruleset_runtime.state(instance)["journey"]
    # 不命中也要推进 rolled，否则下一拍会把同一条路再问一遍。
    assert (journey["rolled"], journey["triggered"]) == (6, 0)
    assert "hit" not in journey


def test_a_hit_outside_the_rolls_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("beacon"), _Always(0.0),
        travel={
            "network": _network(), "origin": "pier",
            "start_minutes": 0, "markers": {},
        },
    )
    assert resolved["ok"], resolved
    batch = resolved["event_batch"]
    event = next(
        item for item in batch["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    event["hit"] = {
        "segment": 99, "danger": 0.3, "chance": 0.4,
        "roll": 0.1, "reason": "danger",
    }

    with pytest.raises(EventBatchError):
        RUNTIME.apply_event_batch(instance, batch)


def test_a_hit_with_a_string_number_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("beacon"), _Always(0.0),
        travel={
            "network": _network(), "origin": "pier",
            "start_minutes": 0, "markers": {},
        },
    )
    assert resolved["ok"], resolved
    batch = resolved["event_batch"]
    event = next(
        item for item in batch["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    event["hit"] = {
        "segment": 0, "danger": "very", "chance": 0.4,
        "roll": 0.1, "reason": "danger",
    }

    with pytest.raises(EventBatchError):
        RUNTIME.apply_event_batch(instance, batch)


def test_a_pending_request_spends_the_hit() -> None:
    from src.webui.services import ruleset_travel

    instance = _instance("u1")
    assert ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("beacon"), _Always(0.0), _map(),
    )["ok"]
    assert "hit" in ruleset_runtime.state(instance)["journey"]

    assert RUNTIME.apply_narrative_combat_signal(instance, "start", {})

    state = ruleset_runtime.state(instance)
    assert state["encounter_request"]["status"] == "pending"
    # 请求一旦 pending，这段路的判定就兑现了；留着 hit 会在 GM 拒绝后重问。
    assert "hit" not in state["journey"]
