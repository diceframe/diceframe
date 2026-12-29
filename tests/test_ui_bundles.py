"""Tests for decoupled Frontend UI Bundle hot-update and local-edit protection."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import zipfile

from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.webui.routes.pages import register_pages
from src.webui.routes.ui_bundles import UI_BUNDLE_MANAGER_KEY, register_ui_bundles
from src.webui.services.ui_bundles import UI_API_CONTRACT_VERSION, UiBundleManager


def _make_bundle_zip(
    bundle_id: str,
    version: str,
    *,
    index_html: str = "<!doctype html><title>Bundle</title>",
    api_contract_version: int = UI_API_CONTRACT_VERSION,
    min_app_version: str = "",
    extra_files: dict[str, bytes] | None = None,
    tamper_checksum: bool = False,
) -> bytes:
    manifest = {
        "id": bundle_id,
        "version": version,
        "api_contract_version": api_contract_version,
        "source": "official",
    }
    if min_app_version:
        manifest["min_app_version"] = min_app_version
    files: dict[str, bytes] = {
        "index.html": index_html.encode("utf-8"),
        "assets/app-123.js": b"console.log('ok');",
        "ui-manifest.json": json.dumps(manifest).encode("utf-8"),
    }
    if extra_files:
        files.update(extra_files)
    sums = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    if tamper_checksum:
        sums["index.html"] = "0" * 64
    files["sha256sums.json"] = json.dumps(sums).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, content in files.items():
            zf.writestr(rel, content)
    return buf.getvalue()


async def _make_client(tmp_path: Path) -> tuple[TestClient, UiBundleManager, Path]:
    builtin_v2 = tmp_path / "static-v2"
    builtin_v3 = tmp_path / "static-v3"
    (builtin_v3 / "assets").mkdir(parents=True)
    builtin_v2.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<!doctype html><title>Builtin V3</title>", encoding="utf-8")
    (builtin_v3 / "assets" / "index-builtin.js").write_text("window.__v='builtin';", encoding="utf-8")

    data_dir = tmp_path / "data"
    manager = UiBundleManager(data_dir, builtin_v3)

    app = web.Application()
    app["static_v2_dir"] = builtin_v2
    app[UI_BUNDLE_MANAGER_KEY] = manager
    register_pages(app)
    register_ui_bundles(app)

    client = TestClient(TestServer(app))
    await client.start_server()
    return client, manager, builtin_v3


@pytest.mark.asyncio
async def test_hot_install_and_serve_without_restart(tmp_path: Path) -> None:
    client, _mgr, _builtin = await _make_client(tmp_path)
    try:
        # Initially serves builtin static-v3
        r0 = await client.get("/v3-preview/")
        assert r0.status == 200
        assert "Builtin V3" in await r0.text()

        # Upload bundle 3.1.0
        form = FormData()
        form.add_field("file", _make_bundle_zip("ui-3.1.0", "3.1.0", index_html="<title>Hot 3.1.0</title>"), filename="ui-3.1.0.zip")
        r_install = await client.post("/api/system/ui-bundle/install", data=form, headers={"X-TRPG-Confirm": "true"})
        assert r_install.status == 200
        payload = await r_install.json()
        assert payload["ok"] is True
        assert payload["active_id"] == "ui-3.1.0"

        # Immediately serves new bundle on next request (zero restart!)
        r1 = await client.get("/v3-preview/")
        assert r1.status == 200
        assert "Hot 3.1.0" in await r1.text()

        # Rollback restores builtin cleanly
        r_rb = await client.post("/api/system/ui-bundle/rollback", headers={"X-TRPG-Confirm": "true"})
        assert r_rb.status == 200
        r2 = await client.get("/v3-preview/")
        assert "Builtin V3" in await r2.text()
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_local_ai_modification_detected_and_backed_up(tmp_path: Path) -> None:
    client, manager, _builtin = await _make_client(tmp_path)
    try:
        # Install clean 3.1.0
        form1 = FormData()
        form1.add_field("file", _make_bundle_zip("ui-3.1.0", "3.1.0", index_html="<title>Clean 3.1.0</title>"), filename="ui-3.1.0.zip")
        assert (await client.post("/api/system/ui-bundle/install", data=form1, headers={"X-TRPG-Confirm": "true"})).status == 200

        # Simulate user / AI editing the active bundle locally
        active_index = manager.resolve_active_dir() / "index.html"
        active_index.write_text("<title>My AI Custom UI</title>", encoding="utf-8")
        (manager.resolve_active_dir() / "custom-ai-notes.txt").write_text("tweaked", encoding="utf-8")

        # Status must report dirty modifications
        st = await (await client.get("/api/system/ui-bundle/status")).json()
        assert st["modification_check"]["dirty"] is True
        assert "index.html" in st["modification_check"]["modified_files"]
        assert "custom-ai-notes.txt" in st["modification_check"]["added_files"]

        # Installing 3.2.0 without on_conflict MUST fail closed with 409
        form2 = FormData()
        form2.add_field("file", _make_bundle_zip("ui-3.2.0", "3.2.0", index_html="<title>Official 3.2.0</title>"), filename="ui-3.2.0.zip")
        r_conflict = await client.post("/api/system/ui-bundle/install", data=form2, headers={"X-TRPG-Confirm": "true"})
        assert r_conflict.status == 409
        conflict_data = await r_conflict.json()
        assert conflict_data["error_code"] == "LOCAL_MODIFICATIONS_DETECTED"
        assert "index.html" in conflict_data["modification_check"]["modified_files"]

        # Installing with on_conflict=backup_and_replace snapshots custom UI & activates 3.2.0
        form3 = FormData()
        form3.add_field("on_conflict", "backup_and_replace")
        form3.add_field("file", _make_bundle_zip("ui-3.2.0", "3.2.0", index_html="<title>Official 3.2.0</title>"), filename="ui-3.2.0.zip")
        r_ok = await client.post("/api/system/ui-bundle/install", data=form3, headers={"X-TRPG-Confirm": "true"})
        assert r_ok.status == 200
        ok_data = await r_ok.json()
        backup_id = ok_data["backup_id"]
        assert backup_id and backup_id.startswith("custom-backup-")
        assert "Official 3.2.0" in await (await client.get("/v3-preview/")).text()

        # User can switch right back to their AI-customized backup!
        r_back = await client.post(
            "/api/system/ui-bundle/activate",
            json={"bundle_id": backup_id},
            headers={"X-TRPG-Confirm": "true"},
        )
        assert r_back.status == 200
        assert "My AI Custom UI" in await (await client.get("/v3-preview/")).text()
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_rejects_incompatible_contract_and_path_traversal(tmp_path: Path) -> None:
    client, _mgr, _builtin = await _make_client(tmp_path)
    try:
        # Incompatible API contract version -> 409
        form_bad_ver = FormData()
        form_bad_ver.add_field(
            "file",
            _make_bundle_zip("ui-9.0.0", "9.0.0", api_contract_version=UI_API_CONTRACT_VERSION + 5),
            filename="ui-9.0.0.zip",
        )
        r_ver = await client.post("/api/system/ui-bundle/install", data=form_bad_ver, headers={"X-TRPG-Confirm": "true"})
        assert r_ver.status == 409
        assert (await r_ver.json())["error_code"] == "INCOMPATIBLE_API_CONTRACT"

        # Path traversal entry -> 400
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../escape.txt", "evil")
            zf.writestr("index.html", "hi")
        form_evil = FormData()
        form_evil.add_field("file", buf.getvalue(), filename="evil.zip")
        r_evil = await client.post("/api/system/ui-bundle/install", data=form_evil, headers={"X-TRPG-Confirm": "true"})
        assert r_evil.status == 400
        assert (await r_evil.json())["error_code"] == "UNSAFE_ARCHIVE_ENTRY"

        # Tampered checksum -> 400
        form_tamper = FormData()
        form_tamper.add_field("file", _make_bundle_zip("ui-tamper", "1.0.0", tamper_checksum=True), filename="tamper.zip")
        r_tamper = await client.post("/api/system/ui-bundle/install", data=form_tamper, headers={"X-TRPG-Confirm": "true"})
        assert r_tamper.status == 400
        assert (await r_tamper.json())["error_code"] == "CHECKSUM_MISMATCH"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_remote_ui_check_download_and_conflict_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from types import SimpleNamespace
    from src.webui.routes.ui_bundles import UI_BUNDLE_REMOTE_KEY
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v2 = tmp_path / "static-v2"
    builtin_v3 = tmp_path / "static-v3"
    builtin_v2.mkdir(parents=True)
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin</title>", encoding="utf-8")

    manager = UiBundleManager(tmp_path / "data", builtin_v3)
    zip_320 = _make_bundle_zip("ui-3.2.0", "3.2.0", index_html="<title>Remote 3.2.0</title>")

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.2.0",
                "name": "UI v3.2.0",
                "body": "- Crisp update",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.2.0",
                "published_at": "2026-12-14T00:00:00Z",
                "prerelease": False,
                "assets": [
                    {
                        "name": "DiceFrame-ui-v3.2.0.zip",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.2.0.zip",
                        "size": len(zip_320),
                    }
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    class FakeMirrors:
        async def download_to_file(self, url, dest, *, max_bytes, on_progress=None, resolve=False):
            Path(dest).write_bytes(zip_320)
            if on_progress:
                on_progress(len(zip_320), len(zip_320))
            return SimpleNamespace(ok=True, mirror_name="TestMirror", error="")

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
        mirrors=lambda: FakeMirrors(),
    )

    app = web.Application()
    app["static_v2_dir"] = builtin_v2
    app[UI_BUNDLE_MANAGER_KEY] = manager
    app[UI_BUNDLE_REMOTE_KEY] = remote
    register_pages(app)
    register_ui_bundles(app)

    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        # Install 3.1.0 then locally modify it so remote 3.2.0 triggers conflict staging
        manager.install_zip(_make_bundle_zip("ui-3.1.0", "3.1.0", index_html="<title>Local 3.1.0</title>"))
        (manager.resolve_active_dir() / "index.html").write_text("<title>AI Edited 3.1.0</title>", encoding="utf-8")

        chk = await (await client.get("/api/system/ui-bundle/check")).json()
        assert chk["ok"] is True
        assert chk["update_available"] is True
        assert chk["latest_version"] == "3.2.0"
        assert chk["has_local_modifications"] is True

        dl = await (await client.post("/api/system/ui-bundle/download", json={}, headers={"X-TRPG-Confirm": "true"})).json()
        assert dl["ok"] is True

        # Wait briefly for background download task to hit conflict state
        for _ in range(30):
            st = await (await client.get("/api/system/ui-bundle/status")).json()
            if st["remote_download"]["state"] in {"conflict", "done", "failed"}:
                break
            await asyncio.sleep(0.05)

        assert st["remote_download"]["state"] == "conflict"
        assert st["remote_download"]["needs_conflict_confirm"] is True

        # Confirm backup & apply staged without redownloading
        applied = await (
            await client.post("/api/system/ui-bundle/apply-staged", json={"on_conflict": "backup_and_replace"}, headers={"X-TRPG-Confirm": "true"})
        ).json()
        assert applied["ok"] is True
        assert applied["active_id"] == "ui-3.2.0"
        assert applied["backup_id"] and applied["backup_id"].startswith("custom-backup-")
        assert "Remote 3.2.0" in await (await client.get("/v3-preview/")).text()
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_silent_auto_sync_applies_clean_and_pauses_on_dirty_signature(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin</title>", encoding="utf-8")

    manager = UiBundleManager(tmp_path / "data", builtin_v3)
    zip_320 = _make_bundle_zip("ui-3.2.0", "3.2.0", index_html="<title>Silent 3.2.0</title>")
    zip_330 = _make_bundle_zip("ui-3.3.0", "3.3.0", index_html="<title>Silent 3.3.0</title>")
    current_payload = {"tag": "ui-v3.2.0", "zip": zip_320}
    download_calls = 0

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": current_payload["tag"],
                "name": current_payload["tag"],
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases",
                "published_at": "2026-12-20T00:00:00Z",
                "prerelease": False,
                "assets": [
                    {
                        "name": f"DiceFrame-{current_payload['tag']}.zip",
                        "browser_download_url": f"https://example.invalid/DiceFrame-{current_payload['tag']}.zip",
                        "size": len(current_payload["zip"]),
                    }
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    class FakeMirrors:
        async def download_to_file(self, url, dest, *, max_bytes, on_progress=None, resolve=False):
            nonlocal download_calls
            download_calls += 1
            Path(dest).write_bytes(current_payload["zip"])
            if on_progress:
                on_progress(len(current_payload["zip"]), len(current_payload["zip"]))
            return SimpleNamespace(ok=True, mirror_name="TestMirror", error="")

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
        mirrors=lambda: FakeMirrors(),
    )

    # 1. Clean active bundle -> silently downloaded & force-applied immediately
    outcome = await remote.auto_sync_once()
    assert outcome == "applied"
    assert manager.status()["active_id"] == "ui-3.2.0"
    assert remote.download_status()["auto_applied"] is True
    assert "Silent 3.2.0" in (manager.resolve_active_dir() / "index.html").read_text(encoding="utf-8")

    # 2. User edits local file -> signature mismatch -> pauses & stages without overwriting
    (manager.resolve_active_dir() / "index.html").write_text("<title>User Custom</title>", encoding="utf-8")
    current_payload["tag"] = "ui-v3.3.0"
    current_payload["zip"] = zip_330

    outcome2 = await remote.auto_sync_once()
    assert outcome2 == "conflict"
    assert manager.status()["active_id"] == "ui-3.2.0"
    assert "User Custom" in (manager.resolve_active_dir() / "index.html").read_text(encoding="utf-8")
    dl_status = remote.download_status()
    assert dl_status["needs_conflict_confirm"] is True
    assert "index.html" in (dl_status["modification_report"] or {}).get("modified_files", [])

    # 3. Repeated sync for same dirty release does NOT redownload staged archive
    calls_before = download_calls
    assert await remote.auto_sync_once() == "conflict"
    assert download_calls == calls_before


@pytest.mark.asyncio
async def test_silent_auto_sync_network_failure_and_incompatible_contract(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin</title>", encoding="utf-8")

    manager = UiBundleManager(tmp_path / "data", builtin_v3)
    zip_future = _make_bundle_zip("ui-9.0.0", "9.0.0", api_contract_version=UI_API_CONTRACT_VERSION + 3)
    mode = {"fail_download": True}

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v9.0.0",
                "name": "UI v9.0.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases",
                "published_at": "2026-12-20T00:00:00Z",
                "prerelease": False,
                "assets": [
                    {
                        "name": "DiceFrame-ui-v9.0.0.zip",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v9.0.0.zip",
                        "size": len(zip_future),
                    }
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    class FakeMirrors:
        async def download_to_file(self, url, dest, *, max_bytes, on_progress=None, resolve=False):
            if mode["fail_download"]:
                return SimpleNamespace(ok=False, mirror_name="TestMirror", error="network timeout")
            Path(dest).write_bytes(zip_future)
            return SimpleNamespace(ok=True, mirror_name="TestMirror", error="")

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
        mirrors=lambda: FakeMirrors(),
    )

    # Network failure during silent sync returns retryable_error and stays quiet (state=idle)
    assert await remote.auto_sync_once() == "retryable_error"
    st = remote.download_status()
    assert st["state"] == "idle"
    assert st["error"] == ""
    assert "network timeout" in st["last_auto_error"]

    # Incompatible API contract returns incompatible and is remembered so future polls skip it
    mode["fail_download"] = False
    assert await remote.auto_sync_once() == "incompatible"
    assert await remote.auto_sync_once() == "incompatible"


@pytest.mark.asyncio
async def test_remote_ui_bundle_rejects_truncated_download(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin</title>", encoding="utf-8")

    manager = UiBundleManager(tmp_path / "data", builtin_v3)
    full_zip = _make_bundle_zip("ui-3.2.0", "3.2.0", index_html="<title>Remote 3.2.0</title>")
    truncated = full_zip[:-10]

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.2.0",
                "name": "UI v3.2.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases",
                "published_at": "2026-12-14T00:00:00Z",
                "prerelease": False,
                "assets": [{
                    "name": "DiceFrame-ui-v3.2.0.zip",
                    "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.2.0.zip",
                    "size": len(full_zip),
                }],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    class FakeMirrors:
        async def download_to_file(self, url, dest, *, max_bytes, on_progress=None, resolve=False):
            Path(dest).write_bytes(truncated)
            if on_progress:
                on_progress(len(truncated), len(full_zip))
            return SimpleNamespace(ok=True, mirror_name="TestMirror", error="")

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
        mirrors=lambda: FakeMirrors(),
    )
    await remote.start_download()
    await remote._task
    status = remote.download_status()
    assert status["state"] == "failed"
    assert "size mismatch" in status["error"].lower()
    assert manager.status()["active_id"] in {"", None, "builtin"}


@pytest.mark.asyncio
async def test_root_serves_v3_default_and_legacy_route_injects_sunset_banner(tmp_path: Path) -> None:
    builtin_v2 = tmp_path / "static-v2"
    builtin_v3 = tmp_path / "static-v3"
    (builtin_v2 / "assets").mkdir(parents=True)
    (builtin_v3 / "assets").mkdir(parents=True)
    (builtin_v2 / "index.html").write_text("<!doctype html><html><body><div id='app'>V2</div></body></html>", encoding="utf-8")
    (builtin_v3 / "index.html").write_text("<!doctype html><html><body><div id='app'>V3 Default</div></body></html>", encoding="utf-8")
    (builtin_v3 / "assets" / "app-v3.js").write_text("console.log('v3');", encoding="utf-8")

    manager = UiBundleManager(tmp_path / "data", builtin_v3)
    app = web.Application()
    app["static_v2_dir"] = builtin_v2
    app[UI_BUNDLE_MANAGER_KEY] = manager
    register_pages(app)
    register_ui_bundles(app)

    async with TestClient(TestServer(app)) as client:
        # Root and /player and /login default to V3
        for path in ("/", "/player", "/login"):
            resp = await client.get(path)
            assert resp.status == 200
            assert "V3 Default" in await resp.text()
            assert resp.headers["Cache-Control"] == "no-cache"

        # Root /assets/* serves V3 immutable hashed assets and blocks traversal
        asset_resp = await client.get("/assets/app-v3.js")
        assert asset_resp.status == 200
        assert asset_resp.headers["Cache-Control"] == "public, max-age=31536000, immutable"
        assert "console.log('v3')" in await asset_resp.text()
        assert (await client.get("/assets/..%2Findex.html")).status in (403, 404)

        # Hot-installing a bundle immediately updates / as well as /v3-preview/
        form = FormData()
        form.add_field("file", _make_bundle_zip("ui-3.5.0", "3.5.0", index_html="<title>Hot Root 3.5</title>"), filename="ui-3.5.0.zip")
        assert (await client.post("/api/system/ui-bundle/install", data=form, headers={"X-TRPG-Confirm": "true"})).status == 200
        assert "Hot Root 3.5" in await (await client.get("/")).text()

        # /legacy redirects to /legacy/
        redir = await client.get("/legacy", allow_redirects=False)
        assert redir.status == 302
        assert redir.headers["Location"] == "/legacy/"

        # /legacy/ serves frozen V2 with non-dismissible sunset banner (zh & en)
        legacy_zh = await client.get("/legacy/", headers={"Accept-Language": "zh-CN,zh;q=0.9"})
        assert legacy_zh.status == 200
        body_zh = await legacy_zh.text()
        assert "df-legacy-sunset-bar" in body_zh
        assert 'href="/"' in body_zh
        assert "切回新版 V3" in body_zh
        assert "<div id='app'>V2</div>" in body_zh

        legacy_en = await client.get("/legacy/", headers={"Accept-Language": "en-US,en;q=0.9"})
        assert legacy_en.status == 200
        body_en = await legacy_en.text()
        assert "Switch back to V3" in body_en


@pytest.mark.asyncio
async def test_root_falls_back_to_v2_when_static_v3_is_absent(tmp_path: Path) -> None:
    builtin_v2 = tmp_path / "static-v2"
    builtin_v2.mkdir(parents=True)
    (builtin_v2 / "index.html").write_text("<!doctype html><body>V2 Fallback</body>", encoding="utf-8")

    app = web.Application()
    app["static_v2_dir"] = builtin_v2
    register_pages(app)

    async with TestClient(TestServer(app)) as client:
        resp = await client.get("/")
        assert resp.status == 200
        assert "V2 Fallback" in await resp.text()


def test_app_upgrade_resets_and_removes_clean_external_bundle(tmp_path: Path) -> None:
    from scripts import build_ui_bundle

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    build_ui_bundle.write_builtin_manifest(builtin_v3)
    data_dir = tmp_path / "data"

    old = UiBundleManager(data_dir, builtin_v3, app_version="5.0.1")
    assert old.reconcile_app_version() == "unchanged"
    old.install_zip(_make_bundle_zip("ui-3.1.0", "3.1.0", index_html="<title>Old UI</title>"))
    assert old.status()["active_id"] == "ui-3.1.0"

    upgraded = UiBundleManager(data_dir, builtin_v3, app_version="5.0.2")
    assert upgraded.reconcile_app_version() == "reset_to_builtin"
    status = upgraded.status()
    assert status["active_id"] == "builtin"
    assert status["previous_id"] == "builtin"
    assert "Builtin V3" in (upgraded.resolve_active_dir() / "index.html").read_text(encoding="utf-8")
    assert all(item["id"] != "ui-3.1.0" for item in status["bundles"])
    assert not (data_dir / "ui_bundles" / "ui-3.1.0").exists()

    restart = UiBundleManager(data_dir, builtin_v3, app_version="5.0.2")
    assert restart.reconcile_app_version() == "unchanged"
    restart.install_zip(_make_bundle_zip("ui-3.1.5", "3.1.5", index_html="<title>Older UI</title>"))
    again = UiBundleManager(data_dir, builtin_v3, app_version="5.0.2")
    assert again.reconcile_app_version() == "unchanged"
    assert again.status()["active_id"] == "ui-3.1.5"

    next_upgrade = UiBundleManager(data_dir, builtin_v3, app_version="5.0.3")
    assert next_upgrade.reconcile_app_version() == "reset_to_builtin"
    assert next_upgrade.status()["active_id"] == "builtin"
    assert not (data_dir / "ui_bundles" / "ui-3.1.5").exists()


def test_app_upgrade_preserves_modified_external_bundle_for_manual_use(tmp_path: Path) -> None:
    from scripts import build_ui_bundle

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    build_ui_bundle.write_builtin_manifest(builtin_v3)
    data_dir = tmp_path / "data"

    old = UiBundleManager(data_dir, builtin_v3, app_version="5.0.1")
    old.install_zip(_make_bundle_zip("ui-3.1.0", "3.1.0", index_html="<title>Old UI</title>"))
    (old.resolve_active_dir() / "index.html").write_text("<title>My Custom UI</title>", encoding="utf-8")

    upgraded = UiBundleManager(data_dir, builtin_v3, app_version="5.0.2")
    assert upgraded.reconcile_app_version() == "reset_to_builtin"
    status = upgraded.status()
    assert status["active_id"] == "builtin"
    assert status["previous_id"] == "ui-3.1.0"
    assert (data_dir / "ui_bundles" / "ui-3.1.0").is_dir()
    assert any(item["id"] == "ui-3.1.0" for item in status["bundles"])

    restart = UiBundleManager(data_dir, builtin_v3, app_version="5.0.2")
    assert restart.reconcile_app_version() == "unchanged"
    restart.activate("ui-3.1.0")
    assert "My Custom UI" in (restart.resolve_active_dir() / "index.html").read_text(encoding="utf-8")

    next_upgrade = UiBundleManager(data_dir, builtin_v3, app_version="5.0.3")
    assert next_upgrade.reconcile_app_version() == "reset_to_builtin"
    assert next_upgrade.status()["active_id"] == "builtin"
    assert (data_dir / "ui_bundles" / "ui-3.1.0").is_dir()


def test_prune_old_bundles_keeps_active_previous_and_custom_backups(tmp_path: Path) -> None:
    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    data_dir = tmp_path / "data"
    manager = UiBundleManager(data_dir, builtin_v3, app_version="5.0.2")

    manager.install_zip(_make_bundle_zip("ui-3.1.0", "3.1.0"))
    manager.install_zip(_make_bundle_zip("ui-3.2.0", "3.2.0"))
    latest = manager.install_zip(_make_bundle_zip("ui-3.3.0", "3.3.0"))
    assert latest["active_id"] == "ui-3.3.0"
    assert latest["previous_id"] == "ui-3.2.0"
    ids = {item["id"] for item in latest["bundles"]}
    assert ids == {"builtin", "ui-3.2.0", "ui-3.3.0"}
    assert not (data_dir / "ui_bundles" / "ui-3.1.0").exists()

    (manager.resolve_active_dir() / "index.html").write_text("<title>Edited 3.3.0</title>", encoding="utf-8")
    installed = manager.install_zip(
        _make_bundle_zip("ui-3.4.0", "3.4.0"), on_conflict="backup_and_replace",
    )
    backup_id = installed["backup_id"]
    assert backup_id and backup_id.startswith("custom-backup-")
    status = manager.status()
    assert status["active_id"] == "ui-3.4.0"
    assert any(item["id"] == backup_id for item in status["bundles"])
    assert any(item["id"] == "ui-3.3.0" for item in status["bundles"])
    assert all(item["id"] != "ui-3.2.0" for item in status["bundles"])


def test_legacy_pointer_without_app_version_resets_external_bundle(tmp_path: Path) -> None:
    from scripts import build_ui_bundle

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    build_ui_bundle.write_builtin_manifest(builtin_v3)
    data_dir = tmp_path / "data"

    legacy = UiBundleManager(data_dir, builtin_v3)
    legacy.install_zip(_make_bundle_zip("ui-3.1.0", "3.1.0", index_html="<title>Old UI</title>"))
    pointer_path = data_dir / "ui_bundles" / "active.json"
    pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
    pointer.pop("app_version", None)
    pointer_path.write_text(json.dumps(pointer), encoding="utf-8")

    upgraded = UiBundleManager(data_dir, builtin_v3, app_version="5.0.2")
    assert upgraded.reconcile_app_version() == "reset_to_builtin"
    assert upgraded.status()["active_id"] == "builtin"
    assert upgraded.status()["previous_id"] == "builtin"
    assert not (data_dir / "ui_bundles" / "ui-3.1.0").exists()


def test_builtin_manifest_uses_single_package_version(tmp_path: Path) -> None:
    from scripts import build_ui_bundle
    from src.webui.services.ui_bundles import UI_API_CONTRACT_VERSION

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    manifest_path = build_ui_bundle.write_builtin_manifest(builtin_v3)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    package_version = build_ui_bundle.package_ui_version()

    assert manifest == {
        "id": "builtin",
        "version": package_version,
        "api_contract_version": UI_API_CONTRACT_VERSION,
        "source": "builtin",
    }
    assert build_ui_bundle.API_CONTRACT_VERSION == UI_API_CONTRACT_VERSION
    package_json = json.loads((Path(__file__).resolve().parent.parent / "frontend-v3" / "package.json").read_text(encoding="utf-8"))
    assert int(package_json["ui_api_contract_version"]) == UI_API_CONTRACT_VERSION
    assert build_ui_bundle.package_min_app_version() == str(package_json["ui_min_app_version"])
    assert build_ui_bundle.resolve_ui_version(package_version) == package_version
    with pytest.raises(SystemExit):
        build_ui_bundle.resolve_ui_version("9.9.9")

    manager = UiBundleManager(tmp_path / "data", builtin_v3)
    assert manager.status()["active_version"] == package_version


@pytest.mark.asyncio
async def test_remote_update_does_not_downgrade_newer_builtin_manifest(tmp_path: Path) -> None:
    from scripts import build_ui_bundle
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    build_ui_bundle.write_builtin_manifest(builtin_v3)
    manager = UiBundleManager(tmp_path / "data", builtin_v3)

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.1.0",
                "name": "UI v3.1.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.1.0",
                "published_at": "2026-12-20T00:00:00Z",
                "prerelease": False,
                "assets": [{
                    "name": "DiceFrame-ui-v3.1.0.zip",
                    "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.1.0.zip",
                    "size": 1,
                }],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
    )
    result = await remote.check_update(include_prerelease=False)
    assert result["current_version"] == build_ui_bundle.package_ui_version()
    assert result["update_available"] is False


@pytest.mark.asyncio
async def test_remote_update_does_not_redownload_bundle_already_installed_locally(tmp_path: Path) -> None:
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    # Legacy builtin without a manifest falls back to 3.0.0, while ui-3.1.0 is already on disk.
    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    manager = UiBundleManager(tmp_path / "data", builtin_v3)
    manager.install_zip(_make_bundle_zip("ui-3.1.0", "3.1.0", index_html="<title>UI 3.1.0</title>"))
    manager.activate("builtin")
    assert manager.status()["active_id"] == "builtin"

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.1.0",
                "name": "UI v3.1.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.1.0",
                "published_at": "2026-12-20T00:00:00Z",
                "prerelease": False,
                "assets": [{
                    "name": "DiceFrame-ui-v3.1.0.zip",
                    "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.1.0.zip",
                    "size": 1,
                }],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
    )
    result = await remote.check_update(include_prerelease=False)
    assert result["latest_version"] == "3.1.0"
    assert result["update_available"] is False


def test_app_upgrade_keeps_external_bundle_newer_than_builtin(tmp_path: Path) -> None:
    from scripts import build_ui_bundle

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    build_ui_bundle.write_builtin_manifest(builtin_v3)
    data_dir = tmp_path / "data"
    builtin_parts = build_ui_bundle.package_ui_version().split(".")
    newer_version = ".".join([*builtin_parts[:-1], str(int(builtin_parts[-1]) + 1)])
    newer_id = f"ui-{newer_version}"

    previous = UiBundleManager(data_dir, builtin_v3, app_version="5.0.2")
    previous.install_zip(_make_bundle_zip(newer_id, newer_version, index_html="<title>Newer UI</title>"))
    assert previous.status()["active_id"] == newer_id

    upgraded = UiBundleManager(data_dir, builtin_v3, app_version="5.0.3")
    assert upgraded.reconcile_app_version() == "kept_external"
    assert upgraded.status()["active_id"] == newer_id
    assert "Newer UI" in (upgraded.resolve_active_dir() / "index.html").read_text(encoding="utf-8")

    restart = UiBundleManager(data_dir, builtin_v3, app_version="5.0.3")
    assert restart.reconcile_app_version() == "unchanged"
    assert restart.status()["active_id"] == newer_id


def test_bundle_manifest_carries_min_app_version(tmp_path: Path) -> None:
    from scripts import build_ui_bundle

    static_dir = tmp_path / "static-v3"
    static_dir.mkdir(parents=True)
    (static_dir / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    out = tmp_path / "ui.zip"
    original_static = build_ui_bundle.STATIC_V3
    build_ui_bundle.STATIC_V3 = static_dir
    try:
        build_ui_bundle.build_bundle("3.4.0", out, min_app_version="5.0.6")
    finally:
        build_ui_bundle.STATIC_V3 = original_static
    with zipfile.ZipFile(out) as zf:
        manifest = json.loads(zf.read("ui-manifest.json").decode("utf-8"))
    assert manifest["min_app_version"] == "5.0.6"
    assert manifest["api_contract_version"] == UI_API_CONTRACT_VERSION


def test_install_rejects_bundle_requiring_newer_app(tmp_path: Path) -> None:
    from src.webui.services.ui_bundles import UiBundleError

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    manager = UiBundleManager(tmp_path / "data", builtin_v3, app_version="5.0.5")
    payload = _make_bundle_zip("ui-3.4.0", "3.4.0", min_app_version="5.0.6")
    with pytest.raises(UiBundleError) as excinfo:
        manager.install_zip(payload)
    assert excinfo.value.code == "HOST_VERSION_TOO_OLD"
    assert excinfo.value.details["min_app_version"] == "5.0.6"

    ok_manager = UiBundleManager(tmp_path / "data-ok", builtin_v3, app_version="5.0.6")
    assert ok_manager.install_zip(payload)["installed_version"] == "3.4.0"


@pytest.mark.asyncio
async def test_remote_update_skips_bundle_requiring_newer_app(tmp_path: Path) -> None:
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    manager = UiBundleManager(tmp_path / "data", builtin_v3, app_version="5.0.5")

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.4.0",
                "name": "UI v3.4.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.4.0",
                "published_at": "2026-12-24T00:00:00Z",
                "prerelease": False,
                "assets": [
                    {
                        "name": "DiceFrame-ui-v3.4.0.zip",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.0.zip",
                        "size": 1,
                    },
                    {
                        "name": "DiceFrame-ui-v3.4.0.manifest.json",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.0.manifest.json",
                        "size": 1,
                    },
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    async def fake_fetch_text(url: str) -> str:
        return json.dumps({
            "id": "ui-3.4.0",
            "version": "3.4.0",
            "api_contract_version": UI_API_CONTRACT_VERSION,
            "source": "official",
            "min_app_version": "5.0.6",
        })

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
    )
    remote._fetch_text_with_fallback = fake_fetch_text  # type: ignore[method-assign]
    result = await remote.check_update(include_prerelease=False)
    assert result["latest_version"] == "3.4.0"
    assert result["min_app_version"] == "5.0.6"
    assert result["host_supports_bundle"] is False
    assert result["update_available"] is False


@pytest.mark.parametrize(
    ("minimum", "current", "expected"),
    [
        ("5.0.5", "5.0.5-beta.1", False),
        ("5.0.5-beta.1", "5.0.5", True),
        ("5.0.5-beta.2", "5.0.5-beta.1", False),
        ("5.0.5-beta.1", "5.0.5-beta.2", True),
        ("5.0.5-rc.1", "5.0.5-beta.2", False),
        ("5.0.5-beta.2", "5.0.5-rc.1", True),
        ("5.0.5-rc.1", "5.0.5-rc.2", True),
        ("5.0.5-rc.2", "5.0.5-rc.1", False),
        ("5.0.5", "5.0.6", True),
        ("5.0.6", "5.0.5", False),
        ("5.0.5", "", False),
        ("", "", True),
    ],
)
def test_supports_min_app_version_prerelease_matrix(
    tmp_path: Path, minimum: str, current: str, expected: bool,
) -> None:
    manager = UiBundleManager(tmp_path / "data", tmp_path / "builtin", app_version=current)
    assert manager.supports_min_app_version(minimum) is expected


@pytest.mark.asyncio
async def test_backup_only_does_not_hide_official_release_update(tmp_path: Path) -> None:
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    manager = UiBundleManager(tmp_path / "data", builtin_v3)
    backup = tmp_path / "data" / "ui_bundles" / "custom-backup-3.1.0"
    backup.mkdir(parents=True)
    (backup / "index.html").write_text("<title>My Modified UI</title>", encoding="utf-8")
    (backup / "ui-manifest.json").write_text(json.dumps({
        "id": "custom-backup-3.1.0", "version": "3.1.0", "source": "backup",
        "api_contract_version": UI_API_CONTRACT_VERSION,
    }), encoding="utf-8")

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.1.0",
                "name": "UI v3.1.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.1.0",
                "published_at": "2026-12-20T00:00:00Z",
                "prerelease": False,
                "assets": [{
                    "name": "DiceFrame-ui-v3.1.0.zip",
                    "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.1.0.zip",
                    "size": 1,
                }],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
    )
    result = await remote.check_update(include_prerelease=False)
    assert result["latest_version"] == "3.1.0"
    assert result["update_available"] is True


def test_host_downgrade_resets_and_rejects_incompatible_bundle(tmp_path: Path) -> None:
    from scripts import build_ui_bundle
    from src.webui.services.ui_bundles import UiBundleError

    builtin_v3 = tmp_path / "static-v3"
    builtin_v3.mkdir(parents=True)
    (builtin_v3 / "index.html").write_text("<title>Builtin V3</title>", encoding="utf-8")
    build_ui_bundle.write_builtin_manifest(builtin_v3)
    data_dir = tmp_path / "data"

    newer_host = UiBundleManager(data_dir, builtin_v3, app_version="5.1.0")
    newer_host.install_zip(_make_bundle_zip(
        "ui-3.4.0", "3.4.0", index_html="<title>UI 3.4.0</title>", min_app_version="5.1.0",
    ))
    assert newer_host.status()["active_id"] == "ui-3.4.0"
    # A local modification on the incompatible bundle must be preserved.
    (data_dir / "ui_bundles" / "ui-3.4.0" / "index.html").write_text(
        "<title>My UI 3.4.0</title>", encoding="utf-8",
    )

    downgraded = UiBundleManager(data_dir, builtin_v3, app_version="5.0.5")
    # Before reconcile, serving already fails safe to the built-in bundle.
    assert downgraded.resolve_active_dir() == builtin_v3
    assert downgraded.reconcile_app_version() == "reset_to_builtin"
    status = downgraded.status()
    assert status["active_id"] == "builtin"
    assert status["previous_id"] == "ui-3.4.0"
    assert downgraded.resolve_active_dir() == builtin_v3
    assert (data_dir / "ui_bundles" / "ui-3.4.0" / "index.html").read_text(encoding="utf-8") == (
        "<title>My UI 3.4.0</title>"
    )
    with pytest.raises(UiBundleError) as excinfo:
        downgraded.activate("ui-3.4.0")
    assert excinfo.value.code == "HOST_VERSION_TOO_OLD"
    assert downgraded.status()["active_id"] == "builtin"
    # Rolling back to an incompatible previous bundle falls back to builtin.
    downgraded.rollback()
    assert downgraded.status()["active_id"] == "builtin"
    assert downgraded.resolve_active_dir() == builtin_v3


def _write_builtin_version(builtin_dir: Path, version: str, *, title: str | None = None) -> None:
    builtin_dir.mkdir(parents=True, exist_ok=True)
    (builtin_dir / "index.html").write_text(
        f"<title>{title or f'Builtin {version}'}</title>", encoding="utf-8",
    )
    (builtin_dir / "ui-manifest.json").write_text(
        json.dumps({
            "id": "builtin",
            "version": version,
            "api_contract_version": UI_API_CONTRACT_VERSION,
            "source": "builtin",
        }, indent=2),
        encoding="utf-8",
    )


def test_same_app_version_builtin_upgrade_resets_older_clean_external_bundle(tmp_path: Path) -> None:
    builtin_v3 = tmp_path / "static-v3"
    data_dir = tmp_path / "data"
    _write_builtin_version(builtin_v3, "3.3.0")

    before = UiBundleManager(data_dir, builtin_v3, app_version="5.0.6")
    before.install_zip(_make_bundle_zip("ui-3.3.1", "3.3.1", index_html="<title>External 3.3.1</title>"))
    assert before.status()["active_id"] == "ui-3.3.1"

    # Rebuilding static-v3 to 3.3.2 without bumping app_version must switch back to builtin.
    _write_builtin_version(builtin_v3, "3.3.2")
    rebuilt = UiBundleManager(data_dir, builtin_v3, app_version="5.0.6")
    assert rebuilt.reconcile_app_version() == "reset_to_builtin"
    status = rebuilt.status()
    assert status["active_id"] == "builtin"
    assert status["previous_id"] == "builtin"
    assert "Builtin 3.3.2" in (rebuilt.resolve_active_dir() / "index.html").read_text(encoding="utf-8")
    assert not (data_dir / "ui_bundles" / "ui-3.3.1").exists()

    # Subsequent same-version restarts keep an explicit manual choice.
    restart = UiBundleManager(data_dir, builtin_v3, app_version="5.0.6")
    assert restart.reconcile_app_version() == "unchanged"
    restart.install_zip(_make_bundle_zip("ui-3.3.1", "3.3.1", index_html="<title>Manual 3.3.1</title>"))
    again = UiBundleManager(data_dir, builtin_v3, app_version="5.0.6")
    assert again.reconcile_app_version() == "unchanged"
    assert again.status()["active_id"] == "ui-3.3.1"


def test_same_app_version_builtin_upgrade_preserves_modified_and_newer_bundles(tmp_path: Path) -> None:
    # 1. Locally modified older external bundle is preserved in previous_id instead of deleted.
    builtin_a = tmp_path / "a" / "static-v3"
    data_a = tmp_path / "a" / "data"
    _write_builtin_version(builtin_a, "3.3.0")
    mgr_a = UiBundleManager(data_a, builtin_a, app_version="5.0.6")
    mgr_a.install_zip(_make_bundle_zip("ui-3.3.1", "3.3.1", index_html="<title>External 3.3.1</title>"))
    (mgr_a.resolve_active_dir() / "index.html").write_text("<title>My Edited 3.3.1</title>", encoding="utf-8")

    _write_builtin_version(builtin_a, "3.3.2")
    rebuilt_a = UiBundleManager(data_a, builtin_a, app_version="5.0.6")
    assert rebuilt_a.reconcile_app_version() == "reset_to_builtin"
    assert rebuilt_a.status()["active_id"] == "builtin"
    assert rebuilt_a.status()["previous_id"] == "ui-3.3.1"
    assert (data_a / "ui_bundles" / "ui-3.3.1" / "index.html").read_text(encoding="utf-8") == "<title>My Edited 3.3.1</title>"

    # 2. Newer external bundle is kept and never downgraded when builtin advances to an older version.
    builtin_b = tmp_path / "b" / "static-v3"
    data_b = tmp_path / "b" / "data"
    _write_builtin_version(builtin_b, "3.3.0")
    mgr_b = UiBundleManager(data_b, builtin_b, app_version="5.0.6")
    mgr_b.install_zip(_make_bundle_zip("ui-3.4.0", "3.4.0", index_html="<title>External 3.4.0</title>"))

    _write_builtin_version(builtin_b, "3.3.2")
    rebuilt_b = UiBundleManager(data_b, builtin_b, app_version="5.0.6")
    assert rebuilt_b.reconcile_app_version() == "kept_external"
    assert rebuilt_b.status()["active_id"] == "ui-3.4.0"
    restart_b = UiBundleManager(data_b, builtin_b, app_version="5.0.6")
    assert restart_b.reconcile_app_version() == "unchanged"
    assert restart_b.status()["active_id"] == "ui-3.4.0"


def test_legacy_pointer_without_builtin_version_resets_only_clean_stale_official(tmp_path: Path) -> None:
    # Clean stale official bundle with legacy active.json (no builtin_version) resets to builtin.
    builtin_a = tmp_path / "a" / "static-v3"
    data_a = tmp_path / "a" / "data"
    _write_builtin_version(builtin_a, "3.3.0")
    mgr_a = UiBundleManager(data_a, builtin_a, app_version="5.0.6")
    mgr_a.install_zip(_make_bundle_zip("ui-3.3.1", "3.3.1", index_html="<title>External 3.3.1</title>"))
    pointer_a = data_a / "ui_bundles" / "active.json"
    raw_a = json.loads(pointer_a.read_text(encoding="utf-8"))
    raw_a.pop("builtin_version", None)
    pointer_a.write_text(json.dumps(raw_a), encoding="utf-8")

    _write_builtin_version(builtin_a, "3.3.2")
    upgraded_a = UiBundleManager(data_a, builtin_a, app_version="5.0.6")
    assert upgraded_a.reconcile_app_version() == "reset_to_builtin"
    assert upgraded_a.status()["active_id"] == "builtin"
    assert upgraded_a.status()["previous_id"] == "ui-3.3.1"
    assert upgraded_a.rollback()["active_id"] == "ui-3.3.1"
    assert json.loads(pointer_a.read_text(encoding="utf-8"))["builtin_version"] == "3.3.2"

    # Dirty bundle under legacy pointer without builtin_version is not silently overwritten.
    builtin_b = tmp_path / "b" / "static-v3"
    data_b = tmp_path / "b" / "data"
    _write_builtin_version(builtin_b, "3.3.0")
    mgr_b = UiBundleManager(data_b, builtin_b, app_version="5.0.6")
    mgr_b.install_zip(_make_bundle_zip("ui-3.3.1", "3.3.1", index_html="<title>External 3.3.1</title>"))
    (mgr_b.resolve_active_dir() / "index.html").write_text("<title>Local Mod</title>", encoding="utf-8")
    pointer_b = data_b / "ui_bundles" / "active.json"
    raw_b = json.loads(pointer_b.read_text(encoding="utf-8"))
    raw_b.pop("builtin_version", None)
    pointer_b.write_text(json.dumps(raw_b), encoding="utf-8")

    _write_builtin_version(builtin_b, "3.3.2")
    upgraded_b = UiBundleManager(data_b, builtin_b, app_version="5.0.6")
    assert upgraded_b.reconcile_app_version() == "unchanged"
    assert upgraded_b.status()["active_id"] == "ui-3.3.1"
    # Backfilling builtin_version ensures a subsequent built-in advance is detected.
    assert json.loads(pointer_b.read_text(encoding="utf-8"))["builtin_version"] == "3.3.2"

    _write_builtin_version(builtin_b, "3.3.3")
    next_b = UiBundleManager(data_b, builtin_b, app_version="5.0.6")
    assert next_b.reconcile_app_version() == "reset_to_builtin"
    assert next_b.status()["active_id"] == "builtin"
    assert next_b.status()["previous_id"] == "ui-3.3.1"
    assert (data_b / "ui_bundles" / "ui-3.3.1" / "index.html").read_text(encoding="utf-8") == "<title>Local Mod</title>"


def test_reconcile_uses_semver_ordering_for_prerelease_ui_versions(tmp_path: Path) -> None:
    builtin_v3 = tmp_path / "static-v3"
    data_dir = tmp_path / "data"
    _write_builtin_version(builtin_v3, "3.3.2-beta.1")

    mgr = UiBundleManager(data_dir, builtin_v3, app_version="5.0.6")
    mgr.install_zip(_make_bundle_zip("ui-3.3.2-beta.2", "3.3.2-beta.2", index_html="<title>Beta 2</title>"))
    assert mgr.status()["active_id"] == "ui-3.3.2-beta.2"

    # Promoting built-in from 3.3.2-beta.1 to stable 3.3.2 must supersede 3.3.2-beta.2.
    _write_builtin_version(builtin_v3, "3.3.2")
    stable = UiBundleManager(data_dir, builtin_v3, app_version="5.0.6")
    assert stable.reconcile_app_version() == "reset_to_builtin"
    assert stable.status()["active_id"] == "builtin"
    assert not (data_dir / "ui_bundles" / "ui-3.3.2-beta.2").exists()


@pytest.fixture
def startup_ui(tmp_path: Path) -> UiBundleManager:
    manager = UiBundleManager(tmp_path / "data", tmp_path / "static-v3", app_version="5.0.6")
    _write_builtin_version(manager.builtin_dir, "3.3.0")
    manager.install_zip(_make_bundle_zip("ui-old", "3.3.1"))
    _write_builtin_version(manager.builtin_dir, "3.3.2")
    return manager


def _legacy_pointer(manager: UiBundleManager) -> None:
    path = manager.bundles_root / "active.json"
    data = json.loads(path.read_text())
    del data["builtin_version"]
    path.write_text(json.dumps(data))


@pytest.mark.parametrize("host", ["5.0.6", "5.0.7"])
def test_legacy_manual_rollback_keeps_both_slots(startup_ui: UiBundleManager, host: str) -> None:
    m = startup_ui
    m.install_zip(_make_bundle_zip("ui-new", "3.4.0"))
    m.rollback()
    _legacy_pointer(m)
    m = UiBundleManager(m.bundles_root.parent, m.builtin_dir, app_version=host)
    assert m.reconcile_app_version() == "unchanged"
    assert m.status()["active_id"] == "ui-old"
    assert m.rollback()["active_id"] == "ui-new"


@pytest.mark.parametrize("failure", ["missing", "contract", "version", "host", "empty"])
def test_unusable_builtin_defers_switch_until_repaired(startup_ui: UiBundleManager, failure: str) -> None:
    m = startup_ui
    path = m.builtin_dir / "ui-manifest.json"
    manifest = json.loads(path.read_text())
    if failure == "missing":
        (m.builtin_dir / "index.html").unlink()
    elif failure == "empty":
        (m.builtin_dir / "index.html").write_bytes(b"")
    elif failure == "contract":
        manifest["api_contract_version"] = UI_API_CONTRACT_VERSION + 1
    elif failure == "host":
        manifest["min_app_version"] = "9.0.0"
    else:
        manifest["version"] = "9.bad"
    path.write_text(json.dumps(manifest))
    assert m.reconcile_app_version() == "unchanged"
    assert m.resolve_active_dir().name == "ui-old"
    _write_builtin_version(m.builtin_dir, "3.3.2")
    assert m.reconcile_app_version() == "reset_to_builtin"


@pytest.mark.parametrize("failure", ["hash", "replace", "backfill", "read"])
def test_startup_io_failure_keeps_working_bundle(
    startup_ui: UiBundleManager, failure: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    m = startup_ui
    path = m.bundles_root / "active.json"
    if failure in {"hash", "backfill"}:
        _legacy_pointer(m)
    if failure == "backfill":
        _write_builtin_version(m.builtin_dir, "3.3.0")
    before = path.read_bytes()

    def locked(*args, **kwargs):
        raise PermissionError("busy")

    with monkeypatch.context() as patch:
        if failure == "hash":
            patch.setattr("src.webui.services.ui_bundles._sha256_file", locked)
        elif failure == "read":
            patch.setattr(Path, "read_text", locked)
        else:
            patch.setattr(Path, "replace", locked)
        assert m.reconcile_app_version() == "unchanged"
    assert path.read_bytes() == before
    assert m.resolve_active_dir().name == "ui-old"
    assert not list(m.bundles_root.glob("*.tmp"))


def test_ui_build_metadata_does_not_affect_precedence(startup_ui: UiBundleManager) -> None:
    m = startup_ui
    _write_builtin_version(m.builtin_dir, "3.3.2+build.5")
    assert m.reconcile_app_version() == "reset_to_builtin"
    m.install_zip(_make_bundle_zip("equal", "3.3.3+build.1"))
    _write_builtin_version(m.builtin_dir, "3.3.3")
    assert m.reconcile_app_version() == "kept_external"


def test_unknown_external_version_is_preserved(startup_ui: UiBundleManager) -> None:
    m = startup_ui
    m.install_zip(_make_bundle_zip("local", "unknown"))
    _write_builtin_version(m.builtin_dir, "3.3.3")
    assert m.reconcile_app_version() == "unchanged"
    assert m.resolve_active_dir().name == "local"


@pytest.mark.asyncio
async def test_check_update_skips_manifest_fetch_when_up_to_date_or_installed(tmp_path: Path) -> None:
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    _write_builtin_version(builtin_v3, "3.4.2")
    manager = UiBundleManager(tmp_path / "data", builtin_v3, app_version="5.0.7")
    manifest_fetches: list[str] = []

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.4.2",
                "name": "UI v3.4.2",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.4.2",
                "published_at": "2026-12-27T05:54:59Z",
                "prerelease": False,
                "assets": [
                    {
                        "id": 101,
                        "name": "DiceFrame-ui-v3.4.2.zip",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.2.zip",
                        "size": 100,
                        "updated_at": "2026-12-27T05:54:59Z",
                    },
                    {
                        "id": 102,
                        "name": "DiceFrame-ui-v3.4.2.manifest.json",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.2.manifest.json",
                        "size": 128,
                        "updated_at": "2026-12-27T05:54:55Z",
                    },
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    async def fail_if_called(url: str) -> str:
        manifest_fetches.append(url)
        raise AssertionError(f"should not fetch manifest when already up-to-date: {url}")

    remote = UiBundleRemoteUpdater(
        manager,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
    )
    remote._fetch_text_with_fallback = fail_if_called  # type: ignore[method-assign]

    # 1. Active version == remote version -> zero manifest fetch
    res = await remote.check_update(include_prerelease=False)
    assert res["update_available"] is False
    assert res["host_supports_bundle"] is True
    assert manifest_fetches == []

    # 2. Active version is older builtin (3.3.0), but 3.4.2 is already installed on disk -> zero manifest fetch
    _write_builtin_version(builtin_v3, "3.3.0")
    manager.install_zip(_make_bundle_zip("ui-3.4.2", "3.4.2", min_app_version="5.0.7"))
    manager.activate("builtin")
    res_installed = await remote.check_update(include_prerelease=False)
    assert res_installed["update_available"] is False
    assert res_installed["min_app_version"] == "5.0.7"
    assert res_installed["host_supports_bundle"] is True
    assert manifest_fetches == []


@pytest.mark.asyncio
async def test_manifest_cache_persists_across_restarts_and_reevaluates_on_host_upgrade(tmp_path: Path) -> None:
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    _write_builtin_version(builtin_v3, "3.3.1")
    data_dir = tmp_path / "data"
    manifest_state = {
        "updated_at": "2026-12-27T05:54:55Z",
        "min_app_version": "5.0.7",
        "api_contract_version": UI_API_CONTRACT_VERSION,
    }
    manifest_fetches: list[str] = []

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.4.2",
                "name": "UI v3.4.2",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.4.2",
                "published_at": "2026-12-27T05:54:59Z",
                "prerelease": False,
                "assets": [
                    {
                        "id": 201,
                        "name": "DiceFrame-ui-v3.4.2.zip",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.2.zip",
                        "size": 100,
                        "updated_at": "2026-12-27T05:54:59Z",
                    },
                    {
                        "id": 202,
                        "name": "DiceFrame-ui-v3.4.2.manifest.json",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.2.manifest.json",
                        "size": 128,
                        "updated_at": manifest_state["updated_at"],
                    },
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    async def fake_fetch_text(url: str) -> str:
        manifest_fetches.append(url)
        return json.dumps({
            "id": "ui-3.4.2",
            "version": "3.4.2",
            "api_contract_version": manifest_state["api_contract_version"],
            "source": "official",
            "min_app_version": manifest_state["min_app_version"],
        })

    def make_updater(app_version: str) -> tuple[UiBundleManager, UiBundleRemoteUpdater]:
        mgr = UiBundleManager(data_dir, builtin_v3, app_version=app_version)
        upd = UiBundleRemoteUpdater(
            mgr,
            config_state=lambda: {"update_channel": "stable"},
            fetch_release=fake_fetch_ui,
            is_newer=is_newer_version,
            no_release_error_type=NoReleaseError,
        )
        upd._fetch_text_with_fallback = fake_fetch_text  # type: ignore[method-assign]
        return mgr, upd

    # 1. Host 5.0.6 fetches manifest ONCE and caches it on disk
    mgr1, upd1 = make_updater("5.0.6")
    assert await upd1.auto_sync_once() == "incompatible"
    assert len(manifest_fetches) == 1
    assert (data_dir / "ui_bundles" / ".remote_cache.json").is_file()
    assert all(b["id"] != ".remote_cache.json" for b in mgr1.list_bundles())

    # 2. Repeated poll and fresh restart on 5.0.6 hit disk cache -> zero extra manifest fetches
    assert await upd1.auto_sync_once() == "incompatible"
    _, upd2 = make_updater("5.0.6")
    check2 = await upd2.check_update(include_prerelease=False)
    assert check2["min_app_version"] == "5.0.7"
    assert check2["host_supports_bundle"] is False
    assert check2["update_available"] is False
    assert len(manifest_fetches) == 1

    # 3. Host upgrades to 5.0.7 -> re-evaluates cached min_app_version without re-fetching manifest
    _, upd3 = make_updater("5.0.7")
    check3 = await upd3.check_update(include_prerelease=False)
    assert check3["min_app_version"] == "5.0.7"
    assert check3["host_supports_bundle"] is True
    assert check3["update_available"] is True
    assert len(manifest_fetches) == 1

    # 4. Maintainer re-uploads manifest asset (updated_at changes) -> invalidates cache and refetches
    manifest_state["updated_at"] = "2026-12-27T08:00:00Z"
    manifest_state["api_contract_version"] = UI_API_CONTRACT_VERSION + 1
    check4 = await upd3.check_update(include_prerelease=False)
    assert len(manifest_fetches) == 2
    assert check4["host_supports_bundle"] is False
    assert check4["update_available"] is False


@pytest.mark.asyncio
async def test_persisted_incompatible_zip_survives_restart_and_clears_on_host_upgrade(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    _write_builtin_version(builtin_v3, "3.3.1")
    data_dir = tmp_path / "data"
    zip_future = _make_bundle_zip("ui-9.0.0", "9.0.0", min_app_version="5.0.8")
    download_calls = 0

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v9.0.0",
                "name": "UI v9.0.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v9.0.0",
                "published_at": "2026-12-27T06:00:00Z",
                "prerelease": False,
                "assets": [{
                    "id": 301,
                    "name": "DiceFrame-ui-v9.0.0.zip",
                    "browser_download_url": "https://example.invalid/DiceFrame-ui-v9.0.0.zip",
                    "size": len(zip_future),
                    "updated_at": "2026-12-27T06:00:00Z",
                }],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    class FakeMirrors:
        async def download_to_file(self, url, dest, *, max_bytes, on_progress=None, resolve=False):
            nonlocal download_calls
            download_calls += 1
            Path(dest).write_bytes(zip_future)
            return SimpleNamespace(ok=True, mirror_name="TestMirror", error="")

    def make_updater(app_version: str) -> tuple[UiBundleManager, UiBundleRemoteUpdater]:
        mgr = UiBundleManager(data_dir, builtin_v3, app_version=app_version)
        upd = UiBundleRemoteUpdater(
            mgr,
            config_state=lambda: {"update_channel": "stable"},
            fetch_release=fake_fetch_ui,
            is_newer=is_newer_version,
            no_release_error_type=NoReleaseError,
            mirrors=lambda: FakeMirrors(),
        )
        return mgr, upd

    # 1. Host 5.0.7 downloads zip once, hits HOST_VERSION_TOO_OLD, persists incompatibility
    _, upd1 = make_updater("5.0.7")
    assert await upd1.auto_sync_once() == "incompatible"
    assert download_calls == 1

    # 2. Fresh restart on 5.0.7: check_update reports incompatible, start_download raises 409,
    #    and auto_sync_once skips redownloading zip (0 extra downloads)
    from src.webui.services.ui_bundles import UiBundleError

    _, upd2 = make_updater("5.0.7")
    chk2 = await upd2.check_update(include_prerelease=False)
    assert chk2["host_supports_bundle"] is False
    assert chk2["update_available"] is False
    with pytest.raises(UiBundleError) as excinfo:
        await upd2.start_download()
    assert excinfo.value.status == 409
    assert excinfo.value.code == "HOST_VERSION_TOO_OLD"
    assert await upd2.auto_sync_once() == "incompatible"
    assert download_calls == 1

    # 3. Host upgrades to 5.0.8 -> incompatibility entry is ignored and update succeeds
    mgr3, upd3 = make_updater("5.0.8")
    assert await upd3.auto_sync_once() == "applied"
    assert download_calls == 2
    assert mgr3.status()["active_id"] == "ui-9.0.0"


@pytest.mark.asyncio
async def test_manifest_partial_error_does_not_pollute_state_and_whitespace_caches(tmp_path: Path) -> None:
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    _write_builtin_version(builtin_v3, "3.3.1")
    data_dir = tmp_path / "data"
    responses = [
        json.dumps({"min_app_version": "5.0.8", "api_contract_version": "not-an-int"}),
        json.dumps(["not", "a", "dict"]),
        json.dumps({"min_app_version": "   ", "api_contract_version": UI_API_CONTRACT_VERSION}),
    ]
    fetches = 0

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.4.2",
                "name": "UI v3.4.2",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.4.2",
                "published_at": "2026-12-27T05:54:59Z",
                "prerelease": False,
                "assets": [
                    {
                        "id": 501,
                        "name": "DiceFrame-ui-v3.4.2.zip",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.2.zip",
                        "size": 100,
                    },
                    {
                        "id": 502,
                        "name": "DiceFrame-ui-v3.4.2.manifest.json",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.2.manifest.json",
                        "size": 128,
                    },
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    async def scripted_fetch_text(url: str) -> str:
        nonlocal fetches
        payload = responses[fetches]
        fetches += 1
        return payload

    mgr = UiBundleManager(data_dir, builtin_v3, app_version="5.0.6")
    upd = UiBundleRemoteUpdater(
        mgr,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
    )
    upd._fetch_text_with_fallback = scripted_fetch_text  # type: ignore[method-assign]

    # 1. Partial error (valid min_app_version + invalid api_contract_version) must NOT pollute min_app_version
    res1 = await upd.check_update(include_prerelease=False)
    assert res1["min_app_version"] == ""
    assert res1["host_supports_bundle"] is True
    assert res1["update_available"] is True

    # 2. Non-dict JSON must fall back cleanly and not be cached
    res2 = await upd.check_update(include_prerelease=False)
    assert res2["min_app_version"] == ""
    assert res2["host_supports_bundle"] is True

    # 3. Whitespace min_app_version normalizes to "" and caches cleanly
    res3 = await upd.check_update(include_prerelease=False)
    assert res3["min_app_version"] == ""
    assert res3["host_supports_bundle"] is True
    res4 = await upd.check_update(include_prerelease=False)
    assert res4["update_available"] is True
    assert fetches == 3


@pytest.mark.asyncio
async def test_bundle_supports_host_enforces_api_contract_version_on_downgrade(tmp_path: Path) -> None:
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleError, UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    _write_builtin_version(builtin_v3, "3.3.0")
    data_dir = tmp_path / "data"

    newer_host = UiBundleManager(
        data_dir, builtin_v3, api_contract_version=UI_API_CONTRACT_VERSION + 1, app_version="5.1.0",
    )
    newer_host.install_zip(
        _make_bundle_zip("ui-4.0.0", "4.0.0", api_contract_version=UI_API_CONTRACT_VERSION + 1),
    )
    assert newer_host.status()["active_id"] == "ui-4.0.0"

    downgraded = UiBundleManager(
        data_dir, builtin_v3, api_contract_version=UI_API_CONTRACT_VERSION, app_version="5.1.0",
    )
    assert downgraded.bundle_supports_host("ui-4.0.0") is False
    assert downgraded.resolve_active_dir() == builtin_v3
    assert downgraded.reconcile_app_version() == "reset_to_builtin"
    with pytest.raises(UiBundleError):
        downgraded.activate("ui-4.0.0")

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v4.0.0",
                "name": "UI v4.0.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v4.0.0",
                "published_at": "2026-12-27T06:00:00Z",
                "prerelease": False,
                "assets": [{
                    "id": 601,
                    "name": "DiceFrame-ui-v4.0.0.zip",
                    "browser_download_url": "https://example.invalid/DiceFrame-ui-v4.0.0.zip",
                    "size": 100,
                }],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    upd = UiBundleRemoteUpdater(
        downgraded,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
    )
    chk = await upd.check_update(include_prerelease=False)
    assert chk["host_supports_bundle"] is False
    assert chk["update_available"] is False

    # If builtin itself is already newer than remote (4.1.0 > 4.0.0), an older incompatible
    # leftover on disk must not make auto_sync report incompatible instead of up_to_date.
    _write_builtin_version(builtin_v3, "4.1.0")
    assert await upd.auto_sync_once() == "up_to_date"


@pytest.mark.asyncio
async def test_staged_conflict_persists_across_restart_and_singleflight_dedupes_checks(tmp_path: Path) -> None:
    import asyncio
    from types import SimpleNamespace
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    _write_builtin_version(builtin_v3, "3.3.0")
    data_dir = tmp_path / "data"
    zip_340 = _make_bundle_zip("ui-3.4.0", "3.4.0", index_html="<title>Remote 3.4.0</title>")
    release_calls = 0
    manifest_calls = 0
    download_calls = 0

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        nonlocal release_calls
        release_calls += 1
        await asyncio.sleep(0.02)
        return (
            {
                "tag_name": "ui-v3.4.0",
                "name": "UI v3.4.0",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.4.0",
                "published_at": "2026-12-27T06:00:00Z",
                "prerelease": False,
                "assets": [
                    {
                        "id": 701,
                        "name": "DiceFrame-ui-v3.4.0.zip",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.0.zip",
                        "size": len(zip_340),
                        "updated_at": "2026-12-27T06:00:00Z",
                    },
                    {
                        "id": 702,
                        "name": "DiceFrame-ui-v3.4.0.manifest.json",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.0.manifest.json",
                        "size": 128,
                        "updated_at": "2026-12-27T06:00:00Z",
                    },
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    async def fake_fetch_text(url: str) -> str:
        nonlocal manifest_calls
        manifest_calls += 1
        await asyncio.sleep(0.02)
        return json.dumps({
            "id": "ui-3.4.0",
            "version": "3.4.0",
            "api_contract_version": UI_API_CONTRACT_VERSION,
            "source": "official",
        })

    class FakeMirrors:
        async def download_to_file(self, url, dest, *, max_bytes, on_progress=None, resolve=False):
            nonlocal download_calls
            download_calls += 1
            Path(dest).write_bytes(zip_340)
            return SimpleNamespace(ok=True, mirror_name="TestMirror", error="")

    def make_updater() -> tuple[UiBundleManager, UiBundleRemoteUpdater]:
        mgr = UiBundleManager(data_dir, builtin_v3, app_version="5.0.7")
        upd = UiBundleRemoteUpdater(
            mgr,
            config_state=lambda: {"update_channel": "stable"},
            fetch_release=fake_fetch_ui,
            is_newer=is_newer_version,
            no_release_error_type=NoReleaseError,
            mirrors=lambda: FakeMirrors(),
        )
        upd._fetch_text_with_fallback = fake_fetch_text  # type: ignore[method-assign]
        return mgr, upd

    mgr1, upd1 = make_updater()
    mgr1.install_zip(_make_bundle_zip("ui-3.3.1", "3.3.1", index_html="<title>Local 3.3.1</title>"))
    (mgr1.resolve_active_dir() / "index.html").write_text("<title>My AI Edit</title>", encoding="utf-8")

    # 1. Concurrent check_update calls share a single release + manifest fetch
    c1, c2 = await asyncio.gather(
        upd1.check_update(include_prerelease=False),
        upd1.check_update(include_prerelease=False),
    )
    assert c1["update_available"] is True and c2["update_available"] is True
    assert release_calls == 1
    assert manifest_calls == 1

    # 2. First sync stages conflict archive (1 zip download)
    assert await upd1.auto_sync_once() == "conflict"
    assert download_calls == 1

    # 3. After restart, auto_sync_once and browser start_download reuse staged archive (0 extra downloads)
    mgr2, upd2 = make_updater()
    assert await upd2.auto_sync_once() == "conflict"
    assert download_calls == 1
    dl_res = await upd2.start_download(on_conflict="prompt", silent=True)
    assert dl_res["download"]["state"] == "conflict"
    assert download_calls == 1

    # 4. apply_staged works immediately after restart without re-downloading
    applied = upd2.apply_staged(on_conflict="backup_and_replace")
    assert applied["active_id"] == "ui-3.4.0"
    assert mgr2.status()["active_id"] == "ui-3.4.0"


@pytest.mark.asyncio
async def test_incompatible_cache_is_scoped_by_repo_and_asset_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    _write_builtin_version(builtin_v3, "3.3.0")
    data_dir = tmp_path / "data"
    bad_zip = _make_bundle_zip("ui-3.5.0", "3.5.0", min_app_version="5.9.9")
    good_zip = _make_bundle_zip("ui-3.5.0", "3.5.0", min_app_version="5.0.7")
    asset_state = {"id": 801, "updated_at": "2026-12-27T06:00:00Z", "payload": bad_zip}
    download_calls = 0

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.5.0",
                "name": "UI v3.5.0",
                "body": "",
                "html_url": f"https://github.com/{repo}/releases/tag/ui-v3.5.0",
                "published_at": "2026-12-27T06:00:00Z",
                "prerelease": False,
                "assets": [{
                    "id": asset_state["id"],
                    "name": "DiceFrame-ui-v3.5.0.zip",
                    "browser_download_url": f"https://example.invalid/{repo}/DiceFrame-ui-v3.5.0.zip",
                    "size": len(asset_state["payload"]),
                    "updated_at": asset_state["updated_at"],
                }],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    class FakeMirrors:
        async def download_to_file(self, url, dest, *, max_bytes, on_progress=None, resolve=False):
            nonlocal download_calls
            download_calls += 1
            Path(dest).write_bytes(asset_state["payload"])
            return SimpleNamespace(ok=True, mirror_name="TestMirror", error="")

    mgr = UiBundleManager(data_dir, builtin_v3, app_version="5.0.7")
    upd = UiBundleRemoteUpdater(
        mgr,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
        mirrors=lambda: FakeMirrors(),
    )

    # 1. Repo A records incompatibility on asset id=801
    monkeypatch.setenv("TRPG_UI_UPDATE_REPOSITORY", "org-a/repo-a")
    assert await upd.auto_sync_once() == "incompatible"
    assert download_calls == 1

    # 2. Switching to Repo B with the same tag_name is NOT blocked by Repo A's record
    monkeypatch.setenv("TRPG_UI_UPDATE_REPOSITORY", "org-b/repo-b")
    asset_state["payload"] = good_zip
    assert (await upd.check_update(include_prerelease=False))["update_available"] is True

    # 3. Switching back to Repo A with a re-uploaded asset (id=802) invalidates Repo A's old record
    monkeypatch.setenv("TRPG_UI_UPDATE_REPOSITORY", "org-a/repo-a")
    asset_state["id"] = 802
    asset_state["updated_at"] = "2026-12-27T07:00:00Z"
    assert await upd.auto_sync_once() == "applied"
    assert download_calls == 2
    assert mgr.status()["active_id"] == "ui-3.5.0"


def test_remote_cache_prunes_to_max_entries_and_handles_weird_asset_sizes(tmp_path: Path) -> None:
    from src.webui.ui_bundle_cache import (
        MAX_REMOTE_CACHE_ENTRIES,
        UiBundleRemoteCache,
        asset_fingerprint,
    )

    assert asset_fingerprint({"browser_download_url": "https://x/a.zip", "size": True}) == "https://x/a.zip|||0"
    assert asset_fingerprint({"browser_download_url": "https://x/a.zip", "size": None}) == "https://x/a.zip|||0"
    assert asset_fingerprint({"name": "no-url.zip"}) == ""

    cache = UiBundleRemoteCache(tmp_path / "ui_bundles")
    for idx in range(MAX_REMOTE_CACHE_ENTRIES + 5):
        cache.put_manifest("diceframe/diceframe", f"ui-v3.0.{idx}", f"fp-{idx}", "5.0.7", 2)
    stored = json.loads(cache.path.read_text(encoding="utf-8"))
    assert len(stored["manifests"]) == MAX_REMOTE_CACHE_ENTRIES


@pytest.mark.asyncio
async def test_manifest_fetch_failure_is_not_cached_and_cache_io_errors_fail_safe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.webui.services.system import NoReleaseError, is_newer_version
    from src.webui.services.ui_bundles import UiBundleRemoteUpdater

    builtin_v3 = tmp_path / "static-v3"
    _write_builtin_version(builtin_v3, "3.3.1")
    data_dir = tmp_path / "data"
    cache_path = data_dir / "ui_bundles" / ".remote_cache.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text("{corrupt json", encoding="utf-8")

    attempts = {"count": 0}

    async def fake_fetch_ui(mirrors, repo, include_prerelease, *, proxy_url="", require_ui_prefix=True):
        return (
            {
                "tag_name": "ui-v3.4.2",
                "name": "UI v3.4.2",
                "body": "",
                "html_url": "https://github.com/diceframe/diceframe/releases/tag/ui-v3.4.2",
                "published_at": "2026-12-27T05:54:59Z",
                "prerelease": False,
                "assets": [
                    {
                        "id": 401,
                        "name": "DiceFrame-ui-v3.4.2.zip",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.2.zip",
                        "size": 100,
                    },
                    {
                        "id": 402,
                        "name": "DiceFrame-ui-v3.4.2.manifest.json",
                        "browser_download_url": "https://example.invalid/DiceFrame-ui-v3.4.2.manifest.json",
                        "size": 128,
                    },
                ],
            },
            {"mode": "mirror", "mirror_name": "TestMirror"},
        )

    async def flaky_fetch_text(url: str) -> str:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("transient network error")
        return json.dumps({
            "id": "ui-3.4.2",
            "version": "3.4.2",
            "api_contract_version": UI_API_CONTRACT_VERSION,
            "source": "official",
            "min_app_version": "5.0.7",
        })

    mgr = UiBundleManager(data_dir, builtin_v3, app_version="5.0.6")
    upd = UiBundleRemoteUpdater(
        mgr,
        config_state=lambda: {"update_channel": "stable"},
        fetch_release=fake_fetch_ui,
        is_newer=is_newer_version,
        no_release_error_type=NoReleaseError,
    )
    upd._fetch_text_with_fallback = flaky_fetch_text  # type: ignore[method-assign]

    # 1. Corrupt cache + transient fetch failure -> does not crash, does not cache failure
    res1 = await upd.check_update(include_prerelease=False)
    assert res1["ok"] is True
    assert res1["update_available"] is True
    assert attempts["count"] == 1

    # 2. Next check retries manifest fetch; even if disk cache write fails, check succeeds cleanly
    def deny_replace(self_path: Path, target: Path) -> Path:
        raise PermissionError("read-only")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", deny_replace)
        res2 = await upd.check_update(include_prerelease=False)
    assert res2["ok"] is True
    assert res2["min_app_version"] == "5.0.7"
    assert res2["host_supports_bundle"] is False
    assert res2["update_available"] is False
    assert attempts["count"] == 2
    assert not list((data_dir / "ui_bundles").glob("*.tmp"))
