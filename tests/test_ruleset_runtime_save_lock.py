"""Save lock coverage for ``ruleset-runtime`` plugins (semantic digest lock).

A runtime-only save (no content pack) must still be stamped and protected.
Changing runtime code, semantic data, plugin version or ``runtime_version``
locks existing saves until the GM re-stamps; README/locale edits and plugin
disable/enable keep their existing fail-closed semantics.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.engine import module_hooks
from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import content_pack_lock as lock_mod
from src.plugin_host.requirements import parse_ruleset_runtime_declaration
from src.webui.services import content_pack_lock as svc
from src.webui.services import runtime_lock_digest

RT_ID = "wild:core"


@pytest.fixture(autouse=True)
def _restore_lock_providers():
    old_inventory = lock_mod._inventory_provider
    old_drift = lock_mod._environment_drift_provider
    old_get, old_default = svc._service_get_runtimes, svc._service_default_rt
    old_rev, old_comp = svc._service_revision_provider, svc._service_composition_checker
    yield
    lock_mod._inventory_provider = old_inventory
    lock_mod._environment_drift_provider = old_drift
    svc._service_get_runtimes = old_get
    svc._service_default_rt = old_default
    svc._service_revision_provider = old_rev
    svc._service_composition_checker = old_comp
    svc.clear_digest_cache()


def _make_runtime(
    root: Path,
    *,
    plugin_id: str = "wild-rt",
    runtime_id: str = RT_ID,
    version: str = "1.0.0",
    runtime_version: int = 1,
    semantic_files: list[str] | None = None,
    enabled: bool = True,
) -> SimpleNamespace:
    (root / "runtime" / "lib").mkdir(parents=True, exist_ok=True)
    (root / "data").mkdir(exist_ok=True)
    (root / "rules").mkdir(exist_ok=True)
    (root / "locales").mkdir(exist_ok=True)
    (root / "runtime" / "server.mjs").write_text("export const engine = 1;\n", encoding="utf-8")
    (root / "runtime" / "lib" / "engine.js").write_text("export const rules = 1;\n", encoding="utf-8")
    (root / "data" / "species.json").write_text('{"wolf": 1}', encoding="utf-8")
    (root / "rules" / "wild.json").write_text('{"rule_id": "wild"}', encoding="utf-8")
    (root / "README.md").write_text("readme v1", encoding="utf-8")
    (root / "runtime" / "notes.md").write_text("# notes", encoding="utf-8")
    (root / "locales" / "en.json").write_text('{"hi": "a"}', encoding="utf-8")
    block: dict[str, Any] = {
        "runtime_id": runtime_id,
        "runtime_version": runtime_version,
        "contract_version": 1,
        "capabilities": {"authoritative_intents": True, "versioned_state": True},
        "timeout_seconds": 10,
    }
    if semantic_files is not None:
        block["semantic_files"] = semantic_files
    manifest = {
        "schema_version": 1, "id": plugin_id, "name": "Wild runtime", "version": version,
        "plugin_type": "ruleset-runtime", "entrypoint": ["node", "runtime/server.mjs"],
        "permissions": ["ruleset.execute"], "ruleset_runtime": block,
        "contributes": {"rules": ["rules/*.json"]},
        "config_schema": "config.schema.json",
    }
    (root / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    return SimpleNamespace(
        manifest=manifest, directory=root, ruleset_catalogs_root=None,
        ruleset_catalog_directories=(), adventure_packages_root=None,
        adventure_package_directories=(), status="active",
        config={"enabled": enabled},
    )


def _instance(runtime_id: str = RT_ID) -> GameInstance:
    inst = GameInstance(game_key=("web", "lock", "runtime"), run_id="run-rt", gm_uid="gm")
    inst.state = GameState.ACTIVE_ACTION
    inst.modules["ruleset_runtime"] = {
        "binding": {"id": runtime_id, "version": 1, "contract_version": 1},
    }
    return inst


def _setup(runtimes: list[SimpleNamespace]) -> None:
    svc.setup_content_pack_lock(lambda: tuple(runtimes), lambda: RT_ID)


def _restamp(inst: GameInstance) -> tuple[int, dict[str, Any]]:
    async def _run() -> tuple[int, dict[str, Any]]:
        async def save_instance(_value: Any) -> None:
            return None

        return await svc.restamp_game_lock(
            inst, save_instance, lock_mod.evaluate(inst)["stamp_fingerprint"],
        )

    return asyncio.run(_run())


def test_runtime_only_save_stamps_and_locks_on_semantic_change(tmp_path: Path) -> None:
    root = tmp_path / "wild-rt"
    rt = _make_runtime(root, semantic_files=["runtime/lib/*.js", "data/*.json"])
    _setup([rt])

    inst = _instance()
    assert lock_mod.evaluate(inst)["stamped"] is False
    assert inst.modules.get("content_pack_lock") is None

    lock_mod.ensure_stamped(inst)
    pkgs = inst.modules["content_pack_lock"]["packages"]
    assert set(pkgs) == {"wild-rt"}
    assert pkgs["wild-rt"]["version"] == "1.0.0"
    assert pkgs["wild-rt"]["digest"].startswith("sha256:")
    assert lock_mod.evaluate(inst)["locked"] is False
    assert module_hooks.ask(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, inst, default=None) is None

    # Documentation and locale edits are not rule semantics.
    (root / "README.md").write_text("readme changed substantially", encoding="utf-8")
    (root / "runtime" / "notes.md").write_text("# changed notes", encoding="utf-8")
    (root / "locales" / "en.json").write_text('{"hi": "changed"}', encoding="utf-8")
    assert lock_mod.evaluate(inst)["locked"] is False

    # Declared runtime code changes lock the save and block writes.
    (root / "runtime" / "lib" / "engine.js").write_text(
        "export const rules = 2; // changed semantics", encoding="utf-8",
    )
    status = lock_mod.evaluate(inst)
    assert status["locked"] is True
    assert status["diffs"][0]["id"] == "wild-rt"
    assert status["diffs"][0]["change"] == "digest_changed"
    assert module_hooks.ask(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, inst, default=None) is False

    # GM re-stamp records the new digest and unlocks.
    code, body = _restamp(inst)
    assert code == 200 and body["ok"] is True and body["locked"] is False
    assert lock_mod.evaluate(inst)["locked"] is False
    restamped = inst.modules["content_pack_lock"]["packages"]["wild-rt"]["digest"]
    assert restamped != pkgs["wild-rt"]["digest"]


def test_entrypoint_script_change_is_locked(tmp_path: Path) -> None:
    root = tmp_path / "wild-rt"
    rt = _make_runtime(root)
    _setup([rt])
    inst = _instance()
    lock_mod.ensure_stamped(inst)
    assert lock_mod.evaluate(inst)["locked"] is False

    (root / "runtime" / "server.mjs").write_text(
        "export const engine = 2; // bugfix", encoding="utf-8",
    )
    status = lock_mod.evaluate(inst)
    assert status["locked"] is True
    assert status["diffs"][0]["change"] == "digest_changed"


def test_runtime_version_and_plugin_version_changes_lock(tmp_path: Path) -> None:
    root = tmp_path / "wild-rt"
    rt = _make_runtime(root)
    _setup([rt])
    inst = _instance()
    lock_mod.ensure_stamped(inst)

    rt.manifest["ruleset_runtime"]["runtime_version"] = 2
    locked = lock_mod.evaluate(inst)
    assert locked["locked"] is True
    assert locked["diffs"][0]["change"] == "digest_changed"
    rt.manifest["ruleset_runtime"]["runtime_version"] = 1
    assert lock_mod.evaluate(inst)["locked"] is False

    rt.manifest["version"] = "1.1.0"
    version_changed = lock_mod.evaluate(inst)
    assert version_changed["locked"] is True
    assert version_changed["diffs"][0]["change"] == "version_changed"
    assert version_changed["diffs"][0]["actual_version"] == "1.1.0"


def test_runtime_capability_changes_lock_without_a_version_bump(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path / "wild-rt")
    _setup([rt])
    inst = _instance()
    lock_mod.ensure_stamped(inst)
    assert lock_mod.evaluate(inst)["locked"] is False

    capabilities = rt.manifest["ruleset_runtime"]["capabilities"]
    capabilities["authoritative_intents"] = False
    changed = lock_mod.evaluate(inst)
    assert changed["locked"] is True
    assert changed["diffs"][0]["change"] == "digest_changed"

    capabilities["authoritative_intents"] = True
    assert lock_mod.evaluate(inst)["locked"] is False


def test_disabled_or_uninstalled_runtime_locks_and_reenable_unlocks(tmp_path: Path) -> None:
    root = tmp_path / "wild-rt"
    rt = _make_runtime(root)
    runtimes = [rt]
    _setup(runtimes)
    inst = _instance()
    lock_mod.ensure_stamped(inst)
    assert lock_mod.evaluate(inst)["locked"] is False

    rt.config["enabled"] = False
    disabled = lock_mod.evaluate(inst)
    assert disabled["locked"] is True
    assert disabled["diffs"][0]["change"] == "not_enabled"
    assert module_hooks.ask(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, inst, default=None) is False

    rt.config["enabled"] = True
    assert lock_mod.evaluate(inst)["locked"] is False

    runtimes.clear()
    missing = lock_mod.evaluate(inst)
    assert missing["locked"] is True
    assert missing["diffs"][0]["change"] == "not_enabled"


def test_only_bound_runtime_is_stamped(tmp_path: Path) -> None:
    other_rt = _make_runtime(
        tmp_path / "other-rt", plugin_id="other-rt", runtime_id="other:core",
    )
    bound_rt = _make_runtime(tmp_path / "wild-rt")
    _setup([other_rt, bound_rt])
    inst = _instance()
    lock_mod.ensure_stamped(inst)
    assert set(inst.modules["content_pack_lock"]["packages"]) == {"wild-rt"}
    assert lock_mod.evaluate(inst)["locked"] is False


def test_semantic_files_declaration_validation() -> None:
    default = parse_ruleset_runtime_declaration({"ruleset_runtime": {"runtime_id": RT_ID}})
    assert default["semantic_files"] == []
    normalized = parse_ruleset_runtime_declaration({"ruleset_runtime": {
        "runtime_id": RT_ID,
        "semantic_files": ["runtime\\lib\\*.js", "data/*.json"],
    }})
    assert normalized["semantic_files"] == ["runtime/lib/*.js", "data/*.json"]

    invalid_payloads = [
        "runtime/lib/*.js",
        [123],
        [""],
        ["/etc/passwd"],
        ["C:/secrets/x.js"],
        ["../outside.js"],
        ["locales/en.json"],
        ["README.md"],
        ["docs/guide.md"],
        ["readme.txt"],
        [f"runtime/file-{index}.js" for index in range(65)],
    ]
    for semantic_files in invalid_payloads:
        with pytest.raises(ValueError):
            parse_ruleset_runtime_declaration({"ruleset_runtime": {
                "runtime_id": RT_ID, "semantic_files": semantic_files,
            }})


def test_semantic_file_set_fails_closed(tmp_path: Path) -> None:
    root = tmp_path / "wild-rt"
    rt = _make_runtime(root, semantic_files=["runtime/missing/*.js"])
    with pytest.raises(runtime_lock_digest.RuntimeLockError):
        runtime_lock_digest.runtime_semantic_digest(rt)
    _setup([rt])
    with pytest.raises(runtime_lock_digest.RuntimeLockError):
        svc.candidate_entries([rt], _instance(), RT_ID)

    ok_rt = _make_runtime(tmp_path / "ok-rt", semantic_files=["runtime/lib/*.js"])
    outside = tmp_path / "outside.js"
    outside.write_text("secret", encoding="utf-8")
    link = ok_rt.directory / "runtime" / "lib" / "linked.js"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        link = None
    if link is not None:
        with pytest.raises(runtime_lock_digest.RuntimeLockError):
            runtime_lock_digest.runtime_semantic_digest(ok_rt)


def test_semantic_file_limits_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "wild-rt"
    rt = _make_runtime(root, semantic_files=["runtime/lib/*.js", "data/*.json"])
    monkeypatch.setattr(runtime_lock_digest, "MAX_SEMANTIC_FILES", 1)
    with pytest.raises(runtime_lock_digest.RuntimeLockError):
        runtime_lock_digest.runtime_semantic_digest(rt)
    monkeypatch.setattr(runtime_lock_digest, "MAX_SEMANTIC_FILES", 512)
    monkeypatch.setattr(runtime_lock_digest, "MAX_SEMANTIC_BYTES", 10)
    with pytest.raises(runtime_lock_digest.RuntimeLockError):
        runtime_lock_digest.runtime_semantic_digest(rt)


def test_digest_ignores_docs_and_changes_with_semantics(tmp_path: Path) -> None:
    root = tmp_path / "wild-rt"
    rt = _make_runtime(root, semantic_files=["runtime/lib/*.js", "data/*.json"])
    svc.clear_digest_cache()
    base = runtime_lock_digest.runtime_semantic_digest(
        rt, manifest=rt.manifest,
        declaration=parse_ruleset_runtime_declaration(rt.manifest),
        base_files=svc._data_files_for_digest(rt, rt.manifest),
    )
    (root / "README.md").write_text("changed readme text", encoding="utf-8")
    (root / "locales" / "en.json").write_text('{"hi": "longer text"}', encoding="utf-8")
    assert runtime_lock_digest.runtime_semantic_digest(
        rt, manifest=rt.manifest,
        declaration=parse_ruleset_runtime_declaration(rt.manifest),
        base_files=svc._data_files_for_digest(rt, rt.manifest),
    ) == base

    (root / "data" / "species.json").write_text('{"wolf": 2}', encoding="utf-8")
    changed = runtime_lock_digest.runtime_semantic_digest(
        rt, manifest=rt.manifest,
        declaration=parse_ruleset_runtime_declaration(rt.manifest),
        base_files=svc._data_files_for_digest(rt, rt.manifest),
    )
    assert changed != base
    (root / "data" / "species.json").write_text('{"wolf": 1}', encoding="utf-8")
    assert runtime_lock_digest.runtime_semantic_digest(
        rt, manifest=rt.manifest,
        declaration=parse_ruleset_runtime_declaration(rt.manifest),
        base_files=svc._data_files_for_digest(rt, rt.manifest),
    ) == base

    (root / "rules" / "wild.json").write_text('{"rule_id": "wild", "v": 2}', encoding="utf-8")
    assert runtime_lock_digest.runtime_semantic_digest(
        rt, manifest=rt.manifest,
        declaration=parse_ruleset_runtime_declaration(rt.manifest),
        base_files=svc._data_files_for_digest(rt, rt.manifest),
    ) != base


def test_digest_ignores_docs_matched_by_broad_semantic_glob(tmp_path: Path) -> None:
    root = tmp_path / "wild-rt"
    rt = _make_runtime(root, semantic_files=["runtime/**"])
    svc.clear_digest_cache()
    declaration = parse_ruleset_runtime_declaration(rt.manifest)

    def digest() -> str:
        return runtime_lock_digest.runtime_semantic_digest(
            rt, manifest=rt.manifest, declaration=declaration,
            base_files=svc._data_files_for_digest(rt, rt.manifest),
        )

    base = digest()
    (root / "runtime" / "notes.md").write_text("# changed notes", encoding="utf-8")
    assert digest() == base
    (root / "runtime" / "lib" / "engine.js").write_text(
        "export const rules = 2;", encoding="utf-8",
    )
    assert digest() != base
