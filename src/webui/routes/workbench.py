"""Owner-only HTTP routes for the profile-driven adventure module workbench."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aiohttp import web

from src.content_modules.import_profiles import ImportProfileError
from src.localization import messages
from src.webui.errors import error_payload, validate_error_code
from src.webui.routes._common import (
    _get_api,
    _require_confirmed_request,
    content_disposition_attachment,
    require_content_owner,
)
from src.webui.services.adventure_importer import MAX_PLAN_BYTES
from src.webui.services.adventure_workbench import (
    MAX_PATCH_BODY_BYTES,
    AdventureWorkbenchManager,
    WorkbenchError,
)

_WORKBENCH_KEY = web.AppKey("adventure_workbench_manager", AdventureWorkbenchManager)


def _invalid(message_key: str, code: str, status: int = 400) -> web.Response:
    return web.json_response(error_payload(message_key, code=code), status=status)


def _workbench(request: web.Request) -> AdventureWorkbenchManager:
    manager = request.app.get(_WORKBENCH_KEY)
    if isinstance(manager, AdventureWorkbenchManager):
        return manager
    api = _get_api(request)
    manager = AdventureWorkbenchManager(getattr(api, "data_dir", "data"))
    request.app[_WORKBENCH_KEY] = manager
    return manager


def _workbench_error(exc: Exception, *, default_status: int = 400) -> web.Response:
    raw_code = str(getattr(exc, "code", "") or "")
    try:
        code = validate_error_code(raw_code)
    except ValueError:
        code = "operation_failed"
    status = int(getattr(exc, "status", 0) or default_status)
    key = f"webui.routes.workbench.{code}"
    message_key = key if messages.has(key) else "webui.routes.workbench.operation_failed"
    payload = error_payload(message_key, code=code)
    blockers = getattr(exc, "blockers", None)
    if isinstance(blockers, list) and blockers:
        payload["blockers"] = blockers[:20]
    return web.json_response(payload, status=status)


async def _json_object_body(
    request: web.Request, *, max_bytes: int, allow_empty: bool = False,
) -> dict[str, Any]:
    if request.content_length is not None and request.content_length > max_bytes:
        raise WorkbenchError("plan_too_large", "body too large", status=413)
    raw = await request.read()
    if len(raw) > max_bytes:
        raise WorkbenchError("plan_too_large", "body too large", status=413)
    if not raw.strip() and allow_empty:
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise WorkbenchError("invalid_json_body", "invalid JSON", status=400) from exc
    if not isinstance(parsed, dict):
        raise WorkbenchError("invalid_json_body", "JSON body must be an object", status=400)
    return parsed


async def _multipart_plan_bytes(request: web.Request) -> tuple[bytes, str]:
    reader = await request.multipart()
    payload = b""
    filename = ""
    async for part in reader:
        if part.name not in {"plan", "file"}:
            continue
        filename = str(part.filename or "").strip()
        chunks: list[bytes] = []
        size = 0
        while chunk := await part.read_chunk():
            size += len(chunk)
            if size > MAX_PLAN_BYTES:
                raise WorkbenchError("plan_too_large", "plan too large", status=413)
            chunks.append(chunk)
        payload = b"".join(chunks)
    return payload, filename


async def api_importer_profiles(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        return web.json_response(_workbench(request).list_profiles())
    except (WorkbenchError, ImportProfileError) as exc:
        return _workbench_error(exc)


async def api_importer_profile_template(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        result = _workbench(request).profile_schema(
            runtime=request.query.get("runtime"),
            profile=request.query.get("profile"),
            version=request.query.get("version"),
        )
        return web.json_response(result)
    except (WorkbenchError, ImportProfileError) as exc:
        return _workbench_error(exc)


async def api_importer_workbench_drafts(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        return web.json_response(_workbench(request).list_drafts())
    except (WorkbenchError, ImportProfileError) as exc:
        return _workbench_error(exc)


async def api_importer_workbench_draft_create(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    if request.content_length and request.content_length > MAX_PLAN_BYTES + 1024 * 1024:
        return _invalid("webui.routes.workbench.plan_too_large", "plan_too_large", 413)
    try:
        manager = _workbench(request)
        if request.content_type == "multipart/form-data":
            payload, filename = await _multipart_plan_bytes(request)
            if filename and not filename.lower().endswith(".json"):
                return _invalid("webui.routes.workbench.file_not_json", "file_not_json")
            draft = manager.create_from_plan_bytes(payload)
        elif request.content_type == "application/json":
            body = await _json_object_body(request, max_bytes=MAX_PLAN_BYTES + 1024 * 1024)
            # A plan.json itself may carry a dict-valued ``source`` section; only
            # treat string ``source`` values as the envelope marker.
            source = body.get("source") if isinstance(body.get("source"), str) else None
            if source is not None and source not in {"template", "plan", "blank_authored"}:
                raise WorkbenchError("invalid_draft_request", "unknown draft source")
            if source == "blank_authored":
                draft = manager.create_blank_authored(body)
            elif source == "template" or (source is None and "plan" not in body and "runtime" in body and "plan_version" not in body):
                draft = manager.create_from_template(body)
            else:
                plan_obj = body.get("plan") if "plan" in body else body
                if not isinstance(plan_obj, dict):
                    raise WorkbenchError("invalid_plan", "plan must be an object")
                draft = manager.create_from_plan(plan_obj)
        else:
            return _invalid("webui.routes.workbench.invalid_json_body", "invalid_json_body")
        return web.json_response({"ok": True, "draft": draft}, status=201)
    except ValueError as exc:
        if isinstance(exc, (WorkbenchError, ImportProfileError)):
            return _workbench_error(exc)
        return _invalid("webui.routes.workbench.plan_invalid", "plan_invalid")
    except WorkbenchError as exc:
        return _workbench_error(exc)


async def api_importer_workbench_draft_get(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        draft = _workbench(request).get(request.match_info["draft_id"])
    except (WorkbenchError, ImportProfileError) as exc:
        return _workbench_error(exc)
    if draft is None:
        return _invalid("webui.routes.workbench.draft_not_found", "draft_not_found", 404)
    return web.json_response({"ok": True, "draft": draft})


async def api_importer_workbench_draft_patch(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await _json_object_body(request, max_bytes=MAX_PATCH_BODY_BYTES)
        draft = _workbench(request).patch_draft(request.match_info["draft_id"], body)
        return web.json_response({"ok": True, "draft": draft})
    except (WorkbenchError, ImportProfileError) as exc:
        return _workbench_error(exc)


async def api_importer_workbench_source_refs_preview(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        body = await _json_object_body(request, max_bytes=MAX_PATCH_BODY_BYTES)
        result = _workbench(request).preview_source_ref_batch(request.match_info["draft_id"], body)
        return web.json_response({"ok": True, "preview": result})
    except WorkbenchError as exc:
        return _workbench_error(exc)


async def api_importer_workbench_source_refs_apply(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await _json_object_body(request, max_bytes=MAX_PATCH_BODY_BYTES)
        draft = _workbench(request).apply_source_ref_batch(request.match_info["draft_id"], body)
        return web.json_response({"ok": True, "draft": draft})
    except WorkbenchError as exc:
        return _workbench_error(exc)


async def api_importer_workbench_actor_view(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await _json_object_body(request, max_bytes=MAX_PATCH_BODY_BYTES)
        draft = _workbench(request).update_actor_view(request.match_info["draft_id"], body)
        return web.json_response({"ok": True, "draft": draft})
    except WorkbenchError as exc:
        return _workbench_error(exc)


async def api_importer_workbench_draft_review(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await _json_object_body(request, max_bytes=MAX_PATCH_BODY_BYTES, allow_empty=True)
        base_digest = body.get("base_digest")
        if base_digest is not None and not isinstance(base_digest, str):
            raise WorkbenchError("invalid_json_body", "base_digest must be a string")
        run_smoke = body.get("run_smoke", False)
        if not isinstance(run_smoke, bool):
            raise WorkbenchError("invalid_json_body", "run_smoke must be a boolean")
        draft = _workbench(request).start_review(
            request.match_info["draft_id"],
            base_digest=base_digest,
            run_smoke=run_smoke,
        )
        return web.json_response({"ok": True, "draft": draft}, status=202)
    except (WorkbenchError, ImportProfileError) as exc:
        return _workbench_error(exc)


async def api_importer_workbench_draft_install(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await _json_object_body(request, max_bytes=MAX_PATCH_BODY_BYTES, allow_empty=True)
        overwrite = body.get("overwrite", False)
        if not isinstance(overwrite, bool):
            raise WorkbenchError("invalid_json_body", "overwrite must be a boolean")
        base_digest = body.get("base_digest")
        if base_digest is not None and not isinstance(base_digest, str):
            raise WorkbenchError("invalid_json_body", "base_digest must be a string")
        result = await _workbench(request).install_draft(
            request.match_info["draft_id"],
            api=_get_api(request),
            overwrite=overwrite,
            base_digest=base_digest,
        )
    except (WorkbenchError, ImportProfileError) as exc:
        return _workbench_error(exc)
    if not result.get("ok"):
        payload = error_payload("webui.routes.workbench.install_failed", code="install_failed")
        payload["install"] = result.get("install")
        payload["draft"] = result.get("draft")
        return web.json_response(payload, status=400)
    return web.json_response(result)


async def api_importer_workbench_draft_package(request: web.Request) -> web.StreamResponse:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        path = _workbench(request).package_path(request.match_info["draft_id"])
    except WorkbenchError as exc:
        return _workbench_error(exc)
    if path is None:
        return _invalid("webui.routes.workbench.package_not_found", "package_not_found", 404)
    return web.FileResponse(
        path,
        headers={
            "Content-Disposition": content_disposition_attachment(path.name),
            "Cache-Control": "no-store",
        },
    )



def register_workbench(
    app: web.Application,
    *,
    data_dir: str | Path | None = None,
    workbench: AdventureWorkbenchManager | None = None,
) -> None:
    app.router.add_get("/api/importer/profiles", api_importer_profiles)
    app.router.add_get("/api/importer/profiles/template", api_importer_profile_template)
    app.router.add_get("/api/importer/workbench/drafts", api_importer_workbench_drafts)
    app.router.add_post("/api/importer/workbench/drafts", api_importer_workbench_draft_create)
    app.router.add_get("/api/importer/workbench/drafts/{draft_id}", api_importer_workbench_draft_get)
    app.router.add_post("/api/importer/workbench/drafts/{draft_id}/patch", api_importer_workbench_draft_patch)
    app.router.add_post("/api/importer/workbench/drafts/{draft_id}/source-refs/preview", api_importer_workbench_source_refs_preview)
    app.router.add_post("/api/importer/workbench/drafts/{draft_id}/source-refs/apply", api_importer_workbench_source_refs_apply)
    app.router.add_post("/api/importer/workbench/drafts/{draft_id}/actor-view", api_importer_workbench_actor_view)
    app.router.add_post("/api/importer/workbench/drafts/{draft_id}/review", api_importer_workbench_draft_review)
    app.router.add_post("/api/importer/workbench/drafts/{draft_id}/install", api_importer_workbench_draft_install)
    app.router.add_get("/api/importer/workbench/drafts/{draft_id}/package", api_importer_workbench_draft_package)
    if workbench is not None:
        app[_WORKBENCH_KEY] = workbench
    elif data_dir is not None:
        app[_WORKBENCH_KEY] = AdventureWorkbenchManager(data_dir)
