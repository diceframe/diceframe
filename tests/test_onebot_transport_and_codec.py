"""Offline OneBot v11 & v12 (NapCat / SnowCatQQ / SnowLuma / Lagrange) test suite.

Exercises the real codec and Forward/Reverse WebSocket transport over local
loopback sockets with zero live QQ dependency.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import web

from src.bots.onebot import (
    BotIdentity,
    OneBotTransport,
    OneBotTransportConfig,
    build_action_request,
    detect_protocol,
    is_action_failure,
    parse_cq_string,
    parse_inbound_event,
)


# ------------------------------------------------------------------ Codec tests


def test_detect_and_parse_onebot_v11_array_and_cq_string() -> None:
    arr_payload = {
        "post_type": "message",
        "message_type": "group",
        "self_id": 10000,
        "group_id": 888001,
        "user_id": 20001,
        "message_id": 501,
        "message": [
            {"type": "at", "data": {"qq": "10000"}},
            {"type": "text", "data": {"text": " .r 1d20+2 感知 "}},
            {"type": "at", "data": {"qq": "20002"}},
        ],
    }
    assert detect_protocol(arr_payload) == "onebot11"
    ev = parse_inbound_event(arr_payload)
    assert ev.protocol == "onebot11"
    assert ev.kind == "message"
    assert ev.detail_type == "group"
    assert ev.self_id == "10000"
    assert ev.group_id == "888001"
    assert ev.user_id == "20001"
    assert ev.mentioned_self is True
    assert ev.mentioned_user_ids == ("20002",)
    assert ev.text.strip() == ".r 1d20+2 感知"

    cq_payload = {
        "post_type": "message",
        "message_type": "group",
        "self_id": "10000",
        "group_id": "888001",
        "user_id": "20001",
        "message_id": "502",
        "message": "[CQ:at,qq=10000] 说 &#91;小心&#93;",
    }
    ev2 = parse_inbound_event(cq_payload)
    assert ev2.mentioned_self is True
    assert ev2.text.strip() == "说 [小心]"
    assert len(parse_cq_string("[CQ:at,qq=1] hi")) == 2


def test_detect_and_parse_onebot_v12_snowcat_events() -> None:
    connect_payload = {
        "id": "evt-0",
        "time": 1700000000,
        "type": "meta",
        "detail_type": "connect",
        "sub_type": "",
        "version": {
            "impl": "snowcat",
            "version": "1.0.0",
            "onebot_version": "12",
        },
    }
    assert detect_protocol(connect_payload) == "onebot12"
    meta_ev = parse_inbound_event(connect_payload)
    assert meta_ev.protocol == "onebot12"
    assert meta_ev.kind == "meta"
    assert meta_ev.detail_type == "connect"
    assert meta_ev.impl == "snowcat"

    heartbeat = {
        "id": "evt-1",
        "time": 1700000005,
        "type": "meta",
        "detail_type": "heartbeat",
        "status": {
            "good": True,
            "bots": [{"self": {"platform": "qq", "user_id": "990001"}, "online": True}],
        },
    }
    hb_ev = parse_inbound_event(heartbeat)
    assert hb_ev.self_id == "990001"
    assert hb_ev.platform == "qq"

    msg_payload = {
        "id": "evt-2",
        "time": 1700000010,
        "type": "message",
        "detail_type": "group",
        "sub_type": "",
        "self": {"platform": "qq", "user_id": "990001"},
        "message_id": "m-900",
        "group_id": "g-777",
        "user_id": "u-555",
        "message": [
            {"type": "mention", "data": {"user_id": "990001"}},
            {"type": "text", "data": {"text": " 邀请 "}},
            {"type": "mention", "data": {"user_id": "u-666"}},
            {"type": "mention_all", "data": {}},
        ],
        "alt_message": "@bot 邀请 @friend",
    }
    assert detect_protocol(msg_payload) == "onebot12"
    msg_ev = parse_inbound_event(msg_payload)
    assert msg_ev.protocol == "onebot12"
    assert msg_ev.kind == "message"
    assert msg_ev.detail_type == "group"
    assert msg_ev.self_id == "990001"
    assert msg_ev.group_id == "g-777"
    assert msg_ev.user_id == "u-555"
    assert msg_ev.message_id == "m-900"
    assert msg_ev.mentioned_self is True
    assert msg_ev.mentioned_user_ids == ("u-666",)
    assert msg_ev.text.strip() == "邀请"
    # Segments are normalized so legacy mention helpers see `at.qq` uniformly.
    assert any(s.get("type") == "at" and (s.get("data") or {}).get("qq") == "u-666" for s in msg_ev.segments)


def test_action_serialization_and_error_detection() -> None:
    v11 = build_action_request("onebot11", "send_group_msg", {"group_id": 1}, echo="e1", bot_self=BotIdentity("qq", "99"))
    assert "self" not in v11
    v12 = build_action_request("onebot12", "send_message", {"detail_type": "group"}, echo="e2", bot_self=BotIdentity("qq", "99"))
    assert v12["self"] == {"platform": "qq", "user_id": "99"}
    assert is_action_failure({"status": "ok", "retcode": 0}) == (False, "")
    assert is_action_failure({"status": "failed", "retcode": 10002, "message": "unsupported"}) == (True, "unsupported")


# ----------------------------------------------------------- Fake WS helpers


async def _wait_until(predicate, *, timeout: float = 4.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("Timed out waiting for condition")


class FakeOneBotServer:
    """Loopback fake NapCat (v11) or SnowCatQQ/SnowLuma (v12) WebSocket server."""

    def __init__(
        self,
        *,
        protocol: str = "onebot11",
        token: str = "secret-token",
        support_upload_file: bool = True,
        path: str = "/",
    ) -> None:
        self.protocol = protocol
        self.token = token
        self.support_upload_file = support_upload_file
        self.path = path
        self.received_actions: list[dict[str, Any]] = []
        self.connections: int = 0
        self.ws: web.WebSocketResponse | None = None
        self._runner: web.AppRunner | None = None
        self.port: int = 0

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get(self.path, self._handler)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = int(site._server.sockets[0].getsockname()[1])

    async def stop(self) -> None:
        if self.ws and not self.ws.closed:
            await self.ws.close()
        if self._runner:
            await self._runner.cleanup()

    @property
    def ws_url(self) -> str:
        suffix = "" if self.path == "/" else self.path
        return f"ws://127.0.0.1:{self.port}{suffix}"

    async def push_event(self, payload: dict[str, Any]) -> None:
        assert self.ws is not None and not self.ws.closed
        await self.ws.send_json(payload)

    async def _handler(self, request: web.Request) -> web.StreamResponse:
        if self.token and request.headers.get("Authorization") != f"Bearer {self.token}":
            return web.json_response({"error": "unauthorized"}, status=401)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.ws = ws
        self.connections += 1

        if self.protocol == "onebot12":
            await ws.send_json({
                "id": "meta-connect",
                "time": 1700000000,
                "type": "meta",
                "detail_type": "connect",
                "version": {"impl": "snowcat", "version": "1.2.0", "onebot_version": "12"},
            })
            await ws.send_json({
                "id": "meta-hb",
                "time": 1700000001,
                "type": "meta",
                "detail_type": "heartbeat",
                "status": {"good": True, "bots": [{"self": {"platform": "qq", "user_id": "800001"}, "online": True}]},
            })
        else:
            await ws.send_json({
                "post_type": "meta_event",
                "meta_event_type": "lifecycle",
                "sub_type": "connect",
                "self_id": 700001,
            })

        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            frame = json.loads(msg.data)
            self.received_actions.append(frame)
            action = str(frame.get("action") or "")
            echo = frame.get("echo")
            if action == "upload_file":
                if self.support_upload_file:
                    await ws.send_json({"status": "ok", "retcode": 0, "data": {"file_id": "file-abc-123"}, "echo": echo})
                else:
                    await ws.send_json({"status": "failed", "retcode": 10002, "message": "upload_file unsupported", "echo": echo})
            elif action == "get_group_member_info":
                uid = str((frame.get("params") or {}).get("user_id") or "")
                await ws.send_json({"status": "ok", "retcode": 0, "data": {"is_robot": uid == "999999"}, "echo": echo})
            elif action == "fail_action":
                await ws.send_json({"status": "failed", "retcode": 1400, "message": "bad params", "echo": echo})
            else:
                await ws.send_json({"status": "ok", "retcode": 0, "data": {"message_id": "sent-1"}, "echo": echo})
        return ws


# -------------------------------------------- Forward WS v11 & v12 live tests


@pytest.mark.asyncio
async def test_forward_ws_onebot_v11_napcat_roundtrip(tmp_path: Path) -> None:
    server = FakeOneBotServer(protocol="onebot11", token="tok-v11")
    await server.start()
    received: list[dict[str, Any]] = []
    transport = OneBotTransport(
        OneBotTransportConfig(
            host="127.0.0.1",
            port=server.port,
            token="tok-v11",
            protocol="auto",
            connection_mode="forward_ws",
            reconnect_delay_sec=0.1,
            action_timeout_sec=3.0,
        ),
        lambda payload: _append_async(received, payload),
    )
    runner_task = asyncio.create_task(transport.run())
    try:
        await _wait_until(lambda: transport.connected and transport.bot_self.user_id == "700001")
        assert transport.active_protocol == "onebot11"

        await transport.send_group_text("12345", "hello v11")
        await transport.send_private_text("54321", "dm v11")
        img = tmp_path / "card.png"
        img.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        await transport.send_group_image("12345", str(img), caption="cap")
        assert await transport.is_official_bot("12345", "999999") is True
        assert await transport.is_official_bot("12345", "20001") is False

        with pytest.raises(RuntimeError, match="bad params"):
            await transport.call("fail_action", {})

        actions = [item["action"] for item in server.received_actions]
        assert actions[:3] == ["send_group_msg", "send_private_msg", "send_group_msg"]
        img_seg = server.received_actions[2]["params"]["message"][0]
        assert img_seg["type"] == "image"
        assert img_seg["data"]["file"] == "base64://" + base64.b64encode(img.read_bytes()).decode("ascii")
    finally:
        await transport.stop()
        with contextlib.suppress(asyncio.CancelledError):
            await runner_task
        await server.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("support_upload", [True, False])
async def test_forward_ws_onebot_v12_snowcat_auto_detect_and_image_fallback(
    tmp_path: Path, support_upload: bool,
) -> None:
    server = FakeOneBotServer(
        protocol="onebot12",
        token="tok-v12",
        support_upload_file=support_upload,
        path="/onebot/v12",
    )
    await server.start()
    received: list[dict[str, Any]] = []
    transport = OneBotTransport(
        OneBotTransportConfig(
            ws_url=server.ws_url,
            token="tok-v12",
            protocol="auto",
            connection_mode="forward_ws",
            reconnect_delay_sec=0.1,
            action_timeout_sec=3.0,
        ),
        lambda payload: _append_async(received, payload),
    )
    runner_task = asyncio.create_task(transport.run())
    try:
        await _wait_until(
            lambda: transport.connected
            and transport.active_protocol == "onebot12"
            and transport.bot_self.user_id == "800001"
        )
        assert transport.impl_name == "snowcat"

        await transport.send_group_text("g-100", "hello snowcat")
        await transport.send_private_text("u-200", "private snowcat")
        img = tmp_path / "scene.png"
        img.write_bytes(b"\x89PNG\r\n\x1a\nv12")
        await transport.send_group_image("g-100", str(img), caption="scene")

        first = server.received_actions[0]
        assert first["action"] == "send_message"
        assert first["self"] == {"platform": "qq", "user_id": "800001"}
        assert first["params"]["detail_type"] == "group"
        assert first["params"]["group_id"] == "g-100"

        second = server.received_actions[1]
        assert second["action"] == "send_message"
        assert second["params"]["detail_type"] == "private"
        assert second["params"]["user_id"] == "u-200"

        assert server.received_actions[2]["action"] == "upload_file"
        img_call = server.received_actions[3]
        assert img_call["action"] == "send_message"
        img_seg = img_call["params"]["message"][0]
        if support_upload:
            assert img_seg == {"type": "image", "data": {"file_id": "file-abc-123"}}
        else:
            assert img_seg["type"] == "image"
            assert img_seg["data"]["file"].startswith("base64://")
    finally:
        await transport.stop()
        with contextlib.suppress(asyncio.CancelledError):
            await runner_task
        await server.stop()


@pytest.mark.asyncio
async def test_forward_ws_auto_reconnects_after_drop() -> None:
    server = FakeOneBotServer(protocol="onebot12", token="tok-reconn")
    await server.start()
    received: list[dict[str, Any]] = []
    transport = OneBotTransport(
        OneBotTransportConfig(
            host="127.0.0.1",
            port=server.port,
            token="tok-reconn",
            protocol="auto",
            connection_mode="forward_ws",
            reconnect_delay_sec=0.1,
            action_timeout_sec=3.0,
        ),
        lambda payload: _append_async(received, payload),
    )
    runner_task = asyncio.create_task(transport.run())
    try:
        await _wait_until(lambda: transport.connected and server.connections == 1)
        assert server.ws is not None
        await server.ws.close()
        await _wait_until(lambda: server.connections >= 2 and transport.connected)
        await transport.send_group_text("g-1", "after reconnect")
        assert any(a["action"] == "send_message" for a in server.received_actions)
    finally:
        await transport.stop()
        with contextlib.suppress(asyncio.CancelledError):
            await runner_task
        await server.stop()


# -------------------------------------------- Reverse WS v12 & v11 live tests


@pytest.mark.asyncio
async def test_reverse_ws_auth_and_onebot_v12_snowcat_client() -> None:
    received_events: list[dict[str, Any]] = []
    transport = OneBotTransport(
        OneBotTransportConfig(
            host="127.0.0.1",
            port=0,
            token="rev-secret",
            protocol="auto",
            connection_mode="reverse_ws",
            reverse_ws_path="/onebot/ws",
            action_timeout_sec=3.0,
        ),
        lambda payload: _append_async(received_events, payload),
    )
    server_task = asyncio.create_task(transport.run())
    try:
        await _wait_until(lambda: transport.bound_port > 0)
        base = f"http://127.0.0.1:{transport.bound_port}"

        async with aiohttp.ClientSession() as session:
            # 1) Unauthorized client is rejected with HTTP 401.
            async with session.get(f"{base}/onebot/v12/ws") as resp:
                assert resp.status == 401
            async with session.get(f"{base}/onebot/v12/ws?access_token=wrong") as resp:
                assert resp.status == 401

            # 2) Authorized OneBot v12 SnowCatQQ client connects with subprotocol 12.snowcat.
            server_actions: list[dict[str, Any]] = []
            async with session.ws_connect(
                f"ws://127.0.0.1:{transport.bound_port}/onebot/v12/ws",
                headers={
                    "Authorization": "Bearer rev-secret",
                    "Sec-WebSocket-Protocol": "12.snowcat",
                },
            ) as client_ws:
                await _wait_until(lambda: transport.connected)
                assert transport.active_protocol == "onebot12"
                assert transport.impl_name == "snowcat"

                async def client_responder() -> None:
                    async for msg in client_ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            req = json.loads(msg.data)
                            server_actions.append(req)
                            await client_ws.send_json({
                                "status": "ok",
                                "retcode": 0,
                                "data": {"message_id": "rev-m1"},
                                "echo": req["echo"],
                            })

                resp_task = asyncio.create_task(client_responder())
                try:
                    await client_ws.send_json({
                        "id": "e-rev-1",
                        "time": 1700000100,
                        "type": "message",
                        "detail_type": "group",
                        "self": {"platform": "qq", "user_id": "880001"},
                        "message_id": "rev-in-1",
                        "group_id": "g-rev",
                        "user_id": "u-rev",
                        "message": [
                            {"type": "mention", "data": {"user_id": "880001"}},
                            {"type": "text", "data": {"text": " .r 1d20"}},
                        ],
                    })
                    await _wait_until(lambda: len(received_events) == 1)
                    await transport.send_group_text("g-rev", "reply via reverse ws")
                    assert server_actions[0]["action"] == "send_message"
                    assert server_actions[0]["self"] == {"platform": "qq", "user_id": "880001"}
                    assert server_actions[0]["params"]["group_id"] == "g-rev"
                finally:
                    resp_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await resp_task

            # 3) Query-string access_token + OneBot v11 X-Self-ID also works cleanly.
            async with session.ws_connect(
                f"ws://127.0.0.1:{transport.bound_port}/onebot/ws?access_token=rev-secret",
                headers={"X-Self-ID": "300001"},
            ) as v11_ws:
                await _wait_until(lambda: transport.connected)
                await v11_ws.send_json({
                    "post_type": "meta_event",
                    "meta_event_type": "lifecycle",
                    "self_id": 300001,
                })
                await _wait_until(lambda: transport.active_protocol == "onebot11")
                assert transport.bot_self.user_id == "300001"
    finally:
        await transport.stop()
        with contextlib.suppress(asyncio.CancelledError):
            await server_task


async def _append_async(target: list[dict[str, Any]], payload: dict[str, Any]) -> None:
    target.append(payload)


@pytest.mark.asyncio
async def test_onebot12_upload_file_unsupported_is_cached_per_connection(tmp_path: Path) -> None:
    """SnowCatQQ's OB12 bridge returns 10002 for upload_file; cache fallback per connection."""
    received_actions: list[dict[str, Any]] = []

    async def ws_handler(request: web.Request) -> web.StreamResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({
            "id": "conn-1",
            "time": 1700000000,
            "type": "meta",
            "detail_type": "connect",
            "sub_type": "",
            "version": {"impl": "snowcat", "version": "1.0.0", "onebot_version": "12"},
        })
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            req = json.loads(msg.data)
            received_actions.append(req)
            if req["action"] == "upload_file":
                await ws.send_json({
                    "status": "failed",
                    "retcode": 10002,
                    "data": None,
                    "message": "不支持的动作 upload_file",
                    "echo": req["echo"],
                })
            else:
                await ws.send_json({
                    "status": "ok",
                    "retcode": 0,
                    "data": {"message_id": f"m-{len(received_actions)}"},
                    "message": "",
                    "echo": req["echo"],
                })
        return ws

    app = web.Application()
    app.router.add_get("/", ws_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    img = tmp_path / "card.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\ncard-bytes")

    transport = OneBotTransport(
        OneBotTransportConfig(
            host="127.0.0.1",
            port=port,
            protocol="auto",
            connection_mode="forward_ws",
            heartbeat_sec=0,
        ),
        lambda payload: _append_async([], payload),
    )
    task = asyncio.create_task(transport.run())
    try:
        await _wait_until(lambda: transport.connected and transport.active_protocol == "onebot12")
        r1 = await transport.send_group_image("998877", str(img), caption="图1")
        r2 = await transport.send_group_image("998877", str(img), caption="图2")
        assert r1["status"] == "ok" and r2["status"] == "ok"

        upload_calls = [a for a in received_actions if a["action"] == "upload_file"]
        send_calls = [a for a in received_actions if a["action"] == "send_message"]
        assert len(upload_calls) == 1
        assert len(send_calls) == 2
        expected_b64 = "base64://" + base64.b64encode(img.read_bytes()).decode("ascii")
        assert send_calls[0]["params"]["message"][0] == {"type": "image", "data": {"file": expected_b64}}
        assert send_calls[1]["params"]["message"][0] == {"type": "image", "data": {"file": expected_b64}}
    finally:
        await transport.stop()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await runner.cleanup()
