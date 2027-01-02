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
    assert sandbox_enable_confirmation_required(
        manifest, {"enabled": True}, currently_enabled=True,
    ) is False
    assert sandbox_enable_confirmation_required(manifest, {"enabled": 1}) is False
    assert sandbox_enable_confirmation_required(manifest, {"enabled": "true"}) is False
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

    for changes in (
        {"enabled": True},
        {"enabled": True, "confirm_sandbox": 1},
        {"enabled": True, "confirm_sandbox": "true"},
    ):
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


# ------------------------------------------------- schema default + strict bool


@pytest.mark.asyncio
async def test_update_config_rejects_non_boolean_enabled(tmp_path) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    for bad in (1, 0, "true", "false", None):
        with pytest.raises(ValueError):
            await host.update_config("example-pack", {"enabled": bad})
    assert host.plugins["example-pack"].config.get("enabled") is not True


@pytest.mark.asyncio
async def test_uninstall_bumps_mechanics_revision(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: True)
    await host.update_config(
        "example-pack",
        {"enabled": True, "confirm_sandbox": True},
    )
    rev_before = host.mechanics_revision
    await host.uninstall("example-pack")
    assert host.mechanics_revision > rev_before
    assert "example-pack" not in host.plugins


def test_sandbox_schema_default_true_fails_closed_at_discovery(tmp_path) -> None:
    plugins = tmp_path / "plugins"
    folder = _write_sandbox_pack(plugins)
    schema_path = folder / "config.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    schema["properties"]["enabled"]["default"] = True
    schema_path.write_text(json.dumps(schema), encoding="utf-8")

    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    runtime = host.plugins["example-pack"]
    assert runtime.status == "failed"
    assert runtime.config.get("enabled") is not True


def test_storage_load_config_sandbox_requires_persisted_authorisation(tmp_path) -> None:
    from src.plugin_host.storage import PluginStorage

    storage = PluginStorage(tmp_path / "data", {})
    schema = {
        "type": "object",
        "properties": {"enabled": {"type": "boolean", "default": True}},
    }
    config, _ = storage.load_config("example-pack", schema, sandbox=True)
    assert config["enabled"] is False
    plain, _ = storage.load_config("example-pack", schema)
    assert plain["enabled"] is True

    folder = tmp_path / "data" / "example-pack"
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    config, _ = storage.load_config("example-pack", schema, sandbox=True)
    assert config["enabled"] is True


@pytest.mark.asyncio
async def test_enabled_sandbox_can_save_config_without_second_confirmation(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    folder = _write_sandbox_pack(plugins)
    schema_path = folder / "config.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    schema["properties"]["note"] = {"type": "string", "default": ""}
    schema_path.write_text(json.dumps(schema), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: True)

    await host.update_config("example-pack", {"enabled": True, "confirm_sandbox": True})
    detail = await host.update_config("example-pack", {"enabled": True, "note": "kept"})

    assert detail["enabled"] is True
    assert detail["config"]["note"] == "kept"
    assert "confirm_sandbox" not in host.plugins["example-pack"].config


@pytest.mark.asyncio
async def test_control_plugin_maps_sandbox_gate_errors() -> None:
    class _ControlHost:
        def __init__(self, error: MechanicsRuntimeError) -> None:
            self.error = error

        async def start(self, plugin_id: str, **kwargs) -> None:
            raise self.error

        async def stop(self, plugin_id: str, **kwargs) -> None:
            return None

        async def restart(self, plugin_id: str, **kwargs) -> None:
            raise self.error

    for code in ("mechanics_host_unavailable", "mechanics_enable_confirmation_required"):
        dependencies = plugin_service.PluginLifecycleDependencies(
            plugin_host=_ControlHost(MechanicsRuntimeError(code, "detail")),
            content=None,  # type: ignore[arg-type]
        )
        result = await plugin_service.control_plugin(dependencies, "example-pack", "start")
        assert result["ok"] is False
        assert result["error_code"] == code

    unrelated = plugin_service.PluginLifecycleDependencies(
        plugin_host=_ControlHost(MechanicsRuntimeError("mechanics_guest_error", "x")),
        content=None,  # type: ignore[arg-type]
    )
    with pytest.raises(MechanicsRuntimeError):
        await plugin_service.control_plugin(unrelated, "example-pack", "start")


# --------------------------------------------------------- route HTTP status


class _FakeRouteRequest:
    can_read_body = True

    def __init__(self, api, body=None, plugin_id="example-pack", action="start") -> None:
        self.app = {"api": api}
        self.headers = {"X-TRPG-Confirm": "true"}
        self.method = "POST"
        self.query = {}
        self.match_info = {"plugin_id": plugin_id, "action": action}
        self._body = body if body is not None else {}

    def get(self, key, default=None):
        return {"user_id": "owner"}.get(key, default)

    async def json(self):
        return self._body


class _FakeGateApi:
    def __init__(self, *, result=None, error: MechanicsRuntimeError | None = None) -> None:
        self.result = result
        self.error = error

    async def update_plugin_config(self, plugin_id: str, changes: dict):
        if self.error is not None:
            raise self.error
        return self.result

    async def control_plugin(self, plugin_id: str, action: str):
        if self.error is not None:
            raise self.error
        return self.result


@pytest.mark.asyncio
async def test_plugin_routes_do_not_swallow_gate_rejections_as_200() -> None:
    import json

    from src.webui.routes.plugins import api_plugin_control, api_plugin_config

    for code, expected_status in (
        ("mechanics_enable_confirmation_required", 400),
        ("mechanics_host_unavailable", 503),
    ):
        api = _FakeGateApi(error=MechanicsRuntimeError(code, "detail"))
        config_response = await api_plugin_config(_FakeRouteRequest(api, body={"enabled": True}))
        assert config_response.status == expected_status
        payload = json.loads(config_response.text)
        assert payload["ok"] is False
        assert payload["error_code"] == code

        control_response = await api_plugin_control(_FakeRouteRequest(api, action="start"))
        assert control_response.status == expected_status
        control_payload = json.loads(control_response.text)
        assert control_payload["ok"] is False
        assert control_payload["error_code"] == code

    # A service-level error_payload (ok False) must also leave the 2xx range.
    for code, expected_status in (
        ("mechanics_enable_confirmation_required", 400),
        ("mechanics_host_unavailable", 503),
    ):
        api = _FakeGateApi(result={"ok": False, "error_code": code, "error": "x"})
        response = await api_plugin_config(_FakeRouteRequest(api, body={"enabled": True}))
        assert response.status == expected_status
        control_response = await api_plugin_control(_FakeRouteRequest(api, action="start"))
        assert control_response.status == expected_status


@pytest.mark.asyncio
async def test_force_restart_checks_sandbox_runtime_even_when_disabled(tmp_path, monkeypatch) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: False)

    with pytest.raises(MechanicsRuntimeError) as caught:
        await host.restart("example-pack", require_enabled=False)
    assert caught.value.code == "mechanics_host_unavailable"



@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["start", "restart"])
async def test_disabled_sandbox_requires_enable_confirmation_on_control(tmp_path, monkeypatch, action) -> None:
    plugins = tmp_path / "plugins"
    _write_sandbox_pack(plugins)
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    monkeypatch.setattr("src.plugin_host.host.sandbox_runtime_available", lambda: True)

    with pytest.raises(MechanicsRuntimeError) as caught:
        await getattr(host, action)("example-pack", require_enabled=False)
    assert caught.value.code == "mechanics_enable_confirmation_required"
    assert host.plugins["example-pack"].config["enabled"] is False

    await host.update_config("example-pack", {"enabled": True, "confirm_sandbox": True})
    await getattr(host, action)("example-pack", require_enabled=False)
    assert host.plugins["example-pack"].config["enabled"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["api_plugin_control", "api_plugin_marketplace_update", "api_plugin_uninstall"])
@pytest.mark.parametrize("malformed", [True, False])
async def test_bad_lifecycle_body_does_not_mutate(route, malformed):
    from src.webui.routes import plugins

    class BadRequest(_FakeRouteRequest):
        async def json(self):
            if malformed:
                raise ValueError("bad json")
            return []

    result = await getattr(plugins, route)(BadRequest(object()))
    assert result.status == 400
