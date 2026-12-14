"""Verify non-breaking /v3-preview static routes and cache/security headers."""
from __future__ import annotations

from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.webui.routes.pages import register_pages


@pytest.fixture
def v3_app(tmp_path: Path):
    static_v2 = tmp_path / "static-v2"
    static_v2.mkdir(parents=True)
    (static_v2 / "index.html").write_text("<html>v2</html>", encoding="utf-8")

    static_v3 = tmp_path / "static-v3"
    (static_v3 / "assets").mkdir(parents=True)
    (static_v3 / "index.html").write_text("<!doctype html><html>v3</html>", encoding="utf-8")
    (static_v3 / "assets" / "index-ABC123.js").write_text("console.log('v3')", encoding="utf-8")
    (static_v3 / "assets" / "index-ABC123.css").write_text("body{}", encoding="utf-8")

    app = web.Application()
    app["static_v2_dir"] = static_v2
    register_pages(app)
    return app


@pytest.mark.asyncio
async def test_v3_preview_redirects_to_trailing_slash(v3_app):
    async with TestClient(TestServer(v3_app)) as http:
        res = await http.get("/v3-preview", allow_redirects=False)
        assert res.status == 302
        assert res.headers["Location"] == "/v3-preview/"


@pytest.mark.asyncio
async def test_v3_preview_index_serves_no_cache_html(v3_app):
    async with TestClient(TestServer(v3_app)) as http:
        res = await http.get("/v3-preview/")
        assert res.status == 200
        assert res.headers["Cache-Control"] == "no-cache"
        assert "v3" in await res.text()


@pytest.mark.asyncio
@pytest.mark.parametrize("asset", ["index-ABC123.js", "index-ABC123.css"])
async def test_v3_preview_assets_are_immutable(v3_app, asset):
    async with TestClient(TestServer(v3_app)) as http:
        res = await http.get(f"/v3-preview/assets/{asset}")
        assert res.status == 200
        assert res.headers["Cache-Control"] == "public, max-age=31536000, immutable"


@pytest.mark.asyncio
async def test_v3_preview_traversal_is_forbidden(v3_app):
    async with TestClient(TestServer(v3_app)) as http:
        res = await http.get("/v3-preview/assets/..%2Findex.html")
        assert res.status in (403, 404)
