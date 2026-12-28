"""Agent 2.0 Work Order 01 regressions: project target scope, precise guards, and completion evidence."""
from __future__ import annotations

import json
import pytest

from src.llm.client import LLMToolResponse
from tests.test_agent_server_memory import runtime_with
from tests.test_creator_agent_reads import project


def _provider(steps):
    idx = {"n": 0}

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            if not tools:
                return LLMToolResponse([], 10, "test", content="Saved.")
            i = idx["n"]
            idx["n"] += 1
            step = steps[i] if i < len(steps) else "done"
            if isinstance(step, str):
                return LLMToolResponse([], 10, "test", content=step)
            return LLMToolResponse(step, 10, "test")

    return Provider()


@pytest.mark.asyncio
async def test_step01_target_cannot_propose_other_project_and_same_name_preview_distinguishes(tmp_path):
    store, pid_a = project(tmp_path, {"plugin.json": '{"name":"Old"}'})
    store.update("alice", pid_a, expected_revision=1, name="Fog Manor")
    pid_b = store.create("alice", "Fog Manor")["project"]["id"]

    provider = _provider([
        [{"name": "creator_project_update", "arguments": {
            "project_id": pid_b,
            "expected_revision": 0,
            "files": {"plugin.json": '{"name":"Hijacked"}'},
        }}],
        [{"name": "creator_project_update", "arguments": {
            "project_id": pid_a,
            "expected_revision": 2,
            "files": {"plugin.json": '{"name":"Fog"}'},
        }}],
    ])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Edit the current project only. Change its name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid_a},
            "",
            emit,
        )
        plan = next((d for k, d in events if k == "approval"), None)
        assert plan is not None
        assert plan["arguments"]["project_id"] == pid_a
        assert store.read("alice", pid_b)["project"]["revision"] == 0
        preview = plan.get("preview") or {}
        assert preview.get("project_id") == pid_a
        assert preview.get("project_name") == "Fog Manor"
        assert "plugin.json" in str(preview.get("target_name") or "")
        assert preview.get("diff_summary") or preview.get("files")
        # Also verify the rejected cross-project tool call was surfaced to the model.
        rejected = [d for k, d in events if k == "tool_result" and d.get("result", {}).get("executed") is False]
        assert rejected
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step01_cross_project_read_is_also_blocked_in_scoped_studio_task(tmp_path):
    store, pid_a = project(tmp_path, {"plugin.json": '{"name":"A"}'})
    pid_b = store.create("alice", "Secret B")["project"]["id"]
    provider = _provider([
        [{"name": "creator_project_inspect", "arguments": {"project_id": pid_b}}],
        [{"name": "creator_project_inspect", "arguments": {"project_id": pid_a}}],
        "Inspected project A.",
    ])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Inspect the current project."}],
            "en",
            {"route": "creator", "project_id": pid_a},
            "",
            emit,
        )
        rejected = [d for k, d in events if k == "tool_result" and d.get("result", {}).get("executed") is False]
        succeeded = [d for k, d in events if k == "tool_result" and d.get("tool") == "creator_project_inspect" and d.get("result", {}).get("ok") is True]
        assert rejected
        assert succeeded and succeeded[0]["result"]["project"]["id"] == pid_a
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step01_other_project_edit_does_not_block_target_confirm(tmp_path):
    store, pid_a = project(tmp_path, {"plugin.json": "{}"})
    pid_b = store.create("alice", "Unrelated Project")["project"]["id"]
    provider = _provider([
        [{"name": "creator_project_update", "arguments": {
            "project_id": pid_a,
            "expected_revision": 1,
            "files": {"plugin.json": '{"name":"Fog"}'},
        }}],
    ])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Change the current project name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid_a},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan = next(d for k, d in events if k == "approval")
        # Mutate unrelated project B while A's approval is pending.
        store.update("alice", pid_b, expected_revision=0, files={"plugin.json": '{"name":"B"}'})
        res = await rt.confirm("alice", sid, plan["approval_id"], plan["plan_digest"], True)
        assert res["ok"] is True
        assert store.read("alice", pid_a)["project"]["revision"] == 2
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step01_manual_edit_to_target_project_invalidates_approval(tmp_path):
    store, pid_a = project(tmp_path, {"plugin.json": '{"name":"Old"}'})
    provider = _provider([
        [{"name": "creator_project_update", "arguments": {
            "project_id": pid_a,
            "expected_revision": 1,
            "files": {"plugin.json": '{"name":"Fog"}'},
        }}],
    ])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Change the current project name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid_a},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan = next(d for k, d in events if k == "approval")
        # User manually edits the target project before confirming.
        store.update("alice", pid_a, expected_revision=1, files={"plugin.json": '{"name":"Manual"}'})
        with pytest.raises(ValueError, match="changed"):
            await rt.confirm("alice", sid, plan["approval_id"], plan["plan_digest"], True)
        assert json.loads(store.read("alice", pid_a)["project"]["files"]["plugin.json"])["name"] == "Manual"
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step01_switching_account_cannot_access_or_confirm_session(tmp_path):
    store, pid_a = project(tmp_path, {"plugin.json": "{}"})
    provider = _provider([
        [{"name": "creator_project_update", "arguments": {
            "project_id": pid_a,
            "expected_revision": 1,
            "files": {"plugin.json": '{"name":"Fog"}'},
        }}],
    ])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Change name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid_a},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        plan = next(d for k, d in events if k == "approval")
        with pytest.raises(PermissionError):
            rt.snapshot("bob", sid)
        with pytest.raises(PermissionError):
            await rt.confirm("bob", sid, plan["approval_id"], plan["plan_digest"], True)
        assert store.read("alice", pid_a)["project"]["revision"] == 1
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step01_claim_without_write_evidence_is_marked_unverified(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    provider = _provider(["I updated plugin.json and checked the result."])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Edit the current project only. Change its name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        snap = rt.snapshot("alice", sid)
        assert snap["task"]["status"] == "unverified"
        assert snap["task"]["completion_evidence"]["verified"] is False
        assert store.read("alice", pid)["project"]["revision"] == 1
        assert len(snap["receipts"]) == 0
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step01_inspect_and_report_can_complete_with_failed_validation(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    provider = _provider([
        [{"name": "creator_project_validate", "arguments": {"project_id": pid}}],
        "Validation failed: plugin.json is missing required manifest fields.",
    ])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Validate the current project and report errors."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        snap = rt.snapshot("alice", sid)
        assert snap["task"]["status"] == "completed"
        assert snap["task"]["completion_evidence"]["validation_ok"] is False
        assert snap["task"]["completion_evidence"]["verified"] is True
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step01_fix_until_valid_marks_saved_validation_failed_when_invalid(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    provider = _provider([
        [{"name": "creator_project_update", "arguments": {
            "project_id": pid,
            "expected_revision": 1,
            "files": {"plugin.json": '{"name":"Fog"}'},
        }}],
        "I updated plugin.json and fixed everything.",
    ])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        sid = rt.authorize("alice", "", "task", {"project_id": pid}, ["creator"], 8)["session_id"]
        await rt.run(
            "alice",
            [{"role": "user", "content": "Fix plugin.json until validation passes."}],
            "en",
            {"route": "creator", "project_id": pid},
            sid,
            emit,
        )
        snap = rt.snapshot("alice", sid)
        assert snap["task"]["status"] == "saved_validation_failed"
        assert snap["task"]["completion_evidence"]["write_committed"] is True
        assert snap["task"]["completion_evidence"]["validation_ok"] is False
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step01_no_change_with_current_revision_read_proves_already_satisfied(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": '{"name":"Fog"}'})
    provider = _provider([
        [{"name": "creator_project_read_file", "arguments": {
            "project_id": pid,
            "expected_revision": 1,
            "path": "plugin.json",
        }}],
        "Checked plugin.json at revision 1: the name is already set to Fog, so no edit is needed.",
    ])
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, provider, store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Change the current project name to Fog."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        sid = next(d["session_id"] for k, d in events if k == "session")
        snap = rt.snapshot("alice", sid)
        assert snap["task"]["status"] == "completed"
        assert snap["task"]["completion_evidence"]["satisfied_without_write"] is True
        assert store.read("alice", pid)["project"]["revision"] == 1
    finally:
        await rt.close()
