"""Minimal canonical state snapshots per hook and viewer (ABI v1 §6.1, L3b).

The guest receives a read-only snapshot trimmed by hook and by the calling
subject's visibility.  Default rule: a subject always sees its own entity in
full; non-GM viewers only see other entities by reference and display name.
``derive`` carries the subject only; ``resolve`` adds targets; the other hooks
add the small game summary.  Snapshots never include host module slots,
dialogue logs or wall-clock values.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

from ..mechanics_manifest import MECHANICS_HOOKS
from .diagnostics import MechanicsRuntimeError

SNAPSHOT_KEYS_BY_HOOK: Mapping[str, tuple[str, ...]] = {
    "derive": ("subject",),
    "available_actions": ("game", "subject"),
    "resolve": ("game", "subject", "targets"),
    "on_event": ("game", "subject"),
}

_REF_PREFIXES = ("player:", "npc:", "actor:")
_PRIVATE_ENTITY_FIELDS = frozenset({"control", "control_revision"})


def _invalid(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_payload_invalid", detail)


def parse_entity_ref(ref: Any) -> tuple[str, str]:
    """Split ``player:<id>`` / ``npc:<id>`` / ``actor:<id>`` into kind and id."""

    if not isinstance(ref, str) or not ref:
        raise _invalid("entity reference must be a non-empty string")
    for prefix in _REF_PREFIXES:
        if ref.startswith(prefix):
            identifier = ref[len(prefix):]
            if not identifier or identifier != identifier.strip():
                raise _invalid("entity reference id is invalid")
            return prefix[:-1], identifier
    raise _invalid("entity reference must use player:, npc: or actor: prefix")


def _lookup_entity(instance: Any, ref: str) -> tuple[Mapping[str, Any] | None, str]:
    kind, identifier = parse_entity_ref(ref)
    players = getattr(instance, "players", None) or {}
    npcs = getattr(instance, "npcs", None) or {}
    if kind == "player":
        entity = players.get(identifier) if isinstance(players, Mapping) else None
    elif kind == "npc":
        entity = npcs.get(identifier) if isinstance(npcs, Mapping) else None
    else:
        entity = None
        if isinstance(players, Mapping):
            entity = players.get(identifier)
        if entity is None and isinstance(npcs, Mapping):
            entity = npcs.get(identifier)
    return (entity if isinstance(entity, Mapping) else None), kind


def _sanitize_entity_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _sanitize_entity_value(item)
            for key, item in value.items()
            if isinstance(key, str)
            and key not in _PRIVATE_ENTITY_FIELDS
            and not key.startswith("_")
        }
    if isinstance(value, list):
        return [_sanitize_entity_value(item) for item in value]
    return deepcopy(value)


def _project_entity(entity: Mapping[str, Any], *, ref: str, full: bool) -> dict[str, Any]:
    if full:
        return _sanitize_entity_value(entity)
    name = entity.get("name")
    if not isinstance(name, str):
        display = entity.get("display_name")
        name = display if isinstance(display, str) else ""
    return {"ref": ref, "name": name}


def _game_summary(
    instance: Any,
    *,
    round_index: int | None = None,
    turn_index: int | None = None,
) -> dict[str, Any]:
    state = getattr(instance, "state", None)
    summary: dict[str, Any] = {
        "rule_id": str(getattr(instance, "rule_id", "") or ""),
        "state": str(getattr(state, "value", state) or ""),
        "world_id": str(getattr(instance, "world_id", "") or ""),
    }
    if isinstance(round_index, int) and not isinstance(round_index, bool):
        summary["round"] = round_index
    if isinstance(turn_index, int) and not isinstance(turn_index, bool):
        summary["turn"] = turn_index
    return summary


def build_canonical_state(
    instance: Any,
    *,
    hook: str,
    subject_ref: str,
    target_refs: Sequence[str] = (),
    viewer_is_gm: bool = False,
    round_index: int | None = None,
    turn_index: int | None = None,
) -> dict[str, Any]:
    """Project ``instance`` into the trimmed read-only canonical snapshot."""

    if hook not in MECHANICS_HOOKS or hook not in SNAPSHOT_KEYS_BY_HOOK:
        raise MechanicsRuntimeError("mechanics_unknown_hook", f"unsupported hook: {hook!r}")
    if not isinstance(subject_ref, str) or not subject_ref:
        raise _invalid("subject reference is required")
    keys = SNAPSHOT_KEYS_BY_HOOK[hook]
    parts: dict[str, Any] = {}
    if "game" in keys:
        parts["game"] = _game_summary(
            instance, round_index=round_index, turn_index=turn_index,
        )
    subject_entity, _ = _lookup_entity(instance, subject_ref)
    if subject_entity is None:
        raise _invalid("subject entity was not found")
    parts["subject"] = {
        "entity": _project_entity(subject_entity, ref=subject_ref, full=True),
        "ref": subject_ref,
    }
    if "targets" in keys:
        targets: list[dict[str, Any]] = []
        seen: set[str] = set()
        for ref in target_refs:
            if not isinstance(ref, str) or not ref:
                raise _invalid("target reference must be a non-empty string")
            if ref in seen:
                continue
            seen.add(ref)
            entity, _ = _lookup_entity(instance, ref)
            if entity is None:
                raise _invalid(f"target entity was not found: {ref}")
            full = bool(viewer_is_gm) or ref == subject_ref
            targets.append({"entity": _project_entity(entity, ref=ref, full=full), "ref": ref})
        parts["targets"] = targets
    return parts


__all__ = [
    "SNAPSHOT_KEYS_BY_HOOK",
    "build_canonical_state",
    "parse_entity_ref",
]
