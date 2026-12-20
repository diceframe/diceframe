"""Locale-side presentation summaries for class features.

``class_feature_catalog.summaries`` is display-only content: a mapping keyed
by ``<owner>:<feature_id>`` (for example ``class:cleric:potent_spellcasting``)
whose values are localized presentation text.  The owner prefix keeps feature
ids that are shared by several owners (``potent_spellcasting`` belongs to both
the cleric class and the evoker subclass) apart.  Nothing here is mechanics or
validation -- a missing, malformed or partial table is simply ignored so
callers fall back to the English catalog summary.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle

CATALOG_KIND = "class_feature_catalog"
CATALOG_ID = "srd_class_features"


def _normalized_summaries(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    summaries: dict[str, str] = {}
    for raw_key, raw_text in raw.items():
        if not isinstance(raw_key, str) or not isinstance(raw_text, str):
            continue
        key = raw_key.strip()
        text = raw_text.strip()
        if not key or not text:
            continue
        owner, separator, feature_id = key.rpartition(":")
        if not separator or not owner.strip() or not feature_id.strip():
            continue
        summaries[f"{owner.strip()}:{feature_id.strip()}"] = text
    return summaries


def _build_feature_summaries(bundle: LoadedRulesetBundle) -> dict[str, str]:
    catalog = bundle.get(CATALOG_KIND, CATALOG_ID)
    if not isinstance(catalog, Mapping):
        return {}
    return _normalized_summaries(catalog.get("summaries"))


def feature_summaries(bundle: LoadedRulesetBundle) -> dict[str, str]:
    """Every localized feature summary for this bundle's active locale."""

    return bundle.derived(
        "dnd2024.feature_summaries", lambda: _build_feature_summaries(bundle),
    )


def feature_summary(
    bundle: LoadedRulesetBundle, owner: Any, feature_id: Any, default: str = "",
) -> str:
    """One feature's localized summary, falling back to ``default``."""

    owner_text = str(owner or "").strip()
    feature_text = str(feature_id or "").strip()
    if owner_text and feature_text:
        text = feature_summaries(bundle).get(f"{owner_text}:{feature_text}")
        if text:
            return text
    return str(default or "")
