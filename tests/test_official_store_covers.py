import asyncio
import hashlib
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from src.net.mirrors import FetchResult
from src.plugin_host.marketplace import PluginMarketplace
from src.webui.services.content_stores import ContentStores
from src.webui.services.modules import module_marketplace


def image():
    data = io.BytesIO()
    Image.new("RGB", (24, 20), (150, 10, 2)).save(data, "JPEG")
    return data.getvalue()


art = image()
digest = hashlib.sha256(art).hexdigest()
commit = "a" * 40


def catalog(**extra):
    return {"id": "map-pack", "name": "Atlas", "version": "1.2", "plugin_type": "content-pack",
            "approved_commit": commit, "commit_sha": "b" * 40, "update_policy": "notify",
            "repository_url": "https://github.com/example/atlas", **extra}


def setup(tmp_path, entry, *, hub=True):
    registry = {"schema_version": 1, "covers": {"map-pack": {"cover_sha256": digest, "commit_sha": commit}}}
    async def fetch(url, **kwargs):
        if url.endswith("covers/index.json"):
            return FetchResult(ok=True, data=json.dumps(registry).encode())
        assert url == f"https://raw.githubusercontent.com/diceframe/diceframe-plugins/main/covers/{digest}.jpg"
        return FetchResult(ok=True, data=art)
    mirrors = SimpleNamespace(download_bytes=AsyncMock(side_effect=fetch),
                              fetch_raw=AsyncMock(return_value=FetchResult(ok=True, data=json.dumps([entry]))))
    hub_client = SimpleNamespace(catalog=AsyncMock(return_value={"ok": True, "items": [entry]})) if hub else None
    market = PluginMarketplace(mirrors, hub_client=hub_client, cache_path=tmp_path / "catalog-cache.json")
    service = ContentStores(tmp_path, SimpleNamespace(marketplace=market), lambda: None)
    return market, service


@pytest.mark.asyncio
@pytest.mark.parametrize("hub", [True, False])
async def test_market_cover_projection_and_shared_cache(tmp_path, hub):
    market, stores = setup(tmp_path, catalog(cover_sha256=digest, capabilities=["content.map"], cover_url="https://untrusted.example/file"), hub=hub)
    result = await module_marketplace(SimpleNamespace(list_marketplace_plugins=market.list_plugins))
    row = result["modules"][0]
    assert row["cover_kind"] == "map"
    assert row["cover_sha256"] == digest and "cover_url" not in row
    market.mirrors.download_bytes.assert_not_called()
    with pytest.raises(ValueError):
        await stores.official_cover("another", digest)
    with pytest.raises(ValueError):
        await stores.official_cover("map-pack", "0" * 64)
    market.mirrors.download_bytes.assert_not_called()
    first = await stores.official_cover("map-pack", digest)
    assert first["cover_data_url"].startswith("data:image/jpeg;base64,")
    assert first == await stores.official_cover("map-pack", digest)
    assert market.mirrors.download_bytes.await_count == 1
    assert (await stores.covers.info())["files"] == 1
    await stores.covers.clear()
    await stores.official_cover("map-pack", digest)
    assert market.mirrors.download_bytes.await_count == 2


@pytest.mark.asyncio
async def test_legacy_hub_cover_lookup_bound_to_approved_commit(tmp_path):
    market, stores = setup(tmp_path, catalog())
    listing = await module_marketplace(SimpleNamespace(list_marketplace_plugins=market.list_plugins))
    assert listing["modules"][0]["cover_lookup"] is True
    results = await asyncio.gather(*(stores.official_cover("map-pack", None) for _ in range(3)))
    assert all(r["cover_data_url"].startswith("data:image/jpeg;base64,") for r in results)
    assert market.mirrors.download_bytes.await_count == 2
    other, client = setup(tmp_path, catalog(approved_commit="c" * 40))
    await other.list_plugins()
    with pytest.raises(ValueError):
        await client.official_cover("map-pack", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("flags", [{"status": "withdrawn"}, {"plugin_type": "tool"}, {"installable": False}])
async def test_unknown_or_ineligible_cover_is_not_downloaded(tmp_path, flags):
    market, stores = setup(tmp_path, catalog(cover_sha256=digest, **flags))
    await market.list_plugins()
    with pytest.raises(ValueError):
        await stores.official_cover("map-pack", digest)
    market.mirrors.download_bytes.assert_not_called()


@pytest.mark.asyncio
async def test_missing_legacy_index_entry_is_a_normal_default(tmp_path):
    market, stores = setup(tmp_path, catalog())
    await market.list_plugins()
    market.mirrors.download_bytes.side_effect = None
    market.mirrors.download_bytes.return_value = FetchResult(ok=True, data=b'{"schema_version":1,"covers":{}}')
    assert await stores.official_cover("map-pack", None) == {"cover_data_url": ""}
    assert market.mirrors.download_bytes.await_count == 1


@pytest.mark.asyncio
async def test_clear_during_official_index_fetch_prevents_cache_refill(tmp_path):
    market, stores = setup(tmp_path, catalog())
    await market.list_plugins()
    fetch = market.mirrors.download_bytes.side_effect

    async def clearing(url, **kwargs):
        if url.endswith("index.json"):
            await stores.covers.clear()
        return await fetch(url, **kwargs)

    market.mirrors.download_bytes.side_effect = clearing
    with pytest.raises(ValueError):
        await stores.official_cover("map-pack", None)
    assert (await stores.covers.info())["files"] == 0


@pytest.mark.asyncio
async def test_cancelled_lookup_does_not_lock_out_subsequent_official_covers(tmp_path):
    market, stores = setup(tmp_path, catalog())
    await market.list_plugins()
    fetch = market.mirrors.download_bytes.side_effect
    started = asyncio.Event()
    gate = asyncio.Event()
    first_call = True

    async def gated(url, **kwargs):
        nonlocal first_call
        if url.endswith("index.json") and first_call:
            first_call = False
            started.set()
            await gate.wait()
        return await fetch(url, **kwargs)

    market.mirrors.download_bytes.side_effect = gated
    aborted = asyncio.create_task(stores.official_cover("map-pack", None))
    await started.wait()
    aborted.cancel()
    with pytest.raises(asyncio.CancelledError):
        await aborted
    result = await stores.official_cover("map-pack", None)
    assert result["cover_data_url"].startswith("data:image/jpeg;base64,")


@pytest.mark.asyncio
async def test_updated_listing_commit_refreshes_legacy_index_within_ttl(tmp_path):
    new_commit = "d" * 40
    entries = [catalog()]
    registry = {"schema_version": 1, "covers": {"map-pack": {"cover_sha256": digest, "commit_sha": commit}}}

    async def fetch(url, **kwargs):
        if url.endswith("covers/index.json"):
            return FetchResult(ok=True, data=json.dumps(registry).encode())
        return FetchResult(ok=True, data=art)

    mirrors = SimpleNamespace(download_bytes=AsyncMock(side_effect=fetch),
                              fetch_raw=AsyncMock(side_effect=lambda *a, **k: FetchResult(ok=True, data=json.dumps(entries))))
    hub_client = SimpleNamespace(catalog=AsyncMock(side_effect=lambda **k: {"ok": True, "items": list(entries)}))
    market = PluginMarketplace(mirrors, hub_client=hub_client, cache_path=tmp_path / "catalog-cache.json")
    stores = ContentStores(tmp_path, SimpleNamespace(marketplace=market), lambda: None)

    await market.list_plugins()
    first = await stores.official_cover("map-pack", None)
    assert first["cover_data_url"].startswith("data:image/jpeg;base64,")

    # Listing advances to a new commit within the 600s index TTL.
    entries[0] = catalog(approved_commit=new_commit)
    registry["covers"]["map-pack"]["commit_sha"] = new_commit
    await market.list_plugins()
    refreshed = await stores.official_cover("map-pack", None)
    assert refreshed["cover_data_url"].startswith("data:image/jpeg;base64,")
