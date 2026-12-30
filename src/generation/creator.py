"""AI 生成器 —— 世界生成和角色生成的共用逻辑。"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import re
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from src.engine.character_utils import initial_special_stat_value, set_hp
from src.engine.currency import CurrencySystemError, validate_currency_system
from src.engine.language import DEFAULT_LANGUAGE, localized_text, normalize_language
from src.generation.creator_prompts import (
    build_character_prompt as _build_character_prompt,
    character_prompts,
    json_repair_prompts as _json_repair_prompts,
    lorebook_prompts,
    rule_prompts,
    world_prompts,
)
from src.localization.messages import t

logger = logging.getLogger("trpg")

_BANNED_TERMS_PATH = Path(__file__).with_name("banned_terms.json")

# P2-L：AI 生成后验清洗的禁用词/种族（中英双语）。英文名需 lower() 后查英文禁词，
# 否则英文 "Invincible"/"Immortal" 等会绕过（prompt 双语禁了，后验只查中文是漏洞）。
# 后验清洗的禁用词在 `banned_terms.json`（中/英/日/德/俄）。以前是写在代码里
# 的中英两份元组：注释自己承认「prompt 双语禁了，后验只查中文是漏洞」，而
# 日语/德语/俄语生成的内容同样绕过清洗（ADR-0015 §2）。


@lru_cache(maxsize=1)
def _banned_terms() -> dict[str, tuple[str, ...]]:
    payload = json.loads(_BANNED_TERMS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{_BANNED_TERMS_PATH.name} must map buckets to term lists")
    table: dict[str, tuple[str, ...]] = {}
    for bucket, terms in payload.items():
        if not isinstance(terms, list) or not terms:
            raise ValueError(f"{_BANNED_TERMS_PATH.name}: {bucket!r} has no terms")
        table[str(bucket)] = tuple(
            text for text in (str(term).strip() for term in terms) if text
        )
    return table


def _banned_skill_terms() -> tuple[str, ...]:
    return tuple(term.casefold() for term in _banned_terms().get("skill_terms", ()))


def _banned_race_terms() -> tuple[str, ...]:
    """Every banned race spelling, casefolded, including the word-boundary bucket."""

    return tuple(
        term.casefold()
        for bucket in ("races", "race_word_terms")
        for term in _banned_terms().get(bucket, ())
    )


def _race_is_banned(race: object) -> bool:
    """True when a generated race name matches a banned spelling.

    Most terms are matched as substrings so inflection and compounding in
    German/Japanese/Chinese still work. ``race_word_terms`` opt into a word
    boundary instead: Russian «бог» (god) is a substring of «богатырь» (a
    mortal hero), and a bare substring match would replace a legitimate race
    with the human fallback.
    """

    text = str(race or "").casefold()
    word_terms = {
        term.casefold() for term in _banned_terms().get("race_word_terms", ())
    }
    for term in _banned_race_terms():
        if term in word_terms:
            if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text):
                return True
        elif term in text:
            return True
    return False


def _sanitize_race(race: object, language: str) -> str:
    """Replace a banned generated race with the locale's human fallback."""

    text = str(race or "")
    if _race_is_banned(text):
        human = {"en": "Human", "zh-CN": "人类", "ja": "人間", "de": "Mensch", "ru": "Человек"}
        return localized_text(language, human)
    return text


def apply_generated_visibility(entry: dict) -> None:
    """把 AI 输出的 visibility 建议归一化成 visible_to。

    只认枚举值 "public"（全队可见，写 canonical 标记 "*"）；缺失、写错、
    或模型自由发挥一律 fail-closed 成 GM 秘密。点名到具体角色的分配是
    游戏内决策，不由生成时的模型代劳。entry 上的原始 visibility 字段
    一并消费掉，避免混进存储与回显。
    """
    public = str(entry.pop("visibility", "") or "").strip().lower() == "public"
    entry["visible_to"] = ["*"] if public else []


def parse_json(content: str) -> dict | None:
    """从文本中提取 JSON，支持裸 JSON、```json 块、括号计数、自动修复。"""
    if not content or not content.strip():
        return None

    from src.llm.parser import _find_balanced_json, _repair_json
    text = content.strip()

    # 1. 直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        logger.debug("parse_json 直接解析失败: %s (pos=%d)", e, e.pos)

    # 2. 尝试 ```json ``` 块
    for marker in ("```json", "```"):
        parts = text.split(marker)
        if len(parts) > 1:
            candidate = parts[-1].split("```")[0].strip()
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                try:
                    return json.loads(_repair_json(candidate))
                except json.JSONDecodeError:
                    pass

    # 3. 括号计数截取
    balanced = _find_balanced_json(text)
    if balanced:
        try:
            return json.loads(balanced)
        except json.JSONDecodeError:
            try:
                return json.loads(_repair_json(balanced))
            except json.JSONDecodeError:
                pass

    # 4. 全量修复
    try:
        return json.loads(_repair_json(text))
    except json.JSONDecodeError:
        pass

    logger.warning("parse_json 所有策略均失败，原始内容长度=%d", len(text))
    return None


async def _call_json_with_repair(
    llm_client,
    *,
    system_prompt: str,
    user_message: str,
    temperature: float,
    max_tokens: int,
    label: str,
    language: str = DEFAULT_LANGUAGE,
) -> dict | None:
    """调用 LLM 获取 JSON，并在解析失败时追加一次 JSON 修复重试。"""
    response = await llm_client.call(
        system_prompt=system_prompt,
        user_message=user_message,
        temperature=temperature,
        max_tokens=max_tokens,
        json_mode=True,
    )
    data = parse_json(response.content)
    if data is not None:
        return data

    raw = response.content or ""
    logger.warning("%s JSON 解析失败，尝试修复重试，原始返回(前300字): %s", label, raw[:300])
    if not raw.strip():
        return None
    repair_system, repair_prefix = _json_repair_prompts(language)
    repair = await llm_client.call(
        system_prompt=repair_system,
        user_message=f"{repair_prefix}\n\n{raw}",
        temperature=0.0,
        max_tokens=max_tokens,
        json_mode=True,
    )
    data = parse_json(repair.content)
    if data is None:
        logger.warning("%s JSON 修复重试仍失败，修复返回(前300字): %s", label, (repair.content or "")[:300])
    return data


def _unique_world_id(world_id: str, worlds_dir) -> str:
    """同名世界已存在时加数字后缀，避免覆盖前一次生成的存档（P3-F）。"""
    if not worlds_dir:
        return world_id
    from src.engine.world.contracts import MAX_CANONICAL_ID_CHARS
    maximum = MAX_CANONICAL_ID_CHARS - len('world:')
    base = world_id[:maximum]
    candidate = base
    suffix = 2
    while (Path(worlds_dir) / f"{candidate}.json").exists():
        ending = f"_{suffix}"
        candidate = f"{base[:maximum - len(ending)]}{ending}"
        suffix += 1
    return candidate


def _generated_world_id(world_name: object, prompt: object) -> str:
    """Build a storage identity from ASCII-safe input, keeping display names separate.

    World IDs are used as ``ContentRef.source_id`` values, whose canonical
    contract is ASCII.  LLM display names may be arbitrary Unicode, so use the
    prompt as a readable fallback and a digest only when neither input yields
    an ASCII slug.
    """
    for value in (world_name, prompt):
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "").strip()).strip("_.-")
        if slug:
            # The primary Book ID also adds 'world:' to this identity.
            from src.engine.world.contracts import MAX_CANONICAL_ID_CHARS
            return f"ai_{slug[:MAX_CANONICAL_ID_CHARS - len('world:ai_')]}"
    digest = hashlib.sha256(
        f"{world_name or ''}\x00{prompt or ''}".encode("utf-8")
    ).hexdigest()[:12]
    return f"ai_world_{digest}"


async def generate_world(llm_client, prompt: str, rule_id: str = "freeform_fantasy",
                          worlds_dir=None, lorebook_store=None,
                          max_tokens: int = 2048,
                          language: str = DEFAULT_LANGUAGE) -> dict:
    """AI 生成世界模板，返回 {ok, world_id, world_name, description, starter_scene, lorebook_count}。"""
    language = normalize_language(language)
    system, user_message = world_prompts(language, prompt, rule_id)

    data = await _call_json_with_repair(
        llm_client,
        system_prompt=system,
        user_message=user_message,
        temperature=0.7,
        max_tokens=max_tokens,
        label="世界生成",
        language=language,
    )
    if not data:
        return {"ok": False, "error": t("generation.creator.parse_failed")}

    world_id = _generated_world_id(data.get("world_name"), prompt)
    world_id = _unique_world_id(world_id, worlds_dir)
    world_prefix = world_id.replace("ai_", "")
    data["world_id"] = world_id
    data["language"] = language
    data["default_locale"] = language
    data["custom"] = True

    # 确保条目 ID 以世界前缀开头，防止跨世界冲突
    for entry in data.get("starter_lorebook", []):
        eid = entry.get("id", "")
        if not eid.startswith(world_prefix):
            entry["id"] = f"{world_prefix}_{eid}"
        # visibility 建议先归一化，落盘的世界模板 JSON 同步保留 visible_to
        apply_generated_visibility(entry)

    if worlds_dir:
        worlds_dir.mkdir(parents=True, exist_ok=True)
        (worlds_dir / f"{world_id}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    if lorebook_store:
        if not lorebook_store.get_world(world_id):
            lorebook_store.create_world(world_id, data.get("world_name", world_id),
                                        description=data.get("description", ""))
            for entry in data.get("starter_lorebook", []):
                entry["world_id"] = world_id
                lorebook_store.add_entry(entry)

    # Preserve the historical response fields for existing clients, while
    # exposing a commit-neutral split for the canonical World/Book pipeline.
    # The draft is derived after the generator's safety normalization and does
    # not grant the model a direct persistence authority.
    from src.lorebook.adapters.world_legacy import from_generated_world_payload

    world_draft, lorebook_draft = from_generated_world_payload(data)

    return {
        "ok": True, "world_id": world_id, "world_name": data.get("world_name", ""),
        "language": language,
        "description": data.get("description", ""), "starter_scene": data.get("starter_scene", ""),
        "lorebook_count": len(data.get("starter_lorebook", [])),
        "draft": {
            "world": world_draft.as_dict(),
            "lorebook": asdict(lorebook_draft),
        },
    }


_PROMPT_OMITTED_RULE_KEYS = frozenset({
    "intents",
    "fallback_intents",
    "extends",
    "canonical_skill_names",
    "skill_names",
    "locale_schema_version",
})
_PROMPT_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]")
_LANG_SUFFIX_RE = re.compile(r"_(en|ja|de|ru)$")


def _strip_sidecar_lang_fields(value):
    """Strip legacy *_en / *_ja / *_de / *_ru sidecar keys from a prompt payload."""
    if isinstance(value, dict):
        return {
            k: _strip_sidecar_lang_fields(v)
            for k, v in value.items()
            if not _LANG_SUFFIX_RE.search(str(k))
        }
    if isinstance(value, list):
        return [_strip_sidecar_lang_fields(item) for item in value]
    return value


def _master_template_for_prompt(template: dict, language: str) -> dict:
    """Trim bulky or cross-language noise from master rules before sending to an LLM.

    Removes the ~26 KB multilingual ``intents`` table, inheritance metadata, and
    legacy ``*_en`` / ``*_ja`` / ``*_de`` / ``*_ru`` sidecar fields across all
    locales. For non-CJK target locales, also filters out CJK-only strings from
    multilingual ``item_categories`` lists and normalizes legacy Chinese
    ``difficulty_instructions`` keys to canonical ASCII codes.
    """
    from src.engine.difficulty import difficulty_code

    lang = normalize_language(language)
    cleaned: dict = {}
    for key, value in template.items():
        if key in _PROMPT_OMITTED_RULE_KEYS or _LANG_SUFFIX_RE.search(str(key)):
            continue
        cleaned[key] = _strip_sidecar_lang_fields(copy.deepcopy(value))

    di = cleaned.get("difficulty_instructions")
    if isinstance(di, dict):
        cleaned["difficulty_instructions"] = {
            difficulty_code(k): v
            for k, v in di.items()
            if isinstance(v, str)
        }
    dcm = cleaned.get("difficulty_dc_modifiers")
    if isinstance(dcm, dict):
        cleaned["difficulty_dc_modifiers"] = {
            difficulty_code(k): v
            for k, v in dcm.items()
        }

    is_cjk_locale = lang in {"zh-CN", "ja"}
    if not is_cjk_locale:
        categories = cleaned.get("item_categories")
        if isinstance(categories, dict):
            filtered_categories = {}
            for cat_key, items in categories.items():
                if isinstance(items, list):
                    kept = [
                        item for item in items
                        if isinstance(item, str) and not _PROMPT_CJK_RE.search(item)
                    ]
                    if kept:
                        filtered_categories[cat_key] = kept
            if filtered_categories:
                cleaned["item_categories"] = filtered_categories
            else:
                cleaned.pop("item_categories", None)
        # Drop raw Chinese-keyed legacy skill_base_values from non-CJK prompts.
        sbv = cleaned.get("skill_base_values")
        if isinstance(sbv, dict) and any(_PROMPT_CJK_RE.search(str(k)) for k in sbv):
            cleaned.pop("skill_base_values", None)
        # Strip CJK-only starter_equipment strings when non-CJK prompt runs on an unlocalized rule.
        for cls in cleaned.get("classes") or []:
            if isinstance(cls, dict) and isinstance(cls.get("starter_equipment"), list):
                kept = [
                    item for item in cls["starter_equipment"]
                    if isinstance(item, str) and not _PROMPT_CJK_RE.search(item)
                ]
                if kept:
                    cls["starter_equipment"] = kept
                else:
                    cls.pop("starter_equipment", None)
        # Strip CJK-only strings from skills aliases/names if any slipped through.
        skills = cleaned.get("skills")
        if isinstance(skills, dict):
            for skill_def in skills.values():
                if isinstance(skill_def, dict) and isinstance(skill_def.get("aliases"), list):
                    skill_def["aliases"] = [
                        alias for alias in skill_def["aliases"]
                        if isinstance(alias, str) and not _PROMPT_CJK_RE.search(alias)
                    ]
    return cleaned


_GENERATED_TOP_LEVEL_FIELDS = (
    "rule_name",
    "description",
    "attr_hint",
    "skill_hint",
    "gm_prompt_appendix",
    "difficulty_instructions",
    "currency",
    "skill_pools",
    "item_categories",
)
_GENERATED_NESTED_COLLECTIONS = ("attributes", "classes", "special_stats", "skills")


def _materialize_generated_fields(
    data: dict,
    language: str,
    *,
    overwrite: bool = False,
) -> None:
    """Preserve the native display text before localized_field tries *_en.

    English generation has a separate Chinese base-name contract. Only copy
    fields written in the requested language, never values inherited later
    from a master rule or identifiers used by mechanics.

    When ``overwrite=True`` (used by multi-turn draft refinement), updated
    base fields replace stale ``*_<locale>`` shadow copies so localized reads
    reflect the latest turn.
    """
    locale = normalize_language(language)
    if locale in {"zh-CN", "en"}:
        return

    def preserve(row: dict, keys: tuple[str, ...]) -> None:
        for key in keys:
            target = f"{key}_{locale}"
            if key in row and (overwrite or target not in row):
                row[target] = copy.deepcopy(row[key])

    preserve(data, _GENERATED_TOP_LEVEL_FIELDS)
    for collection in _GENERATED_NESTED_COLLECTIONS:
        entries = data.get(collection)
        if isinstance(entries, dict):
            for item in entries.values():
                if isinstance(item, dict):
                    preserve(item, ("name", "description"))
        elif isinstance(entries, list):
            for item in entries:
                if isinstance(item, dict):
                    preserve(item, ("name", "description"))


async def generate_rule(
    llm_client,
    prompt: str,
    *,
    source_rule: dict,
    source_rule_id: str,
    rule_id: str,
    max_tokens: int = 4096,
    language: str = DEFAULT_LANGUAGE,
) -> dict | None:
    """基于母版规则和题材描述生成自定义规则 JSON。"""
    language = normalize_language(language)
    raw_source_locale = str(
        source_rule.get("active_locale") or source_rule.get("default_locale") or ""
    ).strip()
    source_locale = normalize_language(raw_source_locale) if raw_source_locale else ""
    source_rule = _master_template_for_prompt(source_rule, language)
    system_prompt, user_prompt = rule_prompts(
        language, prompt, source_rule, source_rule_id, rule_id
    )
    data = await _call_json_with_repair(
        llm_client,
        system_prompt=system_prompt,
        user_message=user_prompt,
        temperature=0.55,
        max_tokens=max_tokens,
        label="规则生成",
        language=language,
    )
    if not data:
        return None
    _materialize_generated_fields(data, language)
    # AI 输出的 V2 货币声明必须服务端校验，坏 schema 不允许落盘（fail closed，
    # 不做语义猜测修复）；模型未输出时优先继承母版规则的 currency_system，
    # 母版也没有则不生成字段，运行时按 legacy rate=1 兼容，不按名称猜单位。
    generated_system = data.get("currency_system")
    if generated_system is not None:
        try:
            validate_currency_system(generated_system)
        except CurrencySystemError as exc:
            raise ValueError(f"AI 生成规则 currency_system 非法: {exc}") from None
    elif isinstance(source_rule.get("currency_system"), dict):
        data["currency_system"] = copy.deepcopy(source_rule["currency_system"])
    data["rule_id"] = rule_id
    data["custom"] = True
    data["default_locale"] = language
    data["source_rule_id"] = source_rule_id
    data.setdefault("rule_version", "1.0-ai")
    data.setdefault("ruleset_level", "assisted")
    data.setdefault("dice_system", source_rule.get("dice_system", "d20"))
    if str(data["dice_system"]).lower() == "d20":
        data.setdefault("max_check_dc", source_rule.get("max_check_dc", 20))
        data.setdefault("check_mechanic", source_rule.get("check_mechanic", {
            "dice": "d20",
            "comparison": "roll_plus_modifier_gte_target",
            "critical": {"success": 20, "failure": 1},
        }))
    data.setdefault("combat_model", source_rule.get("combat_model", "hp_based"))
    data.setdefault("mechanics", "ai_custom_lite")
    data.setdefault("attributes", source_rule.get("attributes", []))
    data.setdefault("attribute_points", source_rule.get("attribute_points", 60))
    data.setdefault("hp_formula", source_rule.get("hp_formula", "5 + con * 3"))
    data.setdefault("max_skills", source_rule.get("max_skills", 4))
    data.setdefault("skill_point_total", source_rule.get("skill_point_total", 200))
    data.setdefault("max_skill_value", source_rule.get("max_skill_value", 80))
    data.setdefault("skill_mode", source_rule.get("skill_mode", "narrative"))
    default_currency = localized_text(language, {
        "zh-CN": "金币",
        "en": "Gold",
        "ja": "ゴールド",
        "de": "Gold",
        "ru": "Золото",
    })
    fallback_currency = (
        source_rule.get("currency")
        if source_locale == language and source_rule.get("currency")
        else default_currency
    )
    if not str(data.get("currency") or "").strip():
        data["currency"] = fallback_currency
    data.setdefault("gm_prompt_appendix", "")
    return data


async def generate_lorebook_entries(
    llm_client,
    prompt: str,
    *,
    world_name: str = "",
    existing_names: list[str] | None = None,
    max_tokens: int = 2048,
    language: str = DEFAULT_LANGUAGE,
) -> list[dict] | None:
    """根据自然语言生成世界书条目列表。"""
    language = normalize_language(language)
    system_prompt, user_prompt = lorebook_prompts(
        language, prompt, world_name=world_name, existing_names=existing_names
    )
    data = await _call_json_with_repair(
        llm_client,
        system_prompt=system_prompt,
        user_message=user_prompt,
        temperature=0.7,
        max_tokens=max_tokens,
        label="世界书条目生成",
        language=language,
    )
    if not data or not isinstance(data.get("entries"), list):
        return None
    return data["entries"]


async def generate_character(llm_client, prompt: str, game_key: str = "",
                               registry=None, rule=None,
                               max_tokens: int = 2048,
                               language: str = DEFAULT_LANGUAGE) -> dict | None:
    """AI 生成角色卡，返回角色卡 dict 或 None。

    Args:
        llm_client: LLM 客户端
        prompt: 用户描述
        game_key: 游戏 key（可选，用于直接加入游戏）
        registry: 游戏注册表（可选）
        rule: RuleSystem 实例（可选，用于生成规则适配的角色）
    """
    language = normalize_language(language)
    system_prompt, user_message = character_prompts(language, prompt, rule=rule)
    if rule:
        attr_keys = rule.attribute_keys
        attr_total = rule.attribute_points
    else:
        attr_keys = ["str", "dex", "con", "int", "wis", "cha"]
        attr_total = 60

    response = await llm_client.call(
        system_prompt=system_prompt,
        user_message=user_message,
        temperature=0.8, max_tokens=max_tokens,
        json_mode=True,
    )
    data = parse_json(response.content)
    # 偶发输出截断：json_mode 下部分供应商会返回不完整 JSON，去掉 json_mode 重试一次
    if data is None and response.content and not response.content.rstrip().endswith("}"):
        logger.warning("角色生成输出疑似被截断（%d 字符），去掉 json_mode 重试一次", len(response.content))
        response = await llm_client.call(
            system_prompt=system_prompt,
            user_message=user_message,
            temperature=0.8, max_tokens=max_tokens,
            json_mode=False,
        )
        data = parse_json(response.content)
    if data is None and response.content:
        logger.warning("角色生成 JSON 解析失败，尝试修复重试，原始返回(前300字): %s", response.content[:300])
        repair_system, repair_prefix = _json_repair_prompts(language)
        repair = await llm_client.call(
            system_prompt=repair_system,
            user_message=f"{repair_prefix}\n\n{response.content}",
            temperature=0.0,
            max_tokens=max_tokens,
            json_mode=True,
        )
        data = parse_json(repair.content)
    if not data:
        logger.warning("角色生成 JSON 解析失败，原始返回(前300字): %s", response.content[:300])
        try:
            import json as _json
            _json.loads(response.content.strip())
        except Exception as _e:
            logger.warning("直接 json.loads 同样失败: %s", _e)
        return None

    # 确保字段完整
    data.setdefault("level", 1)
    data.setdefault("xp", 0)
    data.setdefault("deceased", False)
    hp = data.get("hp", 50)
    set_hp(data, hp, max(hp, data.get("max_hp", hp)))
    data.setdefault("skills", [])
    data.setdefault("equipment", [])
    data.setdefault("inventory", [])
    data.setdefault("key_items", [])
    data.setdefault("background", "")

    # 后验校验：无属性规则强制清空属性；有属性规则只保留规则键并把总和压回预算内
    raw_attrs = data.get("attributes")
    attrs = raw_attrs if isinstance(raw_attrs, dict) else {}
    # 每项属性的上下限以规则为准（CoC 是百分制 15–90），没有规则时才用 3–18。
    bounds = {
        str(spec.get("key")): (int(spec.get("min", 3)), int(spec.get("max", 18)))
        for spec in (rule.attributes if rule else [])
        if spec.get("key")
    }

    def _bounded(key: str, value: float) -> int:
        low, high = bounds.get(key, (3, 18))
        return max(low, min(high, round(value)))

    if rule and not attr_keys:
        attrs = {}
    else:
        normalized: dict[str, int] = {}
        for k in attr_keys:
            try:
                parsed = float(attrs.get(k, 10))
            except (TypeError, ValueError, OverflowError):
                normalized[k] = bounds.get(k, (10, 10))[0]
                continue
            # "inf"/"-inf"/"nan" 能被 float() 接受，但 round() 会抛 OverflowError；
            # 非有限值一律按 fail-closed 落到规则下限。
            normalized[k] = _bounded(k, parsed) if math.isfinite(parsed) else bounds.get(k, (3, 18))[0]
        total = sum(normalized.values())
        if total > attr_total and total > 0:
            scale = attr_total / total
            for k in attr_keys:
                normalized[k] = _bounded(k, normalized[k] * scale)
            # round() 进位可能仍超出 1~2 点，从当前最高且高于下限的属性逐点扣回预算内
            overflow = sum(normalized.values()) - attr_total
            while overflow > 0:
                reducible = [k for k in attr_keys if normalized[k] > bounds.get(k, (3, 18))[0]]
                if not reducible:
                    break
                reducible.sort(key=lambda k: normalized[k], reverse=True)
                for k in reducible:
                    if overflow <= 0:
                        break
                    normalized[k] -= 1
                    overflow -= 1
        attrs = normalized
    data["attributes"] = attrs

    if rule:
        hp = rule.calculate_hp(attrs, data.get("class", ""))
        set_hp(data, hp, hp)
    else:
        # HP 按职业封顶
        cls = (data.get("class", "") or "").lower()
        max_hp = 65 if any(k in cls for k in ("战", "圣")) else 50 if any(k in cls for k in ("法", "术")) else 60
        hp = min(data.get("hp", 50), max_hp)
        set_hp(data, hp, max(hp, data.get("max_hp", hp)))

    # 技能过滤禁用词（P2-L：双语；英文名 lower 后查英文禁词，防英文绕过）
    raw_skills = data.get("skills", [])

    def _skill_text(skill_obj):
        return skill_obj if isinstance(skill_obj, str) else skill_obj.get("name", "")

    display_skills = [
        s for s in raw_skills
        if not any(
            b in str(_skill_text(s)).casefold()
            for b in _banned_skill_terms()
        )
    ]
    data["skills"] = display_skills[:rule.max_skills if rule else 3]

    # 装备品质清洗
    for eq in data.get("equipment", []):
        if eq.get("quality") not in ("common",):
            eq["quality"] = "common"

    # 种族清洗（P2-L：五语言；英文/德文/俄文名同样拦截）
    if "race" in data:
        data["race"] = _sanitize_race(data.get("race"), language)

    # 初始化 special_stats
    if rule:
        for ss in rule.special_stats:
            max_val = ss.get("max", 99)
            init_val = initial_special_stat_value(ss, attrs)
            data[ss["key"]] = init_val
            data[f"max_{ss['key']}"] = max_val

    # 新生成的角色行获得通用实例身份（缺 id 的行按 inventory→equipment 顺序补号）。
    from src.commands.item_instances import ensure_item_instance_ids

    ensure_item_instance_ids(data)

    # 如果提供了 game_key 和 registry，直接加入游戏
    if game_key and registry:
        import time
        inst = registry.get(game_key if isinstance(game_key, tuple) else _parse_key(game_key))
        if inst:
            uid = "ai_gen_" + str(int(time.time()))
            inst.put_player(uid, {
                "character_name": data["character_name"],
                "character_sheet": data,
            })

    return data


def _parse_key(game_key: str) -> tuple:
    parts = game_key.split("|")
    if len(parts) >= 3:
        return tuple(parts[:3])
    return (game_key, "", "")
