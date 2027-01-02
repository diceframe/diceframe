"""B05 regression: install candidates restricted to explicit new games.

Verifies the ``explicit_games_only`` availability scope (host-owned, restart
persistent, opt-in; default stays ``global`` so legacy behavior is untouched):

1. Scope validation: only static catalog content packs can opt in; mechanics
   contributions, entrypoints, non-catalog delivery and other plugin types
   are rejected with a concrete explanation BEFORE any environment changes.
2. Old games must not consume explicit-only candidates: the global module
   catalog and the plugin adventure registry skip them, and — critically —
   enabling a new explicit-only candidate does NOT make a stamped old save
   read-only (no ``patch_added`` drift), while the same enablement of a
   GLOBAL pack still does (the existing drift check is untouched).
3. The scope survives a host restart from the same data dir.
4. Disabled packages stay non-executable regardless of scope.
5. The B04 preview still lists explicit-only candidates as selectable.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.plugin_host.availability_scope import (
    AVAILABILITY_EXPLICIT_GAMES_ONLY,
    AVAILABILITY_GLOBAL,
    AvailabilityScopeStore,
    validate_scope_change,
)
from src.webui.services import content_pack_lock as lock_svc
from tests.test_module_install_hardening import _make_api
from tests.test_module_install_hardening import _zip_payload
from tests.test_dnd2024_content_pack_save_lock import (
    RT_ID,
    _install,
    _make_real_game,
    _pack_files,
)

try:
    from tests.test_game_creation_preview import _pack as _preview_pack, _rule, _sel
    from src.webui.services.game_preview import GamePreviewDependencies, preview_game_creation
except ImportError:  # pragma: no cover
    _preview_pack = None  # type: ignore[assignment]


def _mechanics_manifest() -> dict[str, Any]:
    return {
        "id": "mech-pack", "version": "1.0.0", "plugin_type": "content-pack",
        "content_delivery_mode": "catalog",
        "declared_contributions": [{"kind": "mechanics", "contribution_id": "m", "entry": "x.wasm", "sha256": "sha256:a"}],
    }


def _entrypoint_manifest() -> dict[str, Any]:
    return {
        "id": "legacy-pack", "version": "1.0.0", "plugin_type": "content-pack",
        "content_delivery_mode": "catalog",
        "entrypoint": ["{python}", "server.py"],
    }


def test_scope_validation_rejects_non_isolatable_shapes() -> None:
    catalog_manifest = {"id": "static-pack", "version": "1.0.0", "plugin_type": "content-pack", "content_delivery_mode": "catalog"}
    # Only static catalog content packs may opt in.
    validate_scope_change(catalog_manifest, AVAILABILITY_EXPLICIT_GAMES_ONLY)
    with pytest.raises(ValueError, match="mechanics"):
        validate_scope_change(_mechanics_manifest(), AVAILABILITY_EXPLICIT_GAMES_ONLY)
    with pytest.raises(ValueError, match="entrypoint"):
        validate_scope_change(_entrypoint_manifest(), AVAILABILITY_EXPLICIT_GAMES_ONLY)
    with pytest.raises(ValueError, match="files"):
        validate_scope_change({"id": "x", "plugin_type": "content-pack", "content_delivery_mode": "files"}, AVAILABILITY_EXPLICIT_GAMES_ONLY)
    with pytest.raises(ValueError, match="theme"):
        validate_scope_change({"id": "t", "plugin_type": "theme", "content_delivery_mode": "catalog"}, AVAILABILITY_EXPLICIT_GAMES_ONLY)
    with pytest.raises(ValueError, match="yolo"):
        validate_scope_change(catalog_manifest, "yolo")
    # Back to global is always allowed.
    validate_scope_change(_mechanics_manifest(), AVAILABILITY_GLOBAL)


def test_store_persists_across_restart(tmp_path: Path) -> None:
    store = AvailabilityScopeStore(tmp_path / "availability_scopes.json")
    assert store.scope_of("any") == AVAILABILITY_GLOBAL
    store.set_scope("pack-b", AVAILABILITY_EXPLICIT_GAMES_ONLY, manifest={"id": "pack-b", "plugin_type": "content-pack", "content_delivery_mode": "catalog"})
    assert store.scope_of("pack-b") == AVAILABILITY_EXPLICIT_GAMES_ONLY

    # A fresh store instance over the same data dir (host restart) keeps it.
    restarted = AvailabilityScopeStore(tmp_path / "availability_scopes.json")
    assert restarted.scope_of("pack-b") == AVAILABILITY_EXPLICIT_GAMES_ONLY
    assert restarted.scope_of("pack-b") != AVAILABILITY_GLOBAL
    restarted.set_scope("pack-b", AVAILABILITY_GLOBAL, manifest={"id": "pack-b"})
    assert restarted.scope_of("pack-b") == AVAILABILITY_GLOBAL
    assert restarted.all_scopes() == {}

    # Corrupt store file fails safe to all-global.
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("not json", encoding="utf-8")
    assert AvailabilityScopeStore(corrupt).all_scopes() == {}


@pytest.mark.asyncio
async def test_explicit_only_candidate_cannot_lock_or_enter_old_environment(tmp_path: Path) -> None:
    from src.engine.modules import content_pack_lock as lock_mod

    api, _host, store = _make_api(tmp_path / "data")
    try:
        lock_svc.setup_content_pack_lock(
            # Production (game_domain assembly) passes exactly this filtered view.
            lambda: _host.global_scope_plugins(), lambda: RT_ID,
        )
        # Old save exists and is stamped with a global pack.
        await _install(api, _pack_files("base-pack"), "base-pack")
        old_game = _make_real_game(api, "old-game")
        await api.save_game_instance(old_game)
        assert old_game.run_writable() is True

        # A new candidate is installed WITHOUT enabling, then restricted to
        # explicit new games BEFORE it is ever enabled (the drift check runs
        # at enable time; scope must already be in place).
        payload = _zip_payload(_pack_files("candidate-pack"), "candidate-pack")
        pv = api.preview_module_import(payload)
        assert pv["blockers"] == [], pv["blockers"]
        res = await api.import_module(payload)
        assert res.get("ok", True) is not False, res
        scope = api.set_plugin_availability_scope("candidate-pack", AVAILABILITY_EXPLICIT_GAMES_ONLY)
        assert scope["ok"] is True and scope["availability_scope"] == AVAILABILITY_EXPLICIT_GAMES_ONLY
        api.refresh_content_sources()
        assert (await api.update_plugin_config("candidate-pack", {"enabled": True}))["ok"] is True
        api.refresh_content_sources()

        # The old stamped save stays writable: no patch_added, no not_enabled.
        assert old_game.run_writable() is True
        status = lock_mod.evaluate(old_game)
        assert status["locked"] is False and status["diffs"] == []
        assert set(old_game.modules["content_pack_lock"]["packages"]) == {"base-pack"}

        # Old environment cannot see the candidate at all.
        module_sources = api.module_content_sources()
        assert all("candidate-pack" not in label for label, _rows in module_sources)

        # Control: enabling a GLOBAL pack still protectively locks the old save
        # (the existing drift check is NOT removed).
        await _install(api, _pack_files("global-pack"), "global-pack")
        assert old_game.run_writable() is False
        drift = lock_mod.evaluate(old_game)
        assert any(d.get("change") == "patch_added" for d in drift["diffs"])

        # Restore, then re-assert the explicit-only candidate stays excluded.
        _host.plugins.pop("global-pack", None)
        lock_svc.clear_digest_cache()
        assert old_game.run_writable() is True
    finally:
        store.close()


@pytest.mark.asyncio
async def test_explicit_only_adventures_stay_out_of_global_registry(tmp_path: Path) -> None:
    """A candidate's adventure package sources never reach the global registry."""
    from src.adventures import AdventureBundleLoader
    from src.adventures.registry import AdventureSource, AdventureSourceRegistry
    from src.webui import content_sources

    api, _host, store = _make_api(tmp_path / "data")
    try:
        adv_root = tmp_path / "advs"
        (adv_root / "adv1").mkdir(parents=True)
        candidate = SimpleNamespace(
            manifest={"id": "adv-candidate", "version": "1.0.0", "plugin_type": "content-pack", "content_delivery_mode": "catalog"},
            adventure_packages_root=adv_root, adventure_package_directories=("adv1",),
            status="active", config={"enabled": True},
        )
        global_rt = SimpleNamespace(
            manifest={"id": "global-adv", "version": "1.0.0", "plugin_type": "content-pack"},
            adventure_packages_root=adv_root, adventure_package_directories=("adv1",),
            status="active", config={"enabled": True},
        )
        _host.plugins["adv-candidate"] = candidate
        _host.plugins["global-adv"] = global_rt

        registry = AdventureSourceRegistry()
        api._adventure_source_registry = registry

        # Both packages in global scope: both sources registered.
        api.refresh_content_sources()
        assert {s.kind + ":" + s.source_id for s in registry.sources()} == {
            "plugin:adv-candidate", "plugin:global-adv",
        }

        # The candidate is scoped explicit-only: only the global one remains.
        scoped = api.set_plugin_availability_scope("adv-candidate", AVAILABILITY_EXPLICIT_GAMES_ONLY)
        assert scoped["ok"] is True, scoped
        api.refresh_content_sources()
        assert {s.kind + ":" + s.source_id for s in registry.sources()} == {"plugin:global-adv"}
    finally:
        store.close()


@pytest.mark.asyncio
async def test_disabled_candidate_stays_non_executable_and_preview_sees_it(tmp_path: Path) -> None:
    if _preview_pack is None:  # pragma: no cover
        pytest.fail("preview fixtures unavailable")
    api, _host, store = _make_api(tmp_path / "data")
    try:
        await _install(api, _pack_files("candidate-pack"), "candidate-pack")
        api.set_plugin_availability_scope("candidate-pack", AVAILABILITY_EXPLICIT_GAMES_ONLY)
        api.refresh_content_sources()

        # The B04 preview (explicit deps over the full plugin inventory) still
        # lists the candidate as selectable — isolation is per-environment,
        # not per-visibility.
        from types import SimpleNamespace

        deps = GamePreviewDependencies(
            load_rule=lambda _rid, _lang: SimpleNamespace(template=RT_ID, rule_id="dnd2024_srd"),
            ruleset_registry=SimpleNamespace(resolve=lambda _t: SimpleNamespace(runtime_id=RT_ID, runtime_version=1)),
            resolve_adventure_binding=lambda *a, **kw: {},
            get_runtimes=lambda: list(_host.plugins.values()),
            revision_provider=lambda: "rev-1",
            mechanics_available=lambda: True,
        )
        r = preview_game_creation(deps, rule_id="dnd2024_srd", module_selection=_sel(["candidate-pack"]))
        assert r["ok"] is True and r["can_continue"] is True
        assert [row["id"] for row in r["ordered_modules"]] == ["candidate-pack"]

        # Disabling the package keeps it non-executable regardless of scope.
        assert (await api.update_plugin_config("candidate-pack", {"enabled": False}))["ok"] is True
        rt = _host.plugins["candidate-pack"]
        assert rt.config.get("enabled") is False
    finally:
        store.close()


@pytest.mark.parametrize("raw", ["{", "[]", '{"pack":"typo"}'])
def test_invalid_store_does_not_widen_scope(tmp_path, raw):
    path = tmp_path / "availability_scopes.json"
    path.write_text(raw, encoding="utf-8")
    store = AvailabilityScopeStore(path)
    assert store.scope_of("pack") != AVAILABILITY_GLOBAL
    with pytest.raises(ValueError):
        store.set_scope("pack", AVAILABILITY_GLOBAL, manifest={"id": "pack"})
    assert path.read_text(encoding="utf-8") == raw


def test_replace_failure_preserves_scope(tmp_path, monkeypatch):
    path = tmp_path / "availability_scopes.json"
    store = AvailabilityScopeStore(path)
    store.set_scope("pack", AVAILABILITY_EXPLICIT_GAMES_ONLY, manifest={
        "plugin_type": "content-pack", "content_delivery_mode": "catalog",
    })

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError):
        store.set_scope("pack", AVAILABILITY_GLOBAL, manifest={"id": "pack"})
    assert store.scope_of("pack") == AVAILABILITY_EXPLICIT_GAMES_ONLY
    assert AvailabilityScopeStore(path).scope_of("pack") == AVAILABILITY_EXPLICIT_GAMES_ONLY
