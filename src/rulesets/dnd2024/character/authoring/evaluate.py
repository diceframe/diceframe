"""Evaluation helpers: ability rolls, persona, diffs and issue mapping."""

from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

from pydantic import ValidationError

from src.localization.messages import t

from ...narrative_profile import FIELD_LIMITS
from .contracts import (
    MAX_ABILITY_ROLL_HISTORY,
    AbilityRoll,
    CharacterSheetProjection,
    Issue,
    IssueSeverity,
    LegacyAbilityRoll,
    SheetDiff,
    SheetDiffChange,
    SheetDiffEntry,
    SheetEntry,
)

_AUTHORING_NS = "rulesets.dnd2024.character.authoring"


class WorkbenchRequestError(ValueError):
    """A request-level semantic problem mapped to ``invalid_request``."""


def _text(key: str, locale: str, **params: Any) -> str:
    return t(f"{_AUTHORING_NS}.{key}", locale, **params)


_CLASS_SKILL_COUNT_RE = re.compile(r"^class requires exactly (\d+) skill choices$")
_LABEL_COUNT_RE = re.compile(r"^(species skill|species feat|class tool) requires exactly (\d+) different choices$")


def issue_from_validation_error(raw: str, locale: str) -> Issue:
    """Map a builder validation string to a structured Issue with target field and localized copy."""
    text = str(raw or "").strip()
    low = text.lower()
    field: str | None = None
    msg = text

    if text == "character name is required":
        field, msg = "name", _text("draft_error.name_required", locale)
    elif "character name must not exceed" in low:
        field, msg = "name", _text("draft_error.name_too_long", locale)
    elif "character creation currently supports level 1" in low:
        field, msg = "level", _text("draft_error.level_creation_only", locale)
    elif low.startswith("class_ref must use") or low.startswith("unknown class reference"):
        field, msg = "class_ref", _text("draft_error.class_required", locale)
    elif low.startswith("species_ref must use") or low.startswith("unknown species reference"):
        field, msg = "species_ref", _text("draft_error.species_required", locale)
    elif low.startswith("background_ref must use") or low.startswith("unknown background reference"):
        field, msg = "background_ref", _text("draft_error.background_required", locale)
    elif low.startswith("alignment "):
        field, msg = "alignment", _text("draft_error.alignment_invalid", locale)
    elif low.startswith("base_abilities"):
        field, msg = "base_abilities", _text("draft_error.base_abilities_incomplete", locale)
    elif low.startswith("standard_array abilities"):
        field, msg = "base_abilities", _text("draft_error.standard_array_invalid", locale)
    elif "point_buy abilities must each be from" in low:
        field, msg = "base_abilities", _text("draft_error.point_buy_range", locale)
    elif "point_buy abilities must spend exactly" in low:
        field, msg = "base_abilities", _text("draft_error.point_buy_total", locale)
    elif low.startswith("rolled abilities"):
        field, msg = "base_abilities", _text("draft_error.rolled_range", locale)
    elif low.startswith("base ability ") or low.startswith("ability_method"):
        field, msg = "base_abilities", _text("draft_error.ability_out_of_range", locale)
    elif low.startswith("final ability "):
        field, msg = "background_ability_bonuses", _text("draft_error.ability_over_20", locale)
    elif "background ability bonuses contain" in low:
        field, msg = "background_ability_bonuses", _text("draft_error.background_bonus_not_allowed", locale)
    elif low.startswith("background feat choice must use") or low.startswith("background feat choice must be a feat reference"):
        field, msg = "background_feat_ref", _text("draft_error.background_feat_invalid", locale)
    elif low.startswith("background feat"):
        field, msg = "background_feat_ref", _text("draft_error.background_feat_not_origin", locale)
    elif low.startswith("background_ability_bonuses") or "background ability bonuses must be" in low:
        field, msg = "background_ability_bonuses", _text("draft_error.background_bonus_pattern", locale)
    elif (m := _CLASS_SKILL_COUNT_RE.match(low)):
        field, msg = "class_skill_refs", _text("draft_error.class_skills_count", locale, count=int(m.group(1)))
    elif "class skill choices must not contain duplicates" in low:
        field, msg = "class_skill_refs", _text("draft_error.class_skills_duplicate", locale)
    elif "class skill choice is not allowed" in low or low.startswith("class_skill_refs"):
        field, msg = "class_skill_refs", _text("draft_error.class_skills_not_allowed", locale)
    elif "class skill choices must not duplicate background" in low:
        field, msg = "class_skill_refs", _text("draft_error.class_skills_overlap_background", locale)
    elif low.startswith("equipment_package_ref must use") or low.startswith("unknown equipment_package"):
        field, msg = "equipment_package_ref", _text("draft_error.equipment_package_required", locale)
    elif "equipment package is not allowed by the class" in low:
        field, msg = "equipment_package_ref", _text("draft_error.equipment_package_not_allowed", locale)
    elif "equipment package is not allowed by the background" in low:
        field, msg = "background_equipment_package_ref", _text("draft_error.background_equipment_not_allowed", locale)
    elif low.startswith("species_size"):
        field, msg = "species_size", _text("draft_error.species_size_required", locale)
    elif low.startswith("species choice") or low.startswith("species_choice_answers"):
        field, msg = "species_choice_answers", _text("draft_error.species_choice_required", locale)
    elif (m := _LABEL_COUNT_RE.match(low)):
        kind_label, count = m.group(1), int(m.group(2))
        if kind_label == "species skill":
            field, msg = "species_skill_refs", _text("draft_error.species_skill_count", locale, count=count)
        elif kind_label == "species feat":
            field, msg = "species_feat_refs", _text("draft_error.species_feat_count", locale, count=count)
        else:
            field, msg = "class_tool_refs", _text("draft_error.class_tool_count", locale, count=count)
    elif "species skill choices must not duplicate" in low:
        field, msg = "species_skill_refs", _text("draft_error.species_skill_overlap", locale)
    elif low.startswith("species skill"):
        field, msg = "species_skill_refs", text
    elif low.startswith("species feat"):
        field, msg = "species_feat_refs", text
    elif low.startswith("class tool"):
        field, msg = "class_tool_refs", text
    elif low.startswith("feat_choice_answers") or (low.startswith("feat ") and "choice" in low):
        field, msg = "feat_choice_answers", _text("draft_error.feat_choice_required", locale)
    elif low.startswith("class_feature_feat_choices is not available"):
        field, msg = "class_feature_feat_choices", _text("draft_error.fighting_style_class_unavailable", locale)
    elif "fighting style" in low or low.startswith("class_feature_feat_choices"):
        field, msg = "class_feature_feat_choices", _text("draft_error.fighting_style_invalid", locale)
    elif "choose exactly three different languages" in low or low.startswith("language_refs"):
        field, msg = "language_refs", _text("draft_error.languages_count", locale)
    elif "all characters must know common" in low:
        field, msg = "language_refs", _text("draft_error.languages_require_common", locale)
    elif "language choice is not" in low or low.startswith("language_ref") or low.startswith("unknown language"):
        field, msg = "language_refs", _text("draft_error.languages_standard_only", locale)
    elif any(tok in low for tok in ("cantrip", "spellbook", "prepared spell", "spell choice", "class_spell")):
        field, msg = "class_spell_choices", _text("draft_error.spells_incomplete", locale)
    elif "wild shape" in low or "known_form" in low or "beast form" in low:
        field, msg = "known_form_refs", _text("draft_error.wild_shape_incomplete", locale)
    elif "feature choice" in low:
        field = "feature_choice_answers"
    elif "skill" in low:
        field = "class_skill_refs"
    elif "feat" in low:
        field = "feat_choice_answers"
    elif "equipment" in low or "item" in low:
        field = "equipment_package_ref"

    return Issue(
        code="draft_invalid",
        severity=IssueSeverity.ERROR,
        field=field,
        message=msg,
    )


def validation_error_text(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return str(exc)
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc") or ())
    message = str(first.get("msg") or "")
    return f"{location}: {message}" if location else message


def _base_abilities_map(raw: Any) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    values: dict[str, int] = {}
    for key in ("str", "dex", "con", "int", "wis", "cha"):
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        values[key] = value
    return values


def validate_ability_roll(
    draft: dict[str, Any], locale: str,
) -> tuple[list[Issue], str]:
    """Validate the creation draft's ability roll record and history."""

    if draft.get("ability_method") != "rolled":
        return [], "not_applicable"
    issues: list[Issue] = []
    status = "unverified"
    raw = draft.get("ability_roll")
    if raw is None:
        issues.append(Issue(
            code="ability_roll_required",
            severity=IssueSeverity.ERROR,
            field="ability_roll",
            message=_text("issue.ability_roll_required", locale),
        ))
    elif isinstance(raw, dict) and raw.get("mode") == "unverified":
        try:
            LegacyAbilityRoll.model_validate(raw)
        except ValidationError as exc:
            issues.append(Issue(
                code="ability_roll_invalid",
                severity=IssueSeverity.ERROR,
                field="ability_roll",
                message=validation_error_text(exc),
            ))
    else:
        try:
            roll = AbilityRoll.model_validate(raw)
        except ValidationError as exc:
            issues.append(Issue(
                code="ability_roll_invalid",
                severity=IssueSeverity.ERROR,
                field="ability_roll",
                message=validation_error_text(exc),
            ))
        else:
            if roll.mode == "manual":
                status = "manual"
            else:
                base = _base_abilities_map(draft.get("base_abilities"))
                if base is not None and sorted(roll.values) != sorted(base.values()):
                    issues.append(Issue(
                        code="ability_roll_mismatch",
                        severity=IssueSeverity.ERROR,
                        field="base_abilities",
                        message=_text("issue.ability_roll_mismatch", locale),
                    ))
                else:
                    status = "verified"

    history = draft.get("ability_roll_history")
    if history is not None:
        if not isinstance(history, list):
            issues.append(Issue(
                code="draft_invalid",
                severity=IssueSeverity.ERROR,
                field="ability_roll_history",
                message=_text("issue.ability_roll_history_invalid", locale),
            ))
        else:
            if len(history) > MAX_ABILITY_ROLL_HISTORY:
                issues.append(Issue(
                    code="draft_limit_exceeded",
                    severity=IssueSeverity.ERROR,
                    field="ability_roll_history",
                    params={
                        "limit": MAX_ABILITY_ROLL_HISTORY,
                        "actual": len(history),
                    },
                    message=_text(
                        "issue.draft_limit_exceeded",
                        locale,
                        limit=MAX_ABILITY_ROLL_HISTORY,
                        actual=len(history),
                    ),
                ))
            for index, entry in enumerate(history):
                if not isinstance(entry, dict):
                    issues.append(Issue(
                        code="ability_roll_invalid",
                        severity=IssueSeverity.ERROR,
                        field=f"ability_roll_history[{index}]",
                        message=_text("issue.history_entry_not_object", locale),
                    ))
                    continue
                try:
                    AbilityRoll.model_validate(entry)
                except ValidationError as exc:
                    issues.append(Issue(
                        code="ability_roll_invalid",
                        severity=IssueSeverity.ERROR,
                        field=f"ability_roll_history[{index}]",
                        message=validation_error_text(exc),
                    ))
    return issues, status


def validate_persona(draft: dict[str, Any], locale: str) -> list[Issue]:
    """Persona warnings only: never an error issue, never gates readiness."""

    raw = draft.get("persona")
    if raw is None:
        return []
    if not isinstance(raw, dict):
        return [Issue(
            code="persona_invalid",
            severity=IssueSeverity.WARNING,
            field="persona",
            message=_text("issue.persona_invalid", locale, field="persona"),
        )]
    issues: list[Issue] = []
    for key, limit in FIELD_LIMITS:
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            issues.append(Issue(
                code="persona_invalid",
                severity=IssueSeverity.WARNING,
                field=f"persona.{key}",
                message=_text("issue.persona_invalid", locale, field=key),
            ))
            continue
        if len(value) > limit:
            issues.append(Issue(
                code="persona_over_limit",
                severity=IssueSeverity.WARNING,
                field=f"persona.{key}",
                params={"limit": limit, "actual": len(value)},
                message=_text(
                    "issue.persona_over_limit",
                    locale,
                    field=key,
                    limit=limit,
                    actual=len(value),
                ),
            ))
    return issues


def persona_profile(raw: Any) -> dict[str, str]:
    """Valid, in-budget, non-empty persona fields to persist as ``profile``."""

    if not isinstance(raw, dict):
        return {}
    profile: dict[str, str] = {}
    for key, limit in FIELD_LIMITS:
        value = raw.get(key)
        if not isinstance(value, str):
            continue
        if not value.strip() or len(value) > limit:
            continue
        profile[key] = value
    return profile


def commit_creation_canonical(
    runtime: Any, bundle: Any, draft: dict[str, Any],
) -> dict[str, Any]:
    """Derive a creation canonical and persist the roll and valid persona."""

    canonical = runtime._builder(draft).derive(draft, validate=False)
    canonical = runtime._configure_class_spells(
        bundle, canonical, draft.get("class_spell_choices"),
    )
    canonical = runtime._sync_class_resources(bundle, canonical)
    raw_roll = draft.get("ability_roll")
    if isinstance(raw_roll, dict):
        try:
            roll = AbilityRoll.model_validate(raw_roll)
        except ValidationError:
            roll = None
        if roll is not None and roll.mode in ("rolled", "manual"):
            canonical["ability_roll"] = deepcopy(raw_roll)
    profile = persona_profile(draft.get("persona"))
    if profile:
        existing = canonical.get("profile")
        merged = deepcopy(existing) if isinstance(existing, dict) else {}
        merged.update(profile)
        canonical["profile"] = merged
    return canonical


def commit_creation_character(
    runtime: Any, draft: dict[str, Any], canonical: dict[str, Any],
) -> dict[str, Any]:
    """The creation commit character envelope, shaped like finalize."""

    return {
        **runtime._builder(draft).project_legacy(canonical),
        "rule_binding": deepcopy(canonical["rule_binding"]),
        "ruleset_character": canonical,
    }


def extract_advancement_choices(draft: dict[str, Any]) -> dict[str, Any]:
    """The advancement choice payload; a features subclass fills the gap."""

    raw = draft.get("choices")
    if raw is None:
        choices: dict[str, Any] = {}
    elif isinstance(raw, dict):
        choices = deepcopy(raw)
    else:
        raise WorkbenchRequestError("advancement draft choices must be an object")
    features = draft.get("features")
    if isinstance(features, dict):
        subclass_ref = features.get("subclass_ref")
        if (
            isinstance(subclass_ref, str)
            and subclass_ref.strip()
            and "subclass_ref" not in choices
        ):
            choices["subclass_ref"] = subclass_ref
    return choices


def canonical_ability_status(canonical: dict[str, Any]) -> str:
    """Read-side ability status from an authoritative canonical character."""

    build = canonical.get("build")
    build = build if isinstance(build, dict) else {}
    if str(build.get("ability_method") or "") != "rolled":
        return "not_applicable"
    raw = canonical.get("ability_roll")
    if not isinstance(raw, dict) or raw.get("mode") == "unverified":
        return "unverified"
    try:
        roll = AbilityRoll.model_validate(raw)
    except ValidationError:
        return "unverified"
    if roll.mode == "manual":
        return "manual"
    base = _base_abilities_map(build.get("base_abilities"))
    if base is not None and sorted(roll.values) == sorted(base.values()):
        return "verified"
    return "unverified"


def _sheet_entries(
    sheet: CharacterSheetProjection,
) -> tuple[dict[tuple[str, str], SheetEntry], list[tuple[str, str]]]:
    entries: dict[tuple[str, str], SheetEntry] = {}
    order: list[tuple[str, str]] = []
    for section in sheet.sections:
        for entry in section.entries:
            key = (section.id, entry.id)
            if key in entries:
                continue
            entries[key] = entry
            order.append(key)
    return entries, order


def sheet_diff(
    old: CharacterSheetProjection, new: CharacterSheetProjection,
) -> SheetDiff:
    """Entry-level diff in new-sheet order (then removed in old order)."""

    old_entries, old_order = _sheet_entries(old)
    new_entries, new_order = _sheet_entries(new)
    entries: list[SheetDiffEntry] = []
    for section_id, entry_id in new_order:
        current = new_entries[(section_id, entry_id)]
        previous = old_entries.get((section_id, entry_id))
        if previous is None:
            if current.value:
                entries.append(SheetDiffEntry(
                    change=SheetDiffChange.ADDED,
                    section_id=section_id,
                    entry_id=entry_id,
                    label=current.label,
                    after=current.value,
                ))
        elif previous.value != current.value and previous.value and current.value:
            entries.append(SheetDiffEntry(
                change=SheetDiffChange.CHANGED,
                section_id=section_id,
                entry_id=entry_id,
                label=current.label,
                before=previous.value,
                after=current.value,
            ))
    for section_id, entry_id in old_order:
        if (section_id, entry_id) in new_entries:
            continue
        previous = old_entries[(section_id, entry_id)]
        if previous.value:
            entries.append(SheetDiffEntry(
                change=SheetDiffChange.REMOVED,
                section_id=section_id,
                entry_id=entry_id,
                label=previous.label,
                before=previous.value,
            ))
    return SheetDiff(entries=entries)
