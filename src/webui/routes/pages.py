"""页面路由 handler：Vue 首页 / 玩家页 / 登录页 / 静态资源。"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from aiohttp import web


NOINDEX_HEADER_VALUE = "noindex, nofollow, noarchive"


async def add_response_security_headers(
    request: web.Request,
    response: web.StreamResponse,
) -> None:
    response.headers["X-Robots-Tag"] = NOINDEX_HEADER_VALUE
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"


async def index(request: web.Request) -> web.StreamResponse:
    """Serve the primary V3 SPA entry point."""
    return await v3_index(request)


async def retired_legacy_redirect(_request: web.Request) -> web.Response:
    """Redirect retired V2 URLs cleanly to the primary V3 SPA."""
    raise web.HTTPFound("/")


async def player_page(request: web.Request) -> web.StreamResponse:
    return await index(request)


async def login_page(request: web.Request) -> web.StreamResponse:
    return await index(request)


async def robots_txt(request: web.Request) -> web.Response:
    return web.Response(
        # Keep pages crawlable so search engines can observe the noindex
        # response header and remove URLs that were indexed previously.
        text="User-agent: *\nDisallow:\n",
        content_type="text/plain",
        charset="utf-8",
        headers={"Cache-Control": "no-cache"},
    )


def _resolve_shared_dir(request: web.Request) -> Path:
    configured = request.app.get("static_shared_dir")
    if isinstance(configured, Path):
        return configured
    return _resolve_v3_dir(request).parent / "static-shared"


def _resolve_safe_static_file(root: Path, filename: str) -> Path | None:
    root_resolved = root.resolve()
    candidate = (root_resolved / filename).resolve()
    if root_resolved not in candidate.parents:
        raise web.HTTPForbidden(text="invalid static path")
    if candidate.is_file():
        return candidate
    if candidate.suffix.lower() == ".png":
        webp_fallback = candidate.with_suffix(".webp")
        if root_resolved in webp_fallback.parents and webp_fallback.is_file():
            return webp_fallback
    return None


async def shared_static_file(request: web.Request) -> web.FileResponse:
    filename = request.match_info.get("file", "")
    shared_dir: Path = _resolve_shared_dir(request)
    path = _resolve_safe_static_file(shared_dir, filename)
    if path is None:
        raise web.HTTPNotFound(text="shared asset not found")
    return web.FileResponse(
        path,
        headers={"Content-Type": _guess_content_type(path), "Cache-Control": "no-cache"},
    )


_CHARSET_SUFFIXES = (".js", ".mjs", ".css", ".json", ".html", ".htm", ".svg", ".xml", ".txt")
_STATIC_CONTENT_TYPES = {
    # Windows registry MIME associations can label scripts as text/plain.
    # Pin frontend types so browsers can load modules with strict MIME checks.
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".html": "text/html",
    ".htm": "text/html",
    ".svg": "image/svg+xml",
    ".avif": "image/avif",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
}


def _guess_content_type(path: Path) -> str:
    mime = _STATIC_CONTENT_TYPES.get(path.suffix.lower())
    if not mime:
        mime, _ = mimetypes.guess_type(path.name)
    if not mime:
        mime = "application/octet-stream"
    if path.suffix.lower() in _CHARSET_SUFFIXES:
        return f"{mime}; charset=utf-8"
    return mime


def _resolve_v3_dir(request: web.Request) -> Path:
    from src.webui.routes.ui_bundles import UI_BUNDLE_MANAGER_KEY

    manager = request.app.get(UI_BUNDLE_MANAGER_KEY)
    if manager is not None:
        return manager.resolve_active_dir()
    configured = request.app.get("static_v3_dir")
    if isinstance(configured, Path):
        return configured
    return Path(__file__).resolve().parents[3] / "static-v3"


async def v3_index(request: web.Request) -> web.FileResponse:
    static_v3_dir: Path = _resolve_v3_dir(request)
    index_path = static_v3_dir / "index.html"
    if not index_path.is_file():
        raise web.HTTPNotFound(text="static-v3 not built")
    return web.FileResponse(
        index_path,
        headers={
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-cache",
        },
    )


async def v3_preview_redirect(_request: web.Request) -> web.Response:
    raise web.HTTPFound("/v3-preview/")


async def v3_static_asset(request: web.Request) -> web.FileResponse:
    filename = request.match_info.get("file", "")
    assets_dir: Path = (_resolve_v3_dir(request) / "assets").resolve()
    path = (assets_dir / filename).resolve()
    if assets_dir not in path.parents or not path.is_file():
        raise web.HTTPForbidden(text="invalid static path")
    return web.FileResponse(
        path,
        headers={
            "Content-Type": _guess_content_type(path),
            "Cache-Control": "public, max-age=31536000, immutable",
        },
    )


async def favicon_svg(request: web.Request) -> web.FileResponse:
    path = _resolve_safe_static_file(_resolve_shared_dir(request), "favicon.svg")
    if path is None:
        raise web.HTTPNotFound(text="favicon not found")
    return web.FileResponse(path, headers={"Content-Type": "image/svg+xml; charset=utf-8", "Cache-Control": "no-cache"})


def register_pages(app: web.Application) -> None:
    app.router.add_get("/robots.txt", robots_txt)
    app.router.add_get("/favicon.svg", favicon_svg)
    app.router.add_get("/", index)
    app.router.add_get("/assets/{file:.*}", v3_static_asset)
    app.router.add_get("/player", player_page)
    app.router.add_get("/player.html", player_page)
    app.router.add_get("/login", login_page)
    app.router.add_get("/legacy", retired_legacy_redirect)
    app.router.add_get("/legacy/", retired_legacy_redirect)
    app.router.add_get("/v2-preview/", retired_legacy_redirect)
    app.router.add_get("/v3-preview", v3_preview_redirect)
    app.router.add_get("/v3-preview/", v3_index)
    app.router.add_get("/v3-preview/assets/{file:.*}", v3_static_asset)
    # Read-compatibility alias so persisted saves/plugins referencing /v2-assets/*
    # continue resolving transparently from static-shared/.
    app.router.add_get("/v2-assets/{file:.*}", shared_static_file)
    app.router.add_get("/shared-assets/{file:.*}", shared_static_file)
