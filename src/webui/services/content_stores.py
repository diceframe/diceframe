"""Owner-managed static subscriptions. No Hub calls or automatic network requests."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import tempfile
from pathlib import Path
from urllib.parse import urljoin

from src.net.mirrors import MirrorManager
from src.net.store_downloads import request_store_json
from src.plugin_host.content_store_covers import ContentStoreCovers
from src.plugin_host.cover_cache import CoverCache
from src.plugin_host.package_limits import MAX_PLUGIN_PACKAGE_BYTES
from src.plugin_host.store_catalog import (
    MAX_STORE_BYTES, StoreSelection, invalid, parse_store, validate_store_url,
)
from src.plugin_host.store_interactions import StoreInteractions, project_interactions


class ContentStores:
    def __init__(self, data_dir: Path, host, refresh, *, fetch=MirrorManager.fetch_store_bytes,
                 interaction_request=request_store_json):
        self.path = data_dir / "_marketplace" / "content-stores.json"
        self.host = host
        self.refresh = refresh
        self.fetch = fetch
        self.lock = asyncio.Lock()
        self.download_slot = asyncio.Semaphore(1)
        self.covers = ContentStoreCovers(CoverCache(data_dir))
        self.interactions = StoreInteractions(
            data_dir, self._lookup, self._catalog, self.lock, request=interaction_request,
        )

    def subscriptions(self) -> list[dict]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, list) or any(
            not isinstance(s, dict) or not all(isinstance(s.get(k), str) for k in ("url", "id", "name"))
            for s in data
        ):
            raise invalid()
        return data

    def _save(self, stores):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".content-stores-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(stores, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            Path(temporary).replace(self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def list(self):
        stores = self.subscriptions()
        flags = self.interactions.flags([store["id"] for store in stores])
        return [{**store, **flags[store["id"]]} for store in stores]

    def _lookup(self, store_id):
        for store in self.subscriptions():
            if store["id"] == store_id:
                return validate_store_url(store["url"])
        raise invalid("changed")

    async def _catalog(self, url):
        return parse_store(await self.fetch(validate_store_url(url), max_bytes=MAX_STORE_BYTES))

    async def preview(self, url):
        data = await self._catalog(url)
        return {"name": data["name"], "digest": data["digest"], "count": len(data["entries"]),
                "url": validate_store_url(url)}

    async def add(self, url, digest):
        info = await self.preview(url)
        if digest != info["digest"]:
            raise invalid("changed")
        async with self.lock:
            stores = self.subscriptions()
            if any(store["url"] == info["url"] for store in stores):
                raise invalid("duplicate")
            record = {"id": secrets.token_hex(16), "name": info["name"], "url": info["url"]}
            self._save([*stores, record])
            return record

    async def remove(self, store_id, *, forget=False):
        async with self.lock:
            self._lookup(store_id)
            self.interactions.prepare_remove(store_id, forget=forget)
            self._save([s for s in self.subscriptions() if s["id"] != store_id])
            self.covers.discard(store_id)

    async def browse(self, store_id, *, remember_covers=True):
        url = self._lookup(store_id)
        if remember_covers:
            self.covers.discard(store_id)
        data = await self._catalog(url)
        self._lookup(store_id)
        if declaration := data.get("interactions"):
            data["interactions"] = project_interactions(url, declaration)
        data.update(self.interactions.flags([store_id])[store_id])
        for row in data["entries"]:
            selected = StoreSelection(store_id, row["id"], row["version"], row["artifact"]["sha256"])
            row["state"] = self.host.store_state(selected) if row["status"] == "active" else "blocked"
        if remember_covers:
            self.covers.remember(store_id, url, data["entries"])
        return data

    async def cover(self, store_id, package_id, digest):
        return await self.covers.read(self._lookup, self.fetch, store_id, package_id, digest)

    async def install(self, store_id, candidate):
        url = self._lookup(store_id)
        data = await self.browse(store_id, remember_covers=False)
        row = next((x for x in data["entries"] if x["id"] == candidate.get("id")), None)
        if (not row or row["state"] not in ("install", "update")
                or row["version"] != candidate.get("version") or row["artifact"] != candidate.get("artifact")):
            raise invalid("changed")
        artifact = row["artifact"]
        expected_fp = str(candidate.get("expected_impact_fingerprint") or "").strip()
        selection = StoreSelection(store_id, row["id"], row["version"], artifact["sha256"], row["state"])
        async with self.download_slot:
            return await self._download_and_publish(
                url, selection, row, expected_impact_fingerprint=expected_fp,
            )

    async def _download_and_publish(
        self, url, selection, row, *, expected_impact_fingerprint: str = "",
    ):
        store_id = selection.store_id
        if self._lookup(store_id) != url:
            raise invalid("changed")
        payload = await self.fetch(urljoin(url, row["artifact"]["path"]),
                                   max_bytes=MAX_PLUGIN_PACKAGE_BYTES, archive=True)
        # The listing may have been withdrawn while the archive was in flight.
        live = await self.browse(store_id, remember_covers=False)
        if not any(all(other[key] == row[key] for key in ("id", "artifact", "version", "state"))
                   for other in live["entries"]):
            raise invalid("changed")
        async with self.lock:
            if self._lookup(store_id) != url:
                raise invalid("changed")
            if expected_impact_fingerprint:
                await self.host.install_store_pack(
                    selection, payload, expected_impact_fingerprint=expected_impact_fingerprint,
                )
            else:
                await self.host.install_store_pack(selection, payload)
            self.refresh()
            return {"id": row["id"], "version": row["version"]}

    async def official_cover(self, package_id, digest):
        return await self.host.marketplace.covers.read(self.covers.cache, package_id, digest)
