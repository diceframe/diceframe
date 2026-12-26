"""Offline full-stack Chat-Core + SSE + QQ/OneBot v11/v12 E2E test suite.

Exercises real HTTP + real SSE streaming + BridgeSyncCoordinator +
DiceFrameBridgeService + QQTRPGAdapter + NapCatTransport against loopback
fake DiceFrame & OneBot v11/v12 servers (zero live QQ required).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from src.bots.bridge_core.client import DiceFrameClient
from src.bots.bridge_core.models import BridgeInput
from src.bots.bridge_core.service import BridgeServiceConfig, DiceFrameBridgeService
from src.bots.bridge_core.sse_sync import BridgeSyncCoordinator, SseSyncConfig
from src.bots.bridge_core.store import JsonBridgeStore
from src.bots.onebot.models import OneBotTransportConfig
from tests.test_onebot_transport_and_codec import FakeOneBotServer, _wait_until

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugins" / "qq-napcat"
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from src.bots.qq.adapter import QQTRPGAdapter  # noqa: E402
from src.bots.qq.config import QQBotConfig  # noqa: E402
from src.bots.qq.transport import NapCatTransport  # noqa: E402


# --------------------------------------------------- Fake DiceFrame HTTP + SSE


class FakeDiceFrameServer:
    """In-memory aiohttp DiceFrame backend supporting HTTP gameplay APIs & live SSE."""

    def __init__(self, *, bot_token: str = "df-bot-token", language: str = "zh-CN") -> None:
        self.bot_token = bot_token
        self.language = language
        self.run_id = "run-1"
        self.round_number = 1
        self.players: list[dict[str, Any]] = [
            {
                "user_id": "gm-1",
                "character_name": "主持人",
                "control": {"mode": "human"},
                "character_sheet": {"hp": 10, "max_hp": 10, "gold": 0, "attributes": {}, "level_up_points": 0},
            },
            {
                "user_id": "p-1",
                "character_name": "艾琳",
                "control": {"mode": "unclaimed"},
                "character_sheet": {
                    "hp": 12,
                    "max_hp": 15,
                    "gold": 25,
                    "attributes": {"str": 10, "dex": 14},
                    "level_up_points": 3,
                },
            },
        ]
        self.rule_attrs = [
            {"key": "str", "name": "STR", "display_name": "力量"},
            {"key": "dex", "name": "DEX", "display_name": "敏捷"},
        ]
        self.roll_requests_list: list[dict[str, Any]] = []
        self.speech_utterances: list[dict[str, Any]] = []
        self.economy_proposals: list[dict[str, Any]] = [
            {
                "id": "eco-7",
                "sequence": 7,
                "kind": "purchase",
                "amount": 5,
                "reason": "渡船费",
                "status": "pending",
                "payer_uid": "p-1",
                "approval_policy": "payer",
                "round": 1,
            }
        ]
        self.control_calls: list[tuple[str, str, str]] = []
        self.gm_commands: list[str] = []
        self.rollback_calls: int = 0
        self.resolved_payments: list[tuple[str, bool]] = []
        self.resolved_roll_ids: list[str] = []
        self.sse_last_event_ids: list[str] = []
        self.sse_connections: int = 0
        self._sse_queues: list[asyncio.Queue[tuple[str, str, dict[str, Any]] | None]] = []
        self._runner: web.AppRunner | None = None
        self.port: int = 0

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def start(self) -> None:
        app = web.Application()
        app.router.add_post("/api/bot/bind-game", self._bind_game)
        app.router.add_post("/api/bot/bridge/extensions", self._bridge_extensions)
        app.router.add_get("/api/config", self._public_config)
        app.router.add_get("/api/games/{game_key}", self._detail)
        app.router.add_get("/api/games/{game_key}/characters", self._characters)
        app.router.add_put("/api/games/{game_key}/character/{uid}", self._update_character)
        app.router.add_post("/api/games/{game_key}/players/{uid}/control", self._set_control)
        app.router.add_post("/api/games/{game_key}/roll-requests/quick", self._quick_roll)
        app.router.add_get("/api/games/{game_key}/roll-requests", self._list_rolls)
        app.router.add_post("/api/games/{game_key}/roll-requests/{rid}/roll", self._resolve_roll)
        app.router.add_post("/api/games/{game_key}/say", self._say)
        app.router.add_get("/api/games/{game_key}/speech", self._speech)
        app.router.add_post("/api/games/{game_key}/payments/{pid}", self._resolve_payment)
        app.router.add_post("/api/games/{game_key}/gm-command", self._gm_command)
        app.router.add_post("/api/games/{game_key}/rollback", self._rollback)
        app.router.add_get("/api/games/{game_key}/sse", self._sse)

        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = int(site._server.sockets[0].getsockname()[1])

    async def stop(self) -> None:
        self.close_all_sse()
        if self._runner:
            await self._runner.cleanup()

    def push_sse(self, event_name: str, payload: dict[str, Any], *, event_id: str = "") -> None:
        for queue in list(self._sse_queues):
            queue.put_nowait((event_name, event_id, payload))

    def close_all_sse(self) -> None:
        for queue in list(self._sse_queues):
            queue.put_nowait(None)

    def _check_auth(self, request: web.Request) -> web.Response | None:
        if request.headers.get("X-Bot-Token") != self.bot_token:
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        return None

    async def _public_config(self, _request: web.Request) -> web.Response:
        return web.json_response({"public_base_url": self.base_url})

    async def _bridge_extensions(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        body = await request.json()
        return web.json_response({
            "handled": False,
            "payload": body.get("payload") if isinstance(body.get("payload"), dict) else {},
            "outputs": [],
            "applied": [],
        })

    async def _bind_game(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        body = await request.json()
        return web.json_response({
            "ok": True,
            "game_key": body["game_key"],
            "gm_uid": "gm-1",
            "world_name": "灰潮渡口",
            "language": self.language,
            "bot_surface": "full",
            "players": self.players,
        })

    async def _detail(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        return web.json_response({
            "ok": True,
            "run_id": self.run_id,
            "gm_uid": "gm-1",
            "round_number": self.round_number,
            "recap": {"pending_actions": [], "recent_rounds": []},
            "pending_luck_decisions": [],
            "economy_proposals": self.economy_proposals,
            "scene_image": {},
        })

    async def _characters(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        return web.json_response({"ok": True, "players": self.players, "rule_attrs": self.rule_attrs})

    async def _update_character(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        uid = request.match_info["uid"]
        body = await request.json()
        player = next((p for p in self.players if p["user_id"] == uid), None)
        assert player is not None
        sheet = player["character_sheet"]
        for key, new_val in (body.get("attributes") or {}).items():
            old_val = int(sheet["attributes"].get(key, 0) or 0)
            sheet["attributes"][key] = int(new_val)
            sheet["level_up_points"] = max(0, int(sheet["level_up_points"]) - (int(new_val) - old_val))
        return web.json_response({"ok": True, "character_sheet": sheet})

    async def _set_control(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        uid = request.match_info["uid"]
        actor = request.headers.get("X-Bot-Actor", "")
        body = await request.json()
        mode = str(body.get("mode") or "")
        self.control_calls.append((actor, uid, mode))
        player = next((p for p in self.players if p["user_id"] == uid), None)
        assert player is not None
        player["control"] = {"mode": mode}
        return web.json_response({"ok": True, "user_id": uid, "character_name": player["character_name"], "mode": mode})

    async def _quick_roll(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        actor = request.headers.get("X-Bot-Actor", "")
        body = await request.json()
        formula = str(body.get("formula") or "")
        if "d" not in formula.lower():
            return web.json_response({"ok": False, "error": "invalid formula", "error_code": "manual_roll_request_invalid"}, status=400)
        player = next((p for p in self.players if p["user_id"] == actor), None)
        name = (player or {}).get("character_name") or actor
        res = {"formula": formula, "rolls": [15], "modifier": 2 if "+2" in formula else 0, "total": 17 if "+2" in formula else 15}
        req = {
            "id": f"mr_quick_{len(self.roll_requests_list) + 1}",
            "run_id": self.run_id,
            "source": "quick",
            "purpose": "free",
            "label": str(body.get("label") or ""),
            "formula": formula,
            "status": "resolved",
            "target_uids": [actor],
            "target_names": {actor: name},
            "results": {actor: res},
        }
        self.roll_requests_list.append(req)
        return web.json_response({"ok": True, "request": req, "result": res})

    async def _list_rolls(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        return web.json_response({"ok": True, "run_id": self.run_id, "requests": self.roll_requests_list})

    async def _resolve_roll(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        rid = request.match_info["rid"]
        actor = request.headers.get("X-Bot-Actor", "")
        body = await request.json()
        target = str(body.get("target_uid") or actor)
        req = next((item for item in self.roll_requests_list if item["id"] == rid), None)
        assert req is not None
        assert body.get("run_id") == self.run_id
        res = {
            "formula": req["formula"],
            "rolls": [16],
            "modifier": 0,
            "total": 16,
            "target": req.get("target"),
            "verdict": "success" if req.get("target") and 16 >= int(req["target"]) else "",
        }
        req["results"][target] = res
        self.resolved_roll_ids.append(rid)
        if all(u in req["results"] for u in req["target_uids"]):
            req["status"] = "resolved"
        return web.json_response({"ok": True, "result": res, "request": req})

    async def _say(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        actor = request.headers.get("X-Bot-Actor", "")
        body = await request.json()
        player = next((p for p in self.players if p["user_id"] == actor), None)
        utt = {
            "id": f"utt-{len(self.speech_utterances) + 1}",
            "actor_uid": actor,
            "actor_name": (player or {}).get("character_name") or actor,
            "text": str(body.get("text") or ""),
            "mode": str(body.get("mode") or "in_character"),
            "audience": str(body.get("audience") or "table"),
            "round": self.round_number,
        }
        self.speech_utterances.append(utt)
        self.push_sse("message", {"type": "table_speech_changed"}, event_id=f"r{self.round_number}.p0.a0.s{len(self.speech_utterances):010x}")
        return web.json_response({"ok": True, "kind": "table_speech", "utterance": utt, "action_consumed": False, "advanced": False})

    async def _speech(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        since = int(request.query.get("since") or "0")
        visible = self.speech_utterances[since:]
        return web.json_response({
            "ok": True,
            "kind": "table_speech",
            "utterances": visible,
            "cursor": str(len(self.speech_utterances)),
            "oldest_seq": 0,
            "truncated": False,
        })

    async def _resolve_payment(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        pid = request.match_info["pid"]
        body = await request.json()
        accepted = bool(body.get("accepted"))
        self.resolved_payments.append((pid, accepted))
        for item in self.economy_proposals:
            if item["id"] == pid:
                item["status"] = "accepted" if accepted else "rejected"
        return web.json_response({"ok": True, "accepted": accepted})

    async def _gm_command(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        body = await request.json()
        cmd = str(body.get("command") or "")
        self.gm_commands.append(cmd)
        return web.json_response({"ok": True, "kind": "resource_update", "message": f"艾琳的HP：12 → 15 ({cmd})"})

    async def _rollback(self, request: web.Request) -> web.Response:
        err = self._check_auth(request)
        if err:
            return err
        self.rollback_calls += 1
        return web.json_response({"ok": True, "message": "已回滚到第 1 轮开始前"})

    async def _sse(self, request: web.Request) -> web.StreamResponse:
        err = self._check_auth(request)
        if err:
            return err
        self.sse_connections += 1
        self.sse_last_event_ids.append(request.headers.get("Last-Event-ID", ""))

        resp = web.StreamResponse(headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        })
        await resp.prepare(request)
        queue: asyncio.Queue[tuple[str, str, dict[str, Any]] | None] = asyncio.Queue()
        self._sse_queues.append(queue)
        try:
            init_id = f"r{self.round_number}.p0.a0.s0"
            await resp.write(f"id: {init_id}\ndata: {json.dumps({'type': 'baseline'})}\n\n".encode())
            while True:
                item = await queue.get()
                if item is None:
                    break
                ev_name, ev_id, payload = item
                lines = []
                if ev_name and ev_name != "message":
                    lines.append(f"event: {ev_name}")
                if ev_id:
                    lines.append(f"id: {ev_id}")
                lines.append(f"data: {json.dumps(payload, ensure_ascii=False)}")
                await resp.write(("\n".join(lines) + "\n\n").encode())
                if ev_name == "revoked":
                    break
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            if queue in self._sse_queues:
                self._sse_queues.remove(queue)
        return resp


# ------------------------------------ 1. Bridge Core full gameplay commands E2E


@pytest.mark.asyncio
async def test_bridge_service_new_gameplay_commands_over_real_http(tmp_path: Path) -> None:
    server = FakeDiceFrameServer()
    await server.start()
    client = DiceFrameClient(server.base_url, server.bot_token)
    store = JsonBridgeStore(tmp_path / "sessions.json")
    service = DiceFrameBridgeService(client, store, config=BridgeServiceConfig(command_dedup_window_sec=0))
    try:
        bound = await service.handle(BridgeInput("stream-1", "gm-plat", "/df 绑定 game-1 bind-ok"))
        assert "灰潮渡口" in bound.replies[0]

        # Join unclaimed seat -> hands control to human automatically
        joined = await service.handle(BridgeInput("stream-1", "p-plat", "/df 加入 艾琳"))
        assert "艾琳" in joined.replies[0]
        assert server.control_calls[-1] == ("gm-1", "p-1", "human")

        # Quick free dice roll + invalid dice expression
        rolled = await service.handle(BridgeInput("stream-1", "p-plat", "/df .r 1d20+2 感知"))
        assert "17" in rolled.replies[0] and "感知" in rolled.replies[0]
        bad_roll = await service.handle(BridgeInput("stream-1", "p-plat", "/df roll notadice"))
        assert "notadice" in bad_roll.replies[0]

        # Pending manual roll list & resolve
        server.roll_requests_list.append({
            "id": "mr-manual-1",
            "run_id": server.run_id,
            "source": "gm",
            "purpose": "check",
            "label": "隐匿检定",
            "formula": "1d20",
            "target": 12,
            "comparison": "at_least",
            "visibility": "party",
            "target_uids": ["p-1"],
            "target_names": {"p-1": "艾琳"},
            "status": "pending",
            "results": {},
        })
        listed = await service.handle(BridgeInput("stream-1", "p-plat", "/df 待掷骰"))
        assert "隐匿检定" in listed.replies[0] and "轮到你" in listed.replies[0]

        # Bare `掷骰` resolves pending check when one awaits this player
        resolved = await service.handle(BridgeInput("stream-1", "p-plat", "/df 掷骰"))
        assert "隐匿检定" in resolved.replies[0] and "16" in resolved.replies[0] and "成功" in resolved.replies[0]

        # Bare `掷骰` after no pending check gives guidance + free roll hint
        guidance = await service.handle(BridgeInput("stream-1", "p-plat", "/df 掷骰"))
        assert "不需要手动确认掷骰" in guidance.replies[0] and ".r 1d20" in guidance.replies[0]

        # Table speech IC & OOC
        ic = await service.handle(BridgeInput("stream-1", "p-plat", "/df 说 跟我来"))
        assert "艾琳" in ic.replies[0] and "跟我来" in ic.replies[0]
        ooc = await service.handle(BridgeInput("stream-1", "p-plat", "/df 场外 稍等一下"))
        assert "[场外]" in ooc.replies[0] and "稍等一下" in ooc.replies[0]

        # Attributes view & allocate (and verify `加入 007` is not hijacked by `加`)
        attrs = await service.handle(BridgeInput("stream-1", "p-plat", "/df 加点"))
        assert "力量" in attrs.replies[0] and "3" in attrs.replies[0]
        alloc = await service.handle(BridgeInput("stream-1", "p-plat", "/df 加 力量 2"))
        assert "10 → 12" in alloc.replies[0] and "剩余 1" in alloc.replies[0]
        numeric_join = await service.handle(BridgeInput("stream-1", "other-plat", "/df 加入 007"))
        assert "唯一匹配的角色" in numeric_join.replies[0]

        # GM directive & rollback (denied for player, allowed for GM)
        denied_gm = await service.handle(BridgeInput("stream-1", "p-plat", "/df gm 给艾琳加HP3"))
        assert "GM" in denied_gm.replies[0]
        assert server.gm_commands == []
        ok_gm = await service.handle(BridgeInput("stream-1", "gm-plat", "/df gm 给艾琳加HP3"))
        assert "给艾琳加HP3" in ok_gm.replies[0]
        ok_rb = await service.handle(BridgeInput("stream-1", "gm-plat", "/df 回滚"))
        assert "回滚" in ok_rb.replies[0] and server.rollback_calls == 1
    finally:
        await client.close()
        await server.stop()


# ------------------------------ 2. Real SSE Coordinator cursor + revocation E2E


@pytest.mark.asyncio
async def test_sse_sync_coordinator_push_cursor_resume_and_revocation(tmp_path: Path) -> None:
    server = FakeDiceFrameServer()
    await server.start()
    client = DiceFrameClient(server.base_url, server.bot_token)
    store = JsonBridgeStore(tmp_path / "sessions.json")
    await store.bind_group("g-sse", "game-sse", "gm-plat", "gm-1")

    sync_hits: list[str] = []
    revoked_hits: list[tuple[str, dict[str, Any]]] = []

    async def on_sync(stream_id: str) -> None:
        sync_hits.append(stream_id)

    async def on_revoked(stream_id: str, _gk: str, _gm: str, payload: dict[str, Any]) -> None:
        revoked_hits.append((stream_id, payload))
        await store.unbind_group(stream_id)

    coord = BridgeSyncCoordinator(
        client,
        store,
        sync_stream=on_sync,
        on_revoked=on_revoked,
        config=SseSyncConfig(
            mode="auto",
            poll_interval_sec=60.0,
            sse_safety_poll_interval_sec=60.0,
            reconnect_base_sec=0.05,
            reconcile_interval_sec=0.05,
        ),
    )
    run_task = asyncio.create_task(coord.run())
    try:
        # Initial SSE connection & baseline sync
        await _wait_until(lambda: "g-sse" in coord.connected_streams() and len(sync_hits) >= 1)
        assert store.group_sync_cursor("g-sse") == "r1.p0.a0.s0"

        # Live event triggers immediate sync (well under 60s poll!)
        before = len(sync_hits)
        server.push_sse("message", {"type": "manual_roll_requests_changed"}, event_id="r1.p0.a1.s1")
        await _wait_until(lambda: len(sync_hits) > before)
        assert coord.cursor_for("g-sse") == "r1.p0.a1.s1"

        # Drop stream -> auto-reconnect resumes with Last-Event-ID
        server.close_all_sse()
        await _wait_until(lambda: server.sse_connections >= 2 and "g-sse" in coord.connected_streams())
        assert server.sse_last_event_ids[-1] == "r1.p0.a1.s1"

        # Revocation event cleanly unbinds & stops worker
        server.push_sse("revoked", {"error_code": "BOT_ACTOR_INVALID", "error": "removed"})
        await _wait_until(lambda: len(revoked_hits) == 1 and store.group("g-sse") is None)
        assert revoked_hits[0][1]["error_code"] == "BOT_ACTOR_INVALID"
    finally:
        await coord.stop()
        with contextlib.suppress(asyncio.CancelledError):
            await run_task
        await client.close()
        await server.stop()


# ------------------------- 3. Full QQ Adapter E2E over BOTH OneBot v11 & v12!


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["onebot11", "onebot12"])
async def test_full_qq_adapter_e2e_over_onebot_v11_and_v12_with_live_sse(
    tmp_path: Path, protocol: str,
) -> None:
    df_server = FakeDiceFrameServer()
    await df_server.start()
    ob_server = FakeOneBotServer(protocol=protocol, token="ob-tok")
    await ob_server.start()

    store = JsonBridgeStore(tmp_path / f"sessions-{protocol}.json")
    api = DiceFrameClient(df_server.base_url, df_server.bot_token)
    qq_config = QQBotConfig(
        napcat_host="127.0.0.1",
        napcat_port=ob_server.port,
        napcat_token="ob-tok",
        heartbeat_sec=30.0,
        reconnect_delay_sec=0.1,
        action_timeout_sec=3.0,
        reply_delay_min_sec=0.0,
        reply_delay_max_sec=0.0,
        command_dedup_window_sec=0.1,
        card_cache_max_age_hours=24.0,
        card_cache_max_files=50,
        card_cache_cleanup_interval_sec=0.0,
        web_sync_interval_sec=60.0,
        link_reminder_enabled=False,
        ai_character_creation_enabled=False,
        connection_id="",
        show_dropped_logs=False,
        group_list_mode="whitelist",
        group_list=(),
        private_list_mode="whitelist",
        private_list=(),
        blocked_users=(),
        block_official_bots=False,
        advance_allowed_users=(),
        trpg_api_base=df_server.base_url,
        bot_token=df_server.bot_token,
        data_path=tmp_path / f"sessions-{protocol}.json",
        parent_pid=0,
        generation_file=tmp_path / ".gen",
        host_generation="",
        protocol="auto",
        connection_mode="forward_ws",
        sync_mode="auto",
    )

    adapter_ref: list[QQTRPGAdapter] = []

    async def on_payload(payload: dict[str, Any]) -> None:
        await adapter_ref[0].handle_payload(payload)

    transport = NapCatTransport(qq_config, on_payload)
    adapter = QQTRPGAdapter(api, store, transport, qq_config)
    adapter_ref.append(adapter)
    coord = BridgeSyncCoordinator(
        api,
        store,
        sync_stream=adapter._sync_web_group,
        on_revoked=adapter._handle_sse_revoked,
        config=SseSyncConfig(
            mode="auto",
            poll_interval_sec=60.0,
            sse_safety_poll_interval_sec=60.0,
            reconnect_base_sec=0.05,
            reconcile_interval_sec=0.05,
        ),
    )
    adapter._sync_coordinator = coord

    ws_task = asyncio.create_task(transport.run())
    sync_task = asyncio.create_task(coord.run())

    msg_seq = 0

    def group_msg(user_id: str, text: str) -> dict[str, Any]:
        nonlocal msg_seq
        msg_seq += 1
        bot_id = "800001" if protocol == "onebot12" else "700001"
        if protocol == "onebot12":
            return {
                "id": f"e-{msg_seq}",
                "time": 1700000000 + msg_seq,
                "type": "message",
                "detail_type": "group",
                "self": {"platform": "qq", "user_id": bot_id},
                "message_id": f"m-{msg_seq}",
                "group_id": "90001",
                "user_id": user_id,
                "message": [
                    {"type": "mention", "data": {"user_id": bot_id}},
                    {"type": "text", "data": {"text": " " + text}},
                ],
            }
        return {
            "post_type": "message",
            "message_type": "group",
            "self_id": int(bot_id),
            "message_id": msg_seq,
            "group_id": 90001,
            "user_id": int(user_id),
            "message": [
                {"type": "at", "data": {"qq": bot_id}},
                {"type": "text", "data": {"text": " " + text}},
            ],
        }

    def sent_texts() -> list[str]:
        texts: list[str] = []
        for frame in ob_server.received_actions:
            if frame.get("action") not in {"send_group_msg", "send_message"}:
                continue
            for seg in (frame.get("params") or {}).get("message") or []:
                if isinstance(seg, dict) and seg.get("type") == "text":
                    texts.append(str((seg.get("data") or {}).get("text") or ""))
        return texts

    try:
        await _wait_until(lambda: transport.connected and transport.active_protocol == protocol)

        # 1) GM binds game -> immediately opens live SSE stream
        await ob_server.push_event(group_msg("10001", "绑定 game-1 bind-ok"))
        await _wait_until(lambda: store.group("90001") is not None and "90001" in coord.connected_streams())
        await _wait_until(lambda: "90001:game-1" in adapter._web_sync_last_round)

        # 2) Player joins unclaimed seat -> transitions control to human
        await ob_server.push_event(group_msg("10002", "加入 艾琳"))
        await _wait_until(lambda: any("已认领角色：艾琳" in t for t in sent_texts()))
        assert df_server.control_calls[-1] == ("gm-1", "p-1", "human")

        # 3) Free dice roll
        await ob_server.push_event(group_msg("10002", ".r 1d20+2 感知"))
        await _wait_until(lambda: any("感知" in t and "17" in t for t in sent_texts()))

        # 4) WebUI GM creates a manual roll check -> SSE pushes prompt to QQ group instantly!
        df_server.roll_requests_list.append({
            "id": "mr-sse-1",
            "run_id": df_server.run_id,
            "source": "gm",
            "purpose": "check",
            "label": "侦查检定",
            "formula": "1d20",
            "target": 14,
            "comparison": "at_least",
            "visibility": "party",
            "target_uids": ["p-1"],
            "target_names": {"p-1": "艾琳"},
            "status": "pending",
            "results": {},
        })
        df_server.push_sse("message", {"type": "manual_roll_requests_changed"}, event_id="r1.p0.a0.s10")
        await _wait_until(lambda: any("侦查检定" in t and "投检定" in t for t in sent_texts()))

        # 5) Player resolves the check from QQ
        await ob_server.push_event(group_msg("10002", "投检定"))
        await _wait_until(lambda: any("侦查检定" in t and "16" in t and "成功" in t for t in sent_texts()))

        # 6) WebUI player speaks at table -> SSE pushes speech to QQ group
        df_server.speech_utterances.append({
            "id": "utt-web-1",
            "actor_uid": "gm-1",
            "actor_name": "主持人",
            "text": "雨越下越大了",
            "mode": "in_character",
            "audience": "table",
            "round": 1,
        })
        df_server.push_sse("message", {"type": "table_speech_changed"}, event_id="r1.p0.a0.s11")
        await _wait_until(lambda: any("雨越下越大了" in t for t in sent_texts()))

        # 7) QQ player speaks via `说` -> emitted once, NOT echoed twice by SSE!
        await ob_server.push_event(group_msg("10002", "说 门后有动静"))
        await _wait_until(lambda: any("门后有动静" in t for t in sent_texts()))
        await asyncio.sleep(0.15)
        assert sum(1 for t in sent_texts() if "门后有动静" in t) == 1

        # 8) Canonical economy_proposals payment resolution (#7)
        await ob_server.push_event(group_msg("10002", "确认支付 7"))
        await _wait_until(lambda: df_server.resolved_payments == [("eco-7", True)])

        # 9) GM hosting, GM directive, and rollback
        await ob_server.push_event(group_msg("10001", "托管 艾琳"))
        await _wait_until(lambda: ("gm-1", "p-1", "ai") in df_server.control_calls)
        await ob_server.push_event(group_msg("10001", "取消托管 艾琳"))
        await _wait_until(lambda: df_server.control_calls[-1] == ("gm-1", "p-1", "human"))
        await ob_server.push_event(group_msg("10001", "gm 给艾琳加HP3"))
        await _wait_until(lambda: "给艾琳加HP3" in df_server.gm_commands)
        await ob_server.push_event(group_msg("10001", "回滚"))
        await _wait_until(lambda: df_server.rollback_calls == 1)
    finally:
        await coord.stop()
        await transport.stop()
        for task in (ws_task, sync_task):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await api.close()
        await ob_server.stop()
        await df_server.stop()


# ------------------------------------ 4. Plugin config schema & env regression


def test_qq_plugin_config_schema_and_env_compat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    schema = json.loads((PLUGIN_ROOT / "config.schema.json").read_text(encoding="utf-8"))
    props = schema["properties"]
    for key in ("protocol", "connection_mode", "ws_url", "reverse_ws_path", "sync_mode"):
        assert key in props
        assert props[key]["ui"]["env"].startswith("NAPCAT_")
        assert "en" in props[key]["i18n"]

    monkeypatch.setenv("TRPG_BOT_TOKEN", "bot-secret")
    monkeypatch.setenv("ONEBOT_PROTOCOL", "onebot12")
    monkeypatch.setenv("ONEBOT_CONNECTION_MODE", "reverse_ws")
    monkeypatch.setenv("ONEBOT_REVERSE_WS_PATH", "/snowcat/ws")
    monkeypatch.setenv("TRPG_BOT_SYNC_MODE", "sse")
    monkeypatch.setenv("DICEFRAME_PLUGIN_DATA_DIR", str(tmp_path))

    cfg = QQBotConfig.from_env()
    cfg.validate()
    assert cfg.protocol == "onebot12"
    assert cfg.connection_mode == "reverse_ws"
    assert cfg.reverse_ws_path == "/snowcat/ws"
    assert cfg.sync_mode == "sse"

    ob_cfg = cfg.to_onebot_config()
    assert isinstance(ob_cfg, OneBotTransportConfig)
    assert ob_cfg.normalized_protocol() == "onebot12"
    assert ob_cfg.normalized_connection_mode() == "reverse_ws"
    assert ob_cfg.normalized_reverse_paths() == ("/snowcat/ws",)


# ---------------------------- 5. PR #1450 Review Regressions (R1 & R2)


@pytest.mark.asyncio
async def test_r1_private_manual_roll_never_leaks_to_group_and_works_in_dm(tmp_path: Path) -> None:
    """R1: visibility=private manual roll checks never leak or execute in group chat; DM works."""
    server = FakeDiceFrameServer(language="en")
    await server.start()
    client = DiceFrameClient(server.base_url, server.bot_token)
    store = JsonBridgeStore(tmp_path / "r1_service.json")
    service = DiceFrameBridgeService(client, store, config=BridgeServiceConfig(command_dedup_window_sec=0))

    class RecordingSender:
        def __init__(self) -> None:
            self.group_texts: list[tuple[str, str]] = []
            self.private_texts: list[tuple[str, str]] = []

        async def send_group_text(self, group_id: str, text: str) -> dict[str, Any]:
            self.group_texts.append((group_id, text))
            return {}

        async def send_private_text(self, user_id: str, text: str) -> dict[str, Any]:
            self.private_texts.append((user_id, text))
            return {}

        async def send_group_image(self, group_id: str, image_path: str, caption: str = "") -> dict[str, Any]:
            return {}

        async def send_private_image(self, user_id: str, image_path: str, caption: str = "") -> dict[str, Any]:
            return {}

    qq_store = JsonBridgeStore(tmp_path / "r1_qq.json")
    sender = RecordingSender()
    adapter = QQTRPGAdapter(client, qq_store, sender)
    adapter.self_id = "99999"

    def make_private_check(req_id: str = "mr-priv-1") -> dict[str, Any]:
        return {
            "id": req_id,
            "run_id": server.run_id,
            "source": "gm",
            "purpose": "check",
            "label": "Hidden",
            "formula": "1d20",
            "target": 12,
            "comparison": "at_least",
            "visibility": "private",
            "created_by": "gm-1",
            "target_uids": ["p-1"],
            "target_names": {"p-1": "艾琳"},
            "status": "pending",
            "results": {},
        }

    try:
        # ---- Part A: DiceFrameBridgeService (generic chat core)
        await service.handle(BridgeInput("stream-r1", "gm-plat", "/df bind game-1 bind-ok"))
        await service.handle(BridgeInput("stream-r1", "p-plat", "/df join 艾琳"))
        server.roll_requests_list.append(make_private_check("mr-priv-svc"))

        # Group list (as player AND as GM) must NOT expose private check
        grp_list_player = await service.handle(BridgeInput("stream-r1", "p-plat", "/df checks", is_private=False))
        assert "Hidden" not in grp_list_player.replies[0]
        grp_list_gm = await service.handle(BridgeInput("stream-r1", "gm-plat", "/df checks", is_private=False))
        assert "Hidden" not in grp_list_gm.replies[0]

        # Group rollcheck / rollcheck 1 / bare roll must NOT execute or expose private check
        for cmd in ("/df rollcheck", "/df rollcheck 1", "/df roll"):
            res = await service.handle(BridgeInput("stream-r1", "p-plat", cmd, is_private=False))
            assert "Hidden" not in res.replies[0]
        assert server.resolved_roll_ids == []

        # Private DM list & resolve DOES work for authorized target player
        dm_list = await service.handle(BridgeInput("stream-r1", "p-plat", "/df checks", is_private=True))
        assert "Hidden" in dm_list.replies[0]
        dm_roll = await service.handle(BridgeInput("stream-r1", "p-plat", "/df rollcheck 1", is_private=True))
        assert "Hidden" in dm_roll.replies[0] and "16" in dm_roll.replies[0]
        assert server.resolved_roll_ids == ["mr-priv-svc"]

        # ---- Part B: QQTRPGAdapter (QQ plugin)
        server.roll_requests_list.clear()
        server.resolved_roll_ids.clear()
        await qq_store.bind_group("88001", "game-1", "10001", "gm-1", server.players, language="en")
        await qq_store.bind_player("88001", "10002", "p-1")
        server.roll_requests_list.append(make_private_check("mr-priv-qq"))

        # Group commands (GM checks, player checks, rollcheck, rollcheck 1, bare roll) must NEVER leak Hidden
        await adapter._handle_command("88001", "10001", "checks")
        await adapter._handle_command("88001", "10002", "checks")
        await adapter._handle_command("88001", "10002", "rollcheck")
        await adapter._handle_command("88001", "10002", "rollcheck 1")
        await adapter._handle_command("88001", "10002", "roll")
        assert all("Hidden" not in text for _, text in sender.group_texts)
        assert server.resolved_roll_ids == []

        # Private DM commands in QQ MUST list and resolve Hidden exclusively in private DM
        await adapter._handle_private("10002", "checks")
        assert any("Hidden" in text for _, text in sender.private_texts)
        await adapter._handle_private("10002", "rollcheck 1")
        assert any("Hidden" in text and "16" in text for _, text in sender.private_texts)
        assert server.resolved_roll_ids == ["mr-priv-qq"]
        assert all("Hidden" not in text for _, text in sender.group_texts)
    finally:
        await client.close()
        await server.stop()


@pytest.mark.asyncio
async def test_r2_roll_selection_unified_numbering_and_snapshot_drift_guard(tmp_path: Path) -> None:
    """R2: list & resolve share exact numbering + snapshot request_id binding prevents mis-rolls."""
    server = FakeDiceFrameServer(language="zh-CN")
    server.players.append({
        "user_id": "p-2",
        "character_name": "巴顿",
        "control": {"mode": "human"},
        "character_sheet": {"hp": 14, "max_hp": 14, "gold": 10, "attributes": {}, "level_up_points": 0},
    })
    await server.start()
    client = DiceFrameClient(server.base_url, server.bot_token)
    store = JsonBridgeStore(tmp_path / "r2_service.json")
    service = DiceFrameBridgeService(client, store, config=BridgeServiceConfig(command_dedup_window_sec=0))

    class RecordingSender:
        def __init__(self) -> None:
            self.group_texts: list[str] = []

        async def send_group_text(self, group_id: str, text: str) -> dict[str, Any]:
            self.group_texts.append(text)
            return {}

        async def send_private_text(self, user_id: str, text: str) -> dict[str, Any]:
            return {}

        async def send_group_image(self, group_id: str, image_path: str, caption: str = "") -> dict[str, Any]:
            return {}

        async def send_private_image(self, user_id: str, image_path: str, caption: str = "") -> dict[str, Any]:
            return {}

    qq_store = JsonBridgeStore(tmp_path / "r2_qq.json")
    sender = RecordingSender()
    adapter = QQTRPGAdapter(client, qq_store, sender)

    def reset_three_checks() -> None:
        server.resolved_roll_ids.clear()
        server.roll_requests_list[:] = [
            {
                "id": "B1",
                "run_id": server.run_id,
                "source": "gm",
                "purpose": "check",
                "label": "B1",
                "formula": "1d20",
                "visibility": "party",
                "target_uids": ["p-2"],
                "target_names": {"p-2": "巴顿"},
                "status": "pending",
                "results": {},
            },
            {
                "id": "A1",
                "run_id": server.run_id,
                "source": "gm",
                "purpose": "check",
                "label": "A1",
                "formula": "1d20",
                "visibility": "party",
                "target_uids": ["p-1"],
                "target_names": {"p-1": "艾琳"},
                "status": "pending",
                "results": {},
            },
            {
                "id": "A2",
                "run_id": server.run_id,
                "source": "gm",
                "purpose": "check",
                "label": "A2",
                "formula": "1d20",
                "visibility": "party",
                "target_uids": ["p-1"],
                "target_names": {"p-1": "艾琳"},
                "status": "pending",
                "results": {},
            },
        ]

    try:
        # ---- Part A: DiceFrameBridgeService
        await service.handle(BridgeInput("stream-r2", "gm-plat", "/df 绑定 game-1 bind-ok"))
        await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 加入 艾琳"))
        await service.handle(BridgeInput("stream-r2", "p2-plat", "/df 加入 巴顿"))

        # 1) Exact reviewer repro: [B1 (B), A1 (A), A2 (A)] -> A runs `投检定 2` -> MUST resolve A1
        reset_three_checks()
        listed = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 待掷骰"))
        assert "#1 · B1" in listed.replies[0]
        assert "#2 · A1" in listed.replies[0]
        assert "#3 · A2" in listed.replies[0]

        # Picking #1 (belongs to B) must be refused
        wrong_owner = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定 1"))
        assert "并非指定给你" in wrong_owner.replies[0]
        assert server.resolved_roll_ids == []

        # Bare `投检定` when A has two pending checks must NOT guess; lists numbered choices
        ambiguous = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定"))
        assert "#2 · A1" in ambiguous.replies[0] and "#3 · A2" in ambiguous.replies[0]
        assert server.resolved_roll_ids == []

        # Picking #2 resolves A1 (NOT A2!)
        r_a1 = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定 2"))
        assert "A1" in r_a1.replies[0]
        assert server.resolved_roll_ids == ["A1"]

        # Repeating #2 is refused as already completed (must NOT roll A2!)
        repeat_a1 = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定 2"))
        assert "已完成" in repeat_a1.replies[0]
        assert server.resolved_roll_ids == ["A1"]

        # Picking #3 from the same displayed list still resolves A2!
        r_a2 = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定 3"))
        assert "A2" in r_a2.replies[0]
        assert server.resolved_roll_ids == ["A1", "A2"]

        # 2) Drift guard: B1 completes AFTER A listed -> live list shifts to [A1, A2],
        #    yet A typing `投检定 2` STILL resolves A1 via snapshot binding!
        reset_three_checks()
        await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 待掷骰"))
        server.roll_requests_list[0]["status"] = "resolved"
        drift_res = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定 2"))
        assert "A1" in drift_res.replies[0]
        assert server.resolved_roll_ids == ["A1"]

        # 3) Cancelled/removed guard: A1 disappears AFTER A listed -> live list is [B1, A2],
        #    A typing `投检定 2` MUST be refused (prompting refresh) and NOT mis-roll A2!
        reset_three_checks()
        await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 待掷骰"))
        server.roll_requests_list[:] = [r for r in server.roll_requests_list if r["id"] != "A1"]
        stale_1 = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定 2"))
        assert "checks" in stale_1.replies[0]
        assert server.resolved_roll_ids == []
        # Retrying without refresh stays refused
        stale_2 = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定 2"))
        assert "checks" in stale_2.replies[0]
        assert server.resolved_roll_ids == []
        # Refreshing list re-binds #2 -> A2, and now #2 succeeds
        refreshed = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 待掷骰"))
        assert "#2 · A2" in refreshed.replies[0]
        ok_after_refresh = await service.handle(BridgeInput("stream-r2", "p1-plat", "/df 投检定 2"))
        assert "A2" in ok_after_refresh.replies[0]
        assert server.resolved_roll_ids == ["A2"]

        # ---- Part B: QQTRPGAdapter (same matrix via group commands + direct no-snapshot pick)
        await qq_store.bind_group("88002", "game-1", "10001", "gm-1", server.players, language="zh-CN")
        await qq_store.bind_player("88002", "10002", "p-1")
        reset_three_checks()

        # Direct `投检定 2` without prior list still uses unified numbering -> resolves A1
        await adapter._handle_command("88002", "10002", "投检定 2")
        assert server.resolved_roll_ids == ["A1"]
        assert "A1" in sender.group_texts[-1]

        # List + drift in QQ
        reset_three_checks()
        await adapter._handle_command("88002", "10002", "待掷骰")
        server.roll_requests_list[:] = [r for r in server.roll_requests_list if r["id"] != "A1"]
        await adapter._handle_command("88002", "10002", "投检定 2")
        assert server.resolved_roll_ids == []
        assert "待掷骰" in sender.group_texts[-1]
    finally:
        await client.close()
        await server.stop()


@pytest.mark.asyncio
async def test_r3_r4_qq_adapter_reply_delay_rebind_guard_and_missed_round_notice(tmp_path: Path) -> None:
    """R3+R4 on QQTRPGAdapter: rebind during _reply_delay aborts send; missed rounds emit QQ notice."""
    store = JsonBridgeStore(tmp_path / "qq_r34.json")
    await store.bind_group("88003", "game-old", "10001", "gm-old", language="zh-CN")

    class RecordingSender:
        def __init__(self) -> None:
            self.group_texts: list[tuple[str, str]] = []
            self.group_images: list[tuple[str, str]] = []

        async def send_group_text(self, group_id: str, text: str) -> dict[str, Any]:
            self.group_texts.append((group_id, text))
            return {}

        async def send_private_text(self, user_id: str, text: str) -> dict[str, Any]:
            return {}

        async def send_group_image(self, group_id: str, image_path: str, caption: str = "") -> dict[str, Any]:
            self.group_images.append((group_id, image_path))
            return {}

        async def send_private_image(self, user_id: str, image_path: str, caption: str = "") -> dict[str, Any]:
            return {}

    state: dict[str, Any] = {"round": 1, "recent": [{"round": 1, "gm_response": "old r1"}]}

    class FakeApi:
        async def game_detail(self, _gk: str, _actor: str) -> dict[str, Any]:
            return {
                "run_id": "run-qq",
                "round_number": state["round"],
                "recap": {"pending_actions": [], "recent_rounds": list(state["recent"])},
                "pending_luck_decisions": [],
                "economy_proposals": [],
                "scene_image": {},
            }

    sender = RecordingSender()
    adapter = QQTRPGAdapter(FakeApi(), store, sender)
    adapter._render_card_png = lambda *a, **kw: tmp_path / "card.png"  # type: ignore[method-assign]

    # Baseline at round 1
    await adapter._sync_web_group("88003")
    assert adapter._web_sync_last_round["88003:game-old"] == 1

    # R3: rebind happens INSIDE _reply_delay() right before sender.send_group_image!
    async def rebind_during_delay() -> None:
        await store.bind_group("88003", "game-new", "10001", "gm-new", language="zh-CN")

    adapter._reply_delay = rebind_during_delay  # type: ignore[method-assign]
    state["round"] = 2
    state["recent"] = [{"round": 2, "gm_response": "stale game-old round 2"}]
    await adapter._sync_web_group("88003")
    assert sender.group_texts == []
    assert sender.group_images == []
    assert adapter._web_sync_last_round["88003:game-old"] == 1

    # R4: QQ missed-rounds notice + catch-up delivery on game-new
    async def noop_delay() -> None:
        return None

    adapter._reply_delay = noop_delay  # type: ignore[method-assign]
    state["round"] = 1
    state["recent"] = [{"round": 1, "gm_response": "new r1"}]
    await adapter._sync_web_group("88003")
    assert adapter._web_sync_last_round["88003:game-new"] == 1

    state["round"] = 5
    state["recent"] = [
        {"round": 4, "gm_response": "new r4"},
        {"round": 5, "gm_response": "new r5"},
    ]
    await adapter._sync_web_group("88003")
    assert any("2～3" in text and "@我 前情" in text for _, text in sender.group_texts)
    assert len(sender.group_images) == 2
    assert adapter._web_sync_last_round["88003:game-new"] == 5
