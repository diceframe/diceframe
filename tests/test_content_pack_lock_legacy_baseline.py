"""Legacy-save baseline documentation for the per-save content-pack lock.

Synthetic fixtures only (self-made packs, no third-party content). These tests
record the CURRENT behavior of the lock and save isolation so later changes can
be compared against this baseline:

1. Two games sharing one world never write into each other's saves; enabling a
   pack for one game does not mutate the other game's stored bytes or stamp.
2. A legacy unstamped save stamps from the *currently enabled* list on its
   first authoritative persist (documented current rule).
3. A stamped old save IS protectively locked (``patch_added``) when a new
   applicable pack is enabled for a different game in the same world —
   recorded as the known conservative-locking conflict to revisit.
4. Empty/absent package baselines fail closed: a stamp with zero packages is
   invalid (``stamp_invalid``), and stamping an environment with no applicable
   packs leaves the save unstamped (missing is never "explicitly empty").
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.engine.modules import content_pack_lock as lock_mod
from src.webui.services import content_pack_lock as svc
from tests.test_module_install_hardening import _make_api
from tests.test_dnd2024_content_pack_save_lock import (
    RT_ID,
    _install,
    _make_real_game,
    _pack_files,
)


def _empty_stamp_instance() -> SimpleNamespace:
    return SimpleNamespace(modules={}, adventure_binding={})


@pytest.mark.asyncio
async def test_same_world_pair_isolated_and_legacy_first_stamp_uses_current_enabled(tmp_path: Path) -> None:
    """Two same-world games never cross-write; legacy stamp records current enables."""
    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
        )
        # Game A exists BEFORE any pack is installed: a legacy unstamped save.
        game_a = _make_real_game(api, "legacy-a")
        game_a.set_world("shared_fantasy", "Shared Fantasy")
        await api.save_game_instance(game_a)
        a_save_path = api._reg.save_package_state_path(tuple(game_a.game_key))
        a_bytes_before = a_save_path.read_bytes()
        assert "content_pack_lock" not in game_a.modules

        # A pack is installed and enabled FOR GAME B's purposes.
        await _install(api, _pack_files("pair-pack"), "pair-pack")

        # Game B is created afterwards in the same world and stamps lazily.
        game_b = _make_real_game(api, "member-b")
        game_b.set_world("shared_fantasy", "Shared Fantasy")
        await api.save_game_instance(game_b)
        assert set(game_b.modules["content_pack_lock"]["packages"]) == {"pair-pack"}

        # Game A's stored bytes are byte-identical and its memory slot untouched:
        # installing/enabling a pack for B must never mutate another save.
        assert a_save_path.read_bytes() == a_bytes_before
        assert "content_pack_lock" not in game_a.modules
        assert game_a.run_writable() is True

        # Reloading A from disk yields the same unstamped legacy semantics.
        api._reg._instances.clear()
        recovered = {inst.game_key: inst for inst in await api._reg.recover_all()}
        reloaded_a = recovered[tuple(game_a.game_key)]
        assert lock_mod.evaluate(reloaded_a)["stamped"] is False
        assert reloaded_a.run_writable() is True
        assert lock_mod.evaluate(recovered[tuple(game_b.game_key)])["stamped"] is True

        # Documented current rule: A's FIRST authoritative persist stamps the
        # currently enabled list (not the list A historically ran with).  A
        # plain save of an existing state.json does not re-run stamping hooks;
        # the stamp happens inside a real admitted write.
        async with reloaded_a.authoritative_write():
            await api.save_game_instance(reloaded_a)
        assert set(reloaded_a.modules["content_pack_lock"]["packages"]) == {"pair-pack"}
        assert reloaded_a.run_writable() is True
    finally:
        store.close()


@pytest.mark.asyncio
async def test_stamped_game_conservatively_locked_by_pack_enabled_for_other_game(tmp_path: Path) -> None:
    """Recorded conflict: a new pack for game B protectively locks stamped game A."""
    api, _host, store = _make_api(tmp_path / "data")
    try:
        svc.setup_content_pack_lock(
            lambda: list(_host.plugins.values()), lambda: RT_ID,
        )
        await _install(api, _pack_files("base-pack"), "base-pack")
        game_a = _make_real_game(api, "stamped-a")
        game_a.set_world("shared_fantasy", "Shared Fantasy")
        await api.save_game_instance(game_a)
        a_baseline = dict(game_a.modules["content_pack_lock"]["packages"])
        assert set(a_baseline) == {"base-pack"}
        assert game_a.run_writable() is True

        # A second pack is enabled for another game in the same world.
        await _install(api, _pack_files("pair-pack"), "pair-pack")

        # Current behavior: A is now READ-ONLY with a patch_added diff, even
        # though the pack was meant for game B.  A's own baseline is unchanged.
        status = lock_mod.evaluate(game_a)
        assert status["locked"] is True, status
        assert any(
            d.get("id") == "pair-pack" and d.get("change") == "patch_added"
            for d in status["diffs"]
        ), status["diffs"]
        assert game_a.run_writable() is False
        assert set(game_a.modules["content_pack_lock"]["packages"]) == set(a_baseline)

        # Removing the pack from the environment restores writability without
        # touching A's stamp (no silent rebaseline).
        _host.plugins.pop("pair-pack", None)
        svc.clear_digest_cache()
        assert lock_mod.evaluate(game_a)["locked"] is False
        assert game_a.run_writable() is True
        assert set(game_a.modules["content_pack_lock"]["packages"]) == set(a_baseline)
    finally:
        store.close()


def test_empty_and_missing_baselines_fail_closed() -> None:
    """A zero-package stamp is invalid; no applicable packs leaves the save unstamped."""
    inst = _empty_stamp_instance()

    # Missing slot: unstamped, unlocked, and nothing materializes on evaluate.
    status = lock_mod.evaluate(inst)
    assert status == {"stamped": False, "locked": False, "stamp_fingerprint": "", "diffs": []}
    assert "content_pack_lock" not in inst.modules

    # A stamp whose packages dict is EMPTY is corrupt, not "explicitly empty":
    # it fails closed as locked so absence can never be claimed as a choice.
    inst.modules["content_pack_lock"] = {
        "schema_version": lock_mod.SCHEMA_VERSION,
        "stamp_fingerprint": "sha256:" + "0" * 64,
        "runtime_id": RT_ID,
        "packages": {},
    }
    status_empty = lock_mod.evaluate(inst)
    assert status_empty["stamped"] is True and status_empty["locked"] is True
    assert status_empty["diffs"] == [{"id": "", "change": "stamp_invalid"}]
    assert lock_mod._write_allowed(inst) is False

    # Rebaselining to zero packages DROPS the slot entirely (never persists an
    # empty stamp), which matches the GM empty-domain restamp contract.
    inst.modules.pop("content_pack_lock")
    inst.modules["content_pack_lock"] = {
        "schema_version": lock_mod.SCHEMA_VERSION,
        "stamp_fingerprint": "sha256:" + "0" * 64,
        "runtime_id": RT_ID,
        "packages": {"stale": {"version": "1.0.0", "digest": "sha256:" + "1" * 64}},
    }
    assert lock_mod.rebase_lock(inst, {}) == ""
    assert "content_pack_lock" not in inst.modules

    # ensure_stamped with an inventory of no applicable packs leaves no slot.
    lock_mod.set_inventory_provider(lambda _inst, _pids: {})
    try:
        fresh = _empty_stamp_instance()
        lock_mod.ensure_stamped(fresh)
        assert "content_pack_lock" not in fresh.modules
    finally:
        lock_mod.set_inventory_provider(None)


def test_stamped_save_package_entries_carry_version_and_semantic_digest(tmp_path: Path) -> None:
    """Baseline entries pin both version and rule-semantic digest (hot-update detectable)."""
    root = tmp_path / "pack"
    root.mkdir()
    rt = SimpleNamespace(
        manifest={
            "id": "baseline-pack", "version": "2.0.0", "plugin_type": "content-pack",
            "ruleset_catalogs": ["packs/dnd2024"],
            "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
        },
        directory=root, ruleset_catalogs_root=root,
        ruleset_catalog_directories=("packs/dnd2024",),
        status="active", config={"enabled": True},
    )
    (root / "packs" / "dnd2024").mkdir(parents=True)
    (root / "packs" / "dnd2024" / "monsters.json").write_text("[]", encoding="utf-8")
    svc.clear_digest_cache()
    inst = _empty_stamp_instance()
    inst.modules["ruleset_runtime"] = {"binding": {"id": RT_ID}}
    entries = svc.candidate_entries([rt], inst, RT_ID)
    assert set(entries) == {"baseline-pack"}
    entry = entries["baseline-pack"]
    assert entry["version"] == "2.0.0"
    assert entry["digest"].startswith("sha256:")

    # A rule-data-only change (same version) must change the digest the lock compares.
    (root / "packs" / "dnd2024" / "monsters.json").write_text(
        json.dumps([{"id": "wolf", "hp": 30}]), encoding="utf-8",
    )
    svc.clear_digest_cache()
    entries_after = svc.candidate_entries([rt], inst, RT_ID)
    assert entries_after["baseline-pack"]["version"] == "2.0.0"
    assert entries_after["baseline-pack"]["digest"] != entry["digest"]
