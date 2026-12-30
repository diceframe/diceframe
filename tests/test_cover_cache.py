"""Disk-backed cover cache shared by trusted catalog projections."""
import asyncio
import hashlib
import io
from pathlib import Path

import pytest
from PIL import Image

from src.plugin_host.cover_cache import CoverCache


def thumbnail(color):
    output = io.BytesIO()
    Image.new("RGB", (64, 36), color).save(output, "JPEG")
    data = output.getvalue()
    return hashlib.sha256(data).hexdigest(), data


def fetcher(data, hits):
    async def fetch():
        hits.append(data)
        await asyncio.sleep(0)
        return data
    return fetch


@pytest.mark.asyncio
async def test_cache_deduplicates_recovers_corruption_and_evicts(tmp_path):
    red, red_bytes = thumbnail("red")
    blue, blue_bytes = thumbnail("blue")
    cache = CoverCache(tmp_path, limit_bytes=max(len(red_bytes), len(blue_bytes)))
    hits = []
    fetch_red = fetcher(red_bytes, hits)
    first, second = await asyncio.gather(cache.read_digest(red, fetch_red), cache.read_digest(red, fetch_red))
    assert first == second and first.startswith("data:image/jpeg;base64,")
    assert hits == [red_bytes]
    fresh_instance = CoverCache(tmp_path)
    assert await fresh_instance.read_digest(red, fetch_red) == first
    assert hits == [red_bytes]
    (cache.directory / f"{red}.jpg").write_bytes(b"corrupt")
    assert await cache.read_digest(red, fetch_red) == first
    assert hits == [red_bytes, red_bytes]
    await cache.read_digest(blue, fetcher(blue_bytes, hits))
    assert not (cache.directory / f"{red}.jpg").exists()
    assert await cache.info() == {
        "files": 1, "bytes": len(blue_bytes), "limit_bytes": max(len(red_bytes), len(blue_bytes)),
    }


@pytest.mark.asyncio
async def test_clear_only_removes_owned_files_and_fences_pending_writes(tmp_path):
    first, first_bytes = thumbnail("red")
    pending, pending_bytes = thumbnail("green")
    cache = CoverCache(tmp_path)
    await cache.read_digest(first, fetcher(first_bytes, []))
    secret = cache.directory.parent / "content-store-credentials.json"
    secret.write_text("keep")
    other = cache.directory / "operator-notes.txt"
    other.write_text("keep")
    started, resume = asyncio.Event(), asyncio.Event()

    async def fetch():
        started.set()
        await resume.wait()
        return pending_bytes

    lookup = asyncio.create_task(cache.read_digest(pending, fetch))
    await started.wait()
    report = await cache.clear()
    assert report["files"] == 0 and report["bytes"] == 0
    assert report["removed_files"] == 1 and report["removed_bytes"] == len(first_bytes)
    assert report["failed_files"] == 0
    assert secret.read_text() == other.read_text() == "keep"
    resume.set()
    assert (await lookup).startswith("data:image/jpeg;base64,")
    assert (await cache.info())["files"] == 0
    await cache.read_digest(pending, fetcher(pending_bytes, []))
    assert (await cache.info())["files"] == 1


@pytest.mark.asyncio
async def test_cache_does_not_follow_symlinks(tmp_path):
    cover, image = thumbnail("red")
    cache = CoverCache(tmp_path)
    cache.directory.parent.mkdir(parents=True)
    target = tmp_path / "private"
    target.mkdir()
    secret = target / f"{cover}.jpg"
    secret.write_bytes(image)
    try:
        cache.directory.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("Creating directory links requires local filesystem permissions")
    hits = []
    await cache.read_digest(cover, fetcher(image, hits))
    assert hits == [image]
    assert (await cache.clear())["removed_files"] == 0
    assert secret.read_bytes() == image


@pytest.mark.asyncio
async def test_clear_reports_failed_files_without_claiming_their_bytes(tmp_path, monkeypatch):
    cover, image = thumbnail("red")
    cache = CoverCache(tmp_path)
    await cache.read_digest(cover, fetcher(image, []))
    unlink = Path.unlink

    def reject_cover(path, *args, **kwargs):
        if path == cache.directory / f"{cover}.jpg":
            raise PermissionError
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", reject_cover)
    report = await cache.clear()
    assert report["failed_files"] == 1 and report["removed_files"] == 0 and report["removed_bytes"] == 0
    assert report["files"] == 1 and report["bytes"] == len(image)



@pytest.mark.asyncio
async def test_failed_store_does_not_poison_another_store_download(tmp_path):
    from src.plugin_host.content_store_covers import ContentStoreCovers

    digest, data = thumbnail("blue")
    stores = ContentStoreCovers(CoverCache(tmp_path))
    sites = {name: f"https://{name}.example/store.json" for name in ("offline", "healthy")}
    for name, site in sites.items():
        stores.remember(name, site, [{"id": "art", "status": "active", "cover_sha256": digest}])

    async def fetch(url, **kwargs):
        if "offline.example" in url:
            await asyncio.sleep(0.05)
            raise OSError()
        return data

    failed, good = await asyncio.gather(*(
        stores.read(sites.get, fetch, site, "art", digest) for site in sites
    ), return_exceptions=True)
    assert isinstance(failed, OSError)
    assert good["cover_data_url"].startswith("data:image/jpeg;base64,")
    assert (await stores.info())["files"] == 1


@pytest.mark.asyncio
async def test_cached_cover_succeeds_when_pending_queue_is_full_and_orphan_cancels(tmp_path):
    from src.plugin_host.cover_cache import _MAX_PENDING

    cached_digest, cached_bytes = thumbnail("red")
    cache = CoverCache(tmp_path)
    expected = await cache.read_digest(cached_digest, fetcher(cached_bytes, []))
    gate = asyncio.Event()
    started = asyncio.Event()

    async def slow_fetch():
        started.set()
        await gate.wait()
        return cached_bytes

    pending = [
        asyncio.create_task(cache.read_digest(f"{i:064x}", slow_fetch, scope=f"s{i}"))
        for i in range(_MAX_PENDING)
    ]
    await started.wait()
    await asyncio.sleep(0)
    # Disk-cached covers bypass _MAX_PENDING entirely.
    assert await cache.read_digest(cached_digest, fetcher(cached_bytes, [])) == expected
    # Cancelling all waiters cancels orphan tasks and frees the pending queue.
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    await asyncio.sleep(0)
    assert len(cache._jobs) == 0
