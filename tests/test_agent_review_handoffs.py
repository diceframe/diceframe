"""Task boundaries at model, transport, and editor handoffs."""
import pytest

from tests.test_agent_server_memory import runtime_with
from tests.test_creator_agent_reads import project
from src.llm.client import LLMToolResponse
from src.webui.services.assistant_task_checkpoint import classify_task_contract, evaluate_task_completion
from src.webui.routes.assistant_agent import _context


@pytest.mark.parametrize("case", [
    "auto", "manual", "drop", "stale", "explicit", "metadata", "filled",
    "tool_start", "cancel_at_dispatch", "named", "named_pass",
])
@pytest.mark.asyncio
async def test_creator_handoff(tmp_path, case):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    ctx = {"route": "creator", "project_id": pid}
    if case in {"metadata", "filled"}:
        ctx["creator_task"] = "fill_manifest"
    events = []
    calls = 0

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                if case in {"auto", "manual"}:
                    assert rt.steer("alice", sid, "Cancel this edit. Do not change the name.")["queued"]
                return LLMToolResponse([{"name": "creator_project_update", "arguments": {
                    "project_id": pid, "expected_revision": 1,
                    "files": {"plugin.json": ('{"name":"Fog","id":"fog","description":"Fog tale"}'
                                              if case == "filled" else '{"name":"Fog"}')},
                }}], 10, "test")
            if calls == 2 and case in {"drop", "stale"}:
                return LLMToolResponse([{"name": "creator_project_validate", "arguments": {"project_id": pid}}], 10, "test")
            if case == "stale" and calls == 3:
                store.update("alice", pid, expected_revision=2, files={"plugin.json": '{"name":"Manual"}'})
            return LLMToolResponse([], 10, "test", content="I updated plugin.json and validated the result.")

    async def emit(kind, data):
        nonlocal sid
        if kind == "session":
            sid = data["session_id"]
        events.append((kind, data))
        if case in {"tool_start", "cancel_at_dispatch"} and kind == "tool_start" and data["tool"] == "creator_project_update":
            message = "Cancel this edit." if case == "cancel_at_dispatch" else "Use a different file instead."
            assert rt.steer("alice", sid, message)["queued"]

    async def disconnect(*args):
        raise ConnectionResetError("offline")

    rt = runtime_with(tmp_path, Provider(), store)
    sid = ""
    try:
        if case in {"auto", "tool_start", "cancel_at_dispatch"}:
            sid = rt.authorize("alice", "", "task", {"project_id": pid}, ["creator"], 8)["session_id"]
        goal = "Change name to Fog, then run creator_project_validate and report errors."
        if case in {"metadata", "filled"}:
            goal = "Bitte ergänzen."
        if case == "named_pass":
            goal = "Change name to Fog, then call creator_project_validate until validation passes."
        if case == "named":
            goal = "Change name to Fog, then call creator_project_validate."
        await rt.run("alice", [{"role": "user", "content": goal}], "en", ctx, sid, emit)
        plan = rt.snapshot("alice", sid)["pending"]
        if case in {"manual", "auto", "tool_start", "cancel_at_dispatch"}:
            assert plan is None
            assert store.read("alice", pid)["project"]["revision"] == 1
            if case != "manual":
                assert rt.snapshot("alice", sid)["authorization"]["remaining_steps"] == 8
            assert any(kind == "steering_applied" for kind, _ in events)
            return
        assert plan
        await rt.confirm("alice", sid, plan["approval_id"], plan["plan_digest"], True,
                         emit=disconnect if case == "drop" else emit, continue_task=True)
        snapshot = rt.snapshot("alice", sid)
        assert len(snapshot["receipts"]) == 1
        task = snapshot["task"]
        if case == "drop":
            assert task["status"] == "completed"
            assert task["completion_evidence"]["validation_revision"] == 2
            assert calls == 3
            assert any(
                e["event"] == "tool_result" and e["payload"].get("tool") == "creator_project_validate"
                for e in snapshot["recent_events"]
            )
        elif case == "filled":
            assert task["status"] == "completed"
        else:
            assert task["status"] == "unverified"
    finally:
        await rt.close()


def test_shortcut_operation_is_language_independent():
    for goal in ("補完してください", "Заполни", "Bitte ergänzen", "补齐世界观", "Fill"):
        ctx = _context({"route": "creator", "project_id": "project-p1", "creator_task": "edit"})
        contract = classify_task_contract(goal, ctx)
        assert contract["requires_write"]
        assert evaluate_task_completion({"contract": contract}, final_text="Done")[0] == "unverified"
    with pytest.raises(ValueError):
        _context({"route": "creator", "project_id": "project-p1", "creator_task": "other"})
