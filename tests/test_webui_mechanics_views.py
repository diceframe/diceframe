"""Game view projection with mechanics hook views (L4c)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.plugin_host.mechanics import (
    EffectMatrix,
    MechanicsActionAdmission,
    MechanicsCatalog,
    MechanicsCatalogEntry,
    MechanicsHookService,
)
from src.webui.services.view_projection import project_game_views

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
PLUGIN = "view-demo"
CONTRIB = "demo-mechanics"
PACK_NS = f"module:{PLUGIN}:{CONTRIB}"


def _entry(name: str = "guest_view_router") -> MechanicsCatalogEntry:
    guest = (FIXTURES / f"{name}.wasm").read_bytes()
    return MechanicsCatalogEntry(
        plugin_id=PLUGIN,
        contribution_id=CONTRIB,
        version="1.0.0",
        digest="sha256:" + hashlib.sha256(guest).hexdigest(),
        hooks=("derive", "available_actions", "resolve", "on_event"),
        capabilities=("state",),
        state_schema_version=1,
        limits={},
        directory=FIXTURES,
        entry_path=FIXTURES / f"{name}.wasm",
        guest=guest,
    )


def _service(*entries: MechanicsCatalogEntry) -> MechanicsHookService:
    return MechanicsHookService(MechanicsCatalog(entries=tuple(entries)))


class _Binding:
    runtime_id = "core:test"

    def __init__(self, *, admitted: bool = True) -> None:
        self.admitted = admitted

    def matrix(self) -> EffectMatrix:
        return EffectMatrix(runtime_id="core:test", validators={})

    def effect_applier(self):
        return lambda staged, effect: None

    def target_resolver(self, instance, *, actor_ref="", viewer_is_gm=False):
        return lambda ref: False

    def admit_action(self, instance, *, requester_id, requester_is_gm):
        if not self.admitted:
            return MechanicsActionAdmission(error_code="mechanics_actor_unavailable", error_detail="not your turn")
        return MechanicsActionAdmission(actor_ref=f"player:{requester_id}")

    def combat_indices(self, instance):
        return 1, 0


class _Runtime:
    def __init__(self, runtime_id: str = "core:test") -> None:
        self.runtime_id = runtime_id

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        return [{"type": "attack"}, {"type": "inspect"}]


def _dependencies(
    service: Any,
    *,
    instance: GameInstance,
    binding: _Binding | None = None,
    allowed_intents: list[str] | None = None,
) -> SimpleNamespace:
    runtime = _Runtime()
    if allowed_intents is not None:
        runtime.available_intents = lambda instance, actor_id: [{"type": name} for name in allowed_intents]  # type: ignore[method-assign]
    return SimpleNamespace(
        get_instance=lambda key: instance,
        parse_game_key=lambda key: ("web", "target", "account"),
        load_rule_for_game=lambda inst: SimpleNamespace(template="t"),
        ruleset_registry=SimpleNamespace(resolve=lambda template: runtime),
        mechanics=service,
        mechanics_binding=lambda runtime_id: binding or _Binding(),
    )


def _instance(*, gm_uid: str = "gm-1") -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_views", gm_uid=gm_uid)
    instance.state = GameState.ACTIVE_ACTION
    instance.players["hero-1"] = {"name": "Hero", "hp": 10}
    instance.players["gm-1"] = {"name": "GM", "hp": 10}
    instance.modules["ruleset_runtime"] = {"binding": {"id": "core:test"}, "state": {}}
    return instance


class _PackRuntime:
    def __init__(self, manifest: dict[str, Any], directory: Path) -> None:
        self.manifest = manifest
        self.directory = directory
        self.status = "active"
        self.config = {"enabled": True}


class _Resources:
    def __init__(self, runtime: _PackRuntime, custom_records: dict[str, Any] | None = None) -> None:
        self._runtime = runtime
        self._custom = custom_records or {}
        host = SimpleNamespace(plugins={runtime.manifest.get("id", ""): runtime})
        self.deps = SimpleNamespace(modules=SimpleNamespace(plugin_host=host))

    def active_content_packs(self) -> list[tuple[str, _PackRuntime]]:
        return [(str(self._runtime.manifest.get("id", "")), self._runtime)]

    def runtime(self, module_id: str) -> _PackRuntime:
        if module_id != self._runtime.manifest.get("id"):
            raise ValueError("installed content module not found")
        return self._runtime

    def content_kinds(self, module_id: str) -> SimpleNamespace:
        return SimpleNamespace(records=self._custom)

    def catalog(self, module_id: str) -> Any:
        raise ValueError("no builtin catalog")


def _write_pack(tmp_path: Path) -> Path:
    pack = tmp_path / PLUGIN
    (pack / "locales" / "views").mkdir(parents=True, exist_ok=True)
    (pack / "locales" / "views" / "en.json").write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "en",
        "strings": {
            "view.demo.title": "Relic",
            "view.demo.activate": "Activate",
        },
    }), encoding="utf-8")
    (pack / "locales" / "views" / "zh-CN.json").write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "strings": {
            "view.demo.title": "遗物",
            "view.demo.activate": "激活",
        },
    }), encoding="utf-8")
    return pack


def _pack_resources(pack: Path, *, with_static_views: bool = False) -> _Resources:
    entries: list[dict[str, Any]] = [{
        "kind": "mechanics",
        "contribution_id": CONTRIB,
        "entry": "mechanics/guest_view_router.wasm",
        "sha256": "sha256:" + hashlib.sha256((FIXTURES / "guest_view_router.wasm").read_bytes()).hexdigest(),
        "api_version": 1,
        "hooks": ["derive", "available_actions", "resolve", "on_event"],
        "capabilities": ["state"],
        "state_schema_version": 1,
    }]
    records: dict[str, Any] = {}
    if with_static_views:
        entries.extend([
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
                "kind": "views",
                "contribution_id": "ui",
                "templates": {
                    "entry": {
                        "component": "card",
                        "title": {"$ref": "record.name"},
                        "children": [
                            {
                                "component": "button",
                                "label": "Inspect",
                                "action": {"type": "intent", "name": "inspect", "arguments": {}},
                            },
                        ],
                    },
                },
                "views": [{
                    "view_id": "demo.relic_entry",
                    "surface": "compendium_entry",
                    "target": {"kind": f"pack:{PLUGIN}:relic"},
                    "template": "entry",
                }],
            },
        ])
        (pack / "content" / "relics").mkdir(parents=True, exist_ok=True)
        records = {"relic": {"sun": {"id": "sun", "name": "Sun Relic"}}}
    manifest = {
        "schema_version": 1,
        "id": PLUGIN,
        "plugin_type": "content-pack",
        "default_locale": "en",
        "declared_contributions": entries,
    }
    return _Resources(_PackRuntime(manifest, pack), records)


def _find(node: dict[str, Any], component: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def walk(current: Any) -> None:
        if not isinstance(current, dict):
            return
        if current.get("component") == component:
            found.append(current)
        for child in current.get("children") or []:
            walk(child)

    walk(node)
    return found


def test_game_views_projects_derive_and_action_views_for_player(tmp_path: Path) -> None:
    pack = _write_pack(tmp_path)
    resources = _pack_resources(pack)
    instance = _instance()
    deps = _dependencies(_service(_entry()), instance=instance)

    result = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="hero-1", language="en",
    ))
    assert result["ok"] is True
    assert result["viewer_role"] == "player"
    by_id = {row["view_id"]: row for row in result["surfaces"]}

    derive = by_id[f"{PACK_NS}.derive"]
    assert derive["surface"] == "character_sheet_block"
    assert derive["root"]["title"] == "Relic"
    texts = [node["text"] for node in _find(derive["root"], "text")]
    assert "2" in texts
    assert "GM note" not in texts
    assert _find(derive["root"], "button") == []
    assert [row["code"] for row in derive["diagnostics"]] == ["view_action_unauthorized"]

    header = by_id[f"{PACK_NS}.available_actions"]
    assert header["surface"] == "action_bar"
    assert header["root"]["text"] == "Actions header"

    strike = by_id[f"{PACK_NS}.strike"]
    assert strike["surface"] == "action_bar"
    buttons = _find(strike["root"], "button")
    assert [button["label"] for button in buttons] == ["Strike"]
    assert buttons[0]["action"]["action"] == f"{PACK_NS}.strike"
    assert strike["diagnostics"] == []


def test_game_views_gm_sees_gm_nodes_and_locale_fallback(tmp_path: Path) -> None:
    pack = _write_pack(tmp_path)
    resources = _pack_resources(pack)
    instance = _instance()
    deps = _dependencies(_service(_entry()), instance=instance)

    gm = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="gm-1", requester_is_gm=True,
        language="zh-CN",
    ))
    assert gm["viewer_role"] == "gm"
    derive = next(row for row in gm["surfaces"] if row["view_id"] == f"{PACK_NS}.derive")
    assert derive["root"]["title"] == "遗物"
    texts = [node["text"] for node in _find(derive["root"], "text")]
    assert "GM note" in texts

    filtered = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="hero-1",
        surface="character_sheet_block",
    ))
    assert [row["surface"] for row in filtered["surfaces"]] == ["character_sheet_block"]


def test_game_views_drops_actions_when_admission_rejected(tmp_path: Path) -> None:
    pack = _write_pack(tmp_path)
    resources = _pack_resources(pack)
    instance = _instance()
    deps = _dependencies(_service(_entry()), instance=instance, binding=_Binding(admitted=False))
    result = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="hero-1",
    ))
    strike = next(row for row in result["surfaces"] if row["view_id"] == f"{PACK_NS}.strike")
    assert _find(strike["root"], "button") == []
    assert [row["code"] for row in strike["diagnostics"]] == ["view_action_unauthorized"]


def test_game_views_drops_invalid_mechanics_view_without_breaking(tmp_path: Path) -> None:
    pack = _write_pack(tmp_path)
    resources = _pack_resources(pack)
    instance = _instance()

    class _BadService:
        def derive_overlay(self, instance, **kwargs):
            return SimpleNamespace(
                derived={f"{PACK_NS}.bonus": 1},
                views={PACK_NS: {"note": "not a node tree"}},
            )

        def available_actions(self, instance, **kwargs):
            return SimpleNamespace(actions=(), views={})

    deps = _dependencies(_BadService(), instance=instance)
    result = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="hero-1",
    ))
    assert result["ok"] is True
    assert result["surfaces"] == []
    assert [row["code"] for row in result["diagnostics"]] == ["view_template_invalid"]


def test_game_views_merges_static_module_views_with_intent_authorizer(tmp_path: Path) -> None:
    pack = _write_pack(tmp_path)
    resources = _pack_resources(pack, with_static_views=True)
    instance = _instance()
    deps = _dependencies(_service(_entry()), instance=instance, allowed_intents=["attack"])

    denied = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="hero-1",
    ))
    static = next(row for row in denied["surfaces"] if row["view_id"] == "demo.relic_entry")
    assert static["surface"] == "compendium_entry"
    assert static["root"]["title"] == "Sun Relic"
    assert _find(static["root"], "button") == []
    assert [row["code"] for row in static["diagnostics"]] == ["view_action_unauthorized"]

    allowed_deps = _dependencies(_service(_entry()), instance=instance, allowed_intents=["attack", "inspect"])
    allowed = asyncio.run(project_game_views(
        allowed_deps, resources, "web|target|account", requester_id="hero-1",
    ))
    static = next(row for row in allowed["surfaces"] if row["view_id"] == "demo.relic_entry")
    buttons = _find(static["root"], "button")
    assert [button["label"] for button in buttons] == ["Inspect"]
    assert buttons[0]["action"]["name"] == "inspect"


def test_game_views_error_paths_and_route(tmp_path: Path) -> None:
    pack = _write_pack(tmp_path)
    resources = _pack_resources(pack)
    instance = _instance()
    deps = _dependencies(_service(_entry()), instance=instance)

    missing = asyncio.run(project_game_views(
        SimpleNamespace(
            parse_game_key=lambda key: ("x",), get_instance=lambda key: None,
            load_rule_for_game=lambda inst: None,
            ruleset_registry=SimpleNamespace(resolve=lambda template: None),
            mechanics=None, mechanics_binding=None,
        ),
        resources, "nope", requester_id="hero-1",
    ))
    assert missing["ok"] is False and missing["error_code"] == "GAME_NOT_FOUND"
    assert isinstance(missing["error"], str) and missing["error"]
    unauth = asyncio.run(project_game_views(deps, resources, "web|target|account", requester_id=""))
    assert unauth["ok"] is False and unauth["error_code"] == "auth_required"
    outsider = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="stranger-1",
    ))
    assert outsider["ok"] is False and outsider["error_code"] == "PLAYER_NOT_IN_GAME"

    from src.webui.routes.game_gameplay_routes import api_ruleset_views

    class _FakeApi:
        async def game_views(self, game_key, requester_id, requester_is_gm, *, surface="", language=""):
            return {"ok": True, "game_key": game_key, "viewer_role": "gm" if requester_is_gm else "player",
                    "surfaces": [], "diagnostics": [], "surface_query": surface}

        def get_game_instance(self, game_key):
            return SimpleNamespace(gm_uid="gm-1")

    class _FakeRequest:
        def __init__(self) -> None:
            self.app = {"api": _FakeApi()}
            self.match_info = {"game_key": "web|target|account"}
            self.query = {"surface": "action_bar"}
            self.headers: dict[str, str] = {}

        def get(self, key, default=None):
            return {"user_id": "hero-1"}.get(key, default)

    response = asyncio.run(api_ruleset_views(_FakeRequest()))
    assert response.status == 200
    payload = json.loads(response.text)
    assert payload["surface_query"] == "action_bar"
    assert payload["viewer_role"] == "player"

def test_game_views_card_surface_skips_mechanics_wasm(tmp_path: Path) -> None:
    pack = _write_pack(tmp_path)
    resources = _pack_resources(pack)
    instance = _instance()

    class _NoCallService:
        def derive_overlay(self, instance, **kwargs):
            raise AssertionError("derive must be skipped for card surfaces")

        def available_actions(self, instance, **kwargs):
            raise AssertionError("available_actions must be skipped for card surfaces")

    deps = _dependencies(_NoCallService(), instance=instance)
    result = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="hero-1", surface="item_card",
    ))
    assert result["ok"] is True
    assert result["surfaces"] == []


def test_game_views_gm_without_seat_proxies_admitted_actor(tmp_path: Path) -> None:
    pack = _write_pack(tmp_path)
    resources = _pack_resources(pack)
    instance = _instance(gm_uid="gm-1")
    instance.players.pop("gm-1")
    seen: list[str] = []

    class _ProxyBinding(_Binding):
        def admit_action(self, instance, *, requester_id, requester_is_gm):
            if requester_is_gm:
                return MechanicsActionAdmission(actor_ref="enemy:goblin")
            return super().admit_action(
                instance, requester_id=requester_id, requester_is_gm=requester_is_gm,
            )

        def entity_resolver(self, instance, *, actor_ref="", viewer_is_gm=False):
            def resolve(ref: str):
                return {"name": "Goblin", "health": {"hp": 7}} if ref == "enemy:goblin" else None

            return resolve

    class _TrackingService:
        def derive_overlay(self, instance, **kwargs):
            seen.append(kwargs["subject_ref"])
            return SimpleNamespace(derived={}, views={})

        def available_actions(self, instance, **kwargs):
            seen.append(kwargs["subject_ref"])
            return SimpleNamespace(actions=(), views={})

    deps = _dependencies(_TrackingService(), instance=instance, binding=_ProxyBinding())
    result = asyncio.run(project_game_views(
        deps, resources, "web|target|account", requester_id="gm-1", requester_is_gm=True,
    ))
    assert result["ok"] is True
    assert seen == ["enemy:goblin", "enemy:goblin"]


def test_game_views_route_status_maps_lowercase_auth_code() -> None:
    from src.webui.routes.game_gameplay_routes import _ruleset_gameplay_status

    assert _ruleset_gameplay_status({"ok": False, "error_code": "auth_required"}) == 403
