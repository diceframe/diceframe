"""Character workbench HTTP endpoints.

The workbench routes wire ``plan`` / ``evaluate`` / ``commit`` / ``sheet`` to
the stateless workbench service.  This module resolves the rule template,
runtime capability gate and authorization inputs through public surfaces only;
it never imports a concrete ruleset package.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aiohttp import web

from src.localization.messages import t
from src.webui.api import can_modify_character
from src.webui.routes.character_cards import sees_full_card_library
from src.webui.ruleset_draft_validation import (
    MAX_BUILDER_DRAFT_BYTES,
    validate_draft_shape,
)
from src.webui.services import character_cards
from src.webui.services import ruleset_workbench as workbench

WORKBENCH_CONTRACT_VERSION = 1
_NS = "webui.routes.ruleset_workbench"
_WORKBENCH_METHODS = (
    "workbench_plan",
    "workbench_evaluate",
    "workbench_sheet",
    "workbench_commit",
)
_STATUS_BY_CODE: dict[str, int] = {
    "invalid_json": 400,
    "invalid_request": 400,
    "request_too_large": 413,
    "rule_not_found": 404,
    "target_not_found": 404,
    "ruleset_workbench_unavailable": 422,
    "plan_stale": 409,
    "content_version_mismatch": 409,
    "stale_revision": 409,
    "operation_id_reused": 409,
    "draft_not_ready": 422,
}


def _error_response(error_code: str) -> web.Response:
    return web.json_response(
        {
            "ok": False,
            "contract_version": WORKBENCH_CONTRACT_VERSION,
            "error_code": error_code,
            "error": t(f"{_NS}.{error_code}"),
        },
        status=_STATUS_BY_CODE.get(error_code, 400),
    )


async def _workbench_body(request: web.Request) -> dict[str, Any] | web.Response:
    if request.content_length and request.content_length > MAX_BUILDER_DRAFT_BYTES:
        return _error_response("request_too_large")
    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return _error_response("invalid_json")
    if not isinstance(body, dict):
        return _error_response("invalid_request")
    try:
        validate_draft_shape(body)
    except ValueError:
        return _error_response("invalid_request")
    return body


def _runtime_for(request: web.Request, template: dict[str, Any]) -> Any | None:
    subsystems = request.app.get("subsystems")
    if subsystems is None:
        return None
    registry = getattr(subsystems, "ruleset_registry", None)
    if registry is None:
        return None
    try:
        runtime = registry.resolve(template)
    except Exception:
        return None
    capabilities = getattr(runtime, "capabilities", None)
    if getattr(capabilities, "character_workbench", False) is not True:
        return None
    if getattr(capabilities, "character_builder", "") != "professional":
        return None
    if not all(
        callable(getattr(runtime, name, None)) for name in _WORKBENCH_METHODS
    ):
        return None
    return runtime


def _context(
    request: web.Request,
) -> tuple[Any, dict[str, Any] | None, Any, web.Response | None]:
    api = request.app.get("api")
    if api is None or request.app.get("subsystems") is None:
        return None, None, None, _error_response("ruleset_workbench_unavailable")
    rule_id = str(request.match_info.get("rule_id") or "").strip()
    template: dict[str, Any] | None = None
    if rule_id:
        try:
            result = api.get_rule_template(rule_id, "")
        except Exception:
            result = None
        if isinstance(result, dict) and result.get("ok") is not False:
            raw_rule = result.get("rule")
            if isinstance(raw_rule, dict):
                template = raw_rule
    if template is None:
        return api, None, None, _error_response("rule_not_found")
    runtime = _runtime_for(request, template)
    if runtime is None:
        return api, None, None, _error_response("ruleset_workbench_unavailable")
    return api, template, runtime, None


def _dependencies(
    request: web.Request,
    api: Any,
    template: dict[str, Any],
    runtime: Any,
) -> workbench.RulesetWorkbenchDependencies:
    cards = character_cards.CharacterCardDependencies(
        cards_path=Path(api.data_dir) / "character_cards.json",
    )
    return workbench.RulesetWorkbenchDependencies(
        rule_id=str(request.match_info.get("rule_id") or "").strip(),
        rule_template=template,
        runtime=runtime,
        cards=cards,
        get_game_instance=getattr(api, "get_game_instance", None),
        save_game_instance=getattr(api, "save_game_instance", None),
        card_library_allowed=sees_full_card_library(request),
        session_uid=str(request.get("user_id") or ""),
        owner_authenticated=bool(request.get("owner_authenticated", False)),
        can_modify=can_modify_character,
        read_cards=lambda: character_cards.read_library(cards),
        write_cards=lambda updated: character_cards.write_library(cards, updated),
        cards_lock=lambda: character_cards.library_lock(cards),
        language=str(request.query.get("language", "") or ""),
    )


def _workbench_response(envelope: Any) -> web.Response:
    if not isinstance(envelope, dict):
        return _error_response("ruleset_workbench_unavailable")
    if envelope.get("ok") is True:
        return web.json_response(envelope, status=200)
    code = str(envelope.get("error_code") or "ruleset_workbench_unavailable")
    return web.json_response(
        envelope,
        status=_STATUS_BY_CODE.get(code, 422),
    )


async def _serve(request: web.Request, action: str) -> web.Response:
    body = await _workbench_body(request)
    if isinstance(body, web.Response):
        return body
    api, template, runtime, error = _context(request)
    if error is not None:
        return error
    if template is None or runtime is None:
        return _error_response("ruleset_workbench_unavailable")
    dependencies = _dependencies(request, api, template, runtime)
    if action == "commit":
        return _workbench_response(await workbench.commit(dependencies, body))
    handler = getattr(workbench, action)
    return _workbench_response(handler(dependencies, body))


async def api_character_workbench_plan(request: web.Request) -> web.Response:
    return await _serve(request, "plan")


async def api_character_workbench_evaluate(request: web.Request) -> web.Response:
    return await _serve(request, "evaluate")


async def api_character_workbench_commit(request: web.Request) -> web.Response:
    return await _serve(request, "commit")


async def api_character_workbench_sheet(request: web.Request) -> web.Response:
    return await _serve(request, "sheet")


def register_ruleset_workbench(app: web.Application) -> None:
    app.router.add_post("/api/rules/{rule_id}/workbench/plan", api_character_workbench_plan)
    app.router.add_post("/api/rules/{rule_id}/workbench/evaluate", api_character_workbench_evaluate)
    app.router.add_post("/api/rules/{rule_id}/workbench/commit", api_character_workbench_commit)
    app.router.add_post("/api/rules/{rule_id}/workbench/sheet", api_character_workbench_sheet)
