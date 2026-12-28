"""Studio regressions at the provider, action and receipt boundaries."""
import json

import pytest

from src.llm.client import LLMToolResponse
from tests.test_agent_server_memory import runtime_with
from tests.test_assistant_agent import Planner
from tests.test_assistant_autonomy_safety import action, build
from tests.test_creator_agent_reads import project, run, Planner as CreatorPlanner


@pytest.mark.asyncio
async def test_both_transports_preserve_latest_request_in_large_studio_session(tmp_path):
    store, pid = project(tmp_path, {f"content/npcs/{i}.json": "{}" for i in range(60)})
    goal = "Fill missing fields " + "x" * 1200 + " but keep the existing ID."
    captured = []

    class Provider:
        async def call_tools(self, system, user, *, messages=None, **kwargs):
            captured.append((json.loads(user), messages))
            return LLMToolResponse([], 5, "test", content="ok")

    async def emit(*_):
        pass

    runtime = runtime_with(tmp_path, Provider(), store)
    history = [{"role": "user", "content": str(i) + "z" * 5500} for i in range(11)]
    sid = runtime.attach("alice", "", "notes.txt", "notes")["session_id"]
    await runtime.run("alice", history + [{"role": "user", "content": goal}], "zh-CN",
                      {"route": "creator", "project_id": pid}, sid, emit)
    legacy, native = captured[0]
    for raw in (native[0]["content"], legacy["agent_history"][0]["parts"][0]["content"]):
        payload = json.loads(raw)
        assert payload.get("conversation", [{}])[-1].get("content") == goal
        assert payload["project"]["id"] == pid and payload["project"]["revision"] == 1
        assert payload["attachments"][0]["name"] == "notes.txt"
        assert len(raw) <= 16000


@pytest.mark.asyncio
async def test_bad_manifest_patch_is_corrected_before_dispatch(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": '{"name":"old"}'})
    target = {"path": "plugin.json", "expected_revision": 1, "project_id": pid}
    file = store.read_file("alice", **target)
    patch = {**target, "file_hash": file["file_hash"]}
    planner = CreatorPlanner([
        ("creator_project_read_file", target),
        ("creator_project_patch_file", {**patch, "replacements": [{"old_text": "missing", "new_text": "new"}]}),
        ("creator_project_patch_file", {**patch, "replacements": [{"old_text": "old", "new_text": "new"}]}),
    ])
    agent, sid, events = await run(tmp_path, store, planner)
    plan = next(data for kind, data in events if kind == "approval")
    assert plan["arguments"]["replacements"][0]["old_text"] == "old"
    assert store.read("alice", pid)["project"]["revision"] == 1
    result = await agent.confirm("alice", sid, plan["approval_id"], plan["plan_digest"], True)
    assert result["ok"] and result["result"]["project"]["revision"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("uncertain", [True, False])
async def test_failed_write_reports_cause_in_chinese_without_replay(tmp_path, uncertain):
    calls = []

    async def write(args, owner):
        calls.append(args)
        return {"ok": False, "error": "Missing manifest", "recovery_required": uncertain}

    agent = build(tmp_path, Planner({"tool": "edit", "arguments": {"game_key": "g", "value": "x"}}),
                  [action(handler=write)])
    sid = agent.authorize("owner", "", "task", {"game_key": "g"}, ["games"], 8)["session_id"]
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    await agent.run("owner", [{"role": "user", "content": "edit"}], "zh-CN", {"route": "play"}, sid, emit)
    text = "".join(data["delta"] for kind, data in events if kind == "delta")
    assert len(calls) == 1
    assert "inspect its receipt" not in text
    if uncertain:
        assert "核对" in text and agent.snapshot("owner", sid)["task"]["status"] == "recovery_required"
    else:
        assert "Missing manifest" in text


@pytest.mark.asyncio
async def test_creator_discovery_loop_is_not_mistaken_for_progress(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    cycle = [("creator_project_list", {}), ("creator_project_inspect", {"project_id": pid}),
             ("search_capabilities", {"domain": "creator"})]
    planner = CreatorPlanner(cycle * 4 + ["gave up"])
    runtime, sid, _ = await run(tmp_path, store, planner)
    assert len(planner.requests) <= 8
    assert runtime.snapshot("alice", sid)["task"]["pause_reason"] == "repeated_creator_read"
    assert "read_hint" in planner.requests[4][1]


@pytest.mark.asyncio
async def test_attachment_cursor_only_advances_over_text_visible_to_provider(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    planner = CreatorPlanner([("read_attachment", {"name": "notes.txt"}), "ok"])
    runtime = runtime_with(tmp_path, planner, store)
    text = "x" * 3990 + "END_OF_DOC"
    sid = runtime.attach("alice", "", "notes.txt", text)["session_id"]

    async def emit(*_):
        pass

    await runtime.run("alice", [{"role": "user", "content": "read the attachment"}], "en",
                      {"route": "creator", "project_id": pid}, sid, emit)
    assert "END_OF_DOC" in planner.requests[1][1]


@pytest.mark.asyncio
async def test_manifest_update_must_supply_text_before_approval(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    target = {"project_id": pid, "expected_revision": 1}
    planner = CreatorPlanner([
        ("creator_project_update", {**target, "files": {"plugin.json": {"name": "Fog"}}}),
        ("creator_project_update", {**target, "files": {"plugin.json": '{"name":"Fog"}'}}),
    ])
    _, _, events = await run(tmp_path, store, planner)
    plan = next(data for kind, data in events if kind == "approval")
    assert isinstance(plan["arguments"]["files"]["plugin.json"], str)


@pytest.mark.asyncio
async def test_stale_update_can_be_corrected_before_auto_execution(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    change = {"project_id": pid, "files": {"plugin.json": '{"name":"Fog"}'}}
    planner = CreatorPlanner([
        ("creator_project_update", {**change, "expected_revision": 0}),
        ("creator_project_update", {**change, "expected_revision": 1}),
        "done",
    ])
    runtime = runtime_with(tmp_path, planner, store)
    sid = runtime.authorize("alice", "", "task", {"project_id": pid}, ["creator"], 8)["session_id"]
    events = []

    async def emit(kind, data):
        if kind == "tool_result":
            events.append(data["result"])

    await runtime.run("alice", [{"role": "user", "content": "update the manifest"}], "en",
                      {"route": "creator", "project_id": pid}, sid, emit)
    assert events[0].get("executed") is False
    assert events[1]["ok"] and events[1]["result"]["changed"] == ["plugin.json"]
    assert events[1]["result"]["project"]["revision"] == 2
    assert "auto_validation" in events[1]["result"]
    assert len(runtime.snapshot("alice", sid)["receipts"]) == 1
