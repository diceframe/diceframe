"""Centralized download timeout policy and streaming read helpers.

Feature modules should call these builders instead of hardcoding ad-hoc
``aiohttp.ClientTimeout`` values, so slow networks/mirrors are tuned in one
place. See :mod:`src.net` for the package boundary.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable

import aiohttp

from src.localization.messages import t

#: Per-attempt total timeout for small text/JSON fetches (``MirrorManager._fetch``).
SMALL_FETCH_TIMEOUT_SEC = 30
#: Streaming downloads: connect / sock_connect budget.
STREAMING_CONNECT_TIMEOUT_SEC = 30
#: Streaming downloads: allowed silence between chunks (no total deadline).
STREAMING_SOCK_READ_TIMEOUT_SEC = 90
#: Model weights (~tens to hundreds of MB) are slow; allow a long total.
MODEL_WEIGHT_TIMEOUT_SEC = 1800
MODEL_WEIGHT_CONNECT_TIMEOUT_SEC = 30
MODEL_WEIGHT_SOCK_READ_TIMEOUT_SEC = 120
#: Local TTS model weights (Kokoro, ~175 MB total across files).
TTS_WEIGHT_TIMEOUT_SEC = 1200
TTS_WEIGHT_CONNECT_TIMEOUT_SEC = 30
#: TTS source manifest is a tiny JSON document.
TTS_MANIFEST_TIMEOUT_SEC = 20
TTS_MANIFEST_CONNECT_TIMEOUT_SEC = 10
#: UI bundle direct-download fallback (zip up to 64 MB).
UI_BUNDLE_DIRECT_TIMEOUT_SEC = 300
#: Community store archive downloads must have a total deadline to avoid slow-drip slot lockups.
STORE_ARCHIVE_TIMEOUT_SEC = 300
#: Per-attempt timeout for official store cover index and thumbnail fetches.
COVER_FETCH_TIMEOUT_SEC = 15

#: Chunk size used when streaming large responses into memory.
DOWNLOAD_CHUNK_SIZE = 64 * 1024

ProgressCallback = Callable[[int, int], Any]


def small_fetch_timeout(timeout_sec: int = SMALL_FETCH_TIMEOUT_SEC) -> aiohttp.ClientTimeout:
    """Per-attempt timeout for small text/JSON requests."""
    return aiohttp.ClientTimeout(total=int(timeout_sec))


def streaming_timeout(
    *,
    connect_sec: int = STREAMING_CONNECT_TIMEOUT_SEC,
    sock_read_sec: int = STREAMING_SOCK_READ_TIMEOUT_SEC,
) -> aiohttp.ClientTimeout:
    """Timeout for large streaming downloads without a total deadline."""
    return aiohttp.ClientTimeout(
        total=None,
        connect=int(connect_sec),
        sock_connect=int(connect_sec),
        sock_read=int(sock_read_sec),
    )


def model_weight_timeout() -> aiohttp.ClientTimeout:
    """Timeout for embedding/local model weight downloads (per candidate)."""
    return aiohttp.ClientTimeout(
        total=MODEL_WEIGHT_TIMEOUT_SEC,
        connect=MODEL_WEIGHT_CONNECT_TIMEOUT_SEC,
        sock_read=MODEL_WEIGHT_SOCK_READ_TIMEOUT_SEC,
    )


def tts_weight_timeout() -> aiohttp.ClientTimeout:
    """Timeout for local TTS model weight downloads."""
    return aiohttp.ClientTimeout(
        total=TTS_WEIGHT_TIMEOUT_SEC,
        connect=TTS_WEIGHT_CONNECT_TIMEOUT_SEC,
    )


def tts_manifest_timeout() -> aiohttp.ClientTimeout:
    """Timeout for the small TTS source-manifest JSON document."""
    return aiohttp.ClientTimeout(
        total=TTS_MANIFEST_TIMEOUT_SEC,
        connect=TTS_MANIFEST_CONNECT_TIMEOUT_SEC,
    )


def ui_bundle_direct_timeout() -> aiohttp.ClientTimeout:
    """Timeout for the direct (non-mirror) UI bundle download fallback."""
    return aiohttp.ClientTimeout(total=UI_BUNDLE_DIRECT_TIMEOUT_SEC)


def store_archive_timeout(
    *,
    total_sec: int = STORE_ARCHIVE_TIMEOUT_SEC,
    connect_sec: int = STREAMING_CONNECT_TIMEOUT_SEC,
    sock_read_sec: int = STREAMING_SOCK_READ_TIMEOUT_SEC,
) -> aiohttp.ClientTimeout:
    """Timeout for community store archive downloads with a hard total deadline."""
    return aiohttp.ClientTimeout(
        total=int(total_sec),
        connect=int(connect_sec),
        sock_connect=int(connect_sec),
        sock_read=int(sock_read_sec),
    )


def cover_fetch_timeout(timeout_sec: int = COVER_FETCH_TIMEOUT_SEC) -> aiohttp.ClientTimeout:
    """Per-attempt timeout for official cover index and thumbnail fetches."""
    return aiohttp.ClientTimeout(total=int(timeout_sec))


async def _report_progress(on_progress: ProgressCallback | None, done: int, total: int) -> None:
    if on_progress is None:
        return
    result = on_progress(done, total)
    if inspect.isawaitable(result):
        await result


async def read_response_bytes(
    response: Any,
    *,
    max_bytes: int | None = None,
    on_progress: ProgressCallback | None = None,
    chunk_size: int = DOWNLOAD_CHUNK_SIZE,
) -> bytes:
    """Stream a response body into memory with an optional size limit/progress.

    Shared by the streaming download-to-bytes path (e.g. plugin packages) so
    those downloads are not bound by the small-fetch total timeout.
    """
    raw_total = getattr(response, "content_length", None)
    total = int(raw_total) if raw_total else 0
    chunks = bytearray()
    async for chunk in response.content.iter_chunked(chunk_size):
        if not chunk:
            continue
        chunks.extend(chunk)
        if max_bytes is not None and len(chunks) > max_bytes:
            raise ValueError(t("net.mirrors.download_too_large", max_bytes=max_bytes))
        await _report_progress(on_progress, len(chunks), total)
    if total and len(chunks) != total:
        raise ValueError(t(
            "net.mirrors.download_incomplete",
            expected=total,
            actual=len(chunks),
        ))
    return bytes(chunks)
