"""Rule-neutral Personal Perception Layer (Stage B, 02-Roadmap.md §4).

Stores per-actor perceptual overlays (e.g. madness hallucinations, sensory distortion,
enchantment illusions) WITHOUT mutating canonical world truth, chronicle logs, or
authoritative investigation records.

Invariants:
- Original world truth and evidence are NEVER overwritten or deleted.
- Seat isolation: Seat B NEVER sees Seat A's personal overlays (GM sees all for review).
- Accessibility: every seat can toggle ``readable_mode`` to view the clear, undistorted
  reality marker alongside the perceptual overlay.
- Full round commit / abort / rewind parity via ``module_hooks``.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping

from src.engine import module_hooks
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    register_module_state,
)
import src.engine.modules.progression_state as progression_state

MODULE_NAME = "perception"
SCHEMA_VERSION = 1


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "overlays": [],
        "readable_modes": {},
        "_before_round": None,
        "_round_snapshots": {},
    }


def ensure(raw: Any) -> dict[str, Any]:
    """Preserve unknown future schemas untouched so loading saves never crashes."""
    if not isinstance(raw, dict):
        return fresh()
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        return dict(raw)
    out = dict(raw)
    if not isinstance(out.get("overlays"), list):
        out["overlays"] = []
    if not isinstance(out.get("readable_modes"), dict):
        out["readable_modes"] = {}
    if not isinstance(out.get("_round_snapshots"), dict):
        out["_round_snapshots"] = {}
    return out


def _require_v1(raw: Any) -> dict[str, Any]:
    if raw is None:
        return fresh()
    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        raise ModuleStateError(f"unsupported perception schema_version: {raw.get('schema_version') if isinstance(raw, dict) else raw!r}")
    return ensure(raw)


def require_writable(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is not None:
        _require_v1(raw)


def _slice(slot: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "overlays": deepcopy(slot.get("overlays") or []),
        "readable_modes": deepcopy(slot.get("readable_modes") or {}),
    }


def add_personal_overlay(
    instance: Any,
    *,
    actor_uid: str,
    distorted_text: str,
    reality_anchor: str = "",
    kind: str = "sensory_distortion",
    source_reason: str = "",
    round_number: int | None = None,
) -> dict[str, Any]:
    """Attach a non-destructive personal perception overlay to a single seat."""
    require_writable(instance)
    clean_uid = str(actor_uid or "").strip()
    clean_text = str(distorted_text or "").strip()
    if not clean_uid or not clean_text:
        raise ValueError("actor_uid and distorted_text are required")

    slot = get_module_state(instance, MODULE_NAME)
    if slot.get("_before_round") is None:
        slot["_before_round"] = _slice(slot)

    overlay = {
        "overlay_id": f"ovl_{uuid.uuid4().hex[:12]}",
        "actor_uid": clean_uid,
        "round": int(round_number) if round_number is not None else progression_state.round_value(instance),
        "kind": str(kind or "sensory_distortion").strip(),
        "distorted_text": clean_text,
        "reality_anchor": str(reality_anchor or "").strip(),
        "source_reason": str(source_reason or "").strip(),
        "active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    slot["overlays"].append(overlay)
    return deepcopy(overlay)


def resolve_overlay(instance: Any, overlay_id: str) -> bool:
    """Mark an active perceptual overlay as cleared/resolved (history preserved)."""
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    for item in slot.get("overlays") or ():
        if isinstance(item, dict) and item.get("overlay_id") == overlay_id:
            item["active"] = False
            return True
    return False


def set_readable_mode(instance: Any, actor_uid: str, enabled: bool) -> bool:
    """Toggle accessible clear-text mode for ``actor_uid`` without mutating world state."""
    require_writable(instance)
    clean_uid = str(actor_uid or "").strip()
    if not clean_uid:
        raise ValueError("actor_uid is required")
    slot = get_module_state(instance, MODULE_NAME)
    slot["readable_modes"][clean_uid] = bool(enabled)
    return bool(enabled)


def project_for_viewer(
    instance: Any,
    viewer_uid: str,
    *,
    viewer_is_gm: bool = False,
    include_inactive: bool = False,
) -> dict[str, Any]:
    """Return viewer-scoped perceptual overlays and readable_mode preference."""
    raw = instance.modules.get(MODULE_NAME)
    slot = _require_v1(raw)
    clean_uid = str(viewer_uid or "").strip()
    readable_mode = bool((slot.get("readable_modes") or {}).get(clean_uid, False))

    visible: list[dict[str, Any]] = []
    for item in slot.get("overlays") or ():
        if not isinstance(item, Mapping):
            continue
        if not include_inactive and not item.get("active", True):
            continue
        if viewer_is_gm or (clean_uid and item.get("actor_uid") == clean_uid):
            visible.append(deepcopy(dict(item)))

    return {
        "schema_version": SCHEMA_VERSION,
        "viewer_uid": clean_uid,
        "readable_mode": readable_mode,
        "overlays": visible,
    }


def _on_round_begin(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    slot["_before_round"] = _slice(slot)
    instance.modules[MODULE_NAME] = slot


def _on_round_commit(instance: Any, entry: dict[str, Any], _pre: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    before = slot.get("_before_round")
    if not isinstance(before, dict):
        before = _slice(slot)
    if before == _slice(fresh()) and before == _slice(slot):
        return
    round_num = int(entry.get("round", progression_state.round_value(instance)) or 0)
    entry["pre_perception_state"] = deepcopy(before)
    slot["_round_snapshots"][str(round_num)] = deepcopy(before)
    slot["_before_round"] = _slice(slot)
    instance.modules[MODULE_NAME] = slot


def _on_round_abort(instance: Any) -> bool:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return False
    slot = _require_v1(raw)
    before = slot.get("_before_round")
    if isinstance(before, dict):
        slot["overlays"] = deepcopy(before.get("overlays") or [])
        slot["readable_modes"] = deepcopy(before.get("readable_modes") or {})
        instance.modules[MODULE_NAME] = slot
        return True
    return False


def _on_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    snap = None
    if isinstance(entry, Mapping) and isinstance(entry.get("pre_perception_state"), Mapping):
        snap = entry["pre_perception_state"]
    else:
        snap = slot.get("_round_snapshots", {}).get(str(target_round))
    if isinstance(snap, Mapping):
        slot["overlays"] = deepcopy(snap.get("overlays") or [])
        slot["readable_modes"] = deepcopy(snap.get("readable_modes") or {})
        slot["_before_round"] = deepcopy(dict(snap))
    else:
        slot["overlays"] = []
        slot["readable_modes"] = {}
        slot["_before_round"] = _slice(slot)
    if source != module_hooks.REWIND_SOURCE_SWIPE:
        for key in list(slot.get("_round_snapshots", {}).keys()):
            try:
                if int(key) >= int(target_round):
                    slot["_round_snapshots"].pop(key, None)
            except ValueError:
                pass
    instance.modules[MODULE_NAME] = slot


def _on_instance_reset(instance: Any) -> None:
    require_writable(instance)
    instance.modules[MODULE_NAME] = fresh()


register_module_state(ModuleStateSpec(MODULE_NAME, SCHEMA_VERSION, fresh, ensure))
module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.ROUND_PROCESSING_BEGIN, MODULE_NAME, _on_round_begin)
module_hooks.register(module_hooks.ROUND_COMMIT, MODULE_NAME, _on_round_commit)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _on_round_abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _on_round_rewind)
module_hooks.register(module_hooks.ROUND_RECOVERY_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _on_instance_reset)
