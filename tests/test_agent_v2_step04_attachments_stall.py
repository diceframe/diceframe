"""Agent 2.0 Work Order 04 regressions: versioned long attachments, no-op approval rejection, stall diagnostics, and dual transports."""
from __future__ import annotations

import json
import pytest

from src.llm.client import LLMToolResponse
from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime
from src.webui.services.assistant_agent_application import application_tools
from tests.test_agent_server_memory import runtime_with
from tests.test_assistant_agent_application import deps
from tests.test_creator_agent_reads import project


def _make_long_original_doc() -> str:
    head = "FACT_HEAD: The harbor bell tower is named Brass Beacon.\n" + ("A" * 4200) + "\n"
    mid = "FACT_MID: The archivist carries an amber lantern key.\n" + ("B" * 4200) + "\n"
    tail = "FACT_TAIL: The underground sluice opens only at low tide.\n"
    return head + mid + tail


@pytest.mark.asyncio
async def test_step04_replacing_attachment_bumps_version_and_invalidates_old_cursor(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": "{}"})
    step = {"n": 0}
    seen_results = []

    class Provider:
        async def call_tools(self, system, user, *, tools, **kwargs):
            step["n"] += 1
            if step["n"] == 1:
                return LLMToolResponse([{
                    "name": "read_attachment",
                    "arguments": {"name": "setting.md", "offset": 0, "max_chars": 1000},
                }], 900, "test")
            if step["n"] == 2:
                # Trigger budget pause right after first chunk.
                return LLMToolResponse([], 200, "test", content="Paused")
            if step["n"] == 3:
                # Try reading with stale expected_version=1 after attachment was replaced.
                return LLMToolResponse([{
                    "name": "read_attachment",
                    "arguments": {"name": "setting.md", "offset": 1000, "max_chars": 1000, "expected_version": 1},
                }], 10, "test")
            if step["n"] == 4:
                # Recover with fresh version 2 from offset 0.
                return LLMToolResponse([{
                    "name": "read_attachment",
                    "arguments": {"name": "setting.md", "offset": 0, "max_chars": 1000, "expected_version": 2},
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="Read updated version 2.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))
        if kind == "tool_result":
            seen_results.append(data)

    rt = AgentRuntime(AgentDependencies(
        lambda: Provider(), lambda _: None,
        application_tools(deps(creator_projects=store)), tmp_path / "agent",
        creator_projects=store, task_max_tokens=1000,
    ))
    try:
        v1 = rt.attach("alice", "", "setting.md", "OLD_CONTENT " + "x" * 2500)
        sid = v1["session_id"]
        assert v1["attachment"]["version"] == 1
        assert v1["attachment"]["sha256"].startswith("sha256:")

        await rt.run(
            "alice",
            [{"role": "user", "content": "Read setting.md and summarize."}],
            "en",
            {"route": "creator", "project_id": pid},
            sid,
            emit,
        )
        assert rt.snapshot("alice", sid)["task"]["status"] == "budget_reached"

        # Replace setting.md with version 2 before continuing.
        v2 = rt.attach("alice", sid, "setting.md", "NEW_V2_FACT " + "y" * 2500)
        assert v2["attachment"]["version"] == 2
        assert v2["attachment"]["sha256"] != v1["attachment"]["sha256"]
        assert len(rt.snapshot("alice", sid)["attachments"]) == 1

        # Continue task: old version=1 cursor must fail and version=2 read must succeed.
        await rt.run(
            "alice",
            [{"role": "user", "content": "continue"}],
            "en",
            {"route": "creator", "project_id": pid, "task_action": "continue"},
            sid,
            emit,
        )
        v2_reads = [
            r["result"] for r in seen_results
            if r.get("tool") == "read_attachment" and r.get("result", {}).get("version") == 2
        ]
        assert v2_reads and "NEW_V2_FACT" in v2_reads[0]["content"]
        assert v2_reads[0]["unread_ranges"] == [[1000, len("NEW_V2_FACT " + "y" * 2500)]]
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_step04_noop_update_approval_is_rejected_without_creating_approval(tmp_path):
    store, pid = project(tmp_path, {"plugin.json": '{"name":"Same"}'})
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
                        "files": {"plugin.json": '{"name":"Same"}'},
                    },
                }], 10, "test")
            return LLMToolResponse([], 10, "test", content="No edit needed; plugin.json is already Same.")

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = runtime_with(tmp_path, Provider(), store)
    try:
        await rt.run(
            "alice",
            [{"role": "user", "content": "Ensure plugin.json name is Same."}],
            "en",
            {"route": "creator", "project_id": pid},
            "",
            emit,
        )
        assert not any(k == "approval" for k, _ in events)
        rejected = [d for k, d in events if k == "tool_result" and d.get("result", {}).get("executed") is False]
        assert rejected and "no changes" in rejected[0]["result"]["error"].lower()
        assert store.read("alice", pid)["project"]["revision"] == 1
    finally:
        await rt.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("native_transport", [True, False])
async def test_step04_long_attachment_head_mid_tail_across_approval_and_budget_pause_with_same_name_decoy(
    tmp_path, native_transport,
):
    store, pid_target = project(tmp_path, {"plugin.json": '{"name":"Harbor"}'})
    store.update("alice", pid_target, expected_revision=1, name="Harbor Chronicle")
    # Same-name empty decoy project must never be modified.
    pid_decoy = store.create("alice", "Harbor Chronicle")["project"]["id"]
    doc = _make_long_original_doc()

    step = {"n": 0}
    seen_payloads: list[str] = []

    def _next_response():
        step["n"] += 1
        if step["n"] == 1:
            return LLMToolResponse([{"name": "read_attachment", "arguments": {"name": "lore.md", "offset": 0, "max_chars": 4500}}], 200, "test")
        if step["n"] == 2:
            return LLMToolResponse([{
                "name": "creator_project_update",
                "arguments": {
                    "project_id": pid_target,
                    "expected_revision": 2,
                    "files": {"content/notes/head.md": "Brass Beacon"},
                },
            }], 200, "test")
        if step["n"] == 3:
            # After approval 1: read middle chunk and cross budget ceiling (200+200+700 > 1000).
            return LLMToolResponse([{"name": "read_attachment", "arguments": {"name": "lore.md", "offset": 4500, "max_chars": 4500}}], 700, "test")
        if step["n"] == 4:
            # After budget continue: read tail chunk (without re-listing projects!).
            return LLMToolResponse([{"name": "read_attachment", "arguments": {"name": "lore.md", "offset": 8400, "max_chars": 4500}}], 50, "test")
        if step["n"] == 5:
            return LLMToolResponse([{
                "name": "creator_project_update",
                "arguments": {
                    "project_id": pid_target,
                    "expected_revision": 3,
                    "files": {"content/notes/summary.md": "Brass Beacon | amber lantern key | low tide"},
                },
            }], 50, "test")
        return LLMToolResponse([], 50, "test", content="Wrote head, mid, and tail facts to Harbor Chronicle.")

    if native_transport:
        class Provider:
            async def call_tools(self, system, user, *, tools, messages=None, **kwargs):
                seen_payloads.append(json.dumps(messages, ensure_ascii=False))
                return _next_response()
    else:
        class Provider:
            async def call_tools(self, system, user, *, tools, **kwargs):
                seen_payloads.append(user)
                return _next_response()

    events = []

    async def emit(kind, data):
        events.append((kind, data))

    rt = AgentRuntime(AgentDependencies(
        lambda: Provider(), lambda _: None,
        application_tools(deps(creator_projects=store)), tmp_path / "agent",
        creator_projects=store, task_max_tokens=1000,
    ))
    try:
        sid = rt.attach("alice", "", "lore.md", doc)["session_id"]
        await rt.run(
            "alice",
            [{"role": "user", "content": "Read lore.md completely and write the head, mid, and tail facts into the current project."}],
            "en",
            {"route": "creator", "project_id": pid_target},
            sid,
            emit,
        )
        plan1 = next(d for k, d in events if k == "approval")
        await rt.confirm("alice", sid, plan1["approval_id"], plan1["plan_digest"], True, emit=emit)
        snap_budget = rt.snapshot("alice", sid)
        assert snap_budget["task"]["status"] == "budget_reached"
        diag = snap_budget["task"].get("diagnostics") or {}
        assert diag.get("project_id") == pid_target
        assert diag.get("reason") == "tokens"
        assert len(diag.get("committed_writes") or []) >= 1
        assert diag.get("unread_attachments")

        # Continue after budget pause with fresh budget.
        await rt.run(
            "alice",
            [{"role": "user", "content": "continue"}],
            "en",
            {"route": "creator", "project_id": pid_target, "task_action": "continue"},
            sid,
            emit,
        )
        # Verify the continuation payload preserved the original goal and unread range,
        # never wrapping the goal as a truncated JSON preview.
        cont_payload = seen_payloads[3]
        assert "Read lore.md completely" in cont_payload
        assert pid_target in cont_payload

        approvals = [d for k, d in events if k == "approval"]
        plan2 = approvals[-1]
        await rt.confirm("alice", sid, plan2["approval_id"], plan2["plan_digest"], True, emit=emit)

        target_files = store.read("alice", pid_target)["project"]["files"]
        assert "Brass Beacon" in target_files["content/notes/head.md"]
        assert "amber lantern key" in target_files["content/notes/summary.md"]
        assert "low tide" in target_files["content/notes/summary.md"]
        # Same-name decoy project untouched.
        assert store.read("alice", pid_decoy)["project"]["revision"] == 0
    finally:
        await rt.close()
