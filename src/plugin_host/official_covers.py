"""Bind official thumbnails to the active registry listing, never a browser-supplied URL."""
from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import time
from pathlib import Path

from .store_catalog import invalid
from .store_covers import MAX_THUMBNAIL_BYTES, cover_digest, cover_path

_INDEX_LIMIT = 2 * 1024 * 1024
_FETCH_TIMEOUT = 15.0
_COMMIT = re.compile("[0-9a-f]{40}")


class OfficialCovers:
    def __init__(self, mirrors, source, cache_path: Path | None):
        self._mirrors = mirrors
        self._root = f"https://raw.githubusercontent.com/{source.owner}/{source.repo}/{source.branch}/"
        self._file = cache_path.with_name("cover-index.json") if cache_path else None
        self._listed = {}
        self._index = {}
        self._index_loaded = False
        self._retry_at = 0.0
        self._fail_retry_at = 0.0
        self._lock = asyncio.Lock()

    def remember(self, plugins, *, hub):
        listed = {}
        for item in plugins:
            if (item["plugin_type"] != "content-pack" or not item["installable"]
                    or item["listing_status"] != "approved"):
                continue
            digest = item.get("cover_sha256")
            commit = item["approved_commit"] or item["commit_sha"]
            if not digest:
                if not hub or not _COMMIT.fullmatch(commit):
                    continue
                item["cover_lookup"] = True
            listed[item["id"]] = (digest, commit)
        if listed != self._listed:
            self._retry_at = 0.0
        self._listed = listed
        return plugins

    @staticmethod
    def _parse(raw):
        if not isinstance(raw, bytes) or len(raw) > _INDEX_LIMIT:
            return None
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            return None
        if (not isinstance(data, dict) or data.get("schema_version") != 1
                or not isinstance(data.get("covers"), dict)):
            return None
        return {key: row for key, row in data["covers"].items()
                if isinstance(row, dict) and cover_digest(row.get("cover_sha256"))}

    def _read_cached_index(self):
        if not self._file:
            return None
        try:
            with self._file.open("rb") as source:
                return self._parse(source.read(_INDEX_LIMIT + 1))
        except OSError:
            return None

    def _write_cached_index(self, payload: bytes) -> None:
        if not self._file:
            return
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(dir=self._file.parent, prefix=".cover-index-", suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                Path(temporary).replace(self._file)
            finally:
                Path(temporary).unlink(missing_ok=True)
        except OSError:
            return

    async def _lookup(self, package_id, commit):
        # Older Hub projections can omit the digest. Request one small index on demand
        # for the whole store, independently of listing, installation and game startup.
        async with self._lock:
            now = time.monotonic()
            if not self._index_loaded:
                cached = await asyncio.to_thread(self._read_cached_index)
                if cached is not None:
                    self._index = cached
                    self._index_loaded = True
            needs_refresh = now >= self._retry_at and now >= self._fail_retry_at
            if needs_refresh:
                try:
                    result = await asyncio.wait_for(
                        self._mirrors.download_bytes(
                            self._root + "covers/index.json", max_bytes=_INDEX_LIMIT, resolve=False,
                        ),
                        timeout=_FETCH_TIMEOUT,
                    )
                    fresh = self._parse(result.data) if result.ok else None
                    if fresh is not None:
                        self._index = fresh
                        self._index_loaded = True
                        self._retry_at = time.monotonic() + 600
                        self._fail_retry_at = 0.0
                        await asyncio.to_thread(self._write_cached_index, result.data)
                    else:
                        self._fail_retry_at = time.monotonic() + 30
                except (OSError, ValueError, TimeoutError):
                    self._fail_retry_at = time.monotonic() + 30
            if not self._index_loaded:
                raise invalid("fetch")
            row = self._index.get(package_id)
            if not row:
                return None
            if row.get("commit_sha") != commit:
                raise invalid("changed")
            return row["cover_sha256"]

    async def read(self, cache, package_id, digest):
        if not isinstance(package_id, str) or (digest is not None and not cover_digest(digest)):
            raise invalid()
        binding = self._listed.get(package_id)
        if not binding or digest != binding[0]:
            raise invalid("changed")
        generation = cache.generation
        resolved = digest or await self._lookup(package_id, binding[1])
        if generation != cache.generation or self._listed.get(package_id) != binding:
            raise invalid("changed")
        if resolved is None:
            return {"cover_data_url": ""}

        async def download():
            if self._listed.get(package_id) != binding:
                raise invalid("changed")
            response = await asyncio.wait_for(
                self._mirrors.download_bytes(
                    self._root + cover_path(resolved),
                    max_bytes=MAX_THUMBNAIL_BYTES, resolve=False,
                ),
                timeout=_FETCH_TIMEOUT,
            )
            if not response.ok or not isinstance(response.data, bytes):
                raise invalid("fetch")
            return response.data

        image = await cache.read_digest(resolved, download)
        if self._listed.get(package_id) != binding:
            raise invalid("changed")
        return {"cover_data_url": image}
