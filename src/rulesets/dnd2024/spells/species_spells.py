"""Species lineage spell grants (SPECIES-TRAITS S4).

Species spells are their own grant source: ``source_kind = "species"`` with
``source_ref = species:<id>:<rule_id>``.  They are never stored in or merged
with ``spellcasting.magic_initiate``.  The casting ability comes from the
species choice named by ``ability_from_choice``, so a character without a
spellcasting class still casts with the chosen ability.

Free casts spend the declared ``resources.species`` pool, which lives beside
``resources.class``; a spell-slot cast spends the slot instead.  The only
stored species-spell choice is ``spellcasting.species_cantrips`` (a map of
replaceable-rule id to Wizard cantrip ref); a missing map means the declared
default cantrip is in use.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver

WIZARD_CANTRIP_SWAP = "wizard_cantrip_long_rest"
SPECIES_CANTRIP_FIELD = "species_cantrips"


class SpeciesSpellError(ValueError):
    """A species spell grant or stored species-cantrip choice is invalid."""


def _spell_rows(bundle: Any) -> dict[str, dict[str, Any]]:
    raw = bundle.get("spell_catalog", "srd_spells") if bundle is not None else None
    rows = raw.get("spells") if isinstance(raw, Mapping) else None
    spells: dict[str, dict[str, Any]] = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, Mapping) and isinstance(row.get("id"), str):
                spells[row["id"]] = dict(row)
    return spells


def _spell_labels(bundle: Any) -> dict[str, str]:
    raw = bundle.get("spell_catalog", "srd_spells") if bundle is not None else None
    labels = raw.get("labels") if isinstance(raw, Mapping) else None
    if not isinstance(labels, Mapping):
        return {}
    return {str(key): str(value) for key, value in labels.items()}


def spell_label(bundle: Any, spell_ref: str) -> str:
    """Catalog display label for a spell ref (no description, no prose)."""

    return _spell_labels(bundle).get(
        str(spell_ref or "").removeprefix("spell:"), "",
    )


def wizard_cantrip_refs(bundle: Any) -> list[str]:
    """Every Wizard cantrip ref in the catalog, sorted by spell id."""

    return [
        f"spell:{spell_id}"
        for spell_id, row in sorted(_spell_rows(bundle).items())
        if row.get("level") == 0 and "class:wizard" in (row.get("class_refs") or ())
    ]


def is_wizard_cantrip(bundle: Any, spell_ref: Any) -> bool:
    if not isinstance(spell_ref, str) or not spell_ref.startswith("spell:"):
        return False
    row = _spell_rows(bundle).get(spell_ref.removeprefix("spell:"))
    return (
        row is not None
        and row.get("level") == 0
        and "class:wizard" in (row.get("class_refs") or ())
    )


def _replaceable_rules(
    character: Mapping[str, Any] | None, resolver: SpeciesTraitResolver,
) -> dict[str, dict[str, Any]]:
    return {
        str(row.get("rule_id") or ""): row
        for row in resolver.spell_grants(character)
        if row.get("mode") == "cantrip"
        and row.get("replaceable") == WIZARD_CANTRIP_SWAP
    }


def _validated_overrides(
    raw: Mapping[str, Any],
    character: Mapping[str, Any] | None,
    resolver: SpeciesTraitResolver,
) -> dict[str, str]:
    replaceable = _replaceable_rules(character, resolver)
    overrides: dict[str, str] = {}
    for key, value in raw.items():
        rule_id = str(key)
        if rule_id not in replaceable:
            raise SpeciesSpellError(
                f"species cantrip choice names an unknown rule: {rule_id}",
            )
        if not is_wizard_cantrip(resolver.bundle, value):
            raise SpeciesSpellError(
                f"species cantrip choice is not a Wizard cantrip: {value!r}",
            )
        overrides[rule_id] = str(value)
    return overrides


def species_cantrip_overrides(
    character: Mapping[str, Any] | None, resolver: SpeciesTraitResolver,
) -> dict[str, str]:
    """Store-validated overrides; absent means the declared defaults are in use."""

    if not isinstance(character, Mapping):
        return {}
    spellcasting = character.get("spellcasting")
    raw = (
        spellcasting.get(SPECIES_CANTRIP_FIELD)
        if isinstance(spellcasting, Mapping) else None
    )
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise SpeciesSpellError("spellcasting.species_cantrips must be an object")
    return _validated_overrides(raw, character, resolver)


def species_spell_grants(
    character: Mapping[str, Any] | None, resolver: SpeciesTraitResolver,
) -> list[dict[str, Any]]:
    """Castable rows for every active species ``spell_grant`` rule."""

    if not isinstance(character, Mapping):
        return []
    overrides = species_cantrip_overrides(character, resolver)
    abilities = character.get("abilities") or {}
    derived = character.get("derived") or {}
    proficiency = int(derived.get("proficiency_bonus", 2) or 2)
    grants: list[dict[str, Any]] = []
    for row in resolver.spell_grants(character):
        rule_id = str(row.get("rule_id") or "")
        mode = str(row.get("mode") or "")
        spell_ref = str(row.get("spell_ref") or "")
        if mode == "cantrip" and rule_id in overrides:
            spell_ref = overrides[rule_id]
        ability_key = str(row.get("ability_from_choice") or "")
        ability = resolver.choice_answer(character, ability_key)
        if ability not in abilities:
            continue
        modifier = ability_modifier(int(abilities[ability]))
        grant: dict[str, Any] = {
            "spell_ref": spell_ref,
            "source": "species",
            "source_kind": "species",
            "source_ref": str(row.get("source_ref") or ""),
            "rule_id": rule_id,
            "trait_id": str(row.get("trait_id") or ""),
            "mode": mode,
            "spell_ability": ability,
            "spell_attack_bonus": proficiency + modifier,
            "spell_save_dc": 8 + proficiency + modifier,
        }
        uses = row.get("uses")
        if isinstance(uses, Mapping) and uses.get("resource_id"):
            grant["resource_id"] = str(uses["resource_id"])
        grants.append(grant)
    return grants


def validate_species_cantrips(
    character: Mapping[str, Any] | None, bundle: Any,
) -> None:
    """Fail closed when a stored species-cantrip choice is illegal."""

    species_cantrip_overrides(character, SpeciesTraitResolver(bundle))


def carry_species_cantrips(
    source: Mapping[str, Any] | None, target: dict[str, Any], bundle: Any,
) -> None:
    """Keep the stored species-cantrip map across a canonical rebuild."""

    spellcasting = (
        (source.get("spellcasting") if isinstance(source, Mapping) else None)
    )
    stored = (
        spellcasting.get(SPECIES_CANTRIP_FIELD)
        if isinstance(spellcasting, Mapping) else None
    )
    if stored is None:
        return
    if not isinstance(stored, Mapping):
        raise SpeciesSpellError("spellcasting.species_cantrips must be an object")
    _validated_overrides(stored, target, SpeciesTraitResolver(bundle))
    block = target.setdefault("spellcasting", {})
    block[SPECIES_CANTRIP_FIELD] = deepcopy(dict(stored))
