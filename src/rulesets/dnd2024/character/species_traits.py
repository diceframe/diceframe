"""Display rows for species traits (locale overlay labels and descriptions)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle

from .primitives import humanize_id


def species_trait_rows(
    bundle: LoadedRulesetBundle, species_ref: Any,
) -> list[dict[str, str]]:
    """One row per declared species trait, in declaration order.

    Display only: labels and descriptions come from the species entity's
    locale overlay (``labels`` / ``descriptions`` keyed by trait id).  A
    malformed or unknown species yields an empty list rather than guessing.
    """

    raw = str(species_ref or "").strip()
    species_id = raw.split(":", 1)[-1].strip()
    if not species_id:
        return []
    entity = bundle.get("species", species_id)
    if not isinstance(entity, Mapping):
        return []
    raw_labels = entity.get("labels")
    labels: Mapping[str, Any] = raw_labels if isinstance(raw_labels, Mapping) else {}
    raw_descriptions = entity.get("descriptions")
    descriptions: Mapping[str, Any] = (
        raw_descriptions if isinstance(raw_descriptions, Mapping) else {}
    )
    raw_traits = entity.get("traits")
    if not isinstance(raw_traits, list):
        return []
    rows: list[dict[str, str]] = []
    for trait in raw_traits:
        if not isinstance(trait, Mapping):
            continue
        trait_id = trait.get("id")
        if not isinstance(trait_id, str) or not trait_id.strip():
            continue
        trait_id = trait_id.strip()
        label = labels.get(trait_id)
        name = (
            label.strip()
            if isinstance(label, str) and label.strip()
            else humanize_id(trait_id)
        )
        description = descriptions.get(trait_id)
        source_ref = trait.get("source_ref")
        automation = trait.get("automation_level")
        rows.append({
            "id": trait_id,
            "name": name,
            "description": description.strip() if isinstance(description, str) else "",
            "source_ref": source_ref if isinstance(source_ref, str) else "",
            "automation_level": automation if isinstance(automation, str) else "",
        })
    return rows
