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
from pathlib import Path
import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any, Awaitable, Callable
import uuid

from src.engine import module_hooks
from src.engine.module_state import ModuleStateError
from src.engine.modules import media, tactical_scene
from src.engine.participant_view import Viewer
from src.tactical_scene.codec import decode_tactical_scene_document
from src.tactical_scene.contract import TacticalSceneContractError
from src.tactical_scene.ops import TacticalSceneOpError
from src.tactical_scene.projection import actor_ref_key, project_tactical_scene_gm, project_tactical_scene_player
from src.webui.errors import error_payload
from src.tactical_scene.portrait_textures import npc_portrait_texture, player_portrait_texture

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


def scene_notifier(
    broadcast: Broadcast | None,
) -> Callable[[str, Any, dict[str, Any], dict[str, Any] | None], Awaitable[None]] | None:
    """The post-commit announcement, shaped for callers that may not import us.

    The wilderness map service creates scenes too, and it must announce them the
    same way this service does -- same event type, same per-viewer split.  It
    cannot import this module (a service-to-service edge is a reviewed
    dependency), so the composition side passes this closure in instead.  One
    implementation of the wire shape, two callers.
    """

    if broadcast is None:
        return None

    async def notify(
        game_key: str, instance: Any, summary: dict[str, Any],
        document: dict[str, Any] | None,
    ) -> None:
        await _broadcast_projection(broadcast, game_key, instance, summary, document)

    return notify


_TOKEN_MOVE_POSITION_KEYS = frozenset({"x", "y", "elevation", "level"})


def _seat_token_move_op(
    instance: Any, viewer: Viewer, op: Any,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Allow a seat to move only their own bound token on their manual turn."""

    if (
        not isinstance(op, dict)
        or op.get("kind") != "tactical_scene_placeable_update"
        or op.get("collection") != "tokens"
    ):
        return None, _error("tactical_scene_forbidden")
    uid = str(viewer.uid or "")
    if not viewer.is_seat or not uid or uid not in getattr(instance, "players", {}):
        return None, _error("tactical_scene_forbidden")
    scene_id = str(op.get("scene_id") or "")
    try:
        raw_scene = tactical_scene.scenes(instance).get(scene_id)
    except ModuleStateError:
        return None, _error("tactical_scene_invalid_payload")
    if not isinstance(raw_scene, Mapping):
        return None, _error("tactical_scene_not_found")
    flags = raw_scene.get("flags") if isinstance(raw_scene.get("flags"), Mapping) else {}
    turn = flags.get("table_turn") if isinstance(flags.get("table_turn"), Mapping) else {}
    order = turn.get("order") if isinstance(turn.get("order"), list) else []
    current = turn.get("current")
    if (
        not turn.get("active") or not order or isinstance(order, bool)
        or isinstance(current, bool) or not isinstance(current, int)
        or not 0 <= current < len(order)
    ):
        return None, _error("tactical_scene_forbidden")
    token_id = str(op.get("placeable_id") or "")
    if str(order[current]) != token_id:
        return None, _error("tactical_scene_forbidden")
    placeables = raw_scene.get("placeables") if isinstance(raw_scene.get("placeables"), Mapping) else {}
    tokens = placeables.get("tokens") if isinstance(placeables.get("tokens"), Mapping) else {}
    existing = tokens.get(token_id)
    if not isinstance(existing, Mapping):
        return None, _error("tactical_scene_placeable_not_found")
    actor_ref = existing.get("actor_ref") if isinstance(existing.get("actor_ref"), Mapping) else {}
    if str(actor_ref.get("kind") or "") != "player" or str(actor_ref.get("id") or "") != uid:
        return None, _error("tactical_scene_forbidden")
    incoming = op.get("placeable")
    if not isinstance(incoming, Mapping):
        return None, _error("tactical_scene_invalid_payload")
    if str(incoming.get("canonical_id") or token_id) != token_id:
        return None, _error("tactical_scene_forbidden")
    new_position = incoming.get("position")
    if not isinstance(new_position, Mapping):
        return None, _error("tactical_scene_invalid_payload")
    base_position = existing.get("position") if isinstance(existing.get("position"), Mapping) else {}
    position = deepcopy(dict(base_position))
    for key in _TOKEN_MOVE_POSITION_KEYS:
        if key in new_position:
            position[key] = new_position[key]
    merged = deepcopy(dict(existing))
    merged["position"] = position
    return {**op, "placeable": merged}, None


def _project_for_viewer(instance: Any, viewer: Viewer, document: Any) -> dict[str, Any] | None:
    if document is None:
        return None
    if viewer.is_gm:
        return project_tactical_scene_gm(document)
    owned: set[str] = set()
    placeables = document.get("placeables") if isinstance(document, Mapping) else None
    tokens = placeables.get("tokens") if isinstance(placeables, Mapping) else None
    if isinstance(tokens, Mapping):
        for token in tokens.values():
            ref = token.get("actor_ref") if isinstance(token, Mapping) else None
            if isinstance(ref, Mapping) and ref.get("kind") == "player" and str(ref.get("id") or "") == str(viewer.uid):
                owned.add(actor_ref_key(ref))
    return project_tactical_scene_player(
        document, uid=str(viewer.uid or ""), owned_actor_refs=owned,
    )


async def apply_tactical_scene_op(
    dependencies: TacticalSceneOpDependencies,
    game_key: str,
    viewer: Viewer,
    op: Any,
    *,
    expected_revision: Any,
    broadcast: Broadcast | None = None,
) -> dict[str, Any]:
    """Apply one GM write or a seat's current-token move, commit and broadcast."""

    if not viewer.is_gm and not viewer.is_seat:
        return _error("tactical_scene_forbidden")
    instance = dependencies.get_instance(game_key)
    if instance is None:
        return _error("tactical_scene_not_found")
    if not viewer.is_gm and (
        not isinstance(op, dict)
        or op.get("kind") != "tactical_scene_placeable_update"
        or op.get("collection") != "tokens"
    ):
        return _error("tactical_scene_forbidden")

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
            op_to_apply = op
            if not viewer.is_gm:
                op_to_apply, seat_error = _seat_token_move_op(instance, viewer, op)
                if seat_error is not None:
                    return seat_error
            try:
                summary = tactical_scene.apply_op(
                    instance, op_to_apply, expected_revision=expected_revision,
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
        "scene": _project_for_viewer(instance, viewer, document),
    }


_SAFE_TOKEN_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_ASSET_ID_RE = re.compile(r"^[0-9a-f]{32}(?:[0-9a-f]{32})?$")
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


_DEFAULT_QUICK_DIMENSIONS: dict[str, int] = {"width": 1600, "height": 1200}
ResolveBackgroundFile = Callable[[Any], Path | None]
#: Optional richer seam resolving a stored selection into ``(asset_ref, file)``;
#: when wired it also handles plugin map backgrounds (materialized locally).
ResolveBackgroundAsset = Callable[
    [Any], tuple[dict[str, str], Path | None] | None,
]


def _safe_token_id(prefix: str, raw: str, index: int) -> str:
    cleaned = _SAFE_TOKEN_ID_RE.sub("_", str(raw or "")).strip("_")[:48]
    return f"{prefix}.{cleaned or index}.{index}"


def _read_image_dimensions(path: Path | None) -> dict[str, int]:
    if path is None:
        return dict(_DEFAULT_QUICK_DIMENSIONS)
    try:
        from PIL import Image

        with Image.open(path) as img:
            w, h = img.size
            if int(w) > 0 and int(h) > 0:
                return {"width": int(w), "height": int(h)}
    except Exception:
        pass
    return dict(_DEFAULT_QUICK_DIMENSIONS)


def _optional_map_background(
    instance: Any,
    resolve_background_file: ResolveBackgroundFile | None = None,
    resolve_background_asset: ResolveBackgroundAsset | None = None,
) -> tuple[dict[str, str] | None, dict[str, int]]:
    raw = media.map_background(instance)
    if not isinstance(raw, dict):
        return None, dict(_DEFAULT_QUICK_DIMENSIONS)
    if resolve_background_asset is not None:
        resolved = resolve_background_asset(raw)
        if resolved is None:
            return None, dict(_DEFAULT_QUICK_DIMENSIONS)
        ref, bg_file = resolved
        if not isinstance(ref, dict) or not ref.get("asset_id"):
            return None, dict(_DEFAULT_QUICK_DIMENSIONS)
        return dict(ref), _read_image_dimensions(bg_file)
    kind = str(raw.get("kind") or "").strip()
    asset_id = str(raw.get("asset_id") or "").strip()
    if kind not in _QUICK_SOURCE_DIRS or not _ASSET_ID_RE.fullmatch(asset_id):
        return None, dict(_DEFAULT_QUICK_DIMENSIONS)
    bg_path: Path | None = None
    if resolve_background_file is not None:
        bg_path = resolve_background_file(raw)
        if bg_path is None:
            return None, dict(_DEFAULT_QUICK_DIMENSIONS)
    return (
        {
            "asset_id": asset_id,
            "digest": asset_id,
            "source_path": f"{_QUICK_SOURCE_DIRS[kind]}/{asset_id}.webp",
            "mime": "image/webp",
        },
        _read_image_dimensions(bg_path),
    )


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
    texture: dict[str, str] | None = None,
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
        "texture": texture,
        "display": {"name": display_name[:80]},
        "disposition": disposition,
        "hidden": False,
        "locked": False,
    }


def _is_alive_enemy(enemy: dict[str, Any]) -> bool:
    raw_hp = enemy.get("hp")
    if raw_hp is None:
        return True
    try:
        return int(raw_hp) > 0
    except (TypeError, ValueError):
        return True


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
            texture=player_portrait_texture(instance, str(uid)),
        )

    enemies: list[tuple[str, str]] = []
    for idx, enemy in enumerate(module_hooks.combat_roster(instance)):
        if isinstance(enemy, dict) and _is_alive_enemy(enemy):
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
            texture=npc_portrait_texture(instance, eid),
        )
    return tokens


async def create_quick_battle_scene(
    dependencies: TacticalSceneOpDependencies,
    game_key: str,
    viewer: Viewer,
    *,
    name: str = "",
    resolve_background_file: ResolveBackgroundFile | None = None,
    resolve_background_asset: ResolveBackgroundAsset | None = None,
    broadcast: Broadcast | None = None,
) -> dict[str, Any]:
    """Atomically create a ready-to-play tactical scene with auto-bound tokens and activate it."""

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

    async with instance.authoritative_write() as entered:
        if not entered:
            return _error("rewrite_in_progress")
        if dependencies.get_instance(game_key) is not instance:
            return _error("stale_run")
        async with instance._lock:
            try:
                before = tactical_scene.snapshot(instance)
                expected = tactical_scene.revision(instance)
                background, dimensions = _optional_map_background(
                    instance, resolve_background_file, resolve_background_asset,
                )
            except ModuleStateError:
                return _error("tactical_scene_invalid_payload")

            tokens = _collect_quick_tokens(instance, game_key)
            scene_doc: dict[str, Any] = {
                "schema_version": 1,
                "kind": "scene",
                "canonical_id": scene_id,
                "display_name": scene_title,
                "background": background,
                "dimensions": dimensions,
                "grid": dict(_QUICK_DEFAULT_GRID),
                "placeables": {"tokens": tokens},
            }
            try:
                created = tactical_scene.apply_op(
                    instance,
                    {"kind": "tactical_scene_create", "scene": scene_doc},
                    expected_revision=expected,
                )
                summary = tactical_scene.apply_op(
                    instance,
                    {"kind": "tactical_scene_set_active", "scene_id": scene_id},
                    expected_revision=int(created["revision"]),
                )
            except TacticalSceneOpError as exc:
                tactical_scene.restore(instance, before)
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
                document = _changed_document(instance, scene_id)
            except (ModuleStateError, TacticalSceneContractError):
                document = None

    await _broadcast_projection(broadcast, game_key, instance, summary, document)
    return {
        "ok": True,
        **summary,
        "scene": project_tactical_scene_gm(document) if document is not None else None,
        "scene_id": scene_id,
        "token_count": len(tokens),
        "has_background": background is not None,
    }


__all__ = ["TacticalSceneOpDependencies", "apply_tactical_scene_op", "create_quick_battle_scene"]