"""Display description lookup for item entities (locale overlay ``description``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle


def item_description(bundle: LoadedRulesetBundle, item_ref: Any) -> str | None:
    """Return the display description for ``item:<id>`` or ``<id>[@inst]``.

    Instance references (``item:<id>@inst-1``) resolve to the base item.
    Unknown, malformed or empty inputs return ``None``; never guesses.
    """

    raw = str(item_ref or "").strip()
    if raw.startswith("item:"):
        raw = raw[len("item:"):]
    item_id = raw.split("@", 1)[0].strip()
    if not item_id or ":" in item_id:
        return None
    entity = bundle.get("item", item_id)
    if not isinstance(entity, Mapping):
        return None
    description = entity.get("description")
    if isinstance(description, str) and description.strip():
        return description.strip()
    return None
