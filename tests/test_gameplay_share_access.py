"""Registered gameplay/rulebook routes through the real password middleware."""

from unittest.mock import AsyncMock, Mock

from aiohttp.test_utils import TestClient, TestServer, make_mocked_request
import pytest

from src.engine.modules import room_access
from src.webui.access_control import WebAccessControl
from src.webui.routes.plugins import register_plugins
from test_game_query_routes_http import (
    _make_app, _make_game, _owner, _owner_password, play_env, ROOM_HEADER,  # noqa: F401
)


ENDPOINTS = [
    ("GET", "gameplay-view", "gameplay_view", ()),
    ("POST", "gameplay-actions/choose", "gameplay_action", ("choose", {})),
    ("GET", "gameplay-slots/character", "gameplay_slot", ("character",)),
    ("GET", "plugins/pack-a/rulebooks", "list_plugin_rulebooks", ()),
    ("GET", "plugins/pack-a/rulebooks/player", "read_plugin_rulebook", ()),
]


@pytest.mark.parametrize("method,tail,kind", [
    *[(method, tail, "seat") for method, tail, *_ in ENDPOINTS],
    ("POST", "gameplay-view", ""),
    ("GET", "gameplay-view/extra", ""),
    ("GET", "gameplay-actions/choose", ""),
    ("POST", "gameplay-actions/choose/extra", ""),
    ("POST", "gameplay-slots/character", ""),
    ("GET", "gameplay-slots/character/extra", ""),
    ("POST", "plugins/pack-a/rulebooks", ""),
    ("GET", "plugins/pack-a/config", ""),
    ("GET", "plugins/pack-a/rulebooks/player/extra", ""),
])
def test_share_classifies_only_exact_player_operations(method, tail, kind):
    assert WebAccessControl.share_endpoint_kind(
        make_mocked_request(method, f"/api/games/key/{tail}"),
    ) == kind


@pytest.mark.asyncio
@pytest.mark.parametrize("method,tail,service,args", ENDPOINTS)
async def test_password_protected_player_endpoints_keep_seat_room_and_owner_boundaries(
    play_env, monkeypatch, method, tail, service, args,
):
    key, instance = _make_game(play_env, "gameplay-share", bind_adventure=False, room_password="secret")
    other_key, _ = _make_game(play_env, "other-game", bind_adventure=False)
    callback = (AsyncMock if method == "POST" else Mock)(return_value={"ok": True})
    monkeypatch.setattr(play_env.api, service, callback)
    seat_token = room_access.issue_seat_token(instance, "p1")
    seat = {"X-Seat-Token": seat_token, **ROOM_HEADER}
    app = _make_app(play_env)
    register_plugins(app)
    async with TestClient(TestServer(app)) as client:
        async def request(path, headers):
            return await client.request(method, path, headers=headers, **({"json": {}} if method == "POST" else {}))

        path = f"/api/games/{key}/{tail}?user=gm_user&share=1"
        response = await request(path, ROOM_HEADER)
        assert response.status == 401
        response = await request(path, {"X-Seat-Token": "invalid", **ROOM_HEADER})
        assert response.status == 401
        response = await request(path, {"X-Seat-Token": seat_token})
        assert response.status == 403  # Seat identity cannot bypass the room password.
        callback.assert_not_called()
        response = await request(path, seat)
        assert response.status == 200, await response.text()
        if service in {"gameplay_view", "gameplay_action", "gameplay_slot"}:
            callback.assert_called_once_with(key, "p1", False, *args)
        elif service == "list_plugin_rulebooks":
            callback.assert_called_once_with("pack-a", viewer_is_gm=False)
        else:
            callback.assert_called_once_with("pack-a", "player", viewer_is_gm=False)
        callback.reset_mock()
        assert (await request(f"/api/games/{other_key}/{tail}?share=1", seat)).status == 401
        room_access.issue_seat_token(instance, "p1")  # Rotation revokes the old link.
        assert (await request(path, seat)).status == 401
        seat["X-Seat-Token"] = room_access.issue_seat_token(instance, "p1")
        instance.set_player_access(False)
        assert (await request(path, seat)).status == 403
        callback.assert_not_called()


@pytest.mark.asyncio
async def test_password_logged_in_player_with_seat_token_is_not_host_preview(play_env, monkeypatch):
    """受邀玩家用同一实例访问密码登录时，持有座位令牌即座位玩家本人，不是房主预览。

    修复前：owner_authenticated 为真就判预览，整桌玩家都被要求先点「允许代操作」。
    """
    key, instance = _make_game(play_env, "preview-seat", bind_adventure=False)
    seat_token = room_access.issue_seat_token(instance, "p1")
    submit = AsyncMock(return_value={"payload": {"ok": True}, "status": 200})
    monkeypatch.setattr(play_env.api, "submit_action", submit)
    app = _make_app(play_env)
    async with TestClient(TestServer(app)) as client:
        url = f"/api/games/{key}/action?user=p1&share=1"
        owner = _owner()
        # 仅房主身份（无座位凭证）→ 仍是预览模式，动作被拦截。
        denied = await client.post(url, headers=owner, json={"text": "look around"})
        assert denied.status == 403
        submit.assert_not_called()
        # 房主身份 + 该席位令牌 → 以座位玩家身份直接行动。
        allowed = await client.post(
            url, headers={**owner, "X-Seat-Token": seat_token},
            json={"text": "look around"},
        )
        assert allowed.status == 200, await allowed.text()
        submit.assert_called_once()
        assert submit.call_args.args[1] == "p1"

        # 复审 P1-1 回归矩阵：token 是身份权威，?user= 指向别的座位时以令牌为准
        rotated = room_access.issue_seat_token(instance, "p1")  # 轮换：旧令牌作废
        submit.reset_mock()
        mismatched = await client.post(
            f"/api/games/{key}/action?user=p2&share=1",
            headers={**owner, "X-Seat-Token": rotated},
            json={"text": "look around"},
        )
        assert mismatched.status == 200, await mismatched.text()
        submit.assert_called_once()
        assert submit.call_args.args[1] == "p1", "不得以 ?user=p2 身份写入"

        # 复审 P1-2 回归：轮换后的旧令牌对房主会话也返回 401（客户端据此清缓存）
        submit.reset_mock()
        stale = await client.post(
            f"/api/games/{key}/action?user=p1&share=1",
            headers={**owner, "X-Seat-Token": seat_token},
            json={"text": "look around"},
        )
        assert stale.status == 401
        assert (await stale.json())["error_code"] == "SEAT_TOKEN_INVALID"
        submit.assert_not_called()

        # 复审补充：非房主访客伪造 ?user=p2 也只能以令牌座位 p1 行动
        submit.reset_mock()
        forged = await client.post(
            f"/api/games/{key}/action?user=p2&share=1",
            headers={**ROOM_HEADER, "X-Seat-Token": rotated},
            json={"text": "look around"},
        )
        assert forged.status == 200, await forged.text()
        submit.assert_called_once()
        assert submit.call_args.args[1] == "p1"


@pytest.mark.asyncio
async def test_share_seat_allows_self_payment_proposal_and_run_story_read_only(play_env):
    """分享链接玩家允许自助出价 POST /payments 与读取/导出 run-story，仍禁止 GM 写操作。"""
    key, instance = _make_game(play_env, "share-pay-story", bind_adventure=False)
    seat_token = room_access.issue_seat_token(instance, "p1")
    app = _make_app(play_env)
    headers = {**ROOM_HEADER, "X-Seat-Token": seat_token}
    async with TestClient(TestServer(app)) as client:
        # 1. 玩家自助出价放行通过分享网关并成功创建提案
        pay_res = await client.post(
            f"/api/games/{key}/payments?user=p1&share=1",
            headers=headers,
            json={"payer_uid": "p1", "recipient_uid": "p1", "amount": 5, "source": "player_self", "items": ["火把"]},
        )
        assert pay_res.status == 200, await pay_res.text()
        assert (await pay_res.json()).get("ok") is True

        # 2. 试图以 gm_manual 代别人开单仍被业务路由拒绝 403
        forged_pay = await client.post(
            f"/api/games/{key}/payments?user=p1&share=1",
            headers=headers,
            json={"payer_uid": "p2", "recipient_uid": "p2", "amount": 5, "source": "gm_manual"},
        )
        assert forged_pay.status == 403

        # 3. GET /run-story 放行（成员可读终局）
        story_res = await client.get(f"/api/games/{key}/run-story?user=p1&share=1", headers=headers)
        assert story_res.status == 200, await story_res.text()

        # 4. POST /run-story/prepare（GM 写操作）仍在分享网关被拦
        prep_res = await client.post(
            f"/api/games/{key}/run-story/prepare?user=p1&share=1",
            headers=headers,
            json={"run_id": instance.run_id},
        )
        assert prep_res.status in {401, 403}
