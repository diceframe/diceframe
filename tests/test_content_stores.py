import hashlib
import io
import json
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from src.plugin_host.host import PluginHost
from src.webui.services.content_stores import ContentStores
from src.plugin_host.store_catalog import parse_store, validate_store_url


def pack(version="1.0.0", **changes):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("plugin.json", json.dumps({
            "schema_version": 1, "id": "demo-pack", "version": version,
            "name": "Demo", "plugin_type": "content-pack",
            "content_delivery_mode": "catalog", "permissions": ["content.read"],
            **changes,
        }))
        archive.writestr("config.schema.json", json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }))
    return data.getvalue()


def item(payload, version="1.0.0"):
    return {"id": "demo-pack", "name": "Demo", "version": version, "status": "active",
            "stats": {"likes": 10, "rating_average": 4.2, "rating_count": 5},
            "artifact": {"path": "packs/a.dfplugin", "sha256": hashlib.sha256(payload).hexdigest()}}


def catalog(*entries):
    return json.dumps({"schema_version": 1, "name": "Example", "entries": entries}).encode()


@pytest.mark.parametrize("url", [
    "http://example.org/store.json", "https://127.0.0.1/store.json",
    "https://u:p@example.org/store.json", "https://localhost/s", "https://example.org/a?token=x",
    "https://intranet/store.json", "https://example.org./store.json",
    "https://example..org/store.json", "https://example.org/a/../store.json",
    "https://example.org/./store.json", "https://example.org//store.json",
    "https://example.org/%73tore.json", "https://example.org/store\x7f.json",
])
def test_store_url_boundary(url):
    with pytest.raises(ValueError):
        validate_store_url(url)


def test_store_url_normalizes_host_case_for_dedup():
    assert validate_store_url("https://Example.ORG/a/store.json") == "https://example.org/a/store.json"


@pytest.mark.parametrize("path", ["../bad", "//other.org/x", "https://other.org/x", "%2e%2e/x", "a\\b"])
def test_invalid_artifact_path(path):
    entry = item(pack())
    entry["artifact"]["path"] = path
    with pytest.raises(ValueError):
        parse_store(catalog(entry))


def test_store_contract():
    entry = item(pack())
    with pytest.raises(ValueError):
        parse_store(catalog(entry, entry))
    entry.update(trust_level="official", approved=True)
    row = parse_store(catalog(entry))["entries"][0]
    assert "approved" not in row and "trust_level" not in row
    assert row["stats"]["likes"] == 10


@pytest.fixture
def setup_store(tmp_path):
    hub = Mock()
    host = PluginHost(tmp_path / "plugins", tmp_path / "data", hub_client=hub)
    host.discover()
    files = {}
    async def fetch(url, **kwargs):
        return files[url]
    stores = ContentStores(tmp_path, host, Mock(), fetch=fetch)
    return stores, host, files, hub


async def subscribe(stores, files, prefix, payload):
    url = prefix + "store.json"
    files[url] = catalog(item(payload))
    files[prefix + "packs/a.dfplugin"] = payload
    preview = await stores.preview(url)
    assert preview["name"] == "Example"
    return (await stores.add(url, preview["digest"]))["id"]


A = "https://example.org/a/"
B = "https://example.org/b/"


@pytest.mark.asyncio
async def test_external_store_roundtrip_and_origin_isolation(setup_store):
    stores, host, files, hub = setup_store
    a = await subscribe(stores, files, A, pack())
    b = await subscribe(stores, files, B, pack())
    row = (await stores.browse(a))["entries"][0]
    await stores.install(a, row)
    assert not host.plugins["demo-pack"].config["enabled"]
    host.discover()
    assert (await stores.browse(b))["entries"][0]["state"] == "conflict"
    with pytest.raises(ValueError):
        await stores.install(b, row)
    with pytest.raises(ValueError):
        await host.update_from_marketplace("demo-pack")
    assert not hub.mock_calls
    update = pack("2.0.0")
    files[A + "packs/a.dfplugin"] = update
    files[A + "store.json"] = catalog(item(update, "2.0.0"))
    newer = (await stores.browse(a))["entries"][0]
    assert newer["state"] == "update"
    await stores.install(a, newer)
    await stores.remove(a)
    with pytest.raises(ValueError):
        await stores.browse(a)
    assert host.plugins["demo-pack"].manifest["version"] == "2.0.0"
    assert not hub.mock_calls


@pytest.mark.asyncio
@pytest.mark.parametrize("changes", [
    {"plugin_type": "tool"}, {"entrypoint": ["python", "plugin.py"]},
    {"permissions": ["network.client"]}, {"content_delivery_mode": "legacy_autoimport"},
    {"id": "other-pack"}, {"version": "2.0.0"},
])
async def test_external_store_rejects_wrong_package(setup_store, changes):
    stores, host, files, hub = setup_store
    a = await subscribe(stores, files, A, pack(**changes))
    with pytest.raises(ValueError):
        await stores.install(a, (await stores.browse(a))["entries"][0])
    assert not host.plugins and not hub.mock_calls


@pytest.mark.asyncio
async def test_external_store_rechecks_selection(setup_store):
    stores, host, files, _ = setup_store
    a = await subscribe(stores, files, A, pack())
    row = (await stores.browse(a))["entries"][0]
    files[A + "packs/a.dfplugin"] = b"tampered"
    with pytest.raises(ValueError):
        await stores.install(a, row)
    files[A + "store.json"] = catalog(dict(row, status="withdrawn"))
    with pytest.raises(ValueError):
        await stores.install(a, row)
    assert not host.plugins



@pytest.mark.asyncio
async def test_store_builder_preserves_input_and_works_through_owner_routes(tmp_path, setup_store):
    from types import SimpleNamespace
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from scripts.build_content_store import build_store
    from src.webui.routes.modules import register_modules
    stores, host, files, _ = setup_store
    source = tmp_path / "in"
    source.mkdir()
    old = pack(content_delivery_mode="legacy_autoimport")
    (source / "input.dfplugin").write_bytes(old)
    output = tmp_path / "out"
    with pytest.raises(ValueError):
        build_store(source, output, "Example")
    build_store(source, output, "Example", convert=True)
    assert (source / "input.dfplugin").read_bytes() == old
    for path in output.rglob("*"):
        if path.is_file():
            files[A + path.relative_to(output).as_posix()] = path.read_bytes()
    from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
    @web.middleware
    async def local_mode(request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = False
        return await handler(request)

    app = web.Application(middlewares=[local_mode])
    app["api"] = SimpleNamespace(content_stores=stores)
    register_modules(app)
    async with TestClient(TestServer(app)) as client:
        root = "/api/modules/stores/"
        headers = {"X-TRPG-Confirm": "true"}
        assert (await client.post(root + "list", json={})).status == 403
        assert (await client.post(root + "preview?user=guest", headers=headers, json={})).status == 403
        assert (await client.post(root + "list?share=1", headers=headers, json={})).status == 403

        # H1: ALL actions reject seat token, player passport and share flag regardless of case.
        for action in ("add", "install", "remove", "preview"):
            assert (await client.post(root + action, headers={**headers, "X-Seat-Token": "tok"}, json={})).status == 403
            assert (await client.post(root + action, headers={**headers, "X-Player-Passport": "p"}, json={})).status == 403
            assert (await client.post(root + action + "?share=TRUE", headers=headers, json={})).status == 403

        async def call(action, **body):
            res = await client.post(root + action, headers=headers, json=body)
            result = await res.json()
            assert res.status == 200, result
            return result

        missing = await client.post(root + "browse", headers=headers, json={"store_id": "missing"})
        assert missing.status == 400
        assert (await missing.json())["error_code"] == "store_changed"
        preview = await call("preview", url=A + "store.json")
        record = await call("add", **preview)
        assert (await call("list"))["stores"][0]["id"] == record["id"]
        row = (await call("browse", store_id=record["id"]))["entries"][0]
        await call("install", store_id=record["id"], **row)
        assert host.plugins["demo-pack"].manifest["content_delivery_mode"] == "catalog"


@pytest.mark.asyncio
async def test_connection_resolver_rejects_mixed_private_results(monkeypatch):
    from aiohttp.resolver import ThreadedResolver
    from src.net.store_downloads import PublicStoreResolver
    async def addresses(*args):
        return [{"host": "8.8.8.8"}, {"host": "192.168.1.4"}]
    monkeypatch.setattr(ThreadedResolver, "resolve", addresses)
    with pytest.raises(ValueError):
        await PublicStoreResolver().resolve("example.org")


def test_flat_catalog_projection_preserves_content_metadata():
    from src.plugin_host.marketplace import _normalize_market_item
    data = dict(id="demo-pack", plugin_type="content-pack", summary="A demo",
                content_profile="adventure-module", content_delivery_mode="catalog",
                languages=["en"], ruleset_targets=["demo"], adventure_count=4)
    row = _normalize_market_item(data)
    assert row["description"] == data["summary"]
    for key in ("content_profile", "content_delivery_mode", "languages", "ruleset_targets", "adventure_count"):
        assert row[key] == data[key]



@pytest.mark.asyncio
async def test_store_recovery_keeps_source_and_update_guard(setup_store, tmp_path, monkeypatch):
    stores, host, files, _ = setup_store
    a = await subscribe(stores, files, A, pack())
    row = (await stores.browse(a))["entries"][0]
    class PowerLoss(BaseException):
        pass

    with monkeypatch.context() as patch:
        patch.setattr(host, "_save_install_receipt", Mock(side_effect=PowerLoss()))
        with pytest.raises(PowerLoss):
            await stores.install(a, row)

    restarted = PluginHost(tmp_path / "plugins", tmp_path / "data")
    restarted.discover()
    stores.host = restarted
    assert (await stores.browse(a))["entries"][0]["state"] == "installed"
    with pytest.raises(ValueError):
        await restarted.install_from_marketplace(row["id"], overwrite=True)


@pytest.mark.asyncio
async def test_store_never_claims_local_install(setup_store):
    stores, host, files, _ = setup_store
    await host.install_from_zip(pack())
    a = await subscribe(stores, files, A, pack())
    row = (await stores.browse(a))["entries"][0]
    assert row["state"] == "conflict"
    with pytest.raises(ValueError):
        await stores.install(a, row)


@pytest.mark.asyncio
async def test_real_module_validation_and_update_protection(tmp_path):
    from test_module_install_hardening import _make_api, _module_files, _zip_payload
    from scripts.build_content_store import build_store

    api, host, lorebook = _make_api(tmp_path / "game")
    try:
        stores = api.content_stores
        source = tmp_path / "author"
        source.mkdir()
        directory = tmp_path / "v1"
        async def fetch(url, **options):
            return (directory / url.removeprefix(A)).read_bytes()
        stores.fetch = fetch

        def publish(version, **options):
            files = _module_files(**options)
            manifest = json.loads(files["plugin.json"])
            files["plugin.json"] = json.dumps(dict(manifest, version=version)).encode()
            (source / "castle.dfplugin").write_bytes(_zip_payload(files))
            build_store(source, directory, "Example")

        publish("1.0.0")
        preview = await stores.preview(A + "store.json")
        store = (await stores.add(preview["url"], preview["digest"]))["id"]
        await stores.install(store, (await stores.browse(store))["entries"][0])
        assert api.list_modules()["modules"][0]["version"] == "1.0.0"
        directory = tmp_path / "v2"
        publish("2.0.0", broken_adventure=True)
        with pytest.raises(ValueError):
            await stores.install(store, (await stores.browse(store))["entries"][0])
        assert host.plugins["castle-module"].manifest["version"] == "1.0.0"
    finally:
        lorebook.close()


@pytest.mark.asyncio
async def test_reinstall_after_default_uninstall_resets_enabled(setup_store):
    stores, host, files, _ = setup_store
    a = await subscribe(stores, files, A, pack())
    row = (await stores.browse(a))["entries"][0]
    await stores.install(a, row)
    cfg_path = host.data_dir / "demo-pack" / "config.json"
    cfg_path.write_text(json.dumps({"enabled": True}), encoding="utf-8")
    await host.uninstall("demo-pack", delete_data=False)
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["enabled"] is True
    await stores.install(a, (await stores.browse(a))["entries"][0])
    assert host.plugins["demo-pack"].config["enabled"] is False
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["enabled"] is False


@pytest.mark.asyncio
async def test_builtin_source_ignores_stale_external_store_receipt(tmp_path):
    from types import SimpleNamespace
    builtin_dir = tmp_path / "builtin"
    user_dir = tmp_path / "user"
    data_dir = tmp_path / "data"
    pkg_dir = builtin_dir / "demo-pack"
    pkg_dir.mkdir(parents=True)
    manifest = {
        "schema_version": 1, "id": "demo-pack", "version": "1.0.0",
        "name": "Demo", "plugin_type": "content-pack",
        "content_delivery_mode": "catalog", "permissions": ["content.read"],
    }
    (pkg_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    host = PluginHost(user_dir, data_dir, builtin_dir=builtin_dir)
    host.discover()
    host._storage.save_install_receipt("demo-pack", manifest, artifact_hash="a" * 64, source="content-store:old")
    assert host.plugins["demo-pack"].source == "builtin"
    assert host._installer._external("demo-pack") is False
    async def fake_list_plugins():
        return {"ok": True, "plugins": [{"id": "demo-pack", "version": "1.0.0", "installable": True}]}
    host._installer._marketplace_source = SimpleNamespace(list_plugins=fake_list_plugins)  # type: ignore[assignment]
    listing = await host._installer.marketplace_plugins()
    assert listing["plugins"][0].get("source_conflict") is not True
    assert listing["plugins"][0]["installable"] is True


@pytest.mark.asyncio
async def test_store_fetch_error_maps_to_502():
    from types import SimpleNamespace
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from src.plugin_host.store_catalog import StoreError
    from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
    from src.webui.routes.content_stores import register

    async def failing_preview(_url):
        raise StoreError("fetch")

    @web.middleware
    async def local_mode(request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = False
        return await handler(request)

    app = web.Application(middlewares=[local_mode])
    app["api"] = SimpleNamespace(content_stores=SimpleNamespace(preview=failing_preview))
    register(app)
    async with TestClient(TestServer(app)) as client:
        res = await client.post("/api/modules/stores/preview", headers={"X-TRPG-Confirm": "true"},
                                json={"url": "https://example.org/store.json"})
        assert res.status == 502
        assert (await res.json())["error_code"] == "store_fetch"
