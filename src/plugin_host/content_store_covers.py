"""Scope third-party thumbnail reads to a recent owner browse."""
from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass
from urllib.parse import urljoin

from .cover_cache import CoverCache
from .store_catalog import invalid
from .store_covers import MAX_THUMBNAIL_BYTES, cover_digest, cover_path

_SNAPSHOT_LIFETIME_SECONDS = 900
_MAX_STORES = 16


@dataclass(frozen=True)
class _BrowseSnapshot:
    url: str
    expires: float
    covers: dict[str, str]


class ContentStoreCovers:
    def __init__(self, cache: CoverCache):
        self.cache = cache
        self._snapshots: OrderedDict[str, _BrowseSnapshot] = OrderedDict()

    def remember(self, store_id, url, entries):
        covers = {
            entry["id"]: entry["cover_sha256"] for entry in entries
            if entry["status"] == "active" and "cover_sha256" in entry
        }
        self.discard(store_id)
        if covers:
            self._snapshots[store_id] = _BrowseSnapshot(url, time.monotonic() + _SNAPSHOT_LIFETIME_SECONDS, covers)
            if len(self._snapshots) > _MAX_STORES:
                self._snapshots.popitem(last=False)

    def discard(self, store_id):
        self._snapshots.pop(store_id, None)

    def _authorize(self, lookup, store_id, package_id, digest):
        url = lookup(store_id)
        snapshot = self._snapshots.get(store_id)
        if (snapshot is None or snapshot.url != url or snapshot.expires <= time.monotonic()
                or snapshot.covers.get(package_id) != digest):
            raise invalid("changed")
        return url

    async def read(self, lookup, fetch, store_id, package_id, digest):
        if (not isinstance(store_id, str) or not isinstance(package_id, str) or len(package_id) > 128
                or not cover_digest(digest)):
            raise invalid()
        url = self._authorize(lookup, store_id, package_id, digest)

        async def download():
            self._authorize(lookup, store_id, package_id, digest)
            return await fetch(urljoin(url, cover_path(digest)), max_bytes=MAX_THUMBNAIL_BYTES)

        data_url = await self.cache.read_digest(digest, download, scope=url)
        self._authorize(lookup, store_id, package_id, digest)
        return {"cover_data_url": data_url}

    async def info(self):
        return await self.cache.info()

    async def clear(self):
        return await self.cache.clear()

