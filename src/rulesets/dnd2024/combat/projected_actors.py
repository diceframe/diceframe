"""Application of the legendary planning overlay to actor views.

``project_combat_after_events`` writes non-enemy actors' projected HP, temp HP
and conditions into a temporary combat overlay.  The view mixin calls this
leaf so the overlay stays outside the engine/resolution import graph.  Normal
combat state never carries the key, so this is a no-op outside planning.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .primitives import PROJECTED_ACTORS_KEY


def apply_projected_actor(
    combat: Mapping[str, Any], view: dict[str, Any], actor_id: str,
) -> dict[str, Any]:
    """Return ``view`` with the projected HP / temp HP / conditions applied."""

    overlay = combat.get(PROJECTED_ACTORS_KEY)
    if not isinstance(overlay, Mapping):
        return view
    row = overlay.get(str(actor_id))
    if not isinstance(row, Mapping):
        return view
    merged = dict(view)
    if "hp" in row:
        merged["hp"] = int(row.get("hp", 0) or 0)
    if "temp_hp" in row:
        merged["temp_hp"] = int(row.get("temp_hp", 0) or 0)
    if "conditions" in row:
        merged["conditions"] = deepcopy(row.get("conditions") or {})
    return merged


def attach_legendary_action_state(
    combat: Mapping[str, Any], view: dict[str, Any], actor_id: str,
) -> dict[str, Any]:
    """Attach live legendary-action remaining uses to an enemy actor view."""

    if not view.get("legendary_actions"):
        return view
    state = (combat.get("legendary_actions") or {}).get(actor_id) or {}
    view["legendary_action_state"] = {
        "uses_left": int(state.get(
            "uses_left", view.get("legendary_action_uses", 0),
        ) or 0),
        "options_used": list(state.get("options_used") or []),
    }
    return view
