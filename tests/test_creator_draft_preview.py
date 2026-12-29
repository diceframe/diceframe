"""Creator Studio read-only static draft view preview regressions (W01-W03, W06)."""

from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.creator.projects import CreatorProjectStore
from src.webui.routes.creator import register_creator
from src.webui.services.view_projection import project_module_views
from tests.test_module_install_hardening import _make_api, _zip_payload

ROOT = Path(__file__).resolve().parents[1]
VIEWS_DEMO_DIR = ROOT / "plugins" / "examples" / "views-demo"


def _load_views_demo_files(*, charges: int = 2) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(VIEWS_DEMO_DIR.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(VIEWS_DEMO_DIR).as_posix()
        text = path.read_text(encoding="utf-8")
        if rel == "content/relics/sun_relic.json":
            record = json.loads(text)
            record["charges"] = charges
            text = json.dumps(record, ensure_ascii=False, indent=2)
        files[rel] = text
    return files


def _load_views_demo_bytes(*, charges: int = 2) -> dict[str, bytes]:
    return {
        rel: text.encode("utf-8")
        for rel, text in _load_views_demo_files(charges=charges).items()
    }


def _find_nodes(root: dict[str, Any], component: str) -> list[dict[str, Any]]:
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


def _meter_value(result: dict[str, Any]) -> tuple[int, int]:
    surfaces = result.get("surfaces") or []
    assert surfaces, f"expected projected surfaces, got: {result}"
    meters = _find_nodes(surfaces[0]["root"], "meter")
    assert meters, f"expected meter node in surface: {surfaces[0]}"
    return int(meters[0]["value"]), int(meters[0]["max"])


def _build_authed_creator_app(api: Any, *, user_id_box: list[str], authed_box: list[bool]) -> web.Application:
    @web.middleware
    async def identity(request: web.Request, handler: Any) -> web.StreamResponse:
        request["owner_authenticated"] = authed_box[0]
        request["user_id"] = user_id_box[0]
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app["api"] = api
    register_creator(app)
    return app


def _create_project_with_files(api_or_store: Any, owner_id: str, name: str, files: dict[str, str]) -> dict[str, Any]:
    if hasattr(api_or_store, "create_creator_project"):
        created = api_or_store.create_creator_project(owner_id, name)
        proj = created["project"]
        return api_or_store.update_creator_project(
            owner_id,
            proj["id"],
            expected_revision=proj["revision"],
            files=files,
        )["project"]
    created = api_or_store.create(owner_id, name)
    proj = created["project"]
    return api_or_store.update(
        owner_id,
        proj["id"],
        expected_revision=proj["revision"],
        files=files,
    )["project"]


@pytest.mark.asyncio
async def test_draft_preview_isolates_from_installed_same_id_module_and_tracks_revisions(tmp_path: Path) -> None:
    """W01/W02: same-ID installed module (3/3), Alice draft (2->1->2), Bob draft (0/3) stay isolated."""

    api, host, store = _make_api(tmp_path / "data")
    try:
        installed_zip = _zip_payload(_load_views_demo_bytes(charges=3), plugin_id="views-demo")
        installed = await api.import_module(installed_zip)
        assert installed.get("ok") is True, installed

        installed_before = api.module_views(
            "views-demo",
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert _meter_value(installed_before) == (3, 3)
        plugins_before = sorted(host.plugins.keys())

        alice_proj = _create_project_with_files(
            api, "alice", "Alice Relic", _load_views_demo_files(charges=2),
        )
        alice_id = alice_proj["id"]
        rev_init = alice_proj["revision"]

        bob_proj = _create_project_with_files(
            api, "bob", "Bob Relic", _load_views_demo_files(charges=0),
        )
        bob_id = bob_proj["id"]

        # 1. Alice sees her own 2/3 draft, never installed 3/3 or Bob's 0/3.
        alice_v1 = api.creator_project_views(
            "alice",
            alice_id,
            expected_revision=rev_init,
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert alice_v1["ok"] is True
        assert alice_v1["has_views"] is True
        assert alice_v1["revision"] == rev_init
        assert alice_v1["package_check_status"] == "passed"
        assert _meter_value(alice_v1) == (2, 3)
        assert alice_v1["surfaces"][0]["root"]["title"] == "遗物"
        assert any(r["record_id"] == "sun_relic" for r in alice_v1["records"])

        # Language switch changes display labels only, never charge mechanics.
        alice_en = api.creator_project_views(
            "alice",
            alice_id,
            expected_revision=rev_init,
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="en",
            viewer_role="owner",
        )
        assert alice_en["ok"] is True
        assert _meter_value(alice_en) == (2, 3)
        assert alice_en["surfaces"][0]["root"]["title"] == "Relic"

        # Bob sees his own 0/3 draft.
        bob_v1 = api.creator_project_views(
            "bob",
            bob_id,
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert bob_v1["ok"] is True
        assert _meter_value(bob_v1) == (0, 3)

        # 2. Save charges=1 -> preview updates to 1/3.
        updated_relic = json.loads(_load_views_demo_files(charges=1)["content/relics/sun_relic.json"])
        saved = api.update_creator_project(
            "alice",
            alice_id,
            expected_revision=rev_init,
            files={"content/relics/sun_relic.json": json.dumps(updated_relic, ensure_ascii=False, indent=2)},
        )
        rev_one = saved["project"]["revision"]
        alice_v2 = api.creator_project_views(
            "alice",
            alice_id,
            expected_revision=rev_one,
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert alice_v2["ok"] is True
        assert alice_v2["revision"] == rev_one
        assert _meter_value(alice_v2) == (1, 3)

        # 3. Undo -> preview restores 2/3.
        undone = api.undo_creator_project("alice", alice_id, expected_revision=rev_one)
        rev_undo = undone["project"]["revision"]
        alice_v3 = api.creator_project_views(
            "alice",
            alice_id,
            expected_revision=rev_undo,
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert alice_v3["ok"] is True
        assert alice_v3["revision"] == rev_undo
        assert _meter_value(alice_v3) == (2, 3)

        # 4. Preview never mutates installed modules or starts games.
        installed_after = api.module_views(
            "views-demo",
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert _meter_value(installed_after) == (3, 3)
        assert sorted(host.plugins.keys()) == plugins_before
    finally:
        store.close()


@pytest.mark.asyncio
async def test_draft_preview_route_rejects_unauthorized_stale_and_invalid_targets(tmp_path: Path) -> None:
    """W03: owner isolation, unauthenticated 401, stale revision 409, invalid revision 400, missing target, bad template."""

    api, _host, store = _make_api(tmp_path / "data")
    try:
        alice_proj = _create_project_with_files(
            api, "alice", "Alice Relic", _load_views_demo_files(charges=2),
        )
        project_id = alice_proj["id"]
        rev0 = alice_proj["revision"]

        user_box = ["alice"]
        authed_box = [True]
        app = _build_authed_creator_app(api, user_id_box=user_box, authed_box=authed_box)

        async with TestClient(TestServer(app)) as client:
            # Unauthenticated -> 401
            authed_box[0] = False
            unauth = await client.get(f"/api/creator/projects/{project_id}/views")
            assert unauth.status == 401

            # Different user -> 404 (no data leak)
            authed_box[0] = True
            user_box[0] = "bob"
            forbidden = await client.get(f"/api/creator/projects/{project_id}/views")
            assert forbidden.status == 404
            forbidden_body = await forbidden.json()
            assert forbidden_body["ok"] is False
            assert "sun_relic" not in json.dumps(forbidden_body)

            # Invalid expected_revision (non-digits and non-ASCII digits) -> 400
            user_box[0] = "alice"
            bad_rev = await client.get(f"/api/creator/projects/{project_id}/views?expected_revision=abc")
            assert bad_rev.status == 400
            unicode_rev = await client.get(f"/api/creator/projects/{project_id}/views", params={"expected_revision": "²"})
            assert unicode_rev.status == 400

            # Invalid viewer_role -> 400
            bad_role_resp = await client.get(
                f"/api/creator/projects/{project_id}/views",
                params={"expected_revision": rev0, "viewer_role": "superadmin"},
            )
            assert bad_role_resp.status == 400
            bad_role_body = await bad_role_resp.json()
            assert bad_role_body["error_code"] == "creator_request_rejected"

            # Stale expected_revision -> 409
            stale_rev = await client.get(f"/api/creator/projects/{project_id}/views?expected_revision={rev0 + 5}")
            assert stale_rev.status == 409
            stale_body = await stale_rev.json()
            assert stale_body["error_code"] == "creator_version_stale"

            # Missing explicit target -> ok=False, surfaces=[], view_target_missing diagnostic, no fallback
            missing = await client.get(
                f"/api/creator/projects/{project_id}/views?expected_revision={rev0}"
                "&target_kind=pack:views-demo:relic&target_id=ghost_relic"
            )
            assert missing.status == 200
            missing_body = await missing.json()
            assert missing_body["ok"] is False
            assert missing_body["surfaces"] == []
            assert any(d.get("code") == "view_target_missing" for d in missing_body["diagnostics"])

            # Bad template -> ok=False, view_template_invalid, no temp path leak
            bad_files = _load_views_demo_files(charges=2)
            bad_manifest = json.loads(bad_files["plugin.json"])
            bad_manifest["declared_contributions"][1]["templates"]["relic_entry"] = {
                "component": "script_injection_unknown",
            }
            updated = api.update_creator_project(
                "alice",
                project_id,
                expected_revision=rev0,
                files={"plugin.json": json.dumps(bad_manifest, ensure_ascii=False, indent=2)},
            )
            rev1 = updated["project"]["revision"]
            bad_tpl = await client.get(f"/api/creator/projects/{project_id}/views?expected_revision={rev1}")
            assert bad_tpl.status == 200
            bad_body = await bad_tpl.json()
            assert bad_body["ok"] is False
            assert bad_body["surfaces"] == []
            assert any(d.get("code") == "view_template_invalid" for d in bad_body["diagnostics"])
            dumped = json.dumps(bad_body)
            assert "df_creator_draft_preview_" not in dumped
            assert str(tmp_path) not in dumped
    finally:
        store.close()


@pytest.mark.asyncio
async def test_draft_preview_rejects_file_directory_collision_without_changing_the_draft(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    base_files = _load_views_demo_files()
    source_file = "notes.md"
    child_file = "notes.md/chapter.md"
    conflicting_files = {**base_files, source_file: "Notes", child_file: "Chapter"}
    try:
        project = _create_project_with_files(api, "alice", "Notes collision", conflicting_files)
        app = _build_authed_creator_app(api, user_id_box=["alice"], authed_box=[True])
        path = f"/api/creator/projects/{project['id']}/views"
        async with TestClient(TestServer(app)) as client:
            response = await client.get(path, params={"expected_revision": project["revision"], "language": "en"})
            assert response.status == 200
            body = await response.json()
            assert body["ok"] is False
            assert body["surfaces"] == []
            diagnostic = next(item for item in body["diagnostics"] if item["code"] == "draft_path_conflict")
            assert diagnostic["path"] == source_file
            assert source_file in diagnostic["detail"]
            assert "file" in diagnostic["detail"] and "directory" in diagnostic["detail"]
            assert "df_creator_draft_preview_" not in json.dumps(body)

            saved = api.read_creator_project("alice", project["id"])["project"]
            assert saved["revision"] == project["revision"]
            assert saved["digest"] == project["digest"]
            assert saved["files"] == conflicting_files

            for remaining_file, removed_file in ((source_file, child_file), (child_file, source_file)):
                saved = api.update_creator_project(
                    "alice", project["id"], expected_revision=saved["revision"],
                    files={remaining_file: conflicting_files[remaining_file]}, remove=[removed_file],
                )["project"]
                recovered = await client.get(path, params={"expected_revision": saved["revision"]})
                assert recovered.status == 200
                recovered_body = await recovered.json()
                assert recovered_body["ok"] is True
                assert _meter_value(recovered_body) == (2, 3)
    finally:
        store.close()


@pytest.mark.parametrize("other_first", [True, False])
def test_draft_preview_reports_record_paths_for_disjoint_kinds_with_shared_ids(tmp_path: Path, other_first: bool) -> None:
    from src.webui.services.creator_draft_preview import preview_creator_draft_views

    files = _load_views_demo_files()
    relic_path = "content/relics/nested/renamed.json"
    other_path = "content/other/sun_relic.json"
    files[relic_path] = files.pop("content/relics/sun_relic.json")
    files[other_path] = files[relic_path]
    manifest = json.loads(files["plugin.json"])
    relic, views = manifest["declared_contributions"]
    other = {**relic, "contribution_id": "others", "content_kind": "other", "directory": "content/other"}
    manifest["declared_contributions"] = [other, relic, views] if other_first else [relic, other, views]
    files["plugin.json"] = json.dumps(manifest)

    store = CreatorProjectStore(tmp_path / "creator_projects.json", package_checker=None)
    project = _create_project_with_files(store, "alice", "Shared IDs", files)
    preview = preview_creator_draft_views(store, "alice", project["id"], project_views=project_module_views)
    assert preview["ok"] is True
    assert {
        (row["target_kind"], row["record_id"]): row["source_path"] for row in preview["records"]
    } == {("pack:views-demo:relic", "sun_relic"): relic_path, ("pack:views-demo:other", "sun_relic"): other_path}


def test_draft_preview_marks_unchecked_when_package_checker_absent_and_handles_plain_project(tmp_path: Path) -> None:
    """W03: missing package_checker never reports host deep-check passed; plain projects keep summary."""

    from src.webui.services.creator_draft_preview import preview_creator_draft_views

    store = CreatorProjectStore(tmp_path / "creator_projects.json", package_checker=None)
    relic_proj = _create_project_with_files(
        store, "alice", "Relic Unchecked", _load_views_demo_files(charges=2),
    )
    res = preview_creator_draft_views(
        store,
        "alice",
        relic_proj["id"],
        project_views=project_module_views,
        expected_revision=relic_proj["revision"],
        target_kind="pack:views-demo:relic",
        target_id="sun_relic",
        language="zh-CN",
    )
    assert res["ok"] is True
    assert res["package_check"] is None
    assert res["package_check_status"] == "unchecked"
    assert _meter_value(res) == (2, 3)

    # Server-side role trimming: player viewer drops unauthorized buttons
    player_res = preview_creator_draft_views(
        store,
        "alice",
        relic_proj["id"],
        project_views=project_module_views,
        expected_revision=relic_proj["revision"],
        target_kind="pack:views-demo:relic",
        target_id="sun_relic",
        language="zh-CN",
        viewer_role="player",
    )
    assert player_res["ok"] is True
    assert player_res["viewer_role"] == "player"
    assert _find_nodes(player_res["surfaces"][0]["root"], "button") == []

    # Plain project without views returns summary cleanly
    plain_manifest = {
        "schema_version": 1,
        "id": "plain-pack",
        "name": "Plain Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "description": "No views here",
        "contributes": {},
    }
    plain_proj = _create_project_with_files(
        store,
        "alice",
        "Plain Pack",
        {"plugin.json": json.dumps(plain_manifest), "config.schema.json": "{}"},
    )
    plain_res = preview_creator_draft_views(
        store,
        "alice",
        plain_proj["id"],
        project_views=project_module_views,
        expected_revision=plain_proj["revision"],
    )
    assert plain_res["ok"] is True
    assert plain_res["has_views"] is False
    assert plain_res["surfaces"] == []
    assert isinstance(plain_res["preview"], dict)
    assert plain_res["preview"]["name"] == "Plain Pack"


@pytest.mark.asyncio
async def test_draft_preview_matches_exported_archive_unpacked_and_isolated_install(tmp_path: Path) -> None:
    """W06: save charges=1, export same revision, verify archive, unpacked projection, and isolated install all show 1/3."""

    api, _host, store = _make_api(tmp_path / "author_env")
    isolated_api, _isolated_host, isolated_store = _make_api(tmp_path / "isolated_install_env")
    try:
        proj = _create_project_with_files(
            api, "alice", "Export Consistency", _load_views_demo_files(charges=2),
        )
        project_id = proj["id"]
        rev0 = proj["revision"]

        saved = api.update_creator_project(
            "alice",
            project_id,
            expected_revision=rev0,
            files={"content/relics/sun_relic.json": _load_views_demo_files(charges=1)["content/relics/sun_relic.json"]},
        )
        rev1 = saved["project"]["revision"]

        draft_res = api.creator_project_views(
            "alice",
            project_id,
            expected_revision=rev1,
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert draft_res["ok"] is True
        assert _meter_value(draft_res) == (1, 3)

        # Build archive from the exact same revision
        built = api.build_creator_project("alice", project_id, expected_revision=rev1)
        assert built["ok"] is True
        archive_bytes = built["payload"]

        # Unpack exported archive and verify content record + unpacked projection match 1/3
        unpack_dir = tmp_path / "unpacked"
        with zipfile.ZipFile(BytesIO(archive_bytes)) as zf:
            zf.extractall(unpack_dir)
        unpacked_root = unpack_dir / "views-demo" if (unpack_dir / "views-demo").is_dir() else unpack_dir
        unpacked_relic = json.loads((unpacked_root / "content" / "relics" / "sun_relic.json").read_text(encoding="utf-8"))
        assert unpacked_relic["charges"] == 1

        from types import SimpleNamespace
        from src.content_modules.custom_kinds import parse_content_contributions

        unpacked_manifest = json.loads((unpacked_root / "plugin.json").read_text(encoding="utf-8"))
        unpacked_custom = parse_content_contributions(unpacked_manifest, directory=unpacked_root)
        assert unpacked_custom.blockers == ()

        class _UnpackedResources:
            def runtime(self, module_id: str) -> Any:
                assert module_id == "views-demo"
                return SimpleNamespace(manifest=unpacked_manifest, directory=unpacked_root)

            def content_kinds(self, module_id: str) -> Any:
                assert module_id == "views-demo"
                return unpacked_custom

        unpacked_views = project_module_views(
            _UnpackedResources(),
            "views-demo",
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert unpacked_views["ok"] is True
        assert _meter_value(unpacked_views) == (1, 3)

        # Install into a completely isolated host environment (no adventure required)
        installed = await isolated_api.import_module(archive_bytes)
        assert installed.get("ok") is True, installed

        installed_views = isolated_api.module_views(
            "views-demo",
            target_kind="pack:views-demo:relic",
            target_id="sun_relic",
            language="zh-CN",
            viewer_role="owner",
        )
        assert installed_views["ok"] is True
        assert _meter_value(installed_views) == (1, 3)
        assert installed_views["surfaces"][0]["root"]["title"] == draft_res["surfaces"][0]["root"]["title"]
    finally:
        isolated_store.close()
        store.close()


def test_draft_preview_adversarial_target_id_without_kind_role_fail_closed_and_bad_paths(tmp_path: Path) -> None:
    """Adversarial: target_id without target_kind never falls back; unknown role fails closed to player; bad paths rejected."""

    from src.webui.services.creator_draft_preview import _safe_relative_path, preview_creator_draft_views

    store = CreatorProjectStore(tmp_path / "adversarial.json", package_checker=None)
    proj = _create_project_with_files(store, "alice", "Adversarial", _load_views_demo_files(charges=2))

    # 1. Explicit target_id without target_kind must report view_target_missing, never fall back to first record.
    missing_kind = preview_creator_draft_views(
        store,
        "alice",
        proj["id"],
        project_views=project_module_views,
        expected_revision=proj["revision"],
        target_id="ghost_relic",
        language="zh-CN",
    )
    assert missing_kind["ok"] is False
    assert missing_kind["surfaces"] == []
    assert any(d.get("code") == "view_target_missing" for d in missing_kind["diagnostics"])

    # 2. Unknown viewer_role passed directly to service fails closed to lowest privilege ('player'), never 'owner'.
    bad_role = preview_creator_draft_views(
        store,
        "alice",
        proj["id"],
        project_views=project_module_views,
        expected_revision=proj["revision"],
        target_kind="pack:views-demo:relic",
        target_id="sun_relic",
        viewer_role="superadmin",
    )
    assert bad_role["ok"] is True
    assert bad_role["viewer_role"] == "player"
    assert _find_nodes(bad_role["surfaces"][0]["root"], "button") == []

    # 3. Malicious, Windows-invalid, and reserved device relative paths are rejected before disk materialization.
    for bad in (
        "../escape.json",
        "/abs/path.json",
        "a\x00b.json",
        "a\x01b.json",
        "a\nb.json",
        "content/relics/sun.json.",
        "C:/win.json",
        "a//b.json",
        "content/<bad>.json",
        'content/"quote".json',
        "content/pipe|name.json",
        "content/ask?.json",
        "content/star*.json",
        "CON",
        "prn.txt",
        "content/AUX.json",
        "nul/sub.json",
        "content/COM1.json",
        "content/lpt9.tar.gz",
    ):
        with pytest.raises(ValueError, match="draft_path_invalid"):
            _safe_relative_path(bad)


def test_draft_preview_rejects_windows_reserved_case_collisions_and_oserror(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P1-1: reserved names, case-colliding files, and OSError return structured ok=False without leaking temp paths."""

    from src.webui.services.creator_draft_preview import preview_creator_draft_views

    store = CreatorProjectStore(tmp_path / "p1_paths.json", package_checker=None)
    base_files = _load_views_demo_files(charges=2)

    # 1. Windows reserved device name fails with structured draft_path_invalid, not OSError/500.
    reserved_proj = _create_project_with_files(
        store, "alice", "Reserved Name", {**base_files, "content/CON.json": "{}"},
    )
    reserved_res = preview_creator_draft_views(
        store, "alice", reserved_proj["id"], project_views=project_module_views,
    )
    assert reserved_res["ok"] is False
    assert reserved_res["surfaces"] == []
    assert any(d.get("code") == "draft_path_invalid" for d in reserved_res["diagnostics"])
    assert "df_creator_draft_preview_" not in json.dumps(reserved_res)

    # 2. Case-colliding file paths fail with draft_path_conflict instead of silently overwriting.
    collision_proj = _create_project_with_files(
        store,
        "alice",
        "Case Collision",
        {**base_files, "notes/Readme.md": "upper", "notes/readme.md": "lower"},
    )
    collision_res = preview_creator_draft_views(
        store, "alice", collision_proj["id"], project_views=project_module_views, language="en",
    )
    assert collision_res["ok"] is False
    assert collision_res["surfaces"] == []
    diag = next(item for item in collision_res["diagnostics"] if item["code"] == "draft_path_conflict")
    assert diag["path"].lower() == "notes/readme.md"
    assert "case" in diag["detail"].lower()
    assert "df_creator_draft_preview_" not in json.dumps(collision_res)

    # 3. Unexpected OSError during materialization returns structured draft_io_error with sanitized temp path.
    clean_proj = _create_project_with_files(store, "alice", "IO Failure", base_files)

    def _boom(self: Path, data: bytes) -> int:
        raise OSError(22, "Invalid argument", str(self))

    monkeypatch.setattr(Path, "write_bytes", _boom)
    io_res = preview_creator_draft_views(
        store, "alice", clean_proj["id"], project_views=project_module_views,
    )
    assert io_res["ok"] is False
    assert io_res["surfaces"] == []
    assert any(d.get("code") == "draft_io_error" for d in io_res["diagnostics"])
    dumped = json.dumps(io_res)
    assert "df_creator_draft_preview_" not in dumped
    assert str(tmp_path) not in dumped


def test_draft_preview_enforces_package_limits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resource limit branches return structured diagnostics instead of unhandled errors."""

    import src.webui.services.creator_draft_preview as mod

    store = CreatorProjectStore(tmp_path / "limits.json", package_checker=None)
    files = _load_views_demo_files(charges=2)
    proj = _create_project_with_files(store, "alice", "Limits", files)

    with monkeypatch.context() as mp:
        mp.setattr(mod, "MAX_PLUGIN_ARCHIVE_FILES", 1)
        res = mod.preview_creator_draft_views(store, "alice", proj["id"], project_views=project_module_views)
        assert res["ok"] is False
        assert any(d.get("code") == "draft_file_count_exceeded" for d in res["diagnostics"])

    with monkeypatch.context() as mp:
        mp.setattr(mod, "MAX_PLUGIN_FILE_BYTES", 8)
        res = mod.preview_creator_draft_views(store, "alice", proj["id"], project_views=project_module_views)
        assert res["ok"] is False
        assert any(d.get("code") == "draft_file_too_large" for d in res["diagnostics"])

    with monkeypatch.context() as mp:
        mp.setattr(mod, "MAX_PLUGIN_UNPACKED_BYTES", 64)
        res = mod.preview_creator_draft_views(store, "alice", proj["id"], project_views=project_module_views)
        assert res["ok"] is False
        assert any(d.get("code") == "draft_total_bytes_exceeded" for d in res["diagnostics"])


def test_draft_preview_mixed_custom_content_and_builtin_target_kind_view(tmp_path: Path) -> None:
    """P1-2: custom records + builtin target_kind view does not fall back to mismatched custom record."""

    from src.webui.services.creator_draft_preview import _DraftModuleResources, preview_creator_draft_views

    files = _load_views_demo_files(charges=2)
    manifest = json.loads(files["plugin.json"])
    manifest["contributes"] = {"lorebooks": ["lorebooks/*.json"]}
    manifest["declared_contributions"][1]["templates"]["lore_entry"] = {
        "component": "card",
        "title": {"$ref": "record.name"},
        "children": [
            {"component": "text", "text": {"$ref": "record.description"}},
        ],
    }
    manifest["declared_contributions"][1]["views"] = [
        {
            "view_id": "demo.lore_entry",
            "surface": "compendium_entry",
            "target": {"kind": "lorebook"},
            "template": "lore_entry",
        },
    ]
    files["plugin.json"] = json.dumps(manifest, ensure_ascii=False, indent=2)
    files["lorebooks/codex.json"] = json.dumps(
        {
            "id": "ancient_codex",
            "name": "Ancient Codex",
            "description": "Builtin lorebook record",
            "entries": [],
        },
        ensure_ascii=False,
        indent=2,
    )

    store = CreatorProjectStore(tmp_path / "mixed.json", package_checker=None)
    proj = _create_project_with_files(store, "alice", "Mixed Builtin View", files)

    res = preview_creator_draft_views(
        store,
        "alice",
        proj["id"],
        project_views=project_module_views,
        expected_revision=proj["revision"],
        language="en",
    )
    assert res["ok"] is True
    assert res["has_views"] is True
    assert res["selected_target"] is None
    assert any(r["record_id"] == "sun_relic" for r in res["records"])
    assert len(res["surfaces"]) == 1
    assert res["surfaces"][0]["target"]["kind"] == "lorebook"
    assert res["surfaces"][0]["root"]["title"] == "Ancient Codex"
    texts = _find_nodes(res["surfaces"][0]["root"], "text")
    assert any(node.get("text") == "Builtin lorebook record" for node in texts)

    # Verify _DraftModuleResources caches its catalog instance.
    from src.content_modules.custom_kinds import parse_content_contributions

    res_dir = tmp_path / "cached_catalog"
    res_dir.mkdir()
    (res_dir / "lorebooks").mkdir()
    (res_dir / "lorebooks" / "codex.json").write_text(files["lorebooks/codex.json"], encoding="utf-8")
    custom = parse_content_contributions(manifest, directory=res_dir)
    adapter = _DraftModuleResources(manifest["id"], manifest, res_dir, custom)
    assert adapter.catalog(manifest["id"]) is adapter.catalog(manifest["id"])


def test_draft_preview_without_views_still_returns_custom_records(tmp_path: Path) -> None:
    """Draft with custom content_kind records but no views returns has_views=False and keeps records."""

    from src.webui.services.creator_draft_preview import preview_creator_draft_views

    files = _load_views_demo_files(charges=2)
    manifest = json.loads(files["plugin.json"])
    manifest["declared_contributions"] = [
        entry for entry in manifest["declared_contributions"] if entry.get("kind") != "views"
    ]
    files["plugin.json"] = json.dumps(manifest, ensure_ascii=False, indent=2)

    store = CreatorProjectStore(tmp_path / "no_views_custom.json", package_checker=None)
    proj = _create_project_with_files(store, "alice", "Custom No Views", files)
    res = preview_creator_draft_views(
        store,
        "alice",
        proj["id"],
        project_views=project_module_views,
        expected_revision=proj["revision"],
    )
    assert res["ok"] is True
    assert res["has_views"] is False
    assert res["surfaces"] == []
    assert len(res["records"]) == 1
    assert res["records"][0]["record_id"] == "sun_relic"
    assert isinstance(res["preview"], dict)
