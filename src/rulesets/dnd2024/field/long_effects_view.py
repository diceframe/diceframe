"""Viewer-aware projection of character-level long effects.

A long effect lives on the canonical character and may be:
* timed (``expires_at`` is an integer world minute), or
* permanent (``expires_at`` is ``None`` and ``duration`` is one of the
  permanent markers), or
* GM-only (``visibility == "gm"``).

The projection is the single place that answers "which entries does this
viewer see right now": expired timed entries are dropped, permanent entries
are kept, and GM-only entries are hidden from every non-GM viewer.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any


def project_long_effects(
    character: Any, now_minutes: int, viewer_is_gm: bool,
) -> dict[str, Any]:
    """The long-effect entries ``viewer_is_gm`` may see at ``now_minutes``."""

    raw = (character or {}).get("long_effects")
    if not isinstance(raw, Mapping):
        return {}
    projected: dict[str, Any] = {}
    for effect_id, effect in raw.items():
        if not isinstance(effect, Mapping):
            continue
        if not viewer_is_gm and str(effect.get("visibility") or "") == "gm":
            continue
        expires = effect.get("expires_at")
        if (
            isinstance(expires, int)
            and not isinstance(expires, bool)
            and now_minutes >= expires
        ):
            continue
        projected[str(effect_id)] = deepcopy(dict(effect))
    return projected


__all__ = ["project_long_effects"]
