import sys
from pathlib import Path

# 将 plugins/trpg 目录加到 Python 路径
sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

ROOT = Path(__file__).resolve().parent.parent
TESTS_ROOT = Path(__file__).resolve().parent


import pytest


@pytest.fixture(autouse=True)
def _reset_content_pack_lock_globals():
    """Keep per-save content-pack lock hooks isolated across tests."""
    from src.engine.modules import content_pack_lock as lock_mod
    from src.webui.services import content_pack_lock as lock_svc

    lock_mod.set_inventory_provider(None)
    lock_mod.set_environment_drift_provider(None)
    lock_mod.set_composition_checker(None)
    lock_svc.clear_digest_cache()
    yield
    lock_mod.set_inventory_provider(None)
    lock_mod.set_environment_drift_provider(None)
    lock_mod.set_composition_checker(None)
    lock_svc.clear_digest_cache()


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    """Avoid concurrent `.test_durations` writes from pytest-xdist workers.

    pytest-split registers `pytestsplitcacheplugin` on every worker when
    `--store-durations` is active, causing parallel workers to race on writing
    the shared durations file. Unregistering the cache writer on xdist workers
    keeps collection splitting intact while letting only the controller write
    the final durations file once.
    """

    if hasattr(config, "workerinput"):
        config.pluginmanager.unregister(name="pytestsplitcacheplugin")


def pytest_collection_modifyitems(items):
    """Attach the ``ruleset_<owner>`` marker declared by tests/ownership.toml.

    Ownership lives in one data file and is resolved once per test file; suites
    are then selected with ``-m``.  A missing or malformed manifest fails
    collection instead of silently running everything in the core suite.
    """

    import pytest

    from scripts.test_ownership import (
        DEFAULT_OWNER,
        classify_test_path,
        load_ownership,
        marker_name,
        relative_test_path,
    )

    manifest = load_ownership(ROOT)
    files: dict[str, str | None] = {}
    markers: dict[str, object] = {}
    for item in items:
        path = getattr(item, "path", None) or item.fspath
        key = str(path)
        if key not in files:
            rel = relative_test_path(TESTS_ROOT, Path(path))
            files[key] = None if rel is None else classify_test_path(rel, manifest)
        owner = files[key]
        if owner is None or owner == DEFAULT_OWNER:
            continue
        marker = markers.get(owner)
        if marker is None:
            marker = markers[owner] = getattr(pytest.mark, marker_name(owner))
        item.add_marker(marker)
