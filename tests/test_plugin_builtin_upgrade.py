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

        # Uninstalling the user override restores builtin 1.5.0 immediately, keeps enabled=True,
        # restarts the builtin process (since it was running), and cleans install/marketplace receipts.
        uninstalled = await host.uninstall("qq-napcat", delete_data=False)
        assert uninstalled["uninstalled"] is True
        assert uninstalled["reverted_to_builtin"] is True
        assert uninstalled["version"] == "1.5.0"
        assert host.plugins["qq-napcat"].source == "builtin"
        assert host.plugins["qq-napcat"].manifest["version"] == "1.5.0"
        assert host.plugins["qq-napcat"].status == "running"
        assert host.plugins["qq-napcat"].config["enabled"] is True
        assert not (data / "qq-napcat" / "install.json").exists()
        assert not (data / "qq-napcat" / "marketplace.json").exists()
        assert (data / "qq-napcat" / "config.json").is_file()
        assert json.loads((data / "qq-napcat" / "config.json").read_text(encoding="utf-8"))["enabled"] is True
        # Re-installing 1.7.0 afterwards via update_from_marketplace works cleanly (not blocked by stale marketplace.json).
        reinstalled = await host.update_from_marketplace("qq-napcat")
        assert reinstalled["version"] == "1.7.0"
        assert reinstalled["source"] == "user"
        assert json.loads((data / "qq-napcat" / "config.json").read_text(encoding="utf-8"))["enabled"] is True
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


@pytest.mark.asyncio
async def test_marketplace_blocks_non_semver_target_over_valid_current_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "qq-napcat", manifest_extra={"version": "1.7.0"})
    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()

    for bad_ver in ("nightly", ""):
        async def fake_bad_pkg(plugin_id: str, before_download: Any = None, _v: str = bad_ver) -> dict[str, Any]:
            resolved = {"id": plugin_id, "version": _v, "commit_sha": "a" * 40, "update_policy": "notify"}
            if callable(before_download):
                short_circuit = before_download(resolved)
                if isinstance(short_circuit, dict):
                    return short_circuit
            raise AssertionError("must be rejected before download")

        monkeypatch.setattr(host.marketplace, "package_for_plugin", fake_bad_pkg)
        with pytest.raises(ValueError, match="无法解析|cannot be parsed|降级|downgrade"):
            await host.update_from_marketplace("qq-napcat")
    assert not (user / "qq-napcat").exists()


def test_discover_unparseable_user_version_never_overrides_builtin(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "alpha", manifest_extra={"version": "1.5.0"})
    write_plugin(user, "alpha", manifest_extra={"version": "nightly"})
    write_plugin(builtin, "beta", manifest_extra={"version": "custom-build"})
    write_plugin(user, "beta", manifest_extra={"version": "nightly-2"})

    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()
    assert host.plugins["alpha"].source == "builtin"
    assert host.plugins["alpha"].user_override_superseded is True
    assert host.plugins["beta"].source == "builtin"
    assert host.plugins["beta"].user_override_superseded is True


@pytest.mark.asyncio
async def test_builtin_override_rejects_cross_type_hijack_and_overwrite_false(tmp_path: Path) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(
        builtin,
        "qq-napcat",
        plugin_type="channel-adapter",
        manifest_extra={"version": "1.5.0"},
    )
    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()

    # Cross-type hijack (tool masquerading as channel-adapter) must be rejected even with overwrite=True.
    spoofed_zip = _zip_bytes(
        "qq-napcat",
        version="2.0.0",
        manifest_extra={"plugin_type": "tool", "permissions": []},
    )
    with pytest.raises(ValueError, match="类型|type"):
        await host.install_from_zip(spoofed_zip, overwrite=True)
    group_plan = host.plan_install_group([spoofed_zip], overwrite=True)
    assert group_plan["ok"] is False
    assert any("类型" in b["reason"] or "type" in b["reason"] for b in group_plan["blockers"])
    with pytest.raises(ValueError, match="插件组安装计划被拒绝"):
        await host.install_group_from_zips([spoofed_zip], overwrite=True)

    # Same-type newer package must still be rejected when overwrite=False (even if user dir does not exist).
    valid_zip = _zip_bytes("qq-napcat", version="1.7.0")
    with pytest.raises(ValueError, match="已存在|already exists"):
        await host.install_from_zip(valid_zip, overwrite=False)
    with pytest.raises(ValueError, match="已存在|already exists"):
        await host.install_group_from_zips([valid_zip], overwrite=False)
    assert not (user / "qq-napcat").exists()

    # Even with a stale superseded user directory on disk, overwrite=True upgrades cleanly.
    write_plugin(
        user,
        "qq-napcat",
        plugin_type="channel-adapter",
        manifest_extra={"version": "1.1.0"},
    )
    host.discover()
    assert host.plugins["qq-napcat"].source == "builtin"
    assert host.plugins["qq-napcat"].user_override_superseded is True
    detail = await host.install_from_zip(valid_zip, overwrite=True)
    assert detail["source"] == "user"
    assert detail["version"] == "1.7.0"


@pytest.mark.asyncio
async def test_marketplace_propagates_internal_type_error_without_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    write_plugin(builtin, "qq-napcat", manifest_extra={"version": "1.5.0"})
    host = PluginHost(user, tmp_path / "data", builtin_dir=builtin)
    host.discover()

    calls = 0

    async def buggy_pkg(plugin_id: str, before_download: Any = None) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        assert callable(before_download)
        raise TypeError("internal bug inside package_for_plugin")

    monkeypatch.setattr(host.marketplace, "package_for_plugin", buggy_pkg)
    with pytest.raises(TypeError, match="internal bug"):
        await host.update_from_marketplace("qq-napcat")
    assert calls == 1


@pytest.mark.asyncio
async def test_marketplace_skips_metadata_write_if_plugin_removed_after_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = tmp_path / "user"
    data = tmp_path / "data"
    host = PluginHost(user, data)
    pkg_zip = _zip_bytes("demo-plugin", version="1.2.0")

    async def fake_pkg(plugin_id: str, before_download: Any = None) -> dict[str, Any]:
        return {
            "ok": True,
            "plugin": {"id": plugin_id, "version": "1.2.0", "commit_sha": "d" * 40, "update_policy": "notify"},
            "payload": pkg_zip,
            "source": {},
        }

    async def fake_install_zip(payload: bytes, **kwargs: Any) -> dict[str, Any]:
        # Simulate plugin being uninstalled/absent before metadata write.
        host.plugins.pop("demo-plugin", None)
        return {"id": "demo-plugin", "version": "1.2.0", "source": "user"}

    monkeypatch.setattr(host.marketplace, "package_for_plugin", fake_pkg)
    monkeypatch.setattr(host, "install_from_zip", fake_install_zip)

    await host.install_from_marketplace("demo-plugin")
    assert not (data / "demo-plugin" / "marketplace.json").exists()


@pytest.mark.asyncio
async def test_uninstall_lock_order_matches_marketplace_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = tmp_path / "user"
    write_plugin(user, "demo-plugin", manifest_extra={"version": "1.0.0"})
    host = PluginHost(user, tmp_path / "data")
    host.discover()

    order: list[str] = []

    class TrackingLock:
        def __init__(self, label: str, inner: asyncio.Lock) -> None:
            self._label = label
            self._inner = inner

        async def __aenter__(self) -> None:
            order.append(f"enter:{self._label}")
            await self._inner.__aenter__()

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            order.append(f"exit:{self._label}")
            await self._inner.__aexit__(exc_type, exc, tb)

    installer = host._installer
    real_install_lock = installer._install_lock("demo-plugin")
    monkeypatch.setattr(installer, "_install_lock", lambda _pid: TrackingLock("install", real_install_lock))
    monkeypatch.setattr(installer, "_publish_lock", TrackingLock("publish", installer._publish_lock))

    await host.uninstall("demo-plugin")
    assert order == ["enter:install", "enter:publish", "exit:publish", "exit:install"]


@pytest.mark.asyncio
async def test_webui_uninstall_revert_to_builtin_runs_autoimport_for_enabled_static_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.webui.services import plugins as plugin_service

    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"
    write_plugin(
        builtin,
        "demo-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"version": "1.0.0"},
    )
    write_plugin(
        user,
        "demo-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"version": "1.2.0"},
    )
    host = PluginHost(user, data, builtin_dir=builtin)
    host.discover()
    await host.update_config("demo-pack", {"enabled": True})
    assert host.plugins["demo-pack"].source == "user"
    assert host.plugins["demo-pack"].status == "active"

    autoimported: list[str] = []

    class FakeAdapter:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def materialize(self, plugin_id: str) -> None:
            autoimported.append(plugin_id)

    monkeypatch.setattr(plugin_service, "LegacyContentPackAdapter", FakeAdapter)
    monkeypatch.setattr(plugin_service, "_run_cleanup_domains", lambda *args, **kwargs: {})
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

    res = await plugin_service.uninstall_plugin(deps, "demo-pack", delete_data=False)
    assert res["reverted_to_builtin"] is True
    assert host.plugins["demo-pack"].source == "builtin"
    assert host.plugins["demo-pack"].config["enabled"] is True
    assert host.plugins["demo-pack"].status == "active"
    assert autoimported == ["demo-pack"]


def test_restore_builtin_plugin_clears_failed_dependent_contributions_and_reports_failed_builtin(
    tmp_path: Path,
) -> None:
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"

    write_plugin(
        builtin,
        "base-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"version": "1.0.0"},
    )
    write_plugin(
        user,
        "base-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"version": "2.0.0"},
    )
    write_plugin(
        user,
        "dep-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={
            "version": "1.0.0",
            "requires": {"plugins": [{"id": "base-pack", "minimum_version": "2.0.0"}]},
            "contributes": {"world_templates": ["worlds/*.json"]},
        },
    )
    dep_dir = user / "dep-pack"
    (dep_dir / "worlds").mkdir(parents=True, exist_ok=True)
    (dep_dir / "worlds" / "dep.json").write_text(
        json.dumps({"world_id": "dep-world", "world_name": "Dep World"}),
        encoding="utf-8",
    )

    host = PluginHost(user, data, builtin_dir=builtin)
    host.discover()
    host._storage.apply_config_changes("dep-pack", host.plugins["dep-pack"], {"enabled": True})
    host.plugins["dep-pack"].status = "active"
    host._register_contributions("dep-pack", host.plugins["dep-pack"])
    assert any(item.plugin_id == "dep-pack" for item in host.contributions.list())

    # Reverting base-pack to builtin 1.0.0 invalidates dep-pack (>=2.0.0) and must clear its contributions.
    assert host.restore_builtin_plugin("base-pack") is True
    assert host.plugins["dep-pack"].status == "failed"
    assert not any(item.plugin_id == "dep-pack" for item in host.contributions.list())

    # Corrupted builtin manifest must return False instead of claiming healthy revert.
    (builtin / "base-pack" / "plugin.json").write_text("{broken json", encoding="utf-8")
    assert host.restore_builtin_plugin("base-pack") is False
    assert host.plugins["base-pack"].status == "failed"


def test_plugin_version_satisfies_matches_compare_plugin_versions() -> None:
    from src.plugin_host.requirements import plugin_version_satisfies

    assert plugin_version_satisfies("1.7.0", "1.7.0-alpha.1") is False
    assert plugin_version_satisfies("1.7.0-alpha.1", "1.7.0") is True
    assert plugin_version_satisfies("1.7.0-alpha.10", "1.7.0-alpha.2") is False
    assert plugin_version_satisfies("1.7.0-alpha.2", "1.7.0-alpha.10") is True
    assert plugin_version_satisfies("1.7.0", "1.7.0+build.1") is True
    assert plugin_version_satisfies("1.0.0", "vv1.0.0") is False
    assert plugin_version_satisfies("1.0.0", "1.².0") is False
    assert plugin_version_satisfies("1.0.0", "1.0.0.0.1") is False


def _catalog_pack_zip(plugin_id: str, *, version: str) -> bytes:
    buf = io.BytesIO()
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": "Demo Pack",
        "version": version,
        "description": "demo catalog pack",
        "plugin_type": "content-pack",
        "content_delivery_mode": "catalog",
        "permissions": ["content.read"],
    }
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(f"{plugin_id}/plugin.json", json.dumps(manifest))
        archive.writestr(
            f"{plugin_id}/config.schema.json",
            json.dumps({
                "type": "object",
                "properties": {"enabled": {"type": "boolean", "default": False}},
            }),
        )
    return buf.getvalue()


@pytest.mark.asyncio
async def test_builtin_superseding_community_store_pack_allows_official_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario A: builtin >= old community-store user pack must not deadlock official upgrade."""
    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"

    write_plugin(
        builtin,
        "demo-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"version": "2.0.0", "content_delivery_mode": "catalog"},
    )
    write_plugin(
        user,
        "demo-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"version": "1.0.0", "content_delivery_mode": "catalog"},
    )
    host = PluginHost(user, data, builtin_dir=builtin)
    host._save_install_receipt(
        "demo-pack",
        {"id": "demo-pack", "version": "1.0.0", "plugin_type": "content-pack"},
        artifact_hash="a" * 64,
        source="content-store:s1",
    )

    host.discover()
    assert host.plugins["demo-pack"].source == "builtin"
    assert host.plugins["demo-pack"].manifest["version"] == "2.0.0"
    assert host.plugins["demo-pack"].user_override_superseded is True
    assert host._installer._external("demo-pack") is False

    async def fake_list_plugins() -> dict[str, Any]:
        return {
            "ok": True,
            "plugins": [{
                "id": "demo-pack",
                "name": "Demo Pack",
                "plugin_type": "content-pack",
                "content_profile": "content-pack",
                "version": "2.5.0",
                "approved_release_tag": "v2.5.0",
                "approved_commit": "a" * 40,
                "installable": True,
                "needs_core_update": False,
            }],
        }

    newer_zip = _catalog_pack_zip("demo-pack", version="2.5.0")

    async def fake_pkg(plugin_id: str, before_download: Any = None) -> dict[str, Any]:
        return {
            "ok": True,
            "plugin": {"id": plugin_id, "version": "2.5.0", "commit_sha": "b" * 40, "update_policy": "notify"},
            "payload": newer_zip,
            "source": {},
        }

    monkeypatch.setattr(host.marketplace, "list_plugins", fake_list_plugins)
    monkeypatch.setattr(host.marketplace, "package_for_plugin", fake_pkg)

    listing = await host.marketplace_plugins()
    item = listing["plugins"][0]
    assert item.get("source_conflict") is not True
    assert item["installable"] is True
    assert item["installed_source"] == "builtin"
    assert item["has_update"] is True
    assert item["update_available"] is True

    installed = await host.install_from_marketplace("demo-pack", overwrite=False)
    assert installed["source"] == "user"
    assert installed["version"] == "2.5.0"
    assert host._storage.load_install_receipt("demo-pack")["source"] == "zip"


@pytest.mark.asyncio
async def test_active_community_store_pack_preserves_receipt_and_suppresses_official_updates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scenario B: active community-store user pack keeps receipt source and suppresses official updates."""
    import hashlib

    from src.plugin_host.store_catalog import StoreError, StoreSelection
    from src.webui.services.modules import ModuleDependencies, module_marketplace

    builtin = tmp_path / "builtin"
    user = tmp_path / "user"
    data = tmp_path / "data"
    host = PluginHost(user, data, builtin_dir=builtin)
    host.discover()

    payload = _catalog_pack_zip("demo-pack", version="1.0.0")
    digest = hashlib.sha256(payload).hexdigest()
    selection = StoreSelection(
        store_id="s1",
        package_id="demo-pack",
        version="1.0.0",
        sha256=digest,
        expected_state="install",
    )
    await host._installer.install_store_pack(selection, payload)

    assert host.plugins["demo-pack"].source == "user"
    receipt = host._storage.load_install_receipt("demo-pack")
    assert receipt["source"] == "content-store:s1"
    assert host._installer._external("demo-pack") is True

    async def fake_list_plugins() -> dict[str, Any]:
        return {
            "ok": True,
            "plugins": [{
                "id": "demo-pack",
                "name": "Demo Pack",
                "plugin_type": "content-pack",
                "content_profile": "content-pack",
                "version": "2.0.0",
                "installable": True,
                "needs_core_update": False,
                "cover_sha256": "c" * 64,
                "cover_kind": "pack",
            }],
        }

    monkeypatch.setattr(host.marketplace, "list_plugins", fake_list_plugins)
    listing = await host.marketplace_plugins()
    item = listing["plugins"][0]
    assert item["source_conflict"] is True
    assert item["installable"] is False
    assert item["has_update"] is False
    assert item["update_available"] is False

    deps = ModuleDependencies(
        plugin_host=host,
        adventure_registry=None,
        list_marketplace_plugins=host.marketplace_plugins,
    )
    modules_resp = await module_marketplace(deps)
    assert modules_resp["ok"] is True
    mod = modules_resp["modules"][0]
    assert mod["source_conflict"] is True
    assert mod["update_available"] is False
    assert "cover_sha256" not in mod
    assert "cover_kind" not in mod

    # Even if an upstream listing item erroneously passes update_available=True with source_conflict=True,
    # module_marketplace must still suppress update_available.
    async def fake_conflicted_listing() -> dict[str, Any]:
        return {
            "ok": True,
            "plugins": [{
                "id": "demo-pack",
                "name": "Demo Pack",
                "plugin_type": "content-pack",
                "content_profile": "content-pack",
                "version": "2.0.0",
                "installed": True,
                "installed_version": "1.0.0",
                "source_conflict": True,
                "update_available": True,
                "cover_sha256": "c" * 64,
                "cover_kind": "pack",
            }],
        }

    conflicted_resp = await module_marketplace(
        ModuleDependencies(
            plugin_host=host,
            adventure_registry=None,
            list_marketplace_plugins=fake_conflicted_listing,
        ),
    )
    conflicted_mod = conflicted_resp["modules"][0]
    assert conflicted_mod["source_conflict"] is True
    assert conflicted_mod["update_available"] is False
    assert "cover_sha256" not in conflicted_mod

    # Direct overwrite via install_from_zip_locked with selection must reject missing/builtin targets.
    missing_selection = StoreSelection(
        store_id="s1",
        package_id="missing-pack",
        version="1.0.0",
        sha256=hashlib.sha256(_catalog_pack_zip("missing-pack", version="1.0.0")).hexdigest(),
        expected_state="update",
    )
    with pytest.raises(StoreError):
        async with host._installer._publish_lock:
            await host._installer.install_from_zip_locked(
                _catalog_pack_zip("missing-pack", version="1.0.0"),
                overwrite=True,
                allow_any_root=False,
                expected_plugin_type="content-pack",
                selection=missing_selection,
            )

    write_plugin(
        builtin,
        "builtin-only",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"version": "1.0.0", "content_delivery_mode": "catalog"},
    )
    host.discover()
    builtin_payload = _catalog_pack_zip("builtin-only", version="2.0.0")
    builtin_selection = StoreSelection(
        store_id="s1",
        package_id="builtin-only",
        version="2.0.0",
        sha256=hashlib.sha256(builtin_payload).hexdigest(),
        expected_state="update",
    )
    with pytest.raises(StoreError):
        async with host._installer._publish_lock:
            await host._installer.install_from_zip_locked(
                builtin_payload,
                overwrite=True,
                allow_any_root=False,
                expected_plugin_type="content-pack",
                selection=builtin_selection,
            )
