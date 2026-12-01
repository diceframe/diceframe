"""GM-only Scene write service (scene-03).

Frozen contract: ``docs/internal/FVTT_COMPAT_WORKPLAN.md`` §6.8.

The service owns the write gate, identity fence, stale revision guard, save
rollback and post-commit SSE projection broadcast. It receives explicit
dependencies and never the WebAPI facade; the pure operation logic lives in
``src.tactical_scene.ops`` and the slot belongs to ``src.engine.modules.tactical_scene``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import re
from typing import Any, Awaitable, Callable
import uuid

from src.engine import module_hooks
from src.engine.module_state import ModuleStateError
from src.engine.modules import media, ruleset_runtime, tactical_scene
from src.engine.participant_view import Viewer
from src.tactical_scene.codec import decode_tactical_scene_document
from src.tactical_scene.contract import TacticalSceneContractError
from src.tactical_scene.ops import TacticalSceneOpError
from src.tactical_scene.projection import project_tactical_scene_gm, project_tactical_scene_player
from src.webui.errors import error_payload

#: ``ConnectionPool.broadcast(game_key, data, exclude_uid=..., private_uid=...)``.
Broadcast = Callable[..., Awaitable[None]]


@dataclass(frozen=True)
class TacticalSceneOpDependencies:
    """Explicit owner seams; no WebAPI facade and no transport objects."""

    get_instance: Callable[[str], Any | None]
    save_instance: Callable[[Any], Awaitable[None]]


def _error(code: str) -> dict[str, Any]:
    return error_payload(f"webui.services.tactical_scene_ops.{code}", code=code)


def _changed_document(instance: Any, scene_id: Any) -> dict[str, Any] | None:
    scenes = tactical_scene.scenes(instance)
    raw = scenes.get(scene_id) if isinstance(scene_id, str) else None
    if not isinstance(raw, dict):
        return None
    return decode_tactical_scene_document(raw)


async def _broadcast_projection(
    broadcast: Broadcast | None,
    game_key: str,
    instance: Any,
    summary: dict[str, Any],
    document: dict[str, Any] | None,
) -> None:
    """Broadcast the event projection per viewer whitelist, never the save."""

    if broadcast is None:
        return
    base = {
        "event_type": "tactical_scene_updated",
        "run_id": instance.run_id,
        "scene_id": summary["scene_id"],
        "revision": summary["revision"],
        "source_operation": summary["operation"],
    }
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if document is None:
        # A deleted scene has no projection; the event asks clients to re-read.
        seat_event = {**base, "visibility": "seat", "projection": None}
        gm_event = {**base, "visibility": "gm", "projection": None}
    else:
        seat_event = {
            **base,
            "visibility": "seat",
            # Ownership is resolved per viewer; the seat broadcast is fail-closed
            # (no owned actor refs), so an unreferenced actor stays null.
            "projection": project_tactical_scene_player(document, uid="", owned_actor_refs=set()),
        }
        gm_event = {**base, "visibility": "gm", "projection": project_tactical_scene_gm(document)}
    await broadcast(game_key, seat_event, exclude_uid=gm_uid)
    if gm_uid:
        await broadcast(game_key, gm_event, private_uid=gm_uid)


async def apply_tactical_scene_op(
    dependencies: TacticalSceneOpDependencies,
    game_key: str,
    viewer: Viewer,
    op: Any,
    *,
    expected_revision: Any,
    broadcast: Broadcast | None = None,
) -> dict[str, Any]:
    """Apply one GM write, commit it durably and broadcast its projection."""

    if not viewer.is_gm:
        return _error("tactical_scene_forbidden")
    instance = dependencies.get_instance(game_key)
    if instance is None:
        return _error("tactical_scene_not_found")

    async with instance.authoritative_write() as entered:
        if not entered:
            return _error("rewrite_in_progress")
        if dependencies.get_instance(game_key) is not instance:
            return _error("stale_run")
        async with instance._lock:
            try:
                before = tactical_scene.snapshot(instance)
            except ModuleStateError:
                return _error("tactical_scene_invalid_payload")
            try:
                summary = tactical_scene.apply_op(
                    instance, op, expected_revision=expected_revision,
                )
            except TacticalSceneOpError as exc:
                return _error(exc.code)
            try:
                await dependencies.save_instance(instance)
            except asyncio.CancelledError:
                tactical_scene.restore(instance, before)
                raise
            except Exception:
                tactical_scene.restore(instance, before)
                return _error("save_failed")
            try:
                document = _changed_document(instance, summary.get("scene_id"))
            except (ModuleStateError, TacticalSceneContractError):
                document = None

    await _broadcast_projection(broadcast, game_key, instance, summary, document)
    return {
        "ok": True,
        **summary,
        "scene": project_tactical_scene_gm(document) if document is not None else None,
    }


_SAFE_TOKEN_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_ASSET_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_QUICK_SOURCE_DIRS = {"upload": "map-backgrounds", "generated": "generated-images"}
_QUICK_DEFAULT_GRID: dict[str, Any] = {
    "type": "square",
    "size": 100,
    "scale": 1.0,
    "units": "ft",
    "color": "#6c8a9e",
    "alpha": 0.28,
    "distance": 5.0,
}


def _safe_token_id(prefix: str, raw: str, index: int) -> str:
    cleaned = _SAFE_TOKEN_ID_RE.sub("_", str(raw or "")).strip("_")[:48]
    return f"{prefix}.{cleaned or index}.{index}"


def _optional_map_background(instance: Any) -> dict[str, str] | None:
    raw = media.map_background(instance)
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "").strip()
    asset_id = str(raw.get("asset_id") or "").strip()
    if kind not in _QUICK_SOURCE_DIRS or not _ASSET_ID_RE.fullmatch(asset_id):
        return None
    return {
        "asset_id": asset_id,
        "digest": asset_id,
        "source_path": f"{_QUICK_SOURCE_DIRS[kind]}/{asset_id}.webp",
        "mime": "image/webp",
    }


def _build_quick_token(
    *,
    canonical_id: str,
    game_key: str,
    actor_kind: str,
    actor_id: str,
    display_name: str,
    x: float,
    y: float,
    disposition: int,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "kind": "token",
        "canonical_id": canonical_id,
        "actor_ref": {
            "source_kind": "game",
            "source_id": game_key,
            "kind": actor_kind,
            "id": actor_id,
            "digest": "",
        },
        "position": {"x": x, "y": y, "elevation": 0.0, "level": 0},
        "size": {"width": 1.0, "height": 1.0},
        "rotation": 0.0,
        "texture": None,
        "display": {"name": display_name[:80]},
        "disposition": disposition,
        "hidden": False,
        "locked": False,
    }


def _collect_quick_tokens(instance: Any, game_key: str) -> dict[str, dict[str, Any]]:
    tokens: dict[str, dict[str, Any]] = {}
    players = getattr(instance, "players", None) or {}
    for idx, (uid, info) in enumerate(players.items()):
        name = str((info or {}).get("character_name") or uid)
        tid = _safe_token_id("tok.p", str(uid), idx)
        tokens[tid] = _build_quick_token(
            canonical_id=tid,
            game_key=game_key,
            actor_kind="player",
            actor_id=str(uid),
            display_name=name,
            x=200.0 + (idx // 6) * 100.0,
            y=200.0 + (idx % 6) * 100.0,
            disposition=1,
        )

    enemies: list[tuple[str, str]] = []
    rs_state = ruleset_runtime.state(instance)
    combat = (rs_state or {}).get("combat") if isinstance(rs_state, dict) else None
    if isinstance(combat, dict) and combat.get("status") == "active":
        raw_enemies = combat.get("enemies")
        if isinstance(raw_enemies, dict):
            for eid, edata in raw_enemies.items():
                if isinstance(edata, dict) and int(edata.get("hp", 1) or 0) > 0:
                    enemies.append((str(eid), str(edata.get("name") or eid)))
    if not enemies:
        cview = module_hooks.combat_view(instance) or {}
        for idx, enemy in enumerate(cview.get("enemies") or []):
            if isinstance(enemy, dict):
                eid = str(enemy.get("id") or enemy.get("name") or f"enemy-{idx + 1}")
                ename = str(enemy.get("name") or eid)
                enemies.append((eid, ename))

    for idx, (eid, ename) in enumerate(enemies[:12]):
        tid = _safe_token_id("tok.e", eid, idx)
        tokens[tid] = _build_quick_token(
            canonical_id=tid,
            game_key=game_key,
            actor_kind="enemy",
            actor_id=eid,
            display_name=ename,
            x=1100.0 + (idx // 6) * 100.0,
            y=200.0 + (idx % 6) * 100.0,
            disposition=-1,
        )
    return tokens


async def create_quick_battle_scene(
    dependencies: TacticalSceneOpDependencies,
    game_key: str,
    viewer: Viewer,
    *,
    name: str = "",
    broadcast: Broadcast | None = None,
) -> dict[str, Any]:
    """Create a ready-to-play tactical scene with auto-bound party & enemy tokens and activate it."""

    if not viewer.is_gm:
        return _error("tactical_scene_forbidden")
    instance = dependencies.get_instance(game_key)
    if instance is None:
        return _error("tactical_scene_not_found")

    scene_id = f"quick.{uuid.uuid4().hex[:10]}"
    scene_title = str(name or "").strip()[:120]
    if not scene_title:
        narrative = module_hooks.narrative_view(instance) or {}
        scene_title = str(narrative.get("scene") or getattr(instance, "world_name", "") or "Quick Battle").strip()[:80]
    background = _optional_map_background(instance)
    tokens = _collect_quick_tokens(instance, game_key)
    scene_doc: dict[str, Any] = {
        "schema_version": 1,
        "kind": "scene",
        "canonical_id": scene_id,
        "display_name": scene_title,
        "background": background,
        "dimensions": {"width": 1600, "height": 1200},
        "grid": dict(_QUICK_DEFAULT_GRID),
        "placeables": {"tokens": tokens},
    }

    expected = tactical_scene.revision(instance)
    created = await apply_tactical_scene_op(
        dependencies,
        game_key,
        viewer,
        {"kind": "tactical_scene_create", "scene": scene_doc},
        expected_revision=expected,
        broadcast=broadcast,
    )
    if not created.get("ok"):
        return created

    activated = await apply_tactical_scene_op(
        dependencies,
        game_key,
        viewer,
        {"kind": "tactical_scene_set_active", "scene_id": scene_id},
        expected_revision=int(created["revision"]),
        broadcast=broadcast,
    )
    if not activated.get("ok"):
        return activated

    return {
        **activated,
        "scene_id": scene_id,
        "token_count": len(tokens),
        "has_background": background is not None,
    }


__all__ = ["TacticalSceneOpDependencies", "apply_tactical_scene_op", "create_quick_battle_scene"]