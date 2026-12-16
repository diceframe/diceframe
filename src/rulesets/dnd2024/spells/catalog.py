"""Validated compact spell metadata sourced from SRD 5.2.1.

The catalog holds the 339 SRD spells.  A class feature may also grant a
"spell" that is not one of them -- Eldritch Smite is an invocation, and the
SRD never prints it as a spell record.  The shared casting pipeline
(costs, dice counts, resistance, events) only knows how to read a spell row,
so those feature spells get a synthesized row here, in a separate table:
``spells`` and ``labels`` stay exactly the 339 catalog entries, and ``get``
answers for both kinds.  A feature spell must declare its own casting
metadata on the feature that grants it; a missing key fails at load instead of
silently becoming a different dice count.
"""

from __future__ import annotations

from collections.abc import Container
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle


SCHOOLS = frozenset({
    "abjuration", "conjuration", "divination", "enchantment",
    "evocation", "illusion", "necromancy", "transmutation",
})
COMPONENTS = frozenset({"V", "S", "M"})

#: Fields a feature-granted spell must declare on its own feature.
_FEATURE_SPELL_KEYS = (
    "spell_casting_time", "spell_level", "spell_school",
    "spell_range", "spell_components", "spell_duration",
)


class SpellCatalogError(ValueError):
    """Raised when spell catalog or selections are not mechanically valid."""


def _spell_id(spell_ref: str) -> str:
    prefix = "spell:"
    value = str(spell_ref or "")
    return value[len(prefix):] if value.startswith(prefix) else ""


def _always_prepared_id(declared: Any) -> str:
    """``"5:spell:eldritch_smite"`` -> ``"eldritch_smite"``; anything else ""."""

    parts = str(declared or "").split(":")
    if len(parts) != 3 or parts[1] != "spell" or not parts[2]:
        return ""
    if not parts[0].isdigit() or int(parts[0]) < 1:
        return ""
    return parts[2]


def feature_spell_rows(
    bundle: LoadedRulesetBundle, catalog_spell_ids: Container[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Spell rows for feature-granted spells that are not in the catalog.

    ``always_prepared`` is F32's existing "a feature puts this spell in the
    list" mechanism (the resolver already reads it).  An id that is *not* one
    of the catalog spells has no row anywhere else, so the granting feature
    declares the casting metadata and this function builds the row.  Fail
    closed on every shape: a synthesized row with a guessed level would make
    ``(slot + 1)d8`` look right and be wrong.
    """

    raw = bundle.get("class_feature_catalog", "srd_class_features") or {}
    labels = raw.get("labels") or {}
    rows: dict[str, dict[str, Any]] = {}
    names: dict[str, str] = {}
    for klass in (raw.get("classes") or {}).values():
        if not isinstance(klass, dict):
            continue
        for feature in klass.get("features") or ():
            if not isinstance(feature, dict):
                continue
            feature_id = str(feature.get("id") or "")
            parameters = feature.get("parameters") or {}
            for declared in parameters.get("always_prepared") or ():
                spell_id = _always_prepared_id(declared)
                if not spell_id or spell_id in catalog_spell_ids:
                    continue
                if spell_id in rows:
                    raise SpellCatalogError(
                        f"spell:{spell_id} is granted by more than one feature"
                    )
                name = str(labels.get(feature_id) or "")
                if not name.strip():
                    raise SpellCatalogError(
                        f"feature:{feature_id} grants spell:{spell_id} but has no label"
                    )
                row = _feature_spell_row(feature, feature_id, parameters, spell_id)
                rows[spell_id] = row
                names[spell_id] = name
    return rows, names


def _feature_spell_row(
    feature: dict[str, Any], feature_id: str, parameters: dict[str, Any],
    spell_id: str,
) -> dict[str, Any]:
    missing = [key for key in _FEATURE_SPELL_KEYS if key not in parameters]
    if missing:
        raise SpellCatalogError(
            f"feature:{feature_id} grants spell:{spell_id} but declares no {missing[0]}"
        )
    level = parameters["spell_level"]
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 9:
        raise SpellCatalogError(f"spell:{spell_id} has an invalid level")
    if parameters["spell_school"] not in SCHOOLS:
        raise SpellCatalogError(f"spell:{spell_id} has an invalid school")
    components = parameters["spell_components"]
    if not isinstance(components, list) or not set(components).issubset(COMPONENTS):
        raise SpellCatalogError(f"spell:{spell_id} has invalid components")
    for key in ("spell_casting_time", "spell_range", "spell_duration"):
        if not str(parameters[key] or "").strip():
            raise SpellCatalogError(f"spell:{spell_id} metadata is incomplete")
    # 339 行的同类上限：施放时间与射程是短语，不是描述段落。
    if len(str(parameters["spell_casting_time"])) > 240 \
            or len(str(parameters["spell_range"])) > 100:
        raise SpellCatalogError(f"spell:{spell_id} metadata contains description prose")
    source_ref = str(feature.get("source_ref") or "")
    if not source_ref.startswith("srd-5.2.1:p"):
        raise SpellCatalogError(f"spell:{spell_id} source_ref is invalid")
    return {
        "id": spell_id,
        "level": level,
        "school": str(parameters["spell_school"]),
        # 特性法术不属于任何职业表：`list_for_class` 与 `require` 因此不会
        # 把它当成可选法术，`class_refs` 是空表而不是伪造一个职业。
        "class_refs": [],
        "casting_time": str(parameters["spell_casting_time"]),
        "range": str(parameters["spell_range"]),
        "components": [str(item) for item in components],
        "ritual": False,
        "concentration": False,
        "duration": str(parameters["spell_duration"]),
        "source_ref": source_ref,
    }


@dataclass(frozen=True, slots=True)
class Dnd2024SpellCatalog:
    content_version: str
    source_ref: str
    labels: dict[str, str]
    spells: dict[str, dict[str, Any]]
    feature_labels: dict[str, str] = field(default_factory=dict)
    feature_spells: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_bundle(cls, bundle: LoadedRulesetBundle) -> Dnd2024SpellCatalog:
        raw = bundle.get("spell_catalog", "srd_spells")
        if raw is None:
            raise SpellCatalogError("D&D 2024 spell catalog is missing")
        rows = raw.get("spells")
        if not isinstance(rows, list) or len(rows) != 339:
            raise SpellCatalogError("SRD 5.2.1 spell catalog must contain exactly 339 spells")
        labels = raw.get("labels")
        if not isinstance(labels, dict):
            raise SpellCatalogError("spell catalog locale labels are missing")
        spells: dict[str, dict[str, Any]] = {}
        for row in rows:
            if not isinstance(row, dict):
                raise SpellCatalogError("spell catalog row must be an object")
            spell_id = str(row.get("id") or "")
            if not spell_id or spell_id in spells:
                raise SpellCatalogError(f"invalid or duplicate spell id: {spell_id}")
            level = row.get("level")
            if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 9:
                raise SpellCatalogError(f"spell:{spell_id} has an invalid level")
            if row.get("school") not in SCHOOLS:
                raise SpellCatalogError(f"spell:{spell_id} has an invalid school")
            class_refs = row.get("class_refs")
            if not isinstance(class_refs, list) or not class_refs:
                raise SpellCatalogError(f"spell:{spell_id} must belong to a class list")
            components = row.get("components")
            if not isinstance(components, list) or not set(components).issubset(COMPONENTS):
                raise SpellCatalogError(f"spell:{spell_id} has invalid components")
            if not isinstance(row.get("ritual"), bool) or not isinstance(
                row.get("concentration"), bool
            ):
                raise SpellCatalogError(f"spell:{spell_id} flags must be booleans")
            if not all(
                str(row.get(field) or "").strip()
                for field in ("casting_time", "range", "duration")
            ) or not components:
                raise SpellCatalogError(f"spell:{spell_id} metadata is incomplete")
            if len(str(row["casting_time"])) > 240 or len(str(row["range"])) > 100:
                raise SpellCatalogError(f"spell:{spell_id} metadata contains description prose")
            if not str(row.get("source_ref") or "").startswith("srd-5.2.1:p"):
                raise SpellCatalogError(f"spell:{spell_id} source_ref is invalid")
            if not str(labels.get(spell_id) or "").strip():
                raise SpellCatalogError(f"spell:{spell_id} has no locale label")
            spells[spell_id] = deepcopy(row)
        if set(labels) != set(spells):
            raise SpellCatalogError("spell locale labels must cover the catalog exactly")
        feature_spells, feature_labels = feature_spell_rows(bundle, spells)
        return cls(
            content_version=bundle.manifest.content_version,
            source_ref=str(raw["source_ref"]),
            labels={str(key): str(value) for key, value in labels.items()},
            spells=spells,
            feature_labels=feature_labels,
            feature_spells=feature_spells,
        )

    def get(self, spell_ref: str) -> dict[str, Any] | None:
        spell_id = _spell_id(spell_ref)
        spell = self.spells.get(spell_id)
        name = self.labels.get(spell_id)
        if spell is None:
            spell = self.feature_spells.get(spell_id)
            name = self.feature_labels.get(spell_id)
        if spell is None:
            return None
        return {**deepcopy(spell), "ref": f"spell:{spell_id}", "name": name}

    def list_for_class(
        self, class_ref: str, *, maximum_level: int | None = None,
    ) -> list[dict[str, Any]]:
        if maximum_level is not None and not 0 <= maximum_level <= 9:
            raise SpellCatalogError("maximum spell level must be from 0 to 9")
        result = []
        for spell_id, spell in self.spells.items():
            if class_ref not in spell["class_refs"]:
                continue
            if maximum_level is not None and int(spell["level"]) > maximum_level:
                continue
            result.append({
                **deepcopy(spell),
                "ref": f"spell:{spell_id}",
                "name": self.labels[spell_id],
            })
        return sorted(result, key=lambda item: (item["level"], item["name"], item["id"]))

    def require(
        self, spell_refs: Any, *, class_ref: str, level: int, count: int, label: str,
    ) -> tuple[list[str], list[str]]:
        errors: list[str] = []
        if not isinstance(spell_refs, list) or any(not isinstance(item, str) for item in spell_refs):
            return [], [f"{label} must be an array of spell refs"]
        refs = list(spell_refs)
        if len(refs) != count:
            errors.append(f"{label} must contain exactly {count} spells")
        if len(set(refs)) != len(refs):
            errors.append(f"{label} must not contain duplicate spells")
        for ref in refs:
            spell = self.get(ref)
            if spell is None:
                errors.append(f"{label} contains unknown spell {ref}")
                continue
            if class_ref not in spell["class_refs"]:
                errors.append(f"{ref} is not on the {class_ref} spell list")
            spell_level = int(spell["level"])
            eligible = spell_level == 0 if level == 0 else 1 <= spell_level <= level
            if not eligible:
                errors.append(f"{ref} is not eligible at spell level {level}")
        return refs, errors
