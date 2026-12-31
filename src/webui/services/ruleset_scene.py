"""Human GM scene revision as one transaction: revoke or replace an open scene.

The ruleset decides *what* the revised scene is; this module is the only place
that writes it.  Revoke writes no world op at all -- it closes the scene and
keeps every fact already written.  Replace lands the new row's ``world_ops``
after the same dry run :mod:`ruleset_travel` uses, then applies the event batch;
a failure restores the world snapshot.  Nothing here ever rolls back a clock,
a road or a fact already written by the scene being replaced.

This module deliberately names no D&D 2024 symbol.  It reaches the ruleset the
same way the travel service does: through the runtime object, with the map's
travel context handed in by the composition root.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

from src.engine.modules import adventure_runtime_state, ruleset_runtime
from src.engine.world_state import apply_ops_to_state, apply_world_ops
from src.webui.services import ruleset_travel


def _instance(
    dependencies: ruleset_travel.TravelDependencies, game_key: str,
) -> Any | None:
    return dependencies.map_dependencies.get_instance(
        dependencies.map_dependencies.parse_game_key(game_key)
    )


def _runtime(
    dependencies: ruleset_travel.TravelDependencies, instance: Any,
) -> Any | None:
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return None
    try:
        return dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError):
        return None


def _rng() -> Any:
    return random.Random()


def _no_game() -> dict[str, Any]:
    return {
        "ok": False, "code": "GAME_NOT_FOUND", "error_code": "GAME_NOT_FOUND",
        "error": "game not found",
    }


def _no_runtime() -> dict[str, Any]:
    return {
        "ok": False, "code": "RULESET_RUNTIME_UNAVAILABLE",
        "error_code": "RULESET_RUNTIME_UNAVAILABLE",
        "error": "ruleset runtime is not available",
    }


def _failure(code: str, error: str) -> dict[str, Any]:
    return {"ok": False, "code": code, "error_code": code, "error": error}


def _write_blocked(instance: Any) -> dict[str, Any] | None:
    try:
        ruleset_runtime.require_writable(instance)
    except Exception as exc:  # noqa: BLE001 - any write refusal becomes one code
        return _failure("RULESET_STATE_UNWRITABLE", str(exc))
    return None


def commit_scene_revision(
    instance: Any,
    runtime: Any,
    action: str,
    request: Mapping[str, Any],
    rng: Any,
    travel: Mapping[str, Any] | None = None,
    *,
    advance_adventure_world: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    """Resolve one revoke/replace and write it: world ops first, then the batch.

    The ops are dry-run before anything is written; a replay returns the prior
    receipt without touching the world or the ledger again.  The replacement's
    world ops can satisfy an Adventure gate, so the same commit re-evaluates
    gates afterwards; a failure there rolls the world and progress back too.
    """

    resolved = runtime.resolve_scene_revision(
        instance, action, request, rng, travel=travel,
    )
    if not resolved.get("ok") or resolved.get("replayed"):
        return resolved
    ops = [
        dict(op) for op in resolved.get("world_ops") or ()
        if isinstance(op, Mapping)
    ]
    before_world = deepcopy(getattr(instance, "world_state", None))
    before_progress = adventure_runtime_state.progress_snapshot(instance)
    if ops:
        apply_ops_to_state(getattr(instance, "world_state", None), ops)
    try:
        if ops:
            apply_world_ops(instance, ops)
        # Gate 回调放在事件批之前：它失败了只回滚世界与进度，不会留下
        # 「账本记了替换、世界却被还原」的半程。
        if ops and advance_adventure_world is not None:
            advance_adventure_world(instance)
        applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    except Exception:
        instance.world_state = before_world
        if before_progress:
            adventure_runtime_state.replace_progress(instance, before_progress)
        raise
    return {
        **resolved,
        "applied": bool(applied.get("applied")),
        "duplicate": bool(applied.get("duplicate")),
        "state_version": int(applied.get("state_version", 0) or 0),
    }


async def revoke_live(
    dependencies: ruleset_travel.TravelDependencies,
    game_key: str,
    uid: str,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    """GM-only entry point for ``scene/revoke`` (operator comes from auth)."""

    return await _scene_live(dependencies, game_key, uid, body, "revoke")


async def replace_live(
    dependencies: ruleset_travel.TravelDependencies,
    game_key: str,
    uid: str,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    """GM-only entry point for ``scene/replace`` (operator comes from auth)."""

    return await _scene_live(dependencies, game_key, uid, body, "replace")


async def _scene_live(
    dependencies: ruleset_travel.TravelDependencies,
    game_key: str,
    uid: str,
    body: Mapping[str, Any],
    action: str,
) -> dict[str, Any]:
    instance = _instance(dependencies, game_key)
    if instance is None:
        return _no_game()
    runtime = _runtime(dependencies, instance)
    if runtime is None:
        return _no_runtime()
    blocked = _write_blocked(instance)
    if blocked is not None:
        return blocked
    request = {
        "occurrence_id": str(body.get("occurrence_id") or ""),
        "operator": uid,
        "reason": str(body.get("reason") or ""),
    }
    travel = (
        ruleset_travel.map_travel_context(dependencies, instance, uid)
        if action == "replace" else None
    )
    result = commit_scene_revision(
        instance, runtime, action, request, _rng(), travel,
        advance_adventure_world=dependencies.after_time_step,
    )
    await dependencies.save_instance(instance)
    return result


__all__ = [
    "commit_scene_revision",
    "replace_live",
    "revoke_live",
]
