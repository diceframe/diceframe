"""S9：触发环只在"该打了"的时候才叫模型。

门的顺序、模型零调用、以及"提案只是提案"（kind=combat、confidence=1.0、
等 GM 确认）都在这里钉住。模型没有参与"该不该"，所以未触发时一次调用都不该有。
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine import progression
from src.engine.modules import ruleset_runtime
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.director.turn import request_enemies
from src.rulesets.dnd2024.director.wilderness_encounter import (
    WILDERNESS_ENCOUNTER_TOOL_NAME,
)
from src.rulesets.dnd2024.director.wilderness_turn import plan_wilderness_turn
from src.rulesets.dnd2024.encounters import (
    EncounterCandidateError,
    EncounterPricing,
    load_budget,
    load_table,
    monster_records,
    roster_signature,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from tests.rulesets.test_dnd2024_wilderness_encounter import (
    CycleRng,
    _FakeLLM,
    _runtime_instance,
)

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]
TABLE_ID = "srd_wilderness_tables"


class ScriptedRng:
    """A d100 cycle plus one fixed ``random()`` for the gate."""

    def __init__(self, *, roll: float, rolls: list[int] | None = None):
        self.roll = roll
        self.dice = CycleRng(rolls or [1])

    def random(self) -> float:
        return self.roll

    def randint(self, minimum: int, maximum: int) -> int:
        return self.dice.randint(minimum, maximum)


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.fixture(scope="module")
def table(bundle):
    return load_table(bundle, TABLE_ID)


@pytest.fixture(scope="module")
def pricing(bundle):
    return None  # replaced per-instance, see world()


@pytest.fixture()
def world(bundle, table):
    runtime, instance = _runtime_instance()
    return (
        runtime, instance,
        EncounterPricing.for_instance(instance, bundle),
        table,
    )


def _campaign(**automation) -> dict:
    return {"automation": {"mode": automation.get("mode", "auto")}}


async def _plan(world, *, state=None, campaign=None, rng=None, access_mode="sandbox"):
    _, instance, pricing, table = world
    llm = _FakeLLM(lambda ids: {"candidate_id": ids[0]})
    proposal = await plan_wilderness_turn(
        instance, campaign or _campaign(), llm, pricing, table,
        state=state or {}, access_mode=access_mode,
        rng=rng or ScriptedRng(roll=0.0), table_id=TABLE_ID,
    )
    return proposal, llm


@pytest.mark.asyncio
async def test_a_quiet_beat_never_calls_the_model(world) -> None:
    proposal, llm = await _plan(world, rng=ScriptedRng(roll=0.999))
    assert proposal is None
    assert llm.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "campaign",
    [
        {"automation": {"mode": "assist"}},
        {"automation": {"mode": "manual"}},
    ],
)
async def test_a_manual_table_is_the_gms_call(world, campaign) -> None:
    proposal, llm = await _plan(world, campaign=campaign)
    assert proposal is None
    assert llm.calls == []


@pytest.mark.asyncio
async def test_combat_in_progress_is_not_a_new_encounter(world) -> None:
    proposal, llm = await _plan(world, state={"combat": {"status": "active"}})
    assert proposal is None
    assert llm.calls == []


@pytest.mark.asyncio
async def test_a_pending_request_is_not_replaced(world) -> None:
    proposal, llm = await _plan(
        world, state={"encounter_request": {"status": "pending"}},
    )
    assert proposal is None
    assert llm.calls == []


@pytest.mark.asyncio
async def test_a_story_bound_scene_never_uses_the_wilderness_table(world) -> None:
    proposal, llm = await _plan(world, access_mode="story")
    assert proposal is None
    assert llm.calls == []


@pytest.mark.asyncio
async def test_a_cooldown_beat_never_calls_the_model(world) -> None:
    _, instance, _, _ = world
    for _ in range(4):
        progression.open_next_round(instance)
    traced = {"combat_history": [{"round": 3, "outcome": "victory",
                                 "signature": [["wolf", 3]]}]}
    # 4 - 3 = 1 < COOLDOWN_ROUNDS(2)：这才是"窗口内"。早先回合数是 0、历史写 3，
    # 测的是"历史发生在未来"——把 COOLDOWN_ROUNDS 改成 0 或 1 也照样绿。
    proposal, llm = await _plan(world, state=traced)
    assert proposal is None
    assert llm.calls == []


@pytest.mark.asyncio
async def test_the_cooldown_expires_after_the_window(world) -> None:
    _, instance, _, _ = world
    for _ in range(5):
        progression.open_next_round(instance)
    traced = {"combat_history": [{"round": 3, "outcome": "victory",
                                 "signature": [["wolf", 3]]}]}
    # 5 - 3 = 2 == COOLDOWN_ROUNDS：窗口刚好过去，闸门重新掷。
    proposal, llm = await _plan(world, state=traced)
    assert proposal is not None
    assert llm.calls


@pytest.mark.asyncio
async def test_the_turn_hands_the_recent_rosters_to_the_table(world) -> None:
    """闸门的记忆必须真的传到采样器：漏传的话，同一群鹿会第四次出现。"""

    _, instance, _, _ = world
    for _ in range(5):
        progression.open_next_round(instance)

    first, _ = await _plan(world, rng=ScriptedRng(roll=0.0, rolls=[1]))
    assert first is not None
    signature = roster_signature(first["enemies"])

    traced = {"combat_history": [
        {"round": 3, "outcome": "victory",
         "signature": [list(pair) for pair in signature]},
    ]}
    # 同一个 rng 只会掷到同一行；那一行没有 escalates_to，于是被跳过，
    # 而 rng 不肯给别的值 —— 全表都给不出东西，采样器如实报错。
    # 如果 turn 漏传 ``avoid``，这里会平静地返回"同一场遭遇"。
    with pytest.raises(EncounterCandidateError):
        await _plan(world, state=traced, rng=ScriptedRng(roll=0.0, rolls=[1]))


@pytest.mark.asyncio
async def test_an_active_story_node_is_not_interrupted_by_the_table(world) -> None:
    """节点等玩家做选择时，本轮叙事还没落地，野外表不许插队。"""

    proposal, llm = await _plan(
        world, campaign={"automation": {"mode": "auto"},
                         "tutorial": {"status": "active"}},
    )
    assert proposal is None
    assert llm.calls == []


@pytest.mark.asyncio
async def test_a_triggered_beat_returns_a_proposal_not_a_start(world) -> None:
    proposal, llm = await _plan(world)
    assert proposal is not None
    assert llm.calls, "the gate said yes, so the model must have been asked"
    assert proposal["kind"] == "combat"
    assert proposal["mode"] == "auto"
    assert proposal["confidence"] == 1.0
    assert proposal["requires_gm_confirmation"] is True
    assert proposal["encounter_instance_id"].startswith("wilderness:")
    assert proposal["trigger"]["environment"] == "forest"
    assert proposal["trigger"]["tier"] == "1-4"
    assert proposal["trigger"]["reason"] == "danger"
    assert proposal["enemies"]


@pytest.mark.asyncio
async def test_the_gate_metadata_matches_the_decision(world) -> None:
    proposal, _ = await _plan(world)
    assert proposal is not None
    trigger = proposal["trigger"]
    assert 0.0 <= trigger["danger"] <= 1.0
    assert trigger["chance"] == round(0.25 + 0.5 * trigger["danger"], 4)
    assert trigger["roll"] == 0.0


@pytest.mark.asyncio
async def test_the_model_can_still_decline_a_triggered_beat(world) -> None:
    _, instance, pricing, table = world
    llm = _FakeLLM(lambda ids: {"candidate_id": ""})
    proposal = await plan_wilderness_turn(
        instance, _campaign(), llm, pricing, table, state={},
        rng=ScriptedRng(roll=0.0), table_id=TABLE_ID,
    )
    assert proposal is None
    assert llm.calls


@pytest.mark.asyncio
async def test_planning_a_beat_writes_nothing(world) -> None:
    _, instance, _, _ = world
    before = (
        deepcopy(ruleset_runtime.state(instance)),
        deepcopy(ruleset_runtime.event_ledger(instance)),
    )
    proposal, _ = await _plan(world)
    assert proposal is not None
    assert ruleset_runtime.state(instance) == before[0]
    assert ruleset_runtime.event_ledger(instance) == before[1]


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


def test_a_preset_request_does_not_also_carry_a_roster(bundle) -> None:
    catalog = monster_records(bundle)
    wolf = dict(catalog["wolf"])
    wolf["id"] = "wolf-1"
    assert request_enemies({"enemies": [wolf]}, "goblin_patrol") == {}


def test_a_roster_that_breaks_the_contract_is_dropped() -> None:
    assert request_enemies({"enemies": [{"id": "wolf-1"}]}, "") == {}
    assert request_enemies({"enemies": []}, "") == {}
    assert request_enemies(None, "") == {}
