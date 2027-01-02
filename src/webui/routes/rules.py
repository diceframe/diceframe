"""规则路由 handler：列表 / 创建 / 详情 / 更新 / 删除。"""

from __future__ import annotations

import inspect
import json
from typing import Any

from aiohttp import web

from src.webui.routes._common import _get_api, _require_confirmed_request, require_content_owner
from src.webui.request_language import VARY_ACCEPT_LANGUAGE, generation_language, request_language
from src.webui.ruleset_draft_validation import MAX_BUILDER_DRAFT_BYTES
from src.localization.messages import t
from src.webui.errors import declared_error_code


def _require_rule_owner(request: web.Request) -> web.Response | None:
    """Reject non-owner / share-visitor / bot / player-preview writes to rules."""
    from src.webui.access_control import SEAT_TOKEN_HEADER

    if request.get("player_preview"):
        return web.json_response({"ok": False, "error_code": "OWNER_REQUIRED"}, status=403)
    if denied := require_content_owner(request):
        return denied
    if not request.get("owner_authenticated") and (
        request.headers.get(SEAT_TOKEN_HEADER)
        or request.get("seat_token_uid")
        or str(request.query.get("share") or "").strip().lower() in {"1", "true", "yes"}
    ):
        return web.json_response({"ok": False, "error_code": "OWNER_REQUIRED"}, status=403)
    return None


async def _builder_body(request: web.Request) -> dict | web.Response:
    if request.content_length and request.content_length > MAX_BUILDER_DRAFT_BYTES:
        return web.json_response(
            {"ok": False, "code": "REQUEST_TOO_LARGE", "error": t("webui.routes.rules.draft_too_large"), "error_code": "REQUEST_TOO_LARGE"},
            status=413,
        )
    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return web.json_response(
            {"ok": False, "code": "INVALID_JSON", "error": t("webui.routes.rules.body_must_be_json_object"), "error_code": "INVALID_JSON"},
            status=400,
        )
    if not isinstance(body, dict):
        return web.json_response(
            {"ok": False, "code": "INVALID_DRAFT", "error": t("webui.routes.rules.draft_not_object"), "error_code": "INVALID_DRAFT"},
            status=400,
        )
    return body


async def api_rules(request: web.Request) -> web.Response:
    try:
        language = request_language(request)
        return web.json_response(
            _get_api(request).list_rules(language),
            headers=dict(VARY_ACCEPT_LANGUAGE),
        )
    except ValueError as exc:
        return web.json_response(
            {"ok": False, "code": "CONTENT_VALIDATION_FAILED", "error_code": "CONTENT_VALIDATION_FAILED", "error": str(exc)},
            status=422,
        )


async def api_gameplays(request: web.Request) -> web.Response:
    """W2：玩法模式清单（只读），供「规则与玩法」页展示接线状态。"""

    return web.json_response(_get_api(request).list_gameplays())


async def api_rule_create(request: web.Request) -> web.Response:
    if (owner_denied := _require_rule_owner(request)) is not None:
        return owner_denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    body = await _builder_body(request)
    if isinstance(body, web.Response):
        return body
    result = _get_api(request).save_custom_rule(body)
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_rule_detail(request: web.Request) -> web.Response:
    try:
        return web.json_response(_get_api(request).get_rule_template(
            request.match_info["rule_id"], request.query.get("language", ""),
        ))
    except ValueError as exc:
        return web.json_response(
            {"ok": False, "code": "CONTENT_VALIDATION_FAILED", "error_code": "CONTENT_VALIDATION_FAILED", "error": str(exc)},
            status=422,
        )


async def api_rule_character_schema(request: web.Request) -> web.Response:
    result = _get_api(request).character_schema(
        request.match_info["rule_id"],
        request.query.get("language", ""),
    )
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_ruleset_experience(request: web.Request) -> web.Response:
    try:
        result = _get_api(request).ruleset_experience(
            request.match_info["rule_id"], request.query.get("language", ""),
        )
    except ValueError as exc:
        result = {"ok": False, "code": "CONTENT_VALIDATION_FAILED", "error_code": "CONTENT_VALIDATION_FAILED", "error": str(exc)}
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def _ruleset_builder_action(request: web.Request, action: str) -> web.Response:
    body = await _builder_body(request)
    if isinstance(body, web.Response):
        return body
    method = getattr(_get_api(request), f"ruleset_builder_{action}")
    # The owner thread (C02 server-side contexts) is optional so alternative
    # API shims without the parameter keep the legacy behavior.
    kwargs: dict[str, Any] = {}
    try:
        if "owner_uid" in inspect.signature(method).parameters:
            kwargs["owner_uid"] = request.get("user_id", "")
    except (TypeError, ValueError):
        pass
    try:
        result = method(
            request.match_info["rule_id"], body, request.query.get("language", ""),
            **kwargs,
        )
    except ValueError as exc:
        result = {"ok": False, "code": "INVALID_DRAFT", "error_code": "INVALID_DRAFT", "error": str(exc)}
    if result.get("ok"):
        status = 200
    elif declared_error_code(result) == "RULE_NOT_FOUND":
        status = 404
    else:
        status = 422
    return web.json_response(result, status=status)


async def api_ruleset_builder_choices(request: web.Request) -> web.Response:
    return await _ruleset_builder_action(request, "choices")


async def api_open_builder_context(request: web.Request) -> web.Response:
    """C02: negotiate a server-side builder context (read-only resolution)."""
    body = await _builder_body(request)
    if isinstance(body, web.Response):
        return body
    path_rule_id = str(request.match_info.get("rule_id") or "").strip()
    payload = {**body, "owner_uid": request.get("user_id", "")}
    if path_rule_id:
        payload["rule_id"] = path_rule_id
    result = _get_api(request).open_builder_context(payload)
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_ruleset_builder_validate(request: web.Request) -> web.Response:
    return await _ruleset_builder_action(request, "validate")


async def api_ruleset_builder_derive(request: web.Request) -> web.Response:
    return await _ruleset_builder_action(request, "derive")


async def api_ruleset_builder_finalize(request: web.Request) -> web.Response:
    return await _ruleset_builder_action(request, "finalize")


async def api_ruleset_builder_roll_abilities(request: web.Request) -> web.Response:
    """Authoritative server-side ability roll (6x 4d6 drop lowest) for the workbench."""
    import re

    rule_id = str(request.match_info.get("rule_id") or "").strip()
    api = _get_api(request)
    template_result = None
    if rule_id:
        try:
            template_result = api.get_rule_template(rule_id, "")
        except Exception:
            template_result = None
    template = (
        template_result.get("rule")
        if isinstance(template_result, dict)
        and template_result.get("ok") is not False
        else None
    )
    if not isinstance(template, dict):
        return web.json_response(
            {
                "ok": False,
                "code": "RULE_NOT_FOUND",
                "error_code": "RULE_NOT_FOUND",
                "error": t(
                    "webui.routes.rules.roll_rule_not_found", rule_id=rule_id,
                ),
            },
            status=404,
        )

    subsystems = request.app.get("subsystems")
    registry = getattr(subsystems, "ruleset_registry", None)
    runtime = None
    if registry is not None:
        try:
            runtime = registry.resolve(template)
        except Exception:
            runtime = None
    capabilities = getattr(runtime, "capabilities", None)
    if (
        runtime is None
        or getattr(capabilities, "character_workbench", False) is not True
        or getattr(capabilities, "character_builder", "") != "professional"
        or not callable(getattr(runtime, "workbench_roll", None))
    ):
        return web.json_response(
            {
                "ok": False,
                "code": "ability_roll_unsupported",
                "error_code": "ability_roll_unsupported",
                "error": t("webui.routes.rules.roll_unsupported"),
            },
            status=422,
        )

    body: dict = {}
    raw_body = b""
    if request.can_read_body:
        raw_body = await request.read()
    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return web.json_response(
                {
                    "ok": False,
                    "code": "invalid_json",
                    "error_code": "invalid_json",
                    "error": t("webui.routes.rules.invalid_json"),
                },
                status=400,
            )
        if not isinstance(parsed, dict):
            return web.json_response(
                {
                    "ok": False,
                    "code": "invalid_request",
                    "error_code": "invalid_request",
                    "error": t("webui.routes.rules.invalid_request"),
                },
                status=400,
            )
        body = parsed
    plan_id = body.get("plan_id")
    if plan_id is not None and (
        not isinstance(plan_id, str)
        or re.fullmatch(r"[0-9a-f]{64}", plan_id) is None
    ):
        return web.json_response(
            {
                "ok": False,
                "code": "invalid_request",
                "error_code": "invalid_request",
                "error": t("webui.routes.rules.invalid_request"),
            },
            status=400,
        )

    try:
        envelope = runtime.workbench_roll(template, {})
    except Exception:
        envelope = None
    ability_roll = (
        envelope.get("result")
        if isinstance(envelope, dict) and envelope.get("ok") is True
        else None
    )
    if not isinstance(ability_roll, dict):
        return web.json_response(
            {
                "ok": False,
                "code": "ability_roll_unsupported",
                "error_code": "ability_roll_unsupported",
                "error": t("webui.routes.rules.roll_unsupported"),
            },
            status=422,
        )
    raw_rolls = ability_roll.get("rolls")
    rolls: list[Any] = raw_rolls if isinstance(raw_rolls, list) else []
    raw_values = ability_roll.get("values")
    values: list[Any] = raw_values if isinstance(raw_values, list) else []
    response_payload = {
        "ok": True,
        "rule_id": rule_id,
        "formula": ability_roll.get("formula") or "4d6kh3",
        "rolls": rolls,
        "values": values,
        "total_sum": sum(value for value in values if isinstance(value, int) and not isinstance(value, bool)),
        "ability_roll": ability_roll,
    }
    if plan_id is not None:
        response_payload["plan_id"] = plan_id
    return web.json_response(response_payload)


async def api_ruleset_progression(request: web.Request) -> web.Response:
    try:
        start_level = int(request.query.get("start_level", "1"))
        end_level = int(request.query.get("end_level", "20"))
        result = _get_api(request).ruleset_progression(
            request.match_info["rule_id"],
            request.query.get("class_ref", ""),
            start_level,
            end_level,
            request.query.get("language", ""),
        )
    except ValueError as exc:
        result = {"ok": False, "code": "INVALID_PROGRESSION", "error_code": "INVALID_PROGRESSION", "error": str(exc)}
    status = 200 if result.get("ok") else 404 if declared_error_code(result) == "RULE_NOT_FOUND" else 422
    return web.json_response(result, status=status)


async def _ruleset_advancement_action(request: web.Request, action: str) -> web.Response:
    body = await _builder_body(request)
    if isinstance(body, web.Response):
        return body
    method = getattr(_get_api(request), f"ruleset_advancement_{action}")
    try:
        result = method(
            request.match_info["rule_id"], body, request.query.get("language", ""),
        )
    except ValueError as exc:
        result = {"ok": False, "code": "INVALID_ADVANCEMENT", "error_code": "INVALID_ADVANCEMENT", "error": str(exc)}
    status = 200 if result.get("ok") else 404 if declared_error_code(result) == "RULE_NOT_FOUND" else 422
    return web.json_response(result, status=status)


async def api_ruleset_advancement_preview(request: web.Request) -> web.Response:
    return await _ruleset_advancement_action(request, "preview")


async def api_ruleset_advancement_apply(request: web.Request) -> web.Response:
    return await _ruleset_advancement_action(request, "apply")


async def api_ruleset_rest_resolve(request: web.Request) -> web.Response:
    body = await _builder_body(request)
    if isinstance(body, web.Response):
        return body
    try:
        result = _get_api(request).ruleset_rest_resolve(
            request.match_info["rule_id"], body, request.query.get("language", ""),
        )
    except ValueError as exc:
        result = {"ok": False, "code": "INVALID_REST", "error_code": "INVALID_REST", "error": str(exc)}
    status = 200 if result.get("ok") else 404 if declared_error_code(result) == "RULE_NOT_FOUND" else 422
    return web.json_response(result, status=status)


async def api_rule_update(request: web.Request) -> web.Response:
    if (owner_denied := _require_rule_owner(request)) is not None:
        return owner_denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    body = await _builder_body(request)
    if isinstance(body, web.Response):
        return body
    result = _get_api(request).update_custom_rule(request.match_info["rule_id"], body)
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_rule_delete(request: web.Request) -> web.Response:
    if (owner_denied := _require_rule_owner(request)) is not None:
        return owner_denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    result = _get_api(request).delete_custom_rule(request.match_info["rule_id"])
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_rule_capabilities(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).rule_capabilities())


async def api_rule_ai_draft(request: web.Request) -> web.Response:
    if (owner_denied := _require_rule_owner(request)) is not None:
        return owner_denied
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    body = await _builder_body(request)
    if isinstance(body, web.Response):
        return body
    current_draft = body.get("current_draft")
    if current_draft is not None and not isinstance(current_draft, dict):
        return web.json_response(
            {"ok": False, "code": "INVALID_DRAFT", "error_code": "INVALID_DRAFT", "error": t("webui.routes.rules.draft_not_object")},
            status=400,
        )
    history = body.get("history")
    if history is not None and not isinstance(history, list):
        return web.json_response(
            {"ok": False, "code": "INVALID_DRAFT", "error_code": "INVALID_DRAFT", "error": t("webui.routes.rules.draft_not_object")},
            status=400,
        )
    result = await _get_api(request).ai_draft_rule(
        prompt=str(body.get("prompt") or ""),
        source_rule_id=str(body.get("source_rule_id") or ""),
        current_draft=current_draft,
        history=history,
        language=generation_language(request, body.get("language")),
    )
    status = 200 if result.get("ok") else 413 if result.get("error_code") == "REQUEST_TOO_LARGE" else 422
    return web.json_response(result, status=status)


def register_rules(app: web.Application) -> None:
    app.router.add_get("/api/rules", api_rules)
    app.router.add_get("/api/rules/capabilities", api_rule_capabilities)
    app.router.add_post("/api/rules/ai-draft", api_rule_ai_draft)
    app.router.add_get("/api/gameplays", api_gameplays)
    app.router.add_post("/api/rules", api_rule_create)
    app.router.add_get("/api/rules/{rule_id}/character-schema", api_rule_character_schema)
    app.router.add_get("/api/rules/{rule_id}/experience", api_ruleset_experience)
    app.router.add_post("/api/rules/{rule_id}/builder-context", api_open_builder_context)
    app.router.add_post("/api/rules/{rule_id}/builder/choices", api_ruleset_builder_choices)
    app.router.add_post("/api/rules/{rule_id}/builder/validate", api_ruleset_builder_validate)
    app.router.add_post("/api/rules/{rule_id}/builder/derive", api_ruleset_builder_derive)
    app.router.add_post("/api/rules/{rule_id}/builder/finalize", api_ruleset_builder_finalize)
    app.router.add_post("/api/rules/{rule_id}/builder/roll-abilities", api_ruleset_builder_roll_abilities)
    app.router.add_get("/api/rules/{rule_id}/progression", api_ruleset_progression)
    app.router.add_post("/api/rules/{rule_id}/advancement/preview", api_ruleset_advancement_preview)
    app.router.add_post("/api/rules/{rule_id}/advancement/apply", api_ruleset_advancement_apply)
    app.router.add_post("/api/rules/{rule_id}/rest/resolve", api_ruleset_rest_resolve)
    app.router.add_get("/api/rules/{rule_id}", api_rule_detail)
    app.router.add_route("PUT", "/api/rules/{rule_id}", api_rule_update)
    app.router.add_route("DELETE", "/api/rules/{rule_id}", api_rule_delete)
