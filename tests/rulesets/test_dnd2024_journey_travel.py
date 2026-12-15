"""J3：赶路是一个动作，不是一句叙述。

守四件事：

1. **起点只认世界真相。** `actor:<uid>.location` 决定从哪出发；没有就拒绝，
   而不是让客户端声明「我已在城门口」。
2. **一次 travel 写整个队伍。** 只写发起者会让「队伍在哪」失去单值，
   随后闸门按一个不存在的位置掷。
3. **段数按旅行日。** 跨午夜 + 1，短途也有一段；拆成两段短途是两段路。
4. **失败不留下半次旅行。** 时钟、位置、process、journey 要么都写，要么都不写。
"""

from __future__ import annotations

import random

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.engine.travel_graph import MAX_EDGE_ENDPOINT_CHARS, TravelGraphError, parse_network
from src.engine.world_legality import actor_location_fact_key
from src.engine.world_state import (
    WorldStateError,
    apply_world_ops,
    clock_to_minutes,
    world_clock,
)
from src.rulesets.dnd2024.encounters import EncounterTable
from src.rulesets.dnd2024.encounters.rhythm import EncounterTrace, PartyPulse
from src.rulesets.dnd2024.exploration.journey import journey_segments, roll_leg
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_travel

RUNTIME = Dnd2024Runtime()


def _network():
    """A line with a spur, so "unreachable" and "unknown" stay distinguishable."""

    return parse_network(
        ["pier", "beacon", "mill", "isle"],
        [
            {"from_ref": "pier", "to_ref": "beacon", "miles": 3, "surface": "road"},
            {"from_ref": "beacon", "to_ref": "mill", "miles": 12, "surface": "road"},
            {"from_ref": "mill", "to_ref": "isle", "miles": 6, "surface": "trackless"},
        ],
        require_connected=False,
    )


def _map(markers=None) -> dict:
    """What the composition root hands in: topology + markers, nothing else."""

    return {"network": _network(), "markers": markers or {}}


def _instance(*uids: str, at: str = "pier") -> GameInstance:
    instance = GameInstance(
        game_key=("test", "j3-travel", "bot"),
        world_id="lantern_harbor",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    for uid in uids:
        instance.players[uid] = {
            "character_name": uid,
            "character_sheet": {"ruleset_character": {"build": {"level": 1}}},
        }
    ruleset_runtime.replace_binding(instance, {"id": "core:dnd2024"})
    if at:
        apply_world_ops(instance, [
            {"op": "set_fact", "key": actor_location_fact_key(uid), "value": at}
            for uid in uids
        ])
    return instance


def _at_clock(instance: GameInstance, total_minutes: int) -> None:
    """Move the world clock without going through a travel."""

    apply_world_ops(instance, [{"op": "advance_time", "minutes": total_minutes}])


def _intent(destination: str = "beacon", **extra):
    return {
        "intent_id": "travel-1",
        "type": "exploration.travel",
        "submitted_by": "u1",
        "actor_id": "player:u1",
        "expected_version": 0,
        "destination": destination,
        **extra,
    }


class _NoIncidents:
    """No segment triggers, so the road is quiet for the whole walk.

    The clock assertions below are exact (``before + 60``), and a hit would now
    stop the walk where it happened -- the clock would advance to that minute
    instead of to the destination.  ``random`` returns 1.0, above any chance the
    gate can produce, so no segment triggers; ``randint`` answers 89, the
    ``empty_road`` row of the shipped table, which costs no time and writes no
    fact.  A test that wants a road incident scripts one.
    """

    def random(self) -> float:
        return 1.0

    def randint(self, minimum: int, maximum: int) -> int:
        return 89


def _travel(instance, **extra):
    return ruleset_travel.commit_travel(
        instance, RUNTIME, _intent(**extra), _NoIncidents(), _map(),
    )


def _location(instance: GameInstance, uid: str) -> str:
    fact = (instance.world_state.get("facts") or {}).get(actor_location_fact_key(uid)) or {}
    return str(fact.get("value") or "")


# ----------------------------------------------------------------------
# segments
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    ("start", "minutes", "expected"),
    [
        (0, 60, 1),            # 一小时差事也是一段
        (0, 1439, 1),          # 差一分钟满一天，仍是一段
        (1320, 240, 2),        # 22:00 走 4 小时，跨一个午夜
        (480, 2880, 3),        # 08:00 走 48 小时，跨两个午夜
        (0, 0, 1),             # 原地：仍算一段，由 already_there 拦住
    ],
)
def test_segments_count_travel_days(start: int, minutes: int, expected: int) -> None:
    assert journey_segments(start, minutes) == expected


# ----------------------------------------------------------------------
# happy path
# ----------------------------------------------------------------------

def test_one_leg_moves_clock_and_party() -> None:
    instance = _instance("u1", "u2")
    before = clock_to_minutes(world_clock(instance.world_state))

    result = _travel(instance)

    assert result["ok"], result
    assert clock_to_minutes(world_clock(instance.world_state)) == before + 60
    assert _location(instance, "u1") == "beacon"
    # 队伍是一起走的：只写发起者会让闸门按一个不存在的位置掷。
    assert _location(instance, "u2") == "beacon"
    assert result["journey"]["segments"] == 1


def test_crossing_midnight_is_two_segments() -> None:
    instance = _instance("u1")
    _at_clock(instance, 1320)

    result = _travel(instance, destination="mill")

    assert result["ok"], result
    assert result["journey"]["segments"] == 2
    assert clock_to_minutes(world_clock(instance.world_state)) == 1320 + 300


def test_spur_costs_each_surface_separately() -> None:
    instance = _instance("u1")

    result = _travel(instance, destination="isle")

    assert result["ok"], result
    # 21 英里：12 官道（240 分）+ 6 无路（240 分）+ 3 官道（60 分）= 540 行军分钟。
    # 540 分钟是 9 小时，超过一个行军日，所以旅程要插入一次 16 小时营地（960），
    # 时钟停在 1500，并因此跨过一个午夜成为 2 段。
    assert clock_to_minutes(world_clock(instance.world_state)) == 1500
    assert result["journey"]["segments"] == 2
    assert _location(instance, "u1") == "isle"


def test_six_day_walk_crosses_six_segments() -> None:
    # 144 英里官道 normal = 48 小时行军 = 6 个行军日。时钟一次跳不过一天，
    # 所以这次推进必须由 advance_game_time 分片完成（它自己按 MAX 切）。
    network = parse_network(
        ["pier", "far"],
        [{"from_ref": "pier", "to_ref": "far", "miles": 144, "surface": "road"}],
    )
    instance = _instance("u1")

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("far"), _NoIncidents(), {"network": network},
    )

    assert result["ok"], result
    # 48 小时行军 + 5 次营地 = 7680 分钟旅程。旧口径只推 2880（48 小时），
    # 于是「六天路程」只跨两个午夜、只掷 3 次——这正是 J9 要修的频率低估。
    assert clock_to_minutes(world_clock(instance.world_state)) == 7680
    assert result["journey"]["segments"] == 6
    assert _location(instance, "u1") == "far"


def test_process_is_registered_and_completed() -> None:
    instance = _instance("u1")

    assert _travel(instance)["ok"]

    processes = instance.world_state.get("processes") or {}
    process = next(iter(processes.values()))
    assert process["kind"] == "party_travel"
    assert process["status"] == "completed"
    assert process["location"] == "pier"
    assert process["participants"] == ["u1"]


def test_destination_marker_reaches_the_journey() -> None:
    instance = _instance("u1")

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent(), _NoIncidents(), _map({"beacon": "story"}),
    )

    assert result["ok"], result
    assert result["journey"]["destination"] == "story"
    assert ruleset_runtime.state(instance)["journey"]["destination"] == "story"


# ----------------------------------------------------------------------
# refusals
# ----------------------------------------------------------------------

def test_no_location_fact_is_refused() -> None:
    instance = _instance("u1", at="")

    result = _travel(instance)

    assert not result["ok"]
    assert "no_known_location" in result["error"]
    # 拒绝不能留下痕迹：时钟、位置、process 都不该出现。
    assert clock_to_minutes(world_clock(instance.world_state)) == 0
    assert not (instance.world_state.get("processes") or {})


def test_unknown_destination_is_refused() -> None:
    instance = _instance("u1")

    result = _travel(instance, destination="atlantis")

    assert not result["ok"]
    assert "unknown_location" in result["error"]


def test_disconnected_destination_is_no_route() -> None:
    # 两个节点都在图上，但之间没有边：这是「地图确实没通路」，
    # 与「目的地根本不存在」必须给出不同的拒绝码。
    network = parse_network(["pier", "isle"], [], require_connected=False)
    instance = _instance("u1")

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("isle"), random.Random(0),
        {"network": network},
    )

    assert not result["ok"]
    assert "no_route" in result["error"]


def test_already_there_is_refused() -> None:
    instance = _instance("u1")

    result = _travel(instance, destination="pier")

    assert not result["ok"]
    assert "already_there" in result["error"]


def test_boat_has_no_speed_to_invent() -> None:
    instance = _instance("u1")

    result = _travel(instance, transport="boat")

    assert not result["ok"]
    assert "transport_unsupported" in result["error"]


def test_travel_is_refused_in_combat() -> None:
    instance = _instance("u1")
    state = ruleset_runtime.read_state(instance)
    state["combat"] = {"status": "active"}
    ruleset_runtime.replace_state(instance, state)

    result = _travel(instance)

    assert not result["ok"]
    assert "no active combat" in result["error"]


def test_missing_map_is_refused() -> None:
    instance = _instance("u1")

    result = ruleset_travel.commit_travel(instance, RUNTIME, _intent(), random.Random(0), None)

    assert not result["ok"]
    assert "travel_unavailable" in result["error"]


def test_someone_else_cannot_walk_for_you() -> None:
    instance = _instance("u1", "u2")
    intent = _intent()
    intent["submitted_by"] = "u2"

    result = ruleset_travel.commit_travel(instance, RUNTIME, intent, random.Random(0), _map())

    assert not result["ok"]
    assert "own character" in result["error"]


# ----------------------------------------------------------------------
# replay and rollback
# ----------------------------------------------------------------------

def test_replay_does_not_walk_twice() -> None:
    instance = _instance("u1")

    first = _travel(instance)
    assert first["ok"], first
    after_first = clock_to_minutes(world_clock(instance.world_state))

    second = _travel(instance)

    assert second["ok"], second
    assert second.get("replayed") is True
    assert clock_to_minutes(world_clock(instance.world_state)) == after_first
    # 账本里只有一次旅行，不是两次。
    assert len(ruleset_runtime.event_ledger(instance)) == 1


def test_failure_leaves_no_half_journey(monkeypatch: pytest.MonkeyPatch) -> None:
    instance = _instance("u1")
    before_clock = clock_to_minutes(world_clock(instance.world_state))
    before_state = ruleset_runtime.state(instance)

    def explode(*_args, **_kwargs):
        raise RuntimeError("clock is on fire")

    monkeypatch.setattr(ruleset_travel, "advance_game_time", explode)

    with pytest.raises(RuntimeError):
        _travel(instance)

    assert clock_to_minutes(world_clock(instance.world_state)) == before_clock
    assert not (instance.world_state.get("processes") or {})
    assert _location(instance, "u1") == "pier"
    assert "journey" not in before_state
    assert "journey" not in ruleset_runtime.state(instance)


# ----------------------------------------------------------------------
# the gate, once per segment (J4)
# ----------------------------------------------------------------------

class _Scripted:
    """A gate that answers with a fixed sequence of ``random()`` values.

    Raises when the gate rolls more often than the test scripted: a guard that
    silently starts consuming randomness is exactly the bug these cases exist
    to catch.
    """

    def __init__(self, *values: float) -> None:
        self._values = list(values)
        self.calls = 0

    def random(self) -> float:
        self.calls += 1
        if not self._values:
            raise AssertionError("the gate rolled more times than the test scripted")
        return self._values.pop(0)


def _pulse(size: int = 1, hp_ratio: float = 1.0, downed: int = 0) -> PartyPulse:
    return PartyPulse(size=size, hp_ratio=hp_ratio, downed=downed, levels=(1,) * size)


def test_a_quiet_road_still_counts_as_asked() -> None:
    rng = _Scripted(0.99, 0.99)

    result = roll_leg(_pulse(), EncounterTrace(), rng, segments=2, table=_scenes())

    # 不命中也要推进 rolled，否则下一拍会把同一条路再问一遍。
    assert (result.rolled, result.triggered, result.halt) == (2, 0, None)


def test_a_running_fight_stops_the_gate_before_the_dice() -> None:
    rng = _Road([], [])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=3,
        combat_status="active", table=_scenes(),
    )

    assert (result.rolled, result.triggered, result.halt) == (0, 0, None)
    assert rng.gate_calls == 0
    assert rng.event_calls == 0


def test_a_pending_request_stops_the_gate_before_the_dice() -> None:
    rng = _Road([], [])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=3,
        request_status="pending", table=_scenes(),
    )

    assert (result.rolled, result.triggered, result.halt) == (0, 0, None)
    assert rng.gate_calls == 0
    assert rng.event_calls == 0


def test_a_protected_arrival_spares_only_the_last_segment() -> None:
    rng = _Road([0.0], [11])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=2, destination="story",
        table=_scenes(), environment="forest",
    )

    # 第一段命中 → 最后一段是"到门口"，不再掷。
    assert (result.rolled, result.triggered) == (1, 1)
    assert rng.gate_calls == 1


def test_a_quiet_walk_to_the_door_still_rolls() -> None:
    rng = _Road([0.99, 0.0], [11])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=2, destination="story",
        table=_scenes(), environment="forest",
    )

    # 一路无事走到剧情门口，那恰恰是最后一个该掷的地方。
    assert (result.rolled, result.triggered) == (2, 1)
    assert result.halt is not None
    assert result.trigger is not None
    assert result.trigger["segment"] == 1


def test_no_segments_means_no_road() -> None:
    rng = _Road([], [])

    result = roll_leg(_pulse(), EncounterTrace(), rng, segments=0, table=_scenes())

    assert (result.rolled, result.triggered, result.halt) == (0, 0, None)
    assert rng.gate_calls == 0


# ----------------------------------------------------------------------
# one d100, one scene, and the walk stops there (S10)
# ----------------------------------------------------------------------

class _Road:
    """Gate draws and d100 draws counted apart.

    Separate counters are the point: "the gate rolled twice" and "the table rolled
    twice" are different bugs, and one call count cannot tell them apart.
    """

    def __init__(self, gate: list[float], d100: list[int] | None = None) -> None:
        self._gate = list(gate)
        self._d100 = list(d100 or [])
        self.gate_calls = 0
        self.event_calls = 0

    def random(self) -> float:
        self.gate_calls += 1
        if not self._gate:
            raise AssertionError("the gate rolled more times than the test scripted")
        return self._gate.pop(0)

    def randint(self, minimum: int, maximum: int) -> int:
        self.event_calls += 1
        if not self._d100:
            raise AssertionError("the road rolled a d100 the test did not script")
        return self._d100.pop(0)


def _scenes(minutes: int = 240) -> EncounterTable:
    """Two rows: one costs time and writes a fact, one brings deer."""

    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "test_scenes",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": [
            {
                "roll": [1, 50],
                "id": "ford_washed_out",
                "premise": "The ford is gone.",
                "minutes": minutes,
                "outcomes": [{"type": "world_op", "op": {
                    "op": "set_fact", "key": "road.ford_washed_out", "value": True,
                }}],
            },
            {
                "roll": [51, 100],
                "id": "deer_crossing",
                "premise": "A doe steps out of the fern.",
                "present": [{"creature": "deer", "dice": "2d6"}],
            },
        ]}},
    })


def test_a_quiet_segment_rolls_no_d100() -> None:
    rng = _Road([0.99], [11])

    result = roll_leg(_pulse(), EncounterTrace(), rng, segments=1, table=_scenes())

    assert (result.rolled, result.triggered) == (1, 0)
    assert result.halt is None
    assert rng.event_calls == 0, "no gate yes means no d100 at all"


def test_one_roll_opens_one_scene_and_stops_the_walk() -> None:
    rng = _Road([0.0], [11])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=3,
        table=_scenes(), environment="forest",
    )

    assert (result.rolled, result.triggered) == (1, 1)
    assert rng.gate_calls == 1
    assert rng.event_calls == 1
    assert result.halt is not None
    assert result.halt["scene"]["id"] == "ford_washed_out"
    assert result.halt["scene"]["premise"] == "The ford is gone."
    assert result.trigger is not None
    assert result.trigger["segment"] == 0


def test_the_scene_costs_time_but_the_stop_does_not_charge_it() -> None:
    # 两次 ``random()``：闸门一次，段内取点一次（好让停点落在段中间）。
    rng = _Road([0.0, 0.5], [11])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=1,
        table=_scenes(), environment="forest", total_minutes=600,
    )

    assert result.halt is not None
    # 时长在回执上，不在场景块里：停点还没结算任何东西。
    assert result.scene_minutes == 240
    assert "minutes" not in result.halt["scene"]
    assert result.world_ops == (
        {"op": "set_fact", "key": "road.ford_washed_out", "value": True},
    )
    assert result.halt["remaining_minutes"] > 0


def test_a_row_with_nobody_in_it_still_stops_the_walk() -> None:
    rng = _Road([0.0], [11])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=1,
        table=_scenes(), environment="forest",
    )

    assert result.halt is not None
    assert result.halt["scene"]["present"] == []
    assert result.halt["scene"]["status"] == "open"


def test_a_table_that_cannot_answer_opens_no_scene() -> None:
    """没有表就没有场景（GAP）：闸门说了"有"，内容却给不出行，路继续走。"""

    rng = _Road([0.0], [])

    result = roll_leg(_pulse(), EncounterTrace(), rng, segments=1, table=None)

    assert (result.rolled, result.triggered, result.halt) == (1, 0, None)
    assert rng.event_calls == 0


def test_the_scene_minutes_ride_on_the_receipt() -> None:
    instance = _instance("u1")
    before = clock_to_minutes(world_clock(instance.world_state))

    # 80 是内置表里 ``ford_washed_out`` 那一格（78–83），这张表里唯一带 ``minutes`` 的行。
    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent(), _Road([0.0, 0.5], [80]), _map(),
    )

    assert result["ok"], result
    assert result["journey"]["halt"] is not None
    # 时钟只走到事发那一刻，场景的 240 分钟留到 resume 再结算。
    scene_minutes = int(result["travel"]["scene_minutes"])
    assert scene_minutes > 0
    walked = int(result["travel"]["minutes"])
    assert clock_to_minutes(world_clock(instance.world_state)) == before + walked
    # 停在 pier→beacon 之间：位置仍是"最后经过的节点"，不是编造的路上地点。
    assert result["journey"]["halt"]["at_ref"] == "pier"
    assert _location(instance, "u1") == "pier"


def test_the_scene_and_its_writes_reach_the_ledger() -> None:
    instance = _instance("u1")

    assert ruleset_travel.commit_travel(
        instance, RUNTIME, _intent(), _Road([0.0, 0.5], [80]), _map(),
    )["ok"]

    record = next(
        event
        for batch in ruleset_runtime.event_ledger(instance)
        for event in batch.get("events") or []
        if event.get("type") == "dnd2024.travel.completed"
    )
    scene = record["halt"]["scene"]
    assert scene["id"] == "ford_washed_out"
    assert scene["premise"].startswith("The ford is gone.")
    assert scene["status"] == "open"
    assert record["scene_minutes"] == 240
    # 场景块不宣称已经发生的事：代价与写入在回执上。
    assert "minutes" not in scene and "ops" not in scene
    facts = instance.world_state.get("facts") or {}
    for op in record["world_ops"]:
        assert facts[op["key"]]["value"] == op["value"]


def test_a_bad_scene_op_leaves_no_half_journey(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """内容写错时，时钟、位置、process、journey 都不许动。

    坏 op 由写入口在干跑时拒绝，而干跑发生在 ``start_process`` 之前：否则
    时钟已经走了、冒险进度也跟过了，回滚只能还原世界，还原不了另一半。
    """

    bad = EncounterTable.from_entity({
        "kind": "event_table",
        "id": "bad_scenes",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": [{
            "roll": [1, 100],
            "id": "broken",
            "premise": "Something the world cannot do.",
            "outcomes": [{"type": "world_op", "op": {
                "op": "remove_fact", "key": "road.never_written",
            }}],
        }]}},
    })
    monkeypatch.setattr(
        "src.rulesets.dnd2024.exploration.event_tables.load_event_table",
        lambda *_args, **_kwargs: bad,
    )
    instance = _instance("u1")
    before_clock = clock_to_minutes(world_clock(instance.world_state))

    with pytest.raises(WorldStateError):
        ruleset_travel.commit_travel(
            instance, RUNTIME, _intent(), _Road([0.0, 0.5], [50]), _map(),
        )

    assert clock_to_minutes(world_clock(instance.world_state)) == before_clock
    assert not (instance.world_state.get("processes") or {})
    assert _location(instance, "u1") == "pier"
    assert "journey" not in ruleset_runtime.state(instance)


def test_an_endpoint_too_long_to_remember_is_refused_at_load() -> None:
    # 走过的路存成一条 ``edge:<a>:<b>`` 世界事实，而事实键最长 120 字符。
    # 更长的端点名会在第一次旅行写事实时抛，所以装载期就要拒绝——作者此刻
    # 还能改，玩家撞上时只能看到一个 500。
    too_long = "x" * (MAX_EDGE_ENDPOINT_CHARS + 1)

    with pytest.raises(TravelGraphError) as exc:
        parse_network(
            ["pier", too_long],
            [{"from_ref": "pier", "to_ref": too_long, "miles": 3, "surface": "road"}],
        )

    assert exc.value.code == "edge_endpoint_too_long"
    assert exc.value.detail["limit"] == MAX_EDGE_ENDPOINT_CHARS


def test_an_endpoint_at_the_limit_still_parses() -> None:
    # 上限是"刚好存得下"的那条线，不是"差不多就行"。
    at_limit = "x" * MAX_EDGE_ENDPOINT_CHARS

    network = parse_network(
        ["pier", at_limit],
        [{"from_ref": "pier", "to_ref": at_limit, "miles": 3, "surface": "road"}],
    )

    assert network.edge_between("pier", at_limit) is not None


# ----------------------------------------------------------------------
# a preset owns its segment, and only its segment (S10 §4.5)
# ----------------------------------------------------------------------

def _preset(at_ref: str = "ridge", *, minutes: int = 0, **raw: object) -> dict:
    """One Adventure preset waiting at a road node.

    ``at_ref`` is the marker the party walks past; the scene is premise-only
    because a preset's cast stays in its authored prose (S10 §4.5).
    """

    return {
        "occurrence_id": "adventure:lanterns:n_shrine",
        "source": "adventure:n_shrine",
        "at_ref": at_ref,
        "scene": {
            "id": "n_shrine",
            "premise": "The shrine waits under the mist.",
            "present": [],
            "minutes": minutes,
            "ops": [],
        },
        **raw,
    }


def test_a_preset_segment_asks_the_road_nothing() -> None:
    rng = _Road([], [])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=2,
        table=_scenes(), environment="forest", total_minutes=2880,
        nodes=("start", "ridge", "end"), node_minutes=(0, 700, 2880),
        scheduled=(_preset(),),
    )

    # 预设压住的这一段既不问闸门也不掷 d100：不是"掷了再丢"。
    assert (rng.gate_calls, rng.event_calls) == (0, 0)
    assert (result.rolled, result.triggered) == (1, 1)
    assert result.trigger is None, "a preset is not a random answer, so it has no draw"
    assert result.halt is not None
    assert result.halt["at"] == 700
    assert result.halt["at_ref"] == "ridge"


def test_a_preset_opens_the_same_open_scene_a_row_does() -> None:
    rng = _Road([], [])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=1,
        table=_scenes(), environment="forest", total_minutes=600,
        nodes=("start", "ridge"), node_minutes=(0, 300),
        scheduled=(_preset(minutes=45),),
    )

    scene = result.halt["scene"]
    assert scene["status"] == "open"
    assert scene["id"] == "n_shrine"
    assert scene["source"] == "adventure:n_shrine"
    assert scene["premise"] == "The shrine waits under the mist."
    assert scene["present"] == []
    # 场景自身耗时在回执上，停点不结算任何东西。
    assert result.scene_minutes == 45
    assert "minutes" not in scene


def test_a_preset_on_another_road_silences_nothing() -> None:
    # 闸门一次、段内取点一次：随机场景会把两处都问到。
    rng = _Road([0.0, 0.5], [11])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=1,
        table=_scenes(), environment="forest", total_minutes=600,
        nodes=("start", "end"), node_minutes=(0, 600),
        scheduled=(_preset(),),
    )

    # 站在别的路上的预设不是这一程的承诺：闸门照问，d100 照掷。
    assert rng.event_calls == 1
    assert result.halt["scene"]["id"] == "ford_washed_out"


def test_only_the_segment_holding_the_preset_is_spared() -> None:
    rng = _Road([0.99], [])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=3,
        table=_scenes(), environment="forest", total_minutes=4320,
        nodes=("start", "ridge", "end"), node_minutes=(0, 2000, 4320),
        scheduled=(_preset(),),
    )

    # 第一段仍问了一次（安静），第二段才是预设。
    assert rng.gate_calls == 1
    assert rng.event_calls == 0
    assert (result.rolled, result.triggered) == (2, 1)
    assert result.halt["at"] == 2000


def test_an_explicit_segment_needs_no_road_node() -> None:
    rng = _Road([], [])

    result = roll_leg(
        _pulse(), EncounterTrace(), rng, segments=3,
        table=_scenes(), environment="forest", total_minutes=4320,
        nodes=("start", "end"), node_minutes=(0, 4320),
        scheduled=(_preset(segment=0),),
    )

    assert (rng.gate_calls, rng.event_calls) == (0, 0)
    assert (result.rolled, result.triggered) == (1, 1)


def test_a_preset_handed_in_with_the_map_reaches_the_stop() -> None:
    """The seam in one walk: injected parts -> context -> the halt.

    ``scheduled`` rides in the same mapping as the map and the markers, which is
    the only place the composition root can put it; nothing between here and
    ``roll_leg`` is allowed to drop it.
    """

    instance = _instance("u1")
    rng = _Road([], [])

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent(destination="mill"), rng,
        {**_map(), "scheduled": [_preset(at_ref="beacon")]},
    )

    assert result["ok"] is True
    assert (rng.gate_calls, rng.event_calls) == (0, 0)
    journey = ruleset_runtime.state(instance)["journey"]
    assert journey["halt"]["scene"]["id"] == "n_shrine"
    assert journey["halt"]["scene"]["status"] == "open"
    assert journey["halt"]["at_ref"] == "beacon"
    # 到 "beacon" 就停下，剩下的路还在：停点不是终点。
    assert journey["halt"]["remaining_minutes"] > 0
