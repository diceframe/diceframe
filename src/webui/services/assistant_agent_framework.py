"""Pydantic AI executor using DiceFrame's configured provider transport.

The upstream Agent owns the loop, validation feedback, retry budgets and
deferred calls. This adapter only translates the existing provider contract;
it does not discover credentials or grant application permissions.
"""
from __future__ import annotations

import inspect
import json
import logging
import uuid
from typing import Annotated, Any, Callable

from pydantic import BaseModel, ConfigDict, StringConstraints
from pydantic_ai import Agent, DeferredToolRequests, ModelRetry
from pydantic_ai.exceptions import UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.usage import RequestUsage, UsageLimits

from src.llm.client import LLMToolCallError
from src.llm.tool_usage import run_id as usage_run_id
from src.assistant_agent_limits import DEFAULT_TASK_MAX_TOKENS
from src.localization.messages import t
from src.webui.services.assistant_agent_memory import compact_task_payload
from src.webui.services.assistant_creator_reads import FILE_TOOL, READ_TOOLS, preserve_source_observations

logger = logging.getLogger('trpg')
usage_logger = logging.getLogger('trpg.llm_usage')


class AgentProviderUnavailable(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class AgentModelResponseInvalid(ValueError):
    code = "MODEL_RESPONSE_INVALID"

    def __init__(self, language: str):
        super().__init__(
            "模型连续返回无法执行的工具调用，自动纠正后仍未通过校验。已有草稿已保留；可以继续当前任务，或在设置中切换支持工具调用的模型。"
            if language.startswith("zh") else
            "The model repeatedly returned invalid tool calls after automatic correction. Existing drafts are retained. Continue the task or choose a model with tool calling support in Settings.")


def provider_unavailable(error: LLMToolCallError, language: str) -> AgentProviderUnavailable:
    zh = language.startswith("zh")
    if 402 in error.status_codes:
        return AgentProviderUnavailable("MODEL_BALANCE_INSUFFICIENT",
            t("webui.services.assistant_agent_framework.provider_insufficient_balance") if zh else
            "The model provider reported insufficient balance (402). Check the provider or choose an available model in Settings.")
    if error.status_codes & {401, 403}:
        return AgentProviderUnavailable("MODEL_ACCESS_DENIED",
            t("webui.services.assistant_agent_framework.provider_access_denied") if zh else
            "The model provider denied access. Check provider credentials and model permissions in Settings.")
    if 429 in error.status_codes:
        return AgentProviderUnavailable("MODEL_RATE_LIMITED",
            t("webui.services.assistant_agent_framework.provider_rate_limited") if zh else
            "The model provider is limiting requests (429). Retry later or choose another model in Settings.")
    return AgentProviderUnavailable("MODEL_UNAVAILABLE",
        t("webui.services.assistant_agent_framework.provider_temporarily_unavailable") if zh else
        "The model provider is unavailable. Check the network or provider settings and retry.")


class FinalAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=24000)]


# 每轮请求会把对话历史整包重发；不做有界化时输入随轮数线性膨胀（旧消息里
# 一条 18K 字符的工具观察 × N 轮就能烧掉几十万 token）。最近几条保留较大
# 窗口保证连贯，更早的只留要点；总量再封一道顶。
HISTORY_RECENT_MESSAGES = 6
HISTORY_RECENT_CHARS = 4000
HISTORY_OLDER_CHARS = 1200
# 首条（初始 payload：page_context、工程状态卡、能力短索引）的结构化压缩上限。
# 超限时按任务结构保留用户指令与工程标识，优先舍弃可重新查询的目录。
HISTORY_FIRST_CHARS = 16000
# 总量上限。实测一轮 Creator 任务把历史顶到 58,811 chars，稳态每轮请求约
# 28.5k input token，12 次请求就吃掉整个 256k 任务预算。降到现在这个量级
# 靠的不是“丢得更多”，而是淘汰顺序：先舍可重读的工具观察，最后才动对话。
# 单条帽（HISTORY_RECENT_CHARS）不能再降：能力索引 / describe 观察约 4K，
# 压到 2.4K 会把分页目录尾部的条目截掉，检索链路直接断掉。
HISTORY_TOTAL_CHARS = 40000
_DEFAULT_HISTORY_TOTAL_CHARS = HISTORY_TOTAL_CHARS
MAX_BATCH_APPROVALS = 8
# 观察结果进入历史的单条上限：模型不需要完整原文也能继续工作。
OBSERVATION_CHARS = 6000

# —— 折叠（模型写的滚动摘要）——
# 有界化到极限时仍会丢掉整条消息，那部分对话就彻底消失了。所以在真的开始
# 丢弃之前，先把“即将被丢的内容”折叠成一段摘要，随 payload 带到后续请求。
# 折叠本身是一次请求，因此必须节流、受预算约束，且失败只能降级。
FOLD_MIN_INTERVAL = 3        # 两次折叠之间至少间隔的规划请求数
FOLD_INPUT_CHARS = 10000     # 折叠输入上限（被丢弃内容拼起来后截断）
FOLD_OUTPUT_CHARS = 1200     # 折叠输出上限：摘要本身不进无界增长
FOLD_BUDGET_SHARE = 0.25     # 任务预算剩余不足这个比例时不再折叠
FOLD_PROMPT = (
    "You are compacting an agent transcript for itself. Rewrite it as a short factual brief "
    "that the agent can rely on after the originals are gone.\n"
    "Rules:\n"
    "- Keep every identifier, path, revision, hash, offset, count, approval id and file name "
    "exactly as written. Never paraphrase or invent them.\n"
    "- Keep what the user asked for, what was already done, and what is still pending.\n"
    "- Drop prose, greetings and duplicated tool output detail.\n"
    "- Do not add new instructions, permissions or tool names.\n"
    "- Answer with the brief only, in the same language as the transcript."
)


# 可解析 JSON 的字符串不做「合法即整保」：那会让 40K 总量彻底失效
# （review P1-2 复现：6 条 12K 观察输出 71K）。改为解析后结构化压缩——
# 保留身份 / 状态 / 引用键与条目名，重序列化，保证合法且有界。
_JSON_KEEP_KEYS = ("ok", "error", "code", "id", "name", "label", "draft_id",
                   "approval_id", "source_id", "revision", "next_action",
                   "total", "offset", "has_more", "returned_count",
                   "omitted_count", "blocked", "status", "kind", "version")


def _compact_json_text(value: str, limit: int) -> str:
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return value[:limit] + "\u2026[截断]"
    if not isinstance(data, (dict, list)):
        return value[:limit] + "\u2026[截断]"

    def compact(node: Any, key: str = "", strict: bool = False) -> Any:
        """两段式：宽松（保留短的非白名单值）→ 严格（只留白名单键）。

        兜底永远是合法 JSON（truncated 包装），绝不产生半截字符串——
        否则下游解析器与模型视图都会损坏（review 第二轮复现）。
        """
        if isinstance(node, dict):
            kept = {}
            for key_, item in node.items():
                if key_ in _JSON_KEEP_KEYS:
                    kept[key_] = compact(item, key_, strict)
                elif isinstance(item, (dict, list)):
                    kept[key_] = compact(item, key_, strict)
                elif isinstance(item, str):
                    cap = 160 if not strict else 0
                    kept[key_] = item if len(item) <= cap else item[:cap] + "\u2026"
                elif not strict:
                    kept[key_] = item
                # strict：非白名单标量直接丢弃
            return kept
        if isinstance(node, list):
            kept = [compact(item, key, strict) for item in node]
            if len(kept) > 20:
                omitted = len(kept) - 20
                kept = kept[:20]
                if kept and isinstance(kept[0], dict):
                    kept[0] = {**kept[0], "omitted_count": omitted}
            return kept
        return node

    shrunk = compact(data)
    text = json.dumps(shrunk, ensure_ascii=False)
    if len(text) <= limit:
        return text
    shrunk = compact(data, strict=True)
    text = json.dumps(shrunk, ensure_ascii=False)
    if len(text) <= limit:
        return text
    # 兜底：递减 preview 长度直到整包合法且在限内（review 第三轮 P1-2——
    # 对已序列化 JSON 直接 [:limit] 截断可能切断转义序列，产生非法 JSON）。
    preview_len = max(200, limit - 200)
    while preview_len >= 50:
        candidate = json.dumps({"truncated": True, "preview": text[:preview_len]},
                               ensure_ascii=False)
        if len(candidate) <= limit:
            json.loads(candidate)  # 合法性验证；不过则继续收缩
            return candidate
        preview_len //= 2
    return json.dumps({"truncated": True}, ensure_ascii=False)


def _bound_text(value, limit):
    if isinstance(value, str) and len(value) > limit:
        if value[:1] in {"{", "["}:
            return _compact_json_text(value, limit)
        return value[:limit] + "\u2026[截断]"
    return value


# 结构性字段绝不截断：ids、版本、错误码、路径是恢复与审计的锚点（补充
# 设计 §4）；长度只约束「内容」类键。
_STRUCTURE_KEYS = frozenset({
    "tool_call_id", "id", "draft_id", "approval_id", "plan_digest", "source_id",
    "revision", "code", "path", "run_id", "session_id", "uuid", "digest",
})
_CONTENT_KEYS = frozenset({"content", "text", "answer", "delta", "instructions",
                           "description", "error"})


def _walk_bound(node, limit, *, key: str = ""):
    if isinstance(node, dict):
        if (node.get("part_kind") == "tool-return" and node.get("tool_name") == "read_attachment"
                and isinstance(node.get("content"), dict)):
            # The cursor refers to the entire returned page. A JSON preview would
            # silently skip the unread suffix. Older pages can be fetched again.
            page = node["content"]
            if limit == HISTORY_OLDER_CHARS and len(page.get("content", "")) > limit:
                locator = {k: v for k, v in page.items() if k != "content"}
                return {**node, "content": {**locator, "content_omitted": True}}
            return node
        if (node.get('part_kind') == 'tool-return' and node.get('tool_name') == FILE_TOOL
                and isinstance(node.get('content'), dict)):
            return node  # Store-bounded exact range, or an explicit locator without source.
        return {key_: _walk_bound(item, limit, key=key_) for key_, item in node.items()}
    if isinstance(node, list):
        return [_walk_bound(item, limit, key=key) for item in node]
    if isinstance(node, str):
        if key in _STRUCTURE_KEYS:
            return node
        if key not in _CONTENT_KEYS:
            # 未登记的键保守起见也不截断；体积由观察上限与总量兜底。
            return node
    return _bound_text(node, limit)


def _latest_user_request(dumped: list) -> str:
    """从首条任务 payload 的 conversation 里取最新用户指令（截断前的原始文本）。

    payload 首条始终是 {'agent_history': ...} 之外的任务 JSON 字符串；其
    conversation 字段是服务端会话记忆构建的。解析失败（旧调用方/异构
    payload）时返回空串，不改变任何既有行为。
    """
    try:
        content = dumped[0]['parts'][0]['content']
        if not isinstance(content, str) or not content.startswith('{'):
            return ''
        conversation = json.loads(content).get('conversation')
        if not isinstance(conversation, list):
            return ''
        for message in reversed(conversation):
            if (message or {}).get('role') == 'user' and str(message.get('content') or '').strip():
                return str(message['content'])[:500]
    except (KeyError, IndexError, TypeError, ValueError):
        return ''
    return ''


def _message_cost(message: Any) -> int:
    return len(json.dumps(message, ensure_ascii=False))


def _omit_observation_source(
    message: dict,
    seen_ranges: set[tuple],
    *,
    omitted_collector: set[tuple] | None = None,
) -> tuple[dict, bool]:
    """把可重读的工具观察降为定位器，取代丢弃整条消息。

    工程文件的源文本存在磁盘上，模型拿着 path/revision/offset 再读一次就能
    拿到，比把它留在历史里每轮重发便宜得多。丢弃的是正文，锚点全留。
    """
    omitted = preserve_source_observations(
        message, seen_ranges, omit_source=True, omitted_collector=omitted_collector,
    )
    return omitted, _message_cost(omitted) < _message_cost(message)


def _compact_observation(message: dict) -> tuple[dict, bool]:
    """非可重读的工具返回：保留身份/状态/引用键，丢掉正文体积。"""
    parts = []
    changed = False
    for part in message.get('parts', []):
        content = part.get('content')
        if part.get('part_kind') == 'tool-return' and isinstance(content, (dict, list)):
            compacted = _walk_bound(content, HISTORY_OLDER_CHARS)
            if _message_cost(compacted) < _message_cost(content):
                part = {**part, 'content': compacted}
                changed = True
        parts.append(part)
    return ({**message, 'parts': parts}, True) if changed else (message, False)


def _fit_middle(
    middle: list,
    budget: int,
    seen_ranges: set[tuple],
    *,
    omitted_collector: set[tuple] | None = None,
) -> tuple[list, int]:
    """按代价从低到高回收中间历史，直到装下预算。

    三级降级，每级只在上一级用尽后才继续：
    1. 可重读观察→定位器（源在磁盘上，重读比保留便宜且精确）；
    2. 其余工具返回→白名单键（身份与状态留着，正文丢掉）；
    3. 整条消息移除（只有对话与首条任务消息能走到这里）。
    这样体量优先出自“可恢复的信息”，而不是先砍掉对话。
    """
    middle = list(middle)
    total = sum(_message_cost(message) for message in middle)
    if total <= budget:
        return middle, 0

    # 1) 可重读观察。从旧到新；旧的比新的更可能已用完。
    for index, message in enumerate(middle):
        if total <= budget:
            return middle, 0
        shrunk, changed = _omit_observation_source(
            message, seen_ranges, omitted_collector=omitted_collector,
        )
        if changed:
            total -= _message_cost(message) - _message_cost(shrunk)
            middle[index] = shrunk
    if total <= budget:
        return middle, 0

    # 2) 其余工具返回的结构化压缩。
    for index, message in enumerate(middle):
        if total <= budget:
            return middle, 0
        shrunk, changed = _compact_observation(message)
        if changed:
            total -= _message_cost(message) - _message_cost(shrunk)
            middle[index] = shrunk
    if total <= budget:
        return middle, 0

    # 3) 最后才丢整条，仍从最旧的开始。
    keep_from = 0
    while keep_from < len(middle) and total > budget:
        total -= _message_cost(middle[keep_from])
        keep_from += 1
    return middle[keep_from:], keep_from


def _fold_view(value: Any, limit: int = 200) -> Any:
    """折叠输入的观察缩略：结构键原样，正文不进去。

    工程文件正文可重读，把它塞进摘要请求既贵又会诱使模型去概括源码，
    而模型真正需要的是“读过哪些范围”这个事实。
    """
    if isinstance(value, dict) and isinstance(value.get('content'), str):
        value = {key: item for key, item in value.items() if key != 'content'}
    return _walk_bound(value, limit)


def _fold_source(dropped: list, previous: str, limit: int = FOLD_INPUT_CHARS) -> str:
    """把即将被丢弃的消息拼成折叠输入；旧的优先，超出限制就截断尾部。

    只有纯工具往返、没有一句对话时不折叠：摘要存在的意义是保住叙述，
    而工具调用本身不带叙述，为它付一次请求不划算。
    """
    lines: list[str] = []
    narrative = False
    for message in dropped:
        for part in message.get('parts', []):
            kind = part.get('part_kind')
            if kind == 'user-prompt':
                content = str(part.get('content') or '').strip()
                if content:
                    lines.append(f'user: {content}')
                    narrative = True
            elif kind == 'text':
                content = str(part.get('content') or '').strip()
                if content:
                    lines.append(f'assistant: {content}')
                    narrative = True
            elif kind == 'tool-call':
                lines.append(f"call {part.get('tool_name')}: "
                             f"{json.dumps(part.get('args') or {}, ensure_ascii=False)[:200]}")
            elif kind == 'tool-return':
                lines.append(f"result {part.get('tool_name')}: "
                             f"{json.dumps(_fold_view(part.get('content')), ensure_ascii=False)[:400]}")
    if not narrative:
        return ''
    chunk = '\n'.join(lines)[:limit]
    if not chunk:
        return ''
    if previous:
        return f'Previous brief:\n{previous}\n\nNew transcript to fold in:\n{chunk}'
    return f'Transcript to fold in:\n{chunk}'


def _bound_task_message(message: dict) -> dict:
    """Bound the serialized message including JSON escaping, before generic truncation."""
    if _message_cost(message) <= HISTORY_FIRST_CHARS:
        return message
    parts = message.get("parts") or []
    for index, part in enumerate(parts):
        if part.get("part_kind") != "user-prompt":
            continue
        try:
            data = json.loads(part.get("content"))
        except (ValueError, TypeError):
            continue
        turns = data.get("conversation") if isinstance(data, dict) else None
        if not isinstance(turns, list) or not any(isinstance(m, dict) and m.get("role") == "user" for m in turns):
            continue

        def replace(text):
            return {**message, "parts": [*parts[:index], {**part, "content": text}, *parts[index + 1:]]}

        return replace(compact_task_payload(data, lambda text: _message_cost(replace(text)) <= HISTORY_FIRST_CHARS))
    return _walk_bound(message, HISTORY_FIRST_CHARS)


def _bound_plan(
    history: list,
    *,
    omitted_collector: set[tuple] | None = None,
    total_budget: int | None = None,
) -> tuple[list, list[int]]:
    """三段固定 + 分级回收，返回有界历史及被整条丢弃的原始下标。

    第 0 条（任务目标 / 初始 payload）与最近窗口无条件保留——先单独提取
    固定，再从尾部向前在剩余预算内回收更早的历史，最后按原始顺序拼接。
    反向循环遇顶 break 绝不会影响这两段（review 第二轮 P1-1：旧实现的正向
    break 根本走不到 index 0，保护形同虚设）。超大的第 0 条走结构化压缩
    而非任意截断；中间历史按 ``_fit_middle`` 的三级降级回收，不插合成条目
    （会破坏 pydantic-ai 的消息形状契约）。

    丢弃下标是给折叠用的：只有整条消失的消息才需要模型摘要，第 1/2 级的
    降级已经保留了可恢复的锚点。
    """
    if not history:
        return [], []
    total = len(history)
    recent_start = max(1, total - HISTORY_RECENT_MESSAGES)

    seen_ranges: set[tuple] = set()

    def bound_at(index: int, limit: int):
        return _walk_bound(
            preserve_source_observations(
                history[index], seen_ranges, omitted_collector=omitted_collector,
            ),
            limit,
        )

    # 1) 第 0 条任务消息：结构化压缩到固定预算（身份 / 目录索引保留）。
    first = _bound_task_message(history[0])
    first_cost = _message_cost(first)
    if first_cost > HISTORY_FIRST_CHARS:
        # 结构保留的深度收缩：内容键与白名单键按更小的帽压缩，消息的
        # kind / parts 形状原样保留（review 第三轮 P1-2：truncated 包装
        # 会丢掉任务结构，伪装成别的消息继续跑）。
        first = _walk_bound(history[0], 600)
        first_cost = _message_cost(first)
        if first_cost > HISTORY_FIRST_CHARS:
            first = _walk_bound(history[0], 200)
            first_cost = _message_cost(first)

    # 2) 最近窗口无条件保留。
    recent: list = []
    for index in range(total - 1, recent_start - 1, -1):
        recent.append(bound_at(index, HISTORY_RECENT_CHARS))
    recent.reverse()
    recent_cost = sum(_message_cost(message) for message in recent)

    # 3) 中间历史：先按单条帽压，再按分级回收装进剩余预算。
    middle = [bound_at(index, HISTORY_OLDER_CHARS)
              for index in range(1, recent_start)]
    cap = total_budget if total_budget is not None else HISTORY_TOTAL_CHARS
    budget = max(0, cap - first_cost - recent_cost)
    middle, dropped_count = _fit_middle(
        middle, budget, seen_ranges, omitted_collector=omitted_collector,
    )
    # 中间段在 history 中的下标是 1..recent_start-1，丢弃发生在其最旧一端。
    return [first, *middle, *recent], list(range(1, 1 + dropped_count))


def _bound_history(history: list) -> list:
    """有界历史（见 ``_bound_plan``）。"""
    return _bound_plan(history)[0]


def _dumped_to_native_messages(
    history: list[dict[str, Any]],
    *,
    folded_history: str = "",
    steering_messages: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Convert bounded pydantic-ai dumped messages into native multi-turn tool messages.

    Preserves exact ``assistant(tool_calls)`` -> ``tool(tool_call_id)`` pairing
    so modern LLM providers achieve high tool-following reliability and KV prompt
    cache hit rates. Any orphaned tool-return whose originating call was evicted
    by compaction is safely downgraded to a user context note so strict APIs
    never reject the turn with HTTP 400.
    """
    native: list[dict[str, Any]] = []
    known_call_ids: set[str] = set()
    pending_call_ids: set[str] = set()

    def _serialize(value: Any) -> str:
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)

    for idx, message in enumerate(history):
        kind = message.get("kind")
        parts = message.get("parts") or []
        if kind == "response":
            text_chunks: list[str] = []
            tool_calls: list[dict[str, Any]] = []
            for p_idx, part in enumerate(parts):
                pkind = part.get("part_kind")
                if pkind == "text":
                    content = str(part.get("content") or "").strip()
                    if content:
                        text_chunks.append(content)
                elif pkind == "tool-call":
                    call_id = str(part.get("tool_call_id") or f"call_{idx}_{p_idx}")
                    args = part.get("args")
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except (ValueError, TypeError):
                            args = {}
                    if not isinstance(args, dict):
                        args = {}
                    tool_calls.append({
                        "id": call_id,
                        "name": str(part.get("tool_name") or ""),
                        "arguments": args,
                    })
                    known_call_ids.add(call_id)
                    pending_call_ids.add(call_id)
            if text_chunks or tool_calls:
                native.append({
                    "role": "assistant",
                    "content": "\n".join(text_chunks),
                    "tool_calls": tool_calls,
                })
        else:
            user_chunks: list[str] = []
            for part in parts:
                pkind = part.get("part_kind")
                if pkind == "user-prompt":
                    content = _serialize(part.get("content") or "")
                    if content:
                        user_chunks.append(content)
                elif pkind == "tool-return":
                    call_id = str(part.get("tool_call_id") or "")
                    tool_name = str(part.get("tool_name") or "")
                    content = _serialize(part.get("content") if part.get("content") is not None else "")
                    if call_id and call_id in pending_call_ids:
                        pending_call_ids.discard(call_id)
                        native.append({
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": tool_name,
                            "content": content,
                        })
                    else:
                        user_chunks.append(f"[Previous tool result {tool_name}]: {content}")
                elif pkind == "retry-prompt":
                    call_id = str(part.get("tool_call_id") or "")
                    tool_name = str(part.get("tool_name") or "")
                    content = _serialize(part.get("content") or "")
                    if call_id and call_id in pending_call_ids:
                        pending_call_ids.discard(call_id)
                        native.append({
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": tool_name,
                            "content": json.dumps({"ok": False, "retry_feedback": content}, ensure_ascii=False),
                        })
                    elif content:
                        user_chunks.append(f"[Validation feedback]: {content}")
            if idx == 0 and folded_history:
                user_chunks.append(f"[Earlier compacted brief]:\n{folded_history}")
            if user_chunks:
                native.append({"role": "user", "content": "\n\n".join(user_chunks)})

    # If any assistant tool_call still lacks a tool result (e.g. truncated tail),
    # close it cleanly so providers never reject unbalanced tool_use blocks.
    if pending_call_ids:
        for call_id in sorted(pending_call_ids):
            native.append({
                "role": "tool",
                "tool_call_id": call_id,
                "name": "unknown",
                "content": json.dumps({"ok": False, "omitted": True}, ensure_ascii=False),
            })

    if steering_messages:
        merged = "\n".join(f"- {m}" for m in steering_messages if str(m).strip())
        if merged:
            native.append({
                "role": "user",
                "content": f"[User follow-up instruction received while running — incorporate immediately]:\n{merged}",
            })
    return native


def _supported_call_tools_kwargs(client_fn: Any) -> set[str]:
    """Return optional V2 kwargs explicitly declared by ``client_fn``."""
    try:
        params = inspect.signature(client_fn).parameters
    except (TypeError, ValueError):
        return set()
    return {
        name for name in ("messages", "parallel_tool_calls", "on_text_delta")
        if name in params
    }


class DiceFrameModel(Model):
    def __init__(self, client, emit: Callable, language: str, max_tokens: int, max_steps: int,
                 task_max_tokens: int, *, tool_domains: dict[str, str] | None = None,
                 fold_client: Any = None,
                 on_omitted_ranges: Callable[[set[tuple]], None] | None = None,
                 drain_steering: Callable[[], list[str]] | None = None,
                 stream_state: dict[str, Any] | None = None,
                 initial_used_tokens: int = 0,
                 initial_folded_history: str = "",
                 initial_applied_steering: list[str] | None = None):
        super().__init__()
        self.task_checkpoint: dict | None = None
        self.client = client
        self.fold_client = fold_client
        self.emit = emit
        self.language = language
        self.max_tokens = max_tokens
        self.max_steps = max_steps
        self.response_correction = ""
        self.task_max_tokens = task_max_tokens
        self.tool_domains = dict(tool_domains or {})
        self.on_omitted_ranges = on_omitted_ranges
        self.drain_steering = drain_steering
        self.stream_state = stream_state if stream_state is not None else {}
        # Only reported usage counts. Missing usage isn't a zero-cost guarantee.
        self.task_used = max(0, int(initial_used_tokens or 0))
        # 折叠出来的滚动摘要：被淘汰的对话以叙述形式继续随 payload 带下去。
        self.folded_history = str(initial_folded_history or "")
        self._requests_since_fold = FOLD_MIN_INTERVAL
        self._applied_steering: list[str] = list(initial_applied_steering or ())

    @property
    def model_name(self) -> str:
        return "diceframe-configured-provider"

    @property
    def system(self) -> str:
        return "diceframe"

    def _budget_exceeded(self) -> UsageLimitExceeded:
        return UsageLimitExceeded(f'Exceeded the total_tokens_limit of {self.task_max_tokens} '
                                  f'(total_tokens={self.task_used})')

    async def _record_usage(self, response) -> dict:
        usage = getattr(response, 'usage', None)
        if not isinstance(usage, dict):
            # Compatibility with planner adapters that only return a total.
            reported = getattr(response, 'total_tokens', None)
            attempts = max(1, int(getattr(response, 'attempted_requests', 0) or 0))
            unknown = attempts if reported is None else 0
            usage = {'total_tokens': max(0, int(reported or 0)), 'attempted_requests': attempts,
                     'unknown_usage_requests': unknown, 'usage_complete': unknown == 0}
        self.task_used += usage['total_tokens']
        await self.emit('usage', usage)
        return usage

    async def _maybe_fold(self, dumped: list, dropped: list[int]) -> None:
        """把即将被丢弃的对话折叠成摘要，下次请求起随 payload 带下去。

        - 只在“确实要丢东西”时触发，不按体积猜；
        - 节流与预算约束避免摘要本身吃预算；
        - 任何失败只记日志：折叠是优化，不是正确性依赖。
        """
        if not dropped:
            self._requests_since_fold += 1
            return
        if self._requests_since_fold < FOLD_MIN_INTERVAL:
            self._requests_since_fold += 1
            return
        if self.task_max_tokens - self.task_used < self.task_max_tokens * FOLD_BUDGET_SHARE:
            return
        source = _fold_source([dumped[index] for index in dropped], self.folded_history)
        if not source:
            return
        try:
            fold_target = self.fold_client or self.client
            response = await fold_target.call_tools(
                FOLD_PROMPT, source, tools=[], max_tokens=min(self.max_tokens, 2048),
                force_tool_choice=False)
        except Exception as exc:  # noqa: BLE001 - 折叠失败不得影响本轮任务
            logger.warning('history fold failed, keeping unmapped transcript: %s', type(exc).__name__)
            # 已经发出去的尝试同样受节流约束，否则故障供应商会被每轮重试一次。
            self._requests_since_fold = 0
            return
        # 折叠的 token 同样计入任务预算：它也是真实花费。
        await self._record_usage(response)
        text = str(getattr(response, 'content', '') or '').strip()
        if text:
            self.folded_history = text[:FOLD_OUTPUT_CHARS]
        self._requests_since_fold = 0

    async def request(self, messages, model_settings, model_request_parameters):
        if self.task_used >= self.task_max_tokens:
            raise self._budget_exceeded()
        await self.emit("status", {"message": t("webui.services.assistant_agent_framework.planning_next_step") if self.language.startswith("zh") else "Planning the next step…"})
        parameters = model_request_parameters
        definitions = [*parameters.output_tools, *parameters.function_tools]
        schemas = sorted(
            [{"type": "function", "function": {
                "name": tool.name, "description": tool.description or "",
                "parameters": tool.parameters_json_schema,
            }} for tool in definitions],
            key=lambda item: item["function"]["name"],
        )
        # Scale history window dynamically for large task budgets (>256k), while
        # preserving exact HISTORY_TOTAL_CHARS behavior (and test monkeypatches).
        effective_budget = HISTORY_TOTAL_CHARS
        if HISTORY_TOTAL_CHARS == _DEFAULT_HISTORY_TOTAL_CHARS and self.task_max_tokens > DEFAULT_TASK_MAX_TOKENS:
            effective_budget = min(120_000, int(HISTORY_TOTAL_CHARS * (self.task_max_tokens / DEFAULT_TASK_MAX_TOKENS)))
        # Keep the correlated tool observations and retry prompts, bounded:
        # provider failover stays in LLMClient, context size stays in here.
        dumped = ModelMessagesTypeAdapter.dump_python(messages, mode="json", exclude_none=True)
        omitted_ranges: set[tuple] = set()
        history, dropped = _bound_plan(
            dumped, omitted_collector=omitted_ranges, total_budget=effective_budget,
        )
        if omitted_ranges and self.on_omitted_ranges is not None:
            self.on_omitted_ranges(omitted_ranges)
        # 真的开始丢弃历史时才折叠（见 FOLD_* 常量）。
        await self._maybe_fold(dumped, dropped)
        if self.drain_steering is not None:
            newly_queued = self.drain_steering()
            if newly_queued:
                self._applied_steering.extend(newly_queued)
                await self.emit("steering_applied", {"messages": list(newly_queued)})
        instructions = "\n\n".join(part.content for message in messages
            for part in message.parts if part.part_kind == "system-prompt")
        if parameters.instruction_parts:
            instructions += "\n\n" + "\n".join(part.content for part in parameters.instruction_parts)
        if self.response_correction:
            # Only our fixed protocol explanation enters the next request;
            # never echo malformed provider arguments into instructions.
            instructions += "\n\nCorrection for the previous response: " + self.response_correction
        # 工具往返变长后，任务 payload 会被压到历史头部，部分模型只盯着
        # 尾部的工具返回、声称「没看到请求」（creator 实测翻车点）。把最新
        # 用户指令重新钉在每次请求的末尾，随历史增长始终可见。
        checkpoint = self.task_checkpoint
        latest = checkpoint["goal"][:500] if checkpoint else _latest_user_request(dumped)
        user_message = json.dumps({'agent_history': history, **(
            {'task_checkpoint': checkpoint} if checkpoint else {}), **(
            {'latest_user_request': latest} if latest else {}), **(
            {'folded_history': self.folded_history} if self.folded_history else {}), **(
            {'queued_user_followups': list(self._applied_steering)} if self._applied_steering else {})}, ensure_ascii=False)
        native_messages = _dumped_to_native_messages(
            history,
            folded_history=self.folded_history,
            steering_messages=self._applied_steering,
        )
        if checkpoint:
            # Outside the compacted history, before newer steering and tool observations.
            prefix = json.dumps({"task_checkpoint": checkpoint}, ensure_ascii=False)
            if native_messages and native_messages[0]["role"] == "user":
                native_messages[0]["content"] = prefix + "\n\n" + native_messages[0]["content"]
            else:
                native_messages.insert(0, {"role": "user", "content": prefix})
        if usage_logger.isEnabledFor(logging.INFO):
            project_observations = [part.get('content') for message in history for part in message.get('parts', [])
                                    if part.get('part_kind') == 'tool-return'
                                    and part.get('tool_name') in READ_TOOLS]
            output_names = {tool.name for tool in parameters.output_tools}
            schema_chars_by_domain: dict[str, int] = {}
            tool_counts_by_domain: dict[str, int] = {}
            for schema in schemas:
                name = schema['function']['name']
                if name in output_names:
                    domain = 'output'
                else:
                    domain = self.tool_domains.get(name, 'discovery')
                schema_chars_by_domain[domain] = (
                    schema_chars_by_domain.get(domain, 0) + len(json.dumps(schema, ensure_ascii=False))
                )
                tool_counts_by_domain[domain] = tool_counts_by_domain.get(domain, 0) + 1
            usage_logger.info('agent_request_history %s', json.dumps({
                'run_id': usage_run_id.get(), 'history_chars': len(user_message),
                'instructions_chars': len(instructions),
                # 工具 schema 与指令同轮发送，但不属于 instructions：不记它就会
                # 把固定开销低估数倍（实测 31 个工具 = 19982 chars，而
                # instructions_chars 只有 5390），看起来像“历史吃掉了预算”。
                'schema_chars': len(json.dumps(schemas, ensure_ascii=False)),
                'schema_chars_by_domain': schema_chars_by_domain,
                'tool_count': len(schemas),
                'tool_counts_by_domain': tool_counts_by_domain,
                'folded_chars': len(self.folded_history),
                'creator_observations': len(project_observations),
                'creator_observation_chars': sum(len(part) if isinstance(part, str)
                    else len(json.dumps(part, ensure_ascii=False)) for part in project_observations),
            }))
        supported_v2 = _supported_call_tools_kwargs(self.client.call_tools)
        extra_kwargs: dict[str, Any] = {}
        if "messages" in supported_v2:
            extra_kwargs["messages"] = native_messages
        if "parallel_tool_calls" in supported_v2:
            extra_kwargs["parallel_tool_calls"] = True
        streamed_chunks: list[str] = []
        if "on_text_delta" in supported_v2:
            async def _on_text_delta(chunk: str) -> None:
                if chunk:
                    streamed_chunks.append(chunk)
                    await self.emit("delta", {"delta": chunk})
            extra_kwargs["on_text_delta"] = _on_text_delta
        self.stream_state["streamed_text"] = ""
        try:
            response = await self.client.call_tools(instructions, user_message,
                tools=schemas, max_tokens=self.max_tokens, force_tool_choice=False,
                **extra_kwargs)
        except LLMToolCallError as exc:
            if exc.usage is not None:
                await self._record_usage(exc)
            raise provider_unavailable(exc, self.language) from exc
        usage = await self._record_usage(response)
        if self.task_used > self.task_max_tokens:
            # Keep billed usage, but never dispatch a tool or create an approval
            # from the response that crossed the task ceiling.
            raise self._budget_exceeded()
        calls = getattr(response, "tool_calls", None)
        text = getattr(response, "content", "")
        parts = []
        self.response_correction = "Return one registered function call with JSON object arguments, or a nonempty final answer."
        if isinstance(calls, list) and 0 < len(calls) <= self.max_steps:
            candidates = []
            for call in calls:
                if not isinstance(call, dict) or not isinstance(call.get("name"), str):
                    break
                args = call.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except (ValueError, TypeError):
                        args = None
                if not isinstance(args, dict):
                    break
                candidates.append(ToolCallPart(call["name"], args))
            if len(candidates) == len(calls):
                # The framework executes our sequential read/draft tools in
                # order. Never mix a final answer or deferred write into a
                # batch, which could bypass the single approval contract.
                immediate = {tool.name for tool in parameters.function_tools if tool.kind == "function"}
                deferred_tools = {tool.name for tool in parameters.function_tools if tool.kind == "unapproved"}
                if (
                    len(candidates) == 1
                    or all(call.tool_name in immediate for call in candidates)
                    or (len(candidates) <= MAX_BATCH_APPROVALS and all(call.tool_name in deferred_tools for call in candidates))
                ):
                    parts = candidates
                else:
                    self.response_correction = "Return one function at a time when an approval or final answer is needed. Wait for tool results before saving a draft."
            if streamed_chunks and parts:
                # Preamble text was streamed before tool calls; keep UI clean on next turn
                await self.emit("reset", {})
        elif calls == [] and isinstance(text, str) and text.strip():
            parts.append(TextPart(text))
            if streamed_chunks:
                self.stream_state["streamed_text"] = "".join(streamed_chunks)
        if not parts:
            # Let upstream own retry limits. The next request also receives
            # the actual format correction instead of only an unknown name.
            parts.append(ToolCallPart("invalid_provider_response", {
            "error_code": "invalid_provider_response",
                "error": self.response_correction}))
        else:
            self.response_correction = ""
        # Preserve the actual breakdown when reported. The authoritative task
        # limit above uses reported totals, not a fabricated output-token count.
        return ModelResponse(parts, model_name=self.model_name, usage=RequestUsage(
            input_tokens=usage.get('known_input_tokens', 0), output_tokens=usage.get('known_output_tokens', 0)))


async def execute_agent(client, tools, instructions: str, payload: dict, emit: Callable,
                        language: str, max_tokens: int, max_steps: int,
                        *, task_max_tokens: int = DEFAULT_TASK_MAX_TOKENS, run_id: str | None = None,
                        tool_domains: dict[str, str] | None = None,
                        fold_client: Any = None,
                        on_omitted_ranges: Callable[[set[tuple]], None] | None = None,
                        drain_steering: Callable[[], list[str]] | None = None,
                        stream_state: dict[str, Any] | None = None,
                        message_history_json: str | None = None,
                        capture_state: dict[str, Any] | None = None,
                        initial_used_tokens: int = 0,
                        initial_folded_history: str = "",
                        initial_applied_steering: list[str] | None = None):
    model = DiceFrameModel(client, emit, language, max_tokens, max_steps, task_max_tokens,
                           tool_domains=tool_domains, fold_client=fold_client,
                           on_omitted_ranges=on_omitted_ranges,
                           drain_steering=drain_steering,
                           stream_state=stream_state,
                           initial_used_tokens=initial_used_tokens,
                           initial_folded_history=initial_folded_history,
                           initial_applied_steering=initial_applied_steering)
    payload = dict(payload)
    model.task_checkpoint = payload.pop("task_checkpoint", None)
    agent = Agent(model,
        output_type=[FinalAnswer, str, DeferredToolRequests], tools=tools,
        instructions=instructions, retries=3, name="DF Agent")

    @agent.output_validator
    def validate_output(ctx, output):
        if isinstance(output, str) and (not output.strip() or len(output) > 24000):
            raise ModelRetry("Return a nonempty final answer of at most 24000 characters.")
        return output

    # One framework run: a soft UsageLimits exception can occur before the
    # response is appended, so capturing and restarting there loses paid work.
    # Context remains bounded per request. Framework request/tool limits and
    # validation retries are never reset mid-task.
    usage_context = usage_run_id.set(run_id or uuid.uuid4().hex)
    try:
        if message_history_json:
            restored_history = list(ModelMessagesTypeAdapter.validate_json(message_history_json))
            result = await agent.run(
                message_history=restored_history,
                usage_limits=UsageLimits(request_limit=max_steps, tool_calls_limit=max_steps),
                infer_name=False,
            )
        else:
            result = await agent.run(
                json.dumps(payload, ensure_ascii=False),
                usage_limits=UsageLimits(request_limit=max_steps, tool_calls_limit=max_steps),
                infer_name=False,
            )
        if capture_state is not None:
            run_usage = result.usage
            capture_state.update(
                messages_json=ModelMessagesTypeAdapter.dump_json(result.all_messages()).decode("utf-8"),
                folded_history=model.folded_history,
                applied_steering=list(model._applied_steering),
                used_tokens=model.task_used,
                requests_used=int(getattr(run_usage, "requests", 0) or 0),
                tool_calls_used=int(getattr(run_usage, "tool_calls", 0) or 0),
            )
        return result.output
    except UnexpectedModelBehavior as exc:
        raise AgentModelResponseInvalid(language) from exc
    finally:
        usage_run_id.reset(usage_context)


__all__ = ["DeferredToolRequests", "FinalAnswer", "ModelRetry", "UsageLimitExceeded", "execute_agent"]
