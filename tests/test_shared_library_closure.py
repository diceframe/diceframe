"""R1-6 pack-scoped shared libraries and save content closure tests."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.registry import AdventureSourceRegistry
from src.adventures.resolver import AdventureResolver, binding_matches
from src.adventures.shared_libraries import (
    SharedLibraryError,
    canonical_entities_digest,
    compare_closure,
    load_shared_library,
    parse_declared_libraries,
)
from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.game_state_codec import GameStateCodec
from src.engine.modules import adventure_runtime_state
from src.engine.world_state import apply_world_ops
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.content_sources import sync_plugin_adventure_sources
from src.webui.services import adventures

WORLD_ID = "shared_test_world"
RULE_ID = "test:shared-lib"
FAKE_RUNTIME = SimpleNamespace(
    capabilities=SimpleNamespace(adventure_formats=("diceframe:adventure-graph-v2",)),
    runtime_id=RULE_ID,
    runtime_version=1,
)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _default_tavern_entities() -> dict[str, dict[str, dict[str, Any]]]:
    return {
        "npc": {
            "tavern_owner": {
                "id": "tavern_owner",
                "name": "Shared Garrick",
                "description": "Shared template owner of the crossroads tavern.",
            },
            "shared_innkeeper": {
                "id": "shared_innkeeper",
                "name": "Shared Innkeeper",
                "description": "Only exists in the shared library, never local.",
            },
        },
        "map_location": {
            "crossroads_tavern": {
                "id": "crossroads_tavern",
                "name": "Crossroads Tavern",
                "description": "A timber hall with a hearth.",
            },
        },
    }


def _write_library(
    plugin_dir: Path,
    library_id: str = "tavern_lib",
    *,
    version: str = "1.0.0",
    entities: dict[str, Any] | None = None,
) -> dict[str, Any]:
    entities = entities if entities is not None else _default_tavern_entities()
    digest = canonical_entities_digest(entities)
    rel_dir = f"libraries/{library_id}"
    _write_json(plugin_dir / rel_dir / "library.json", {
        "schema_version": 1,
        "kind": "shared_library",
        "library_id": library_id,
        "version": version,
        "entities": entities,
    })
    return {
        "declaration": {
            "library_id": library_id, "version": version, "path": rel_dir, "digest": digest,
        },
        "dependency": {"library_id": library_id, "version": version, "digest": digest},
        "digest": digest,
        "path": plugin_dir / rel_dir,
    }


def _write_adventure(
    pack_root: Path,
    dir_name: str,
    adventure_id: str,
    *,
    shared_deps: list[dict[str, str]] | None = None,
    local_owner_description: str = "Local private tavern keeper.",
    extra_npc_fields: dict[str, Any] | None = None,
) -> Path:
    package = pack_root / "adventures" / dir_name
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "adventure_id": adventure_id,
        "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2",
        "world_policy": "portable",
        "recommended_world_id": WORLD_ID,
        "required_runtime": {"id": RULE_ID, "minimum_version": 1},
        "default_locale": "en",
        "supported_locales": ["en"],
        "reference_policy": "adventure-local",
    }
    if shared_deps is not None:
        manifest["shared_dependencies"] = shared_deps
    _write_json(package / "manifest.json", manifest)
    _write_json(package / "adventure.json", {
        "schema_version": 2,
        "kind": "adventure",
        "id": dir_name,
        "source_ref": f"test:{adventure_id}",
        "automation_level": "guided",
        "format": "diceframe:adventure-graph-v2",
        "name": adventure_id,
        "chapters": [{"id": "ch1", "name": "Chapter One"}],
        "nodes": [
            {
                "id": "opening", "type": "scene", "chapter_id": "ch1",
                "name": f"Opening {adventure_id}", "description": f"{adventure_id} private opening.",
                "npc_refs": ["npc:local_owner"], "transitions": [{"to": "ending"}],
            },
            {
                "id": "ending", "type": "ending", "chapter_id": "ch1",
                "name": "End", "description": "Done.", "transitions": [],
            },
        ],
        "objectives": [{"id": "o1", "name": "Finish", "node_ids": ["opening"]}],
        "milestones": [],
        "start_node_ids": ["opening"],
    })
    _write_json(package / "locales/en/adventure.json", {
        "locale_schema_version": 1,
        "locale": "en",
        "target": {"kind": "adventure", "id": dir_name},
        "fields": {"name": adventure_id},
    })
    npc: dict[str, Any] = {
        "schema_version": 1,
        "kind": "npc",
        "id": "local_owner",
        "source_ref": f"test:{adventure_id}",
        "automation_level": "reference",
        "name": f"Local Owner {adventure_id}",
        "description": local_owner_description,
    }
    if extra_npc_fields:
        npc.update(extra_npc_fields)
    _write_json(package / "content/npcs/local_owner.json", npc)
    return package


def _env(tmp_path: Path) -> dict[str, Any]:
    plugin_dir = tmp_path / "plugins" / "pack-heroes"
    pack_root = plugin_dir / "pack"
    tavern = _write_library(plugin_dir, "tavern_lib")
    unused = _write_library(plugin_dir, "unused_lib")
    _write_library(plugin_dir, "ghost_lib")  # On-disk library plugin.json never declares.

    shared_dep = tavern["dependency"]
    adv_a = _write_adventure(pack_root, "adv_a", "adv-shared-a", shared_deps=[shared_dep])
    adv_b = _write_adventure(pack_root, "adv_b", "adv-private-b", shared_deps=None)

    plugin_manifest = {
        "id": "pack-heroes",
        "type": "content-pack",
        "version": "1.0.0",
        "adventure_packages": ["pack/adventures"],
        "shared_libraries": [tavern["declaration"], unused["declaration"]],
    }
    _write_json(plugin_dir / "plugin.json", plugin_manifest)

    registry = AdventureSourceRegistry()
    runtime = SimpleNamespace(
        manifest=plugin_manifest,
        adventure_packages_root=pack_root / "adventures",
        adventure_package_directories=("adv_a", "adv_b"),
        directory=plugin_dir,
        status="running",
        config={"enabled": True},
    )
    sync_plugin_adventure_sources(registry, [runtime])
    return {
        "plugin_dir": plugin_dir,
        "pack_root": pack_root,
        "plugin_manifest": plugin_manifest,
        "registry": registry,
        "resolver": AdventureResolver(registry),
        "runtime": runtime,
        "tavern": tavern,
        "unused": unused,
        "adv_a": adv_a,
        "adv_b": adv_b,
    }


def _deps(resolver: AdventureResolver) -> adventures.AdventureDependencies:
    return adventures.AdventureDependencies(
        adventure_loader=resolver,
        adventure_resolver=resolver,
        list_instances=lambda: [],
        load_rule_by_id=lambda *_: None,
        ruleset_registry=RulesetRuntimeRegistry(),
        default_runtime_requirement=lambda: {},
    )


def _instance(world_id: str = WORLD_ID) -> GameInstance:
    return GameInstance(
        game_key=("web", "shared", world_id), world_id=world_id,
        rule_id=RULE_ID, language="en", gm_uid="gm-1",
        players={"p1": {}},
    )


def _new_binding(resolver: AdventureResolver, adventure_id: str, world_id: str) -> dict[str, Any]:
    return adventures.resolve_binding_for_runtime(
        _deps(resolver), adventure_id, FAKE_RUNTIME, world_id, "en",
        source_kind="plugin", source_id="pack-heroes", rule_id=RULE_ID,
    )


def _bind_new(resolver: AdventureResolver, adventure_id: str, instance: GameInstance) -> dict[str, Any]:
    binding = _new_binding(resolver, adventure_id, instance.world_id)
    assert instance.bind_adventure(binding) is True
    return binding


def test_pack_declared_shared_library_closure_and_legacy_binding_shape(tmp_path: Path) -> None:
    env = _env(tmp_path)
    resolver: AdventureResolver = env["resolver"]
    source = resolver.source_for("plugin", "pack-heroes")
    assert source is not None and set(source.shared_libraries or {}) == {"tavern_lib", "unused_lib"}

    a = resolver.resolve_with_source("adv-shared-a", "en", source_kind="plugin", source_id="pack-heroes")
    b = resolver.resolve_with_source("adv-private-b", "en", source_kind="plugin", source_id="pack-heroes")
    a_binding = a.binding(WORLD_ID)
    closure_libs = a_binding["content_closure"]["libraries"]
    assert [row["library_id"] for row in closure_libs] == ["tavern_lib"]
    assert "ghost_lib" not in json.dumps(a_binding)
    # Adventure B without shared deps keeps exact legacy binding keys.
    assert set(b.binding(WORLD_ID)) == {
        "adventure_id", "version", "format", "content_digest", "world_id", "source_kind", "source_id",
    }

    # Real bind_adventure accepts closure and GameStateCodec round-trips it verbatim.
    inst = _instance("world-a1")
    bound = _bind_new(resolver, "adv-shared-a", inst)
    encoded = GameStateCodec.encode(inst)
    assert bound["content_closure"] in [encoded["adventure_binding"]["content_closure"]]
    restored = GameStateCodec.decode(
        json.loads(json.dumps(encoded)), instance_type=GameInstance, state_type=GameState,
    )
    assert restored.adventure_binding["content_closure"] == bound["content_closure"]
    # Rebinding to a different closure on an already-bound instance is rejected.
    other_closure = dict(bound, content_closure={"digest": "sha256:other", "libraries": []})
    assert restored.bind_adventure(other_closure) is False
    assert restored.bind_adventure(bound) is True


def test_local_short_ref_never_falls_back_to_shared_and_explicit_shared_resolves(tmp_path: Path) -> None:
    env = _env(tmp_path)
    resolver: AdventureResolver = env["resolver"]
    a = resolver.resolve_with_source("adv-shared-a", "en", source_kind="plugin", source_id="pack-heroes")
    digest = env["tavern"]["digest"]
    local_before = json.dumps(a.bundle.entities, sort_keys=True)

    local_owner = a.resolve_ref("npc:local_owner")
    assert local_owner["name"] == "Local Owner adv-shared-a"
    # Local ref must never fall back to shared library entities.
    with pytest.raises(SharedLibraryError) as exc:
        a.resolve_ref("npc:shared_innkeeper")
    assert exc.value.code == "shared_ref_unresolved"
    # Local entity id that also exists in shared lib resolves locally.
    a_local_owner = dict(a.bundle.entities["npc"]["local_owner"])
    assert a_local_owner["id"] == "local_owner"

    shared_owner = a.resolve_ref({
        "source": "shared_library:tavern_lib", "kind": "npc", "id": "tavern_owner", "digest": digest,
    })
    assert shared_owner["name"] == "Shared Garrick"
    shared_owner["name"] = "MUTATED"
    assert a.resolve_ref({
        "source": "shared_library:tavern_lib", "kind": "npc", "id": "tavern_owner",
    })["name"] == "Shared Garrick"

    for bad_ref, expected_code in (
        ({"source": "shared_library:unused_lib", "kind": "npc", "id": "tavern_owner"}, "shared_library_undeclared"),
        ({"source": "shared_library:tavern_lib", "kind": "npc", "id": "tavern_owner", "digest": "sha256:bad"}, "shared_ref_digest_mismatch"),
        ({"source": "plugin:other-pack", "kind": "npc", "id": "tavern_owner"}, "shared_ref_source_unsupported"),
        ("npc:tavern_owner_other_pack", "shared_ref_unresolved"),
    ):
        with pytest.raises(SharedLibraryError) as err:
            a.resolve_ref(bad_ref)
        assert err.value.code == expected_code, (bad_ref, err.value.code)

    view = a.shared_content_view()
    assert ("adventure_local", "npc") in view
    assert view[("shared_library:tavern_lib", "npc")]["tavern_owner"]["name"] == "Shared Garrick"
    assert json.dumps(a.bundle.entities, sort_keys=True) == local_before


def test_same_id_local_and_shared_keep_separate_identities(tmp_path: Path) -> None:
    # Shared tavern_owner vs a local tavern_owner entity in another adventure:
    # bare npc:tavern_owner always resolves the adventure's own local entity.
    env = _env(tmp_path)
    pkg_c = _write_adventure(env["pack_root"], "adv_c", "adv-local-c")
    _write_json(pkg_c / "content/npcs/tavern_owner.json", {
        "schema_version": 1, "kind": "npc", "id": "tavern_owner",
        "source_ref": "test:adv-local-c", "automation_level": "reference",
        "name": "Local Only Garrick", "description": "Private NPC with same id as shared one.",
    })
    manifest_path = pkg_c / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["shared_dependencies"] = [env["tavern"]["dependency"]]
    _write_json(manifest_path, manifest)
    source = resolver_source(env["registry"], "pack-heroes")
    assert source is not None
    loader = AdventureBundleLoader(env["pack_root"] / "adventures")
    bundle = loader.resolve("adv-local-c", "en")
    from src.adventures.resolver import AdventureResolution
    res = AdventureResolution(bundle, source.kind, source.source_id, source.shared_libraries)
    assert res.resolve_ref("npc:tavern_owner")["name"] == "Local Only Garrick"
    assert res.resolve_ref({"source": "shared_library:tavern_lib", "kind": "npc", "id": "tavern_owner"})["name"] == "Shared Garrick"


def resolver_source(registry: AdventureSourceRegistry, plugin_id: str) -> Any:
    return registry.source_for("plugin", plugin_id)


def test_run_writes_never_touch_shared_template_or_other_runs(tmp_path: Path) -> None:
    env = _env(tmp_path)
    resolver: AdventureResolver = env["resolver"]
    run1 = _instance("world-run-1")
    run2 = _instance("world-run-2")
    _bind_new(resolver, "adv-shared-a", run1)
    _bind_new(resolver, "adv-shared-a", run2)
    adventure_runtime_state.replace_progress(run1, {"active_nodes": ["opening"]})
    adventure_runtime_state.replace_progress(run2, {"active_nodes": ["opening"]})

    apply_world_ops(run1, [{"op": "set_fact", "key": "tavern.burned", "value": True, "visibility": "public"}])
    progress1 = dict(adventure_runtime_state.progress_snapshot(run1))
    progress1["active_nodes"] = []
    adventure_runtime_state.replace_progress(run1, progress1)

    assert adventure_runtime_state.progress_snapshot(run2)["active_nodes"] == ["opening"]
    run2_template = resolver.resolve_with_source("adv-shared-a").resolve_ref({
        "source": "shared_library:tavern_lib", "kind": "map_location", "id": "crossroads_tavern",
    })
    assert run2_template["description"] == "A timber hall with a hearth."
    lib = load_shared_library({"library_id": "tavern_lib", "version": "1.0.0", "digest": env["tavern"]["digest"], "path": str(env["tavern"]["path"])})
    assert lib.entities["map_location"]["crossroads_tavern"]["description"] == "A timber hall with a hearth."


def test_closure_change_digest_version_missing_and_adventure_diff(tmp_path: Path) -> None:
    env = _env(tmp_path)
    resolver: AdventureResolver = env["resolver"]
    deps = _deps(resolver)
    inst = _instance()
    _bind_new(resolver, "adv-shared-a", inst)
    adventure_runtime_state.replace_progress(inst, {"active_nodes": ["opening"]})

    healthy = adventures.game_adventure_projection(deps, inst, viewer_is_gm=True)
    assert healthy["adventure"]["available"] is True

    # 1. Library file edited on disk without declaration update -> digest mismatch.
    tavern_json = env["tavern"]["path"] / "library.json"
    changed_entities = _default_tavern_entities()
    changed_entities["npc"]["tavern_owner"]["description"] = "Edited on disk."
    _write_json(tavern_json, {
        "schema_version": 1, "kind": "shared_library", "library_id": "tavern_lib",
        "version": "1.0.0", "entities": changed_entities,
    })

    broken_proj = adventures.game_adventure_projection(deps, inst, viewer_is_gm=True)
    assert broken_proj["adventure"]["available"] is False
    assert broken_proj["adventure"]["reason"] == "content_closure_changed"
    assert any(item.startswith("digest_changed:") for item in broken_proj["adventure"]["closure_reasons"])
    with pytest.raises(ValueError, match="closure"):
        _new_binding(resolver, "adv-shared-a", WORLD_ID)

    # 2. Upgrade library version + digest consistently in plugin.json and adventure manifest.
    new_digest = canonical_entities_digest(changed_entities)
    _write_json(tavern_json, {
        "schema_version": 1, "kind": "shared_library", "library_id": "tavern_lib",
        "version": "2.0.0", "entities": changed_entities,
    })
    upgraded_decl = {"library_id": "tavern_lib", "version": "2.0.0", "path": "libraries/tavern_lib", "digest": new_digest}
    new_plugin_manifest = dict(env["plugin_manifest"])
    new_plugin_manifest["shared_libraries"] = [upgraded_decl, env["unused"]["declaration"]]
    _write_json(env["plugin_dir"] / "plugin.json", new_plugin_manifest)
    env["runtime"].manifest = new_plugin_manifest
    sync_plugin_adventure_sources(env["registry"], [env["runtime"]])
    adv_a_manifest_path = env["adv_a"] / "manifest.json"
    adv_a_manifest = json.loads(adv_a_manifest_path.read_text(encoding="utf-8"))
    adv_a_manifest["shared_dependencies"] = [{"library_id": "tavern_lib", "version": "2.0.0", "digest": new_digest}]
    _write_json(adv_a_manifest_path, adv_a_manifest)

    res_upgraded = resolver.resolve_with_source("adv-shared-a", "en", source_kind="plugin", source_id="pack-heroes")
    expected_new = res_upgraded.binding(inst.world_id)
    assert not binding_matches(inst.adventure_binding, expected_new)
    reasons = compare_closure(inst.adventure_binding, expected_new.get("content_closure"), available_libraries=res_upgraded.available_shared_specs())
    assert "version_changed:tavern_lib" in reasons and "digest_changed:tavern_lib" in reasons
    upgraded_proj = adventures.game_adventure_projection(deps, inst, viewer_is_gm=True)
    assert upgraded_proj["adventure"]["available"] is False
    assert "version_changed:tavern_lib" in upgraded_proj["adventure"]["closure_reasons"]
    fresh = _instance("world-fresh")
    new_binding = _bind_new(resolver, "adv-shared-a", fresh)
    assert new_binding["content_closure"]["digest"] != inst.adventure_binding["content_closure"]["digest"]

    # 3. Uninstall library directory: A fails closed with missing_library; B (no dependency) unaffected.
    (env["tavern"]["path"] / "library.json").unlink()
    env["tavern"]["path"].rmdir()
    missing_proj = adventures.game_adventure_projection(deps, fresh, viewer_is_gm=True)
    assert missing_proj["adventure"]["available"] is False
    assert "missing_library:tavern_lib" in missing_proj["adventure"]["closure_reasons"]
    b_inst = _instance("world-b-only")
    _bind_new(resolver, "adv-private-b", b_inst)
    assert adventures.game_adventure_projection(deps, b_inst, viewer_is_gm=True)["adventure"]["available"] is True

    # 4. Corrupt unused_lib on disk: B still unaffected; new A closure issues never leak into B.
    (env["unused"]["path"] / "library.json").write_text("{}", encoding="utf-8")
    b_res = resolver.resolve_with_source("adv-private-b", "en", source_kind="plugin", source_id="pack-heroes")
    assert b_res.closure_issues() == []

    # 5. Adventure itself edited (private npc text) -> adventure_changed in closure diff.
    b_binding_before = b_res.binding(WORLD_ID)
    _write_json(env["adv_b"] / "content/npcs/local_owner.json", {
        "schema_version": 1, "kind": "npc", "id": "local_owner",
        "source_ref": "test:adv-private-b", "automation_level": "reference",
        "name": "Local Owner B", "description": "Changed private description.",
    })
    b_after = resolver.resolve_with_source("adv-private-b", "en", source_kind="plugin", source_id="pack-heroes")
    assert not binding_matches(b_binding_before, b_after.binding(WORLD_ID))


def test_binding_matches_compares_closure_independent_of_bundle_digest(tmp_path: Path) -> None:
    env = _env(tmp_path)
    resolver: AdventureResolver = env["resolver"]
    inst = _instance("world-only-lib-change")
    saved = _bind_new(resolver, "adv-shared-a", inst)

    # Change library content AND plugin declaration digest together, leaving
    # adventure manifest untouched -> bundle.content_digest stays identical.
    new_entities = _default_tavern_entities()
    new_entities["map_location"]["crossroads_tavern"]["description"] = "New tapestry on the wall."
    new_digest = canonical_entities_digest(new_entities)
    _write_json(env["tavern"]["path"] / "library.json", {
        "schema_version": 1, "kind": "shared_library", "library_id": "tavern_lib",
        "version": "1.0.0", "entities": new_entities,
    })
    pm = dict(env["plugin_manifest"])
    new_decl = dict(env["tavern"]["declaration"], digest=new_digest)
    pm["shared_libraries"] = [new_decl, env["unused"]["declaration"]]
    _write_json(env["plugin_dir"] / "plugin.json", pm)
    env["runtime"].manifest = pm
    sync_plugin_adventure_sources(env["registry"], [env["runtime"]])

    res = resolver.resolve_with_source("adv-shared-a", "en", source_kind="plugin", source_id="pack-heroes")
    expected = res.binding(inst.world_id)
    assert expected["content_digest"] == saved["content_digest"]
    assert expected["content_closure"]["digest"] != saved["content_closure"]["digest"]
    assert not binding_matches(saved, expected)


def test_undeclared_entity_shared_ref_fails_closed_and_corrupt_manifest_rejected(tmp_path: Path) -> None:
    env = _env(tmp_path)
    resolver: AdventureResolver = env["resolver"]
    digest = env["tavern"]["digest"]
    _write_adventure(
        env["pack_root"], "adv_c", "adv-undeclared-c",
        shared_deps=None,
        extra_npc_fields={
            "template_ref": {
                "source": "shared_library:tavern_lib", "kind": "npc", "id": "tavern_owner", "digest": digest,
            },
        },
    )
    env["runtime"].adventure_package_directories = ("adv_a", "adv_b", "adv_c")
    sync_plugin_adventure_sources(env["registry"], [env["runtime"]])
    c_res = resolver.resolve_with_source("adv-undeclared-c", "en", source_kind="plugin", source_id="pack-heroes")
    assert "dependency_missing:tavern_lib" in c_res.closure_issues()
    with pytest.raises(ValueError, match="closure"):
        _new_binding(resolver, "adv-undeclared-c", WORLD_ID)

    bad_manifest_path = env["adv_b"] / "manifest.json"
    bad_manifest = json.loads(bad_manifest_path.read_text(encoding="utf-8"))
    bad_manifest["shared_dependencies"] = [
        {"library_id": "tavern_lib", "version": "1.0.0", "digest": digest},
        {"library_id": "tavern_lib", "version": "1.0.0", "digest": digest},
    ]
    _write_json(bad_manifest_path, bad_manifest)
    with pytest.raises(AdventureBundleError):
        AdventureBundleLoader(env["pack_root"] / "adventures").resolve("adv-private-b", "en")


def test_unsafe_shared_paths_blocked(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "plugin"
    _write_library(plugin_dir, "tavern_lib")
    for unsafe in ("../outside", "libraries/../escape", "/abs/path", "./dot"):
        with pytest.raises(SharedLibraryError) as exc:
            parse_declared_libraries(
                {"shared_libraries": [{"library_id": "x", "version": "1", "digest": "sha256:x", "path": unsafe}]},
                plugin_dir=plugin_dir,
            )
        assert exc.value.code == "shared_library_path_unsafe"

    assert parse_declared_libraries({"shared_libraries": []}, plugin_dir=plugin_dir) == {}
    assert parse_declared_libraries({}, plugin_dir=plugin_dir) == {}


def test_disabled_plugin_source_removed_and_legacy_adventure_matches(tmp_path: Path) -> None:
    env = _env(tmp_path)
    registry: AdventureSourceRegistry = env["registry"]
    env["runtime"].status = "disabled"
    sync_plugin_adventure_sources(registry, [env["runtime"]])
    assert registry.source_for("plugin", "pack-heroes") is None

    standalone = AdventureResolver.single_directory(env["pack_root"] / "adventures", source_kind="user")
    legacy_b = standalone.resolve_with_source("adv-private-b", "en")
    legacy_binding = legacy_b.binding(WORLD_ID)
    legacy_5 = {
        "adventure_id": legacy_binding["adventure_id"], "version": legacy_binding["version"],
        "format": legacy_binding["format"], "content_digest": legacy_binding["content_digest"],
        "world_id": legacy_binding["world_id"],
    }
    assert binding_matches(legacy_5, legacy_b.binding(WORLD_ID)) is True
    assert binding_matches(legacy_5, legacy_binding) is True
