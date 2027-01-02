"""Persisted stage asset policy and scene-background cache module slot.

A self-contained module slot that keeps per-game stage asset generation policy
and normalized scene-background references decoupled from core game flows:
- Registers itself via ``register_module_state`` and ``module_hooks`` so core
  paths never import or name this module directly.
- Preserves unknown future ``schema_version`` values untouched on ``ensure()``
  and fails closed on writes and reset preflights.
- Bounds ``scene_bg_cache`` with deterministic FIFO/LRU eviction up to
  ``max_scene_cache`` entries.
"""

from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

from src.engine import module_hooks
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    read_module_state,
    register_module_state,
)

MODULE_NAME = "stage_assets"
SCHEMA_VERSION = 1

DEFAULT_POLICY = "manual"
VALID_POLICIES = frozenset({"manual", "auto_main", "auto_full"})
VALID_REF_KINDS = frozenset({"generated", "upload"})

DEFAULT_MAX_SCENE_CACHE = 64
MAX_SCENE_KEY_CHARS = 120

ASSET_ID_RE = re.compile(r"^[a-f0-9]{64}$")
_WHITESPACE_RE = re.compile(r"\s+")

STATE_KEY_POLICY = "stage_auto_portrait_policy"
STATE_KEY_SCENE_CACHE = "stage_scene_bg_cache"


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "auto_portrait_policy": DEFAULT_POLICY,
        "scene_bg_cache": {},
        "max_scene_cache": DEFAULT_MAX_SCENE_CACHE,
    }


def normalize_scene_key(scene: Any) -> str:
    """Normalize a scene display name into a stable cache key."""
    if not isinstance(scene, str):
        return ""
    collapsed = _WHITESPACE_RE.sub(" ", scene.strip()).lower()
    return collapsed[:MAX_SCENE_KEY_CHARS]


def _clean_policy(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text in VALID_POLICIES else DEFAULT_POLICY


def _clean_max_cache(value: Any) -> int:
    if type(value) is int and value >= 1:
        return min(value, 512)
    return DEFAULT_MAX_SCENE_CACHE


def _clean_ref(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in VALID_REF_KINDS:
        return None
    asset_id = str(raw.get("asset_id") or "").strip().lower()
    if not ASSET_ID_RE.fullmatch(asset_id):
        return None
    return {"kind": kind, "asset_id": asset_id}


def _clean_scene_cache(raw: Any, max_entries: int) -> dict[str, dict[str, str]]:
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, dict[str, str]] = {}
    for raw_key, raw_ref in raw.items():
        key = normalize_scene_key(raw_key)
        ref = _clean_ref(raw_ref)
        if not key or ref is None:
            continue
        cleaned.pop(key, None)
        cleaned[key] = ref
    while len(cleaned) > max_entries:
        oldest = next(iter(cleaned))
        cleaned.pop(oldest, None)
    return cleaned


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    version = raw.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        return raw
    max_entries = _clean_max_cache(raw.get("max_scene_cache"))
    raw["auto_portrait_policy"] = _clean_policy(raw.get("auto_portrait_policy"))
    raw["max_scene_cache"] = max_entries
    raw["scene_bg_cache"] = _clean_scene_cache(raw.get("scene_bg_cache"), max_entries)
    return raw


def require_writable(instance: Any) -> None:
    """Read-only transaction preflight; never repair or materialize a slot."""
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return
    version = slot.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise ModuleStateError(
            f"unsupported stage_assets module schema: {version!r}"
        )


def get_policy(instance: Any) -> str:
    """Return the persisted auto-portrait policy without mutating live state."""
    slot = read_module_state(instance, MODULE_NAME)
    return _clean_policy(slot.get("auto_portrait_policy"))


def set_policy(instance: Any, policy: str) -> str:
    """Validate and persist one of ``manual``, ``auto_main``, or ``auto_full``."""
    require_writable(instance)
    cleaned = str(policy or "").strip().lower()
    if cleaned not in VALID_POLICIES:
        raise ValueError(f"invalid auto_portrait_policy: {policy!r}")
    slot = get_module_state(instance, MODULE_NAME)
    slot["auto_portrait_policy"] = cleaned
    return cleaned


def get_cached_scene_bg(instance: Any, scene: str) -> dict[str, str] | None:
    """Look up a cached scene background reference by normalized scene name."""
    key = normalize_scene_key(scene)
    if not key:
        return None
    slot = read_module_state(instance, MODULE_NAME)
    cache = slot.get("scene_bg_cache")
    if not isinstance(cache, dict):
        return None
    ref = _clean_ref(cache.get(key))
    return dict(ref) if ref is not None else None


def put_cached_scene_bg(instance: Any, scene: str, ref: dict[str, Any]) -> dict[str, str]:
    """Store a validated scene background reference and enforce cache bounds."""
    require_writable(instance)
    key = normalize_scene_key(scene)
    if not key:
        raise ValueError("scene name cannot be empty")
    cleaned_ref = _clean_ref(ref)
    if cleaned_ref is None:
        raise ValueError(f"invalid scene background reference: {ref!r}")
    slot = get_module_state(instance, MODULE_NAME)
    max_entries = _clean_max_cache(slot.get("max_scene_cache"))
    slot["max_scene_cache"] = max_entries
    cache = slot.get("scene_bg_cache")
    if not isinstance(cache, dict):
        cache = {}
        slot["scene_bg_cache"] = cache
    cache.pop(key, None)
    cache[key] = cleaned_ref
    while len(cache) > max_entries:
        oldest = next(iter(cache))
        cache.pop(oldest, None)
    return dict(cleaned_ref)


def list_scene_bg_cache(instance: Any) -> dict[str, dict[str, str]]:
    """Return a copy of the persisted scene background cache mapping."""
    slot = read_module_state(instance, MODULE_NAME)
    max_entries = _clean_max_cache(slot.get("max_scene_cache"))
    return deepcopy(_clean_scene_cache(slot.get("scene_bg_cache"), max_entries))


def reset(instance: Any) -> None:
    require_writable(instance)
    instance.modules[MODULE_NAME] = fresh()


def _read_state(instance: Any, kind: str) -> Any:
    try:
        if kind == STATE_KEY_POLICY:
            return get_policy(instance)
        if kind == STATE_KEY_SCENE_CACHE:
            return list_scene_bg_cache(instance)
    except ModuleStateError:
        return None
    return None


register_module_state(ModuleStateSpec(MODULE_NAME, SCHEMA_VERSION, fresh, ensure))
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, reset)
module_hooks.register(module_hooks.STATE_READ, MODULE_NAME, _read_state)
