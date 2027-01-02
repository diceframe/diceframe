"""Runtime mixin implementing character workbench and adjustment hooks."""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from pydantic import ValidationError

from src.engine.dice_rng import server_rng
from src.localization.messages import t

from ..item_condition import (
    clear_instance_broken,
    mark_instance_broken,
    sync_live_row_conditions,
)

_AUTHORING_NS = "rulesets.dnd2024.character.authoring"


def _bundle(runtime: Any, locale: str, instance: Any = None) -> Any:
    loader = getattr(runtime, "_content_bundle", None)
    if callable(loader):
        return loader(locale, instance)
    return runtime.load_bundle(locale)


def _call_with_instance(method: Any, *args: Any, instance: Any = None) -> Any:
    if instance is None:
        return method(*args)
    params = inspect.signature(method).parameters
    if "instance" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return method(*args, instance=instance)
    return method(*args)


def _text(key: str, locale: str, **params: Any) -> str:
    return t(f"{_AUTHORING_NS}.{key}", locale, **params)


def _error(
    code: str,
    locale: str,
    *,
    issues: list[Any] | None = None,
    message: str | None = None,
) -> dict[str, Any]:
    from .contracts import CONTRACT_VERSION, WorkbenchError

    if message is None or not message.strip():
        message = t(f"{_AUTHORING_NS}.error.{code}", locale)
    payload: dict[str, Any] = {
        "ok": False,
        "contract_version": CONTRACT_VERSION,
        "error_code": code,
        "error": message,
    }
    if issues:
        payload["issues"] = [issue.model_dump(mode="json") for issue in issues]
    return WorkbenchError.model_validate(payload).model_dump(mode="json")


def _invalid_request(
    exc: ValidationError, locale: str,
) -> dict[str, Any]:
    from .evaluate import validation_error_text

    detail = validation_error_text(exc)
    return _error(
        "invalid_request",
        locale,
        message=_text("invalid_request", locale, detail=detail),
    )


def _rule_id_of(rule: Any) -> str:
    if isinstance(rule, Mapping):
        value = rule.get("rule_id")
        if isinstance(value, str) and value.strip():
            return value
    return "dnd2024_srd"


def _locale_of_draft(draft: Any) -> str:
    if isinstance(draft, Mapping):
        value = draft.get("locale")
        if isinstance(value, str):
            return value
    return ""


def _int_or_zero(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _canonical_level(canonical: Mapping[str, Any]) -> int | None:
    build = canonical.get("build")
    if not isinstance(build, Mapping):
        return None
    raw = build.get("level")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        level = int(raw)
    except (TypeError, ValueError):
        return None
    if level < 1 or level > 20:
        return None
    return level


def _success_payload(
    response_model: Any, payload: dict[str, Any],
) -> dict[str, Any]:
    from .contracts import CONTRACT_VERSION

    return response_model.model_validate({
        "ok": True,
        "contract_version": CONTRACT_VERSION,
        "result": payload,
    }).model_dump(mode="json")


def _plan(
    runtime: Any,
    rule: Any,
    request: Any,
    target_character: dict[str, Any] | None,
    *,
    instance: Any = None,
) -> dict[str, Any]:
    from .contracts import (
        PlanRequest,
        PlanResponse,
        compute_plan_id,
        extract_plan_inputs,
    )
    from .evaluate import validation_error_text
    from .plan import advancement_requirements, creation_requirements
    from .sheet import projection_revision

    raw_locale = (
        _locale_of_draft(request.get("draft"))
        if isinstance(request, Mapping)
        else ""
    )
    try:
        parsed = PlanRequest.model_validate(request)
    except ValidationError as exc:
        return _invalid_request(exc, raw_locale)
    draft = parsed.draft
    locale = str(draft.get("locale") or "")
    rule_id = _rule_id_of(rule)

    if parsed.mode.value == "creation":
        bundle = _bundle(runtime, locale, instance)
        content_version = bundle.manifest.content_version
        projection = projection_revision(bundle)
        inputs = extract_plan_inputs(draft)
        plan_id = compute_plan_id(
            rule_id=rule_id,
            mode="creation",
            target=None,
            target_level=1,
            inputs=inputs,
            content_version=content_version,
            projection_revision=projection,
        )
        try:
            choices = runtime.builder_choices(rule, draft)
            requirements = creation_requirements(
                choices, bundle, background_ref=draft.get("background_ref"),
            )
        except Exception as exc:
            return _error(
                "ruleset_workbench_unavailable",
                locale,
                message=str(exc),
            )
        payload = {
            "plan_id": plan_id,
            "rule_id": rule_id,
            "mode": "creation",
            "target_level": 1,
            "current_level": None,
            "target": None,
            "content_version": content_version,
            "projection_revision": projection,
            "inputs": inputs,
            "requirements": [
                requirement.model_dump(mode="json")
                for requirement in requirements
            ],
        }
        try:
            return _success_payload(PlanResponse, payload)
        except ValidationError as exc:
            return _error(
                "ruleset_workbench_unavailable",
                locale,
                message=validation_error_text(exc),
            )

    if not isinstance(target_character, Mapping):
        return _error("target_not_found", locale)
    canonical = target_character.get("ruleset_character")
    if not isinstance(canonical, dict):
        return _error("ruleset_workbench_unavailable", locale)
    locale = str(canonical.get("locale") or target_character.get("language") or "")
    current_level = _canonical_level(canonical)
    if current_level is None:
        return _error("ruleset_workbench_unavailable", locale)
    if current_level >= 20 or parsed.target_level != current_level + 1:
        return _error(
            "invalid_request",
            locale,
            message=_text("advancement_target_level", locale),
        )
    bundle = _bundle(runtime, locale, instance)
    content_version = bundle.manifest.content_version
    projection = projection_revision(bundle)
    inputs = extract_plan_inputs(draft)
    try:
        preview = _call_with_instance(runtime.preview_advancement, rule, target_character, {}, instance=instance)
        requirements = advancement_requirements(
            preview.get("requirements") or [], bundle,
            class_ref=preview.get("class_ref"),
        )
    except Exception as exc:
        return _error(
            "ruleset_workbench_unavailable",
            locale,
            message=str(exc),
        )
    target_level = current_level + 1
    plan_id = compute_plan_id(
        rule_id=rule_id,
        mode="advancement",
        target=parsed.target,
        target_level=target_level,
        inputs=inputs,
        content_version=content_version,
        projection_revision=projection,
    )
    payload = {
        "plan_id": plan_id,
        "rule_id": rule_id,
        "mode": "advancement",
        "target_level": target_level,
        "current_level": current_level,
        "target": (
            parsed.target.model_dump(mode="json", exclude_none=True)
            if parsed.target is not None
            else None
        ),
        "content_version": content_version,
        "projection_revision": projection,
        "inputs": inputs,
        "requirements": [
            requirement.model_dump(mode="json")
            for requirement in requirements
        ],
    }
    try:
        return _success_payload(PlanResponse, payload)
    except ValidationError as exc:
        return _error(
            "ruleset_workbench_unavailable",
            locale,
            message=validation_error_text(exc),
        )


def _evaluate_creation(
    runtime: Any,
    rule: Any,
    rule_id: str,
    parsed: Any,
    *,
    instance: Any = None,
) -> dict[str, Any]:
    from .contracts import (
        EvaluateResponse,
        Issue,
        IssueSeverity,
        compute_plan_id,
        extract_plan_inputs,
    )
    from .evaluate import (
        issue_from_validation_error,
        validate_ability_roll,
        validate_persona,
        validation_error_text,
    )
    from .sheet import partial_sheet, project_sheet, projection_revision

    draft = parsed.draft
    locale = str(draft.get("locale") or "")
    bundle = _bundle(runtime, locale, instance)
    content_version = bundle.manifest.content_version
    projection = projection_revision(bundle)
    inputs = extract_plan_inputs(draft)
    recomputed = compute_plan_id(
        rule_id=rule_id,
        mode="creation",
        target=None,
        target_level=1,
        inputs=inputs,
        content_version=content_version,
        projection_revision=projection,
    )
    if recomputed != parsed.plan_id:
        return _error("plan_stale", locale)
    ability_issues, ability_status = validate_ability_roll(draft, locale)
    persona_issues = validate_persona(draft, locale)
    issues: list[Issue] = [*ability_issues, *persona_issues]
    try:
        raw_errors = runtime.validate_character(rule, draft)
    except Exception as exc:
        raw_errors = [str(exc)]
    seen_keys: set[tuple[str, str | None, str | None]] = {
        (iss.code, iss.field, iss.message) for iss in issues
    }
    for raw in raw_errors or []:
        mapped = issue_from_validation_error(str(raw), locale)
        dedupe_key = (mapped.code, mapped.field, mapped.message)
        if dedupe_key not in seen_keys:
            seen_keys.add(dedupe_key)
            issues.append(mapped)
    has_error = any(issue.severity == IssueSeverity.ERROR for issue in issues)
    canonical: dict[str, Any] | None = None
    if not has_error:
        try:
            canonical = runtime._builder(draft).derive(draft, validate=False)
            canonical = runtime._configure_class_spells(
                bundle, canonical, draft.get("class_spell_choices"),
            )
            canonical = runtime._sync_class_resources(bundle, canonical)
        except Exception as exc:
            issues.append(Issue(
                code="draft_invalid",
                severity=IssueSeverity.ERROR,
                message=str(exc),
            ))
            canonical = None
    has_error = any(issue.severity == IssueSeverity.ERROR for issue in issues)
    persona_source = draft.get("persona")
    if has_error or canonical is None:
        sheet = partial_sheet(draft, bundle, persona_source=persona_source)
    else:
        try:
            sheet = project_sheet(canonical, bundle, persona_source=persona_source)
        except Exception as exc:
            issues.append(Issue(
                code="draft_invalid",
                severity=IssueSeverity.ERROR,
                message=str(exc),
            ))
            sheet = partial_sheet(draft, bundle, persona_source=persona_source)
    has_error = any(issue.severity == IssueSeverity.ERROR for issue in issues)
    payload = {
        "rule_id": rule_id,
        "plan_id": parsed.plan_id,
        "draft_revision": parsed.draft_revision,
        "content_version": content_version,
        "projection_revision": projection,
        "expected_revision": None,
        "sheet": sheet.model_dump(mode="json"),
        "diff": None,
        "issues": [issue.model_dump(mode="json") for issue in issues],
        "readiness": "incomplete" if has_error else "ready",
        "ability_status": ability_status,
    }
    try:
        return _success_payload(EvaluateResponse, payload)
    except ValidationError as exc:
        return _error(
            "ruleset_workbench_unavailable",
            locale,
            message=validation_error_text(exc),
        )


def _evaluate_advancement(
    runtime: Any,
    rule: Any,
    rule_id: str,
    parsed: Any,
    target_character: dict[str, Any] | None,
    *,
    instance: Any = None,
) -> dict[str, Any]:
    from .contracts import (
        EvaluateResponse,
        Issue,
        IssueSeverity,
        SheetDiff,
        compute_plan_id,
        extract_plan_inputs,
    )
    from .evaluate import (
        WorkbenchRequestError,
        canonical_ability_status,
        extract_advancement_choices,
        sheet_diff,
        validation_error_text,
    )
    from .sheet import project_sheet, projection_revision

    draft = parsed.draft
    draft_locale = _locale_of_draft(draft)
    if not isinstance(target_character, Mapping):
        return _error("target_not_found", draft_locale)
    canonical = target_character.get("ruleset_character")
    if not isinstance(canonical, dict):
        return _error("ruleset_workbench_unavailable", draft_locale)
    locale = str(canonical.get("locale") or target_character.get("language") or "")
    bundle = _bundle(runtime, locale, instance)
    content_version = bundle.manifest.content_version
    projection = projection_revision(bundle)
    binding = canonical.get("rule_binding")
    binding = binding if isinstance(binding, dict) else {}
    if str(binding.get("content_version") or "") != content_version:
        return _error("content_version_mismatch", locale)
    current_level = _canonical_level(canonical)
    if current_level is None:
        return _error("ruleset_workbench_unavailable", locale)
    if current_level >= 20:
        return _error(
            "invalid_request",
            locale,
            message=_text("advancement_target_level", locale),
        )
    target_level = current_level + 1
    inputs = extract_plan_inputs(draft)
    recomputed = compute_plan_id(
        rule_id=rule_id,
        mode="advancement",
        target=parsed.target,
        target_level=target_level,
        inputs=inputs,
        content_version=content_version,
        projection_revision=projection,
    )
    if recomputed != parsed.plan_id:
        return _error("plan_stale", locale)
    try:
        choices = extract_advancement_choices(draft)
    except WorkbenchRequestError as exc:
        return _error("invalid_request", locale, message=str(exc))
    issues: list[Issue] = []
    try:
        preview = _call_with_instance(runtime.preview_advancement, rule, target_character, choices, instance=instance)
    except Exception as exc:
        issues.append(Issue(
            code="draft_invalid",
            severity=IssueSeverity.ERROR,
            message=str(exc),
        ))
        preview = None
    if isinstance(preview, Mapping):
        for raw in preview.get("errors") or []:
            issues.append(Issue(
                code="draft_invalid",
                severity=IssueSeverity.ERROR,
                message=str(raw),
            ))
    expected_revision = _int_or_zero(target_character.get("ruleset_revision", 0))
    has_error = any(issue.severity == IssueSeverity.ERROR for issue in issues)
    if has_error:
        sheet = project_sheet(
            canonical, bundle, persona_source=canonical.get("profile"),
        )
        diff = SheetDiff(entries=[])
    else:
        try:
            advanced = _call_with_instance(
                runtime.apply_advancement,
                rule, deepcopy(dict(target_character)), choices,
                instance=instance,
            )
            new_canonical = (
                advanced.get("ruleset_character")
                if isinstance(advanced, dict)
                else None
            )
            if not isinstance(new_canonical, dict):
                raise ValueError("advancement did not produce a canonical character")
            old_sheet = project_sheet(
                canonical, bundle, persona_source=canonical.get("profile"),
            )
            sheet = project_sheet(
                new_canonical, bundle,
                persona_source=new_canonical.get("profile"),
            )
            diff = sheet_diff(old_sheet, sheet)
        except Exception as exc:
            issues.append(Issue(
                code="draft_invalid",
                severity=IssueSeverity.ERROR,
                message=str(exc),
            ))
            sheet = project_sheet(
                canonical, bundle, persona_source=canonical.get("profile"),
            )
            diff = SheetDiff(entries=[])
    has_error = any(issue.severity == IssueSeverity.ERROR for issue in issues)
    payload = {
        "rule_id": rule_id,
        "plan_id": parsed.plan_id,
        "draft_revision": parsed.draft_revision,
        "content_version": content_version,
        "projection_revision": projection,
        "expected_revision": expected_revision,
        "sheet": sheet.model_dump(mode="json"),
        "diff": diff.model_dump(mode="json"),
        "issues": [issue.model_dump(mode="json") for issue in issues],
        "readiness": "incomplete" if has_error else "ready",
        "ability_status": canonical_ability_status(canonical),
    }
    try:
        return _success_payload(EvaluateResponse, payload)
    except ValidationError as exc:
        return _error(
            "ruleset_workbench_unavailable",
            locale,
            message=validation_error_text(exc),
        )


def _evaluate(
    runtime: Any,
    rule: Any,
    request: Any,
    target_character: dict[str, Any] | None,
    *,
    instance: Any = None,
) -> dict[str, Any]:
    from .contracts import EvaluateRequest

    raw_locale = (
        _locale_of_draft(request.get("draft"))
        if isinstance(request, Mapping)
        else ""
    )
    try:
        parsed = EvaluateRequest.model_validate(request)
    except ValidationError as exc:
        return _invalid_request(exc, raw_locale)
    rule_id = _rule_id_of(rule)
    if parsed.target is None:
        return _evaluate_creation(runtime, rule, rule_id, parsed, instance=instance)
    return _evaluate_advancement(
        runtime, rule, rule_id, parsed, target_character, instance=instance,
    )


def _sheet(runtime: Any, rule: Any, request: Any, *, instance: Any = None) -> dict[str, Any]:
    from .contracts import SheetRequest, SheetResponse
    from .evaluate import canonical_ability_status, validation_error_text
    from .sheet import project_sheet, projection_revision

    raw_locale = ""
    if isinstance(request, Mapping):
        raw_character = request.get("character")
        if isinstance(raw_character, Mapping):
            raw_canonical = raw_character.get("ruleset_character")
            if isinstance(raw_canonical, Mapping):
                raw_locale = str(
                    raw_canonical.get("locale")
                    or raw_character.get("language")
                    or ""
                )
    try:
        parsed = SheetRequest.model_validate(request)
    except ValidationError as exc:
        return _invalid_request(exc, raw_locale)
    character = parsed.character
    canonical = character.get("ruleset_character")
    locale = str(canonical.get("locale") or character.get("language") or "")
    bundle = _bundle(runtime, locale, instance)
    content_version = bundle.manifest.content_version
    projection = projection_revision(bundle)
    binding = canonical.get("rule_binding")
    binding = binding if isinstance(binding, dict) else {}
    if str(binding.get("content_version") or "") != content_version:
        return _error("content_version_mismatch", locale)
    try:
        sheet = project_sheet(
            canonical, bundle, persona_source=canonical.get("profile"),
        )
    except Exception as exc:
        return _error(
            "ruleset_workbench_unavailable",
            locale,
            message=str(exc),
        )
    payload = {
        "rule_id": _rule_id_of(rule),
        "content_version": content_version,
        "projection_revision": projection,
        "ability_status": canonical_ability_status(canonical),
        "sheet": sheet.model_dump(mode="json"),
    }
    try:
        return _success_payload(SheetResponse, payload)
    except ValidationError as exc:
        return _error(
            "ruleset_workbench_unavailable",
            locale,
            message=validation_error_text(exc),
        )


def _roll(runtime: Any, rule: Any, request: Any) -> dict[str, Any]:
    from .contracts import (
        CONTRACT_VERSION,
        AbilityRoll,
        WorkbenchSuccess,
    )
    from .roll import roll_ability_scores

    del runtime, rule, request
    try:
        roll = roll_ability_scores(server_rng())
        return WorkbenchSuccess[AbilityRoll].model_validate({
            "ok": True,
            "contract_version": CONTRACT_VERSION,
            "result": roll.model_dump(mode="json"),
        }).model_dump(mode="json")
    except Exception as exc:
        return _error(
            "ruleset_workbench_unavailable", "", message=str(exc),
        )


def _commit_creation(
    runtime: Any,
    rule: Any,
    rule_id: str,
    parsed: Any,
    *,
    instance: Any = None,
) -> dict[str, Any]:
    from .contracts import (
        CommitResponse,
        Issue,
        IssueSeverity,
        compute_plan_id,
        extract_plan_inputs,
    )
    from .evaluate import (
        commit_creation_canonical,
        commit_creation_character,
        issue_from_validation_error,
        validate_ability_roll,
        validate_persona,
    )
    from .sheet import project_sheet, projection_revision

    draft = parsed.draft
    locale = str(draft.get("locale") or "")
    if parsed.expected_revision is not None:
        return _error(
            "invalid_request",
            locale,
            message=_text(
                "invalid_request",
                locale,
                detail="expected_revision must be omitted for creation commits",
            ),
        )
    bundle = _bundle(runtime, locale, instance)
    content_version = bundle.manifest.content_version
    projection = projection_revision(bundle)
    inputs = extract_plan_inputs(draft)
    recomputed = compute_plan_id(
        rule_id=rule_id,
        mode="creation",
        target=None,
        target_level=1,
        inputs=inputs,
        content_version=content_version,
        projection_revision=projection,
    )
    if recomputed != parsed.plan_id:
        return _error("plan_stale", locale)
    ability_issues, _status = validate_ability_roll(draft, locale)
    persona_issues = validate_persona(draft, locale)
    issues: list[Issue] = [*ability_issues, *persona_issues]
    try:
        raw_errors = runtime.validate_character(rule, draft)
    except Exception as exc:
        raw_errors = [str(exc)]
    seen_keys: set[tuple[str, str | None, str | None]] = {
        (iss.code, iss.field, iss.message) for iss in issues
    }
    for raw in raw_errors or []:
        mapped = issue_from_validation_error(str(raw), locale)
        dedupe_key = (mapped.code, mapped.field, mapped.message)
        if dedupe_key not in seen_keys:
            seen_keys.add(dedupe_key)
            issues.append(mapped)
    canonical: dict[str, Any] | None = None
    if not any(issue.severity == IssueSeverity.ERROR for issue in issues):
        try:
            canonical = commit_creation_canonical(runtime, bundle, draft)
        except Exception as exc:
            issues.append(Issue(
                code="draft_invalid",
                severity=IssueSeverity.ERROR,
                message=str(exc),
            ))
    if canonical is None:
        return _error("draft_not_ready", locale, issues=issues)
    try:
        sheet = project_sheet(
            canonical, bundle, persona_source=draft.get("persona"),
        )
        payload = {
            "mode": "creation",
            "plan_id": parsed.plan_id,
            "operation_id": parsed.operation_id,
            "replayed": False,
            "content_version": content_version,
            "projection_revision": projection,
            "revision": None,
            "character": commit_creation_character(runtime, draft, canonical),
            "sheet": sheet.model_dump(mode="json"),
        }
        return _success_payload(CommitResponse, payload)
    except Exception as exc:
        issues.append(Issue(
            code="draft_invalid",
            severity=IssueSeverity.ERROR,
            message=str(exc),
        ))
        return _error("draft_not_ready", locale, issues=issues)


def _commit_advancement(
    runtime: Any,
    rule: Any,
    rule_id: str,
    parsed: Any,
    target_character: dict[str, Any] | None,
    *,
    instance: Any = None,
) -> dict[str, Any]:
    from .contracts import (
        CommitResponse,
        Issue,
        IssueSeverity,
        compute_plan_id,
        extract_plan_inputs,
    )
    from .evaluate import (
        WorkbenchRequestError,
        extract_advancement_choices,
    )
    from .sheet import project_sheet, projection_revision

    draft = parsed.draft
    draft_locale = _locale_of_draft(draft)
    if not isinstance(target_character, Mapping):
        return _error("target_not_found", draft_locale)
    canonical = target_character.get("ruleset_character")
    if not isinstance(canonical, Mapping):
        return _error("ruleset_workbench_unavailable", draft_locale)
    locale = str(canonical.get("locale") or target_character.get("language") or "")
    bundle = _bundle(runtime, locale, instance)
    content_version = bundle.manifest.content_version
    projection = projection_revision(bundle)
    binding = canonical.get("rule_binding")
    binding = binding if isinstance(binding, dict) else {}
    if str(binding.get("content_version") or "") != content_version:
        return _error("content_version_mismatch", locale)
    current_level = _canonical_level(canonical)
    if current_level is None:
        return _error("ruleset_workbench_unavailable", locale)
    if current_level >= 20:
        return _error(
            "invalid_request",
            locale,
            message=_text("advancement_target_level", locale),
        )
    target_level = current_level + 1
    inputs = extract_plan_inputs(draft)
    recomputed = compute_plan_id(
        rule_id=rule_id,
        mode="advancement",
        target=parsed.target,
        target_level=target_level,
        inputs=inputs,
        content_version=content_version,
        projection_revision=projection,
    )
    if recomputed != parsed.plan_id:
        return _error("plan_stale", locale)
    current_revision = _int_or_zero(target_character.get("ruleset_revision", 0))
    if parsed.expected_revision != current_revision:
        return _error("stale_revision", locale)
    try:
        choices = extract_advancement_choices(draft)
    except WorkbenchRequestError as exc:
        return _error("invalid_request", locale, message=str(exc))
    issues: list[Issue] = []
    try:
        preview = _call_with_instance(runtime.preview_advancement, rule, target_character, choices, instance=instance)
    except Exception as exc:
        issues.append(Issue(
            code="draft_invalid",
            severity=IssueSeverity.ERROR,
            message=str(exc),
        ))
        preview = None
    if isinstance(preview, Mapping):
        for raw in preview.get("errors") or []:
            issues.append(Issue(
                code="draft_invalid",
                severity=IssueSeverity.ERROR,
                message=str(raw),
            ))
    if issues:
        return _error("draft_not_ready", locale, issues=issues)
    try:
        advanced = _call_with_instance(
            runtime.apply_advancement, rule, deepcopy(dict(target_character)), choices, instance=instance,
        )
        new_canonical = (
            advanced.get("ruleset_character")
            if isinstance(advanced, dict)
            else None
        )
        if not isinstance(new_canonical, dict):
            raise ValueError("advancement did not produce a canonical character")
        sheet = project_sheet(
            new_canonical, bundle, persona_source=new_canonical.get("profile"),
        )
        payload = {
            "mode": "advancement",
            "plan_id": parsed.plan_id,
            "operation_id": parsed.operation_id,
            "replayed": False,
            "content_version": content_version,
            "projection_revision": projection,
            "revision": current_revision + 1,
            "character": advanced,
            "sheet": sheet.model_dump(mode="json"),
        }
        return _success_payload(CommitResponse, payload)
    except Exception as exc:
        issues.append(Issue(
            code="draft_invalid",
            severity=IssueSeverity.ERROR,
            message=str(exc),
        ))
        return _error("draft_not_ready", locale, issues=issues)


def _commit(
    runtime: Any,
    rule: Any,
    request: Any,
    target_character: dict[str, Any] | None,
    *,
    instance: Any = None,
) -> dict[str, Any]:
    from .contracts import CommitRequest

    raw_locale = (
        _locale_of_draft(request.get("draft"))
        if isinstance(request, Mapping)
        else ""
    )
    try:
        parsed = CommitRequest.model_validate(request)
    except ValidationError as exc:
        return _invalid_request(exc, raw_locale)
    rule_id = _rule_id_of(rule)
    if parsed.target is None:
        return _commit_creation(runtime, rule, rule_id, parsed, instance=instance)
    return _commit_advancement(
        runtime, rule, rule_id, parsed, target_character, instance=instance,
    )


def _refresh_adjusted_character(
    runtime: Any, canonical: dict[str, Any], sheet: dict[str, Any], *, instance: Any = None,
) -> None:
    """Recompute ``derived.carrying`` after a generic GM adjustment."""

    derived = canonical.get("derived")
    if not isinstance(derived, dict):
        return
    from ..carrying import carrying_state
    from ..item_targets import owned_item_instances
    from ..reconciliation import effective_ability_scores
    from ..species_rules import SpeciesTraitResolver
    from ...features.resources import effective_character_size

    bundle = _bundle(runtime, str(canonical.get("locale") or ""), instance)
    abilities = canonical.get("abilities")
    equipment = canonical.get("equipment")
    equipment_map = equipment if isinstance(equipment, Mapping) else {}
    item_refs = [
        str(ref) for ref in equipment_map.get("item_refs") or () if str(ref)
    ]
    if not item_refs:
        item_refs = [
            str(row.get("item_ref") or "")
            for row in equipment_map.get("items") or ()
            if isinstance(row, Mapping) and row.get("item_ref")
        ]
    if not item_refs:
        item_refs = [
            str(row.get("item_ref") or "")
            for row in (sheet.get("equipment") or ())
            if isinstance(row, Mapping) and row.get("item_ref")
        ]
    effective = effective_ability_scores(canonical, item_refs, bundle)
    strength = effective.get("str") if effective else (
        abilities.get("str") if isinstance(abilities, Mapping) else None
    )
    derived["carrying"] = carrying_state(
        bundle,
        strength=strength,
        size=effective_character_size(canonical),
        size_steps=SpeciesTraitResolver(bundle).carrying_capacity_size_steps(
            canonical,
        ),
        rows=owned_item_instances(sheet, canonical),
        coins_gp=equipment_map.get("coins_gp"),
    )


class CharacterRuntimeMixin:
    """Character workbench and adjustment hooks implemented by the runtime."""

    def refresh_adjusted_character(
        self, canonical: dict[str, Any], sheet: dict[str, Any], *,
        instance: Any = None,
    ) -> None:
        """Recompute ruleset-owned derived fields after a generic adjustment."""

        _refresh_adjusted_character(self, canonical, sheet, instance=instance)

    def workbench_plan(
        self, rule: Any, request: dict[str, Any], *,
        target_character: dict[str, Any] | None = None,
        instance: Any = None,
    ) -> dict[str, Any]:
        return _plan(self, rule, request, target_character, instance=instance)

    def workbench_evaluate(
        self, rule: Any, request: dict[str, Any], *,
        target_character: dict[str, Any] | None = None,
        instance: Any = None,
    ) -> dict[str, Any]:
        return _evaluate(self, rule, request, target_character, instance=instance)

    def workbench_sheet(
        self, rule: Any, request: dict[str, Any], *, instance: Any = None,
    ) -> dict[str, Any]:
        return _sheet(self, rule, request, instance=instance)

    def workbench_roll(self, rule: Any, request: dict[str, Any]) -> dict[str, Any]:
        return _roll(self, rule, request)

    def workbench_commit(
        self, rule: Any, request: dict[str, Any], *,
        target_character: dict[str, Any] | None = None,
        instance: Any = None,
    ) -> dict[str, Any]:
        return _commit(self, rule, request, target_character, instance=instance)

    def resolve_item_reference(self, item_ref: str, locale: str = "", *, instance: Any = None) -> str | None:
        """Return the catalog display name for a canonical ``item:<id>`` ref."""

        raw = str(item_ref or "").strip()
        if not raw.startswith("item:") or "@" in raw:
            return None
        item_id = raw[len("item:"):].strip()
        if not item_id or any(ch.isspace() for ch in item_id):
            return None
        bundle = _bundle(self, str(locale or ""), instance)
        item = bundle.get("item", item_id)
        if not isinstance(item, Mapping):
            return None
        return str(item.get("name") or item_id)

    def mark_item_broken(
        self, sheet: dict[str, Any], instance_id: str, reason: str = "",
    ) -> bool:
        """Mark a canonical item instance broken and mirror the live row flag."""

        canonical = sheet.get("ruleset_character") if isinstance(sheet, dict) else None
        if not isinstance(canonical, dict):
            return False
        changed = mark_instance_broken(
            canonical, str(instance_id or ""), str(reason or ""),
        )
        return sync_live_row_conditions(sheet) or changed

    def repair_item(self, sheet: dict[str, Any], instance_id: str) -> bool:
        """Clear a canonical broken mark and mirror the live row flag."""

        canonical = sheet.get("ruleset_character") if isinstance(sheet, dict) else None
        if not isinstance(canonical, dict):
            return False
        target_id = str(instance_id or "")
        changed = clear_instance_broken(canonical, target_id)
        return (
            sync_live_row_conditions(sheet, cleared_instance_ids=(target_id,))
            or changed
        )
