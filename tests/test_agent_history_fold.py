"""历史折叠：被淘汰的对话以模型摘要的形式继续随 payload 带下去。

契约：
- 只有「确实整条丢弃了含对话的历史」才折叠——不按体积猜、不为纯工具往返付费；
- 折叠费用计入任务预算，且受节流与剩余预算约束；
- 折叠失败只降级，不能影响本轮任务；
- 摘要不得取代结构化锚点（path / revision / file_hash 等由定位器保留）。
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelMessagesTypeAdapter

from src.llm.client import LLMToolResponse
from src.webui.services.assistant_agent_framework import (
    FOLD_MIN_INTERVAL,
    FOLD_OUTPUT_CHARS,
    FOLD_PROMPT,
    HISTORY_TOTAL_CHARS,
    DiceFrameModel,
    _bound_plan,
    _fold_source,
)


def _conversation(count: int, chars: int = 3000) -> list[dict]:
    """首条任务消息 + 若干轮对话，每轮都足够大以触发丢弃。"""
    history = [{"kind": "request", "parts": [
        {"part_kind": "user-prompt", "content": "任务目标"}]}]
    for index in range(count):
        history.append({"kind": "request", "parts": [
            {"part_kind": "user-prompt", "content": f"USER{index} " + "问" * 200}]})
        history.append({"kind": "response", "parts": [
            {"part_kind": "text", "content": f"ANSWER{index} " + "答" * chars}]})
    return history


class FakeClient:
    """记录请求；可配置为返回摘要、空正文或抛错。"""

    def __init__(self, behaviour="summary"):
        self.behaviour = behaviour
        self.calls: list[dict] = []

    async def call_tools(self, system_prompt, user_message, *, tools=None, max_tokens=0,
                         force_tool_choice=True, **kwargs):
        """按系统提示词区分折叠请求与规划请求（两者都可能不带工具）。"""
        self.calls.append({"system": system_prompt, "user": user_message,
                           "tools": tools, "max_tokens": max_tokens})
        folding = system_prompt == FOLD_PROMPT
        if not folding:
            return LLMToolResponse([], 100, "test", content="好",
                                   usage={"total_tokens": 100, "attempted_requests": 1,
                                          "unknown_usage_requests": 0, "usage_complete": True})
        if self.behaviour == "raise":
            raise RuntimeError("summary provider down")
        if self.behaviour == "empty":
            return LLMToolResponse([], 40, "test", content="",
                                   usage={"total_tokens": 40, "attempted_requests": 1,
                                          "unknown_usage_requests": 0, "usage_complete": True})
        return LLMToolResponse([], 70, "test", content="SUMMARY-OK " + "摘要" * 900,
                               usage={"total_tokens": 70, "attempted_requests": 1,
                                      "unknown_usage_requests": 0, "usage_complete": True})


def _model(client, *, task_max_tokens=256_000, max_tokens=8192):
    async def emit(event, payload):
        pass
    return DiceFrameModel(client, emit, "zh-CN", max_tokens, 24, task_max_tokens)


PARAMS = SimpleNamespace(output_tools=[], function_tools=[], instruction_parts=[])


async def _request(model, history: list[dict]) -> dict:
    messages = ModelMessagesTypeAdapter.validate_python(history)
    await model.request(messages, None, PARAMS)
    return json.loads(model.client.calls[-1]["user"])


@pytest.mark.asyncio
async def test_fold_runs_when_conversation_is_dropped_and_rides_in_payload():
    """丢弃真的发生时才折叠，且摘要随下一次 payload 带下去。"""
    client = FakeClient()
    model = _model(client)
    history = _conversation(30)
    bounded, dropped = _bound_plan(history)
    assert dropped, "该历史必须触发丢弃"

    payload = await _request(model, history)
    assert model.folded_history.startswith("SUMMARY-OK")
    assert "folded_history" in payload
    # 折叠请求带的是摘要提示词，且不携带工具 schema。
    assert client.calls[0]["tools"] == []
    assert client.calls[0]["system"] == FOLD_PROMPT
    assert client.calls[0]["max_tokens"] <= 2048


@pytest.mark.asyncio
async def test_fold_charges_its_own_usage_to_the_task_budget():
    client = FakeClient()
    model = _model(client)
    await _request(model, _conversation(30))
    # 规划请求 100 + 折叠 70：折叠不是免费动作。
    assert model.task_used == 170


@pytest.mark.asyncio
async def test_no_fold_when_nothing_is_dropped():
    client = FakeClient()
    model = _model(client)
    await _request(model, _conversation(2))
    assert model.folded_history == ""
    assert len(client.calls) == 1, "无丢弃时不得产生额外请求"


@pytest.mark.asyncio
async def test_pure_tool_transcript_is_not_folded():
    """只有工具往返、没有一句对话时，不值得为摘要付一次请求。"""
    history = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "任务"}]}]
    for index in range(40):
        history.append({"kind": "response", "parts": [
            {"part_kind": "tool-call", "tool_name": "read_catalog",
             "args": {"kind": "worlds"}}]})
        history.append({"kind": "request", "parts": [
            {"part_kind": "tool-return", "tool_name": "read_catalog",
             "content": {"ok": True, "rows": [{"name": f"r{i}", "body": "汉" * 800}
                                              for i in range(6)]}}]})
    _, dropped = _bound_plan(history)
    assert dropped
    assert _fold_source([history[i] for i in dropped], "") == ""

    client = FakeClient()
    model = _model(client)
    await _request(model, history)
    assert model.folded_history == ""
    assert len(client.calls) == 1


@pytest.mark.asyncio
async def test_fold_failure_degrades_without_breaking_the_run():
    client = FakeClient("raise")
    model = _model(client)
    payload = await _request(model, _conversation(30))
    assert model.folded_history == ""
    assert "folded_history" not in payload
    assert payload["agent_history"], "降级后仍然是一次完整可用的请求"


@pytest.mark.asyncio
async def test_empty_summary_keeps_previous_brief_and_is_throttled():
    client = FakeClient("empty")
    model = _model(client)
    await _request(model, _conversation(30))
    assert model.folded_history == ""
    assert model._requests_since_fold == 0
    # 节流生效：紧接着的请求不再为摘要付费。
    await _request(model, _conversation(30))
    assert len(client.calls) == 3, client.calls


@pytest.mark.asyncio
async def test_fold_is_skipped_when_task_budget_is_mostly_spent():
    client = FakeClient()
    model = _model(client, task_max_tokens=1000)
    model.task_used = 900
    await _request(model, _conversation(30))
    assert model.folded_history == ""
    assert len(client.calls) == 1


@pytest.mark.asyncio
async def test_summary_is_truncated_to_its_own_cap():
    client = FakeClient()
    model = _model(client)
    await _request(model, _conversation(30))
    assert len(model.folded_history) == FOLD_OUTPUT_CHARS
    assert model.folded_history.startswith("SUMMARY-OK")


def test_fold_source_never_carries_file_bodies():
    """工程正文可重读：进摘要只保留路径与范围，不把源码喂给摘要模型。"""
    message = {"kind": "request", "parts": [
        {"part_kind": "user-prompt", "content": "读这一章"},
        {"part_kind": "tool-return", "tool_name": "creator_project_read_file", "content": {
            "ok": True, "path": "manuscript/ch01.md", "revision": 12,
            "file_hash": "abc123", "offset": 0, "end_offset": 2500,
            "total_chars": 9000, "content": "正文" * 1250}}]}
    source = _fold_source([message], "")
    assert "manuscript/ch01.md" in source
    assert '"revision": 12' in source
    assert "abc123" in source
    assert "正文正文" not in source


def test_interleaved_turns_survive_as_a_chronological_brief():
    """折叠输入保持时间顺序，且带上一次摘要以增量累积。"""
    first = {"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "第一步：列章节"}]}
    second = {"kind": "response", "parts": [{"part_kind": "text", "content": "已列出 12 章"}]}
    source = _fold_source([first, second], "上一次：确认了工程 revision 12")
    assert source.index("上一次") < source.index("New transcript")
    assert source.index("第一步") < source.index("已列出")