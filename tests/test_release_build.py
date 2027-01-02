import json
import zipfile

import pytest

from scripts import build_release


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_copy_tree_excludes_legacy_user_templates(monkeypatch, tmp_path):
    root = tmp_path / "root"
    source = root / "templates" / "rules"
    target = tmp_path / "package" / "templates" / "rules"
    _write(source / "base.json", {"rule_id": "base", "rule_name": "内置"})
    _write(source / "custom_rule_home.json", {
        "rule_id": "custom_rule_home",
        "rule_name": "用户规则",
        "custom": True,
    })
    monkeypatch.setattr(build_release, "ROOT", root)

    build_release.copy_tree(source, target)

    assert (target / "base.json").exists()
    assert not (target / "custom_rule_home.json").exists()


def test_copy_tree_keeps_core_ai_modules(monkeypatch, tmp_path):
    root = tmp_path / "root"
    source = root / "src"
    target = tmp_path / "package" / "src"
    source.mkdir(parents=True)
    (source / "ai_providers.py").write_text("PROVIDER = True", encoding="utf-8")
    monkeypatch.setattr(build_release, "ROOT", root)

    build_release.copy_tree(source, target)

    assert (target / "ai_providers.py").exists()


def test_prepare_package_tree_excludes_non_server_projects(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "THIRD_PARTY_NOTICES.md").write_text("notice", encoding="utf-8")
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "USER_GUIDE_CN.md").write_text("guide", encoding="utf-8")
    (root / "mobile").mkdir(parents=True)
    (root / "mobile" / "package.json").write_text("{}", encoding="utf-8")
    (root / "tools" / "df_import").mkdir(parents=True)
    (root / "tools" / "df_import" / "build.py").write_text("ok", encoding="utf-8")
    (root / "tools" / "df_content").mkdir(parents=True)
    (root / "tools" / "df_content" / "plan_schema.py").write_text("ok", encoding="utf-8")
    (root / "tools" / "asset_forge").mkdir(parents=True)
    (root / "tools" / "asset_forge" / "dev.py").write_text("dev", encoding="utf-8")
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "package_plugin.py").write_text("ok", encoding="utf-8")
    package = tmp_path / "package"
    monkeypatch.setattr(build_release, "ROOT", root)
    # 打包会重建助手知识索引，而索引默认会去 diceframe-content 拉文档。测试必须
    # 离线：否则受限网络下每个文档都要等一次超时（曾让这个用例跑 220s）。
    monkeypatch.setenv("DICEFRAME_DOCS_LOCAL_ONLY", "1")

    build_release.prepare_package_tree(package)

    assert (package / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8") == "notice"
    assert not (package / "docs").exists()
    assert not (package / "mobile").exists()
    assert (package / "tools" / "df_import" / "build.py").is_file()
    assert (package / "tools" / "df_content" / "plan_schema.py").is_file()
    assert not (package / "tools" / "asset_forge").exists()
    assert (package / "scripts" / "package_plugin.py").is_file()


def test_validate_avatar_and_background_payload_enforces_single_shared_copy(tmp_path):
    import zipfile
    import pytest

    def _make_zip(entries: dict[str, bytes]) -> list[zipfile.ZipInfo]:
        archive = tmp_path / "pkg.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            for name, body in entries.items():
                zf.writestr(name, body)
        with zipfile.ZipFile(archive) as zf:
            return zf.infolist()

    good_entries = {
        f"DiceFrame/static-shared/avatars/v3/r{i // 8}/p{i}.jpg": b"jpg"
        for i in range(build_release.EXPECTED_BUILTIN_AVATAR_ATLASES)
    }
    for bg in build_release.BUILTIN_BACKGROUND_FILES:
        good_entries[f"DiceFrame/static-shared/ui/{bg}"] = b"img"

    infos = _make_zip(good_entries)
    build_release.validate_avatar_payload(infos, require_source=False)
    build_release.validate_background_payload(infos, require_source=False)

    dup_avatars = dict(good_entries)
    dup_avatars["DiceFrame/static-v3/avatars/v3/r0/p0.jpg"] = b"dup"
    with pytest.raises(RuntimeError, match="duplicates shared avatars"):
        build_release.validate_avatar_payload(_make_zip(dup_avatars), require_source=False)

    dup_town = dict(good_entries)
    dup_town["DiceFrame/static-v3/town-assets/worlds/qingyun/background.webp"] = b"dup"
    with pytest.raises(RuntimeError, match="duplicates shared town-assets"):
        build_release.validate_background_payload(_make_zip(dup_town), require_source=False)


def test_write_legacy_v2_compat_stub(tmp_path):
    build_release.write_legacy_v2_compat_stub(tmp_path)
    stub = tmp_path / "static-v2" / "index.html"
    assert stub.is_file()
    html = stub.read_text(encoding="utf-8")
    assert 'url=/' in html


@pytest.mark.asyncio
async def test_shared_assets_and_legacy_v2_alias_resolve_webp(tmp_path):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from src.webui.routes.pages import register_pages

    static_v3 = tmp_path / "static-v3"
    static_shared = tmp_path / "static-shared"
    (static_v3 / "assets").mkdir(parents=True)
    (static_v3 / "assets" / "app-123.js").write_text("console.log('ok')", encoding="utf-8")
    (static_shared / "ui").mkdir(parents=True)
    (static_shared / "ui" / "dnd-ashen-throne.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
    (static_shared / "favicon.svg").write_text("<svg/>", encoding="utf-8")

    app = web.Application()
    app["static_v3_dir"] = static_v3
    app["static_shared_dir"] = static_shared
    register_pages(app)

    async with TestClient(TestServer(app)) as client:
        # V3 immutable hashed assets
        r_js = await client.get("/assets/app-123.js")
        assert r_js.status == 200
        assert "immutable" in r_js.headers.get("Cache-Control", "")

        # Direct WebP in static-shared via both /shared-assets and /v2-assets alias
        r_shared = await client.get("/shared-assets/ui/dnd-ashen-throne.webp")
        assert r_shared.status == 200
        assert r_shared.headers["Content-Type"].startswith("image/webp")

        r_webp = await client.get("/v2-assets/ui/dnd-ashen-throne.webp")
        assert r_webp.status == 200
        assert r_webp.headers["Content-Type"].startswith("image/webp")

        # Legacy saved .png URL transparently resolves to sibling .webp
        r_legacy = await client.get("/v2-assets/ui/dnd-ashen-throne.png")
        assert r_legacy.status == 200
        assert r_legacy.headers["Content-Type"].startswith("image/webp")

        r_fav = await client.get("/favicon.svg")
        assert r_fav.status == 200

        # Path traversal stays blocked on both prefixes
        r_bad = await client.get("/v2-assets/../static-shared/favicon.svg")
        assert r_bad.status in {400, 403, 404}
        r_bad2 = await client.get("/shared-assets/../static-shared/favicon.svg")
        assert r_bad2.status in {400, 403, 404}

def test_runtime_app_tree_ships_only_importer_tools(monkeypatch, tmp_path):
    root = tmp_path / "root"
    (root / "tools" / "df_import").mkdir(parents=True)
    (root / "tools" / "df_import" / "build.py").write_text("ok", encoding="utf-8")
    (root / "tools" / "df_content").mkdir(parents=True)
    (root / "tools" / "df_content" / "plan_schema.py").write_text("ok", encoding="utf-8")
    (root / "tools" / "asset_forge").mkdir(parents=True)
    (root / "tools" / "asset_forge" / "dev.py").write_text("dev", encoding="utf-8")
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "package_plugin.py").write_text("ok", encoding="utf-8")
    (root / "scripts" / "validate_content_module.py").write_text("ok", encoding="utf-8")
    (root / "scripts" / "df_content.py").write_text("ok", encoding="utf-8")
    (root / "scripts" / "dev_only.py").write_text("dev", encoding="utf-8")
    app_dir = tmp_path / "app"
    monkeypatch.setattr(build_release, "ROOT", root)
    monkeypatch.setattr(build_release.build_assistant_knowledge, "build", lambda *_: None)

    build_release.prepare_runtime_app_tree(app_dir)

    assert (app_dir / "tools" / "df_import" / "build.py").is_file()
    assert (app_dir / "tools" / "df_content" / "plan_schema.py").is_file()
    assert not (app_dir / "tools" / "asset_forge").exists()
    assert (app_dir / "scripts" / "package_plugin.py").is_file()
    assert (app_dir / "scripts" / "validate_content_module.py").is_file()
    assert (app_dir / "scripts" / "df_content.py").is_file()
    assert not (app_dir / "scripts" / "dev_only.py").exists()
