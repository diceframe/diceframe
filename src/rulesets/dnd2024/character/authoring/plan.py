"""Plan requirement mapping for the character workbench protocol."""

from __future__ import annotations

import logging
import re
from typing import Any

from src.localization.messages import has, t
from src.rulesets.bundle import LoadedRulesetBundle

from ..persona_suggestions import persona_suggestions
from ..primitives import ABILITY_IDS, humanize_id
from .contracts import (
    ABILITY_ROLL_FORMULA,
    PERSONA_FIELD_LIMITS,
    AbilitiesRequirement,
    AbilityMethodSpec,
    AbilityRollSpec,
    AutomationLevel,
    Issue,
    IssueSeverity,
    PersonaRequirement,
    PersonaSlot,
    PersonaSlotKey,
    PersonaSuggestion,
    PlanOption,
    Requirement,
    RequirementKind,
    SuggestionSlot,
)
from .error_codes import ISSUE_CODE_PATTERN

logger = logging.getLogger("trpg")

_AUTHORING_NS = "rulesets.dnd2024.character.authoring"
_ISSUE_CODE_RE = re.compile(ISSUE_CODE_PATTERN)
_AUTOMATION_VALUES = frozenset({"deterministic", "guided", "reference"})
_KNOWN_REASON_CODES = frozenset({
    "not_proficient",
    "already_expertise",
    "already_known",
    "not_standard",
    "effect_not_implemented",
    "already_owned",
    "already_bound",
    "no_eligible_cantrip",
    "level",
    "prerequisite_invocation",
    "ability_prerequisite",
    "feature",
    "proficiency",
    "spellcasting",
    "damage",
    "attack_roll",
    "range",
    "unknown",
})
_METAMAGIC_OPTION_IDS = frozenset({
    "careful_spell",
    "distant_spell",
    "empowered_spell",
    "extended_spell",
    "heightened_spell",
    "quickened_spell",
    "seeking_spell",
    "subtle_spell",
    "transmuted_spell",
    "twinned_spell",
})


def _text(key: str, locale: str, **params: Any) -> str:
    return t(f"{_AUTHORING_NS}.{key}", locale, **params)


def _as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return default
    return default


def _automation(value: Any) -> AutomationLevel | None:
    if isinstance(value, str) and value in _AUTOMATION_VALUES:
        return AutomationLevel(value)
    return None


def _issue_from_reason(reason: Any, locale: str) -> Issue:
    text = str(reason) if reason is not None else ""
    code = text if _ISSUE_CODE_RE.fullmatch(text) else "option_unavailable"
    if code in _KNOWN_REASON_CODES:
        message = _text(f"option_reason.{code}", locale)
    elif text.strip():
        message = text
    else:
        message = _text("issue.option_unavailable", locale)
    return Issue(code=code, severity=IssueSeverity.WARNING, message=message)


def _description_from_row(row: dict[str, Any]) -> str | None:
    raw = row.get("description")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def _option_from_row(
    row: dict[str, Any],
    locale: str,
    *,
    ref_key: str = "ref",
    facts: dict[str, Any] | None = None,
) -> PlanOption:
    ref = row.get(ref_key)
    if ref is None and ref_key != "value":
        ref = row.get("value")
    ref_text = str(ref or "")
    raw_name = row.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        name = raw_name
    else:
        name = humanize_id(ref_text.split(":", 1)[-1])
    raw_source = row.get("source_ref")
    source_ref = (
        raw_source if isinstance(raw_source, str) and raw_source.strip() else None
    )
    available = row.get("available", True) is not False
    reasons = row.get("unavailable_reasons")
    issues: list[Issue] = []
    if not available:
        if isinstance(reasons, list) and reasons:
            issues = [_issue_from_reason(reason, locale) for reason in reasons]
        if not issues:
            issues = [Issue(
                code="option_unavailable",
                severity=IssueSeverity.WARNING,
                message=_text("issue.option_unavailable", locale),
            )]
    return PlanOption(
        ref=ref_text,
        name=name,
        description=_description_from_row(row),
        source_ref=source_ref,
        facts=dict(facts or {}),
        available=available,
        unavailable_reasons=issues,
        automation_level=_automation(row.get("automation_level")),
    )


def _ref_options(rows: Any, locale: str) -> list[PlanOption]:
    if not isinstance(rows, list):
        return []
    return [
        _option_from_row(row, locale, ref_key="ref")
        for row in rows
        if isinstance(row, dict)
    ]


def _value_options(rows: Any, locale: str) -> list[PlanOption]:
    if not isinstance(rows, list):
        return []
    return [
        _option_from_row(row, locale, ref_key="value")
        for row in rows
        if isinstance(row, dict)
    ]


def _advancement_facts(
    row: dict[str, Any], locale: str, bundle: LoadedRulesetBundle,
) -> dict[str, Any]:
    """Lift engine-private option fields into `PlanOption.facts` for advancement."""

    facts: dict[str, Any] = {}
    if "ability_increase" in row:
        facts["ability_increase"] = row.get("ability_increase")
    if "bind_options" in row:
        raw_binds = row.get("bind_options")
        binds: list[dict[str, Any]] = []
        if isinstance(raw_binds, list):
            for raw in raw_binds:
                if not isinstance(raw, dict):
                    continue
                value = str(raw.get("value") or "")
                if not value:
                    continue
                available = raw.get("available", True) is not False
                reasons = raw.get("unavailable_reasons")
                issues: list[Issue] = []
                if not available and isinstance(reasons, list):
                    issues = [
                        _issue_from_reason(reason, locale)
                        for reason in reasons
                    ]
                binds.append({
                    "value": value,
                    "name": _advancement_ref_name(bundle, value),
                    "available": available,
                    "unavailable_reasons": [
                        issue.model_dump(mode="json") for issue in issues
                    ],
                })
        facts["bind_options"] = binds
    return facts


def _advancement_options(
    rows: Any, locale: str, bundle: LoadedRulesetBundle, *,
    ref_key: str = "value",
) -> list[PlanOption]:
    if not isinstance(rows, list):
        return []
    options: list[PlanOption] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        options.append(_option_from_row(
            row,
            locale,
            ref_key=ref_key,
            facts=_advancement_facts(row, locale, bundle),
        ))
    return options


def _advancement_ref_name(bundle: LoadedRulesetBundle, ref: str) -> str:
    if ref.startswith("spell:"):
        spell_id = ref.split(":", 1)[1]
        catalog = bundle.get("spell_catalog", "srd_spells") or {}
        rows = catalog.get("spells") if isinstance(catalog, dict) else None
        for row in rows or []:
            if not isinstance(row, dict) or str(row.get("id")) != spell_id:
                continue
            name = row.get("name")
            if isinstance(name, str) and name.strip():
                return name
        return humanize_id(spell_id)
    name = _resolve_choice_name(bundle, ref)
    if ":" in ref and name == humanize_id(ref):
        return humanize_id(ref.split(":", 1)[1])
    return name


def _metamagic_option_name(option_id: str, locale: str) -> str:
    if option_id in _METAMAGIC_OPTION_IDS:
        key = f"{_AUTHORING_NS}.metamagic.{option_id}"
        if has(key, locale):
            return _text(f"metamagic.{option_id}", locale)
    return humanize_id(option_id)


def _metamagic_options(rows: Any, locale: str) -> list[PlanOption]:
    options: list[PlanOption] = []
    if not isinstance(rows, list):
        return options
    for row in rows:
        if not isinstance(row, dict):
            continue
        value = str(row.get("value") or "")
        localized = _metamagic_option_name(value, locale)
        options.append(_option_from_row({**row, "name": localized}, locale, ref_key="value"))
    return options


def _replace_option(
    raw: Any, bundle: LoadedRulesetBundle,
    name_by_ref: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    raw_name: Any = ""
    if isinstance(raw, str):
        ref, object_ref = raw, ""
    elif isinstance(raw, dict):
        ref = str(raw.get("ref") or "")
        object_ref = str(raw.get("object_ref") or "")
        raw_name = raw.get("name")
    else:
        return None
    if not ref:
        return None
    if isinstance(raw_name, str) and raw_name.strip():
        name = raw_name.strip()
    elif name_by_ref and ref in name_by_ref:
        name = name_by_ref[ref]
    else:
        name = _advancement_ref_name(bundle, ref)
    row: dict[str, Any] = {
        "ref": ref,
        "object_ref": object_ref or None,
        "name": name,
    }
    if object_ref:
        row["binding_name"] = _advancement_ref_name(bundle, object_ref)
    return row


def _normalize_replace(
    raw: dict[str, Any], bundle: LoadedRulesetBundle,
    name_by_ref: dict[str, str] | None = None,
) -> dict[str, Any]:
    def normalize_list(rows: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not isinstance(rows, list):
            return out
        for row in rows:
            option = _replace_option(row, bundle, name_by_ref)
            if option is not None:
                out.append(option)
        return out

    return {
        "count": _as_int(raw.get("count")),
        "drop_options": normalize_list(raw.get("drop_options")),
        "add_options": normalize_list(raw.get("add_options")),
    }


def _resolve_choice_name(bundle: LoadedRulesetBundle, value: str) -> str:
    if ":" in value:
        kind, entity_id = value.split(":", 1)
        entity = bundle.get(kind, entity_id)
        if isinstance(entity, dict):
            name = entity.get("name")
            if isinstance(name, str) and name.strip():
                return name
    for kind in ("species", "feat", "skill", "language", "feature"):
        entity = bundle.get(kind, value)
        if isinstance(entity, dict):
            name = entity.get("name")
            if isinstance(name, str) and name.strip():
                return name
    return humanize_id(value)


def _ability_name(bundle: LoadedRulesetBundle, ability_id: str) -> str:
    entity = bundle.get("ability", ability_id) or {}
    name = entity.get("name")
    if isinstance(name, str) and name.strip():
        return name
    return humanize_id(ability_id)


def _spell_catalog_ids(bundle: LoadedRulesetBundle) -> set[str]:
    catalog = bundle.get("spell_catalog", "srd_spells") or {}
    rows = catalog.get("spells") if isinstance(catalog, dict) else None
    return {
        str(row.get("id"))
        for row in rows or []
        if isinstance(row, dict) and row.get("id") is not None
    }


def _abilities_requirement(choices: dict[str, Any], locale: str) -> Requirement | None:
    methods: list[AbilityMethodSpec] = []
    for raw in choices.get("ability_methods") or []:
        if not isinstance(raw, dict):
            continue
        method_id = str(raw.get("id") or "")
        automation = _automation(raw.get("automation_level"))
        raw_source = raw.get("source_ref")
        source_ref = (
            raw_source if isinstance(raw_source, str) and raw_source.strip() else None
        )
        if method_id == "standard_array":
            values = raw.get("values")
            if not isinstance(values, list) or len(values) != len(ABILITY_IDS):
                continue
            methods.append(AbilityMethodSpec(
                id="standard_array",
                automation_level=automation or AutomationLevel.DETERMINISTIC,
                source_ref=source_ref,
                values=[_as_int(value) for value in values],
            ))
        elif method_id == "point_buy":
            raw_costs = raw.get("costs")
            if not isinstance(raw_costs, dict):
                raw_costs = {}
            costs = {str(key): _as_int(value) for key, value in raw_costs.items()}
            methods.append(AbilityMethodSpec(
                id="point_buy",
                automation_level=automation or AutomationLevel.DETERMINISTIC,
                source_ref=source_ref,
                budget=_as_int(raw.get("budget"), 27),
                costs=costs,
            ))
        elif method_id == "rolled":
            methods.append(AbilityMethodSpec(
                id="rolled",
                automation_level=automation or AutomationLevel.GUIDED,
                source_ref=source_ref,
                roll=AbilityRollSpec(
                    formula=ABILITY_ROLL_FORMULA,
                    count=6,
                    modes=["roll", "manual"],
                ),
            ))
    if not methods:
        return None
    recommended: dict[str, int] = {}
    raw_recommended = choices.get("recommended_base_abilities")
    if isinstance(raw_recommended, dict):
        for key in ABILITY_IDS:
            value = raw_recommended.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and 3 <= value <= 18:
                recommended[key] = value
    return Requirement(
        id="abilities",
        kind=RequirementKind.ABILITIES,
        title=_text("requirement.abilities", locale),
        required=True,
        min_selections=0,
        max_selections=None,
        abilities=AbilitiesRequirement(
            methods=methods,
            recommended_values=recommended,
        ),
    )


def _feature_choice_requirement(
    row: Any,
    *,
    kind: RequirementKind,
    locale: str,
    total_options: int | None = None,
    default_refs: list[str] | None = None,
) -> Requirement | None:
    if not isinstance(row, dict):
        return None
    owner = str(row.get("owner") or "")
    feature_id = str(row.get("feature_id") or "")
    choice_id = str(row.get("choice_id") or "")
    slot_id = str(row.get("id") or "") or (
        f"feature_choice:{owner}:{feature_id}:{choice_id}"
    )
    count = _as_int(row.get("count"))
    payload = {key: value for key, value in row.items() if key != "options"}
    return Requirement(
        id=slot_id,
        kind=kind,
        title=_text("requirement.feature_choice", locale),
        required=True,
        min_selections=count,
        max_selections=count,
        options=_value_options(row.get("options"), locale),
        total_options=total_options,
        default_refs=list(default_refs or []),
        payload=payload,
    )


def creation_requirements(
    choices: dict[str, Any],
    bundle: LoadedRulesetBundle,
    *,
    background_ref: str | None = None,
) -> list[Requirement]:
    """Map ``builder_choices`` output onto ordered workbench requirements."""

    locale = bundle.locale
    requirements: list[Requirement] = []

    abilities = _abilities_requirement(choices, locale)
    if abilities is not None:
        requirements.append(abilities)

    class_skill_count = _as_int(choices.get("class_skill_count"))
    if class_skill_count > 0:
        requirements.append(Requirement(
            id="class_skills",
            kind=RequirementKind.SKILL,
            title=_text("requirement.class_skills", locale),
            required=True,
            min_selections=class_skill_count,
            max_selections=class_skill_count,
            options=_ref_options(choices.get("class_skills"), locale),
            payload={"draft_key": "class_skill_refs"},
        ))

    sizes = [
        str(value)
        for value in (choices.get("species_sizes") or [])
        if isinstance(value, str) and value
    ]
    if len(sizes) > 1:
        requirements.append(Requirement(
            id="species_size",
            kind=RequirementKind.CHOICE,
            title=_text("requirement.species_size", locale),
            required=True,
            min_selections=1,
            max_selections=1,
            options=[PlanOption(ref=value, name=humanize_id(value)) for value in sizes],
            payload={"draft_key": "species_size"},
        ))

    for spec in choices.get("species_choices") or []:
        if not isinstance(spec, dict):
            continue
        spec_id = str(spec.get("id") or "")
        if not spec_id:
            continue
        count = _as_int(spec.get("count"))
        raw_values = (
            spec.get("option_ids")
            if isinstance(spec.get("option_ids"), list)
            else spec.get("option_refs")
        )
        options = [
            PlanOption(
                ref=str(value),
                name=_resolve_choice_name(bundle, str(value)),
            )
            for value in (raw_values or [])
        ]
        requirements.append(Requirement(
            id=f"species_choices:{spec_id}",
            kind=RequirementKind.CHOICE,
            title=_text("requirement.species_choices", locale),
            required=True,
            min_selections=count,
            max_selections=count,
            options=options,
            payload={"draft_key": "species_choice_answers", "choice_id": spec_id},
        ))

    species_skill_count = _as_int(choices.get("species_skill_count"))
    if species_skill_count > 0:
        requirements.append(Requirement(
            id="species_skills",
            kind=RequirementKind.SKILL,
            title=_text("requirement.species_skills", locale),
            required=True,
            min_selections=species_skill_count,
            max_selections=species_skill_count,
            options=_ref_options(choices.get("species_skills"), locale),
            payload={"draft_key": "species_skill_refs"},
        ))

    species_feat_count = _as_int(choices.get("species_feat_count"))
    if species_feat_count > 0:
        requirements.append(Requirement(
            id="species_feats",
            kind=RequirementKind.FEAT,
            title=_text("requirement.species_feats", locale),
            required=True,
            min_selections=species_feat_count,
            max_selections=species_feat_count,
            options=_ref_options(choices.get("species_feats"), locale),
            payload={"draft_key": "species_feat_refs"},
        ))

    origin_feat_options = _ref_options(choices.get("origin_feats"), locale)
    if origin_feat_options:
        option_refs = {option.ref for option in origin_feat_options}
        default_feat_ref = str(choices.get("default_background_feat_ref") or "")
        default_refs = [default_feat_ref] if default_feat_ref in option_refs else []
        requirements.append(Requirement(
            id="background_feat",
            kind=RequirementKind.FEAT,
            title=_text("requirement.background_feat", locale),
            description=_text("requirement.background_feat_description", locale),
            required=False,
            min_selections=0,
            max_selections=1,
            options=origin_feat_options,
            recommended_refs=list(default_refs),
            default_refs=list(default_refs),
            payload={"draft_key": "background_feat_ref"},
        ))

    tool_count = _as_int(choices.get("class_tool_count"))
    if tool_count > 0:
        requirements.append(Requirement(
            id="class_tools",
            kind=RequirementKind.CHOICE,
            title=_text("requirement.class_tools", locale),
            required=True,
            min_selections=tool_count,
            max_selections=tool_count,
            options=_ref_options(choices.get("class_tools"), locale),
            payload={"draft_key": "class_tool_refs"},
        ))

    class_spells = choices.get("class_spells")
    class_spells = class_spells if isinstance(class_spells, dict) else {}
    spell_reqs = class_spells.get("requirements")
    spell_reqs = spell_reqs if isinstance(spell_reqs, dict) else {}
    recommended = choices.get("recommended_class_spells")
    recommended = recommended if isinstance(recommended, dict) else {}

    def recommended_refs(key: str, option_refs: set[str]) -> list[str]:
        refs: list[str] = []
        for raw_id in recommended.get(key) or []:
            ref = f"spell:{raw_id}"
            if ref in option_refs and ref not in refs:
                refs.append(ref)
        return refs

    cantrip_options = _ref_options(class_spells.get("cantrips"), locale)
    leveled_options = _ref_options(class_spells.get("leveled_spells"), locale)
    cantrip_refs = {option.ref for option in cantrip_options}
    leveled_refs = {option.ref for option in leveled_options}

    cantrip_count = _as_int(spell_reqs.get("cantrip_count"))
    if cantrip_count > 0:
        requirements.append(Requirement(
            id="cantrips",
            kind=RequirementKind.SPELL,
            title=_text("requirement.cantrips", locale),
            required=True,
            min_selections=cantrip_count,
            max_selections=cantrip_count,
            options=cantrip_options,
            recommended_refs=recommended_refs("cantrip_ids", cantrip_refs),
            payload={**spell_reqs, "draft_key": "class_spell_choices.cantrip_refs"},
        ))

    spellbook_minimum = _as_int(spell_reqs.get("spellbook_minimum"))
    if spellbook_minimum > 0:
        requirements.append(Requirement(
            id="spellbook",
            kind=RequirementKind.SPELL,
            title=_text("requirement.spellbook", locale),
            required=True,
            min_selections=spellbook_minimum,
            max_selections=None,
            options=leveled_options,
            recommended_refs=recommended_refs("spellbook_ids", leveled_refs),
            payload={**spell_reqs, "draft_key": "class_spell_choices.spellbook_refs"},
        ))

    prepared_count = _as_int(spell_reqs.get("prepared_spell_count"))
    if prepared_count > 0:
        requirements.append(Requirement(
            id="prepared_spells",
            kind=RequirementKind.SPELL,
            title=_text("requirement.prepared_spells", locale),
            required=True,
            min_selections=prepared_count,
            max_selections=prepared_count,
            options=leveled_options,
            recommended_refs=recommended_refs("prepared_spell_ids", leveled_refs),
            payload={
                **spell_reqs,
                "draft_key": "class_spell_choices.prepared_spell_refs",
            },
        ))

    for slot in class_spells.get("grant_slots") or []:
        if not isinstance(slot, dict):
            continue
        selected = slot.get("selected_refs")
        selected_count = len(selected) if isinstance(selected, list) else 0
        remaining = _as_int(slot.get("count")) - selected_count
        if remaining <= 0:
            continue
        slot_id = str(slot.get("id") or slot.get("slot_id") or "")
        payload = {key: value for key, value in slot.items() if key != "options"}
        requirements.append(Requirement(
            id=f"spell_grants:{slot_id}",
            kind=RequirementKind.SPELL,
            title=_text("requirement.spell_grants", locale),
            required=True,
            min_selections=remaining,
            max_selections=remaining,
            options=_ref_options(slot.get("options"), locale),
            payload=payload,
        ))

    for slot in class_spells.get("free_cast_slots") or []:
        if not isinstance(slot, dict) or slot.get("selected"):
            continue
        slot_id = str(slot.get("slot_id") or slot.get("id") or "")
        payload = {key: value for key, value in slot.items() if key != "options"}
        requirements.append(Requirement(
            id=f"spell_grants:{slot_id}",
            kind=RequirementKind.SPELL,
            title=_text("requirement.spell_grants", locale),
            required=True,
            min_selections=1,
            max_selections=1,
            options=_ref_options(slot.get("options"), locale),
            payload=payload,
        ))

    spell_ids = _spell_catalog_ids(bundle)
    for entry in choices.get("feat_choices") or []:
        if not isinstance(entry, dict):
            continue
        feat_ref = str(entry.get("feat_ref") or "")
        for spec in entry.get("specs") or []:
            if not isinstance(spec, dict):
                continue
            spec_id = str(spec.get("id") or "")
            if not spec_id:
                continue
            raw_options = spec.get("options")
            rows = raw_options if isinstance(raw_options, list) else []
            option_values = [
                str(row.get("value"))
                for row in rows
                if isinstance(row, dict) and row.get("value") is not None
            ]
            all_spells = bool(option_values) and all(
                value in spell_ids for value in option_values
            )
            spec_name = str(spec.get("name") or spec_id)
            requirements.append(Requirement(
                id=f"feat_choice:{feat_ref}:{spec_id}",
                kind=RequirementKind.SPELL if all_spells else RequirementKind.CHOICE,
                title=f"{_text('requirement.feat_choice', locale)} · {spec_name}",
                required=True,
                min_selections=_as_int(spec.get("count")),
                max_selections=_as_int(spec.get("count")),
                options=_value_options(rows, locale),
                payload={"feat_ref": feat_ref, "spec_id": spec_id},
            ))

    for row in choices.get("skill_choices") or []:
        requirement = _feature_choice_requirement(
            row, kind=RequirementKind.SKILL, locale=locale,
        )
        if requirement is not None:
            requirements.append(requirement)
    for row in choices.get("language_choices") or []:
        requirement = _feature_choice_requirement(
            row, kind=RequirementKind.CHOICE, locale=locale,
        )
        if requirement is not None:
            requirements.append(requirement)
    for row in choices.get("feature_option_choices") or []:
        requirement = _feature_choice_requirement(
            row, kind=RequirementKind.FEATURE_OPTION, locale=locale,
        )
        if requirement is not None:
            requirements.append(requirement)
    for row in choices.get("invocation_choices") or []:
        if not isinstance(row, dict):
            continue
        options = _value_options(row.get("options"), locale)
        option_refs = {option.ref for option in options}
        selected = [
            str(ref) for ref in row.get("selected_refs") or []
            if str(ref) in option_refs
        ]
        total = _as_int(row.get("total"))
        requirement = _feature_choice_requirement(
            row,
            kind=RequirementKind.FEATURE_OPTION,
            locale=locale,
            total_options=total if total >= len(options) else None,
            default_refs=selected,
        )
        if requirement is not None:
            requirements.append(requirement)

    equipment_packages = choices.get("equipment_packages")
    if isinstance(equipment_packages, list) and equipment_packages:
        requirements.append(Requirement(
            id="equipment",
            kind=RequirementKind.EQUIPMENT,
            title=_text("requirement.equipment", locale),
            required=True,
            min_selections=1,
            max_selections=1,
            options=_ref_options(equipment_packages, locale),
            payload={"draft_key": "equipment_package_ref"},
        ))
    background_packages = choices.get("background_equipment_packages")
    if isinstance(background_packages, list) and background_packages:
        requirements.append(Requirement(
            id="background_equipment",
            kind=RequirementKind.EQUIPMENT,
            title=_text("requirement.background_equipment", locale),
            required=True,
            min_selections=1,
            max_selections=1,
            options=_ref_options(background_packages, locale),
            payload={"draft_key": "background_equipment_package_ref"},
        ))

    slots = [
        PersonaSlot(
            key=PersonaSlotKey(key),
            label=_text(f"persona_slot.{key}", locale),
            limit=limit,
        )
        for key, limit in PERSONA_FIELD_LIMITS.items()
    ]
    suggestions = [
        PersonaSuggestion(
            slot=SuggestionSlot(row["slot"]),
            text=row["text"],
            source_ref=row["source_ref"],
        )
        for row in persona_suggestions(bundle, background_ref)
    ]
    requirements.append(Requirement(
        id="persona",
        kind=RequirementKind.PERSONA,
        title=_text("requirement.persona", locale),
        required=False,
        min_selections=0,
        max_selections=None,
        persona=PersonaRequirement(slots=slots, suggestions=suggestions),
    ))
    return requirements


def _advancement_requirement(
    raw: dict[str, Any], bundle: LoadedRulesetBundle, locale: str,
) -> Requirement | None:
    kind = str(raw.get("kind") or "")
    req_id = str(raw.get("id") or "")
    raw_options = raw.get("options")
    options_rows = raw_options if isinstance(raw_options, list) else []
    payload = {key: value for key, value in raw.items() if key != "options"}
    required = bool(raw.get("required", True))

    if kind == "single":
        options = _advancement_options(options_rows, locale, bundle)
        if req_id == "subclass_ref":
            return Requirement(
                id="subclass_ref",
                kind=RequirementKind.SUBCLASS,
                title=_text("requirement.subclass_ref", locale),
                required=True,
                min_selections=1,
                max_selections=1,
                options=options,
                payload={**payload, "draft_key": "choices.subclass_ref"},
            )
        if req_id in ("feat_ref", "epic_boon_ref"):
            return Requirement(
                id=req_id,
                kind=RequirementKind.FEAT,
                title=_text(f"requirement.{req_id}", locale),
                required=required,
                min_selections=1,
                max_selections=1,
                options=options,
                payload={**payload, "draft_key": f"choices.{req_id}"},
            )
        logger.warning("unknown single requirement id: %s", req_id)
        return None

    if kind == "ability_increase":
        total = _as_int(raw.get("total"))
        allowed = raw.get("allowed")
        if allowed == "any" or not isinstance(allowed, list) or not allowed:
            ability_ids = list(ABILITY_IDS)
        else:
            ability_ids = [str(item) for item in allowed if str(item) in ABILITY_IDS]
        maximum = _as_int(raw.get("maximum_score"))
        pattern = str(raw.get("pattern") or "")
        auto = raw.get("auto")
        options = [
            PlanOption(
                ref=ability_id,
                name=_ability_name(bundle, ability_id),
                facts={
                    "maximum": maximum,
                    "points": total,
                    "pattern": pattern,
                    "auto": auto,
                },
            )
            for ability_id in ability_ids
        ]
        return Requirement(
            id="ability_score_increases",
            kind=RequirementKind.ASI,
            title=_text("requirement.ability_score_increases", locale),
            required=True,
            min_selections=total,
            max_selections=total,
            options=options,
            payload={**payload, "draft_key": "choices.ability_score_increases"},
        )

    if kind == "spell_selection":
        spell_options: list[PlanOption] = []
        seen: set[str] = set()
        rows = list(raw.get("cantrips") or []) + list(raw.get("leveled_spells") or [])
        for row in rows:
            if not isinstance(row, dict):
                continue
            ref = row.get("ref")
            if not isinstance(ref, str) or not ref:
                raw_id = row.get("id")
                ref = f"spell:{raw_id}" if raw_id else ""
            if not ref or ref in seen:
                continue
            seen.add(ref)
            raw_name = row.get("name")
            name = (
                raw_name
                if isinstance(raw_name, str) and raw_name.strip()
                else humanize_id(ref.split(":", 1)[-1])
            )
            raw_level = row.get("level", 0)
            level = (
                raw_level
                if isinstance(raw_level, int) and not isinstance(raw_level, bool)
                else 0
            )
            raw_source = row.get("source_ref")
            spell_options.append(PlanOption(
                ref=ref,
                name=name,
                description=_description_from_row(row),
                source_ref=(
                    raw_source
                    if isinstance(raw_source, str) and raw_source.strip()
                    else None
                ),
                facts={"level": level},
            ))
        return Requirement(
            id="class_spell_choices",
            kind=RequirementKind.SPELL,
            title=_text("requirement.class_spell_choices", locale),
            required=required,
            min_selections=0,
            max_selections=None,
            options=spell_options,
            payload={**payload, "draft_key": "choices.class_spell_choices"},
        )

    if kind == "feature_choice":
        owner = str(raw.get("owner") or "")
        feature_id = str(raw.get("feature_id") or "")
        choice_id = str(raw.get("choice_id") or "")
        if not req_id:
            req_id = f"feature_choice:{owner}:{feature_id}:{choice_id}"
        count = _as_int(raw.get("count"))
        normalized_payload = {
            key: value
            for key, value in payload.items()
            if key != "choice_id"
        }
        normalized_payload["slot"] = {
            "owner": owner,
            "feature_id": feature_id,
            "choice_id": choice_id,
        }
        normalized_payload["draft_key"] = "choices.feature_choices"
        raw_replace = raw.get("replace")
        if isinstance(raw_replace, dict):
            name_by_ref: dict[str, str] = {}
            for row in options_rows:
                if not isinstance(row, dict):
                    continue
                value = row.get("value")
                name = row.get("name")
                if value is None or not isinstance(name, str) or not name.strip():
                    continue
                name_by_ref[str(value)] = name
            normalized_payload["replace"] = _normalize_replace(
                raw_replace, bundle, name_by_ref,
            )
        return Requirement(
            id=req_id,
            kind=RequirementKind.FEATURE_OPTION,
            title=_text("requirement.feature_choice", locale),
            required=required,
            min_selections=count,
            max_selections=count,
            options=_advancement_options(options_rows, locale, bundle),
            payload=normalized_payload,
        )

    if kind == "metamagic":
        count = _as_int(raw.get("count"))
        return Requirement(
            id=req_id or "metamagic_option_ids",
            kind=RequirementKind.CHOICE,
            title=_text("requirement.metamagic_option_ids", locale),
            required=True,
            min_selections=count,
            max_selections=count,
            options=_metamagic_options(options_rows, locale),
            payload={**payload, "draft_key": "choices.metamagic_option_ids"},
        )

    if kind == "metamagic_replace":
        raw_known = raw.get("known")
        known_options = [
            {
                "value": str(item),
                "name": _metamagic_option_name(str(item), locale),
            }
            for item in (raw_known if isinstance(raw_known, list) else [])
            if str(item)
        ]
        return Requirement(
            id=req_id or "metamagic_replace",
            kind=RequirementKind.CHOICE,
            title=_text("requirement.metamagic_replace", locale),
            required=False,
            min_selections=0,
            max_selections=1,
            options=_metamagic_options(options_rows, locale),
            payload={
                **payload,
                "known_options": known_options,
                "draft_key": "choices.metamagic_replace",
            },
        )

    if kind == "known_forms":
        form_options = [
            _option_from_row(
                row,
                locale,
                ref_key="value",
                facts={"cr": row.get("cr"), **_advancement_facts(row, locale, bundle)},
            )
            for row in options_rows
            if isinstance(row, dict)
        ]
        count = _as_int(raw.get("count"))
        return Requirement(
            id=req_id or "known_form_refs",
            kind=RequirementKind.CHOICE,
            title=_text("requirement.known_form_refs", locale),
            required=True,
            min_selections=count,
            max_selections=count,
            options=form_options,
            payload={**payload, "draft_key": "choices.known_form_refs"},
        )

    logger.warning("unknown advancement requirement kind: %s", kind)
    return None


def _hp_method_requirement(
    bundle: LoadedRulesetBundle, class_ref: str | None, locale: str,
) -> Requirement | None:
    if not class_ref:
        return None
    class_id = str(class_ref).removeprefix("class:")
    class_entity = bundle.get("class", class_id)
    if not isinstance(class_entity, dict):
        return None
    hit_die = _as_int(class_entity.get("hit_die"))
    if hit_die <= 0:
        return None
    return Requirement(
        id="hp_method",
        kind=RequirementKind.CHOICE,
        title=_text("requirement.hp_method", locale),
        required=True,
        min_selections=1,
        max_selections=1,
        options=[
            PlanOption(
                ref="fixed", name=_text("option.hp_fixed", locale),
            ),
            PlanOption(
                ref="rolled", name=_text("option.hp_rolled", locale),
            ),
        ],
        payload={
            "draft_key": "choices.hp_method",
            "roll_draft_key": "choices.hp_roll",
            "hit_die": hit_die,
            "fixed_hp_per_level": _as_int(class_entity.get("fixed_hp_per_level")),
            "min_roll": 1,
            "default_ref": "fixed",
        },
    )


def advancement_requirements(
    engine_requirements: list[dict[str, Any]], bundle: LoadedRulesetBundle,
    *,
    class_ref: str | None = None,
) -> list[Requirement]:
    """Map advancement preview requirements onto workbench requirements."""

    locale = bundle.locale
    result: list[Requirement] = []
    for raw in engine_requirements or []:
        if not isinstance(raw, dict):
            continue
        requirement = _advancement_requirement(raw, bundle, locale)
        if requirement is not None:
            result.append(requirement)
    hp_requirement = _hp_method_requirement(bundle, class_ref, locale)
    if hp_requirement is not None:
        result.append(hp_requirement)
    return result
