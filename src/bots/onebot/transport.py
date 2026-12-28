"""Unified OneBot v11 & v12 WebSocket transport (Forward WS + Reverse WS)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hmac
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from src.bots.onebot.codec import (
    build_action_request,
    detect_protocol,
    extract_bot_identity,
    is_action_failure,
)
from src.bots.onebot.models import BotIdentity, OneBotTransportConfig

_RECONNECT_BACKOFF_FACTOR = 2.0
_RECONNECT_MAX_SEC = 60.0


class OneBotTransport:
    """Bi-directional OneBot v11/v12 WebSocket driver.

    Supports both:
    - ``forward_ws``: client connects to NapCat / SnowCatQQ / SnowLuma / Lagrange WS server.
    - ``reverse_ws``: aiohttp server accepts incoming WS connections from the OneBot runtime.

    In ``protocol="auto"`` mode, the driver auto-detects OneBot v12 vs v11 from
    the WebSocket subprotocol header or the first inbound event and adapts
    outbound actions accordingly.
    """

    def __init__(
        self,
        config: OneBotTransportConfig,
        on_payload: Callable[[dict[str, Any]], Awaitable[None]],
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.on_payload = on_payload
        self.logger = logger or logging.getLogger("trpg.onebot.transport")

        self._stop = False
        self._stop_event = asyncio.Event()
        self._ws: aiohttp.ClientWebSocketResponse | web.WebSocketResponse | None = None
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._bound_port: int = 0
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._send_lock = asyncio.Lock()
        self._official_bot_cache: dict[str, bool] = {}
        self._v12_upload_file_supported: bool | None = None

        configured_protocol = config.normalized_protocol()
        self._protocol_mode: str = configured_protocol
        self.active_protocol: str = "onebot12" if configured_protocol == "onebot12" else "onebot11"
        self.bot_self: BotIdentity = BotIdentity()
        self.impl_name: str = ""

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed

    @property
    def bound_port(self) -> int:
        return self._bound_port

    async def run(self) -> None:
        self._stop = False
        self._stop_event.clear()
        if self.config.normalized_connection_mode() == "reverse_ws":
            await self._run_reverse_ws()
        else:
            await self._run_forward_ws()

    async def _run_forward_ws(self) -> None:
        headers = {"Authorization": f"Bearer {self.config.token}"} if self.config.token else {}
        backoff = max(0.1, float(self.config.reconnect_delay_sec or 1.0))
        url = self.config.resolved_ws_url
        while not self._stop:
            try:
                timeout = aiohttp.ClientTimeout(total=None, connect=10)
                async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
                    async with session.ws_connect(
                        url,
                        heartbeat=self.config.heartbeat_sec or None,
                    ) as websocket:
                        self._ws = websocket
                        self._v12_upload_file_supported = None
                        backoff = max(0.1, float(self.config.reconnect_delay_sec or 1.0))
                        self.logger.info(
                            "OneBot Forward WS connected: url=%s protocol_mode=%s",
                            url, self._protocol_mode,
                        )
                        async for message in websocket:
                            if message.type == aiohttp.WSMsgType.TEXT:
                                await self._dispatch(message.data)
                            elif message.type in {
                                aiohttp.WSMsgType.CLOSE,
                                aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR,
                            }:
                                break
            except asyncio.CancelledError:
                raise
            except Exception:
                self.logger.warning(
                    "OneBot Forward WS connect failed, retrying in %.1fs: %s",
                    backoff, url,
                )
            finally:
                self._ws = None
                self._fail_pending("OneBot WebSocket disconnected")
            if not self._stop:
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                    break
                except asyncio.TimeoutError:
                    backoff = min(backoff * _RECONNECT_BACKOFF_FACTOR, _RECONNECT_MAX_SEC)

    async def _run_reverse_ws(self) -> None:
        app = web.Application()
        for path in self.config.normalized_reverse_paths():
            app.router.add_get(path, self._handle_reverse_ws)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, self.config.host, int(self.config.port))
        await site.start()
        self._runner = runner
        self._site = site
        self._bound_port = self._extract_bound_port(site)
        self.logger.info(
            "OneBot Reverse WS listening: host=%s port=%s paths=%s protocol_mode=%s",
            self.config.host,
            self._bound_port,
            self.config.normalized_reverse_paths(),
            self._protocol_mode,
        )
        try:
            await self._stop_event.wait()
        finally:
            await self._cleanup_reverse_server()

    @staticmethod
    def _extract_bound_port(site: web.TCPSite) -> int:
        server = getattr(site, "_server", None)
        sockets = getattr(server, "sockets", None) or []
        for sock in sockets:
            try:
                return int(sock.getsockname()[1])
            except Exception:
                continue
        return 0

    def _authorize_reverse_request(self, request: web.Request) -> bool:
        expected = str(self.config.token or "")
        if not expected:
            return True
        auth_header = str(request.headers.get("Authorization") or "").strip()
        if auth_header.lower().startswith("bearer "):
            presented = auth_header[7:].strip()
            if hmac.compare_digest(presented, expected):
                return True
        query_token = str(request.query.get("access_token") or "").strip()
        if query_token and hmac.compare_digest(query_token, expected):
            return True
        return False

    async def _handle_reverse_ws(self, request: web.Request) -> web.StreamResponse:
        if not self._authorize_reverse_request(request):
            self.logger.warning("Rejected unauthorized OneBot Reverse WS client from %s", request.remote)
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)

        requested_protocols = [
            proto.strip()
            for proto in str(request.headers.get("Sec-WebSocket-Protocol") or "").split(",")
            if proto.strip()
        ]
        if self._protocol_mode == "auto":
            for proto in requested_protocols:
                if proto.startswith("12.") or proto == "12":
                    self.active_protocol = "onebot12"
                    if "." in proto:
                        self.impl_name = proto.split(".", 1)[1]
                    break
        header_self = str(request.headers.get("X-Self-ID") or "").strip()
        if header_self and not self.bot_self.user_id:
            self.bot_self = BotIdentity(platform=self.bot_self.platform or "qq", user_id=header_self)

        ws = web.WebSocketResponse(
            heartbeat=self.config.heartbeat_sec or None,
            protocols=tuple(requested_protocols),
        )
        await ws.prepare(request)

        previous = self._ws
        self._ws = ws
        self._v12_upload_file_supported = None
        if previous is not None and not previous.closed:
            with contextlib.suppress(Exception):
                await previous.close()
        self.logger.info(
            "OneBot Reverse WS client connected: remote=%s path=%s protocol=%s",
            request.remote, request.path, self.active_protocol,
        )
        try:
            async for message in ws:
                if message.type == aiohttp.WSMsgType.TEXT:
                    await self._dispatch(message.data)
                elif message.type in {
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.ERROR,
                }:
                    break
        finally:
            if self._ws is ws:
                self._ws = None
                self._fail_pending("OneBot Reverse WS client disconnected")
            self.logger.info("OneBot Reverse WS client disconnected: remote=%s", request.remote)
        return ws

    async def _cleanup_reverse_server(self) -> None:
        if self._ws and not self._ws.closed:
            with contextlib.suppress(Exception):
                await self._ws.close()
        self._ws = None
        self._fail_pending("OneBot transport stopped")
        if self._runner is not None:
            with contextlib.suppress(Exception):
                await self._runner.cleanup()
        self._runner = None
        self._site = None
        self._bound_port = 0

    async def stop(self) -> None:
        self._stop = True
        self._stop_event.set()
        if self._ws and not self._ws.closed:
            with contextlib.suppress(Exception):
                await self._ws.close()

    async def call(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if not self._ws or self._ws.closed:
            raise RuntimeError("OneBot WebSocket is not connected")
        echo = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self._pending[echo] = future
        frame = build_action_request(
            self.active_protocol,
            action,
            params,
            echo=echo,
            bot_self=self.bot_self if self.active_protocol == "onebot12" else None,
        )
        try:
            async with self._send_lock:
                await self._ws.send_json(frame)
            result = await asyncio.wait_for(future, timeout=self.config.action_timeout_sec)
            self._raise_if_failed(action, result)
            return result
        finally:
            self._pending.pop(echo, None)

    async def send_group_text(self, group_id: str, text: str) -> dict[str, Any]:
        if self.active_protocol == "onebot12":
            return await self.call("send_message", {
                "detail_type": "group",
                "group_id": str(group_id),
                "message": [{"type": "text", "data": {"text": text}}],
            })
        return await self.call("send_group_msg", {
            "group_id": int(group_id) if str(group_id).isdigit() else group_id,
            "message": [{"type": "text", "data": {"text": text}}],
        })

    async def send_private_text(self, user_id: str, text: str) -> dict[str, Any]:
        if self.active_protocol == "onebot12":
            return await self.call("send_message", {
                "detail_type": "private",
                "user_id": str(user_id),
                "message": [{"type": "text", "data": {"text": text}}],
            })
        return await self.call("send_private_msg", {
            "user_id": int(user_id) if str(user_id).isdigit() else user_id,
            "message": [{"type": "text", "data": {"text": text}}],
        })

    async def send_group_image(self, group_id: str, image_path: str, caption: str = "") -> dict[str, Any]:
        if self.active_protocol == "onebot12":
            return await self._send_v12_image(
                detail_type="group",
                target_key="group_id",
                target_id=str(group_id),
                image_path=image_path,
                caption=caption,
            )
        message: list[dict[str, Any]] = [{"type": "image", "data": {"file": self._image_as_base64(image_path)}}]
        if caption:
            message.append({"type": "text", "data": {"text": "\n" + caption}})
        return await self.call("send_group_msg", {
            "group_id": int(group_id) if str(group_id).isdigit() else group_id,
            "message": message,
        })

    async def send_private_image(self, user_id: str, image_path: str, caption: str = "") -> dict[str, Any]:
        if self.active_protocol == "onebot12":
            return await self._send_v12_image(
                detail_type="private",
                target_key="user_id",
                target_id=str(user_id),
                image_path=image_path,
                caption=caption,
            )
        message: list[dict[str, Any]] = [{"type": "image", "data": {"file": self._image_as_base64(image_path)}}]
        if caption:
            message.append({"type": "text", "data": {"text": "\n" + caption}})
        return await self.call("send_private_msg", {
            "user_id": int(user_id) if str(user_id).isdigit() else user_id,
            "message": message,
        })

    async def _send_v12_image(
        self,
        *,
        detail_type: str,
        target_key: str,
        target_id: str,
        image_path: str,
        caption: str = "",
    ) -> dict[str, Any]:
        raw_b64 = self._image_raw_base64(image_path)
        filename = Path(image_path).name or "image.png"
        image_segment: dict[str, Any]
        if self._v12_upload_file_supported is False:
            image_segment = {"type": "image", "data": {"file": "base64://" + raw_b64}}
        else:
            try:
                uploaded = await self.call("upload_file", {
                    "type": "data",
                    "name": filename,
                    "data": raw_b64,
                })
                data = uploaded.get("data") if isinstance(uploaded, dict) else {}
                file_id = str((data or {}).get("file_id") or "").strip()
                if not file_id:
                    raise RuntimeError("upload_file returned empty file_id")
                self._v12_upload_file_supported = True
                image_segment = {"type": "image", "data": {"file_id": file_id}}
            except Exception:
                self._v12_upload_file_supported = False
                self.logger.debug("OneBot v12 upload_file failed; caching inline base64 fallback for this connection", exc_info=True)
                image_segment = {"type": "image", "data": {"file": "base64://" + raw_b64}}
        message: list[dict[str, Any]] = [image_segment]
        if caption:
            message.append({"type": "text", "data": {"text": "\n" + caption}})
        return await self.call("send_message", {
            "detail_type": detail_type,
            target_key: target_id,
            "message": message,
        })

    @staticmethod
    def _image_raw_base64(image_path: str) -> str:
        return base64.b64encode(Path(image_path).read_bytes()).decode("ascii")

    @classmethod
    def _image_as_base64(cls, image_path: str) -> str:
        return "base64://" + cls._image_raw_base64(image_path)

    async def is_official_bot(self, group_id: str, user_id: str) -> bool:
        key = f"{group_id}:{user_id}"
        if key in self._official_bot_cache:
            return self._official_bot_cache[key]
        try:
            if self.active_protocol == "onebot12":
                result = await self.call("get_group_member_info", {
                    "group_id": str(group_id),
                    "user_id": str(user_id),
                })
            else:
                result = await self.call("get_group_member_info", {
                    "group_id": int(group_id) if str(group_id).isdigit() else group_id,
                    "user_id": int(user_id) if str(user_id).isdigit() else user_id,
                    "no_cache": True,
                })
            data = result.get("data") if isinstance(result, dict) else {}
            is_robot = bool((data or {}).get("is_robot") or (data or {}).get("is_bot"))
        except Exception:
            self.logger.debug("Could not query get_group_member_info for official-bot check; allowing user")
            is_robot = False
        self._official_bot_cache[key] = is_robot
        return is_robot

    @staticmethod
    def _raise_if_failed(action: str, payload: dict[str, Any]) -> None:
        failed, message = is_action_failure(payload)
        if failed:
            raise RuntimeError(f"OneBot action {action} failed: {message}")

    async def _dispatch(self, raw: str) -> None:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self.logger.warning("Ignoring malformed OneBot JSON frame")
            return
        if not isinstance(payload, dict):
            return
        echo = str(payload.get("echo") or "")
        if echo:
            future = self._pending.get(echo)
            if future and not future.done():
                future.set_result(payload)
            return

        detected = detect_protocol(payload)
        if self._protocol_mode == "auto" and detected:
            if detected != self.active_protocol:
                self.logger.info("OneBot protocol auto-detected: %s -> %s", self.active_protocol, detected)
            self.active_protocol = detected
        identity = extract_bot_identity(payload)
        if identity and identity.user_id:
            self.bot_self = identity
        version = payload.get("version")
        if isinstance(version, dict) and str(version.get("impl") or "").strip():
            self.impl_name = str(version["impl"]).strip()

        task: asyncio.Task[None] = asyncio.create_task(self._invoke_payload(payload))
        task.add_done_callback(self._log_task_error)

    async def _invoke_payload(self, payload: dict[str, Any]) -> None:
        await self.on_payload(payload)

    def _fail_pending(self, message: str) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(RuntimeError(message))
        self._pending.clear()

    def _log_task_error(self, task: asyncio.Task[Any]) -> None:
        if not task.cancelled() and task.exception():
            self.logger.error("OneBot inbound payload handler failed", exc_info=task.exception())
