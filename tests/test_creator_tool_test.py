"""Tool-test executes author code only through an injected sandbox backend."""
from __future__ import annotations

import json
import time

import pytest

from src.creator.tool_test import PROBE_FILENAME, run_project_tool_test, run_tool_test
from src.creator.worker import WorkerError, run_worker

PROJECT_PLUGIN = json.dumps({
    'schema_version': 1, 'id': 'echo-tool', 'name': 'Echo tool',
    'plugin_type': 'tool', 'entrypoint': ['{python}', 'tool_plugin.py'],
})

TOOL_PLUGIN = '''
import json, sys, time
for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if method == "initialize":
        result = {"protocol_version": 1, "tools": [{"name": "echo", "title": "Echo",
                  "description": "", "input_schema": {"type": "object"}}]}
    elif method == "tool.call":
        if request["params"]["name"] != "echo":
            print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                              "error": {"code": -32000, "message": "工具不存在"}}), flush=True)
            continue
        if request["params"]["arguments"].get("sleep"):
            time.sleep(request["params"]["arguments"]["sleep"])
        result = {"echo": request["params"]["arguments"]}
    else:
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                          "error": {"code": -32000, "message": "unsupported"}}), flush=True)
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
'''


def project(files=None, *, revision=1):
    return {'id': 'project-test', 'revision': revision,
            'files': files if files is not None else {
                'plugin.json': PROJECT_PLUGIN, 'tool_plugin.py': TOOL_PLUGIN}}


async def local_backend(command, *, project_root, cwd, policy, env):
    # Test-only stand-in for an isolation backend: it really runs the probe.
    result = await run_worker(command, project_root=project_root, cwd=cwd, policy=policy,
                              source_trust='trusted')
    return {**result, 'sandbox': True}


@pytest.mark.asyncio
async def test_tool_test_fails_closed_without_an_isolation_backend(tmp_path):
    with pytest.raises(WorkerError, match='isolated deployment backend'):
        await run_tool_test(project(), project_id='project-test', tool='echo',
                            arguments={}, sandbox_backend=None, base_dir=tmp_path)


@pytest.mark.asyncio
async def test_tool_test_requires_a_tool_plugin(tmp_path):
    files = {'plugin.json': json.dumps({
        'schema_version': 1, 'id': 'pack', 'name': 'Pack',
        'plugin_type': 'content-pack', 'entrypoint': ['{python}', 'tool_plugin.py']})}
    with pytest.raises(ValueError, match='tool 插件'):
        await run_tool_test(project(files), project_id='project-test', tool='echo',
                            arguments={}, sandbox_backend=local_backend, base_dir=tmp_path)


@pytest.mark.parametrize('tool,arguments,message', [
    ('', {}, '工具名'),
    ('echo', 'not-an-object', 'JSON 对象'),
    ('echo', {'blob': 'x' * 5000}, '4 KiB'),
])
@pytest.mark.asyncio
async def test_tool_test_rejects_invalid_input_before_execution(tmp_path, tool, arguments, message):
    async def never(command, **kwargs):
        raise AssertionError('invalid input must not reach the sandbox')
    with pytest.raises(ValueError, match=message):
        await run_tool_test(project(), project_id='project-test', tool=tool,
                            arguments=arguments, sandbox_backend=never, base_dir=tmp_path)


@pytest.mark.asyncio
async def test_tool_test_rejects_a_probe_filename_collision(tmp_path):
    files = {'plugin.json': PROJECT_PLUGIN, 'tool_plugin.py': TOOL_PLUGIN,
             PROBE_FILENAME: '# author file'}
    with pytest.raises(ValueError, match='探测脚本'):
        await run_tool_test(project(files), project_id='project-test', tool='echo',
                            arguments={}, sandbox_backend=local_backend, base_dir=tmp_path)


@pytest.mark.asyncio
async def test_tool_test_runs_one_jsonrpc_call_and_returns_the_result(tmp_path):
    result = await run_tool_test(project(), project_id='project-test', tool='echo',
                                 arguments={'roll': 18}, sandbox_backend=local_backend,
                                 base_dir=tmp_path)
    assert result['ok'] is True
    assert result['sandbox'] is True
    assert result['revision'] == 1
    assert result['result'] == {'echo': {'roll': 18}}


@pytest.mark.asyncio
async def test_tool_test_reports_a_tool_error_without_raising(tmp_path):
    result = await run_tool_test(project(), project_id='project-test', tool='missing',
                                 arguments={}, sandbox_backend=local_backend, base_dir=tmp_path)
    assert result['ok'] is False
    assert result['status'] == 'failed'
    assert '工具不存在' in result['error']


@pytest.mark.asyncio
async def test_tool_test_rpc_timeout_is_bounded_by_the_worker_policy(tmp_path):
    started = time.monotonic()
    result = await run_tool_test(project(), project_id='project-test', tool='echo',
                                 arguments={'sleep': 5}, sandbox_backend=local_backend,
                                 base_dir=tmp_path, rpc_timeout=0.5)
    assert time.monotonic() - started < 10
    assert result['ok'] is False
    assert 'timed out' in result['error']


@pytest.mark.asyncio
async def test_tool_test_surfaces_a_worker_level_timeout(tmp_path):
    async def timing_out(command, **kwargs):
        return {'ok': False, 'status': 'timeout', 'sandbox': True, 'stdout': '', 'stderr': ''}
    result = await run_tool_test(project(), project_id='project-test', tool='echo',
                                 arguments={}, sandbox_backend=timing_out, base_dir=tmp_path)
    assert result['ok'] is False
    assert result['status'] == 'timeout'
    assert result['error'] == '工具测试超时'

class StoreStub:
    def __init__(self, value):
        self.value = value
        self.reads = []

    def read(self, owner_id, project_id):
        self.reads.append((owner_id, project_id))
        return {'ok': True, 'project': self.value}


@pytest.mark.parametrize('expected_revision,message', [
    (0, '版本已变化'),
    (True, '非负整数'),
    ('1', '非负整数'),
    (-1, '非负整数'),
])
@pytest.mark.asyncio
async def test_project_tool_test_pins_the_revision_before_any_execution(tmp_path, expected_revision, message):
    async def never(command, **kwargs):
        raise AssertionError('a stale revision must not reach the sandbox')
    with pytest.raises(ValueError, match=message):
        await run_project_tool_test(
            StoreStub(project(revision=1)), 'alice', 'project-test',
            expected_revision=expected_revision, tool='echo', arguments={},
            sandbox_backend=never, base_dir=tmp_path)


@pytest.mark.asyncio
async def test_project_tool_test_delegates_the_pinned_revision(tmp_path):
    store = StoreStub(project(revision=4))
    result = await run_project_tool_test(
        store, 'alice', 'project-test', expected_revision=4, tool='echo',
        arguments={'ok': True}, sandbox_backend=local_backend, base_dir=tmp_path)
    assert store.reads == [('alice', 'project-test')]
    assert result['ok'] is True and result['revision'] == 4
    assert result['result'] == {'echo': {'ok': True}}


@pytest.mark.asyncio
async def test_tool_test_rejects_runtime_only_entrypoint_placeholders(tmp_path):
    files = {'plugin.json': json.dumps({
        'schema_version': 1, 'id': 'p', 'name': 'P', 'plugin_type': 'tool',
        'entrypoint': ['{python}', '{data_dir}/tool.py']}),
        'tool_plugin.py': TOOL_PLUGIN}
    result = await run_tool_test(project(files), project_id='project-test', tool='echo',
                                 arguments={}, sandbox_backend=local_backend, base_dir=tmp_path)
    assert result['ok'] is False
    assert 'placeholder' in result['error']
