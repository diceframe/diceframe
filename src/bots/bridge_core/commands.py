"""Platform-neutral DiceFrame command predicates."""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any
import unicodedata


@lru_cache(maxsize=1)
def _raw_lexicon() -> dict[str, Any]:
    path = Path(__file__).with_name("command_lexicon.json")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


@lru_cache(maxsize=1)
def _lexicon() -> dict[str, tuple[str, ...]]:
    raw = _raw_lexicon()
    return {
        str(key): tuple(str(item) for item in value if isinstance(item, str) and item)
        for key, value in raw.items()
        if isinstance(value, list) and all(isinstance(item, str) for item in value)
    }


def lexicon_terms(name: str) -> tuple[str, ...]:
    """Return configured command keywords/prefixes for ``name``."""
    return _lexicon().get(name, ())


def is_help(text: str) -> bool:
    normalized = str(text or "").strip().lstrip("/\uff0f").strip().lower()
    return normalized in {term.lower() for term in lexicon_terms("help_commands")}


def is_roster(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip().lstrip("/\uff0f").strip().lower())
    return normalized in {term.lower() for term in lexicon_terms("roster_commands")}


def parse_avatar_command(text: str) -> str | None:
    """Parse avatar generation commands.

    Returns target character name (possibly empty string when targeting self),
    or ``None`` when ``text`` is not an avatar command.
    """
    cleaned = str(text or "").strip().lstrip("/\uff0f").strip()
    if not cleaned:
        return None
    matched = _strip_command_prefix(cleaned, lexicon_terms("avatar_prefixes"), allow_colon=True)
    if matched is None:
        return None
    return matched[1]


def is_character_create(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    return normalized in {
        "新建角色", "创建角色", "车卡", "建卡", "角色创建", "我要建卡",
        "new character", "create character", "character creation", "character",
    }


def is_ai_character_create(text: str) -> bool:
    normalized = re.sub(r"\s+", "", text.strip().lower())
    return normalized in {
        "ai车卡", "ai建卡", "ai新建角色", "ai创建角色",
        "私聊车卡", "私聊建卡", "智能车卡", "辅助车卡",
        "aicharacter", "aicharactergeneration", "generatecharacter",
    }


def is_invite(text: str) -> bool:
    normalized = re.sub(r"\s+", "", text.strip().lower())
    return normalized in {
        "邀请", "邀请我", "私聊邀请我", "发我邀请",
        "邀请链接", "链接", "网页入口", "加入链接", "分享",
        "share", "invite", "inviteme",
    }


def is_private_character_creation_request(text: str) -> bool:
    compact = re.sub(r"\s+", "", str(text or "").strip().lower())
    if not compact:
        return False
    return any(word in compact for word in {
        "车卡", "建卡", "新建角色", "创建角色", "角色创建",
        "ai车卡", "ai建卡", "角色草稿", "生成角色",
        "newcharacter", "createcharacter", "charactergeneration", "characterdraft",
    })


def is_private_log(text: str) -> bool:
    return text.strip().lower() in {
        "感知", "我的感知", "私密感知", "悄悄话", "私密信息", "私聊记录",
        "sense", "perception", "private log", "private info",
    }


def is_recap(text: str) -> bool:
    return text.strip().lower() in {"前情", "前情提要", "提要", "剧情回顾", "剧情摘要", "剧情", "回顾", "recap", "summary"}


def is_map(text: str) -> bool:
    return text.strip().lower() in {"地图", "场景地图", "查看地图", "当前地图", "地点", "地点列表", "map"}


def is_away(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    compact = normalized.replace(" ", "")
    return (
        any(word in compact for word in {"暂离", "下线", "挂机"})
        or normalized in {"离开", "afk", "away"}
        or normalized.startswith(("away ", "afk "))
    )


def is_return(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    compact = normalized.replace(" ", "")
    return (
        any(word in compact for word in {"回来", "归队", "上线"})
        or normalized in {"return", "back"}
        or normalized.startswith(("return ", "back "))
    )


def away_target_query(text: str) -> str:
    raw = str(text or "").strip()
    raw = re.sub(r"^(让|标记)?\s*", "", raw)
    raw = re.sub(r"^(暂离|离开|下线|挂机|回来|归队|上线)\s*", "", raw)
    raw = re.sub(r"\s*(暂离|离开|下线|挂机|回来|归队|上线)$", "", raw)
    raw = re.sub(r"^(away|afk|return|back)\s+", "", raw, flags=re.IGNORECASE)
    return raw.strip()


# 托管指令必须用 startswith 判定：日常叙事里「托管」不会出现在句首，
# 而 GM 指令总是以动词开头。取消托管必须先于托管判定（前者包含后者）。
def is_host_ai(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip().lower())
    compact = normalized.replace(" ", "")
    return compact.startswith(("托管", "交给ai", "设为ai", "让ai接管", "ai托管")) or normalized.startswith(
        ("host ", "ai host ")
    )


def is_stop_hosting(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip().lower())
    compact = normalized.replace(" ", "")
    return compact.startswith(
        ("取消托管", "停止托管", "解除托管", "收回托管", "交回真人", "停止ai托管", "取消ai托管")
    ) or normalized.startswith(("unhost ", "stop host ", "stop hosting "))


def hosting_target_query(text: str) -> str:
    raw = str(text or "").strip()
    raw = re.sub(r"^(请|把|让|给)?\s*", "", raw)
    raw = re.sub(
        r"^(取消托管|取消ai托管|停止托管|停止ai托管|解除托管|收回托管|交回真人|"
        r"托管|交给ai|设为ai|让ai接管|ai托管)\s*",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    raw = re.sub(r"^(unhost|stop hosting|stop host|ai host|host)\s+", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*(托管|取消托管|host|unhost)$", "", raw, flags=re.IGNORECASE)
    return raw.strip()


def is_advance(text: str) -> bool:
    normalized = re.sub(r"\s+", "", text.strip().lower())
    return normalized in {
        "推进", "强制推进", "下一轮", "下回合", "进入下一轮", "进入下回合",
        "推进剧情", "继续推进", "继续", "advance", "next", "nextround", "forceadvance",
    }


def advance_force(text: str) -> bool:
    normalized = re.sub(r"\s+", "", text.strip().lower())
    return normalized not in {"尝试推进", "普通推进", "advance"}


def kp_question(text: str) -> str | None:
    """Return the table-talk question, or ``None`` when this is a normal action.

    Chinese accepts ``询问 <question>`` or ``询问: <question>``. English uses
    the unambiguous ``ask kp <question>`` or ``ask: <question>`` forms so an
    in-character action such as ``ask the guard ...`` remains an action.

    Once an explicit command prefix is recognized, an empty remainder is
    returned as ``""`` instead of falling back to the action pipeline.
    """
    raw = str(text or "").strip()
    if not raw:
        return None

    chinese = re.match(r"^询问(?=$|\s|[:：])", raw)
    if chinese:
        remainder = raw[chinese.end():].lstrip()
        if remainder.startswith((":", "：")):
            remainder = remainder[1:].strip()
        return remainder.strip()

    ask_colon = re.match(r"^ask\s*[:：]", raw, flags=re.IGNORECASE)
    if ask_colon:
        return raw[ask_colon.end():].strip()

    ask_kp = re.match(r"^ask\s+kp(?=$|\s|[:：])", raw, flags=re.IGNORECASE)
    if ask_kp:
        remainder = raw[ask_kp.end():].lstrip()
        if remainder.startswith((":", "：")):
            remainder = remainder[1:].strip()
        return remainder.strip()

    return None


def luck_decision(text: str) -> bool | None:
    """识别是否使用幸运；True=使用，False=保留失败。"""
    normalized = re.sub(r"\s+", "", str(text or "").strip().lower())
    if normalized in {
        "幸运", "用幸运", "使用幸运", "消耗幸运", "花幸运",
        "luck", "useluck", "spendluck",
    } or normalized.startswith(("用幸运", "使用幸运", "消耗幸运", "花幸运", "useluck", "spendluck")):
        return True
    if normalized in {
        "不用幸运", "不使用幸运", "保留失败", "接受失败", "放弃幸运",
        "noluck", "declineluck", "keepfailure", "acceptfailure",
    } or normalized.startswith(("不用幸运", "不使用幸运", "保留失败", "接受失败", "放弃幸运", "declineluck", "keepfailure")):
        return False
    return None


def luck_index(text: str) -> int:
    match = re.search(r"(\d+)", str(text or ""))
    return max(1, int(match.group(1))) if match else 1


def is_payment_list(text: str) -> bool:
    return text.strip().lower() in {
        "支付", "付款", "待支付", "待付款", "支付列表", "付款列表",
        "pay", "payment", "payments", "pending payments",
    }


def payment_decision(text: str) -> bool | None:
    normalized = re.sub(r"\s+", "", text.strip().lower())
    if normalized in {
        "确认支付", "同意支付", "支付确认", "确认付款", "同意付款", "付款确认",
        "confirmpay", "confirmpayment", "acceptpay", "acceptpayment",
    } or normalized.startswith(("确认支付", "同意支付", "确认付款", "同意付款", "confirmpay", "acceptpay")):
        return True
    if normalized in {
        "拒绝支付", "取消支付", "支付拒绝", "拒绝付款", "取消付款", "付款拒绝",
        "rejectpay", "rejectpayment", "declinepay", "declinepayment",
    } or normalized.startswith(("拒绝支付", "取消支付", "拒绝付款", "取消付款", "rejectpay", "declinepay")):
        return False
    return None


def payment_index(text: str) -> int:
    match = re.search(r"(\d+)", text)
    return max(1, int(match.group(1))) if match else 1


_DICE_TOKEN_RE = re.compile(r"^\d*[dD]\d+")


def _strip_command_prefix(
    raw: str,
    prefixes: tuple[str, ...],
    *,
    allow_colon: bool = True,
    allow_compact_ascii: bool = False,
) -> tuple[str, str] | None:
    stripped = str(raw or "").strip()
    if not stripped:
        return None
    lowered = stripped.lower()
    for prefix in sorted(prefixes, key=len, reverse=True):
        plower = prefix.lower()
        if not lowered.startswith(plower):
            continue
        rest = stripped[len(prefix):]
        if not rest:
            return prefix, ""
        if rest[0].isspace():
            cleaned = rest.lstrip()
            if allow_colon and cleaned.startswith((":", "\uff1a")):
                cleaned = cleaned[1:].strip()
            return prefix, cleaned.strip()
        if allow_colon and rest[0] in {":", "\uff1a"}:
            return prefix, rest[1:].strip()
        if allow_compact_ascii and prefix.startswith((".", "\u3002", "/")):
            return prefix, rest.strip()
    return None


def is_bare_roll(text: str) -> bool:
    stripped = str(text or "").strip().lower()
    if not stripped:
        return False
    return stripped in {term.lower() for term in lexicon_terms("quick_roll_prefixes")}


def parse_quick_roll(text: str) -> tuple[str, str] | None:
    """Parse free-dice commands such as ``.r 1d20+2 Perception`` or ``roll 2d6``.

    Returns ``(formula, label)`` when an argument follows a recognized roll
    prefix, or ``None`` for bare ``roll`` or ordinary narrative text.
    """
    matched = _strip_command_prefix(
        text,
        lexicon_terms("quick_roll_prefixes"),
        allow_colon=False,
        allow_compact_ascii=True,
    )
    if matched is None:
        return None
    prefix, remainder = matched
    if not remainder:
        return None
    parts = remainder.split(maxsplit=1)
    formula = parts[0].strip()
    label = parts[1].strip() if len(parts) > 1 else ""
    if prefix.lower() == "r" and not _DICE_TOKEN_RE.match(formula):
        return None
    return formula, label


def is_roll_request_list(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip().lower())
    return normalized in {term.lower() for term in lexicon_terms("roll_list_commands")}


def parse_roll_resolve(text: str) -> int | None:
    """Return 1-based pending check index, ``0`` when bare, or ``None`` if not matched."""
    matched = _strip_command_prefix(
        text,
        lexicon_terms("roll_resolve_prefixes"),
        allow_colon=False,
    )
    if matched is None:
        return None
    _prefix, remainder = matched
    if not remainder:
        return 0
    number = re.match(r"^#?(\d+)$", remainder.strip())
    if not number:
        return None
    return max(1, int(number.group(1)))


def parse_table_speech(text: str) -> tuple[str, str] | None:
    """Parse in-character / out-of-character table speech commands.

    Returns ``(mode, spoken_text)`` where ``mode`` is ``"in_character"`` or
    ``"out_of_character"``, or ``None`` when not a speech command.
    """
    ooc = _strip_command_prefix(text, lexicon_terms("say_ooc_prefixes"), allow_colon=True)
    if ooc is not None:
        return "out_of_character", ooc[1]
    ic = _strip_command_prefix(text, lexicon_terms("say_ic_prefixes"), allow_colon=True)
    if ic is not None:
        return "in_character", ic[1]
    return None


def is_attributes_view(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip().lower())
    return normalized in {term.lower() for term in lexicon_terms("attributes_commands")}


def parse_attribute_allocate(text: str) -> tuple[str, int] | None:
    """Parse attribute point allocation such as ``add STR 2`` or Chinese equivalent."""
    raw = str(text or "").strip()
    if not raw:
        return None
    for prefix in sorted(lexicon_terms("allocate_prefixes"), key=len, reverse=True):
        if not raw.lower().startswith(prefix.lower()):
            continue
        rest = raw[len(prefix):]
        if prefix.isascii() and (not rest or not rest[0].isspace()):
            continue
        body = rest.strip()
        match = re.match(r"^(\S+)\s+(\d+)$", body)
        if match:
            return match.group(1), int(match.group(2))
    return None


def parse_gm_command(text: str) -> str | None:
    """Parse GM directive/resource commands such as ``gm <directive>``."""
    matched = _strip_command_prefix(text, lexicon_terms("gm_command_prefixes"), allow_colon=True)
    if matched is None:
        return None
    return matched[1]


def is_rollback(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip().lower())
    return normalized in {term.lower() for term in lexicon_terms("rollback_commands")}


def _suggestion_catalog() -> tuple[tuple[str, str, tuple[str, ...], frozenset[str]], ...]:
    raw_entries = _raw_lexicon().get("suggestion_entries")
    if not isinstance(raw_entries, list):
        return ()
    out: list[tuple[str, str, tuple[str, ...], frozenset[str]]] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            continue
        zh = str(item.get("zh") or "").strip()
        en = str(item.get("en") or "").strip()
        if not zh or not en:
            continue
        aliases = tuple(str(a) for a in (item.get("aliases") or []) if isinstance(a, str) and a)
        scopes = frozenset(str(s) for s in (item.get("scopes") or []) if isinstance(s, str) and s)
        out.append((zh, en, aliases, scopes))
    return tuple(out)


def _compact_token(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")).strip().lstrip("/\uff0f").casefold())


def suggest_commands(
    text: str,
    *,
    language: str = "zh-CN",
    scope: str = "group",
    limit: int = 3,
    extra_commands: tuple[tuple[str, str, tuple[str, ...]], ...] = (),
) -> list[str]:
    """Suggest up to ``limit`` closest known commands locally without invoking any LLM."""
    raw = str(text or "").strip().lstrip("/\uff0f").strip()
    if not raw or len(raw) > 120 or "\n" in raw:
        return []
    head = _compact_token(re.split(r"[\s:\uff1a]+", raw, maxsplit=1)[0])[:24]
    if not head:
        return []
    is_en = not str(language or "zh-CN").strip().lower().startswith("zh")
    scope_key = "private" if scope == "private" else "group"
    scored: dict[str, float] = {}

    entries: list[tuple[str, tuple[str, ...]]] = [
        (en_cmd if is_en else zh_cmd, (zh_cmd, en_cmd, *aliases))
        for zh_cmd, en_cmd, aliases, scopes in _suggestion_catalog()
        if scope_key in scopes
    ]
    for zh_cmd, en_cmd, aliases in extra_commands:
        entries.append((en_cmd if is_en else zh_cmd, (zh_cmd, en_cmd, *aliases)))

    for canonical, aliases in entries:
        best = 0.0
        for alias in aliases:
            token = _compact_token(alias)
            if not token:
                continue
            if head == token:
                score = 1.0
            elif len(head) >= 2 and token.startswith(head):
                score = 0.88
            elif len(token) >= 2 and head.startswith(token):
                score = 0.90
            else:
                score = SequenceMatcher(None, head, token).ratio()
            if score > best:
                best = score
        if best >= 0.58:
            scored[canonical] = max(best, scored.get(canonical, 0.0))

    ranked = sorted(scored, key=lambda name: (-scored[name], name))
    return ranked[: max(1, int(limit))]


