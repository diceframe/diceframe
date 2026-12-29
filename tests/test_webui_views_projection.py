"""Declarative views projection tests (L4a): visibility, actions, locales, API."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.plugin_host.views import (
    ViewRenderContext,
    render_view_root,
    validate_view_template,
)
from src.webui.services.view_projection import project_module_views
from tests.test_module_install_hardening import (
    _make_api,
    _zip_payload,
)


def _views_manifest(*, with_gm_binding: bool = True) -> dict[str, Any]:
    templates: dict[str, Any] = {
        "entry": {
            "component": "card",
            "title": {"$t": "view.relic.title"},
            "badge": {"$ref": "record.rarity"},
            "children": [
                {"component": "text", "text": {"$ref": "record.name"}},
                {"component": "meter", "value": {"$ref": "record.charges"}, "min": 0, "max": 3},
                {"component": "rich_text", "text": "**bold** *italic* `code`"},
                {"component": "text", "text": "GM secret", "visibility": "gm"},
                {"component": "text", "text": "Owner note", "visibility": "owner"},
                {
                    "component": "button",
                    "label": {"$t": "view.relic.activate"},
                    "action": {"type": "mechanics.action", "action": "module:demo:demo-mechanics.activate"},
                },
                {
                    "component": "button",
                    "label": "Rule action",
                    "action": {"type": "intent", "name": "attack", "arguments": {"target": "x"}},
                },
            ],
        },
        "gm_only": {"component": "text", "text": "GM only view"},
    }
    bindings = [
        {
            "view_id": "demo.relic_entry",
            "surface": "compendium_entry",
            "target": {"kind": "pack:demo:relic"},
            "template": "entry",
        },
    ]
    if with_gm_binding:
        bindings.append({
            "view_id": "demo.relic_gm",
            "surface": "character_sheet_block",
            "target": {"kind": "pack:demo:relic"},
            "template": "gm_only",
            "visibility": "gm",
        })
    return {
        "schema_version": 1,
        "id": "demo",
        "plugin_type": "content-pack",
        "default_locale": "en",
        "declared_contributions": [
            {
                "kind": "content",
                "contribution_id": "relics",
                "content_kind": "relic",
                "record_id_field": "id",
                "keys": ["id", "name", "rarity", "charges"],
                "required_keys": ["id", "name"],
                "directory": "content/relics",
            },
            {
                "kind": "mechanics",
                "contribution_id": "demo-mechanics",
                "entry": "mechanics/demo.wasm",
                "sha256": "sha256:725c546b990dd1b41f3d5791b37c3c0edcb1f08cf150bdae32a73dfd166e02d7",
                "api_version": 1,
                "hooks": ["available_actions", "resolve"],
                "capabilities": ["state"],
                "state_schema_version": 1,
            },
            {
                "kind": "views",
                "contribution_id": "ui",
                "templates": templates,
                "views": bindings,
            },
        ],
    }


class _FakeRuntime:
    def __init__(self, manifest: dict[str, Any], directory: Path) -> None:
        self.manifest = manifest
        self.directory = directory


class _FakeCatalog:
    CONTENT_KINDS = frozenset({"item", "lorebook", "spell"})

    def __init__(self, rows: dict[str, list[dict[str, Any]]]) -> None:
        self._rows = rows

    def list_content_resources(self, kind: str = "", language: str = "") -> dict[str, Any]:
        return {kind: [dict(item) for item in self._rows.get(kind, [])]}


class _FakeResources:
    def __init__(
        self,
        manifest: dict[str, Any],
        directory: Path,
        *,
        custom_records: dict[str, Any] | None = None,
        builtin_rows: dict[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        self._runtime = _FakeRuntime(manifest, directory)
        self._custom = custom_records or {}
        self._builtin = builtin_rows or {}

    def runtime(self, module_id: str) -> _FakeRuntime:
        if module_id != "demo":
            raise ValueError("installed content module not found")
        return self._runtime

    def content_kinds(self, module_id: str) -> SimpleNamespace:
        return SimpleNamespace(records=self._custom)

    def catalog(self, module_id: str) -> _FakeCatalog:
        return _FakeCatalog(self._builtin)


def _write_locales(directory: Path) -> None:
    root = directory / "locales" / "views"
    root.mkdir(parents=True, exist_ok=True)
    mechanics = directory / "mechanics"
    mechanics.mkdir(parents=True, exist_ok=True)
    (mechanics / "demo.wasm").write_bytes(b"stub")
    (root / "en.json").write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "en",
        "strings": {
            "view.relic.title": "Relic",
            "view.relic.activate": "Activate",
        },
    }), encoding="utf-8")
    (root / "zh-CN.json").write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "strings": {
            "view.relic.title": "遗物",
            "view.relic.activate": "激活",
        },
    }), encoding="utf-8")


def _resources(tmp_path: Path, **kwargs: Any) -> _FakeResources:
    _write_locales(tmp_path)
    custom = {
        "relic": {
            "sun": {"id": "sun", "name": "Sun Relic", "rarity": "rare", "charges": 2},
        },
    }
    return _FakeResources(
        _views_manifest(),
        tmp_path,
        custom_records=custom,
        **kwargs,
    )


def _find(root: dict[str, Any], component: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get("component") == component:
            found.append(node)
        for child in node.get("children") or []:
            walk(child)
        for item in node.get("items") or []:
            walk(item)

    walk(root)
    return found


def test_projection_enforces_visibility_and_actions_per_viewer(tmp_path: Path) -> None:
    resources = _resources(tmp_path)
    player = project_module_views(
        resources, "demo", surface="compendium_entry",
        target_kind="pack:demo:relic", target_id="sun", language="en", viewer_role="player",
    )
    assert player["ok"] is True and player["viewer_role"] == "player"
    assert [row["view_id"] for row in player["surfaces"]] == ["demo.relic_entry"]
    entry = player["surfaces"][0]
    texts = [node["text"] for node in _find(entry["root"], "text")]
    assert "Sun Relic" in texts
    assert "GM secret" not in texts and "Owner note" not in texts
    assert _find(entry["root"], "button") == []
    assert entry["root"]["title"] == "Relic"
    assert entry["root"]["badge"] == "rare"
    assert _find(entry["root"], "meter")[0]["value"] == 2
    codes = [row["code"] for row in entry["diagnostics"]]
    assert codes.count("view_action_unauthorized") == 2
    assert all("GM only" not in json.dumps(row) for row in player["surfaces"])
    assert player["diagnostics"] == []
    unfiltered = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="sun",
        language="en", viewer_role="player",
    )
    assert [row["view_id"] for row in unfiltered["surfaces"]] == ["demo.relic_entry"]
    assert [row["code"] for row in unfiltered["diagnostics"]] == ["view_hidden"]

    gm = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="sun",
        language="en", viewer_role="gm",
    )
    assert [row["view_id"] for row in gm["surfaces"]] == ["demo.relic_entry", "demo.relic_gm"]
    gm_texts = [node["text"] for node in _find(gm["surfaces"][0]["root"], "text")]
    assert "GM secret" in gm_texts and "Owner note" not in gm_texts
    assert _find(gm["surfaces"][0]["root"], "button") == []

    owner = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="sun",
        language="en", viewer_role="owner",
    )
    owner_texts = [node["text"] for node in _find(owner["surfaces"][0]["root"], "text")]
    assert "GM secret" in owner_texts and "Owner note" in owner_texts
    buttons = _find(owner["surfaces"][0]["root"], "button")
    assert [button["label"] for button in buttons] == ["Activate", "Rule action"]
    assert buttons[0]["action"]["action"] == "module:demo:demo-mechanics.activate"
    assert buttons[1]["action"]["name"] == "attack"
    assert owner["surfaces"][0]["diagnostics"] == []


def test_locale_fallback_chain_in_projection(tmp_path: Path) -> None:
    resources = _resources(tmp_path)
    zh = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="sun",
        language="zh-CN", viewer_role="player",
    )
    assert zh["surfaces"][0]["root"]["title"] == "遗物"
    ja = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="sun",
        language="ja", viewer_role="player",
    )
    assert ja["surfaces"][0]["root"]["title"] == "Relic"


def test_hidden_binding_leaks_nothing_to_player(tmp_path: Path) -> None:
    _write_locales(tmp_path)
    resources = _FakeResources(
        _views_manifest(with_gm_binding=False),
        tmp_path,
        custom_records={"relic": {"sun": {"id": "sun", "name": "Sun", "rarity": "rare", "charges": 1}}},
    )
    manifest = _views_manifest(with_gm_binding=False)
    manifest["declared_contributions"][2]["views"][0]["visibility"] = "gm"
    resources._runtime = _FakeRuntime(manifest, tmp_path)
    result = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="sun",
        viewer_role="player",
    )
    assert result["surfaces"] == []
    assert [row["code"] for row in result["diagnostics"]] == ["view_hidden"]
    assert "GM secret" not in json.dumps(result)


def test_missing_target_and_unknown_module(tmp_path: Path) -> None:
    resources = _resources(tmp_path)
    missing = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="ghost",
    )
    assert missing["surfaces"] == []
    assert [row["code"] for row in missing["diagnostics"]] == ["view_target_missing"]
    unknown = project_module_views(resources, "nope")
    assert unknown["ok"] is False and unknown["error_code"] == "MODULE_NOT_FOUND"


def test_builtin_record_lorebook_is_filtered_for_player(tmp_path: Path) -> None:
    _write_locales(tmp_path)
    manifest = _views_manifest(with_gm_binding=False)
    manifest["declared_contributions"][2]["views"][0]["target"] = {"kind": "lorebook"}
    manifest["declared_contributions"][2]["templates"]["entry"] = {
        "component": "text",
        "text": {"$ref": "record.name"},
    }
    rows = {
        "lorebook": [{
            "id": "book",
            "name": "Book",
            "entries": [
                {"id": "open", "content": "Open", "visible_to": ["party"]},
                {"id": "secret", "content": "Secret", "visible_to": ["gm"]},
            ],
        }],
    }
    resources = _FakeResources(manifest, tmp_path, builtin_rows=rows)
    gm = project_module_views(resources, "demo", target_kind="lorebook", target_id="book", viewer_role="gm")
    assert gm["surfaces"][0]["root"]["text"] == "Book"
    # Without a target_id and with no records for the kind, the projection
    # still renders the template with empty record refs plus a diagnostic.
    other = _FakeResources(manifest, tmp_path, builtin_rows={})
    rendered = project_module_views(other, "demo", target_kind="lorebook", viewer_role="gm")
    assert len(rendered["surfaces"]) == 1
    assert rendered["surfaces"][0]["root"]["text"] == ""
    assert [row["code"] for row in rendered["surfaces"][0]["diagnostics"]] == ["view_binding_invalid"]


def test_projection_reports_binding_failure_and_invalid_template(tmp_path: Path) -> None:
    _write_locales(tmp_path)
    manifest = _views_manifest(with_gm_binding=False)
    manifest["declared_contributions"][2]["templates"]["entry"] = {
        "component": "card",
        "children": [
            {"component": "text", "text": {"$ref": "record.missing_field"}},
        ],
    }
    resources = _FakeResources(
        manifest, tmp_path,
        custom_records={"relic": {"sun": {"id": "sun", "name": "Sun"}}},
    )
    result = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="sun", viewer_role="gm",
    )
    entry = result["surfaces"][0]
    assert entry["root"]["children"][0]["text"] == ""
    assert [row["code"] for row in entry["diagnostics"]] == ["view_binding_invalid"]

    bad_manifest = _views_manifest(with_gm_binding=False)
    bad_manifest["declared_contributions"][2]["templates"]["entry"] = {
        "component": "html", "html": "<script>alert(1)</script>",
    }
    resources._runtime = _FakeRuntime(bad_manifest, tmp_path)
    bad = project_module_views(
        resources, "demo", target_kind="pack:demo:relic", target_id="sun", viewer_role="owner",
    )
    assert bad["surfaces"] == []
    assert [row["code"] for row in bad["diagnostics"]] == ["view_template_invalid"]


def test_render_authorizer_controls_actions_and_rich_text_has_no_html() -> None:
    template = {
        "component": "card",
        "children": [
            {"component": "rich_text", "text": "**bold**"},
            {
                "component": "button",
                "label": "Go",
                "action": {"type": "mechanics.action", "action": "module:demo:ui.go"},
            },
            {
                "component": "button",
                "label": "Blocked",
                "action": {"type": "intent", "name": "attack"},
            },
        ],
    }
    assert validate_view_template(template, plugin_id="demo", mechanics_contribution_ids=("ui",)) == ()

    def allow_mechanics(action: dict[str, Any]) -> bool:
        return action.get("type") == "mechanics.action"

    context = ViewRenderContext(
        plugin_id="demo", viewer_role="player", authorize_action=allow_mechanics,
    )
    root = render_view_root(template, context)
    assert root is not None
    assert _find(root, "rich_text")[0]["text"] == "**bold**"
    assert [button["label"] for button in _find(root, "button")] == ["Go"]
    assert [row["code"] for row in context.diagnostics] == ["view_action_unauthorized"]

    def raising(action: dict[str, Any]) -> bool:
        raise RuntimeError("boom")

    denied = ViewRenderContext(
        plugin_id="demo", viewer_role="player", authorize_action=raising,
    )
    assert render_view_root(template, denied) is not None
    assert _find(render_view_root(template, denied), "button") == []


def test_rich_text_markup_is_rejected_at_validation() -> None:
    blockers = validate_view_template({
        "component": "rich_text", "text": "<img src=x onerror=alert(1)>",
    })
    assert "view_text_forbidden:rich_text.text" in blockers


def _pack_files() -> dict[str, bytes]:
    manifest = {
        "schema_version": 1,
        "id": "views-demo",
        "name": "Views Demo",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "contributes": {},
        "default_locale": "en",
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
                "kind": "views",
                "contribution_id": "ui",
                "templates": {
                    "entry": {
                        "component": "card",
                        "title": {"$t": "view.relic.title"},
                        "children": [{"component": "text", "text": {"$ref": "record.name"}}],
                    },
                },
                "views": [{
                    "view_id": "demo.relic_entry",
                    "surface": "compendium_entry",
                    "target": {"kind": "pack:views-demo:relic"},
                    "template": "entry",
                }],
            },
        ],
    }
    files: dict[str, bytes] = {
        "plugin.json": json.dumps(manifest).encode(),
        "config.schema.json": b'{"type": "object", "properties": {}}',
        "content/relics/sun.json": json.dumps({"id": "sun", "name": "Sun Relic"}).encode(),
        "locales/views/en.json": json.dumps({
            "locale_schema_version": 1,
            "locale": "en",
            "strings": {"view.relic.title": "Relic"},
        }).encode(),
    }
    return files


class _FakeRequest:
    def __init__(
        self, api: Any, *, owner: bool = False, share: bool = False, query=None,
        module_id: str = "views-demo",
    ) -> None:
        self.app = {"api": api}
        self.headers: dict[str, str] = {}
        self.query = dict(query or {})
        self.match_info = {"module_id": module_id}
        self._values: dict[str, Any] = {}
        if owner:
            self._values["owner_authenticated"] = True
        if share:
            self.query["user"] = "guest"

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)


@pytest.mark.asyncio
async def test_installed_pack_projection_and_route_roles(tmp_path: Path) -> None:
    from src.webui.routes.modules import api_module_views

    api, _host, store = _make_api(tmp_path / "data")
    try:
        installed = await api.import_module(_zip_payload(_pack_files(), plugin_id="views-demo"))
        assert installed.get("ok") is True, installed
        owner = api.module_views(
            "views-demo", target_kind="pack:views-demo:relic", target_id="sun", viewer_role="owner",
        )
        assert owner["ok"] is True
        assert owner["surfaces"][0]["root"]["title"] == "Relic"
        assert owner["surfaces"][0]["root"]["children"][0]["text"] == "Sun Relic"

        response = await api_module_views(_FakeRequest(
            api, query={"target_kind": "pack:views-demo:relic", "target_id": "sun"},
        ))
        assert response.status == 200
        payload = json.loads(response.text)
        assert payload["viewer_role"] == "gm"
        assert payload["surfaces"][0]["root"]["title"] == "Relic"

        guest_response = await api_module_views(_FakeRequest(
            api, share=True, query={"target_kind": "pack:views-demo:relic", "target_id": "sun"},
        ))
        assert json.loads(guest_response.text)["viewer_role"] == "player"

        owner_response = await api_module_views(_FakeRequest(
            api, owner=True, query={"target_kind": "pack:views-demo:relic", "target_id": "sun"},
        ))
        assert json.loads(owner_response.text)["viewer_role"] == "owner"

        missing = await api_module_views(_FakeRequest(api, module_id="ghost"))
        assert missing.status == 404
    finally:
        store.close()

def test_render_bounds_ref_text_and_rechecks_rich_text_forbidden() -> None:
    from src.plugin_host.views.limits import (
        MAX_VIEW_RENDER_TEXT_CHARS,
        MAX_VIEW_TEXT_CHARS,
    )

    rows = [[{"$ref": "record.note"}, {"$ref": "record.note"}] for _ in range(50)]
    template = {
        "component": "card",
        "children": [
            {"component": "rich_text", "text": {"$ref": "record.note"}},
            {"component": "table", "columns": ["A", "B"], "rows": rows},
        ],
    }
    context = ViewRenderContext(
        plugin_id="demo", viewer_role="player", record={"note": "a" * 5000},
    )
    root = render_view_root(template, context)
    assert root is not None
    html_block = root["children"][0]["text"]
    assert len(html_block) == MAX_VIEW_TEXT_CHARS
    total = len(html_block)
    for row in root["children"][1]["rows"]:
        total += sum(len(cell) for cell in row if isinstance(cell, str))
    assert total <= MAX_VIEW_RENDER_TEXT_CHARS + 1
    assert any(row["code"] == "view_text_too_long" for row in context.diagnostics)

    rich = ViewRenderContext(
        plugin_id="demo", viewer_role="player", record={"note": "<script>alert(1)</script>"},
    )
    rendered = render_view_root({"component": "rich_text", "text": {"$ref": "record.note"}}, rich)
    assert rendered is not None and rendered["text"] == ""
    assert any(row["code"] == "view_text_forbidden" for row in rich.diagnostics)

    ctrl = ViewRenderContext(
        plugin_id="demo", viewer_role="player", record={"note": "hello\x00world"},
    )
    rendered_ctrl = render_view_root({"component": "rich_text", "text": {"$ref": "record.note"}}, ctrl)
    assert rendered_ctrl is not None and rendered_ctrl["text"] == ""
    assert any(row["code"] == "view_text_forbidden" for row in ctrl.diagnostics)


def test_player_viewer_never_loads_hidden_builtin_records(monkeypatch) -> None:
    from src.webui.services import view_projection

    rows = {"world": [{"id": "w1", "name": "Secret World"}]}
    monkeypatch.setattr(
        view_projection,
        "_builtin_records",
        lambda resources, module_id, kind, language: [dict(row) for row in rows.get(kind, [])],
    )
    resources = SimpleNamespace()
    player = view_projection._load_record(
        resources, "demo", target_kind="world", target_id="", language="en", viewer_role="player",
    )
    assert player is None
    gm = view_projection._load_record(
        resources, "demo", target_kind="world", target_id="", language="en", viewer_role="gm",
    )
    assert gm == {"id": "w1", "name": "Secret World"}


def test_module_resources_active_content_packs_filters_disabled_and_failed() -> None:
    from src.webui.services.module_resources import ModuleResources

    def runtime(plugin_type: str, status: str, enabled: bool):
        return SimpleNamespace(
            manifest={"plugin_type": plugin_type, "id": status},
            status=status,
            config={"enabled": enabled},
        )

    plugins = {
        "active-pack": runtime("content-pack", "active", True),
        "disabled-pack": runtime("content-pack", "disabled", False),
        "failed-pack": runtime("content-pack", "failed", True),
        "tool-pack": runtime("tool", "active", True),
    }
    resources = ModuleResources(SimpleNamespace(
        modules=SimpleNamespace(plugin_host=SimpleNamespace(plugins=plugins)),
    ))
    assert [module_id for module_id, _ in resources.active_content_packs()] == ["active-pack"]


def test_static_views_require_matching_ruleset_and_owner_role_for_local_host() -> None:
    from src.webui.services.view_projection import (
        _installed_views_modules,
        _module_applies_to_game,
    )
    from src.webui.routes.modules import _viewer_role

    manifest = {
        "plugin_type": "content-pack",
        "requires": [{"id": "core:test"}],
        "declared_contributions": [{"kind": "views", "contribution_id": "ui"}],
    }
    assert _module_applies_to_game(manifest, "demo", "core:test", "") is True
    assert _module_applies_to_game(manifest, "demo", "core:other", "") is False
    assert _module_applies_to_game(manifest, "demo", "core:other", "demo") is True
    assert _module_applies_to_game({"requires": []}, "demo", "core:other", "") is True

    resources = SimpleNamespace(active_content_packs=lambda: [
        ("demo", SimpleNamespace(manifest=manifest)),
    ])
    assert _installed_views_modules(resources, runtime_id="core:test") == ("demo",)
    assert _installed_views_modules(resources, runtime_id="core:other") == ()

    class _LocalRequest:
        headers: dict[str, str] = {}

        def __init__(self) -> None:
            self.query: dict[str, str] = {}

        def get(self, key: Any, default: Any = None) -> Any:
            if not isinstance(key, str):
                return False
            return {"owner_authenticated": False}.get(key, default)

    assert _viewer_role(_LocalRequest()) == "owner"


def test_share_links_may_reach_game_views_get() -> None:
    from src.webui.access_control import WebAccessControl

    class _Request:
        method = "GET"
        path = "/api/games/web|target|account/views"

    assert WebAccessControl.share_endpoint_kind(_Request()) == "seat"


def _views_pack_files(pid: str, ruleset_id: str) -> dict[str, bytes]:
    return {
        "plugin.json": json.dumps({
            "schema_version": 1, "id": pid, "name": pid, "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "content-pack",
            "content_delivery_mode": "catalog",
            "requires": {
                "rulesets": [{"id": ruleset_id, "minimum_version": 1}],
                "plugins": [],
            },
            "declared_contributions": [{
                "kind": "views", "contribution_id": "ui",
                "templates": {"card_t": {"component": "text", "text": pid}},
                "views": [{
                    "view_id": f"{pid}.sheet", "surface": "character_sheet_block",
                    "target": {"kind": "monster"}, "template": "card_t",
                    "visibility": "player",
                }],
            }],
        }).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object",
            "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
    }


def test_module_applies_to_game_handles_dict_requires_rulesets() -> None:
    from src.webui.services.view_projection import (
        _installed_views_modules,
        _module_applies_to_game,
    )

    manifest = json.loads(_views_pack_files("coc-only-ui", "coc7:advanced")["plugin.json"])
    assert _module_applies_to_game(manifest, "coc-only-ui", "core:dnd2024", "") is False
    assert _module_applies_to_game(manifest, "coc-only-ui", "coc7:advanced", "") is True
    assert _module_applies_to_game(manifest, "coc-only-ui", "core:dnd2024", "coc-only-ui") is True

    # Plugin ids in requires.plugins are package dependencies, never ruleset ids.
    only_plugins = {"requires": {"rulesets": [], "plugins": [{"id": "other-pack"}]}}
    assert _module_applies_to_game(only_plugins, "demo", "core:other", "") is True

    resources = SimpleNamespace(active_content_packs=lambda: [
        ("coc-only-ui", SimpleNamespace(manifest=manifest)),
    ])
    assert _installed_views_modules(resources, runtime_id="core:dnd2024") == ()
    assert _installed_views_modules(resources, runtime_id="coc7:advanced") == ("coc-only-ui",)


@pytest.mark.asyncio
async def test_game_views_exclude_other_ruleset_pack_with_dict_requires(tmp_path: Path) -> None:
    from src.engine.game_state import GameState
    from tests.test_module_install_hardening import _make_api as _api_factory

    api, _host, store = _api_factory(tmp_path / "data")
    try:
        for pid, rt_id in (("coc-only-ui", "coc7:advanced"), ("dnd-only-ui", "core:dnd2024")):
            payload = _zip_payload(_views_pack_files(pid, rt_id), pid)
            res = await api.import_module(payload)
            assert res.get("ok", True) is not False, res
            en = await api.update_plugin_config(pid, {"enabled": True})
            assert en.get("ok") is True, en

        dnd_rt = api._ruleset_registry.get("core:dnd2024")
        choices = dnd_rt.builder_choices(None, {"locale": "en"})
        preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
        sheet = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Arden"})
        from src.engine.game_instance import GameInstance

        instance = GameInstance(
            game_key=("web", "views-scope-test", "bot"), rule_id="dnd2024_srd",
            gm_uid="gm", language="en",
        )
        instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
        assert instance.bind_ruleset_runtime(sheet["rule_binding"])
        instance.state = GameState.ACTIVE_ACTION
        instance.world_id = None
        api._reg.register(instance)
        game_key = "|".join(instance.game_key)

        gv = await api.game_views(game_key, "gm", True, surface="character_sheet_block")
        assert gv.get("ok") is True, gv
        ids = {s.get("module_id") for s in (gv.get("surfaces") or [])}
        assert "dnd-only-ui" in ids
        assert "coc-only-ui" not in ids
    finally:
        store.close()



def test_module_scope_uses_normalized_ruleset_id():
    from src.webui.services.view_projection import _module_applies_to_game

    manifest = {"requires": {"rulesets": [{"id": " core:dnd2024 "}]}}
    assert _module_applies_to_game(manifest, "demo", "core:dnd2024", "")
    assert not _module_applies_to_game(manifest, "demo", "core:coc7", "")
