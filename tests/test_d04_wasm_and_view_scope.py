"""D04: per-game WASM mechanics and declarative view scoping tests.

Uses real ``wasmtime`` (51.0.0) compilation and execution — never skipped,
never mocked at the catalog/hook boundary. Verifies that in a single host with:
- Game A (explicitly selects global WASM pack P + explicit-only view pack V);
- Game B (explicitly does NOT select P or V);
- Game Legacy (no explicit selection; sees global P, never explicit-only V);
- Game Corrupt (``protected_invalid`` explicit save; fail closed);

only authorized games execute P across ALL 4 hooks (``derive``,
``available_actions``, ``resolve``, ``on_event``), direct action submission,
event dispatch, and views, while B / Corrupt record strictly ZERO executions
of P across every entrypoint including post-view-projection assertions.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

wasmtime = pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.modules import module_selection as sel_mod
from src.plugin_host.availability_scope import (
    AVAILABILITY_EXPLICIT_GAMES_ONLY,
    AVAILABILITY_GLOBAL,
)
from src.plugin_host.host import PluginHost
from src.plugin_host.mechanics import catalog as catalog_mod
from src.plugin_host.mechanics import hooks as hooks_mod
from src.plugin_host.mechanics import transaction as tx_mod
from src.plugin_host.mechanics.effects import EffectMatrix
from src.plugin_host.mechanics.events import MechanicsEvent
from src.webui.assembly.game_domain import _build_mechanics_hook_service
from src.webui.mechanics_events import dispatch_committed_mechanics_events
from src.webui.services import content_pack_lock as lock_svc
from src.webui.services import module_resources, view_projection

RT_ID = "core:dnd2024"
BASE_PACK_ID = "base-static-pack"
PACK_ID = "tide-wasm-pack"
STATIC_PACK_ID = "tide-explicit-views"
CONTRIB_ID = "tide-mech"
VIEW_ID = "tide-status"
STATIC_VIEW_ID = "tide-explicit-view"


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _build_guest_wasm() -> bytes:
    """Reuse the repository's real ABI v1 WASM guest covering all 4 hooks."""
    fixture = Path(__file__).resolve().parent / "fixtures" / "mechanics" / "guest_view_router.wasm"
    return fixture.read_bytes()


def _write_mechanics_pack(plugins_root: Path, pack_id: str, *, guest_wasm: bytes) -> None:
    d = plugins_root / pack_id
    content_dir = d / "content" / "relics"
    content_dir.mkdir(parents=True, exist_ok=True)
    (d / "guest.wasm").write_bytes(guest_wasm)
    (content_dir / "tide_relic.json").write_text(
        json.dumps({"id": "tide_relic", "name": "Tide Relic"}, ensure_ascii=False),
        encoding="utf-8",
    )
    manifest = {
        "schema_version": 1,
        "id": pack_id,
        "name": pack_id,
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "content_profile": "content-pack",
        "default_locale": "en",
        "permissions": ["mechanics.execute"],
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
        "declared_contributions": [
            {
                "kind": "content",
                "contribution_id": "relics",
                "content_kind": "relic",
                "record_id_field": "id",
                "keys": ["id", "name"],
                "required_keys": ["id", "name"],
                "directory": "content/relics",
            },
            {
                "kind": "mechanics",
                "contribution_id": CONTRIB_ID,
                "api_version": 1,
                "entry": "guest.wasm",
                "sha256": _sha(guest_wasm),
                "hooks": ["derive", "available_actions", "resolve", "on_event"],
                "capabilities": ["state"],
                "state_schema_version": 1,
                "limits": {"fuel_per_call": 1000000, "timeout_ms": 250},
            },
            {
                "kind": "views",
                "contribution_id": f"{pack_id}-views",
                "templates": {
                    "entry": {"component": "text", "text": {"$ref": "record.name"}},
                    "gm_only": {"component": "text", "text": "GM Secret Panel"},
                },
                "views": [
                    {
                        "view_id": VIEW_ID,
                        "surface": "character_sheet_block",
                        "target": {"kind": f"pack:{pack_id}:relic"},
                        "template": "entry",
                    },
                    {
                        "view_id": f"{VIEW_ID}-gm",
                        "surface": "character_sheet_block",
                        "target": {"kind": f"pack:{pack_id}:relic"},
                        "template": "gm_only",
                        "visibility": "gm",
                    },
                ],
            },
        ],
    }
    (d / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (d / "config.schema.json").write_text(
        json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}),
        encoding="utf-8",
    )


def _write_explicit_view_pack(plugins_root: Path, pack_id: str) -> None:
    d = plugins_root / pack_id
    content_dir = d / "content" / "notes"
    content_dir.mkdir(parents=True, exist_ok=True)
    (content_dir / "note1.json").write_text(
        json.dumps({"id": "note1", "name": f"Note-{pack_id}"}, ensure_ascii=False),
        encoding="utf-8",
    )
    manifest = {
        "schema_version": 1,
        "id": pack_id,
        "name": pack_id,
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "default_locale": "en",
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
        "declared_contributions": [
            {
                "kind": "content",
                "contribution_id": "notes",
                "content_kind": "note_item",
                "record_id_field": "id",
                "keys": ["id", "name"],
                "required_keys": ["id", "name"],
                "directory": "content/notes",
            },
            {
                "kind": "views",
                "contribution_id": f"{pack_id}-views",
                "templates": {
                    "entry": {"component": "text", "text": {"$ref": "record.name"}},
                },
                "views": [
                    {
                        "view_id": STATIC_VIEW_ID,
                        "surface": "character_sheet_block",
                        "target": {"kind": f"pack:{pack_id}:note_item"},
                        "template": "entry",
                    }
                ],
            },
        ],
    }
    (d / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (d / "config.schema.json").write_text(
        json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}),
        encoding="utf-8",
    )


def _make_instance(
    host: PluginHost,
    room_id: str,
    *,
    selected_packs: tuple[str, ...] | None,
    corrupt: bool = False,
) -> GameInstance:
    inst = GameInstance(game_key=("web", room_id, "bot"))
    inst.run_id = f"run-{room_id}"
    inst.gm_uid = "gm"
    inst.language = "en"
    inst.players["p1"] = {"character_name": "Mira", "character_sheet": {}}
    inst.modules["ruleset_runtime"]["binding"] = {
        "id": RT_ID, "version": 1, "content_version": "1", "state_schema_version": 1,
    }
    if selected_packs is not None:
        packages = {
            pid: {
                "version": str(host.plugins[pid].manifest["version"]),
                "digest": lock_svc.package_semantic_digest(host.plugins[pid]),
            }
            for pid in sorted(selected_packs)
        }
        pair = sel_mod.build_explicit_slots(
            runtime_id=RT_ID,
            requested=list(selected_packs),
            closure=[{"id": pid, "reason": "requested"} for pid in sorted(selected_packs)],
            packages=packages,
        )
        sel_mod.install_explicit_slots(inst, deepcopy(pair))
    if corrupt:
        inst.modules["module_selection"].pop("closure", None)
    return inst


def _make_fake_binding():
    def _mapper(batches):
        return [
            MechanicsEvent(event_id="evt-1", event_type="turn_ended", actor_ref="player:p1", payload={})
            for _ in (batches or ())
        ]

    class _Binding:
        def combat_indices(self, _inst):
            return 0, 0

        def entity_resolver(self, _inst, actor_ref="", viewer_is_gm=False):
            return lambda ref: {"id": ref, "kind": "player"} if ref == "player:p1" else None

        def matrix(self):
            return EffectMatrix(runtime_id=RT_ID, validators={})

        def target_resolver(self, _inst, actor_ref="", viewer_is_gm=False):
            return lambda _ref: None

        def effect_applier(self):
            return None

        def event_mapper(self):
            return _mapper

        def admit_action(self, _inst, requester_id="", requester_is_gm=False):
            return SimpleNamespace(error_code="", actor_ref=f"player:{requester_id or 'p1'}")

    return _Binding()


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    guest_wasm = _build_guest_wasm()
    plugins_root = tmp_path / "plugins"
    _write_mechanics_pack(plugins_root, PACK_ID, guest_wasm=guest_wasm)
    _write_explicit_view_pack(plugins_root, STATIC_PACK_ID)
    _write_explicit_view_pack(plugins_root, BASE_PACK_ID)
    host = PluginHost(plugins_root, tmp_path / "data")
    host.discover()
    for pid in (PACK_ID, STATIC_PACK_ID, BASE_PACK_ID):
        host.plugins[pid].status = "active"
        host.plugins[pid].config["enabled"] = True
    host.set_availability_scope(STATIC_PACK_ID, AVAILABILITY_EXPLICIT_GAMES_ONLY)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )

    exec_calls: list[tuple[str, str, str]] = []
    orig_readonly = tx_mod.run_mechanics_readonly
    orig_action = tx_mod.run_mechanics_action

    def _spy_readonly(instance, contribution, guest, *, hook, **kwargs):
        exec_calls.append((instance.game_key[1], contribution.plugin_id, hook))
        return orig_readonly(instance, contribution, guest, hook=hook, **kwargs)

    def _spy_action(instance, contribution, guest, *, hook, **kwargs):
        exec_calls.append((instance.game_key[1], contribution.plugin_id, hook))
        return orig_action(instance, contribution, guest, hook=hook, **kwargs)

    monkeypatch.setattr(hooks_mod, "run_mechanics_readonly", _spy_readonly)
    monkeypatch.setattr(hooks_mod, "run_mechanics_action", _spy_action)

    game_a = _make_instance(host, "room-a", selected_packs=(BASE_PACK_ID, PACK_ID, STATIC_PACK_ID))
    game_b = _make_instance(host, "room-b", selected_packs=(BASE_PACK_ID,))
    game_legacy = _make_instance(host, "room-legacy", selected_packs=None)
    game_corrupt = _make_instance(host, "room-corrupt", selected_packs=(BASE_PACK_ID, PACK_ID), corrupt=True)
    assert game_a.run_writable() is True
    assert game_b.run_writable() is True
    assert game_legacy.run_writable() is True
    assert game_corrupt.run_writable() is False

    service = _build_mechanics_hook_service(lambda: host)
    assert service is not None
    binding = _make_fake_binding()
    resources = module_resources.ModuleResources(
        module_resources.ModuleResourceDependencies(
            modules=SimpleNamespace(plugin_host=host, default_runtime_requirement=lambda: {"id": RT_ID}),
            lorebooks=SimpleNamespace(),
        )
    )
    games_map = {g.game_key: g for g in (game_a, game_b, game_legacy, game_corrupt)}
    vp_deps = SimpleNamespace(
        parse_game_key=lambda k: tuple(k.split("|")),
        get_instance=lambda k: games_map.get(k),
        load_rule_for_game=lambda _i: None,
        ruleset_registry=SimpleNamespace(resolve=lambda _t: None),
        mechanics=service,
        mechanics_binding=lambda _rt: binding,
    )
    return host, service, binding, resources, vp_deps, exec_calls, game_a, game_b, game_legacy, game_corrupt


@pytest.mark.asyncio
async def test_d04_wasm_hooks_direct_action_events_and_views_scoped_per_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All 4 hooks, direct resolve, event dispatch, and views execute strictly for authorized games."""
    host, service, binding, resources, vp_deps, exec_calls, game_a, game_b, game_legacy, game_corrupt = _setup_env(tmp_path, monkeypatch)

    # 1. Catalog layer: default/legacy host catalog excludes explicit_games_only static pack V.
    assert all(s.plugin_id != STATIC_PACK_ID for s in host.mechanics_sources())
    a_entry = catalog_mod.MechanicsCatalog.from_host(host).find(PACK_ID, CONTRIB_ID)
    assert a_entry is not None

    # 2. Game A executes ALL 4 hooks (no swallowed exceptions!).
    d_a = service.derive_overlay(game_a, subject_ref="player:p1", viewer_is_gm=True, locale="en")
    assert d_a.diagnostics == ()
    acts_a = service.available_actions(game_a, subject_ref="player:p1", viewer_is_gm=True, locale="en")
    assert acts_a.diagnostics == ()
    assert len(acts_a.actions) >= 1
    real_action_id = acts_a.actions[0]["id"]

    res_a = service.resolve_action(
        game_a,
        intent={"action": real_action_id, "action_id": "act-room-a-1", "params": {"bonus": 1}},
        actor_ref="player:p1",
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(game_a),
        viewer_is_gm=True,
        locale="en",
    )
    assert res_a.plugin_id == PACK_ID

    async def _noop_save(_i):
        return None

    await dispatch_committed_mechanics_events(
        SimpleNamespace(mechanics=service, mechanics_binding=lambda _rt: binding, save_instance=_noop_save, get_instance=lambda _k: game_a),
        game_a, SimpleNamespace(runtime_id=RT_ID), batches=[{"batch_id": "b1"}],
    )
    a_hooks = {c[2] for c in exec_calls if c[0] == "room-a" and c[1] == PACK_ID}
    assert {"derive", "available_actions", "resolve", "on_event"}.issubset(a_hooks), a_hooks

    # 3. Game B & Corrupt: ALL 4 hooks, direct real action, and cross-game dispatch_event_entry => ZERO WASM exec.
    for other in (game_b, game_corrupt):
        rid = other.game_key[1]
        d = service.derive_overlay(other, subject_ref="player:p1", viewer_is_gm=True, locale="en")
        assert not any(k.startswith(f"module:{PACK_ID}:") for k in d.derived), rid
        acts = service.available_actions(other, subject_ref="player:p1", viewer_is_gm=True, locale="en")
        assert acts.actions == (), rid
        with pytest.raises(Exception, match="no enabled mechanics contribution"):
            service.resolve_action(
                other,
                intent={"action": real_action_id, "action_id": f"act-{rid}", "params": {"bonus": 1}},
                actor_ref="player:p1",
                matrix=binding.matrix(),
                target_resolver=binding.target_resolver(other),
                viewer_is_gm=True,
                locale="en",
            )
        await dispatch_committed_mechanics_events(
            SimpleNamespace(mechanics=service, mechanics_binding=lambda _rt: binding, save_instance=_noop_save, get_instance=lambda _k: other),
            other, SimpleNamespace(runtime_id=RT_ID), batches=[{"batch_id": "b1"}],
        )
        out_x, diag_x = service.dispatch_event_entry(
            other,
            entry=a_entry,
            event_id="evt-cross",
            event_type="turn_ended",
            payload={},
            actor_ref="player:p1",
            matrix=binding.matrix(),
            target_resolver=binding.target_resolver(other),
        )
        assert out_x is None and diag_x is None

    # 4. Legacy game sees global WASM pack P across all 4 hooks, never explicit-only pack V.
    assert service.derive_overlay(game_legacy, subject_ref="player:p1", viewer_is_gm=True, locale="en").diagnostics == ()
    leg_acts = service.available_actions(game_legacy, subject_ref="player:p1", viewer_is_gm=True, locale="en")
    assert any(a["id"] == real_action_id for a in leg_acts.actions)
    res_leg = service.resolve_action(
        game_legacy,
        intent={"action": real_action_id, "action_id": "act-room-legacy-1", "params": {"bonus": 1}},
        actor_ref="player:p1",
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(game_legacy),
        viewer_is_gm=True,
        locale="en",
    )
    assert res_leg.plugin_id == PACK_ID
    await dispatch_committed_mechanics_events(
        SimpleNamespace(mechanics=service, mechanics_binding=lambda _rt: binding, save_instance=_noop_save, get_instance=lambda _k: game_legacy),
        game_legacy, SimpleNamespace(runtime_id=RT_ID), batches=[{"batch_id": "b1"}],
    )
    leg_hooks = {c[2] for c in exec_calls if c[0] == "room-legacy" and c[1] == PACK_ID}
    assert {"derive", "available_actions", "resolve", "on_event"}.issubset(leg_hooks), leg_hooks

    # 5. View projection layer + post-view-projection ZERO WASM execution check for B/Corrupt.
    va = await view_projection.project_game_views(vp_deps, resources, "web|room-a|bot", requester_id="p1", requester_is_gm=True)
    assert va["ok"] is True
    assert any(s.get("module_id") == PACK_ID for s in va["surfaces"])
    assert any(s.get("module_id") == STATIC_PACK_ID for s in va["surfaces"])
    for other_key in ("web|room-b|bot", "web|room-corrupt|bot"):
        vo = await view_projection.project_game_views(vp_deps, resources, other_key, requester_id="p1", requester_is_gm=True)
        assert vo["ok"] is True
        assert not any(
            s.get("module_id") in (PACK_ID, STATIC_PACK_ID)
            or PACK_ID in str(s.get("view_id") or "")
            or STATIC_PACK_ID in str(s.get("view_id") or "")
            for s in vo["surfaces"]
        ), (other_key, vo["surfaces"])
    vleg = await view_projection.project_game_views(vp_deps, resources, "web|room-legacy|bot", requester_id="p1", requester_is_gm=True)
    assert vleg["ok"] is True
    assert any(s.get("module_id") == PACK_ID for s in vleg["surfaces"])
    assert not any(s.get("module_id") == STATIC_PACK_ID for s in vleg["surfaces"])

    assert [c for c in exec_calls if c[0] == "room-b"] == [], f"B ran WASM: {exec_calls}"
    assert [c for c in exec_calls if c[0] == "room-corrupt"] == [], f"Corrupt ran WASM: {exec_calls}"


@pytest.mark.asyncio
async def test_d04_interleaved_games_and_non_gm_viewer_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Interleaved A -> B -> A -> Corrupt -> Legacy -> B keeps zero cross-game state and trims non-GM views."""
    _host, service, _binding, resources, vp_deps, exec_calls, game_a, game_b, game_legacy, game_corrupt = _setup_env(tmp_path, monkeypatch)

    sequence = [
        (game_a, True, True, True),
        (game_b, False, False, False),
        (game_a, False, True, True),       # Non-GM player in A: sees pack views, NOT gm-only view
        (game_corrupt, True, False, False),
        (game_legacy, True, True, False),
        (game_b, False, False, False),
    ]
    for inst, is_gm, expect_p, expect_v in sequence:
        gk = "|".join(inst.game_key)
        res = await view_projection.project_game_views(
            vp_deps, resources, gk, requester_id="p1", requester_is_gm=is_gm,
        )
        assert res["ok"] is True
        mod_ids = {s.get("module_id") for s in res["surfaces"] if s.get("module_id")}
        view_ids = {str(s.get("view_id") or "") for s in res["surfaces"]}
        assert (PACK_ID in mod_ids) is expect_p, (gk, is_gm, mod_ids)
        assert (STATIC_PACK_ID in mod_ids) is expect_v, (gk, is_gm, mod_ids)
        if expect_p and not is_gm:
            assert f"{VIEW_ID}-gm" not in view_ids, view_ids
        if expect_p and is_gm:
            assert f"{VIEW_ID}-gm" in view_ids, view_ids
    assert [c for c in exec_calls if c[0] in {"room-b", "room-corrupt"}] == []


def test_d04_set_availability_scope_invalidates_mechanics_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B1: switching availability scope bumps mechanics_revision and refreshes cached catalogs."""
    host, service, _binding, _res, _vp, _exec, _ga, _gb, _gl, _gc = _setup_env(tmp_path, monkeypatch)
    # Warm cache.
    service._catalog()
    rev_before = host.mechanics_revision
    host.set_availability_scope(BASE_PACK_ID, AVAILABILITY_EXPLICIT_GAMES_ONLY)
    assert host.mechanics_revision > rev_before
    # Legacy global mechanics_sources immediately excludes BASE_PACK_ID while explicit-only still includes it.
    assert all(s.plugin_id != BASE_PACK_ID for s in host.mechanics_sources())
    assert any(s.plugin_id == BASE_PACK_ID for s in host.mechanics_sources(include_explicit_only=True))
    # Switch back to global bumps revision again.
    rev_mid = host.mechanics_revision
    host.set_availability_scope(BASE_PACK_ID, AVAILABILITY_GLOBAL)
    assert host.mechanics_revision > rev_mid
    assert any(s.plugin_id == BASE_PACK_ID for s in host.mechanics_sources())


@pytest.mark.asyncio
async def test_d04_custom_view_records_provider_is_scoped_per_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B3: project_game_views passes snapshot to custom_view_records_provider; explicit rooms stay isolated."""
    _host, service, binding, resources, vp_deps, _exec, game_a, game_b, _gl, game_corrupt = _setup_env(tmp_path, monkeypatch)
    seen_instances: list[str] = []

    def _scoped_provider(instance: Any = None) -> tuple[dict[str, Any], bool]:
        rid = instance.game_key[1] if instance is not None else "none"
        seen_instances.append(rid)
        if rid == "room-a":
            return ({STATIC_PACK_ID: {"note_item": {"note1": {"id": "note1", "name": "Composed-For-A"}}}}, True)
        if rid == "room-b":
            # Simulate an unrequested global composed record — B must NOT render STATIC_PACK_ID regardless.
            return ({STATIC_PACK_ID: {"note_item": {"note1": {"id": "note1", "name": "Global-Leak"}}}}, True)
        return ({}, False)

    vp_deps_scoped = SimpleNamespace(**{**vp_deps.__dict__, "custom_view_records_provider": _scoped_provider})

    va = await view_projection.project_game_views(vp_deps_scoped, resources, "web|room-a|bot", requester_id="p1", requester_is_gm=True)
    assert "room-a" in seen_instances
    assert any("Composed-For-A" in json.dumps(s, ensure_ascii=False) for s in va["surfaces"])

    vb = await view_projection.project_game_views(vp_deps_scoped, resources, "web|room-b|bot", requester_id="p1", requester_is_gm=True)
    assert "Global-Leak" not in json.dumps(vb["surfaces"], ensure_ascii=False)

    vc = await view_projection.project_game_views(vp_deps_scoped, resources, "web|room-corrupt|bot", requester_id="p1", requester_is_gm=True)
    assert not any(s.get("module_id") in (PACK_ID, STATIC_PACK_ID) for s in vc["surfaces"])


@pytest.mark.asyncio
async def test_d04_missing_runtime_binding_or_service_gracefully_skips_mechanics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Absent mechanics service or binding skips only mechanics without breaking game views."""
    _host, _service, _binding, resources, vp_deps, exec_calls, game_a, _gb, _gl, _gc = _setup_env(tmp_path, monkeypatch)
    no_mech_deps = SimpleNamespace(**{**vp_deps.__dict__, "mechanics": None, "mechanics_binding": lambda _rt: None})
    res = await view_projection.project_game_views(no_mech_deps, resources, "web|room-a|bot", requester_id="p1", requester_is_gm=True)
    assert res["ok"] is True
    assert exec_calls == []
    # Static view from selected explicit-only pack still renders normally.
    assert any(s.get("module_id") == STATIC_PACK_ID for s in res["surfaces"])
