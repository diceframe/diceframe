"""AI 助手:项目文档摘要 + 实例插件列表,流式新手引导。"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from aiohttp import web

from src.engine.language import normalize_language
from src.localization.policy import display_language
from src.localization.messages import t
from src.llm.client import OutputTruncatedError, length_retry_budgets
from src.runtime_diagnostics import assistant_runtime_log_context
import src.webui.assistant_knowledge as assistant_knowledge
from src.webui.services.assistant_agent_contracts import (
    _LOG_QUERY_MARKERS,
    wants_runtime_log_context as _wants_runtime_log_context,
)

logger = logging.getLogger("trpg")
PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"
_MAX_HISTORY_MESSAGES = 12
_MAX_HISTORY_CHARS = 12_000
_MAX_PLUGIN_CONTEXT_CHARS = 4_000
_MAX_PLUGIN_CONTEXT_ITEMS = 20
_PLUGIN_QUERY_MARKERS = (
    "插件", "扩展", "工具", "主题", "内容包", "隧道",
    "plugin", "extension", "tool", "theme", "content pack", "tunnel",
)


@dataclass(frozen=True)
class AssistantDependencies:
    list_plugins: Callable[[], dict[str, Any]]
    llm_configuration_error: Callable[[str], dict[str, Any] | None]
    llm_client: Any | None
    data_dir: Path
    text_gen_max_tokens: int


def _offline_configuration_answer(question: str, language: str) -> str:
    """Return a deterministic setup guide when no LLM is available.

    The assistant entry point is visible before a new user has configured a
    provider, so the first-use path must not depend on the very API it teaches
    them to configure.
    """
    lang = normalize_language(language)
    normalized = re.sub(r"\s+", "", (question or "").lower())
    keywords = {
        "en": ("model", "endpoint"),
        "de": ("modell", "schlüssel", "endpoint", "einrichten", "konfigurieren"),
        "ja": ("モデル", "設定", "キー"),
        "ru": ("ключ", "модел", "настро"),
        "zh-CN": ("模型", "接口", "密钥", "接入", "配置"),
    }
    if any(word in normalized for word in ("api", "key", *keywords.get(lang, ()))):
        return t("webui.services.assistant.offline_setup", lang)
    return t("webui.services.assistant.offline_intro", lang)


def _clean_text(value: Any, limit: int) -> str:
    return str(value or "").replace("\x00", "").strip()[:limit]


async def offline_answer(messages, language, emit):
    await emit("delta", {"delta": _offline_configuration_answer(messages[-1]["content"], language)})
    await emit("navigate", {"route": "settings", "query": {"section": "api"}})


async def agent_knowledge(question, language):
    result = await assistant_knowledge.search_knowledge(question, language, current_version_only=True)
    return {"context": result.context, "sources": list(result.sources)}


def _plugin_context(
    dependencies: AssistantDependencies,
    query: str | None,
    language: str,
) -> str:
    plugins = dependencies.list_plugins().get("plugins", []) or []
    normalized_query = _clean_text(query, 8000).lower() if query is not None else ""
    wants_plugin_context = query is None or any(marker in normalized_query for marker in _PLUGIN_QUERY_MARKERS)
    matched: list[dict[str, Any]] = []
    if query is not None:
        for plugin in plugins:
            if not isinstance(plugin, dict):
                continue
            identifiers = (
                _clean_text(plugin.get("id"), 80).lower(),
                _clean_text(plugin.get("name"), 120).lower(),
            )
            if any(identifier and identifier in normalized_query for identifier in identifiers):
                matched.append(plugin)
    selected = matched or (plugins if wants_plugin_context else [])
    plugin_lines = "\n".join(
        "- id={id}; name={name}; version={version}; type={plugin_type}; enabled={enabled}; "
        "running={running}; description={description}".format(
            id=_clean_text(plugin.get("id"), 80),
            name=_clean_text(plugin.get("name"), 120),
            version=_clean_text(plugin.get("version"), 40),
            plugin_type=_clean_text(plugin.get("plugin_type"), 40),
            enabled=bool(plugin.get("enabled")),
            running=bool(plugin.get("running")),
            description=_clean_text(plugin.get("description"), 300),
        )
        for plugin in selected[:_MAX_PLUGIN_CONTEXT_ITEMS]
        if isinstance(plugin, dict)
    )
    if plugin_lines:
        return plugin_lines[:_MAX_PLUGIN_CONTEXT_CHARS]
    if query is not None:
        return t("webui.services.assistant.plugins_omitted", language)
    return t("webui.services.assistant.no_plugins", language)


def _system_prompt(
    dependencies: AssistantDependencies,
    language: str,
    knowledge: str = "",
    *,
    query: str | None = None,
    runtime_logs: str = "",
    runtime_log_files: int = 0,
) -> str:
    norm_lang = display_language(normalize_language(language))
    lang = "zh" if norm_lang == "zh-CN" else norm_lang
    from src.content.prompt_overrides import resolve_prompt_text
    filename = f"assistant_system_{lang}.md"
    base = resolve_prompt_text(PROMPTS_DIR, filename)
    if base is None and norm_lang != "en":
        filename = "assistant_system_en.md"
        base = resolve_prompt_text(PROMPTS_DIR, filename)
    if base is None:
        raise FileNotFoundError(PROMPTS_DIR / filename)
    if norm_lang == "pt-BR":
        base = base.replace("- Answer in English.", "- Answer in natural Brazilian Portuguese.")
    documents = knowledge or t("webui.services.assistant.no_documents", norm_lang)
    docs_title = t("webui.services.assistant.documents", norm_lang)
    plugins_title = t("webui.services.assistant.plugins", norm_lang)
    plugins_text = _plugin_context(dependencies, query, norm_lang)
    prompt = (
        f"{base}\n\n## {docs_title}\n{documents}"
        f"\n\n## {plugins_title}\n<plugin-data>\n{plugins_text}\n</plugin-data>"
    )
    if runtime_logs:
        guidance = t("webui.services.assistant.log_guidance", norm_lang, count=runtime_log_files)
        prompt += f"\n\n## {guidance}\n<runtime-log-data>\n{runtime_logs}\n</runtime-log-data>"
    return prompt


def _build_user_message(messages: list[dict[str, Any]], language: str = "zh-CN") -> str:
    """call_stream 只支持单 user_message,把对话历史拼进去。"""
    if not messages:
        return ""
    trimmed: list[dict[str, Any]] = []
    used_chars = 0
    for message in reversed(messages[-_MAX_HISTORY_MESSAGES:]):
        content = _clean_text(message.get("content"), _MAX_HISTORY_CHARS)
        remaining = _MAX_HISTORY_CHARS - used_chars
        if remaining <= 0:
            break
        if len(content) > remaining:
            content = content[-remaining:]
        trimmed.append({"role": message.get("role"), "content": content})
        used_chars += len(content)
    trimmed.reverse()
    history = []
    for m in trimmed[:-1]:
        who = (
            t("webui.services.assistant.user", language) if m.get("role") == "user"
            else t("webui.services.assistant.assistant", language)
        )
        history.append(f"{who}: {m.get('content', '')}")
    latest = trimmed[-1].get("content", "") if trimmed else ""
    if history:
        title = t("webui.services.assistant.history", language)
        question = t("webui.services.assistant.latest", language)
        return f"{title}:\n" + "\n".join(history) + f"\n\n{question}: {latest}"
    return latest


async def chat_stream(
    dependencies: AssistantDependencies,
    response: web.StreamResponse,
    messages: list[dict[str, Any]],
    language: str,
) -> None:
    """流式推送助手回答到 SSE response。"""
    latest_question = _clean_text(messages[-1].get("content") if messages else "", 8000)
    if error := dependencies.llm_configuration_error(language):
        answer = _offline_configuration_answer(latest_question, language)
        sources = [{
            "source": t("webui.services.assistant.guide", language),
            "heading": t("webui.services.assistant.settings", language),
        }]
        sources_payload = json.dumps({"sources": sources}, ensure_ascii=False)
        answer_payload = json.dumps({"delta": answer}, ensure_ascii=False)
        await response.write(f"event: sources\ndata: {sources_payload}\n\n".encode())
        await response.write(f"data: {answer_payload}\n\n".encode())
        await response.write(b"event: done\ndata: complete\n\n")
        return

    knowledge = await assistant_knowledge.search_knowledge(latest_question, language)
    runtime_logs = ""
    runtime_log_files = 0
    if _wants_runtime_log_context(latest_question):
        runtime_logs, runtime_log_files = assistant_runtime_log_context(
            dependencies.data_dir
        )
        if not runtime_logs:
            runtime_logs = t("webui.services.assistant.no_logs", language)
    system = _system_prompt(
        dependencies,
        language,
        knowledge.context,
        query=latest_question,
        runtime_logs=runtime_logs,
        runtime_log_files=runtime_log_files,
    )
    user_message = _build_user_message(messages, language)

    sources = list(knowledge.sources)
    if runtime_log_files:
        sources.append({
            "source": t("webui.services.assistant.logs", language),
            "heading": t("webui.services.assistant.recent_logs", language, count=runtime_log_files),
        })
    if sources:
        payload = json.dumps({"sources": sources}, ensure_ascii=False)
        await response.write(f"event: sources\ndata: {payload}\n\n".encode())

    async def on_delta(text: str) -> None:
        payload = json.dumps({"delta": text}, ensure_ascii=False)
        await response.write(f"data: {payload}\n\n".encode())

    # 思考模型可能把输出预算烧在推理上导致 finish_reason=length（正文被截断）。
    # 截断时先发 reset 让前端清空已显示内容，再放大 max_tokens 重试；budgets
    # 按 length_retry_budgets 逐步放大（2x/4x）。全部预算耗尽才视为失败。
    budgets = length_retry_budgets(
        max(1, int(dependencies.text_gen_max_tokens))
    )
    try:
        if dependencies.llm_client is None:
            raise RuntimeError("LLM client is not initialized")
        for budget in budgets:
            try:
                await dependencies.llm_client.call_stream(
                    system,
                    user_message,
                    temperature=0.6,
                    max_tokens=budget,
                    on_delta=on_delta,
                )
                await response.write(b"event: done\ndata: complete\n\n")
                return
            except OutputTruncatedError:
                if budget == budgets[-1]:
                    raise
                reset_payload = json.dumps({"reset": True}, ensure_ascii=False)
                await response.write(f"event: reset\ndata: {reset_payload}\n\n".encode())
                await asyncio.sleep(1)
    except asyncio.CancelledError:
        raise
    except (ConnectionResetError, BrokenPipeError):
        logger.debug("助手客户端已断开")
    except Exception:
        logger.exception("助手流式调用失败")
        message = t("webui.services.assistant.failed", language)
        payload = json.dumps(
            {"code": "ASSISTANT_FAILED", "error_code": "ASSISTANT_FAILED", "error": message},
            ensure_ascii=False,
        )
        await response.write(f"event: error\ndata: {payload}\n\n".encode())
