"""Reference interactive service used by DiceFrame integration tests.

For an independent deployment, use https://github.com/diceframe/diceframe-bazaar.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from pathlib import Path

from aiohttp import web

from src.localization.messages import t
from src.plugin_host.manifest_validation import valid_plugin_id
from src.plugin_host.store_activity import ActivityError, StoreActivity
from src.plugin_host.store_catalog import MAX_STORE_BYTES, STORE_FEATURES, parse_store
from src.plugin_host.store_covers import MAX_THUMBNAIL_BYTES, cover_digest, cover_path
from src.webui.request_language import request_language_middleware

_PREFIX = "/api/v1"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_PAIR_CODE = re.compile(r"[A-Za-z0-9_-]{24}")
_PRIVATE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


class PublishedStore:
    def __init__(self, directory, database, features, privacy_file, *, trusted_proxies=()):
        self.directory = directory.resolve(strict=True)
        if database.resolve().is_relative_to(self.directory):
            raise ValueError("Keep the store database outside the publication directory")
        self.features = tuple(feature for feature in STORE_FEATURES if feature in features)
        if not self.features or set(features) - set(STORE_FEATURES):
            raise ValueError("Select at least one supported interaction feature")
        self.privacy_file = privacy_file
        self.trusted_proxies = frozenset(str(proxy).strip() for proxy in trusted_proxies if str(proxy).strip())
        self._catalog_key: tuple[int, int] | None = None
        self._catalog_cache: tuple[bytes, dict] | None = None
        self.catalog()
        self.activity = StoreActivity(database)
        self.minute = -1
        self.requests: dict[tuple[str, bool], int] = {}

    def catalog(self):
        path = self.directory / "store.json"
        stat = path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        if self._catalog_cache is not None and self._catalog_key == key:
            return self._catalog_cache
        with path.open("rb") as source:
            payload = source.read(MAX_STORE_BYTES + 1)
        parsed = parse_store(payload)
        raw = json.loads(payload)
        raw["interactions"] = {"protocol": 1, "base_path": "api/v1/", "features": self.features,
                               "privacy_path": "privacy"}
        published = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(published) > MAX_STORE_BYTES:
            raise ValueError("Interactive catalog exceeds the size limit")
        cached = (published, {entry["id"]: entry for entry in parsed["entries"] if entry["status"] == "active"})
        self._catalog_key = key
        self._catalog_cache = cached
        return cached

    def _rate_limited_response(self):
        return web.json_response({"error": "rate_limited"}, status=429, headers={**_PRIVATE, "Retry-After": "60"})

    async def index(self, request):
        try:
            self.rate_limit(request)
        except ActivityError:
            return self._rate_limited_response()
        published, _ = self.catalog()
        return web.Response(body=published, content_type="application/json",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    async def privacy(self, request):
        if self.privacy_file is None:
            text = t("plugin_host.store_activity.privacy")
        else:
            try:
                with self.privacy_file.open("rb") as source:
                    raw = source.read(64 * 1024 + 1)
                if len(raw) > 64 * 1024:
                    raise web.HTTPServiceUnavailable()
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise web.HTTPServiceUnavailable() from exc
        return web.Response(text=text, content_type="text/plain", headers=_PRIVATE)

    async def download(self, request):
        try:
            self.rate_limit(request)
        except ActivityError:
            return self._rate_limited_response()
        _, packages = self.catalog()
        relative = request.match_info["artifact"]
        if not any(entry["artifact"]["path"] == relative for entry in packages.values()):
            raise web.HTTPNotFound()
        artifact = (self.directory / relative).resolve()
        if not artifact.is_relative_to(self.directory) or not artifact.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(artifact, headers={
            "Content-Type": "application/octet-stream", "X-Content-Type-Options": "nosniff",
        })

    async def cover(self, request):
        try:
            self.rate_limit(request)
        except ActivityError:
            return self._rate_limited_response()
        digest = request.match_info["digest"]
        if not cover_digest(digest):
            raise web.HTTPNotFound()
        _, packages = self.catalog()
        if not any(entry.get("cover_sha256") == digest for entry in packages.values()):
            raise web.HTTPNotFound()
        try:
            target = (self.directory / cover_path(digest)).resolve(strict=True)
            if not target.is_relative_to(self.directory / "covers") or not target.is_file():
                raise web.HTTPNotFound()
            with target.open("rb") as source:
                payload = source.read(MAX_THUMBNAIL_BYTES + 1)
        except (OSError, RuntimeError) as exc:
            raise web.HTTPNotFound() from exc
        if len(payload) > MAX_THUMBNAIL_BYTES or hashlib.sha256(payload).hexdigest() != digest:
            raise web.HTTPNotFound()
        return web.Response(body=payload, content_type="image/jpeg", headers={
            "Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff",
        })

    def _client_key(self, request) -> str:
        peer = request.remote or ""
        if peer in self.trusted_proxies:
            forwarded = request.headers.get("X-Forwarded-For", "")
            first_hop = forwarded.split(",", 1)[0].strip()
            if first_hop:
                return first_hop
        return peer

    def rate_limit(self, request):
        # Bound memory and admission per process. Honor X-Forwarded-For only from configured trusted proxies.
        minute = int(time.monotonic()) // 60
        if self.minute != minute:
            self.minute = minute
            self.requests.clear()
        registering = request.method == "POST" and request.path == _PREFIX + "/session"
        key = (self._client_key(request), registering)
        count = self.requests.get(key, 0)
        if count >= (30 if registering else 1200) or (key not in self.requests and len(self.requests) >= 2048):
            raise ActivityError(429, "rate_limited")
        self.requests[key] = count + 1

    @staticmethod
    def token(request, *, optional=False):
        raw = request.headers.get("Authorization")
        if raw is None and optional:
            return None
        scheme, _, token = (raw or "").partition(" ")
        if scheme.lower() != "bearer" or not _TOKEN.fullmatch(token):
            raise ActivityError(401, "unauthorized")
        return token

    @staticmethod
    async def body(request):
        if request.content_type != "application/json":
            raise ActivityError(400, "bad_interaction")
        try:
            body = await request.json()
        except (ValueError, RecursionError):
            raise ActivityError(400, "bad_interaction") from None
        if not isinstance(body, dict):
            raise ActivityError(400, "bad_interaction")
        return body

    async def session(self, request):
        if request.method == "DELETE":
            return self.activity.disconnect(self.token(request))
        body = await self.body(request)
        pair_code = body.get("pair_code")
        if pair_code is not None and (not isinstance(pair_code, str) or not _PAIR_CODE.fullmatch(pair_code)):
            raise ActivityError(400, "bad_interaction")
        return self.activity.connect(pair_code)

    async def identity(self, request):
        return self.activity.delete(self.token(request))

    async def pair(self, request):
        return self.activity.pair(self.token(request))

    async def status(self, request):
        _, packages = self.catalog()
        return self.activity.status(self.token(request, optional=True), packages, self.features)

    async def reaction(self, request):
        package = request.match_info["package"]
        reaction = request.match_info["reaction"]
        feature = "likes" if reaction == "like" else "ratings"
        token = self.token(request)
        if feature not in self.features:
            raise ActivityError(404, "interaction_unavailable")
        _, packages = self.catalog()
        if package not in packages:
            raise ActivityError(404, "package_missing")
        body = await self.body(request)
        value = body.get("liked") if reaction == "like" else body.get("stars")
        if (reaction == "like" and type(value) is not bool
                or reaction == "rating" and ("stars" not in body or
                                              (value is not None and (type(value) is not int or not 1 <= value <= 5)))):
            raise ActivityError(400, "bad_interaction")
        return self.activity.react(token, package, reaction, value, self.features)

    async def favorites(self, request):
        if "favorites" not in self.features:
            raise ActivityError(404, "interaction_unavailable")
        token = self.token(request)
        if request.method == "GET":
            return self.activity.favorites(token)
        package = request.match_info["package"]
        body = await self.body(request)
        favorite, revision = body.get("favorite"), body.get("revision")
        if (not valid_plugin_id(package) or len(package) > 128
                or type(favorite) is not bool or type(revision) is not int or not 0 <= revision < 2**53):
            raise ActivityError(400, "bad_interaction")
        _, packages = self.catalog()
        return self.activity.favorite(token, package, favorite, revision, packages)

    def endpoint(self, handler):
        async def handle(request):
            try:
                self.rate_limit(request)
                result = await handler(request)
            except ActivityError as exc:
                headers = {**_PRIVATE, "Retry-After": "60"} if exc.status == 429 else _PRIVATE
                return web.json_response({"error": exc.reason, **exc.details}, status=exc.status, headers=headers)
            return web.json_response(result, headers=_PRIVATE)
        return handle


def create_store_app(directory: Path, database: Path, *, features=STORE_FEATURES, privacy_file=None,
                     trusted_proxies=()):
    store = PublishedStore(Path(directory), Path(database), features, privacy_file,
                           trusted_proxies=trusted_proxies)
    app = web.Application(client_max_size=4096, middlewares=[request_language_middleware])
    app.router.add_get("/store.json", store.index)
    app.router.add_get("/privacy", store.privacy)
    app.router.add_get("/covers/{digest}.jpg", store.cover)
    app.router.add_get(_PREFIX + "/status", store.endpoint(store.status))
    app.router.add_post(_PREFIX + "/session", store.endpoint(store.session))
    app.router.add_delete(_PREFIX + "/session", store.endpoint(store.session))
    app.router.add_delete(_PREFIX + "/identity", store.endpoint(store.identity))
    app.router.add_post(_PREFIX + "/pair", store.endpoint(store.pair))
    app.router.add_get(_PREFIX + "/favorites", store.endpoint(store.favorites))
    app.router.add_put(_PREFIX + "/favorites/{package}", store.endpoint(store.favorites))
    app.router.add_put(_PREFIX + "/packages/{package}/{reaction:like|rating}", store.endpoint(store.reaction))
    app.router.add_get("/{artifact:.+\\.dfplugin}", store.download)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--privacy-file", type=Path, help="Operator privacy notice in UTF-8 plain text")
    parser.add_argument("--feature", action="append", choices=STORE_FEATURES)
    parser.add_argument("--trusted-proxy", action="append", default=[],
                        help="IP address of a trusted reverse proxy allowed to supply X-Forwarded-For")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    app = create_store_app(args.directory, args.database, features=args.feature or STORE_FEATURES,
                           privacy_file=args.privacy_file, trusted_proxies=args.trusted_proxy)
    web.run_app(app, host=args.host, port=args.port, access_log=None)
