"""The feat pool: one kind, read by enumeration.

Feats used to live in two kinds -- seven as ``feat`` entities and thirteen rows
inside one ``advancement_feat_catalog`` -- so "the pool" did not exist at the
assembly layer: a consumer had to read both kinds *and* know the catalog's
entity id.  A new catalog (the three books, a third party) therefore needed a
code change to be seen at all; that is GAP-53.

Now every feat is a ``feat`` entity and the pool is ``bundle.list("feat")``.
``bundle`` already rejects two entities with the same ``(kind, id)``, so
"one pool, one kind" holds without a second guarantee here.

The closed category vocabulary replaces what the old catalog's key set used to
guarantee: a misspelt category used to make a feat vanish from every pool
silently, because nothing owned the list of valid categories.  A hard error at
read time is the fail-closed version of that guarantee.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.rulesets.bundle import LoadedRulesetBundle


#: The four categories are mutually exclusive by meaning: an origin feat comes
#: from a background or species, the other three are what advancement slots
#: offer.
FEAT_CATEGORIES = ("origin", "general", "fighting_style", "epic_boon")
ADVANCEMENT_CATEGORIES = ("general", "fighting_style", "epic_boon")


class FeatCatalogError(ValueError):
    """A feat entity does not fit the pool's closed shape."""


def feat_entities(bundle: LoadedRulesetBundle) -> dict[str, dict[str, Any]]:
    """Every feat entity, keyed by id, with its category checked."""

    entities: dict[str, dict[str, Any]] = {}
    for entity in bundle.list("feat"):
        feat_id = str(entity.get("id") or "")
        if not feat_id:
            raise FeatCatalogError("a feat entity declares no id")
        category = str(entity.get("category") or "")
        if category not in FEAT_CATEGORIES:
            raise FeatCatalogError(
                f"feat {feat_id} declares an unknown category: {category!r}"
            )
        entities[feat_id] = dict(entity)
    return entities


def advancement_feat_entities(
    bundle: LoadedRulesetBundle,
) -> dict[str, dict[str, Any]]:
    """The feats an advancement slot may offer: everything except ``origin``."""

    return {
        feat_id: entity
        for feat_id, entity in feat_entities(bundle).items()
        if str(entity.get("category")) in ADVANCEMENT_CATEGORIES
    }


def feats_by_category(
    bundle: LoadedRulesetBundle, category: str,
) -> list[dict[str, Any]]:
    """Feats of one category, in bundle order (the consumer decides ordering)."""

    if category not in FEAT_CATEGORIES:
        raise FeatCatalogError(f"unknown feat category: {category!r}")
    return [
        entity
        for entity in feat_entities(bundle).values()
        if entity.get("category") == category
    ]


__all__ = [
    "ADVANCEMENT_CATEGORIES",
    "FEAT_CATEGORIES",
    "FeatCatalogError",
    "advancement_feat_entities",
    "feat_entities",
    "feats_by_category",
]
