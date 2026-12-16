"""S10 片 ④：高危场景的玩家世界内预警，以及 GM Agent 的场景 / 旅程上下文。

预警只由同一个 ``preview_roster`` 的高危判据触发；玩家投影只拿到公开
``present`` 派生出的世界内提示，拿不到 XP / 难度 / 禁止原因；普通场景不加
标签。GM Agent 的上下文（``build_llm_view`` 的 ``ruleset_authority``）始终
带着场景难度与「不报元数值、不泄露未知信息」约束，并在 ``gate`` 不触发时
仍给出地形、时辰、天气与剩余路程四个字段。
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.world_state import apply_world_ops
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.encounters import scene_narrative_context
from src.rulesets.dnd2024.encounters.budget import Verdict
from src.rulesets.dnd2024.encounters.preview import EncounterPreview, is_high_risk_difficulty

from tests.rulesets.test_dnd2024_encounter_gate import _runtime_instance

ROOT = Path(__file__).resolve().parents[2]

HALT_BASE: dict = {
    "at": 150, "at_ref": "beacon", "walked_minutes": 150,
    "remaining_minutes": 150, "destination": "mill",
    "edge": {"from": "beacon", "to": "mill", "walked_miles": 0.5, "walked_minutes": 30},
}
SCENE: dict = {
    "occurrence_id": "random:0:0:wolf_carcass",
    "source": "random:wolf_carcass",
    "id": "wolf_carcass",
    "premise": "Wolves ring the road; they are wary but not yet charging.",
    "present": [{"creature_id": "wolf", "count": 2}],
    "terrain": "forest",
    "night": True,
    "status": "open",
}

#: 测试小队（test_dnd2024_encounter_gate 的 _runtime_instance）的价格刻度：
#: wolf ×2 = low，wolf ×3 = moderate，wolf ×4 = high，wolf ×6 = beyond，
#: brown-bear ×40 = beyond 且 blocked。
ORDINARY_LOW = [{"creature_id": "wolf", "count": 2}]
ORDINARY_MODERATE = [{"creature_id": "wolf", "count": 3}]
HIGH = [{"creature_id": "wolf", "count": 4}]
BEYOND = [{"creature_id": "wolf", "count": 6}]
BLOCKED = [{"creature_id": "brown-bear", "count": 40}]


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


def _halt(present: list[dict] | None = None, **scene) -> dict:
    payload = deepcopy(SCENE)
    if present is not None:
        payload["present"] = present
    payload.update(scene)
    return {**deepcopy(HALT_BASE), "scene": payload}


def _put(instance, halt: dict | None) -> None:
    ruleset_runtime.state(instance)["journey"] = {"halt": halt} if halt is not None else {}


def _set_clock(instance, total_minutes: int) -> None:
    apply_world_ops(instance, [{"op": "advance_time", "minutes": total_minutes}])


def test_the_high_risk_predicate_is_one_verdict_level() -> None:
    assert is_high_risk_difficulty("low") is False
    assert is_high_risk_difficulty("moderate") is False
    assert is_high_risk_difficulty("high") is True
    assert is_high_risk_difficulty("beyond") is True
    # 硬拒绝（blocked）即使档位还没到 high 也属于高危。
    assert is_high_risk_difficulty("moderate", blocked=True) is True
    blocked_verdict = Verdict(
        difficulty="moderate", xp=150,
        thresholds={"low": 100, "moderate": 150, "high": 200},
        blocked=True, reasons=("guard",),
    )
    assert EncounterPreview("wilderness", "", blocked_verdict).high_risk is True
    assert EncounterPreview("wilderness", "", None).high_risk is False


@pytest.mark.parametrize("roster", [ORDINARY_LOW, ORDINARY_MODERATE])
def test_an_ordinary_scene_carries_no_warning_tag(roster) -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(roster))

    card = runtime.gameplay_view(instance, "ally", False)["scene"]

    assert "warning" not in card
    assert not ({"difficulty", "title", "roster", "enemies"} & set(card))


def test_a_high_risk_scene_gives_the_player_an_in_world_warning(bundle) -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(HIGH))

    player = runtime.gameplay_view(instance, "ally", False)["scene"]
    gm = runtime.gameplay_view(instance, "gm", True)["scene"]

    assert gm["difficulty"]["difficulty"] == "high"
    assert gm["difficulty"]["blocked"] is False
    assert player["warning"] == {"cues": [{"name": "Wolf", "count": 4}]}
    assert not ({"difficulty", "title", "roster", "enemies"} & set(player))
    blob = json.dumps(player["warning"], ensure_ascii=False)
    for forbidden in ("xp", "XP", "cr", "CR", "threshold", "difficulty", "high", "beyond", "blocked"):
        assert forbidden not in blob


def test_a_beyond_scene_warns_without_the_gm_reasons() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(BEYOND))

    player = runtime.gameplay_view(instance, "ally", False)["scene"]
    gm = runtime.gameplay_view(instance, "gm", True)["scene"]

    assert gm["difficulty"]["difficulty"] == "beyond"
    assert gm["difficulty"]["reasons"]
    assert player["warning"] == {
        "cues": [{"name": line["name"], "count": line["count"]} for line in player["present"]],
    }
    # GM 的禁止原因带元数值文案，不能漏进玩家的世界内预警。
    blob = json.dumps(player["warning"], ensure_ascii=False)
    for reason in gm["difficulty"]["reasons"]:
        assert reason not in blob
    assert "characters" not in blob
    assert "XP" not in blob
    assert runtime.build_llm_view(instance)["ruleset_authority"]["scene"]["high_risk"] is True


def test_a_blocked_roster_still_warns_the_players() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(BLOCKED))

    gm = runtime.gameplay_view(instance, "gm", True)["scene"]
    player = runtime.gameplay_view(instance, "ally", False)["scene"]

    assert gm["difficulty"]["blocked"] is True
    assert player["warning"] == {
        "cues": [{"name": line["name"], "count": line["count"]} for line in player["present"]],
    }
    assert runtime.build_llm_view(instance)["ruleset_authority"]["scene"]["high_risk"] is True


def test_the_warning_reads_only_the_public_present() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(
        BEYOND,
        # 这些是玩家不可见或与预警无关的场景字段；它们不得影响预警内容。
        hidden={"ambush": "assassins behind the trees"},
        premise="A quiet stretch of road.",
    ))

    player = runtime.gameplay_view(instance, "ally", False)["scene"]
    blob = json.dumps(player["warning"], ensure_ascii=False)

    assert player["warning"] == {"cues": [{"name": "Wolf", "count": 6}]}
    assert "ambus" not in blob.lower()
    assert "assassin" not in blob.lower()
    assert "A quiet stretch" not in blob


def test_unpriced_and_empty_scenes_are_not_labelled() -> None:
    runtime, instance = _runtime_instance()

    _put(instance, _halt([]))
    empty = runtime.gameplay_view(instance, "ally", False)["scene"]
    assert "warning" not in empty
    assert runtime.gameplay_view(instance, "gm", True)["scene"]["difficulty"] is None

    _put(instance, _halt([{"creature_id": "not-a-monster", "count": 1}]))
    unknown = runtime.gameplay_view(instance, "ally", False)["scene"]
    assert "warning" not in unknown

    _put(instance, _halt(HIGH))
    instance.players.clear()
    unpriced = runtime.gameplay_view(instance, "ally", False)["scene"]
    assert "warning" not in unpriced


def test_the_gm_agent_context_carries_scene_difficulty_and_the_warning_constraint() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(HIGH))
    before = (
        deepcopy(ruleset_runtime.state(instance)),
        deepcopy(ruleset_runtime.event_ledger(instance)),
    )

    authority = runtime.build_llm_view(instance)["ruleset_authority"]
    scene = authority["scene"]
    gm_card = runtime.gameplay_view(instance, "gm", True)["scene"]

    assert scene["difficulty"] == gm_card["difficulty"]
    assert scene["high_risk"] is True
    assert scene["present"] == [{"name": "Wolf", "count": 4}]
    assert scene["terrain"] == "forest"
    assert scene["night"] is True
    constraint = scene["constraint"]
    assert "XP" in constraint and "CR" in constraint
    assert "never reveal" in constraint.lower()
    assert "difficulty labels" in constraint
    assert "observable" in constraint.lower()
    # 只读：读取上下文不改规则集状态或账本。
    assert ruleset_runtime.state(instance) == before[0]
    assert ruleset_runtime.event_ledger(instance) == before[1]


def test_a_quiet_leg_still_gives_the_gm_journey_fields() -> None:
    runtime, instance = _runtime_instance()
    ruleset_runtime.state(instance)["journey"] = {
        "segments": 1, "rolled": 1, "triggered": 0,
        "destination": "story", "halt": None, "seen": [], "scene_minutes": 0,
    }

    authority = runtime.build_llm_view(instance)["ruleset_authority"]

    assert authority["scene"] is None
    journey = authority["journey"]
    assert set(journey) >= {"terrain", "time_of_day", "weather", "remaining_minutes"}
    assert journey["destination"] == "story"
    assert journey["terrain"] == ""
    assert journey["weather"] == ""
    assert journey["remaining_minutes"] == 0
    # 00:00 是夜间；世界时钟走到 10:00 后同一个字段回答白天。
    assert journey["time_of_day"] == "night"
    _set_clock(instance, 600)
    assert runtime.build_llm_view(instance)["ruleset_authority"]["journey"]["time_of_day"] == "day"


def test_a_missing_or_corrupt_clock_leaves_the_time_of_day_blank() -> None:
    runtime, instance = _runtime_instance()
    ruleset_runtime.state(instance)["journey"] = {
        "segments": 1, "rolled": 1, "triggered": 0,
        "destination": "story", "halt": None, "seen": [], "scene_minutes": 0,
    }
    instance.world_state["clock"] = {"day": 0, "minute": 999}

    authority = runtime.build_llm_view(instance)["ruleset_authority"]
    assert authority["scene"] is None
    assert authority["journey"]["time_of_day"] == ""

    instance.world_state = {}
    assert runtime.build_llm_view(instance)["ruleset_authority"]["journey"]["time_of_day"] == ""


def test_an_open_scene_journey_context_carries_terrain_and_the_remaining_road() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(ORDINARY_LOW))
    ruleset_runtime.state(instance)["journey"]["destination"] = "story"

    authority = runtime.build_llm_view(instance)["ruleset_authority"]
    scene = authority["scene"]
    journey = authority["journey"]

    assert scene["high_risk"] is False
    assert scene["constraint"]
    assert journey["destination"] == "mill"
    assert journey["remaining_minutes"] == 150
    assert journey["terrain"] == "forest"
    assert journey["weather"] == ""
    assert journey["time_of_day"] in {"day", "night"}
    assert authority["scene"]["difficulty"]["difficulty"] == "low"


def test_the_gm_scene_context_uses_the_predicate_and_copies_the_price() -> None:
    _runtime, instance = _runtime_instance()
    card = {
        "occurrence_id": "random:0:0:wolf_carcass",
        "source": "random:wolf_carcass",
        "id": "wolf_carcass",
        "premise": "Wolves ring the road.",
        "present": [{"name": "Wolf", "count": 2}],
        "difficulty": {
            "difficulty": "moderate",
            "blocked": True,
            "thresholds": {"low": 100, "moderate": 150, "high": 200},
            "reasons": ["a guard refused it"],
            "roster": [{"name": "Wolf", "cr": "1/4", "count": 2}],
        },
    }

    context = scene_narrative_context(card, {}, instance)

    assert context["scene"]["high_risk"] is True
    assert context["scene"]["difficulty"] == card["difficulty"]
    # 调用方改返回的上下文，不得改到传入的卡片（及其嵌套字典 / 列表）。
    context["scene"]["difficulty"]["thresholds"]["low"] = 0
    context["scene"]["difficulty"]["reasons"].append("changed")
    context["scene"]["present"][0]["name"] = "Changed"
    assert card["difficulty"]["thresholds"]["low"] == 100
    assert card["difficulty"]["reasons"] == ["a guard refused it"]
    assert card["present"][0]["name"] == "Wolf"
