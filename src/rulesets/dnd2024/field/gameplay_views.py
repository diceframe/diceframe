"""Read-side projections attached to the gameplay view for the field layer."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .facts import scene_facts_view
from .narratives import narrative_reservations_view


def attach_gameplay_views(
    view: dict[str, Any],
    state: Mapping[str, Any],
    bundle: Any,
    spell_lookup: Any,
    viewer_id: str,
    viewer_is_gm: bool,
) -> None:
    """Attach field-owned projections without widening the runtime façade."""

    view["scene_facts"] = scene_facts_view(state, viewer_is_gm=viewer_is_gm)
    view["narrative_reservations"] = narrative_reservations_view(
        state, bundle, spell_lookup,
        viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
    )


__all__ = ["attach_gameplay_views"]
