"""Shape definitions and normalization for scene-fact intents.

The row validators live here so ``field/facts.py`` stays focused on the
intent -> event -> reducer flow.  Every refusal is a ``SceneFactError`` with
a stable snake_case code; callers translate it into the intent response.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..combat.light import normalize_ambient
from ..combat.primitives import CombatIntentError
from ..combat.spatial_walls import SpatialError

SCENE_INTENT_TYPES = frozenset({"scene.fact.set", "scene.fact.clear"})
FACT_KINDS = frozenset({
    "ambient_light", "light_sources", "discovery_dc", "special_senses",
    "object_effects", "area_effects",
})
DICT_FACT_KINDS = frozenset({
    "light_sources", "special_senses", "object_effects", "area_effects",
})
DEFAULT_SCENE_ID = "current"
SCENE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
MAX_LABEL = 80
MAX_REASON = 200
MAX_FACT_ID = 160


class SceneFactError(Exception):
    """A refused scene-fact intent; ``code`` is a stable snake_case refusal."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _invalid(message: str) -> SceneFactError:
    return SceneFactError("scene_fact_invalid", message)


def _unknown_kind(kind: Any) -> SceneFactError:
    return SceneFactError(
        "scene_fact_unknown_kind", f"unknown scene fact kind: {kind!r}",
    )


def active_scene_id(state: Mapping[str, Any] | None) -> str:
    """The scene a projection shows: the active one, or the derived fallback."""

    scenes = state.get("scenes") if isinstance(state, Mapping) else None
    if not isinstance(scenes, Mapping) or not scenes:
        return DEFAULT_SCENE_ID
    scene_id = next(
        (
            str(key) for key, value in scenes.items()
            if isinstance(value, Mapping) and value.get("active") is True
        ),
        "",
    )
    if not scene_id:
        scene_id = DEFAULT_SCENE_ID if DEFAULT_SCENE_ID in scenes else str(next(iter(scenes)))
    return scene_id


def scene_id_from(raw: Any, *, default: str = DEFAULT_SCENE_ID) -> str:
    if raw is None:
        return default
    if not isinstance(raw, str) or not SCENE_ID_RE.fullmatch(raw):
        raise _invalid("scene_id must match [a-z0-9][a-z0-9_.-]*")
    return raw


def _visibility(raw: Any, default: str) -> str:
    if raw is None:
        return default
    if raw not in {"public", "gm"}:
        raise _invalid("visibility must be public or gm")
    return str(raw)


def _text(raw: Any, name: str, *, max_len: int) -> str:
    if not isinstance(raw, str):
        raise _invalid(f"{name} must be a string")
    value = raw.strip()
    if not value or len(value) > max_len:
        raise _invalid(f"{name} must be 1 to {max_len} characters")
    return value


def _integer(raw: Any, name: str, low: int, high: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise _invalid(f"{name} must be an integer")
    if not low <= raw <= high:
        raise _invalid(f"{name} must be between {low} and {high}")
    return raw


def _reject_extra(fact: Mapping[str, Any], allowed: set[str]) -> None:
    extra = sorted(str(key) for key in fact if key not in allowed)
    if extra:
        raise _invalid(f"unknown fields: {', '.join(extra)}")


def _normalize_fact(instance: Any, fact: Any) -> tuple[str, str, dict[str, Any], str]:
    if not isinstance(fact, Mapping):
        raise _invalid("fact must be an object")
    kind = fact.get("kind")
    if not isinstance(kind, str) or not kind:
        raise _invalid("fact.kind is required")
    if kind not in FACT_KINDS:
        raise _unknown_kind(kind)
    if kind == "ambient_light":
        _reject_extra(fact, {"kind", "level", "visibility"})
        raw_level = fact.get("level")
        if raw_level is None:
            raise _invalid("ambient_light.level is required")
        try:
            level = normalize_ambient(raw_level)
        except SpatialError:
            raise _invalid("ambient_light.level must be bright, dim, or dark") from None
        if level is None:
            raise _invalid("ambient_light.level must be bright, dim, or dark")
        visibility = _visibility(fact.get("visibility"), "public")
        return kind, "", {"level": level, "visibility": visibility}, visibility
    if kind == "light_sources":
        _reject_extra(fact, {
            "kind", "id", "label", "ref", "radius_ft", "level",
            "dim_radius_ft", "anchor_actor_id", "expires_at_minute",
            "visibility",
        })
        light_id = fact.get("id")
        if not isinstance(light_id, str) or not SCENE_ID_RE.fullmatch(light_id):
            raise _invalid("light_sources.id must match [a-z0-9][a-z0-9_.-]*")
        level = fact.get("level")
        if level not in {"bright", "dim"}:
            raise _invalid("light_sources.level must be bright or dim")
        row: dict[str, Any] = {
            "id": light_id,
            "radius_ft": _integer(fact.get("radius_ft"), "light_sources.radius_ft", 5, 120),
            "level": str(level),
        }
        if fact.get("dim_radius_ft") is not None:
            row["dim_radius_ft"] = _integer(
                fact.get("dim_radius_ft"), "light_sources.dim_radius_ft", 0, 300,
            )
        if fact.get("anchor_actor_id") is not None:
            row["anchor_actor_id"] = _text(
                fact.get("anchor_actor_id"), "light_sources.anchor_actor_id",
                max_len=120,
            )
        if fact.get("label") is not None:
            row["label"] = _text(fact.get("label"), "light_sources.label", max_len=MAX_LABEL)
        if fact.get("ref") is not None:
            ref = fact.get("ref")
            if (
                not isinstance(ref, str)
                or not ref.startswith("spell:")
                or len(ref) <= len("spell:")
                or len(ref) > 120
            ):
                raise _invalid("light_sources.ref must look like spell:<id>")
            row["ref"] = ref
        if fact.get("expires_at_minute") is not None:
            expires = _integer(
                fact.get("expires_at_minute"), "light_sources.expires_at_minute",
                0, 10**9,
            )
            row["expires_at_minute"] = expires
        visibility = _visibility(fact.get("visibility"), "public")
        row["visibility"] = visibility
        return kind, light_id, row, visibility
    if kind == "discovery_dc":
        _reject_extra(fact, {"kind", "dc", "reason", "visibility"})
        visibility = _visibility(fact.get("visibility"), "gm")
        return kind, "", {
            "dc": _integer(fact.get("dc"), "discovery_dc.dc", 1, 100),
            "reason": _text(fact.get("reason"), "discovery_dc.reason", max_len=MAX_REASON),
            "visibility": visibility,
        }, visibility
    if kind in {"object_effects", "area_effects"}:
        allowed = {
            "kind", "id", "label", "effect", "ref", "detail",
            "source_actor_id", "adjudication_id", "expires_at_minute",
            "visibility",
        }
        if kind == "area_effects":
            allowed.add("radius_ft")
        _reject_extra(fact, allowed)
        effect_id = fact.get("id")
        if (
            not isinstance(effect_id, str) or len(effect_id) > MAX_FACT_ID
            or not SCENE_ID_RE.fullmatch(effect_id)
        ):
            raise _invalid(f"{kind}.id must match [a-z0-9][a-z0-9_.-]*")
        effect = _text(fact.get("effect"), f"{kind}.effect", max_len=64)
        if not SCENE_ID_RE.fullmatch(effect):
            raise _invalid(f"{kind}.effect must match [a-z0-9][a-z0-9_.-]*")
        row: dict[str, Any] = {
            "id": effect_id,
            "label": _text(fact.get("label"), f"{kind}.label", max_len=MAX_LABEL),
            "effect": effect,
        }
        if kind == "area_effects":
            row["radius_ft"] = _integer(
                fact.get("radius_ft"), "area_effects.radius_ft", 5, 300,
            )
        if fact.get("ref") is not None:
            ref = fact.get("ref")
            if (
                not isinstance(ref, str)
                or not ref.startswith("spell:")
                or len(ref) <= len("spell:")
                or len(ref) > 120
            ):
                raise _invalid(f"{kind}.ref must look like spell:<id>")
            row["ref"] = ref
        if fact.get("detail") is not None:
            detail = fact.get("detail")
            if not isinstance(detail, Mapping):
                raise _invalid(f"{kind}.detail must be an object")
            row["detail"] = deepcopy(dict(detail))
        for key in ("source_actor_id", "adjudication_id"):
            if fact.get(key) is not None:
                row[key] = _text(fact.get(key), f"{kind}.{key}", max_len=120)
        if fact.get("expires_at_minute") is not None:
            row["expires_at_minute"] = _integer(
                fact.get("expires_at_minute"), f"{kind}.expires_at_minute",
                0, 10**9,
            )
        visibility = _visibility(fact.get("visibility"), "public")
        row["visibility"] = visibility
        return kind, effect_id, row, visibility
    if kind != "special_senses":
        raise _unknown_kind(kind)
    _reject_extra(fact, {
        "kind", "actor_id", "code", "range_ft", "label", "visibility",
    })
    actor_id = fact.get("actor_id")
    if (
        not isinstance(actor_id, str)
        or not actor_id.startswith("player:")
        or actor_id.removeprefix("player:") not in (getattr(instance, "players", {}) or {})
    ):
        raise _invalid("special_senses.actor_id must name an existing player")
    code = _text(fact.get("code"), "special_senses.code", max_len=32)
    row = {
        "actor_id": actor_id,
        "code": code,
        "range_ft": _integer(fact.get("range_ft"), "special_senses.range_ft", 5, 300),
    }
    if fact.get("label") is not None:
        row["label"] = _text(fact.get("label"), "special_senses.label", max_len=MAX_LABEL)
    visibility = _visibility(fact.get("visibility"), "public")
    row["visibility"] = visibility
    return kind, f"{actor_id}:{code}", row, visibility


def _normalize_label(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise _invalid("label must be a string")
    value = raw.strip()
    if not value or len(value) > MAX_REASON:
        raise _invalid(f"label must be 1 to {MAX_REASON} characters")
    return value


def _normalize_reason(raw: Any) -> str:
    if raw is None:
        return "gm"
    return _text(raw, "reason", max_len=MAX_REASON)


def normalize_scene_action(
    instance: Any, intent: Mapping[str, Any], *,
    default_scene_id: str = DEFAULT_SCENE_ID,
) -> dict[str, Any]:
    intent_type = str(intent.get("type") or "")
    if intent_type == "scene.fact.set":
        allowed = {
            "type", "intent_id", "expected_version", "submitted_by",
            "scene_id", "label", "fact",
        }
        extra = sorted(str(key) for key in intent if key not in allowed)
        if extra:
            raise _invalid(f"unknown fields: {', '.join(extra)}")
        kind, fact_id, value, visibility = _normalize_fact(instance, intent.get("fact"))
        return {
            "type": intent_type,
            "scene_id": scene_id_from(
                intent.get("scene_id"), default=default_scene_id,
            ),
            "label": _normalize_label(intent.get("label")),
            "fact_kind": kind,
            "fact_id": fact_id,
            "value": value,
            "visibility": visibility,
        }
    if intent_type == "scene.fact.clear":
        allowed = {
            "type", "intent_id", "expected_version", "submitted_by",
            "scene_id", "fact_kind", "fact_id", "reason",
        }
        extra = sorted(str(key) for key in intent if key not in allowed)
        if extra:
            raise _invalid(f"unknown fields: {', '.join(extra)}")
        fact_kind = intent.get("fact_kind")
        if not isinstance(fact_kind, str) or not fact_kind:
            raise _invalid("fact_kind is required")
        if fact_kind not in FACT_KINDS:
            raise _unknown_kind(fact_kind)
        raw_fact_id = intent.get("fact_id")
        fact_id = ""
        if raw_fact_id not in (None, ""):
            if not isinstance(raw_fact_id, str) or len(raw_fact_id.strip()) > MAX_FACT_ID:
                raise _invalid(f"fact_id must be at most {MAX_FACT_ID} characters")
            fact_id = raw_fact_id.strip()
            if fact_kind not in DICT_FACT_KINDS:
                raise _invalid("fact_id is only valid for stored per-id facts")
        return {
            "type": intent_type,
            "scene_id": scene_id_from(
                intent.get("scene_id"), default=default_scene_id,
            ),
            "fact_kind": fact_kind,
            "fact_id": fact_id,
            "reason": _normalize_reason(intent.get("reason")),
        }
    raise _invalid("not a scene fact intent")

__all__ = [
    "DEFAULT_SCENE_ID",
    "active_scene_id",
    "DICT_FACT_KINDS",
    "FACT_KINDS",
    "MAX_FACT_ID",
    "MAX_LABEL",
    "MAX_REASON",
    "SCENE_ID_RE",
    "SCENE_INTENT_TYPES",
    "SceneFactError",
    "normalize_scene_action",
    "scene_id_from",
]
