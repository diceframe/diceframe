"""Comprehensive tests for DF Agent V2 upgrades:
- Native multi-turn messages & Anthropic prompt-cache breakpoints
- Streaming tool/text SSE delivery without duplicate final deltas
- Compaction-omitted re-read exemption & actionable repeat hints
- Concurrent read-only tool execution
- creator_project_patch_file search-and-replace + automatic local validation
- Built-in update_task_plan checklist persistence
- Lightweight fold_llm_client routing
- Batched deferred mutation approval
- Mid-run steering injection
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from src.creator.projects import CreatorProjectStore
from src.llm.client import LLMClient, LLMToolResponse, ProviderConfig, _anthropic_uncached_body
from src.llm.tool_messages import to_anthropic_messages, to_openai_messages, to_responses_input
from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime, AgentTool
from src.webui.services.assistant_agent_application import application_tools
from src.webui.services.assistant_agent_framework import DiceFrameModel, FOLD_PROMPT, _bound_plan
from src.webui.services.assistant_creator_reads import CreatorReadProgress, preserve_source_observations
from tests.test_assistant_agent_application import deps as app_deps, tool as app_tool


def test_native_message_converters_and_anthropic_cache_breakpoint() -> None:
    normalized = [
        {"role": "user", "content": "A" * 1200},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "c1", "name": "read_a", "arguments": {"path": "a.json"}},
                {"id": "c2", "name": "read_b", "arguments": {"path": "b.json"}},
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "name": "read_a", "content": '{"ok": true}'},
        {"role": "tool", "tool_call_id": "c2", "name": "read_b", "content": '{"ok": true}'},
    ]
    openai_msgs = to_openai_messages("SYS", normalized)
    assert openai_msgs[0] == {"role": "system", "content": "SYS"}
    assert openai_msgs[2]["role"] == "assistant" and len(openai_msgs[2]["tool_calls"]) == 2
    assert [m["role"] for m in openai_msgs[3:]] == ["tool", "tool"]

    anth_msgs = to_anthropic_messages(normalized, cache_min_chars=500)
    # Consecutive tool results are merged into one user turn with a cache breakpoint
    assert [m["role"] for m in anth_msgs] == ["user", "assistant", "user"]
    assert len(anth_msgs[2]["content"]) == 2
    assert anth_msgs[2]["content"][-1]["cache_control"] == {"type": "ephemeral"}

    # Fallback uncached cleaner strips message-level cache_control cleanly
    cleaned = _anthropic_uncached_body({"messages": anth_msgs})
    assert cleaned is not None
    assert "cache_control" not in cleaned["messages"][2]["content"][-1]

    resp_input = to_responses_input(normalized)
    assert [item.get("type") or item.get("role") for item in resp_input] == [
        "user", "function_call", "function_call", "function_call_output", "function_call_output",
    ]


@pytest.mark.asyncio
async def test_streaming_openai_text_deltas_strip_think_and_do_not_duplicate(tmp_path) -> None:
    async def sse_provider(request):
        body = await request.json()
        assert body.get("stream") is True
        assert body.get("parallel_tool_calls") is True
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        chunks = [
            "<think>internal plan</think>",
            "Hello ",
            "world!",
        ]
        for text in chunks:
            frame = {"choices": [{"delta": {"content": text}, "finish_reason": None}]}
            await resp.write(f"data: {json.dumps(frame)}\n\n".encode())
        end_frame = {
            "choices": [{"delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
        }
        await resp.write(f"data: {json.dumps(end_frame)}\n\ndata: [DONE]\n\n".encode())
        return resp

    app = web.Application()
    app.router.add_post("/{path:.*}", sse_provider)
    server = TestServer(app)
    await server.start_server()
    client = LLMClient([ProviderConfig("test", str(server.make_url("/")), "k", "m")], "test")
    agent = AgentRuntime(AgentDependencies(lambda: client, lambda _: None, (), tmp_path / "agent"))
    events: list[tuple[str, dict]] = []

    async def emit(ev, payload):
        events.append((ev, deepcopy(payload)))

    try:
        await agent.run("owner", [{"role": "user", "content": "Say hi"}], "en", {}, "", emit)
    finally:
        await client.close()
        await server.close()

    deltas = [p["delta"] for ev, p in events if ev == "delta"]
    assert "".join(deltas) == "Hello world!"
    assert "internal plan" not in "".join(deltas)


def test_creator_read_progress_exempts_compaction_omitted_ranges_and_gives_anchors() -> None:
    progress = CreatorReadProgress()
    read_res = {
        "ok": True,
        "project_id": "project-1",
        "revision": 3,
        "path": "content/npcs/a.json",
        "file_hash": "sha256:deadbeef",
        "offset": 0,
        "end_offset": 100,
        "total_chars": 100,
        "content": "x" * 100,
    }
    assert progress.record("creator_project_read_file", read_res) == 0
    # Repeat while still in context -> increments repeated count
    assert progress.record("creator_project_read_file", read_res) == 1
    assert progress.record("creator_project_read_file", read_res) == 2
    hint = CreatorReadProgress.repeat_hint_for("creator_project_read_file", read_res, 2)
    assert "project_id=project-1" in hint
    assert "expected_revision=3" in hint
    assert "file_hash=sha256:deadbeef" in hint

    # Once compaction strips that range, re-fetching it resets repeated count instead of stalling
    omitted: set[tuple] = set()
    msg = {
        "kind": "request",
        "parts": [{"part_kind": "tool-return", "tool_name": "creator_project_read_file", "content": dict(read_res)}],
    }
    preserve_source_observations(msg, set(), omit_source=True, omitted_collector=omitted)
    progress.mark_omitted(omitted)
    assert progress.record("creator_project_read_file", read_res) == 0


@pytest.mark.asyncio
async def test_read_only_tools_execute_concurrently(tmp_path) -> None:
    in_flight = 0
    max_in_flight = 0

    async def slow_read(args, owner):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.05)
        in_flight -= 1
        return {"ok": True, "item": args["id"]}

    class ParallelProvider:
        def __init__(self):
            self.step = 0

        async def call_tools(self, system, user, **kwargs):
            self.step += 1
            if self.step == 1:
                return LLMToolResponse([
                    {"name": "read_item", "arguments": {"id": "a"}},
                    {"name": "read_item", "arguments": {"id": "b"}},
                ], 10, "test")
            return LLMToolResponse([], 10, "test", content="Done")

    read_tool = AgentTool(
        "read_item", "Read item",
        {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False},
        slow_read,
    )
    agent = AgentRuntime(AgentDependencies(lambda: ParallelProvider(), lambda _: None, (read_tool,), tmp_path / "agent"))
    async def emit(_ev, _p):
        pass
    await agent.run("owner", [{"role": "user", "content": "Read both"}], "en", {}, "", emit)
    assert max_in_flight == 2


@pytest.mark.asyncio
async def test_creator_project_patch_file_and_auto_validation(tmp_path) -> None:
    store = CreatorProjectStore(tmp_path / "projects.json")
    pid = store.create("alice", "Harbor Mystery")["project"]["id"]
    store.update("alice", pid, expected_revision=0, files={
        "plugin.json": json.dumps({"schema_version": 1, "id": "harbor", "name": "Harbor", "version": "1.0.0", "plugin_type": "content-pack"}),
        "content/npcs/ferryman.json": json.dumps({"id": "ferryman", "name": "Old Ferryman", "role": "guide"}, ensure_ascii=False),
    })
    dependencies = app_deps(creator_projects=store)
    read_res = await app_tool(dependencies, "creator_project_read_file").handler(
        {"project_id": pid, "expected_revision": 1, "path": "content/npcs/ferryman.json"}, "alice",
    )
    patch_res = await app_tool(dependencies, "creator_project_patch_file").handler({
        "project_id": pid,
        "expected_revision": 1,
        "path": "content/npcs/ferryman.json",
        "file_hash": read_res["file_hash"],
        "replacements": [{"old_text": "Old Ferryman", "new_text": "Silent Ferryman"}],
    }, "alice")
    assert patch_res["ok"] is True
    assert "auto_validation" in patch_res
    assert "Silent Ferryman" in store.read("alice", pid)["project"]["files"]["content/npcs/ferryman.json"]

    # Ambiguous or missing old_text must fail cleanly
    with pytest.raises(ValueError, match="not found"):
        await app_tool(dependencies, "creator_project_patch_file").handler({
            "project_id": pid,
            "expected_revision": patch_res["project"]["revision"],
            "path": "content/npcs/ferryman.json",
            "file_hash": patch_res["file_hash"],
            "replacements": [{"old_text": "NONEXISTENT", "new_text": "X"}],
        }, "alice")


@pytest.mark.asyncio
async def test_update_task_plan_persists_and_emits_plan_event(tmp_path) -> None:
    class PlanProvider:
        def __init__(self):
            self.step = 0

        async def call_tools(self, system, user, **kwargs):
            self.step += 1
            if self.step == 1:
                return LLMToolResponse([{
                    "name": "update_task_plan",
                    "arguments": {
                        "goal": "Draft harbor NPCs",
                        "steps": [
                            {"title": "Create ferryman", "status": "done"},
                            {"title": "Create bellkeeper", "status": "in_progress"},
                        ],
                    },
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="Plan updated.")

    agent = AgentRuntime(AgentDependencies(lambda: PlanProvider(), lambda _: None, (), tmp_path / "agent"))
    events: list[tuple[str, dict]] = []
    async def emit(ev, p):
        events.append((ev, deepcopy(p)))
    await agent.run("owner", [{"role": "user", "content": "Plan work"}], "en", {}, "", emit)
    sid = next(p["session_id"] for ev, p in events if ev == "session")
    assert any(ev == "plan" and p["plan"]["goal"] == "Draft harbor NPCs" for ev, p in events)
    snap = agent.snapshot("owner", sid)
    assert snap["task_plan"]["goal"] == "Draft harbor NPCs"
    assert len(snap["task_plan"]["steps"]) == 2


@pytest.mark.asyncio
async def test_batch_deferred_approval_and_confirm_executes_all_items(tmp_path) -> None:
    written: list[str] = []

    async def write_item(args, owner):
        written.append(args["name"])
        return {"ok": True, "created": args["name"]}

    class BatchProvider:
        async def call_tools(self, system, user, **kwargs):
            return LLMToolResponse([
                {"name": "create_npc", "arguments": {"name": "Alice"}},
                {"name": "create_npc", "arguments": {"name": "Bob"}},
            ], 10, "test")

    npc_tool = AgentTool(
        "create_npc", "Create NPC",
        {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False},
        write_item, mutation=True,
    )
    agent = AgentRuntime(AgentDependencies(lambda: BatchProvider(), lambda _: None, (npc_tool,), tmp_path / "agent"))
    events: list[tuple[str, dict]] = []
    async def emit(ev, p):
        events.append((ev, deepcopy(p)))
    await agent.run("owner", [{"role": "user", "content": "Create Alice and Bob"}], "en", {}, "", emit)
    assert written == []
    sid = next(p["session_id"] for ev, p in events if ev == "session")
    approval = next(p for ev, p in events if ev == "approval")
    assert approval["tool"] == "__batch__"
    assert len(approval["batch_items"]) == 2
    res = await agent.confirm("owner", sid, approval["approval_id"], approval["plan_digest"], True)
    assert res["ok"] is True
    assert written == ["Alice", "Bob"]
    assert res["result"]["success_count"] == 2


@pytest.mark.asyncio
async def test_mid_run_steering_injects_into_next_turn(tmp_path) -> None:
    started_first = asyncio.Event()
    allow_continue = asyncio.Event()
    seen_payloads: list[str] = []

    async def slow_read(args, owner):
        started_first.set()
        await allow_continue.wait()
        return {"ok": True}

    class SteerProvider:
        def __init__(self):
            self.step = 0

        async def call_tools(self, system, user, **kwargs):
            seen_payloads.append(user)
            self.step += 1
            if self.step == 1:
                return LLMToolResponse([{"name": "probe", "arguments": {}}], 10, "test")
            return LLMToolResponse([], 10, "test", content="Adjusted per follow-up.")

    probe = AgentTool("probe", "Probe", {"type": "object", "properties": {}, "additionalProperties": False}, slow_read)
    agent = AgentRuntime(AgentDependencies(lambda: SteerProvider(), lambda _: None, (probe,), tmp_path / "agent"))
    events: list[tuple[str, dict]] = []
    sid_holder: list[str] = []

    async def emit(ev, p):
        events.append((ev, deepcopy(p)))
        if ev == "session":
            sid_holder.append(p["session_id"])

    run_task = asyncio.create_task(agent.run("owner", [{"role": "user", "content": "Start"}], "en", {}, "", emit))
    await started_first.wait()
    steer_res = agent.steer("owner", sid_holder[0], "Make the tone darker")
    assert steer_res["queued"] is True
    allow_continue.set()
    await run_task

    assert any(ev == "steering_applied" and "Make the tone darker" in p["messages"] for ev, p in events)
    assert "Make the tone darker" in seen_payloads[-1]


@pytest.mark.asyncio
async def test_fold_client_routes_history_folding_to_lightweight_model() -> None:
    from pydantic_ai.messages import ModelMessagesTypeAdapter
    from types import SimpleNamespace

    main_calls: list[str] = []
    fold_calls: list[str] = []

    class MainClient:
        async def call_tools(self, system, user, **kwargs):
            main_calls.append(system)
            return LLMToolResponse([], 50, "main", content="ok")

    class FoldClient:
        async def call_tools(self, system, user, **kwargs):
            fold_calls.append(system)
            return LLMToolResponse([], 20, "light", content="Brief summary")

    async def emit(_ev, _p):
        pass

    model = DiceFrameModel(MainClient(), emit, "en", 4096, 24, 256_000, fold_client=FoldClient())
    history = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "Goal"}]}]
    for i in range(25):
        history.append({"kind": "request", "parts": [{"part_kind": "user-prompt", "content": f"U{i} " + "a" * 300}]})
        history.append({"kind": "response", "parts": [{"part_kind": "text", "content": f"A{i} " + "b" * 2800}]})
    _, dropped = _bound_plan(history)
    assert dropped
    msgs = ModelMessagesTypeAdapter.validate_python(history)
    await model.request(msgs, None, SimpleNamespace(output_tools=[], function_tools=[], instruction_parts=[]))
    assert fold_calls == [FOLD_PROMPT]
    assert FOLD_PROMPT not in main_calls
    assert model.folded_history == "Brief summary"
