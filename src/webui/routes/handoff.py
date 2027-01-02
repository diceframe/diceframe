"""Cross-device game handoff routes (``/api/sync/handoff/*``).

All routes are owner-only (master password or paired-device token). Mutating
routes additionally require the ``X-TRPG-Confirm: true`` CSRF confirmation header.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

from aiohttp import web

from src.webui import handoff_qr, handoff_windows
from src.webui.cors import parse_cors_origins
from src.webui.first_run_setup import is_strict_loopback_request
from src.webui.handoff_common import DFHE1_MAGIC, HandoffError
from src.webui.handoff_qr import QrTransfer, failure, is_lan
from src.webui.restore_admission import RESTORE_DATA_DIR_KEY, acquire_restore_guard, complete_restore
from src.webui.routes._common import _get_api, _require_confirmed_request
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.server_identity import server_instance_id
from src.webui.services.full_backup import (
    MAX_FULL_BACKUP_BYTES,
    FullBackupService,
)
from src.webui.services.handoff_sync import (
    MAX_HANDOFF_BYTES,
    HandoffDependencies,
    HandoffSyncService,
    parse_handoff_zip,
)


HANDOFF_SERVICE_KEY = web.AppKey("handoff_sync_service", HandoffSyncService)
HANDOFF_DATA_DIR_KEY = web.AppKey("handoff_data_dir", Path)
RESTORE_CONFIG_RELOADER_KEY = web.AppKey("restore_config_reloader", Any)
_HANDOFF_HOLDER_KEY = web.AppKey("handoff_service_holder", dict)


def _owner_denied(request: web.Request) -> web.Response | None:
    if request.get("bot_authenticated", False):
        return web.json_response(
            {"ok": False, "error_code": "OWNER_REQUIRED", "error": "handoff sync is owner-only"},
            status=403,
        )
    if request.get(ACCESS_PASSWORD_CONFIGURED_KEY, True) and not request.get("owner_authenticated", False):
        return web.json_response(
            {"ok": False, "error_code": "OWNER_REQUIRED", "error": "handoff sync is owner-only"},
            status=403,
        )
    return None


def _get_service(request: web.Request) -> HandoffSyncService:
    existing = request.app.get(HANDOFF_SERVICE_KEY)
    if existing is not None:
        return existing
    holder = request.app.get(_HANDOFF_HOLDER_KEY)
    if isinstance(holder, dict) and isinstance(holder.get("service"), HandoffSyncService):
        return holder["service"]
    api = _get_api(request)
    data_dir = Path(request.app[HANDOFF_DATA_DIR_KEY])
    service = HandoffSyncService(
        HandoffDependencies(
            data_dir=data_dir,
            server_instance_id=lambda: server_instance_id(request.app),
            list_games=api.list_games,
            get_game_instance=api.get_game_instance,
            save_game_instance=api.save_game_instance,
            export_game_package=api.export_game_package,
            import_game_package=api.import_game_package,
            delete_game=api.delete_game,
            export_game_memories=api.export_game_memories,
            replace_game_memories=api.replace_game_memories,
            state_path_for=api.save_package_state_path,
        )
    )
    if isinstance(holder, dict):
        holder["service"] = service
    return service


def _handoff_error_response(exc: HandoffError) -> web.Response:
    body: dict[str, Any] = {"ok": False, "error_code": exc.code, "error": str(exc)}
    if exc.details:
        body["details"] = exc.details
    return web.json_response(body, status=exc.status, headers={"Cache-Control": "no-store"})


async def _read_json_body(request: web.Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception as exc:
        raise HandoffError("REQUEST_INVALID", "Request body must be valid JSON", status=400) from exc
    if not isinstance(data, dict):
        raise HandoffError("REQUEST_INVALID", "Request body must be a JSON object", status=400)
    return data


async def _read_upload_bytes(request: web.Request) -> bytes:
    if request.content_type == "multipart/form-data":
        reader = await request.multipart()
        buf = bytearray()
        async for part in reader:
            if part.name not in ("file", "package", "handoff"):
                continue
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                if len(buf) + len(chunk) > MAX_HANDOFF_BYTES:
                    raise HandoffError("HANDOFF_TOO_LARGE", "Uploaded handoff package exceeds limit", status=413)
                buf.extend(chunk)
            return bytes(buf)
        raise HandoffError("HANDOFF_FILE_MISSING", "Multipart field 'file' is required", status=400)

    raw = await request.read()
    if len(raw) > MAX_HANDOFF_BYTES:
        raise HandoffError("HANDOFF_TOO_LARGE", "Uploaded handoff package exceeds limit", status=413)
    if not raw:
        raise HandoffError("HANDOFF_FILE_MISSING", "Empty request body", status=400)
    return raw


async def api_handoff_catalog(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    try:
        catalog = _get_service(request).build_local_catalog()
        catalog["qr_transfer"] = bool(request.get("owner_authenticated") or is_strict_loopback_request(request))
        return web.json_response(catalog, headers={"Cache-Control": "no-store"})
    except HandoffError as exc:
        return _handoff_error_response(exc)


async def api_handoff_export(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    identifier = request.match_info["sync_id"]
    try:
        payload, manifest = _get_service(request).export_handoff_package(identifier)
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.Response(
        body=payload,
        content_type="application/zip",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{manifest["sync_id"]}.dfhandoff.zip"',
            "X-Handoff-Sync-Id": manifest["sync_id"],
            "X-Handoff-State-Sha256": manifest["state_sha256"],
        },
    )


async def api_handoff_import(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    strategy = str(request.query.get("strategy") or "fast_forward").strip()
    owner_uid = str(request.get("user_id") or "")
    try:
        payload = await _read_upload_bytes(request)
        result = await _get_service(request).import_handoff_package(
            payload,
            strategy=strategy,
            owner_uid=owner_uid,
        )
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_peers_list(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    return web.json_response({"ok": True, "peers": _get_service(request).list_peers()}, headers={"Cache-Control": "no-store"})


async def api_handoff_peer_pair(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        body = await _read_json_body(request)
        result = await _get_service(request).pair_with_peer(
            url=str(body.get("url") or ""),
            code=str(body.get("code") or ""),
            access_password=str(body.get("access_password") or ""),
            label=str(body.get("label") or ""),
        )
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_peer_delete(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    removed = _get_service(request).delete_peer(request.match_info["peer_id"])
    if not removed:
        return web.json_response({"ok": False, "error_code": "handoff_peer_not_found", "error": "Peer not found"}, status=404)
    return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})


async def api_handoff_peer_compare(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    try:
        result = await _get_service(request).compare_with_peer(request.match_info["peer_id"])
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_peer_pull(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        body = await _read_json_body(request)
        result = await _get_service(request).pull_from_peer(
            request.match_info["peer_id"],
            str(body.get("sync_id") or body.get("game_key") or ""),
            strategy=str(body.get("strategy") or "fast_forward"),
            owner_uid=str(request.get("user_id") or ""),
        )
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_peer_push(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        body = await _read_json_body(request)
        result = await _get_service(request).push_to_peer(
            request.match_info["peer_id"],
            str(body.get("sync_id") or body.get("game_key") or ""),
            strategy=str(body.get("strategy") or "fast_forward"),
        )
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_webdav_get(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    return web.json_response({"ok": True, "webdav": _get_service(request).get_webdav_config()}, headers={"Cache-Control": "no-store"})


async def api_handoff_webdav_save(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        body = await _read_json_body(request)
        result = _get_service(request).save_webdav_config(body)
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_webdav_compare(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    try:
        result = await _get_service(request).compare_with_webdav()
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_webdav_push(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        body = await _read_json_body(request)
        result = await _get_service(request).push_to_webdav(
            str(body.get("sync_id") or body.get("game_key") or ""),
            strategy=str(body.get("strategy") or "fast_forward"),
        )
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_webdav_pull(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        body = await _read_json_body(request)
        result = await _get_service(request).pull_from_webdav(
            str(body.get("sync_id") or ""),
            strategy=str(body.get("strategy") or "fast_forward"),
            owner_uid=str(request.get("user_id") or ""),
        )
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def _read_backup_multipart(request: web.Request) -> tuple[bytes, str, bool]:
    if request.content_type != "multipart/form-data":
        raise HandoffError("BACKUP_FILE_MISSING", "Multipart form-data with field 'file' is required", status=400)
    reader = await request.multipart()
    file_buf = bytearray()
    has_file = False
    passphrase = ""
    restore_secrets = False
    async for part in reader:
        if part.name in ("file", "backup", "package"):
            has_file = True
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                if len(file_buf) + len(chunk) > MAX_FULL_BACKUP_BYTES:
                    raise HandoffError("BACKUP_TOO_LARGE", "Uploaded backup exceeds 256 MB limit", status=413)
                file_buf.extend(chunk)
        elif part.name == "passphrase":
            passphrase = (await part.text()).strip()
        elif part.name == "restore_secrets":
            raw_flag = (await part.text()).strip().lower()
            restore_secrets = raw_flag in ("1", "true", "yes", "on")
    if not has_file or not file_buf:
        raise HandoffError("BACKUP_FILE_MISSING", "Multipart field 'file' is required", status=400)
    return bytes(file_buf), passphrase, restore_secrets


async def api_handoff_backup_export(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        body = await _read_json_body(request)
        include_secrets = bool(body.get("include_secrets", False))
        passphrase = str(body.get("passphrase") or "")
        service = FullBackupService(Path(request.app[HANDOFF_DATA_DIR_KEY]))
        payload, manifest, filename = service.export_full_backup(
            include_secrets=include_secrets,
            passphrase=passphrase,
        )
    except HandoffError as exc:
        return _handoff_error_response(exc)
    content_type = "application/octet-stream" if manifest["encrypted"] else "application/zip"
    return web.Response(
        body=payload,
        content_type=content_type,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Backup-Encrypted": "true" if manifest["encrypted"] else "false",
            "X-Backup-File-Count": str(manifest["file_count"]),
        },
    )


async def api_handoff_backup_inspect(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        raw_bytes, passphrase, _ = await _read_backup_multipart(request)
        service = FullBackupService(Path(request.app[HANDOFF_DATA_DIR_KEY]))
        result = service.inspect_full_backup(raw_bytes, passphrase=passphrase)
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_handoff_backup_restore(request: web.Request) -> web.Response:
    if denied := _owner_denied(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        raw_bytes, passphrase, restore_secrets = await _read_backup_multipart(request)
        data_dir = Path(request.app[HANDOFF_DATA_DIR_KEY])
        service = FullBackupService(data_dir)
        reload_config = request.app.get(RESTORE_CONFIG_RELOADER_KEY)
        api = request.app.get("api")

        async def restore_and_refresh() -> dict[str, Any]:
            with acquire_restore_guard(data_dir):
                transfer = request.app.get(_QR_KEY)
                if transfer is not None:
                    if transfer.lock.locked() or transfer.state == "sending":
                        raise failure("busy", 409)
                    transfer.close()
                result = await asyncio.to_thread(
                    service.restore_full_backup,
                    raw_bytes,
                    passphrase=passphrase,
                    restore_secrets=restore_secrets,
                    _lock_held=True,
                )
                runtime_refreshed = False
                if api is not None and callable(getattr(api, "refresh_after_restore", None)):
                    await api.refresh_after_restore(
                        restore_secrets=bool(result.get("restored_secrets")),
                        reload_config=reload_config,
                    )
                    runtime_refreshed = True
                elif callable(reload_config):
                    reload_config()
                    runtime_refreshed = True
                config_state = request.app.get("config_state")
                if runtime_refreshed and isinstance(config_state, dict) and "cors_origins" in request.app:
                    request.app["cors_origins"] = parse_cors_origins(
                        str(config_state.get("web_cors_origins") or "")
                    )
                result["runtime_refreshed"] = runtime_refreshed
            return result

        result = await complete_restore(restore_and_refresh())
    except HandoffError as exc:
        return _handoff_error_response(exc)
    return web.json_response(result, headers={"Cache-Control": "no-store"})


_QR_KEY = web.AppKey("handoff_qr", QrTransfer)


async def _close_qr(app: web.Application) -> None:
    app[_QR_KEY].close()


async def _share_qr(
    request: web.Request, transfer: QrTransfer, kind: str, payload: bytes, selected_host: str,
) -> dict:
    published = handoff_qr.published_lan_endpoint(os.environ.get("TRPG_HANDOFF_LAN_URL", "").strip())
    addresses = await asyncio.to_thread(handoff_qr.lan_addresses)
    socket_address = request.transport.get_extra_info("sockname") if request.transport else None
    connected_host = str(socket_address[0]) if isinstance(socket_address, tuple) else ""
    if connected_host in addresses:
        addresses = [connected_host, *(host for host in addresses if host != connected_host)]
    if published:
        published_host, scheme, port = published
        addresses = [published_host, *(host for host in addresses if host != published_host)]
    host = selected_host or next(iter(addresses), "")
    uses_published = published is not None and host == published[0]
    endpoint = published[1:] if published and uses_published else _resolve_http_qr_endpoint(request, host)
    result = await transfer.share(kind, payload, host, http_endpoint=endpoint, addresses=addresses)
    if endpoint and not published and is_strict_loopback_request(request) and handoff_windows.available():
        transfer.firewall_port = endpoint[1]
        result["firewall_command"] = handoff_windows.command(endpoint[1])
    return result


def _resolve_http_qr_endpoint(request: web.Request, target_host: str) -> tuple[str, int] | None:
    """Return ``(scheme, port)`` when the main aiohttp server already listens on ``target_host``.

    Reusing the main port avoids Windows Firewall blocking ephemeral random TCP ports.
    Loopback-only hosts (such as Android local mode) return ``None`` and fall back to DFQR1.
    """
    runtime_control = request.app.get("runtime_control")
    listeners = runtime_control.get("listeners") if isinstance(runtime_control, dict) else None
    if not listeners:
        return None
    wildcards = {"", "*", "0.0.0.0", "::"}
    candidates: list[tuple[bool, str, int]] = []
    for item in listeners:
        bind_host = str(getattr(item, "host", "") or "").strip()
        port = int(getattr(item, "port", 0) or 0)
        tls = bool(getattr(item, "tls", False))
        if not 1 <= port <= 65535:
            continue
        if bind_host in wildcards or (target_host and bind_host == target_host):
            candidates.append((tls, "https" if tls else "http", port))
    if not candidates:
        return None
    # Prefer plain HTTP listener on LAN when both HTTP and HTTPS exist (payload is already DFHE1-encrypted).
    candidates.sort(key=lambda row: row[0])
    _, scheme, port = candidates[0]
    return scheme, port


async def api_handoff_qr_claim(request: web.Request) -> web.StreamResponse:
    """One-shot LAN encrypted payload claim on the main server port (no login session required)."""
    peer = request.transport.get_extra_info("peername") if request.transport is not None else None
    peer_ip = str(peer[0]) if isinstance(peer, (tuple, list)) and peer else ""
    if not peer_ip or not is_lan(peer_ip):
        return _handoff_error_response(failure("invalid", 403))
    transfer = request.app[_QR_KEY]
    try:
        body = await _read_json_body(request)
        offer_id, data = transfer.claim_http(str(body.get("ticket") or ""))
    except HandoffError as exc:
        return _handoff_error_response(exc)

    resp = web.StreamResponse(
        status=200,
        headers={
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(data)),
            "Cache-Control": "no-store",
        },
    )
    ok = False
    try:
        await resp.prepare(request)
        view = memoryview(data)
        for offset in range(0, len(view), 65536):
            await resp.write(view[offset:offset + 65536])
        await resp.write_eof()
        ok = True
    finally:
        transfer.finish_http(offer_id, ok)
    return resp


async def api_handoff_qr(request: web.Request) -> web.Response:
    for denied in (_owner_denied(request), _require_confirmed_request(request)):
        if denied is not None:
            return denied
    transfer = request.app[_QR_KEY]
    headers = {"Cache-Control": "no-store"}
    try:
        if not request.get("owner_authenticated") and not is_strict_loopback_request(request):
            raise failure("owner", 403)
        action = request.match_info["action"]
        body = await _read_json_body(request)
        if action == "firewall":
            if not is_strict_loopback_request(request) or not handoff_windows.available():
                raise failure("owner", 403)
            if set(body) != {"id"}:
                raise failure("invalid")
            port = transfer.firewall_port
            if not port or body["id"] != transfer.offer_id or transfer.state != "waiting" or transfer.lock.locked():
                raise failure("busy", 409)
            async with transfer.lock:
                repaired = await asyncio.to_thread(handoff_windows.repair, port)
            return web.json_response({"ok": True, "repaired": repaired}, headers=headers)
        if action in ("status", "cancel"):
            current = bool(transfer.offer_id and body.get("id") == transfer.offer_id)
            if current and action == "cancel" and transfer.state == "waiting":
                transfer.close()
            return web.json_response({"state": transfer.state if current else "closed"}, headers=headers)

        kind = body.get("kind")
        if kind not in ("game", "backup"):
            raise failure("invalid")
        limit = MAX_HANDOFF_BYTES if kind == "game" else MAX_FULL_BACKUP_BYTES
        if action == "receive":
            payload = await transfer.receive(str(body.get("code") or ""), kind, limit)
            if kind == "game":
                manifest, _, memories = await asyncio.to_thread(parse_handoff_zip, payload)
                preview = {
                    "world_name": str(manifest.get("world_name") or "")[:120],
                    "round_number": manifest.get("round_number", 0),
                    "memory_count": len(memories),
                }
                if not isinstance(preview["round_number"], int):
                    raise failure("invalid")
                headers["X-Handoff-Preview"] = quote(json.dumps(preview, ensure_ascii=False))
            elif payload.startswith(DFHE1_MAGIC):
                headers["X-Backup-Encrypted"] = "true"
            return web.Response(body=payload, content_type="application/octet-stream", headers=headers)

        if transfer.lock.locked() or transfer.state == "sending":
            raise failure("busy", 409)
        async with transfer.lock:
            if kind == "game":
                payload, _ = _get_service(request).export_handoff_package(str(body.get("sync_id") or ""))
            else:
                backup = FullBackupService(request.app[HANDOFF_DATA_DIR_KEY])
                payload, _, _ = await asyncio.to_thread(
                    backup.export_full_backup,
                    include_secrets=body.get("include_secrets") is True,
                    passphrase=str(body.get("passphrase") or "").strip(),
                )
            if len(payload) > limit:
                raise failure("large", 413)
            result = await _share_qr(request, transfer, kind, payload, str(body.get("host") or ""))
            return web.json_response(result, headers=headers)
    except HandoffError as exc:
        return _handoff_error_response(exc)


def register_handoff(app: web.Application, *, data_dir: Path) -> None:
    resolved_data_dir = Path(data_dir)
    app[HANDOFF_DATA_DIR_KEY] = resolved_data_dir
    app[RESTORE_DATA_DIR_KEY] = resolved_data_dir
    app[_HANDOFF_HOLDER_KEY] = {}
    app[_QR_KEY] = QrTransfer()
    app.on_cleanup.append(_close_qr)
    app.router.add_post("/api/sync/handoff/qr/claim", api_handoff_qr_claim)
    app.router.add_post("/api/sync/handoff/qr/{action:share|receive|status|cancel|firewall}", api_handoff_qr)
    app.router.add_get("/api/sync/handoff/catalog", api_handoff_catalog)
    app.router.add_get("/api/sync/handoff/packages/{sync_id}", api_handoff_export)
    app.router.add_post("/api/sync/handoff/packages/import", api_handoff_import)
    app.router.add_get("/api/sync/handoff/peers", api_handoff_peers_list)
    app.router.add_post("/api/sync/handoff/peers/pair", api_handoff_peer_pair)
    app.router.add_delete("/api/sync/handoff/peers/{peer_id}", api_handoff_peer_delete)
    app.router.add_get("/api/sync/handoff/peers/{peer_id}/compare", api_handoff_peer_compare)
    app.router.add_post("/api/sync/handoff/peers/{peer_id}/pull", api_handoff_peer_pull)
    app.router.add_post("/api/sync/handoff/peers/{peer_id}/push", api_handoff_peer_push)
    app.router.add_get("/api/sync/handoff/webdav/config", api_handoff_webdav_get)
    app.router.add_post("/api/sync/handoff/webdav/config", api_handoff_webdav_save)
    app.router.add_get("/api/sync/handoff/webdav/compare", api_handoff_webdav_compare)
    app.router.add_post("/api/sync/handoff/webdav/push", api_handoff_webdav_push)
    app.router.add_post("/api/sync/handoff/webdav/pull", api_handoff_webdav_pull)
    app.router.add_post("/api/sync/handoff/backup/export", api_handoff_backup_export)
    app.router.add_post("/api/sync/handoff/backup/inspect", api_handoff_backup_inspect)
    app.router.add_post("/api/sync/handoff/backup/restore", api_handoff_backup_restore)
