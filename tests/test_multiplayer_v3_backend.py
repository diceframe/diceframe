"""Backend tests for V3 multiplayer upgrades: delegated peer SSE revocation,
share-scoped character cards isolation, and owner-only local guest relay."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine.modules import room_access
from src.webui.access_control import WebAccessControl
from src.webui.connection_pool import ConnectionPool
from src.webui.routes.character_cards import register_character_cards
from src.webui.routes.guest_relay import (
    is_allowed_relay_path,
    parse_friend_invite_url,
    register_guest_relay,
)
from src.webui.routes.sse import register_sse
from src.webui.sse_ticket import SseTicketStore
from test_game_query_routes_http import ROOM_HEADER, _owner, _owner_password  # noqa: F401
from test_game_query_routes_http import play_env  # noqa: F401
from test_share_gm_seat_guard import _share_url, share_env  # noqa: F401


def _sse_app(env):
    env.app["sse_tickets"] = SseTicketStore()
    env.app["connection_pool"] = ConnectionPool()
    register_sse(env.app)
    return env.app


@pytest.mark.asyncio
async def test_delegated_peer_sse_revokes_on_access_close_and_removal(share_env):
    """Host bridging a guest seat via delegate=1 must revoke when player_access closes."""
    env = share_env
    async with TestClient(TestServer(_sse_app(env))) as client:
        issued = await client.post(
            f"/api/games/{env.key}/sse-ticket?share=1&user=p1&delegate=1",
            headers=_owner(),
        )
        body = await issued.json()
        assert issued.status == 200, body
        stream = await client.get(f"/api/games/{env.key}/sse?ticket={body['ticket']}")
        assert stream.status == 200
        first = await asyncio.wait_for(stream.content.readuntil(b"\n\n"), 5)
        assert b'"baseline"' in first

        room_access.replace_player_access_open(env.instance, False)
        rest = await asyncio.wait_for(stream.content.read(), 5)
    assert b"event: revoked" in rest
    assert b"PLAYER_ACCESS_CLOSED" in rest


@pytest.mark.asyncio
async def test_delegated_peer_character_cards_never_leak_private_cards():
    """Host querying /character-cards?share=1&delegate=1 only returns shareable/plugin cards."""
    private_card = {"id": "priv1", "name": "Host Secret PC", "owner_scope": "owner"}
    shared_card = {"id": "pub1", "name": "Plugin Fighter", "owner_scope": "shared", "plugin_id": "core"}
    fake_api = SimpleNamespace(
        game_detail=lambda gk: {"game_key": gk},
        list_character_cards=lambda: {"cards": [private_card, shared_card]},
        list_shareable_character_cards=lambda: {"cards": [shared_card]},
    )
    access = WebAccessControl({"access_token": "owner-secret-password"})
    app = web.Application(middlewares=[access.middleware])
    app["api"] = fake_api
    register_character_cards(app)

    owner_headers = {"Authorization": "Bearer owner-secret-password"}
    async with TestClient(TestServer(app)) as client:
        owner_res = await client.get("/api/games/g1/character-cards", headers=owner_headers)
        assert owner_res.status == 200
        assert len((await owner_res.json())["cards"]) == 2

        delegated_res = await client.get(
            "/api/games/g1/character-cards?share=1&delegate=1",
            headers=owner_headers,
        )
        assert delegated_res.status == 200
        cards = (await delegated_res.json())["cards"]
        assert [c["id"] for c in cards] == ["pub1"]


def test_guest_relay_url_parser_and_path_allowlist():
    parsed = parse_friend_invite_url("https://friend.example.com/df/#/join?game=web%7Cg1&share=1&seat=st_123")
    assert parsed["remote_base"] == "https://friend.example.com/df"
    assert parsed["remote_origin"] == "https://friend.example.com"
    assert parsed["game_key"] == "web|g1"
    assert parsed["seat_token"] == "st_123"

    assert is_allowed_relay_path("web|g1", "GET", "/api/games/web%7Cg1/log") is True
    assert is_allowed_relay_path("web|g1", "POST", "/api/games/web%7Cg1/action") is True
    assert is_allowed_relay_path("web|g1", "GET", "/api/rules/dnd2024_srd/builder") is True
    assert is_allowed_relay_path("web|g1", "GET", "/api/games/other_game/log") is False
    assert is_allowed_relay_path("web|g1", "GET", "/api/config") is False
    assert is_allowed_relay_path("web|g1", "POST", "/api/rules/dnd2024_srd/builder") is False
    assert is_allowed_relay_path("web|g1", "GET", "/api/guest-relay/sessions") is False

    with pytest.raises(ValueError, match="guest_relay_unsupported_link"):
        parse_friend_invite_url("https://friend.example.com/#/settings")
    with pytest.raises(ValueError, match="guest_relay_missing_game"):
        parse_friend_invite_url("https://friend.example.com/#/join?share=1")


@pytest.mark.asyncio
async def test_guest_relay_proxies_scoped_game_strips_owner_creds_and_streams_sse():
    seen_headers: list[dict[str, str]] = []

    async def remote_detail(request: web.Request) -> web.Response:
        seen_headers.append(dict(request.headers))
        return web.json_response({"game_key": "g_friend", "world_name": "Sunlit Tavern", "has_room_password": False})

    async def remote_action(request: web.Request) -> web.Response:
        seen_headers.append(dict(request.headers))
        body = await request.json()
        return web.json_response({"ok": True, "echo": body.get("text")})

    async def remote_sse(request: web.Request) -> web.StreamResponse:
        seen_headers.append(dict(request.headers))
        resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b'id: r1.p0.a0.s0\ndata: {"type":"baseline"}\n\n')
        await resp.write(b'id: r2.p0.a0.s1\ndata: {"type":"public_actions"}\n\n')
        return resp

    remote_app = web.Application()
    remote_app.router.add_get("/api/games/g_friend", remote_detail)
    remote_app.router.add_post("/api/games/g_friend/action", remote_action)
    remote_app.router.add_get("/api/games/g_friend/sse", remote_sse)

    access = WebAccessControl({"access_token": "local-owner-secret"})
    local_app = web.Application(middlewares=[access.middleware])
    register_guest_relay(local_app)

    owner_headers = {"Authorization": "Bearer local-owner-secret", "Cookie": "session=local-cookie"}
    async with TestServer(remote_app) as remote_srv, TestClient(TestServer(local_app)) as client:
        invite_url = f"http://127.0.0.1:{remote_srv.port}/#/join?game=g_friend&share=1&seat=seat_abc"

        # Non-owner cannot create a guest relay session.
        denied = await client.post("/api/guest-relay/sessions", json={"invite_url": invite_url})
        assert denied.status in {401, 403}

        # Local owner creates a session.
        created = await client.post(
            "/api/guest-relay/sessions",
            json={"invite_url": invite_url},
            headers=owner_headers,
        )
        assert created.status == 200
        data = await created.json()
        assert data["ok"] is True
        assert data["game_key"] == "g_friend"
        assert data["world_name"] == "Sunlit Tavern"
        sid = data["session_id"]
        stream_token = data["stream_token"]

        # Proxying an out-of-scope path is blocked.
        blocked = await client.get(
            f"/api/guest-relay/sessions/{sid}/proxy/api/config",
            headers=owner_headers,
        )
        assert blocked.status == 403

        # Proxying invited game strips owner Authorization/Cookie and forwards X-Seat-Token.
        act = await client.post(
            f"/api/guest-relay/sessions/{sid}/proxy/api/games/g_friend/action",
            json={"text": "Look around"},
            headers={**owner_headers, "X-Seat-Token": "seat_abc"},
        )
        assert act.status == 200
        assert (await act.json())["echo"] == "Look around"
        last_headers = {k.lower(): v for k, v in seen_headers[-1].items()}
        assert "authorization" not in last_headers
        assert "cookie" not in last_headers
        assert last_headers.get("x-seat-token") == "seat_abc"

        # SSE stream works via relay_token without Authorization header (EventSource compatible).
        sse_bad = await client.get(f"/api/guest-relay/sessions/{sid}/events?relay_token=wrong")
        assert sse_bad.status == 401
        sse_ok = await client.get(f"/api/guest-relay/sessions/{sid}/events?relay_token={stream_token}&ticket=t1")
        assert sse_ok.status == 200
        stream_body = await sse_ok.read()
        assert b'"baseline"' in stream_body
        assert b'"public_actions"' in stream_body

        # Delete cleans up session.
        deleted = await client.delete(f"/api/guest-relay/sessions/{sid}", headers=owner_headers)
        assert deleted.status == 200
        gone = await client.get(
            f"/api/guest-relay/sessions/{sid}/proxy/api/games/g_friend",
            headers=owner_headers,
        )
        assert gone.status == 404
