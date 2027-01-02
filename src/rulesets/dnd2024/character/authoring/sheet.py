"""Character sheet projections for the character workbench protocol."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from src.localization.messages import t
from src.rulesets.bundle import LOCALE_FIELDS, LoadedRulesetBundle

from ..item_descriptions import item_description
from ..primitives import ABILITY_IDS, humanize_id, ref_id
from ...features.resolver import Dnd2024ClassFeatureResolver
from ...narrative_profile import FIELD_LIMITS
from ...spells.descriptions import spell_description
from .contracts import (
    CharacterSheetProjection,
    SheetCounts,
    SheetEntry,
    SheetEmptySlot,
    SheetSection,
    SheetSectionKind,
)

_AUTHORING_NS = "rulesets.dnd2024.character.authoring"


def _text(key: str, locale: str, **params: Any) -> str:
    return t(f"{_AUTHORING_NS}.{key}", locale, **params)


def projection_revision(bundle: LoadedRulesetBundle) -> str:
    """Deterministic digest of the locale-visible projection surface."""

    entities: list[list[Any]] = []
    for kind in sorted(bundle.entities):
        rows = bundle.entities[kind]
        for entity_id in sorted(rows):
            entity = rows[entity_id]
            fields: list[list[Any]] = []
            for key in sorted(LOCALE_FIELDS):
                value = entity.get(key)
                if value in (None, "", [], {}):
                    continue
                fields.append([key, value])
            entities.append([kind, entity_id, fields])
    payload = {
        "v": 1,
        "content_version": bundle.manifest.content_version,
        "locale": bundle.locale,
        "entities": entities,
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return f"proj.{digest[:24]}"


def _entity_name(bundle: LoadedRulesetBundle, kind: str, ref: Any) -> str:
    raw = str(ref or "")
    entity_id = ref_id(raw, kind) or raw.split(":", 1)[-1]
    entity = bundle.get(kind, entity_id) or {}
    name = entity.get("name")
    if isinstance(name, str) and name.strip():
        return name
    return humanize_id(entity_id)


def _ability_label(bundle: LoadedRulesetBundle, ability_id: str) -> str:
    entity = bundle.get("ability", ability_id) or {}
    name = entity.get("name")
    if isinstance(name, str) and name.strip():
        return name
    return humanize_id(ability_id)


def _valid_ability_values(raw: Any) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    values: dict[str, int] = {}
    for key in ABILITY_IDS:
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        values[key] = value
    return values


def _section(
    kind: SheetSectionKind,
    entries: list[SheetEntry],
    empty_slots: list[SheetEmptySlot],
    locale: str,
) -> SheetSection:
    section_id = kind.value
    return SheetSection(
        id=section_id,
        kind=kind,
        title=_text(f"section.{section_id}", locale),
        counts=SheetCounts(filled=len(entries), empty=len(empty_slots)),
        entries=entries,
        empty_slots=empty_slots,
    )


def _subclass_label(bundle: LoadedRulesetBundle, subclass_ref: Any) -> str:
    raw = str(subclass_ref or "")
    catalog = bundle.get("subclass_catalog", "srd_subclasses") or {}
    raw_labels = catalog.get("labels") if isinstance(catalog, dict) else None
    labels: dict[str, Any] = raw_labels if isinstance(raw_labels, dict) else {}
    subclass_id = ref_id(raw, "subclass") or raw.split(":", 1)[-1]
    name = labels.get(subclass_id)
    if isinstance(name, str) and name.strip():
        return name
    return humanize_id(subclass_id)


def _subclass_summary(bundle: LoadedRulesetBundle, subclass_ref: Any) -> str | None:
    raw = str(subclass_ref or "")
    catalog = bundle.get("subclass_catalog", "srd_subclasses") or {}
    raw_summaries = catalog.get("summaries") if isinstance(catalog, dict) else None
    summaries: dict[str, Any] = raw_summaries if isinstance(raw_summaries, dict) else {}
    subclass_id = ref_id(raw, "subclass") or raw.split(":", 1)[-1]
    summary = summaries.get(subclass_id)
    if isinstance(summary, str) and summary.strip():
        return summary.strip()
    return None


def _identity_section(
    canonical: dict[str, Any], bundle: LoadedRulesetBundle, locale: str,
) -> SheetSection:
    raw_identity = canonical.get("identity")
    identity: dict[str, Any] = (
        raw_identity if isinstance(raw_identity, dict) else {}
    )
    raw_build = canonical.get("build")
    build: dict[str, Any] = raw_build if isinstance(raw_build, dict) else {}
    raw_features = canonical.get("features")
    features: dict[str, Any] = (
        raw_features if isinstance(raw_features, dict) else {}
    )
    entries: list[SheetEntry] = []
    name = identity.get("name")
    if isinstance(name, str) and name.strip():
        entries.append(SheetEntry(
            id="identity:name",
            label=_text("entry.name", locale),
            value=name,
        ))
    species_ref = str(identity.get("species_ref") or "")
    if species_ref:
        entries.append(SheetEntry(
            id="identity:species",
            label=_text("entry.species", locale),
            value=_entity_name(bundle, "species", species_ref),
            source_ref=species_ref,
        ))
    background_ref = str(identity.get("background_ref") or "")
    if background_ref:
        entries.append(SheetEntry(
            id="identity:background",
            label=_text("entry.background", locale),
            value=_entity_name(bundle, "background", background_ref),
            source_ref=background_ref,
        ))
    level = build.get("level")
    if isinstance(level, int) and not isinstance(level, bool) and level > 1:
        entries.append(SheetEntry(
            id="identity:level",
            label=_text("entry.level", locale),
            value=str(level),
            tags=["progression"],
        ))
    subclass_ref = str(features.get("subclass_ref") or "")
    if subclass_ref:
        entries.append(SheetEntry(
            id="identity:subclass",
            label=_text("entry.subclass", locale),
            value=_subclass_label(bundle, subclass_ref),
            source_ref=subclass_ref,
            detail=_subclass_summary(bundle, subclass_ref),
        ))
    return _section(SheetSectionKind.IDENTITY, entries, [], locale)


def _abilities_section(
    values: dict[str, int] | None,
    bundle: LoadedRulesetBundle,
    locale: str,
) -> SheetSection:
    entries: list[SheetEntry] = []
    if values is not None:
        for key in ABILITY_IDS:
            entries.append(SheetEntry(
                id=f"ability:{key}",
                label=_ability_label(bundle, key),
                value=str(values[key]),
                tags=["ability"],
            ))
    return _section(SheetSectionKind.ABILITIES, entries, [], locale)


def _skills_section(
    canonical: dict[str, Any], bundle: LoadedRulesetBundle, locale: str,
) -> SheetSection:
    prof = canonical.get("proficiencies")
    prof = prof if isinstance(prof, dict) else {}
    raw_refs = prof.get("skill_refs")
    skill_refs = raw_refs if isinstance(raw_refs, list) else []
    raw_values = prof.get("skill_values")
    skill_values = raw_values if isinstance(raw_values, dict) else {}
    entries: list[SheetEntry] = []
    seen: set[str] = set()
    for raw_ref in skill_refs:
        ref = str(raw_ref)
        skill_id = ref_id(ref, "skill") or ref.split(":", 1)[-1]
        if skill_id in seen:
            continue
        seen.add(skill_id)
        raw_bonus = skill_values.get(skill_id, 0)
        bonus = raw_bonus if isinstance(raw_bonus, int) and not isinstance(raw_bonus, bool) else 0
        entries.append(SheetEntry(
            id=f"skill:{skill_id}",
            label=_entity_name(bundle, "skill", ref),
            value=format(bonus, "+d"),
        ))
    return _section(SheetSectionKind.SKILLS, entries, [], locale)


def _proficiencies_section(
    canonical: dict[str, Any], bundle: LoadedRulesetBundle, locale: str,
) -> SheetSection:
    """Non-skill proficiencies a player cannot see from the skills list alone.

    Saves, armor/weapon training, tools and languages shape combat legality and
    equipment choices; leaving them out of the preview made the sheet look like
    a class grants only skills.
    """

    prof = canonical.get("proficiencies")
    prof = prof if isinstance(prof, dict) else {}

    def refs(key: str) -> list[str]:
        raw = prof.get(key)
        return [str(ref) for ref in raw] if isinstance(raw, list) else []

    def entity_label(kind: str, ref: str) -> str:
        return _entity_name(bundle, kind, ref)

    def category_label(group: str, ref: str) -> str:
        item_id = ref_id(ref, group) or ref.split(":", 1)[-1]
        key = f"proficiency.{group}.{item_id}"
        rendered = _text(key, locale)
        if rendered == f"{_AUTHORING_NS}.{key}":
            return humanize_id(item_id)
        return rendered

    def joined(names: list[str]) -> str:
        seen: list[str] = []
        for name in names:
            if name and name not in seen:
                seen.append(name)
        return _text("proficiency.joiner", locale).join(seen)

    groups = (
        ("save", "saving_throws", [
            entity_label("ability", ref) for ref in refs("saving_throw_refs")
        ]),
        ("armor", "armor", [
            category_label("armor_category", ref)
            for ref in refs("armor_category_refs")
        ]),
        ("weapon", "weapons", [
            category_label("weapon_category", ref)
            for ref in refs("weapon_category_refs")
        ]),
        ("tool", "tools", [
            entity_label("tool", ref) for ref in refs("tool_refs")
        ]),
        ("language", "languages", [
            entity_label("language", ref) for ref in refs("language_refs")
        ]),
    )
    entries: list[SheetEntry] = []
    for entry_id, label_key, names in groups:
        value = joined(names)
        if not value:
            continue
        entries.append(SheetEntry(
            id=entry_id,
            label=_text(f"proficiency.{label_key}", locale),
            value=value,
        ))
    return _section(SheetSectionKind.PROFICIENCIES, entries, [], locale)


def _features_section(
    canonical: dict[str, Any], bundle: LoadedRulesetBundle, locale: str,
) -> SheetSection:
    entries: list[SheetEntry] = []
    resolver = Dnd2024ClassFeatureResolver(bundle)
    for view in resolver.feature_views(canonical):
        name = str(view.name or view.id)
        summary = str(view.summary or "").strip()
        entries.append(SheetEntry(
            id=f"feature:{view.id}",
            label=name,
            value=summary or name,
            source_ref=str(view.source_ref or f"feature:{view.id}"),
            tags=[] if view.active is not False else ["inactive"],
        ))
    return _section(SheetSectionKind.FEATURES, entries, [], locale)


def _class_uses_spells(canonical: dict[str, Any], bundle: LoadedRulesetBundle) -> bool:
    raw_build = canonical.get("build")
    build: dict[str, Any] = raw_build if isinstance(raw_build, dict) else {}
    levels = build.get("class_levels")
    if not isinstance(levels, list) or not levels:
        return False
    first = levels[0] if isinstance(levels[0], dict) else {}
    class_ref = str(first.get("class_ref") or "")
    class_id = ref_id(class_ref, "class")
    if not class_id:
        return False
    entity = bundle.get("class", class_id) or {}
    return bool(entity.get("spellcasting_ability"))


def _spell_catalog(bundle: LoadedRulesetBundle) -> dict[str, dict[str, Any]]:
    catalog = bundle.get("spell_catalog", "srd_spells") or {}
    rows = catalog.get("spells") if isinstance(catalog, dict) else None
    result: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        if isinstance(row, dict) and row.get("id"):
            result[str(row["id"])] = row
    return result


def _spell_id(ref: Any) -> str:
    raw = str(ref or "")
    return ref_id(raw, "spell") or raw.split(":", 1)[-1]


def _spells_section(
    canonical: dict[str, Any], bundle: LoadedRulesetBundle, locale: str,
) -> SheetSection:
    spellcasting = canonical.get("spellcasting")
    spellcasting = spellcasting if isinstance(spellcasting, dict) else {}
    block = spellcasting.get("class")
    block = block if isinstance(block, dict) else {}
    cantrip_ids = [_spell_id(ref) for ref in block.get("cantrip_refs") or []]
    prepared_ids = [_spell_id(ref) for ref in block.get("prepared_spell_refs") or []]
    spellbook_ids = [_spell_id(ref) for ref in block.get("spellbook_refs") or []]
    cantrip_set, prepared_set, spellbook_set = (
        set(cantrip_ids), set(prepared_ids), set(spellbook_ids),
    )
    ordered: list[str] = []
    for spell_id in (*cantrip_ids, *prepared_ids, *spellbook_ids):
        if spell_id and spell_id not in ordered:
            ordered.append(spell_id)
    catalog = _spell_catalog(bundle)
    entries: list[SheetEntry] = []
    for spell_id in ordered:
        row = catalog.get(spell_id) or {}
        raw_name = row.get("name")
        label = raw_name if isinstance(raw_name, str) and raw_name.strip() else humanize_id(spell_id)
        raw_level = row.get("level", 0)
        level = raw_level if isinstance(raw_level, int) and not isinstance(raw_level, bool) else 0
        if level <= 0:
            level_label = _text("spell.cantrip", locale)
        else:
            level_label = _text("spell.level", locale, n=level)
        school = str(row.get("school") or "")
        value = f"{level_label} · {school}" if school else level_label
        tags: list[str] = []
        if spell_id in cantrip_set:
            tags.append("cantrip")
        if spell_id in prepared_set:
            tags.append("prepared")
        if spell_id in spellbook_set:
            tags.append("spellbook")
        entries.append(SheetEntry(
            id=f"spell:{spell_id}",
            label=label,
            value=value,
            detail=spell_description(bundle, spell_id),
            source_ref=str(row.get("source_ref") or f"spell:{spell_id}"),
            tags=tags,
        ))
    return _section(SheetSectionKind.SPELLS, entries, [], locale)


def _format_weight(value: Any) -> str:
    """Display a derived weight number without a trailing ``.0``."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "0"
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return "0"
    if number == number.to_integral_value():
        return str(int(number))
    rounded = number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _canonical_carrying(
    canonical: dict[str, Any], bundle: LoadedRulesetBundle,
) -> Mapping[str, Any]:
    """``derived.carrying`` for display; recompute old cards without writing."""

    derived = canonical.get("derived")
    carrying = derived.get("carrying") if isinstance(derived, dict) else None
    if isinstance(carrying, Mapping):
        return carrying
    from ..carrying import carrying_state
    from ..item_targets import owned_item_instances
    from ..species_rules import SpeciesTraitResolver
    from ...features.resources import effective_character_size

    equipment = canonical.get("equipment")
    equipment = equipment if isinstance(equipment, Mapping) else {}
    rows = owned_item_instances(canonical, canonical)
    if not isinstance(equipment.get("items"), list):
        grants = equipment.get("item_grants")
        if isinstance(grants, list):
            rows = [
                {
                    "item_ref": str(grant.get("item_ref") or ""),
                    "qty": grant.get("quantity", 1),
                }
                for grant in grants if isinstance(grant, Mapping)
            ]
    # 显示边界：旧卡（尚未经过首次 reconcile、无 ``derived.carrying``）若已有
    # ``equipment.items``，它只保存已穿戴项；背包里的 ``item_grants`` 不会补进
    # 这里的载重总数，因此首次 reconcile 前该数字是「已装备物品 + 金币」的下界，
    # 与本区块上方列出的全部 item_grants 条目口径不同。reconcile 写回完整
    # carrying 后两边一致；此回退路径不回写 canonical。
    abilities = canonical.get("abilities")
    return carrying_state(
        bundle,
        strength=(
            abilities.get("str") if isinstance(abilities, Mapping) else None
        ),
        size=effective_character_size(canonical),
        size_steps=SpeciesTraitResolver(bundle).carrying_capacity_size_steps(
            canonical,
        ),
        rows=rows,
        coins_gp=equipment.get("coins_gp"),
    )


def _carrying_entry(
    canonical: dict[str, Any], bundle: LoadedRulesetBundle, locale: str,
) -> SheetEntry:
    carrying = _canonical_carrying(canonical, bundle)
    unknown = carrying.get("unknown_weight_item_refs")
    unknown_count = (
        len([ref for ref in unknown if isinstance(ref, str)])
        if isinstance(unknown, list) else 0
    )
    return SheetEntry(
        id="equipment:carrying",
        label=_text("entry.carrying", locale),
        value=_text(
            "entry.carrying_value",
            locale,
            carried=_format_weight(carrying.get("carried_weight_lb")),
            capacity=_format_weight(carrying.get("carrying_capacity_lb")),
        ),
        detail=(
            _text("entry.carrying_unknown", locale, count=unknown_count)
            if unknown_count else None
        ),
        source_ref="derived:carrying",
    )


def _equipment_section(
    canonical: dict[str, Any], bundle: LoadedRulesetBundle, locale: str,
) -> SheetSection:
    equipment = canonical.get("equipment")
    equipment = equipment if isinstance(equipment, dict) else {}
    grants = equipment.get("item_grants")
    grants = grants if isinstance(grants, list) else []
    order: list[str] = []
    quantities: dict[str, int] = {}
    for grant in grants:
        if not isinstance(grant, dict):
            continue
        item_ref = str(grant.get("item_ref") or "")
        item_id = ref_id(item_ref, "item") or item_ref.split(":", 1)[-1]
        if not item_id:
            continue
        raw_quantity = grant.get("quantity", 1)
        quantity = raw_quantity if isinstance(raw_quantity, int) and not isinstance(raw_quantity, bool) else 1
        if item_id not in quantities:
            order.append(item_id)
            quantities[item_id] = 0
        quantities[item_id] += max(1, quantity)
    entries: list[SheetEntry] = []
    for item_id in order:
        entries.append(SheetEntry(
            id=f"equipment:{item_id}",
            label=_entity_name(bundle, "item", f"item:{item_id}"),
            value=str(quantities[item_id]),
            source_ref=f"item:{item_id}",
            detail=item_description(bundle, f"item:{item_id}"),
        ))
    entries.append(_carrying_entry(canonical, bundle, locale))
    return _section(SheetSectionKind.EQUIPMENT, entries, [], locale)


def _persona_section(persona_source: Any, locale: str) -> SheetSection:
    source = persona_source if isinstance(persona_source, dict) else {}
    entries: list[SheetEntry] = []
    empty_slots: list[SheetEmptySlot] = []
    reason = _text("persona.empty_slot", locale)
    for key, _limit in FIELD_LIMITS:
        label = _text(f"persona_slot.{key}", locale)
        raw = source.get(key)
        text = raw if isinstance(raw, str) else ""
        if text.strip():
            entries.append(SheetEntry(
                id=f"persona:{key}",
                label=label,
                value=text,
            ))
        else:
            empty_slots.append(SheetEmptySlot(
                id=f"persona:{key}",
                label=label,
                reason=reason,
                requirement_id="persona",
            ))
    return _section(SheetSectionKind.PERSONA, entries, empty_slots, locale)


def project_sheet(
    canonical: dict[str, Any],
    bundle: LoadedRulesetBundle,
    *,
    persona_source: Any = None,
) -> CharacterSheetProjection:
    """Project one canonical character into the workbench sheet sections."""

    locale = bundle.locale
    sections = [
        _identity_section(canonical, bundle, locale),
        _abilities_section(_valid_ability_values(canonical.get("abilities")), bundle, locale),
        _skills_section(canonical, bundle, locale),
        _proficiencies_section(canonical, bundle, locale),
        _features_section(canonical, bundle, locale),
    ]
    if _class_uses_spells(canonical, bundle):
        sections.append(_spells_section(canonical, bundle, locale))
    sections.append(_equipment_section(canonical, bundle, locale))
    sections.append(_persona_section(persona_source, locale))
    return CharacterSheetProjection(sections=sections)


def partial_sheet(
    draft: dict[str, Any],
    bundle: LoadedRulesetBundle,
    *,
    persona_source: Any = None,
) -> CharacterSheetProjection:
    """Partial sheet for an incomplete creation draft (identity/abilities/persona)."""

    locale = bundle.locale
    identity_entries: list[SheetEntry] = []
    name = draft.get("name")
    if isinstance(name, str) and name.strip():
        identity_entries.append(SheetEntry(
            id="identity:name",
            label=_text("entry.name", locale),
            value=name,
        ))
    for kind, field, entry_id, label_key in (
        ("species", "species_ref", "identity:species", "entry.species"),
        ("background", "background_ref", "identity:background", "entry.background"),
    ):
        ref = str(draft.get(field) or "")
        if not ref:
            continue
        entity_id = ref_id(ref, kind) or ref.split(":", 1)[-1]
        entity = bundle.get(kind, entity_id)
        if not isinstance(entity, dict):
            continue
        entity_name = entity.get("name")
        if isinstance(entity_name, str) and entity_name.strip():
            identity_entries.append(SheetEntry(
                id=entry_id,
                label=_text(label_key, locale),
                value=entity_name,
                source_ref=ref,
            ))
    sections = [
        _section(SheetSectionKind.IDENTITY, identity_entries, [], locale),
        _abilities_section(
            _valid_ability_values(draft.get("base_abilities")), bundle, locale,
        ),
        _persona_section(persona_source, locale),
    ]
    return CharacterSheetProjection(sections=sections)
