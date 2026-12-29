"""External AI capability routes: stateless MCP JSON-RPC, thin REST/CLI, SKILL.md, and scoped tokens.

Dual thin-shell surface backed by the same ``ActionRegistry`` and ``McpTokenStore``:
- ``POST /api/mcp``: stateless progressive-disclosure MCP ``2025-06-18`` JSON-RPC
  (for Claude Desktop, Cursor, Cherry Studio, remote non-shell clients).
- ``GET /api/mcp/capabilities``, ``GET /api/mcp/capabilities/{name}``,
  ``POST /api/mcp/capabilities/{name}/invoke``, ``GET /api/mcp/skill``:
  lightweight REST / CLI + ``SKILL.md`` surface (for Claude Code, Codex, scripts).
- ``GET/POST /api/mcp/tokens``, ``DELETE /api/mcp/tokens/{token_id}``:
  owner-only scoped token lifecycle (explicitly forbids ``dfmcp_`` tokens).

When mounted on a minimal API object without ``application_actions`` (legacy unit
tests), ``POST /api/mcp`` preserves the exact original 4-tool read-only creator
behavior.
"""

from __future__ import annotations

import ipaddress
import json
import shlex
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from src.mcp.protocol import (
    McpExecutionContext,
    PROTOCOL_VERSION,
    describe_capability,
    handle_mcp_request,
    invoke_capability,
    search_capabilities,
)
from src.mcp.skill import render_skill_markdown
from src.mcp.tokens import (
    FORBIDDEN_MCP_ACTIONS,
    FORBIDDEN_MCP_DOMAINS,
    McpTokenGrant,
    normalize_domains,
    readonly_session_grant,
)
from src.webui.abuse_guard import ABUSE_GUARD_KEY
from src.webui.access_control import MCP_TOKEN_GRANT_KEY, MCP_TOKENS_KEY, SEAT_TOKEN_HEADER
from src.webui.errors import error_payload, jsonrpc_error
from src.webui.first_run_setup import PROXY_HEADERS
from src.webui.routes._common import _get_api, _require_confirmed_request, is_owner_or_local_host
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY

SERVER_INFO = {'name': 'diceframe-creator', 'version': '1.0.0'}
MAX_MCP_REQUEST_BYTES = 1024 * 1024
_DEFAULT_MCP_HOST = '127.0.0.1:18000'
_LOOPBACK_HOSTNAMES = frozenset({'localhost', '127.0.0.1', '::1'})
_UNSAFE_HOST_CHARS = frozenset('\r\n\t /\\@?#"\'`$&|;<>()[]{}')

_INSPECT_SCHEMA = {
    'type': 'object',
    'properties': {
        'project_id': {'type': 'string', 'minLength': 1, 'maxLength': 64},
        'offset': {'type': 'integer', 'minimum': 0, 'maximum': 2048},
    },
    'required': ['project_id'],
    'additionalProperties': False,
}

TOOLS: tuple[dict[str, Any], ...] = (
    {
        'name': 'creator_project_list',
        'description': "List the authenticated author's Creator Studio projects.",
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'creator_project_inspect',
        'description': 'Inspect one project revision and its paginated file index (no source text).',
        'inputSchema': _INSPECT_SCHEMA,
    },
    {
        'name': 'creator_project_read_file',
        'description': 'Read an exact Unicode range of one manuscript file at a pinned revision.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'project_id': {'type': 'string', 'minLength': 1, 'maxLength': 64},
                'path': {'type': 'string', 'minLength': 1, 'maxLength': 240},
                'expected_revision': {'type': 'integer', 'minimum': 0},
                'offset': {'type': 'integer', 'minimum': 0, 'maximum': 262144},
                'max_chars': {'type': 'integer', 'minimum': 1, 'maximum': 2800},
            },
            'required': ['project_id', 'path', 'expected_revision'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'creator_project_compile',
        'description': 'Compile manuscript sources and report artifacts, references, errors and warnings.',
        'inputSchema': _INSPECT_SCHEMA,
    },
)

_TOOL_NAMES = frozenset(tool['name'] for tool in TOOLS)


class _PayloadTooLargeError(Exception):
    """Raised when an MCP HTTP request body exceeds MAX_MCP_REQUEST_BYTES."""


def _is_loopback_remote(remote: str | None) -> bool:
    raw = str(remote or '').strip().lower()
    if not raw:
        return False
    if raw == 'localhost':
        return True
    try:
        addr = ipaddress.ip_address(raw.split('%', 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped.is_loopback
    return addr.is_loopback


def _parse_valid_host(raw_host: str | None) -> tuple[str, int | None] | None:
    host = str(raw_host or '').strip()
    if not host:
        return None
    # Allow bracketed IPv6 literals ([::1]:18000) while rejecting all other unsafe characters.
    if any(ch in _UNSAFE_HOST_CHARS and ch not in '[]' for ch in host):
        return None
    if ('[' in host or ']' in host) and not host.startswith('['):
        return None
    try:
        parsed = urlsplit(f'http://{host}')
    except ValueError:
        return None
    if parsed.netloc != host or parsed.username is not None or parsed.password is not None:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    hostname = str(parsed.hostname or '').strip().lower()
    if not hostname:
        return None
    return hostname, port


def _is_loopback_host(request: web.Request) -> bool:
    parsed = _parse_valid_host(request.host)
    if parsed is None:
        return False
    hostname, _ = parsed
    if hostname in _LOOPBACK_HOSTNAMES:
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _parse_clean_origin(raw_origin: str | None) -> tuple[str, str, int] | None:
    origin = str(raw_origin or '').strip().rstrip('/')
    if not origin:
        return None
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in {'http', 'https'} or not parsed.netloc:
        return None
    if parsed.path or parsed.query or parsed.fragment:
        return None
    host_info = _parse_valid_host(parsed.netloc)
    if host_info is None:
        return None
    hostname, port = host_info
    effective_port = port if port is not None else (443 if scheme == 'https' else 80)
    return scheme, hostname, effective_port


def _is_allowed_mcp_origin(request: web.Request, raw_origin: str) -> bool:
    origin_text = str(raw_origin or '').strip().rstrip('/')
    parsed_origin = _parse_clean_origin(origin_text)
    if parsed_origin is None:
        return False
    cors_origins = request.app.get('cors_origins', frozenset())
    if origin_text in cors_origins:
        return True
    for configured in cors_origins:
        if _parse_clean_origin(configured) == parsed_origin:
            return True
    req_scheme = str(request.scheme or 'http').lower()
    req_host_info = _parse_valid_host(request.host)
    if req_host_info is not None:
        req_hostname, req_port = req_host_info
        req_effective_port = req_port if req_port is not None else (443 if req_scheme == 'https' else 80)
        if parsed_origin == (req_scheme, req_hostname, req_effective_port):
            return True
    cfg = request.app.get('config_state')
    if isinstance(cfg, dict):
        public_origin = _parse_clean_origin(cfg.get('public_base_url'))
        if public_origin is not None and parsed_origin == public_origin:
            return True
    return False


def _has_proxy_headers(request: web.Request) -> bool:
    return any(bool(request.headers.get(header)) for header in PROXY_HEADERS)


def _check_mcp_origin_and_host(request: web.Request) -> web.Response | None:
    """Enforce Origin and loopback Host checks to prevent cross-origin & DNS Rebinding attacks."""
    if not request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False) and _is_loopback_remote(request.remote):
        if _has_proxy_headers(request) or not _is_loopback_host(request):
            return web.json_response(
                error_payload('webui.routes.mcp.origin_forbidden'),
                status=403,
            )
    raw_origin = request.headers.get('Origin')
    if raw_origin is not None and str(raw_origin).strip():
        if not _is_allowed_mcp_origin(request, str(raw_origin)):
            return web.json_response(
                error_payload('webui.routes.mcp.origin_forbidden'),
                status=403,
            )
    return None


def _is_share_or_delegate_request(request: web.Request) -> bool:
    return bool(
        request.get('player_preview')
        or request.get('bot_authenticated')
        or request.headers.get('X-Bot-Token')
        or request.headers.get(SEAT_TOKEN_HEADER)
        or request.get('seat_token_uid')
        or request.query.get('user')
        or str(request.query.get('share') or '').strip().lower() in {'1', 'true', 'yes'}
    )


async def _read_json_body(
    request: web.Request,
    *,
    max_bytes: int = MAX_MCP_REQUEST_BYTES,
    allow_empty: bool = False,
) -> Any:
    content_length = request.content_length
    if content_length is not None and content_length > max_bytes:
        raise _PayloadTooLargeError()
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.content.iter_chunked(65536):
        total += len(chunk)
        if total > max_bytes:
            raise _PayloadTooLargeError()
        chunks.append(chunk)
    raw = b''.join(chunks)
    if not raw.strip():
        if allow_empty:
            return {}
        raise ValueError('Empty JSON body')
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise ValueError('Request body must be valid UTF-8') from exc
    return json.loads(text)


def _owner_id(request: web.Request) -> str:
    grant = request.get(MCP_TOKEN_GRANT_KEY)
    if grant is not None:
        if not grant.owner_id:
            raise web.HTTPUnauthorized()
        return grant.owner_id
    if not request.get('owner_authenticated') or not request.get('user_id'):
        raise web.HTTPUnauthorized()
    return str(request.get('user_id'))


def _management_owner_id(request: web.Request) -> str:
    """Resolve owner identity for token management; strictly rejects scoped dfmcp_ tokens."""
    if request.get(MCP_TOKEN_GRANT_KEY) is not None:
        raise web.HTTPForbidden()
    if _is_share_or_delegate_request(request):
        raise web.HTTPForbidden()
    if request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False):
        if not request.get('owner_authenticated', False):
            raise web.HTTPUnauthorized()
        if not is_owner_or_local_host(request):
            raise web.HTTPForbidden()
    else:
        if not is_owner_or_local_host(request):
            raise web.HTTPForbidden()
        if not _is_loopback_remote(request.remote) or not _is_loopback_host(request) or _has_proxy_headers(request):
            raise web.HTTPForbidden()
    uid = str(request.get('user_id') or '').strip()
    if not uid:
        raise web.HTTPUnauthorized()
    return uid


def _parse_bool_flag(raw: Any) -> bool:
    return str(raw or '').strip().lower() in {'1', 'true', 'yes', 'on'}


def _parse_strict_bool(body: dict[str, Any], key: str) -> bool:
    val = body.get(key)
    if val is None:
        return False
    if type(val) is not bool:
        raise ValueError(f'{key} must be a boolean')
    return val


def _parse_expires_in_hours(raw: Any) -> int | None:
    if raw in (None, ''):
        return None
    if type(raw) is int:
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    raise ValueError('expires_in_hours must be an integer')


def _request_origin(request: web.Request) -> str:
    cfg = request.app.get('config_state')
    if isinstance(cfg, dict):
        public_url = str(cfg.get('public_base_url') or '').strip().rstrip('/')
        if _parse_clean_origin(public_url) is not None:
            return public_url
    scheme = str(request.scheme or 'http').lower()
    if scheme not in {'http', 'https'}:
        scheme = 'http'
    raw_host = str(request.host or '').strip()
    host = raw_host if _parse_valid_host(raw_host) is not None else _DEFAULT_MCP_HOST
    return f'{scheme}://{host}'


def _build_execution_context(request: web.Request, api: Any, owner: str) -> McpExecutionContext:
    grant: McpTokenGrant = request.get(MCP_TOKEN_GRANT_KEY) or readonly_session_grant(owner)
    raw_domains = str(request.query.get('domains') or '').strip()
    requested_domains: tuple[str, ...] = ()
    if raw_domains:
        requested_domains = normalize_domains([part.strip() for part in raw_domains.split(',') if part.strip()])
    default_game_key = str(request.query.get('game_key') or '').strip()
    expand_all = _parse_bool_flag(request.query.get('expand_tools')) or _parse_bool_flag(request.query.get('all_tools'))
    resolver = getattr(api, 'visible_ruleset_domains', None)
    if not callable(resolver):
        resolver = lambda _owner, _ctx: frozenset()  # noqa: E731
    abuse_guard = request.app.get(ABUSE_GUARD_KEY)
    acquire_ai_slot = abuse_guard.acquire_ai_slot if abuse_guard is not None else None
    return McpExecutionContext(
        registry=api.application_actions,
        grant=grant,
        visible_ruleset_domains=resolver,
        requested_domains=requested_domains,
        default_game_key=default_game_key,
        expand_all_tools=expand_all,
        acquire_ai_slot=acquire_ai_slot,
    )


def _error(request_id: Any, code: int, message: str, status: int = 200) -> web.Response:
    return web.json_response(jsonrpc_error(request_id, code, message), status=status)


def _result(request_id: Any, result: dict[str, Any]) -> web.Response:
    return web.json_response({'jsonrpc': '2.0', 'id': request_id, 'result': result})


def _legacy_call(api: Any, owner: str, name: str, arguments: dict[str, Any]) -> Any:
    if name == 'creator_project_list':
        return api.list_creator_projects(owner)
    if name == 'creator_project_inspect':
        return api.inspect_creator_project(
            owner, str(arguments['project_id']), offset=int(arguments.get('offset') or 0),
            manuscript_only=True,
        )
    if name == 'creator_project_read_file':
        return api.read_creator_project_file(
            owner, str(arguments['project_id']),
            expected_revision=int(arguments['expected_revision']),
            path=str(arguments['path']),
            offset=int(arguments.get('offset') or 0),
            max_chars=arguments.get('max_chars'),
            manuscript_only=True,
        )
    if name == 'creator_project_compile':
        return api.compile_creator_project(owner, str(arguments['project_id']))
    raise KeyError(name)


async def _handle_legacy_mcp(api: Any, owner: str, body: Any) -> web.Response:
    if not isinstance(body, dict):
        return _error(None, -32600, 'Batch requests are not supported', status=400)
    request_id = body.get('id')
    if body.get('jsonrpc') != '2.0':
        return _error(request_id, -32600, "Invalid Request: jsonrpc must be '2.0'", status=400)
    method = str(body.get('method') or '')
    if method == 'initialize':
        return _result(request_id, {
            'protocolVersion': PROTOCOL_VERSION,
            'capabilities': {'tools': {'listChanged': False}},
            'serverInfo': SERVER_INFO,
            'instructions': 'Read-only Creator project tools. Manuscript edits stay in the DiceFrame app.',
        })
    if method.startswith('notifications/'):
        return web.Response(status=202)
    if method == 'ping':
        return _result(request_id, {})
    if method == 'tools/list':
        return _result(request_id, {'tools': list(TOOLS)})
    if method == 'tools/call':
        params = body.get('params')
        if not isinstance(params, dict):
            return _error(request_id, -32602, 'Invalid params')
        name = str(params.get('name') or '')
        arguments = params.get('arguments') or {}
        if name not in _TOOL_NAMES:
            return _error(request_id, -32602, f'Unknown tool: {name}')
        if not isinstance(arguments, dict):
            return _error(request_id, -32602, 'Tool arguments must be an object')
        try:
            payload = _legacy_call(api, owner, name, arguments)
        except KeyError:
            return _result(request_id, {
                'content': [{'type': 'text', 'text': 'Project not found'}], 'isError': True,
            })
        except (TypeError, ValueError, PermissionError) as exc:
            return _result(request_id, {
                'content': [{'type': 'text', 'text': str(exc)}], 'isError': True,
            })
        return _result(request_id, {
            'content': [{'type': 'text', 'text': json.dumps(payload, ensure_ascii=False)}],
            'isError': False,
        })
    return _error(request_id, -32601, f'Method not found: {method}')


async def api_mcp(request: web.Request) -> web.Response:
    if denied := _check_mcp_origin_and_host(request):
        return denied
    try:
        owner = _owner_id(request)
    except web.HTTPUnauthorized:
        return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    try:
        body = await _read_json_body(request, max_bytes=MAX_MCP_REQUEST_BYTES)
    except _PayloadTooLargeError:
        return _error(None, -32600, 'Request payload too large', status=413)
    except (json.JSONDecodeError, ValueError):
        return _error(None, -32700, 'Parse error', status=400)

    api = _get_api(request)
    if getattr(api, 'application_actions', None) is None:
        return await _handle_legacy_mcp(api, owner, body)

    try:
        ctx = _build_execution_context(request, api, owner)
    except ValueError as exc:
        return _error(body.get('id') if isinstance(body, dict) else None, -32602, str(exc), status=400)

    status, payload = await handle_mcp_request(ctx, body)
    if payload is None:
        return web.Response(status=status)
    return web.json_response(payload, status=status)


async def api_mcp_capabilities_search(request: web.Request) -> web.Response:
    if denied := _check_mcp_origin_and_host(request):
        return denied
    try:
        owner = _owner_id(request)
    except web.HTTPUnauthorized:
        return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    api = _get_api(request)
    if getattr(api, 'application_actions', None) is None:
        return web.json_response(error_payload('webui.routes.mcp.registry_unavailable'), status=503)
    try:
        ctx = _build_execution_context(request, api, owner)
        offset = int(request.query.get('offset') or 0)
        limit = int(request.query.get('limit') or 30)
    except ValueError:
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)
    payload = search_capabilities(
        ctx,
        query=str(request.query.get('query') or ''),
        domain=str(request.query.get('domain') or ''),
        effect=str(request.query.get('effect') or ''),
        game_key=str(request.query.get('game_key') or ''),
        offset=offset,
        limit=limit,
    )
    return web.json_response(payload, headers={'Cache-Control': 'no-store'})


async def api_mcp_capability_describe(request: web.Request) -> web.Response:
    if denied := _check_mcp_origin_and_host(request):
        return denied
    try:
        owner = _owner_id(request)
    except web.HTTPUnauthorized:
        return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    api = _get_api(request)
    if getattr(api, 'application_actions', None) is None:
        return web.json_response(error_payload('webui.routes.mcp.registry_unavailable'), status=503)
    try:
        ctx = _build_execution_context(request, api, owner)
    except ValueError:
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)
    name = str(request.match_info.get('name') or '').strip()
    ok, payload = describe_capability(ctx, name, game_key=str(request.query.get('game_key') or ''))
    return web.json_response(payload, status=200 if ok else 404, headers={'Cache-Control': 'no-store'})


async def api_mcp_capability_invoke(request: web.Request) -> web.Response:
    if denied := _check_mcp_origin_and_host(request):
        return denied
    try:
        owner = _owner_id(request)
    except web.HTTPUnauthorized:
        return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    api = _get_api(request)
    if getattr(api, 'application_actions', None) is None:
        return web.json_response(error_payload('webui.routes.mcp.registry_unavailable'), status=503)
    try:
        body = await _read_json_body(request, max_bytes=MAX_MCP_REQUEST_BYTES, allow_empty=True)
    except _PayloadTooLargeError:
        return web.json_response(error_payload('webui.routes.mcp.payload_too_large'), status=413)
    except (json.JSONDecodeError, ValueError):
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)
    if not isinstance(body, dict):
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)
    arguments = body.get('arguments')
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)
    game_key = str(body.get('game_key') or request.query.get('game_key') or '').strip()
    try:
        ctx = _build_execution_context(request, api, owner)
    except ValueError:
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)
    name = str(request.match_info.get('name') or '').strip()
    is_err, payload = await invoke_capability(ctx, name, arguments, game_key=game_key)
    status = 200
    headers: dict[str, str] = {'Cache-Control': 'no-store'}
    if is_err and isinstance(payload, dict):
        code = str(payload.get('error_code') or '')
        if code in {'mcp_scope_denied', 'mcp_ruleset_scope_denied', 'mcp_action_forbidden'}:
            status = 403
        elif code == 'mcp_action_not_found':
            status = 404
        elif code in {'mcp_invalid_arguments', 'mcp_session_draft_required'}:
            status = 400
        elif code == 'mcp_ai_concurrency_limited':
            status = 429
            retry_after = payload.get('retry_after')
            if isinstance(retry_after, int) and retry_after > 0:
                headers['Retry-After'] = str(retry_after)
    return web.json_response(payload, status=status, headers=headers)


async def api_mcp_skill(request: web.Request) -> web.Response:
    if denied := _check_mcp_origin_and_host(request):
        return denied
    owner = ''
    try:
        owner = _owner_id(request)
    except web.HTTPUnauthorized:
        if (
            is_owner_or_local_host(request)
            and not _is_share_or_delegate_request(request)
            and _is_loopback_remote(request.remote)
            and _is_loopback_host(request)
            and not _has_proxy_headers(request)
            and request.get('user_id')
        ):
            owner = str(request.get('user_id'))
        else:
            return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    api = _get_api(request)
    if getattr(api, 'application_actions', None) is None:
        return web.json_response(error_payload('webui.routes.mcp.registry_unavailable'), status=503)
    try:
        ctx = _build_execution_context(request, api, owner)
    except ValueError:
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)
    catalog = search_capabilities(ctx, game_key=str(request.query.get('game_key') or ''), limit=1)
    markdown = render_skill_markdown(
        base_url=_request_origin(request),
        domains=catalog.get('domains') or {},
        grant_summary=ctx.grant.summary(),
    )
    return web.Response(
        text=markdown,
        content_type='text/markdown',
        charset='utf-8',
        headers={'Cache-Control': 'no-store'},
    )


def _client_config_snippets(origin: str) -> dict[str, Any]:
    mcp_url = f'{origin}/api/mcp'
    quoted_origin = shlex.quote(origin)
    return {
        'http_mcp': {
            'mcpServers': {
                'diceframe': {
                    'type': 'http',
                    'url': mcp_url,
                    'headers': {'Authorization': 'Bearer <YOUR_DFMCP_TOKEN>'},
                },
            },
        },
        'stdio_bridge': {
            'mcpServers': {
                'diceframe': {
                    'command': 'python',
                    'args': ['-m', 'src.mcp.stdio_bridge', '--url', mcp_url],
                    'env': {'DICEFRAME_MCP_TOKEN': '<YOUR_DFMCP_TOKEN>'},
                },
            },
        },
        'cli_and_skill': {
            'env': {
                'DICEFRAME_URL': origin,
                'DICEFRAME_MCP_TOKEN': '<YOUR_DFMCP_TOKEN>',
            },
            'fetch_skill_command': f'python -m src.mcp.cli --url {quoted_origin} skill --out SKILL.md',
            'search_command': f'python -m src.mcp.cli --url {quoted_origin} search --domain creator',
        },
    }


async def api_mcp_tokens_list(request: web.Request) -> web.Response:
    if denied := _check_mcp_origin_and_host(request):
        return denied
    try:
        owner = _management_owner_id(request)
    except web.HTTPForbidden:
        return web.json_response(error_payload('webui.routes.mcp.token_management_forbidden'), status=403)
    except web.HTTPUnauthorized:
        return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    store = request.app.get(MCP_TOKENS_KEY)
    if store is None:
        return web.json_response(error_payload('webui.routes.mcp.token_store_unavailable'), status=503)

    api = _get_api(request)
    available_domains: list[str] = []
    registry = getattr(api, 'application_actions', None)
    if registry is not None:
        registry.refresh_sources()
        available_domains = sorted({
            action.domain
            for action in registry.values()
            if not action.uses_draft
            and not getattr(action, 'creates_draft', False)
            and action.domain not in FORBIDDEN_MCP_DOMAINS
            and action.name not in FORBIDDEN_MCP_ACTIONS
        })

    origin = _request_origin(request)
    return web.json_response(
        {
            'ok': True,
            'tokens': store.entries(owner_id=owner),
            'available_domains': available_domains,
            'endpoint': '/api/mcp',
            'skill_endpoint': '/api/mcp/skill',
            'capabilities_endpoint': '/api/mcp/capabilities',
            'client_configs': _client_config_snippets(origin),
        },
        headers={'Cache-Control': 'no-store'},
    )


async def api_mcp_tokens_create(request: web.Request) -> web.Response:
    if denied := _check_mcp_origin_and_host(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        owner = _management_owner_id(request)
    except web.HTTPForbidden:
        return web.json_response(error_payload('webui.routes.mcp.token_management_forbidden'), status=403)
    except web.HTTPUnauthorized:
        return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    store = request.app.get(MCP_TOKENS_KEY)
    if store is None:
        return web.json_response(error_payload('webui.routes.mcp.token_store_unavailable'), status=503)
    try:
        body = await _read_json_body(request, max_bytes=MAX_MCP_REQUEST_BYTES)
    except _PayloadTooLargeError:
        return web.json_response(error_payload('webui.routes.mcp.payload_too_large'), status=413)
    except (json.JSONDecodeError, ValueError):
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)
    if not isinstance(body, dict):
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)

    try:
        raw_label = body.get('label')
        if raw_label is not None and not isinstance(raw_label, str):
            raise ValueError('label must be a string')
        raw_domains = body.get('domains')
        if raw_domains is not None and not isinstance(raw_domains, list):
            raise ValueError('domains must be a list')
        expires_in_hours = _parse_expires_in_hours(body.get('expires_in_hours'))
        raw_token, meta = store.issue(
            owner_id=owner,
            label=raw_label or '',
            domains=raw_domains or (),
            allow_write=_parse_strict_bool(body, 'allow_write'),
            allow_disclosure=_parse_strict_bool(body, 'allow_disclosure'),
            allow_external=_parse_strict_bool(body, 'allow_external'),
            allow_destructive=_parse_strict_bool(body, 'allow_destructive'),
            expires_in_hours=expires_in_hours,
        )
    except (TypeError, ValueError):
        return web.json_response(error_payload('webui.routes.mcp.token_request_invalid'), status=400)

    return web.json_response(
        {
            'ok': True,
            'token': raw_token,
            'entry': meta,
            'client_configs': _client_config_snippets(_request_origin(request)),
        },
        status=201,
        headers={'Cache-Control': 'no-store'},
    )


async def api_mcp_tokens_delete(request: web.Request) -> web.Response:
    if denied := _check_mcp_origin_and_host(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    try:
        owner = _management_owner_id(request)
    except web.HTTPForbidden:
        return web.json_response(error_payload('webui.routes.mcp.token_management_forbidden'), status=403)
    except web.HTTPUnauthorized:
        return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    store = request.app.get(MCP_TOKENS_KEY)
    if store is None:
        return web.json_response(error_payload('webui.routes.mcp.token_store_unavailable'), status=503)
    token_id = str(request.match_info.get('token_id') or '').strip()
    if not store.revoke(token_id, owner_id=owner):
        return web.json_response(error_payload('webui.routes.mcp.token_not_found'), status=404)
    return web.json_response({'ok': True}, headers={'Cache-Control': 'no-store'})


async def _method_not_allowed(_request: web.Request) -> web.Response:
    return web.Response(status=405)


def register_mcp(app: web.Application) -> None:
    app.router.add_post('/api/mcp', api_mcp)
    # The streamable transport may probe GET for an SSE stream; this server
    # answers with stateless request/response only, so GET is explicitly unsupported.
    app.router.add_get('/api/mcp', _method_not_allowed)
    app.router.add_get('/api/mcp/capabilities', api_mcp_capabilities_search)
    app.router.add_get('/api/mcp/capabilities/{name}', api_mcp_capability_describe)
    app.router.add_post('/api/mcp/capabilities/{name}/invoke', api_mcp_capability_invoke)
    app.router.add_get('/api/mcp/skill', api_mcp_skill)
    app.router.add_get('/api/mcp/tokens', api_mcp_tokens_list)
    app.router.add_post('/api/mcp/tokens', api_mcp_tokens_create)
    app.router.add_delete('/api/mcp/tokens/{token_id}', api_mcp_tokens_delete)
