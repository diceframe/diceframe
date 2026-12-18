"""Pact of the Tome: what the Book of Shadows may hold and how a rest conjures it.

The rest panel and the rest commit both read this module.  ``conjure_options``
is the projection the panel draws; ``plan_conjure`` validates whatever the
panel sends back against the same tables and returns a plan the engine only
commits after every check has passed.  The exclusion rule -- spells the
character already knows as cantrips, already has prepared, or already gets from
another feature or feat -- lives in one predicate so the two cannot drift.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle
import src.rulesets.dnd2024.projections as projections
from src.rulesets.dnd2024.character.book_of_shadows import (
    book_of_shadows,
    conjure_book_of_shadows,
)
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.features.models import ClassFeatureDefinition
from src.rulesets.dnd2024.spells.feat_spells import feat_spell_grants

from .rituals import RestError

#: The invocation that conjures the book, as the catalog declares it.
TOME_OWNER = "class:warlock"
TOME_FEATURE = "pact_of_the_tome"


def _definition(
    character: Mapping[str, Any], resolver: Dnd2024ClassFeatureResolver,
) -> ClassFeatureDefinition | None:
    if not resolver.has_feature(character, TOME_FEATURE, owner=TOME_OWNER):
        return None
    for definition in resolver.features_for(character):
        if definition.id == TOME_FEATURE and definition.owner == TOME_OWNER:
            return definition
    return None


def _counts(definition: ClassFeatureDefinition) -> tuple[int, int, int]:
    parameters = definition.parameters
    return (
        int(parameters.get("book_of_shadows_cantrip_count") or 0),
        int(parameters.get("book_of_shadows_ritual_count") or 0),
        int(parameters.get("book_of_shadows_ritual_level") or 0),
    )


def _excluded_refs(
    character: Mapping[str, Any], resolver: Dnd2024ClassFeatureResolver,
) -> set[str]:
    """Spells the character already has: known, prepared, granted, or from a feat.

    The book's own previous choice is deliberately not part of this set:
    re-conjuring may pick the same spell again (SRD p74 only forbids spells
    "you don't already have prepared", and the book's own grants are not the
    ordinary prepared list).
    """

    spellcasting = character.get("spellcasting")
    block = spellcasting.get("class") if isinstance(spellcasting, Mapping) else None
    block = block if isinstance(block, Mapping) else {}
    excluded = {str(ref) for ref in block.get("cantrip_refs") or ()}
    excluded.update(str(ref) for ref in block.get("prepared_spell_refs") or ())
    excluded.update(
        str(row["spell_ref"])
        for row in resolver.spell_grant_rows(character)
        if row.get("spell_ref") and str(row.get("feature_id") or "") != TOME_FEATURE
    )
    excluded.update(
        str(row["spell_ref"])
        for row in feat_spell_grants(character)
        if row.get("spell_ref")
    )
    return excluded


def _eligible_spells(
    character: Mapping[str, Any], bundle: LoadedRulesetBundle,
    resolver: Dnd2024ClassFeatureResolver, definition: ClassFeatureDefinition,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Both candidate pools, in catalog declaration order."""

    _cantrip_count, _ritual_count, ritual_level = _counts(definition)
    catalog = projections.spell_catalog(bundle)
    excluded = _excluded_refs(character, resolver)
    cantrips: list[dict[str, Any]] = []
    rituals: list[dict[str, Any]] = []
    for spell_id, spell in catalog.spells.items():
        if not spell.get("class_refs"):
            continue
        ref = f"spell:{spell_id}"
        if ref in excluded:
            continue
        level = int(spell.get("level", 0) or 0)
        row = {
            "ref": ref,
            "name": str(catalog.labels.get(spell_id) or ""),
            "level": level,
            "school": str(spell.get("school") or ""),
            "ritual": bool(spell.get("ritual")),
        }
        if level == 0:
            cantrips.append(row)
        elif level == ritual_level and row["ritual"]:
            rituals.append(row)
    return cantrips, rituals


def conjure_options(
    character: Mapping[str, Any], bundle: LoadedRulesetBundle,
    resolver: Dnd2024ClassFeatureResolver,
) -> dict[str, list[dict[str, Any]]]:
    """The candidates a rest may offer; empty when the character has no book."""

    definition = _definition(character, resolver)
    if definition is None:
        return {"cantrips": [], "rituals": []}
    cantrips, rituals = _eligible_spells(character, bundle, resolver, definition)
    return {"cantrips": cantrips, "rituals": rituals}


def rest_book_of_shadows_options(
    character: Mapping[str, Any], bundle: LoadedRulesetBundle,
    resolver: Dnd2024ClassFeatureResolver,
) -> dict[str, Any] | None:
    """The rest panel row for the book, or ``None`` for a non-Tome character."""

    definition = _definition(character, resolver)
    if definition is None:
        return None
    cantrip_count, ritual_count, ritual_level = _counts(definition)
    return {
        "owner": definition.owner,
        "feature_id": definition.id,
        "cantrip_count": cantrip_count,
        "ritual_count": ritual_count,
        "ritual_level": ritual_level,
        "current": book_of_shadows(
            character, cantrip_count=cantrip_count, ritual_count=ritual_count,
        ),
        "options": conjure_options(character, bundle, resolver),
    }


def _ref_list(value: Any, slot: str, count: int) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(ref, str) for ref in value):
        raise RestError(f"book of shadows {slot} must be an array of spell refs")
    if len(value) != count:
        raise RestError(f"book of shadows {slot} must contain exactly {count} spells")
    if len(set(value)) != len(value):
        raise RestError(f"book of shadows {slot} must not contain duplicate spells")
    return list(value)


def _require_member(ref: str, slot: str, catalog: Any, excluded: set[str],
                    ritual_level: int) -> None:
    spell = catalog.get(ref)
    if spell is None:
        raise RestError(f"book of shadows contains unknown spell {ref}")
    level = int(spell.get("level", 0) or 0)
    if slot == "cantrips":
        if level != 0:
            raise RestError(f"{ref} is not a cantrip")
    elif level != ritual_level or spell.get("ritual") is not True:
        raise RestError(f"{ref} is not a level {ritual_level} ritual spell")
    if ref in excluded:
        state = "already known as a cantrip" if level == 0 else "already prepared"
        raise RestError(
            f"{ref} is {state} and cannot be chosen for the Book of Shadows"
        )


def plan_conjure(
    character: Mapping[str, Any], bundle: LoadedRulesetBundle, requested: Any,
) -> dict[str, Any] | None:
    """Validate a rest-time conjuring; ``None`` request means "keep the book".

    Every rejection happens before the engine commits anything, so an illegal
    choice cannot leave a half-finished rest behind.
    """

    if requested is None:
        return None
    resolver = Dnd2024ClassFeatureResolver(bundle)
    definition = _definition(character, resolver)
    if definition is None:
        raise RestError("this character has no Book of Shadows to conjure")
    if not isinstance(requested, Mapping) or set(requested) != {"cantrips", "rituals"}:
        raise RestError("book_of_shadows must be an object keyed by cantrips and rituals")
    cantrip_count, ritual_count, ritual_level = _counts(definition)
    cantrips = _ref_list(requested.get("cantrips"), "cantrips", cantrip_count)
    rituals = _ref_list(requested.get("rituals"), "rituals", ritual_count)
    catalog = projections.spell_catalog(bundle)
    excluded = _excluded_refs(character, resolver)
    for ref in cantrips:
        _require_member(ref, "cantrips", catalog, excluded, ritual_level)
    for ref in rituals:
        _require_member(ref, "rituals", catalog, excluded, ritual_level)
    return {
        "owner": definition.owner,
        "feature_id": definition.id,
        "cantrips": cantrips,
        "rituals": rituals,
        "replaced": book_of_shadows(
            character, cantrip_count=cantrip_count, ritual_count=ritual_count,
        ) is not None,
    }


def plan_rest_conjure(
    character: Mapping[str, Any], bundle: LoadedRulesetBundle,
    requested: dict[str, Any] | None, payload: Mapping[str, Any],
) -> dict[str, Any] | None:
    """The rest entry point's plan step: explicit argument first, else payload.

    Only a live-sheet wrapper (canonical state nested under
    ``ruleset_character``) carries request options next to the character.  A
    bare canonical character is also a legal engine payload, but its own
    ``book_of_shadows`` key is the stored book: reading that as a request would
    re-conjure the book with ``replaced=True`` on every rest nobody asked for.
    """

    value = requested
    if value is None and isinstance(payload.get("ruleset_character"), Mapping):
        value = payload.get("book_of_shadows")
    return plan_conjure(character, bundle, value)


def apply_conjure(
    character: dict[str, Any], plan: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Write a checked plan into the canonical character and report it."""

    if plan is None:
        return []
    conjure_book_of_shadows(character, plan["cantrips"], plan["rituals"])
    return [{
        "type": "book_of_shadows_conjured",
        "owner": plan["owner"],
        "feature_id": plan["feature_id"],
        "cantrips": list(plan["cantrips"]),
        "rituals": list(plan["rituals"]),
        "replaced": bool(plan["replaced"]),
    }]
