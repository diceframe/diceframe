"""Agent 2.0 Work Order 03 regressions: task-bound steering, approval conflict invalidation, and event-seq reconnect."""
from __future__ import annotations

import asyncio
import json
import pytest

from src.llm.client import LLMToolResponse
from tests.test_agent_server_memory import runtime_with
from tests.test_creator_agent_reads import project


@pytest.mark.asyncio
async def test_step03_steer_during_final_model_request_is_applied_in_same_task_never_leaks(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    arrived, release = asyncio.Event(), asyncio.Event()
    calls: list[int] = []
    seen_users: list[str] = []

    class Provider:
        async def call_tools(self, system, user, *, tools, messages=None, **kwargs):
            calls.append(len(calls) + 1)
            seen_users.append(json.dumps(messages, ensure_ascii=False) if messages else user)
            if len(calls) == 1:
                arrived.set()
                await release.wait()
                return LLMToolResponse([], 10, "test", content="Initial setting description.")
            if len(calls) == 2:
                return LLMToolResponse([], 10, "test", content="Updated setting without NPCs.")
            return LLMToolResponse([], 10, "test", content="Validation explanation.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        task = asyncio.create_task(
            rt.run("alice", [{"role": "user", "content": "Describe the setting"}],
                   "en", {"route": "creator", "project_id": pid}, "", emit)
        )
        await asyncio.wait_for(arrived.wait(), timeout=15)
        sid = next(d["session_id"] for k, d in events if k == "session")
        queued = rt.steer("alice", sid, "Do not add NPCs to this story")
        assert queued["queued"] is True
        assert queued.get("task_id")
        assert isinstance(queued.get("seq"), int) and queued["seq"] >= 1
        # Verify steering was persisted to disk before returning.
        saved = json.loads((tmp_path / "agent" / f"{sid}.json").read_text(encoding="utf-8"))
        assert any(item.get("seq") == queued["seq"] for item in saved.get("steering_queue") or [])

        release.set()
        await task
        first_snap = rt.snapshot("alice", sid)
        applied_first = sum(1 for k, _ in events if k == "steering_applied")
        assert first_snap["task"]["status"] == "completed"
        assert applied_first == 1
        assert "Do not add NPCs to this story" in seen_users[1]

        # Next unrelated task must NOT inherit any steering from the first task.
        await rt.run("alice", [{"role": "user", "content": "New task: explain project validation"}],
                     "en", {"route": "creator", "project_id": pid}, sid, emit)
        applied_next = sum(1 for k, _ in events if k == "steering_applied") - applied_first
        assert applied_next == 0
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step03_steer_rejected_explicitly_when_task_closed(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            return LLMToolResponse([], 10, "test", content="Done.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        await rt.run("alice", [{"role": "user", "content": "Explain manifest."}],
                     "en", {"route": "creator", "project_id": pid}, "", emit)
        sid = next(d["session_id"] for k, d in events if k == "session")
        res = rt.steer("alice", sid, "Actually skip NPCs")
        assert res["queued"] is False
        assert res["active"] is False
        assert res.get("rejected_reason") == "task_closed"
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step03_steer_during_approval_invalidates_conflicting_plan_keeps_committed_writes(tmp_path):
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
                        "files": {"content/npcs/innkeeper.json": '{"name":"Innkeeper"}'},
                    },
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="Stopped creating NPC.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        await rt.run("alice", [{"role": "user", "content": "Rename to Fog and add an NPC."}],
                     "en", {"route": "creator", "project_id": pid}, "", emit)
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan1 = next(d for k, d in events if k == "approval")
        res1 = await rt.confirm("alice", sid, plan1["approval_id"], plan1["plan_digest"], True, emit=emit)
        assert res1["ok"] is True
        assert store.read("alice", pid)["project"]["revision"] == 2
        assert rt.snapshot("alice", sid)["pending"] is not None

        # User changes mind while the NPC creation approval is pending.
        steered = rt.steer("alice", sid, "不要创建 NPC")
        assert steered["queued"] is True
        assert steered["invalidated_approval"] is True
        assert len(steered["committed_changes"]) == 1

        snap = rt.snapshot("alice", sid)
        # Unexecuted conflicting NPC approval is gone, but the already-committed
        # revision 2 manifest edit is untouched (never silently reverted).
        assert snap["pending"] is None
        assert store.read("alice", pid)["project"]["revision"] == 2
        assert "content/npcs/innkeeper.json" not in store.read("alice", pid)["project"]["files"]
        assert len(snap["receipts"]) == 1
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step03_event_seq_snapshot_and_budget_pause_refresh(tmp_path):
    from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime
    from src.webui.services.assistant_agent_application import application_tools
    from tests.test_assistant_agent_application import deps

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

    rt1 = AgentRuntime(AgentDependencies(
        lambda: Provider(), lambda _: None,
        application_tools(deps(creator_projects=store)), tmp_path / "agent",
        creator_projects=store, task_max_tokens=1000,
    ))
    try:
        await rt1.run("alice", [{"role": "user", "content": "Change name to Fog."}],
                      "en", {"route": "creator", "project_id": pid}, "", emit)
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan = next(d for k, d in events if k == "approval")
        await rt1.confirm("alice", sid, plan["approval_id"], plan["plan_digest"], True, emit=emit)
        snap1 = rt1.snapshot("alice", sid)
        assert isinstance(snap1.get("last_event_seq"), int) and snap1["last_event_seq"] > 0
        seqs = [d["seq"] for _, d in events if isinstance(d, dict) and isinstance(d.get("seq"), int)]
        assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))
    finally:
        await rt1.close()

    # Refresh after budget pause on a brand new runtime.
    rt2 = AgentRuntime(AgentDependencies(
        lambda: Provider(), lambda _: None,
        application_tools(deps(creator_projects=store)), tmp_path / "agent",
        creator_projects=store, task_max_tokens=1000,
    ))
    try:
        snap2 = rt2.snapshot("alice", sid)
        assert snap2["task"]["status"] == "budget_reached"
        assert snap2["last_event_seq"] == snap1["last_event_seq"]
    finally:
        await rt2.close()
