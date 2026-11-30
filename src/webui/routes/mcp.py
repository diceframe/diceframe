"""Read-only MCP surface for Creator projects over HTTP JSON-RPC.

External agents (dsh, Claude Code, any MCP client) can inspect and read a
project the authenticated author owns. Writes are deliberately absent: a
project edit must go through the in-app assistant, where the plan, approval
and undo contracts live. Adding a write tool here means designing those
contracts again for an unauthenticated-by-content client, so it is out of
scope until that design exists.

Transport: MCP "Streamable HTTP" request/response subset — POST one JSON-RPC
message, receive one JSON result. No SSE stream, no batch.
"""

from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.webui.errors import error_payload, jsonrpc_error
from src.webui.routes._common import _get_api

PROTOCOL_VERSION = '2025-06-18'


def _owner_id(request: web.Request) -> str:
    if not request.get('owner_authenticated') or not request.get('user_id'):
        raise web.HTTPUnauthorized()
    return str(request.get('user_id'))


SERVER_INFO = {'name': 'diceframe-creator', 'version': '1.0.0'}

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


def _error(request_id: Any, code: int, message: str, status: int = 200) -> web.Response:
    return web.json_response(jsonrpc_error(request_id, code, message), status=status)


def _result(request_id: Any, result: dict[str, Any]) -> web.Response:
    return web.json_response({'jsonrpc': '2.0', 'id': request_id, 'result': result})


def _call(api: Any, owner: str, name: str, arguments: dict[str, Any]) -> Any:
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


async def api_mcp(request: web.Request) -> web.Response:
    try:
        owner = _owner_id(request)
    except web.HTTPUnauthorized:
        return web.json_response(error_payload('webui.routes.mcp.auth_required'), status=401)
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        return _error(None, -32700, 'Parse error', status=400)
    if not isinstance(body, dict):
        return _error(None, -32600, 'Batch requests are not supported', status=400)
    request_id = body.get('id')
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
            payload = _call(_get_api(request), owner, name, arguments)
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


async def _method_not_allowed(_request: web.Request) -> web.Response:
    return web.Response(status=405)


def register_mcp(app: web.Application) -> None:
    app.router.add_post('/api/mcp', api_mcp)
    # The streamable transport may probe GET for an SSE stream; this server
    # answers with request/response only, so GET is explicitly unsupported.
    app.router.add_get('/api/mcp', _method_not_allowed)