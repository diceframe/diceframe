"""What a species entity may declare, and the senses it grants.

Species are content, so their field set is closed at load: a misspelt
``senses`` must fail when the bundle is read, not turn a character silently
sense-blind at the table.  The same reasoning is why the range lives on the
species rather than on the character: ``features.species_traits`` keeps only
the trait ref (``darkvision_60``), so a number stored there would be a second
copy that no lookup could correct.

The closed set here is deliberately *not* the combat vocabulary: a species
importing ``combat.obscurement`` would make content depend on battle rules,
and combat already depends on character.  ``test_dnd2024_actor_view_senses``
pins the two spellings together instead.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LOCALE_FIELDS

from .species_rules import (
    SENSE_CODES,
    SpeciesDeclarationError,
    sense_rows,
    validate_species_trait_rule_references,
    validate_trait_rules,
)

__all__ = [
    "SENSE_CODES",
    "SPECIES_FIELDS",
    "SpeciesDeclarationError",
    "sense_rows",
    "validate_species_declarations",
]

#: 物种实体允许出现的字段（闭合集合）。新增字段必须同时改这里：拼错的
#: ``sence`` 不会被静默忽略成"这个种族没有感官"。
SPECIES_FIELDS = frozenset({
    "id", "kind", "schema_version", "source_ref", "automation_level",
    "content_pack", "creature_type", "size_options", "speed", "traits",
    "choice_specs", "skill_choice", "feat_choice", "hp_per_level_bonus",
    "senses", "trait_rules",
})


def validate_species_declarations(bundle: Any) -> None:
    """Reject species entities this ruleset cannot honour (fail closed).

    Runs at the load boundary next to the item and treasure declarations, for
    the same reason: a misspelt field would otherwise surface as a character
    who simply cannot see, with nothing to point at.
    """

    for species in bundle.list("species"):
        if not isinstance(species, Mapping):
            raise SpeciesDeclarationError("species entity must be an object")
        species_id = str(species.get("id") or "<unknown>")
        unknown = sorted(set(species) - SPECIES_FIELDS - LOCALE_FIELDS)
        if unknown:
            raise SpeciesDeclarationError(
                f"species {species_id} has unknown field: {unknown[0]!r}"
            )
        validate_trait_rules(species)
        senses = species.get("senses")
        if senses is not None:
            if not isinstance(senses, Mapping):
                raise SpeciesDeclarationError(
                    f"species {species_id} senses must be an object"
                )
            for code, range_ft in senses.items():
                if str(code) not in SENSE_CODES:
                    raise SpeciesDeclarationError(
                        f"species {species_id} declares an unknown sense: {code!r}"
                    )
                if isinstance(range_ft, bool) or not isinstance(range_ft, int):
                    raise SpeciesDeclarationError(
                        f"species {species_id} sense {code} must be a whole number of feet"
                    )
                if range_ft <= 0:
                    raise SpeciesDeclarationError(
                        f"species {species_id} sense {code} must be a positive range"
                    )
    validate_species_trait_rule_references(bundle)
