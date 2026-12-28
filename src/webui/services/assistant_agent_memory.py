"""Pure session memory, scope isolation, Creator card, and observation bounding helpers.

Extracted from ``assistant_agent.py`` so ``AgentRuntime`` stays focused on
session lifecycle and action orchestration while these deterministic helpers
remain reusable, leaf-only, and free of runtime/service dependencies.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable


def _bounded_conversation(messages: list, *, recent: int = 2, recent_chars: int = 6000,
                          older_chars: int = 1500) -> list:
    """按条裁剪历史消息的长度。

    前端每条上限 8000 字符、最多 20 条，中文约 1 字符 1 token——不裁剪时单次
    请求的输入就能烧掉十几万 token（用户视角「什么都没说预算就满了」）。
    最近几条保留较大窗口以保证连贯，更早的只留要点。
    """

    window = list(messages[-12:])
    bounded: list = []
    for index, message in enumerate(window):
        cap = recent_chars if index >= len(window) - recent else older_chars
        # 用户消息永不落入更紧的 older 帽：指令与确认是任务意图的唯一样本，
        # 截掉它们会让 agent「失忆于用户想要什么」（creator 实测翻车点）。
        # 前端已把单条限制在 8000 字符内，此处保持 recent 帽即可。
        if (message or {}).get("role") == "user":
            cap = max(cap, recent_chars)
        content = str((message or {}).get("content") or "")
        if len(content) > cap:
            message = {**message, "content": content[:cap] + "\u2026[已截断]"}
        bounded.append(message)
    return bounded


# 服务端会话记忆：客户端 localStorage 只带最近 20 条且会被双重裁剪，
# agent 因此「失忆于自己做过什么」。服务端按会话保留完整轮次，超窗部分
# 折叠为确定性状态卡（只摘要原文要点，不猜测、不额外调用模型）。
MEMORY_LIMIT = 60        # 服务端保留的最大条数（user+assistant 合计）
MEMORY_RECENT = 12       # 送入模型的最近窗口（与旧 _bounded_conversation 对齐）
MEMORY_BOOTSTRAP = 40    # 新会话从客户端历史一次性补种的上限


def _memory_turn(message: Any) -> dict | None:
    role = (message or {}).get("role")
    content = str((message or {}).get("content") or "").strip()
    if role not in {"user", "assistant"} or not content:
        return None
    return {"role": role, "content": content[:8000]}


def _merge_memory(session_memory: list, messages: list) -> None:
    """把本轮新的用户消息并入服务端记忆；重试同一条不重复入账。"""
    if not session_memory and len(messages) > 1:
        # 新会话遇到带着旧 localStorage 的客户端：先补种其历史，不比旧实现更健忘。
        for item in messages[:-1]:
            turn = _memory_turn(item)
            if turn is not None:
                session_memory.append(turn)
        del session_memory[:-MEMORY_BOOTSTRAP]
    new_user = next((m for m in reversed(messages) if (m or {}).get("role") == "user"), None)
    turn = _memory_turn(new_user) if new_user is not None else None
    if turn is None:
        return
    last = session_memory[-1] if session_memory else None
    if last and last.get("role") == "user" and last.get("content") == turn["content"]:
        return  # 客户端重试同一条消息（regenerate/断线重发）
    session_memory.append(turn)


def _memory_conversation(session_memory: list, *, recent: int | None = None) -> tuple[list, dict | None]:
    """最近窗口原样送模型；更早的轮次折叠成确定性状态卡。"""
    window_size = MEMORY_RECENT if recent is None else recent
    window = []
    for turn in session_memory[-window_size:]:
        content = turn["content"]
        if turn["role"] == "assistant" and len(content) > 600:
            # 头重脚轻预压：改动清单的关键细节几乎都在开头。预先压到 600
            # 以内，首条消息的结构化压缩（后续更紧的帽）就不再二次截断它。
            content = content[:500] + "\n…[中略]…\n" + content[-80:]
        window.append({**turn, "content": content})
    older = session_memory[:-window_size]
    card = None
    if older:
        outcomes = [
            next((line for line in turn["content"].splitlines() if line.strip()), "")
            for turn in older if turn["role"] == "assistant"]
        card = {
            "note": "更早对话已折叠；以下是用户意图与助手结果要点（截断到 160 字符）。",
            "user_requests": [t["content"][:160] for t in older if t["role"] == "user"][-12:],
            "assistant_outcomes": [line[:160] for line in outcomes if line][-12:],
        }
    # Keep the complete current turn (already capped at 8000 by _memory_turn).
    bounded = _bounded_conversation(window)
    if window and window[-1]["role"] == "user":
        bounded[-1] = window[-1]
    return bounded, card


def _session_scope(context: Any) -> tuple[str, str]:
    """Normalise page context into the session's isolating scope.

    Creator sessions are bound to one project; every other route shares the
    single global assistant session the browser keeps while navigating. The
    recorded scope is what lets ``_session`` reject silent cross-project reuse.
    """
    context = context if isinstance(context, dict) else {}
    if context.get('route') == 'creator':
        return ('creator', str(context.get('project_id') or ''))
    return ('global', '')


def compact_task_payload(data: dict, fits: Callable[[str], bool]) -> str:
    """Keep the actual request and live identifiers ahead of optional context."""
    turns = data["conversation"]
    index = max(i for i, m in enumerate(turns) if isinstance(m, dict) and m.get("role") == "user")
    latest = turns[index]
    core = {"conversation": [latest], "page_context": data.get("page_context", {})}
    if "goal" in data:
        core["goal"] = data["goal"]
    project = data.get("project")
    if isinstance(project, dict):
        core["project"] = {k: v for k, v in project.items() if k not in ("files", "note")}
        if "files" in project:
            core["project"]["files_omitted"] = project.get("file_count", len(project["files"]))
    if data.get("attachments"):
        core["attachments"] = [{k: v for k, v in a.items() if k != "excerpt"} for a in data["attachments"]]

    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

    # Pathological escape-heavy requests can exceed the wire budget by themselves.
    if not fits(encode(core)):
        text = str(latest.get("content", ""))
        for size in (4000, 2000, 1000, 500, 200):
            core["conversation"] = [{**latest, "content": text[:size] + "…" + text[-size:]}]
            if fits(encode(core)):
                break

    def include(key, value):
        if fits(encode({**core, key: value})):
            core[key] = value
            return True
        return False

    for key in ("execution_policy", "receipts", "task_plan", "drafts"):
        if key in data:
            include(key, data[key])
    # Prefer nearby dialogue. Never split a turn or substitute a JSON preview.
    for turn in reversed(turns[:index]):
        if not include("conversation", [turn, *core["conversation"]]):
            break
    for key in ("project", "attachments", "memory_card", "capability_domains", "capability_catalog"):
        if key in data:
            include(key, data[key])
    return encode(core)


def _scope_conflict(recorded: Any, incoming: tuple[str, str]) -> bool:
    """True when ``incoming`` may not reuse a session recorded under ``recorded``.

    A creator request without ``project_id`` is the project-list view: it makes
    no project claim, so it may continue a project session (memory and cards
    stay project-agnostic). A request naming a different project, or crossing
    the global/creator boundary, must never reuse the old session.
    """
    if not isinstance(recorded, (list, tuple)) or len(recorded) != 2:
        # An unreadable recorded scope cannot be proven safe: fail closed.
        return True
    recorded_kind, recorded_project = str(recorded[0]), str(recorded[1] or '')
    incoming_kind, incoming_project = incoming
    if recorded_kind != incoming_kind:
        # A session started on the project-less creator index has no bound
        # project, so continuing it without a route context (global assistant)
        # cannot leak another project's memory or approvals.
        if recorded_kind == 'creator' and not recorded_project and incoming_kind == 'global':
            return False
        return True
    if recorded_kind != 'creator':
        return False
    if not incoming_project:
        return False
    return incoming_project != recorded_project


def _creator_project_card(store: Any, owner: str, project_id: str) -> dict | None:
    """Creator 状态卡：定向信息先于任何工程读取工具注入上下文。

    有 project_id 时给当前工程的 revision / 文件清单 / 内容计数（与
    内容总览同口径）；没有时给最近工程列表，列表页对话不再需要先调
    creator_project_list 才知道有哪些工程。
    """
    if store is None:
        return None
    if not project_id:
        try:
            listed = store.list(owner).get("projects") or []
        except (KeyError, ValueError, PermissionError):
            return None
        return {"projects": [{"id": item.get("id"), "name": item.get("name"),
                              "revision": item.get("revision"),
                              "file_count": item.get("file_count")} for item in listed[:10]]}
    try:
        project = store.read(owner, project_id)["project"]
    except (KeyError, ValueError, PermissionError):
        return {
            "error": "project not accessible",
            "error_code": "creator_project_not_accessible",
            "project_id": project_id,
        }
    files = project.get("files") or {}
    chapters = scenes = npcs = 0
    npc_ids: set[str] = set()
    for path, raw in files.items():
        if path.endswith("adventure.json"):
            try:
                adventure = json.loads(raw)
                chapters += len(adventure.get("chapters") or [])
                scenes += sum(1 for node in (adventure.get("nodes") or [])
                              if not node.get("type") or node.get("type") in ("scene", "encounter"))
                npcs += sum(1 for node in (adventure.get("nodes") or [])
                            if node.get("type") == "npc")
            except (TypeError, ValueError):
                pass
        if path.startswith("manuscript/") and path.lower().endswith(".md"):
            # Manuscript projects keep prose only; count the structure the
            # parser will produce, so the author and the agent are not told the
            # project is empty right after a chapter was written.
            for line in str(raw).splitlines():
                stripped = line.strip()
                if stripped.startswith("### "):
                    scenes += 1
                elif stripped.startswith("## "):
                    chapters += 1
                elif stripped.startswith("@npc "):
                    npc_ids.add(stripped[5:].strip())
        if re.search(r"(^|/)content/npcs/[^/]+\.json$", path):
            npcs += 1
    npcs += len(npc_ids)
    listing = sorted(files)
    return {"id": project.get("id"), "name": project.get("name"),
            "revision": project.get("revision"), "file_count": len(files),
            "files": [{"path": path, "chars": len(files[path])} for path in listing[:60]],
            "files_omitted": max(0, len(files) - 60),
            "counts": {"chapters": chapters, "scenes": scenes, "npcs": npcs},
            "note": "状态卡来自服务端实时读盘；读正文仍用工程读取工具按范围取。"}


def _bounded_observation(result: Any, *, limit: int = 12000) -> str:
    """序列化工具观察且**始终返回合法 JSON**。

    旧的 ``json.dumps(...)[:6000]`` 会把超长观察拦腰截断：历史里留下的
    半截 JSON 无法被解析（模型与测试都受损），也无法被历史裁剪的 JSON
    豁免逻辑保护。这里通过收缩列表与长字符串把体积压进限额，结构完整。
    """

    text = json.dumps(result, ensure_ascii=False)
    if len(text) <= limit:
        return text

    # 类型感知收缩（review 第二轮 P1-3）：分页元数据与条目名永远保留；
    # 只有在必须减少条目数时才显式标注 returned_count / omitted_count /
    # next_offset，绝不留下「5 条却 has_more=false、total=20」的假象。
    identify_keys = ("name", "id", "label")

    def shrink_strings(node: Any, cap: int) -> Any:
        if isinstance(node, dict):
            return {key: shrink_strings(item, cap) for key, item in node.items()}
        if isinstance(node, list):
            return [shrink_strings(item, cap) for item in node]
        if isinstance(node, str) and len(node) > cap:
            return node[:cap] + "…"
        return node

    shrunk = shrink_strings(result, 600)
    text = json.dumps(shrunk, ensure_ascii=False)
    if len(text) <= limit:
        return text
    for cap in (300, 120, 60):
        shrunk = shrink_strings(shrunk, cap)
        text = json.dumps(shrunk, ensure_ascii=False)
        if len(text) <= limit:
            return text

    # 仍超限：减少条目数，但保留全部条目名并标注截断计量。
    if isinstance(shrunk, dict):
        items_key = next((k for k in ("capabilities", "items", "results", "entries")
                          if isinstance(shrunk.get(k), list)), None)
        if items_key:
            items = shrunk[items_key]
            original_count = len(items)
            names = [item.get("name") or item.get("id") if isinstance(item, dict)
                     else str(item) for item in items]
            kept_items = []
            for item in items:
                if isinstance(item, dict):
                    kept_items.append({key: item[key] for key in item
                                       if key in identify_keys})
            budget_left = max(300, limit - len(json.dumps(
                {k: v for k, v in shrunk.items() if k != items_key},
                ensure_ascii=False)) - 300)
            while kept_items and len(json.dumps(kept_items, ensure_ascii=False)) > budget_left:
                kept_items = kept_items[:max(1, len(kept_items) // 2)]
            shrunk = {**shrunk, items_key: kept_items,
                      "returned_count": len(kept_items),
                      "omitted_count": original_count - len(kept_items),
                      "item_names": names}
            if "offset" in shrunk:
                shrunk["next_offset"] = int(shrunk.get("offset") or 0) + original_count
            text = json.dumps(shrunk, ensure_ascii=False)
            if len(text) <= limit:
                return text

    # describe_capability 专用路径（review 第三轮 P2-3）：大参数 schema
    # 不能退化成「只剩键名」的假成功——保留参数名 / 类型 / required /
    # enum，并显式标注 schema_truncated 与再次获取方式。
    if isinstance(shrunk, dict) and isinstance(shrunk.get("parameters"), dict):
        parameters = shrunk["parameters"]
        props = parameters.get("properties")
        required = parameters.get("required") or []
        if isinstance(props, dict):
            summary = {
                prop: {
                    "type": (spec or {}).get("type") if isinstance(spec, dict) else None,
                    "enum": (spec or {}).get("enum") if isinstance(spec, dict) else None,
                    "required": prop in required,
                }
                for prop, spec in props.items()
            }
            compact_params = {
                "type": parameters.get("type") or "object",
                "required": required,
                "properties": summary,
                "schema_truncated": True,
            }
            shrunk = {**shrunk, "parameters": compact_params}
            text = json.dumps(shrunk, ensure_ascii=False)
            if len(text) <= limit:
                return text
    keys = list(shrunk) if isinstance(shrunk, dict) else []
    return json.dumps({"truncated": True, "keys": keys}, ensure_ascii=False)[:limit]


__all__ = [
    "MEMORY_BOOTSTRAP",
    "MEMORY_LIMIT",
    "MEMORY_RECENT",
    "_bounded_conversation",
    "_bounded_observation",
    "_creator_project_card",
    "_memory_conversation",
    "_memory_turn",
    "_merge_memory",
    "_scope_conflict",
    "_session_scope",
]
