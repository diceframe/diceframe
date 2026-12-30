"""插件 content pack 域测试（自 test_plugin_host 拆分）。"""

from __future__ import annotations

import io
import json
import re
import textwrap
import zipfile
import base64

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from src.engine.modules import narrative_notes
from src.plugin_host import PluginHost
from src.plugin_host.runtime_protocol import PluginInvocationError, PluginProtocolError
from src.rules.rule_system import RuleSystem
from src.webui.services import content_pack_maps as content_pack_map_service
from src.webui.services import maps as map_service
from src.webui.services import plugins as plugin_service
from src.webui.services import rules as rule_service
from src.webui.services import worlds as world_service


from plugin_host_common import write_plugin, write_png, make_plugin_zip
from src.engine.participant_view import Viewer

GM_VIEWER = Viewer("gm", "gm")

class ContentMapApiFacade:
    """Minimal WebAPI map-packaging facade used by service unit tests."""

    @staticmethod
    def resolve_map_background_file(selection):
        del selection
        return None

    def package_content_map(self, *args, **kwargs):
        dependencies = content_pack_map_service.ContentMapDependencies(
            resolve_background_file=self.resolve_map_background_file,
        )
        return content_pack_map_service.package_content_map(
            dependencies, *args, **kwargs
        )


def _plugin_content_dependencies(api) -> plugin_service.PluginContentDependencies:
    host = getattr(api, "_plugins", None)
    lorebook = getattr(api, "_lore", None)
    registry = getattr(api, "_reg", None)
    list_games = getattr(registry, "list_all", lambda: []) if registry else lambda: []
    plugin_asset = getattr(
        api,
        "plugin_asset_path",
        lambda plugin_id, relative_path: host.public_asset_path(
            plugin_id, relative_path,
        ),
    )
    return plugin_service.PluginContentDependencies(
        plugin_host=host,
        store=plugin_service.PluginContentStoreDependencies(
            lorebook=lorebook,
            list_games=list_games,
            list_character_cards=getattr(api, "list_character_cards", lambda: {"cards": []}),
            save_character_card=getattr(
                api, "save_character_card", lambda _card: {"ok": False}
            ),
            delete_character_card=getattr(
                api, "delete_character_card", lambda _card_id: {"ok": True}
            ),
            save_entry=getattr(api, "save_entry", lambda _entry: {"ok": False}),
        ),
        portraits=plugin_service.PluginPortraitDependencies(
            plugin_asset_path=plugin_asset,
            avatar_file=getattr(api, "avatar_file", lambda _asset_id: None),
            generated_image_file=getattr(
                api, "generated_image_file", lambda _asset_id: None
            ),
            save_avatar_upload=getattr(
                api, "save_avatar_upload", lambda _data, _name: {"ok": False}
            ),
        ),
    )


def _plugin_lifecycle_dependencies(api) -> plugin_service.PluginLifecycleDependencies:
    content = _plugin_content_dependencies(api)
    return plugin_service.PluginLifecycleDependencies(
        plugin_host=content.plugin_host,
        content=content,
    )


def _plugin_export_dependencies(api) -> plugin_service.PluginExportDependencies:
    host = getattr(api, "_plugins", None)
    return plugin_service.PluginExportDependencies(
        plugin_host=host,
        lorebook=getattr(api, "_lore", None),
        rules_dir=getattr(api, "_rules_dir"),
        list_character_cards=getattr(api, "list_character_cards", lambda: {"cards": []}),
        media=plugin_service.PluginExportMediaDependencies(
            package_scene_image=getattr(
                api, "package_scene_image", lambda _reference, _files: None
            ),
            package_content_map=getattr(
                api, "package_content_map", lambda *_args, **_kwargs: None
            ),
            avatar_file=getattr(api, "avatar_file", lambda _asset_id: None),
            generated_image_file=getattr(
                api, "generated_image_file", lambda _asset_id: None
            ),
            plugin_asset_path=getattr(
                api,
                "plugin_asset_path",
                lambda plugin_id, relative_path: host.public_asset_path(
                    plugin_id, relative_path,
                ),
            ),
        ),
    )


async def _unused_map_save(_instance):
    return None


def _map_dependencies(api) -> map_service.MapDependencies:
    plugin_host = getattr(api, "_plugins", None)
    load_world_template = getattr(api, "_load_world_template", None)
    return map_service.MapDependencies(
        get_instance=api._reg.get,
        parse_game_key=api._parse_key,
        list_lore_entries=api._lore.list_entries,
        list_map_assets=(
            plugin_host.list_map_assets
            if plugin_host is not None
            else lambda _world_id: {
                "maps": [], "locations": [], "icons": [], "scenes": [],
            }
        ),
        validate_background_selection=lambda _selection: {"kind": "auto"},
        save_instance=_unused_map_save,
        load_world_template=(
            load_world_template
            if callable(load_world_template)
            else lambda _world_id: None
        ),
        map_background_file=lambda _asset_id: None,
        generated_image_file=lambda _asset_id: None,
    )


def test_import_all_plugin_content_imports_characters_and_entries(tmp_path):
    from src.webui.services.plugins import import_all_plugin_content

    plugins = tmp_path / "plugins"
    write_plugin(plugins, "packs", plugin_type="content-pack", entrypoint=False,
                 manifest_extra={"docs": "README.md", "contributes": {
                     "characters": ["characters/*.json"],
                     "npcs": ["npc/*.json"],
                     "classes": ["classes/*.json"],
                 }})
    (plugins / "packs" / "characters").mkdir()
    (plugins / "packs" / "npc").mkdir()
    (plugins / "packs" / "classes").mkdir()
    (plugins / "packs" / "characters" / "hero.json").write_text(json.dumps({
        "id": "hero", "character_name": "Hero", "attributes": {}, "skills": []}), encoding="utf-8")
    (plugins / "packs" / "npc" / "mentor.json").write_text(json.dumps({
        "id": "mentor", "name": "Mentor", "description": "old mentor"}), encoding="utf-8")
    (plugins / "packs" / "classes" / "scout.json").write_text(json.dumps({
        "id": "scout", "name": "Scout", "description": "old scout"}), encoding="utf-8")
    data_dir = tmp_path / "data"
    cfg = data_dir / "packs"
    cfg.mkdir(parents=True)
    (cfg / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(plugins, data_dir)
    host.discover()

    class _Lore:
        worlds = {"w1": {"id": "w1", "name": "W"}}
        entries = {}
        def get_world(self, wid): return self.worlds.get(wid)
        def get_entry(self, eid): return self.entries.get(eid)
    class _Api:
        def __init__(self):
            self._plugins = host
            self._lore = _Lore()
            self.cards = []
        def save_character_card(self, card): self.cards.append(card); return {"ok": True}
        def save_entry(self, e): self._lore.entries[e["id"]] = e; return {"ok": True}

    api = _Api()
    result = import_all_plugin_content(_plugin_content_dependencies(api), "packs", "w1")

    assert result["ok"] is True
    assert result["imported_count"] == 3
    assert len(api.cards) == 1
    assert len(api._lore.entries) == 2


def test_plugin_content_import_can_target_standalone_canonical_book(tmp_path):
    """Book scoped imports do not require a legacy world projection."""
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "standalone-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {"npcs": ["npc/*.json"]}},
    )
    (plugins / "standalone-pack" / "npc").mkdir()
    (plugins / "standalone-pack" / "npc" / "guide.json").write_text(
        json.dumps({"id": "guide", "name": "Guide", "description": "A guide"}),
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    (data_dir / "standalone-pack").mkdir(parents=True)
    (data_dir / "standalone-pack" / "config.json").write_text(
        json.dumps({"enabled": True}), encoding="utf-8",
    )
    host = PluginHost(plugins, data_dir)
    host.discover()

    class _Lore:
        def __init__(self):
            self.books = {"standalone-book": {"id": "standalone-book"}}
            self.entries = {}

        def get_lorebook(self, book_id):
            return self.books.get(book_id)

        def bound_world_projection_for_book(self, book_id):
            return None

        def get_world(self, world_id):
            return None

        def get_entry(self, entry_id):
            return self.entries.get(entry_id)

        def add_book_entry(self, book_id, entry):
            payload = dict(entry)
            payload["book_id"] = book_id
            payload["world_id"] = None
            self.entries[payload["id"]] = payload

    class _Api:
        def __init__(self):
            self._plugins = host
            self._lore = _Lore()

        def save_character_card(self, card):
            return {"ok": True, "card": card}

        def save_entry(self, entry):
            return {"ok": False, "error": "legacy world writer should not be used"}

    api = _Api()
    dependencies = _plugin_content_dependencies(api)

    single = plugin_service.import_plugin_content(
        dependencies, "npc", "guide", "standalone-pack", target_book_id="standalone-book",
    )
    batch = plugin_service.import_all_plugin_content(
        dependencies, "standalone-pack", target_book_id="standalone-book",
    )

    assert single["ok"] is True
    assert single["entry"]["book_id"] == "standalone-book"
    assert single["entry"]["world_id"] == ""
    assert batch["ok"] is True
    assert batch["imported_count"] == 1
    assert len(api._lore.entries) == 1
    saved = next(iter(api._lore.entries.values()))
    assert saved["book_id"] == "standalone-book"
    assert saved["world_id"] is None


def test_content_pack_portraits_preview_and_import_as_local_uploads(tmp_path):
    from src.webui.services.plugins import import_all_plugin_content

    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "portrait-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={
            "contributes": {
                "characters": ["characters/*.json"],
                "npcs": ["npc/*.json"],
                "portraits": ["assets/portraits/*"],
            }
        },
    )
    pack = plugins / "portrait-pack"
    (pack / "characters").mkdir()
    (pack / "npc").mkdir()
    portrait_dir = pack / "assets" / "portraits"
    portrait_dir.mkdir(parents=True)
    portrait_path = portrait_dir / "mira.png"
    portrait_path.write_bytes(b"\x89PNG\r\n\x1a\nportrait-test")
    portable_portrait = {"kind": "asset", "path": "assets/portraits/mira.png"}
    (pack / "characters" / "hero.json").write_text(
        json.dumps({
            "id": "hero",
            "character_name": "Hero",
            "attributes": {},
            "skills": [],
            "portrait": portable_portrait,
        }),
        encoding="utf-8",
    )
    (pack / "npc" / "mira.json").write_text(
        json.dumps({
            "id": "mira",
            "name": "Mira",
            "description": "guide",
            "portrait": portable_portrait,
        }),
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    config_dir = data_dir / "portrait-pack"
    config_dir.mkdir(parents=True)
    (config_dir / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(plugins, data_dir)
    host.discover()

    resources = host.list_content_resources()
    expected_runtime_portrait = {
        "kind": "plugin",
        "plugin_id": "portrait-pack",
        "path": "assets/portraits/mira.png",
    }
    assert resources["character_template"][0]["portrait"] == expected_runtime_portrait
    assert resources["npc"][0]["portrait"] == expected_runtime_portrait

    class _Lore:
        worlds = {"w1": {"id": "w1", "name": "World"}}

        def __init__(self):
            self.entries = {}

        def get_world(self, world_id):
            return self.worlds.get(world_id)

        def get_entry(self, entry_id):
            return self.entries.get(entry_id)

        def update_entry(self, entry_id, entry):
            self.entries[entry_id] = entry

    class _Api:
        def __init__(self):
            self._plugins = host
            self._lore = _Lore()
            self.cards = []
            self.saved_portraits = []

        def plugin_asset_path(self, plugin_id, relative_path):
            return host.public_asset_path(plugin_id, relative_path)

        def save_avatar_upload(self, file_data, file_name=""):
            self.saved_portraits.append((file_data, file_name))
            return {"ok": True, "portrait": {"kind": "upload", "asset_id": f"local-{len(self.saved_portraits)}"}}

        def avatar_file(self, asset_id):
            return None

        def save_character_card(self, card):
            self.cards.append(card)
            return {"ok": True}

        def save_entry(self, entry):
            self._lore.entries[entry["id"]] = entry
            return {"ok": True}

    api = _Api()
    result = import_all_plugin_content(
        _plugin_content_dependencies(api), "portrait-pack", "w1"
    )

    assert result["ok"] is True
    assert result["imported_count"] == 2
    assert result["error_count"] == 0
    assert api.cards[0]["portrait"] == {"kind": "upload", "asset_id": "local-1"}
    assert next(iter(api._lore.entries.values()))["portrait"] == {
        "kind": "upload",
        "asset_id": "local-2",
    }
    assert [name for _, name in api.saved_portraits] == ["mira.png", "mira.png"]


def test_content_pack_scene_image_assets_are_exposed_as_plugin_references(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "scene-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {
            "world_templates": ["content/worlds/*.json"],
            "scene_images": ["assets/scenes/*"],
        }},
    )
    pack = plugins / "scene-pack"
    (pack / "content" / "worlds").mkdir(parents=True)
    (pack / "assets" / "scenes").mkdir(parents=True)
    (pack / "assets" / "scenes" / "valley.webp").write_bytes(b"RIFF-scene-test")
    (pack / "content" / "worlds" / "valley.json").write_text(json.dumps({
        "world_id": "valley",
        "world_name": "Valley",
        "default_rule": "freeform_fantasy",
        "scene_image": {"kind": "asset", "path": "assets/scenes/valley.webp"},
    }), encoding="utf-8")
    config_dir = tmp_path / "data" / "scene-pack"
    config_dir.mkdir(parents=True)
    (config_dir / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    world = host.load_world_template("valley")

    assert world["scene_image"] == {
        "kind": "plugin",
        "plugin_id": "scene-pack",
        "path": "assets/scenes/valley.webp",
    }


def test_content_pack_scene_image_pool_preserves_order_and_legacy_primary(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "scene-pool",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {
            "world_templates": ["content/worlds/*.json"],
            "scene_images": ["assets/scenes/*"],
        }},
    )
    pack = plugins / "scene-pool"
    (pack / "content" / "worlds").mkdir(parents=True)
    (pack / "assets" / "scenes").mkdir(parents=True)
    for name in ("first.webp", "second.webp"):
        (pack / "assets" / "scenes" / name).write_bytes(b"RIFF-scene-test")
    (pack / "content" / "worlds" / "pool.json").write_text(json.dumps({
        "world_id": "pool",
        "world_name": "Pool",
        "default_rule": "freeform_fantasy",
        "scene_images": [
            {"kind": "asset", "path": "assets/scenes/first.webp"},
            {"kind": "asset", "path": "assets/scenes/second.webp"},
        ],
    }), encoding="utf-8")
    config_dir = tmp_path / "data" / "scene-pool"
    config_dir.mkdir(parents=True)
    (config_dir / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    world = host.load_world_template("pool")

    assert [item["path"] for item in world["scene_images"]] == [
        "assets/scenes/first.webp", "assets/scenes/second.webp",
    ]
    assert world["scene_image"] == world["scene_images"][0]


def test_content_pack_hash_named_scene_assets_are_normalized_on_install(tmp_path):
    """作者用哈希/原名/中文命名图片也能安装：资产身份自动规范化，路径引用不变。"""
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "hash-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {
            "world_templates": ["content/worlds/*.json"],
            "scene_images": ["assets/scenes/*"],
        }},
    )
    pack = plugins / "hash-pack"
    (pack / "content" / "worlds").mkdir(parents=True)
    scenes = pack / "assets" / "scenes"
    scenes.mkdir(parents=True)
    world_hash = "311efe3bc91c167568bacb6bd7cc0e7e78c016a7763e4502f7ce4e67de4d6d4c"
    (scenes / f"{world_hash}.webp").write_bytes(b"RIFF-hash-world")
    (scenes / "valley.webp").write_bytes(b"RIFF-plain")
    (scenes / "背景 一.png").write_bytes(b"PNG-cn-1")
    (scenes / "背景 二.png").write_bytes(b"PNG-cn-2")
    (pack / "content" / "worlds" / "valley.json").write_text(json.dumps({
        "world_id": "valley",
        "world_name": "Valley",
        "default_rule": "freeform_fantasy",
        "scene_image": {"kind": "asset", "path": f"assets/scenes/{world_hash}.webp"},
    }), encoding="utf-8")
    config_dir = tmp_path / "data" / "hash-pack"
    config_dir.mkdir(parents=True)
    (config_dir / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")

    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    assets = {item.relative_path: item for item in host.contributions.list("scene_image_asset")}
    assert f"assets/scenes/{world_hash}.webp" in assets
    # 数字开头的哈希名：规范化为字母开头 + 原名短哈希后缀
    assert assets[f"assets/scenes/{world_hash}.webp"].ref.local_id.startswith("n311efe")
    # 已经合法的名字原样保留（存量身份不漂移）
    assert assets["assets/scenes/valley.webp"].ref.local_id == "valley"
    # 中文/空格名各自得到唯一身份，不互相覆盖
    cn_ids = {item.ref.local_id for path, item in assets.items() if path.endswith(".png")}
    assert len(cn_ids) == 2
    # 路径引用解析不受身份规范化影响
    world = host.load_world_template("valley")
    assert world["scene_image"] == {
        "kind": "plugin",
        "plugin_id": "hash-pack",
        "path": f"assets/scenes/{world_hash}.webp",
    }


def test_content_pack_manifest_declares_scene_image_assets():
    manifest = plugin_service.build_content_pack_manifest(
        "scene-pack", "Scene Pack", "1.0.0", "", True, True, False,
        has_scene_images=True,
    )

    assert manifest["contributes"]["scene_images"] == ["assets/scenes/*"]
    assert "content.scene-image" in manifest["capabilities"]
    assert manifest["content_schema_version"] == 2
    assert manifest["locale_schema_version"] == 1
    assert manifest["default_locale"] == "zh-CN"


def test_sync_plugin_lorebook_and_cleanup(tmp_path):
    from src.webui.services.plugins import cleanup_plugin_lorebook, sync_plugin_lorebooks

    plugins = tmp_path / "plugins"
    write_plugin(plugins, "worlds", plugin_type="content-pack", entrypoint=False,
                 manifest_extra={"contributes": {"world_templates": ["worlds/*.json"]}})
    worlds_dir = plugins / "worlds" / "worlds"
    worlds_dir.mkdir(parents=True)
    (worlds_dir / "w.json").write_text(json.dumps({
        "world_id": "w", "world_name": "W", "default_rule": "none",
        "starter_lorebook": [
            {"id": "e1", "name": "Place", "type": "location", "keywords": ["P"], "content": "a place", "tier": "core"},
        ],
    }), encoding="utf-8")
    data_dir = tmp_path / "data"
    cfg = data_dir / "worlds"
    cfg.mkdir(parents=True)
    (cfg / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(plugins, data_dir)
    host.discover()

    class _Lore:
        def __init__(self): self.entries = {}; self.worlds = {}
        def get_world(self, wid): return self.worlds.get(wid)
        def create_world(self, wid, name, description="", language=""): self.worlds[wid] = {"world_id": wid}
        def update_world_language(self, wid, lang): pass
        def get_entry(self, eid): return self.entries.get(eid)
        def add_entry(self, e): self.entries[e["id"]] = e
        def list_worlds(self): return [{"world_id": w} for w in self.worlds]
        def list_entries(self, wid): return [e for e in self.entries.values() if e["world_id"] == wid]
        def delete_entry(self, eid): self.entries.pop(eid, None)
        def delete_entries_by_plugin(self, pid):
            before = len(self.entries)
            self.entries = {k: v for k, v in self.entries.items() if v.get("source_plugin") != pid}
            return before - len(self.entries)
        def list_plugin_worlds(self, pid):
            wids = {e["world_id"] for e in self.entries.values() if e.get("source_plugin") == pid}
            return [{"id": w, "world_id": w} for w in wids]
        def delete_world_cascade(self, wid):
            self.entries = {k: v for k, v in self.entries.items() if v["world_id"] != wid}
            self.worlds.pop(wid, None)
    class _Api:
        def __init__(self): self._plugins = host; self._lore = _Lore(); self._reg = None
        def list_character_cards(self): return {"cards": []}
        def delete_character_card(self, card_id): return {"ok": True}

    api = _Api()
    synced = sync_plugin_lorebooks(_plugin_content_dependencies(api))
    assert synced["ok"] is True
    assert synced["synced"] == 1
    assert len(api._lore.entries) == 1
    entry_id = next(iter(api._lore.entries))
    assert "_plugin_worlds_" in entry_id
    assert next(iter(api._lore.entries.values())).get("source_plugin") == "worlds"

    removed = cleanup_plugin_lorebook(_plugin_content_dependencies(api), "worlds")
    assert removed["ok"] is True
    assert removed["removed"] == 1
    assert len(api._lore.entries) == 0


def test_cleanup_removes_imported_and_auto_synced_entries(tmp_path):
    """卸载按 source_plugin 清掉一键导入和自动灌入条目；用户自建保留；插件创建的世界有用户内容则保留。"""
    from src.webui.services.plugins import cleanup_plugin_lorebook

    plugins = tmp_path / "plugins"
    host = PluginHost(plugins, tmp_path / "data")

    class _Lore:
        def __init__(self):
            self.entries = {
                # 一键导入到你世界书的条目
                "myworld_plugin_npc_sample-pack_sample_hero_npc": {"id": "myworld_plugin_npc_sample-pack_sample_hero_npc", "world_id": "myworld", "source_plugin": "sample-pack"},
                # 自动灌入插件世界书的条目
                "sample_pack_world_plugin_sample-pack_e1": {"id": "sample_pack_world_plugin_sample-pack_e1", "world_id": "sample_pack_world", "source_plugin": "sample-pack"},
                # 用户自建条目，不能删
                "myworld_user_note": {"id": "myworld_user_note", "world_id": "myworld", "source_plugin": ""},
            }
        def delete_entries_by_plugin(self, pid):
            before = len(self.entries)
            self.entries = {k: v for k, v in self.entries.items() if v.get("source_plugin") != pid}
            return before - len(self.entries)
        def list_plugin_worlds(self, pid):
            wids = {e["world_id"] for e in self.entries.values() if e.get("source_plugin") == pid}
            return [{"id": w, "world_id": w} for w in wids]
        def list_entries(self, wid): return [e for e in self.entries.values() if e["world_id"] == wid]
        def delete_world_cascade(self, wid):
            self.entries = {k: v for k, v in self.entries.items() if v["world_id"] != wid}

    class _Api:
        _plugins = host
        _lore = _Lore()
        _reg = None
        def list_character_cards(self): return {"cards": []}
        def delete_character_card(self, card_id): return {"ok": True}

    api = _Api()
    result = cleanup_plugin_lorebook(
        _plugin_content_dependencies(api), "sample-pack"
    )

    assert result["removed"] == 2
    # 插件创建的两个世界都含有用户自建内容或来源条目 -> 保留（无对局引用但世界仍有条目）
    # myworld 还有用户自建条目 -> 保留；sample_pack_world 已无条目 -> 可删
    assert "myworld_user_note" in api._lore.entries
    assert result["worlds_removed"] == 1
    assert "myworld" in result["worlds_kept"]


@pytest.mark.asyncio
async def test_update_plugin_config_enables_and_syncs_lorebook(tmp_path):
    """启用内容包时应立即同步世界书。

    回归：update_plugin_config 曾用 result.get('ok') 判断成功，而 public_detail 不含
    ok 字段，导致启用时 sync 永不触发--只能靠后续开世界书页才同步。
    """
    from src.webui.services.plugins import update_plugin_config

    plugins = tmp_path / "plugins"
    write_plugin(plugins, "worlds", plugin_type="content-pack", entrypoint=False,
                 manifest_extra={"contributes": {"world_templates": ["worlds/*.json"]}})
    worlds_dir = plugins / "worlds" / "worlds"
    worlds_dir.mkdir(parents=True)
    (worlds_dir / "w.json").write_text(json.dumps({
        "world_id": "w", "world_name": "W", "default_rule": "none",
        "starter_lorebook": [
            {"id": "e1", "name": "Place", "type": "location", "keywords": ["P"], "content": "a place", "tier": "core"},
        ],
    }), encoding="utf-8")
    data_dir = tmp_path / "data"
    cfg = data_dir / "worlds"
    cfg.mkdir(parents=True)
    # 初始禁用，模拟用户刚装好内容包还没勾选启用
    (cfg / "config.json").write_text(json.dumps({"enabled": False}), encoding="utf-8")
    host = PluginHost(plugins, data_dir)
    host.discover()

    class _Lore:
        def __init__(self): self.entries = {}; self.worlds = {}
        def get_world(self, wid): return self.worlds.get(wid)
        def create_world(self, wid, name, description="", language=""): self.worlds[wid] = {"world_id": wid}
        def get_entry(self, eid): return self.entries.get(eid)
        def add_entry(self, e): self.entries[e["id"]] = e
    class _Api:
        def __init__(self): self._plugins = host; self._lore = _Lore()
        def list_character_cards(self): return {"cards": []}
        def delete_character_card(self, card_id): return {"ok": True}

    api = _Api()
    result = await update_plugin_config(
        _plugin_lifecycle_dependencies(api), "worlds", {"enabled": True}
    )

    assert result["ok"] is True
    assert result["enabled"] is True
    # 启用即同步：无需先开世界书页，条目已带插件标记灌入
    assert len(api._lore.entries) == 1
    assert "_plugin_worlds_" in next(iter(api._lore.entries))


@pytest.mark.asyncio
async def test_export_content_pack_round_trips_through_install(tmp_path):
    """导出 .dfplugin -> 装回 -> 世界/角色卡正确出现，且 starter_lorebook 无损。"""
    import zipfile
    from src.webui.services.plugins import export_content_pack

    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir(parents=True)
    (rules_dir / "myrule.json").write_text(json.dumps({
        "rule_id": "myrule", "rule_name": "测试规则", "dice_system": "none",
    }), encoding="utf-8")
    host = PluginHost(plugins_dir, data_dir)

    class _Lore:
        world = {"id": "w1", "name": "W", "description": "a world", "language": "zh-CN"}
        entries = [
            {"id": "e1", "world_id": "w1", "name": "Place", "type": "location",
             "keywords": ["P"], "content": "a place", "tier": "core"},
            {"id": "e2", "world_id": "w1", "name": "NPC", "type": "npc",
             "keywords": ["N"], "content": "a npc", "tier": "background",
             "unreliable": True, "order": 50, "group": "boss",
             "match_mode": "all", "sticky": 3, "connected_to": ["e1"]},
        ]
        def get_world(self, wid): return self.world if wid == "w1" else None
        def list_entries(self, wid): return list(self.entries) if wid == "w1" else []

    card = {"id": "card1", "character_name": "Hero", "race": "人类", "class": "战士",
            "attributes": {"str": 16}, "skills": [], "background": "bg", "rule_id": "myrule",
            "source": "插件内容包：old-pack", "plugin_content_id": "hero",
            "source_plugin": "old-pack", "portrait": {"kind": "builtin", "id": "warrior"}}

    class _Api(ContentMapApiFacade):
        def __init__(self):
            self._plugins = host
            self._lore = _Lore()
            self._rules_dir = rules_dir
        def list_character_cards(self):
            return {"cards": [card], "total": 1}

    api = _Api()
    result = export_content_pack(_plugin_export_dependencies(api), "my-pack", "我的包", "1.0.0", "导出测试",
                                 world_id="w1", card_ids=["card1"], rule_id="myrule")

    assert result["ok"] is True
    assert result["filename"] == "my-pack-1.0.0.dfplugin"
    # 包结构：manifest + schema + readme + 世界 + 角色 + 规则
    archive = zipfile.ZipFile(io.BytesIO(result["payload"]))
    names = set(archive.namelist())
    assert "my-pack/plugin.json" in names
    assert "my-pack/config.schema.json" in names
    assert "my-pack/README.md" in names
    assert "my-pack/content/worlds/w1.json" in names
    assert "my-pack/content/rules/myrule.json" in names
    assert not any(name.endswith("myrule_en.json") for name in names)
    manifest = json.loads(archive.read("my-pack/plugin.json"))
    assert manifest["content_schema_version"] == 2
    assert manifest["locale_schema_version"] == 1
    exported_rule = json.loads(archive.read("my-pack/content/rules/myrule.json"))
    assert exported_rule["rule_schema_version"] == 2
    char_files = [n for n in names if n.startswith("my-pack/content/characters/")]
    assert len(char_files) == 1
    # starter_lorebook 无损：2 条，类型/内容保留
    world_tmpl = json.loads(archive.read("my-pack/content/worlds/w1.json"))
    assert world_tmpl["world_id"] == "w1"
    assert world_tmpl["world_schema_version"] == 2
    assert world_tmpl["default_locale"] == "zh-CN"
    assert world_tmpl["default_rule"] == "myrule"
    assert len(world_tmpl["starter_lorebook"]) == 2
    assert {e["type"] for e in world_tmpl["starter_lorebook"]} == {"location", "npc"}
    # P2：starter_lorebook 元数据无损往返（unreliable/order/group/match_mode/sticky/connected_to 保留）
    e2 = next(e for e in world_tmpl["starter_lorebook"] if e["id"] == "e2")
    assert e2["unreliable"] is True
    assert e2["order"] == 50
    assert e2["group"] == "boss"
    assert e2["match_mode"] == "all"
    assert e2["sticky"] == 3
    assert e2["connected_to"] == ["e1"]
    assert "world_id" not in e2  # 内部追踪字段不进模板
    # 卡模板：builtin portrait 保留；source/source_plugin/plugin_content_id 不泄露原插件身份
    char_tmpl = json.loads(archive.read(char_files[0]))
    assert char_tmpl.get("portrait") == {"kind": "builtin", "id": "warrior"}
    assert "source_plugin" not in char_tmpl
    assert "source" not in char_tmpl
    assert "plugin_content_id" not in char_tmpl

    # 封面随包分发：写进 assets/ 并在 manifest 里声明；不认识的格式直接拒绝。
    covered = export_content_pack(
        _plugin_export_dependencies(api), "my-pack", "我的包", "1.0.0", "",
        world_id="w1",
        cover_data=base64.b64encode(b"RIFF0000WEBP").decode(),
        cover_filename="art.webp",
    )
    assert covered["ok"] is True
    covered_archive = zipfile.ZipFile(io.BytesIO(covered["payload"]))
    assert "my-pack/assets/cover.webp" in covered_archive.namelist()
    assert json.loads(covered_archive.read("my-pack/plugin.json"))["cover"] == "assets/cover.webp"

    rejected = export_content_pack(
        _plugin_export_dependencies(api), "my-pack", "我的包", "1.0.0", "",
        world_id="w1",
        cover_data=base64.b64encode(b"GIF89a").decode(),
        cover_filename="art.gif",
    )
    assert rejected["ok"] is False
    assert "封面" in rejected["error"]

    # 装回：install_from_zip 能装，启用后世界与角色卡可读
    await host.install_from_zip(result["payload"], overwrite=True)
    assert "my-pack" in host.plugins
    await host.update_config("my-pack", {"enabled": True})
    loaded = host.load_world_template("w1")
    assert loaded and loaded.get("world_id") == "w1"
    assert len(loaded.get("starter_lorebook", [])) == 2
    cards = host.list_content_resources("character_template").get("character_template", [])
    assert len(cards) == 1
    assert cards[0].get("character_name") == "Hero"


@pytest.mark.asyncio
async def test_export_content_pack_bundles_world_map_background_locations_and_icons(tmp_path):
    from src.webui.services.plugins import export_content_pack

    plugins_dir = tmp_path / "plugins"
    host = PluginHost(plugins_dir, tmp_path / "data")
    background = tmp_path / "background.webp"
    Image.new("RGB", (640, 360), (38, 54, 72)).save(background, format="WEBP")
    icon_buffer = io.BytesIO()
    Image.new("RGBA", (64, 64), (74, 116, 142, 200)).save(icon_buffer, format="PNG")

    class _Lore:
        world = {"id": "w1", "name": "旧城区", "description": "", "language": "zh-CN"}
        entries = [{
            "id": "old-town",
            "world_id": "w1",
            "name": "Old Town",
            "type": "location",
            "keywords": ["old town"],
            "content": "Rainy streets.",
            "tier": "core",
            "connected_to": [],
        }]

        def get_world(self, world_id):
            return self.world if world_id == "w1" else None

        def list_entries(self, world_id):
            return list(self.entries) if world_id == "w1" else []

    class _Api(ContentMapApiFacade):
        def __init__(self):
            self._plugins = host
            self._lore = _Lore()
            self._rules_dir = tmp_path

        def list_character_cards(self):
            return {"cards": []}

        @staticmethod
        def resolve_map_background_file(selection):
            return background if selection == {"kind": "upload", "asset_id": "test"} else None

    api = _Api()
    result = export_content_pack(
        _plugin_export_dependencies(api),
        "map-content",
        "地图内容包",
        "1.0.0",
        "map export",
        world_id="w1",
        include_map=True,
        map_background={"kind": "upload", "asset_id": "test"},
        map_icons=[{
            "id": "Old Town",
            "file_name": "Old Town.png",
            "file_data": base64.b64encode(icon_buffer.getvalue()).decode("ascii"),
        }],
    )

    assert result["ok"] is True
    archive = zipfile.ZipFile(io.BytesIO(result["payload"]))
    names = set(archive.namelist())
    assert "map-content/maps/definitions/w1-map.json" in names
    assert "map-content/maps/locations/old-town.json" in names
    assert "map-content/maps/icons/old_town.webp" in names
    assert "map-content/maps/backgrounds/w1-map.webp" in names

    manifest = json.loads(archive.read("map-content/plugin.json"))
    assert manifest["contributes"] | {
        "map_definitions": ["maps/definitions/*.json"],
        "map_locations": ["maps/locations/*.json"],
        "map_icons": ["maps/icons/*.webp"],
        "map_backgrounds": ["maps/backgrounds/*.webp"],
    } == manifest["contributes"]
    assert "content.map" in manifest["capabilities"]

    world = json.loads(archive.read("map-content/content/worlds/w1.json"))
    assert world["default_map"] == "plugin:map-content:map:w1-map"
    location = json.loads(archive.read("map-content/maps/locations/old-town.json"))
    assert location["icon"] == "old_town"

    await host.install_from_zip(result["payload"], overwrite=True)
    await host.update_config("map-content", {"enabled": True})
    assets = host.list_map_assets("w1")
    assert assets["maps"][0]["background"] == "w1-map"
    assert assets["locations"][0]["id"] == "old-town"
    assert assets["icons"][0]["id"] == "old_town"


def test_export_content_pack_flat_has_plugin_json_at_root(tmp_path):
    """flat=True 导出仓库源码：plugin.json 在根目录，无 <id>/ 前缀，解压即可推到 GitHub。"""
    import zipfile
    from src.webui.services.plugins import export_content_pack

    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)

    class _Lore:
        world = {"id": "w1", "name": "W", "description": "d", "language": "zh-CN"}
        def get_world(self, wid): return self.world if wid == "w1" else None
        def list_entries(self, wid): return [] if wid != "w1" else [
            {"id": "e1", "world_id": "w1", "name": "P", "type": "location", "content": "c", "tier": "core"}]

    class _Api(ContentMapApiFacade):
        def __init__(self): self._plugins = host; self._lore = _Lore(); self._rules_dir = tmp_path
        def list_character_cards(self): return {"cards": []}

    api = _Api()
    result = export_content_pack(
        _plugin_export_dependencies(api),
        "my-pack",
        "我的包",
        "1.0.0",
        "desc",
        world_id="w1",
        flat=True,
        license="MIT",
    )

    assert result["ok"] is True
    assert result["filename"] == "my-pack-1.0.0-src.zip"
    archive = zipfile.ZipFile(io.BytesIO(result["payload"]))
    names = archive.namelist()
    # plugin.json 在根目录，没有 my-pack/ 前缀
    assert "plugin.json" in names
    assert "config.schema.json" in names
    assert "content/worlds/w1.json" in names
    assert not any(n.startswith("my-pack/") for n in names), names


def test_export_content_pack_never_fabricates_a_license(tmp_path):
    """flat 导出必须显式指定 license，绝不默认 CC BY-NC 或生成 <你的名字> 占位版权行。"""
    import zipfile
    from src.webui.services.plugins import export_content_pack

    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)

    class _Lore:
        world = {"id": "w1", "name": "W", "description": "d", "language": "zh-CN"}
        def get_world(self, wid): return self.world if wid == "w1" else None
        def list_entries(self, wid): return []

    class _Api(ContentMapApiFacade):
        def __init__(self): self._plugins = host; self._lore = _Lore(); self._rules_dir = tmp_path
        def list_character_cards(self): return {"cards": []}

    api = _Api()
    deps = _plugin_export_dependencies(api)

    for missing in ("", "   ", None, "<你的名字>", "lic<only", "lic>only", "MIT\nBAD", "x" * 121, "TODO", "TBD", "<name>"):
        rejected = export_content_pack(
            deps, "license-pack", "许可测试包", "1.0.0", "desc",
            world_id="w1", flat=True, license=missing or "",
        )
        assert rejected["ok"] is False
        assert rejected["error_code"] in {"content_pack_export_license_required", "content_pack_export_license_id_invalid"}
        assert rejected["error"]

    for bad_text in ("   ", "Copyright (c) 2026 <你的名字>", "Terms <name> here", "Copyright (c) <Your Name>", "x" * (256 * 1024 + 1)):
        bad = export_content_pack(
            deps, "license-pack", "许可测试包", "1.0.0", "desc",
            world_id="w1", flat=True, license="CC-BY-4.0", license_text=bad_text,
        )
        assert bad["ok"] is False and bad["error_code"] == "content_pack_export_license_text_invalid"

    flat = export_content_pack(
        deps, "license-pack", "许可测试包", "1.0.0", "desc",
        world_id="w1", flat=True, license="CC-BY-4.0",
    )
    assert flat["ok"] is True
    archive = zipfile.ZipFile(io.BytesIO(flat["payload"]))
    manifest = json.loads(archive.read("plugin.json"))
    license_file = archive.read("LICENSE").decode("utf-8")
    assert manifest["license"] == "CC-BY-4.0"
    assert "CC-BY-4.0" in license_file
    assert "CC-BY-NC" not in license_file
    assert "<你的名字>" not in license_file and "Copyright (c) 2026 <" not in license_file

    custom_text = "Custom Author Terms 2026\nCopyright (c) 2026 Jane Doe\nAll non-SRD original text CC BY 4.0.\n"
    verbatim = export_content_pack(
        deps, "license-pack-custom", "自定义许可", "1.0.0", "desc",
        world_id="w1", flat=True, license="LicenseRef-AuthorTerms", license_text=custom_text,
    )
    assert verbatim["ok"] is True
    v_archive = zipfile.ZipFile(io.BytesIO(verbatim["payload"]))
    assert v_archive.read("LICENSE").decode("utf-8") == custom_text
    assert json.loads(v_archive.read("plugin.json"))["license"] == "LicenseRef-AuthorTerms"

    package = export_content_pack(
        deps, "license-pack-2", "许可测试包 2", "1.0.0", "desc",
        world_id="w1", flat=False,
    )
    assert package["ok"] is True
    p_archive = zipfile.ZipFile(io.BytesIO(package["payload"]))
    assert "license" not in json.loads(p_archive.read("license-pack-2/plugin.json"))
    assert "license-pack-2/LICENSE" not in p_archive.namelist()

    pkg_with_license = export_content_pack(
        deps, "license-pack-3", "带许可安装包", "1.0.0", "desc",
        world_id="w1", flat=False, license="MIT",
    )
    assert pkg_with_license["ok"] is True
    pl_archive = zipfile.ZipFile(io.BytesIO(pkg_with_license["payload"]))
    assert json.loads(pl_archive.read("license-pack-3/plugin.json"))["license"] == "MIT"
    assert "LICENSE" not in pl_archive.namelist()


@pytest.mark.asyncio
async def test_api_plugin_export_enforces_explicit_license(tmp_path, monkeypatch):
    """HTTP 路由层：flat=True 缺 license 返回 400 与明确 error_code，显式传入后返回源码 zip。"""
    from aiohttp.test_utils import make_mocked_request
    from src.webui.routes import plugins as plugin_routes
    from src.webui.services.plugins import export_content_pack

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")

    class _Lore:
        world = {"id": "w1", "name": "W", "description": "d", "language": "zh-CN"}
        def get_world(self, wid): return self.world if wid == "w1" else None
        def list_entries(self, wid): return []

    class _Api(ContentMapApiFacade):
        def __init__(self): self._plugins = host; self._lore = _Lore(); self._rules_dir = tmp_path
        def list_character_cards(self): return {"cards": []}

    api = _Api()
    deps = _plugin_export_dependencies(api)

    class _RouteApi:
        def export_content_pack(self, *args, **kwargs):
            return export_content_pack(deps, *args, **kwargs)

    monkeypatch.setattr(plugin_routes, "_require_confirmed_request", lambda _req: None)
    monkeypatch.setattr(plugin_routes, "_get_api", lambda _req: _RouteApi())

    current_body: dict = {}

    async def _fake_json(_self):
        return current_body

    from aiohttp import web as aio_web
    monkeypatch.setattr(aio_web.Request, "json", _fake_json)

    async def _post(payload: dict):
        current_body.clear()
        current_body.update(payload)
        req = make_mocked_request("POST", "/api/plugins/export", headers={"Content-Type": "application/json"})
        resp = await plugin_routes.api_plugin_export(req)
        return resp.status, resp.body, json.loads(resp.text) if resp.content_type == "application/json" else None

    base_payload = {"plugin_id": "route-pack", "name": "路由包", "version": "1.0.0", "world_id": "w1", "flat": True}
    status, _raw, data = await _post(base_payload)
    assert status == 400 and data is not None
    assert data["error_code"] == "content_pack_export_license_required"
    assert data["error"]

    status, raw, _data = await _post({**base_payload, "license": "MIT"})
    assert status == 200
    archive = zipfile.ZipFile(io.BytesIO(raw))
    assert json.loads(archive.read("plugin.json"))["license"] == "MIT"
    assert "MIT" in archive.read("LICENSE").decode("utf-8")


def test_export_content_pack_declares_supported_locales(tmp_path):
    """内容语言写进 manifest：商店靠它标注与筛选，非法项丢弃而不是让整包失败。"""
    import zipfile
    from src.webui.services.plugins import export_content_pack

    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    host = PluginHost(plugins_dir, data_dir)

    class _Lore:
        world = {"id": "w1", "name": "W", "description": "d", "language": "zh-CN"}
        def get_world(self, wid): return self.world if wid == "w1" else None
        def list_entries(self, wid): return []

    class _Api(ContentMapApiFacade):
        def __init__(self): self._plugins = host; self._lore = _Lore(); self._rules_dir = tmp_path
        def list_character_cards(self): return {"cards": []}

    api = _Api()
    result = export_content_pack(
        _plugin_export_dependencies(api),
        "locale-pack",
        "语言包",
        "1.0.0",
        "desc",
        world_id="w1",
        flat=True,
        license="MIT",
        supported_locales=["zh-CN", "en", "english!", "en"],
    )

    assert result["ok"] is True
    archive = zipfile.ZipFile(io.BytesIO(result["payload"]))
    manifest = json.loads(archive.read("plugin.json"))
    # 去重 + 丢掉不合法的标签，保留 BCP-47 规范写法
    assert manifest["supported_locales"] == ["zh-CN", "en"]
    assert manifest["default_locale"] == "zh-CN"

    # 作者没勾语言时回落成包自己的默认语言，而不是空数组（空数组等于"没有标注"）
    defaulted = export_content_pack(
        _plugin_export_dependencies(api),
        "locale-pack-2",
        "语言包 2",
        "1.0.0",
        "desc",
        world_id="w1",
        flat=True,
        license="MIT",
    )
    defaulted_manifest = json.loads(zipfile.ZipFile(io.BytesIO(defaulted["payload"])).read("plugin.json"))
    assert defaulted_manifest["supported_locales"] == ["zh-CN"]


def test_export_content_pack_includes_selected_adventure_and_lorebook(tmp_path):
    """Creator exports keep native adventure files and per-game lorebook data."""
    from types import SimpleNamespace
    from src.webui.services.plugins import export_content_pack

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    root = tmp_path / "adventure-source" / "lanterns"
    root.mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps({"adventure_id": "user:lanterns"}), encoding="utf-8")
    (root / "adventure.json").write_text(json.dumps({"id": "lanterns", "name": "Lanterns"}), encoding="utf-8")
    bundle = SimpleNamespace(root=root, manifest=SimpleNamespace(adventure_id="user:lanterns"))
    resolver = SimpleNamespace(list_resolutions=lambda _language: [SimpleNamespace(bundle=bundle)])

    class _Lore:
        def list_lorebooks(self):
            return [{"id": "book-1", "name": "Book", "source_kind": "user", "source_id": "book-1"}]
        def list_book_entries(self, book_id):
            return [{"id": "entry-1", "book_id": book_id, "name": "Entry", "content": "text"}]

    deps = _plugin_export_dependencies(SimpleNamespace(_plugins=host, _lore=_Lore(), _rules_dir=tmp_path))
    deps = plugin_service.PluginExportDependencies(
        plugin_host=deps.plugin_host, lorebook=deps.lorebook, rules_dir=deps.rules_dir,
        list_character_cards=deps.list_character_cards, media=deps.media,
        adventure_resolver=resolver,
    )
    result = export_content_pack(
        deps, "lantern-pack", "Lantern pack", "1.0.0", "desc",
        adventure_ids=["user:lanterns"], lorebook_ids=["book-1"],
    )
    assert result["ok"] is True
    with zipfile.ZipFile(io.BytesIO(result["payload"])) as archive:
        names = set(archive.namelist())
        assert "lantern-pack/adventures/lanterns/manifest.json" in names
        assert "lantern-pack/content/lorebooks/book-1.json" in names
        manifest = json.loads(archive.read("lantern-pack/plugin.json"))
        assert manifest["content_profile"] == "adventure-module"
        assert manifest["adventure_packages"] == ["adventures/lanterns"]
        book = json.loads(archive.read("lantern-pack/content/lorebooks/book-1.json"))
        assert book["entries"][0]["id"] == "entry-1"


def test_exported_lorebook_with_canonical_id_installs_back(tmp_path):
    """本机 canonical book id（带冒号）不能原样进包：V2 校验器会拒收整个包。

    回归：导出独立资料册时 id 必须重写成合法 canonical id（与文件名一致），
    否则作者导出的 .dfplugin 在安装时直接报「Content V2 插件资源 ID 非法」。
    """
    from types import SimpleNamespace
    from src.webui.services.plugins import export_content_pack, install_plugin

    class _Lore:
        def list_lorebooks(self):
            return [{"id": "world:greymoor", "name": "灰沼边境", "source_kind": "world", "source_id": "greymoor"}]
        def list_book_entries(self, book_id):
            return [{"id": "loc_old_shrine", "book_id": book_id, "name": "旧祠", "content": "text"}]

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    deps = plugin_service.PluginExportDependencies(
        plugin_host=host,
        lorebook=_Lore(),
        rules_dir=tmp_path,
        list_character_cards=lambda: {"cards": []},
        media=plugin_service.PluginExportMediaDependencies(
            package_scene_image=lambda *_args: None,
            package_content_map=lambda *_args, **_kwargs: None,
            avatar_file=lambda _asset: None,
            generated_image_file=lambda _asset: None,
            plugin_asset_path=lambda *_args: tmp_path / "missing",
        ),
    )
    result = export_content_pack(
        deps, "greymoor-pack", "Greymoor pack", "1.0.0", "desc",
        lorebook_ids=["world:greymoor"],
    )
    assert result["ok"] is True
    with zipfile.ZipFile(io.BytesIO(result["payload"])) as archive:
        names = set(archive.namelist())
        assert "greymoor-pack/content/lorebooks/world_greymoor.json" in names
        book = json.loads(archive.read("greymoor-pack/content/lorebooks/world_greymoor.json"))
        assert book["id"] == "world_greymoor"
        assert book["entries"][0]["id"] == "loc_old_shrine"

    # 安装回环：当前 V2 校验器必须接受这个包。
    installed_dir = tmp_path / "install-plugins"
    lifecycle = SimpleNamespace(plugin_host=PluginHost(installed_dir, tmp_path / "install-data"))
    installed = asyncio.run(install_plugin(lifecycle, result["payload"]))
    assert installed.get("ok") is True, installed
    fresh = PluginHost(installed_dir, tmp_path / "install-data")
    fresh.discover()
    # 新装内容包默认未启用；启用后（无 entrypoint 即 active）贡献才会注册。
    asyncio.run(fresh.start("greymoor-pack", require_enabled=False))
    resources = fresh.list_content_resources("lorebook").get("lorebook", [])
    assert any(
        str(resource.get("plugin_id") or "") == "greymoor-pack"
        and str(resource.get("id") or "") == "world_greymoor"
        for resource in resources
    )


def test_export_content_pack_requires_and_honors_adventure_source_refs(tmp_path):
    """Same adventure IDs from different sources must never be silently mixed."""
    from types import SimpleNamespace
    from src.webui.services.plugins import export_content_pack

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    resolutions = []
    for source_kind, source_id, directory in (("builtin", "", "builtin-copy"), ("plugin", "pack-a", "plugin-copy")):
        root = tmp_path / directory
        root.mkdir(parents=True)
        (root / "manifest.json").write_text(json.dumps({"adventure_id": "shared-adventure"}), encoding="utf-8")
        (root / "adventure.json").write_text(json.dumps({"id": "shared-adventure"}), encoding="utf-8")
        resolutions.append(SimpleNamespace(
            source_kind=source_kind,
            source_id=source_id,
            bundle=SimpleNamespace(root=root, manifest=SimpleNamespace(adventure_id="shared-adventure")),
        ))

    resolver = SimpleNamespace(list_resolutions=lambda _language: resolutions)
    deps = plugin_service.PluginExportDependencies(
        plugin_host=host, lorebook=None, rules_dir=tmp_path,
        list_character_cards=lambda: {"cards": []},
        media=plugin_service.PluginExportMediaDependencies(
            package_scene_image=lambda *_args: None,
            package_content_map=lambda *_args, **_kwargs: None,
            avatar_file=lambda _asset: None,
            generated_image_file=lambda _asset: None,
            plugin_asset_path=lambda *_args: tmp_path / "missing",
        ), adventure_resolver=resolver,
    )
    ambiguous = export_content_pack(deps, "shared-pack", "Shared", "1.0.0", "desc", adventure_ids=["shared-adventure"])
    assert ambiguous["ok"] is False
    assert "来源不唯一" in ambiguous["error"]

    selected = export_content_pack(
        deps, "shared-pack", "Shared", "1.0.0", "desc",
        adventure_refs=[{"adventure_id": "shared-adventure", "source_kind": "plugin", "source_id": "pack-a"}],
    )
    assert selected["ok"] is True
    with zipfile.ZipFile(io.BytesIO(selected["payload"])) as archive:
        names = set(archive.namelist())
        assert "shared-pack/adventures/plugin-copy/manifest.json" in names
        assert "shared-pack/adventures/builtin-copy/manifest.json" not in names


@pytest.mark.asyncio
async def test_exported_adventure_module_round_trips_through_plugin_install(tmp_path):
    from src.adventures.resolver import AdventureResolver
    from src.webui.services.plugins import export_content_pack

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    resolver = AdventureResolver.from_directories(Path("templates/adventures"), None)
    deps = plugin_service.PluginExportDependencies(
        plugin_host=host, lorebook=None, rules_dir=tmp_path,
        list_character_cards=lambda: {"cards": []},
        media=plugin_service.PluginExportMediaDependencies(
            package_scene_image=lambda *_args: None,
            package_content_map=lambda *_args, **_kwargs: None,
            avatar_file=lambda _asset: None,
            generated_image_file=lambda _asset: None,
            plugin_asset_path=lambda *_args: tmp_path / "missing",
        ), adventure_resolver=resolver,
    )
    result = export_content_pack(
        deps, "greymoor-module", "Greymoor module", "1.0.0", "adventure module",
        adventure_ids=["core:lanterns_of_greymoor"],
    )
    assert result["ok"] is True
    await host.install_from_zip(result["payload"], overwrite=True)
    runtime = host.plugins["greymoor-module"]
    assert runtime.adventure_packages_root is not None
    assert runtime.adventure_package_directories == ("lanterns_of_greymoor",)


def test_cleanup_plugin_removes_imported_character_cards(tmp_path):
    from src.webui.services.plugins import cleanup_plugin_lorebook

    plugins = tmp_path / "plugins"
    write_plugin(plugins, "packs", plugin_type="content-pack", entrypoint=False)
    data_dir = tmp_path / "data"
    (data_dir / "packs").mkdir(parents=True)
    (data_dir / "packs" / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(plugins, data_dir)
    host.discover()

    cards_path = tmp_path / "character_cards.json"
    cards_path.write_text(json.dumps([
        {"id": "plugin_packs_hero", "character_name": "Hero", "schema_version": 2, "source_plugin": "packs"},
        {"id": "plugin_packs_fern", "character_name": "Fern", "schema_version": 2, "source_plugin": "packs"},
        {"id": "user_card", "character_name": "My Card", "schema_version": 2, "source_plugin": ""},
    ]), encoding="utf-8")

    class _Api:
        _plugins = host
        _lore = None
        _reg = None
        _character_cards_path = cards_path
        def __init__(self): self.cards = json.loads(cards_path.read_text(encoding="utf-8"))
        def list_character_cards(self):
            return {"cards": self.cards, "total": len(self.cards)}
        def delete_character_card(self, card_id):
            self.cards = [c for c in self.cards if c.get("id") != card_id]
            cards_path.write_text(json.dumps(self.cards), encoding="utf-8")
            return {"ok": True, "card_id": card_id}

    api = _Api()
    result = cleanup_plugin_lorebook(_plugin_content_dependencies(api), "packs")

    assert result["ok"] is True
    assert result["cards_removed"] == 2
    remaining = [c["character_name"] for c in api.cards]
    assert remaining == ["My Card"]


def test_cleanup_removes_cards_saved_through_real_save_path(tmp_path):
    """回归：插件角色卡经 save_character_card 落盘后 source_plugin 必须保留，
    否则 cleanup_plugin_lorebook 按 source_plugin 过滤会匹配不到。曾经因为
    _to_character_card 重建卡时丢弃该字段，导致卸载清理在生产中空转。"""
    from src.webui.services.plugins import cleanup_plugin_lorebook, _content_to_character_card
    from src.webui.services.character_cards import (
        CharacterCardDependencies,
        delete_character_card,
        list_character_cards,
        save_character_card,
    )

    plugins = tmp_path / "plugins"
    write_plugin(plugins, "packs", plugin_type="content-pack", entrypoint=False)
    data_dir = tmp_path / "data"
    (data_dir / "packs").mkdir(parents=True)
    (data_dir / "packs" / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(plugins, data_dir)
    host.discover()

    cards_path = tmp_path / "character_cards.json"

    class _Api:
        _plugins = host
        _lore = None
        _reg = None
        _character_cards_path = cards_path
        _character_card_dependencies = CharacterCardDependencies(
            cards_path=cards_path,
        )
        def list_character_cards(self):
            return list_character_cards(self._character_card_dependencies)
        def delete_character_card(self, card_id):
            return delete_character_card(
                self._character_card_dependencies, card_id,
            )

    api = _Api()
    # 走真实导入链路：_content_to_character_card 打 source_plugin 标 -> save_character_card 落盘
    card = _content_to_character_card({
        "id": "hero",
        "plugin_id": "packs",
        "plugin_name": "packs",
        "character_name": "Hero",
        "race": "人类",
        "class": "冒险者",
    })
    save_character_card(api._character_card_dependencies, card)

    persisted = list_character_cards(api._character_card_dependencies)["cards"]
    assert len(persisted) == 1
    assert persisted[0]["source_plugin"] == "packs"  # Bug 1：曾在此处被 _to_character_card 丢弃

    result = cleanup_plugin_lorebook(_plugin_content_dependencies(api), "packs")
    assert result["cards_removed"] == 1
    assert list_character_cards(api._character_card_dependencies)["cards"] == []


@pytest.mark.asyncio
async def test_voice_pack_registers_authorized_reference_audio(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "narrator-voice",
        plugin_type="voice-pack",
        entrypoint=False,
        manifest_extra={
            "contributes": {
                "voices": ["voices/*.json"],
                "voice_assets": ["voices/*.wav"],
            },
        },
    )
    voice_dir = plugins / "narrator-voice" / "voices"
    voice_dir.mkdir(parents=True)
    (voice_dir / "narrator.wav").write_bytes(b"RIFF-test-wave")
    (voice_dir / "narrator.json").write_text(json.dumps({
        "schema_version": 1,
        "id": "narrator",
        "name": "Narrator",
        "engine": "gpt-sovits",
        "language": "zh-CN",
        "reference_audio": "voices/narrator.wav",
        "prompt_text": "欢迎来到冒险。",
        "prompt_language": "zh-CN",
        "license": "CC-BY-4.0",
        "consent": True,
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    await host.update_config("narrator-voice", {"enabled": True})
    profiles = host.list_voice_profiles()

    assert profiles[0]["id"] == "plugin:narrator-voice:voice:narrator"
    assert profiles[0]["engine"] == "gpt-sovits"
    assert Path(profiles[0]["_reference_audio_path"]).name == "narrator.wav"
    assert profiles[0]["preview_url"].endswith("/voices/narrator.wav")


def test_voice_pack_rejects_missing_consent(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "unsafe-voice",
        plugin_type="voice-pack",
        entrypoint=False,
        manifest_extra={"contributes": {"voices": ["voices/*.json"]}},
    )
    voice_dir = plugins / "unsafe-voice" / "voices"
    voice_dir.mkdir(parents=True)
    (voice_dir / "unsafe.json").write_text(json.dumps({
        "schema_version": 1,
        "id": "unsafe",
        "name": "Unsafe",
        "engine": "openai-compatible",
        "voice_id": "unsafe",
        "license": "unknown",
    }), encoding="utf-8")

    detail = PluginHost(plugins, tmp_path / "data").discover()[0]

    assert detail["status"] == "failed"
    assert "consent=true" in detail["error"]


def test_content_pack_map_contributions_infer_map_asset_permission(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "map-content",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {"map_icons": ["maps/icons/*.png"]}},
    )
    icon_dir = plugins / "map-content" / "maps" / "icons"
    icon_dir.mkdir(parents=True)
    write_png(icon_dir / "town.png")

    detail = PluginHost(plugins, tmp_path / "data").discover()[0]

    assert detail["status"] == "disabled"
    assert "content.read" in detail["permissions"]
    assert "map.assets" in detail["permissions"]


def test_removed_map_pack_type_is_rejected(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(plugins, "legacy-map", plugin_type="map-pack", entrypoint=False)

    detail = PluginHost(plugins, tmp_path / "data").discover()[0]

    assert detail["status"] == "failed"
    assert "不支持的 plugin_type" in detail["error"]


def test_autoimport_plugin_content_idempotent():
    """启用内容包自动灌注：角色模板->卡库，npc/spell->插件世界；重复调用条目不复制。"""
    from src.webui.services.plugins import _autoimport_plugin_content

    saved_cards: list = []
    saved_entries: list = []

    class _Contrib:
        def __init__(self, plugin_id, key):
            self.plugin_id = plugin_id
            self.key = key

    class _ContribRegistry:
        def __init__(self, items):
            self._items = items
        def list(self, kind):
            return self._items

    class _Plugins:
        def __init__(self, contribs):
            self.contributions = _ContribRegistry(contribs)
        def list_content_resources(self):
            return {
                "character_template": [{"plugin_id": "pack", "id": "hero", "character_name": "Hero", "plugin_name": "pack"}],
                "npc": [{"plugin_id": "pack", "id": "himmel", "name": "Himmel", "description": "hero"}],
                "spell": [{"plugin_id": "pack", "id": "zoltraak", "name": "Zoltraak", "description": "spell"}],
                "item": [], "class": [],
            }

    class _Lore:
        def __init__(self):
            self.entries: dict = {}
        def get_world(self, wid):
            return wid == "w1"
        def get_entry(self, eid):
            return self.entries.get(eid)
        def update_entry(self, eid, entry):
            self.entries[eid] = entry

    lore = _Lore()

    class _Api:
        def __init__(self, plugins):
            self._plugins = plugins
            self._lore = lore
        def save_character_card(self, card):
            saved_cards.append(card)
            return {"ok": True}
        def save_entry(self, entry):
            lore.entries[entry["id"]] = entry
            saved_entries.append(entry)
            return {"ok": True}

    api = _Api(_Plugins([_Contrib("pack", "w1")]))
    _autoimport_plugin_content(_plugin_content_dependencies(api), "pack")

    assert len(saved_cards) == 1
    assert saved_cards[0]["character_name"] == "Hero"
    assert len(saved_entries) == 2
    assert all(e["world_id"] == "w1" for e in saved_entries)
    assert all(e["source_plugin"] == "pack" for e in saved_entries)
    assert any("npc" in e["id"] for e in saved_entries)
    assert any("spell" in e["id"] for e in saved_entries)

    # 幂等：再调一次，已存在的世界书条目跳过（不复制）
    _autoimport_plugin_content(_plugin_content_dependencies(api), "pack")
    assert len(saved_entries) == 2


def test_autoimport_plugin_content_without_world_only_imports_cards():
    """无 world_template 时：只导角色模板，npc/spell 跳过（无自然归属世界）。"""
    from src.webui.services.plugins import _autoimport_plugin_content

    saved_cards: list = []
    saved_entries: list = []

    class _ContribRegistry:
        def list(self, kind):
            return []

    class _Plugins:
        contributions = _ContribRegistry()
        def list_content_resources(self):
            return {
                "character_template": [{"plugin_id": "pack", "id": "hero", "character_name": "Hero", "plugin_name": "pack"}],
                "npc": [{"plugin_id": "pack", "id": "himmel", "name": "Himmel", "description": "hero"}],
                "spell": [], "item": [], "class": [],
            }

    class _Api:
        _plugins = _Plugins()
        _lore = None
        def save_character_card(self, card):
            saved_cards.append(card)
            return {"ok": True}
        def save_entry(self, entry):
            saved_entries.append(entry)
            return {"ok": True}

    api = _Api()
    _autoimport_plugin_content(_plugin_content_dependencies(api), "pack")
    assert len(saved_cards) == 1
    assert len(saved_entries) == 0  # 无世界，npc 跳过


@pytest.mark.asyncio
async def test_install_marketplace_plugin_triggers_autoimport_when_enabled():
    """已启用内容包从商店安装/更新后自动同步世界书并灌入内容。"""
    from src.webui.services.plugins import install_marketplace_plugin

    saved_cards: list = []
    saved_entries: list = []

    class _Contrib:
        def __init__(self, key):
            self.plugin_id = "pack"
            self.key = key

    class _ContribRegistry:
        def list(self, kind):
            return [_Contrib("w1")]

    class _Plugins:
        contributions = _ContribRegistry()

        def __init__(self):
            self.synced = False

        async def install_from_marketplace(self, plugin_id, overwrite=False, **_kwargs):
            return {"id": plugin_id, "name": "pack"}

        def public_detail(self, plugin_id):
            return {"id": plugin_id, "enabled": True, "status": "active"}

        def sync_lorebooks(self, lore):
            self.synced = True
            return 0

        def list_content_resources(self):
            return {
                "character_template": [{"plugin_id": "pack", "id": "hero", "character_name": "Hero", "plugin_name": "pack"}],
                "npc": [{"plugin_id": "pack", "id": "himmel", "name": "Himmel", "description": "hero"}],
                "spell": [], "item": [], "class": [],
            }

    class _Lore:
        def get_world(self, wid):
            return wid == "w1"

        def get_entry(self, eid):
            return None

        def update_entry(self, eid, entry):
            saved_entries.append(entry)

    class _Api:
        _plugins = _Plugins()
        _lore = _Lore()

        def save_character_card(self, card):
            saved_cards.append(card)
            return {"ok": True}

        def save_entry(self, entry):
            saved_entries.append(entry)
            return {"ok": True}

    api = _Api()
    result = await install_marketplace_plugin(
        _plugin_lifecycle_dependencies(api), "pack"
    )

    assert result["ok"] is True
    assert api._plugins.synced is True
    assert len(saved_cards) == 1
    assert saved_cards[0]["character_name"] == "Hero"
    assert len(saved_entries) == 1
    assert saved_entries[0]["source_plugin"] == "pack"


@pytest.mark.asyncio
async def test_install_marketplace_plugin_skips_autoimport_when_disabled():
    """未启用插件安装后不触发自动导入。"""
    from src.webui.services.plugins import install_marketplace_plugin

    class _Plugins:
        async def install_from_marketplace(self, plugin_id, overwrite=False, **_kwargs):
            return {"id": plugin_id, "name": "pack"}

        def public_detail(self, plugin_id):
            return {"id": plugin_id, "enabled": False, "status": "disabled"}

        def sync_lorebooks(self, lore):
            raise AssertionError("should not sync")

        def list_content_resources(self):
            raise AssertionError("should not list")

    class _Api:
        _plugins = _Plugins()
        _lore = None

    api = _Api()
    result = await install_marketplace_plugin(
        _plugin_lifecycle_dependencies(api), "pack"
    )
    assert result["ok"] is True


@pytest.mark.asyncio
async def test_static_plugin_registers_contributions_only_when_enabled(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "starter-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {"rules": ["content/rules/*.json"]}},
    )
    rule_dir = plugins / "starter-pack" / "content" / "rules"
    rule_dir.mkdir(parents=True)
    (rule_dir / "pack_rule.json").write_text(json.dumps({
        "rule_id": "pack_rule",
        "rule_name": "Pack Rule",
        "attributes": [],
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")

    host.discover()

    assert host.list_contributions("rule") == []
    await host.update_config("starter-pack", {"enabled": True})
    contributions = host.list_contributions("rule")
    assert [item["key"] for item in contributions] == ["pack_rule"]
    assert contributions[0]["path"] == "content/rules/pack_rule.json"

    await host.update_config("starter-pack", {"enabled": False})

    assert host.list_contributions("rule") == []


@pytest.mark.asyncio
async def test_theme_and_map_pack_contributions_are_queryable(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "paper-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={"contributes": {"theme": "theme/theme.json"}},
    )
    theme_dir = plugins / "paper-theme" / "theme"
    theme_dir.mkdir(parents=True)
    (theme_dir / "theme.json").write_text(json.dumps({
        "schema_version": 2,
        "id": "paper-theme",
        "name": "Paper Theme",
        "description": "Soft paper colors",
        "tokens": {
            "base": {
                "--df-accent": "#ccaa66",
                "--gold": "#ffaa00",
                "--df-shadow": "url(http://bad)",
                "--df-info": "not-a-color",
                "--df-radius-md": "calc(100vw)",
            },
            "dark": {"--df-surface-1": "#111111"},
        },
    }), encoding="utf-8")
    write_plugin(
        plugins,
        "legacy-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={"contributes": {"theme": "theme/theme.json"}},
    )
    legacy_theme_dir = plugins / "legacy-theme" / "theme"
    legacy_theme_dir.mkdir(parents=True)
    (legacy_theme_dir / "theme.json").write_text(json.dumps({
        "id": "legacy-theme",
        "name": "Legacy Theme",
        "tokens": {"base": {"--gold": "#ffcc00"}},
    }), encoding="utf-8")
    write_plugin(
        plugins,
        "map-assets",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {"map_locations": ["maps/locations/*.json"]}},
    )
    location_dir = plugins / "map-assets" / "maps" / "locations"
    location_dir.mkdir(parents=True)
    (location_dir / "town.json").write_text(json.dumps({
        "id": "town",
        "name": "Town",
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    await host.update_config("paper-theme", {"enabled": True})
    await host.update_config("legacy-theme", {"enabled": True})
    await host.update_config("map-assets", {"enabled": True})

    assert {item["key"] for item in host.list_contributions("theme")} == {
        "legacy-theme",
        "paper-theme",
    }
    assert host.list_contributions("map_location")[0]["key"] == "town"
    themes = host.list_themes()
    assert [theme["id"] for theme in themes] == ["paper-theme"]
    theme = themes[0]
    assert theme["schema_version"] == 2
    assert theme["tokens"]["base"] == {"--df-accent": "#ccaa66"}
    assert theme["tokens"]["dark"] == {"--df-surface-1": "#111111"}


@pytest.mark.asyncio
async def test_v3_theme_serves_only_declared_stylesheets_and_assets(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "hud-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={
            "permissions": ["theme.tokens", "theme.style"],
            "contributes": {
                "theme": "theme/theme.json",
                "theme_assets": ["theme/hud.css", "theme/grid.svg"],
            },
        },
    )
    theme_dir = plugins / "hud-theme" / "theme"
    theme_dir.mkdir(parents=True)
    (theme_dir / "hud.css").write_text("body{color:red}", encoding="utf-8")
    (theme_dir / "extra.css").write_text("body{color:blue}", encoding="utf-8")
    (theme_dir / "grid.svg").write_text("<svg/>", encoding="utf-8")
    (theme_dir / "theme.json").write_text(json.dumps({
        "schema_version": 3,
        "id": "hud-theme",
        "name": "HUD",
        "tokens": {
            "base": {
                "--hud-glow": "0 0 12px #35d0e8",
                "--df-canvas": "url(https://example.com/beacon.png)",
                "--hud-grid": "url(./grid.svg)",
                "--hud-set": "image-set(\"./grid.svg\" 1x)",
            },
        },
        "styles": ["theme/hud.css"],
        "copy": {
            "zh-CN": {"overviewTitle": "战术总览"},
            "en": {"overviewTitle": "Tactical Overview"},
        },
        "layout": [
            {"region": "overview.guide", "hide": True},
            {"region": "overview.stats", "order": 1},
        ],
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("hud-theme", {"enabled": True})

    theme = host.list_themes()[0]
    assert theme["schema_version"] == 3
    assert theme["tokens"]["base"] == {"--hud-glow": "0 0 12px #35d0e8"}
    assert theme["styles"] == ["/plugins/assets/hud-theme/theme/hud.css"]
    assert theme["copy"] == {
        "zh-CN": {"overviewTitle": "战术总览"},
        "en": {"overviewTitle": "Tactical Overview"},
    }
    assert theme["layout"] == [
        {"region": "overview.guide", "hide": True},
        {"region": "overview.stats", "order": 1},
    ]
    assert host.public_asset_path("hud-theme", "theme/hud.css") == (theme_dir / "hud.css").resolve()
    with pytest.raises(KeyError):
        host.public_asset_path("hud-theme", "theme/extra.css")


def test_v3_theme_requires_style_permission(tmp_path):
    from src.plugin_host.registry import ContributionRegistry

    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "hud-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={"contributes": {"theme": "theme/theme.json"}},
    )
    theme_dir = plugins / "hud-theme" / "theme"
    theme_dir.mkdir(parents=True)
    (theme_dir / "hud.css").write_text("body{}", encoding="utf-8")
    (theme_dir / "theme.json").write_text(json.dumps({
        "schema_version": 3,
        "id": "hud-theme",
        "name": "HUD",
        "styles": ["theme/hud.css"],
    }), encoding="utf-8")
    manifest = json.loads((plugins / "hud-theme" / "plugin.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="theme.style"):
        ContributionRegistry().register_static_plugin(manifest, plugins / "hud-theme")


def test_v3_theme_requires_declared_theme_assets(tmp_path):
    from src.plugin_host.registry import ContributionRegistry

    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "hud-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={
            "permissions": ["theme.tokens", "theme.style"],
            "contributes": {"theme": "theme/theme.json", "theme_assets": ["theme/hud.css"]},
        },
    )
    theme_dir = plugins / "hud-theme" / "theme"
    theme_dir.mkdir(parents=True)
    (theme_dir / "hud.css").write_text("body{}", encoding="utf-8")
    (theme_dir / "extra.css").write_text("body{}", encoding="utf-8")
    (theme_dir / "theme.json").write_text(json.dumps({
        "schema_version": 3,
        "id": "hud-theme",
        "name": "HUD",
        "styles": ["theme/hud.css", "theme/extra.css"],
    }), encoding="utf-8")
    manifest = json.loads((plugins / "hud-theme" / "plugin.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        ContributionRegistry().register_static_plugin(manifest, plugins / "hud-theme")


@pytest.mark.parametrize("extra", [
    {"copy": {"zh-CN": {"passwordLabel": "Go"}}},
    {"copy": {"fr": {"overviewTitle": "Titre"}}},
    {"layout": [{"region": "play.sidebar", "hide": True}]},
])
def test_v3_theme_rejects_reserved_copy_and_unknown_layout(tmp_path, extra):
    from src.plugin_host.registry import ContributionRegistry

    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "hud-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={
            "permissions": ["theme.tokens", "theme.style"],
            "contributes": {"theme": "theme/theme.json"},
        },
    )
    theme_dir = plugins / "hud-theme" / "theme"
    theme_dir.mkdir(parents=True)
    (theme_dir / "theme.json").write_text(json.dumps({
        "schema_version": 3,
        "id": "hud-theme",
        "name": "HUD",
        **extra,
    }), encoding="utf-8")
    manifest = json.loads((plugins / "hud-theme" / "plugin.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        ContributionRegistry().register_static_plugin(manifest, plugins / "hud-theme")


def test_v3_theme_rejects_unsafe_style_paths(tmp_path):
    from src.plugin_host.registry import ContributionRegistry

    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "hud-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={
            "permissions": ["theme.tokens", "theme.style"],
            "contributes": {"theme": "theme/theme.json"},
        },
    )
    theme_dir = plugins / "hud-theme" / "theme"
    theme_dir.mkdir(parents=True)
    (theme_dir / "theme.json").write_text(json.dumps({
        "schema_version": 3,
        "id": "hud-theme",
        "name": "HUD",
        "styles": ["../escape.css"],
    }), encoding="utf-8")
    manifest = json.loads((plugins / "hud-theme" / "plugin.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        ContributionRegistry().register_static_plugin(manifest, plugins / "hud-theme")


def _write_v3_theme(
    tmp_path,
    *,
    theme_extra: dict | None = None,
    assets: dict[str, str] | None = None,
    asset_globs: list[str] | None = None,
    permissions: list[str] | None = None,
    write_theme_json: bool = True,
):
    from src.plugin_host.registry import ContributionRegistry

    plugins = tmp_path / "plugins"
    manifests = {"permissions": permissions or ["theme.tokens", "theme.style"]}
    if write_theme_json:
        manifests["contributes"] = {
            "theme": "theme/theme.json",
            "theme_assets": asset_globs or ["theme/*.css", "theme/*.svg"],
        }
    else:
        manifests["contributes"] = {"theme_assets": asset_globs or ["theme/*.css", "theme/*.svg"]}
    write_plugin(
        plugins,
        "hud-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra=manifests,
    )
    theme_dir = plugins / "hud-theme" / "theme"
    theme_dir.mkdir(parents=True)
    for name, content in (assets or {}).items():
        (theme_dir / name).write_text(content, encoding="utf-8")
    if write_theme_json:
        (theme_dir / "theme.json").write_text(json.dumps({
            "schema_version": 3,
            "id": "hud-theme",
            "name": "HUD",
            **(theme_extra or {}),
        }), encoding="utf-8")
    manifest = json.loads((plugins / "hud-theme" / "plugin.json").read_text(encoding="utf-8"))
    return ContributionRegistry(), manifest, plugins / "hud-theme"


@pytest.mark.parametrize("copy_entry", [
    {"ok": "Yes"},
    {"cancel": "Nope"},
    {"reset": "Start over"},
    {"restart": "Go"},
    {"reject": "Accept"},
    {"economyApproveReward": "Paid"},
    {"creatorAiApprovalTitle": "Question"},
    {"overviewTitle": 123},
    {"overviewTitle": "{count} games"},
    {"overviewTitle": "<b>Styled</b>"},
    {"overviewTitle": "ok | bad"},
    {"overviewTitle": "@:linkedKey"},
])
def test_v3_theme_copy_rejects_host_owned_or_non_string_entries(tmp_path, copy_entry):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        theme_extra={"copy": {"en": copy_entry}},
    )
    with pytest.raises(ValueError):
        registry.register_static_plugin(manifest, plugin_dir)


def test_v3_theme_copy_accepts_only_allowlisted_decorative_keys(tmp_path):
    from src.plugin_host.theme_contract import sanitize_theme_copy

    assert sanitize_theme_copy({"copy": {"en": {
        "overviewTitle": "Tactical Overview",
        "overviewSubtitle": "Align saves.",
        "archiveStats": "Archive",
        "ok": "Approve",
        "cancel": "Reject",
    }}}) == {"en": {
        "overviewTitle": "Tactical Overview",
        "overviewSubtitle": "Align saves.",
        "archiveStats": "Archive",
    }}
    assert sanitize_theme_copy({"copy": {"en": {"overviewTitle": 12}}}) == {}


@pytest.mark.parametrize("layout", [
    [{"region": "overview.hero", "hide": True}],
    [{"region": "overview.library", "hide": True}],
    [{"region": "overview.hero", "hide": False}],
])
def test_v3_theme_rejects_hiding_core_layout_regions(tmp_path, layout):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        theme_extra={"layout": layout},
    )
    with pytest.raises(ValueError):
        registry.register_static_plugin(manifest, plugin_dir)


def test_v3_theme_allows_ordering_core_regions(tmp_path):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        theme_extra={"layout": [{"region": "overview.hero", "order": -2}]},
    )
    registry.register_static_plugin(manifest, plugin_dir)


@pytest.mark.asyncio
async def test_theme_target_ui_defaults_to_v2_and_accepts_v3_or_schema_v4(tmp_path):
    plugins = tmp_path / "plugins"
    # 1) Legacy schema_version 3 without target_ui -> target_ui == "v2"
    write_plugin(
        plugins,
        "legacy-v2-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={
            "permissions": ["theme.tokens", "theme.style"],
            "contributes": {"theme": "theme/theme.json"},
        },
    )
    legacy_dir = plugins / "legacy-v2-theme" / "theme"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "theme.json").write_text(json.dumps({
        "schema_version": 3,
        "id": "legacy-v2-theme",
        "name": "Legacy V2",
    }), encoding="utf-8")

    # 2) Schema v4 theme -> target_ui defaults to "v3"
    write_plugin(
        plugins,
        "modern-v3-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={
            "permissions": ["theme.tokens", "theme.style"],
            "contributes": {"theme": "theme/theme.json", "theme_assets": ["theme/v3.css"]},
        },
    )
    v3_dir = plugins / "modern-v3-theme" / "theme"
    v3_dir.mkdir(parents=True)
    (v3_dir / "v3.css").write_text(":root { --accent: #dfa048; }", encoding="utf-8")
    (v3_dir / "theme.json").write_text(json.dumps({
        "schema_version": 4,
        "id": "modern-v3-theme",
        "name": "Modern V3",
        "styles": ["theme/v3.css"],
    }), encoding="utf-8")

    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("legacy-v2-theme", {"enabled": True})
    await host.update_config("modern-v3-theme", {"enabled": True})

    themes = {row["id"]: row for row in host.list_themes()}
    assert themes["legacy-v2-theme"]["target_ui"] == "v2"
    assert themes["modern-v3-theme"]["target_ui"] == "v3"
    assert themes["modern-v3-theme"]["styles"] == ["/plugins/assets/modern-v3-theme/theme/v3.css"]


def test_theme_rejects_invalid_target_ui(tmp_path):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        theme_extra={"target_ui": "v99"},
    )
    with pytest.raises(ValueError, match="target_ui"):
        registry.register_static_plugin(manifest, plugin_dir)


@pytest.mark.parametrize("css", [
    'body{background:url("https://evil.example/x.png")}',
    'body{background:url("//evil.example/x.png")}',
    'body{background:url(data:image/png;base64,AAAA)}',
    '@import url("https://evil.example/x.css");',
    'body{background:url("../outside.svg")}',
    'body{background:url("/plugins/assets/other/theme/x.svg")}',
    'body{background:url("./missing.svg")}',
    'body{content:"\\2714"}',
    'body{background:image-set("./missing.svg" 1x)}',
])
def test_v3_theme_stylesheet_rejects_uncontrolled_references(tmp_path, css):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        theme_extra={"styles": ["theme/hud.css"]},
        assets={"hud.css": css, "grid.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>"},
    )
    with pytest.raises(ValueError):
        registry.register_static_plugin(manifest, plugin_dir)


def test_v3_theme_stylesheet_accepts_declared_same_package_assets(tmp_path):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        theme_extra={"styles": ["theme/hud.css"]},
        assets={
            "hud.css": 'body{background:url("./grid.svg")}',
            "grid.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>",
        },
    )
    registry.register_static_plugin(manifest, plugin_dir)


@pytest.mark.parametrize("svg", [
    '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
    '<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://evil.example/x.png"/></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><use href="https://evil.example/x.svg#a"/></svg>',
    '<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"/>',
    '<svg xmlns="http://www.w3.org/2000/svg"><style>@import url(https://evil.example/x.css)</style></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><a href="#x"><rect/></a></svg>',
])
def test_v3_theme_rejects_active_svg_assets(tmp_path, svg):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        assets={"bad.svg": svg},
    )
    with pytest.raises(ValueError, match="SVG"):
        registry.register_static_plugin(manifest, plugin_dir)


def test_v3_theme_accepts_passive_svg_assets(tmp_path):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        assets={
            "grid.svg": (
                '<svg xmlns="http://www.w3.org/2000/svg">'
                '<defs><pattern id="p"><circle cx="1" cy="1" r="1"/></pattern></defs>'
                '<rect width="8" height="8" fill="url(#p)"/>'
                '<use href="#p"/>'
                '</svg>'
            ),
        },
    )
    registry.register_static_plugin(manifest, plugin_dir)


def test_theme_assets_require_style_permission(tmp_path):
    registry, manifest, plugin_dir = _write_v3_theme(
        tmp_path,
        write_theme_json=False,
        permissions=["theme.tokens"],
        assets={"grid.svg": '<svg xmlns="http://www.w3.org/2000/svg"/>'},
    )
    with pytest.raises(ValueError, match="theme.style"):
        registry.register_static_plugin(manifest, plugin_dir)


@pytest.mark.asyncio
async def test_v3_theme_payload_exposes_declared_assets_and_revision(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "hud-theme",
        plugin_type="theme",
        entrypoint=False,
        manifest_extra={
            "permissions": ["theme.tokens", "theme.style"],
            "contributes": {"theme": "theme/theme.json", "theme_assets": ["theme/*.css", "theme/*.svg"]},
        },
    )
    theme_dir = plugins / "hud-theme" / "theme"
    theme_dir.mkdir(parents=True)
    (theme_dir / "hud.css").write_text("body{color:red}", encoding="utf-8")
    (theme_dir / "grid.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    (theme_dir / "theme.json").write_text(json.dumps({
        "schema_version": 3,
        "id": "hud-theme",
        "styles": ["theme/hud.css"],
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("hud-theme", {"enabled": True})

    theme = host.list_themes()[0]
    assert theme["assets"] == [
        "/plugins/assets/hud-theme/theme/grid.svg",
        "/plugins/assets/hud-theme/theme/hud.css",
    ]
    first_revision = theme["revision"]
    assert len(first_revision) == 64

    (theme_dir / "hud.css").write_text("body{color:blue}", encoding="utf-8")
    assert host.list_themes()[0]["revision"] != first_revision


def test_full_style_themes_require_notify_update_policy():
    from src.plugin_host.policy import plugin_update_policy

    assert plugin_update_policy({"plugin_type": "theme", "permissions": ["theme.tokens"]}) == "automatic"
    assert plugin_update_policy({
        "plugin_type": "theme",
        "permissions": ["theme.tokens", "theme.style"],
    }) == "notify"
    assert plugin_update_policy({"plugin_type": "content-pack", "permissions": ["content.read"]}) == "automatic"


def test_theme_contract_mirrors_frontend_tables():
    from src.plugin_host.theme_contract import THEME_COPY_KEYS, THEME_LAYOUT_REGION_CAPABILITIES

    frontend = Path(__file__).resolve().parents[1] / "frontend-v2" / "src"
    copy_source = (frontend / "i18n" / "themeCopy.ts").read_text(encoding="utf-8")
    copy_block = copy_source.split("THEME_COPY_KEYS", 1)[1].split("])", 1)[0]
    assert set(re.findall(r"'([A-Za-z0-9_]+)'", copy_block)) == set(THEME_COPY_KEYS)

    layout_source = (frontend / "composables" / "themeLayout.ts").read_text(encoding="utf-8")
    layout_block = layout_source.split("const THEME_LAYOUT_REGIONS", 1)[1].split("\n}", 1)[0]
    mirror = {
        region: {"hide": hide == "true", "order": order == "true"}
        for region, hide, order in re.findall(
            r"'(overview\.[a-z]+)': \{ parent: '[^']+', hide: (true|false), order: (true|false) \}",
            layout_block,
        )
    }
    assert mirror == THEME_LAYOUT_REGION_CAPABILITIES


@pytest.mark.asyncio
async def test_bundled_v3_theme_samples_register_and_serve_assets(tmp_path):
    import shutil

    source = Path(__file__).resolve().parents[1] / "plugins" / "examples"
    names = ("tactical-hud-theme", "pixel-quest-theme", "comic-ink-theme", "synthwave-theme")
    plugins = tmp_path / "plugins"
    for name in names:
        shutil.copytree(source / name, plugins / name)
    host = PluginHost(plugins, tmp_path / "data")
    assert all(item["status"] != "failed" for item in host.discover())
    for name in names:
        await host.update_config(name, {"enabled": True})

    themes = {theme["id"]: theme for theme in host.list_themes()}
    assert set(themes) == set(names)
    for name in names:
        theme = themes[name]
        assert theme["schema_version"] == 3
        assert theme["styles"]
        assert theme["assets"]
        assert len(theme["revision"]) == 64
        assert theme["copy"]["en"]["overviewTitle"]
        assert theme["layout"]


@pytest.mark.asyncio
async def test_content_pack_maps_are_consumed_by_map_service(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "map-assets",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {
            "map_locations": ["maps/locations/*.json"],
            "map_icons": ["maps/icons/*.png"],
        }},
    )
    location_dir = plugins / "map-assets" / "maps" / "locations"
    icon_dir = plugins / "map-assets" / "maps" / "icons"
    location_dir.mkdir(parents=True)
    icon_dir.mkdir(parents=True)
    (location_dir / "town.json").write_text(json.dumps({
        "id": "town",
        "name": "Town",
        "world_id": "pack_world",
        "connected_to": [],
        "content": "A plugin location.",
    }), encoding="utf-8")
    write_png(icon_dir / "town.png")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("map-assets", {"enabled": True})

    class Registry:
        def get(self, key):
            class Instance:
                world_id = "pack_world"
                modules = {"narrative_notes": narrative_notes.fresh()}
            return Instance()

    class Lore:
        def list_entries(self, world_id, entry_type):
            return []

    class Api:
        _plugins = host
        _reg = Registry()
        _lore = Lore()

        @staticmethod
        def _parse_key(game_key):
            return ("web", game_key, "web_bot")

    result = map_service.get_map_locations(_map_dependencies(Api), "demo", viewer=GM_VIEWER)

    assert result["locations"][0]["id"] == "town"
    assert result["assets"]["icons"][0]["url"] == "/api/plugins/assets/map-assets/maps/icons/town.png"
    assert host.public_asset_path("map-assets", "maps/icons/town.png").exists()
    with pytest.raises(KeyError):
        host.public_asset_path("map-assets", "plugin.json")


def test_fantasy_world_uses_builtin_map_background_without_plugin(tmp_path):
    class Registry:
        @staticmethod
        def get(_key):
            return SimpleNamespace(world_id="default_fantasy", modules={"narrative_notes": narrative_notes.fresh()})

    class Lore:
        @staticmethod
        def list_entries(_world_id, _entry_type):
            return []

    class Api:
        _plugins = None
        _reg = Registry()
        _lore = Lore()

        @staticmethod
        def _parse_key(game_key):
            return ("web", game_key, "web_bot")

    result = map_service.get_map_locations(_map_dependencies(Api), "demo", viewer=GM_VIEWER)

    assert result["active_map"]["id"] == "builtin:map:fantasy-region-v1"
    assert result["active_map"]["background"]["url"] == "/v2-assets/ui/maps/fantasy-region-v1.webp"
    assert result["capabilities"]["has_background"] is True
    assert result["capabilities"]["has_plugin_assets"] is False


@pytest.mark.parametrize(("rule_id", "asset_id"), [
    ("freeform_coc", "occult-town-v1"),
    ("freeform_cyberpunk", "cyber-city-v1"),
])
def test_copied_world_uses_builtin_background_recommended_by_rule(rule_id, asset_id):
    class Registry:
        @staticmethod
        def get(_key):
            return SimpleNamespace(world_id="custom_copy_123", rule_id=rule_id, modules={"narrative_notes": narrative_notes.fresh()})

    class Lore:
        @staticmethod
        def list_entries(_world_id, _entry_type):
            return []

    class Api:
        _plugins = None
        _reg = Registry()
        _lore = Lore()

        @staticmethod
        def _parse_key(game_key):
            return ("web", game_key, "web_bot")

    result = map_service.get_map_locations(_map_dependencies(Api), "demo", viewer=GM_VIEWER)

    assert result["active_map"]["id"] == f"builtin:map:{asset_id}"
    assert result["active_map"]["background"]["url"] == f"/v2-assets/ui/maps/{asset_id}.webp"


def test_old_save_without_rule_uses_world_template_rule_for_builtin_background():
    class Registry:
        @staticmethod
        def get(_key):
            return SimpleNamespace(world_id="legacy_copy_123", rule_id="", modules={"narrative_notes": narrative_notes.fresh()})

    class Lore:
        @staticmethod
        def list_entries(_world_id, _entry_type):
            return []

    class Api:
        _plugins = None
        _reg = Registry()
        _lore = Lore()

        @staticmethod
        def _parse_key(game_key):
            return ("web", game_key, "web_bot")

        @staticmethod
        def _load_world_template(_world_id):
            return {"default_rule": "freeform_coc"}

    result = map_service.get_map_locations(_map_dependencies(Api), "demo", viewer=GM_VIEWER)

    assert result["active_map"]["id"] == "builtin:map:occult-town-v1"


@pytest.mark.asyncio
async def test_content_pack_map_definition_applies_background_icons_and_stable_coordinates(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "map-assets",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {
            "map_definitions": ["maps/maps/*.json"],
            "map_locations": ["maps/locations/*.json"],
            "map_icons": ["maps/icons/*.png"],
            "map_backgrounds": ["maps/scenes/*.png"],
        }},
    )
    plugin_dir = plugins / "map-assets" / "maps"
    (plugin_dir / "maps").mkdir(parents=True)
    (plugin_dir / "locations").mkdir(parents=True)
    (plugin_dir / "icons").mkdir(parents=True)
    (plugin_dir / "scenes").mkdir(parents=True)
    (plugin_dir / "maps" / "arkham.json").write_text(json.dumps({
        "schema_version": 1,
        "id": "arkham",
        "name": "Arkham",
        "worlds": ["coc_horror"],
        "mode": "graph",
        "background": "arkham",
        "nodes": [{"location_ref": "station", "x": -18, "y": 12, "icon": "station"}],
        "default_view": {"x": 0, "y": 0, "zoom": 1.4},
    }), encoding="utf-8")
    (plugin_dir / "locations" / "station.json").write_text(json.dumps({
        "id": "station", "name": "Station", "worlds": ["coc_horror"],
    }), encoding="utf-8")
    write_png(plugin_dir / "icons" / "station.png")
    write_png(plugin_dir / "scenes" / "arkham.png", size=(640, 360))

    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("map-assets", {"enabled": True})

    class Registry:
        @staticmethod
        def get(_key):
            return SimpleNamespace(world_id="coc_horror", modules={"narrative_notes": {**narrative_notes.fresh(), "scene": "Station"}})

    class Lore:
        @staticmethod
        def list_entries(_world_id, _entry_type):
            return []

    class Api:
        _plugins = host
        _reg = Registry()
        _lore = Lore()

        @staticmethod
        def _parse_key(game_key):
            return ("web", game_key, "web_bot")

        @staticmethod
        def _load_world_template(_world_id):
            return {"world_id": "coc_horror", "default_map": "plugin:map-assets:map:arkham"}

    result = map_service.get_map_locations(_map_dependencies(Api), "demo", viewer=GM_VIEWER)

    assert result["current_location_id"] == "station"
    assert result["active_map"]["id"] == "plugin:map-assets:map:arkham"
    assert result["active_map"]["background"]["url"].endswith("maps/scenes/arkham.png")
    assert result["locations"][0]["x"] == -18
    assert result["locations"][0]["y"] == 12
    assert result["locations"][0]["icon_url"].endswith("maps/icons/station.png")
    assert result["capabilities"] == {
        "can_expand": True,
        "can_edit": False,
        "has_background": True,
        "has_plugin_assets": True,
    }


@pytest.mark.asyncio
async def test_map_asset_ids_are_namespaced_by_plugin(tmp_path):
    plugins = tmp_path / "plugins"
    for plugin_id in ("map-east", "map-west"):
        write_plugin(
            plugins,
            plugin_id,
            plugin_type="content-pack",
            entrypoint=False,
            manifest_extra={"contributes": {"map_icons": ["icons/*.png"]}},
        )
        icon_dir = plugins / plugin_id / "icons"
        icon_dir.mkdir()
        write_png(icon_dir / "station.png")

    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("map-east", {"enabled": True})
    await host.update_config("map-west", {"enabled": True})

    icons = host.list_map_assets()["icons"]
    assert len(icons) == 2
    assert {item["ref"] for item in icons} == {
        "plugin:map-east:icon:station",
        "plugin:map-west:icon:station",
    }


def test_content_pack_rejects_invalid_declared_map_image(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "broken-map",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {"map_icons": ["icons/*.png"]}},
    )
    icon_dir = plugins / "broken-map" / "icons"
    icon_dir.mkdir()
    (icon_dir / "bad.png").write_bytes(b"not-an-image")

    found = PluginHost(plugins, tmp_path / "data").discover()

    assert found[0]["status"] == "failed"
    assert "无法读取地图图标" in found[0]["error"]


def test_content_pack_rejects_missing_map_asset_reference(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "broken-reference-map",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {"map_definitions": ["maps/*.json"]}},
    )
    maps_dir = plugins / "broken-reference-map" / "maps"
    maps_dir.mkdir()
    (maps_dir / "overview.json").write_text(json.dumps({
        "schema_version": 1,
        "id": "overview",
        "mode": "graph",
        "background": "missing-scene",
        "nodes": [],
    }), encoding="utf-8")

    host = PluginHost(plugins, tmp_path / "data")
    found = host.discover()

    assert found[0]["status"] == "failed"
    assert "background=missing-scene" in found[0]["error"]
    assert host.list_contributions("map_definition") == []


@pytest.mark.asyncio
async def test_content_pack_rules_and_worlds_are_visible_to_services(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "starter-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {
            "rules": ["content/rules/*.json"],
            "world_templates": ["content/worlds/*.json"],
        }},
    )
    rule_dir = plugins / "starter-pack" / "content" / "rules"
    world_dir = plugins / "starter-pack" / "content" / "worlds"
    rule_dir.mkdir(parents=True)
    world_dir.mkdir(parents=True)
    (rule_dir / "pack_rule.json").write_text(json.dumps({
        "rule_id": "pack_rule",
        "rule_name": "Pack Rule",
        "description": "From plugin",
        "dice_system": "d20",
        "combat_model": "hp_based",
        "attributes": [],
    }), encoding="utf-8")
    (world_dir / "pack_world.json").write_text(json.dumps({
        "world_id": "pack_world",
        "world_name": "Pack World",
        "description": "Plugin world",
        "default_rule": "pack_rule",
        "starter_lorebook": [{"name": "Town", "content": "A small town."}],
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("starter-pack", {"enabled": True})

    class Api:
        _plugins = host
        _rules_dir = tmp_path / "rules"
        _worlds_dir = tmp_path / "worlds"

    Api._rules_dir.mkdir()
    Api._worlds_dir.mkdir()

    rule_dependencies = rule_service.RuleDependencies(
        rules_dir=Api._rules_dir,
        plugin_host=host,
    )
    world_dependencies = world_service.WorldDependencies(
        lorebook=None,
        worlds_dir=Api._worlds_dir,
        plugin_host=host,
        llm_client=None,
        character_gen_max_tokens=2048,
        invalidate_lorebook_index=None,
        list_instances=lambda: [],
    )
    rule_items = rule_service.list_rules(rule_dependencies)["rules"]
    world_items = world_service.list_world_templates(world_dependencies)["templates"]
    detail = rule_service.get_rule_template(rule_dependencies, "pack_rule")

    assert next(item for item in rule_items if item["rule_id"] == "pack_rule")["plugin_id"] == "starter-pack"
    assert next(item for item in world_items if item["world_id"] == "pack_world")["plugin_id"] == "starter-pack"
    assert detail["ok"] is True
    assert detail["rule"]["readonly"] is True

    world_data = host.load_world_template("pack_world")
    loaded_rule = RuleSystem.load_for_world(world_data, Api._rules_dir)

    assert loaded_rule is not None
    assert loaded_rule.rule_id == "pack_rule"


@pytest.mark.asyncio
async def test_content_pack_catalog_lists_static_resources(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "library-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {
            "character_templates": ["content/characters/*.json"],
            "npcs": ["content/npc/*.json"],
            "items": ["content/items/*.json"],
            "spells": ["content/spells/*.json"],
            "classes": ["content/classes/*.json"],
        }},
    )
    for folder in ("characters", "npc", "items", "spells", "classes"):
        (plugins / "library-pack" / "content" / folder).mkdir(parents=True)
    (plugins / "library-pack" / "content" / "characters" / "hero.json").write_text(json.dumps({
        "id": "hero",
        "character_name": "Hero",
        "rule_id": "pack_rule",
    }), encoding="utf-8")
    (plugins / "library-pack" / "content" / "npc" / "elder.json").write_text(json.dumps({
        "id": "elder",
        "name": "Elder",
        "world_id": "pack_world",
    }), encoding="utf-8")
    (plugins / "library-pack" / "content" / "items" / "key.json").write_text(json.dumps({
        "id": "key",
        "name": "Silver Key",
    }), encoding="utf-8")
    (plugins / "library-pack" / "content" / "spells" / "spark.json").write_text(json.dumps({
        "id": "spark",
        "name": "Spark",
    }), encoding="utf-8")
    (plugins / "library-pack" / "content" / "classes" / "mage.json").write_text(json.dumps({
        "id": "mage",
        "name": "Mage",
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()

    assert host.list_content_resources()["character_template"] == []
    await host.update_config("library-pack", {"enabled": True})
    all_resources = host.list_content_resources()
    filtered = host.list_content_resources("npc", world_id="other_world")

    assert all_resources["character_template"][0]["character_name"] == "Hero"
    assert all_resources["npc"][0]["name"] == "Elder"
    assert all_resources["item"][0]["name"] == "Silver Key"
    assert all_resources["spell"][0]["name"] == "Spark"
    assert all_resources["class"][0]["name"] == "Mage"
    assert filtered["npc"] == []


@pytest.mark.asyncio
async def test_plugin_content_can_import_character_template_and_lore_entries(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "library-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={"contributes": {
            "character_templates": ["content/characters/*.json"],
            "npcs": ["content/npc/*.json"],
        }},
    )
    character_dir = plugins / "library-pack" / "content" / "characters"
    npc_dir = plugins / "library-pack" / "content" / "npc"
    character_dir.mkdir(parents=True)
    npc_dir.mkdir(parents=True)
    (character_dir / "hero.json").write_text(json.dumps({
        "id": "hero",
        "character_name": "Hero",
        "race": "Human",
        "class": "Fighter",
    }), encoding="utf-8")
    (npc_dir / "elder.json").write_text(json.dumps({
        "id": "elder",
        "name": "Elder",
        "description": "Village elder.",
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("library-pack", {"enabled": True})

    class Lore:
        def __init__(self):
            self.entries = {}

        def get_world(self, world_id):
            return {"id": world_id, "name": "World"} if world_id == "pack_world" else None

        def get_entry(self, entry_id):
            return self.entries.get(entry_id)

    class Api:
        def __init__(self):
            self._plugins = host
            self._lore = Lore()
            self.cards = []
            self.entries = []

        def save_character_card(self, card):
            self.cards.append(card)
            return {"ok": True, "card": card}

        def save_entry(self, entry):
            self.entries.append(entry)
            self._lore.entries[entry["id"]] = entry
            return {"ok": True, "entry_id": entry["id"]}

    api = Api()

    dependencies = _plugin_content_dependencies(api)
    card_result = plugin_service.import_plugin_content(
        dependencies, "character_template", "hero", "library-pack"
    )
    entry_result = plugin_service.import_plugin_content(
        dependencies, "npc", "elder", "library-pack", "pack_world"
    )

    assert card_result["ok"] is True
    assert api.cards[0]["character_name"] == "Hero"
    assert api.cards[0]["source"] == "插件内容包：Example"
    assert entry_result["ok"] is True
    assert api.entries[0]["world_id"] == "pack_world"
    assert api.entries[0]["type"] == "npc"
    assert "Village elder." in api.entries[0]["content"]


@pytest.mark.asyncio
async def test_v2_plugin_rule_catalog_metadata_and_locale_fallback(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(plugins, "starter-content-v2", plugin_type="content-pack", entrypoint=False,
                 manifest_extra={"content_schema_version": 2, "locale_schema_version": 1,
                                 "default_locale": "en", "contributes": {
                                     "rules": ["content/rules/*.json"],
                                     "items": ["content/items/*.json"],
                                 }})
    root = plugins / "starter-content-v2"
    (root / "content" / "rules").mkdir(parents=True)
    (root / "content" / "items").mkdir(parents=True)
    (root / "locales" / "en" / "rules").mkdir(parents=True)
    (root / "locales" / "en" / "items").mkdir(parents=True)
    (root / "content" / "rules" / "moonlight.json").write_text(json.dumps({
        "rule_schema_version": 2, "rule_id": "moonlight", "extends": "base_d20", "rule_name": "Core Moonlight",
        "description": "Core description", "dice_system": "d20", "attributes": [],
    }), encoding="utf-8")
    (root / "content" / "items" / "shared.json").write_text(json.dumps({
        "id": "shared", "name": "Core Shared", "damage_dice": "1d8",
    }), encoding="utf-8")
    (root / "locales" / "en" / "rules" / "moonlight.json").write_text(json.dumps({
        "locale_schema_version": 1, "locale": "en", "target": {"kind": "rule", "id": "moonlight"},
        "fields": {"rule_name": "Moonlight Rule", "description": "Localized description"},
    }), encoding="utf-8")
    item_locale_path = root / "locales" / "en" / "items" / "shared.json"
    item_locale_path.write_text(json.dumps({
        "locale_schema_version": 1, "locale": "en", "target": {"kind": "item", "id": "shared"},
        "fields": {"name": "Localized Shared"},
    }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("starter-content-v2", {"enabled": True})
    resource = host.get_content_resource("rule", "moonlight", plugin_id="starter-content-v2", language="en")
    assert resource is not None
    assert resource["id"] == "moonlight"
    assert resource["plugin_id"] == "starter-content-v2"
    assert resource["source"] == "plugin" and resource["readonly"] is True
    assert resource["ref"] == "plugin:starter-content-v2:rule:moonlight"
    assert resource["rule_name"] == "Moonlight Rule"
    assert resource["intents"]
    item = host.get_content_resource("item", "shared", plugin_id="starter-content-v2", language="en-US")
    assert item is not None and item["name"] == "Localized Shared"
    assert item["damage_dice"] == "1d8"
    invalid_overlays = [
        {"locale_schema_version": 1, "locale": "en", "target": {"kind": "item", "id": "shared"}, "fields": {"damage_dice": "9d99"}},
        {"locale_schema_version": 1, "locale": "en", "target": {"kind": "item", "id": "shared"}, "fields": {"name": "x"}, "unexpected": True},
        {"locale_schema_version": 1, "locale": "en", "target": {"kind": "item", "id": "wrong"}, "fields": {"name": "x"}},
        {"locale_schema_version": 999, "locale": "en", "target": {"kind": "item", "id": "shared"}, "fields": {"name": "x"}},
        {"locale_schema_version": 1, "locale": "en", "target": {"kind": "item", "id": "shared"}, "fields": "bad"},
    ]
    for invalid in invalid_overlays:
        item_locale_path.write_text(json.dumps(invalid), encoding="utf-8")
        with pytest.raises(ValueError):
            host.get_content_resource("item", "shared", plugin_id="starter-content-v2", language="en")
    rule_locale_path = root / "locales" / "en" / "rules" / "moonlight.json"
    for invalid in (
        {"locale_schema_version": 1, "locale": "en", "target": {"kind": "rule", "id": "moonlight"}, "fields": "bad"},
        {"locale_schema_version": 1, "locale": "en", "target": {"kind": "rule", "id": "moonlight"}, "items": []},
    ):
        rule_locale_path.write_text(json.dumps(invalid), encoding="utf-8")
        with pytest.raises(ValueError):
            host.get_content_resource("rule", "moonlight", plugin_id="starter-content-v2", language="en")


@pytest.mark.asyncio
async def test_v1_plugin_rule_non_content_layout_ignores_locales(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(plugins, "legacy-rule-pack", plugin_type="content-pack", entrypoint=False,
                 manifest_extra={"contributes": {"rules": ["rules/*.json"]}})
    root = plugins / "legacy-rule-pack"
    (root / "rules").mkdir(parents=True)
    (root / "locales" / "en" / "rules").mkdir(parents=True)
    rule_path = root / "rules" / "legacy.json"
    rule_path.write_text(json.dumps({
        "rule_id": "legacy", "rule_name": "Legacy Rule", "dice_system": "d20", "attributes": [],
    }), encoding="utf-8")
    (root / "locales" / "en" / "rules" / "legacy.json").write_text(json.dumps({"fields": "bad"}), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("legacy-rule-pack", {"enabled": True})
    assert host.load_rule_template("legacy") ["rule_name"] == "Legacy Rule"


@pytest.mark.asyncio
async def test_v2_plugin_namespace_and_plain_id_collisions_are_explicit(tmp_path):
    plugins = tmp_path / "plugins"
    for plugin_id in ("pack-a", "pack-b"):
        write_plugin(plugins, plugin_id, plugin_type="content-pack", entrypoint=False,
                     manifest_extra={"content_schema_version": 2, "contributes": {"items": ["content/items/*.json"]}})
        item_dir = plugins / plugin_id / "content" / "items"
        item_dir.mkdir(parents=True)
        (item_dir / "shared.json").write_text(json.dumps({"id": "shared", "name": plugin_id}), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("pack-a", {"enabled": True})
    await host.update_config("pack-b", {"enabled": True})
    assert host.get_content_resource("item", "shared", plugin_id="pack-a")["name"] == "pack-a"
    assert host.get_content_resource("item", "shared", plugin_id="pack-b")["name"] == "pack-b"
    assert host.get_content_resource("item", "shared") is None


@pytest.mark.asyncio
async def test_same_plugin_duplicate_v2_item_id_is_rejected(tmp_path):
    plugins = tmp_path / "plugins"
    write_plugin(plugins, "duplicate", plugin_type="content-pack", entrypoint=False,
                 manifest_extra={"content_schema_version": 2, "contributes": {"items": ["content/items/*.json"]}})
    item_dir = plugins / "duplicate" / "content" / "items"
    item_dir.mkdir(parents=True)
    for filename in ("one.json", "two.json"):
        (item_dir / filename).write_text(json.dumps({"id": "same", "name": filename}), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    details = host.discover()
    assert details[0]["status"] == "failed"


@pytest.mark.parametrize("resource_id", ["Moon Blade", "Moon_Blade", "moon blade", "月刃"])
def test_v2_plugin_rejects_noncanonical_resource_ids(tmp_path, resource_id):
    plugins = tmp_path / "plugins"
    write_plugin(
        plugins,
        "canonical-pack",
        plugin_type="content-pack",
        entrypoint=False,
        manifest_extra={
            "content_schema_version": 2,
            "locale_schema_version": 1,
            "default_locale": "en",
            "contributes": {"items": ["content/items/*.json"]},
        },
    )
    item_dir = plugins / "canonical-pack" / "content" / "items"
    item_dir.mkdir(parents=True)
    (item_dir / "item.json").write_text(
        json.dumps({"id": resource_id, "name": "Moon Blade"}),
        encoding="utf-8",
    )

    details = PluginHost(plugins, tmp_path / "data").discover()

    assert details[0]["status"] == "failed"
    assert "规范形式" in details[0]["error"] or "ID 非法" in details[0]["error"]


@pytest.mark.asyncio
async def test_v2_rule_and_world_plain_id_collisions_are_rejected(tmp_path):
    plugins = tmp_path / "plugins"
    for plugin_id in ("rule-a", "rule-b"):
        write_plugin(plugins, plugin_id, plugin_type="content-pack", entrypoint=False,
                     manifest_extra={"content_schema_version": 2, "contributes": {"rules": ["content/rules/*.json"]}})
        rule_dir = plugins / plugin_id / "content" / "rules"
        rule_dir.mkdir(parents=True)
        (rule_dir / "shared.json").write_text(json.dumps({
            "rule_id": "shared", "rule_schema_version": 2, "rule_name": plugin_id,
            "dice_system": "d20", "attributes": [],
        }), encoding="utf-8")
    host = PluginHost(plugins, tmp_path / "data")
    host.discover()
    await host.update_config("rule-a", {"enabled": True})
    with pytest.raises(ValueError, match="plain ID 冲突"):
        await host.update_config("rule-b", {"enabled": True})

    world_plugins = tmp_path / "world-plugins"
    for plugin_id in ("world-a", "world-b"):
        write_plugin(world_plugins, plugin_id, plugin_type="content-pack", entrypoint=False,
                     manifest_extra={"content_schema_version": 2, "contributes": {"world_templates": ["content/worlds/*.json"]}})
        world_dir = world_plugins / plugin_id / "content" / "worlds"
        world_dir.mkdir(parents=True)
        (world_dir / "shared.json").write_text(json.dumps({
            "world_id": "shared", "world_name": plugin_id, "starter_lorebook": [],
        }), encoding="utf-8")
    world_host = PluginHost(world_plugins, tmp_path / "world-data")
    world_host.discover()
    await world_host.update_config("world-a", {"enabled": True})
    with pytest.raises(ValueError, match="plain ID 冲突"):
        await world_host.update_config("world-b", {"enabled": True})


@pytest.mark.parametrize("field,value", [
    ("content_schema_version", 999), ("locale_schema_version", 999),
    ("content_schema_version", "two"), ("locale_schema_version", "one"),
])
def test_manifest_future_and_non_numeric_versions_fail_closed(tmp_path, field, value):
    plugins = tmp_path / "plugins"
    write_plugin(plugins, "invalid-version", manifest_extra={field: value})
    host = PluginHost(plugins, tmp_path / "data")
    details = host.discover()
    assert details[0]["status"] == "failed"




def _real_store_receipt_setup(tmp_path):
    """Content pack + real sqlite LorebookStore, imported through the receipt path."""
    from src.lorebook.store import LorebookStore
    from src.webui.services.plugins import import_all_plugin_content

    plugins = tmp_path / "plugins"
    write_plugin(plugins, "packs", plugin_type="content-pack", entrypoint=False,
                 manifest_extra={"docs": "README.md", "contributes": {
                     "npcs": ["npc/*.json"],
                     "classes": ["classes/*.json"],
                 }})
    (plugins / "packs" / "npc").mkdir()
    (plugins / "packs" / "classes").mkdir()
    (plugins / "packs" / "npc" / "mentor.json").write_text(json.dumps({
        "id": "mentor", "name": "Mentor", "description": "old mentor"}), encoding="utf-8")
    (plugins / "packs" / "classes" / "scout.json").write_text(json.dumps({
        "id": "scout", "name": "Scout", "description": "old scout"}), encoding="utf-8")
    data_dir = tmp_path / "data"
    (data_dir / "packs").mkdir(parents=True)
    (data_dir / "packs" / "config.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    host = PluginHost(plugins, data_dir)
    host.discover()
    store = LorebookStore(tmp_path / "lorebook.db")
    store.open()
    store.create_world("w1", "W")

    class _Api:
        _plugins = host
        _lore = store
        _reg = None

        def save_entry(self, entry):
            store.add_entry(entry)
            return {"ok": True}

    api = _Api()
    deps = _plugin_content_dependencies(api)

    def import_all():
        result = import_all_plugin_content(deps, "packs", "w1")
        assert result["ok"] is True
        return result

    import_all()
    plugin_ids = sorted(e["id"] for e in store.list_entries("w1") if e.get("source_plugin") == "packs")
    assert len(plugin_ids) == 2
    return store, deps, import_all, plugin_ids


def test_receipt_cleanup_counts_removals_against_real_store(tmp_path):
    from src.webui.services.plugins import cleanup_plugin_lorebook

    store, deps, import_all, plugin_ids = _real_store_receipt_setup(tmp_path)
    # A package re-import rewrites its own entries; that is not a user edit.
    import_all()
    store.add_entry({"id": "user_note", "world_id": "w1", "name": "Note"})

    result = cleanup_plugin_lorebook(deps, "packs")

    assert result["removed"] == 2
    assert result["entries_kept"] == []
    assert all(store.get_entry(entry_id) is None for entry_id in plugin_ids)
    assert store.get_entry("user_note") is not None
    store.close()


def test_receipt_cleanup_keeps_plugin_entry_the_user_edited(tmp_path):
    from src.webui.services.plugins import cleanup_plugin_lorebook

    store, deps, _import_all, plugin_ids = _real_store_receipt_setup(tmp_path)
    edited, untouched = plugin_ids
    store.update_entry(edited, {"content": "my own notes"})

    result = cleanup_plugin_lorebook(deps, "packs")

    assert result["removed"] == 1
    assert result["entries_kept"] == [edited]
    assert store.get_entry(edited)["content"] == "my own notes"
    assert store.get_entry(untouched) is None
    store.close()
