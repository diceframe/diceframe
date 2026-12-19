"""Evaluation helpers: ability rolls, persona, diffs and issue mapping."""

from __future__ import annotations

from copy import deepcopy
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
