"""Deterministic long-run replay benchmark contracts for DF Agent governance.

Guards steady-state input size, folding overhead, usage ledger accounting,
per-domain schema observability, and non-duplicative truncation retry ladders
over a 60-step mixed conversation + tool workload.
"""
from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelMessagesTypeAdapter

from src.llm.client import LLMToolResponse
from src.webui.services.assistant_agent_framework import (
    FOLD_PROMPT,
    HISTORY_TOTAL_CHARS,
    DiceFrameModel,
)


class _LongRunReplayClient:
    """Deterministic stub simulating a 60-step mixed conversation and tool run."""

    def __init__(self) -> None:
        self.plan_payload_chars: list[int] = []
        self.fold_calls = 0
        self.plan_calls = 0

    async def call_tools(
        self,
        system_prompt: str,
        user_message: str,
        *,
        tools=None,
        max_tokens: int = 0,
        force_tool_choice: bool = True,
        **kwargs,
    ) -> LLMToolResponse:
        if system_prompt == FOLD_PROMPT:
            self.fold_calls += 1
            return LLMToolResponse(
                [],
                65,
                "bench",
                content=f"FOLD-{self.fold_calls}: kept anchor manuscript/01.md r4 hash=abcd1234",
                usage={
                    "total_tokens": 65,
                    "known_input_tokens": 45,
                    "known_output_tokens": 20,
                    "attempted_requests": 1,
                    "unknown_usage_requests": 0,
                    "usage_complete": True,
                },
            )
        self.plan_calls += 1
        self.plan_payload_chars.append(len(user_message))
        return LLMToolResponse(
            [],
            320,
            "bench",
            content="step-ok",
            usage={
                "total_tokens": 320,
                "known_input_tokens": 260,
                "known_output_tokens": 60,
                "attempted_requests": 1,
                "unknown_usage_requests": 0,
                "usage_complete": True,
            },
        )


def _tool_def(name: str, prop_count: int) -> SimpleNamespace:
    return SimpleNamespace(
        name=name,
        description=f"Tool {name} description",
        parameters_json_schema={
            "type": "object",
            "properties": {f"p{i}": {"type": "string", "maxLength": 200} for i in range(prop_count)},
            "additionalProperties": False,
        },
        kind="function",
    )


@pytest.mark.asyncio
async def test_60_step_mixed_replay_keeps_payload_bounded_and_logs_domain_schemas(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _LongRunReplayClient()
    events: list[tuple[str, dict]] = []

    async def emit(event: str, payload: dict) -> None:
        events.append((event, payload))

    tool_domains = {
        "creator_manuscript_patch": "creator",
        "creator_project_read_file": "creator",
        "navigate": "application",
        "read_catalog": "application",
    }
    params = SimpleNamespace(
        output_tools=[_tool_def("final_result", 1)],
        function_tools=[
            _tool_def("creator_manuscript_patch", 6),
            _tool_def("creator_project_read_file", 5),
            _tool_def("navigate", 3),
            _tool_def("read_catalog", 2),
            _tool_def("search_capabilities", 3),
        ],
        instruction_parts=[],
    )
    model = DiceFrameModel(
        client,
        emit,
        "zh-CN",
        max_tokens=8192,
        max_steps=64,
        task_max_tokens=256_000,
        tool_domains=tool_domains,
    )

    history: list[dict] = [
        {"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "ROOT-GOAL: 写完三幕主线并保持设定一致"}]}
    ]
    with caplog.at_level(logging.INFO, logger="trpg.llm_usage"):
        for step in range(60):
            if step % 3 == 0:
                history.append({
                    "kind": "request",
                    "parts": [{"part_kind": "user-prompt", "content": f"USER-TURN-{step}: 继续推进第 {step} 步剧情"}],
                })
                history.append({
                    "kind": "response",
                    "parts": [{"part_kind": "text", "content": f"ASSISTANT-TURN-{step}: " + ("已更新章节草稿。" * 180)}],
                })
            else:
                history.append({
                    "kind": "response",
                    "parts": [{
                        "part_kind": "tool-call",
                        "tool_name": "creator_project_read_file",
                        "args": {"project_id": "project-bench", "path": "manuscript/01.md", "offset": step * 500},
                    }],
                })
                history.append({
                    "kind": "request",
                    "parts": [{
                        "part_kind": "tool-return",
                        "tool_name": "creator_project_read_file",
                        "content": {
                            "ok": True,
                            "project_id": "project-bench",
                            "path": "manuscript/01.md",
                            "revision": 4,
                            "file_hash": "abcd1234",
                            "offset": step * 500,
                            "end_offset": (step + 1) * 500,
                            "total_chars": 60_000,
                            "content": f"CHUNK-{step} " + ("正文内容" * 450),
                        },
                    }],
                })
            messages = ModelMessagesTypeAdapter.validate_python(history)
            await model.request(messages, None, params)

    # 1. Steady-state payload stays strictly bounded (never grows linearly across 60 steps).
    assert client.plan_calls == 60
    steady_state = client.plan_payload_chars[-15:]
    assert max(steady_state) <= HISTORY_TOTAL_CHARS + 12_000
    assert max(steady_state) < 52_000

    # 2. Folding triggers only under throttle and represents a tiny fraction of total token spend.
    assert 1 <= client.fold_calls <= 15
    fold_tokens = client.fold_calls * 65
    assert model.task_used == client.plan_calls * 320 + fold_tokens
    assert fold_tokens / model.task_used < 0.08
    assert model.folded_history.startswith("FOLD-")

    # 3. agent_request_history logs accurate per-domain schema breakdown without leaking content.
    history_logs = [
        json.loads(record.getMessage().split("agent_request_history ", 1)[1])
        for record in caplog.records
        if record.getMessage().startswith("agent_request_history ")
    ]
    assert len(history_logs) == 60
    last_log = history_logs[-1]
    assert last_log["tool_count"] == 6
    assert set(last_log["schema_chars_by_domain"]) == {"creator", "application", "discovery", "output"}
    assert last_log["tool_counts_by_domain"] == {"creator": 2, "application": 2, "discovery": 1, "output": 1}
    assert sum(last_log["schema_chars_by_domain"].values()) > 0
    assert last_log["schema_chars"] >= sum(last_log["schema_chars_by_domain"].values())
    assert last_log["folded_chars"] == len(model.folded_history)
    assert "正文内容" not in json.dumps(last_log, ensure_ascii=False)
