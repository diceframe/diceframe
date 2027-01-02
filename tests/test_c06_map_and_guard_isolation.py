"""C06: map/background scoping and V11 source-aware module/save guards."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from src.adventures.bundle import AdventureBundleLoader
from src.adventures.registry import AdventureSource, AdventureSourceConflict, AdventureSourceRegistry
from src.adventures.resolver import AdventureResolver, binding_uses_source
from src.engine.persistence import scan_save_metadata
from src.webui.services.creator_playtest import prepare_snapshot, snapshot_source


def _explicit_game(key, selected):
    import src.engine.modules.module_selection as sel_mod
    from src.engine.game_instance import GameInstance
    from src.engine.modules import content_binding as cb_mod, ruleset_runtime as rr_mod
    inst = GameInstance(game_key=key, world_id="w_shared", rule_id="freeform_fantasy", language="en", gm_uid="gm1")
    packages = {pid: {"version": "1.0.0", "digest": "sha256:" + "0" * 64} for pid in selected}
    pair = sel_mod.build_explicit_slots(
        runtime_id="core:dnd2024", requested=list(selected),
        closure=[{"id": pid, "reason": "requested"} for pid in selected], packages=packages,
    )
    sel_mod.install_explicit_slots(inst, pair)
    slot = rr_mod.fresh()
    slot["binding"] = {"id": "core:dnd2024"}
    inst.modules["ruleset_runtime"] = slot
    inst.modules["content_binding"] = cb_mod.fresh()
    return inst


def _map_def(mid, pid, label):
    return {"id": mid, "plugin_id": pid, "name": label, "background": "sc-" + mid[-1], "nodes": []}


def _map_assets():
    p1, p2 = "c06-pack-a", "c06-pack-b"
    return {
        "maps": [_map_def("map-a", p1, "Map A"), _map_def("map-b", p2, "Map B")],
        "locations": [_map_def("ploc-a", p1, "LocAlpha"), _map_def("ploc-b", p2, "LocBeta")],
        "icons": [],
        "scenes": [
            {"id": "sc-a", "plugin_id": p1, "url": "/sc-a.webp"},
            {"id": "sc-b", "plugin_id": p2, "url": "/sc-b.webp"},
        ],
    }


def test_game_domain_map_asset_closure_filter():
    from src.engine.game_instance import GameInstance
    from src.webui.assembly import game_domain as game_domain_mod
    helper = getattr(game_domain_mod, "map_assets_for_instance", None)
    assert callable(helper), "game_domain must expose map_assets_for_instance"
    scoped_map = {"c06-pack-a": "global", "c06-pack-b": "explicit_games_only"}
    scoped = lambda pid: scoped_map.get(str(pid), "global")
    assets = _map_assets()

    inst_a = _explicit_game(("web", "ma", "bot"), ["c06-pack-a"])
    got_a = helper(assets, scoped, inst_a)
    assert {r["id"] for r in got_a["maps"]} == {"map-a"}
    assert {r["id"] for r in got_a["scenes"]} == {"sc-a"}
    assert {r["id"] for r in got_a["locations"]} == {"ploc-a"}

    legacy = GameInstance(game_key=("web", "ml", "bot"), world_id="w_shared")
    got_leg = helper(assets, scoped, legacy)
    assert {r["id"] for r in got_leg["maps"]} == {"map-a"}
    assert helper(assets, scoped, None) == got_leg

    broken = _explicit_game(("web", "mb", "bot"), ["c06-pack-a"])
    broken.modules["module_selection"]["package_ids"] = []
    got_broken = helper(assets, scoped, broken)
    assert all(not rows for rows in got_broken.values())


def _map_deps(tmp_path, inst, list_assets, saved):
    from src.webui.services import maps as map_service
    from src.webui.services.map_backgrounds import validate_map_background_selection

    async def fake_save(target):
        saved.append(target)

    def validate(sel):
        return validate_map_background_selection(tmp_path / "bg", lambda _aid: None, sel)

    return map_service.MapDependencies(
        get_instance=lambda parts: inst,
        parse_game_key=lambda key: tuple(str(key).split("|")),
        list_lore_entries=lambda _w, _t: [],
        list_map_assets=list_assets,
        validate_background_selection=validate,
        save_instance=fake_save,
        load_world_template=lambda _wid: {},
        map_background_file=lambda _aid: None,
        generated_image_file=lambda _aid: None,
    )


def test_maps_service_scopes_assets_and_background_selection(tmp_path):
    from src.engine.participant_view import Viewer
    from src.webui.services import maps as map_service
    inst_a = _explicit_game(("web", "map-svc", "bot"), ["c06-pack-a"])
    saved = []
    seen_instances = []

    def list_assets(world_id, *, instance=None):
        seen_instances.append(instance)
        return _map_assets()

    deps = _map_deps(tmp_path, inst_a, list_assets, saved)
    key_str = "|".join(inst_a.game_key)
    view = map_service.get_map_locations(deps, key_str, viewer=Viewer("gm", "gm1"))
    assert inst_a in seen_instances
    assert {r["plugin_id"] for r in view["assets"]["scenes"]} == {"c06-pack-a"}
    opts = [o for o in view["background_options"] if o.get("kind") == "plugin"]
    assert len(opts) == 1
    assert "LocBeta" not in json.dumps(view)
    assert "LocAlpha" in json.dumps(view)

    bad_sel = {"kind": "plugin", "map_id": "plugin:c06-pack-b:map:map-b"}
    rejected = asyncio.run(map_service.update_map_background(deps, key_str, bad_sel))
    assert rejected["ok"] is False
    assert rejected["error_code"] == "maps_content_pack_background_unavailable"
    assert saved == []

    good_sel = {"kind": "plugin", "map_id": "plugin:c06-pack-a:map:map-a"}
    accepted = asyncio.run(map_service.update_map_background(deps, key_str, good_sel))
    assert accepted["ok"] is True
    assert len(saved) == 1


def test_maps_service_accepts_one_arg_list_map_assets(tmp_path):
    from src.engine.game_instance import GameInstance
    inst = GameInstance(game_key=("web", "leg-map", "bot"), world_id="w_shared")
    def list_assets(world_id):
        return {"maps": [], "locations": [], "icons": [], "scenes": []}
    deps = _map_deps(tmp_path, inst, list_assets, [])
    from src.engine.participant_view import Viewer
    from src.webui.services import maps as map_service
    view = map_service.get_map_locations(deps, "|".join(inst.game_key), viewer=Viewer("gm", "gm1"))
    assert view["locations"] == []


def test_module_guard_fail_closed_on_scan_exception(tmp_path):
    from src.webui.services.modules import ModuleInUse, assert_module_action_allowed, module_action_guard
    from tests.test_module_bound_guards import _Deps, _make_module

    host, registry = _make_module(tmp_path)
    deps = _Deps(host, registry, [])

    def broken_scan():
        raise OSError("save directory unreadable")

    deps.list_save_metadata = broken_scan
    for action in ("uninstall", "disable", "update"):
        with pytest.raises(ModuleInUse):
            assert_module_action_allowed(deps, "castle-module", action)
    assert_module_action_allowed(deps, "castle-module", "view")
    assert module_bound_games_read(deps) == []
    verdict = module_action_guard(deps, "castle-module")
    assert verdict["actions"]["uninstall"]["allowed"] is False
    assert verdict["actions"]["disable"]["reason"] == "MODULE_IN_USE"


def module_bound_games_read(deps):
    from src.webui.services.modules import module_bound_games
    return module_bound_games(deps, "castle-module")


def test_module_guard_fail_closed_on_unreadable_save_and_respects_unrelated_paused(tmp_path):
    from src.webui.services.modules import ModuleInUse, assert_module_action_allowed
    from tests.test_module_bound_guards import _Deps, _make_module

    host, registry = _make_module(tmp_path)
    from src.engine.game_instance import GameRegistry
    saves = GameRegistry(tmp_path)
    broken_dir = saves.save_dir / "web,unreadable,bot"
    broken_dir.mkdir(parents=True)
    (broken_dir / "state.json").write_text("{not valid json", encoding="utf-8")

    paused_dir = saves.save_dir / "web,other-paused,bot"
    paused_dir.mkdir(parents=True)
    (paused_dir / "state.json").write_text(json.dumps({
        "adventure_binding": {"adventure_id": "unrelated:quest"},
    }), encoding="utf-8")

    deps = _Deps(host, registry, [])
    from src.engine.persistence import scan_save_metadata
    deps.list_save_metadata = lambda: scan_save_metadata(saves)
    with pytest.raises(ModuleInUse) as excinfo:
        assert_module_action_allowed(deps, "castle-module", "disable")
    assert any("unreadable" in row["game_key"] for row in excinfo.value.games)

    (broken_dir / "state.json").unlink()
    assert_module_action_allowed(deps, "castle-module", "disable")


def _write_v2_pkg(parent: Path, dirname: str, aid: str, *, runtime_id="core:adventure", required_rule="", fact="done"):
    pkg = Path(parent) / dirname
    manifest = {
        "schema_version": 1, "adventure_id": aid, "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
    }
    manifest["recommended_world_id"] = "w_shared"
    manifest["required_runtime"] = {"id": runtime_id, "minimum_version": 1}
    manifest["default_locale"] = "en"
    manifest["supported_locales"] = ["en"]
    if required_rule:
        manifest["required_rule_id"] = required_rule
    graph = {
        "id": dirname, "format": "diceframe:adventure-graph-v2",
        "chapters": [{"id": "c1", "name": "C1"}],
        "nodes": [{"id": "start", "type": "scene", "chapter_id": "c1", "transitions": [],
                   "on_complete": [{"type": "world_op", "op": {"op": "set_fact", "key": "k", "value": fact}}]}],
        "objectives": [{"id": "obj1", "name": "O1", "node_ids": ["start"]}],
        "milestones": [], "start_node_ids": ["start"],
    }
    adv = {"schema_version": 1, "kind": "adventure", "id": dirname,
           "source_ref": "test:" + dirname, "recommended_world_id": "w_shared",
           "automation_level": "reference", **graph}
    locale = {"locale_schema_version": 1, "locale": "en",
              "target": {"kind": "adventure", "id": dirname},
              "fields": {"tutorial": {"name": aid, "summary": "s"}}}
    files = {"manifest.json": manifest, "adventure.json": adv, "locales/en/adventure.json": locale}
    for rel, payload in files.items():
        target = pkg / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload), encoding="utf-8")
    return pkg


def test_multi_source_same_adventure_id_and_incomplete_source(tmp_path):
    sources = [
        ("builtin", "", "d_builtin"),
        ("user", "", "d_user"),
        ("plugin", "c06-pack-a", "d_pa"),
        ("plugin", "c06-pack-b", "d_pb"),
    ]
    reg = AdventureSourceRegistry()
    for kind, sid, dname in sources:
        _write_v2_pkg(tmp_path, dname, "shared:multi")
        reg.register(AdventureSource(kind, sid, AdventureBundleLoader(tmp_path, {dname})))
    resolver = AdventureResolver(reg)

    with pytest.raises(AdventureSourceConflict):
        resolver.resolve("shared:multi")
    with pytest.raises(AdventureSourceConflict):
        resolver.resolve_binding({"adventure_id": "shared:multi"}, "en")

    for kind, sid, _dir in sources:
        res = resolver.resolve_with_source("shared:multi", "en", source_kind=kind, source_id=sid)
        b = res.binding("w_shared")
        assert res.bundle.manifest.adventure_id == "shared:multi"
        assert b["source_kind"] == kind and b["source_id"] == sid
        back = resolver.resolve_binding(b, "en")
        assert (back.source_kind, back.source_id) == (kind, sid)
        assert binding_matches_local(b, back.binding("w_shared"))

    legacy = {"adventure_id": "shared:multi"}
    assert binding_uses_source(legacy, "plugin", "c06-pack-a")
    assert binding_uses_source(legacy, "plugin", "c06-pack-b")
    incomplete = {"adventure_id": "shared:multi", "source_kind": "plugin"}
    assert binding_uses_source(incomplete, "plugin", "c06-pack-a")
    exact = {"adventure_id": "shared:multi", "source_kind": "plugin", "source_id": "c06-pack-a"}
    assert binding_uses_source(exact, "plugin", "c06-pack-a")
    assert not binding_uses_source(exact, "plugin", "c06-pack-b")


def binding_matches_local(binding, expected):
    from src.adventures.resolver import binding_matches
    return binding_matches(binding, expected)


def test_playtest_snapshot_private_identity_and_selected_adventure_only(tmp_path):
    data_dir = tmp_path / "data"
    proj = tmp_path / "proj"
    _write_v2_pkg(proj / "adventures", "one", "shared:pt-one")
    _write_v2_pkg(proj / "adventures", "two", "shared:pt-two")
    manifest = {
        "schema_version": 1, "id": "multi-proj", "name": "Multi",
        "version": "1.0.0", "plugin_type": "content-pack",
        "adventure_packages": ["adventures/one", "adventures/two"], "contributes": {},
    }
    (proj / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    sid = "a" * 64

    preview = prepare_snapshot(data_dir, proj, manifest, source_id=sid, adventure_id="", language="en")
    assert preview["ok"] is True
    assert len(preview["adventures"]) == 2
    assert not (data_dir / "creator_playtests" / sid).exists()

    chosen = prepare_snapshot(
        data_dir, proj, manifest, source_id=sid,
        adventure_id="shared:pt-two", language="en",
    )
    assert chosen["ok"] is True
    reg = AdventureSourceRegistry(
        explicit_source=lambda k, s: snapshot_source(data_dir, k, s),
    )
    resolver = AdventureResolver(reg)
    res = resolver.resolve_with_source("shared:pt-two", "en", source_kind="playtest", source_id=sid)
    binding = res.binding("w_shared")
    assert binding["adventure_id"] == "shared:pt-two"
    again = resolver.resolve_binding(binding, "en")
    assert again.adventure_id == "shared:pt-two"
    with pytest.raises(ValueError):
        resolver.resolve_binding({**binding, "source_id": "d" * 64}, "en")
