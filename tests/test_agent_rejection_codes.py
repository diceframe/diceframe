"""Regression tests for typed DF Agent rejection codes and localized error messages."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from src.localization.messages import t
from src.webui.routes.assistant_agent import _AGENT_ERROR_KEYS, _rejection_event
from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime
from src.webui.services.assistant_agent_framework import AgentProviderUnavailable
from src.webui.services.assistant_task_checkpoint import begin_task, enforce_creator_project_scope


def _make_runtime(tmp_path: Path, clock_box: list[float] | None = None) -> AgentRuntime:
    box = clock_box if clock_box is not None else [1000.0]
    deps = AgentDependencies(
        storage_dir=tmp_path / "agent",
        llm_client=lambda: None,
        configuration_error=lambda _lang: "",
        tools=(),
        clock=lambda: box[0],
    )
    return AgentRuntime(deps)


def test_model_unavailable_maps_to_specific_localized_message():
    exc = AgentProviderUnavailable("MODEL_UNAVAILABLE", "provider timed out")
    zh = _rejection_event(exc, "zh-CN")
    en = _rejection_event(exc, "en")

    generic_zh = t("webui.routes.assistant_agent.agent_rejected", "zh-CN")
    generic_en = t("webui.routes.assistant_agent.agent_rejected", "en")

    assert zh["code"] == "MODEL_UNAVAILABLE"
    assert zh["error_code"] == "MODEL_UNAVAILABLE"
    assert zh["error"] != generic_zh
    assert en["error"] != generic_en
    assert zh["error"] == t("webui.services.assistant_agent_framework.provider_temporarily_unavailable", "zh-CN")


@pytest.mark.parametrize("code", sorted(_AGENT_ERROR_KEYS.keys()))
def test_all_registered_agent_error_codes_resolve_distinct_messages(code: str):
    exc = ValueError("internal detail")
    setattr(exc, "code", code)
    zh = _rejection_event(exc, "zh-CN")
    en = _rejection_event(exc, "en")

    assert zh["code"] == code
    assert zh["error"] and zh["error"] != _AGENT_ERROR_KEYS[code]
    assert en["error"] and en["error"] != _AGENT_ERROR_KEYS[code]
    assert zh["error"] != t("webui.routes.assistant_agent.agent_rejected", "zh-CN")
    assert en["error"] != t("webui.routes.assistant_agent.agent_rejected", "en")


def test_runtime_session_errors_carry_specific_codes(tmp_path: Path):
    clock = [1000.0]
    rt = _make_runtime(tmp_path, clock)

    # Missing session on disk -> AGENT_SESSION_EXPIRED
    with pytest.raises(ValueError) as missing_exc:
        rt._session("owner-a", "a" * 32)
    assert getattr(missing_exc.value, "code", "") == "AGENT_SESSION_EXPIRED"

    # Create a scoped session for owner-a on project-1
    sess = rt._session("owner-a", "", scope=("creator", "project-1"))
    sid = sess.data["session_id"]

    # Wrong owner -> AGENT_SESSION_SCOPE_MISMATCH
    with pytest.raises(PermissionError) as owner_exc:
        rt._session("owner-b", sid)
    assert getattr(owner_exc.value, "code", "") == "AGENT_SESSION_SCOPE_MISMATCH"

    # Cross-project scope -> AGENT_SESSION_SCOPE_MISMATCH
    with pytest.raises(PermissionError) as scope_exc:
        rt._session("owner-a", sid, scope=("creator", "project-2"))
    assert getattr(scope_exc.value, "code", "") == "AGENT_SESSION_SCOPE_MISMATCH"

    # Expired TTL -> AGENT_SESSION_EXPIRED
    clock[0] += rt.SESSION_TTL + 10
    with pytest.raises(ValueError) as exp_exc:
        rt._session("owner-a", sid, scope=("creator", "project-1"))
    assert getattr(exp_exc.value, "code", "") == "AGENT_SESSION_EXPIRED"


@pytest.mark.asyncio
async def test_runtime_busy_and_stale_approval_carry_specific_codes(tmp_path: Path):
    rt = _make_runtime(tmp_path)
    sess = rt._session("owner-a", "")
    sid = sess.data["session_id"]

    # Locked session -> AGENT_SESSION_BUSY
    async with sess.lock:
        with pytest.raises(ValueError) as busy_exc:
            await rt.run("owner-a", [{"role": "user", "content": "hi"}], "zh-CN", {}, sid, lambda *_: asyncio.sleep(0))
        assert getattr(busy_exc.value, "code", "") == "AGENT_SESSION_BUSY"

    # Non-existent approval confirm -> AGENT_APPROVAL_STALE
    with pytest.raises(ValueError) as stale_exc:
        await rt.confirm("owner-a", sid, "b" * 32, "sha256:" + "0" * 64, True)
    assert getattr(stale_exc.value, "code", "") == "AGENT_APPROVAL_STALE"

    # Resume without paused execution -> AGENT_NO_PAUSED_TASK
    with pytest.raises(ValueError) as resume_exc:
        await rt.resume("owner-a", sid, "b" * 32, "sha256:" + "0" * 64)
    assert getattr(resume_exc.value, "code", "") == "AGENT_NO_PAUSED_TASK"


def test_checkpoint_scope_and_context_errors_carry_specific_codes():
    with pytest.raises(PermissionError) as scope_exc:
        enforce_creator_project_scope(
            "creator_project_write_file",
            "creator",
            {"project_id": "project-other"},
            bound_project_id="project-mine",
        )
    assert getattr(scope_exc.value, "code", "") == "AGENT_PROJECT_SCOPE_MISMATCH"

    with pytest.raises(ValueError) as ctx_exc:
        begin_task(
            {"task_checkpoint": {"goal": "g", "context": {"route": "creator", "project_id": "project-a"}, "reads": {}}},
            {"route": "creator", "project_id": "project-b"},
            continuing=True,
            goal="continue",
        )
    assert getattr(ctx_exc.value, "code", "") == "AGENT_TASK_CONTEXT_CHANGED"
