"""S10 后续：`again` 的真实消费者（`journey.seen`）。

守五件事：

1. **第二次遇到同一行**用 `again.premise` / `again.present` 开场，present
   仍按行内骰子掷出只数；`id` / `minutes` / `outcomes` / `when` 继承行本身。
2. **没有 `again` 的行**即使见过也不变；`seen` 的缺省/脏值按空处理。
3. **真实走**：随机场景打开时把行 id 写入 `journey.seen`；续走的
   `travel.completed` 保留它；下一次掷到同一行打开第二幕。
4. **GM 替换**：排除当前行不变；替换打开的新行进 `seen`；抽到已见过的行
   同样用第二幕。重放账本不重掷，`journey`（含 `seen`）与当时一致。
5. **边界**：Adventure 预设不进入 `seen`；预览读取 `seen` 但不写状态。
"""

from __future__ import annotations

from copy import deepcopy

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.encounters import EncounterTable
from src.rulesets.dnd2024.encounters.events import (
    sample_encounter,
    sample_event,
    sample_event_for,
    sample_replacement,
)
from src.rulesets.dnd2024.exploration.journey import remember_seen_row, seen_row_ids
from src.rulesets.dnd2024.exploration.journey_preview import preview_journey
from src.webui.services import ruleset_scene, ruleset_travel

from tests.rulesets.test_dnd2024_journey_travel import RUNTIME, _instance
from tests.rulesets.test_dnd2024_travel_halt import _Quiet, _Scripted, _line

TRAVEL = {"network": _line(), "markers": {}, "environment": "forest"}
WOLF_FIRST = "A carcass has dragged them out of the treeline"
WOLF_AGAIN = "The pack has a leader now, and it is not a wolf."
GOBLIN_AGAIN = "They found someone to give the orders."


class _Dice:
    """A d100 / dice source that fails loudly when asked for more than scripted."""

    def __init__(self, *values: int) -> None:
        self.values = list(values)
        self.calls = 0

    def randint(self, minimum: int, maximum: int) -> int:
        self.calls += 1
        if not self.values:
            raise AssertionError("sampling rolled more dice than scripted")
        value = self.values.pop(0)
        assert minimum <= value <= maximum, (value, minimum, maximum)
        return value

    def random(self) -> float:
        raise AssertionError("scene sampling never asks for a float")


def _table() -> EncounterTable:
    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "again_rows",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": [
            {
                "roll": [1, 40], "id": "wolves",
                "premise": "Wolves circle the kill.",
                "minutes": 30,
                "outcomes": [{"type": "world_op", "op": {
                    "op": "set_fact", "key": "road.wolves_seen", "value": True,
                }}],
                "present": [{"creature": "wolf", "dice": "2d4"}],
                "again": {
                    "premise": "The pack has a dire leader now.",
                    "present": [
                        {"creature": "dire-wolf", "dice": "1"},
                        {"creature": "wolf", "dice": "2d4"},
                    ],
                },
            },
            {
                "roll": [41, 70], "id": "deer",
                "premise": "Deer cross the road.",
                "present": [{"creature": "deer", "dice": "2d6"}],
            },
            {"roll": [71, 100], "id": "shrine", "premise": "A dry shrine."},
        ]}},
    })


def _travel(instance, destination: str, rng, intent_id: str):
    intent = {
        "intent_id": intent_id,
        "type": "exploration.travel",
        "submitted_by": "u1",
        "actor_id": "player:u1",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "destination": destination,
    }
    return ruleset_travel.commit_travel(instance, RUNTIME, intent, rng, TRAVEL)


def _scene(instance):
    return ruleset_runtime.state(instance)["journey"]["halt"]["scene"]


def _revoke(instance):
    return ruleset_scene.commit_scene_revision(
        instance, RUNTIME, "revoke",
        {"occurrence_id": _scene(instance)["occurrence_id"], "operator": "gm", "reason": ""},
        _Quiet(), TRAVEL,
    )


def _resume(instance, intent_id: str = "resume-1"):
    intent = {
        "intent_id": intent_id,
        "type": "travel.resume",
        "submitted_by": "gm",
        "actor_id": "player:u1",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
    }
    return ruleset_travel.commit_resume(instance, RUNTIME, intent, _Quiet(), TRAVEL)


def _revise(instance, rng):
    return ruleset_scene.commit_scene_revision(
        instance, RUNTIME, "replace",
        {"occurrence_id": _scene(instance)["occurrence_id"], "operator": "gm", "reason": ""},
        rng, TRAVEL,
    )


def _replay(instance):
    fresh = _instance("u1")
    for batch in ruleset_runtime.event_ledger(instance):
        RUNTIME.apply_event_batch(fresh, deepcopy(batch))
    return fresh


def _two_meetings():
    instance = _instance("u1")
    assert _travel(instance, "mill", _Scripted([0.0, 0.5], [5, 2, 3]), "travel-1")["ok"]
    assert _revoke(instance)["ok"]
    assert _resume(instance)["ok"]
    assert _travel(instance, "pier", _Scripted([0.0, 0.5], [5, 2, 3]), "travel-2")["ok"]
    return instance


# ----------------------------------------------------------------------
# N1 / N2 / N8：采样本身
# ----------------------------------------------------------------------


def test_a_second_meeting_uses_the_again_act_and_keeps_the_row_shape() -> None:
    table = _table()

    first_rng = _Dice(10, 2, 2)
    first = sample_encounter(table, "forest", "1-4", first_rng)
    assert first.id == "wolves"
    assert first.premise == "Wolves circle the kill."
    assert first.present == ({"creature_id": "wolf", "count": 4},)
    assert first.minutes == 30
    assert first.ops == ({"op": "set_fact", "key": "road.wolves_seen", "value": True},)
    assert first_rng.calls == 3

    second_rng = _Dice(10, 2, 3)
    again = sample_encounter(
        table, "forest", "1-4", second_rng, seen=("wolves",),
    )
    assert again.id == "wolves"
    assert again.premise == "The pack has a dire leader now."
    assert again.present == (
        {"creature_id": "dire-wolf", "count": 1},
        {"creature_id": "wolf", "count": 5},
    )
    assert again.minutes == first.minutes
    assert again.ops == first.ops
    assert again.when == first.when
    # d100 + wolf 2d4; the fixed dire-wolf count spends no randomness.
    assert second_rng.calls == 3

    # A different row in seen does not trigger this row's second act.
    other = sample_encounter(table, "forest", "1-4", _Dice(10, 1, 1), seen=("deer",))
    assert other.premise == "Wolves circle the kill."


def test_a_row_without_again_stays_the_same_when_seen() -> None:
    table = _table()

    seen_deer = sample_encounter(
        table, "forest", "1-4", _Dice(50, 1, 2), seen=("deer",),
    )
    assert seen_deer.id == "deer"
    assert seen_deer.premise == "Deer cross the road."
    assert seen_deer.present == ({"creature_id": "deer", "count": 3},)

    seen_shrine = sample_encounter(
        table, "forest", "1-4", _Dice(80), seen=("shrine",),
    )
    assert seen_shrine.id == "shrine"
    assert seen_shrine.premise == "A dry shrine."
    assert seen_shrine.present == ()


def test_sample_replacement_uses_again_and_still_excludes_the_current_row() -> None:
    table = _table()
    rng = _Dice(50, 10, 2, 3)  # 50 is the excluded deer; 10 is the seen wolves

    roll, scene = sample_replacement(
        table, "forest", "1-4", rng, exclude=("deer",), seen=("wolves",),
    )

    assert roll == 10
    assert rng.calls == 4
    assert scene.id == "wolves"
    assert scene.premise == "The pack has a dire leader now."
    assert scene.present == (
        {"creature_id": "dire-wolf", "count": 1},
        {"creature_id": "wolf", "count": 5},
    )


def test_sample_event_and_sample_event_for_pass_seen_through() -> None:
    table = _table()

    via_event = sample_event(table, "forest", "1-4", _Dice(10, 2, 3), seen=("wolves",))
    assert via_event.id == "wolves"
    assert via_event.premise == "The pack has a dire leader now."

    via_for = sample_event_for(
        table, [3], _Dice(10, 2, 3), environment="forest", seen=("wolves",),
    )
    assert via_for is not None
    assert via_for.id == "wolves"
    assert via_for.premise == "The pack has a dire leader now."


def test_seen_reads_missing_and_malformed_data_as_empty() -> None:
    assert seen_row_ids(None) == ()
    assert seen_row_ids({}) == ()
    assert seen_row_ids({"seen": "wolves"}) == ()
    assert seen_row_ids({"seen": ["wolves", "wolves", "", None, "deer", 3]}) == (
        "wolves", "deer",
    )

    journey = {"seen": ["wolves"]}
    remember_seen_row(journey, "wolves")
    remember_seen_row(journey, "deer")
    remember_seen_row(journey, "")
    remember_seen_row(None, "ignored")
    assert journey["seen"] == ["wolves", "deer"]


# ----------------------------------------------------------------------
# N3 / N4 / N6：真实走、续走与重放
# ----------------------------------------------------------------------


def test_a_real_walk_records_the_row_and_the_next_meeting_opens_the_second_act() -> None:
    instance = _instance("u1")

    first = _travel(instance, "mill", _Scripted([0.0, 0.5], [5, 2, 3]), "travel-1")
    assert first["ok"], first
    journey = ruleset_runtime.state(instance)["journey"]
    assert journey["seen"] == ["wolf_carcass"]
    first_scene = journey["halt"]["scene"]
    assert first_scene["id"] == "wolf_carcass"
    assert WOLF_FIRST in first_scene["premise"]
    assert first_scene["present"] == [{"creature_id": "wolf", "count": 5}]

    revoked = _revoke(instance)
    assert revoked["ok"], revoked
    resumed = _resume(instance)
    assert resumed["ok"], resumed
    # The quiet resume leg writes a new travel.completed: seen must survive it.
    assert ruleset_runtime.state(instance)["journey"]["halt"] is None
    assert ruleset_runtime.state(instance)["journey"]["seen"] == ["wolf_carcass"]

    second = _travel(instance, "pier", _Scripted([0.0, 0.5], [5, 2, 3]), "travel-2")
    assert second["ok"], second
    journey = ruleset_runtime.state(instance)["journey"]
    scene = journey["halt"]["scene"]
    assert scene["id"] == "wolf_carcass"
    assert scene["source"] == "random:wolf_carcass"
    assert scene["premise"] == WOLF_AGAIN + (
        " It came down out of the high ground for the carcass and stayed for the road."
    )
    assert scene["present"] == [
        {"creature_id": "dire-wolf", "count": 1},
        {"creature_id": "wolf", "count": 5},
    ]
    assert scene["occurrence_id"] != first_scene["occurrence_id"]
    assert journey["seen"] == ["wolf_carcass"]


def test_replaying_the_ledger_keeps_seen_and_the_second_act_without_rerolling() -> None:
    instance = _two_meetings()
    journey = deepcopy(ruleset_runtime.state(instance)["journey"])
    assert journey["seen"] == ["wolf_carcass"]
    assert WOLF_AGAIN in journey["halt"]["scene"]["premise"]

    replayed = _replay(instance)

    rebuilt = ruleset_runtime.state(replayed)
    assert rebuilt["journey"] == journey
    assert rebuilt["journey"]["seen"] == ["wolf_carcass"]
    assert rebuilt["journey"]["halt"]["scene"] == journey["halt"]["scene"]


def test_a_scheduled_preset_does_not_enter_seen() -> None:
    instance = _instance("u1")
    travel = {
        **TRAVEL,
        "scheduled": ({
            "at_ref": "beacon", "occurrence_id": "adventure:door",
            "source": "adventure", "id": "door",
            "premise": "A door stands in the road.", "present": [],
        },),
    }
    intent = {
        "intent_id": "travel-1", "type": "exploration.travel",
        "submitted_by": "u1", "actor_id": "player:u1",
        "expected_version": 0, "destination": "mill",
    }

    result = ruleset_travel.commit_travel(instance, RUNTIME, intent, _Quiet(), travel)

    assert result["ok"], result
    journey = ruleset_runtime.state(instance)["journey"]
    assert journey["halt"]["scene"]["source"] == "adventure"
    assert journey["seen"] == []


# ----------------------------------------------------------------------
# N5：GM 替换与 seen
# ----------------------------------------------------------------------


def test_a_gm_replacement_records_the_new_row_and_uses_again_for_a_seen_row() -> None:
    instance = _instance("u1")
    assert _travel(
        instance, "mill", _Scripted([0.0, 0.5], [23, 1, 1]), "travel-1",
    )["ok"]
    assert ruleset_runtime.state(instance)["journey"]["seen"] == ["goblin_patrol"]
    assert _revoke(instance)["ok"]
    assert _resume(instance)["ok"]
    assert _travel(
        instance, "pier", _Scripted([0.0, 0.5], [1, 1, 1]), "travel-2",
    )["ok"]
    assert ruleset_runtime.state(instance)["journey"]["seen"] == [
        "goblin_patrol", "deer_crossing",
    ]
    assert _scene(instance)["id"] == "deer_crossing"

    first = _revise(instance, _Dice(53, 1))
    assert first["ok"], first
    scene = _scene(instance)
    assert scene["id"] == "venomous_hiss"
    assert scene["present"] == [{"creature_id": "giant-venomous-snake", "count": 1}]
    assert ruleset_runtime.state(instance)["journey"]["seen"] == [
        "goblin_patrol", "deer_crossing", "venomous_hiss",
    ]

    second = _revise(instance, _Dice(23, 2, 3))
    assert second["ok"], second
    scene = _scene(instance)
    assert scene["id"] == "goblin_patrol"
    assert scene["source"] == "random:goblin_patrol"
    assert GOBLIN_AGAIN in scene["premise"]
    assert scene["present"] == [
        {"creature_id": "goblin-boss", "count": 1},
        {"creature_id": "goblin-warrior", "count": 5},
    ]
    assert ruleset_runtime.state(instance)["journey"]["seen"] == [
        "goblin_patrol", "deer_crossing", "venomous_hiss",
    ]
    replacement = next(
        event["replacement"]
        for batch in ruleset_runtime.event_ledger(instance)
        for event in batch.get("events") or []
        if event.get("type") == "dnd2024.journey.scene.replaced"
        and event.get("replacement", {}).get("id") == "goblin_patrol"
    )
    assert replacement["roll"] == 23

    journey = deepcopy(ruleset_runtime.state(instance)["journey"])
    replayed = _replay(instance)
    assert ruleset_runtime.state(replayed)["journey"] == journey
    assert ruleset_runtime.state(replayed)["journey"]["seen"] == journey["seen"]


# ----------------------------------------------------------------------
# N7：预览只读
# ----------------------------------------------------------------------


def test_preview_reads_seen_without_writing_it() -> None:
    instance = _instance("u1")
    state = ruleset_runtime.state(instance)
    state["journey"] = {"seen": ["wolf_carcass"]}
    before = deepcopy(state["journey"])
    version = state.get("version")

    report = preview_journey(
        instance,
        travel={
            "network": _line(), "markers": {}, "origin": "pier",
            "start_minutes": 0, "environment": "forest",
        },
        intent={
            "actor_id": "player:u1", "destination": "mill",
            "transport": "foot", "pace": "normal", "submitted_by": "u1",
        },
        rng=_Scripted([0.0, 0.5], [5, 2, 3]),
        bundle=RUNTIME.load_bundle("en"),
        seed=0,
    )

    assert report["ok"] is True
    assert report["halt"]["scene"]["premise"] == WOLF_AGAIN + (
        " It came down out of the high ground for the carcass and stayed for the road."
    )
    assert report["halt"]["scene"]["present"] == [
        {"creature_id": "dire-wolf", "count": 1},
        {"creature_id": "wolf", "count": 5},
    ]
    assert ruleset_runtime.state(instance)["journey"] == before
    assert ruleset_runtime.state(instance).get("version") == version


# ----------------------------------------------------------------------
# 旧档与 reducer 自身的 seen 维护
# ----------------------------------------------------------------------


def test_revision_reducers_record_row_ids_on_a_journey_without_seen() -> None:
    """旧档的 journey 没有 seen：撤销/替换仍把旧行与新行补进去。"""

    revoked = _instance("u1")
    assert _travel(revoked, "mill", _Scripted([0.0, 0.5], [5, 2, 3]), "travel-1")["ok"]
    ruleset_runtime.state(revoked)["journey"].pop("seen")
    assert _revoke(revoked)["ok"]
    assert ruleset_runtime.state(revoked)["journey"]["seen"] == ["wolf_carcass"]

    replaced = _instance("u1")
    assert _travel(replaced, "mill", _Scripted([0.0, 0.5], [5, 2, 3]), "travel-1")["ok"]
    ruleset_runtime.state(replaced)["journey"].pop("seen")
    assert _revise(replaced, _Dice(53, 1))["ok"]
    assert ruleset_runtime.state(replaced)["journey"]["seen"] == [
        "wolf_carcass", "venomous_hiss",
    ]


def test_a_legacy_journey_without_seen_reads_empty_and_gains_the_array() -> None:
    instance = _instance("u1")
    assert _travel(instance, "mill", _Scripted([0.0, 0.5], [5, 2, 3]), "travel-1")["ok"]
    assert _revoke(instance)["ok"]
    ruleset_runtime.state(instance)["journey"].pop("seen")

    assert _resume(instance)["ok"]
    journey = ruleset_runtime.state(instance)["journey"]
    assert journey["halt"] is None
    assert journey["seen"] == []
