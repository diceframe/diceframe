"""Read-only viewpoint over the bundled SRD spell description catalog.

The catalog (``content/spell_catalogs/srd_spell_descriptions.json``) carries
the pure prose of every spell; the compact ``spell_catalog`` only carries
mechanics.  This module is the single reader of that prose:

* base text is the English ``desc`` paragraphs plus ``higher_level`` when the
  record has one;
* a locale overlay may attach a top-level ``descriptions`` mapping
  (``spell_id -> text``) to the catalog entity.  The overlay must cover every
  spell in the catalog or be absent -- a half-translated file would silently
  mix languages per row, so the load boundary rejects it (``validate_spell_descriptions``);
* the result is memoised on the content snapshot, so every projection of the
  same locale shares one read without copying the 339 prose blocks again.

Mechanics never read this module; it only supplies presentation text.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LOCALE_FIELDS, LoadedRulesetBundle

from .narratives import validate_narrative_entities

CATALOG_KIND = "spell_description_catalog"
CATALOG_ID = "srd_spell_descriptions"

#: Top-level fields a spell description catalog entity may declare.  The
#: bundle loader stamps ``content_pack`` on every entity; locale overlays may
#: add the text-only members of ``LOCALE_FIELDS`` (notably ``descriptions``);
#: anything else would smuggle mechanics into display data.
_CATALOG_FIELDS = frozenset({
    "schema_version", "kind", "id", "source_ref", "automation_level",
    "license", "spells", "content_pack",
})
_ROW_FIELDS = frozenset({"name", "level", "school", "desc", "higher_level"})


class SpellDescriptionError(ValueError):
    """Raised when the bundled spell description catalog is malformed."""


def _paragraphs(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        part.strip()
        for part in value
        if isinstance(part, str) and part.strip()
    ]


def _compose_description(row: Mapping[str, Any]) -> str:
    paragraphs = _paragraphs(row.get("desc"))
    higher = _paragraphs(row.get("higher_level"))
    return "\n\n".join([*paragraphs, *higher])


def _build_descriptions(bundle: LoadedRulesetBundle) -> dict[str, str]:
    catalog = bundle.get(CATALOG_KIND, CATALOG_ID)
    if not isinstance(catalog, Mapping):
        return {}
    rows = catalog.get("spells")
    if not isinstance(rows, Mapping):
        return {}
    raw_overrides = catalog.get("descriptions")
    overrides = raw_overrides if isinstance(raw_overrides, Mapping) else {}
    texts: dict[str, str] = {}
    for raw_id, row in rows.items():
        spell_id = str(raw_id or "")
        if not spell_id or not isinstance(row, Mapping):
            continue
        override = overrides.get(spell_id)
        if isinstance(override, str) and override.strip():
            texts[spell_id] = override.strip()
            continue
        text = _compose_description(row)
        if text:
            texts[spell_id] = text
    return texts


def spell_descriptions(bundle: LoadedRulesetBundle) -> dict[str, str]:
    """Every spell's presentation text for this bundle's active locale."""

    return bundle.derived("dnd2024.spell_descriptions", lambda: _build_descriptions(bundle))


def spell_description(bundle: LoadedRulesetBundle, spell_id: str) -> str | None:
    """One spell's presentation text, or ``None`` when the catalog has none."""

    return spell_descriptions(bundle).get(str(spell_id or ""))


def validate_spell_descriptions(bundle: LoadedRulesetBundle) -> None:
    """Validate the description catalog shape and its locale overlay closure.

    Runs at the load boundary next to the species/item/tactical-map
    validators: the catalog carries only prose, but a misspelt row field or a
    partial ``descriptions`` overlay would surface as a blank card or a
    language mismatch deep in the UI, so both fail closed here.
    """

    for catalog in bundle.list(CATALOG_KIND):
        if not isinstance(catalog, Mapping):
            raise SpellDescriptionError("spell description catalog must be an object")
        catalog_id = str(catalog.get("id") or "<unknown>")
        unknown = sorted(set(catalog) - _CATALOG_FIELDS - LOCALE_FIELDS)
        if unknown:
            raise SpellDescriptionError(
                f"spell description catalog {catalog_id} has unknown field: {unknown[0]!r}"
            )
        rows = catalog.get("spells")
        if not isinstance(rows, Mapping) or not rows:
            raise SpellDescriptionError(
                f"spell description catalog {catalog_id} must contain a non-empty spells map"
            )
        spell_ids: set[str] = set()
        for raw_id, row in rows.items():
            spell_id = str(raw_id or "")
            if not spell_id:
                raise SpellDescriptionError(
                    f"spell description catalog {catalog_id} has an empty spell id"
                )
            spell_ids.add(spell_id)
            if not isinstance(row, Mapping):
                raise SpellDescriptionError(
                    f"spell description {catalog_id}:{spell_id} must be an object"
                )
            unknown_row = sorted(set(row) - _ROW_FIELDS)
            if unknown_row:
                raise SpellDescriptionError(
                    f"spell description {catalog_id}:{spell_id} has unknown field: "
                    f"{unknown_row[0]!r}"
                )
            name = row.get("name")
            if not isinstance(name, str) or not name.strip():
                raise SpellDescriptionError(
                    f"spell description {catalog_id}:{spell_id} has no name"
                )
            level = row.get("level")
            if (
                isinstance(level, bool)
                or not isinstance(level, int)
                or not 0 <= level <= 9
            ):
                raise SpellDescriptionError(
                    f"spell description {catalog_id}:{spell_id} has an invalid level"
                )
            school = row.get("school")
            if not isinstance(school, str) or not school.strip():
                raise SpellDescriptionError(
                    f"spell description {catalog_id}:{spell_id} has no school"
                )
            if not _paragraphs(row.get("desc")):
                raise SpellDescriptionError(
                    f"spell description {catalog_id}:{spell_id} has no description text"
                )
            higher = row.get("higher_level")
            if higher is not None and not _paragraphs(higher):
                raise SpellDescriptionError(
                    f"spell description {catalog_id}:{spell_id} has invalid higher_level text"
                )
        raw_descriptions = catalog.get("descriptions")
        if raw_descriptions is None:
            continue
        if not isinstance(raw_descriptions, Mapping):
            raise SpellDescriptionError(
                f"spell description catalog {catalog_id} descriptions must be an object"
            )
        overlays: dict[str, str] = {}
        for raw_id, text in raw_descriptions.items():
            spell_id = str(raw_id or "")
            if spell_id not in spell_ids:
                raise SpellDescriptionError(
                    f"spell description overlay key is unknown: {spell_id!r}"
                )
            if not isinstance(text, str) or not text.strip():
                raise SpellDescriptionError(
                    f"spell description overlay {spell_id!r} must be non-empty text"
                )
            overlays[spell_id] = text
        missing = sorted(spell_ids - set(overlays))
        if missing:
            raise SpellDescriptionError(
                f"spell description overlay must cover every spell; missing {missing[0]!r}"
            )
    # Narrative spell declarations are spell content too; their contract is
    # closed and references the same 339-spell catalog, so they are checked at
    # the same load boundary.
    validate_narrative_entities(bundle)
