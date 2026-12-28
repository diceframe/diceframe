"""Agent 2.0 Work Order 02 regressions: single-claim approval resume, disconnect safety, and budget continuity."""
from __future__ import annotations

import asyncio
import json
import pytest

from src.llm.client import LLMToolResponse
from tests.test_agent_server_memory import runtime_with
from tests.test_creator_agent_reads import project


@pytest.mark.asyncio
async def test_step02_disconnect_during_approval_emit_preserves_approval_required(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            return LLMToolResponse([{
                "name": "creator_project_update",
                "arguments": {
                    "project_id": pid,
                    "expected_revision": 1,
                    "files": {"plugin.json": '{"name":"Fog"}'},
                },
            }], 10, "test")

    events = []

    async def emit(kind, data):
        events.append((kind, data))
        if kind == "approval":
            raise ConnectionResetError("simulate lost event stream")

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        with pytest.raises(ConnectionResetError):
            await rt.run(
                "alice",
                [{"role": "user", "content": "Change name to Fog."}],
                "en",
                {"route": "creator", "project_id": pid},
                "",
                emit,
            )
        sid = next(d["session_id"] for k, d in events if k == "session")
    finally:
        await rt.close()

    restored = runtime_with(tmp_path, Provider(), store)
    try:
        snap = restored.snapshot("alice", sid)
        assert snap["pending"] is not None
        assert snap["status"] == "approval_required"
        assert snap["task"]["status"] == "approval_required"
    finally:
        await restored.close()


@pytest.mark.asyncio
async def test_step02_duplicate_concurrent_confirm_writes_and_continues_once(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    calls: list[str] = []

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            calls.append("agent" if tools else "summary")
            if len(calls) == 1:
                return LLMToolResponse([{
                    "name": "creator_project_update",
                    "arguments": {
                        "project_id": pid,
                        "expected_revision": 1,
                        "files": {"plugin.json": '{"name":"Fog"}'},
                    },
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="Updated name to Fog.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Change name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan = next(d for k, d in events if k == "approval")

        async def do_confirm():
            return await rt.confirm("alice", sid, plan["approval_id"], plan["plan_digest"], True, emit=emit)

        r1, r2 = await asyncio.gather(do_confirm(), do_confirm())
        assert r1["ok"] is True and r2["ok"] is True
        snap = rt.snapshot("alice", sid)
        assert len(snap["receipts"]) == 1
        assert store.read("alice", pid)["project"]["revision"] == 2
        assert len(calls) == 2
        assert calls == ["agent", "agent"]
        assert snap["task"]["status"] == "completed"
        assert snap["task"]["provider_requests"] == 2
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step02_modify_approve_explicit_validate_and_report_after_restart(tmp_path):
    """Full black-box probe loop across a fresh AgentRuntime restart, without monkeypatching pydantic-ai."""
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    requests: list[str] = []
    seen_messages: list[list[dict] | None] = []

    class Provider:
        async def call_tools(self, system, user, *, tools, messages=None, **kwargs):
            requests.append("agent" if tools else "summary")
            seen_messages.append(messages)
            if requests.count("agent") == 1:
                return LLMToolResponse([{
                    "name": "creator_project_update",
                    "arguments": {
                        "project_id": pid,
                        "expected_revision": 1,
                        "files": {"plugin.json": '{"name":"Fog"}'},
                    },
                }], 15, "test")
            if requests.count("agent") == 2:
                assert messages is not None
                assert any(m.get("role") == "tool" and "plugin.json" in str(m.get("content", "")) for m in messages)
                return LLMToolResponse([{
                    "name": "creator_project_validate",
                    "arguments": {"project_id": pid},
                }], 15, "test")
            assert messages is not None
            assert any(m.get("role") == "tool" and m.get("name") == "creator_project_validate" for m in messages)
            return LLMToolResponse([], 15, "test", content="Saved name Fog; creator_project_validate reported missing required manifest fields.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    provider = Provider()
    rt1 = runtime_with(tmp_path, provider, store)
    try:
        await rt1.run(
            "alice",
            [{"role": "user", "content": "Change name to Fog, then explicitly run creator_project_validate and report errors."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan = next(d for k, d in events if k == "approval")
        assert rt1.snapshot("alice", sid)["task"]["status"] == "approval_required"
    finally:
        await rt1.close()

    # Restart runtime from disk and confirm on the brand new instance.
    rt2 = runtime_with(tmp_path, provider, store)
    try:
        res = await rt2.confirm("alice", sid, plan["approval_id"], plan["plan_digest"], True, emit=emit)
        assert res["ok"] is True
        snap = rt2.snapshot("alice", sid)
        assert requests == ["agent", "agent", "agent"]
        assert store.read("alice", pid)["project"]["revision"] == 2
        assert len(snap["receipts"]) == 1
        assert snap["task"]["status"] == "completed"
        assert snap["task"]["provider_requests"] == 3
        assert snap["task"]["used_tokens"] == 45
        assert any(k == "tool_result" and d.get("tool") == "creator_project_validate" for k, d in events)
        assert snap["task"]["completion_evidence"]["validation_ok"] is False
        assert snap["task"]["completion_evidence"]["verified"] is True
    finally:
        await rt2.close()


@pytest.mark.asyncio
async def test_step02_approve_first_edit_surfaces_second_approval_without_expanding_grant(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    step = {"n": 0}

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            step["n"] += 1
            if step["n"] == 1:
                return LLMToolResponse([{
                    "name": "creator_project_update",
                    "arguments": {
                        "project_id": pid,
                        "expected_revision": 1,
                        "files": {"plugin.json": '{"name":"Fog"}'},
                    },
                }], 10, "test")
            if step["n"] == 2:
                return LLMToolResponse([{
                    "name": "creator_project_update",
                    "arguments": {
                        "project_id": pid,
                        "expected_revision": 2,
                        "files": {"plugin.json": '{"name":"Fog","id":"fog-pack","description":"Mist"}'},
                    },
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="Both edits saved.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Update plugin.json in two steps."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan1 = next(d for k, d in events if k == "approval")
        res1 = await rt.confirm("alice", sid, plan1["approval_id"], plan1["plan_digest"], True, emit=emit)
        assert res1["ok"] is True
        assert store.read("alice", pid)["project"]["revision"] == 2

        # Second write MUST still require its own independent approval card.
        snap1 = rt.snapshot("alice", sid)
        assert snap1["status"] == "approval_required"
        assert snap1["task"]["status"] == "approval_required"
        plan2 = snap1["pending"]
        assert plan2 is not None
        assert plan2["approval_id"] != plan1["approval_id"]
        assert res1.get("next_approval") is not None
        assert res1["next_approval"]["approval_id"] == plan2["approval_id"]

        res2 = await rt.confirm("alice", sid, plan2["approval_id"], plan2["plan_digest"], True, emit=emit)
        assert res2["ok"] is True
        assert store.read("alice", pid)["project"]["revision"] == 3
        snap2 = rt.snapshot("alice", sid)
        assert snap2["pending"] is None
        assert snap2["task"]["status"] == "completed"
        assert len(snap2["receipts"]) == 2
        assert snap2["task"]["provider_requests"] == 3
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step02_budget_is_inherited_across_approval_and_not_reset(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    calls = {"n": 0}

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return LLMToolResponse([{
                    "name": "creator_project_update",
                    "arguments": {
                        "project_id": pid,
                        "expected_revision": 1,
                        "files": {"plugin.json": '{"name":"Fog"}'},
                    },
                }], 900, "test")
            return LLMToolResponse([], 200, "test", content="Done")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime
    from src.webui.services.assistant_agent_application import application_tools
    from tests.test_assistant_agent_application import deps

    rt = AgentRuntime(AgentDependencies(
        lambda: Provider(), lambda _: None,
        application_tools(deps(creator_projects=store)), tmp_path / "agent",
        creator_projects=store, task_max_tokens=1000,
    ))
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Change name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan = next(d for k, d in events if k == "approval")
        await rt.confirm("alice", sid, plan["approval_id"], plan["plan_digest"], True, emit=emit)
        snap = rt.snapshot("alice", sid)
        # 900 + 200 > 1000 -> crosses inherited task ceiling.
        assert snap["task"]["status"] == "budget_reached"
        assert snap["task"]["used_tokens"] == 1100
        assert snap["task"]["provider_requests"] == 2
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step02_legacy_confirm_opt_out_stays_single_write_with_single_summary(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    calls: list[str] = []

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            calls.append("agent" if tools else "summary")
            if len(calls) == 1:
                return LLMToolResponse([{
                    "name": "creator_project_update",
                    "arguments": {
                        "project_id": pid,
                        "expected_revision": 1,
                        "files": {"plugin.json": '{"name":"Fog"}'},
                    },
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="Saved summary.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Change name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan = next(d for k, d in events if k == "approval")

        async def do_confirm():
            return await rt.confirm(
                "alice", sid, plan["approval_id"], plan["plan_digest"], True,
                emit=emit, continue_task=False,
            )

        await asyncio.gather(do_confirm(), do_confirm())
        assert calls == ["agent", "summary"]
        assert store.read("alice", pid)["project"]["revision"] == 2
    finally:
        await rt.close()
