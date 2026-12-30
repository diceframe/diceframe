"""Member-safe story reads and GM-only run planning/finalization."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import json
import logging

from aiohttp import web

from src.localization.messages import t
from src.webui.errors import error_payload
from src.webui.viewer import viewer_for

logger = logging.getLogger("trpg")


def _failure(key: str, exc: BaseException, *, code: str, status: int) -> web.Response:
    logger.warning("run-story route rejected %s: %s", key, exc)
    return web.json_response(error_payload(key, code=code), status=status)


def _classify_generate_error(exc: BaseException) -> tuple[str, str]:
    """Map expected run-story generation errors to (error_code, message)."""
    if isinstance(exc, PermissionError):
        return "run_story_forbidden", t("webui.routes.run_story.run_story_generate_forbidden")
    if isinstance(exc, TimeoutError):
        return "run_story_timeout", t("webui.routes.run_story.run_story_timeout")
    raw = str(exc or "").strip()
    lower = raw.lower()
    if "token consumption" in lower:
        return "run_story_token_unconfirmed", t("webui.routes.run_story.run_story_token_unconfirmed")
    if "stale run" in lower:
        return "STALE_RUN", t("webui.routes.run_story.run_story_stale_run")
    if "ai provider is not configured" in lower:
        return "AI_NOT_CONFIGURED", t("webui.routes.run_story.run_story_ai_not_configured")
    if "only a writable free game can create a plan" in lower:
        return "RUN_STORY_PLAN_UNAVAILABLE", t("webui.routes.run_story.run_story_plan_unavailable")
    if "instructions exceed" in lower:
        return "RUN_STORY_INSTRUCTIONS_TOO_LONG", t("webui.routes.run_story.run_story_instructions_too_long")
    if "stale finale preparation" in lower or "frozen run changed" in lower:
        return "RUN_STORY_FINALE_NOT_PREPARED", t("webui.routes.run_story.run_story_finale_not_prepared")
    if "read-only because content packs changed" in lower:
        return "RUN_READ_ONLY", t("webui.run_write_admission.run_read_only")
    if "changed during generation" in lower or "read-only during generation" in lower:
        return "run_story_conflict", t("webui.routes.run_story.run_story_conflict")
    if (
        isinstance(exc, json.JSONDecodeError)
        or "no usable text" in lower
        or "exceeded the bounded draft" in lower
        or "public epilogue and recap" in lower
    ):
        return "RUN_STORY_AI_INVALID_DRAFT", t("webui.routes.run_story.run_story_ai_invalid_draft")
    return "run_story_rejected", raw or t("webui.routes.run_story.run_story_failed")


def _context(request):
    api = request.app['api']
    key = request.match_info['game_key']
    inst = api.get_game_instance(key)
    if inst is None:
        raise web.HTTPNotFound()
    viewer = viewer_for(request, inst)
    if not viewer.is_member:
        raise web.HTTPForbidden()
    return api.run_story, key, viewer


async def get(request: web.Request) -> web.Response:
    service, key, viewer = _context(request)
    result = service.get(key, viewer)
    return web.json_response(result, status=200 if result.get('ok') else 409)


async def mutate(request: web.Request) -> web.Response:
    service, key, viewer = _context(request)
    if not viewer.is_gm:
        raise web.HTTPForbidden()
    try:
        result = await service.mutate(key, viewer, request.match_info['action'], await request.json())
    except ValueError as exc:
        logger.warning("run-story mutation rejected: %s", exc)
        return web.json_response(
            error_payload(
                'webui.routes.run_story.unsupported_run_state',
                code='UNSUPPORTED_RUN_STATE',
            ),
            status=409,
        )
    pool = request.app.get('connection_pool')
    if pool and result.get('ok'):
        # Invalidate role-filtered views; never broadcast GM plans/materials.
        await pool.broadcast(key, {'type': 'run_story_changed'})
    return web.json_response(result, status=200 if result.get('ok') else 409)


async def export(request: web.Request) -> web.Response:
    service, key, viewer = _context(request)
    try:
        result = service.export(key, viewer, character=request.query.get('kind') == 'character',
                                target_uid=request.query.get('uid', ''))
    except PermissionError as exc:
        return _failure(
            'webui.routes.run_story.run_story_forbidden', exc,
            code='run_story_forbidden', status=403,
        )
    except ValueError as exc:
        logger.warning("run-story export rejected: %s", exc)
        return web.json_response(
            error_payload(
                'webui.routes.run_story.unsupported_run_state',
                code='UNSUPPORTED_RUN_STATE',
            ),
            status=409,
        )
    return web.Response(body=json.dumps(result, ensure_ascii=False, indent=2).encode(),
                        content_type='application/json', headers={
                            'Content-Disposition': 'attachment; filename="diceframe-run.json"', 'Cache-Control': 'no-store'})


async def adventure_draft(request: web.Request) -> web.Response:
    service, key, viewer = _context(request)
    if not viewer.is_gm:
        raise web.HTTPForbidden()
    try:
        result = await service.prepare_adventure(key, viewer, await request.json())
    except ValueError as exc:
        return _failure(
            'webui.routes.run_story.run_story_conflict', exc,
            code='run_story_conflict', status=409,
        )
    return web.json_response(result, headers={'Cache-Control': 'no-store'})


async def generate(request: web.Request) -> web.StreamResponse:
    service, key, viewer = _context(request)
    if not viewer.is_gm:
        raise web.HTTPForbidden()
    body = await request.json()
    if not isinstance(body, dict) or body.get('token_consent') is not True:
        return web.json_response(
            error_payload(
                'webui.routes.run_story.run_story_token_unconfirmed',
                code='run_story_token_unconfirmed',
            ),
            status=400,
        )
    response = web.StreamResponse(headers={'Content-Type': 'application/x-ndjson', 'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})
    await response.prepare(request)
    progress: asyncio.Queue = asyncio.Queue()

    async def emit(value):
        await progress.put({'type': 'progress', **value})

    async def write(value):
        await response.write((json.dumps(value, ensure_ascii=False) + '\n').encode())

    task = asyncio.create_task(service.generate(key, viewer, request.match_info['kind'], body, emit))
    deadline = asyncio.get_running_loop().time() + 600
    try:
        while not task.done() or not progress.empty():
            if request.transport is None or request.transport.is_closing():
                break
            if asyncio.get_running_loop().time() > deadline:
                raise TimeoutError('AI generation timed out; preparation is retained and can be retried or cancelled')
            try:
                await write(await asyncio.wait_for(progress.get(), .25))
            except asyncio.TimeoutError:
                await write({'type': 'heartbeat'})
        if task.done() and request.transport is not None and not request.transport.is_closing():
            await write({'type': 'result', **task.result()})
    except (ConnectionResetError, BrokenPipeError):
        pass
    except asyncio.CancelledError:
        raise
    except (ValueError, PermissionError, TimeoutError) as exc:
        error_code, message = _classify_generate_error(exc)
        logger.warning("run-story generation rejected (%s): %s", error_code, exc)
        if request.transport is not None and not request.transport.is_closing():
            with suppress(ConnectionResetError, BrokenPipeError):
                await write({
                    'type': 'error',
                    'error': message,
                    'error_code': error_code,
                })
    except Exception:
        logger.exception("run-story generation failed")
        if request.transport is not None and not request.transport.is_closing():
            with suppress(ConnectionResetError, BrokenPipeError):
                await write({
                    'type': 'error',
                    'error': t('webui.routes.run_story.run_story_failed'),
                    'error_code': 'run_story_failed',
                })
    finally:
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task
    return response


def register(app: web.Application) -> None:
    prefix = '/api/games/{game_key}/run-story'
    app.router.add_get(prefix, get)
    app.router.add_get(prefix + '/export', export)
    app.router.add_post(prefix + '/adventure-draft', adventure_draft)
    app.router.add_post(prefix + '/generate/{kind:plan|finale}', generate)
    app.router.add_post(prefix + '/{action:plan|advance|intermission|prepare|materials|cancel|commit|carry}', mutate)
