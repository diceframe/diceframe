"""Tests for the neutral src/net download/mirror infrastructure."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from src.net.downloads import (
    SMALL_FETCH_TIMEOUT_SEC,
    model_weight_timeout,
    small_fetch_timeout,
    streaming_timeout,
    tts_manifest_timeout,
    tts_weight_timeout,
    ui_bundle_direct_timeout,
)
from src.net.mirrors import MirrorManager


def _manager_with_mirrors(tmp_path: Path, *mirror_ids: str, **kwargs) -> MirrorManager:
    manager = MirrorManager(tmp_path / "mirrors.json", **kwargs)
    ids = mirror_ids or ("first", "second")
    manager.mirrors = [
        {
            "id": mirror_id,
            "name": mirror_id.title(),
            "raw_prefix": f"https://{mirror_id}.test/https://raw.githubusercontent.com",
            "clone_prefix": f"https://{mirror_id}.test/https://github.com",
            "enabled": True,
            "priority": index + 1,
        }
        for index, mirror_id in enumerate(ids)
    ]
    return manager


class _FakeContent:
    def __init__(self, payload: bytes):
        self._payload = payload

    async def iter_chunked(self, size: int):
        if self._payload:
            yield self._payload[:size]


class _FakeResponse:
    def __init__(self, status: int, payload: bytes):
        self.status = status
        self._payload = payload
        self.content_length = len(payload)
        self.content = _FakeContent(payload)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def read(self) -> bytes:
        return self._payload

    async def text(self) -> str:
        return self._payload.decode("utf-8")


def _fake_session_factory(calls: list[dict], payload: bytes = b"ok"):
    class FakeSession:
        def __init__(self, *, timeout, headers=None):
            self.timeout = timeout
            self.headers = headers or {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def get(self, url, **kwargs):
            calls.append({"url": url, "kwargs": kwargs, "timeout": self.timeout})
            if "mirror-a.test" in url or "first.test" in url:
                return _FakeResponse(500, b"server error")
            return _FakeResponse(200, payload)

    return FakeSession


def test_default_timeout_and_policy_helpers(tmp_path: Path):
    manager = MirrorManager(tmp_path / "mirrors.json")

    assert manager.timeout_sec == SMALL_FETCH_TIMEOUT_SEC == 30
    assert manager.max_attempts == 2
    assert small_fetch_timeout().total == 30

    stream = streaming_timeout()
    assert stream.total is None
    assert stream.connect == 30
    assert stream.sock_connect == 30
    assert stream.sock_read == 90

    model = model_weight_timeout()
    assert (model.total, model.connect, model.sock_read) == (1800, 30, 120)

    tts = tts_weight_timeout()
    assert (tts.total, tts.connect) == (1200, 30)

    manifest = tts_manifest_timeout()
    assert (manifest.total, manifest.connect) == (20, 10)

    assert ui_bundle_direct_timeout().total == 300


@pytest.mark.asyncio
async def test_fetch_github_url_tries_each_mirror_once_when_failing_over(monkeypatch, tmp_path: Path):
    manager = _manager_with_mirrors(tmp_path, "first", "second", max_attempts=2)
    calls: list[dict] = []
    monkeypatch.setattr("src.net.mirrors.aiohttp.ClientSession", _fake_session_factory(calls, b"hello"))

    result = await manager.fetch_github_url(
        "https://raw.githubusercontent.com/example/repo/main/file.txt",
        resolve=False,
    )

    assert result.ok is True
    assert result.data == "hello"
    assert result.mirror_id == "second"
    assert result.mirror_index == 2
    assert result.total_mirrors == 2
    assert result.attempts == 1
    assert len(calls) == 2
    assert all(item["timeout"].total == SMALL_FETCH_TIMEOUT_SEC for item in calls)


@pytest.mark.asyncio
async def test_single_mirror_uses_max_attempts(monkeypatch, tmp_path: Path):
    manager = _manager_with_mirrors(tmp_path, "first", max_attempts=2)
    calls: list[dict] = []
    statuses = iter([500, 200])

    class SequencedSession:
        def __init__(self, *, timeout, headers=None):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def get(self, url, **kwargs):
            calls.append({"url": url, "kwargs": kwargs, "timeout": self.timeout})
            return _FakeResponse(next(statuses), b"ok")

    monkeypatch.setattr("src.net.mirrors.aiohttp.ClientSession", SequencedSession)

    result = await manager.fetch_github_url(
        "https://raw.githubusercontent.com/example/repo/main/file.txt",
        resolve=False,
    )

    assert result.ok is True
    assert result.attempts == 2
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_download_bytes_streams_and_enforces_max_bytes(monkeypatch, tmp_path: Path):
    manager = _manager_with_mirrors(tmp_path, "first", max_attempts=1)
    calls: list[dict] = []
    payload = b"plugin-archive-bytes"
    monkeypatch.setattr("src.net.mirrors.aiohttp.ClientSession", _fake_session_factory(calls, payload))
    # first.test returns 500; use a single non-failing mirror.
    manager.mirrors = [{
        "id": "mirror-b",
        "name": "Mirror B",
        "raw_prefix": "https://mirror-b.test/https://raw.githubusercontent.com",
        "clone_prefix": "https://mirror-b.test/https://github.com",
        "enabled": True,
        "priority": 1,
    }]

    result = await manager.download_bytes(
        "https://github.com/example/plugin/archive.zip",
        max_bytes=1024,
        resolve=False,
    )

    assert result.ok is True
    assert isinstance(result.data, bytes)
    assert result.data == payload
    assert result.mirror_id == "mirror-b"
    assert result.mirror_index == 1
    assert result.total_mirrors == 1
    assert result.attempts == 1
    source = result.to_dict()
    source.pop("data")
    assert source["status"] == 200
    assert calls[0]["timeout"].total is None
    assert calls[0]["timeout"].connect == 30
    assert calls[0]["timeout"].sock_read == 90

    calls.clear()
    too_large = await manager.download_bytes(
        "https://github.com/example/plugin/archive.zip",
        max_bytes=3,
        resolve=False,
    )
    assert too_large.ok is False
    assert "超过限制" in too_large.error
    assert too_large.data is None


@pytest.mark.asyncio
async def test_proxy_url_is_passed_to_all_download_requests(monkeypatch, tmp_path: Path):
    proxy = "http://127.0.0.1:7890"
    manager = _manager_with_mirrors(tmp_path, "mirror-b", proxy_url=proxy, max_attempts=1)
    calls: list[dict] = []
    monkeypatch.setattr("src.net.mirrors.aiohttp.ClientSession", _fake_session_factory(calls, b"ok"))
    mirror = {"id": "mirror-b", "name": "Mirror B"}

    fetched = await manager._fetch(
        "https://example.com/content.txt", mirror, 1, 1, binary=False, max_attempts=1,
    )
    downloaded = await manager._download_to_file(
        "https://example.com/update.zip", mirror, 1, 1, tmp_path / "update.zip",
    )
    streamed = await manager._download_bytes(
        "https://example.com/plugin.zip", mirror, 1, 1,
    )

    assert fetched.ok is True
    assert downloaded.ok is True
    assert streamed.ok is True
    assert [item["kwargs"].get("proxy") for item in calls] == [proxy, proxy, proxy]


def test_src_net_does_not_import_feature_packages():
    net_dir = Path(__file__).resolve().parents[1] / "src" / "net"
    forbidden = ("src.plugin_host", "src.webui")
    for path in sorted(net_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                assert not name.startswith(forbidden), f"{path.name} imports {name}"


def test_validate_public_http_url_rejects_private_literals_without_dns() -> None:
    import pytest
    from src.net.mirrors import validate_public_http_url

    for url in (
        "http://127.0.0.1:9876",
        "http://10.0.0.5/mirror",
        "http://169.254.169.254/latest",
        "http://[::1]:8080",
        "http://gateway.local/raw",
        "http://file.server.internal/x",
    ):
        with pytest.raises(ValueError):
            validate_public_http_url(url, resolve=False)
    assert validate_public_http_url("https://mirror.example.com/raw", resolve=False) == "https://mirror.example.com/raw"
