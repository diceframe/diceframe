"""Whole-run undo for Creator projects: bounded, hash-free, fail closed."""
from __future__ import annotations

import pytest

from src.creator import projects as projects_module
from src.creator.projects import CreatorProjectStore

PLUGIN = '{"schema_version": 1, "id": "night-fog", "name": "夜雾之城", "version": "0.1.0", "plugin_type": "content-pack"}'


def store_with_text(tmp_path):
    store = CreatorProjectStore(tmp_path / 'projects.json')
    project_id = store.create('alice', '夜雾之城')['project']['id']
    store.update('alice', project_id, expected_revision=0, files={
        'plugin.json': PLUGIN,
        'manuscript/01-opening.md': '## 第一幕\n旧句子\n',
    })
    return store, project_id


def read_files(store, project_id):
    return store.read('alice', project_id)['project']['files']


def test_undo_reverts_every_edit_since_the_run_checkpoint(tmp_path):
    store, project_id = store_with_text(tmp_path)
    assert store.mark_checkpoint('alice', project_id, revision=1)['checkpointed'] is True
    store.update('alice', project_id, expected_revision=1,
                 files={'manuscript/01-opening.md': '## 第一幕\n第一次改\n'})
    store.update('alice', project_id, expected_revision=2,
                 files={'manuscript/01-opening.md': '## 第一幕\n第二次改\n'})

    project = store.read('alice', project_id)['project']
    assert project['undo'] == {'to_revision': 1}
    assert project['revision'] == 3

    undone = store.undo('alice', project_id, expected_revision=3)
    assert undone['undone_to'] == 1 and undone['project']['revision'] == 4
    assert read_files(store, project_id)['manuscript/01-opening.md'] == '## 第一幕\n旧句子\n'
    assert store.read('alice', project_id)['project']['undo'] == {'to_revision': 1}


def test_undo_removes_files_created_in_the_run_and_restores_deleted_ones(tmp_path):
    store, project_id = store_with_text(tmp_path)
    store.mark_checkpoint('alice', project_id, revision=1)
    store.create_file('alice', project_id, expected_revision=1,
                      path='manuscript/02-second.md', content='## 第二幕\n')
    store.update('alice', project_id, expected_revision=2,
                 remove=['manuscript/01-opening.md'])
    store.undo('alice', project_id, expected_revision=3)

    files = read_files(store, project_id)
    assert 'manuscript/02-second.md' not in files
    assert files['manuscript/01-opening.md'] == '## 第一幕\n旧句子\n'


def test_undo_needs_the_current_revision_and_a_valid_target(tmp_path):
    store, project_id = store_with_text(tmp_path)
    store.update('alice', project_id, expected_revision=1,
                 files={'manuscript/01-opening.md': '改\n'})
    with pytest.raises(ValueError, match='版本已变化'):
        store.undo('alice', project_id, expected_revision=1)
    with pytest.raises(ValueError, match='没有可撤销'):
        store.undo('alice', project_id, expected_revision=2, to_revision=2)
    with pytest.raises(ValueError, match='没有可撤销'):
        store.undo('alice', project_id, expected_revision=2, to_revision=-1)


def test_without_a_checkpoint_undo_targets_the_previous_revision(tmp_path):
    store, project_id = store_with_text(tmp_path)
    store.update('alice', project_id, expected_revision=1,
                 files={'manuscript/01-opening.md': '手动改\n'})
    assert store.read('alice', project_id)['project']['undo'] == {'to_revision': 1}
    store.undo('alice', project_id, expected_revision=2)
    assert read_files(store, project_id)['manuscript/01-opening.md'] == '## 第一幕\n旧句子\n'


def test_trimmed_history_fails_closed_instead_of_restoring_partially(tmp_path, monkeypatch):
    monkeypatch.setattr(projects_module, '_MAX_HISTORY_ENTRIES', 2)
    store, project_id = store_with_text(tmp_path)
    store.mark_checkpoint('alice', project_id, revision=1)
    for revision in range(1, 5):
        store.update('alice', project_id, expected_revision=revision,
                     files={'manuscript/01-opening.md': f'第 {revision} 版\n'})
    project = store.read('alice', project_id)['project']
    # 检查点已被裁掉，只能退到最近一次改动。
    assert project['undo']['to_revision'] == 4
    with pytest.raises(ValueError, match='保留范围'):
        store.undo('alice', project_id, expected_revision=5, to_revision=1)
    # The newest change is still revertible.
    store.undo('alice', project_id, expected_revision=5, to_revision=4)
    assert read_files(store, project_id)['manuscript/01-opening.md'] == '第 3 版\n'


def test_read_hides_history_from_the_client(tmp_path):
    store, project_id = store_with_text(tmp_path)
    store.update('alice', project_id, expected_revision=1,
                 files={'manuscript/01-opening.md': '改\n'})
    project = store.read('alice', project_id)['project']
    assert 'history' not in project and 'history_floor' not in project
    assert project['undo'] == {'to_revision': 1}
    assert project['digest'].startswith('sha256:')