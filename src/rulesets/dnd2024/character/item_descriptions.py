"""Display description lookup for item entities (locale overlay ``description``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle

from .item_condition import BROKEN_KEY, BROKEN_REASON_KEY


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


def enrich_llm_item_rows(
    sheet: dict[str, Any], canonical: Mapping[str, Any], bundle: LoadedRulesetBundle,
) -> None:
    """Attach display description and canonical broken mark to a view copy.

    Called only on the LLM state-view copy (never on the live sheet): rows are
    replaced by fresh dicts so presentation text and the mirrored broken flag
    cannot leak into persisted character state.  The broken flag comes from
    canonical ``item_state`` so the narrator sees the authoritative condition
    even before a live sheet was touched.
    """

    equipment = canonical.get("equipment")
    state = equipment.get("item_state") if isinstance(equipment, Mapping) else None
    for bucket in ("equipment", "inventory"):
        rows = sheet.get(bucket)
        if not isinstance(rows, list):
            continue
        enriched: list[Any] = []
        for row in rows:
            if not isinstance(row, Mapping):
                enriched.append(row)
                continue
            copy = dict(row)
            instance_id = str(copy.get("instance_id") or "")
            entry = state.get(instance_id) if isinstance(state, Mapping) else None
            if isinstance(entry, Mapping) and entry.get(BROKEN_KEY) is True:
                copy[BROKEN_KEY] = True
                reason = str(entry.get(BROKEN_REASON_KEY) or "")
                if reason:
                    copy[BROKEN_REASON_KEY] = reason
            item_ref = str(copy.get("item_ref") or "")
            if item_ref:
                description = item_description(bundle, item_ref)
                if description:
                    copy["description"] = description
            enriched.append(copy)
        sheet[bucket] = enriched
