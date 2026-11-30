"""Read-only MCP surface: protocol shape, tool list, ownership and errors."""
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.webui.routes.mcp import register_mcp


class FakeCreatorApi:
    def __init__(self):
        self.calls = []

    def list_creator_projects(self, owner_id):
        return {"ok": True, "owner": owner_id, "projects": [{"id": "project-harbor", "name": "Harbor"}]}

    def inspect_creator_project(self, owner_id, project_id, *, offset=0, expected_revision=None,
                                manuscript_only=False):
        self.calls.append(('inspect', manuscript_only))
        return {"ok": True, "owner": owner_id, "project": {"id": project_id, "revision": 2, "offset": offset}}

    def read_creator_project_file(self, owner_id, project_id, *, expected_revision, path, offset=0,
                                  max_chars=None, manuscript_only=False):
        self.calls.append(('read_file', manuscript_only))
        return {"ok": True, "owner": owner_id, "project_id": project_id, "path": path,
                "revision": expected_revision, "content": "雨在铁皮棚上砸出闷响。"}

    def compile_creator_project(self, owner_id, project_id):
        return {"ok": True, "owner": owner_id, "project_id": project_id,
                "reference_counts": {"npc": 1}}


def build_app(authenticated=True):
    @web.middleware
    async def identity(request, handler):
        request['owner_authenticated'] = authenticated
        request['user_id'] = 'alice' if authenticated else ''
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app['api'] = FakeCreatorApi()
    register_mcp(app)
    return app


async def rpc(client, payload):
    response = await client.post('/api/mcp', json=payload)
    return response, await response.json()


@pytest.mark.asyncio
async def test_initialize_and_tool_list_are_read_only():
    async with TestClient(TestServer(build_app())) as client:
        response, body = await rpc(client, {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize'})
        assert response.status == 200
        assert body['result']['serverInfo']['name'] == 'diceframe-creator'
        assert 'tools' in body['result']['capabilities']

        _, listed = await rpc(client, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
        names = {tool['name'] for tool in listed['result']['tools']}
        assert names == {
            'creator_project_list', 'creator_project_inspect',
            'creator_project_read_file', 'creator_project_compile',
        }
        # 写入类工具不得出现在外部 agent 的面上。
        assert not names & {'creator_manuscript_patch', 'creator_manuscript_create', 'creator_project_update'}


@pytest.mark.asyncio
async def test_tool_calls_are_owner_scoped_and_return_json_text():
    async with TestClient(TestServer(build_app())) as client:
        _, listed = await rpc(client, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
            'name': 'creator_project_compile', 'arguments': {'project_id': 'project-harbor'}}})
        assert listed['result']['isError'] is False
        payload = json.loads(listed['result']['content'][0]['text'])
        assert payload['owner'] == 'alice' and payload['reference_counts'] == {'npc': 1}

        _, read = await rpc(client, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
            'name': 'creator_project_read_file',
            'arguments': {'project_id': 'project-harbor', 'path': 'manuscript/01.md', 'expected_revision': 2}}})
        assert '雨在铁皮棚上' in json.loads(read['result']['content'][0]['text'])['content']

        await rpc(client, {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {
            'name': 'creator_project_inspect', 'arguments': {'project_id': 'project-harbor'}}})
        # MCP 的读取面必须带上稿件范围策略（路径限制 + 内容脱敏）。
        calls = client.server.app['api'].calls
        assert ('read_file', True) in calls and ('inspect', True) in calls


@pytest.mark.asyncio
async def test_unknown_tools_methods_and_batches_are_rejected():
    async with TestClient(TestServer(build_app())) as client:
        _, unknown_tool = await rpc(client, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
            'name': 'creator_project_update', 'arguments': {}}})
        assert unknown_tool['error']['code'] == -32602

        _, unknown_method = await rpc(client, {'jsonrpc': '2.0', 'id': 2, 'method': 'sampling/createMessage'})
        assert unknown_method['error']['code'] == -32601

        response, batch = await rpc(client, [{'jsonrpc': '2.0', 'id': 3, 'method': 'ping'}])
        assert response.status == 400 and batch['error']['code'] == -32600


@pytest.mark.asyncio
async def test_unauthenticated_and_get_are_not_served():
    async with TestClient(TestServer(build_app(authenticated=False))) as client:
        response = await client.post('/api/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
        assert response.status == 401
    async with TestClient(TestServer(build_app())) as client:
        response = await client.get('/api/mcp')
        assert response.status == 405