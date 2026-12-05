"""S9：历史与视图。

历史是触发环唯一的"上次什么时候、跟谁"的来源，所以它必须真的在战斗结束时
写下 `round` 与 `signature`；而内联阵容只属于 GM——玩家看到的仍是叙事与就绪，
不是三张 stat block。
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from src.engine import progression
from src.engine.modules import ruleset_runtime
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.encounters import EncounterPricing, load_table
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from tests.rulesets.test_dnd2024_wilderness_encounter import (
    CycleRng,
    _FakeLLM,
    _runtime_instance,
)

TABLE_ID = "srd_wilderness_tables"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.fixture(scope="module")
def table(bundle):
    return load_table(bundle, TABLE_ID)


async def _proposal(runtime, instance, table, bundle):
    return await runtime.plan_wilderness_encounter(
        instance, _FakeLLM(lambda ids: {"candidate_id": ids[0]}), "forest", "1-4",
        rng=CycleRng([1]),
    )


def _start(runtime, instance, proposal) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": "wilderness-start",
        "type": "combat.start",
        "expected_version": version,
        "submitted_by": "gm",
        "encounter_instance_id": "wilderness:3:1",
        "enemies": proposal["enemies"],
    }
    resolved = runtime.resolve_intent(instance, intent, random.Random(7))
    assert resolved["ok"] is True, resolved.get("error")
    applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    assert applied.get("applied") is True
    return resolved


def _end(runtime, instance) -> None:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": "wilderness-end",
        "type": "combat.end",
        "expected_version": version,
        "submitted_by": "gm",
        "reason": "victory",
    }
    resolved = runtime.resolve_intent(instance, intent, random.Random(9))
    assert resolved["ok"] is True, resolved.get("error")
    applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    assert applied.get("applied") is True


@pytest.mark.asyncio
async def test_a_finished_wilderness_fight_is_remembered(bundle, table) -> None:
    runtime, instance = _runtime_instance()
    proposal = await _proposal(runtime, instance, table, bundle)
    assert proposal is not None
    # 推进到第 3 个叙事回合：`stamp_encounter_round` 补的是**叙事**回合，
    # 而 `combat["round"]` 是另一套（战斗回合，只在战斗快照里存在）。
    # 回合数留在 0 时，`round >= 0` 这种断言分辨不出补的是哪一套。
    for _ in range(3):
        progression.open_next_round(instance)
    _start(runtime, instance, proposal)
    _end(runtime, instance)

    history = ruleset_runtime.state(instance).get("combat_history") or []
    entry = next(
        item for item in history
        if item.get("encounter_instance_id") == "wilderness:3:1"
    )
    assert isinstance(entry["outcome"], str) and entry["outcome"]
    assert entry["round"] == 3
    assert entry["signature"]
    assert all(len(pair) == 2 for pair in entry["signature"])


@pytest.mark.asyncio
async def test_the_signature_is_the_roster_not_the_instance_ids(bundle, table) -> None:
    runtime, instance = _runtime_instance()
    proposal = await _proposal(runtime, instance, table, bundle)
    _start(runtime, instance, proposal)
    _end(runtime, instance)
    entry = (ruleset_runtime.state(instance).get("combat_history") or [])[-1]
    expected: dict[str, int] = {}
    for enemy in proposal["enemies"]:
        profile = str(enemy.get("profile_id") or enemy["id"])
        expected[profile] = expected.get(profile, 0) + 1
    assert {name: count for name, count in entry["signature"]} == expected


@pytest.mark.asyncio
async def test_a_request_for_the_gm_carries_the_roster(bundle, table) -> None:
    runtime, instance = _runtime_instance()
    proposal = await _proposal(runtime, instance, table, bundle)
    assert runtime.apply_narrative_combat_signal(instance, "start", proposal) is True

    request = ruleset_runtime.state(instance)["encounter_request"]
    assert request["status"] == "pending"
    assert request["enemies"] == proposal["enemies"]

    gm_view = runtime.gameplay_view(instance, "gm", True)
    assert gm_view["encounter_request"]["enemies"] == proposal["enemies"]


@pytest.mark.asyncio
async def test_the_players_never_see_the_stat_blocks(bundle, table) -> None:
    runtime, instance = _runtime_instance()
    proposal = await _proposal(runtime, instance, table, bundle)
    runtime.apply_narrative_combat_signal(instance, "start", proposal)

    player_view = runtime.gameplay_view(instance, "ally", False)
    request = player_view["encounter_request"]
    assert request is not None
    assert "enemies" not in request
    assert request["status"] == "pending"
    assert request["readiness"]["required_count"] >= 1


@pytest.mark.asyncio
async def test_a_preset_request_is_not_given_a_roster(bundle, table) -> None:
    runtime, instance = _runtime_instance()
    proposal = await _proposal(runtime, instance, table, bundle)
    preset = {
        **proposal,
        "encounter_preset_id": next(
            str(item["id"]) for item in runtime.gameplay_view(instance, "gm", True)["encounter_presets"]
            if item.get("id")
        ),
    }
    runtime.apply_narrative_combat_signal(instance, "start", preset)
    request = ruleset_runtime.state(instance)["encounter_request"]
    assert "enemies" not in request
