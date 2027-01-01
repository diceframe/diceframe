"""One-shot LAN delivery. The QR holds two independent secrets: only the
claim ticket crosses the temporary socket. The archive key stays on the devices.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import secrets
import time
from urllib.parse import urlsplit

import aiohttp

from src.localization.messages import t
from src.web_transport.local_addresses import local_ip_addresses
from src.webui import handoff_windows
from src.webui.handoff_common import (
    DFHE1_MAGIC, HandoffError, decrypt_handoff_payload, encrypt_handoff_payload,
)

_LAN = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_CODE_V1 = re.compile(r"DFQR1:(game|backup):([0-9.]{7,15}):([0-9]{4,5}):([\w-]{32}):([\w-]{43})", re.ASCII)
_CODE_V2 = re.compile(r"DFQR2:(game|backup):(https?):([0-9.]{7,15}):([0-9]{1,5}):([\w-]{32}):([\w-]{43})", re.ASCII)
_HELLO = b"DFQR1\n"
_TTL = 300


def failure(reason: str, status: int = 400) -> HandoffError:
    return HandoffError("HANDOFF_QR_" + reason.upper(), t(f"webui.handoff_qr.{reason}"), status=status)


def is_lan(host: str) -> bool:
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return any(address in network for network in _LAN)


def lan_addresses() -> list[str]:
    addresses = [str(ip) for ip in local_ip_addresses() if is_lan(str(ip))]
    if len(addresses) > 1 and handoff_windows.available():
        return handoff_windows.filter_addresses(addresses)
    return addresses


def published_lan_endpoint(value: str) -> tuple[str, str, int] | None:
    if not value:
        return None
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        port = url.port
    except ValueError as exc:
        raise failure("published_url") from exc
    if (
        url.scheme not in {"http", "https"} or not is_lan(host)
        or port is None or not 1 <= port <= 65535
        or url.username is not None or url.password is not None
        or url.path not in {"", "/"} or url.query or url.fragment
    ):
        raise failure("published_url")
    return host, url.scheme, port


def parse_offer_code(code: str, kind: str) -> tuple[str, str, int, str, str]:
    match2 = _CODE_V2.fullmatch(code)
    if match2:
        if match2[1] != kind or not is_lan(match2[3]) or not 1 <= int(match2[4]) <= 65535:
            raise failure("invalid")
        return match2[2], match2[3], int(match2[4]), match2[5], match2[6]
    match = _CODE_V1.fullmatch(code)
    if not match or match[1] != kind or not is_lan(match[2]) or not 1024 <= int(match[3]) <= 65535:
        raise failure("invalid")
    return "tcp", match[2], int(match[3]), match[4], match[5]


def parse_code(code: str, kind: str) -> tuple[str, int, str, str]:
    _, host, port, ticket, key = parse_offer_code(code, kind)
    return host, port, ticket, key


class QrTransfer:
    """One active offer per instance, never persisted. Old dialogs can only cancel their own offer."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.firewall_port: int | None = None
        self._server: asyncio.Server | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._ticket = b""
        self._payload = b""
        self._deadline = 0.0
        self._transport = "tcp"
        self.offer_id = ""
        self.state = "closed"
        self._receiving = False
        self._connections = 0

    def close(self, state: str = "closed") -> None:
        if self._server:
            self._server.close()
            self._server = None
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self.firewall_port = None
        self._payload = self._ticket = b""
        self.state = state

    async def share(
        self,
        kind: str,
        payload: bytes,
        selected: str = "",
        *,
        http_endpoint: tuple[str, int] | None = None,
        addresses: list[str] | None = None,
    ) -> dict:
        if addresses is None:
            addresses = await asyncio.to_thread(lan_addresses)
        if not addresses or (selected and selected not in addresses):
            raise failure("network")
        host = selected or addresses[0]
        ticket = secrets.token_urlsafe(24)
        key = secrets.token_urlsafe(32)
        encrypted = await asyncio.to_thread(encrypt_handoff_payload, payload, f"{kind}:{key}")

        server: asyncio.Server | None = None
        if http_endpoint is not None:
            scheme, port = http_endpoint
            if scheme not in ("http", "https") or not 1 <= int(port) <= 65535:
                raise failure("network")
            port = int(port)
            transport = scheme
            code = f"DFQR2:{kind}:{scheme}:{host}:{port}:{ticket}:{key}"
        else:
            try:
                server = await asyncio.start_server(self._serve, host, 0, limit=1024, backlog=8)
            except OSError as exc:
                raise failure("network") from exc
            port = server.sockets[0].getsockname()[1]
            transport = "tcp"
            code = f"DFQR1:{kind}:{host}:{port}:{ticket}:{key}"

        if self.state == "sending":
            if server is not None:
                server.close()
            raise failure("busy", 409)
        self.close()
        self._server = server
        self._transport = transport
        self.offer_id = secrets.token_hex(16)
        self._ticket = ticket.encode("ascii")
        self._payload = encrypted
        self.state = "waiting"
        self._deadline = time.monotonic() + _TTL
        self._timer = asyncio.get_running_loop().call_later(_TTL, self.close, "expired")
        return {
            "id": self.offer_id, "code": code,
            "host": host, "addresses": addresses, "port": port,
            "ttl": _TTL, "size": len(payload),
        }

    def claim_http(self, ticket: str) -> tuple[str, bytes]:
        """Atomically claim the active HTTP-backed encrypted payload with a one-time ticket."""
        if (
            self._transport not in ("http", "https")
            or self.state != "waiting"
            or not self._ticket
            or not self._payload
            or time.monotonic() >= self._deadline
        ):
            raise failure("unreachable", 410)
        try:
            raw_ticket = ticket.encode("ascii")
        except UnicodeEncodeError as exc:
            raise failure("invalid", 403) from exc
        if len(raw_ticket) != len(self._ticket) or not secrets.compare_digest(raw_ticket, self._ticket):
            raise failure("invalid", 403)
        offer_id = self.offer_id
        data = self._payload
        self.close("sending")
        return offer_id, data

    def finish_http(self, offer_id: str, ok: bool) -> None:
        if offer_id == self.offer_id and self.state == "sending":
            self.state = "sent" if ok else "failed"

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        offer_id = self.offer_id
        self._connections += 1
        claimed = False
        try:
            peer = writer.get_extra_info("peername")
            if not peer or not is_lan(peer[0]) or self._connections > 8:
                return
            writer.write(_HELLO)
            ticket = await asyncio.wait_for(reader.readexactly(32), 5)
            if (offer_id != self.offer_id or time.monotonic() >= self._deadline
                    or not secrets.compare_digest(ticket, self._ticket)):
                return
            # Claim before yielding, even when two scans arrive together.
            claimed = True
            data = memoryview(self._payload)
            self.close("sending")
            writer.write(len(data).to_bytes(4, "big"))
            for offset in range(0, len(data), 65536):
                writer.write(data[offset:offset + 65536])
                await asyncio.wait_for(writer.drain(), 30)
            if await asyncio.wait_for(reader.readexactly(2), 30) == b"OK" and offer_id == self.offer_id:
                self.state = "sent"
        except (OSError, asyncio.IncompleteReadError, TimeoutError):
            pass
        finally:
            self._connections -= 1
            if claimed and offer_id == self.offer_id and self.state == "sending":
                self.state = "failed"
            writer.close()

    async def _receive_http(self, scheme: str, host: str, port: int, ticket: str, limit: int) -> bytes:
        url = f"{scheme}://{host}:{port}/api/sync/handoff/qr/claim"
        timeout = aiohttp.ClientTimeout(total=300, connect=6, sock_connect=6, sock_read=240)
        # LAN HTTPS uses self-signed certs; payload integrity/confidentiality is enforced by DFHE1 AES-256-GCM.
        connector = aiohttp.TCPConnector(ssl=False if scheme == "https" else None)
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.post(url, json={"ticket": ticket}) as resp:
                    if resp.status == 403:
                        raise failure("invalid")
                    if resp.status != 200:
                        raise failure("unreachable", 410)
                    buf = bytearray()
                    async for chunk in resp.content.iter_chunked(65536):
                        if len(buf) + len(chunk) > limit + 64:
                            raise failure("invalid")
                        buf.extend(chunk)
                    return bytes(buf)
        except HandoffError:
            raise
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            raise failure("unreachable", 410) from exc

    async def receive(self, code: str, kind: str, limit: int) -> bytes:
        transport, host, port, ticket, key = parse_offer_code(code, kind)
        if self._receiving:
            raise failure("busy", 409)
        self._receiving = True
        try:
            if transport in ("http", "https"):
                wire = await self._receive_http(transport, host, port, ticket, limit)
                if not wire.startswith(DFHE1_MAGIC):
                    raise failure("invalid")
                raw = await asyncio.to_thread(decrypt_handoff_payload, wire, f"{kind}:{key}")
                if len(raw) > limit:
                    raise failure("invalid")
                return raw

            async with asyncio.timeout(300):
                reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 6)
                try:
                    if await asyncio.wait_for(reader.readexactly(len(_HELLO)), 5) != _HELLO:
                        raise failure("invalid")
                    writer.write(ticket.encode("ascii"))
                    await asyncio.wait_for(writer.drain(), 5)
                    length = int.from_bytes(await asyncio.wait_for(reader.readexactly(4), 6), "big")
                    if not 0 < length <= limit + 64:
                        raise failure("invalid")
                    wire = await asyncio.wait_for(reader.readexactly(length), 240)
                    if not wire.startswith(DFHE1_MAGIC):
                        raise failure("invalid")
                    raw = await asyncio.to_thread(decrypt_handoff_payload, wire, f"{kind}:{key}")
                    if len(raw) > limit:
                        raise failure("invalid")
                    writer.write(b"OK")
                    await writer.drain()
                    return raw
                finally:
                    writer.close()
        except (OSError, asyncio.IncompleteReadError, TimeoutError) as exc:
            raise failure("unreachable", 410) from exc
        finally:
            self._receiving = False
