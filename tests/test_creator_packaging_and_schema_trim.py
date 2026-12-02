"""Tests for PR-3: human-readable packaging diagnostics and creator route schema trimming."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.creator.projects import CreatorProjectStore
from src.plugin_host.storage import PluginStorage
from src.webui.services.assistant_agent import _initial_loaded_tools
from src.webui.services.assistant_agent_contracts import AgentTool


def test_missing_config_schema_raises_clean_error_without_host_temp_path(tmp_path: Path) -> None:
    storage = PluginStorage(tmp_path / "plugins", {})
    plugin_dir = tmp_path / "sample-pack"
    plugin_dir.mkdir()
    (plugin_dir / "plugin.json").write_text(
        json.dumps({
            "schema_version": 1,
            "id": "sample-pack",
            "name": "Sample Pack",
            "version": "1.0.0",
            "plugin_type": "content-pack",
        }),
        encoding="utf-8",
    )

    with pytest.raises(ValueError) as exc_info:
        storage.load_runtime(plugin_dir, require_directory_match=True)

    msg = str(exc_info.value)
    assert "config.schema.json" in msg
    assert str(tmp_path) not in msg
    assert "plugin-validate-" not in msg


def test_creator_validate_emits_structured_fix_diagnostic_for_missing_config_schema(tmp_path: Path) -> None:
    storage = PluginStorage(tmp_path / "plugins", {})

    def checker(payload: bytes) -> list[str]:
        def _validate(directory: Path, _manifest: dict) -> list[str]:
            storage.load_runtime(directory, require_directory_match=True)
            return []
        return list(storage.validate_package(payload, _validate))

    store = CreatorProjectStore(tmp_path / "creator", package_checker=checker)
    created = store.create("owner-1", "Test Pack")["project"]
    store.update(
        "owner-1",
        created["id"],
        expected_revision=created["revision"],
        files={
            "plugin.json": json.dumps({
                "schema_version": 1,
                "id": "test-pack",
                "name": "Test Pack",
                "version": "1.0.0",
                "plugin_type": "content-pack",
            }),
        },
        remove=["config.schema.json"],
    )

    report = store.validate("owner-1", created["id"])
    assert report["installable"] is False
    assert report["package_check"]["ok"] is False
    assert all("plugin-validate-" not in err for err in report["package_check"]["errors"])
    diags = report.get("diagnostics") or []
    schema_diag = next((d for d in diags if d.get("code") == "plugin_config_schema_missing"), None)
    assert schema_diag is not None
    assert schema_diag["fix_action"] == "create_empty_config_schema"
    assert schema_diag["target_path"] == "config.schema.json"


def test_creator_validate_blocks_unsafe_config_schema_fix_target(tmp_path: Path) -> None:
    store = CreatorProjectStore(
        tmp_path / "creator",
        package_checker=lambda _payload: ["Missing ../outside.json"],
    )
    created = store.create("owner-1", "Unsafe Schema Pack")["project"]
    store.update(
        "owner-1",
        created["id"],
        expected_revision=created["revision"],
        files={
            "plugin.json": json.dumps({
                "schema_version": 1,
                "id": "unsafe-pack",
                "name": "Unsafe Pack",
                "version": "1.0.0",
                "plugin_type": "content-pack",
                "config_schema": "../outside.json",
            }),
        },
        remove=["config.schema.json"],
    )

    report = store.validate("owner-1", created["id"])
    assert report["installable"] is False
    diags = report.get("diagnostics") or []
    assert diags
    assert all(d.get("fix_action") != "create_empty_config_schema" for d in diags)
    assert all(d.get("code") == "package_validation_error" for d in diags)


def test_creator_route_trims_unrelated_global_application_tools() -> None:
    tools = [
        AgentTool("navigate", "nav", {"type": "object", "properties": {}}, lambda a, o: {}, domain="application"),
        AgentTool("read_catalog", "cat", {"type": "object", "properties": {}}, lambda a, o: {}, domain="application"),
        AgentTool("create_game", "game", {"type": "object", "properties": {}}, lambda a, o: {}, domain="application"),
        AgentTool("submit_action", "act", {"type": "object", "properties": {}}, lambda a, o: {}, domain="application"),
        AgentTool("set_plugin_enabled", "plg", {"type": "object", "properties": {}}, lambda a, o: {}, domain="application"),
        AgentTool("creator_project_read", "read", {"type": "object", "properties": {}}, lambda a, o: {}, domain="creator"),
    ]
    loaded_creator = _initial_loaded_tools(tools, "creator", {"creator"})
    assert "navigate" in loaded_creator
    assert "read_catalog" in loaded_creator
    assert "creator_project_read" in loaded_creator
    assert "search_capabilities" in loaded_creator
    assert "describe_capability" in loaded_creator
    assert "create_game" not in loaded_creator
    assert "submit_action" not in loaded_creator
    assert "set_plugin_enabled" not in loaded_creator

    loaded_play = _initial_loaded_tools(tools, "play", {"games"})
    assert "create_game" in loaded_play
    assert "submit_action" in loaded_play
    assert "creator_project_read" not in loaded_play
