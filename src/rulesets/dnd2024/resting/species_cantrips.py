"""Long-rest replacement of a replaceable species cantrip (SPECIES-TRAITS S4).

Only a ``spell_grant`` cantrip that declares ``replaceable:
"wizard_cantrip_long_rest"`` is editable, and only at the end of a Long Rest.
The chosen ref is stored under ``spellcasting.species_cantrips`` keyed by the
declaring rule id; a missing key means the declared default cantrip is used.
Illegal stored keys or spells fail closed rather than falling back to a guess.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping

from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver
from src.rulesets.dnd2024.spells.species_spells import (
    SPECIES_CANTRIP_FIELD,
    WIZARD_CANTRIP_SWAP,
    SpeciesSpellError,
    is_wizard_cantrip,
    species_cantrip_overrides,
    spell_label,
    wizard_cantrip_refs,
)

from .rituals import RestError



def validate_species_cantrip_request(rest: str, request: Any) -> None:
    """Reject a malformed or wrong-rest species cantrip replacement payload."""

    if request is not None and not isinstance(request, dict):
        raise ValueError("species_cantrips must be an object keyed by rule id")
    if rest == "short" and request is not None:
        raise ValueError("species cantrips are only replaced on a long rest")


def plan_species_cantrips(
    character: Mapping[str, Any], bundle: LoadedRulesetBundle, request: Any,
) -> list[dict[str, Any]] | None:
    """Validate a Long Rest cantrip-replacement request without mutating."""

    if request is None:
        return None
    if not isinstance(request, Mapping):
        raise RestError("species_cantrips must be an object keyed by rule id")
    if not request:
        return []
    resolver = SpeciesTraitResolver(bundle)
    replaceable = {
        str(row.get("rule_id") or ""): row
        for row in resolver.spell_grants(character)
        if row.get("mode") == "cantrip"
        and row.get("replaceable") == WIZARD_CANTRIP_SWAP
    }
    try:
        overrides = species_cantrip_overrides(character, resolver)
    except SpeciesSpellError as exc:
        raise RestError(str(exc)) from exc
    plan: list[dict[str, Any]] = []
    for raw_rule_id, raw_spell_ref in request.items():
        rule_id = str(raw_rule_id)
        row = replaceable.get(rule_id)
        if row is None:
            raise RestError(
                f"this character has no replaceable species cantrip: {rule_id}",
            )
        if not is_wizard_cantrip(bundle, raw_spell_ref):
            raise RestError(
                "species cantrip replacement must be a Wizard cantrip: "
                f"{raw_spell_ref!r}",
            )
        plan.append({
            "rule_id": rule_id,
            "trait_id": str(row.get("trait_id") or ""),
            "source_ref": str(row.get("source_ref") or ""),
            "before": overrides.get(rule_id, str(row.get("spell_ref") or "")),
            "after": str(raw_spell_ref),
        })
    return plan


def apply_species_cantrips(
    character: dict[str, Any], plan: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    changed = [row for row in plan or [] if row["after"] != row["before"]]
    if not changed:
        return []
    spellcasting = character.setdefault("spellcasting", {})
    stored = spellcasting.get(SPECIES_CANTRIP_FIELD)
    if not isinstance(stored, dict):
        stored = {}
        spellcasting[SPECIES_CANTRIP_FIELD] = stored
    events: list[dict[str, Any]] = []
    for row in changed:
        stored[row["rule_id"]] = row["after"]
        events.append({
            "type": "species_cantrip_replaced",
            "rule_id": row["rule_id"],
            "trait_id": row["trait_id"],
            "source_ref": row["source_ref"],
            "before": row["before"],
            "after": row["after"],
        })
    return events


def species_cantrip_options(
    character: Mapping[str, Any], bundle: LoadedRulesetBundle,
) -> list[dict[str, Any]]:
    """Read-only projection of the replaceable species cantrips for the panel."""

    resolver = SpeciesTraitResolver(bundle)
    try:
        overrides = species_cantrip_overrides(character, resolver)
    except SpeciesSpellError as exc:
        raise RestError(str(exc)) from exc
    rows: list[dict[str, Any]] = []
    for row in resolver.spell_grants(character):
        if (
            row.get("mode") != "cantrip"
            or row.get("replaceable") != WIZARD_CANTRIP_SWAP
        ):
            continue
        rule_id = str(row.get("rule_id") or "")
        current = overrides.get(rule_id, str(row.get("spell_ref") or ""))
        rows.append({
            "rule_id": rule_id,
            "trait_id": str(row.get("trait_id") or ""),
            "source_ref": str(row.get("source_ref") or ""),
            "spell_ref": current,
            "spell_name": spell_label(bundle, current),
            "options": [
                {"ref": ref, "name": spell_label(bundle, ref), "level": 0}
                for ref in wizard_cantrip_refs(bundle)
            ],
        })
    return rows


class SpeciesCantripRestMixin:
    """Long Rest replacement of a replaceable species cantrip."""

    __slots__ = ()

    if TYPE_CHECKING:
        # Supplied by ``Dnd2024RestEngine``; no runtime state.
        bundle: LoadedRulesetBundle

    def validate_species_cantrips(
        self, character: Mapping[str, Any], request: Any,
    ) -> None:
        plan_species_cantrips(character, self.bundle, request)

    def _plan_species_cantrips(
        self, character: Mapping[str, Any], request: Any,
    ) -> list[dict[str, Any]] | None:
        return plan_species_cantrips(character, self.bundle, request)

    def _apply_species_cantrips(
        self, character: dict[str, Any], plan: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        return apply_species_cantrips(character, plan)

    def _species_cantrip_options(
        self, payload: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        return species_cantrip_options(payload, self.bundle)
