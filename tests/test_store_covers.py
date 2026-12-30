"""Third-party cover contracts from a real publication to the local owner route."""
import hashlib
import io
import json
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, PngImagePlugin

from scripts.build_content_store import build_store
from scripts.serve_content_store import create_store_app
from src.plugin_host.store_catalog import parse_store
from src.plugin_host.store_covers import cover_kind
from test_content_stores import catalog, item, pack
from test_store_interactions import HEADERS, ORIGIN, app_client, call


def png(width=1280, height=720):
    buffer = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Comment", "remove private author metadata")
    Image.new("RGB", (width, height), (30, 60, 90)).save(buffer, "PNG", pnginfo=metadata)
    return buffer.getvalue()


def source_pack(payload, cover, filename, **metadata):
    buffer = io.BytesIO(pack(cover=cover, **metadata))
    with ZipFile(buffer, "a") as archive:
        archive.writestr(filename, payload)
    return buffer.getvalue()


def publication(tmp_path, payload, cover="assets/cover.png", filename="assets/cover.png", **metadata):
    src = tmp_path / "source"
    src.mkdir()
    original = source_pack(payload, cover, filename, **metadata)
    (src / "demo.dfplugin").write_bytes(original)
    site = tmp_path / "site"
    build_store(src, site, "Example")
    data = json.loads((site / "store.json").read_bytes())
    listing = data["entries"][0]
    assert (site / listing["artifact"]["path"]).read_bytes() == original
    return site, listing


@pytest.mark.parametrize("cover,filename,payload", [
    (None, "assets/cover.png", png),
    ("assets/../outside.png", "outside.png", png),
    ("https://other.example.org/cover.png", "assets/cover.png", png),
    ("assets/cover.jpg", "assets/cover.jpg", png),
    ("assets/cover.png", "assets/cover.png", lambda: b"invalid image"),
    ("assets/cover.png", "assets/cover.png", lambda: png(8193, 32)),
    ("assets/cover.png", "assets/cover.png", lambda: b"x" * (8 * 1024 * 1024 + 1)),
])
def test_invalid_cover_leaves_artifact_usable(tmp_path, cover, filename, payload):
    site, listing = publication(tmp_path, payload(), cover, filename)
    assert "cover_sha256" not in listing
    assert not list(site.glob("covers/*"))


@pytest.mark.parametrize("invalid", ["https://other.example.org/a.jpg", "../cover.jpg", "", "a" * 63, {"sha256": "1" * 64}])
def test_invalid_cover_declaration_does_not_break_catalog(invalid):
    entry = item(pack()) | {"cover_sha256": invalid, "cover_url": "https://other.example.org/a.jpg"}
    parsed = parse_store(catalog(entry))["entries"][0]
    assert "cover_sha256" not in parsed and "cover_url" not in parsed


@pytest.mark.parametrize("capability,kind", [
    ("content.adventure", "adventure"), ("content.rule", "rules"), ("content.world", "world"),
    ("content.character-template", "characters"), ("content.lorebook", "lorebook"),
    ("content.map", "map"), ("unknown.world", "materials"),
])
def test_placeholder_category_uses_manifest_declarations(tmp_path, capability, kind):
    site, listing = publication(tmp_path, png(), cover=None, capabilities=[capability])
    assert listing["cover_kind"] == kind and "cover_sha256" not in listing
    assert parse_store((site / "store.json").read_bytes())["entries"][0]["cover_kind"] == kind


def test_placeholder_category_has_a_closed_vocabulary():
    entry = item(pack()) | {"cover_kind": "https://other.example.org/materials"}
    assert "cover_kind" not in parse_store(catalog(entry))["entries"][0]
    assert cover_kind("adventure-module", ["content.rule"]) == "adventure"
    assert cover_kind(None, ["content.world", "content.map"]) == "materials"


@pytest.mark.asyncio
async def test_generated_thumbnail_serves_and_remains_same_origin(tmp_path):
    site, listing = publication(tmp_path, png())
    digest = listing["cover_sha256"]
    thumbnail = (site / "covers" / f"{digest}.jpg").read_bytes()
    assert hashlib.sha256(thumbnail).hexdigest() == digest
    assert len(thumbnail) <= 256 * 1024
    with Image.open(io.BytesIO(thumbnail)) as image:
        assert image.format == "JPEG" and image.size == (640, 360)
        assert not image.getexif() and "Comment" not in image.info

    captured = []
    async with TestClient(TestServer(create_store_app(site, tmp_path / "private" / "store.sqlite"))) as remote:
        async def fetch(url, **kwargs):
            assert url.startswith(ORIGIN)
            captured.append(url)
            response = await remote.get(urlsplit(url).path)
            assert response.status == 200
            return await response.read()

        async def unexpected_interaction(*args, **kwargs):
            pytest.fail("cover fetching must not touch the interactions API")

        client, store = await app_client(tmp_path / "device", fetch, unexpected_interaction)
        async with client:
            await call(client, store, "cover", status=400, id="demo-pack", cover_sha256=digest)
            assert all(url.endswith(".json") for url in captured)
            browse = await call(client, store, "browse")
            assert browse["entries"][0]["cover_sha256"] == digest
            count = len(captured)
            await call(client, store, "cover", status=400, id="demo-pack", cover_sha256="b" * 64)
            await call(client, store, "cover", status=400, id="unknown-pack", cover_sha256=digest)
            assert len(captured) == count
            denied = await client.post("/api/modules/stores/cover?share=1", headers=HEADERS,
                                       json={"store_id": store, "id": "demo-pack", "cover_sha256": digest})
            assert denied.status == 403 and len(captured) == count
            result = await call(client, store, "cover", id="demo-pack", cover_sha256=digest,
                                url="https://other.example.org/fake.jpg")
            assert result["cover_data_url"].startswith("data:image/jpeg;base64,")
            assert captured[count:] == [ORIGIN + f"covers/{digest}.jpg"]
            stats = await call(client, store, "cover-cache-info")
            assert stats["files"] == 1 and stats["bytes"] == len(thumbnail)
            denied = await client.post("/api/modules/stores/cover-cache-clear?share=1", headers=HEADERS,
                                       json={"confirmed": True})
            assert denied.status == 403
            await call(client, store, "cover-cache-clear", status=400, confirmed=False)
            cleared = await call(client, store, "cover-cache-clear", confirmed=True)
            assert cleared["files"] == 0 and cleared["removed_files"] == 1 and cleared["failed_files"] == 0
            await call(client, store, "remove")
            await call(client, store, "cover", status=400, id="demo-pack", cover_sha256=digest)
            assert len(captured) == count + 1
        published = await remote.get(f"/covers/{digest}.jpg")
        assert published.status == 200 and published.content_type == "image/jpeg"
        assert await published.read() == thumbnail
        assert (await remote.get(f"/covers/{'b' * 64}.jpg")).status == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("matching", [False, True])
async def test_remote_bytes_must_match_digest_and_decode_as_jpeg(tmp_path, matching):
    img = png(64, 64)
    digest = hashlib.sha256(img).hexdigest() if matching else "a" * 64
    declared = catalog(item(pack()) | {"cover_sha256": digest})
    fetched = []

    async def fetch(url, **kwargs):
        fetched.append(url)
        return declared if url.endswith(".json") else img

    async def unexpected(*args, **kwargs):
        pytest.fail("cover fetching must not touch the interactions API")

    client, store = await app_client(tmp_path / "device", fetch, unexpected)
    async with client:
        await call(client, store, "browse")
        result = await call(client, store, "cover", status=400, id="demo-pack", cover_sha256=digest)
        assert "cover_data_url" not in result
        assert fetched[-1] == ORIGIN + f"covers/{digest}.jpg"
        await call(client, store, "browse")

