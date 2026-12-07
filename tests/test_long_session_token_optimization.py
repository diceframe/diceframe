"""Contract and regression tests for 100-round token optimization."""

from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace

import aiohttp
import pytest

from src.commands.check_planner import plan_round_checks
from src.commands.narrative_quality import (
    _bounded_json,
    build_narrative_review_state,
    review_narrative_semantics,
)
from src.commands.prompt_composer import PromptComposer
from src.commands.round_llm import (
    _MULTISTEP_SYSTEM_PROMPT,
    append_multistep_analysis,
    call_llm_with_tag_retry,
)
from src.engine.game_instance import GameInstance
from src.engine.modules import game_config, narrative_notes, progression_state, session_stats
from src.engine.plot_tracker import PlotTracker
from src.engine.world_state import apply_world_ops
from src.llm.client import (
    LLMClient,
    LLMResponse,
    LLMToolResponse,
    OutputTruncatedError,
    ProviderConfig,
)
from src.llm.context_builder import (
    _compact_npcs_view,
    _estimate_tokens,
    _format_history,
    build_context,
    build_player_safe_context,
)
from src.llm.tools import DICE_CHECKS_TOOL, build_dice_checks_tool
from src.memory.summarizer import _SUMMARY_SYSTEM_PROMPT, summarize


def _make_long_log(rounds: int = 100) -> list[dict]:
    entries: list[dict] = []
    for r in range(1, rounds + 1):
        is_key = r % 2 == 0
        gm_text = (
            f"第{r}轮关键剧情：调查员发现了重要线索并遭遇守卫攻击。" * 6
            if is_key
            else f"第{r}轮普通经过：石板街道寂静无声，远处钟楼传来钟响。" * 6
        )
        entries.append({
            "round": r,
            "actions": [{"user_id": "u1", "text": f"第{r}轮行动：继续探索走廊。"}],
            "gm_response": gm_text,
            "state_changes": [f"获得线索{r}"] if is_key else [],
            "tags_summary": {"tags": [f"NPC:守卫{r}"] if is_key else []},
        })
    return entries


def test_format_history_keeps_newest_rounds_when_budget_is_tight() -> None:
    log = _make_long_log(30)
    rendered = _format_history(log, max_chars=2600, language="zh-CN")
    assert "[Round 30]" in rendered
    assert "[Round 26]" in rendered
    assert "[Round 24]" in rendered
    # Must prefer newer key rounds over Round 2 when constrained by max_chars.
    assert "[Round 2]" not in rendered


def test_format_history_auto_tier_caps_100_round_growth() -> None:
    log = _make_long_log(100)
    unbounded = _format_history(log, max_chars=24320, language="zh-CN", auto_tier=False)
    tiered = _format_history(log, max_chars=24320, language="zh-CN", auto_tier=True)

    assert len(tiered) < len(unbounded) * 0.5
    # Latest 5 rounds kept in full; older than 30 rounds deferred to summary/memory.
    assert "[Round 100]" in tiered
    assert "[Round 96]" in tiered
    assert "[Round 1]" not in tiered
    assert "[Round 50]" not in tiered


@pytest.mark.asyncio
async def test_build_context_orders_stable_prefix_and_keeps_system_prompt_stable(tmp_path) -> None:
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    (prompts_dir / "gm_system_zh.md").write_text("BASE_GM_PROMPT", encoding="utf-8")
    composer = PromptComposer(prompts_dir, tmp_path / "rules", context_recent_rounds=6)

    instance = GameInstance(game_key=("web", "stable-prefix", "bot"))
    instance.language = "zh-CN"
    instance.players["u1"] = {"character_name": "艾琳", "character_sheet": {"hp": 10, "max_hp": 10}}
    instance.plot_tracker = PlotTracker()
    instance.log = _make_long_log(20)
    narrative_notes.replace_summary(instance, {"narrative": "此前已经抵达古堡入口。"})

    sys_before = composer.compose_gm_prompt(instance)
    instance.plot_tracker.apply_update({"quests": [{"title": "寻找钥匙", "status": "active"}]}, round_number=21)
    sys_after = composer.compose_gm_prompt(instance)

    # Dynamic plot changes must not invalidate the cached system prompt prefix.
    assert sys_before == sys_after
    assert "寻找钥匙" not in sys_after

    context = await composer.build_user_context(
        instance,
        sys_after,
        [{"id": "castle", "type": "location", "tier": "core", "name": "古堡", "content": "阴森的旧堡垒。"}],
        "我推开大门。",
        provider_name="deepseek",
        authoritative_events_text="【已结算战斗事实】\n[]",
    )
    assert "寻找钥匙" in context
    # Stable/slow blocks precede volatile Game State, Player Message, and authoritative blocks.
    assert context.index("【当前相关世界设定】") < context.index("【对话历史】")
    assert context.index("【对话历史】") < context.index("【游戏状态】")
    assert context.index("【游戏状态】") < context.index("【玩家发言】")
    assert context.index("【玩家发言】") < context.index("【已结算战斗事实】")
    # Explicit context_recent_rounds=6 respected.
    assert "[Round 20]" in context
    assert "[Round 15]" in context
    assert "[Round 14]" not in context


@pytest.mark.asyncio
async def test_player_safe_context_respects_recent_rounds_and_auto_tier() -> None:
    instance = GameInstance(game_key=("web", "player-safe-tier", "bot"))
    instance.language = "zh-CN"
    instance.players["u1"] = {"character_name": "艾琳", "character_sheet": {"hp": 10}}
    instance.log = _make_long_log(80)

    bounded = await build_player_safe_context(
        instance, "GM", [], "我记得最近发生了什么？", "u1",
        provider_name="deepseek", context_recent_rounds=4,
    )
    assert "[Round 80]" in bounded
    assert "[Round 77]" in bounded
    assert "[Round 76]" not in bounded

    auto_ctx = await build_player_safe_context(
        instance, "GM", [], "我记得最近发生了什么？", "u1",
        provider_name="deepseek",
    )
    assert "[Round 80]" in auto_ctx
    assert "[Round 1]" not in auto_ctx


def test_compact_npcs_view_folds_inactive_npcs_without_mutating_source() -> None:
    source_npcs = {
        f"npc_{i}": {
            "character_name": f"人物{i}",
            "relation": "friendly",
            "status": "alive",
            "backstory": "很长的历史背景描述" * 30,
            "notes": "额外笔记" * 20,
        }
        for i in range(15)
    }
    original_snapshot = deepcopy(source_npcs)
    state = {"scene": "酒馆内，人物2正在擦拭酒杯。", "npcs": source_npcs}

    _compact_npcs_view(state, active_text="酒馆内，人物2正在擦拭酒杯。人物10也在旁边。")

    # Active NPCs retain full records; inactive NPCs drop verbose fields while keeping roster identity.
    assert "backstory" in state["npcs"]["npc_2"]
    assert "backstory" in state["npcs"]["npc_10"]
    assert "backstory" not in state["npcs"]["npc_0"]
    assert state["npcs"]["npc_0"]["character_name"] == "人物0"
    assert state["npcs"]["npc_0"]["relation"] == "friendly"
    # Source dict on instance must never be mutated.
    assert source_npcs == original_snapshot


@pytest.mark.asyncio
async def test_summarize_uses_compact_system_prompt_and_records_tokens() -> None:
    captured: list[dict] = []

    class _FakeLLM:
        async def call(self, **kwargs):
            captured.append(kwargs)
            return LLMResponse(
                content='{"narrative":"紧凑摘要","key_facts":[{"type":"clue","content":"找到钥匙"}]}',
                narration="紧凑摘要",
                state_update=None,
                memory_delta=None,
                info_asymmetry=None,
                plot_update=None,
                total_tokens=321,
                is_narration_only=False,
                provider_used="test",
            )

    instance = GameInstance(game_key=("web", "sum-opt", "bot"))
    instance.log = _make_long_log(10)

    await summarize(instance, _FakeLLM(), "", max_tokens=1024)

    assert len(captured) == 1
    assert captured[0]["system_prompt"] == _SUMMARY_SYSTEM_PROMPT
    assert session_stats.total_tokens(instance) == 321
    assert session_stats.total_llm_calls(instance) == 0


@pytest.mark.asyncio
async def test_multistep_analysis_uses_compact_snapshot_and_records_tokens() -> None:
    captured: list[dict] = []

    class _FakeLLM:
        async def call(self, **kwargs):
            captured.append(kwargs)
            return SimpleNamespace(content='{"situation":"激战中"}', total_tokens=180)

    instance = GameInstance(game_key=("web", "multi-opt", "bot"))
    game_config.replace_entry_point(instance, "web")
    instance.players["u1"] = {"character_name": "艾琳", "character_sheet": {"hp": 12, "max_hp": 15}}
    narrative_notes.replace_scene(instance, "石桥上，强盗首领举起战斧。")
    instance.npcs = {"bandit": {"character_name": "强盗首领", "relation": "hostile"}}
    huge_context = "HUGE_HISTORY_MARKER " * 1500

    result = await append_multistep_analysis(
        _FakeLLM(), instance, huge_context, "我拔剑攻击强盗首领！", 4096,
    )

    assert "局势分析（内部参考）" in result
    assert len(captured) == 1
    # Compact analyst prompt, pinned to the table language; the GM prompt is
    # never re-submitted.
    assert captured[0]["system_prompt"].startswith(_MULTISTEP_SYSTEM_PROMPT)
    assert "中文" in captured[0]["system_prompt"]
    assert "HUGE_HISTORY_MARKER" not in captured[0]["user_message"]
    assert captured[0]["max_tokens"] <= 512
    assert len(captured[0]["user_message"]) < 2500
    assert session_stats.total_tokens(instance) == 180


def test_build_dice_checks_tool_trims_unused_branches_without_mutating_canonical() -> None:
    original = deepcopy(DICE_CHECKS_TOOL)

    d20_slim = build_dice_checks_tool(
        dice_system="d20",
        include_overreach=False,
        include_world_requirements=False,
        include_companions=False,
        include_idea_roll=False,
    )
    d20_props = d20_slim["function"]["parameters"]["properties"]
    assert "overreach" not in d20_props
    assert "world_requirements" not in d20_props
    assert "world_time_advance" in d20_props
    assert "economy_actions" in d20_props
    check_props = d20_props["checks"]["items"]["properties"]
    assert "actor" not in check_props
    assert "difficulty" not in check_props
    assert "opponent_skill" not in check_props
    assert "idea" not in check_props["kind"]["enum"]
    assert len(json.dumps(d20_slim, ensure_ascii=False)) < len(json.dumps(DICE_CHECKS_TOOL, ensure_ascii=False)) - 2500

    d100_slim = build_dice_checks_tool(
        dice_system="d100",
        include_overreach=False,
        include_world_requirements=False,
        include_companions=False,
        include_idea_roll=True,
        include_difficulty_levels=True,
    )
    d100_check_props = d100_slim["function"]["parameters"]["properties"]["checks"]["items"]["properties"]
    assert "target" not in d100_check_props
    assert "dc_reason" not in d100_check_props
    assert "difficulty" in d100_check_props
    assert "idea" in d100_check_props["kind"]["enum"]

    econ_only = build_dice_checks_tool(economy_only=True)
    assert set(econ_only["function"]["parameters"]["properties"]) == {"checks", "economy_actions"}
    assert len(json.dumps(econ_only, ensure_ascii=False)) < len(json.dumps(DICE_CHECKS_TOOL, ensure_ascii=False)) * 0.5

    assert DICE_CHECKS_TOOL == original


@pytest.mark.asyncio
async def test_plan_round_checks_uses_slim_schema_when_optional_features_absent(monkeypatch) -> None:
    monkeypatch.delenv("TRPG_OVERREACH_GUARD", raising=False)
    captured_tools: list[dict] = []

    class _FakeToolLLM:
        async def call_tools(self, system, user, *, tools, **kwargs):
            captured_tools.extend(tools)
            return LLMToolResponse(
                tool_calls=[{"name": "dice_checks", "arguments": {"checks": []}}],
                total_tokens=42,
                provider_used="test",
            )

    instance = GameInstance(game_key=("web", "planner-slim", "bot"))
    instance.players["u1"] = {"character_name": "艾琳", "character_sheet": {"attributes": {"str": 12}}}
    instance.action_queue = [{"user_id": "u1", "text": "我推门看看。"}]

    planned, meta = await plan_round_checks(instance, None, _FakeToolLLM())
    assert planned == []
    assert meta["available"] is True
    props = captured_tools[0]["function"]["parameters"]["properties"]
    assert "overreach" not in props
    assert "world_requirements" not in props


@pytest.mark.asyncio
async def test_semantic_review_state_excludes_gm_secrets_and_records_tokens() -> None:
    instance = GameInstance(game_key=("web", "review-opt", "bot"))
    narrative_notes.replace_scene(instance, "旅店大厅，老格里莫正在擦桌子。")
    instance.npcs = {
        f"npc_{i}": {"character_name": f"路人{i}", "status": "alive"}
        for i in range(25)
    }
    instance.npcs["grimo"] = {"character_name": "老格里莫", "status": "alive"}
    apply_world_ops(instance, [
        {"op": "set_fact", "key": "public_weather", "value": "rain", "visibility": "public"},
        {"op": "set_fact", "key": "gm_secret_killer", "value": "butler", "visibility": "gm"},
    ])

    state = build_narrative_review_state(instance)
    assert len(state["npcs"]) <= 12
    assert "grimo" in state["npcs"]
    assert state["world_state"]["facts"] == {"public_weather": "rain"}
    assert "gm_secret_killer" not in json.dumps(state, ensure_ascii=False)

    class _Reviewer:
        async def call(self, **kwargs):
            return SimpleNamespace(content='{"pass":true,"issues":[]}', total_tokens=95)

    issues = await review_narrative_semantics(
        _Reviewer(),
        instance,
        actions_text="和老格里莫打招呼",
        narration="老格里莫朝你点头。",
        state_update={},
        canonical_state=state,
    )
    assert issues == []
    assert session_stats.total_tokens(instance) == 95


@pytest.mark.asyncio
async def test_call_llm_with_tag_retry_records_discarded_attempt_tokens() -> None:
    outputs = [
        LLMResponse(
            content="", narration="", state_update=None, memory_delta=None,
            info_asymmetry=None, plot_update=None, total_tokens=400,
            is_narration_only=False, provider_used="test",
        ),
        LLMResponse(
            content="门开了。\n---\nNONE", narration="门开了。", state_update=None,
            memory_delta=None, info_asymmetry=None, plot_update=None, total_tokens=350,
            is_narration_only=False, provider_used="test",
        ),
    ]

    class _Writer:
        async def call(self, **kwargs):
            return outputs.pop(0)

    instance = GameInstance(game_key=("web", "retry-usage", "bot"))
    response, _ = await call_llm_with_tag_retry(
        _Writer(),
        instance,
        "GM",
        "ctx",
        "hp_based",
        [],
        512,
        quality_gate=lambda cand, _data: ["empty_narration"] if not cand.narration else [],
        quality_repair_instruction=lambda _issues: "fix",
    )

    assert response.total_tokens == 350
    # The discarded attempt's 400 tokens were recorded; final response's 350 is
    # returned to the caller as before.
    assert session_stats.total_tokens(instance) == 400


@pytest.mark.asyncio
async def test_anthropic_prompt_caching_and_cache_token_accounting(monkeypatch) -> None:
    captured: list[dict] = []

    class _FakeResp:
        status = 200
        headers = {}
        request_info = None
        history = ()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self):
            return {
                "content": [{"type": "text", "text": "回应。\n---\nNONE"}],
                "stop_reason": "end_turn",
                "usage": {
                    "input_tokens": 50,
                    "cache_creation_input_tokens": 200,
                    "cache_read_input_tokens": 1800,
                    "output_tokens": 100,
                },
            }

    class _FakeSession:
        def post(self, url, **kwargs):
            captured.append(kwargs["json"])
            return _FakeResp()

    provider = ProviderConfig("claude", "https://synthetic.invalid", "k", "claude-sonnet", api_format="anthropic")
    client = LLMClient([provider], "claude")

    async def _session():
        return _FakeSession()

    monkeypatch.setattr(client, "_get_session", _session)

    long_system = "S" * 1500
    resp = await client._call_anthropic(provider, long_system, "user", 0.7, 256)
    assert isinstance(captured[0]["system"], list)
    assert captured[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert resp.total_tokens == 50 + 200 + 1800 + 100

    # Short prompts stay plain strings for backwards compatibility.
    await client._call_anthropic(provider, "short", "user", 0.7, 256)
    assert captured[1]["system"] == "short"


def test_100_round_cumulative_history_tokens_stay_bounded() -> None:
    log = _make_long_log(100)
    cumulative_before = sum(
        _estimate_tokens(_format_history(log[:r], 24320, "zh-CN", auto_tier=False))
        for r in range(1, 100)
    )
    cumulative_after = sum(
        _estimate_tokens(_format_history(log[:r], 24320, "zh-CN", auto_tier=True))
        for r in range(1, 100)
    )
    assert cumulative_after < cumulative_before * 0.55


def test_bounded_json_keeps_sections_intact_or_wraps_validly() -> None:
    canonical = {
        "scene": "S" * 1500,
        "players": {"u1": {"character_name": "艾琳"}},
        "npcs": {f"npc_{i}": {"name": "人" * 100} for i in range(12)},
        "plot": "P" * 1200,
        "world_state": {"facts": {"weather": "rain"}},
    }
    text = _bounded_json(canonical, 3000)
    assert len(text) <= 3000
    parsed = json.loads(text)
    assert isinstance(parsed, dict)
    # Whole top-level sections are dropped instead of cutting JSON mid-object.
    assert all(isinstance(v, (dict, list, str)) for v in parsed.values())

    # A single oversized scalar still yields a parseable wrapper, never half-cut JSON.
    wrapped = _bounded_json("X" * 5000, 300)
    assert len(wrapped) <= 300
    payload = json.loads(wrapped)
    assert payload["truncated"] is True
    assert payload["text"].lstrip('"').startswith("XXXX")


@pytest.mark.asyncio
async def test_semantic_review_packet_stays_parseable_when_bounded() -> None:
    captured: list[str] = []

    class _Reviewer:
        async def call(self, **kwargs):
            captured.append(kwargs["user_message"])
            return SimpleNamespace(content='{"pass":true,"issues":[]}', total_tokens=10)

    instance = GameInstance(game_key=("web", "review-bounded", "bot"))
    canonical = {
        "scene": "S" * 1200,
        "players": {"u1": {"character_name": "艾琳"}},
        "npcs": {f"npc_{i}": {"name": "人" * 100, "status": "alive"} for i in range(12)},
        "plot": "P" * 1200,
        "world_state": {"clock": "dusk", "facts": {"weather": "rain"}},
    }
    big_update = {
        "scene_change": "X" * 4000,
        "hp": {"u1": 3},
        "plot_update": {"hooks": ["Y" * 2000]},
    }

    issues = await review_narrative_semantics(
        _Reviewer(),
        instance,
        actions_text="A" * 5000,
        narration="N" * 5000,
        state_update=big_update,
        canonical_state=canonical,
    )

    assert issues == []
    packet = json.loads(captured[0])
    assert len(packet["canonical_state"]) <= 3000
    assert len(packet["state_update"]) <= 2000
    assert isinstance(json.loads(packet["canonical_state"]), dict)
    assert json.loads(packet["state_update"])["hp"] == {"u1": 3}


@pytest.mark.asyncio
async def test_anthropic_tool_schema_gets_cache_breakpoint(monkeypatch) -> None:
    captured: list[dict] = []

    class _FakeResp:
        status = 200
        headers = {}
        request_info = None
        history = ()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self):
            return {
                "content": [{"type": "tool_use", "name": "dice_checks", "input": {"checks": []}}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }

    class _FakeSession:
        def post(self, url, **kwargs):
            captured.append(kwargs["json"])
            return _FakeResp()

    provider = ProviderConfig("claude", "https://synthetic.invalid", "k", "claude-sonnet", api_format="anthropic")
    client = LLMClient([provider], "claude")

    async def _session():
        return _FakeSession()

    monkeypatch.setattr(client, "_get_session", _session)
    await client._call_tools_anthropic(
        provider, "S" * 1500, "user", tools=[DICE_CHECKS_TOOL], temperature=0.0, max_tokens=256,
    )

    body = captured[0]
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["tools"][-1]["cache_control"] == {"type": "ephemeral"}


@pytest.mark.asyncio
async def test_anthropic_stream_caching_and_truncated_usage(monkeypatch) -> None:
    captured: list[dict] = []

    def _lines(stop_reason: str, output_tokens: int) -> list[str]:
        return [
            (
                'data: {"type":"message_start","message":{"usage":'
                '{"input_tokens":50,"cache_creation_input_tokens":200,'
                '"cache_read_input_tokens":1800}}}'
            ),
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"回应。"}}',
            (
                'data: {"type":"message_delta","delta":{"stop_reason":"%s"},'
                '"usage":{"output_tokens":%d}}' % (stop_reason, output_tokens)
            ),
        ]

    class _FakeStreamResp:
        status = 200
        headers = {}
        request_info = None
        history = ()

        def __init__(self, lines):
            self._lines = lines

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        @property
        def content(self):
            async def _iter():
                for line in self._lines:
                    yield (line + "\n").encode("utf-8")

            return _iter()

    class _FakeSession:
        def __init__(self, lines):
            self._lines = lines

        def post(self, url, **kwargs):
            captured.append(kwargs["json"])
            return _FakeStreamResp(self._lines)

    provider = ProviderConfig("claude", "https://synthetic.invalid", "k", "claude-sonnet", api_format="anthropic")
    client = LLMClient([provider], "claude")

    async def _session_ok():
        return _FakeSession(_lines("end_turn", 100))

    monkeypatch.setattr(client, "_get_session", _session_ok)
    content, total, stop = await client._stream_anthropic(provider, "S" * 1500, "user", 0.7, 256)
    assert content == "回应。"
    assert stop == "end_turn"
    assert total == 50 + 200 + 1800 + 100
    assert captured[0]["system"][0]["cache_control"] == {"type": "ephemeral"}

    async def _session_truncated():
        return _FakeSession(_lines("max_tokens", 77))

    monkeypatch.setattr(client, "_get_session", _session_truncated)
    with pytest.raises(OutputTruncatedError) as excinfo:
        await client._stream_anthropic(provider, "short", "user", 0.7, 256)
    # Billed tokens of the discarded attempt stay available to the retry layer.
    assert excinfo.value.billed_tokens == 50 + 200 + 1800 + 77
    assert captured[1]["system"] == "short"


@pytest.mark.asyncio
async def test_plan_round_checks_keeps_overreach_when_guard_enabled(monkeypatch) -> None:
    monkeypatch.setenv("TRPG_OVERREACH_GUARD", "1")
    captured_tools: list[dict] = []

    class _FakeToolLLM:
        async def call_tools(self, system, user, *, tools, **kwargs):
            captured_tools.extend(tools)
            return LLMToolResponse(
                tool_calls=[{"name": "dice_checks", "arguments": {"checks": []}}],
                total_tokens=42,
                provider_used="test",
            )

    instance = GameInstance(game_key=("web", "planner-overreach", "bot"))
    instance.players["u1"] = {"character_name": "艾琳", "character_sheet": {"attributes": {"str": 12}}}
    instance.action_queue = [{"user_id": "u1", "text": "我推门看看。"}]

    await plan_round_checks(instance, None, _FakeToolLLM())
    props = captured_tools[0]["function"]["parameters"]["properties"]
    assert "overreach" in props


def _has_cache_breakpoint(body: dict) -> bool:
    system = body.get("system")
    return isinstance(system, list) or any(
        isinstance(tool, dict) and "cache_control" in tool for tool in body.get("tools") or []
    )


class _AnthropicFakeResponse:
    headers = {}
    history = ()
    request_info = SimpleNamespace(
        real_url="https://synthetic.invalid/v1/messages", url="https://synthetic.invalid/v1/messages",
        method="POST", headers={},
    )

    def __init__(self, *, status: int = 200, payload: dict | None = None,
                 stream_lines: list[str] | None = None) -> None:
        self.status = status
        self._payload = payload or {}
        self._stream_lines = stream_lines or []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def text(self):
        return '{"type":"error","error":{"type":"invalid_request_error","message":"not supported"}}'

    async def json(self):
        return self._payload

    @property
    def content(self):
        async def _iter():
            for line in self._stream_lines:
                yield (line + "\n").encode("utf-8")

        return _iter()


class _AnthropicEndpoint:
    """Synthetic Anthropic-format endpoint that may reject requests carrying cache breakpoints."""

    def __init__(self, *, reject_cache: bool = False, reject_all: bool = False, status: int = 400,
                 payload: dict | None = None, stream_lines: list[str] | None = None) -> None:
        self.bodies: list[dict] = []
        self.reject_cache = reject_cache
        self.reject_all = reject_all
        self.status = status
        self.payload = payload
        self.stream_lines = stream_lines

    def post(self, url, **kwargs):
        self.bodies.append(kwargs["json"])
        if self.reject_all or (self.reject_cache and _has_cache_breakpoint(kwargs["json"])):
            return _AnthropicFakeResponse(status=self.status)
        return _AnthropicFakeResponse(payload=self.payload, stream_lines=self.stream_lines)


def _anthropic_client(monkeypatch, endpoint: _AnthropicEndpoint):
    provider = ProviderConfig("claude", "https://synthetic.invalid", "k", "claude-sonnet", api_format="anthropic")
    client = LLMClient([provider], "claude")

    async def _session():
        return endpoint

    monkeypatch.setattr(client, "_get_session", _session)
    return client, provider


_ANTHROPIC_SSE = [
    'data: {"type":"message_start","message":{"usage":{"input_tokens":50}}}',
    'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"回应。"}}',
    'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":100}}',
]
_ANTHROPIC_TOOL_USE = {
    "content": [{"type": "tool_use", "name": "dice_checks", "input": {"checks": []}}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 10, "output_tokens": 5},
}
_ANTHROPIC_TEXT = {
    "content": [{"type": "text", "text": "回应。"}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 10, "output_tokens": 5},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["chat", "stream", "tools"])
async def test_anthropic_cache_control_falls_back_once_and_sticks(monkeypatch, path) -> None:
    endpoint = _AnthropicEndpoint(
        reject_cache=True,
        payload=_ANTHROPIC_TOOL_USE if path == "tools" else _ANTHROPIC_TEXT,
        stream_lines=_ANTHROPIC_SSE,
    )
    client, provider = _anthropic_client(monkeypatch, endpoint)
    long_system = "S" * 1500

    async def invoke():
        if path == "chat":
            return await client._call_anthropic(provider, long_system, "user", 0.7, 256)
        if path == "stream":
            return await client._stream_anthropic(provider, long_system, "user", 0.7, 256)
        return await client.call_tools(long_system, "user", tools=[DICE_CHECKS_TOOL])

    result = await invoke()
    cached, plain = endpoint.bodies[0], endpoint.bodies[1]
    # The cached form is tried first; only its rejection triggers one plain resend.
    assert _has_cache_breakpoint(cached) is True
    assert _has_cache_breakpoint(plain) is False
    expected = {**cached, "system": long_system}
    if path == "tools":
        # Only the breakpoint leaves the tool schemas; the schemas themselves stay.
        expected["tools"] = [
            {key: value for key, value in tool.items() if key != "cache_control"}
            for tool in cached["tools"]
        ]
        assert expected["tools"] != cached["tools"]
    assert plain == expected
    if path == "tools":
        assert result.tool_calls == [{"name": "dice_checks", "arguments": {"checks": []}}]
        # Both HTTP attempts stay on the usage ledger: the rejected one has unknown usage.
        assert result.attempted_requests == 2
        assert result.usage["unknown_usage_requests"] == 1
    else:
        assert "回应。" in (result.content if path == "chat" else result[0])

    # Remembered per provider: later requests go out without breakpoints at all.
    await invoke()
    assert len(endpoint.bodies) == 3
    assert _has_cache_breakpoint(endpoint.bodies[2]) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 404, 429, 500])
async def test_anthropic_cache_control_is_not_negotiated_on_other_statuses(monkeypatch, status) -> None:
    endpoint = _AnthropicEndpoint(reject_cache=True, status=status)
    client, provider = _anthropic_client(monkeypatch, endpoint)

    with pytest.raises(aiohttp.ClientResponseError) as excinfo:
        await client._call_anthropic(provider, "S" * 1500, "user", 0.7, 256)

    assert excinfo.value.status == status
    assert len(endpoint.bodies) == 1
    assert client._anthropic_prompt_cache_unsupported == set()


@pytest.mark.asyncio
async def test_anthropic_rejection_unrelated_to_caching_does_not_disable_it(monkeypatch) -> None:
    endpoint = _AnthropicEndpoint(reject_all=True, payload=_ANTHROPIC_TEXT)
    client, provider = _anthropic_client(monkeypatch, endpoint)

    with pytest.raises(aiohttp.ClientResponseError) as excinfo:
        await client._call_anthropic(provider, "S" * 1500, "user", 0.7, 256)

    assert excinfo.value.status == 400
    assert len(endpoint.bodies) == 2
    assert client._anthropic_prompt_cache_unsupported == set()

    # Once the endpoint accepts requests again (say the output budget was fixed),
    # prompt caching is still attempted instead of having been switched off for good.
    endpoint.reject_all = False
    await client._call_anthropic(provider, "S" * 1500, "user", 0.7, 256)
    assert _has_cache_breakpoint(endpoint.bodies[2]) is True


@pytest.mark.asyncio
async def test_anthropic_request_without_cache_breakpoint_is_sent_once(monkeypatch) -> None:
    endpoint = _AnthropicEndpoint(reject_all=True)
    client, provider = _anthropic_client(monkeypatch, endpoint)

    with pytest.raises(aiohttp.ClientResponseError):
        await client._call_anthropic(provider, "short", "user", 0.7, 256)

    assert len(endpoint.bodies) == 1


class _OpenAIUsageSession:
    def __init__(self, *, usage, stream: bool = False) -> None:
        self.usage = usage
        self.stream = stream

    def post(self, url, **kwargs):
        return _OpenAIUsageResponse(self.usage, stream=self.stream)


class _OpenAIUsageResponse:
    status = 200
    headers = {}
    request_info = None
    history = ()

    def __init__(self, usage, *, stream: bool) -> None:
        self.usage = usage
        self.stream = stream

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self):
        choice = {"finish_reason": "length", "message": {"content": "半截正文"}}
        return {"choices": [choice], "usage": self.usage}

    @property
    def content(self):
        async def _iter():
            chunk = {"choices": [{"delta": {"content": "半截正文"}, "finish_reason": "length"}]}
            yield ("data: " + json.dumps(chunk) + "\n").encode("utf-8")
            if self.usage is not None:
                yield ("data: " + json.dumps({"usage": self.usage}) + "\n").encode("utf-8")
            yield b"data: [DONE]\n"

        return _iter()


@pytest.mark.asyncio
@pytest.mark.parametrize("path,usage,billed", [
    ("chat", {"total_tokens": 1234}, 1234),
    ("chat", None, 0),
    ("stream", {"total_tokens": 1234}, 1234),
    ("stream", None, 0),
], ids=["chat", "chat-unreported", "stream", "stream-unreported"])
async def test_openai_truncated_attempt_carries_its_billed_tokens(monkeypatch, path, usage, billed) -> None:
    session = _OpenAIUsageSession(usage=usage, stream=path == "stream")
    provider = ProviderConfig("deepseek", "https://synthetic.invalid", "k", "deepseek-chat")
    client = LLMClient([provider], "deepseek")

    async def _session():
        return session

    monkeypatch.setattr(client, "_get_session", _session)

    with pytest.raises(OutputTruncatedError) as excinfo:
        if path == "chat":
            await client._call_openai_compatible(provider, "system", "user", 0.7, 256)
        else:
            await client._stream_openai_compatible(provider, "system", "user", 0.7, 256)

    # The OpenAI-format paths bill discarded attempts like the Anthropic ones do.
    assert excinfo.value.billed_tokens == billed


# Over the 3000-character packet cap, with the scene and the plot as its largest sections.
_TIGHT_CANONICAL = {
    "scene": "S" * 1200,
    "players": {"u1": {"character_name": "艾琳", "hp": 10}},
    "npcs": {"npc_0": {"name": "路人甲", "status": "alive"}},
    "world_state": {"facts": {"weather": "W" * 700}},
    "plot": "P" * 1200,
}


def test_bounded_json_keeps_the_listed_sections_when_the_packet_is_tight() -> None:
    # Without an order the largest section goes first, and that is the scene.
    assert "scene" not in json.loads(_bounded_json(_TIGHT_CANONICAL, 3000))

    ordered_text = _bounded_json(
        _TIGHT_CANONICAL, 3000, keep_order=("scene", "players", "world_state", "plot"),
    )
    assert len(ordered_text) <= 3000
    ordered = json.loads(ordered_text)
    # Unlisted sections go first (npcs), then the listed ones from the end (plot).
    assert set(ordered) == {"scene", "players", "world_state"}


@pytest.mark.asyncio
async def test_semantic_review_packet_keeps_the_scene_when_bounded() -> None:
    captured: list[str] = []

    class _Reviewer:
        async def call(self, **kwargs):
            captured.append(kwargs["user_message"])
            return SimpleNamespace(content='{"pass":true,"issues":[]}', total_tokens=10)

    instance = GameInstance(game_key=("web", "review-scene-kept", "bot"))

    await review_narrative_semantics(
        _Reviewer(), instance, actions_text="A", narration="N", state_update={},
        canonical_state=_TIGHT_CANONICAL,
    )

    kept = json.loads(json.loads(captured[0])["canonical_state"])
    assert "scene" in kept
    assert "npcs" not in kept
