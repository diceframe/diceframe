"""统一检定请求：从玩家行动生成规则无关的 CheckRequest，并完成原始掷骰。"""

from __future__ import annotations

from src.engine.modules import game_config
from src.engine.modules import progression_state

import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any

from src.engine.character_utils import armor_ac_components, armor_value, get_resource
from src.engine.intent.lexicon import intent_matches, intent_trigger_regex
from src.engine.intent.locale_messages import locale_message
from src.engine import check_verdict
from src.engine.dice import (
    check_d100_bonus,
    coc_success_level,
    d20_critical_thresholds,
    d20_dc_cap,
    d20_verdict,
    roll,
)
from src.engine.dice_rules_coc import (
    apply_required_level,
    check_coc,
    normalize_difficulty,
    opposed_outcome,
    required_threshold,
)
from src.engine.game_instance import GameInstance
from src.engine.language import localized_text, normalize_language
from src.engine.modules import ruleset_runtime
from src.engine.modules.check_modes import apply_grant
from src.rules.rule_system import RuleSystem

from src.engine.dice_rules_rt import (
    rt_dos,
    rt_difficulty_modifier,
    rt_label,
    rt_opposed_outcome,
    rt_verdict_code,
)

logger = logging.getLogger("trpg")

# 战斗措辞全部是语言资源（locales/<lang>/intents.json）的稳定 ID：
# combat_word / negated_combat / combat_attack / attack_word。
# 这个模块不再持有任何一种语言的词表。

# 只有这些规划器 note 才意味着“数值或渠道真的被改过”，需要在给玩家的说明里
# 体现；``advantage_without_reason`` 仅是审计提示、不改写掷骰方式，因此不触发
# breakdown 说明行（其审计信息仍完整保留在 CheckResult.planner_notes 中）。
_MATERIAL_PLANNER_NOTES = frozenset({
    "same_fact_as_advantage",
    "same_fact_as_dc",
    "stacked_penalty",
    "stacked_bonus",
    "modifier_without_reason",
})


def is_non_combat_declaration(text: object, language: object = "") -> bool:
    """识别“声明不战斗”，但保留同句中转而发动的真实攻击。

    否定模式与战斗措辞都来自语言资源：先剥掉 ``negated_combat``，只在真的剥到
    东西之后才问“剩下的句子里还有没有实际战斗”。中文与拉丁文字的空白处理不同，
    因此同一份联合正则在原文与去空白文本上各跑一次。
    """

    original = str(text or "").casefold()
    compact = re.sub(r"\s+", "", original)
    negated = intent_trigger_regex(language, "negated_combat")
    if negated is None:
        return False
    stripped_compact, compact_hits = negated.subn("", compact)
    stripped_original, original_hits = negated.subn("", original)
    if not (compact_hits or original_hits):
        return False
    combat = intent_trigger_regex(language, "combat_word")
    if combat is None:
        # 没有任何战斗措辞可查时，宁可相信玩家的声明而是不替他把结果结算了。
        return True
    return not combat.search(stripped_compact) and not combat.search(stripped_original)


def is_explicit_attack_action(text: object, language: object = "") -> bool:
    """只识别会进入伤害结算的明确攻击，不把格挡/闪避当攻击。"""

    raw = str(text or "")
    if is_non_combat_declaration(raw, language):
        return False
    return intent_matches(language, "combat_attack", raw) or intent_matches(
        language, "attack_word", raw
    )


# ---- Safety Net：具体动作短语 -------------------------------------------------
# Planner 词表（rule.intent_aliases）是宽泛语义表：它包含单个动词
# （推、拉、举、撞、push、lift…）。这些词在普通叙述里极易作为构词成分或
# 比喻出现（推动提案 / 拉动经济 / 举例说明 / 撞上好运），词表命中本身只说明
# 「这句话和运动有点关系」，不足以证明玩家本轮正在做一个需要检定的身体动作。
# Deterministic safety net 因此只在命中「具体动作短语」时才把意图升格为强制
# 检定：同一个动作在短语里带上了结果（推开 / 撬开 / 搬起 / pry open /
# swim across）。判定不引入第二份词表——用的是同一份 rule vocabulary，只是
# 排除单个动词；模糊写法仍交给 LLM Planner。
_ACTION_PHRASE_MIN_TOKENS = 2


def is_concrete_action_phrase(alias: object, *, word_match: bool) -> bool:
    """别名是否是「具体动作短语」，而不是单个泛用动词。

    英文按整词边界匹配，单个 alias 本身就是完整动词/动词短语；中文/日文按
    子串匹配，单个汉字只是构词成分（「推」出现在「推动」里），因此要求复合
    形式（≥2 字符）。两种模式统一要求「≥2 个 token」。
    """
    text = str(alias or "").strip()
    if not text:
        return False
    if word_match:
        return len(text.split()) >= _ACTION_PHRASE_MIN_TOKENS
    return len(re.sub(r"\s+", "", text)) >= _ACTION_PHRASE_MIN_TOKENS


def matched_action_phrases(
    rule: RuleSystem | None,
    intent: str,
    text: object,
    language: str = "",
) -> tuple[str, ...]:
    """文本中命中的具体动作短语（与 ``RuleSystem.find_intent`` 同一匹配方式）。

    规则词表缺失时退回全局兜底词表，保证没有自带 intents 的规则行为一致。
    """
    if not intent:
        return ()
    source = str(text or "")
    if rule is not None:
        aliases = rule.intent_aliases(intent, language)
        word_match = rule.intent_match_mode(intent, language) == "word"
    else:
        aliases = next(
            (
                alias_list
                for name, alias_list, *_rest in _fallback_intent_specs(language)
                if name == intent
            ),
            (),
        )
        word_match = normalize_language(language) == "en"
    haystack = source if word_match else re.sub(r"\s+", "", source).lower()
    matched: list[str] = []
    for alias in aliases:
        if not is_concrete_action_phrase(alias, word_match=word_match):
            continue
        candidate = str(alias)
        if word_match:
            if re.search(rf"\b{re.escape(candidate)}\b", haystack):
                matched.append(candidate)
        elif candidate.lower() in haystack:
            matched.append(candidate)
    return tuple(matched)


def find_action_opponent(instance: GameInstance, actor_uid: str, text: object) -> str:
    """把行动中明确点名的目标转成稳定引用。

    玩家沿用 uid，NPC 使用 ``npc:<id>``。同名目标不猜；泛称“敌人”不会
    落到任何目标（退役的 ``enemy:<index>`` 不再产生）。
    """
    normalized = _normalized(text)
    matches: list[tuple[int, str]] = []

    def add(name: object, reference: str) -> None:
        candidate = _normalized(name)
        if candidate and candidate in normalized:
            matches.append((len(candidate), reference))

    for uid, player in instance.players.items():
        if uid != actor_uid:
            add(player.get("character_name"), uid)
    for npc_id, npc in instance.npcs.items():
        reference = f"npc:{npc_id}"
        add(npc_id, reference)
        add(npc.get("name"), reference)
        add(npc.get("character_name"), reference)

    if matches:
        longest = max(length for length, _ in matches)
        references = {reference for length, reference in matches if length == longest}
        return next(iter(references)) if len(references) == 1 else ""
    return ""


def _load_fallback_intents() -> dict:
    """加载全局兜底词表（数据驱动，支持多语言）。

    供没有自带 intents 词表的规则使用。放 templates/rules/fallback_intents.json：
    - intents: {intent_id: {aliases: {lang: [...]}, skill_candidates, default_attribute}}
    - generic_check_words: {lang: [...]} 通用检定词
    """
    path = Path(__file__).resolve().parents[2] / "templates" / "rules" / "fallback_intents.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("通用检定兜底词表加载失败: %s", exc)
        return {}


_FALLBACK_INTENTS: dict = _load_fallback_intents()


def _fallback_intent_specs(language: str) -> list[tuple[str, tuple[str, ...], tuple[str, ...], str]]:
    """兜底意图表（数据驱动），结构同旧 _INTENT_SPECS：[(intent, aliases, skills, attr)]。"""
    result: list[tuple[str, tuple[str, ...], tuple[str, ...], str]] = []
    intents = _FALLBACK_INTENTS.get("intents") or {}
    lang = localized_text(language, {"en": "en", "zh-CN": "zh-CN", "ja": "ja", "de": "de"})
    for intent, block in intents.items():
        aliases = block.get("aliases") or {}
        skills = block.get("skill_candidates") or {}
        alias_list = tuple(aliases.get(lang) or aliases.get("en") or aliases.get("zh-CN") or ())
        skill_list = tuple(skills.get(lang) or skills.get("en") or skills.get("zh-CN") or ())
        if not alias_list:
            continue
        result.append((intent, alias_list, skill_list, str(block.get("default_attribute") or "")))
    return result


def _fallback_generic_words(language: str) -> tuple[str, ...]:
    """兜底通用检定词（按语言取，回退英文再中文）。"""
    words = _FALLBACK_INTENTS.get("generic_check_words") or {}
    lang = localized_text(language, {"en": "en", "zh-CN": "zh-CN", "ja": "ja", "de": "de"})
    return tuple(words.get(lang) or words.get("en") or words.get("zh-CN") or ())


def _normalized(text: object) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def _skill_name(skill: object) -> str:
    if isinstance(skill, dict):
        return str(skill.get("name") or "").strip()
    return str(skill or "").strip()


def _find_skill(character_sheet: dict, text: str, candidates: tuple[str, ...]) -> str:
    skills = character_sheet.get("skills", [])
    names = [_skill_name(skill) for skill in skills]
    direct = [name for name in names if name and _normalized(name) in text]
    if direct:
        return max(direct, key=len)
    for candidate in candidates:
        for name in names:
            if name and (_normalized(candidate) in _normalized(name) or _normalized(name) in _normalized(candidate)):
                return name
    return ""


def _attribute_name(rule: RuleSystem | None, key: str) -> str:
    if rule:
        for attribute in rule.attributes:
            if attribute.get("key") == key:
                return str(attribute.get("name") or key)
    return key


def _advantage_note(language: object, key: str) -> str:
    """The single-line explanation a player reads next to the rolled check.

    Check labels are rendered at generation time in the game locale (ADR-0015
    §3 explicit exception), so this stays a rendered string rather than a code
    the client would have to know about. The wording is a locale resource
    (`intent/locales/<lang>/messages.json`) — never a literal in this module.
    """

    return locale_message(language, f"advantage_{key}")


def detect_advantage_mode(
    text: str, action: dict, rule: RuleSystem | None, language: object = ""
) -> tuple[str, str]:
    """只识别玩家明确声明的骰子模式（优势/劣势、奖励骰/惩罚骰）。

    情境性优劣势（高地、黑暗、偷袭等）由 LLM 检定规划器结合 scene /
    recent_narration 裁量，经 dice_checks.advantage 下发；这里不再凭单个
    情境词机械改判，避免“高地营地”“黑暗神殿”这类描写误触发。

    声明词本身是语言资源（advantage_declaration / disadvantage_declaration /
    bonus_die_declaration / penalty_die_declaration）。此前它们是写死的中文
    字面量，于是英文/日语/德语/俄语局即便玩家明确说 “advantage” 也不会被识别。
    ``action`` 里的 ``advantage_mode`` 仍是机器值（identity），不参与本地化。
    """
    if not rule:
        return "", ""
    capability = rule.advantage_mechanic
    kind = str(capability.get("type") or "")
    if not kind or not capability.get("allow_explicit"):
        return "", ""
    raw_mode = str(action.get("advantage_mode") or action.get("advantage") or "").strip().lower()
    if kind == "coc_bonus_penalty":
        has_bonus = raw_mode in {"advantage", "bonus"} or intent_matches(
            language, "bonus_die_declaration", text
        )
        has_penalty = raw_mode in {"disadvantage", "penalty"} or intent_matches(
            language, "penalty_die_declaration", text
        )
        if has_bonus and has_penalty:
            return "", _advantage_note(language, "coc_cancelled")
        if has_bonus:
            return "advantage", _advantage_note(language, "coc_bonus")
        if has_penalty:
            return "disadvantage", _advantage_note(language, "coc_penalty")
        return "", ""
    if kind != "d20_keep_high_low":
        return "", ""
    has_advantage = raw_mode in {"advantage", "bonus"} or intent_matches(
        language, "advantage_declaration", text
    )
    has_disadvantage = raw_mode in {"disadvantage", "penalty"} or intent_matches(
        language, "disadvantage_declaration", text
    )
    if has_advantage and has_disadvantage:
        return "", _advantage_note(language, "d20_cancelled")
    if has_advantage:
        return "advantage", _advantage_note(language, "d20_advantage")
    if has_disadvantage:
        return "disadvantage", _advantage_note(language, "d20_disadvantage")
    return "", ""


def build_check_request(
    instance: GameInstance,
    action: dict,
    rule: RuleSystem | None,
) -> dict[str, Any] | None:
    """为单个玩家行动生成结构化检定请求；不需要检定时返回 None。"""
    uid = str(action.get("user_id") or "")
    if uid not in instance.players:
        return None
    dice_system = str(rule.dice_system if rule else "d20").lower()
    if dice_system == "none":
        return None

    text = _normalized(action.get("text"))
    selected_skill = str(action.get("selected_skill") or "").strip()
    selected_attribute = str(action.get("selected_attribute") or "").strip()
    character_sheet = instance.get_character_sheet(uid)
    intent = ""
    candidates: tuple[str, ...] = ()
    attribute = selected_attribute

    # 意图识别：优先规则词表（数据驱动），规则未带词表时回退到全局兜底词表。
    intent = rule.find_intent(action.get("text"), instance.language, dice_system) if rule else ""
    if intent:
        candidates = rule.intent_skill_candidates(intent, instance.language) if rule else ()
        if not attribute:
            attribute = rule.intent_default_attribute(intent) if rule else ""
    else:
        for intent_name, aliases, skill_candidates, attr_key in _fallback_intent_specs(instance.language):
            if any(_normalized(alias) in text for alias in aliases):
                intent = intent_name
                candidates = skill_candidates
                if not attribute:
                    attribute = attr_key
                break

    direct_skill = _find_skill(character_sheet, text, ())
    skill = selected_skill or direct_skill
    if not skill and candidates:
        skill = _find_skill(character_sheet, text, candidates)

    explicit_check = bool(selected_skill or selected_attribute)
    # 通用检定词：优先用规则词表的 generic 意图（整词边界，避免 'roll' 命中
    # 'scroll'）；规则没词表时回退全局兜底词（按语言子串）。
    generic_check = False
    if not explicit_check:
        if rule and "generic" in rule.intents:
            generic_check = rule.find_intent(
                action.get("text"), instance.language, dice_system
            ) == "generic"
        else:
            generic_check = any(word in text for word in _fallback_generic_words(instance.language))
    if not (explicit_check or intent or direct_skill or generic_check):
        return None

    if attribute and rule and attribute not in rule.attribute_keys:
        attribute = "int" if "int" in rule.attribute_keys else (rule.attribute_keys[0] if rule.attribute_keys else "")
    if not attribute:
        attribute = "dex" if not rule or "dex" in rule.attribute_keys else (rule.attribute_keys[0] if rule.attribute_keys else "")

    kind = "attack" if intent == "combat" and is_explicit_attack_action(action.get("text"), instance.language) else "check"
    opponent = find_action_opponent(instance, uid, action.get("text")) if kind == "attack" else ""
    subject = skill or _attribute_name(rule, attribute)
    label = _localized_check_label(instance.language, subject)
    actor_name = str(instance.players.get(uid, {}).get("character_name") or uid)
    request = {
        "check_id": uuid.uuid4().hex,
        "required": True,
        "actor_uid": uid,
        # 确定性回退只针对行动玩家本人；companion 委派只来自 LLM planner。
        "actor_ref": f"player:{uid}",
        "actor_name": actor_name,
        "dice_system": "d100" if dice_system == "d100" else "d20",
        "label": label,
        "intent": intent or "generic",
        "skill": skill,
        "attribute": attribute,
        "advantage_mode": "",
        "advantage_note": None,
        "kind": kind,
        "opponent": opponent,
    }
    if rule and rule.advantage_mechanic.get("type") in {"coc_bonus_penalty", "d20_keep_high_low"}:
        apply_grant(instance, request, f"round:{progression_state.round_value(instance)}")
    return request


def _effective_advantage_mode(request: dict[str, Any], rule: RuleSystem | None) -> str:
    mode = str(request.get("advantage_mode") or "")
    if rule is not None and mode and not rule.supports_advantage_mode(mode):
        return ""
    return mode if mode in {"advantage", "disadvantage"} else ""


def _d20_thresholds_for_request(
    request: dict[str, Any],
    rule: RuleSystem | None,
) -> tuple[int | None, int | None]:
    """读取检定类型对应的 d20 大成功/大失败阈值。

    普通检定沿用规则的 ``critical``；攻击可以用
    ``attack_critical`` 单独声明，避免为了 D&D 攻击暴击而把普通
    属性检定也改成自然 20/1 自动成败。
    """
    critical_on, fumble_on = d20_critical_thresholds(rule)
    if str(request.get("kind") or "") != "attack" or rule is None:
        return critical_on, fumble_on
    attack_critical = rule.check_mechanic.get("attack_critical")
    if not isinstance(attack_critical, dict):
        return critical_on, fumble_on

    def threshold(key: str) -> int | None:
        value = attack_critical.get(key)
        if value is None:
            return None
        try:
            return max(1, min(20, int(value)))
        except (TypeError, ValueError):
            return None

    return threshold("success"), threshold("failure")


def _is_rt(rule: RuleSystem | None) -> bool:
    """RT vertical gate: the template declares mechanics 'rt_core' (margin DoS)."""
    return bool(rule) and str(getattr(rule, "mechanics", "") or "") == "rt_core"


#: Verdict codes that count as a pass (the flip warning checks against these).
_RT_PASS_CODES = frozenset({
    check_verdict.CRITICAL_SUCCESS, check_verdict.EXTREME_SUCCESS,
    check_verdict.HARD_SUCCESS, check_verdict.REGULAR_SUCCESS,
})


def _bounded_fate_int(value: object, cap: int) -> int:
    """Coerce a request fate field into [0, cap]; junk folds to 0."""
    try:
        n = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(cap, n))


def _spend_resource(sheet: dict[str, Any], key: str, amount: int) -> None:
    """Decrement a sheet resource (flat key or resources[key].current), floor 0."""
    resources = sheet.get("resources")
    if isinstance(resources, dict) and isinstance(resources.get(key), dict):
        row = resources[key]
        row["current"] = max(0, int(row.get("current", 0) or 0) - amount)
        return
    if key in sheet:
        sheet[key] = max(0, int(sheet.get(key, 0) or 0) - amount)


def roll_check_request(request: dict[str, Any], rule: RuleSystem | None = None) -> dict[str, Any]:
    """按 CheckRequest 只生成原始骰值；规则修正与成败由判定解析器计算。"""
    dice_system = str(request.get("dice_system") or "").lower()
    mode = _effective_advantage_mode(request, rule)
    if dice_system == "d100":
        if mode == "advantage":
            result, _ = check_d100_bonus(50, bonus_dice=1)
            rolls = list(result.rolls)
            value = result.natural
        elif mode == "disadvantage":
            result, _ = check_d100_bonus(50, penalty_dice=1)
            rolls = list(result.rolls)
            value = result.natural
        else:
            result = roll("d100")
            rolls = [result.natural]
            value = result.natural
    elif dice_system == "d20":
        if mode in {"advantage", "disadvantage"}:
            rolls = [roll("d20").natural, roll("d20").natural]
            value = max(rolls) if mode == "advantage" else min(rolls)
        else:
            result = roll("d20")
            rolls = [result.natural]
            value = result.natural
    else:
        raise ValueError(f"不支持的检定骰制: {dice_system}")
    if dice_system == "d20":
        crit_on, fumble_on = _d20_thresholds_for_request(request, rule)
        critical = crit_on is not None and crit_on <= value <= 20
        fumble = fumble_on is not None and 1 <= value <= fumble_on
    else:
        target = request.get("target")
        if target is None:
            critical = value == 1
            fumble = value == 100
        else:
            clamped_target = max(1, min(99, int(target)))
            verdict = (
                rt_verdict_code(value, clamped_target)
                if _is_rt(rule)
                else coc_success_level(value, clamped_target)
            )
            critical = check_verdict.is_critical(verdict)
            fumble = check_verdict.is_fumble(verdict)
    return {
        "ok": True,
        "check_id": str(request.get("check_id") or ""),
        "dice_system": dice_system,
        "value": value,
        "rolls": rolls,
        "critical": critical,
        "fumble": fumble,
    }


def _skill_row(skill: object) -> dict[str, Any] | None:
    if isinstance(skill, dict):
        name = str(skill.get("name") or "").strip()
        if name:
            return {"name": name, "value": int(skill.get("value", 20) or 20)}
    elif isinstance(skill, str) and skill.strip():
        return {"name": skill.strip(), "value": 20}
    return None


def _resolve_skill(character_sheet: dict, requested_name: str, text: str) -> dict[str, Any] | None:
    rows = [row for item in (character_sheet.get("skills") or []) if (row := _skill_row(item))]
    if requested_name:
        exact = next((row for row in rows if row["name"] == requested_name), None)
        if exact:
            return exact
    matches = [row for row in rows if row["name"] and row["name"] in text]
    return max(matches, key=lambda row: int(row["value"])) if matches else None


def _attribute_label(rule: RuleSystem | None, key: str) -> str:
    if rule:
        for attribute in rule.attributes:
            if attribute.get("key") == key:
                return str(attribute.get("name") or key)
    return key


def _localized_check_label(language: object, subject: str) -> str:
    """Check label suffix in the game language; never a Chinese-only literal."""

    return locale_message(language, "check_label", "{subject} Check", subject=subject)


def default_check_attribute(text: str, rule: RuleSystem | None) -> str:
    if rule:
        intent = rule.find_intent(text, "")
        if intent:
            candidate = rule.intent_default_attribute(intent)
            if candidate in rule.attribute_keys:
                return candidate
        if "dex" in rule.attribute_keys:
            return "dex"
        if rule.attribute_keys:
            return rule.attribute_keys[0]
    return "dex"


def _bounded_modifier(value: object) -> int:
    try:
        parsed = int(value or 0)
    except (TypeError, ValueError):
        parsed = 0
    return max(-20, min(20, parsed))


def _opponent_details(instance: GameInstance, opponent_ref: str) -> tuple[str, dict[str, Any]]:
    """解析目标引用，返回名称和可信状态；不执行任何掷骰。"""
    if not opponent_ref:
        return "", {}
    if opponent_ref.startswith("npc:"):
        npc_id = opponent_ref.split(":", 1)[1]
        npc = instance.npcs.get(npc_id, {})
        name = str(npc.get("name") or npc.get("character_name") or npc_id)
        return name, npc
    if opponent_ref in instance.players:
        name = str(instance.players[opponent_ref].get("character_name") or opponent_ref)
        sheet = instance.get_character_sheet(opponent_ref)
        return name, sheet
    return "", {}


def _stat_or_attribute_label(rule: RuleSystem | None, key: str) -> str:
    for stat in rule.percentile_stat_checks if rule else []:
        if stat["key"] == key:
            return stat["name"]
    return _attribute_label(rule, key)


def _declares_legacy_attribute_scale(state: dict[str, Any]) -> bool:
    """旧存档的 d20 属性（3–18）必须由数据显式声明，不能按数值大小猜。

    百分制规则下的合法属性也可以是 15 或 20；过去用 ``value > 20`` 判断旧卡，
    会把对手的 15 放大成 75、20 放大成 100（再 clamp 到 99），直接改变对抗结算。
    旧卡请在角色卡/NPC 状态里写 ``attribute_scale: "d20"``（或 ``legacy_attributes: true``）。
    """

    scale = str(state.get("attribute_scale") or "").strip().casefold()
    return scale in {"d20", "legacy"} or state.get("legacy_attributes") is True


def _percentile_value(state: dict[str, Any], key: str) -> int | None:
    """在对手角色卡/NPC 状态里找同名技能或属性的百分制数值；找不到返回 None。"""
    wanted = str(key or "").strip().casefold()
    if not wanted:
        return None
    for row in state.get("skills") or []:
        if isinstance(row, dict) and str(row.get("name") or "").strip().casefold() == wanted:
            try:
                return max(1, min(99, int(row.get("value") or 0)))
            except (TypeError, ValueError):
                return None
    attributes = state.get("attributes") if isinstance(state.get("attributes"), dict) else {}
    for attr_key, raw in attributes.items():
        if str(attr_key).strip().casefold() == wanted and isinstance(raw, (int, float)) and not isinstance(raw, bool):
            value = int(raw)
            # 只有显式标记为旧 d20 卡时才换算；否则按百分制原值使用。
            if _declares_legacy_attribute_scale(state):
                value *= 5
            return max(1, min(99, value))
    return None


def _percentile_opposed(
    request: dict[str, Any],
    rule: RuleSystem | None,
    opponent_state: dict[str, Any],
    actor_key: str,
    actor_threshold: int,
    actor_verdict: str,
    actor_roll: int = 0,
) -> dict[str, Any] | None:
    """CoC 7e 对抗检定：对手有可用数值时双方都掷骰，按成功等级比较。

    对手骰值缓存在 request 上，重试同一请求不会偷偷重掷。对手没有数值时
    返回 None，由调用方按普通检定（含 difficulty）结算。
    """
    if rule is None or not rule.percentile_opposed_rolls:
        return None
    opponent_key = str(request.get("opponent_skill") or "").strip()
    opponent_value = _percentile_value(opponent_state, opponent_key) if opponent_key else None
    if opponent_value is None:
        opponent_key = actor_key
        opponent_value = _percentile_value(opponent_state, actor_key)
    if opponent_value is None:
        return None
    cached_roll = request.get("opponent_roll")
    if isinstance(cached_roll, int) and 1 <= cached_roll <= 100:
        opponent_roll = cached_roll
    elif _is_rt(rule):
        opponent_roll = roll("d100").natural
        request["opponent_roll"] = opponent_roll
    else:
        opponent_roll = check_coc(opponent_value)[0].natural
        request["opponent_roll"] = opponent_roll
    if _is_rt(rule):
        # RT opposed: higher DoS wins — raw margins, not code ranks (DoS 5 and
        # DoS 3 share a rank). Equal DoS is a stalemate.
        opponent_verdict = rt_verdict_code(opponent_roll, opponent_value)
        if isinstance(actor_roll, int) and 1 <= actor_roll <= 100:
            outcome = rt_opposed_outcome(
                rt_dos(actor_roll, actor_threshold), rt_dos(opponent_roll, opponent_value),
            )
        else:
            outcome = (
                "win"
                if (check_verdict.rank(actor_verdict) or 0) >= (check_verdict.rank(opponent_verdict) or 0)
                else "loss"
            )
    else:
        opponent_verdict = coc_success_level(opponent_roll, opponent_value)
        outcome = opposed_outcome(actor_verdict, actor_threshold, opponent_verdict, opponent_value)
    return {
        "opponent_skill": opponent_key,
        "opponent_threshold": opponent_value,
        "opponent_roll": opponent_roll,
        "opponent_verdict": opponent_verdict,
        "outcome": outcome,
    }


def _attack_target_dc(rule: RuleSystem | None, target: dict[str, Any]) -> int | None:
    """Derive an attack target from server-owned state when the rule declares it."""
    if rule is None:
        return None
    target_rule = rule.check_mechanic.get("attack_target")
    if not isinstance(target_rule, dict) or target_rule.get("type") != "armor_class":
        return None
    attributes = target.get("attributes") if isinstance(target.get("attributes"), dict) else {}
    attribute = str(target_rule.get("attribute") or "dex")
    attribute_value = int(attributes.get(attribute, 10) or 10)
    dex_mod = rule.attribute_modifier(attribute_value)
    if rule.armor_model == "category_lite" and target_rule.get("include_armor", True):
        # D&D 式 Lite：无甲 10+完整 DEX；轻甲基础+DEX；中甲 DEX 封顶；重甲不吃 DEX；盾另加。
        components = armor_ac_components(target)
        if components["base"]:
            armor_base = int(components["base"])
            cap = components["dex_cap"]
            # ``dex_cap=0`` denotes heavy armor, whose DEX contribution is
            # exactly zero rather than a cap that still permits penalties.
            dex_part = 0 if components.get("category") == "heavy" else (
                dex_mod if cap is None else min(dex_mod, int(cap))
            )
            total = armor_base + dex_part + int(components["shield"])
        else:
            # 无已知类别护甲（NPC/敌人直接暴露 armor 数值等可信状态）：回退旧版累加。
            total = int(target_rule.get("base", 10) or 10) + dex_mod + int(components["shield"]) + armor_value(target)
    else:
        base = int(target_rule.get("base", 10) or 10)
        total = base + dex_mod
        if target_rule.get("include_armor", True):
            total += armor_value(target)
    minimum = int(target_rule.get("min", 1) or 1)
    maximum = int(target_rule.get("max", 40) or 40)
    return max(minimum, min(maximum, total))


def _duplicate_channel_note(language: object) -> str:
    """规划器的情境修正被折叠时，给玩家的单行解释（跟随界面语言）。

    覆盖两类"计入项被忽略"：同一事实重复进入多条渠道，以及没有依据、无法审计
    的修正被按 0 处理。仅审计提示（如 ``advantage_without_reason``）不触发本行。
    """
    return locale_message(language, "duplicate_channel_note")


def resolve_check_request(
    instance: GameInstance,
    action: dict[str, Any],
    rule: RuleSystem | None,
) -> dict[str, Any] | None:
    """结算一个已经掷骰的请求，返回唯一的结构化判定结果。

    本函数是 d20 总值/DC 与 CoC 成功等级的权威入口；命令层只负责记录结果
    和生成给 GM 的说明文本，不再自行重复规则数学。
    """
    request = action.get("check_request") if isinstance(action.get("check_request"), dict) else {}
    uid = str(action.get("user_id") or request.get("actor_uid") or "")
    if uid not in instance.players:
        return None
    try:
        roll_value = int(action.get("dice_value") or 0)
    except (TypeError, ValueError):
        return None
    if roll_value <= 0:
        return None

    dice_system = str(request.get("dice_system") or (rule.dice_system if rule else "d20")).lower()
    maximum = 100 if dice_system == "d100" else 20
    if dice_system not in {"d20", "d100"} or not 1 <= roll_value <= maximum:
        raise ValueError(f"非法的 {dice_system} 检定值: {roll_value}")
    raw_rolls = action.get("dice_rolls")
    rolls = [int(value) for value in raw_rolls] if isinstance(raw_rolls, list) and raw_rolls else [roll_value]
    if any(value < 1 or value > maximum for value in rolls):
        raise ValueError(f"非法的 {dice_system} 候选骰值: {rolls}")
    advantage_mode = _effective_advantage_mode(request, rule)
    if advantage_mode:
        if len(rolls) < 2:
            raise ValueError(f"{advantage_mode} 检定缺少候选骰值")
        if dice_system == "d100":
            expected = min(rolls) if advantage_mode == "advantage" else max(rolls)
        else:
            expected = max(rolls) if advantage_mode == "advantage" else min(rolls)
        if roll_value != expected:
            raise ValueError(f"{advantage_mode} 检定取值错误: {roll_value} != {expected}")
    elif roll_value not in rolls:
        raise ValueError(f"检定值 {roll_value} 不在候选骰值 {rolls} 中")

    text = str(action.get("text") or "")
    # 检定主体：actor_ref=companion:<id> 时属性/技能取 AI 队友的 canonical
    # 角色卡（#companion 委派检定）；骰子仍由行动玩家掷。
    actor_ref = str(request.get("actor_ref") or "")
    actor_is_companion = actor_ref.startswith("companion:")
    if actor_is_companion:
        companions = (ruleset_runtime.read_state(instance).get("party", {}) or {}).get("companions", {})
        companion = companions.get(actor_ref.removeprefix("companion:")) or {}
        character_sheet = (
            companion.get("ruleset_character")
            if isinstance(companion.get("ruleset_character"), dict) else {}
        )
        if character_sheet:
            merged = dict(character_sheet)
            if not merged.get("attributes"):
                merged["attributes"] = dict(character_sheet.get("abilities") or {})
            if not merged.get("skills"):
                skill_values = character_sheet.get("proficiencies", {}).get("skill_values") or {}
                merged["skills"] = [
                    {"name": name, "value": value}
                    for name, value in sorted(skill_values.items())
                ]
            character_sheet = merged
        actor_name = str(companion.get("name") or actor_ref)
    else:
        character_sheet = instance.get_character_sheet(uid)
        actor_name = str(instance.players.get(uid, {}).get("character_name") or uid)
    attributes = character_sheet.get("attributes") if isinstance(character_sheet.get("attributes"), dict) else {}
    requested_skill = str(request.get("skill") or action.get("selected_skill") or "")
    untrained_value = request.get("untrained_skill_value")
    has_requested_row = any(
        (row := _skill_row(item)) and row["name"] == requested_skill
        for item in (character_sheet.get("skills") or [])
    )
    if type(untrained_value) is int and requested_skill and not has_requested_row:
        # 规划器按规则基础值提出的「没学过的技能」检定（数值来自服务端规则，不是模型）。
        matched_skill: dict[str, Any] | None = {"name": requested_skill, "value": max(1, min(99, untrained_value))}
    else:
        matched_skill = _resolve_skill(character_sheet, requested_skill, text)
    skill_name = str(matched_skill.get("name") or "") if matched_skill else ""
    opponent_ref = str(request.get("opponent") or "")
    opponent_name, opponent_state = _opponent_details(instance, opponent_ref)
    opponent_attributes = (
        opponent_state.get("attributes")
        if isinstance(opponent_state.get("attributes"), dict)
        else {}
    )
    common = {
        "check_id": str(request.get("check_id") or ""),
        "label": str(request.get("label") or ""),
        "actor_uid": uid,
        "actor_ref": actor_ref or None,
        "actor_name": actor_name,
        "dice": dice_system,
        "skill": skill_name,
        "roll": roll_value,
        "rolls": rolls,
        "advantage_mode": advantage_mode,
        "advantage_note": str(request.get("advantage_note") or "") or None,
        "kind": str(request.get("kind") or "check"),
        "opponent": opponent_ref,
        "opponent_name": opponent_name,
        "assist": list(request.get("assist") or []),
        "planner_source": str(request.get("planner_source") or "legacy"),
        # 规划器最终采用的渠道理由与折叠审计（旧请求缺省为空，不改变数值）。
        "dc_reason": str(request.get("dc_reason") or "") or None,
        "advantage_reason": str(request.get("advantage_reason") or "") or None,
        "modifier_reason": str(request.get("modifier_reason") or "") or None,
        "planner_notes": list(request.get("planner_notes") or []),
    }

    if dice_system == "d100":
        if rule and rule.advantage_mechanic.get("type") == "coc_bonus_penalty":
            from src.engine.dice_rules_coc import project_percentile_dice

            common["dice_mechanic"] = "coc_bonus_penalty"
            common["percentile_dice"] = project_percentile_dice(rolls, roll_value, advantage_mode)
        stat_keys = {stat["key"] for stat in rule.percentile_stat_checks} if rule else set()
        stat_check = False
        if matched_skill:
            threshold = int(matched_skill.get("value", 20) or 20)
            attribute_key = ""
        else:
            attribute_key = str(request.get("attribute") or action.get("selected_attribute") or "int")
            if attribute_key in stat_keys:
                # 规则声明可直接检定的资源（CoC 幸运检定）：阈值是角色卡上的当前值。
                stat_check = True
                resource = get_resource(character_sheet, attribute_key) or {}
                threshold = int(character_sheet.get(attribute_key, resource.get("current", 0)) or 0)
            else:
                raw_value = int(attributes.get(attribute_key, 10) or 10)
                # CoC 新卡属性本身是百分制；兼容旧卡 3-18 属性并自动换算为百分制。
                threshold = raw_value if raw_value > 20 else raw_value * 5
        threshold = max(1, min(99, threshold + _bounded_modifier(request.get("circumstance_modifier"))))
        if _is_rt(rule):
            # RT: difficulty rungs fold into the target via the template ladder;
            # margin bands produce the verdict. CoC's required-level/luck machinery
            # stays CoC-only. Fate + assistance follow the ffg_d100 golden semantics
            # (contract ledger, second implementation):
            #   target += assistants×10 (max 2 assistants) + fate_bonus (10 per Fate point)
            #   DoS    += fate_dos + assistants on a made roll (margin >= 0)
            threshold = max(1, min(99, threshold + rt_difficulty_modifier(rule, request.get("difficulty"))))
            assist_count = min(len(common["assist"]), 2)
            # fate_bonus is target units (10 per Fate point); snap to whole points
            # so spend and fold never disagree (S3 review: fate_bonus=15 would
            # grant +15 target for a 1-point spend).
            fate_bonus = (_bounded_fate_int(request.get("fate_bonus"), 100) // 10) * 10
            fate_dos = _bounded_fate_int(request.get("fate_dos"), 10)
            fate_res = get_resource(character_sheet, "fate")
            fate_available = int((fate_res or {}).get("current", character_sheet.get("fate", 0)) or 0)
            rt_warnings: list[str] = []
            if fate_bonus // 10 + fate_dos > fate_available:
                keep_before = min(fate_bonus // 10, fate_available)
                keep_after = min(fate_dos, fate_available - keep_before)
                fate_bonus, fate_dos = keep_before * 10, keep_after
                rt_warnings.append(f"fate spend clamped to {fate_available} available point(s)")
            assist_bonus = assist_count * 10
            threshold = max(1, min(99, threshold + assist_bonus + fate_bonus))
            margin = threshold - roll_value
            extra_dos = fate_dos + (assist_count if margin >= 0 else 0)
            achieved = rt_verdict_code(roll_value, threshold, extra_dos)
            if margin < 0 and achieved in _RT_PASS_CODES and fate_dos > 0:
                rt_warnings.append(
                    f"fate_dos (+{fate_dos}) converted a missed roll into {rt_label(achieved)}"
                )
            common["assist_bonus"] = assist_bonus
            common["fate_bonus"] = fate_bonus
            common["fate_dos"] = fate_dos
            common["fate_spend"] = fate_bonus // 10 + fate_dos
            common["fate_available_before"] = fate_available
            if rt_warnings:
                common["check_warnings"] = rt_warnings
            # Callers resolve each request once (dice_resolver skips settled
            # checks, opposed checks don't re-resolve); a hypothetical
            # re-resolution would double-spend — the record's fate_spend makes
            # that visible if it ever happens.
            if common["fate_spend"]:
                if actor_is_companion and isinstance(companion.get("ruleset_character"), dict):
                    _spend_resource(companion["ruleset_character"], "fate", common["fate_spend"])
                else:
                    _spend_resource(character_sheet, "fate", common["fate_spend"])
        else:
            achieved = coc_success_level(roll_value, threshold)
        verdict = achieved
        needed = threshold
        opposed = (
            _percentile_opposed(request, rule, opponent_state, skill_name or attribute_key, threshold, achieved, roll_value)
            if opponent_name and common["kind"] != "attack" else None
        )
        difficulty = (
            "" if _is_rt(rule)
            else (normalize_difficulty(request.get("difficulty")) if request.get("difficulty") else "")
        )
        if opposed is not None:
            # 对抗检定双方都按常规难度掷骰，比较成功等级；difficulty 不再叠加。
            difficulty = ""
            if opposed["outcome"] != "win" and not check_verdict.is_fumble(achieved):
                verdict = check_verdict.FAILURE
        elif difficulty:
            verdict = apply_required_level(achieved, difficulty)
            needed = max(1, required_threshold(threshold, difficulty))
        luck = int(character_sheet.get("luck", 0) or 0)
        # 幸运只能把差一点的失败补到所需档位；对抗检定不开放花幸运。
        # 幸运检定本身不能再花幸运（7e）。大失败不能靠幸运救回。
        luck_cost = roll_value - needed if verdict == check_verdict.FAILURE and opposed is None and not stat_check else 0
        if difficulty:
            common["difficulty"] = difficulty
            common["required_threshold"] = needed
            if verdict != achieved:
                common["achieved_verdict"] = achieved
        if opposed is not None:
            common["opposed"] = opposed
            if verdict != achieved:
                common["achieved_verdict"] = achieved
        common.update({
            "label": common["label"] or _localized_check_label(
                instance.language, skill_name or _stat_or_attribute_label(rule, attribute_key),
            ),
            "attribute": _attribute_label(rule, attribute_key) if attribute_key else None,
            "attribute_key": attribute_key,
            "threshold": threshold,
            "hard_threshold": threshold // 2,
            "extreme_threshold": threshold // 5,
            "verdict": rt_label(verdict) if _is_rt(rule) else check_verdict.render(verdict, instance.language),
            "verdict_code": verdict,
            "luck_spend_available": 0 < luck_cost <= luck,
            "luck_cost": luck_cost if 0 < luck_cost <= luck else None,
            "is_critical": check_verdict.is_critical(verdict),
            "is_fumble": check_verdict.is_fumble(verdict),
        })
        return common

    attribute_key = str(request.get("attribute") or action.get("selected_attribute") or "")
    if not attribute_key:
        attribute_key = default_check_attribute(text, rule)
    attribute_value = int(attributes.get(attribute_key, 10) or 10)
    attribute_modifier = rule.attribute_modifier(attribute_value) if rule else (attribute_value - 10) // 2
    skill_value = int(matched_skill.get("value", 0) or 0) if matched_skill else 0
    skill_bonus = 0
    bonus_label = ""
    if rule and rule.skill_mode == "proficiency" and (
        matched_skill or (common["kind"] == "attack" and rule.attack_proficiency)
    ):
        skill_bonus = rule.proficiency_bonus(int(character_sheet.get("level", 1) or 1))
        bonus_label = locale_message(
            instance.language, "modifier_proficiency", "proficiency bonus +{value}", value=f"{skill_bonus:+d}"
        )
    elif rule and matched_skill:
        skill_bonus = rule.skill_bonus(skill_value)
        bonus_label = locale_message(
            instance.language,
            "modifier_skill",
            "skill {skill} {value} -> bonus +{bonus}",
            skill=skill_name,
            value=skill_value,
            bonus=f"{skill_bonus:+d}",
        )
    circumstance_modifier = _bounded_modifier(request.get("circumstance_modifier"))
    modifier = attribute_modifier + skill_bonus + circumstance_modifier
    total = roll_value + modifier
    try:
        raw_dc = int(request["target"]) if request.get("target") is not None else (
            rule.dc_for_difficulty(game_config.difficulty(instance), "normal") if rule else 10
        )
    except (TypeError, ValueError):
        raw_dc = rule.dc_for_difficulty(game_config.difficulty(instance), "normal") if rule else 10
    dc = max(1, min(d20_dc_cap(rule), raw_dc))

    trusted_attack_dc = (
        _attack_target_dc(rule, opponent_state)
        if common["kind"] == "attack" and opponent_name
        else None
    )
    if trusted_attack_dc is not None:
        dc = trusted_attack_dc

    opponent_roll = request.get("opponent_roll")
    opponent_modifier = _bounded_modifier(request.get("opponent_modifier"))
    opponent_total = request.get("opponent_total")
    # attack 中 opponent 只是受击目标引用，命中成败已由当前
    # CheckResult 确定，不得在这里额外掷一枚“对手骰”改写 DC。
    if opponent_name and common["kind"] != "attack":
        if opponent_roll is None or opponent_total is None:
            opponent_value = int(opponent_attributes.get(attribute_key, 10) or 10)
            opponent_modifier = rule.attribute_modifier(opponent_value) if rule else (opponent_value - 10) // 2
            opponent_roll = roll("d20").natural
            opponent_total = int(opponent_roll) + opponent_modifier
            # 缓存对抗结果，保证同一请求重试时不会偷偷重掷对手骰。
            request["opponent_roll"] = opponent_roll
            request["opponent_modifier"] = opponent_modifier
            request["opponent_total"] = opponent_total
        dc = max(1, min(d20_dc_cap(rule), int(opponent_total)))

    critical_on, fumble_on = _d20_thresholds_for_request(request, rule)
    verdict = d20_verdict(
        roll_value,
        total,
        dc,
        crit_on=critical_on,
        fumble_on=fumble_on,
    )
    attribute_label = _attribute_label(rule, attribute_key)
    common.update({
        "label": common["label"] or _localized_check_label(instance.language, skill_name or attribute_label),
        "attribute": attribute_label,
        "attribute_key": attribute_key,
        "modifier": modifier,
        # 明细要让玩家能从总额倒推：属性加值 + 规则/技能加值 + 情境修正，
        # 三项依次列出，否则「modifier=5」和明细里的「熟练加值 +2」对不上账。
        "modifier_breakdown": locale_message(
            instance.language, "modifier_separator", "; "
        ).join(filter(None, [
            locale_message(
                instance.language, "modifier_attribute", "attribute {value}",
                subject=attribute_label, value=f"{attribute_modifier:+d}",
            ) if attribute_modifier else "",
            bonus_label,
            locale_message(
                instance.language, "modifier_situational", "situational {value}",
                value=f"{circumstance_modifier:+d}",
            ) if circumstance_modifier else "",
            _duplicate_channel_note(instance.language)
            if any(note in _MATERIAL_PLANNER_NOTES for note in common["planner_notes"])
            else "",
        ])) or None,
        "total": total,
        "dc": dc,
        "difficulty": game_config.difficulty(instance),
        "target_source": "server_armor_class" if trusted_attack_dc is not None else "request_dc",
        "opponent_name": opponent_name,
        "opponent_roll": opponent_roll,
        "opponent_modifier": opponent_modifier if opponent_name else None,
        "opponent_total": opponent_total,
        "verdict": check_verdict.render(verdict, instance.language),
        "verdict_code": verdict,
        "is_critical": check_verdict.is_critical(verdict),
        "is_fumble": check_verdict.is_fumble(verdict),
    })
    return common
