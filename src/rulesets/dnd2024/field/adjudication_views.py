"""Viewer-aware projection of pending and resolved spell adjudications.

Only the GM and the caster's own seat may see an entry.  The GM gets the full
briefing (spell text, metadata, hint, material advisory and the ready-to-send
resolve action) while a player sees only their own entries, with no GM hint,
no inventory advisory and no GM action.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..spells.adjudications import adjudication_entry
from ..combat.primitives import world_minutes
from ..combat.revive_window import died_at_minute, effective_dead_minutes
from .adjudications import RESOLVE_INTENT_TYPE, viewer_actor_id
from .communications import comms_view
from .facts import scene_facts_view
from .world_effects import world_effects_view


def _viewer_actor_id(viewer_id: str) -> str:
    return viewer_actor_id(viewer_id)


def _spell_meta(spell: Mapping[str, Any] | None) -> dict[str, Any]:
    source = spell if isinstance(spell, Mapping) else {}
    return {
        "spell_name": str(source.get("name") or ""),
        "level": int(source.get("level") or 0),
        "description": str(source.get("description") or ""),
        "school": str(source.get("school") or ""),
        "casting_time": str(source.get("casting_time") or ""),
        "range_text": str(source.get("range") or ""),
        "duration": str(source.get("duration") or ""),
        "concentration": bool(source.get("concentration")),
        "components": [
            str(component) for component in (source.get("components") or [])
        ],
        "material_text": str(source.get("material_text") or ""),
    }


def adjudications_view(
    state: Mapping[str, Any] | None, bundle: Any, spells: Any, *,
    viewer_id: str = "", viewer_is_gm: bool = False,
) -> list[dict[str, Any]]:
    """Project adjudication records for one viewer."""

    records = state.get("adjudications") if isinstance(state, Mapping) else None
    if not isinstance(records, Mapping):
        return []
    own_actor_id = _viewer_actor_id(viewer_id)
    items: list[dict[str, Any]] = []
    for record in records.values():
        if not isinstance(record, Mapping):
            continue
        actor_id = str(record.get("actor_id") or "")
        if not viewer_is_gm and actor_id != own_actor_id:
            continue
        spell_ref = str(record.get("spell_ref") or "")
        spell = spells.get(spell_ref) if spells is not None else None
        if not isinstance(spell, Mapping):
            continue
        status = str(record.get("status") or "pending")
        item: dict[str, Any] = {
            "adjudication_id": str(record.get("adjudication_id") or ""),
            "status": status,
            "actor_id": actor_id,
            "spell_ref": spell_ref,
            "slot_level": int(record.get("slot_level") or 0),
            "ritual": bool(record.get("ritual")),
            "target_ids": deepcopy(list(record.get("target_ids") or [])),
            "declarations": deepcopy(list(record.get("declarations") or [])),
            "auto_facts": deepcopy(list(record.get("auto_facts") or [])),
            "branch": str(record.get("branch") or ""),
            "request_text": str(record.get("request_text") or ""),
            "created_at_minute": int(record.get("created_at_minute") or 0),
            **_spell_meta(spell),
        }
        if "resolved_at_minute" in record:
            item["resolved_at_minute"] = int(record.get("resolved_at_minute") or 0)
        if status == "resolved":
            item["text"] = str(record.get("text") or "")
        if viewer_is_gm and status == "pending":
            spell_id = spell_ref.removeprefix("spell:")
            entry = adjudication_entry(bundle, spell_id) or {}
            item["hint"] = str(entry.get("hint") or "")
            item["material_check"] = str(record.get("material_check") or "ok")
            item["actions"] = {
                "resolve": {
                    "type": RESOLVE_INTENT_TYPE,
                    "adjudication_id": str(record.get("adjudication_id") or ""),
                },
            }
        items.append(item)
    return items


def dead_times_view(
    instance: Any, combat: Any, *, viewer_is_gm: bool = False,
    now_minute: int | None = None,
) -> list[dict[str, Any]]:
    """GM-only list of dead players and whether their death time is known.

    An unknown death time (no ``died_at``) is what blocks a revive with
    ``death_time_unknown``; the GM panel and the GM Agent tool both read this
    row shape to decide whose corpse needs a ruling.
    """

    if not viewer_is_gm or instance is None:
        return []
    players = getattr(instance, "players", None) or {}
    now = int(world_minutes(instance) if now_minute is None else now_minute)
    rows: list[dict[str, Any]] = []
    for uid in sorted(players):
        sheet = instance.get_character_sheet(uid)
        if not isinstance(sheet, Mapping):
            continue
        canonical = sheet.get("ruleset_character")
        canonical = canonical if isinstance(canonical, Mapping) else sheet
        conditions = canonical.get("conditions")
        dead = conditions.get("dead") if isinstance(conditions, Mapping) else None
        if not isinstance(dead, Mapping):
            continue
        actor_id = f"player:{uid}"
        died_at = died_at_minute(dead)
        elapsed = None
        if died_at is not None:
            elapsed = effective_dead_minutes(
                dead, combat=combat, actor_id=actor_id, now_minute=now,
            )
        rows.append({
            "target_id": actor_id,
            "name": str((players.get(uid) or {}).get("character_name") or uid),
            "died_at": died_at,
            "known": died_at is not None,
            "dead_minutes": elapsed,
        })
    return rows


def attach_gameplay_views(
    view: dict[str, Any], state: Mapping[str, Any] | None, bundle: Any,
    spells: Any, *, viewer_id: str = "", viewer_is_gm: bool = False,
    instance: Any = None, now_minute: int | None = None,
) -> None:
    """Attach scene facts, adjudications, communications and death times."""

    view["scene_facts"] = scene_facts_view(state, viewer_is_gm=viewer_is_gm)
    view["adjudications"] = adjudications_view(
        state, bundle, spells, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
    )
    view["world_effects"] = world_effects_view(
        state, bundle, spells, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
    )
    view["communications"] = comms_view(
        state, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm, instance=instance,
    )
    view["dead_times"] = dead_times_view(
        instance, (state or {}).get("combat") if isinstance(state, Mapping) else None,
        viewer_is_gm=viewer_is_gm, now_minute=now_minute,
    )


__all__ = ["adjudications_view", "attach_gameplay_views", "dead_times_view"]
