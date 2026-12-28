"""Pack-private mechanics state stored in ``modules['mechanics']`` (ABI v1 §6.2).

All state lives in the existing ``modules`` save slot (no new top-level save
field, no schema version bump): a missing slot means empty state, so legacy
saves load unchanged.  Values are canonical-JSON checked (integers only),
replaced whole per scope and bounded per scope and per contribution.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from src.content.contracts import canonical_id
from src.engine import module_hooks

from .diagnostics import MechanicsRuntimeError
from .limits import MAX_STATE_SCOPE_BYTES, MAX_STATE_TOTAL_BYTES
from .payload import canonical_json

MODULE_NAME = "mechanics"
SLOT_SCHEMA_VERSION = 1
GAME_SCOPE = "game"
STATE_UPDATE_FIELDS = frozenset({"scope", "value"})
# Reserved top-level keys under ``modules["mechanics"]``.  Plugin ids are
# lowercase slugs, so ``__``-prefixed keys can never collide with a bucket.
ROUND_BEFORE_KEY = "__round_before__"
ROUND_BUDGET_KEY = "__round_budget__"
LOG_FIELD = "mechanics_state"


@dataclass(frozen=True, slots=True)
class PackState:
    """Validated pack-private state for one contribution."""

    scopes: Mapping[str, Any]
    digest: str
    state_schema_version: int


def _invalid(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_payload_invalid", detail)


def parse_state_scope(raw: Any) -> str:
    """Normalise ``game`` or ``actor:<canonical_id>``; anything else is invalid."""

    if not isinstance(raw, str) or not raw:
        raise _invalid("state scope must be a non-empty string")
    if raw == GAME_SCOPE:
        return GAME_SCOPE
    if raw.startswith("actor:"):
        entity_id = raw[len("actor:"):]
        if not entity_id or entity_id != entity_id.strip():
            raise _invalid("actor scope id is invalid")
        try:
            normalised = canonical_id(entity_id)
        except ValueError as exc:
            raise _invalid("actor scope id is invalid") from exc
        if f"actor:{normalised}" != raw:
            raise _invalid("actor scope id is not canonical")
        return raw
    raise _invalid(f"unsupported state scope: {raw!r}")


def _sizes_ok(scopes: Mapping[str, Any]) -> None:
    try:
        for scope in sorted(scopes):
            canonical_json(scopes[scope], max_bytes=MAX_STATE_SCOPE_BYTES)
        canonical_json(dict(scopes), max_bytes=MAX_STATE_TOTAL_BYTES)
    except MechanicsRuntimeError as exc:
        if exc.code == "mechanics_payload_too_large":
            raise MechanicsRuntimeError(
                "mechanics_state_too_large",
                "pack state exceeds the per-scope or per-contribution budget",
            ) from exc
        raise


def _encoded_scopes(scopes: Mapping[str, Any]) -> bytes:
    ordered = {scope: scopes[scope] for scope in sorted(scopes)}
    return canonical_json(ordered, max_bytes=MAX_STATE_TOTAL_BYTES)


def normalize_pack_scopes(raw: Any) -> dict[str, Any]:
    """Validate a whole ``{scope: value}`` mapping and return a clean copy."""

    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise _invalid("pack state must be an object")
    result: dict[str, Any] = {}
    for raw_scope, value in raw.items():
        scope = parse_state_scope(raw_scope)
        if scope != raw_scope:
            raise _invalid("pack state scope is not canonical")
        result[scope] = deepcopy(value)
    _sizes_ok(result)
    return result


def pack_state_digest(scopes: Mapping[str, Any]) -> str:
    """``sha256(canonical_json({scope: value}))`` for the whole pack state."""

    normalised = normalize_pack_scopes(scopes)
    return "sha256:" + hashlib.sha256(_encoded_scopes(normalised)).hexdigest()


def mechanics_root(instance: Any, *, create: bool = False) -> dict[str, Any] | None:
    """Return the ``modules["mechanics"]`` container (``None`` when absent)."""

    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise _invalid("instance has no modules state container")
    root = modules.get(MODULE_NAME)
    if root is None:
        if not create:
            return None
        root = {}
        modules[MODULE_NAME] = root
    if not isinstance(root, dict):
        raise _invalid("mechanics module slot is not an object")
    return root


def contribution_slot(
    instance: Any,
    plugin_id: str,
    contribution_id: str,
    *,
    create: bool = False,
) -> dict[str, Any] | None:
    """Return the ``modules['mechanics'][plugin_id][contribution_id]`` slot."""

    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise _invalid("instance has no modules state container")
    root = modules.get(MODULE_NAME)
    if root is None:
        if not create:
            return None
        root = {}
        modules[MODULE_NAME] = root
    if not isinstance(root, dict):
        raise _invalid("mechanics module slot is not an object")
    bucket = root.get(plugin_id)
    if bucket is None:
        if not create:
            return None
        bucket = {}
        root[plugin_id] = bucket
    if not isinstance(bucket, dict):
        raise _invalid("mechanics plugin bucket is not an object")
    slot = bucket.get(contribution_id)
    if slot is None:
        if not create:
            return None
        slot = {
            "schema_version": SLOT_SCHEMA_VERSION,
            "state_schema_version": 1,
            "digest": pack_state_digest({}),
            "scopes": {},
        }
        bucket[contribution_id] = slot
    if not isinstance(slot, dict):
        raise _invalid("mechanics contribution slot is not an object")
    schema_version = slot.get("schema_version")
    if (
        not isinstance(schema_version, int)
        or isinstance(schema_version, bool)
        or schema_version != SLOT_SCHEMA_VERSION
    ):
        raise _invalid("mechanics contribution slot schema is unsupported")
    return slot


def load_pack_state(
    instance: Any,
    plugin_id: str,
    contribution_id: str,
    *,
    state_schema_version: int,
) -> PackState:
    """Read and verify stored pack state; a missing slot is empty state."""

    slot = contribution_slot(instance, plugin_id, contribution_id)
    if slot is None:
        return PackState({}, pack_state_digest({}), int(state_schema_version))
    stored_version = slot.get("state_schema_version")
    if stored_version != int(state_schema_version):
        raise MechanicsRuntimeError(
            "mechanics_state_version_mismatch",
            f"stored state_schema_version {stored_version!r} != {state_schema_version}",
        )
    scopes = normalize_pack_scopes(slot.get("scopes"))
    digest = pack_state_digest(scopes)
    if slot.get("digest") != digest:
        raise MechanicsRuntimeError(
            "mechanics_payload_invalid",
            "stored pack state digest does not match its scopes",
        )
    return PackState(scopes, digest, int(state_schema_version))


def apply_state_updates(
    current: Mapping[str, Any],
    updates: Any,
) -> dict[str, Any]:
    """Apply whole-value ``state`` entries from a guest response.

    ``value: null`` clears the scope; duplicate scopes in one batch fail
    closed; every scope is replaced whole (no patch/delete paths).
    """

    result = normalize_pack_scopes(current)
    if updates is None:
        return result
    if not isinstance(updates, list):
        raise _invalid("response.state must be an array")
    seen: set[str] = set()
    for entry in updates:
        if not isinstance(entry, Mapping) or set(entry) != STATE_UPDATE_FIELDS:
            raise _invalid("state entry must contain exactly scope and value")
        scope = parse_state_scope(entry.get("scope"))
        if scope in seen:
            raise _invalid("state entry repeats a scope")
        seen.add(scope)
        value = entry.get("value")
        if value is None:
            result.pop(scope, None)
        else:
            result[scope] = deepcopy(value)
    return normalize_pack_scopes(result)


def write_pack_state(
    instance: Any,
    plugin_id: str,
    contribution_id: str,
    *,
    state_schema_version: int,
    scopes: Mapping[str, Any],
) -> PackState:
    """Write validated pack state into the contribution slot (staged instance)."""

    normalised = normalize_pack_scopes(scopes)
    digest = pack_state_digest(normalised)
    slot = contribution_slot(instance, plugin_id, contribution_id, create=True)
    assert slot is not None
    slot["schema_version"] = SLOT_SCHEMA_VERSION
    slot["state_schema_version"] = int(state_schema_version)
    slot["digest"] = digest
    slot["scopes"] = {scope: deepcopy(normalised[scope]) for scope in sorted(normalised)}
    return PackState(normalised, digest, int(state_schema_version))


# ---------- lifecycle hooks (module_hooks) ---------------------------------
#
# ``modules["mechanics"]`` is intentionally not registered as an eager
# ``module_state`` spec: ``ensure_module_states`` materializes every
# registered slot when a GameInstance is created, which would add a
# mechanics slot to every save even when no mechanics contribution ran.
# "Missing slot = empty state" is the legacy-save contract, so lifecycle
# safety is attached through module_hooks instead:
#
# * ``ROUND_PROCESSING_BEGIN`` snapshots the slot before judgment processing
#   (the same boundary as the player ``round_start_snapshot`` and affection);
# * ``ROUND_COMMIT`` moves that before-image onto the log entry;
# * ``ROUND_ABORT`` restores it; ``ROUND_REWIND_RESTORE`` restores what the
#   target log entry carries (or removes the slot when it carried nothing);
# * ``INSTANCE_RESET`` drops the whole slot so a reset game starts clean.


def _snapshot_payload(root: Mapping[str, Any]) -> dict[str, Any]:
    return {
        str(key): deepcopy(value)
        for key, value in root.items()
        if key != ROUND_BEFORE_KEY
    }


def _round_begin(instance: Any) -> None:
    root = mechanics_root(instance)
    if root is None:
        return
    root[ROUND_BEFORE_KEY] = _snapshot_payload(root)


def _round_commit(instance: Any, entry: Any, _pre: Any) -> None:
    root = mechanics_root(instance)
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
    "GAME_SCOPE",
    "LOG_FIELD",
    "MODULE_NAME",
    "PackState",
    "ROUND_BEFORE_KEY",
    "ROUND_BUDGET_KEY",
    "SLOT_SCHEMA_VERSION",
    "STATE_UPDATE_FIELDS",
    "apply_state_updates",
    "contribution_slot",
    "load_pack_state",
    "normalize_pack_scopes",
    "pack_state_digest",
    "mechanics_root",
    "parse_state_scope",
    "write_pack_state",
]
