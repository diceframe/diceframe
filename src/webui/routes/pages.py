"""页面路由 handler：Vue 首页 / 玩家页 / 登录页 / 静态资源。"""

from __future__ import annotations

import html as html_lib
import mimetypes
from pathlib import Path

from aiohttp import web

from src.localization.messages import t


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


def _legacy_sunset_banner_html(accept_language: str) -> str:
    lang = "zh-CN" if "zh" in (accept_language or "").lower() else "en"
    notice = html_lib.escape(t("webui.routes.pages.legacy_sunset_notice", lang))
    cta = html_lib.escape(t("webui.routes.pages.legacy_sunset_cta", lang))
    return (
        '<style>'
        '#df-legacy-sunset-bar{'
        'position:sticky;top:0;z-index:2147483000;display:flex;flex-wrap:wrap;'
        'align-items:center;justify-content:center;gap:10px;padding:7px 14px;'
        'background:linear-gradient(90deg,#2a1d11,#1f1610);color:#f3dfc1;'
        'border-bottom:1px solid rgba(212,163,92,.45);'
        'font:500 12.5px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;'
        '}'
        '#df-legacy-sunset-bar a{'
        'display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;'
        'background:#d4a35c;color:#14100b;font-weight:700;text-decoration:none;'
        'font-size:12px;white-space:nowrap;'
        '}'
        '#df-legacy-sunset-bar a:hover{filter:brightness(1.1);}'
        '</style>'
        f'<div id="df-legacy-sunset-bar" role="status">'
        f'<span>{notice}</span>'
        f'<a href="/">{cta}</a>'
        f'</div>'
    )


def _v2_index_response(request: web.Request) -> web.FileResponse:
    return web.FileResponse(
        request.app["static_v2_dir"] / "index.html",
        headers={
            "Content-Type": "text/html; charset=utf-8",
            # index.html 引用带 hash 的 JS/CSS chunk；升级后旧 chunk 会被删除。
            # 不加 no-cache 时浏览器对 index.html 做启发式缓存，复用旧版会引用已删除的
            # chunk 导致 404 白屏(只有背景、需 F5 才恢复)。no-cache 让浏览器每次
            # 重新验证(配合已有的 ETag/Last-Modified 协商)，确保拿到最新 chunk 引用。
            "Cache-Control": "no-cache",
        },
    )


async def index(request: web.Request) -> web.StreamResponse:
    """Serve V3 by default when built; fall back to frozen V2 if static-v3 is absent."""
    v3_index_path = _resolve_v3_dir(request) / "index.html"
    if v3_index_path.is_file():
        return web.FileResponse(
            v3_index_path,
            headers={
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": "no-cache",
            },
        )
    return _v2_index_response(request)


async def legacy_v2_redirect(_request: web.Request) -> web.Response:
    raise web.HTTPFound("/legacy/")


async def legacy_v2_index(request: web.Request) -> web.StreamResponse:
    """Serve frozen V2 snapshot at /legacy/ with a non-dismissible sunset banner."""
    index_path: Path = request.app["static_v2_dir"] / "index.html"
    if not index_path.is_file():
        raise web.HTTPNotFound(text="Legacy V2 UI is not bundled in this build")
    html = index_path.read_text(encoding="utf-8")
    banner = _legacy_sunset_banner_html(request.headers.get("Accept-Language", ""))
    if "<body>" in html:
        html = html.replace("<body>", f"<body>{banner}", 1)
    else:
        html = f"{banner}{html}"
    return web.Response(
        text=html,
        content_type="text/html",
        charset="utf-8",
        headers={
            "Cache-Control": "no-cache",
            "Vary": "Accept-Language",
        },
    )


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
    return Path(request.app["static_v2_dir"]).parent / "static-shared"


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


async def v2_static_file(request: web.Request) -> web.FileResponse:
    filename = request.match_info.get("file", "")
    static_dir: Path = request.app["static_v2_dir"]
    shared_dir: Path = _resolve_shared_dir(request)
    path = _resolve_safe_static_file(static_dir, filename)
    matched_root = static_dir
    if path is None and shared_dir.is_dir():
        path = _resolve_safe_static_file(shared_dir, filename)
        matched_root = shared_dir
    if path is None:
        raise web.HTTPNotFound(text="static asset not found")
    # Vite 构建产物按内容哈希命名（assets/Name-Hash.js）：同一哈希永远对应
    # 同一内容，升级后 index.html（no-cache）引用的是新哈希，旧缓存条目自然
    # 作废。对它们发 immutable 长缓存，启动时不再逐 chunk 回源重验证——
    # 此前全部 no-cache，更新重启窗口里任何一次重验证失败就会渲染出无样式
    # 页面，且要手动重启才恢复（用户实测复现）。根级非哈希文件仍走 no-cache。
    assets_dir = (matched_root / "assets").resolve()
    cache = (
        "public, max-age=31536000, immutable"
        if matched_root == static_dir and assets_dir in path.parents
        else "no-cache"
    )
    return web.FileResponse(path, headers={"Content-Type": _guess_content_type(path), "Cache-Control": cache})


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
    return request.app["static_v2_dir"].parent / "static-v3"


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
    app.router.add_get("/legacy", legacy_v2_redirect)
    app.router.add_get("/legacy/", legacy_v2_index)
    app.router.add_get("/v2-preview/", legacy_v2_index)
    app.router.add_get("/v3-preview", v3_preview_redirect)
    app.router.add_get("/v3-preview/", v3_index)
    app.router.add_get("/v3-preview/assets/{file:.*}", v3_static_asset)
    app.router.add_get("/v2-assets/{file:.*}", v2_static_file)
    app.router.add_get("/shared-assets/{file:.*}", shared_static_file)
