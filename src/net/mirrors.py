"""Mirror-aware outbound HTTP helpers for public downloads."""

from __future__ import annotations

import asyncio
import inspect
import ipaddress
import json
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import aiohttp
from src.localization.messages import t
from src.net.downloads import (
    SMALL_FETCH_TIMEOUT_SEC,
    read_response_bytes,
    small_fetch_timeout,
    streaming_timeout,
)


DEFAULT_MARKETPLACE_OWNER = "diceframe"
DEFAULT_MARKETPLACE_REPO = "diceframe-plugins"
DEFAULT_MARKETPLACE_BRANCH = "main"
DEFAULT_MARKETPLACE_FILE = "plugin_details.json"

DEFAULT_MIRRORS: list[dict[str, Any]] = [
    {
        "id": "gitproxy-mrhjx",
        "name": "gitproxy.mrhjx.cn",
        "raw_prefix": "https://gitproxy.mrhjx.cn/https://raw.githubusercontent.com",
        "clone_prefix": "https://gitproxy.mrhjx.cn/https://github.com",
        "enabled": True,
        "priority": 1,
    },
    {
        "id": "ghproxy-vip",
        "name": "ghproxy.vip",
        "raw_prefix": "https://ghproxy.vip/https://raw.githubusercontent.com",
        "clone_prefix": "https://ghproxy.vip/https://github.com",
        "enabled": True,
        "priority": 2,
    },
    {
        "id": "github",
        "name": "GitHub 官方源",
        "raw_prefix": "https://raw.githubusercontent.com",
        "clone_prefix": "https://github.com",
        "enabled": True,
        "priority": 3,
    },
    {
        "id": "gh-proxy-com",
        "name": "gh-proxy.com",
        "raw_prefix": "https://gh-proxy.com/https://raw.githubusercontent.com",
        "clone_prefix": "https://gh-proxy.com/https://github.com",
        "enabled": True,
        "priority": 4,
    },
    {
        "id": "v6-gh-proxy",
        "name": "v6.gh-proxy.org",
        "raw_prefix": "https://v6.gh-proxy.org/https://raw.githubusercontent.com",
        "clone_prefix": "https://v6.gh-proxy.org/https://github.com",
        "enabled": True,
        "priority": 5,
    },
    {
        "id": "cdn-gh-proxy-com",
        "name": "cdn.gh-proxy.com",
        "raw_prefix": "https://cdn.gh-proxy.com/https://raw.githubusercontent.com",
        "clone_prefix": "https://cdn.gh-proxy.com/https://github.com",
        "enabled": True,
        "priority": 6,
    },
]


@dataclass(frozen=True)
class FetchResult:
    ok: bool
    data: str | bytes | None = None
    error: str = ""
    url: str = ""
    mirror_id: str = ""
    mirror_name: str = ""
    mirror_index: int = 0
    total_mirrors: int = 0
    attempts: int = 0
    elapsed_ms: int = 0
    status: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "data": self.data,
            "error": self.error,
            "url": self.url,
            "mirror_id": self.mirror_id,
            "mirror_name": self.mirror_name,
            "mirror_index": self.mirror_index,
            "total_mirrors": self.total_mirrors,
            "attempts": self.attempts,
            "elapsed_ms": self.elapsed_ms,
            "status": self.status,
        }


class MirrorManager:
    def __init__(
        self,
        config_path: Path,
        *,
        timeout_sec: int = SMALL_FETCH_TIMEOUT_SEC,
        max_attempts: int = 2,
        proxy_url: str | Callable[[], str] = "",
    ) -> None:
        self.config_path = config_path
        self.timeout_sec = timeout_sec
        self.max_attempts = max_attempts
        # Optional outbound proxy; a callable is resolved per request.
        self.proxy_url = proxy_url
        self.mirrors = self._load()

    def _proxy_kwargs(self) -> dict[str, Any]:
        source = self.proxy_url
        if callable(source):
            source = source()
        proxy = str(source or "").strip()
        return {"proxy": proxy} if proxy else {}

    @staticmethod
    def _attempts_for_mirrors(mirrors: list[dict[str, Any]], max_attempts: int) -> int:
        """Fail over to the next mirror immediately when several are available."""
        return max_attempts if len(mirrors) == 1 else 1

    def list(self) -> list[dict[str, Any]]:
        return [dict(mirror) for mirror in sorted(self.mirrors, key=lambda item: int(item.get("priority", 999)))]

    def enabled(self) -> list[dict[str, Any]]:
        enabled = [mirror for mirror in self.list() if mirror.get("enabled")]
        return sorted(enabled, key=lambda mirror: 0 if mirror.get("id") == "github" else 1)

    def download_order(self) -> list[dict[str, Any]]:
        """Mirror order for large downloads: honor the user's configured priority."""
        return [mirror for mirror in self.list() if mirror.get("enabled")]

    def add(self, data: dict[str, Any]) -> dict[str, Any]:
        mirror_id = _clean_id(data.get("id"))
        if any(mirror.get("id") == mirror_id for mirror in self.mirrors):
            raise ValueError(t("net.mirrors.mirror_id_exists", mirror_id=mirror_id))
        mirror = self._normalize(data, default_priority=self._next_priority())
        self.mirrors.append(mirror)
        self._save()
        return dict(mirror)

    def update(self, mirror_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        for index, mirror in enumerate(self.mirrors):
            if mirror.get("id") == mirror_id:
                updated = dict(mirror)
                for key in ("name", "raw_prefix", "clone_prefix", "enabled", "priority"):
                    if key in patch:
                        updated[key] = patch[key]
                self.mirrors[index] = self._normalize(updated, default_priority=int(mirror.get("priority", 999)))
                self._save()
                return dict(self.mirrors[index])
        raise KeyError(t("net.mirrors.mirror_missing", mirror_id=mirror_id))

    def delete(self, mirror_id: str) -> dict[str, Any]:
        for index, mirror in enumerate(self.mirrors):
            if mirror.get("id") == mirror_id:
                removed = self.mirrors.pop(index)
                self._save()
                return {"id": mirror_id, "deleted": True, "name": removed.get("name", mirror_id)}
        raise KeyError(t("net.mirrors.mirror_missing", mirror_id=mirror_id))

    async def test(self, mirror_id: str = "") -> dict[str, Any]:
        if mirror_id:
            mirror = self._require(mirror_id)
            mirrors = [mirror]
        else:
            mirrors = self.enabled()
        if not mirrors:
            raise ValueError(t("net.mirrors.no_enabled_mirror"))
        results = []
        for index, mirror in enumerate(mirrors, 1):
            url = self.raw_url(
                DEFAULT_MARKETPLACE_OWNER,
                DEFAULT_MARKETPLACE_REPO,
                DEFAULT_MARKETPLACE_BRANCH,
                DEFAULT_MARKETPLACE_FILE,
                mirror,
            )
            result = await self._fetch(url, mirror, index, len(mirrors), binary=False, max_attempts=1)
            result_data = result.to_dict()
            result_data.pop("data", None)
            results.append(result_data)
        return {"ok": any(item["ok"] for item in results), "results": results}

    async def fetch_raw(
        self,
        owner: str,
        repo: str,
        branch: str,
        file_path: str,
        *,
        mirror_id: str = "",
    ) -> FetchResult:
        mirrors = [self._require(mirror_id)] if mirror_id else self.enabled()
        if not mirrors:
            return FetchResult(ok=False, error="没有启用的镜像源")
        per_mirror_attempts = self._attempts_for_mirrors(mirrors, self.max_attempts)
        last = FetchResult(ok=False, error="未尝试")
        for index, mirror in enumerate(mirrors, 1):
            url = self.raw_url(owner, repo, branch, file_path, mirror)
            last = await self._fetch(
                url,
                mirror,
                index,
                len(mirrors),
                binary=False,
                max_attempts=per_mirror_attempts,
            )
            if last.ok:
                return last
        return FetchResult(
            ok=False,
            error=f"所有镜像源均失败：{last.error}",
            mirror_index=len(mirrors),
            total_mirrors=len(mirrors),
            attempts=len(mirrors) * per_mirror_attempts,
        )

    async def fetch_github_url(
        self,
        url: str,
        *,
        mirror_id: str = "",
        binary: bool = False,
        max_bytes: int | None = None,
        resolve: bool = True,
    ) -> FetchResult:
        normalized_url = validate_public_http_url(url, resolve=resolve)
        mirrors = [self._require(mirror_id)] if mirror_id else self.enabled()
        if not mirrors:
            return await self._fetch(
                normalized_url,
                {"id": "direct", "name": "直接访问"},
                1,
                1,
                binary=binary,
                max_bytes=max_bytes,
                max_attempts=self.max_attempts,
            )
        per_mirror_attempts = self._attempts_for_mirrors(mirrors, self.max_attempts)
        last = FetchResult(ok=False, error="未尝试")
        for index, mirror in enumerate(mirrors, 1):
            mirrored_url = self.mirror_github_url(normalized_url, mirror)
            last = await self._fetch(
                mirrored_url,
                mirror,
                index,
                len(mirrors),
                binary=binary,
                max_bytes=max_bytes,
                max_attempts=per_mirror_attempts,
            )
            if last.ok:
                return last
        return FetchResult(
            ok=False,
            error=f"所有镜像源均失败：{last.error}",
            attempts=len(mirrors) * per_mirror_attempts,
        )

    async def fetch_github_api(self, api_path: str, *, mirror_id: str = "", official_first: bool = False) -> FetchResult:
        clean_path = "/" + api_path.strip("/")
        mirrors = [self._require(mirror_id)] if mirror_id else self.enabled()
        if official_first and not mirror_id:
            mirrors = sorted(mirrors, key=lambda mirror: 0 if mirror.get("id") == "github" else 1)
        if not mirrors:
            return await self._fetch(
                f"https://api.github.com{clean_path}",
                {"id": "direct", "name": "直接访问"},
                1,
                1,
                binary=False,
                max_attempts=self.max_attempts,
            )
        per_mirror_attempts = self._attempts_for_mirrors(mirrors, self.max_attempts)
        last = FetchResult(ok=False, error="未尝试")
        for index, mirror in enumerate(mirrors, 1):
            url = self.github_api_url(clean_path, mirror)
            last = await self._fetch(
                url,
                mirror,
                index,
                len(mirrors),
                binary=False,
                max_attempts=per_mirror_attempts,
            )
            if last.ok:
                return last
        return FetchResult(
            ok=False,
            error=f"所有镜像源均失败：{last.error}",
            attempts=len(mirrors) * per_mirror_attempts,
        )

    async def download_to_file(
        self,
        url: str,
        target_path: Path,
        *,
        mirror_id: str = "",
        max_bytes: int | None = None,
        on_progress: Callable[[int, int], Any] | None = None,
        resolve: bool = True,
    ) -> FetchResult:
        """流式下载大文件到 target_path（经多镜像降级），支持进度回调。

        与 fetch_github_url 不同，本方法逐 chunk 写盘而非全部读入内存，
        适合 release zip 等大文件。on_progress(downloaded, total) 在每个 chunk
        后调用（total 为 0 表示未知长度），可为同步或异步回调。
        resolve=False 时跳过 DNS 解析与私网地址校验，适用于 Docker/虚拟网卡
        环境下公网域名可能解析到内网地址的场景。
        """
        normalized_url = validate_public_http_url(url, resolve=resolve)
        mirrors = [self._require(mirror_id)] if mirror_id else self.download_order()
        if not mirrors:
            return await self._download_to_file(
                normalized_url,
                {"id": "direct", "name": "直接访问"},
                1,
                1,
                target_path,
                max_bytes=max_bytes,
                on_progress=on_progress,
            )
        # With several mirrors, fail over to the next mirror immediately instead of
        # wasting another attempt (and restarting from zero) on the same slow source.
        per_mirror_attempts = self._attempts_for_mirrors(mirrors, self.max_attempts)
        last = FetchResult(ok=False, error="未尝试")
        for index, mirror in enumerate(mirrors, 1):
            mirrored_url = self.mirror_github_url(normalized_url, mirror)
            last = await self._download_to_file(
                mirrored_url,
                mirror,
                index,
                len(mirrors),
                target_path,
                max_bytes=max_bytes,
                on_progress=on_progress,
                attempts=per_mirror_attempts,
            )
            if last.ok:
                return last
        return FetchResult(
            ok=False,
            error=f"所有镜像源均失败：{last.error}",
            attempts=len(mirrors) * per_mirror_attempts,
        )

    @staticmethod
    async def fetch_store_bytes(url: str, *, max_bytes: int, archive: bool = False) -> bytes:
        """Private subscriptions must never be sent to the public mirror pool."""
        from .store_downloads import fetch_store_bytes

        return await fetch_store_bytes(url, max_bytes=max_bytes, archive=archive)

    async def download_bytes(
        self,
        url: str,
        *,
        mirror_id: str = "",
        max_bytes: int | None = None,
        on_progress: Callable[[int, int], Any] | None = None,
        resolve: bool = True,
    ) -> FetchResult:
        """流式下载二进制内容到内存（经多镜像降级），使用流式超时策略。

        适合插件归档等中等大小但不应受小请求总时限约束的下载。与
        download_to_file 一致：多镜像时每个镜像只尝试一次，仅单一来源时使用
        max_attempts 重试。
        """
        normalized_url = validate_public_http_url(url, resolve=resolve)
        mirrors = [self._require(mirror_id)] if mirror_id else self.download_order()
        if not mirrors:
            return await self._download_bytes(
                normalized_url,
                {"id": "direct", "name": t("net.mirrors.direct_access")},
                1,
                1,
                max_bytes=max_bytes,
                on_progress=on_progress,
            )
        per_mirror_attempts = self._attempts_for_mirrors(mirrors, self.max_attempts)
        last = FetchResult(ok=False, error=t("net.mirrors.not_attempted"))
        for index, mirror in enumerate(mirrors, 1):
            mirrored_url = self.mirror_github_url(normalized_url, mirror)
            last = await self._download_bytes(
                mirrored_url,
                mirror,
                index,
                len(mirrors),
                max_bytes=max_bytes,
                on_progress=on_progress,
                attempts=per_mirror_attempts,
            )
            if last.ok:
                return last
        return FetchResult(
            ok=False,
            error=t("net.mirrors.all_mirrors_failed", error=last.error),
            attempts=len(mirrors) * per_mirror_attempts,
        )

    def raw_url(self, owner: str, repo: str, branch: str, file_path: str, mirror: dict[str, Any]) -> str:
        raw_prefix = validate_public_http_url(str(mirror.get("raw_prefix", ""))).rstrip("/")
        clean_path = "/".join(part.strip("/") for part in (owner, repo, branch, file_path) if part)
        return f"{raw_prefix}/{clean_path}"

    def github_api_url(self, api_path: str, mirror: dict[str, Any]) -> str:
        clone_prefix = validate_public_http_url(str(mirror.get("clone_prefix", ""))).rstrip("/")
        if clone_prefix == "https://github.com":
            return f"https://api.github.com{api_path}"
        if clone_prefix.endswith("/https://github.com"):
            return clone_prefix[: -len("/https://github.com")] + f"/https://api.github.com{api_path}"
        return f"https://api.github.com{api_path}"

    def mirror_github_url(self, url: str, mirror: dict[str, Any]) -> str:
        # 目标 URL 已在 fetch_github_url 里按调用方要求校验；镜像前缀在加载配置时
        # 已校验。这里若再做同步 DNS（resolve=True）会在事件循环里阻塞整个服务。
        parsed = urlparse(validate_public_http_url(url, resolve=False))
        hostname = (parsed.hostname or "").lower()
        path_and_query = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        if hostname == "raw.githubusercontent.com":
            prefix = validate_public_http_url(str(mirror.get("raw_prefix", "")), resolve=False).rstrip("/")
            return prefix + path_and_query
        if hostname == "github.com":
            prefix = validate_public_http_url(str(mirror.get("clone_prefix", "")), resolve=False).rstrip("/")
            return prefix + path_and_query
        return url

    def _load(self) -> list[dict[str, Any]]:
        if not self.config_path.exists():
            mirrors = [dict(item) for item in DEFAULT_MIRRORS]
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            self.config_path.write_text(json.dumps({"mirrors": mirrors}, ensure_ascii=False, indent=2), encoding="utf-8")
            return mirrors
        data = json.loads(self.config_path.read_text(encoding="utf-8"))
        mirrors = data.get("mirrors") if isinstance(data, dict) else None
        if not isinstance(mirrors, list) or not mirrors:
            return [dict(item) for item in DEFAULT_MIRRORS]
        return [self._normalize(item, default_priority=index + 1) for index, item in enumerate(mirrors)]

    def _save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.config_path.with_suffix(self.config_path.suffix + ".tmp")
        temp.write_text(json.dumps({"mirrors": self.list()}, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.config_path)

    def _normalize(self, data: dict[str, Any], *, default_priority: int) -> dict[str, Any]:
        mirror_id = _clean_id(data.get("id"))
        name = str(data.get("name") or mirror_id).strip()
        raw_prefix = validate_public_http_url(str(data.get("raw_prefix") or ""), resolve=False).rstrip("/")
        clone_prefix = validate_public_http_url(str(data.get("clone_prefix") or ""), resolve=False).rstrip("/")
        priority = int(data.get("priority") or default_priority)
        return {
            "id": mirror_id,
            "name": name,
            "raw_prefix": raw_prefix,
            "clone_prefix": clone_prefix,
            "enabled": bool(data.get("enabled", True)),
            "priority": max(1, priority),
        }

    def _next_priority(self) -> int:
        return max((int(mirror.get("priority", 0)) for mirror in self.mirrors), default=0) + 1

    def _require(self, mirror_id: str) -> dict[str, Any]:
        for mirror in self.mirrors:
            if mirror.get("id") == mirror_id:
                return dict(mirror)
        raise KeyError(t("net.mirrors.mirror_missing", mirror_id=mirror_id))

    async def _fetch(
        self,
        url: str,
        mirror: dict[str, Any],
        mirror_index: int,
        total_mirrors: int,
        *,
        binary: bool,
        max_attempts: int | None = None,
        max_bytes: int | None = None,
    ) -> FetchResult:
        started = time.perf_counter()
        attempts = max_attempts or self.max_attempts
        last_error = ""
        last_status = 0
        timeout = small_fetch_timeout(self.timeout_sec)
        proxy_kwargs = self._proxy_kwargs()
        headers = {"User-Agent": "DiceFrame plugin marketplace"}
        for attempt in range(1, attempts + 1):
            try:
                async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                    async with session.get(url, **proxy_kwargs) as response:
                        last_status = response.status
                        if response.status >= 400:
                            text = await response.text()
                            last_error = f"HTTP {response.status}: {text[:160]}"
                            continue
                        if max_bytes and response.content_length and response.content_length > max_bytes:
                            last_error = f"下载内容超过限制：{max_bytes} bytes"
                            continue
                        if max_bytes:
                            chunks = bytearray()
                            async for chunk in response.content.iter_chunked(64 * 1024):
                                chunks.extend(chunk)
                                if len(chunks) > max_bytes:
                                    raise ValueError(t("net.mirrors.download_too_large", max_bytes=max_bytes))
                            raw = bytes(chunks)
                            data: str | bytes = raw if binary else raw.decode("utf-8")
                        else:
                            data = await response.read() if binary else await response.text()
                        return FetchResult(
                            ok=True,
                            data=data,
                            url=url,
                            mirror_id=str(mirror.get("id", "")),
                            mirror_name=str(mirror.get("name", "")),
                            mirror_index=mirror_index,
                            total_mirrors=total_mirrors,
                            attempts=attempt,
                            elapsed_ms=int((time.perf_counter() - started) * 1000),
                            status=response.status,
                        )
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                last_error = str(exc)
        return FetchResult(
            ok=False,
            error=last_error or "请求失败",
            url=url,
            mirror_id=str(mirror.get("id", "")),
            mirror_name=str(mirror.get("name", "")),
            mirror_index=mirror_index,
            total_mirrors=total_mirrors,
            attempts=attempts,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            status=last_status,
        )

    async def _download_to_file(
        self,
        url: str,
        mirror: dict[str, Any],
        mirror_index: int,
        total_mirrors: int,
        target_path: Path,
        *,
        max_bytes: int | None = None,
        on_progress: Callable[[int, int], Any] | None = None,
        attempts: int | None = None,
    ) -> FetchResult:
        """底层流式下载：逐 chunk 写入 target_path.download，成功后原子 replace。"""
        started = time.perf_counter()
        attempts = max(1, int(attempts)) if attempts is not None else self.max_attempts
        last_error = ""
        last_status = 0
        timeout = streaming_timeout()
        proxy_kwargs = self._proxy_kwargs()
        headers = {"User-Agent": "DiceFrame updater"}
        tmp_path = target_path.with_suffix(target_path.suffix + ".download")
        tmp_path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(1, attempts + 1):
            try:
                async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                    async with session.get(url, **proxy_kwargs) as response:
                        last_status = response.status
                        if response.status >= 400:
                            text = await response.text()
                            last_error = f"HTTP {response.status}: {text[:160]}"
                            continue
                        total = int(response.content_length or 0)
                        if max_bytes and total and total > max_bytes:
                            last_error = f"下载内容超过限制：{max_bytes} bytes"
                            continue
                        tmp_path.unlink(missing_ok=True)
                        downloaded = 0
                        with open(tmp_path, "wb") as fh:
                            async for chunk in response.content.iter_chunked(64 * 1024):
                                fh.write(chunk)
                                downloaded += len(chunk)
                                if max_bytes and downloaded > max_bytes:
                                    raise ValueError(t("net.mirrors.download_too_large", max_bytes=max_bytes))
                                if on_progress:
                                    progress_result = on_progress(downloaded, total)
                                    if inspect.isawaitable(progress_result):
                                        await progress_result
                        if total and downloaded != total:
                            raise ValueError(t(
                                "net.mirrors.download_incomplete",
                                expected=total,
                                actual=downloaded,
                            ))
                        tmp_path.replace(target_path)
                        return FetchResult(
                            ok=True,
                            data=str(target_path),
                            url=url,
                            mirror_id=str(mirror.get("id", "")),
                            mirror_name=str(mirror.get("name", "")),
                            mirror_index=mirror_index,
                            total_mirrors=total_mirrors,
                            attempts=attempt,
                            elapsed_ms=int((time.perf_counter() - started) * 1000),
                            status=response.status,
                        )
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                last_error = str(exc)
        tmp_path.unlink(missing_ok=True)
        return FetchResult(
            ok=False,
            error=last_error or "下载失败",
            url=url,
            mirror_id=str(mirror.get("id", "")),
            mirror_name=str(mirror.get("name", "")),
            mirror_index=mirror_index,
            total_mirrors=total_mirrors,
            attempts=attempts,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            status=last_status,
        )

    async def _download_bytes(
        self,
        url: str,
        mirror: dict[str, Any],
        mirror_index: int,
        total_mirrors: int,
        *,
        max_bytes: int | None = None,
        on_progress: Callable[[int, int], Any] | None = None,
        attempts: int | None = None,
    ) -> FetchResult:
        """底层流式下载到内存：使用流式超时，受 max_bytes 限制。"""
        started = time.perf_counter()
        attempts = max(1, int(attempts)) if attempts is not None else self.max_attempts
        last_error = ""
        last_status = 0
        timeout = streaming_timeout()
        proxy_kwargs = self._proxy_kwargs()
        headers = {"User-Agent": "DiceFrame downloader"}
        for attempt in range(1, attempts + 1):
            try:
                async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                    async with session.get(url, **proxy_kwargs) as response:
                        last_status = response.status
                        if response.status >= 400:
                            text = await response.text()
                            last_error = f"HTTP {response.status}: {text[:160]}"
                            continue
                        total = int(response.content_length or 0)
                        if max_bytes and total and total > max_bytes:
                            last_error = t("net.mirrors.download_too_large", max_bytes=max_bytes)
                            continue
                        payload = await read_response_bytes(
                            response,
                            max_bytes=max_bytes,
                            on_progress=on_progress,
                        )
                        return FetchResult(
                            ok=True,
                            data=payload,
                            url=url,
                            mirror_id=str(mirror.get("id", "")),
                            mirror_name=str(mirror.get("name", "")),
                            mirror_index=mirror_index,
                            total_mirrors=total_mirrors,
                            attempts=attempt,
                            elapsed_ms=int((time.perf_counter() - started) * 1000),
                            status=response.status,
                        )
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                last_error = str(exc)
        return FetchResult(
            ok=False,
            error=last_error or t("net.mirrors.download_failed"),
            url=url,
            mirror_id=str(mirror.get("id", "")),
            mirror_name=str(mirror.get("name", "")),
            mirror_index=mirror_index,
            total_mirrors=total_mirrors,
            attempts=attempts,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            status=last_status,
        )


def github_archive_url(repository_url: str, branch: str) -> str:
    owner, repo = parse_github_repository(repository_url)
    clean_branch = (branch or "main").strip().strip("/")
    if not clean_branch or ".." in clean_branch:
        raise ValueError(t("net.mirrors.branch_invalid"))
    return f"https://github.com/{owner}/{repo}/archive/refs/heads/{clean_branch}.zip"


def github_commit_archive_url(repository_url: str, commit_sha: str) -> str:
    owner, repo = parse_github_repository(repository_url)
    normalized_sha = str(commit_sha or "").strip().lower()
    if len(normalized_sha) != 40 or any(ch not in "0123456789abcdef" for ch in normalized_sha):
        raise ValueError(t("net.mirrors.commit_sha_invalid"))
    return f"https://github.com/{owner}/{repo}/archive/{normalized_sha}.zip"


def parse_github_repository(repository_url: str) -> tuple[str, str]:
    parsed = urlparse(validate_public_http_url(repository_url))
    if (parsed.hostname or "").lower() != "github.com":
        raise ValueError(t("net.mirrors.github_only"))
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if len(parts) < 2:
        raise ValueError(t("net.mirrors.repo_url_missing_owner_repo"))
    owner = parts[0]
    repo = parts[1][:-4] if parts[1].endswith(".git") else parts[1]
    if not owner or not repo:
        raise ValueError(t("net.mirrors.repo_url_invalid"))
    return owner, repo


# RFC 2544 benchmark block commonly used by desktop TUN Fake-IP proxies
# (Clash / Mihomo / Sing-box / Surge). Never allowed for raw IP URLs, HTTP,
# or local hostnames — only for HTTPS public hostnames verified via TLS.
_TUN_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_LOCAL_DOMAIN_SUFFIXES = (
    ".local",
    ".localhost",
    ".localdomain",
    ".internal",
    ".lan",
    ".home.arpa",
)


def _is_ip_literal(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname.strip("[]"))
        return True
    except ValueError:
        return False


def _is_allowed_tun_fake_ip(scheme: str, hostname: str, ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if scheme.lower() != "https":
        return False
    if _is_ip_literal(hostname) or "." not in hostname:
        return False
    if any(hostname.endswith(suffix) for suffix in _LOCAL_DOMAIN_SUFFIXES):
        return False
    return isinstance(ip, ipaddress.IPv4Address) and ip in _TUN_FAKE_IP_NET


def validate_public_http_url(url: str, *, resolve: bool = True) -> str:
    normalized = str(url or "").strip()
    if not normalized:
        raise ValueError(t("net.mirrors.url_empty"))
    parsed = urlparse(normalized)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError(t("net.mirrors.url_scheme"))
    if not parsed.hostname or not parsed.netloc:
        raise ValueError(t("net.mirrors.url_host_missing"))
    if parsed.username or parsed.password:
        raise ValueError(t("net.mirrors.url_credentials"))
    if parsed.fragment:
        raise ValueError(t("net.mirrors.url_fragment"))
    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "localhost.localdomain"}:
        raise ValueError(t("net.mirrors.url_localhost"))
    if any(hostname.endswith(suffix) for suffix in _LOCAL_DOMAIN_SUFFIXES):
        raise ValueError(t("net.mirrors.url_localhost"))
    if _is_ip_literal(hostname):
        literal = ipaddress.ip_address(hostname.strip("[]"))
        if (
            literal.is_private
            or literal.is_loopback
            or literal.is_link_local
            or literal.is_multicast
            or literal.is_reserved
            or literal.is_unspecified
        ):
            raise ValueError(t("net.mirrors.url_non_public", ip=literal))
    if resolve:
        try:
            addresses = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise ValueError(t("net.mirrors.url_host_unresolved", hostname=hostname)) from exc
        for item in addresses:
            ip = ipaddress.ip_address(item[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                if _is_allowed_tun_fake_ip(parsed.scheme, hostname, ip):
                    continue
                raise ValueError(t("net.mirrors.url_non_public", ip=ip))
    return normalized


def _clean_id(value: Any) -> str:
    mirror_id = str(value or "").strip().lower()
    if not mirror_id or not all(ch.isalnum() or ch in "-_" for ch in mirror_id):
        raise ValueError(t("net.mirrors.mirror_id_charset"))
    return mirror_id
