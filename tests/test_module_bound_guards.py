"""Module bound-game guards 测试（LIFE-01，母方案 §35/§36/§37/§124）。

覆盖：绑定存档存在时 uninstall/disable/update 被阻断并给出受影响存档清单、
未绑定时放行、非保护动作不受影响、坏包不拖垮检查。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from src.plugin_host.host import PluginHost
from src.adventures.registry import AdventureSourceRegistry
from src.webui.services.modules import (
    ModuleInUse,
    assert_module_action_allowed,
    module_bound_games,
)


class _Deps:
    def __init__(self, host: PluginHost, registry: AdventureSourceRegistry, instances: list) -> None:
        self.plugin_host = host
        self.adventure_registry = registry
        self.list_instances = lambda: instances


def _make_module(
    tmp_path: Path, *, locale_fields: dict | None = None,
) -> tuple[PluginHost, AdventureSourceRegistry]:
    plugins_root = tmp_path / "plugins"
    plugin_dir = plugins_root / "castle-module"
    (plugin_dir / "adventures" / "castle").mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(json.dumps({
        "schema_version": 1, "id": "castle-module", "name": "Castle",
        "version": "1.0.0", "plugin_type": "content-pack",
        "content_profile": "adventure-module", "content_delivery_mode": "catalog",
        "adventure_packages": ["adventures/castle"], "contributes": {},
    }), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    package = plugin_dir / "adventures" / "castle"
    package.mkdir(parents=True, exist_ok=True)
    shutil.copytree(Path("templates/adventures/lanterns_of_greymoor"), package, dirs_exist_ok=True)
    manifest_path = package / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["adventure_id"] = "plugin:castle-quest"
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    for path in (package / "locales").glob("*/adventure.json"):
        locale_payload = json.loads(path.read_text(encoding="utf-8"))
        locale_payload["fields"].update(locale_fields or {})
        path.write_text(json.dumps(locale_payload, ensure_ascii=False), encoding="utf-8")

    host = PluginHost(plugins_dir=plugins_root, data_dir=tmp_path / "data")
    _, runtime = host._load_runtime(plugin_dir)
    runtime.status = "enabled"
    host.plugins["castle-module"] = runtime

    registry = AdventureSourceRegistry.from_directories(None, None)
    from src.webui.api import WebAPI

    api = WebAPI.__new__(WebAPI)
    api._adventure_source_registry = registry
    api._plugins = host
    api._sync_plugin_adventure_sources()
    return host, registry


def test_uninstall_blocked_with_game_list_when_bound(tmp_path: Path) -> None:
    from src.engine.game_instance import GameInstance

    host, registry = _make_module(tmp_path)
    bound_game = GameInstance(game_key=("web", "room-a", "bot"))
    bound_game.world_id = "greymoor"
    assert bound_game.bind_adventure({
        "adventure_id": "plugin:castle-quest", "version": "1", "format": "v1",
        "content_digest": "deadbeef", "world_id": "greymoor",
    })
    deps = _Deps(host, registry, [bound_game])

    games = module_bound_games(deps, "castle-module")
    assert games == [{
        "game_key": "web|room-a|bot",
        "adventure_id": "plugin:castle-quest",
        "run_id": bound_game.run_id,
    }]

    with pytest.raises(ModuleInUse) as excinfo:
        assert_module_action_allowed(deps, "castle-module", "uninstall")
    assert excinfo.value.games[0]["game_key"] == "web|room-a|bot"
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(deps, "castle-module", "disable")
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(deps, "castle-module", "update")


def test_unbound_module_actions_are_allowed(tmp_path: Path) -> None:
    host, registry = _make_module(tmp_path)
    deps = _Deps(host, registry, [])
    for action in ("uninstall", "disable", "update"):
        assert_module_action_allowed(deps, "castle-module", action)  # 不抛


def test_non_protected_actions_pass_even_when_bound(tmp_path: Path) -> None:
    from src.engine.game_instance import GameInstance

    host, registry = _make_module(tmp_path)
    bound_game = GameInstance(game_key=("web", "room-a", "bot"))
    deps = _Deps(host, registry, [bound_game])
    assert_module_action_allowed(deps, "castle-module", "start")  # 不抛
    assert_module_action_allowed(deps, "castle-module", "view")   # 不抛


def test_unknown_module_has_no_bound_games(tmp_path: Path) -> None:
    host, registry = _make_module(tmp_path)
    deps = _Deps(host, registry, [])
    assert module_bound_games(deps, "nope") == []
    assert_module_action_allowed(deps, "nope", "uninstall")  # 不抛


def test_malformed_display_field_never_breaks_reads_or_save_protection(tmp_path: Path) -> None:
    """Imported packages are untrusted: a non-object ``tutorial`` crashed the
    module detail and the mutation guard with a 500 (runtime log 2026-11-30).
    Reads degrade to the manifest identity and the adventure id still protects
    the bound save."""
    from src.engine.game_instance import GameInstance
    from src.webui.services.modules import module_detail

    host, registry = _make_module(tmp_path, locale_fields={"tutorial": "a plain string"})
    bound = GameInstance(game_key=("web", "room-a", "bot"))
    bound.world_id = "greymoor"
    assert bound.bind_adventure({
        "adventure_id": "plugin:castle-quest", "version": "1", "format": "v1",
        "content_digest": "deadbeef", "world_id": "greymoor",
    })
    deps = _Deps(host, registry, [bound])

    detail = module_detail(deps, "castle-module")
    assert detail["ok"] is True
    [row] = detail["module"]["adventures"]
    assert row["adventure_id"] == "plugin:castle-quest"
    assert row["name"] == "plugin:castle-quest"
    assert row["summary"] == ""
    assert [game["game_key"] for game in detail["module"]["bound_games"]] == ["web|room-a|bot"]
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(deps, "castle-module", "uninstall")


@pytest.mark.parametrize("source_kind", ["user", "builtin"])
def test_missing_source_id_keeps_module_protected(tmp_path: Path, source_kind: str) -> None:
    from src.engine.game_instance import GameInstance, GameRegistry
    from src.engine.persistence import scan_save_metadata

    host, registry = _make_module(tmp_path)
    binding = {"adventure_id": "plugin:castle-quest", "source_kind": source_kind}
    game = GameInstance(game_key=("web", "active", "bot"))
    game.adventure_binding = binding
    deps = _Deps(host, registry, [game])
    saves = GameRegistry(tmp_path / "saves")
    path = saves.save_dir / "web,paused,bot"
    path.mkdir(parents=True)
    state = path / "state.json"
    state.write_text(json.dumps({"adventure_binding": binding}), encoding="utf-8")
    deps.list_save_metadata = lambda: scan_save_metadata(saves)
    assert [row["game_key"] for row in module_bound_games(deps, "castle-module")] == [
        "web|active|bot", "web|paused|bot",
    ]
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(deps, "castle-module", "uninstall")

    # An explicit empty ID is valid for both user and builtin sources.
    binding["source_id"] = ""
    state.write_text(json.dumps({"adventure_binding": binding}), encoding="utf-8")
    assert module_bound_games(deps, "castle-module") == []


def test_source_aware_binding_only_blocks_its_own_module(tmp_path: Path) -> None:
    """Same adventure id in two modules must not over-block the other source."""

    from src.engine.game_instance import GameInstance
    from src.webui.api import WebAPI

    host, registry = _make_module(tmp_path)
    second_dir = host.plugins_dir / "tower-module"
    shutil.copytree(host.plugins_dir / "castle-module", second_dir)
    plugin_json = second_dir / "plugin.json"
    manifest = json.loads(plugin_json.read_text(encoding="utf-8"))
    manifest["id"] = "tower-module"
    plugin_json.write_text(json.dumps(manifest), encoding="utf-8")
    _, second_runtime = host._load_runtime(second_dir)
    second_runtime.status = "enabled"
    host.plugins["tower-module"] = second_runtime
    api = WebAPI.__new__(WebAPI)
    api._adventure_source_registry = registry
    api._plugins = host
    api._sync_plugin_adventure_sources()

    bound = GameInstance(game_key=("web", "source-aware", "bot"))
    bound.world_id = "greymoor"
    assert bound.bind_adventure({
        "adventure_id": "plugin:castle-quest", "version": "1", "format": "v1",
        "content_digest": "deadbeef", "world_id": "greymoor",
        "source_kind": "plugin", "source_id": "castle-module",
    })
    deps = _Deps(host, registry, [bound])
    assert [row["game_key"] for row in module_bound_games(deps, "castle-module")] == [
        "web|source-aware|bot",
    ]
    assert module_bound_games(deps, "tower-module") == []

    # Neither a local game nor a persisted builtin save belongs to either plugin.
    bound.adventure_binding.update(source_kind="user", source_id="")
    deps.list_save_metadata = lambda: [{
        "game_key": "web|builtin|bot", "adventure_id": "plugin:castle-quest",
        "source_kind": "builtin", "source_id": "", "metadata_readable": True,
    }]
    for module_id in ("castle-module", "tower-module"):
        assert module_usages(deps, module_id)["total_games"] == 0
        assert_module_action_allowed(deps, module_id, "uninstall")

    # Legacy saves have no source proof, so both candidates remain blocked.
    bound.adventure_binding.pop("source_kind")
    bound.adventure_binding.pop("source_id")
    deps.list_save_metadata = lambda: [{
        "game_key": "web|incomplete|bot", "adventure_id": "plugin:castle-quest",
        "source_kind": "plugin", "metadata_readable": True,
    }]
    for module_id in ("castle-module", "tower-module"):
        assert [row["game_key"] for row in module_bound_games(deps, module_id)] == [
            "web|incomplete|bot", "web|source-aware|bot",
        ]


# ---- LIFE-02：使用索引 ----

from src.webui.services.modules import module_usages  # noqa: E402


def test_module_usages_groups_games_by_adventure(tmp_path: Path) -> None:
    from src.engine.game_instance import GameInstance

    host, registry = _make_module(tmp_path)
    bound = GameInstance(game_key=("web", "room-a", "bot"))
    bound.world_id = "greymoor"
    assert bound.bind_adventure({
        "adventure_id": "plugin:castle-quest", "version": "1", "format": "v1",
        "content_digest": "sha256:aaa", "world_id": "greymoor",
    })
    unbound = GameInstance(game_key=("web", "room-b", "bot"))
    deps = _Deps(host, registry, [bound, unbound])

    result = module_usages(deps, "castle-module")
    assert result["ok"] is True
    assert result["total_games"] == 1
    usage = result["usages"][0]
    assert usage["adventure_id"] == "plugin:castle-quest"
    assert usage["games"][0]["game_key"] == "web|room-a|bot"
    assert usage["games"][0]["content_digest"] == "sha256:aaa"

    result = module_usages(deps, "nope")
    assert result == {"ok": False, "error_code": "MODULE_NOT_FOUND"}


@pytest.mark.parametrize("snapshot, protects", [("c" * 64, False), ("", True), ("invalid", True)])
def test_playtest_binding_is_private_only_with_a_valid_snapshot(tmp_path, snapshot, protects):
    from src.engine.game_instance import GameInstance, GameRegistry
    from src.engine.persistence import scan_save_metadata

    host, registry = _make_module(tmp_path)
    binding = {"adventure_id": "plugin:castle-quest", "source_kind": "playtest", "source_id": snapshot}
    game = GameInstance(game_key=("web", "active", "bot"))
    game.adventure_binding = binding
    deps = _Deps(host, registry, [game])
    saves = GameRegistry(tmp_path / "saves")
    path = saves.save_dir / "web,paused,bot"
    path.mkdir(parents=True)
    (path / "state.json").write_text(json.dumps({"adventure_binding": binding}), encoding="utf-8")
    deps.list_save_metadata = lambda: scan_save_metadata(saves)
    rows = module_bound_games(deps, "castle-module")
    assert len(rows) == (2 if protects else 0)
    if not protects:
        assert_module_action_allowed(deps, "castle-module", "uninstall")
