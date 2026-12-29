"""Regression coverage for dedicated check-model failures."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.commands.round_failure import get_round_failure
from src.commands.round_processor import CheckModelCallFailed, CheckModelNotConfigured
from src.engine.game_instance import GameState
from src.llm.client import LLMToolCallError
from src.webui.services.turns import submit_action
from test_turn_service import FakeApi, FakeInstance
from webapi_harness import web_api  # noqa: F401  # pytest fixture


@pytest.mark.asyncio
async def test_dedicated_provider_failure_does_not_use_offline_check_fallback(
    web_api, monkeypatch,
) -> None:
    """A failed dedicated provider must surface as configuration failure."""
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Check provider failure",
        players=[{"character_name": "Hero", "attributes": {"str": 12}}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.state = GameState.ACTIVE_JUDGMENT
    instance.action_queue = [{"user_id": uid, "text": "我调查石门"}]

    processor = api._handler._round_processor
    processor.check_model_enabled = True
    processor.check_llm_client = object()

    async def provider_failure(*_args, **_kwargs):
        raise LLMToolCallError("provider unavailable", frozenset({503}))

    monkeypatch.setattr("src.commands.round_checks.plan_round_checks", provider_failure)

    def offline_fallback_must_not_run(*_args, **_kwargs):
        raise AssertionError("dedicated check-model failure used offline fallback")

    monkeypatch.setattr(processor, "prepare_round_checks", offline_fallback_must_not_run)

    with pytest.raises(CheckModelCallFailed) as rejected:
        await processor.prepare_round_checks_ai(instance)

    assert rejected.value.failure_reason == "llm_upstream"
    assert rejected.value.status_codes == frozenset({503})
    assert instance.state == GameState.ACTIVE_JUDGMENT


@pytest.mark.asyncio
@pytest.mark.parametrize("calls", [
    RuntimeError("unsupported provider response"),
    [],
    [{"name": "other", "arguments": {"checks": []}}],
    [{"name": "dice_checks", "arguments": {"checks": []}}] * 2,
    [{"name": "dice_checks", "arguments": {}}],
    [{"name": "dice_checks", "arguments": {"checks": None}}],
    [{"name": "dice_checks", "arguments": {"checks": [{"player": "Hero", "target": True}]}}],
    [{"name": "dice_checks", "arguments": {"checks": [
        {"player": "Hero", "attribute": "str", "target": 12, "modifier": "unknown"},
    ]}}],
    [{"name": "dice_checks", "arguments": {"checks": [
        {"player": "Hero", "attribute": "str", "target": 12},
        {"player": "Unknown", "attribute": "str", "target": 12},
    ]}}],
], ids=["unexpected-planner-error", "missing-tool", "wrong-tool", "duplicate-tool", "missing-checks", "null-checks",
        "invalid-target", "invalid-modifier", "unresolved-player-in-batch"])
async def test_invalid_dedicated_plan_rolls_back_without_advancing(web_api, calls):
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world", "Invalid check plan",
        players=[{"character_name": "Hero", "attributes": {"str": 12}}],
    )
    key = created["game_key"]
    instance = registry.get(api._parse_key(key))
    uid = next(iter(instance.players))

    class Planner:
        async def call_tools(self, *_args, **_kwargs):
            if isinstance(calls, Exception):
                raise calls
            return SimpleNamespace(tool_calls=calls, total_tokens=1, provider_used="test")

    processor = api._handler._round_processor
    processor.check_model_enabled = True
    processor.check_llm_client = Planner()
    result = await api.submit_action(key, uid, "我查看公开告示栏")
    assert result["status"] == 502
    assert result["payload"]["error_code"] == "ROUND_PROCESSING_FAILED"
    assert result["payload"]["rolled_back"] is True
    assert result["payload"]["advanced"] is False
    assert instance.state == GameState.ACTIVE_ACTION


@pytest.mark.asyncio
async def test_invalid_check_plan_returns_safe_details_and_preserves_actions(web_api, caplog) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world", "Diagnostic check plan",
        players=[{"character_name": "Hero", "attributes": {"str": 12}}],
    )
    key = created["game_key"]
    instance = registry.get(api._parse_key(key))
    uid = next(iter(instance.players))

    class Planner:
        async def call_tools(self, *_args, **_kwargs):
            return SimpleNamespace(
                tool_calls=[{
                    "name": "dice_checks",
                    "arguments": {"checks": [
                        {"player": "MODEL_SECRET_VALUE", "attribute": "str", "target": 12},
                    ]},
                }],
                total_tokens=1,
                provider_used="test",
            )

    processor = api._handler._round_processor
    processor.check_model_enabled = True
    processor.check_llm_client = Planner()
    with caplog.at_level("WARNING", logger="trpg"):
        result = await api.submit_action(key, uid, "我仔细检查告示栏")

    assert result["status"] == 502
    payload = result["payload"]
    assert payload["error_code"] == "ROUND_PROCESSING_FAILED"
    assert payload["rolled_back"] is True
    assert payload["advanced"] is False
    expected = "checks[0] player 不存在"
    assert payload["error_details"] == [expected]
    assert expected in payload["error"]
    assert "已保留已提交的行动" in payload["error"]
    assert "推进回合" in payload["error"]
    assert "MODEL_SECRET_VALUE" not in payload["error"]
    assert "MODEL_SECRET_VALUE" not in caplog.text
    assert expected in caplog.text
    assert instance.state == GameState.ACTIVE_ACTION
    assert [item.get("text") for item in instance.action_queue] == ["我仔细检查告示栏"]


@pytest.mark.asyncio
async def test_retry_after_invalid_check_plan_settles_each_action_once(web_api) -> None:
    from src.engine.modules import progression_state

    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world", "Retry after invalid plan",
        players=[{"character_name": "Hero", "attributes": {"str": 12}}],
    )
    key = created["game_key"]
    instance = registry.get(api._parse_key(key))
    uid = next(iter(instance.players))

    class RetryPlanner:
        def __init__(self) -> None:
            self.calls = 0

        async def call_tools(self, *_args, **_kwargs):
            self.calls += 1
            checks = (
                [{"player": "Nobody", "attribute": "str", "target": 12}]
                if self.calls == 1
                else [{"player": "Hero", "attribute": "str", "target": 12}]
            )
            return SimpleNamespace(
                tool_calls=[{"name": "dice_checks", "arguments": {"checks": checks}}],
                total_tokens=1,
                provider_used="test",
            )

    processor = api._handler._round_processor
    processor.check_model_enabled = True
    planner = RetryPlanner()
    processor.check_llm_client = planner

    first = await api.submit_action(key, uid, "我仔细观察祭坛")
    assert first["status"] == 502
    assert instance.state == GameState.ACTIVE_ACTION
    assert [item.get("text") for item in instance.action_queue] == ["我仔细观察祭坛"]

    retried = await api.advance_turn(key, uid, force=True)
    assert retried["status"] == 200
    assert planner.calls == 2
    assert progression_state.round_value(instance) == 2
    assert all(
        str(check.get("actor_uid") or "") == uid
        for entry in instance.log
        for check in (entry.get("check_results") or [])
    )
    assert sum(len(entry.get("check_results") or []) for entry in instance.log) == 1


@pytest.mark.asyncio
async def test_check_plan_diagnostic_surfaces_player_not_submitted(web_api, caplog) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world", "Unsubmitted player diagnostic",
        players=[
            {"character_name": "Hero", "attributes": {"str": 12}},
            {"character_name": "Sidekick", "attributes": {"dex": 12}},
        ],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    first_uid, second_uid = list(instance.players)
    instance.action_queue = [{"user_id": first_uid, "text": "我观察四周"}]
    instance.state = GameState.ACTIVE_JUDGMENT

    class Planner:
        async def call_tools(self, *_args, **_kwargs):
            return SimpleNamespace(
                tool_calls=[{
                    "name": "dice_checks",
                    "arguments": {"checks": [
                        {"player": "Sidekick", "attribute": "dex", "target": 12},
                    ]},
                }],
                total_tokens=1,
                provider_used="test",
            )

    processor = api._handler._round_processor
    processor.check_model_enabled = True
    processor.check_llm_client = Planner()
    from src.commands.round_processor import InvalidCheckPlan
    with caplog.at_level("WARNING", logger="trpg"):
        with pytest.raises(InvalidCheckPlan) as rejected:
            await processor.prepare_round_checks_ai(instance)

    expected = "checks[0] 该玩家本轮未提交行动"
    assert rejected.value.details == (expected,)
    assert expected in caplog.text
    assert "Sidekick" not in caplog.text


@pytest.mark.asyncio
async def test_missing_dedicated_client_returns_409_for_submit_and_force_advance(web_api) -> None:
    """The missing-client guard must use the same structured recovery path."""
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Missing check client",
        players=[{"character_name": "Hero", "attributes": {"str": 12}}],
    )
    game_key = created["game_key"]
    instance = registry.get(api._parse_key(game_key))
    uid = next(iter(instance.players))
    processor = api._handler._round_processor
    processor.check_model_enabled = True
    processor.check_llm_client = None

    submitted = await api.submit_action(game_key, uid, "我调查石门")
    assert submitted["status"] == 409
    assert submitted["payload"]["error_code"] == "CHECK_MODEL_NOT_CONFIGURED"
    assert submitted["payload"]["advanced"] is False
    assert instance.state == GameState.ACTIVE_ACTION

    forced = await api.advance_turn(game_key, uid, force=True)
    assert forced["status"] == 409
    assert forced["payload"]["error_code"] == "CHECK_MODEL_NOT_CONFIGURED"
    assert instance.state == GameState.ACTIVE_ACTION

    # A save from the old RuntimeError path may leave a partially advanced
    # judgment state behind.  Force recovery must clear that stale phase too.
    instance.state = GameState.ACTIVE_JUDGMENT
    stale = await api.advance_turn(game_key, uid, force=True)
    assert stale["status"] == 409
    assert stale["payload"]["error_code"] == "CHECK_MODEL_NOT_CONFIGURED"
    assert instance.state == GameState.ACTIVE_ACTION


@pytest.mark.asyncio
async def test_direct_process_round_rolls_back_dedicated_provider_failure(
    web_api, monkeypatch,
) -> None:
    """Luck-timeout/CLI callers also leave judgment safely after a provider error."""
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Direct check provider failure",
        players=[{"character_name": "Hero", "attributes": {"str": 12}}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.state = GameState.ACTIVE_JUDGMENT
    instance.action_queue = [{"user_id": uid, "text": "我调查石门"}]
    processor = api._handler._round_processor
    processor.check_model_enabled = True
    processor.check_llm_client = object()

    async def provider_failure(*_args, **_kwargs):
        raise LLMToolCallError("provider unavailable", frozenset({503}))

    monkeypatch.setattr("src.commands.round_checks.plan_round_checks", provider_failure)

    with pytest.raises(CheckModelCallFailed) as rejected:
        await processor.process_round(instance)

    assert rejected.value.rolled_back is True
    assert rejected.value.failure_reason == "llm_upstream"
    assert instance.state == GameState.ACTIVE_ACTION
    recorded = get_round_failure(instance)
    assert isinstance(recorded, dict)
    assert recorded["failure_reason"] == "llm_upstream"
    assert recorded["http_status"] == 503


@pytest.mark.asyncio
async def test_check_model_error_is_not_reported_as_retryable_when_rollback_fails() -> None:
    """A failed abort/save must produce an explicit recovery error."""
    instance = FakeInstance()
    instance.try_advance_result = True
    instance.flip_state_on_advance = True
    api = FakeApi(instance)

    async def unconfigured(_instance):
        raise CheckModelNotConfigured("dedicated check model unavailable")

    async def save_failure(_instance):
        raise OSError("save unavailable")

    dependencies = replace(
        api.dependencies,
        prepare_round_checks_ai=unconfigured,
        save_instance=save_failure,
    )

    result = await submit_action(dependencies, "game", "gm", "调查石门")

    assert result["status"] == 500
    assert result["payload"]["error_code"] == "ROUND_ROLLBACK_FAILED"
    assert result["payload"]["advanced"] is False
    assert instance.state == GameState.ACTIVE_ACTION
