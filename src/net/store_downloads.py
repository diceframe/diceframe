"""Direct, same-site HTTPS for opt-in stores. Do not forward subscriptions to mirrors."""
import ipaddress
import json
import re

import aiohttp
from aiohttp.resolver import ThreadedResolver
from yarl import URL

from src.localization.messages import t
from .transfer import archive_progress
from .downloads import read_response_bytes, small_fetch_timeout, store_archive_timeout
from .public_urls import is_non_public_ip, validate_public_http_url


class PublicStoreResolver(ThreadedResolver):
    async def resolve(self, host, port=0, family=0):
        records = await super().resolve(host, port, family)
        for record in records:
            ip = ipaddress.ip_address(record["host"])
            if is_non_public_ip(ip):
                raise ValueError(t("net.mirrors.url_non_public", ip=ip))
        return records


def _public_https(url: str) -> URL:
    target = URL(validate_public_http_url(url, resolve=False))
    # Forbid literals (including alternate numeric forms) that bypass aiohttp's resolver.
    host = target.raw_host or ""
    if (target.scheme != "https" or target.port != 443 or target.user is not None
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z][a-z0-9-]*", host)):
        raise ValueError(t("plugin_host.store_catalog.invalid"))
    return target


async def fetch_store_bytes(url: str, *, max_bytes: int, archive: bool = False) -> bytes:
    target = _public_https(url)
    timeout = store_archive_timeout() if archive else small_fetch_timeout()
    connector = aiohttp.TCPConnector(resolver=PublicStoreResolver(), use_dns_cache=False)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout, auto_decompress=False,
                                     headers={"Accept-Encoding": "identity"}) as session:
        async with session.get(target, allow_redirects=False) as response:
            if response.status != 200 or (response.content_length or 0) > max_bytes:
                raise aiohttp.ClientError(t("plugin_host.store_catalog.fetch"))
            try:
                with archive_progress(archive) as report:
                    return await read_response_bytes(response, max_bytes=max_bytes, on_progress=report)
            except ValueError as exc:
                raise aiohttp.ClientError(t("plugin_host.store_catalog.fetch")) from exc


async def request_store_json(method: str, url: str, *, token=None, body=None) -> tuple[int, dict]:
    """Bounded direct HTTP API. Credentials never follow redirects or enter mirror URLs."""
    target = _public_https(url)
    maximum = 2 * 1024 * 1024
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    connector = aiohttp.TCPConnector(resolver=PublicStoreResolver(), use_dns_cache=False)
    async with aiohttp.ClientSession(
        connector=connector, timeout=small_fetch_timeout(), auto_decompress=False,
        cookie_jar=aiohttp.DummyCookieJar(), headers=headers,
    ) as session:
        async with session.request(method, target, json=body, allow_redirects=False) as response:
            if response.status in (401, 404, 429):
                return response.status, {}
            if (response.status not in (200, 409) or response.content_type != "application/json"
                    or (response.content_length or 0) > maximum):
                raise aiohttp.ClientError()
            data = json.loads(await read_response_bytes(response, max_bytes=maximum))
            if not isinstance(data, dict):
                raise aiohttp.ClientError()
            return response.status, data
