"""Focused unit tests for PluginHost collaborator boundaries and invariants."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

import src.plugin_host.host as host_module
from src.plugin_host.auth import PluginApiAuth
from src.plugin_host.host import PluginHost
from src.plugin_host.installer import PluginInstaller
from src.plugin_host.models import PluginRuntime
from src.plugin_host.requirements import (
    find_dependency_cycles,
    topological_order,
    validate_discovered_dependencies,
    validate_plugin_replacement,
)
from src.plugin_host.storage import PluginStorage
from src.plugin_host.supervisor import PluginProcessSupervisor


def _make_content_pack_zip(
    plugin_id: str,
    *,
    version: str = "1.0.0",
    requires: dict[str, Any] | None = None,
    extra_files: dict[str, str] | None = None,
) -> bytes:
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": plugin_id,
        "version": version,
        "description": f"test package {plugin_id}",
        "plugin_type": "content-pack",
        "config_schema": "config.schema.json",
    }
    if requires is not None:
        manifest["requires"] = requires
    schema = {
        "type": "object",
        "properties": {
            "enabled": {"type": "boolean", "default": True},
        },
    }
    files: dict[str, str | bytes] = {
        "plugin.json": json.dumps(manifest, ensure_ascii=False),
        "config.schema.json": json.dumps(schema, ensure_ascii=False),
    }
    if extra_files:
        files.update(extra_files)
    return PluginHost.package_files(plugin_id, files)


def _write_plugin_dir(
    plugins_dir: Path,
    plugin_id: str,
    manifest: dict[str, Any],
    schema: dict[str, Any],
) -> Path:
    plugin_dir = plugins_dir / plugin_id
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
    return plugin_dir


def test_plugin_host_wires_expected_collaborators(tmp_path: Path) -> None:
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    assert isinstance(host._auth, PluginApiAuth)
    assert isinstance(host._storage, PluginStorage)
    assert isinstance(host._supervisor, PluginProcessSupervisor)
    assert isinstance(host._installer, PluginInstaller)
    assert host._auth._api_tokens is host._api_tokens


def test_plugin_api_auth_enforces_http_permission_and_revocation(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    manifest = {
        "schema_version": 1,
        "id": "bot-alpha",
        "name": "Bot Alpha",
        "version": "1.0.0",
        "description": "test",
        "plugin_type": "channel-adapter",
        "entrypoint": ["{python}", "-m", "noop"],
        "permissions": ["process.spawn", "plugin.data", "diceframe.http", "plugin.config"],
        "config_schema": "config.schema.json",
    }
    schema = {
        "type": "object",
        "properties": {"enabled": {"type": "boolean", "default": True}},
    }
    plugin_dir = _write_plugin_dir(plugins_dir, "bot-alpha", manifest, schema)

    host = PluginHost(plugins_dir, data_dir)
    host.discover()
    token = host._plugin_api_token("bot-alpha")
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()

    assert host.authenticate_api_token(token) is not None
    assert host.api_token_active("bot-alpha", digest) is True

    # Disabling the plugin revokes active stream continuation.
    host.plugins["bot-alpha"].config["enabled"] = False
    assert host.api_token_active("bot-alpha", digest) is False

    # Re-enabling without diceframe.http permission must reject both auth & stream.
    host.plugins["bot-alpha"].config["enabled"] = True
    host.plugins["bot-alpha"].manifest["permissions"] = ["process.spawn", "plugin.data", "plugin.config"]
    assert host.authenticate_api_token(token) is None
    assert host.api_token_active("bot-alpha", digest) is False
    assert plugin_dir.exists()


def test_storage_preserves_masked_secrets_and_rejects_schema_traversal(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    manifest = {
        "schema_version": 1,
        "id": "secret-pack",
        "name": "Secret Pack",
        "version": "1.0.0",
        "description": "test",
        "plugin_type": "content-pack",
        "config_schema": "config.schema.json",
    }
    schema = {
        "type": "object",
        "properties": {
            "enabled": {"type": "boolean", "default": True},
            "api_key": {"type": "string", "ui": {"control": "secret"}},
        },
    }
    _write_plugin_dir(plugins_dir, "secret-pack", manifest, schema)
    host = PluginHost(plugins_dir, data_dir)
    host.discover()

    runtime = host.plugins["secret-pack"]
    host._storage.apply_config_changes("secret-pack", runtime, {"api_key": "super-secret-1234"})
    assert runtime.secrets["api_key"] == "super-secret-1234"

    # Saving the public masked object must not overwrite the real secret.
    host._storage.apply_config_changes(
        "secret-pack",
        runtime,
        {"api_key": {"configured": True, "masked": "***1234"}},
    )
    assert runtime.secrets["api_key"] == "super-secret-1234"

    # Path traversal in config_schema must be rejected by PluginStorage.load_runtime.
    bad_dir = plugins_dir / "bad-pack"
    bad_dir.mkdir(parents=True, exist_ok=True)
    (bad_dir / "plugin.json").write_text(
        json.dumps({**manifest, "id": "bad-pack", "config_schema": "../outside.json"}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        host._storage.load_runtime(bad_dir)


def test_storage_backfill_install_receipt_fails_closed_on_digest_mismatch(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    manifest = {
        "schema_version": 1,
        "id": "pack-check",
        "name": "Pack Check",
        "version": "1.0.0",
        "description": "test",
        "plugin_type": "content-pack",
        "config_schema": "config.schema.json",
    }
    schema = {"type": "object", "properties": {"enabled": {"type": "boolean", "default": True}}}
    plugin_dir = _write_plugin_dir(plugins_dir, "pack-check", manifest, schema)
    storage = PluginStorage(data_dir, {})

    tampered_receipt = {
        "manifest": {**manifest, "version": "2.0.0"},
        "artifact_hash": "deadbeef",
        "source": "zip",
    }
    with pytest.raises(ValueError, match="target manifest mismatch"):
        storage.backfill_install_receipt("pack-check", tampered_receipt, plugin_dir)


def test_requirements_cycle_detection_topological_order_and_replacement_guard(tmp_path: Path) -> None:
    graph = {"a": ["b"], "b": ["c"], "c": []}
    assert find_dependency_cycles(graph) == set()
    assert topological_order(graph) == ["c", "b", "a"]

    cyclic = {"a": ["b"], "b": ["a"], "c": []}
    assert find_dependency_cycles(cyclic) == {"a", "b"}
    assert topological_order(cyclic) == []

    base_rt = PluginRuntime(
        {"id": "base-pack", "version": "2.0.0", "plugin_type": "content-pack"},
        {"type": "object", "properties": {}},
        tmp_path / "base-pack",
        status="active",
    )
    child_rt = PluginRuntime(
        {
            "id": "child-pack",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "requires": {"plugins": [{"id": "base-pack", "minimum_version": "2.0.0"}]},
        },
        {"type": "object", "properties": {}},
        tmp_path / "child-pack",
        status="active",
    )
    plugins = {"base-pack": base_rt, "child-pack": child_rt}
    validate_discovered_dependencies(plugins)
    assert child_rt.status == "active"

    # Downgrading base-pack below child-pack's minimum_version must be rejected.
    with pytest.raises(ValueError, match="would break dependency"):
        validate_plugin_replacement("base-pack", {"id": "base-pack", "version": "1.5.0"}, plugins)


@pytest.mark.asyncio
async def test_installer_enforces_bound_save_guard_and_rolls_back_failed_upgrade(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    guard_calls: list[tuple[str, str]] = []
    block_mutations = False

    def guard(plugin_id: str, action: str) -> None:
        guard_calls.append((plugin_id, action))
        if block_mutations:
            raise ValueError(f"blocked by bound save: {plugin_id} ({action})")

    host = PluginHost(plugins_dir, data_dir, content_module_guard=guard)
    v1_zip = _make_content_pack_zip("mod-pack", version="1.0.0", extra_files={"marker.txt": "v1"})
    v2_zip = _make_content_pack_zip("mod-pack", version="2.0.0", extra_files={"marker.txt": "v2"})

    await host.install_from_zip(v1_zip)
    assert (plugins_dir / "mod-pack" / "marker.txt").read_text(encoding="utf-8") == "v1"

    # Guard blocks both overwrite and uninstall before mutating disk.
    block_mutations = True
    with pytest.raises(ValueError, match="blocked by bound save"):
        await host.install_from_zip(v2_zip, overwrite=True)
    with pytest.raises(ValueError, match="blocked by bound save"):
        await host.uninstall("mod-pack")
    assert ("mod-pack", "overwrite") in guard_calls
    assert ("mod-pack", "uninstall") in guard_calls
    assert (plugins_dir / "mod-pack" / "marker.txt").read_text(encoding="utf-8") == "v1"

    # Simulate rename failure when publishing staging -> target; rollback must restore v1.
    block_mutations = False
    original_rename = host_module._rename_dir_with_retry
    rename_count = 0

    async def fail_publish_rename(src: Path, dst: Path, **kwargs: Any) -> None:
        nonlocal rename_count
        rename_count += 1
        if rename_count == 2:
            raise OSError("simulated publish rename failure")
        await original_rename(src, dst, **kwargs)

    monkeypatch.setattr(host_module, "_rename_dir_with_retry", fail_publish_rename)
    with pytest.raises(OSError, match="simulated publish rename failure"):
        await host.install_from_zip(v2_zip, overwrite=True)

    assert (plugins_dir / "mod-pack" / "marker.txt").read_text(encoding="utf-8") == "v1"
    assert host.plugins["mod-pack"].manifest["version"] == "1.0.0"


@pytest.mark.asyncio
async def test_supervisor_keeps_ruleset_runtime_declarative_without_spawning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    manifest = {
        "schema_version": 1,
        "id": "ext-rules",
        "name": "External Rules",
        "version": "1.0.0",
        "description": "ruleset runtime",
        "plugin_type": "ruleset-runtime",
        "entrypoint": ["{python}", "-m", "fake_runtime"],
        "permissions": ["process.spawn", "plugin.data", "plugin.config", "ruleset.execute"],
        "ruleset_runtime": {
            "runtime_id": "ext-v1",
            "runtime_version": 1,
            "capabilities": {},
            "timeout_seconds": 5.0,
        },
        "config_schema": "config.schema.json",
    }
    schema = {"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}
    _write_plugin_dir(plugins_dir, "ext-rules", manifest, schema)

    host = PluginHost(plugins_dir, data_dir)
    listener_calls: list[str] = []
    host.set_ruleset_runtime_listener(lambda: listener_calls.append("synced"))
    host.discover()

    async def forbid_spawn(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("PluginProcessSupervisor must never spawn ruleset-runtime processes")

    monkeypatch.setattr("asyncio.create_subprocess_exec", forbid_spawn)

    await host.start("ext-rules", require_enabled=False)
    runtime = host.plugins["ext-rules"]
    assert runtime.status == "active"
    assert runtime.process is None
    assert runtime.rpc_client is None
    assert host.public_detail("ext-rules")["running"] is True
    assert len(listener_calls) >= 2  # discover + start
