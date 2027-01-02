"""E04: Unified workshop entry & isolated playtest snapshot boundaries (V11/V14/V21)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.adventures.bundle import AdventureBundleLoader
from src.adventures.registry import AdventureSource, AdventureSourceRegistry, PLAYTEST_SOURCE_KIND
from src.creator import CreatorProjectStore
from src.plugin_host.contributions import ContributionDeclarationError
from src.plugin_host.host import PluginHost
from src.webui.routes.creator import register_creator
from src.webui.services.creator_playtest import playtest, prepare_snapshot, snapshot_source

BUILTIN = Path("templates/adventures")


def _copy_adventure(target_root: Path, folder: str, adventure_id: str, *, summary: str = "") -> Path:
    package = target_root / folder
    shutil.copytree(BUILTIN / "lanterns_of_greymoor", package)
    short_id = adventure_id.split(":", 1)[-1]

    manifest_path = package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["adventure_id"] = adventure_id
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    adv_path = package / "adventure.json"
    adv = json.loads(adv_path.read_text(encoding="utf-8"))
    adv["id"] = short_id
    if summary:
        adv["summary"] = summary
    adv_path.write_text(json.dumps(adv), encoding="utf-8")

    for loc_file in package.glob("locales/*/adventure.json"):
        loc = json.loads(loc_file.read_text(encoding="utf-8"))
        if isinstance(loc.get("target"), dict):
            loc["target"]["id"] = short_id
        loc_file.write_text(json.dumps(loc), encoding="utf-8")
    return package


def _write_handout(pkg: Path, handout_id: str, image: str) -> None:
    handout_dir = pkg / "content" / "handouts"
    handout_dir.mkdir(parents=True, exist_ok=True)
    (handout_dir / f"{handout_id}.json").write_text(
        json.dumps({
            "schema_version": 1,
            "kind": "handout",
            "id": handout_id,
            "source_ref": "diceframe-original:e04-test",
            "automation_level": "reference",
            "image": image,
        }),
        encoding="utf-8",
    )


def _zip_dir(root: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(root.rglob("*")):
            if file_path.is_file():
                zf.writestr(file_path.relative_to(root).as_posix(), file_path.read_bytes())
    return buf.getvalue()


def _dir_digest(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _make_plugin_host(tmp_path: Path) -> PluginHost:
    plugins_dir = tmp_path / "plugins"
    data_dir = tmp_path / "plugin-data"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    return PluginHost(plugins_dir=plugins_dir, data_dir=data_dir)


def _build_creator_files(plugin_id: str, adventure_id: str, *, summary: str) -> dict[str, str]:
    pkg_dir = BUILTIN / "lanterns_of_greymoor"
    short_id = adventure_id.split(":", 1)[-1]
    files: dict[str, str] = {
        "plugin.json": json.dumps({
            "id": plugin_id,
            "name": plugin_id,
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "default_locale": "en",
            "adventure_packages": [f"adventures/{short_id}"],
        }),
    }
    for file_path in sorted(pkg_dir.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(pkg_dir).as_posix()
        text = file_path.read_text(encoding="utf-8")
        if rel == "manifest.json":
            obj = json.loads(text)
            obj["adventure_id"] = adventure_id
            text = json.dumps(obj)
        elif rel == "adventure.json":
            obj = json.loads(text)
            obj["id"] = short_id
            obj["summary"] = summary
            text = json.dumps(obj)
        elif rel.startswith("locales/") and rel.endswith("/adventure.json"):
            obj = json.loads(text)
            if isinstance(obj.get("target"), dict):
                obj["target"]["id"] = short_id
            text = json.dumps(obj)
        files[f"adventures/{short_id}/{rel}"] = text
    return files


@pytest.mark.asyncio
async def test_e04_same_id_official_pack_isolated_from_playtest_snapshot(tmp_path: Path) -> None:
    """Draft sharing plugin_id & adventure_id with a real PluginHost pack never mutates it."""
    adv_id = "user:shared-quest"
    official_pkg = tmp_path / "official-pkg"
    _copy_adventure(official_pkg / "adventures", "shared-quest", adv_id, summary="Official installed version")
    official_manifest = {
        "schema_version": 1,
        "id": "shared-pack",
        "name": "Shared Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "default_locale": "en",
        "adventure_packages": ["adventures/shared-quest"],
    }
    (official_pkg / "plugin.json").write_text(json.dumps(official_manifest), encoding="utf-8")
    (official_pkg / "config.schema.json").write_text('{"type":"object","properties":{}}', encoding="utf-8")

    host = _make_plugin_host(tmp_path)
    installed_res = await host.install_from_zip(_zip_dir(official_pkg))
    assert installed_res["id"] == "shared-pack"
    installed_dir = host.plugins_dir / "shared-pack"
    before_digest = _dir_digest(installed_dir)

    draft = tmp_path / "draft"
    _copy_adventure(draft / "adventures", "shared-quest", adv_id, summary="Draft private revision")
    (draft / "plugin.json").write_text(json.dumps(official_manifest), encoding="utf-8")
    (draft / "config.schema.json").write_text('{"type":"object","properties":{}}', encoding="utf-8")

    data_dir = tmp_path / "data"
    source_id = "b" * 64
    prepared = host.validate_package(
        _zip_dir(draft),
        lambda directory, manifest: prepare_snapshot(
            data_dir, directory, manifest, source_id=source_id, adventure_id=adv_id, language="en",
        ),
    )
    assert prepared["ok"] is True
    assert prepared["source_kind"] == PLAYTEST_SOURCE_KIND
    assert prepared["source_id"] == source_id
    # Official pack directory on disk is 100% untouched.
    assert _dir_digest(installed_dir) == before_digest

    reg = AdventureSourceRegistry(explicit_source=lambda k, s: snapshot_source(data_dir, k, s))
    reg.register(AdventureSource("plugin", "shared-pack", AdventureBundleLoader(installed_dir / "adventures")))
    listed_sources = {(b.manifest.adventure_id, s.kind) for b, s in reg.list("en")}
    assert listed_sources == {(adv_id, "plugin")}

    official_bundle, _ = reg.resolve(adv_id, "en")
    snap_bundle, snap_src = reg.resolve(adv_id, "en", source_kind=PLAYTEST_SOURCE_KIND, source_id=source_id)
    assert snap_src.kind == PLAYTEST_SOURCE_KIND
    assert snap_bundle.content_digest != official_bundle.content_digest


def test_e04_second_adventure_selected_explicitly_and_returns_revision_metadata(tmp_path: Path) -> None:
    """Multi-adventure project launches strictly the requested second adventure."""
    draft = tmp_path / "draft"
    _copy_adventure(draft / "adventures", "quest-one", "user:quest-one", summary="First")
    _copy_adventure(draft / "adventures", "quest-two", "user:quest-two", summary="Second")
    manifest = {
        "id": "multi-pack",
        "name": "Multi Pack",
        "plugin_type": "content-pack",
        "default_locale": "en",
        "adventure_packages": ["adventures/quest-one", "adventures/quest-two"],
    }
    (draft / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    data_dir = tmp_path / "data"
    source_id = "c" * 64
    created_calls: list[dict[str, Any]] = []

    class _FakeHost:
        def prepare_creator_playtest(
            self, _owner: str, _proj: str, *, expected_revision: int, adventure_id: str, language: str,
        ) -> dict[str, Any]:
            res = prepare_snapshot(
                data_dir, draft, manifest, source_id=source_id, adventure_id=adventure_id, language=language,
            )
            return {**res, "revision": expected_revision, "manifest": manifest}

        def list_rules(self, _lang: str) -> dict[str, Any]:
            return {"rules": [{"rule_id": "rule_alpha"}]}

        def ruleset_builder_choices(self, _rule: str, _draft: dict[str, Any], _lang: str) -> dict[str, Any]:
            return {"ok": True, "choices": {"quick_presets": [{"id": "p1", "name": "Scout", "draft": {"name": "Scout"}}]}}

        def ruleset_builder_finalize(self, _rule: str, d: dict[str, Any], _lang: str) -> dict[str, Any]:
            return {"ok": True, "character": {"character_name": d["name"]}}

        async def create_game(self, world_id: str, **kwargs: Any) -> dict[str, Any]:
            created_calls.append({"world_id": world_id, **kwargs})
            return {"ok": True, "game_key": "web|playtest-2|bot"}

    result = asyncio.run(playtest(
        _FakeHost(), "alice", "proj-multi",
        expected_revision=7, language="en", adventure_id="user:quest-two",
    ))
    assert result["ok"] is True
    assert result["adventure_id"] == "user:quest-two"
    assert result["source_kind"] == PLAYTEST_SOURCE_KIND
    assert result["source_id"] == source_id
    assert result["revision"] == 7
    assert created_calls[0]["adventure_id"] == "user:quest-two"
    assert created_calls[0]["adventure_source_kind"] == PLAYTEST_SOURCE_KIND
    assert created_calls[0]["adventure_source_id"] == source_id


@pytest.mark.asyncio
async def test_e04_pure_extension_and_real_stale_revision_http_route(tmp_path: Path) -> None:
    """Real CreatorProjectStore.build() -> HTTP /playtest returns 400 for bad rev and 409 creator_version_stale."""
    pure_ext = tmp_path / "pure-ext"
    pure_ext.mkdir(parents=True)
    ext_manifest = {"id": "ext-only", "plugin_type": "content-pack", "ruleset_catalogs": ["packs/dnd2024"]}
    (pure_ext / "plugin.json").write_text(json.dumps(ext_manifest), encoding="utf-8")
    data_dir = tmp_path / "data"

    res_ext = prepare_snapshot(
        data_dir, pure_ext, ext_manifest, source_id="d" * 64, adventure_id="", language="en",
    )
    assert res_ext["ok"] is False
    assert res_ext["error_code"] == "playtest_no_adventure"
    assert not (data_dir / "creator_playtests").exists()

    store = CreatorProjectStore(tmp_path / "creator")
    created = store.create("alice", "Harbor Draft")
    pid = created["project"]["id"]
    rev1 = store.update(
        "alice", pid, expected_revision=created["project"]["revision"],
        files=_build_creator_files("harbor-draft", "user:harbor-draft", summary="v1"),
    )["project"]["revision"]
    # Edit again so rev1 becomes stale.
    store.update(
        "alice", pid, expected_revision=rev1,
        files=_build_creator_files("harbor-draft", "user:harbor-draft", summary="v2"),
    )

    install_calls = 0

    class _RealStoreApi:
        def prepare_creator_playtest(
            self, owner_id: str, project_id: str, *, expected_revision: int, adventure_id: str, language: str,
        ) -> dict[str, Any]:
            built = store.build(owner_id, project_id, expected_revision=expected_revision)
            return built

        async def install_plugin(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
            nonlocal install_calls
            install_calls += 1
            return {"ok": True}

    @web.middleware
    async def identity(request: web.Request, handler: Any) -> web.StreamResponse:
        request["owner_authenticated"] = True
        request["user_id"] = "alice"
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app["api"] = _RealStoreApi()
    register_creator(app)
    headers = {"X-TRPG-Confirm": "true"}

    async with TestClient(TestServer(app)) as client:
        # Missing / invalid expected_revision -> HTTP 400 (B3).
        for bad_body in ({}, {"expected_revision": "1"}, {"expected_revision": True}, {"expected_revision": -1}):
            resp_bad = await client.post(f"/api/creator/projects/{pid}/playtest", json=bad_body, headers=headers)
            assert resp_bad.status == 400, f"expected 400 for {bad_body}, got {resp_bad.status}"
            assert (await resp_bad.json())["error_code"] == "creator_request_rejected"

        # Stale expected_revision -> HTTP 409 creator_version_stale (B3).
        resp_stale = await client.post(
            f"/api/creator/projects/{pid}/playtest",
            json={"expected_revision": rev1, "adventure_id": "user:harbor-draft", "language": "en"},
            headers=headers,
        )
        assert resp_stale.status == 409
        body_stale = await resp_stale.json()
        assert body_stale["error_code"] == "creator_version_stale"
        assert install_calls == 0


def test_e04_missing_media_valid_media_and_symlink_before_resolve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Real content/handouts/note.json validates valid, missing, multi-adventure, traversal, and pre-resolve symlinks."""
    draft = tmp_path / "draft"
    pkg_ok = _copy_adventure(draft / "adventures", "quest-ok", "user:quest-ok")
    (pkg_ok / "assets").mkdir(parents=True, exist_ok=True)
    (pkg_ok / "assets" / "ok.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    _write_handout(pkg_ok, "note", "assets/ok.png")

    pkg_bad = _copy_adventure(draft / "adventures", "quest-bad", "user:quest-bad")
    _write_handout(pkg_bad, "note", "assets/missing-harbor.png")

    manifest = {
        "id": "media-pack",
        "plugin_type": "content-pack",
        "adventure_packages": ["adventures/quest-ok", "adventures/quest-bad"],
    }
    (draft / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    data_dir = tmp_path / "data"

    # Adventure #1 with valid asset succeeds.
    res_ok = prepare_snapshot(
        data_dir, draft, manifest, source_id="1" * 64, adventure_id="user:quest-ok", language="en",
    )
    assert res_ok["ok"] is True

    # Adventure #2 with missing asset fails closed when selected.
    res_missing = prepare_snapshot(
        data_dir, draft, manifest, source_id="2" * 64, adventure_id="user:quest-bad", language="en",
    )
    assert res_missing["ok"] is False
    assert res_missing["error_code"] == "playtest_missing_media"
    assert "assets/missing-harbor.png" in res_missing["missing_media"]
    assert not (data_dir / "creator_playtests" / ("2" * 64)).exists()

    # Traversal path rejected.
    _write_handout(pkg_bad, "note", "../outside.png")
    res_trav = prepare_snapshot(
        data_dir, draft, manifest, source_id="3" * 64, adventure_id="user:quest-bad", language="en",
    )
    assert res_trav["ok"] is False
    assert res_trav["error_code"] == "playtest_missing_media"

    # Intermediate directory symlink checked BEFORE resolve() (B2).
    real_is_symlink = Path.is_symlink

    def _fake_is_symlink(self: Path) -> bool:
        if self.name == "assets" and self.parent == pkg_ok:
            return True
        return real_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", _fake_is_symlink)
    res_sym = prepare_snapshot(
        data_dir, draft, manifest, source_id="4" * 64, adventure_id="user:quest-ok", language="en",
    )
    assert res_sym["ok"] is False
    assert res_sym["error_code"] == "playtest_missing_media"
    assert "assets/ok.png" in res_sym["missing_media"]


def test_e04_unisolated_mechanisms_blocked_through_real_plugin_host(tmp_path: Path) -> None:
    """Real PluginHost.validate_package rejects prebuilt_ui, rulebooks, mechanics, views, and near-miss keys (B1)."""
    host = _make_plugin_host(tmp_path)
    data_dir = tmp_path / "data"

    base_cases: list[tuple[str, dict[str, Any]]] = [
        ("declared_contributions", {"declared_contributions": [{"kind": "mechanics", "contribution_id": "m", "entry": "x.wasm", "sha256": "sha256:a"}]}),
        ("prebuilt_ui", {"prebuilt_ui": {"entrypoint": "ui/index.html", "assets": []}}),
        ("rulebooks", {"rulebooks": [{"id": "rb", "title": "Rules", "path": "docs/rb.md", "audience": "gm"}]}),
        ("ruleset_runtimes", {"ruleset_runtimes": [{"id": "ext:tide"}]}),
        ("lorebooks", {"lorebooks": ["lore/main.json"]}),
        ("mechanics_near_miss", {"mechanics": [{"id": "m"}]}),
        ("views_near_miss", {"views": [{"id": "v"}]}),
        ("contributions_near_miss", {"contributions": [{"id": "c"}]}),
        ("plugin_type", {"plugin_type": "ruleset-provider"}),
        ("hooks", {"hooks": ["on_round_end"]}),
        ("wasm_entry", {"wasm_entry": "mod.wasm"}),
        ("entrypoint", {"entrypoint": "main.py"}),
    ]

    for idx, (label, extra) in enumerate(base_cases):
        draft = tmp_path / f"draft-{idx}"
        _copy_adventure(draft / "adventures", "q1", "user:q1")
        _copy_adventure(draft / "adventures", "q2", "user:q2")
        if "prebuilt_ui" in extra:
            (draft / "ui").mkdir(parents=True, exist_ok=True)
            (draft / "ui" / "index.html").write_text("<h1>ui</h1>", encoding="utf-8")
        if "rulebooks" in extra:
            (draft / "docs").mkdir(parents=True, exist_ok=True)
            (draft / "docs" / "rb.md").write_text("# rules", encoding="utf-8")
        manifest: dict[str, Any] = {
            "schema_version": 1,
            "id": "unisolated-pack",
            "name": "Unisolated Pack",
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "default_locale": "en",
            "adventure_packages": ["adventures/q1", "adventures/q2"],
            **extra,
        }
        (draft / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        (draft / "config.schema.json").write_text('{"type":"object","properties":{}}', encoding="utf-8")

        try:
            res = host.validate_package(
                _zip_dir(draft),
                lambda directory, m: prepare_snapshot(
                    data_dir, directory, m, source_id="f" * 64, adventure_id="", language="en",
                ),
            )
            assert res["ok"] is False, f"{label} should be blocked, got {res}"
            assert res["error_code"] == "playtest_global_contributions", f"{label} wrong code: {res}"
        except (ContributionDeclarationError, ValueError) as exc:
            # Real PluginHost rejected the unisolated manifest before snapshot creation.
            assert label in {"declared_contributions", "plugin_type", "entrypoint"}, f"unexpected exc for {label}: {exc}"
        assert not (data_dir / "creator_playtests").exists(), f"{label} leaked snapshot dir"
