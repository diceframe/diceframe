"""Lazy lifecycle hooks for the ``modules['mechanics']`` pack-state slot.

``modules["mechanics"]`` is intentionally not registered as an eager
``module_state`` spec: ``ensure_module_states`` materializes every registered
slot when a GameInstance is created, which would add a mechanics slot to every
save even when no mechanics contribution ran.  "Missing slot = empty state" is
the legacy-save contract, so lifecycle safety is attached through
``module_hooks`` here under ``src/engine/modules`` (zero dependency on
``src/plugin_host``):

* ``ROUND_PROCESSING_BEGIN`` snapshots the slot before judgment processing;
* ``ROUND_COMMIT`` moves that before-image onto the log entry;
* ``ROUND_ABORT`` restores it; ``ROUND_REWIND_RESTORE`` restores what the
  target log entry carries (or removes the slot when it carried nothing);
* ``INSTANCE_RESET`` drops the whole slot so a reset game starts clean.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.engine import module_hooks

MODULE_NAME = "mechanics"
ROUND_BEFORE_KEY = "__round_before__"
LOG_FIELD = "mechanics_state"


def _mechanics_root(instance: Any) -> dict[str, Any] | None:
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return None
    root = modules.get(MODULE_NAME)
    if not isinstance(root, dict):
        return None
    return root


def _snapshot_payload(root: Mapping[str, Any]) -> dict[str, Any]:
    return {
        str(key): deepcopy(value)
        for key, value in root.items()
        if key != ROUND_BEFORE_KEY
    }


def _round_begin(instance: Any) -> None:
    root = _mechanics_root(instance)
    if root is None:
        return
    root[ROUND_BEFORE_KEY] = _snapshot_payload(root)


def _round_commit(instance: Any, entry: Any, _pre: Any) -> None:
    root = _mechanics_root(instance)
    if root is None:
        return
    before = root.pop(ROUND_BEFORE_KEY, None)
    if isinstance(before, dict) and before and isinstance(entry, dict):
        entry[LOG_FIELD] = deepcopy(before)


def _round_abort(instance: Any) -> bool:
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return False
    root = modules.get(MODULE_NAME)
    if not isinstance(root, dict):
        return False
    before = root.pop(ROUND_BEFORE_KEY, None)
    if isinstance(before, dict) and before:
        root.clear()
        root.update(deepcopy(before))
    else:
        modules.pop(MODULE_NAME, None)
    return True


def _round_rewind_restore(instance: Any, entry: Any, _round: int, _source: str) -> None:
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return
    before = entry.get(LOG_FIELD) if isinstance(entry, Mapping) else None
    if isinstance(before, Mapping) and before:
        modules[MODULE_NAME] = deepcopy(dict(before))
    else:
        modules.pop(MODULE_NAME, None)


def _instance_reset(instance: Any) -> None:
    modules = getattr(instance, "modules", None)
    if isinstance(modules, dict):
        modules.pop(MODULE_NAME, None)


module_hooks.register(module_hooks.ROUND_PROCESSING_BEGIN, MODULE_NAME, _round_begin)
module_hooks.register(module_hooks.ROUND_COMMIT, MODULE_NAME, _round_commit)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _round_abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _round_rewind_restore)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _instance_reset)

__all__ = [
    "LOG_FIELD",
    "MODULE_NAME",
    "ROUND_BEFORE_KEY",
]
