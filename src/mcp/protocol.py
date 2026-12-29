"""Zero-dependency external AI capability engine & MCP (2025-06-18) protocol core.

Backed by DiceFrame's canonical ``ActionRegistry`` so both:
- Stateless progressive-disclosure MCP JSON-RPC (``/api/mcp``), and
- Thin REST / CLI + ``SKILL.md`` endpoints (``/api/mcp/capabilities/*``)

share the exact same authorization, validation, ruleset-scope, guard/prepare/execute,
redaction, and output-bounding boundary.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager, nullcontext
from copy import deepcopy
from dataclasses import dataclass
import inspect
import json
import re
import secrets
from typing import Any
from urllib.parse import unquote

from src.application_action_execution import ActionExecutionContext, ActionExecutionStopped
from src.application_actions import (
    ActionRegistry,
    ApplicationAction,
    PreparedAction,
    visible_domain,
)
from src.mcp.tokens import (
    FORBIDDEN_MCP_ACTIONS,
    FORBIDDEN_MCP_DOMAINS,
    McpTokenGrant,
)
from src.runtime_diagnostics import redact_runtime_log_text
from src.tool_arguments import validate_arguments

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "diceframe", "version": "2.0.0"}
MAX_TOOL_RESULT_CHARS = 256 * 1024

_CREDENTIAL_KEY_RE = re.compile(
    r"(?:password|passphrase|api[_-]?key|private[_-]?key|access[_-]?key|"
    r"client[_-]?secret|webhook[_-]?secret|secret[_-]?key|shared[_-]?secret|signing[_-]?secret|"
    r"(?<![a-z0-9])(?:access|auth|bearer|refresh|id|session|csrf|xsrf|seat|room|bot|device|mcp|relay|stream|api|"
    r"napcat|invite|join|reset|verify|secret|oauth|pairing|webhook|app|client|user|host|admin|owner|"
    r"service|signing)[_-]?tokens?|"
    r"credential|authorization|cookie)",
    re.I,
)
_EXACT_SECRET_KEYS = frozenset({"secret", "secrets"})
_AI_SLOT_ACTION_NAMES = frozenset({"create_rule", "submit_action"})
_DFMCP_TOKEN_VALUE_RE = re.compile(r"dfmcp_[A-Za-z0-9_-]{8,}")
_PUBLIC_BUDGET_FIELDS = frozenset({
    "max_tokens", "total_tokens", "input_tokens", "output_tokens",
    "used_tokens", "token_budget", "known_input_tokens",
    "known_output_tokens", "known_reasoning_tokens",
})

_META_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "diceframe_search_capabilities",
        "description": (
            "Search DiceFrame actions permitted by your token and optional game scope. "
            "Pass empty query to browse available domains without loading full schemas."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "maxLength": 120},
                "domain": {"type": "string", "maxLength": 40},
                "effect": {
                    "type": "string",
                    "enum": ["read", "write", "disclosure", "external", "destructive"],
                },
                "game_key": {"type": "string", "maxLength": 120},
                "offset": {"type": "integer", "minimum": 0, "maximum": 10000},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "diceframe_describe_capability",
        "description": (
            "Return the exact JSON Schema, effect, domain, version, and contract digest "
            "of one permitted DiceFrame action."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 96},
                "game_key": {"type": "string", "maxLength": 120},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "diceframe_invoke_capability",
        "description": (
            "Invoke any DiceFrame action permitted by your token. "
            "Enforces domain/effect scopes, schema validation, guards, and optimistic revision locks."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 96},
                "arguments": {"type": "object"},
                "game_key": {"type": "string", "maxLength": 120},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "openWorldHint": False,
        },
    },
)
_META_TOOL_NAMES = frozenset(item["name"] for item in _META_TOOLS)

_RESOURCE_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "uriTemplate": "diceframe://creator/{project_id}",
        "name": "Creator Studio Project",
        "description": "Read metadata and file map of an owned Creator Studio project.",
        "mimeType": "application/json",
    },
    {
        "uriTemplate": "diceframe://games/{game_key}",
        "name": "Game Instance Summary",
        "description": "Read authorized game status and summary for one game key.",
        "mimeType": "application/json",
    },
    {
        "uriTemplate": "diceframe://lorebooks/{book_id}",
        "name": "Lorebook Detail",
        "description": "Read an owned or authorized lorebook.",
        "mimeType": "application/json",
    },
)

_PROMPTS: tuple[dict[str, Any], ...] = (
    {
        "name": "creator_pack_authoring",
        "description": "Guided workflow for inspecting, editing, validating, and compiling a Creator Studio pack.",
        "arguments": [
            {"name": "project_id", "description": "Target Creator project ID", "required": True},
        ],
    },
    {
        "name": "lorebook_audit",
        "description": "Audit a lorebook's entries, keywords, and player/GM visibility boundaries.",
        "arguments": [
            {"name": "book_id", "description": "Target lorebook ID", "required": True},
        ],
    },
    {
        "name": "game_session_brief",
        "description": "Gather authorized game state, active ruleset actions, and chronicle summary.",
        "arguments": [
            {"name": "game_key", "description": "Target game key", "required": True},
        ],
    },
)


@dataclass(frozen=True)
class McpExecutionContext:
    """Explicit dependencies injected by the HTTP route for one external AI request."""

    registry: ActionRegistry
    grant: McpTokenGrant
    visible_ruleset_domains: Callable[[str, dict[str, Any]], frozenset[str]]
    requested_domains: tuple[str, ...] = ()
    default_game_key: str = ""
    expand_all_tools: bool = False
    acquire_ai_slot: Callable[[], AbstractAsyncContextManager[None]] | None = None


def _should_redact_key(key: str, value: Any) -> bool:
    if key in _PUBLIC_BUDGET_FIELDS and type(value) in {int, float}:
        return False
    lowered = key.lower()
    if lowered in _EXACT_SECRET_KEYS:
        return True
    if lowered == "token":
        # Bare string "token" is treated as a credential; non-string structures
        # (such as a tactical scene piece object) are preserved and recursed into.
        return isinstance(value, str)
    return bool(_CREDENTIAL_KEY_RE.search(key))


def redact_mcp_payload(value: Any) -> Any:
    """Strip credential fields and redact sensitive snippets before sending to external agents."""

    if isinstance(value, Mapping):
        return {
            str(k): redact_mcp_payload(v)
            for k, v in value.items()
            if not _should_redact_key(str(k), v)
        }
    if isinstance(value, (list, tuple)):
        return [redact_mcp_payload(v) for v in value]
    if isinstance(value, str):
        cleaned = _DFMCP_TOKEN_VALUE_RE.sub("[REDACTED_MCP_TOKEN]", value)
        return redact_runtime_log_text(cleaned)
    return value


def _bound_payload(payload: Any, *, is_error: bool = False) -> tuple[Any, str]:
    safe = redact_mcp_payload(payload)
    text = json.dumps(safe, ensure_ascii=False)
    if len(text) > MAX_TOOL_RESULT_CHARS:
        truncated = {
            "ok": not is_error,
            "truncated": True,
            "original_chars": len(text),
            "preview": text[: MAX_TOOL_RESULT_CHARS - 256],
        }
        return truncated, json.dumps(truncated, ensure_ascii=False)
    return safe, text


async def _invoke_callable(fn: Callable[..., Any], *args: Any) -> Any:
    result = fn(*args)
    if inspect.isawaitable(result):
        return await result
    return result


def _scope_for_game(ctx: McpExecutionContext, game_key: str) -> frozenset[str]:
    effective = str(game_key or ctx.default_game_key or "").strip()
    if not effective:
        return frozenset()
    try:
        return frozenset(ctx.visible_ruleset_domains(ctx.grant.owner_id, {"game_key": effective}))
    except Exception:  # noqa: BLE001 - 规则域解析失败按空集处理，绝不放大可见面
        return frozenset()


def _is_forbidden_action(action: ApplicationAction) -> bool:
    return action.name in FORBIDDEN_MCP_ACTIONS or action.domain in FORBIDDEN_MCP_DOMAINS


def _is_draft_session_action(action: ApplicationAction) -> bool:
    return bool(action.uses_draft or getattr(action, "creates_draft", False))


def _uses_ai_slot(action: ApplicationAction, assessed_effect: str = "") -> bool:
    if action.effective_effect == "external" or assessed_effect == "external":
        return True
    return action.name in _AI_SLOT_ACTION_NAMES or action.name.startswith("generate_")


def _allowed_actions(
    ctx: McpExecutionContext,
    *,
    game_key: str = "",
    domain_filter: tuple[str, ...] = (),
) -> list[ApplicationAction]:
    ctx.registry.refresh_sources()
    visible_rulesets = _scope_for_game(ctx, game_key)
    allowed: list[ApplicationAction] = []
    for action in sorted(ctx.registry.values(), key=lambda a: (a.domain, a.name)):
        if _is_draft_session_action(action) or _is_forbidden_action(action):
            continue
        if not ctx.grant.allows(action):
            continue
        if not visible_domain(action.domain, visible_rulesets):
            continue
        if domain_filter and action.domain not in domain_filter:
            continue
        allowed.append(action)
    return allowed


def _action_to_mcp_tool(action: ApplicationAction) -> dict[str, Any]:
    effect = action.effective_effect
    desc_parts = [action.label]
    if action.instructions:
        desc_parts.append(action.instructions)
    desc_parts.append(f"[domain={action.domain} effect={effect}]")
    return {
        "name": action.name,
        "description": " ".join(part for part in desc_parts if part),
        "inputSchema": deepcopy(action.schema),
        "annotations": {
            "readOnlyHint": effect == "read",
            "destructiveHint": effect == "destructive",
            "idempotentHint": effect == "read",
            "openWorldHint": effect == "external",
        },
    }


def _json_tool_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    _, text = _bound_payload(payload, is_error=is_error)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def search_capabilities(
    ctx: McpExecutionContext,
    *,
    query: str = "",
    domain: str = "",
    effect: str = "",
    game_key: str = "",
    offset: int = 0,
    limit: int = 30,
) -> dict[str, Any]:
    """Search permitted capabilities (shared by MCP meta-tool and REST/CLI)."""

    q = str(query or "").strip().lower()
    domain_req = str(domain or "").strip()
    effect_req = str(effect or "").strip()
    safe_offset = max(0, min(int(offset), 10000))
    safe_limit = max(1, min(int(limit), 100))

    allowed = _allowed_actions(
        ctx,
        game_key=str(game_key or "").strip(),
        domain_filter=(domain_req,) if domain_req else (),
    )
    if effect_req:
        allowed = [a for a in allowed if a.effective_effect == effect_req]
    if q:
        words = q.split()
        allowed = [
            a for a in allowed
            if all(
                word in f"{a.name} {a.label} {a.domain} {a.instructions}".lower()
                for word in words
            )
        ]
    domain_counts: dict[str, int] = {}
    for item in allowed:
        domain_counts[item.domain] = domain_counts.get(item.domain, 0) + 1
    page = allowed[safe_offset : safe_offset + safe_limit]
    return {
        "ok": True,
        "total": len(allowed),
        "offset": safe_offset,
        "has_more": safe_offset + len(page) < len(allowed),
        "domains": dict(sorted(domain_counts.items())),
        "grant": ctx.grant.summary(),
        "capabilities": [
            {
                "name": item.name,
                "label": item.label,
                "domain": item.domain,
                "effect": item.effective_effect,
                "version": item.version,
                "instructions": item.instructions,
            }
            for item in page
        ],
    }


def describe_capability(
    ctx: McpExecutionContext,
    name: str,
    *,
    game_key: str = "",
) -> tuple[bool, dict[str, Any]]:
    """Describe one permitted capability (shared by MCP meta-tool and REST/CLI)."""

    target = str(name or "").strip()
    allowed = {a.name: a for a in _allowed_actions(ctx, game_key=str(game_key or "").strip())}
    action = allowed.get(target)
    if action is None:
        return False, {
            "ok": False,
            "error_code": "mcp_action_unavailable",
            "error": f"Capability not available: {target}",
        }
    desc = action.descriptor()
    desc["contract_digest"] = action.contract_digest
    return True, {"ok": True, "capability": desc}


async def invoke_capability(
    ctx: McpExecutionContext,
    action_name: str,
    arguments: dict[str, Any],
    *,
    game_key: str = "",
) -> tuple[bool, Any]:
    """Execute one permitted ActionRegistry capability (shared by MCP and REST/CLI).

    Returns ``(is_error, safe_payload)``.
    """

    ctx.registry.refresh_sources()
    action = ctx.registry.get(action_name)
    if action is None:
        return True, {
            "ok": False,
            "error_code": "mcp_action_not_found",
            "error": f"Unknown capability: {action_name}",
        }
    if _is_forbidden_action(action):
        return True, {
            "ok": False,
            "error_code": "mcp_action_forbidden",
            "error": f"Capability is not exposed to external MCP clients: {action.name}",
        }
    if _is_draft_session_action(action):
        return True, {
            "ok": False,
            "error_code": "mcp_session_draft_required",
            "error": "This action requires an in-app assistant draft session and cannot be called directly.",
        }
    if not isinstance(arguments, dict):
        return True, {
            "ok": False,
            "error_code": "mcp_invalid_arguments",
            "error": "arguments must be a JSON object",
        }
    arg_game_key = str(arguments.get("game_key") or "").strip() if isinstance(arguments.get("game_key"), str) else ""
    req_game_key = str(game_key or "").strip()
    if arg_game_key and req_game_key and arg_game_key != req_game_key:
        return True, {
            "ok": False,
            "error_code": "mcp_invalid_arguments",
            "error": "game_key in request scope does not match arguments.game_key",
        }
    effective_game = arg_game_key or req_game_key or str(ctx.default_game_key or "").strip()
    visible_rulesets = _scope_for_game(ctx, effective_game)
    if not visible_domain(action.domain, visible_rulesets):
        return True, {
            "ok": False,
            "error_code": "mcp_ruleset_scope_denied",
            "error": "Capability is not available for the active game scope",
        }
    if not ctx.grant.allows(action):
        return True, {
            "ok": False,
            "error_code": "mcp_scope_denied",
            "error": f"Current MCP token does not permit domain={action.domain} effect={action.effective_effect}",
            "domain": action.domain,
            "effect": action.effective_effect,
        }
    try:
        validated_args = validate_arguments(arguments, action.schema)
    except ValueError as exc:
        return True, {
            "ok": False,
            "error_code": "mcp_invalid_arguments",
            "error": str(exc),
        }

    owner = ctx.grant.owner_id
    try:
        if action.authorize is not None:
            permitted = await _invoke_callable(action.authorize, validated_args, owner)
            if permitted is False:
                raise PermissionError("Action authorization denied")

        if action.mutation and action.guard is not None:
            await _invoke_callable(action.guard, validated_args, owner)

        if action.mutation and action.prepare is not None:
            prepared = await _invoke_callable(action.prepare, validated_args, owner)
            if not isinstance(prepared, PreparedAction):
                raise ValueError("Invalid prepared application command")
            assessed_effect = str(prepared.assessment.effect)
            if (
                action.effective_effect in {"external", "destructive"}
                and assessed_effect != action.effective_effect
            ):
                raise ValueError("Prepared commands cannot downgrade external or destructive effects")
            if not ctx.grant.allows_effect(assessed_effect):
                raise PermissionError(
                    f"Prepared action escalated to effect={assessed_effect}, which is not permitted by this token"
                )
            slot_cm = (
                ctx.acquire_ai_slot()
                if ctx.acquire_ai_slot is not None and _uses_ai_slot(action, assessed_effect)
                else nullcontext()
            )
            async with slot_cm:
                if action.execute is not None:
                    exec_ctx = ActionExecutionContext(
                        plan_id=f"mcp-{secrets.token_hex(8)}",
                        state={},
                        persist=lambda _state: None,
                        check_access=lambda: None,
                    )
                    result = await _invoke_callable(
                        action.execute, deepcopy(prepared.payload), owner, exec_ctx,
                    )
                else:
                    result = await _invoke_callable(action.handler, validated_args, owner)
        else:
            slot_cm = (
                ctx.acquire_ai_slot()
                if ctx.acquire_ai_slot is not None and _uses_ai_slot(action)
                else nullcontext()
            )
            async with slot_cm:
                result = await _invoke_callable(action.handler, validated_args, owner)
    except (KeyError, ValueError, TypeError, PermissionError, RuntimeError, ActionExecutionStopped) as exc:
        err_payload: dict[str, Any] = {
            "ok": False,
            "error_code": getattr(exc, "code", "mcp_execution_failed"),
            "error": str(exc),
        }
        retry_after = getattr(exc, "retry_after", None)
        if isinstance(retry_after, int) and retry_after > 0:
            err_payload["retry_after"] = retry_after
        safe_err, _ = _bound_payload(err_payload, is_error=True)
        return True, safe_err

    is_err = isinstance(result, Mapping) and result.get("ok") is False
    safe, _ = _bound_payload(result, is_error=is_err)
    return is_err, safe


async def _handle_meta_tool(
    ctx: McpExecutionContext,
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    if name == "diceframe_search_capabilities":
        args = validate_arguments(arguments, _META_TOOLS[0]["inputSchema"])
        payload = search_capabilities(
            ctx,
            query=str(args.get("query") or ""),
            domain=str(args.get("domain") or ""),
            effect=str(args.get("effect") or ""),
            game_key=str(args.get("game_key") or ""),
            offset=int(args.get("offset") or 0),
            limit=int(args.get("limit") or 30),
        )
        return _json_tool_result(payload)

    if name == "diceframe_describe_capability":
        args = validate_arguments(arguments, _META_TOOLS[1]["inputSchema"])
        ok, payload = describe_capability(
            ctx,
            str(args["name"]),
            game_key=str(args.get("game_key") or ""),
        )
        return _json_tool_result(payload, is_error=not ok)

    if name == "diceframe_invoke_capability":
        args = validate_arguments(arguments, _META_TOOLS[2]["inputSchema"])
        is_err, payload = await invoke_capability(
            ctx,
            str(args["name"]),
            dict(args.get("arguments") or {}),
            game_key=str(args.get("game_key") or ""),
        )
        return _json_tool_result(payload, is_error=is_err)

    raise KeyError(name)


def _list_tools(ctx: McpExecutionContext) -> list[dict[str, Any]]:
    """Return progressive-disclosure meta-tools by default (zero token bloat).

    Direct tool schemas are only expanded when the client explicitly asks for
    specific ``?domains=...`` or ``?expand_tools=1`` / ``?all_tools=1``.
    """

    tools: list[dict[str, Any]] = [deepcopy(item) for item in _META_TOOLS]
    if ctx.expand_all_tools or ctx.requested_domains:
        allowed = _allowed_actions(ctx, domain_filter=ctx.requested_domains)
        tools.extend(_action_to_mcp_tool(action) for action in allowed)
    return tools


def _decode_resource_segment(raw: str, label: str) -> str:
    decoded = unquote(raw.strip("/")).strip()
    if not decoded or "\x00" in decoded or ".." in decoded or "/" in decoded or "\\" in decoded:
        raise ValueError(f"Invalid resource {label}")
    return decoded


async def _read_resource(ctx: McpExecutionContext, uri: str) -> dict[str, Any]:
    text = str(uri or "").strip()
    if text.startswith("diceframe://creator/"):
        project_id = _decode_resource_segment(text[len("diceframe://creator/"):], "project_id")
        is_err, payload = await invoke_capability(ctx, "creator_project_read", {"project_id": project_id})
    elif text.startswith("diceframe://games/"):
        game_key = _decode_resource_segment(text[len("diceframe://games/"):], "game_key")
        is_err, payload = await invoke_capability(ctx, "read_game", {"game_key": game_key}, game_key=game_key)
    elif text.startswith("diceframe://lorebooks/"):
        book_id = _decode_resource_segment(text[len("diceframe://lorebooks/"):], "book_id")
        is_err, payload = await invoke_capability(ctx, "export_lorebook", {"book_id": book_id})
    else:
        raise ValueError(f"Unsupported resource URI: {text}")
    if is_err:
        raise ValueError(json.dumps(payload, ensure_ascii=False))
    _, rendered = _bound_payload(payload)
    return {
        "contents": [{
            "uri": text,
            "mimeType": "application/json",
            "text": rendered,
        }],
    }


def _get_prompt(name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
    if name == "creator_pack_authoring":
        pid = str(arguments.get("project_id") or "").strip()
        if not pid:
            raise ValueError("project_id is required")
        return {
            "description": "Workflow for authoring and validating a DiceFrame content pack.",
            "messages": [{
                "role": "user",
                "content": {
                    "type": "text",
                    "text": (
                        f"Inspect DiceFrame Creator project `{pid}` using `creator_project_read` / "
                        "`creator_project_inspect`, apply targeted edits with `creator_project_patch_file` "
                        "using the pinned `expected_revision`, then run `creator_project_validate` "
                        "and `creator_project_compile` to verify zero errors."
                    ),
                },
            }],
        }
    if name == "lorebook_audit":
        bid = str(arguments.get("book_id") or "").strip()
        if not bid:
            raise ValueError("book_id is required")
        return {
            "description": "Audit lorebook entries and visibility boundaries.",
            "messages": [{
                "role": "user",
                "content": {
                    "type": "text",
                    "text": (
                        f"Read lorebook `{bid}` via `export_lorebook` and review entry keys, "
                        "duplicates, and GM-only vs party visibility rules before proposing changes."
                    ),
                },
            }],
        }
    if name == "game_session_brief":
        gk = str(arguments.get("game_key") or "").strip()
        if not gk:
            raise ValueError("game_key is required")
        return {
            "description": "Summarize authorized game state and available actions.",
            "messages": [{
                "role": "user",
                "content": {
                    "type": "text",
                    "text": (
                        f"Inspect game `{gk}` via `read_game`, `get_gameplay_status`, and "
                        "`get_ruleset_available_actions` to build an accurate session brief."
                    ),
                },
            }],
        }
    raise KeyError(name)


def _rpc_error(request_id: Any, code: int, message: str, *, http_status: int = 200) -> tuple[int, dict[str, Any]]:
    return http_status, {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _rpc_result(request_id: Any, result: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    return 200, {"jsonrpc": "2.0", "id": request_id, "result": result}


async def handle_mcp_request(
    ctx: McpExecutionContext,
    body: Any,
) -> tuple[int, dict[str, Any] | None]:
    """Handle one JSON-RPC 2.0 MCP message and return ``(http_status, json_body_or_None)``."""

    if not isinstance(body, dict):
        return _rpc_error(None, -32600, "Batch requests are not supported", http_status=400)
    request_id = body.get("id")
    if body.get("jsonrpc") != "2.0":
        return _rpc_error(request_id, -32600, "Invalid Request: jsonrpc must be '2.0'", http_status=400)
    method = str(body.get("method") or "")

    if method == "initialize":
        return _rpc_result(request_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": SERVER_INFO,
            "instructions": (
                "DiceFrame stateless MCP server backed by ActionRegistry. "
                "Start with diceframe_search_capabilities and diceframe_describe_capability "
                "to discover permitted actions on demand without bloating context, then call "
                "diceframe_invoke_capability (or pass ?domains=... to expand direct tools)."
            ),
        })

    if method.startswith("notifications/"):
        return 202, None

    if method == "ping":
        return _rpc_result(request_id, {})

    if method == "tools/list":
        return _rpc_result(request_id, {"tools": _list_tools(ctx)})

    if method == "tools/call":
        params = body.get("params")
        if not isinstance(params, dict):
            return _rpc_error(request_id, -32602, "Invalid params")
        name = str(params.get("name") or "")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return _rpc_error(request_id, -32602, "Tool arguments must be an object")
        if name in _META_TOOL_NAMES:
            try:
                result = await _handle_meta_tool(ctx, name, arguments)
            except ValueError as exc:
                return _rpc_result(
                    request_id,
                    _json_tool_result({"ok": False, "error_code": "mcp_invalid_arguments", "error": str(exc)}, is_error=True),
                )
            return _rpc_result(request_id, result)
        if ctx.registry.get(name) is None:
            ctx.registry.refresh_sources()
        if ctx.registry.get(name) is None:
            return _rpc_error(request_id, -32602, f"Unknown tool: {name}")
        is_err, payload = await invoke_capability(ctx, name, arguments)
        return _rpc_result(request_id, _json_tool_result(payload, is_error=is_err))

    if method == "resources/templates/list":
        return _rpc_result(request_id, {"resourceTemplates": [deepcopy(r) for r in _RESOURCE_TEMPLATES]})

    if method == "resources/list":
        return _rpc_result(request_id, {"resources": []})

    if method == "resources/read":
        params = body.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("uri"), str):
            return _rpc_error(request_id, -32602, "Resource uri is required")
        try:
            payload = await _read_resource(ctx, params["uri"])
        except ValueError as exc:
            return _rpc_error(request_id, -32602, str(exc))
        return _rpc_result(request_id, payload)

    if method == "prompts/list":
        return _rpc_result(request_id, {"prompts": [deepcopy(p) for p in _PROMPTS]})

    if method == "prompts/get":
        params = body.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _rpc_error(request_id, -32602, "Prompt name is required")
        prompt_args = params.get("arguments")
        if prompt_args is None:
            prompt_args = {}
        if not isinstance(prompt_args, dict):
            return _rpc_error(request_id, -32602, "Prompt arguments must be an object")
        try:
            payload = _get_prompt(params["name"], prompt_args)
        except KeyError:
            return _rpc_error(request_id, -32602, f"Unknown prompt: {params['name']}")
        except ValueError as exc:
            return _rpc_error(request_id, -32602, str(exc))
        return _rpc_result(request_id, payload)

    return _rpc_error(request_id, -32601, f"Method not found: {method}")


__all__ = [
    "MAX_TOOL_RESULT_CHARS",
    "McpExecutionContext",
    "PROTOCOL_VERSION",
    "SERVER_INFO",
    "describe_capability",
    "handle_mcp_request",
    "invoke_capability",
    "redact_mcp_payload",
    "search_capabilities",
]
