"""End-to-end tests for cross-device game handoff sync (LAN peer & encrypted WebDAV)."""

from __future__ import annotations

import asyncio
import base64
import io
import json
from pathlib import Path
from typing import Any
import zipfile

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from src.memory.delta import MemoryStore
from src.webui.routes.handoff import HANDOFF_SERVICE_KEY, register_handoff
from src.webui.services.handoff_sync import (
    HandoffDependencies,
    HandoffError,
    HandoffSyncService,
    decrypt_handoff_payload,
    encrypt_handoff_payload,
)


class _FakeInstance:
    def __init__(
        self,
        game_key: str,
        world_name: str,
        round_number: int = 1,
        gm_uid: str = "gm_1",
        run_id: str = "run_1",
        notes: str = "",
    ) -> None:
        self.game_key = game_key
        self.world_name = world_name
        self.rule_name = "Freeform"
        self.round_number = round_number
        self.gm_uid = gm_uid
        self.run_id = run_id
        self.notes = notes


class _FakeHost:
    """In-memory DiceFrame host with real SQLite MemoryStore and portable save zip semantics."""

    def __init__(self, tmp_path: Path, server_id: str, owner_uid: str) -> None:
        self.data_dir = tmp_path / server_id
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.server_id = server_id
        self.owner_uid = owner_uid
        self.games: dict[str, _FakeInstance] = {}
        self.chatlogs: dict[str, str] = {}
        self.memory = MemoryStore(self.data_dir / "memory.db")
        self.memory.open()
        self._seq = 0
        self.pairing_codes: dict[str, str] = {}
        self.valid_tokens: set[str] = {"master-secret"}

        self.service = HandoffSyncService(
            HandoffDependencies(
                data_dir=self.data_dir,
                server_instance_id=lambda: self.server_id,
                list_games=self.list_games,
                get_game_instance=self.get_game_instance,
                save_game_instance=self.save_game_instance,
                export_game_package=self.export_game_package,
                import_game_package=self.import_game_package,
                delete_game=self.delete_game,
                export_game_memories=self.export_game_memories,
                replace_game_memories=self.replace_game_memories,
            )
        )

    def close(self) -> None:
        self.memory.close()

    def create_game(self, world_name: str, round_number: int = 1, notes: str = "") -> str:
        self._seq += 1
        key = f"web|g_{self.server_id}_{self._seq}|web_bot"
        self.games[key] = _FakeInstance(
            game_key=key,
            world_name=world_name,
            round_number=round_number,
            gm_uid=self.owner_uid,
            run_id=f"run_{self.server_id}_{self._seq}",
            notes=notes,
        )
        self.chatlogs[key] = f'{{"round": {round_number}, "text": "{notes}"}}\n'
        return key

    def list_games(self) -> dict[str, Any]:
        return {
            "games": [
                {
                    "game_key": inst.game_key,
                    "world_name": inst.world_name,
                    "rule_name": inst.rule_name,
                    "round_number": inst.round_number,
                }
                for inst in self.games.values()
            ]
        }

    def get_game_instance(self, game_key: str) -> _FakeInstance | None:
        return self.games.get(game_key)

    async def save_game_instance(self, instance: _FakeInstance) -> None:
        self.games[instance.game_key] = instance

    def export_game_package(self, game_key: str) -> dict[str, Any]:
        inst = self.games.get(game_key)
        if inst is None:
            return {"ok": False, "error": "not found", "status": 404}
        state = {
            "game_key": inst.game_key,
            "run_id": inst.run_id,
            "gm_uid": inst.gm_uid,
            "memory_namespace": inst.game_key,
            "world_name": inst.world_name,
            "rule_name": inst.rule_name,
            "round_number": inst.round_number,
            "notes": inst.notes,
        }
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("state.json", json.dumps(state, ensure_ascii=False))
            zf.writestr("chatlog.jsonl", self.chatlogs.get(game_key, "").encode("utf-8"))
        return {"ok": True, "payload": buf.getvalue()}

    async def import_game_package(self, payload: bytes) -> dict[str, Any]:
        with zipfile.ZipFile(io.BytesIO(payload), "r") as zf:
            state = json.loads(zf.read("state.json").decode("utf-8"))
            chatlog = zf.read("chatlog.jsonl").decode("utf-8") if "chatlog.jsonl" in zf.namelist() else ""
        self._seq += 1
        # Simulate real import_save_zip rebinding game_key & run_id to new host-local values
        new_key = f"web|import_{self.server_id}_{self._seq}|web_bot"
        self.games[new_key] = _FakeInstance(
            game_key=new_key,
            world_name=state["world_name"],
            round_number=int(state["round_number"]),
            gm_uid=str(state.get("gm_uid") or ""),
            run_id=f"run_import_{self._seq}",
            notes=str(state.get("notes") or ""),
        )
        self.chatlogs[new_key] = chatlog
        return {"ok": True, "game_key": new_key}

    def delete_game(self, game_key: str) -> dict[str, Any]:
        self.games.pop(game_key, None)
        self.chatlogs.pop(game_key, None)
        return {"ok": True}

    def export_game_memories(self, game_key: str) -> list[dict[str, Any]]:
        return self.memory.export_game_entries(game_key)

    async def replace_game_memories(self, game_key: str, entries: list[dict[str, Any]]) -> int:
        return await self.memory.replace_game_entries(game_key, entries)

    def make_http_app(self) -> web.Application:
        @web.middleware
        async def auth_mw(request: web.Request, handler):
            auth = request.headers.get("Authorization", "")
            bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if bearer in self.valid_tokens:
                request["owner_authenticated"] = True
                request["user_id"] = self.owner_uid
            else:
                request["owner_authenticated"] = False
                request["user_id"] = ""
            return await handler(request)

        app = web.Application(middlewares=[auth_mw])
        app[HANDOFF_SERVICE_KEY] = self.service

        async def api_config(request: web.Request) -> web.Response:
            return web.json_response({"ok": True, "server_instance_id": self.server_id})

        async def api_pairing_claim(request: web.Request) -> web.Response:
            body = await request.json()
            code = str(body.get("code") or "")
            token = self.pairing_codes.pop(code, None)
            if not token:
                return web.json_response({"ok": False, "error_code": "INVALID_CODE"}, status=400)
            self.valid_tokens.add(token)
            return web.json_response({"ok": True, "token": token})

        app.router.add_get("/api/config", api_config)
        app.router.add_post("/api/pairing/claim", api_pairing_claim)
        register_handoff(app, data_dir=self.data_dir)
        return app


def _make_webdav_app(expected_user: str = "alice", expected_pass: str = "webdav-secret") -> web.Application:
    storage: dict[str, bytes] = {}
    dirs: set[str] = {""}

    def _authorized(request: web.Request) -> bool:
        hdr = request.headers.get("Authorization", "")
        if not hdr.startswith("Basic "):
            return False
        decoded = base64.b64decode(hdr[6:]).decode("utf-8")
        return decoded == f"{expected_user}:{expected_pass}"

    async def handle_any(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.Response(status=401)
        rel = request.match_info.get("path", "").strip("/")
        if request.method == "MKCOL":
            dirs.add(rel)
            return web.Response(status=201)
        if request.method == "PUT":
            storage[rel] = await request.read()
            return web.Response(status=201)
        if request.method == "GET":
            if rel not in storage:
                return web.Response(status=404)
            return web.Response(body=storage[rel], content_type="application/octet-stream")
        if request.method == "DELETE":
            storage.pop(rel, None)
            return web.Response(status=204)
        return web.Response(status=405)

    app = web.Application()
    app.router.add_route("*", "/dav/{path:.*}", handle_any)
    app["storage"] = storage
    return app


def test_encrypt_decrypt_roundtrip_and_wrong_passphrase() -> None:
    raw = b"PK\x03\x04fake-handoff-payload"
    enc = encrypt_handoff_payload(raw, "top-secret-pass")
    assert enc.startswith(b"DFHE1")
    assert decrypt_handoff_payload(enc, "top-secret-pass") == raw

    with pytest.raises(HandoffError) as exc_info:
        decrypt_handoff_payload(enc, "wrong-pass")
    assert exc_info.value.code == "HANDOFF_DECRYPT_FAILED"


@pytest.mark.asyncio
async def test_two_device_http_handoff_lifecycle_and_conflict_guard(tmp_path: Path) -> None:
    pc = _FakeHost(tmp_path, "srv-pc", owner_uid="pc_owner")
    phone = _FakeHost(tmp_path, "srv-phone", owner_uid="phone_owner")
    try:
        # 1. PC creates a campaign with long-term memories
        pc_key = pc.create_game("Arkham Nights", round_number=10, notes="investigated library")
        await pc.memory.apply_delta(
            pc_key,
            {"add": [{"entity": "Professor Armitage", "relation": "ally", "value": "trusted scholar", "visibility": "public"}]},
            round_number=10,
        )
        pc.pairing_codes["PAIR-1234"] = "paired-device-token-xyz"

        async with TestServer(pc.make_http_app()) as pc_server:
            pc_url = str(pc_server.make_url("/")).rstrip("/")

            # 2. Phone pairs with PC via /api/pairing/claim
            paired = await phone.service.pair_with_peer(url=pc_url, code="PAIR-1234", label="Home PC")
            assert paired["ok"] is True
            assert paired["peer"]["supports_handoff"] is True
            peer_id = paired["peer"]["id"]

            # 3. Phone compares catalog -> sees PC-only game
            cmp1 = await phone.service.compare_with_peer(peer_id)
            assert cmp1["mode"] == "handoff"
            assert len(cmp1["items"]) == 1
            assert cmp1["items"][0]["status"] == "remote_only"
            sync_id = cmp1["items"][0]["sync_id"]

            # 4. Phone pulls game from PC -> gets state, memories, and local owner GM uid
            pulled = await phone.service.pull_from_peer(peer_id, sync_id, owner_uid=phone.owner_uid)
            assert pulled["action"] == "created"
            assert pulled["memory_count"] == 1
            phone_key = pulled["game_key"]
            assert phone.games[phone_key].gm_uid == "phone_owner"
            phone_mems = phone.export_game_memories(phone_key)
            assert len(phone_mems) == 1 and phone_mems[0]["entity"] == "Professor Armitage"

            # Immediately comparing again must be up_to_date despite different local game_key/run_id!
            cmp2 = await phone.service.compare_with_peer(peer_id)
            assert cmp2["items"][0]["status"] == "up_to_date"

            # 5. Phone advances offline (round 10 -> 14 + new memory) and pushes back to PC
            phone.games[phone_key].round_number = 14
            phone.games[phone_key].notes = "escaped the cellar"
            await phone.memory.apply_delta(
                phone_key,
                {"add": [{"entity": "Silver Key", "relation": "held_by", "value": "investigator", "visibility": "gm"}]},
                round_number=14,
            )

            cmp3 = await phone.service.compare_with_peer(peer_id)
            assert cmp3["items"][0]["status"] == "local_newer"

            pushed = await phone.service.push_to_peer(peer_id, sync_id)
            assert pushed["ok"] is True
            assert pushed["remote"]["action"] == "overwritten"
            assert pushed["remote"]["backup_file"].endswith(".zip")
            assert (pc.data_dir / "handoff_backups" / pushed["remote"]["backup_file"]).is_file()

            # PC now has exactly 1 game (no duplicate!) at round 14 with 2 memories and PC owner gm_uid
            assert len(pc.games) == 1
            new_pc_key = pushed["remote"]["game_key"]
            assert pc.games[new_pc_key].round_number == 14
            assert pc.games[new_pc_key].gm_uid == "pc_owner"
            assert len(pc.export_game_memories(new_pc_key)) == 2

            # 6. Simulate divergence on BOTH sides -> fast_forward must fail closed with 409 HANDOFF_CONFLICT
            pc.games[new_pc_key].round_number = 15
            pc.games[new_pc_key].notes = "pc branch"
            phone.games[phone_key].round_number = 16
            phone.games[phone_key].notes = "phone branch"

            cmp4 = await phone.service.compare_with_peer(peer_id)
            assert cmp4["items"][0]["status"] == "conflict"

            with pytest.raises(HandoffError) as conflict_err:
                await phone.service.push_to_peer(peer_id, sync_id, strategy="fast_forward")
            assert conflict_err.value.code == "HANDOFF_CONFLICT"
            assert conflict_err.value.status == 409

            # Explicit copy strategy preserves both branches without clobbering PC
            copied = await phone.service.push_to_peer(peer_id, sync_id, strategy="copy")
            assert copied["remote"]["action"] == "copied"
            assert len(pc.games) == 2
    finally:
        pc.close()
        phone.close()


@pytest.mark.asyncio
async def test_webdav_encrypted_snapshot_relay(tmp_path: Path) -> None:
    pc = _FakeHost(tmp_path, "srv-pc-dav", owner_uid="pc_owner")
    phone = _FakeHost(tmp_path, "srv-phone-dav", owner_uid="phone_owner")
    dav_app = _make_webdav_app()
    try:
        pc_key = pc.create_game("Sword Coast", round_number=5, notes="arrived at Phandalin")
        await pc.memory.apply_delta(
            pc_key,
            {"add": [{"entity": "Gundren", "relation": "status", "value": "missing"}]},
            round_number=5,
        )

        async with TestServer(dav_app) as dav_server:
            dav_url = str(dav_server.make_url("/dav")).rstrip("/")
            pc.service.save_webdav_config(
                {
                    "enabled": True,
                    "url": dav_url,
                    "username": "alice",
                    "password": "webdav-secret",
                    "remote_dir": "df-sync",
                    "encrypted": True,
                    "passphrase": "my-e2e-password",
                }
            )
            push_res = await pc.service.push_to_webdav(pc_key)
            assert push_res["ok"] is True
            assert push_res["encrypted"] is True
            sync_id = push_res["sync_id"]

            # Verify stored blob on WebDAV is encrypted (not a raw zip)
            stored_blob = dav_app["storage"][f"df-sync/saves/{sync_id}.dfhandoff.enc"]
            assert stored_blob.startswith(b"DFHE1")

            # Phone with wrong passphrase must fail closed
            phone.service.save_webdav_config(
                {
                    "enabled": True,
                    "url": dav_url,
                    "username": "alice",
                    "password": "webdav-secret",
                    "remote_dir": "df-sync",
                    "encrypted": True,
                    "passphrase": "wrong-password",
                }
            )
            with pytest.raises(HandoffError) as bad_pw:
                await phone.service.pull_from_webdav(sync_id, owner_uid=phone.owner_uid)
            assert bad_pw.value.code == "HANDOFF_DECRYPT_FAILED"

            # Phone with correct passphrase pulls cleanly (even while PC is offline!)
            phone.service.save_webdav_config(
                {
                    "enabled": True,
                    "url": dav_url,
                    "username": "alice",
                    "password": "webdav-secret",
                    "remote_dir": "df-sync",
                    "encrypted": True,
                    "passphrase": "my-e2e-password",
                }
            )
            cmp = await phone.service.compare_with_webdav()
            assert len(cmp["items"]) == 1 and cmp["items"][0]["status"] == "remote_only"

            pulled = await phone.service.pull_from_webdav(sync_id, owner_uid=phone.owner_uid)
            assert pulled["action"] == "created"
            assert pulled["memory_count"] == 1
            phone_key = pulled["game_key"]
            assert phone.games[phone_key].round_number == 5
            assert phone.games[phone_key].gm_uid == "phone_owner"

            # Phone plays further & pushes encrypted snapshot back to WebDAV
            phone.games[phone_key].round_number = 8
            await phone.service.push_to_webdav(sync_id)

            # PC comes back online and pulls round 8
            pc_cmp = await pc.service.compare_with_webdav()
            assert pc_cmp["items"][0]["status"] == "remote_newer"
            pc_pulled = await pc.service.pull_from_webdav(sync_id, owner_uid=pc.owner_uid)
            assert pc_pulled["action"] == "overwritten"
            assert pc.games[pc_pulled["game_key"]].round_number == 8

            # Both sides diverge offline -> WebDAV compare & push must detect conflict
            pc.games[pc_pulled["game_key"]].round_number = 9
            pc.games[pc_pulled["game_key"]].notes = "pc diverged"
            phone.games[phone_key].round_number = 10
            phone.games[phone_key].notes = "phone diverged"
            await phone.service.push_to_webdav(sync_id)

            pc_cmp_conflict = await pc.service.compare_with_webdav()
            assert pc_cmp_conflict["items"][0]["status"] == "conflict"
            with pytest.raises(HandoffError) as dav_conflict:
                await pc.service.push_to_webdav(sync_id, strategy="fast_forward")
            assert dav_conflict.value.code == "HANDOFF_CONFLICT"
            assert dav_conflict.value.status == 409
    finally:
        pc.close()
        phone.close()


@pytest.mark.asyncio
async def test_legacy_peer_fallback_compat(tmp_path: Path) -> None:
    """Verify phone can still list and pull saves from an older PC without /api/sync/handoff/*."""
    legacy_pc = _FakeHost(tmp_path, "srv-legacy-pc", owner_uid="legacy_owner")
    phone = _FakeHost(tmp_path, "srv-phone-legacy", owner_uid="phone_owner")
    try:
        pc_key = legacy_pc.create_game("Legacy Dungeon", round_number=3, notes="torch lit")

        app = web.Application()

        async def api_config(request: web.Request) -> web.Response:
            return web.json_response({"ok": True, "server_instance_id": legacy_pc.server_id})

        async def api_games(request: web.Request) -> web.Response:
            return web.json_response(legacy_pc.list_games())

        async def api_export(request: web.Request) -> web.Response:
            gk = request.match_info["game_key"]
            res = legacy_pc.export_game_package(gk)
            return web.Response(body=res["payload"], content_type="application/zip")

        app.router.add_get("/api/config", api_config)
        app.router.add_get("/api/games", api_games)
        app.router.add_get("/api/games/{game_key}/export", api_export)

        async with TestServer(app) as legacy_server:
            url = str(legacy_server.make_url("/")).rstrip("/")
            paired = await phone.service.pair_with_peer(url=url, access_password="master-secret", label="Old PC")
            assert paired["ok"] is True
            assert paired["peer"]["supports_handoff"] is False
            peer_id = paired["peer"]["id"]

            cmp = await phone.service.compare_with_peer(peer_id)
            assert cmp["mode"] == "legacy_compat"
            assert len(cmp["items"]) == 1
            assert cmp["items"][0]["status"] == "remote_only"

            pulled = await phone.service.pull_from_peer(peer_id, pc_key, owner_uid=phone.owner_uid)
            assert pulled["ok"] is True
            assert pulled["action"] == "created_legacy"
            assert phone.games[pulled["game_key"]].world_name == "Legacy Dungeon"
    finally:
        legacy_pc.close()
        phone.close()


@pytest.mark.asyncio
async def test_delete_missing_peer_returns_snake_case_error_code(tmp_path: Path) -> None:
    from aiohttp.test_utils import TestClient

    host = _FakeHost(tmp_path, "srv-peer-404", owner_uid="owner_1")
    try:
        async with TestClient(TestServer(host.make_http_app())) as client:
            resp = await client.delete(
                "/api/sync/handoff/peers/missing-peer-id",
                headers={"Authorization": "Bearer master-secret", "X-TRPG-Confirm": "true"},
            )
            assert resp.status == 404
            body = await resp.json()
            assert body["ok"] is False
            assert body["error_code"] == "handoff_peer_not_found"
    finally:
        host.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["game", "backup"])
async def test_qr_handoff_owner_one_use_and_preview_before_import(tmp_path, monkeypatch, kind):
    from aiohttp.test_utils import TestClient
    from src.webui import handoff_qr
    from src.webui.services.full_backup import FullBackupService

    monkeypatch.setattr(handoff_qr, "lan_addresses", lambda: ["127.0.0.1"])
    monkeypatch.setattr(handoff_qr, "is_lan", lambda host: host == "127.0.0.1")
    pc = _FakeHost(tmp_path, "pc", "pc_owner")
    phone = _FakeHost(tmp_path, "phone", "phone_owner")
    headers = {"Authorization": "Bearer master-secret", "X-TRPG-Confirm": "true"}
    prefix = "/api/sync/handoff/qr/"
    try:
        key = pc.create_game("Lighthouse", 12)
        options = {"kind": kind, "sync_id": key} if kind == "game" else {
            "kind": kind, "include_secrets": True, "passphrase": "fixture-password",
        }
        async with TestClient(TestServer(pc.make_http_app())) as sender, TestClient(
            TestServer(phone.make_http_app())
        ) as receiver:
            for endpoint in ("share", "receive", "cancel", "status"):
                for partial in ({"X-TRPG-Confirm": "true"}, {"Authorization": headers["Authorization"]}):
                    assert (await sender.post(prefix + endpoint, json=options, headers=partial)).status == 403
            if kind == "backup":
                denied = await sender.post(prefix + "share", json={**options, "passphrase": ""}, headers=headers)
                assert denied.status == 400
            share = await sender.post(prefix + "share", json=options, headers=headers)
            assert share.status == 200
            offer = await share.json()
            assert "fixture-password" not in offer["code"] and "master-secret" not in offer["code"]
            assert share.headers["Cache-Control"] == "no-store"
            request = {"kind": kind, "code": offer["code"]}
            mismatch = {**request, "kind": "backup" if kind == "game" else "game"}
            assert (await receiver.post(prefix + "receive", json=mismatch, headers=headers)).status == 400
            received = await receiver.post(prefix + "receive", json=request, headers=headers)
            assert received.status == 200
            assert received.headers["Cache-Control"] == "no-store"
            payload = await received.read()
            assert not phone.games
            if kind == "game":
                assert "Lighthouse" in received.headers["X-Handoff-Preview"]
                imported = await phone.service.import_handoff_package(payload, owner_uid=phone.owner_uid)
                assert phone.games[imported["game_key"]].round_number == 12
                phone.games[imported["game_key"]].round_number = 17
                pc.games[key].round_number = 14
                updated, _ = pc.service.export_handoff_package(key)
                with pytest.raises(HandoffError, match="diverged"):
                    await phone.service.import_handoff_package(updated)
                await phone.service.import_handoff_package(updated, strategy="copy")
                assert sorted(g.round_number for g in phone.games.values()) == [14, 17]
            else:
                backup = FullBackupService(phone.data_dir)
                assert backup.inspect_full_backup(payload)["needs_passphrase"]
                assert backup.inspect_full_backup(payload, passphrase="fixture-password")["backup"]["include_secrets"]
            assert (await receiver.post(prefix + "receive", json=request, headers=headers)).status >= 400
            second = await (await sender.post(prefix + "share", json=options, headers=headers)).json()
            await sender.post(prefix + "cancel", json={"id": second["id"]}, headers=headers)
            cancelled = {**request, "code": second["code"]}
            assert (await receiver.post(prefix + "receive", json=cancelled, headers=headers)).status >= 400
    finally:
        pc.close()
        phone.close()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "169.254.169.254", "8.8.8.8", "192.168.1.1/path", "::1"])
def test_qr_rejects_non_lan_destinations(host):
    from src.webui.handoff_qr import parse_code

    with pytest.raises(HandoffError):
        parse_code(f"DFQR1:game:{host}:43210:{'x'*32}:{'y'*43}", "game")


@pytest.mark.asyncio
async def test_qr_rejects_wrong_ticket_and_key_and_expires(monkeypatch):
    from src.webui import handoff_qr

    monkeypatch.setattr(handoff_qr, "lan_addresses", lambda: ["127.0.0.1"])
    monkeypatch.setattr(handoff_qr, "is_lan", lambda host: host == "127.0.0.1")
    sender = handoff_qr.QrTransfer()
    receiver = handoff_qr.QrTransfer()
    try:
        first = await sender.share("game", b"private save")
        _, _, ticket, key = handoff_qr.parse_code(first["code"], "game")
        with pytest.raises(HandoffError):
            await receiver.receive(first["code"].replace(ticket, "x" * 32), "game", 1024)
        assert sender.state == "waiting"
        with pytest.raises(HandoffError) as wrong:
            await receiver.receive(first["code"].replace(key, "x" * 43), "game", 1024)
        assert wrong.value.code == "HANDOFF_DECRYPT_FAILED"
        await asyncio.sleep(0.05)
        assert sender.state == "failed"
        monkeypatch.setattr(handoff_qr, "_TTL", 0.02)
        second = await sender.share("backup", b"private backup")
        await asyncio.sleep(0.05)
        assert sender.state == "expired"
        with pytest.raises(HandoffError):
            await receiver.receive(second["code"], "backup", 1024)
    finally:
        sender.close()


@pytest.mark.asyncio
async def test_qr_handoff_reuses_main_http_port_with_dfqr2_claim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """When the main aiohttp server listens on LAN, QR share emits DFQR2 on that port and claims once."""
    from aiohttp.test_utils import TestClient
    from types import SimpleNamespace
    from src.webui import handoff_qr
    from src.webui.routes.handoff import is_lan as _unused  # noqa: F401
    import src.webui.routes.handoff as handoff_routes

    monkeypatch.setattr(handoff_qr, "lan_addresses", lambda: ["127.0.0.1"])
    monkeypatch.setattr(handoff_qr, "is_lan", lambda host: host == "127.0.0.1")
    monkeypatch.setattr(handoff_routes, "is_lan", lambda host: host == "127.0.0.1")

    pc = _FakeHost(tmp_path, "pc_http", "pc_owner")
    phone = _FakeHost(tmp_path, "phone_http", "phone_owner")
    headers = {"Authorization": "Bearer master-secret", "X-TRPG-Confirm": "true"}
    try:
        key = pc.create_game("Innsmouth Port", 8)
        pc_app = pc.make_http_app()
        pc_app["runtime_control"] = {"listeners": ()}
        async with TestServer(pc_app) as pc_server, TestClient(pc_server) as sender, TestClient(
            TestServer(phone.make_http_app())
        ) as receiver:
            pc_app["runtime_control"]["listeners"] = (
                SimpleNamespace(host="0.0.0.0", port=pc_server.port, tls=False),
            )
            share_resp = await sender.post(
                "/api/sync/handoff/qr/share",
                json={"kind": "game", "sync_id": key},
                headers=headers,
            )
            assert share_resp.status == 200
            offer = await share_resp.json()
            assert offer["code"].startswith(f"DFQR2:game:http:127.0.0.1:{pc_server.port}:")
            assert offer["port"] == pc_server.port

            # Wrong ticket on claim endpoint is rejected with 403 and leaves offer waiting.
            bad_claim = await sender.post("/api/sync/handoff/qr/claim", json={"ticket": "x" * 32})
            assert bad_claim.status == 403

            # Receiver fetches encrypted payload over main HTTP port without owner credentials.
            recv_resp = await receiver.post(
                "/api/sync/handoff/qr/receive",
                json={"kind": "game", "code": offer["code"]},
                headers=headers,
            )
            assert recv_resp.status == 200
            assert "Innsmouth" in recv_resp.headers["X-Handoff-Preview"]

            # Sender transitions cleanly to "sent" and rejects any replay claim.
            status_resp = await sender.post(
                "/api/sync/handoff/qr/status",
                json={"id": offer["id"]},
                headers=headers,
            )
            assert (await status_resp.json())["state"] == "sent"
            replay = await receiver.post(
                "/api/sync/handoff/qr/receive",
                json={"kind": "game", "code": offer["code"]},
                headers=headers,
            )
            assert replay.status == 410

            monkeypatch.setenv("TRPG_HANDOFF_LAN_URL", "http://192.168.4.20:28000")
            monkeypatch.setattr(handoff_qr, "is_lan", lambda host: host in {"127.0.0.1", "192.168.4.20"})
            published = await sender.post(
                "/api/sync/handoff/qr/share",
                json={"kind": "game", "sync_id": key},
                headers=headers,
            )
            assert published.status == 200
            offer = await published.json()
            assert offer["code"].startswith("DFQR2:game:http:192.168.4.20:28000:")
            assert offer["port"] == 28000
            assert offer["addresses"][0] == "192.168.4.20"
            assert "firewall_command" not in offer
    finally:
        pc.close()
        phone.close()


@pytest.mark.asyncio
async def test_firewall_repair_is_local_confirmed_and_bound_to_pending_offer(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from aiohttp.test_utils import TestClient
    from src.webui import handoff_qr, handoff_windows

    calls = []
    monkeypatch.delenv("TRPG_HANDOFF_LAN_URL", raising=False)
    monkeypatch.setattr(handoff_windows, "available", lambda: True)
    monkeypatch.setattr(handoff_windows, "repair", lambda port: calls.append(port) or False)
    monkeypatch.setattr(handoff_qr, "lan_addresses", lambda: ["192.168.1.9"])
    pc = _FakeHost(tmp_path, "repair", "owner")
    headers = {"Authorization": "Bearer master-secret", "X-TRPG-Confirm": "true"}
    prefix = "/api/sync/handoff/qr/"
    try:
        key = pc.create_game("Harbor", 8)
        app = pc.make_http_app()
        app["runtime_control"] = {"listeners": (SimpleNamespace(host="0.0.0.0", port=18000, tls=False),)}
        async with TestClient(TestServer(app)) as client:
            offer = await (await client.post(prefix + "share", json={"kind": "game", "sync_id": key}, headers=headers)).json()
            assert offer["firewall_command"] == handoff_windows.command(18000)
            body = {"id": offer["id"]}
            url = prefix + "firewall"
            assert (await client.post(url, json=body, headers={"Authorization": headers["Authorization"]})).status == 403
            assert (await client.post(url, json=body, headers={**headers, "X-Forwarded-For": "192.168.1.1"})).status == 403
            assert (await client.post(url, json={**body, "port": 1234}, headers=headers)).status == 400
            assert (await client.post(url, json={"id": "stale"}, headers=headers)).status == 409
            assert calls == []
            response = await client.post(url, json=body, headers=headers)
            assert (await response.json())["repaired"] is False
            assert (await (await client.post(prefix + "status", json=body, headers=headers)).json())["state"] == "waiting"
            await client.post(prefix + "cancel", json=body, headers=headers)
            assert (await client.post(url, json=body, headers=headers)).status == 409
            assert calls == [18000]
    finally:
        pc.close()


def test_handoff_windows_rule_and_virtual_adapters(monkeypatch):
    from src.webui import handoff_windows

    script = handoff_windows.command(18000)
    for flag in ("-Profile Private", "-RemoteAddress LocalSubnet", "-LocalPort 18000", "-Program", "-Protocol TCP"):
        assert flag in script
    assert "Remove-NetFirewallRule" not in script
    with pytest.raises(ValueError):
        handoff_windows.command(0)
    monkeypatch.setattr(handoff_windows, "_run", lambda *args, **kwargs: "192.168.56.1")
    assert handoff_windows.filter_addresses(["192.168.56.1", "192.168.1.3"]) == ["192.168.1.3"]
    assert handoff_windows.filter_addresses(["192.168.56.1"]) == ["192.168.56.1"]


def test_firewall_repair_runs_only_the_reviewed_command(monkeypatch):
    import subprocess
    from src.webui import handoff_windows

    scripts = []
    monkeypatch.setattr(handoff_windows, "available", lambda: True)

    def cancelled(script, timeout):
        scripts.append(script)
        raise subprocess.CalledProcessError(1, "powershell")

    monkeypatch.setattr(handoff_windows, "_run", cancelled)
    assert handoff_windows.repair(18000) is False
    assert len(scripts) == 1
    assert "-Verb RunAs" in scripts[0]
    assert handoff_windows.command(18000).replace("'", "''") in scripts[0]
    monkeypatch.setattr(handoff_windows, "available", lambda: False)
    assert handoff_windows.repair(18000) is False
    assert len(scripts) == 1
