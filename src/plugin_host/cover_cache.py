"""Private and bounded content-addressed cache for marketplace thumbnails."""
from __future__ import annotations

import asyncio
import base64
import os
import stat
import tempfile
import threading
from pathlib import Path

from .store_catalog import invalid
from .store_covers import MAX_THUMBNAIL_BYTES, cover_digest, validate_store_thumbnail

COVER_CACHE_LIMIT_BYTES = 64 * 1024 * 1024
_MAX_FILES = 512
_MAX_PENDING = 32


class CoverCache:
    def __init__(self, data_dir: Path, *, limit_bytes=COVER_CACHE_LIMIT_BYTES):
        if limit_bytes <= 0:
            raise ValueError("Cover cache size must be positive")
        self.directory = data_dir.resolve() / "_marketplace" / "cover-cache-v1"
        self.limit_bytes = limit_bytes
        self._disk_lock = threading.Lock()
        self._generation = 0
        self._jobs: dict[tuple[int, str, str], asyncio.Task[str]] = {}
        self._waiters: dict[tuple[int, str, str], int] = {}
        self._slots = asyncio.Semaphore(4)

    @property
    def generation(self) -> int:
        return self._generation

    async def read_digest(self, digest, fetch, *, scope: str = "official") -> str:
        """Read a cover after its caller verifies catalog membership and origin."""
        if not cover_digest(digest):
            raise invalid()
        generation = self._generation
        cached = await asyncio.to_thread(self._load, generation, digest)
        if cached is not None:
            return "data:image/jpeg;base64," + base64.b64encode(cached).decode("ascii")
        key = (generation, digest, scope)
        task = self._jobs.get(key)
        if task is None:
            if len(self._jobs) >= _MAX_PENDING:
                raise invalid("fetch")
            task = asyncio.create_task(self._read(key, fetch))
            self._jobs[key] = task
            self._waiters[key] = 0
            task.add_done_callback(lambda done: self._finish(key, done))
        self._waiters[key] = self._waiters.get(key, 0) + 1
        try:
            return await asyncio.shield(task)
        finally:
            remaining = self._waiters.get(key, 1) - 1
            if remaining <= 0:
                self._waiters.pop(key, None)
                if not task.done():
                    self._jobs.pop(key, None)
                    task.cancel()
            else:
                self._waiters[key] = remaining

    def _finish(self, key, done):
        if self._jobs.get(key) is done:
            self._jobs.pop(key, None)
            self._waiters.pop(key, None)
        if not done.cancelled():
            done.exception()

    async def _read(self, key, fetch):
        generation, digest, _ = key
        async with self._slots:
            clean = await asyncio.to_thread(self._load, generation, digest)
            if clean is None:
                data = await fetch()
                if not isinstance(data, bytes):
                    raise invalid()
                clean = await asyncio.to_thread(validate_store_thumbnail, data, digest)
                if clean is None:
                    raise invalid()
                await asyncio.to_thread(self._publish, generation, digest, data)
        return "data:image/jpeg;base64," + base64.b64encode(clean).decode("ascii")

    def _safe_directory(self, *, create=False):
        directory = self.directory
        if directory.resolve() != directory:
            return None
        if create:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        return directory if directory.is_dir() else None

    @staticmethod
    def _entry_info(path):
        try:
            details = path.lstat()
        except OSError:
            return None
        return details if stat.S_ISREG(details.st_mode) else None

    def _entries(self):
        directory = self._safe_directory()
        if directory is None:
            return []
        return [(path, details) for path in directory.iterdir()
                if path.suffix == ".jpg" and cover_digest(path.stem)
                and (details := self._entry_info(path)) is not None]

    def _read_raw_locked(self, generation, digest):
        with self._disk_lock:
            try:
                directory = self._safe_directory()
                if directory is None or generation != self._generation:
                    return None, None, None
                path = directory / f"{digest}.jpg"
                previous = self._entry_info(path)
                if previous is None:
                    return None, None, None
                flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                fd = os.open(path, flags | getattr(os, "O_NONBLOCK", 0))
                with os.fdopen(fd, "rb") as handle:
                    if not os.path.samestat(previous, os.fstat(handle.fileno())):
                        return None, None, None
                    raw = handle.read(MAX_THUMBNAIL_BYTES + 1)
                return path, previous, raw
            except (OSError, RuntimeError, NotImplementedError):
                return None, None, None

    def _load(self, generation, digest):
        path, previous, raw = self._read_raw_locked(generation, digest)
        if path is None or previous is None or raw is None:
            return None
        clean = validate_store_thumbnail(raw, digest)
        with self._disk_lock:
            try:
                current = self._entry_info(path)
                if current is None or not os.path.samestat(previous, current):
                    return clean
                if clean is None:
                    path.unlink(missing_ok=True)
                elif previous.st_nlink == 1 and os.utime in os.supports_follow_symlinks:
                    try:
                        os.utime(path, follow_symlinks=False)
                    except OSError:
                        pass
            except (OSError, RuntimeError, NotImplementedError):
                pass
        return clean

    def _publish(self, generation, digest, data):
        with self._disk_lock:
            try:
                if generation != self._generation or len(data) > self.limit_bytes:
                    return
                directory = self._safe_directory(create=True)
                if directory is None:
                    return
                destination = directory / f"{digest}.jpg"
                if destination.is_symlink():
                    return
                fd, temporary = tempfile.mkstemp(dir=directory, prefix=".cover-", suffix=".tmp")
                try:
                    with os.fdopen(fd, "wb") as file:
                        file.write(data)
                        file.flush()
                        os.fsync(file.fileno())
                    Path(temporary).replace(destination)
                finally:
                    Path(temporary).unlink(missing_ok=True)
                self._evict(destination)
            except (OSError, RuntimeError):
                # An unwritable cache never blocks an otherwise valid cover.
                return

    def _evict(self, destination):
        entries = sorted(self._entries(), key=lambda entry: (entry[0] == destination, entry[1].st_mtime_ns))
        size = sum(details.st_size for _, details in entries)
        count = len(entries)
        for path, details in entries:
            if size <= self.limit_bytes and count <= _MAX_FILES:
                break
            try:
                path.unlink()
            except OSError:
                continue
            size -= details.st_size
            count -= 1

    async def info(self) -> dict:
        return await asyncio.to_thread(self._info)

    def _info(self):
        with self._disk_lock:
            return self._report()

    def _report(self):
        entries = self._entries()
        return {"files": len(entries), "bytes": sum(details.st_size for _, details in entries),
                "limit_bytes": self.limit_bytes}

    async def clear(self) -> dict:
        self._generation += 1
        stale = [key for key in self._jobs if key[0] < self._generation]
        for key in stale:
            task = self._jobs.pop(key, None)
            if self._waiters.get(key, 0) <= 0:
                self._waiters.pop(key, None)
                if task is not None and not task.done():
                    task.cancel()
        return await asyncio.to_thread(self._clear)

    def _clear(self):
        with self._disk_lock:
            removed_files = removed_bytes = failed_files = 0
            for path, details in self._entries():
                try:
                    path.unlink()
                except OSError:
                    failed_files += 1
                    continue
                removed_files += 1
                removed_bytes += details.st_size
            return {**self._report(), "removed_files": removed_files, "removed_bytes": removed_bytes,
                    "failed_files": failed_files}
