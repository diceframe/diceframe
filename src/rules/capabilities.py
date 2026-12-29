"""规则能力清单、草稿强校验与确定性结构 Diff。

作为自定义规则与 AI 多轮规则共创的单一真值来源：
- 统一导出引擎当前真实支持的骰制与字段能力（消除前后端能力漂移）；
- 在内存态完成与落盘一致的强校验（fail closed，不写磁盘）；
- 计算两版规则草稿之间的确定性变更摘要，不依赖模型自述。
"""

from __future__ import annotations

import copy
import re
from typing import Any

from src.engine.combat_config import combat_extension_from_template
from src.engine.currency import (
    CurrencySystemError,
    validate_declared_currency_system,
)
from src.rules.adventure_progression_config import parse_adventure_progression_config
from src.rules.affection_config import parse_affection_config
from src.rules.definition_validation import validate_special_stats
from src.rules.rule_system import SUPPORTED_DICE_SYSTEMS, RuleSystem

MAX_CHECK_DC_MIN = 1
MAX_CHECK_DC_MAX = 40
RULE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def is_valid_rule_id(rule_id: str) -> bool:
    return bool(RULE_ID_RE.fullmatch((rule_id or "").strip()))

_DICE_SYSTEM_DESCRIPTORS: dict[str, dict[str, Any]] = {
    "d20": {
        "id": "d20",
        "supports_max_check_dc": True,
        "default_check_mechanic": {
            "dice": "d20",
            "comparison": "roll_plus_modifier_gte_target",
            "critical": {"success": 20, "failure": 1},
        },
    },
    "d100": {
        "id": "d100",
        "supports_max_check_dc": False,
        "default_check_mechanic": {
            "dice": "d100",
            "comparison": "roll_lte_target",
            "difficulty_levels": True,
            "critical": {"success": 1, "failure": 100},
        },
    },
    "none": {
        "id": "none",
        "supports_max_check_dc": False,
        "default_check_mechanic": {
            "dice": "none",
            "comparison": "narrative_only",
        },
    },
}

EDITABLE_CUSTOM_RULE_FIELDS: tuple[str, ...] = (
    "rule_name",
    "description",
    "gm_title",
    "dice_system",
    "check_mechanic",
    "max_check_dc",
    "combat_model",
    "hp_formula",
    "attribute_points",
    "attributes",
    "special_stats",
    "resource_schema",
    "identity_schema",
    "skills",
    "skill_pools",
    "skill_base_values",
    "skill_mode",
    "max_skills",
    "skill_point_total",
    "max_skill_value",
    "classes",
    "item_categories",
    "currency",
    "currency_system",
    "attr_hint",
    "skill_hint",
    "difficulty_instructions",
    "gm_prompt_appendix",
)


_ALLOWED_COMPARISONS_BY_DICE: dict[str, frozenset[str]] = {
    "d20": frozenset({"roll_plus_modifier_gte_target"}),
    "d100": frozenset({"roll_lte_target"}),
    "none": frozenset({"narrative_only", "none"}),
}


def default_check_mechanic_for(dice_system: str) -> dict[str, Any]:
    """Return a fresh default check_mechanic dict for a supported dice system."""
    normalized = str(dice_system or "d20").strip().lower()
    descriptor = _DICE_SYSTEM_DESCRIPTORS.get(normalized)
    if descriptor is not None:
        return copy.deepcopy(descriptor["default_check_mechanic"])
    return {"dice": normalized}


def rule_capabilities_payload() -> dict[str, Any]:
    """Return engine-authoritative rule capabilities for frontend & AI drafter."""
    ordered = [
        _DICE_SYSTEM_DESCRIPTORS[ds]
        for ds in ("d20", "d100", "none")
        if ds in SUPPORTED_DICE_SYSTEMS
    ]
    for ds in sorted(SUPPORTED_DICE_SYSTEMS):
        if ds not in {"d20", "d100", "none"}:
            ordered.append({
                "id": ds,
                "supports_max_check_dc": False,
                "default_check_mechanic": {"dice": ds},
            })
    return {
        "ok": True,
        "dice_systems": ordered,
        "supported_dice_system_ids": [item["id"] for item in ordered],
        "max_check_dc_range": [MAX_CHECK_DC_MIN, MAX_CHECK_DC_MAX],
        "safe_hp_formula_functions": ["max", "min", "abs", "int"],
        "editable_fields": list(EDITABLE_CUSTOM_RULE_FIELDS),
    }


def _sample_attributes_for_hp(template: dict[str, Any]) -> dict[str, int]:
    """Build deterministic midpoint attribute values to dry-run hp_formula."""
    values: dict[str, int] = {"con": 10, "CON": 10, "siz": 50, "SIZ": 50}
    raw_attrs = template.get("attributes")
    if isinstance(raw_attrs, list):
        for item in raw_attrs:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()
            if not key:
                continue
            low = item.get("min", 1)
            high = item.get("max", 20)
            try:
                mid = max(1, (int(low) + int(high)) // 2)
            except (TypeError, ValueError):
                mid = 10
            values[key] = mid
            values[key.lower()] = mid
            values[key.upper()] = mid
    return values


def validate_rule_draft(template: dict[str, Any]) -> tuple[bool, list[str], list[str]]:
    """Validate a candidate rule template in memory without touching disk.

    Returns ``(ok, errors, warnings)``.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(template, dict):
        return False, ["rule template must be a JSON object"], []

    rule_name = str(template.get("rule_name") or "").strip()
    if not rule_name:
        errors.append("rule_name must be a non-empty string")

    raw_dice = str(template.get("dice_system") or "d20").strip().lower()
    if raw_dice not in SUPPORTED_DICE_SYSTEMS:
        supported = ", ".join(sorted(SUPPORTED_DICE_SYSTEMS))
        errors.append(f"unsupported dice_system '{raw_dice}' (supported: {supported})")

    check = template.get("check_mechanic")
    if check is not None:
        if not isinstance(check, dict):
            errors.append("check_mechanic must be an object")
        else:
            if "dice" in check:
                check_dice = str(check.get("dice") or "").strip().lower()
                if check_dice != raw_dice:
                    errors.append("check_mechanic.dice must match dice_system")
            if "comparison" in check and check.get("comparison") is not None:
                comparison = str(check.get("comparison") or "").strip().lower()
                allowed_comparisons = _ALLOWED_COMPARISONS_BY_DICE.get(raw_dice)
                if allowed_comparisons is not None and comparison and comparison not in allowed_comparisons:
                    errors.append(
                        f"check_mechanic.comparison '{comparison}' is incompatible with dice_system '{raw_dice}'"
                    )

    if raw_dice == "d20" and "max_check_dc" in template:
        raw_dc = template["max_check_dc"]
        if isinstance(raw_dc, bool):
            errors.append("max_check_dc must be an integer between 1 and 40")
        else:
            try:
                dc = int(raw_dc)
            except (TypeError, ValueError):
                errors.append("max_check_dc must be an integer between 1 and 40")
            else:
                if not MAX_CHECK_DC_MIN <= dc <= MAX_CHECK_DC_MAX:
                    errors.append("max_check_dc must be between 1 and 40")

    if "hp_formula" in template and template["hp_formula"] is not None:
        if not isinstance(template["hp_formula"], str) or not template["hp_formula"].strip():
            errors.append("hp_formula must be a non-empty expression string")

    raw_attrs = template.get("attributes")
    if raw_attrs is not None and not isinstance(raw_attrs, list):
        errors.append("attributes must be a list")
    elif isinstance(raw_attrs, list):
        seen_attr_keys: set[str] = set()
        for idx, attr in enumerate(raw_attrs):
            if not isinstance(attr, dict):
                errors.append(f"attributes[{idx}] must be an object")
                continue
            key = str(attr.get("key") or "").strip()
            if not key:
                errors.append(f"attributes[{idx}].key must be non-empty")
                continue
            lowered = key.casefold()
            if lowered in seen_attr_keys:
                errors.append(f"duplicate attribute key '{key}'")
            seen_attr_keys.add(lowered)
            raw_min = attr.get("min")
            raw_max = attr.get("max")
            parsed_min: int | None = None
            parsed_max: int | None = None
            if raw_min is not None:
                if isinstance(raw_min, bool):
                    errors.append(f"attributes[{idx}].min must be an integer")
                else:
                    try:
                        parsed_min = int(raw_min)
                    except (TypeError, ValueError):
                        errors.append(f"attributes[{idx}].min must be an integer")
            if raw_max is not None:
                if isinstance(raw_max, bool):
                    errors.append(f"attributes[{idx}].max must be an integer")
                else:
                    try:
                        parsed_max = int(raw_max)
                    except (TypeError, ValueError):
                        errors.append(f"attributes[{idx}].max must be an integer")
            if parsed_min is not None and parsed_max is not None and parsed_min > parsed_max:
                errors.append(f"attributes[{idx}].min ({parsed_min}) cannot exceed max ({parsed_max})")

    special_diags = validate_special_stats(template)
    for diag in special_diags:
        errors.append(f"{diag.get('path', 'special_stats')}: {diag.get('message', 'invalid')}")

    if "currency_system" in template and template["currency_system"] is not None:
        if not isinstance(template["currency_system"], dict):
            errors.append("currency_system must be an object")
        else:
            try:
                validate_declared_currency_system(template["currency_system"])
            except CurrencySystemError as exc:
                errors.append(f"currency_system invalid: {exc}")

    if "combat" in template:
        try:
            combat_extension_from_template(template)
        except ValueError as exc:
            errors.append(f"combat block invalid: {exc}")

    for block, parser in (
        ("affection", parse_affection_config),
        ("adventure_progression", parse_adventure_progression_config),
    ):
        if block in template:
            try:
                parser(template[block])
            except ValueError as exc:
                errors.append(f"{block} block invalid: {exc}")

    if errors:
        return False, errors, warnings

    probe = copy.deepcopy(template)
    probe.setdefault("rule_id", "_draft_preview")
    try:
        rule = RuleSystem(probe)
    except Exception as exc:
        return False, [f"RuleSystem load failed: {exc}"], warnings

    try:
        rule.calculate_hp(_sample_attributes_for_hp(probe))
    except Exception as exc:
        errors.append(f"hp_formula invalid: {exc}")

    if not probe.get("attributes") and raw_dice != "none":
        warnings.append("empty_attributes")
    if not str(probe.get("gm_prompt_appendix") or "").strip():
        warnings.append("empty_gm_prompt_appendix")

    return len(errors) == 0, errors, warnings


def _index_named_items(items: Any) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(items, list):
        return result
    for entry in items:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or entry.get("id") or entry.get("name") or "").strip()
        if key:
            result[key] = entry
    return result


def _extract_skill_names(template: dict[str, Any]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    raw_skills = template.get("skills")
    if isinstance(raw_skills, list):
        for item in raw_skills:
            label = str(item.get("name") or item.get("key") or "") if isinstance(item, dict) else str(item or "")
            label = label.strip()
            if label and label not in seen:
                seen.add(label)
                names.append(label)
    elif isinstance(raw_skills, dict):
        for k, v in raw_skills.items():
            label = str(v.get("name") or k) if isinstance(v, dict) else str(k)
            label = label.strip()
            if label and label not in seen:
                seen.add(label)
                names.append(label)
    pools = template.get("skill_pools")
    if isinstance(pools, dict):
        for pool in pools.values():
            if not isinstance(pool, list):
                continue
            for item in pool:
                label = str(item or "").strip()
                if label and label not in seen:
                    seen.add(label)
                    names.append(label)
    return names


def diff_rule_drafts(
    prev: dict[str, Any] | None,
    curr: dict[str, Any],
) -> list[dict[str, Any]]:
    """Compute a deterministic structured diff between two rule templates."""
    prev_map = prev if isinstance(prev, dict) else {}
    changes: list[dict[str, Any]] = []

    scalar_fields = (
        "rule_name",
        "gm_title",
        "dice_system",
        "hp_formula",
        "attribute_points",
        "max_check_dc",
        "combat_model",
        "currency",
        "skill_mode",
        "description",
        "gm_prompt_appendix",
    )
    for field in scalar_fields:
        before = prev_map.get(field)
        after = curr.get(field)
        if before == after:
            continue
        if before in (None, "") and after not in (None, ""):
            op = "added"
        elif after in (None, "") and before not in (None, ""):
            op = "removed"
        else:
            op = "changed"
        changes.append({
            "kind": "field",
            "op": op,
            "key": field,
            "label": field,
            "before": before,
            "after": after,
        })

    if prev_map.get("currency_system") != curr.get("currency_system"):
        changes.append({
            "kind": "field",
            "op": "changed" if prev_map.get("currency_system") else "added",
            "key": "currency_system",
            "label": "currency_system",
            "before": prev_map.get("currency_system"),
            "after": curr.get("currency_system"),
        })

    for kind, field_name in (("attribute", "attributes"), ("special_stat", "special_stats")):
        old_items = _index_named_items(prev_map.get(field_name))
        new_items = _index_named_items(curr.get(field_name))
        for key, item in new_items.items():
            label = str(item.get("name") or key)
            if key not in old_items:
                changes.append({"kind": kind, "op": "added", "key": key, "label": label, "before": None, "after": item})
            elif old_items[key] != item:
                changes.append({"kind": kind, "op": "changed", "key": key, "label": label, "before": old_items[key], "after": item})
        for key, item in old_items.items():
            if key not in new_items:
                label = str(item.get("name") or key)
                changes.append({"kind": kind, "op": "removed", "key": key, "label": label, "before": item, "after": None})

    old_skills = set(_extract_skill_names(prev_map))
    new_skills = _extract_skill_names(curr)
    new_skill_set = set(new_skills)
    for name in new_skills:
        if name not in old_skills:
            changes.append({"kind": "skill", "op": "added", "key": name, "label": name, "before": None, "after": name})
    for name in sorted(old_skills - new_skill_set):
        changes.append({"kind": "skill", "op": "removed", "key": name, "label": name, "before": name, "after": None})

    return changes
