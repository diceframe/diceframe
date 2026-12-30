"""Manuscript sources compile into the existing adventure package contract."""
from __future__ import annotations

import json
import io
import zipfile
from pathlib import Path

import pytest

from src.adventures.bundle import AdventureBundleLoader
from src.creator.manuscript import (
    compile_project, directory_id_for, is_manuscript_path, manuscript_paths, manuscript_text_allowed,
)
from src.creator.projects import CreatorProjectStore
from src.plugin_host.manifest_validation import validate_adventure_packages

PLUGIN = json.dumps({
    'schema_version': 1, 'id': 'night-fog', 'name': '夜雾之城', 'version': '2.3.0',
    'plugin_type': 'content-pack', 'content_profile': 'adventure',
})

STORY = """# 夜雾之城

## 第一章 码头夜谈

### 1.1 线人

雨在铁皮棚上砸出闷响。

### 1.2 账本

GM: 这里给一个察觉检定。
"""


def sources(path='manuscript/01-harbor.md', text=STORY, plugin=PLUGIN):
    return {'plugin.json': plugin, path: text}


def test_ascii_manuscript_compiles_to_the_pack_layout():
    result = compile_project(sources())
    assert result.ok, result.errors
    directory = result.directories['manuscript/01-harbor.md']
    assert directory == '01-harbor'
    assert sorted(result.compiled) == [
        'adventures/01-harbor/adventure.json',
        'adventures/01-harbor/locales/zh-CN/adventure.json',
        'adventures/01-harbor/manifest.json',
        'plugin.json',
    ]
    packaged = json.loads(result.files['plugin.json'])
    assert packaged['adventure_packages'] == ['adventures/01-harbor']
    assert packaged['id'] == 'night-fog' and packaged['name'] == '夜雾之城'
    graph = json.loads(result.compiled['adventures/01-harbor/adventure.json'])
    assert graph['id'] == '01-harbor' and graph['source_ref'] == 'plugin:night-fog'
    assert graph['name'] == '夜雾之城'
    assert [chapter['name'] for chapter in graph['chapters']] == ['第一章 码头夜谈']
    assert [node['name'] for node in graph['nodes'] if node['type'] == 'scene'] == ['1.1 线人', '1.2 账本']
    manifest = json.loads(result.compiled['adventures/01-harbor/manifest.json'])
    assert manifest['adventure_id'] == 'plugin:night-fog:01-harbor'
    assert manifest['version'] == '2.3.0'
    assert manifest['default_locale'] == 'zh-CN' and manifest['supported_locales'] == ['zh-CN']
    assert manifest['required_runtime'] == {'id': 'core:adventure', 'minimum_version': 1}
    localized = json.loads(result.compiled['adventures/01-harbor/locales/zh-CN/adventure.json'])
    assert localized['target'] == {'kind': 'adventure', 'id': '01-harbor'}


def test_chinese_filenames_get_a_stable_hashed_directory():
    result = compile_project(sources('manuscript/第一章.md'))
    assert result.ok, result.errors
    directory = result.directories['manuscript/第一章.md']
    assert directory.startswith('ms-') and len(directory) == 13
    assert directory == directory_id_for('manuscript/第一章.md')
    again = compile_project(sources('manuscript/第一章.md'))
    assert again.directories == result.directories


def test_colliding_directory_ids_fail_closed():
    files = {
        'plugin.json': PLUGIN,
        'manuscript/Harbor.md': STORY,
        'manuscript/harbor.md': STORY,
    }
    result = compile_project(files)
    assert not result.ok
    assert result.compiled == {}
    assert any('冲突' in error for error in result.errors)


def test_a_broken_manuscript_fails_the_whole_compile():
    result = compile_project(sources('manuscript/blank.md', '   \n'))
    assert not result.ok and result.compiled == {}
    assert any('blank.md' in error for error in result.errors)


def test_compile_is_deterministic_and_replaces_stale_artifacts():
    files = sources()
    files['adventures/01-harbor/adventure.json'] = '{"stale": true}'
    first, second = compile_project(files), compile_project(files)
    assert first.compiled == second.compiled
    assert json.loads(first.files['adventures/01-harbor/adventure.json'])['id'] == '01-harbor'
    assert json.loads(first.files['plugin.json'])['adventure_packages'] == ['adventures/01-harbor']
    assert files['plugin.json'] == PLUGIN  # the stored source is never rewritten
    assert first.files['manuscript/01-harbor.md'] == STORY


def test_mixed_project_keeps_author_owned_adventures_and_declarations():
    files = sources()
    files['plugin.json'] = json.dumps({
        'schema_version': 1, 'id': 'night-fog', 'name': '夜雾之城', 'version': '2.3.0',
        'plugin_type': 'content-pack', 'content_profile': 'adventure',
        'adventure_packages': ['adventures/legacy'],
    })
    files['adventures/legacy/manifest.json'] = '{"old": true}'
    files['adventures/legacy/adventure.json'] = '{"old": true}'
    files['adventures/legacy/content/npcs/guide.json'] = '{"kind": "npc"}'
    result = compile_project(files)
    assert result.ok, result.errors
    # 作者已有的冒险目录不属于编译器，必须原样保留。
    assert result.files['adventures/legacy/adventure.json'] == '{"old": true}'
    assert result.files['adventures/legacy/content/npcs/guide.json'] == '{"kind": "npc"}'
    declared = json.loads(result.files['plugin.json'])['adventure_packages']
    assert declared == ['adventures/legacy', 'adventures/01-harbor']


def test_same_directory_mixed_content_keeps_author_resources():
    files = sources('manuscript/01-opening.md')
    files['plugin.json'] = json.dumps({
        'schema_version': 1, 'id': 'night-fog', 'name': '夜雾之城', 'version': '2.3.0',
        'plugin_type': 'content-pack', 'content_profile': 'adventure',
        'adventure_packages': ['adventures/01-opening'],
    })
    files['adventures/01-opening/content/npcs/guide.json'] = '{"kind": "npc"}'
    files['adventures/01-opening/locales/en/npcs/guide.json'] = '{"fields": {}}'
    files['adventures/01-opening/manifest.json'] = '{"stale": true}'
    files['adventures/01-opening/locales/en/adventure.json'] = '{"stale": true}'
    result = compile_project(files)
    assert result.ok, result.errors
    # 编译器只替换自己写出的图/manifest/locale 图；同目录的作者资源保留。
    assert result.files['adventures/01-opening/content/npcs/guide.json'] == '{"kind": "npc"}'
    assert result.files['adventures/01-opening/locales/en/npcs/guide.json'] == '{"fields": {}}'
    assert json.loads(result.files['adventures/01-opening/manifest.json'])['adventure_id'] == 'plugin:night-fog:01-opening'
    assert 'adventures/01-opening/locales/en/adventure.json' not in result.files
    assert 'adventures/01-opening/locales/zh-CN/adventure.json' in result.files


def test_compiled_output_loads_through_the_adventure_bundle_loader(tmp_path: Path):
    result = compile_project(sources())
    assert result.ok, result.errors
    for path, payload in result.compiled.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload, encoding='utf-8')
    declared = validate_adventure_packages(json.loads(result.files['plugin.json']), tmp_path)
    assert declared is not None and declared[1] == ('01-harbor',)
    loaded = AdventureBundleLoader(tmp_path / 'adventures').load('01-harbor')
    adventure = loaded.adventure
    assert adventure['id'] == '01-harbor'
    assert adventure['name'] == '夜雾之城'
    assert len(adventure['nodes']) == 2
    note = next(node for node in adventure['nodes'] if node.get('gm_notes'))
    assert note['type'] == 'scene'
    assert note['gm_notes'] == '这里给一个察觉检定。'
    assert note['gm_notes'] not in note['description']


def test_store_builds_a_manuscript_project_and_keeps_sources_prose_only(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', '夜雾之城')['project']['id']
    files = {'plugin.json': PLUGIN, 'manuscript/01-harbor.md': STORY}
    store.update('alice', project_id, expected_revision=0, files=files)

    checked = store.validate('alice', project_id)
    assert checked['ok'], checked['errors']

    built = store.build('alice', project_id, expected_revision=1)
    assert built['ok'], built['errors']
    names = zipfile.ZipFile(io.BytesIO(built['payload'])).namelist()
    assert 'night-fog/adventures/01-harbor/adventure.json' in names
    assert 'night-fog/manuscript/01-harbor.md' in names
    assert store.read('alice', project_id)['project']['files'] == files


def test_store_reports_compile_errors_instead_of_building(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', '夜雾之城')['project']['id']
    store.update('alice', project_id, expected_revision=0,
                 files={'plugin.json': PLUGIN, 'manuscript/blank.md': '  \n'})

    checked = store.validate('alice', project_id)
    assert not checked['ok'] and checked['installable'] is False
    assert any('blank.md' in error for error in checked['errors'])
    built = store.build('alice', project_id, expected_revision=1)
    assert not built['ok'] and 'payload' not in built


def test_store_compile_reports_artifacts_without_generated_content(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', '夜雾之城')['project']['id']
    store.update('alice', project_id, expected_revision=0,
                 files={'plugin.json': PLUGIN, 'manuscript/01-harbor.md': STORY})

    report = store.compile('alice', project_id)
    assert report['ok'] and report['errors'] == []
    assert report['directories'] == {'manuscript/01-harbor.md': '01-harbor'}
    paths = [artifact['path'] for artifact in report['artifacts']]
    assert 'adventures/01-harbor/adventure.json' in paths
    assert '雨在铁皮棚上' not in json.dumps(report, ensure_ascii=False)


def test_store_compile_reports_errors(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', '夜雾之城')['project']['id']
    store.update('alice', project_id, expected_revision=0,
                 files={'plugin.json': PLUGIN, 'manuscript/blank.md': '  \n'})
    report = store.compile('alice', project_id)
    assert not report['ok'] and report['artifacts'] == []
    assert any('blank.md' in error for error in report['errors'])


def _manuscript_store(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', '夜雾之城')['project']['id']
    store.update('alice', project_id, expected_revision=0,
                 files={'plugin.json': PLUGIN, 'manuscript/01-harbor.md': STORY})
    return store, project_id


def test_patch_applies_code_point_ranges_as_one_revision(tmp_path):
    store, project_id = _manuscript_store(tmp_path)
    path = 'manuscript/01-harbor.md'
    page = store.read_file('alice', project_id, expected_revision=1, path=path)
    start = page['content'].index('闷响')
    result = store.patch_file('alice', project_id, expected_revision=1, path=path,
                              file_hash=page['file_hash'],
                              edits=[{'start': start, 'end': start + 2, 'replacement': '脆响'}])
    assert result['project']['revision'] == 2
    assert result['changed'] == [path]
    text = store.read('alice', project_id)['project']['files'][path]
    assert '雨在铁皮棚上砸出脆响。' in text and '闷响' not in text


def test_patch_rejects_stale_source_and_unsafe_ranges(tmp_path):
    store, project_id = _manuscript_store(tmp_path)
    path = 'manuscript/01-harbor.md'
    page = store.read_file('alice', project_id, expected_revision=1, path=path)
    with pytest.raises(ValueError, match='已变化'):
        store.patch_file('alice', project_id, expected_revision=1, path=path,
                         file_hash='sha256:stale', edits=[{'start': 0, 'end': 0, 'replacement': 'x'}])
    with pytest.raises(ValueError, match='重叠'):
        store.patch_file('alice', project_id, expected_revision=1, path=path,
                         file_hash=page['file_hash'],
                         edits=[{'start': 1, 'end': 5, 'replacement': 'a'},
                                {'start': 3, 'end': 8, 'replacement': 'b'}])
    with pytest.raises(ValueError, match='超出'):
        store.patch_file('alice', project_id, expected_revision=1, path=path,
                         file_hash=page['file_hash'],
                         edits=[{'start': 0, 'end': page['total_chars'] + 1, 'replacement': 'x'}])
    assert store.read('alice', project_id)['project']['revision'] == 1


def test_create_file_refuses_existing_paths_and_guards_tool_scope(tmp_path):
    store, project_id = _manuscript_store(tmp_path)
    with pytest.raises(ValueError, match='已存在'):
        store.create_file('alice', project_id, expected_revision=1,
                          path='manuscript/01-harbor.md', content='rewrite')
    assert store.read('alice', project_id)['project']['revision'] == 1


@pytest.mark.asyncio
async def test_manuscript_tools_patch_edit_and_refuse_whole_file_rewrite(tmp_path):
    from tests.test_assistant_agent_application import deps, tool

    store, project_id = _manuscript_store(tmp_path)
    dependencies = deps(creator_projects=store)
    path = 'manuscript/01-harbor.md'

    read = tool(dependencies, 'creator_project_read_file')
    page = await read.handler({'project_id': project_id, 'path': path, 'expected_revision': 1}, 'alice')
    start = page['content'].index('闷响')
    patch = tool(dependencies, 'creator_manuscript_patch')
    patched = await patch.handler({
        'project_id': project_id, 'path': path, 'expected_revision': 1,
        'file_hash': page['file_hash'],
        'edits': [{'start': start, 'end': start + 2, 'replacement': '脆响'}]}, 'alice')
    assert patched['project']['revision'] == 2

    create = tool(dependencies, 'creator_manuscript_create')
    with pytest.raises(ValueError, match='manuscript/'):
        await create.handler({'project_id': project_id, 'path': 'notes/outline.md',
                              'expected_revision': 2, 'content': 'x'}, 'alice')

    update = tool(dependencies, 'creator_project_update')
    with pytest.raises(ValueError, match='creator_manuscript_patch'):
        await update.handler({'project_id': project_id, 'expected_revision': 2,
                              'files': {path: 'whole file rewrite'}}, 'alice')
    assert store.read('alice', project_id)['project']['revision'] == 2


@pytest.mark.asyncio
async def test_manuscript_plan_tool_shows_intent_without_writing(tmp_path):
    from tests.test_assistant_agent_application import deps, tool

    store, project_id = _manuscript_store(tmp_path)
    plan = tool(deps(creator_projects=store), 'creator_manuscript_plan')
    result = await plan.handler({
        'project_id': project_id, 'intent': '扩写第二幕',
        'steps': [{'path': 'manuscript/01-harbor.md', 'action': 'patch', 'summary': '补两段对话'}]}, 'alice')
    assert result['plan']['intent'] == '扩写第二幕'
    assert result['plan']['steps'] == [{'path': 'manuscript/01-harbor.md', 'action': 'patch',
                                       'summary': '补两段对话'}]
    assert store.read('alice', project_id)['project']['revision'] == 1
    with pytest.raises(ValueError, match='动作'):
        await plan.handler({'project_id': project_id, 'intent': 'x',
                            'steps': [{'path': 'manuscript/a.md', 'action': 'rewrite'}]}, 'alice')


def test_manuscript_references_become_a_story_bible():
    story = ('# 夜雾之城\n\n## 第一章\n\n### 场景 1\n\n'
             '@npc mara\n@location harbor\n@npc mara\n正文。\n')
    result = compile_project(sources('manuscript/01-harbor.md', story))
    assert result.ok, result.errors
    assert sorted((ref['path'], ref['kind'], ref['id']) for ref in result.references) == [
        ('manuscript/01-harbor.md', 'map_location', 'harbor'),
        ('manuscript/01-harbor.md', 'npc', 'mara'),
    ]
    assert all('source_kind' in ref and 'source_id' in ref for ref in result.references)


def test_compile_structure_matches_the_compiled_adventure(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', '夜雾之城')['project']['id']
    story = ('# 夜雾之城\n\n## 第一章\n\n### 场景 1\n\n@choice 去码头 -> harbor\n\n'
             '### 场景 2\n\n@npc mara\n正文。\n')
    files = {'plugin.json': PLUGIN, 'manuscript/01-harbor.md': story}
    store.update('alice', project_id, expected_revision=0, files=files)
    report = store.compile('alice', project_id)
    assert report['ok'], report['errors']
    assert [entry['directory'] for entry in report['structure']] == ['01-harbor']
    entry = report['structure'][0]
    assert entry['path'] == 'manuscript/01-harbor.md'
    graph = json.loads(compile_project(files).compiled['adventures/01-harbor/adventure.json'])
    assert entry['title'] == graph['name']
    assert entry['start_node_ids'] == graph['start_node_ids']
    assert [(chapter['id'], chapter['name']) for chapter in entry['chapters']] == [
        (chapter['id'], chapter['name']) for chapter in graph['chapters']]
    scenes = {scene['id']: scene for chapter in entry['chapters'] for scene in chapter['scenes']}
    assert list(scenes) == [node['id'] for node in graph['nodes']]
    for node in graph['nodes']:
        assert scenes[node['id']]['type'] == node['type']
        assert scenes[node['id']]['transitions'] == [
            {'to': transition['to'], **{key: transition[key]
                                        for key in ('choice_id', 'choice_label') if transition.get(key)}}
            for transition in node['transitions']]


def test_compile_structure_is_empty_without_or_with_a_broken_compile(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', 'Plain pack')['project']['id']
    store.update('alice', project_id, expected_revision=0, files={'plugin.json': PLUGIN})
    assert store.compile('alice', project_id)['structure'] == []
    store.update('alice', project_id, expected_revision=1,
                 files={'manuscript/blank.md': '   \n'})
    broken = store.compile('alice', project_id)
    assert broken['ok'] is False and broken['structure'] == []


def test_store_compile_counts_story_bible_references(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', '夜雾之城')['project']['id']
    story = '# 夜雾之城\n\n## 第一章\n\n### 场景 1\n\n@npc mara\n@location harbor\n正文。\n'
    store.update('alice', project_id, expected_revision=0,
                 files={'plugin.json': PLUGIN, 'manuscript/01-harbor.md': story})
    report = store.compile('alice', project_id)
    assert report['ok'], report['errors']
    assert report['reference_counts'] == {'map_location': 1, 'npc': 1}
    assert {ref['id'] for ref in report['references']} == {'mara', 'harbor'}


def test_manuscript_writers_reject_non_manuscript_paths(tmp_path):
    store, project_id = _manuscript_store(tmp_path)
    plugin_page = store.read_file('alice', project_id, expected_revision=1, path='plugin.json')
    with pytest.raises(PermissionError, match='manuscript/'):
        store.patch_file('alice', project_id, expected_revision=1, path='plugin.json',
                         file_hash=plugin_page['file_hash'],
                         edits=[{'start': 0, 'end': 0, 'replacement': 'X'}])
    with pytest.raises(PermissionError, match='manuscript/'):
        store.create_file('alice', project_id, expected_revision=1,
                          path='adventures/pack/adventure.json', content='{}')
    assert store.read('alice', project_id)['project']['revision'] == 1
    assert store.read('alice', project_id)['project']['files']['plugin.json'] == PLUGIN


@pytest.mark.asyncio
async def test_manuscript_patch_tool_rejects_plugin_json(tmp_path):
    from tests.test_assistant_agent_application import deps, tool

    store, project_id = _manuscript_store(tmp_path)
    patch = tool(deps(creator_projects=store), 'creator_manuscript_patch')
    with pytest.raises(ValueError, match='manuscript/'):
        await patch.handler({'project_id': project_id, 'expected_revision': 1,
                             'path': 'plugin.json', 'file_hash': 'sha256:x',
                             'edits': [{'start': 0, 'end': 0, 'replacement': 'X'}]}, 'alice')
    assert store.read('alice', project_id)['project']['revision'] == 1


def test_manuscript_read_policy_blocks_other_files_and_secrets(tmp_path):
    store, project_id = _manuscript_store(tmp_path)
    store.update('alice', project_id, expected_revision=1,
                 files={'manuscript/02-secret.md': 'api_key: sk-abcdef1234567890\n'})
    # 路径策略：只有 manuscript/**/*.md 可读。
    with pytest.raises(PermissionError):
        store.read_file('alice', project_id, expected_revision=2, path='plugin.json',
                        allow_path=is_manuscript_path, allow_text=manuscript_text_allowed)
    # 内容策略：凭据样式的正文连分页前整段检查都不放行。
    with pytest.raises(PermissionError):
        store.read_file('alice', project_id, expected_revision=2, path='manuscript/02-secret.md',
                        allow_path=is_manuscript_path, allow_text=manuscript_text_allowed)
    page = store.read_file('alice', project_id, expected_revision=2,
                           path='manuscript/01-harbor.md',
                           allow_path=is_manuscript_path, allow_text=manuscript_text_allowed)
    assert '雨在铁皮棚上' in page['content']


def test_manuscript_paths_ignores_non_markdown_and_other_trees():
    files = {
        'manuscript/a.md': STORY,
        'manuscript/notes.txt': 'x',
        'notes/ignored.md': STORY,
        'plugin.json': PLUGIN,
    }
    assert manuscript_paths(files) == ['manuscript/a.md']


@pytest.mark.parametrize('path,expected', [
    ('manuscript/01-harbor.md', '01-harbor'),
    ('manuscript/Vol-2/Scene_3.md', 'scene_3'),
    ('manuscript/第二章.md', None),
])
def test_directory_id_is_canonical(path, expected):
    derived = directory_id_for(path)
    if expected is None:
        assert derived.startswith('ms-')
    else:
        assert derived == expected