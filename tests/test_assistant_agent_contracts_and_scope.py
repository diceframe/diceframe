"""Regression tests for DF Agent contract decoupling and session scope isolation."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from src.application_actions import ApplicationAction, _digest as core_digest
from src.webui.services import (
    assistant_agent,
    assistant_agent_application,
    assistant_agent_contracts,
    assistant_agent_knowledge,
)
from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime
from src.webui.services.assistant_agent_framework import _bound_history

ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = ROOT / "src" / "webui" / "services"


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                modules.add(node.module)
                for alias in node.names:
                    modules.add(f"{node.module}.{alias.name}")
    return modules


def test_agent_tool_modules_do_not_import_agent_runtime() -> None:
    """Tool/adapter modules must depend on assistant_agent_contracts, never assistant_agent."""
    tool_modules = (
        "assistant_agent_contracts.py",
        "assistant_agent_application.py",
        "assistant_agent_knowledge.py",
        "assistant_authoring.py",
        "assistant_game_lorebook_tools.py",
        "assistant_gameplay_tools.py",
        "assistant_library_tools.py",
        "assistant_recovery_tools.py",
        "assistant_settings_tools.py",
        "assistant_world_tools.py",
        "content_metadata_recovery.py",
        "content_recovery.py",
        "ui_actions.py",
    )
    violations: list[str] = []
    for filename in tool_modules:
        imports = _imported_modules(SERVICES_DIR / filename)
        if "src.webui.services.assistant_agent" in imports or any(
            mod.startswith("src.webui.services.assistant_agent.") for mod in imports
        ):
            violations.append(filename)
    assert not violations, f"Reverse imports of assistant_agent found in: {violations}"


def test_content_recovery_modules_do_not_import_assistant_services() -> None:
    """Content recovery services must import _digest from src.application_actions, never assistant_* services."""
    for filename in ("content_recovery.py", "content_metadata_recovery.py"):
        imports = _imported_modules(SERVICES_DIR / filename)
        assistant_imports = [
            mod for mod in sorted(imports)
            if mod.startswith("src.webui.services.assistant_")
        ]
        assert not assistant_imports, f"{filename} must not import assistant services: {assistant_imports}"


def test_agent_contracts_is_pure_leaf_module() -> None:
    """assistant_agent_contracts must not depend on runtime, framework, or tool adapters."""
    imports = _imported_modules(SERVICES_DIR / "assistant_agent_contracts.py")
    forbidden = (
        "src.webui.services.assistant_agent",
        "src.webui.services.assistant_agent_application",
        "src.webui.services.assistant_agent_framework",
        "src.webui.services.assistant_agent_knowledge",
    )
    for mod in forbidden:
        assert mod not in imports, f"assistant_agent_contracts must not import {mod}"


def test_agent_contract_reexports_preserve_compatibility() -> None:
    assert assistant_agent.AgentTool is assistant_agent_contracts.AgentTool is ApplicationAction
    assert assistant_agent._digest is assistant_agent_contracts._digest is core_digest
    assert assistant_agent.safe_data is assistant_agent_contracts.safe_data
    assert assistant_agent_application.obj is assistant_agent_contracts.obj
    assert assistant_agent_application.string is assistant_agent_contracts.string
    assert callable(assistant_agent_knowledge.documentation_tool)


def test_safe_data_redacts_credentials_and_preserves_budget_fields() -> None:
    cleaned = assistant_agent_contracts.safe_data({
        "api_key": "sk-secret",
        "authorization": "Bearer secret",
        "password": "hunter2",
        "max_tokens": 4096,
        "total_tokens": 1200,
        "assistant_agent_task_max_tokens": 50000,
        "token_budget": 10000,
        "nested": [{"secret_key": "nope", "ok": True}],
    })
    assert "api_key" not in cleaned
    assert "authorization" not in cleaned
    assert "password" not in cleaned
    assert cleaned["max_tokens"] == 4096
    assert cleaned["total_tokens"] == 1200
    assert cleaned["assistant_agent_task_max_tokens"] == 50000
    assert cleaned["token_budget"] == 10000
    assert cleaned["nested"] == [{"ok": True}]


@pytest.mark.asyncio
async def test_agent_runtime_isolates_project_global_and_owner_sessions(tmp_path: Path) -> None:
    async def mutate_tool(args, owner):
        return {"ok": True, "book_id": args["book_id"], "enabled": args["enabled"], "owner": owner}

    tool = assistant_agent_contracts.AgentTool(
        "set_lorebook_enabled",
        "Toggle lorebook enabled state",
        assistant_agent_contracts.obj(
            {
                "book_id": assistant_agent_contracts.string(64, minimum=1),
                "enabled": {"type": "boolean"},
            },
            ("book_id", "enabled"),
        ),
        mutate_tool,
        mutation=True,
        domain="lorebook",
    )
    runtime = AgentRuntime(AgentDependencies(
        llm_client=lambda: None,
        configuration_error=lambda _lang: None,
        tools=(tool,),
        storage_dir=tmp_path / "sessions",
    ))

    # Plan in session A and session B separately.
    plan_a = await runtime.plan("owner-1", "set_lorebook_enabled", {"book_id": "book-a", "enabled": True})
    plan_b = await runtime.plan("owner-1", "set_lorebook_enabled", {"book_id": "book-b", "enabled": False})
    sid_a = plan_a["session_id"]
    sid_b = plan_b["session_id"]
    assert sid_a != sid_b

    # Cancelling session A must not affect session B's pending approval.
    cancelled = runtime.cancel("owner-1", sid_a)
    assert cancelled["ok"] is True
    assert runtime.snapshot("owner-1", sid_a)["pending"] is None
    snap_b = runtime.snapshot("owner-1", sid_b)
    assert snap_b["pending"] is not None
    assert snap_b["pending"]["arguments"] == {"book_id": "book-b", "enabled": False}

    # Another owner cannot inspect, cancel, or confirm owner-1's session.
    with pytest.raises(PermissionError):
        runtime.snapshot("owner-2", sid_b)
    with pytest.raises(PermissionError):
        runtime.cancel("owner-2", sid_b)
    with pytest.raises(PermissionError):
        await runtime.confirm(
            "owner-2",
            sid_b,
            snap_b["pending"]["approval_id"],
            snap_b["pending"]["plan_digest"],
            True,
        )

    # Approving session B succeeds and leaves session A untouched.
    confirmed = await runtime.confirm(
        "owner-1",
        sid_b,
        snap_b["pending"]["approval_id"],
        snap_b["pending"]["plan_digest"],
        True,
    )
    assert confirmed["ok"] is True
    assert confirmed["result"] == {"ok": True, "book_id": "book-b", "enabled": False, "owner": "owner-1"}
    assert runtime.snapshot("owner-1", sid_a)["status"] == "cancelled"


@pytest.mark.asyncio
async def test_agent_runtime_rejects_cross_project_session_reuse(tmp_path: Path) -> None:
    runtime = AgentRuntime(AgentDependencies(
        llm_client=lambda: None,
        configuration_error=lambda _lang: None,
        tools=(),
        storage_dir=tmp_path / "sessions",
    ))

    async def drive(text: str, context: dict, session_id: str = "") -> str:
        events: list[tuple[str, dict]] = []

        async def emit(event, payload):
            events.append((event, payload))

        await runtime.run("owner-1", [{"role": "user", "content": text}], "en", context, session_id, emit)
        return next(payload["session_id"] for event, payload in events if event == "session")

    sid_a = await drive("project a task", {"route": "creator", "project_id": "project-a"})
    assert "project a task" in [turn["content"] for turn in runtime.snapshot("owner-1", sid_a)["memory"]]

    # Reusing project A's session while naming project B must fail closed and
    # must not merge project B's turn into project A's server memory.
    with pytest.raises(PermissionError):
        await drive("project b task", {"route": "creator", "project_id": "project-b"}, sid_a)
    memory_a = [turn["content"] for turn in runtime.snapshot("owner-1", sid_a)["memory"]]
    assert "project a task" in memory_a
    assert "project b task" not in memory_a

    # Global and creator scopes never share a session either.
    sid_global = await drive("global task", {"route": "play"})
    with pytest.raises(PermissionError):
        await drive("creator task", {"route": "creator", "project_id": "project-a"}, sid_global)
    with pytest.raises(PermissionError):
        await drive("global task", {"route": "play"}, sid_a)

    # The creator project-list view makes no project claim, so it may continue
    # the project session (existing behaviour) without being rebound to it.
    await drive("list projects", {"route": "creator"}, sid_a)
    memory_a = [turn["content"] for turn in runtime.snapshot("owner-1", sid_a)["memory"]]
    assert "list projects" in memory_a
    assert "project b task" not in memory_a


def test_bound_history_preserves_first_and_recent_messages_within_budget() -> None:
    history = [
        {"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "initial task"}]},
        *[
            {"kind": "response", "parts": [{"part_kind": "text", "content": f"step-{i}-" + ("x" * 1200)}]}
            for i in range(80)
        ],
    ]
    bounded = _bound_history(history)
    assert bounded[0]["parts"][0]["content"] == "initial task"
    assert bounded[-1]["parts"][0]["content"].startswith("step-79-")
    assert len(bounded) < len(history)


def test_assistant_agent_memory_is_pure_leaf_and_reexported() -> None:
    from src.webui.services import assistant_agent_memory

    imports = _imported_modules(SERVICES_DIR / "assistant_agent_memory.py")
    assert not any(mod.startswith("src.") for mod in imports), (
        f"assistant_agent_memory must stay a pure leaf module, got: {sorted(imports)}"
    )
    for name in (
        "MEMORY_LIMIT",
        "MEMORY_RECENT",
        "MEMORY_BOOTSTRAP",
        "_bounded_conversation",
        "_bounded_observation",
        "_creator_project_card",
        "_memory_turn",
        "_merge_memory",
        "_scope_conflict",
        "_session_scope",
    ):
        assert getattr(assistant_agent, name) is getattr(assistant_agent_memory, name)
    assert callable(assistant_agent._memory_conversation)


def test_assistant_routes_and_services_participate_in_zero_import_cycles() -> None:
    import scripts.audit_architecture as aa

    paths = sorted((aa.ROOT / "src").rglob("*.py"))
    modules = {aa._module_name(p) for p in paths}
    graph = {aa._module_name(p): aa._imports(p, aa._module_name(p), modules) for p in paths}
    assistant_cycles = [
        sorted(cycle)
        for cycle in aa.import_cycles(graph)
        if any("assistant" in mod for mod in cycle)
    ]
    assert assistant_cycles == [], f"Assistant modules must not be in any import cycle: {assistant_cycles}"

