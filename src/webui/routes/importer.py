"""Owner-facing HTTP routes for the in-product adventure importer wizard."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from aiohttp import web

from src.localization.messages import t
from src.webui.errors import error_payload
from src.webui.routes._common import (
    _get_api,
    _require_confirmed_request,
    content_disposition_attachment,
    require_content_owner,
)
from src.webui.services import adventure_importer
from src.webui.services.adventure_importer import AdventureImporterManager, MAX_PLAN_BYTES

logger = logging.getLogger("trpg")

_MANAGER_KEY = web.AppKey("adventure_importer_manager", AdventureImporterManager)


def _manager(request: web.Request) -> AdventureImporterManager:
    manager = request.app.get(_MANAGER_KEY)
    if isinstance(manager, AdventureImporterManager):
        return manager
    api = _get_api(request)
    manager = AdventureImporterManager(getattr(api, "data_dir", "data"))
    request.app[_MANAGER_KEY] = manager
    return manager


def _invalid(message_key: str, code: str, status: int = 400) -> web.Response:
    return web.json_response(error_payload(message_key, code=code), status=status)


async def api_importer_skill(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        filename, payload = adventure_importer.skill_archive()
    except FileNotFoundError:
        return _invalid("webui.routes.importer.skill_unavailable", "importer_skill_unavailable", 404)
    return web.Response(
        body=payload,
        content_type="application/zip",
        headers={
            "Content-Disposition": content_disposition_attachment(filename),
            "Cache-Control": "no-store",
        },
    )


async def api_importer_job_create(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    if request.content_type != "multipart/form-data":
        return _invalid("webui.routes.importer.multipart_required", "importer_multipart_required")
    if request.content_length and request.content_length > adventure_importer.MAX_ARCHIVE_BYTES + 1024 * 1024:
        return _invalid("webui.routes.importer.plan_too_large", "importer_plan_too_large", 413)
    try:
        reader = await request.multipart()
        payload = b""
        filename = ""
        archive = False
        async for part in reader:
            if part.name not in {"plan", "file"}:
                continue
            if payload:
                return _invalid("webui.routes.importer.plan_invalid", "importer_plan_invalid")
            filename = str(part.filename or "").strip()
            archive = filename.lower().endswith(".zip")
            limit = adventure_importer.MAX_ARCHIVE_BYTES if archive else MAX_PLAN_BYTES
            chunks: list[bytes] = []
            size = 0
            while chunk := await part.read_chunk():
                size += len(chunk)
                if size > limit:
                    return _invalid("webui.routes.importer.plan_too_large", "importer_plan_too_large", 413)
                chunks.append(chunk)
            payload = b"".join(chunks)
        if not payload:
            return _invalid("webui.routes.importer.plan_missing", "importer_plan_missing")
        if filename and not archive and not filename.lower().endswith(".json"):
            return _invalid("webui.routes.importer.plan_not_json", "importer_plan_not_json")
        job = await asyncio.to_thread(_manager(request).submit, payload, archive=archive)
    except adventure_importer.ImportQueueFullError:
        return _invalid("webui.routes.importer.queue_full", "importer_queue_full", 429)
    except ValueError as exc:
        response = error_payload("webui.routes.importer.plan_invalid", code="importer_plan_invalid")
        response["detail"] = str(exc)
        return web.json_response(response, status=400)
    return web.json_response({"ok": True, "job": job}, status=202)


async def api_importer_job_status(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    job = _manager(request).get(request.match_info["job_id"])
    if job is None:
        return _invalid("webui.routes.importer.job_not_found", "importer_job_not_found", 404)
    return web.json_response({"ok": True, "job": job})


async def api_importer_job_package(request: web.Request) -> web.StreamResponse:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    path = _manager(request).package_path(request.match_info["job_id"])
    if path is None:
        return _invalid("webui.routes.importer.package_not_found", "importer_package_not_found", 404)
    return web.FileResponse(
        path,
        headers={
            "Content-Disposition": content_disposition_attachment(path.name),
            "Cache-Control": "no-store",
        },
    )


def register_importer(
    app: web.Application,
    *,
    data_dir: str | Path | None = None,
) -> None:
    app.router.add_get("/api/importer/skill.zip", api_importer_skill)
    app.router.add_post("/api/importer/jobs", api_importer_job_create)
    app.router.add_get("/api/importer/jobs/{job_id}", api_importer_job_status)
    app.router.add_get("/api/importer/jobs/{job_id}/package", api_importer_job_package)
    if data_dir is not None:
        app[_MANAGER_KEY] = AdventureImporterManager(data_dir)
