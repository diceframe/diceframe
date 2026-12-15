"""S10 片 ①：开放场景的只读卡片（``gameplay.scene``）与开战门的难度同源。

卡片只是一个读出口：读 ``journey.halt.scene``、停点，以及（仅 GM）同一份
``preview_roster`` 给出的价格与阵容。它不掷骰、不写状态；玩家视图在服务端
裁掉一切会变成 stat block、XP 或难度词的东西。
"""

from __future__ import annotations

import random
from copy import deepcopy
from pathlib import Path

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.director.wilderness_turn import plan_wilderness_turn
from src.rulesets.dnd2024.encounters import EncounterPricing, preview_roster

from tests.rulesets.test_dnd2024_encounter_gate import _armed, _runtime_instance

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
    "premise": "A carcass has dragged them out of the treeline.",
    "present": [{"creature_id": "wolf", "count": 2}],
    "status": "open",
}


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


def test_no_halt_or_a_closed_scene_is_no_card() -> None:
    runtime, instance = _runtime_instance()
    assert runtime.gameplay_view(instance, "gm", True)["scene"] is None
    assert runtime.gameplay_view(instance, "ally", False)["scene"] is None

    _put(instance, _halt(status="closed"))
    assert runtime.gameplay_view(instance, "gm", True)["scene"] is None


def test_the_player_card_shows_what_is_there_and_nothing_gm_only() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt())

    card = runtime.gameplay_view(instance, "ally", False)["scene"]

    assert card["premise"] == "A carcass has dragged them out of the treeline."
    assert card["present"] == [{"creature_id": "wolf", "count": 2, "name": "Wolf"}]
    assert card["occurrence_id"] == "random:0:0:wolf_carcass"
    assert card["source"] == "random:wolf_carcass"
    assert (card["at_ref"], card["at"], card["remaining_minutes"], card["destination"]) == (
        "beacon", 150, 150, "mill",
    )
    assert card["edge"]["walked_miles"] == 0.5
    assert not ({"title", "roster", "enemies", "difficulty"} & set(card))


def test_the_gm_card_stages_and_prices_the_roster_with_the_gate_preview(bundle) -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt())

    card = runtime.gameplay_view(instance, "gm", True)["scene"]
    pricing = EncounterPricing.for_instance(instance, bundle)

    assert card["difficulty"] == preview_roster(
        pricing, card["present"], source="wilderness",
    ).as_dict()
    assert card["difficulty"]["blocked"] is False
    assert card["difficulty"]["xp"] > 0
    assert card["title"] == "2 × Wolf"
    assert card["roster"] == [{"name": "Wolf", "cr": "1/4", "count": 2}]
    assert [enemy["profile_id"] for enemy in card["enemies"]] == ["wolf", "wolf"]


def test_a_blocked_card_is_refused_by_combat_start_with_the_same_roster() -> None:
    """卡片与硬门只隔一次 ``preview_roster``：卡片说 blocked，门就必须拒。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    _put(instance, _halt(present=[{"creature_id": "brown-bear", "count": 40}]))

    card = runtime.gameplay_view(instance, "gm", True)["scene"]
    assert card["difficulty"]["blocked"] is True
    assert card["difficulty"]["reasons"]
    assert len(card["enemies"]) == 40

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    resolved = runtime.resolve_intent(instance, {
        "intent_id": f"scene-card-{version}", "type": "combat.start",
        "expected_version": version, "submitted_by": "gm",
        "mode": "sandbox", "enemies": card["enemies"],
        "encounter_instance_id": "wilderness:" + card["occurrence_id"],
    }, random.Random(7))

    assert resolved["ok"] is False
    assert resolved["error"] == "; ".join(card["difficulty"]["reasons"])


def test_a_scene_with_nobody_in_it_has_no_difficulty_and_no_fight() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(present=[]))

    gm_card = runtime.gameplay_view(instance, "gm", True)["scene"]
    assert gm_card["present"] == []
    assert gm_card["difficulty"] is None
    assert not ({"title", "roster", "enemies"} & set(gm_card))

    player_card = runtime.gameplay_view(instance, "ally", False)["scene"]
    assert player_card["present"] == []
    assert "difficulty" not in player_card


def test_a_creature_nobody_can_price_is_reported_not_read_as_cheap() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt(present=[{"creature_id": "not-a-monster", "count": 1}]))

    card = runtime.gameplay_view(instance, "gm", True)["scene"]

    # 目录里没有这个生物：阵容暂存不出来，但价格必须如实说"无法定价"。
    assert not ({"title", "roster", "enemies"} & set(card))
    assert card["difficulty"]["unpriced"] == ["not-a-monster"]
    assert card["difficulty"]["difficulty"] == ""
    assert card["difficulty"]["blocked"] is False
    assert card["difficulty"]["xp"] == 0


def test_a_party_with_nobody_on_a_sheet_still_gets_a_card() -> None:
    """没有角色（或没有预算表）时卡片不能把整张视图打成 500。"""

    runtime, instance = _runtime_instance()
    _put(instance, _halt())
    instance.players.clear()

    card = runtime.gameplay_view(instance, "gm", True)["scene"]

    assert card is not None
    assert card["present"] == [{"creature_id": "wolf", "count": 2, "name": "Wolf"}]
    assert card["difficulty"] is None


def test_reading_the_card_writes_nothing() -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt())
    before = (
        deepcopy(ruleset_runtime.state(instance)),
        deepcopy(ruleset_runtime.event_ledger(instance)),
    )

    runtime.gameplay_view(instance, "gm", True)

    assert ruleset_runtime.state(instance) == before[0]
    assert ruleset_runtime.event_ledger(instance) == before[1]


@pytest.mark.asyncio
async def test_a_pending_narrative_request_carries_its_difficulty(bundle) -> None:
    runtime, instance = _runtime_instance()
    _put(instance, _halt())
    pricing = EncounterPricing.for_instance(instance, bundle)
    proposal = await plan_wilderness_turn(
        instance, pricing, state=ruleset_runtime.state(instance),
    )
    assert proposal is not None

    assert runtime.apply_narrative_combat_signal(instance, "start", proposal) is True

    gm_request = runtime.gameplay_view(instance, "gm", True)["encounter_request"]
    assert gm_request["difficulty"] == proposal["difficulty"]
    assert gm_request["title"] == proposal["title"]
    assert gm_request["roster"] == proposal["roster"]

    player_request = runtime.gameplay_view(instance, "ally", False)["encounter_request"]
    assert "difficulty" not in player_request
    assert "roster" not in player_request
    assert "enemies" not in player_request
