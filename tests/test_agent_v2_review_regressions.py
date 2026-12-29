"""Regression tests for DF Agent 2.0 adversarial review findings (P0/P1/P2)."""
from __future__ import annotations

import json
import pytest
from pydantic_ai import ModelRetry

from src.llm.client import LLMToolResponse
from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime
from src.webui.services.assistant_agent_application import application_tools
from src.webui.services.assistant_task_checkpoint import (
    classify_task_contract,
    record_project_observation,
    record_read,
    record_write,
)
from src.webui.services.assistant_task_coordinator import (
    enqueue_steering_message,
    read_session_attachment,
    reconcile_paused_turn_on_load,
)
from tests.test_agent_server_memory import runtime_with
from tests.test_assistant_agent_application import deps
from tests.test_creator_agent_reads import project


def test_review_p0_executing_crash_stays_recovery_required_and_blocks_steer():
    data = {
        "session_id": "s-exec",
        "owner": "alice",
        "status": "executing",
        "task": {"task_id": "t-1", "status": "executing"},
        "pending": {"approval_id": "a-1", "plan_digest": "d-1", "recovery_required": False},
        "paused_turn": {
            "schema_version": 1,
            "state": "executing",
            "approval_id": "a-1",
            "plan_digest": "d-1",
        },
    }
    reconcile_paused_turn_on_load(data)
    assert data["status"] == "recovery_required"
    assert data["task"]["status"] == "recovery_required"
    assert data["pending"]["recovery_required"] is True
    assert data["paused_turn"]["state"] == "recovery_required"

    # A second load must also never downgrade recovery_required back to approval_required.
    reconcile_paused_turn_on_load(data)
    assert data["status"] == "recovery_required"

    resp, changed = enqueue_steering_message(data, "also rename tavern", is_locked=False, clock_now=100.0)
    assert changed is False
    assert resp["queued"] is False
    assert resp["rejected_reason"] == "recovery_required"


@pytest.mark.asyncio
async def test_review_p1_disconnect_during_second_approval_preserves_second_paused_turn(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": '{"name":"Old"}', "notes.md": "v1"})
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
                        "files": {"plugin.json": '{"name":"Step1"}'},
                    },
                }], 10, "test")
            if calls["n"] == 2:
                return LLMToolResponse([{
                    "name": "creator_project_update",
                    "arguments": {
                        "project_id": pid,
                        "expected_revision": 2,
                        "files": {"notes.md": "v2"},
                    },
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="Done")

    events = []

    async def emit_first(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Update plugin.json then notes.md."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit_first,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        first_plan = next(d for k, d in events if k == "approval")

        async def emit_disconnect_second(kind, data):
            events.append((kind, data))
            if kind == "approval":
                raise ConnectionResetError("client disconnected on second approval")

        with pytest.raises(ConnectionResetError):
            await rt.confirm(
                "alice",
                sid,
                first_plan["approval_id"],
                first_plan["plan_digest"],
                True,
                emit=emit_disconnect_second,
                continue_task=True,
            )
    finally:
        await rt.close()

    # Restart runtime and verify the SECOND approval + paused_turn were NOT wiped by disconnect cleanup.
    restarted = runtime_with(tmp_path, Provider(), store)
    try:
        snap = restarted.snapshot("alice", sid)
        assert snap["status"] == "approval_required"
        assert snap["pending"] is not None
        assert snap["pending"]["approval_id"] != first_plan["approval_id"]
        assert snap["pending"]["tool"] == "creator_project_update"
    finally:
        await restarted.close()


@pytest.mark.asyncio
async def test_review_p1_late_steering_respects_budget_and_injects_once(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": '{"name":"Fog"}'})
    seen_users: list[str] = []
    step = {"n": 0}

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            step["n"] += 1
            seen_users.append(json.dumps(kwargs.get("messages") or user, ensure_ascii=False))
            if step["n"] == 1:
                # Queue a steering message while model is running (before turn finishes).
                rt.steer("alice", sid_box["sid"], "Add a short summary line.")
                return LLMToolResponse([], 10, "test", content="Initial answer.")
            return LLMToolResponse([], 10, "test", content="Final answer with summary.")

    sid_box = {"sid": ""}

    async def emit(kind, data):
        if kind == "session":
            sid_box["sid"] = data["session_id"]

    # Tight step budget = 2: 1st request + 1 late steering pass must consume at most 2 requests.
    rt = AgentRuntime(AgentDependencies(
        lambda: Provider(),
        lambda _: None,
        application_tools(deps(creator_projects=store)),
        tmp_path / "agent",
        creator_projects=store,
    ))
    rt.MAX_STEPS = 2
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Explain plugin.json"}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        assert step["n"] <= 2
        # Steering text should only appear once in the follow-up turn prompt, not duplicated.
        assert seen_users[-1].count("Add a short summary line.") == 1
    finally:
        await rt.close()


def test_review_p1_attachment_eof_preserves_ranges_and_stale_offset_blocked(tmp_path):
    # 1) Reading past EOF (chunk == "") keeps existing read ranges intact.
    att_v1 = {"id": "a1", "name": "lore.md", "chars": 1000, "version": 1, "sha256": "sha256:v1", "content": "x" * 1000}
    cp: dict = {"reads": {}}
    unread1 = record_read(cp, att_v1, 0, "x" * 600)
    assert unread1 == [[600, 1000]]
    unread_eof = record_read(cp, att_v1, 1000, "")
    assert unread_eof == [[600, 1000]]

    # 2) After same-name replacement, reading with offset > 0 and no expected_version is blocked.
    session_data = {
        "session_id": "s-att",
        "attachments": [
            {"id": "a2", "name": "lore.md", "chars": 1200, "version": 2, "sha256": "sha256:v2", "content": "y" * 1200}
        ],
    }
    cp["reads"]["a1"]["stale"] = True
    with pytest.raises(ModelRetry, match="updated to version 2"):
        read_session_attachment(session_data, cp, {"name": "lore.md", "offset": 600, "max_chars": 500})

    # Reading from offset 0 succeeds and unlocks subsequent pagination on version 2.
    first = read_session_attachment(session_data, cp, {"name": "lore.md", "offset": 0, "max_chars": 500})
    assert first["version"] == 2 and first["end_offset"] == 500
    second = read_session_attachment(session_data, cp, {"name": "lore.md", "offset": 500, "max_chars": 500})
    assert second["version"] == 2 and second["end_offset"] == 1000

    # 3) Oversized single attachment upload is rejected cleanly.
    rt = AgentRuntime(AgentDependencies(
        lambda: None, lambda _: None, (), tmp_path / "agent",
    ))
    with pytest.raises(ValueError, match="maximum character limit"):
        rt.attach("alice", "", "huge.txt", "z" * (AgentRuntime.ATTACHMENT_MAX_CHARS + 1))


def test_review_p1_readonly_questions_and_empty_compile_do_not_misclassify():
    ctx = {"route": "creator", "project_id": "p1"}
    for prompt in (
        "Show me the address of the tavern in this module.",
        "Explain the id prefix convention here.",
        "这个模组有哪些需要修改的地方？",
        "当前工程能通过校验吗？",
    ):
        contract = classify_task_contract(prompt, ctx)
        assert contract["requires_write"] is False, prompt

    # Empty manuscript compile (ok=True, zero compiled chapters) must not override failed auto_validation.
    cp: dict = {"writes": [], "validations": []}
    record_write(
        cp,
        "creator_project_update",
        {"project_id": "p1"},
        {"project_id": "p1", "revision": 2, "auto_validation": {"ok": False}},
    )
    record_project_observation(
        cp,
        "creator_project_compile",
        {"project_id": "p1"},
        {"project_id": "p1", "revision": 2, "ok": True, "compiled": []},
    )
    assert len(cp["validations"]) == 1
    assert cp["validations"][-1]["ok"] is False


@pytest.mark.asyncio
async def test_review_p2_noop_patch_file_is_rejected_without_approval(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": '{"name":"Same"}'})
    step = {"n": 0}

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            step["n"] += 1
            if step["n"] == 1:
                return LLMToolResponse([{
                    "name": "creator_project_patch_file",
                    "arguments": {
                        "project_id": pid,
                        "expected_revision": 1,
                        "path": "plugin.json",
                        "old_text": "Same",
                        "new_text": "Same",
                    },
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="No changes needed.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Patch plugin.json"}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        assert not any(k == "approval" for k, _ in events)
        assert store.read("alice", pid)["project"]["revision"] == 1
    finally:
        await rt.close()
