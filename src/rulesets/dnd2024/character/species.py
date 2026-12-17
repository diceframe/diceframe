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

__all__ = [
    "SENSE_CODES",
    "SPECIES_FIELDS",
    "SpeciesDeclarationError",
    "sense_rows",
    "validate_species_declarations",
]

#: 感官的封闭取值，是 ``combat.obscurement.SENSE_KINDS`` 里物种可声明的
#: 那一部分：``devils_sight`` 只能由特性参数 ``devils_sight_range_ft`` 授予，
#: 物种不能写。这里是内容侧的受理口，那里是战斗侧的消费口；物种数据不许反向
#: 依赖战斗模块，两者的包含关系由测试盯着
#: （``test_the_species_vocabulary_is_the_combat_vocabulary``）。
SENSE_CODES = ("darkvision", "blindsight", "truesight")

#: 物种实体允许出现的字段（闭合集合）。新增字段必须同时改这里：拼错的
#: ``sence`` 不会被静默忽略成"这个种族没有感官"。
SPECIES_FIELDS = frozenset({
    "id", "kind", "schema_version", "source_ref", "automation_level",
    "content_pack", "creature_type", "size_options", "speed", "traits",
    "choice_specs", "skill_choice", "feat_choice", "hp_per_level_bonus",
    "senses",
})


class SpeciesDeclarationError(ValueError):
    """A species entity declares something this ruleset cannot honour."""


def sense_rows(species: Mapping[str, Any], *, source: str) -> list[dict[str, Any]]:
    """The senses a species owns, as declaration rows.

    Same row shape ``combat.check_modes.sense_declarations`` produces, so a
    species sense merges with a feature sense downstream without a second
    vocabulary.  Bad values are dropped rather than raised: this runs while a
    view is being built, and ``validate_species_declarations`` is the gate
    that refuses them before the bundle is ever used.
    """

    senses = species.get("senses")
    if not isinstance(senses, Mapping):
        return []
    rows: list[dict[str, Any]] = []
    for code, range_ft in senses.items():
        if str(code) not in SENSE_CODES:
            continue
        # ``true`` is a flag, not a range: reading it as one invents a
        # one-foot sense.  ``sense_map`` refuses the same shape for the same
        # reason.
        if isinstance(range_ft, bool) or not isinstance(range_ft, int) or range_ft <= 0:
            continue
        rows.append({"code": str(code), "range_ft": range_ft, "source": source})
    return rows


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
        senses = species.get("senses")
        if senses is None:
            continue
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
