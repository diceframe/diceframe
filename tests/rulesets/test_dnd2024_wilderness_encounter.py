"""S7：Agent 选阵容——模型只回一个 id，其余的都由服务端算。

这一片的安全边界不是"校验模型写的数字"，而是**模型没有地方写数字**：
工具只接受一个 `candidate_id`，且它的 enum 就是服务端刚掷出来的那几条。所以
这里守的是四件事：

1. 选谁就暂存谁，暂存结果仍然是目录里的那只怪；
2. 列表外的 id、多出来的字段，一律拒绝而不是"尽力理解"；
3. 主动拒绝（空串）与模型失败（没有工具调用）必须能分开；
4. 只读：不写账本、不动 revision。
"""

from __future__ import annotations

import json
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.director.wilderness_encounter import (
    WILDERNESS_ENCOUNTER_TOOL_NAME,
    plan_wilderness_encounter,
)
from src.rulesets.dnd2024.encounters import (
    EncounterPricing,
    EncounterTableError,
    load_table,
    roster_candidates,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

TABLE_ID = "srd_wilderness_tables"


class CycleRng:
    """Scripted d100 rolls, cycled; every other range gets its minimum."""

    def __init__(self, values: list[int]):
        self.values = list(values)

    def randint(self, minimum: int, maximum: int) -> int:
        if maximum != 100 or not self.values:
            return minimum
        value = self.values.pop(0)
        assert minimum <= value <= maximum, (value, minimum, maximum)
        self.values.append(value)
        return value


class _FakeLLM:
    """Answers the tool call with whatever the test asks for."""

    def __init__(self, choose, *, tool_name: str = WILDERNESS_ENCOUNTER_TOOL_NAME):
        self.choose = choose
        self.tool_name = tool_name
        self.calls: list[tuple[str, str, dict]] = []

    async def call_tools(self, prompt, context, **kwargs):
        self.calls.append((prompt, context, kwargs))
        ids = kwargs["tools"][0]["function"]["parameters"]["properties"]["candidate_id"]["enum"]
        arguments = self.choose(ids)
        tool_calls = (
            [{"name": self.tool_name, "arguments": arguments}]
            if arguments is not None else []
        )
        return SimpleNamespace(
            tool_calls=tool_calls, total_tokens=11,
            provider_used="test", native_tools=True,
        )


def _runtime_instance() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "wilderness", "bot"),
        world_id="default_fantasy", rule_id="dnd2024_srd",
        gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    for uid, preset_id, name in (
        ("gm", "stalwart_guardian", "Arden"),
        ("ally", "curious_arcanist", "Mira"),
    ):
        preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
        character = runtime.finalize_character(
            None, {**preset["draft"], "locale": "en", "name": name},
        )
        instance.players[uid] = {"character_name": name, "character_sheet": character}
    assert instance.bind_ruleset_runtime(
        instance.players["gm"]["character_sheet"]["rule_binding"],
    )
    return runtime, instance


def _pricing(runtime: Dnd2024Runtime, instance: GameInstance) -> EncounterPricing:
    return EncounterPricing.for_instance(instance, runtime.load_bundle("en"))


def _table(runtime: Dnd2024Runtime):
    return load_table(runtime.load_bundle("en"), TABLE_ID)


@pytest.fixture()
def world():
    runtime, instance = _runtime_instance()
    return runtime, instance, _pricing(runtime, instance), _table(runtime)


@pytest.mark.asyncio
async def test_the_model_chooses_and_the_server_stages_it(world) -> None:
    runtime, instance, pricing, table = world
    chosen: list[str] = []

    def choose(ids: list[str]) -> dict:
        # 倒数第二项：最后一项永远是"都不合适"，第一项是默认候选。
        # 挑一个中间项，才能区分"服务端用了模型选的那条"和"服务端用了第一条"。
        chosen.append(ids[-2])
        return {"candidate_id": ids[-2]}

    proposal = await plan_wilderness_encounter(
        instance, {}, _FakeLLM(choose), pricing, table, "forest", "1-4",
        table_id=TABLE_ID, rng=CycleRng([1]),
    )
    assert proposal is not None
    assert proposal["source"] == {
        "table": TABLE_ID, "environment": "forest", "tier": "1-4",
        "candidate": chosen[0], "trimmed": False,
    }
    enemies = proposal["enemies"]
    assert enemies
    validate_enemy_profiles(enemies)
    assert all(enemy["profile_id"] in pricing.catalog for enemy in enemies)
    assert [enemy["id"] for enemy in enemies] == [
        f"{enemy['profile_id']}-{index}"
        for index, enemy in enumerate(enemies, start=1)
    ]
    assert proposal["title"].startswith(f"{len(enemies)} × ")

    # "选谁就暂存谁"不能靠"能过校验、id 连续"来证明——那对任何一条候选都成立。
    # 必须把种类与只数对回所选候选的 roster，否则实现忽略选择、永远暂存第一条
    # 也照样绿（S7 审核发现的第一个缺口）。
    candidates = roster_candidates(
        table, pricing.budget, pricing.levels, pricing.catalog,
        "forest", "1-4", CycleRng([1]),
    )
    by_id = {candidate.candidate_id: candidate for candidate in candidates}
    expected = Counter(
        {pair["creature_id"]: pair["count"] for pair in by_id[chosen[0]].roster}
    )
    assert Counter(enemy["profile_id"] for enemy in enemies) == expected


@pytest.mark.asyncio
async def test_the_model_sees_the_same_ids_it_may_answer_with(world) -> None:
    runtime, instance, pricing, table = world
    seen: dict[str, object] = {}

    def choose(ids: list[str]) -> dict:
        seen["ids"] = list(ids)
        # 枚举的最后一项永远是"都不合适"，所以这里挑倒数第二项（一个真 id）。
        return {"candidate_id": ids[-2]}

    proposal = await plan_wilderness_encounter(
        instance, {}, _FakeLLM(choose), pricing, table, "forest", "1-4",
        table_id=TABLE_ID, rng=CycleRng([1]),
    )
    assert proposal is not None
    assert seen["ids"][-1] == ""
    assert seen["ids"][:-1] == [candidate["id"] for candidate in proposal["candidates"]]
    assert seen["ids"][-2] == proposal["source"]["candidate"]
    # 候选里给模型看的是名字与只数，不是 creature id：它没有东西可以照抄。
    for candidate in proposal["candidates"]:
        assert candidate["premise"]
        assert set(candidate["roster"][0]) == {"name", "cr", "count"}


@pytest.mark.asyncio
async def test_the_context_carries_the_party_the_scene_and_the_offers(world) -> None:
    runtime, instance, pricing, table = world
    llm = _FakeLLM(lambda ids: {"candidate_id": ids[0]})
    await plan_wilderness_encounter(
        instance, {}, llm, pricing, table, "forest", "1-4", table_id=TABLE_ID,
        rng=CycleRng([1]),
    )
    _, raw, _ = llm.calls[0]
    context = json.loads(raw)
    assert context["environment"] == "forest" and context["tier"] == "1-4"
    assert context["party"]["size"] == 2
    assert context["candidates"]
    # 队伍与场景来自与"写一场"同一个上下文构造器，不是第二份。
    assert context["party"]["members"][0]["level"] == 1


@pytest.mark.asyncio
async def test_the_model_may_decline_the_whole_table(world) -> None:
    runtime, instance, pricing, table = world
    proposal = await plan_wilderness_encounter(
        instance, {}, _FakeLLM(lambda ids: {"candidate_id": ""}), pricing, table,
        "forest", "1-4", rng=CycleRng([1]),
    )
    assert proposal is None


@pytest.mark.asyncio
async def test_an_invented_id_is_refused(world) -> None:
    runtime, instance, pricing, table = world
    with pytest.raises(ValueError):
        await plan_wilderness_encounter(
            instance, {}, _FakeLLM(lambda ids: {"candidate_id": "forest/1-4#99"}),
            pricing, table, "forest", "1-4", rng=CycleRng([1]),
        )


@pytest.mark.asyncio
async def test_a_roster_smuggled_alongside_the_id_is_refused(world) -> None:
    runtime, instance, pricing, table = world
    with pytest.raises(ValueError):
        await plan_wilderness_encounter(
            instance, {},
            _FakeLLM(lambda ids: {
                "candidate_id": ids[0],
                "enemies": [{"creature": "wolf", "count": 40}],
            }),
            pricing, table, "forest", "1-4", rng=CycleRng([1]),
        )


@pytest.mark.asyncio
async def test_no_tool_call_is_a_failure_not_a_decline(world) -> None:
    runtime, instance, pricing, table = world
    with pytest.raises(ValueError):
        await plan_wilderness_encounter(
            instance, {}, _FakeLLM(lambda ids: None), pricing, table,
            "forest", "1-4", rng=CycleRng([1]),
        )


@pytest.mark.asyncio
async def test_the_price_is_the_instances_not_the_roll(world) -> None:
    runtime, instance, pricing, table = world
    proposal = await plan_wilderness_encounter(
        instance, {}, _FakeLLM(lambda ids: {"candidate_id": ids[0]}), pricing, table,
        "forest", "1-4", table_id=TABLE_ID, rng=CycleRng([1]),
    )
    assert proposal is not None
    expected = sum(
        pricing.budget.xp_for_cr(pricing.catalog[enemy["profile_id"]]["cr"])
        for enemy in proposal["enemies"]
    )
    assert proposal["balance"]["xp"] == expected
    assert proposal["balance"]["blocked"] is False
    assert proposal["balance"]["difficulty"] in {"low", "moderate", "high"}


@pytest.mark.asyncio
async def test_a_staged_roster_that_breaks_the_enemy_contract_never_ships(
    world, monkeypatch,
) -> None:
    """暂存与校验分属两层（`encounters` 不能引 `combat`），所以要有用例钉住上层确实在验。"""

    from src.rulesets.dnd2024.director import wilderness_encounter as module
    from src.rulesets.dnd2024.encounters import StagedEncounter

    runtime, instance, pricing, table = world
    broken = StagedEncounter(
        title="1 × Broken", premise="", roster=(),
        enemies=({"id": "broken-1"},),
    )
    monkeypatch.setattr(module, "stage_encounter", lambda *args, **kwargs: broken)
    with pytest.raises(ValueError):
        await module.plan_wilderness_encounter(
            instance, {}, _FakeLLM(lambda ids: {"candidate_id": ids[0]}), pricing, table,
            "forest", "1-4", rng=CycleRng([1]),
        )


@pytest.mark.asyncio
async def test_planning_writes_nothing(world) -> None:
    runtime, instance, pricing, table = world
    before = (
        deepcopy(ruleset_runtime.state(instance)),
        deepcopy(ruleset_runtime.event_ledger(instance)),
    )
    await plan_wilderness_encounter(
        instance, {}, _FakeLLM(lambda ids: {"candidate_id": ids[0]}), pricing, table,
        "forest", "1-4", rng=CycleRng([1]),
    )
    assert ruleset_runtime.state(instance) == before[0]
    assert ruleset_runtime.event_ledger(instance) == before[1]


@pytest.mark.asyncio
async def test_an_unknown_environment_is_refused(world) -> None:
    runtime, instance, pricing, table = world
    with pytest.raises(EncounterTableError):
        await plan_wilderness_encounter(
            instance, {}, _FakeLLM(lambda ids: {"candidate_id": ids[0]}), pricing, table,
            "underdark", "1-4", rng=CycleRng([1]),
        )


@pytest.mark.asyncio
async def test_the_runtime_delegate_uses_the_shipped_table() -> None:
    runtime, instance = _runtime_instance()
    llm = _FakeLLM(lambda ids: {"candidate_id": ids[0]})
    proposal = await runtime.plan_wilderness_encounter(
        instance, llm, "forest", "1-4", rng=CycleRng([1]),
    )
    assert proposal is not None
    assert proposal["source"]["table"] == TABLE_ID
    assert proposal["enemies"]


# ---- 审核修订：文案进目录 ----


def test_the_prompt_follows_the_game_language() -> None:
    """提示词是发给模型的，所以跟对局语言走；社区语言缺文案时回落英文。"""

    from src.rulesets.dnd2024.director.wilderness_encounter import _prompt

    assert _prompt("zh-CN").startswith("你是")
    assert _prompt("en").startswith("You are")
    assert _prompt("ja").startswith("You are")
    for language in ("zh-CN", "en"):
        assert "candidate_id" in _prompt(language), language


@pytest.mark.asyncio
async def test_the_model_is_asked_in_the_language_of_the_game(world) -> None:
    runtime, instance, pricing, table = world
    llm = _FakeLLM(lambda ids: {"candidate_id": ids[0]})

    await plan_wilderness_encounter(
        instance, {}, llm, pricing, table, "forest", "1-4", rng=CycleRng([1]),
    )

    assert llm.calls[0][0].startswith("You are the D&D 2024 wilderness encounter referee")


def test_a_refusal_names_the_offence_in_the_request_language() -> None:
    """拒绝原因是接口提示：请求语言是什么就是什么语言，并且带上出问题的那一项。"""

    from src.localization.messages import reset_request_language, set_request_language
    from src.rulesets.dnd2024.director.wilderness_encounter import _chosen

    def answer(**arguments):
        return SimpleNamespace(
            tool_calls=[{"name": WILDERNESS_ENCOUNTER_TOOL_NAME, "arguments": arguments}],
        )

    smuggled = answer(candidate_id="forest/1-4#1", enemies=[])
    invented = answer(candidate_id="forest/1-4#99")
    token = set_request_language("zh-CN")
    try:
        with pytest.raises(ValueError, match="不该有的字段: enemies"):
            _chosen((), smuggled)
        with pytest.raises(ValueError, match="不在候选里: forest/1-4#99"):
            _chosen((), invented)
        set_request_language("en")
        with pytest.raises(ValueError, match="may not set: enemies"):
            _chosen((), smuggled)
        with pytest.raises(ValueError, match="not among the candidates: forest/1-4#99"):
            _chosen((), invented)
    finally:
        reset_request_language(token)
