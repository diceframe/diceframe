"""Sandbox risk tier, enable confirmation gate and service error mapping (L3c)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from src.localization.messages import has as has_message
from src.plugin_host import PluginHost
from src.plugin_host.mechanics.diagnostics import MechanicsRuntimeError
from src.plugin_host.policy import (
    contribution_permission_blockers,
    plugin_risk_level,
    plugin_update_policy,
    sandbox_confirm_given,
    sandbox_enable_confirmation_required,
)
from src.webui.services import plugins as plugin_service


def _pack_manifest(**extra) -> dict:
    base = {
        "schema_version": 1,
        "id": "example-pack",
        "name": "Example",
        "version": "1.0.0",
        "description": "demo",
        "plugin_type": "content-pack",
    }
    base.update(extra)
    return base


def _mechanics_entry() -> dict:
    return {
        "kind": "mechanics",
        "contribution_id": "core-mechanics",
        "entry": "mechanics/core.wasm",
        "sha256": "sha256:" + "0" * 64,
        "api_version": 1,
        "hooks": ["derive", "resolve"],
        "capabilities": ["rng", "state"],
        "state_schema_version": 1,
    }


def _sandbox_manifest(**extra) -> dict:
    declared = extra.pop("declared_contributions", [_mechanics_entry()])
    manifest = _pack_manifest(
        permissions=["mechanics.execute"],
        declared_contributions=declared,
        **extra,
    )
    return manifest


def _write_sandbox_pack(root: Path, plugin_id: str = "example-pack") -> Path:
    folder = root / plugin_id
    (folder / "mechanics").mkdir(parents=True)
    guest = b"\x00asm\x01\x00\x00\x00"
    (folder / "mechanics" / "core.wasm").write_bytes(guest)
    entry = _mechanics_entry()
    entry["sha256"] = "sha256:" + hashlib.sha256(guest).hexdigest()
    manifest = _pack_manifest(
        id=plugin_id,
        permissions=["mechanics.execute"],
        declared_contributions=[entry],
    )
    (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "config.schema.json").write_text(
        json.dumps({
            "type": "object",
            "properties": {
                "enabled": {"type": "boolean", "default": False, "ui": {"control": "switch"}},
            },
        }),
        encoding="utf-8",
    )
    return folder


def _write_plain_pack(root: Path, plugin_id: str = "plain-pack") -> Path:
    folder = root / plugin_id
    folder.mkdir(parents=True)
    manifest = _pack_manifest(id=plugin_id)
    (folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "config.schema.json").write_text(
        json.dumps({
            "type": "object",
            "properties": {
                "enabled": {"type": "boolean", "default": False, "ui": {"control": "switch"}},
            },
        }),
        encoding="utf-8",
    )
    return folder


# --------------------------------------------------------------- policy tier


def test_plugin_risk_level_keeps_existing_tiers_and_adds_sandbox() -> None:
    assert plugin_risk_level(_pack_manifest(entrypoint=["{python}", "-c", "pass"])) == "unrestricted-process"
    assert plugin_risk_level(_pack_manifest()) == "declarative"
    assert plugin_risk_level(_pack_manifest(plugin_type="mystery")) == "unsupported-runtime"
    assert plugin_risk_level(_sandbox_manifest()) == "sandbox"


def test_plugin_risk_level_entrypoint_wins_over_mechanics() -> None:
    manifest = _sandbox_manifest(entrypoint=["{python}", "-c", "pass"])
    assert plugin_risk_level(manifest) == "unrestricted-process"


def test_plugin_risk_level_fails_safe_for_malformed_mechanics_declaration() -> None:
    broken = _pack_manifest(
        declared_contributions=[{"kind": "mechanics", "contribution_id": "BAD ID"}],
    )
    assert plugin_risk_level(broken) == "sandbox"
    assert plugin_update_policy(broken) == "notify"


def test_plugin_update_policy_sandbox_and_static() -> None:
    assert plugin_update_policy(_sandbox_manifest()) == "notify"
    assert plugin_update_policy(_pack_manifest()) == "automatic"


def test_sandbox_helpers_require_literal_true() -> None:
    manifest = _sandbox_manifest()
    assert sandbox_enable_confirmation_required(manifest, {"enabled": True}) is True
    assert sandbox_enable_confirmation_required(manifest, {"enabled": False}) is False
    assert sandbox_enable_confirmation_required(_pack_manifest(), {"enabled": True}) is False
    assert sandbox_confirm_given({"confirm_sandbox": True}) is True
    assert sandbox_confirm_given({"confirm_sandbox": 1}) is False
    assert sandbox_confirm_given({"confirm_sandbox": "true"}) is False
    assert sandbox_confirm_given({}) is False


def test_contribution_permission_blocker_still_applies() -> None:
    missing_permission = _pack_manifest(
        permissions=["content.read"],
        declared_contributions=[_mechanics_entry()],
    )
    assert contribution_permission_blockers(missing_permission) == (
        "mechanics_permission_required",
    )
    with_permission = _sandbox_manifest()
    assert contribution_permission_blockers(with_permission) == ()


# ---------------------------------------------------------------- host gate


@pytest.mark.asyncio
async def test_update_config_sandbox_requires_confirmation_and_keeps_state(tmp_path) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    for changes in ({"enabled": True}, {"enabled": True, "confirm_sandbox": 1}):
        with pytest.raises(MechanicsRuntimeError) as caught:
            await host.update_config("example-pack", changes)
        assert caught.value.code == "mechanics_enable_confirmation_required"
    runtime = host.plugins["example-pack"]
    assert runtime.config.get("enabled") is not True
    assert "confirm_sandbox" not in runtime.config


@pytest.mark.asyncio
async def test_update_config_sandbox_missing_wasmtime_fails_closed(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: False)

    with pytest.raises(MechanicsRuntimeError) as caught:
        await host.update_config("example-pack", {"enabled": True, "confirm_sandbox": True})
    assert caught.value.code == "mechanics_host_unavailable"
    assert host.plugins["example-pack"].config.get("enabled") is not True


@pytest.mark.asyncio
async def test_update_config_sandbox_confirmed_enables_and_drops_confirm_flag(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: True)

    detail = await host.update_config("example-pack", {"enabled": True, "confirm_sandbox": True})

    assert detail["enabled"] is True
    assert detail["risk_level"] == "sandbox"
    assert detail["trust_tier"] == "sandbox"
    runtime = host.plugins["example-pack"]
    assert "confirm_sandbox" not in runtime.config
    persisted = json.loads((tmp_path / "data" / "example-pack" / "config.json").read_text(encoding="utf-8"))
    assert persisted.get("enabled") is True
    assert "confirm_sandbox" not in persisted


@pytest.mark.asyncio
async def test_disable_sandbox_needs_no_confirmation_or_wasmtime(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    host.plugins["example-pack"].config["enabled"] = True
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: False)

    detail = await host.update_config("example-pack", {"enabled": False})
    assert detail["enabled"] is False


@pytest.mark.asyncio
async def test_plain_pack_enable_is_unchanged_without_wasmtime(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    _write_plain_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: False)

    detail = await host.update_config("plain-pack", {"enabled": True})
    assert detail["enabled"] is True
    assert detail["risk_level"] == "declarative"


@pytest.mark.asyncio
async def test_start_and_restart_reject_sandbox_without_wasmtime(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    host.plugins["example-pack"].config["enabled"] = True
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: False)

    with pytest.raises(MechanicsRuntimeError) as caught:
        await host.start("example-pack")
    assert caught.value.code == "mechanics_host_unavailable"
    with pytest.raises(MechanicsRuntimeError) as caught:
        await host.restart("example-pack")
    assert caught.value.code == "mechanics_host_unavailable"


@pytest.mark.asyncio
async def test_start_enabled_marks_sandbox_failed_without_wasmtime(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    host.plugins["example-pack"].config["enabled"] = True
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: False)

    await host.start_enabled()

    runtime = host.plugins["example-pack"]
    assert runtime.status == "failed"
    assert runtime.error


# ------------------------------------------------------- service error mapping


class _RaisingHost:
    def __init__(self, error: MechanicsRuntimeError) -> None:
        self.error = error

    async def update_config(self, plugin_id: str, changes: dict) -> dict:
        raise self.error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code",
    ["mechanics_enable_confirmation_required", "mechanics_host_unavailable"],
)
async def test_plugin_service_maps_gate_codes_to_error_payload(code: str) -> None:
    dependencies = plugin_service.PluginLifecycleDependencies(
        plugin_host=_RaisingHost(MechanicsRuntimeError(code, "detail")),
        content=None,  # type: ignore[arg-type]
    )
    result = await plugin_service.update_plugin_config(
        dependencies, "example-pack", {"enabled": True},
    )
    assert result["ok"] is False
    assert result["error_code"] == code
    assert result["error"]


@pytest.mark.asyncio
async def test_plugin_service_reraises_unrelated_mechanics_errors() -> None:
    dependencies = plugin_service.PluginLifecycleDependencies(
        plugin_host=_RaisingHost(MechanicsRuntimeError("mechanics_guest_error", "x")),
        content=None,  # type: ignore[arg-type]
    )
    with pytest.raises(MechanicsRuntimeError):
        await plugin_service.update_plugin_config(dependencies, "example-pack", {"enabled": True})


def test_gate_error_messages_exist_in_both_languages() -> None:
    for code in ("mechanics_enable_confirmation_required", "mechanics_host_unavailable"):
        for language in ("en", "zh-CN"):
            assert has_message(f"webui.services.plugins.{code}", language)
            assert has_message(f"plugin_host.host.{code}", language)
    for language in ("en", "zh-CN"):
        text = has_message("plugin_host.host.permission_mechanics_execute", language)
        assert text is True
