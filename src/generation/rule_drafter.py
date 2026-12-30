"""多轮对话式 AI 规则共创引擎（无磁盘副作用）。

支持：
1. 首轮基于母版规则与自然语言描述（或长段设定文本）起草规则 JSON；
2. 二轮 / 三轮 / N 轮基于当前最新草稿（含用户手动修改）与对话历史增量精修；
3. 服务端强校验（RuleSystem 内存试加载 + hp_formula 试算 + 货币/特殊资源校验），
   首次不合法自动触发 1 次带精准诊断的修复调用，仍不合法则 fail closed；
4. 确定性结构 Diff，准确呈现本轮每一项增删改。
"""

from __future__ import annotations

import copy
import json
import logging
import re
import time
from typing import Any

from src.engine.language import DEFAULT_LANGUAGE, language_name, normalize_language
from src.generation.creator import (
    _call_json_with_repair,
    _master_template_for_prompt,
    _materialize_generated_fields,
)
from src.rules.capabilities import (
    default_check_mechanic_for,
    diff_rule_drafts,
    rule_capabilities_payload,
    validate_rule_draft,
)

logger = logging.getLogger("trpg")

_MAX_HISTORY_TURNS = 8
_MAX_TURN_CHARS = 1200


def _sanitize_history(history: Any) -> list[dict[str, str]]:
    if not isinstance(history, list):
        return []
    cleaned: list[dict[str, str]] = []
    for item in history[-_MAX_HISTORY_TURNS:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        if role not in {"user", "assistant"}:
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        cleaned.append({"role": role, "content": content[:_MAX_TURN_CHARS]})
    return cleaned


def _build_draft_system_prompt(language: str, mode: str) -> str:
    caps = rule_capabilities_payload()
    dice_list = ", ".join(caps["supported_dice_system_ids"])
    dc_min, dc_max = caps["max_check_dc_range"]
    target_lang = language_name(normalize_language(language))
    mode_hint = (
        "You are iteratively refining a custom tabletop RPG rule draft across multiple turns. "
        "Start from the provided CURRENT RULE DRAFT JSON, apply the user's latest modification request accurately, "
        "and strictly preserve all untouched attributes, special_stats, skills, formulas, and manual edits."
        if mode == "refine"
        else "You are drafting a complete playable custom tabletop RPG rule template from scratch. "
        "Use the provided MASTER RULE JSON as structural reference and adapt it to the user's genre, mechanics, or pasted setting text."
    )
    return (
        f"{mode_hint}\n\n"
        f"Output language requirement: write `reply` and all user-facing display names, descriptions, and `gm_prompt_appendix` in {target_lang}.\n\n"
        "Strict engine contract:\n"
        f"1. dice_system MUST be one of: {dice_list}.\n"
        f"2. When dice_system is 'd20', max_check_dc MUST be an integer in {dc_min}..{dc_max}.\n"
        "3. hp_formula MUST be a valid arithmetic expression using attribute keys, integers, +, -, *, /, //, max, min, abs, int.\n"
        "4. Each item in attributes MUST have unique non-empty key, name, min, max.\n"
        "5. Custom trackable meters (mana, sanity, humanity, stress, etc.) go in special_stats (items with key, name, max, optional min/initial/description).\n"
        "6. GM tone and house-rule guidance go in gm_prompt_appendix.\n"
        "7. Respond ONLY with a valid JSON object matching:\n"
        '{"reply": "Concise 2-4 sentence summary of this turn\'s changes in the requested language", "rule": { ...full rule JSON... }}\n'
    )


def _rule_slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")[:24]
    return slug or "custom"


def _normalize_candidate_rule(
    candidate: dict[str, Any],
    *,
    base_rule: dict[str, Any],
    source_rule_id: str,
    language: str,
    preserve_rule_id: str = "",
) -> dict[str, Any]:
    data = copy.deepcopy(candidate)
    # In multi-turn drafting, the turn's base fields are the authoritative text
    # for the active target language; overwrite stale *_<locale> shadow copies
    # inherited from the previous turn so localized_field reads the latest edit.
    _materialize_generated_fields(data, language, overwrite=True)

    # Align legacy system_prompt -> gm_prompt_appendix without dropping content.
    sys_prompt = str(data.pop("system_prompt", "") or "").strip()
    if sys_prompt and not str(data.get("gm_prompt_appendix") or "").strip():
        data["gm_prompt_appendix"] = sys_prompt

    # Preserve rule_id on refine (only if safe charset); on create ALWAYS mint a fresh custom id so an LLM
    # echoing the master template's rule_id can never collide on save.
    if preserve_rule_id and re.fullmatch(r"[A-Za-z0-9_-]+", preserve_rule_id):
        target_id = preserve_rule_id
    else:
        raw_id = re.sub(r"[^A-Za-z0-9_-]+", "_", str(data.get("rule_id") or "").strip()).strip("_")
        if not raw_id or raw_id == source_rule_id or raw_id == str(base_rule.get("rule_id") or "").strip():
            target_id = f"ai_rule_{_rule_slug(str(data.get('rule_name') or ''))}_{int(time.time())}"
        else:
            target_id = raw_id
    data["rule_id"] = target_id
    data["custom"] = True
    data["default_locale"] = language
    data["source_rule_id"] = source_rule_id or str(base_rule.get("source_rule_id") or base_rule.get("rule_id") or "")
    data.setdefault("rule_version", str(base_rule.get("rule_version") or "1.0-ai"))
    data.setdefault("ruleset_level", "assisted")

    raw_dice = str(data.get("dice_system") or base_rule.get("dice_system") or "d20").strip().lower()
    data["dice_system"] = raw_dice
    base_dice = str(base_rule.get("dice_system") or "d20").strip().lower()
    inherited_check = base_rule.get("check_mechanic") if raw_dice == base_dice else None
    if raw_dice == "d20":
        if data.get("max_check_dc") is None:
            data["max_check_dc"] = base_rule.get("max_check_dc", 20) or 20
        if data.get("check_mechanic") is None:
            data["check_mechanic"] = copy.deepcopy(inherited_check or default_check_mechanic_for("d20"))
    elif raw_dice == "d100":
        if data.get("check_mechanic") is None:
            data["check_mechanic"] = copy.deepcopy(inherited_check or default_check_mechanic_for("d100"))
    elif raw_dice == "none":
        if data.get("check_mechanic") is None:
            data["check_mechanic"] = default_check_mechanic_for("none")

    data.setdefault("combat_model", base_rule.get("combat_model", "hp_based"))
    data.setdefault("mechanics", base_rule.get("mechanics", "ai_custom_lite"))
    data.setdefault("attributes", copy.deepcopy(base_rule.get("attributes", [])))
    data.setdefault("attribute_points", base_rule.get("attribute_points", 60))
    data.setdefault("hp_formula", base_rule.get("hp_formula", "10 + con * 2"))
    data.setdefault("max_skills", base_rule.get("max_skills", 4))
    data.setdefault("skill_point_total", base_rule.get("skill_point_total", 200))
    data.setdefault("max_skill_value", base_rule.get("max_skill_value", 80))
    data.setdefault("skill_mode", base_rule.get("skill_mode", "narrative"))
    data.setdefault("gm_prompt_appendix", str(base_rule.get("gm_prompt_appendix") or ""))

    if "currency_system" not in data and isinstance(base_rule.get("currency_system"), dict):
        data["currency_system"] = copy.deepcopy(base_rule["currency_system"])

    if not str(data.get("currency") or "").strip():
        data["currency"] = str(base_rule.get("currency") or "Gold")

    return data


def _extract_envelope(raw: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str]:
    if not isinstance(raw, dict):
        return None, ""
    if isinstance(raw.get("rule"), dict):
        return raw["rule"], str(raw.get("reply") or "").strip()
    if "rule_name" in raw or "attributes" in raw or "dice_system" in raw:
        copied = dict(raw)
        reply = str(copied.pop("reply", "") or "").strip()
        return copied, reply
    return None, ""


async def iterate_rule_draft(
    llm_client: Any,
    *,
    prompt: str,
    source_rule: dict[str, Any],
    source_rule_id: str,
    current_draft: dict[str, Any] | None = None,
    history: list[dict[str, Any]] | None = None,
    max_tokens: int = 4096,
    language: str = DEFAULT_LANGUAGE,
) -> dict[str, Any]:
    """Create or iteratively refine a rule draft in memory with fail-closed validation."""
    lang = normalize_language(language)
    is_refine = isinstance(current_draft, dict) and bool(current_draft)
    mode = "refine" if is_refine else "create"
    clean_history = _sanitize_history(history)

    if isinstance(current_draft, dict) and current_draft:
        base_rule: dict[str, Any] = copy.deepcopy(current_draft)
        preserve_rule_id = str(current_draft.get("rule_id") or "").strip()
    else:
        base_rule = _master_template_for_prompt(source_rule, lang)
        preserve_rule_id = ""

    system_prompt = _build_draft_system_prompt(lang, mode)
    sections: list[str] = []
    if clean_history:
        transcript = "\n".join(f"[{turn['role']}] {turn['content']}" for turn in clean_history)
        sections.append(f"Conversation history:\n{transcript}")
    sections.append(
        ("Current rule draft JSON:\n" if is_refine else f"Master rule ({source_rule_id}) JSON:\n")
        + json.dumps(base_rule, ensure_ascii=False, indent=2)
    )
    sections.append(f"User instruction for this turn:\n{prompt.strip()}")
    user_message = "\n\n".join(sections)

    raw_response = await _call_json_with_repair(
        llm_client,
        system_prompt=system_prompt,
        user_message=user_message,
        temperature=0.45 if is_refine else 0.55,
        max_tokens=max_tokens,
        label="rule_ai_draft",
        language=lang,
    )
    candidate_raw, reply = _extract_envelope(raw_response)
    if candidate_raw is None:
        return {
            "ok": False,
            "error_code": "generation_rule_json_parse_failed",
            "error": "AI output could not be parsed into a rule draft JSON object",
        }

    candidate = _normalize_candidate_rule(
        candidate_raw,
        base_rule=base_rule,
        source_rule_id=source_rule_id,
        language=lang,
        preserve_rule_id=preserve_rule_id,
    )
    ok, errors, warnings = validate_rule_draft(candidate)

    if not ok:
        repair_prompt = (
            f"{user_message}\n\n"
            "Your previous rule JSON failed strict engine validation with these errors:\n"
            + "\n".join(f"- {err}" for err in errors)
            + "\nFix ONLY the invalid fields while keeping all intended design changes, and return the exact {\"reply\": ..., \"rule\": ...} JSON."
        )
        repaired_raw = await _call_json_with_repair(
            llm_client,
            system_prompt=system_prompt,
            user_message=repair_prompt,
            temperature=0.1,
            max_tokens=max_tokens,
            label="rule_ai_draft_repair",
            language=lang,
        )
        repaired_rule_raw, repaired_reply = _extract_envelope(repaired_raw)
        if repaired_rule_raw is not None:
            candidate = _normalize_candidate_rule(
                repaired_rule_raw,
                base_rule=base_rule,
                source_rule_id=source_rule_id,
                language=lang,
                preserve_rule_id=preserve_rule_id,
            )
            ok, errors, warnings = validate_rule_draft(candidate)
            if repaired_reply:
                reply = repaired_reply

    if not ok:
        return {
            "ok": False,
            "error_code": "rule_draft_validation_failed",
            "error": "; ".join(errors),
            "validation_errors": errors,
        }

    prev_for_diff = current_draft if is_refine else None
    changes = diff_rule_drafts(prev_for_diff, candidate)
    if not reply:
        reply = f"{candidate.get('rule_name', '')} (+{len(changes)})"

    return {
        "ok": True,
        "mode": mode,
        "draft_rule": candidate,
        "assistant_reply": reply,
        "changes": changes,
        "warnings": warnings,
    }
