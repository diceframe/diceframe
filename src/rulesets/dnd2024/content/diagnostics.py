"""Stable diagnostic codes for D&D content pack catalog contracts.

Codes are process-facing (English summaries); user-facing localization stays
outside this module.  The registry is append-only: changing a code or its
meaning is a contract change, adding a code is a new key.  The table is the
single source for ``CatalogContractError.code`` / ``CatalogLoadError.code``
values in ``src.rulesets.dnd2024.content.contracts`` and
``src.rulesets.dnd2024.content.catalog`` (guarded by tests).
"""

from __future__ import annotations

FALLBACK_DIAGNOSTIC_CODE = "catalog_contract_invalid"

# Codes raised while loading a catalog source or resolving variant chains.
# They are catalog-level (not per-record fixture) diagnostics, kept in the same
# stable registry so module validation reports carry ``diagnostics[].code``.
CATALOG_LOAD_DIAGNOSTIC_CODES: tuple[str, ...] = (
    "catalog_duplicate_ref",
    "catalog_entry_kind_invalid",
    "catalog_entry_not_object",
    "catalog_json_invalid",
    "catalog_record_missing",
    "catalog_source_not_directory",
    "catalog_validation_input_invalid",
    "variant_base_source_missing",
    "variant_base_unresolved",
    "variant_chain_too_deep",
    "variant_cycle",
    "variant_self_reference",
)

DIAGNOSTICS: dict[str, str] = {
    FALLBACK_DIAGNOSTIC_CODE: (
        "Catalog record violates the content contract without a specific diagnostic code."
    ),
    "catalog_duplicate_ref": (
        "Two catalog records share the same canonical source, kind and id."
    ),
    "catalog_entry_kind_invalid": (
        "A catalog entry declares a kind outside the catalog vocabulary."
    ),
    "catalog_entry_not_object": "A catalog entry must be an object.",
    "catalog_json_invalid": "A catalog JSON file cannot be parsed.",
    "catalog_record_missing": (
        "A catalog record disappeared between loading and variant resolution."
    ),
    "catalog_source_not_directory": "A declared catalog source is not a directory.",
    "catalog_validation_input_invalid": (
        "Catalog validation was called without valid loaded catalog sources."
    ),
    "engine_contract_rejected": (
        "Stat-block mechanics were rejected by the runtime validator."
    ),
    "field_required": "A required text field is missing or empty.",
    "field_too_long": "A text field exceeds its maximum allowed length.",
    "invalid_abilities": (
        "Abilities must carry the six valid D&D ability scores."
    ),
    "invalid_encounter_difficulty": (
        "Encounter difficulty is outside the allowed set."
    ),
    "invalid_encounter_enemies": (
        "Encounter enemies must be a list of 1 to 20 entries."
    ),
    "invalid_encounter_enemy_count": (
        "Encounter enemy count must be an integer in 1..20."
    ),
    "invalid_encounter_enemy_entry": (
        "Encounter enemy entry must be an object."
    ),
    "invalid_encounter_enemy_ref": (
        "Encounter enemy ref is not a valid content reference."
    ),
    "invalid_event_table": (
        "Event table rows or environments were rejected by the runtime table parser."
    ),
    "invalid_event_table_tier_missing": (
        "An event table environment has no rows for a declared tier band."
    ),
    "invalid_event_table_tier_overlap": (
        "Two event table tier bands overlap."
    ),
    "invalid_event_table_tier_unreachable": (
        "An event table environment declares a tier no level band selects."
    ),
    "invalid_event_table_tiers": (
        "An event table tier band has a lower bound above its upper bound."
    ),
    "invalid_id": (
        "A record identifier fails the contract's lexical rules."
    ),
    "invalid_item_category": "Item category is outside the allowed set.",
    "invalid_override_field": (
        "A stat-block override names a field that is not overridable."
    ),
    "invalid_override_value": "A stat-block override value must not be null.",
    "invalid_overrides": "Stat-block overrides must be an object.",
    "invalid_ruleset_item_ref": (
        "ruleset_item_ref is not a valid item reference."
    ),
    "invalid_source_ref": "source_ref is not a valid source reference.",
    "invalid_variant_base": (
        "A variant base ref is missing, malformed, of the wrong kind, or from a disallowed source."
    ),
    "record_not_object": "A catalog record must be an object.",
    "unknown_field": (
        "A record declares a field outside its contract (including encounter enemy entries)."
    ),
    "variant_base_source_missing": (
        "A variant base names a source that is not present in the catalog chain."
    ),
    "variant_base_unresolved": (
        "A variant base names a record that does not exist in that source."
    ),
    "variant_chain_too_deep": (
        "A variant base chain exceeds the maximum resolution depth."
    ),
    "variant_cycle": "A variant base chain forms a cycle.",
    "variant_self_reference": "A variant base points at the record itself.",
}

DIAGNOSTIC_CODES = tuple(DIAGNOSTICS)

__all__ = [
    "CATALOG_LOAD_DIAGNOSTIC_CODES",
    "DIAGNOSTIC_CODES",
    "DIAGNOSTICS",
    "FALLBACK_DIAGNOSTIC_CODE",
]

