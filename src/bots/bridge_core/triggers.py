"""Shared command prefix and trigger policy helpers."""

from __future__ import annotations

from dataclasses import dataclass, field

from src.bots.bridge_core.commands import lexicon_terms


def _default_bare_commands() -> frozenset[str]:
    base = {
        "帮助", "help", "?", "？", "绑定", "bind", "解绑", "unbind", "加入", "join",
        "邀请", "invite", "新建角色", "车卡", "AI车卡", "ai车卡", "前情", "recap",
        "地图", "map", "状态", "status", "感知", "sense", "log", "支付", "pay",
        "确认支付", "拒绝支付", "rejectpay", "掷骰", "roll", "推进", "下一轮",
        "advance", "next", "暂离", "away", "回来", "return", "back", "行动", "做",
        "连接测试", "ping", "character", "create", "payment", "payments", "sense",
        "perception", "confirm", "reject",
        "幸运", "用幸运", "不用幸运", "保留失败", "luck", "spendluck", "noluck",
    }
    return frozenset(base | set(lexicon_terms("bare_commands")))


@dataclass(frozen=True)
class TriggerConfig:
    prefixes: tuple[str, ...] = ("/df", "/diceframe", "跑团")
    mode: str = "prefix_only"
    bare_commands: frozenset[str] = field(default_factory=_default_bare_commands)


def has_explicit_prefix(text: str, prefixes: tuple[str, ...] | list[str]) -> bool:
    value = str(text or "").strip()
    for prefix in sorted({str(item).strip() for item in prefixes if str(item).strip()}, key=len, reverse=True):
        if value == prefix:
            return True
        if value.startswith(prefix) and (len(value) == len(prefix) or value[len(prefix)].isspace()):
            return True
    return False


def strip_prefix(text: str, prefixes: tuple[str, ...] | list[str]) -> str:
    value = str(text or "").strip()
    for prefix in sorted({str(item).strip() for item in prefixes if str(item).strip()}, key=len, reverse=True):
        if value == prefix:
            return ""
        if value.startswith(prefix) and (len(value) == len(prefix) or value[len(prefix)].isspace()):
            return value[len(prefix):].strip()
    return value


def _is_bare_command(value: str, bare_commands: frozenset[str]) -> bool:
    if not value:
        return False
    first = value.split(maxsplit=1)[0]
    if first in bare_commands or first.lower() in bare_commands:
        return True
    lowered = value.lower()
    return lowered.startswith((".r", "\u3002r", "/r"))


def should_trigger(text: str, *, mentioned_bot: bool, config: TriggerConfig | None = None) -> bool:
    config = config or TriggerConfig()
    value = str(text or "").strip()
    if has_explicit_prefix(value, config.prefixes):
        return True
    if config.mode == "prefix_only":
        return False
    if config.mode == "mention_bare":
        return mentioned_bot and _is_bare_command(value, config.bare_commands)
    if config.mode == "prefix_or_mention":
        return mentioned_bot
    if config.mode == "bare":
        return _is_bare_command(value, config.bare_commands)
    return False
