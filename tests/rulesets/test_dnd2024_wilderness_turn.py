"""S10：路上已经掷过了，这一层只负责把场景读出来并标价。

旧口径（S9/J1）是"闸门说该打，再叫模型挑一条"，所以这里曾经满是"模型零调用"、
"hit 不再重掷"、"manual 模式不下发"之类的断言。S10 把选择权还给了骰子：d100 落在
哪一行，哪一行就是场景。于是这一层剩下的问题只有三个——

1. 停点有没有场景？（没有就是 ``None``，不是"安静"）
2. 场景里有什么？（`present` 原样带出，不判断敌意）
3. 真打起来要多少钱？（``preview_roster``，超预算也照报）

它不写任何东西：提案只是提案，开打仍然要过 ``combat.start`` 的门。
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.director.turn import request_enemies
from src.rulesets.dnd2024.director.wilderness_turn import (
    open_scene,
    plan_wilderness_turn,
)
from src.rulesets.dnd2024.encounters import EncounterPricing, monster_records

from tests.rulesets.test_dnd2024_journey_travel import _instance

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.fixture()
def world(bundle):
    instance = _instance("u1")
    return instance, EncounterPricing.for_instance(instance, bundle)


def _halt(*, present=None, **scene) -> dict:
    """One open scene, in the shape ``journey.roll_leg`` writes."""

    payload = {
        "occurrence_id": "random:0:0:wolf_carcass",
        "source": "random:wolf_carcass",
        "id": "wolf_carcass",
        "premise": "A carcass has dragged them out of the treeline.",
        "present": (
            [{"creature_id": "wolf", "count": 2}] if present is None else present
        ),
        "status": "open",
    }
    payload.update(scene)
    return {
        "at": 150,
        "at_ref": "beacon",
        "walked_minutes": 150,
        "remaining_minutes": 150,
        "destination": "mill",
        "scene": payload,
    }


def _state(halt: dict | None) -> dict:
    return {"journey": {"segments": 1, "rolled": 1, "triggered": 1, "halt": halt}}


def test_no_halt_means_no_scene() -> None:
    assert open_scene(_state(None)) is None
    assert open_scene({"journey": {}}) is None
    assert open_scene({}) is None
    assert open_scene(None) is None


def test_a_closed_scene_is_not_a_scene() -> None:
    # 关掉的场景不能再被当成"还在那里"：否则拒绝开打之后每一拍都会重问一次。
    assert open_scene(_state(_halt(status="closed"))) is None


def test_the_scene_is_read_back_field_for_field() -> None:
    halt = _halt()
    assert open_scene(_state(halt)) == halt["scene"]


@pytest.mark.asyncio
async def test_an_open_scene_becomes_a_proposal(world) -> None:
    instance, pricing = world
    proposal = await plan_wilderness_turn(instance, pricing, state=_state(_halt()))

    assert proposal is not None
    # 敌意由桌面定，所以不是 combat：`present` 只是"谁在这里"。
    assert proposal["kind"] == "narrative"
    assert proposal["confidence"] == 1.0
    assert proposal["requires_gm_confirmation"] is True
    assert proposal["premise"] == "A carcass has dragged them out of the treeline."
    assert proposal["present"] == [{"creature_id": "wolf", "count": 2}]
    assert proposal["scene_id"] == "wolf_carcass"
    assert proposal["encounter_instance_id"] == "wilderness:random:0:0:wolf_carcass"


@pytest.mark.asyncio
async def test_the_roster_is_staged_and_priced(world) -> None:
    instance, pricing = world
    proposal = await plan_wilderness_turn(instance, pricing, state=_state(_halt()))

    assert proposal is not None
    assert [enemy["profile_id"] for enemy in proposal["enemies"]] == ["wolf", "wolf"]
    assert proposal["roster"] == [{"name": "Wolf", "cr": "1/4", "count": 2}]
    priced = proposal["difficulty"]
    assert priced["unpriced"] == []
    assert priced["difficulty"]
    assert priced["xp"] > 0
    assert priced["blocked"] is False


@pytest.mark.asyncio
async def test_a_scene_with_nobody_in_it_is_still_a_scene(world) -> None:
    instance, pricing = world
    proposal = await plan_wilderness_turn(
        instance, pricing, state=_state(_halt(present=[])),
    )

    assert proposal is not None
    assert proposal["present"] == []
    assert proposal["premise"]
    # 没有阵容就没有可标价的东西，也没有可开打的敌人。
    assert "enemies" not in proposal
    assert "difficulty" not in proposal


@pytest.mark.asyncio
async def test_a_creature_the_catalog_lacks_does_not_hide_the_scene(world) -> None:
    instance, pricing = world
    proposal = await plan_wilderness_turn(
        instance, pricing,
        state=_state(_halt(present=[{"creature_id": "not-a-monster", "count": 1}])),
    )

    # 内容写错了名字：场景照常开场，只是这一段没有可开打的阵容。
    assert proposal is not None
    assert proposal["premise"]
    assert proposal["present"] == [{"creature_id": "not-a-monster", "count": 1}]
    assert "enemies" not in proposal


@pytest.mark.asyncio
async def test_an_unaffordable_scene_still_reports_its_price(world) -> None:
    """超预算要看得见，而不是被悄悄吞掉：``combat.start`` 才是拒绝的地方。"""

    instance, pricing = world
    proposal = await plan_wilderness_turn(
        instance, pricing,
        state=_state(_halt(present=[{"creature_id": "brown-bear", "count": 40}])),
    )

    assert proposal is not None
    priced = proposal["difficulty"]
    assert priced["blocked"] is True
    assert priced["reasons"], "a blocked roster must say why"
    assert priced["xp"] > 0
    # 报价与"能不能开打"是两件事：请求里照样带着服务端校验过的阵容。
    payload = request_enemies(proposal, "")
    assert len(payload["enemies"]) == 40


@pytest.mark.asyncio
async def test_planning_a_scene_writes_nothing(world) -> None:
    instance, pricing = world
    before = (
        deepcopy(ruleset_runtime.state(instance)),
        deepcopy(ruleset_runtime.event_ledger(instance)),
    )
    await plan_wilderness_turn(instance, pricing, state=_state(_halt()))
    assert ruleset_runtime.state(instance) == before[0]
    assert ruleset_runtime.event_ledger(instance) == before[1]


@pytest.mark.asyncio
async def test_a_clear_road_asks_nothing_of_the_model(world) -> None:
    """酒馆里聊二十句也不该掷出遭遇：没有停点就没有场景。"""

    instance, pricing = world
    for _ in range(20):
        assert await plan_wilderness_turn(instance, pricing, state=_state(None)) is None


# ----------------------------------------------------------------------
# 请求带的阵容
# ----------------------------------------------------------------------


def test_the_request_carries_a_verified_roster(bundle) -> None:
    catalog = monster_records(bundle)
    wolf = dict(catalog["wolf"])
    wolf["id"] = "wolf-1"
    wolf["profile_id"] = "wolf"
    payload = request_enemies(
        {"enemies": [wolf], "encounter_instance_id": "wilderness:3:1"}, "",
    )
    assert len(payload["enemies"]) == 1
    assert payload["enemies"][0]["id"] == "wolf-1"
    assert payload["encounter_instance_id"] == "wilderness:3:1"


def test_the_request_carries_the_price_the_proposal_worked_out(bundle) -> None:
    """卡片/准备界面读的是请求里的价格，不是第二条定价路径。"""

    catalog = monster_records(bundle)
    wolf = dict(catalog["wolf"])
    wolf["id"] = "wolf-1"
    wolf["profile_id"] = "wolf"
    proposal = {
        "enemies": [wolf],
        "encounter_instance_id": "wilderness:3:1",
        "title": "1 × Wolf",
        "roster": [{"name": "Wolf", "cr": "1/4", "count": 1}],
        "difficulty": {"blocked": True, "reasons": ["over budget"]},
    }
    payload = request_enemies(proposal, "")
    assert payload["title"] == "1 × Wolf"
    assert payload["roster"] == [{"name": "Wolf", "cr": "1/4", "count": 1}]
    assert payload["difficulty"] == {"blocked": True, "reasons": ["over budget"]}


def test_a_preset_request_does_not_also_carry_a_roster(bundle) -> None:
    catalog = monster_records(bundle)
    wolf = dict(catalog["wolf"])
    wolf["id"] = "wolf-1"
    # 地形仍然写：preset 请求也可以摆在树林里。空串是"这份提案没说地形"。
    assert request_enemies({"enemies": [wolf]}, "goblin_patrol") == {"terrain": ""}


def test_a_roster_that_breaks_the_contract_is_dropped() -> None:
    assert request_enemies({"enemies": [{"id": "wolf-1"}]}, "") == {"terrain": ""}
    assert request_enemies({"enemies": []}, "") == {"terrain": ""}
    assert request_enemies(None, "") == {"terrain": ""}
