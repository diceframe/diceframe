"""Lorebook 预算与排序。

两级预算，单位各自跟随自己的配置字段：

    per-book ``token_budget``  → 估算 token（``CHARS_PER_TOKEN`` 字符 ≈ 1 token）
    overall lore budget        → 字符，由 ``llm.context_builder.lore_char_budget``
                                 派生并由调用方传入

overall 预算的数值**不在这里推导**：provider context-window 的唯一 authority 在
``llm.context_builder``，这里只负责按给定预算裁剪，避免出现第二套窗口口径。
（lorebook 也不能 import context_builder —— 那条链经 engine 会成环。）
"""

from __future__ import annotations
from typing import Any, Callable

# ``apply_token_budget`` 默认估算口径：
# ASCII 约 4 字符 ≈ 1 token；非 ASCII（CJK 等）约 1 字符 ≈ 1.5 token。
CHARS_PER_TOKEN = 4
_TIER_PRIORITY = {"core": 0, "background": 1, "archived": 2}


def estimate_text_tokens(text: str) -> int:
    raw = str(text or "")
    if not raw:
        return 0
    ascii_chars = sum(1 for ch in raw if ord(ch) < 128)
    non_ascii_chars = len(raw) - ascii_chars
    estimated = (ascii_chars / CHARS_PER_TOKEN) + (non_ascii_chars * 1.5)
    return max(1, int(round(estimated)))


def estimate_entry_tokens(entry: dict[str, Any]) -> int:
    title = str(entry.get("name") or entry.get("title") or "")
    content = str(entry.get("content") or "")
    combined = f"{title}\n{content}" if title else content
    return max(1, estimate_text_tokens(combined))


def estimate_entry_chars(entry: dict[str, Any]) -> int:
    title = str(entry.get("name") or entry.get("title") or "")
    content = str(entry.get("content") or "")
    return max(1, len(title) + len(content))


def max_entries_within_budget(
    entries: list[dict[str, Any]], budget: int | None,
    *, estimate: Callable[[dict[str, Any]], int] | None = None,
) -> int | None:
    """预算最多可能容纳多少个条目（按最便宜的排，故为上界）。

    用来给 recursion 一个 deterministic 的 candidate 上限：超过这个数量的激活无论
    如何都进不了最终预算，因此可以不再展开，而不是「先无限展开、最后才裁」。
    返回 ``None`` 表示没有预算约束。
    """

    if budget is None or budget <= 0:
        return None
    estimate = estimate or estimate_entry_chars
    used, count = 0, 0
    for cost in sorted(estimate(entry) for entry in entries):
        if used + cost > budget:
            break
        used += cost
        count += 1
    return count


def entry_sort_key(entry: dict[str, Any], *, recursive: bool = False, semantic_only: bool = False) -> tuple:
    tier_rank = _TIER_PRIORITY.get(str(entry.get("tier") or "background").strip().lower(), 1)
    return (
        0 if entry.get("is_constant") else 1,
        0 if entry.get("_direct_match") else 1,
        tier_rank,
        -int(entry.get("priority", 0) or 0),
        int(entry.get("order", 100) or 100),
        1 if recursive else 0,
        1 if semantic_only else 0,
        str(entry.get("id", "")),
    )


def annotated_entry_sort_key(entry: dict[str, Any]) -> tuple:
    """``entry_sort_key`` 读取条目自带的 direct / recursive / semantic-only 标注。

    matcher 在 activation 时写下这三个标注，因此预算排序不必再猜条目是怎么进来的。
    """

    return entry_sort_key(
        entry,
        recursive=bool(entry.get("_recursive")),
        semantic_only=bool(entry.get("_semantic_only")),
    )


def apply_token_budget(entries: list[dict[str, Any]], budget: int | None, *, estimate: callable | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    if budget is None or budget <= 0:
        return entries, []
    estimate = estimate or estimate_entry_tokens
    included, omitted, used = [], [], 0
    for entry in sorted(entries, key=annotated_entry_sort_key):
        cost = int(estimate(entry))
        if used + cost <= budget:
            included.append(entry); used += cost
        else:
            omitted.append(str(entry.get("id", "")))
    return included, omitted
