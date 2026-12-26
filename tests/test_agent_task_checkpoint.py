"""Continuation must not depend on the model voluntarily creating a plan."""
import json

import pytest

from src.creator.projects import CreatorProjectStore
from src.llm.client import LLMToolResponse
from src.webui.services.assistant_task_checkpoint import begin_task, record_read, record_write
from tests.test_agent_server_memory import runtime_with


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [True, False])
@pytest.mark.parametrize("reason", ["tokens", "steps"])
async def test_attachment_checkpoint_across_repeated_budget_stops(tmp_path, native, reason):
    store = CreatorProjectStore(tmp_path / "projects.json")
    pid, other = [store.create("alice", "1")["project"]["id"] for _ in range(2)]
    ctx = {"route": "creator", "project_id": pid}
    captured = []

    class Planner:
        async def call_tools(self, system, user, *, messages=None, **kwargs):
            captured.append(json.dumps(messages, ensure_ascii=False) if native else user)
            if len(captured) <= 2:
                return LLMToolResponse([{"name": "read_attachment", "arguments": {
                    "name": "source.txt", "offset": (len(captured) - 1) * 800, "max_chars": 800,
                }}], 256_000 if reason == "tokens" else 5, "test")
            return LLMToolResponse([], 5, "test", content="ok")

    async def emit(*_args):
        pass

    def restart():
        rt = runtime_with(tmp_path, Planner(), store)
        rt.MAX_STEPS = 2 if reason == 'tokens' else 1
        return rt

    runtime = restart()
    sid = runtime.attach("alice", "", "source.txt", "a" * 700 + "FIRST_END" + "b" * 800 + "SECOND_END" + "z" * 800)["session_id"]
    await runtime.run("alice", [{"role": "user", "content": "Organize the spell entries"}], "en", ctx, sid, emit)
    resume = [{"role": "user", "content": "Continue"}]
    for offset, marker in [(800, "FIRST_END"), (1600, "SECOND_END")]:
        runtime = restart()
        assert runtime.snapshot("alice", sid)["task"]["status"] == "budget_reached"
        assert runtime.snapshot("alice", sid)["task"]["budget_reason"] == reason
        with pytest.raises(PermissionError):
            await runtime.run("alice", resume, "en", dict(ctx, project_id=other, task_action="continue"), sid, emit)
        await runtime.run("alice", resume, "en", dict(ctx, task_action="continue"), sid, emit)
        request = captured[-1].replace(chr(92), "")
        assert "task_checkpoint" in request and "Organize the spell entries" in request
        assert pid in request and other not in request
        assert f'"next_offset": {offset}' in request and marker in request
    await runtime.run("alice", [{"role": "user", "content": "New task"}], "en", ctx, sid, emit)
    assert "task_checkpoint" not in captured[-1]


def test_gaps_eviction_and_write_references():
    task, _ = begin_task({}, {}, False, "organize")
    source = {"id": "doc", "name": "a.txt", "chars": 20}
    record_read(task, source, 10, "tail")
    record_read(task, source, 0, "start")
    assert task["reads"]["doc"]["next_offset"] == 5
    record_read(task, source, 5, "12345")
    assert task["reads"]["doc"]["next_offset"] == 14
    record_write(task, "write", {"path": "a.md", "content": "body"}, {"result": {"revision": 4}})
    state = {"task_checkpoint": task}
    with pytest.raises(ValueError):
        begin_task(state, {"route": "creator"}, True, "")
    _, saved = begin_task(state, {}, True, "")
    assert saved is not None
    assert saved["writes"] == [{"tool": "write", "path": "a.md", "revision": "4"}]
    assert saved["reads"]["doc"]["unavailable"]
    assert "excerpt" not in saved["reads"]["doc"]


def test_continuation_request_schema():
    from src.webui.routes.assistant_agent import _context

    assert _context({"route": "creator", "task_action": "continue"})["task_action"] == "continue"
    with pytest.raises(ValueError):
        _context({"task_action": "execute"})
