"""Tests for built-in vs user plugin version precedence, downgrade guard, and rollback."""

from __future__ import annotations

import asyncio
import io
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from src.plugin_host import PluginHost
from src.plugin_host.requirements import compare_plugin_versions, is_newer_plugin_version
from tests.plugin_host_common import write_plugin


def _zip_bytes(
    plugin_id: str,
    *,
    version: str,
    manifest_extra: dict[str, Any] | None = None,
    files: dict[str, str] | None = None,
) -> bytes:
    buf = io.BytesIO()
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": "Demo",
        "version": version,
        "description": "demo",
        "plugin_type": "channel-adapter",
        "entrypoint": ["{python}", "-c", "pass"],
        "config_schema": "config.schema.json",
    }
    if manifest_extra:
        manifest.update(manifest_extra)
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(f"{plugin_id}/plugin.json", json.dumps(manifest))
        archive.writestr(
            f"{plugin_id}/config.schema.json",
            json.dumps({
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean", "default": False, "ui": {"control": "switch"}},
                },
            }),
        )
        for rel, content in (files or {}).items():
            archive.writestr(f"{plugin_id}/{rel}", content)
    return buf.getvalue()


def test_compare_plugin_versions_semantics() -> None:
    assert compare_plugin_versions("1.7", "1.7.0") == 0
    assert compare_plugin_versions("v1.7.0", "1.7.0") == 0
    assert compare_plugin_versions("1.7.0", "1.6.9") == 1
    assert compare_plugin_versions("1.5.0", "1.7.0") == -1
    assert compare_plugin_versions("1.7.0-beta.1", "1.7.0") == -1
    assert compare_plugin_versions("1.7.0", "1.7.0-rc.1") == 1
    assert compare_plugin_versions("1.7.0-alpha.2", "1.7.0-alpha.10") == -1
    assert compare_plugin_versions("1.7.0+build.1", "1.7.0+build.2") == 0
    assert compare_plugin_versions("", "1.0.0") is None
    assert compare_plugin_versions("not-a-version", "1.0.0") is None
    assert compare_plugin_versions("1.².0", "1.0.0") is None
    assert compare_plugin_versions("vv1.0.0", "1.0.0") is None
    assert is_newer_plugin_version("1.7.0", "1.5.0") is True
    assert is_newer_plugin_version("1.5.0", "1.5.0") is False
    assert is_newer_plugin_version("1.1.0", "1.5.0") is False


def test_discover_prefers_newer_or_equal_builtin_over_stale_user_override(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"

    write_plugin(builtin, "qq-napcat", manifest_extra={"version": "1.7.0"})
    write_plugin(user, "qq-napcat", manifest_extra={"version": "1.1.0"})
    # Simulate a stale install receipt left by the old 1.1.0 user package.
    host = PluginHost(user, data, builtin_dir=builtin)
    host._save_install_receipt("qq-napcat", {"id": "qq-napcat", "version": "1.1.0"}, source="zip")

    details = host.discover()
    detail = next(item for item in details if item["id"] == "qq-napcat")
    assert host.plugins["qq-napcat"].source == "builtin"
    assert host.plugins["qq-napcat"].manifest["version"] == "1.7.0"
    assert host.plugins["qq-napcat"].status != "failed"
    assert host.plugins["qq-napcat"].user_override_superseded is True
    assert detail["source"] == "builtin"
    assert detail["has_builtin"] is True
    assert detail["builtin_version"] == "1.7.0"


def test_discover_prefers_builtin_when_versions_are_equal(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "shared", manifest_extra={"version": "1.7.0"})
    write_plugin(user, "shared", manifest_extra={"version": "1.7.0"})

    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()
    assert host.plugins["shared"].source == "builtin"
    assert host.plugins["shared"].user_override_superseded is True


def test_discover_ignores_incompatible_newer_user_override_over_compatible_builtin(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "shared", manifest_extra={"version": "1.5.0", "min_app_version": "1.0.0"})
    write_plugin(user, "shared", manifest_extra={"version": "2.0.0", "min_app_version": "99.0.0"})

    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()
    assert host.plugins["shared"].source == "builtin"
    assert host.plugins["shared"].manifest["version"] == "1.5.0"


def test_discover_fails_closed_when_newer_user_override_manifest_is_tampered(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"
    write_plugin(builtin, "shared", manifest_extra={"version": "1.5.0"})
    write_plugin(user, "shared", manifest_extra={"version": "1.7.0"})

    host = PluginHost(user, data, builtin_dir=builtin)
    host._save_install_receipt("shared", {"id": "shared", "version": "1.7.0", "tampered": True}, source="zip")
    host.discover()
    assert host.plugins["shared"].source == "user"
    assert host.plugins["shared"].status == "failed"
    assert "digest mismatch" in host.plugins["shared"].error


def test_discover_keeps_newer_builtin_healthy_even_if_stale_user_override_is_tampered(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"
    write_plugin(builtin, "shared", manifest_extra={"version": "1.7.0"})
    write_plugin(user, "shared", manifest_extra={"version": "1.1.0"})

    host = PluginHost(user, data, builtin_dir=builtin)
    host._save_install_receipt("shared", {"id": "shared", "version": "1.1.0", "other": True}, source="zip")
    host.discover()
    assert host.plugins["shared"].source == "builtin"
    assert host.plugins["shared"].status != "failed"


@pytest.mark.asyncio
async def test_marketplace_listing_computes_update_against_approved_release_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "qq-napcat", manifest_extra={"version": "1.5.0"})
    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()

    async def fake_list_plugins() -> dict[str, Any]:
        return {
            "ok": True,
            "plugins": [
                {
                    "id": "qq-napcat",
                    "version": "1.6.0",  # synced latest
                    "approved_release_tag": "v1.1.0",  # actually pinned installable release
                    "approved_commit": "0" * 40,
                    "installable": True,
                    "needs_core_update": False,
                },
                {
                    "id": "qq-napcat-next",
                    "version": "1.7.0",
                    "approved_release_tag": "v1.7.0",
                    "approved_commit": "1" * 40,
                    "installable": True,
                    "needs_core_update": False,
                },
            ],
        }

    write_plugin(builtin, "qq-napcat-next", manifest_extra={"version": "1.5.0"})
    host.discover()
    monkeypatch.setattr(host.marketplace, "list_plugins", fake_list_plugins)

    listing = await host.marketplace_plugins()
    by_id = {item["id"]: item for item in listing["plugins"]}
    assert by_id["qq-napcat"]["installed_source"] == "builtin"
    assert by_id["qq-napcat"]["approved_version"] == "1.1.0"
    assert by_id["qq-napcat"]["has_update"] is False
    assert by_id["qq-napcat"]["update_available"] is False

    assert by_id["qq-napcat-next"]["approved_version"] == "1.7.0"
    assert by_id["qq-napcat-next"]["has_update"] is True
    assert by_id["qq-napcat-next"]["update_available"] is True


@pytest.mark.asyncio
async def test_marketplace_blocks_downgrade_and_skips_same_builtin_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "qq-napcat", manifest_extra={"version": "1.5.0"})
    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()

    older_zip = _zip_bytes("qq-napcat", version="1.1.0")

    async def fake_older_pkg(plugin_id: str) -> dict[str, Any]:
        return {
            "ok": True,
            "plugin": {"id": plugin_id, "version": "1.1.0", "commit_sha": "a" * 40, "update_policy": "notify"},
            "payload": older_zip,
            "source": {},
        }

    monkeypatch.setattr(host.marketplace, "package_for_plugin", fake_older_pkg)
    with pytest.raises(ValueError, match="降级|downgrade"):
        await host.update_from_marketplace("qq-napcat")
    assert not (user / "qq-napcat").exists()

    same_zip = _zip_bytes("qq-napcat", version="1.5.0")

    async def fake_same_pkg(plugin_id: str) -> dict[str, Any]:
        return {
            "ok": True,
            "plugin": {"id": plugin_id, "version": "1.5.0", "commit_sha": "b" * 40, "update_policy": "notify"},
            "payload": same_zip,
            "source": {},
        }

    monkeypatch.setattr(host.marketplace, "package_for_plugin", fake_same_pkg)
    result = await host.update_from_marketplace("qq-napcat")
    assert result["up_to_date"] is True
    assert host.plugins["qq-napcat"].source == "builtin"
    assert not (user / "qq-napcat").exists()


@pytest.mark.asyncio
async def test_manual_zip_install_rejects_older_or_equal_version_over_builtin(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "qq-napcat", manifest_extra={"version": "1.7.0"})
    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()

    with pytest.raises(ValueError, match="内置|built-in"):
        await host.install_from_zip(_zip_bytes("qq-napcat", version="1.5.0"), overwrite=True)
    assert not (user / "qq-napcat").exists()


@pytest.mark.asyncio
async def test_upgrading_running_builtin_stops_old_process_restarts_new_and_uninstall_reverts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"
    script = "import time\nwhile True:\n    time.sleep(0.2)\n"
    write_plugin(
        builtin,
        "qq-napcat",
        manifest_extra={"version": "1.5.0", "entrypoint": [sys.executable, "{plugin_dir}/main.py"]},
    )
    (builtin / "qq-napcat" / "main.py").write_text(script, encoding="utf-8")
    # Also place an older superseded 1.1.0 user copy on disk to verify overwrite=False still upgrades smoothly.
    write_plugin(
        user,
        "qq-napcat",
        manifest_extra={"version": "1.1.0", "entrypoint": [sys.executable, "{plugin_dir}/main.py"]},
    )
    (user / "qq-napcat" / "main.py").write_text(script, encoding="utf-8")
    host = PluginHost(user, data, builtin_dir=builtin)
    host.discover()
    assert host.plugins["qq-napcat"].source == "builtin"
    assert host.plugins["qq-napcat"].manifest["version"] == "1.5.0"

    await host.start("qq-napcat", require_enabled=False)
    old_proc = host.plugins["qq-napcat"].process
    assert old_proc is not None and old_proc.returncode is None

    # Persist user config to verify it survives upgrade and uninstall rollback.
    await host.update_config("qq-napcat", {"enabled": True})
    old_proc = host.plugins["qq-napcat"].process
    assert old_proc is not None and old_proc.returncode is None

    newer_zip = _zip_bytes(
        "qq-napcat",
        version="1.7.0",
        manifest_extra={"entrypoint": [sys.executable, "{plugin_dir}/main.py"]},
        files={"main.py": script},
    )

    async def fake_newer_pkg(plugin_id: str) -> dict[str, Any]:
        return {
            "ok": True,
            "plugin": {"id": plugin_id, "version": "1.7.0", "commit_sha": "c" * 40, "update_policy": "notify"},
            "payload": newer_zip,
            "source": {},
        }

    monkeypatch.setattr(host.marketplace, "package_for_plugin", fake_newer_pkg)
    try:
        installed = await host.install_from_marketplace("qq-napcat", overwrite=False)
        assert installed["version"] == "1.7.0"
        assert installed["source"] == "user"
        assert installed["has_builtin"] is True
        assert installed["builtin_version"] == "1.5.0"
        # Old builtin process must have been cleanly terminated (no orphan leak).
        assert old_proc.returncode is not None
        new_proc = host.plugins["qq-napcat"].process
        assert new_proc is not None and new_proc.returncode is None

        # Uninstalling the user override restores builtin 1.5.0 immediately and cleans install/marketplace receipts.
        uninstalled = await host.uninstall("qq-napcat", delete_data=False)
        assert uninstalled["uninstalled"] is True
        assert uninstalled["reverted_to_builtin"] is True
        assert uninstalled["version"] == "1.5.0"
        assert host.plugins["qq-napcat"].source == "builtin"
        assert host.plugins["qq-napcat"].manifest["version"] == "1.5.0"
        assert host.plugins["qq-napcat"].status != "failed"
        assert not (data / "qq-napcat" / "install.json").exists()
        assert not (data / "qq-napcat" / "marketplace.json").exists()
        assert (data / "qq-napcat" / "config.json").is_file()
        # Re-installing 1.7.0 afterwards works cleanly (not blocked by stale marketplace.json).
        reinstalled = await host.install_from_marketplace("qq-napcat", overwrite=False)
        assert reinstalled["version"] == "1.7.0"
        assert reinstalled["source"] == "user"
        assert json.loads((data / "qq-napcat" / "config.json").read_text(encoding="utf-8"))["enabled"] is False
    finally:
        await host.cleanup()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_uninstall_reverted_builtin_preserves_other_running_plugins(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"
    script = "import time\nwhile True:\n    time.sleep(0.2)\n"

    write_plugin(
        builtin,
        "qq-napcat",
        manifest_extra={"version": "1.5.0", "entrypoint": [sys.executable, "{plugin_dir}/main.py"]},
    )
    (builtin / "qq-napcat" / "main.py").write_text(script, encoding="utf-8")
    write_plugin(
        user,
        "qq-napcat",
        manifest_extra={"version": "1.7.0", "entrypoint": [sys.executable, "{plugin_dir}/main.py"]},
    )
    (user / "qq-napcat" / "main.py").write_text(script, encoding="utf-8")
    write_plugin(
        user,
        "other-tool",
        manifest_extra={"version": "1.0.0", "entrypoint": [sys.executable, "{plugin_dir}/main.py"]},
    )
    (user / "other-tool" / "main.py").write_text(script, encoding="utf-8")

    host = PluginHost(user, data, builtin_dir=builtin)
    host.discover()
    await host.start("other-tool", require_enabled=False)
    other_proc = host.plugins["other-tool"].process
    assert other_proc is not None and other_proc.returncode is None
    try:
        res = await host.uninstall("qq-napcat", delete_data=False)
        assert res["reverted_to_builtin"] is True
        assert host.plugins["qq-napcat"].source == "builtin"
        # Other live plugin must keep the exact same running process handle (no orphan leak).
        assert host.plugins["other-tool"].process is other_proc
        assert other_proc.returncode is None
    finally:
        await host.cleanup()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_crashed_user_plugin_is_still_protected_from_marketplace_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = tmp_path / "user"
    write_plugin(user, "qq-napcat", manifest_extra={"version": "1.7.0"})
    host = PluginHost(user, tmp_path / "data")
    host.discover()
    host.plugins["qq-napcat"].status = "failed"
    host.plugins["qq-napcat"].error = "process exited with code 1"

    older_zip = _zip_bytes("qq-napcat", version="1.1.0")

    async def fake_older_pkg(plugin_id: str) -> dict[str, Any]:
        return {
            "ok": True,
            "plugin": {"id": plugin_id, "version": "1.1.0", "commit_sha": "a" * 40, "update_policy": "notify"},
            "payload": older_zip,
            "source": {},
        }

    monkeypatch.setattr(host.marketplace, "package_for_plugin", fake_older_pkg)
    with pytest.raises(ValueError, match="降级|downgrade"):
        await host.update_from_marketplace("qq-napcat")


def test_discover_allows_compatible_user_over_incompatible_builtin_and_fails_closed_on_broken_newer_json(
    tmp_path: Path,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"
    write_plugin(builtin, "compat-test", manifest_extra={"version": "2.0.0", "min_app_version": "99.0.0"})
    write_plugin(user, "compat-test", manifest_extra={"version": "1.5.0", "min_app_version": "1.0.0"})

    write_plugin(builtin, "tampered-json", manifest_extra={"version": "1.5.0"})
    write_plugin(user, "tampered-json", manifest_extra={"version": "1.7.0"})

    host = PluginHost(user, data, builtin_dir=builtin)
    host._save_install_receipt("tampered-json", {"id": "tampered-json", "version": "1.7.0"}, source="zip")
    (user / "tampered-json" / "plugin.json").write_text("{broken json", encoding="utf-8")

    host.discover()
    assert host.plugins["compat-test"].source == "user"
    assert host.plugins["compat-test"].manifest["version"] == "1.5.0"

    assert host.plugins["tampered-json"].source == "user"
    assert host.plugins["tampered-json"].status == "failed"


@pytest.mark.asyncio
async def test_marketplace_non_semver_approved_tag_and_stale_builtin_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"
    write_plugin(builtin, "qq-napcat", manifest_extra={"version": "1.7.0"})
    write_plugin(user, "qq-napcat", manifest_extra={"version": "1.1.0"})
    host = PluginHost(user, data, builtin_dir=builtin)
    host._save_marketplace_metadata("qq-napcat", {"commit_sha": "oldsha", "update_policy": "automatic"})
    host.discover()
    assert host.plugins["qq-napcat"].source == "builtin"

    async def fake_list_plugins() -> dict[str, Any]:
        return {
            "ok": True,
            "plugins": [
                {
                    "id": "qq-napcat",
                    "version": "1.8.0",
                    "approved_release_tag": "release-2026-08",
                    "approved_commit": "0" * 40,
                    "installable": True,
                    "needs_core_update": False,
                },
            ],
        }

    monkeypatch.setattr(host.marketplace, "list_plugins", fake_list_plugins)
    listing = await host.marketplace_plugins()
    item = listing["plugins"][0]
    assert "approved_version" not in item
    assert item["has_update"] is False
    assert item["installed_commit_sha"] == ""
    assert item["installed_update_policy"] == ""
    # auto_update_safe_plugins must skip active builtin even if stale marketplace.json says automatic.
    assert await host.auto_update_safe_plugins() == []


@pytest.mark.asyncio
async def test_marketplace_downgrade_blocked_before_downloading_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "qq-napcat", manifest_extra={"version": "1.5.0"})
    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()

    download_called = False

    async def fake_list_plugins() -> dict[str, Any]:
        return {
            "ok": True,
            "plugins": [{
                "id": "qq-napcat",
                "version": "1.1.0",
                "repository_url": "https://github.com/diceframe/qq-napcat",
                "approved_commit": "a" * 40,
                "approved_release_tag": "v1.1.0",
                "approved_artifact_sha256": "b" * 64,
                "distribution": "repository",
                "listing_status": "approved",
            }],
        }

    async def fake_resolve_release(indexed: dict[str, Any]) -> dict[str, Any]:
        return {**indexed, "version": "1.1.0", "commit_sha": "a" * 40, "archive_url": "https://example.com/a.zip"}

    async def fake_download_bytes(*args: Any, **kwargs: Any) -> Any:
        nonlocal download_called
        download_called = True
        raise AssertionError("download_bytes must not be called for downgrade")

    monkeypatch.setattr(host.marketplace, "list_plugins", fake_list_plugins)
    monkeypatch.setattr(host.marketplace, "resolve_release", fake_resolve_release)
    monkeypatch.setattr(host.mirrors, "download_bytes", fake_download_bytes)

    with pytest.raises(ValueError, match="降级|downgrade"):
        await host.update_from_marketplace("qq-napcat")
    assert download_called is False


@pytest.mark.asyncio
async def test_webui_uninstall_service_does_not_cleanup_when_builtin_uninstall_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.webui.services import plugins as plugin_service

    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "builtin-pack", plugin_type="content-pack", entrypoint=False)
    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()

    cleanup_called = False

    def fake_cleanup(*args: Any, **kwargs: Any) -> dict[str, Any]:
        nonlocal cleanup_called
        cleanup_called = True
        return {}

    monkeypatch.setattr(plugin_service, "_run_cleanup_domains", fake_cleanup)
    deps = plugin_service.PluginLifecycleDependencies(
        plugin_host=host,
        content=plugin_service.PluginContentDependencies(
            plugin_host=host,
            store=plugin_service.PluginContentStoreDependencies(
                lorebook=None,
                list_games=lambda: [],
                list_character_cards=lambda: {"cards": []},
                save_character_card=lambda c: c,
                delete_character_card=lambda _: {"ok": True},
                save_entry=lambda e: e,
            ),
            portraits=plugin_service.PluginPortraitDependencies(
                plugin_asset_path=lambda _pid, _rel: tmp_path,
                avatar_file=lambda _: None,
                generated_image_file=lambda _: None,
                save_avatar_upload=lambda _a, _b: {},
            ),
        ),
    )
    with pytest.raises(ValueError, match="内置插件不可卸载|Built-in plugins cannot be uninstalled"):
        await plugin_service.uninstall_plugin(deps, "builtin-pack")
    assert cleanup_called is False
