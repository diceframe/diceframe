"""Compat face of the display → canonical item identity table (ADR-0015 §2/§3).

The data and the loader live in `src.engine.item_names` because the ruleset
layer needs them and may not import `src.compat`. This module is the boundary
the ADR asks for — legacy saves and webui compatibility code read the mapping
here — and simply re-exports it, so there is exactly one table.

Nothing in normal business logic should call these; rules pass canonical keys.
"""

from __future__ import annotations

from src.engine.item_names import canonical_item_key, item_name_aliases

#: Display spelling (casefolded) → canonical key.
ITEM_NAME_ALIASES: dict[str, str] = item_name_aliases()

__all__ = ["ITEM_NAME_ALIASES", "canonical_item_key"]
