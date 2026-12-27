"""Regression tests for relay/LLM round failure diagnostics, fallback short-circuit, and SSE visibility."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import aiohttp
import pytest

from src.commands.round_checks import CheckModelCallFailed
from src.commands.round_failure import format_failure_message, get_round_failure, project_round_failure
from src.engine.game_instance import GameState
from src.llm.client import LLMClient, LLMToolCallError, ProviderConfig
from src.llm.error_summary import LLMRequestError, sanitize_upstream_error
from webapi_harness import web_api  # noqa: F401  # pytest fixture

_DICE_TOOL = {
    "type": "function",
    "function": {
        "name": "dice_checks",
        "description": "Plan checks",
        "parameters": {"type": "object", "properties": {"checks": {"type": "array"}}},
    },
}


class _ErrorResponse:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body
        self.headers = {}
        self.request_info = SimpleNamespace(real_url="https://relay.example.com/v1/chat/completions")
        self.history = ()

    async def text(self) -> str:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


class _JsonContentResponse:
    status = 200
    headers: dict[str, str] = {}

    def __init__(self, content: str) -> None:
        self._content = content

    async def json(self) -> dict:
        return {
            "choices": [{"message": {"content": self._content}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 12},
        }

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


class _RecordingSession:
    def __init__(self, behaviors: list) -> None:
        self._behaviors = list(behaviors)
        self.calls: list[dict] = []

    def post(self, url, **kwargs):
        self.calls.append({"url": url, "json": kwargs.get("json")})
        nxt = self._behaviors.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt


def test_sanitize_upstream_error_redacts_secrets_and_parses_json_and_html() -> None:
    json_raw = json.dumps({
        "error": {
            "message": "Invalid key sk-1234567890abcdef and Bearer secret_token_999 for https://u:pw@relay.test?key=abc",
            "type": "upstream_error",
        },
    })
    cleaned = sanitize_upstream_error(json_raw)
    assert "sk-1234567890abcdef" not in cleaned
    assert "secret_token_999" not in cleaned
    assert "u:pw" not in cleaned
    assert "key=abc" not in cleaned
    assert "[redacted]" in cleaned
    assert "upstream_error" in cleaned

    html_raw = "<!DOCTYPE html><html><head><title>524: A timeout occurred</title></head><body>Cloudflare</body></html>"
    assert sanitize_upstream_error(html_raw) == "524: A timeout occurred"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("behavior", "expected_status", "expected_timeout"),
    [
        (asyncio.TimeoutError(), frozenset(), 45.0),
        (_ErrorResponse(502, '{"error":{"message":"Bad Gateway from relay node"}}'), frozenset({502}), None),
        (_ErrorResponse(429, '{"error":{"message":"Rate limit exceeded"}}'), frozenset({429}), None),
    ],
    ids=["timeout", "http-502", "http-429"],
)
async def test_call_tools_skips_json_fallback_on_timeout_and_upstream_errors(
    monkeypatch, behavior, expected_status, expected_timeout,
) -> None:
    session = _RecordingSession([behavior, _JsonContentResponse('{"tool_calls":[]}')])
    provider = ProviderConfig("check-relay", "https://relay.example.com/v1", "sk-secret", "gemini-3.8-flash")
    client = LLMClient([provider], provider.provider_name, request_timeout_seconds=45)

    async def fake_session():
        return session

    monkeypatch.setattr(client, "_get_session", fake_session)

    with pytest.raises(LLMToolCallError) as caught:
        await client.call_tools("sys", "usr", tools=[_DICE_TOOL])

    # Native failure must NOT waste a second full request on json_fallback.
    assert len(session.calls) == 1
    assert caught.value.status_codes == expected_status
    assert caught.value.provider_name == "check-relay"
    assert caught.value.model_name == "gemini-3.8-flash"
    assert caught.value.timeout_seconds == expected_timeout


@pytest.mark.asyncio
async def test_call_tools_still_uses_json_fallback_on_400_tool_incompatibility(monkeypatch) -> None:
    session = _RecordingSession([
        _ErrorResponse(400, '{"error":{"message":"tools parameter is not supported"}}'),
        _JsonContentResponse(json.dumps({"tool_calls": [{"name": "dice_checks", "arguments": {"checks": []}}]})),
    ])
    provider = ProviderConfig("compat", "https://relay.example.com/v1", "sk-secret", "compat-model")
    client = LLMClient([provider], provider.provider_name)

    async def fake_session():
        return session

    monkeypatch.setattr(client, "_get_session", fake_session)
    result = await client.call_tools("sys", "usr", tools=[_DICE_TOOL])
    assert len(session.calls) == 2
    assert result.native_tools is False


@pytest.mark.asyncio
async def test_dedicated_check_timeout_records_room_failure_broadcasts_sse_and_redacts_for_players(
    web_api, monkeypatch,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Relay timeout visibility",
        players=[
            {"character_name": "HostGM", "attributes": {"str": 12}},
            {"character_name": "GuestPlayer", "attributes": {"dex": 12}},
        ],
    )
    game_key = created["game_key"]
    instance = registry.get(api._parse_key(game_key))
    gm_uid, guest_uid = list(instance.players)
    instance.gm_uid = gm_uid

    processor = api._handler._round_processor
    processor.check_model_enabled = True
    processor.check_llm_client = object()

    async def timeout_failure(*_args, **_kwargs):
        raise LLMToolCallError(
            "所有模型工具调用均失败: check (native): TimeoutError",
            frozenset(),
            provider_name="check-relay",
            model_name="gemini-3.8-flash",
            upstream_error="upstream timed out with sk-supersecret123456",
            timeout_seconds=120,
            error_type="TimeoutError",
        )

    monkeypatch.setattr("src.commands.round_checks.plan_round_checks", timeout_failure)

    events: list[str] = []

    class Broadcaster:
        async def __call__(self, _text: str) -> None:
            events.append("delta")

        async def round_failed(self) -> None:
            events.append("round_failed")

    first = await api.submit_action(game_key, gm_uid, "我观察石门")
    assert first["status"] == 200

    # Guest submits the second action and triggers the failing check model call.
    second = await api.submit_action(
        game_key, guest_uid, "我检查锁孔", on_delta=Broadcaster(),
    )
    assert second["status"] == 502
    assert second["payload"]["error_code"] == "ROUND_PROCESSING_FAILED"
    assert second["payload"]["failure_reason"] == "llm_timeout"
    assert second["payload"]["rolled_back"] is True
    assert "未配置" not in second["payload"]["error"]
    assert "round_failed" in events
    # HTTP response to a player must not leak host provider/model/upstream secrets.
    assert "provider" not in second["payload"]["failure"]
    assert "model" not in second["payload"]["failure"]
    assert instance.state == GameState.ACTIVE_ACTION

    # Room projection: GM gets full redacted diagnostics; guest gets safe summary only.
    gm_detail = api.game_detail(game_key, viewer_uid=gm_uid, viewer_is_gm=True)
    guest_detail = api.game_detail(game_key, viewer_uid=guest_uid, viewer_is_gm=False)

    gm_failure = gm_detail["last_round_failure"]
    guest_failure = guest_detail["last_round_failure"]
    assert gm_failure is not None
    assert guest_failure is not None
    assert gm_failure["failure_id"] == guest_failure["failure_id"]
    assert gm_failure["stage"] == "check_planner"
    assert gm_failure["failure_reason"] == "llm_timeout"
    assert gm_failure["timeout_seconds"] == 120
    assert gm_failure["provider"] == "check-relay"
    assert gm_failure["model"] == "gemini-3.8-flash"
    assert "sk-supersecret123456" not in gm_failure["upstream_summary"]
    assert "[redacted]" in gm_failure["upstream_summary"]

    assert "provider" not in guest_failure
    assert "model" not in guest_failure
    assert "upstream_summary" not in guest_failure
    assert guest_failure["timeout_seconds"] == 120

    # Once the next advance succeeds, last_round_failure is automatically cleared.
    async def ok_plan(*_args, **_kwargs):
        return [], {"available": True, "skipped": True}

    monkeypatch.setattr("src.commands.round_checks.plan_round_checks", ok_plan)
    retried = await api.advance_turn(game_key, gm_uid, force=True)
    assert retried["status"] == 200
    assert api.game_detail(game_key, viewer_uid=gm_uid, viewer_is_gm=True)["last_round_failure"] is None


@pytest.mark.asyncio
async def test_narration_upstream_502_records_structured_failure_and_broadcasts(
    web_api, monkeypatch,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Narration relay 502",
        players=[{"character_name": "Hero", "attributes": {"str": 12}}],
    )
    game_key = created["game_key"]
    instance = registry.get(api._parse_key(game_key))
    uid = next(iter(instance.players))
    instance.gm_uid = uid

    processor = api._handler._round_processor

    async def failing_narration(*_args, **_kwargs):
        raise LLMRequestError(
            "所有模型供应商均流式调用失败: HTTP 502",
            status_codes=frozenset({502}),
            provider_name="my-relay",
            model_name="claude-sonnet",
            upstream_error='{"error":{"message":"No available channel for model"}}',
            error_type="ClientResponseError",
        )

    monkeypatch.setattr(processor.llm_client, "call_stream", failing_narration, raising=False)
    monkeypatch.setattr(processor.llm_client, "call", failing_narration)

    events: list[str] = []

    class Broadcaster:
        async def __call__(self, _text: str) -> None:
            pass

        async def round_failed(self) -> None:
            events.append("round_failed")

    res = await api.submit_action(game_key, uid, "我推开大门", on_delta=Broadcaster())
    assert res["status"] == 502
    assert res["payload"]["failure_reason"] == "llm_upstream"
    assert "502" in res["payload"]["error"]
    assert "round_failed" in events

    detail = api.game_detail(game_key, viewer_uid=uid, viewer_is_gm=True)
    failure = detail["last_round_failure"]
    assert failure is not None
    assert failure["stage"] == "narration"
    assert failure["http_status"] == 502
    assert failure["provider"] == "my-relay"
    assert failure["model"] == "claude-sonnet"
    assert "No available channel for model" in failure["upstream_summary"]


def test_project_round_failure_returns_none_for_empty_record() -> None:
    assert project_round_failure(None, viewer_is_gm=True) is None
    assert project_round_failure({}, viewer_is_gm=False) is None


def test_sanitize_upstream_error_handles_basic_jwt_custom_secret_and_truncated_json() -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.signatureToken123456"
    raw = (
        f"Authorization: Basic dXNlcjpwYXNz JWT {jwt} "
        "custom_relay_secret_xyz ?x-goog-api-key=AIzaSyTestKey1234567890"
    )
    cleaned = sanitize_upstream_error(raw, secret_values=("custom_relay_secret_xyz",))
    assert "dXNlcjpwYXNz" not in cleaned
    assert jwt not in cleaned
    assert "custom_relay_secret_xyz" not in cleaned
    assert "AIzaSyTestKey1234567890" not in cleaned

    truncated_json = '{"error":{"message":"Upstream node overloaded, retry later","details":"' + ("x" * 280)
    assert sanitize_upstream_error(truncated_json) == "Upstream node overloaded, retry later"


@pytest.mark.asyncio
async def test_call_tools_http_500_tool_incompatibility_still_falls_back_while_outage_skips(monkeypatch) -> None:
    incompat_session = _RecordingSession([
        _ErrorResponse(500, '{"error":{"message":"backend error: model does not support tools"}}'),
        _JsonContentResponse(json.dumps({"tool_calls": [{"name": "dice_checks", "arguments": {"checks": []}}]})),
    ])
    provider = ProviderConfig("relay", "https://relay.example.com/v1", "custom_secret_key", "test-model")
    client = LLMClient([provider], provider.provider_name)

    async def fake_incompat():
        return incompat_session

    monkeypatch.setattr(client, "_get_session", fake_incompat)
    res = await client.call_tools("sys", "usr", tools=[_DICE_TOOL])
    assert len(incompat_session.calls) == 2
    assert res.native_tools is False

    outage_session = _RecordingSession([
        _ErrorResponse(500, '{"error":{"message":"internal upstream crash custom_secret_key"}}'),
    ])

    async def fake_outage():
        return outage_session

    monkeypatch.setattr(client, "_get_session", fake_outage)
    with pytest.raises(LLMToolCallError) as caught:
        await client.call_tools("sys", "usr", tools=[_DICE_TOOL])
    assert len(outage_session.calls) == 1
    assert "custom_secret_key" not in caught.value.upstream_error
    assert caught.value.http_status == 500


@pytest.mark.asyncio
async def test_call_tools_fallback_provider_error_does_not_leak_primary_timeout(monkeypatch) -> None:
    session = _RecordingSession([
        asyncio.TimeoutError(),
        _ErrorResponse(502, '{"error":{"message":"fallback relay 502"}}'),
    ])
    primary = ProviderConfig("primary", "https://p1.example.com/v1", "k1", "m1")
    backup = ProviderConfig("backup", "https://p2.example.com/v1", "k2", "m2", fallback=True)
    client = LLMClient([primary, backup], "primary", request_timeout_seconds=60)

    async def fake_session():
        return session

    monkeypatch.setattr(client, "_get_session", fake_session)
    with pytest.raises(LLMToolCallError) as caught:
        await client.call_tools("sys", "usr", tools=[_DICE_TOOL])
    assert caught.value.provider_name == "backup"
    assert caught.value.http_status == 502
    assert caught.value.timeout_seconds is None


def test_format_failure_message_never_renders_empty_http_parentheses() -> None:
    zh = format_failure_message("zh-CN", stage="narration", failure_reason="llm_upstream", rolled_back=True, http_status=None)
    en = format_failure_message("en", stage="check_planner", failure_reason="llm_upstream", rolled_back=True, http_status=None)
    assert "(HTTP )" not in zh and "（HTTP ）" not in zh
    assert "(HTTP )" not in en
    rb = format_failure_message("zh-CN", stage="check_planner", failure_reason="llm_timeout", rolled_back=False)
    assert "恢复失败" in rb


@pytest.mark.asyncio
async def test_reset_and_end_clear_last_round_failure(web_api) -> None:
    from src.commands.round_failure import build_round_failure_record, record_round_failure

    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world", "Lifecycle failure cleanup",
        players=[{"character_name": "Hero", "attributes": {"str": 12}}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    rec = build_round_failure_record(
        instance, stage="narration", error_code="ROUND_PROCESSING_FAILED", message="boom",
    )
    record_round_failure(instance, rec)
    assert get_round_failure(instance) is not None

    await instance.end()
    assert get_round_failure(instance) is None

    record_round_failure(instance, rec)
    await instance.reset()
    assert get_round_failure(instance) is None
