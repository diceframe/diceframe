"""Pure derivation of game scene instances from portable scene templates (T05).

Boundary:

- geometry / anchors belong to the portable scene template (``tactical-scene-v1``);
- composition belongs to encounters and the rules runtime: this module never
  spawns combat enemies, mutates ``instance.npcs`` or queues rewards;
- the per-game ``scene_id`` is derived deterministically from the template's
  source identity and entity id, so two narrative nodes referencing the same
  ``scene:`` entity share one persistent map instance (GM edits, opened doors
  and moved tokens survive re-entry).

Ref parsing always goes through ``src.content_modules.refs``; names are never
matched to guess an actor binding.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
import hashlib
from typing import Any

from src.content_modules.refs import PORTABLE_SCENE_SCHEMA, parse_content_ref
from src.tactical_scene.codec import decode_tactical_scene_document
from src.tactical_scene.portrait_textures import (
    npc_portrait_texture,
    player_portrait_texture,
)


def scene_source_identity(resolution: Any, fallback: str) -> str:
    """Deterministic ``<kind>:<id>`` source identity for a resolution.

    ``AdventureResolution.source_label`` is a method on some versions and a
    property on others; never stringify a bound method (its repr carries a
    memory address, which would break scene_id stability across reloads).
    """

    source_kind = str(getattr(resolution, "source_kind", "") or "").strip()
    source_id = str(getattr(resolution, "source_id", "") or "").strip()
    if source_kind:
        return f"{source_kind}:{source_id}" if source_id else source_kind
    label = getattr(resolution, "source_label", None)
    value = label() if callable(label) else label
    return str(value or fallback)


def stable_portable_scene_id(source_identity: str, entity_id: str) -> str:
    """Deterministic canonical scene id for one template in one game."""

    key = f"{str(source_identity or '').strip()}|{entity_id}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return f"modscene.{digest}"


def lookup_node_scene_template(
    entities: Mapping[str, Any] | None,
    scene_ref: Any,
    *,
    default_source: str,
) -> tuple[str, Mapping[str, Any], str] | None:
    """Resolve a node ``scene_ref`` to ``(entity_id, payload, fallback_name)``.

    Returns ``None`` when the reference is not a scene entity, the bundle has
    no such entity, or the entity is a plain narrative (non-portable) scene.
    Raises ``ValueError`` when ``scene_ref`` itself is malformed or declares
    ``tactical-scene-v1`` without a mapping ``tactical_scene`` payload.
    """

    if scene_ref is None or scene_ref == "":
        return None
    ref = parse_content_ref(scene_ref, default_source=default_source)
    if ref.kind != "scene" or not isinstance(entities, Mapping):
        return None
    scenes = entities.get("scene")
    if not isinstance(scenes, Mapping):
        return None
    entity = scenes.get(ref.id)
    if not isinstance(entity, Mapping):
        return None
    if entity.get("spec") != PORTABLE_SCENE_SCHEMA:
        return None
    payload = entity.get("tactical_scene")
    if not isinstance(payload, Mapping):
        raise ValueError(f"portable scene template {ref.id!r} has no tactical_scene object")
    fallback_name = str(entity.get("name") or payload.get("display_name") or ref.id)
    return ref.id, payload, fallback_name


def _match_npc_key(npcs: Mapping[str, Any], target: str) -> str | None:
    """Exact key or declared npc id match in ``instance.npcs``; never by name."""

    if not target:
        return None
    row = npcs.get(target)
    if isinstance(row, Mapping):
        return target
    for key in sorted(npcs, key=str):
        candidate = npcs[key]
        if isinstance(candidate, Mapping) and str(
            candidate.get("id") or candidate.get("npc_id") or ""
        ) == target:
            return str(key)
    return None


def _bound_ref(game_key: str, kind: str, actor_id: str) -> dict[str, str]:
    return {
        "source_kind": "game",
        "source_id": game_key,
        "kind": kind,
        "id": actor_id,
        "digest": "",
    }


def build_materialized_scene_document(
    payload: Mapping[str, Any],
    *,
    scene_id: str,
    fallback_name: str,
    instance: Any,
    game_key: str,
) -> dict[str, Any]:
    """Derive a validated instance scene document from a sanitized template.

    Only exact-id matches to an existing player uid or ``instance.npcs`` key/id
    are bound into ``actor_ref``; unmatched tokens keep their template shape and
    positions.  A bound token only receives a portrait ``texture`` when the
    template itself left ``texture`` empty.
    """

    if not isinstance(payload, Mapping):
        raise ValueError("portable scene template payload must be an object")
    document = deepcopy(dict(payload))
    document["canonical_id"] = scene_id
    if not str(document.get("display_name") or "").strip() and fallback_name:
        document["display_name"] = str(fallback_name)[:160]

    players = getattr(instance, "players", None)
    players = players if isinstance(players, Mapping) else {}
    npcs = getattr(instance, "npcs", None)
    npcs = npcs if isinstance(npcs, Mapping) else {}
    bound_game_key = str(game_key or getattr(instance, "game_key", "") or "")

    placeables = document.get("placeables")
    tokens = placeables.get("tokens") if isinstance(placeables, Mapping) else None
    if isinstance(tokens, Mapping):
        for token in tokens.values():
            if not isinstance(token, dict):
                continue
            actor_ref = token.get("actor_ref")
            if not isinstance(actor_ref, Mapping):
                continue
            ref_kind = str(actor_ref.get("kind") or "")
            ref_id = str(actor_ref.get("id") or "")
            if ref_kind == "player" and ref_id in players:
                token["actor_ref"] = _bound_ref(bound_game_key, "player", ref_id)
                if token.get("texture") is None:
                    token["texture"] = player_portrait_texture(instance, ref_id)
            elif ref_kind != "player":
                npc_key = _match_npc_key(npcs, ref_id)
                if npc_key is not None:
                    token["actor_ref"] = _bound_ref(bound_game_key, "npc", npc_key)
                    if token.get("texture") is None:
                        token["texture"] = npc_portrait_texture(instance, npc_key)

    return decode_tactical_scene_document(document)


__all__ = [
    "build_materialized_scene_document",
    "lookup_node_scene_template",
    "scene_source_identity",
    "stable_portable_scene_id",
]
