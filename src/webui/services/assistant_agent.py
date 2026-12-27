"""Owner-scoped agent orchestration; tools retain domain authority.

Model output is a candidate step, never an authorization. Mutations use a
server-held, expiring plan and a durable receipt. Interrupted writes are marked
uncertain instead of being blindly repeated after a restart.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
import time
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from src.application_actions import ActionRegistry, visible_domain
from src.application_action_execution import ActionExecutionContext, ActionExecutionStopped
from src.assistant_agent_limits import DEFAULT_RUN_STEPS, DEFAULT_TASK_MAX_TOKENS
from src.localization.messages import t
from src.tool_arguments import validate_arguments
from src.webui.services.assistant_agent_contracts import (
    AgentTool,
    _digest,
    coded_error,
    safe_data,
    wants_runtime_log_context,
)
from src.webui.services.assistant_task_checkpoint import (
    begin_task,
    build_failure_diagnostics,
    enforce_creator_project_scope,
    evaluate_current_project,
    invalidate_attachment_cursors,
    record_project_observation,
    record_read,
    record_write,
    scoped_creator_project_id,
)
from src.webui.services.assistant_task_coordinator import (
    append_steering_to_history,
    append_tool_return_to_history,
    attach_session_document,
    build_agent_system_prompt,
    build_discovery_tools,
    build_paused_turn,
    clear_stale_steering,
    detached_on_disconnect,
    drain_task_steering,
    has_queued_steering,
    enqueue_steering_message,
    format_budget_reached_message,
    read_session_attachment,
    reconcile_paused_turn_on_load,
    remaining_step_budget,
    stamp_session_event,
    supports_v2_creator_resume,
    validate_paused_turn_for_resume,
    validate_task_plan_args,
)
from src.webui.services.assistant_agent_memory import (
    MEMORY_BOOTSTRAP,
    MEMORY_LIMIT,
    MEMORY_RECENT,
    _bounded_conversation,
    _bounded_observation,
    _creator_project_card,
    _memory_conversation as _memory_conversation_impl,
    _memory_turn,
    _merge_memory,
    _scope_conflict,
    _session_scope,
)
from src.webui.services.assistant_authorization import current_authorization, make_authorization, permits
from src.webui.services.assistant_action_plans import prepare_action, signed_plan, stored_assessment
from src.webui.services.assistant_agent_batch import (
    build_batch_proposal,
    emit_confirm_summary,
    execute_batch_plan,
)
from src.webui.services.assistant_creator_reads import (
    CREATOR_GUIDANCE, CREATOR_LOOKUPS, CREATOR_WRITE_TOOLS, INDEX_TOOLS, READ_TOOLS, REPEAT_HINT, STALL_AFTER_REPEATS,
    CreatorReadProgress, creator_receipt_observation, creator_write_observation,
)

usage_logger = logging.getLogger('trpg.llm_usage')
logger = logging.getLogger("trpg")


_CREATOR_CORE_APP_TOOLS = frozenset({
    'navigate', 'read_catalog', 'read_content', 'draft_content',
    'save_content', 'generate_image', 'diagnose_runtime',
})


def _initial_loaded_tools(registry_tools: Any, route: str | None, active_domains: set[str]) -> set[str]:
    """Select default preloaded tool names for a route without bloating creator token budget."""
    tools = list(registry_tools)
    if route == 'creator':
        loaded = {
            tool.name for tool in tools
            if tool.domain == 'application' and tool.name in _CREATOR_CORE_APP_TOOLS
        }
    else:
        loaded = {tool.name for tool in tools if tool.domain == 'application'}
    loaded.update(tool.name for tool in tools if tool.domain in active_domains)
    loaded.update({'search_capabilities', 'describe_capability', 'update_task_plan'})
    return loaded
def _memory_conversation(session_memory: list) -> tuple[list, dict | None]:
    """Delegate to ``assistant_agent_memory`` while honoring ``MEMORY_RECENT`` overrides."""
    return _memory_conversation_impl(session_memory, recent=MEMORY_RECENT)


@dataclass(frozen=True)
class AgentDependencies:
    llm_client: Callable[[], Any]
    configuration_error: Callable[[str], Any]
    tools: tuple[AgentTool, ...]
    storage_dir: Path
    answer: Callable | None = None
    knowledge: Callable | None = None
    review_content: Callable | None = None
    max_tokens: int = 4096
    clock: Callable[[], float] = time.time
    registry: ActionRegistry | None = None
    task_max_tokens: int = DEFAULT_TASK_MAX_TOKENS
    # Creator 工程状态卡的数据源；测试与轻量部署可缺省。
    creator_projects: Any = None
    # 本会话可见的规则域。返回空集 = 当前页面对局解析不到规则；None = 调用方
    # 不启用作用域（既有测试与轻量部署保持原行为）。
    ruleset_scope: Callable[[str, dict], frozenset[str]] | None = None
    # 可选轻量模型客户端，用于历史折叠摘要与确认后简要总结，降低主模型消耗。
    fold_llm_client: Callable[[], Any] | None = None


@dataclass
class _Session:
    data: dict
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    model_task: asyncio.Task | None = None
    queued_steering: list[str] = field(default_factory=list)


class AgentExecutionStopped(Exception):
    """A completed or uncertain dispatch must be reconciled before more writes."""


def _failure_message(response: dict, tool: str, language: str) -> str:
    if response.get("recovery_required"):
        return t("webui.services.assistant_agent.outcome_uncertain", language, tool=tool)
    if (response.get("pending") or {}).get("resumable"):
        return t("webui.services.assistant_agent.execution_interrupted", language)
    result = response.get("result") or {}
    errors = result.get("errors")
    cause = result.get("error") or (errors[0] if isinstance(errors, list) and errors else None)
    if not isinstance(cause, str) or not cause.strip():
        cause = result.get("error_code") or t("webui.services.assistant_agent.check_details", language)
    return t("webui.services.assistant_agent.execution_failed", language, tool=tool, reason=str(cause)[:400])


class CreatorReadStalled(Exception):
    """Repeated identical Creator reads did not make progress."""


async def _invoke(callback, *args):
    result = callback(*args)
    return await result if inspect.isawaitable(result) else result


class AgentRuntime:
    MAX_STEPS = DEFAULT_RUN_STEPS
    SESSION_TTL = 86400
    APPROVAL_TTL = 900
    EXECUTION_TTL = 900

    def __init__(self, deps: AgentDependencies):
        self.deps = deps
        tools = deps.tools
        if deps.knowledge:
            from src.webui.services.assistant_agent_knowledge import documentation_tool
            knowledge_tool = documentation_tool(deps.knowledge)
            if deps.registry is None or deps.registry.get(knowledge_tool.name) is None:
                tools += (knowledge_tool,)
        self.registry = deps.registry if deps.registry is not None else ActionRegistry()
        for tool in tools:
            self.registry.register(tool)
        self.sessions: dict[str, _Session] = {}
        self.executions: set[asyncio.Task] = set()

    @property
    def tools(self):
        return {tool.name: tool for tool in self.registry.values()}

    def capabilities(self, owner: str, query: str = '', domain: str = '', offset: int = 0,
                     *, game_key: str = '') -> dict:
        if not isinstance(owner, str) or not owner:
            raise PermissionError('Owner session required')
        self.registry.refresh_sources()
        scope = self._ruleset_scope(owner, {'game_key': game_key})
        return self.registry.search(query, domain, offset=offset, visible_domains=scope)

    def _ruleset_scope(self, owner: str, context: dict) -> frozenset[str]:
        """Which ruleset domains this session may see, resolved server-side.

        The page context only *names* a game; membership is proven here.  A
        failed lookup or an unresolvable runtime yields the empty set — never
        "no scope", which would mean "show every rule's tools".
        """

        resolve = self.deps.ruleset_scope
        if resolve is None:
            return frozenset()
        try:
            return frozenset(resolve(owner, context if isinstance(context, dict) else {}))
        except Exception:  # noqa: BLE001 - 解析失败等于没有规则能力，绝不放大可见面
            return frozenset()

    def authorize(self, owner, session_id='', mode='suggest', scope=None, domains=None, max_steps=32):
        session = self._session(owner, session_id)
        if session.lock.locked():
            raise coded_error(ValueError, "AGENT_SESSION_BUSY", 'Wait for the current operation before changing authorization')
        grant = make_authorization(mode, {} if scope is None else scope,
                                   [] if domains is None else domains, max_steps, self.deps.clock())
        known = {tool.domain for tool in self.registry.values()}
        if grant and set(grant['domains']) - known:
            raise ValueError('Unknown authorization domain')
        session.data.update(authorization=grant, updated_at=self.deps.clock())
        self._write(session)
        return {'ok': True, 'session_id': session.data['session_id'], 'authorization': deepcopy(grant)}

    def steer(self, owner: str, session_id: str, text: str) -> dict:
        """Persist a task-bound, sequenced user follow-up; reject explicitly when closed."""
        session = self._session(owner, session_id)
        result, mutated = enqueue_steering_message(
            session.data, text, is_locked=session.lock.locked(), clock_now=self.deps.clock(),
        )
        if mutated:
            self._write(session)
        return result

    def cancel(self, owner, session_id):
        session = self._session(owner, session_id)
        session.stop.set()
        session.queued_steering.clear()
        clear_stale_steering(session.data)
        session.data['authorization'] = None
        session.data['task'] = {**session.data.get('task', {}), 'status': 'cancelled'}
        if session.model_task and not session.model_task.done() and session.data['status'] != 'executing':
            session.model_task.cancel()
        self._discard_unstarted_plan(session)
        session.data['updated_at'] = self.deps.clock()
        self._write(session)
        return {'ok': True, 'cancelled': True, 'status': session.data['status']}

    def _discard_unstarted_plan(self, session: _Session) -> None:
        """Cancellation may remove only a plan that has not entered dispatch."""
        pending = session.data.get('pending')
        if (session.data['status'] == 'approval_required' and pending
                and not pending.get('recovery_required')):
            session.data.update(pending=None, status='cancelled')
            session.data.pop('paused_turn', None)

    async def close(self) -> None:
        if not self.executions:
            return
        _done, pending = await asyncio.wait(tuple(self.executions), timeout=30)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    def _execution_done(self, task) -> None:
        self.executions.discard(task)
        if not task.cancelled():
            # Retrieve the exception even if the browser stopped waiting.
            task.exception()

    def _write(self, session: _Session) -> None:
        directory = self.deps.storage_dir
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{session.data['session_id']}.json"
        temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(session.data, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def _session(self, owner: str, session_id: str = "", *,
                 scope: tuple[str, str] | None = None) -> _Session:
        if not isinstance(owner, str) or not owner:
            raise PermissionError("Owner session required")
        if not isinstance(session_id, str) or (session_id and not re.fullmatch(r"[a-f0-9]{32}", session_id)):
            raise coded_error(ValueError, "AGENT_SESSION_EXPIRED", "Invalid agent session")
        if not session_id:
            # Bound live memory; durable files are only loaded by an exact ID.
            for key, value in list(self.sessions.items()):
                if not value.lock.locked() and value.data["updated_at"] + self.SESSION_TTL < self.deps.clock():
                    self.sessions.pop(key)
            if len(self.sessions) >= 128:
                raise coded_error(ValueError, "AGENT_TOO_MANY_SESSIONS", "Too many active agent sessions; try again later")
            session_id = uuid.uuid4().hex
            session = _Session({"schema": 1, "session_id": session_id, "owner": _digest(owner),
                "scope": list(scope) if scope is not None else None,
                "updated_at": self.deps.clock(), "pending": None, "drafts": {}, "receipts": [], "status": "idle"})
            self._write(session)
            self.sessions[session_id] = session
        elif session_id not in self.sessions:
            path = self.deps.storage_dir / f"{session_id}.json"
            if not path.is_file():
                raise coded_error(ValueError, "AGENT_SESSION_EXPIRED", "Agent session expired or does not exist")
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema") != 1 or data.get("session_id") != session_id:
                raise coded_error(ValueError, "AGENT_SESSION_EXPIRED", "Unsupported agent session")
            if data.get("owner") != _digest(owner):
                raise coded_error(PermissionError, "AGENT_SESSION_OWNER_MISMATCH", "Agent session belongs to another owner session")
            if data.get("updated_at", 0) + self.SESSION_TTL < self.deps.clock():
                raise coded_error(ValueError, "AGENT_SESSION_EXPIRED", "Agent session expired")
            # A process died between dispatch and recording the result. Do not
            # retry an operation that may already have created a resource.
            if data.get("status") == "executing":
                pending = data.get('pending') or {}
                action = self.registry.get(pending.get('tool', ''))
                if action is not None and action.resumable and 'prepared' in pending:
                    data['status'] = 'paused'
                    pending.update(resumable=True, execution_status='interrupted')
                    if data.get('task'):
                        data['task']['status'] = 'paused'
                else:
                    data["status"] = "recovery_required"
                    if pending:
                        pending["recovery_required"] = True
            elif data.get("status") == "running":
                data["status"] = "interrupted"
                if data.get('task'):
                    data['task']['status'] = 'interrupted'
            reconcile_paused_turn_on_load(data)
            self.sessions[session_id] = _Session(data)
        session = self.sessions[session_id]
        if session.data.get("owner") != _digest(owner):
            raise coded_error(PermissionError, "AGENT_SESSION_OWNER_MISMATCH", "Agent session belongs to another owner session")
        if session.data["updated_at"] + self.SESSION_TTL < self.deps.clock():
            raise coded_error(ValueError, "AGENT_SESSION_EXPIRED", "Agent session expired")
        self._bind_scope(session, scope)
        return session

    def _bind_scope(self, session: _Session, scope: tuple[str, str] | None) -> None:
        """Record a session's scope and refuse silent cross-scope reuse.

        Sessions opened by owner UI paths (plan/authorize/attach) carry no page
        context, so they adopt the scope of their first scoped run after the
        owner check has already passed. Once recorded, a conflicting request
        fails closed rather than replaying another project's memory/approval.
        """
        if scope is None:
            return
        recorded = session.data.get('scope')
        if recorded is None:
            session.data['scope'] = list(scope)
            return
        if _scope_conflict(recorded, scope):
            raise coded_error(PermissionError, "AGENT_SESSION_SCOPE_MISMATCH", "Agent session belongs to another project scope")

    def snapshot(self, owner: str, session_id: str) -> dict:
        data = self._session(owner, session_id).data
        return deepcopy({"ok": True, **{key: data[key] for key in ("session_id", "pending", "drafts", "receipts", "status")},
                         'memory': data.get('memory') or [],
                         'task_plan': data.get('task_plan'),
                         'attachments': [{'id': a['id'], 'name': a['name'], 'chars': a['chars'],
                                          'version': int(a.get('version') or 1), 'sha256': a.get('sha256', '')}
                                         for a in data.get('attachments') or []],
                         'authorization': current_authorization(data, self.deps.clock()), 'task': data.get('task'),
                         'last_event_seq': int(data.get('event_seq') or 0),
                         'recent_events': data.get('event_log') or []})

    ATTACHMENT_MAX_FILES = 4
    ATTACHMENT_MAX_CHARS = 400_000

    def attach(self, owner: str, session_id: str, name: str, text: str) -> dict:
        """把一个文本文档存进会话；模型经 read_attachment 分页读取。"""
        clean_name = str(name or '').strip()[:120] or 'attachment.txt'
        content = str(text or '')
        session = self._session(owner, session_id)
        if session.lock.locked():
            raise coded_error(ValueError, "AGENT_SESSION_BUSY", 'Wait for the current operation before uploading attachments')
        result = attach_session_document(
            session.data, clean_name, content,
            max_files=self.ATTACHMENT_MAX_FILES,
            max_chars=self.ATTACHMENT_MAX_CHARS,
            clock_now=self.deps.clock(),
        )
        self._write(session)
        return result

    async def plan(self, owner: str, tool_name: str, arguments: dict, session_id: str = '') -> dict:
        """Deterministic owner UI candidates use the same delayed approval path."""
        if tool_name not in {'undo_content_operation', 'restore_content_operation', 'set_game_lorebooks',
                             'set_lorebook_enabled', 'set_lorebook_entries_enabled',
                             'archive_lorebook_entries', 'archive_lorebook'}:
            raise ValueError('This tool cannot be planned by the content management UI')
        tool = self.tools.get(tool_name)
        if tool is None or not tool.mutation:
            raise ValueError('Content management capability unavailable')
        args = validate_arguments(arguments, tool.schema)
        session = self._session(owner, session_id)
        if session.lock.locked(): raise coded_error(ValueError, "AGENT_SESSION_BUSY", 'Agent session is busy')
        async with session.lock:
            if session.data.get('pending'): raise coded_error(ValueError, "AGENT_PENDING_APPROVAL", 'Review or cancel the pending plan first')
            approval = self._proposal(session, tool, args, owner)
            return {'ok': True, 'session_id': session.data['session_id'], 'approval': approval}

    def _proposal(self, session: _Session, tool: AgentTool, args: dict, owner: str, *, write: bool = True) -> dict:
        prepared = prepare_action(tool, args, owner)
        guard = prepared.guard if prepared is not None else tool.guard(args, owner) if tool.guard else None
        preview = prepared.preview if prepared is not None else tool.preview(args, owner) if tool.preview else None
        if tool.uses_draft:
            preview = session.data["drafts"].get(args["draft_id"])
            if not preview or preview.get("blockers") or preview.get("ok") is not True:
                raise ValueError("Draft must pass review before saving")
            guard = preview["plan_digest"]
            preview = deepcopy(preview)
            preview["target_name"] = " / ".join(item["name"] for item in preview["draft"]["items"])
        plan = {"approval_id": uuid.uuid4().hex, "tool": tool.name, "label": tool.label,
                "arguments": deepcopy(args), "expires_at": self.deps.clock() + self.APPROVAL_TTL,
                "guard": guard, 'contract_digest': tool.contract_digest}
        if preview:
            plan["preview"] = deepcopy(preview)
        if prepared is not None:
            plan['prepared'] = deepcopy(prepared.payload)
            plan['assessment'] = prepared.assessment.to_dict()
        plan["plan_digest"] = _digest({**plan, "session_id": session.data["session_id"], "owner": session.data["owner"]})
        session.data.update(pending=plan, status="approval_required")
        if write:
            self._write(session)
        return deepcopy(plan)

    def _proposal_batch(self, session: _Session, items: list[tuple[AgentTool, dict]], owner: str, language: str, *, write: bool = True) -> dict:
        return build_batch_proposal(self, session, items, owner, language, write=write)

    async def run(self, owner: str, messages: list[dict], language: str, context: dict,
                  session_id: str, emit: Callable) -> None:
        self.registry.refresh_sources()
        session = self._session(owner, session_id, scope=_session_scope(context))
        if session.lock.locked():
            raise coded_error(ValueError, "AGENT_SESSION_BUSY", "Agent is already working in this session")
        async with session.lock:
            # 服务端会话记忆：先并入本轮用户消息，再由记忆构建模型上下文；
            # 全部 delta 汇入 transcript，结束时把本轮问答落进会话文件。
            memory = session.data.setdefault('memory', [])
            context = dict(context)
            continuing = context.pop("task_action", None) == "continue"
            if continuing and (session.data.get("task") or {}).get("status") != "budget_reached":
                raise coded_error(ValueError, "AGENT_NO_PAUSED_TASK", "No budget-paused task in this session")
            goal = next((m["content"] for m in reversed(memory if continuing else messages)
                         if m.get("role") == "user"), "")
            _merge_memory(memory, messages)
            conversation, memory_card = _memory_conversation(memory)
            project_card = None
            if context.get('route') == 'creator':
                project_card = _creator_project_card(
                    self.deps.creator_projects, owner, str(context.get('project_id') or ''))
            transcript = {"text": ""}
            source_emit = detached_on_disconnect(emit)

            async def emit(event, payload):  # noqa: F811 — 有意遮蔽参数以捕获最终回复
                if event == "delta" and isinstance((payload or {}).get("delta"), str):
                    transcript["text"] += payload["delta"]
                stamped = stamp_session_event(session.data, event, payload, at=self.deps.clock())
                return await source_emit(event, stamped)

            session.stop.clear()
            await emit("session", {"session_id": session.data["session_id"]})
            await emit('authorization', {'authorization': current_authorization(session.data, self.deps.clock())})
            if session.data.get("pending"):
                await emit("approval", deepcopy(session.data["pending"]))
                await emit("delta", {"delta": "请先处理当前执行计划，再继续。" if language.startswith("zh") else "Review or cancel the pending plan before continuing."})
                return
            checkpoint, resumed = begin_task(session.data, context, continuing, goal)
            prev_task = session.data.get('task') if isinstance(session.data.get('task'), dict) else {}
            task_id = str(prev_task.get('task_id') or '') if continuing else uuid.uuid4().hex
            clear_stale_steering(session.data, keep_task_id=task_id if continuing else None)
            session.data.pop('paused_turn', None)
            session.data.update(status="running", updated_at=self.deps.clock())
            session.data['task'] = {'task_id': task_id, 'status': 'running', 'completed_steps': 0}
            self._write(session)
            try:
                if self.deps.configuration_error(language) or self.deps.llm_client() is None:
                    if self.deps.answer:
                        await self.deps.answer(messages, language, emit)
                    else:
                        await emit("delta", {"delta": "请先在设置中配置模型服务商。" if language.startswith("zh") else "Configure a model provider in Settings first."})
                    session.data['task']['status'] = 'completed'
                    await emit('task', deepcopy(session.data['task']))
                    return
                await self._run_model_segment(
                    session=session,
                    owner=owner,
                    messages=messages,
                    language=language,
                    context=context,
                    emit=emit,
                    checkpoint=checkpoint,
                    resumed=resumed,
                    conversation=conversation,
                    memory_card=memory_card,
                    project_card=project_card,
                    task_id=task_id,
                )
            except Exception:
                if session.data.get('task', {}).get('status') == 'running':
                    session.data['task']['status'] = 'failed'
                    await emit('task', deepcopy(session.data['task']))
                raise
            finally:
                session.model_task = None
                if session.stop.is_set() and session.data['status'] not in {'executing', 'recovery_required', 'paused'}:
                    session.data['status'] = 'cancelled'
                elif session.data["status"] == "running":
                    session.data["status"] = "idle"
                # 服务端记忆落账：本轮回复进记忆并持久化（失败不影响会话状态）。
                try:
                    answer = transcript["text"].strip()
                    if answer:
                        memory.append({"role": "assistant", "content": answer[:8000]})
                    del memory[:-MEMORY_LIMIT]
                except Exception:
                    logger.exception("Agent memory update failed")
                session.data["updated_at"] = self.deps.clock()
                self._write(session)

    async def _run_model_segment(
        self,
        *,
        session: _Session,
        owner: str,
        messages: list[dict],
        language: str,
        context: dict,
        emit: Callable,
        checkpoint: dict,
        resumed: dict | None,
        conversation: list,
        memory_card: dict | None,
        project_card: dict | None,
        task_id: str,
        loaded_initial: set[str] | None = None,
        message_history_json: str | None = None,
        budget_override: int | None = None,
        initial_used_tokens: int = 0,
        initial_folded_history: str = "",
        initial_applied_steering: list[str] | None = None,
        preserve_task_usage: bool = False,
    ) -> dict[str, Any]:
        """Run one bounded pydantic-ai segment (initial run or post-approval continuation)."""
        from pydantic_ai.tools import Tool
        from src.webui.services.assistant_agent_framework import (
            DeferredToolRequests, FinalAnswer, ModelRetry,
            UsageLimitExceeded, execute_agent,
        )

        memory = session.data.setdefault('memory', [])
        bound_project_id = scoped_creator_project_id(context, session.data)
        run_id = uuid.uuid4().hex
        creator_reads: dict[tuple[str, int, str], int] = {}
        creator_progress = CreatorReadProgress()
        creator_checkpoint = {'marked': False}
        system = build_agent_system_prompt(
            language, route=context.get('route'), resumed=bool(resumed), creator_guidance=CREATOR_GUIDANCE,
        )
        session_attachments = [
            {'id': a['id'], 'name': a['name'], 'chars': a['chars'],
             'version': int(a.get('version') or 1), 'sha256': a.get('sha256', ''),
             'excerpt': str(a['content'])[:600]}
            for a in (session.data.get('attachments') or [])]

        scope_domains = self._ruleset_scope(owner, context)
        initial_grant = current_authorization(session.data, self.deps.clock())
        active_domains = set((initial_grant or {}).get('domains', []))
        page_domains = {'play': {'games', 'adventures', 'recovery', 'tactical_scene'},
                        'map': {'tactical_scene', 'games'},
                        'tactical-scene': {'tactical_scene', 'games'},
                        'lorebook': {'lorebook'},
                        'worlds': {'worlds', 'lorebook'}, 'library': {'lorebook', 'worlds', 'adventures'},
                        'settings': {'settings'}, 'plugins': {'plugins'}, 'creator': {'creator'}}
        active_domains.update(page_domains.get(context.get('route'), set()))
        active_domains.update(scope_domains)
        loaded = _initial_loaded_tools(self.registry.values(), context.get('route'), active_domains)
        if loaded_initial:
            loaded.update(loaded_initial)
        if session_attachments:
            loaded.add('read_attachment')

        async def search(args, actor):
            result = self.registry.search(args.get('query', ''), args.get('domain', ''),
                                          limit=20, offset=args.get('offset', 0),
                                          visible_domains=scope_domains)
            loaded.update(item['name'] for item in result['capabilities'])
            return result

        async def describe(args, actor):
            descriptor = self.registry.describe(
                args['name'], visible_domains=scope_domains)
            loaded.add(args['name'])
            return descriptor

        async def update_task_plan(args, actor):
            plan_obj = validate_task_plan_args(args)
            session.data['task_plan'] = plan_obj
            self._write(session)
            return {'ok': True, 'plan': plan_obj}

        def read_attachment(args, _owner):
            return read_session_attachment(session.data, checkpoint, args)

        discovery = build_discovery_tools(
            search, describe, update_task_plan,
            read_attachment if session_attachments else None,
        )

        def allowed(tool, args):
            prepared = prepare_action(tool, args, owner)
            return permits(current_authorization(session.data, self.deps.clock()), tool, args,
                           prepared.assessment if prepared is not None else None)

        async def progress():
            await emit('task', deepcopy(session.data['task']))

        def adapt(tool):
            async def check(ctx, /, **args):
                try:
                    if session.stop.is_set():
                        raise asyncio.CancelledError()
                    validate_arguments(args, tool.schema)
                    current = self.registry.get(tool.name)
                    if tool.name not in {'search_capabilities', 'describe_capability', 'read_attachment', 'update_task_plan'} and (
                            current is None or current.contract_digest != tool.contract_digest):
                        raise ValueError('Capability changed; discover it again')
                    if current is not None and not visible_domain(current.domain, scope_domains):
                        raise ValueError('This capability is not available in the current game')
                    enforce_creator_project_scope(
                        tool.name, tool.domain, args, bound_project_id=bound_project_id,
                    )
                    if tool.authorize:
                        if await _invoke(tool.authorize, args, owner) is False:
                            raise PermissionError('Action is not authorized')
                    if tool.name == "diagnose_runtime":
                        if not any(wants_runtime_log_context(m["content"]) for m in messages if m["role"] == "user"):
                            raise PermissionError("Runtime logs require an explicit diagnosis request")
                    if tool.mutation:
                        if has_queued_steering(session.data, task_id):
                            raise ModelRetry("Replan with the new user instruction before proposing a write.")
                        if tool.name == 'creator_project_update':
                            creator_progress.require_complete_replacement_source(args)
                        if tool.prepare is not None:
                            prepare_action(tool, args, owner)
                        elif tool.guard:
                            tool.guard(args, owner)
                        if tool.prepare is None and tool.preview:
                            tool.preview(args, owner)
                        if tool.uses_draft:
                            draft = session.data["drafts"].get(args["draft_id"])
                            if not draft or draft.get("blockers") or draft.get("ok") is not True:
                                raise ValueError("Draft must pass review before saving")
                except (ValueError, PermissionError) as exc:
                    invalid = safe_data({
                        "ok": False,
                        "error": str(exc),
                        "error_code": "agent_tool_rejected",
                        "executed": False,
                    })
                    await emit("tool_result", {"tool": tool.name, "result": invalid})
                    raise ModelRetry(invalid["error"]) from exc

            async def call(**args):
                if session.stop.is_set():
                    raise asyncio.CancelledError()
                if tool.mutation:
                    if has_queued_steering(session.data, task_id):
                        raise ModelRetry("Replan with the new user instruction before writing.")
                    if (not creator_checkpoint['marked'] and self.deps.creator_projects is not None
                            and tool.name.startswith('creator_manuscript_')):
                        try:
                            self.deps.creator_projects.mark_checkpoint(
                                owner, args.get('project_id', ''),
                                revision=args.get('expected_revision', 0))
                        except (KeyError, ValueError, PermissionError):
                            pass
                        creator_checkpoint['marked'] = True
                    if not allowed(tool, args):
                        from pydantic_ai import ApprovalRequired
                        raise ApprovalRequired()
                    plan = self._proposal(session, tool, args, owner)
                    await emit('tool_start', {'tool': tool.name, 'label': tool.label})
                    if session.stop.is_set():
                        raise asyncio.CancelledError()
                    execution = asyncio.create_task(self._execute_plan(
                        session, owner, plan['approval_id'], plan['plan_digest'], True,
                        check_cancelled=True))
                    self.executions.add(execution)
                    execution.add_done_callback(self._execution_done)
                    result = await asyncio.shield(execution)
                    if result.get('pending'):
                        await emit('approval', deepcopy(result['pending']))
                    session.data['status'] = 'running' if result.get('ok') else session.data['status']
                    if result.get('ok'):
                        session.data['task']['completed_steps'] += 1
                    if not result.get("recovery_required"):
                        session.data['task']['status'] = 'running' if result.get('ok') else 'failed'
                    await emit('tool_result', {'tool': tool.name, 'result': result})
                    await emit('authorization', {'authorization': current_authorization(session.data, self.deps.clock())})
                    await progress()
                    if session.stop.is_set():
                        raise asyncio.CancelledError()
                    if not result.get('ok'):
                        raise AgentExecutionStopped(_failure_message(result, tool.name, language))
                    creator_progress.record(tool.name, result)
                    record_write(checkpoint, tool.name, args, result)
                    return creator_receipt_observation(result) if tool.name in CREATOR_WRITE_TOOLS else result
                await emit("tool_start", {"tool": tool.name, "label": tool.label})
                try:
                    raw = await _invoke(tool.handler, args, owner)
                except (ValueError, PermissionError) as exc:
                    raise ModelRetry(str(safe_data(str(exc)))) from exc
                result = deepcopy(raw) if tool.creates_draft and isinstance(raw, dict) and "draft" in raw else safe_data(raw)
                if tool.creates_draft and result.get("ok") and "draft" in result:
                    if len(session.data["drafts"]) >= 16:
                        raise coded_error(ValueError, "AGENT_DRAFT_LIMIT_REACHED", "Draft limit reached; start a new conversation")
                    draft_id = uuid.uuid4().hex
                    session.data["drafts"][draft_id] = result
                    self._write(session)
                    await emit("draft", {"draft_id": draft_id, "review": result})
                    observation = {"tool": tool.name, "draft_id": draft_id, "blockers": result.get("blockers", []),
                        "hint": "Use save_content with this draft_id to propose saving."}
                else:
                    await emit("tool_result", {"tool": tool.name, "result": result})
                    written = (creator_write_observation(result)
                               if isinstance(result, dict) and tool.name in CREATOR_WRITE_TOOLS
                               else result)
                    observation = (result if tool.name in READ_TOOLS or tool.name == "read_attachment"
                                   else _bounded_observation(written))
                    if (tool.name in INDEX_TOOLS and isinstance(result, dict)
                            and usage_logger.isEnabledFor(logging.INFO)):
                        project = result.get('project')
                        if isinstance(project, dict) and project.get('id') and type(project.get('revision')) is int:
                            key = (_digest(project['id']), project['revision'],
                                   _digest(project.get('digest')))
                            creator_reads[key] = creator_reads.get(key, 0) + 1
                            usage_logger.info('creator_snapshot_read %s', json.dumps({
                                'run_id': run_id, 'project_id_hash': key[0], 'revision': key[1],
                                'digest_hash': key[2], 'snapshot_reads': creator_reads[key],
                                'ui_chars': len(json.dumps(result, ensure_ascii=False)),
                                'observation_chars': len(json.dumps(observation, ensure_ascii=False))
                                    if isinstance(observation, dict) else len(observation),
                            }))
                if isinstance(result, dict):
                    record_project_observation(checkpoint, tool.name, args, result)
                    lookup = context.get("route") == "creator" and tool.name in CREATOR_LOOKUPS
                    repeats = creator_progress.record(
                        tool.name, result, lookup_digest=_digest(result) if lookup else "")
                    if repeats and lookup and isinstance(observation, str):
                        observation = json.loads(observation)
                    if repeats >= STALL_AFTER_REPEATS:
                        raise CreatorReadStalled()
                    if repeats and isinstance(observation, dict):
                        observation = {
                            **observation,
                            'read_hint': CreatorReadProgress.repeat_hint_for(tool.name, result, repeats),
                        }
                if isinstance(result, dict) and isinstance(result.get("sources"), list):
                    sources = [source for source in result["sources"] if isinstance(source, dict)
                               and isinstance(source.get("source"), str) and isinstance(source.get("heading"), str)]
                    if sources:
                        await emit("sources", {"sources": sources})
                if isinstance(result, dict) and result.get("navigation"):
                    await emit("navigate", result["navigation"])
                if isinstance(result, dict) and isinstance(result.get("plan"), dict):
                    await emit("plan", {"plan": result["plan"], "tool": tool.name})
                checkpoint["recent_tools"].append(tool.name)
                del checkpoint["recent_tools"][:-12]
                return safe_data(observation)

            description = f'{tool.label}\n\n{tool.instructions}' if tool.instructions else tool.label
            adapted = Tool.from_schema(call, tool.name, description, tool.schema,
                sequential=bool(tool.mutation), args_validator=check)
            async def prepare(ctx, definition):
                if tool.name not in loaded:
                    return None
                grant = current_authorization(session.data, self.deps.clock())
                permitted_kind = grant and (grant['mode'] == 'task' or tool.automatic)
                definition.kind = 'unapproved' if tool.mutation and not permitted_kind else 'function'
                return definition
            adapted.prepare = prepare
            adapted.requires_approval = tool.mutation
            return adapted

        catalog = self.registry.search(limit=160, visible_domains=scope_domains)
        catalog['capabilities'] = [{key: item[key] for key in
            ('name', 'label', 'domain', 'effect', 'version', 'requires_confirmation')}
            for item in catalog['capabilities']]
        indexed_total = catalog.get('total') if isinstance(catalog.get('total'), int) else len(catalog['capabilities'])
        if len(catalog['capabilities']) > 20:
            omitted = len(catalog['capabilities']) - 20
            catalog['capabilities'] = catalog['capabilities'][:20]
            catalog['capabilities'][0] = {**catalog['capabilities'][0], 'omitted_count': omitted}
        catalog['offset'] = 0
        catalog['has_more'] = indexed_total > 20
        catalog['next_offset'] = 20 if indexed_total > 20 else None
        payload = safe_data({"conversation": conversation, "page_context": context,
            'capability_catalog': catalog,
            "drafts": {k: {"kind": v.get("kind"), "blockers": v.get("blockers"),
            "titles": [i["name"] for i in v.get("draft", {}).get("items", [])]} for k, v in session.data["drafts"].items()},
            "receipts": [creator_receipt_observation(receipt) for receipt in session.data["receipts"][-4:]],
            'execution_policy': current_authorization(session.data, self.deps.clock()),
            'capability_domains': sorted({
                tool.domain for tool in self.registry.values()
                if visible_domain(tool.domain, scope_domains)
            })})
        if resumed:
            payload["task_checkpoint"] = resumed
        if memory_card is not None:
            payload['memory_card'] = memory_card
        if project_card is not None:
            payload['project'] = project_card
        if session_attachments:
            payload['attachments'] = session_attachments
        if session.data.get('task_plan'):
            payload['task_plan'] = session.data['task_plan']

        capture_state: dict[str, Any] = {}
        try:
            grant = current_authorization(session.data, self.deps.clock())
            budget = (
                max(1, int(budget_override))
                if budget_override is not None
                else min(64, max(self.MAX_STEPS, (grant or {}).get('max_steps', self.MAX_STEPS)))
            )
            if not preserve_task_usage:
                session.data['task'].update(
                    used_tokens=0, provider_requests=0, token_budget=self.deps.task_max_tokens,
                    usage_complete=True, unknown_usage_requests=0,
                    known_input_tokens=0, known_output_tokens=0, known_reasoning_tokens=0,
                )
            else:
                session.data['task'].setdefault('token_budget', self.deps.task_max_tokens)

            async def checked_emit(event, value):
                if event == 'usage':
                    task = session.data['task']
                    task['used_tokens'] = task.get('used_tokens', 0) + value['total_tokens']
                    task['provider_requests'] = task.get('provider_requests', 0) + int(value.get('attempted_requests', 1))
                    task['unknown_usage_requests'] = task.get('unknown_usage_requests', 0) + value.get('unknown_usage_requests', 0)
                    task['usage_complete'] = task['unknown_usage_requests'] == 0
                    for key in ('known_input_tokens', 'known_output_tokens', 'known_reasoning_tokens'):
                        task[key] = task.get(key, 0) + value.get(key, 0)
                if session.stop.is_set() and session.data['status'] != 'executing':
                    raise asyncio.CancelledError()
                if event == 'usage':
                    await progress()
                else:
                    await emit(event, value)

            tool_domains = {tool.name: tool.domain for tool in self.registry.values()}
            for tool in discovery:
                tool_domains[tool.name] = 'discovery'
            fold_client = self.deps.fold_llm_client() if self.deps.fold_llm_client else None
            stream_state: dict[str, Any] = {}

            def drain_steering() -> list[str]:
                items = drain_task_steering(session.data, task_id)
                if not items:
                    return []
                texts = [str(item.get("text") or "")[:4000] for item in items if item.get("text")]
                for text_item in texts:
                    memory.append({"role": "user", "content": text_item})
                    followups = checkpoint.setdefault("followups", [])
                    followups.append(safe_data(text_item[:1000]))
                    del followups[:-4]
                self._write(session)
                return texts

            cur_history_json = message_history_json
            cur_budget = budget
            cur_used_tokens = initial_used_tokens
            cur_folded = initial_folded_history
            cur_steering = list(initial_applied_steering or ())
            for _steer_round in range(5):
                capture_state.clear()
                stream_state.clear()
                session.model_task = asyncio.create_task(execute_agent(self.deps.llm_client(),
                    [adapt(tool) for tool in (*self.registry.values(), *discovery)],
                    system, payload, checked_emit, language, self.deps.max_tokens, cur_budget,
                    task_max_tokens=self.deps.task_max_tokens, run_id=run_id,
                    tool_domains=tool_domains,
                    fold_client=fold_client,
                    on_omitted_ranges=creator_progress.mark_omitted,
                    drain_steering=drain_steering,
                    stream_state=stream_state,
                    message_history_json=cur_history_json,
                    capture_state=capture_state,
                    initial_used_tokens=cur_used_tokens,
                    initial_folded_history=cur_folded,
                    initial_applied_steering=cur_steering))
                output = await session.model_task
                if isinstance(output, DeferredToolRequests):
                    if not has_queued_steering(session.data, task_id):
                        break
                    for request in output.approvals:
                        capture_state["messages_json"] = append_tool_return_to_history(
                            capture_state["messages_json"], tool_name=request.tool_name,
                            tool_call_id=request.tool_call_id, observation={"executed": False, "superseded": True},
                        )
                # Re-check task-bound steering under the same lock before finalizing
                # so messages arriving during the final model request are never lost.
                late_texts = drain_steering()
                if not late_texts or not capture_state.get("messages_json"):
                    break
                await emit("steering_applied", {"messages": list(late_texts), "task_id": task_id})
                next_budget = cur_budget - max(1, int(capture_state.get("requests_used") or 1))
                if next_budget <= 0:
                    raise UsageLimitExceeded("Exceeded request_limit while processing late steering")
                # Keep only mid-segment steering applied before this turn; late_texts
                # travel via append_steering_to_history so they are never sent twice.
                cur_steering = list(capture_state.get("applied_steering") or cur_steering)
                cur_used_tokens = int(capture_state.get("used_tokens") or cur_used_tokens)
                cur_folded = str(capture_state.get("folded_history") or cur_folded)
                cur_budget = next_budget
                cur_history_json = append_steering_to_history(capture_state["messages_json"], late_texts)
            else:
                raise UsageLimitExceeded("Exceeded request_limit while processing new instructions")
        except asyncio.CancelledError:
            if not session.stop.is_set():
                raise
            session.data.pop('paused_turn', None)
            session.data['task']['status'] = 'cancelled'
            await progress()
            return {'outcome': 'cancelled', 'proposal': None}
        except CreatorReadStalled:
            session.data.pop('paused_turn', None)
            session.data['task'].update(
                status='paused', pause_reason='repeated_creator_read',
                diagnostics=build_failure_diagnostics(session.data, checkpoint, project_id=bound_project_id, reason='repeated_creator_read'),
            )
            await progress()
            await emit('delta', {'delta': t('webui.services.assistant_agent.repeated_read_paused', language)})
            return {'outcome': 'paused', 'proposal': None}
        except AgentExecutionStopped as exc:
            session.data.pop('paused_turn', None)
            if session.data["status"] != "recovery_required":
                session.data['task']['status'] = 'paused' if (session.data.get('pending') or {}).get('resumable') else 'failed'
            session.data['task']['diagnostics'] = build_failure_diagnostics(
                session.data, checkpoint, project_id=bound_project_id, reason=str(exc)[:240],
            )
            await progress()
            await emit('delta', {'delta': str(exc)})
            return {'outcome': 'failed', 'proposal': None}
        except UsageLimitExceeded as exc:
            task = session.data['task']
            reason = 'tokens' if 'total_tokens_limit' in str(exc) else 'steps'
            session.data.pop('paused_turn', None)
            session.data["task_checkpoint"] = checkpoint
            task.update(
                status='budget_reached', budget_reason=reason,
                diagnostics=build_failure_diagnostics(session.data, checkpoint, project_id=bound_project_id, reason=reason),
            )
            self._write(session)
            await progress()
            await emit('delta', {'delta': format_budget_reached_message(language, reason, task)})
            return {'outcome': 'budget_reached', 'proposal': None}
        except Exception:
            if not session.stop.is_set():
                raise
            session.data.pop('paused_turn', None)
            session.data['task']['status'] = 'cancelled'
            await progress()
            return {'outcome': 'cancelled', 'proposal': None}

        if isinstance(output, DeferredToolRequests):
            if not output.approvals or len(output.approvals) > 8 or output.calls:
                raise coded_error(ValueError, "MODEL_RESPONSE_INVALID", "Agent must propose one application mutation or a valid batch")
            validated_items: list[tuple[AgentTool, dict]] = []
            for deferred in output.approvals:
                tool = self.tools.get(deferred.tool_name)
                if tool is None or not tool.mutation:
                    raise coded_error(ValueError, "MODEL_RESPONSE_INVALID", "Unknown approval tool")
                args = validate_arguments(deferred.args_as_dict(), tool.schema)
                enforce_creator_project_scope(
                    tool.name, tool.domain, args, bound_project_id=bound_project_id,
                )
                if (not creator_checkpoint['marked'] and self.deps.creator_projects is not None
                        and tool.name.startswith('creator_manuscript_')):
                    try:
                        self.deps.creator_projects.mark_checkpoint(
                            owner, args.get('project_id', ''),
                            revision=args.get('expected_revision', 0))
                    except (KeyError, ValueError, PermissionError):
                        pass
                    creator_checkpoint['marked'] = True
                validated_items.append((tool, args))
            if len(validated_items) == 1:
                proposal = self._proposal(session, validated_items[0][0], validated_items[0][1], owner, write=False)
                deferred_call = output.approvals[0]
                if (supports_v2_creator_resume(validated_items[0][0], context, approval_count=1)
                        and capture_state.get("messages_json")):
                    total_budget = (
                        int(budget_override) + int(session.data.get("paused_turn", {}).get("requests_used", 0))
                        if budget_override is not None else budget
                    )
                    cumulative_capture = {
                        **capture_state,
                        "requests_used": int(session.data['task'].get('provider_requests') or capture_state.get('requests_used') or 0),
                        "used_tokens": int(session.data['task'].get('used_tokens') or capture_state.get('used_tokens') or 0),
                    }
                    session.data['paused_turn'] = build_paused_turn(
                        task_id=task_id,
                        session_data=session.data,
                        context=context,
                        language=language,
                        proposal=proposal,
                        tool_call_id=deferred_call.tool_call_id,
                        tool_name=validated_items[0][0].name,
                        capture_state=cumulative_capture,
                        checkpoint=checkpoint,
                        loaded_tools=loaded,
                        budget_steps=total_budget,
                        created_at=self.deps.clock(),
                    )
                else:
                    session.data.pop('paused_turn', None)
            else:
                proposal = self._proposal_batch(session, validated_items, owner, language, write=False)
                session.data.pop('paused_turn', None)
            # Persist pending approval, paused_turn and task status atomically BEFORE
            # emitting SSE events so a dropped client connection never marks the task failed.
            session.data['task']['status'] = 'approval_required'
            session.data['updated_at'] = self.deps.clock()
            self._write(session)
            await emit("approval", proposal)
            await progress()
            return {'outcome': 'approval_required', 'proposal': proposal}

        session.data.pop('paused_turn', None)
        clear_stale_steering(session.data)
        final_text = output.answer if isinstance(output, FinalAnswer) else output.strip()
        final_status, evidence = evaluate_current_project(
            checkpoint, final_text, self.deps.creator_projects, owner, bound_project_id,
        )
        session.data['task']['status'] = final_status
        session.data['task']['completion_evidence'] = evidence
        self._write(session)
        await progress()
        if not stream_state.get("streamed_text"):
            await emit("delta", {"delta": final_text})
        return {'outcome': final_status, 'proposal': None}

    async def review(self, owner: str, session_id: str, draft_id: str, draft: dict) -> dict:
        session = self._session(owner, session_id)
        if session.lock.locked():
            raise coded_error(ValueError, "AGENT_SESSION_BUSY", "Agent is working; wait before editing")
        async with session.lock:
            previous = session.data["drafts"].get(draft_id)
            if not previous or not self.deps.review_content:
                raise ValueError("Unknown content draft")
            if not isinstance(draft, dict) or any(draft.get(key) != previous["draft"].get(key) for key in ("source_id", "copy_id", "language", "filename")):
                raise ValueError("Draft identity cannot be changed")
            checked = await _invoke(self.deps.review_content, {"kind": previous["kind"], "draft": draft})
            session.data["drafts"][draft_id] = deepcopy(checked)
            if session.data.get("pending") and session.data["pending"]["arguments"].get("draft_id") == draft_id:
                session.data.update(pending=None, status="idle")
            session.data["updated_at"] = self.deps.clock()
            self._write(session)
            return {"ok": True, "draft_id": draft_id, "review": deepcopy(checked)}

    async def confirm(self, owner: str, session_id: str, approval_id: str, plan_digest: str, approved: bool,
                      emit: Callable | None = None, *, continue_task: bool | None = None) -> dict:
        session = self._session(owner, session_id)
        if not isinstance(approved, bool):
            raise ValueError("approved must be boolean")
        # A disconnected browser must not cancel an authoritative mutation in
        # flight. Keep the task alive and expose its receipt through snapshot.
        task = asyncio.create_task(self._confirm(
            session, owner, approval_id, plan_digest, approved, emit=emit, continue_task=continue_task,
        ))
        self.executions.add(task)
        task.add_done_callback(self._execution_done)
        return await asyncio.shield(task)

    async def _confirm(self, session: _Session, owner: str, approval_id: str, plan_digest: str, approved: bool,
                       emit: Callable | None = None, *, continue_task: bool | None = None) -> dict:
        async with session.lock:
            already_committed = any(
                r.get("approval_id") == approval_id for r in session.data.get("receipts") or ()
            )
            paused_before = validate_paused_turn_for_resume(
                session.data, approval_id=approval_id, plan_digest=plan_digest,
            )
            pending_args = deepcopy((session.data.get("pending") or {}).get("arguments") or {})
            will_v2_continue = bool(
                not already_committed
                and approved
                and continue_task is not False
                and emit is not None
                and paused_before is not None
                and self.deps.llm_client() is not None
            )
            response = await self._execute_plan(
                session, owner, approval_id, plan_digest, approved,
                keep_task_running=will_v2_continue,
            )
            # Duplicate / replayed confirm is strictly read-only: never write again,
            # never claim continuation again, and never emit a second summary.
            if already_committed:
                return response
            if not approved:
                if session.data.pop("paused_turn", None) is not None:
                    self._write(session)
                return response
            if not response.get("ok"):
                if not response.get("recovery_required"):
                    session.data.pop("paused_turn", None)
                    self._write(session)
                return response
            if will_v2_continue:
                return await self._continue_after_approval(
                    session, owner, approval_id, plan_digest, pending_args, response, emit,
                )
            if session.data.pop("paused_turn", None) is not None:
                self._write(session)
            if emit and self.deps.llm_client() is not None:
                await self._emit_confirm_summary(session, response, emit)
            return response

    async def _continue_after_approval(
        self,
        session: _Session,
        owner: str,
        approval_id: str,
        plan_digest: str,
        pending_args: dict[str, Any],
        response: dict[str, Any],
        emit: Callable,
    ) -> dict[str, Any]:
        """Claim single continuation right after a committed write and resume the model loop."""
        paused = validate_paused_turn_for_resume(
            session.data, approval_id=approval_id, plan_digest=plan_digest,
        )
        if paused is None:
            return response
        paused["continuation_claimed"] = True
        paused["state"] = "continuing"
        checkpoint = deepcopy(paused["checkpoint"])
        record_write(checkpoint, paused["tool_name"], pending_args, response)
        paused["checkpoint"] = checkpoint
        session.data["status"] = "running"
        if isinstance(session.data.get("task"), dict):
            session.data["task"]["status"] = "running"
        session.data["updated_at"] = self.deps.clock()
        self._write(session)

        remaining_steps = remaining_step_budget(paused)
        language = str(paused.get("language") or "en")
        context = deepcopy(paused.get("context") or {})
        memory = session.data.setdefault("memory", [])
        transcript = {"text": ""}

        emit = detached_on_disconnect(emit)

        async def wrapped_emit(event, payload):
            if event == "delta" and isinstance((payload or {}).get("delta"), str):
                transcript["text"] += payload["delta"]
            stamped = stamp_session_event(session.data, event, payload, at=self.deps.clock())
            return await emit(event, stamped)

        if remaining_steps <= 0:
            task = session.data.setdefault("task", {})
            session.data.pop("paused_turn", None)
            session.data["task_checkpoint"] = checkpoint
            task.update(status="budget_reached", budget_reason="steps")
            session.data["status"] = "idle"
            self._write(session)
            await wrapped_emit("task", deepcopy(task))
            await wrapped_emit("delta", {"delta": format_budget_reached_message(language, "steps", task)})
            return {**response, "approval_id": approval_id}

        observation = (
            creator_receipt_observation(response)
            if paused["tool_name"] in CREATOR_WRITE_TOOLS
            else response
        )
        stale_atts = [
            {"name": r.get("name"), "stale_reason": r.get("stale_reason", "attachment_replaced")}
            for r in (checkpoint.get("reads") or {}).values()
            if isinstance(r, dict) and r.get("stale")
        ]
        if stale_atts and isinstance(observation, dict):
            observation = {**observation, "stale_attachments": stale_atts}
        next_history_json = append_tool_return_to_history(
            paused["messages_json"],
            tool_name=paused["tool_name"],
            tool_call_id=paused["tool_call_id"],
            observation=observation,
        )
        conversation, memory_card = _memory_conversation(memory)
        project_card = _creator_project_card(
            self.deps.creator_projects, owner, str(context.get("project_id") or ""),
        )

        session.stop.clear()
        seg: dict[str, Any] = {"outcome": "failed", "proposal": None}
        try:
            seg = await self._run_model_segment(
                session=session,
                owner=owner,
                messages=list(memory),
                language=language,
                context=context,
                emit=wrapped_emit,
                checkpoint=checkpoint,
                resumed=None,
                conversation=conversation,
                memory_card=memory_card,
                project_card=project_card,
                task_id=str(paused.get("task_id") or uuid.uuid4().hex),
                loaded_initial=set(paused.get("loaded_tools") or ()),
                message_history_json=next_history_json,
                budget_override=remaining_steps,
                initial_used_tokens=int(paused.get("used_tokens") or 0),
                initial_folded_history=str(paused.get("folded_history") or ""),
                initial_applied_steering=list(paused.get("applied_steering") or ()),
                preserve_task_usage=True,
            )
        except Exception:
            # Never erase a newly persisted second approval's paused_turn when
            # SSE emission drops after the new approval was atomically saved.
            cur_paused = session.data.get("paused_turn")
            if isinstance(cur_paused, dict) and cur_paused.get("approval_id") == approval_id:
                session.data.pop("paused_turn", None)
            if isinstance(session.data.get("task"), dict) and session.data["task"].get("status") == "running":
                session.data["task"]["status"] = "failed"
                try:
                    await wrapped_emit("task", deepcopy(session.data["task"]))
                except (ConnectionResetError, BrokenPipeError, OSError):
                    pass
            raise
        finally:
            session.model_task = None
            if session.stop.is_set() and session.data["status"] not in {"executing", "recovery_required", "paused"}:
                session.data["status"] = "cancelled"
            elif session.data["status"] == "running":
                session.data["status"] = "idle"
            try:
                answer = transcript["text"].strip()
                if answer:
                    memory.append({"role": "assistant", "content": answer[:8000]})
                del memory[:-MEMORY_LIMIT]
            except Exception:
                logger.exception("Agent memory update failed")
            session.data["updated_at"] = self.deps.clock()
            self._write(session)

        out = {**response, "approval_id": approval_id}
        if seg.get("outcome") == "approval_required" and seg.get("proposal"):
            out["next_approval"] = deepcopy(seg["proposal"])
        return out

    async def _emit_confirm_summary(self, session: _Session, response: dict, emit: Callable) -> None:
        await emit_confirm_summary(self.deps, response, emit)

    async def resume(self, owner: str, session_id: str, approval_id: str, plan_digest: str,
                     emit: Callable | None = None) -> dict:
        """Explicit owner intent continues only the reviewed, remaining targets."""
        session = self._session(owner, session_id)
        async def resume_locked():
            async with session.lock:
                plan = session.data.get('pending') or {}
                if (not plan.get('resumable') or plan.get('approval_id') != approval_id
                        or not isinstance(plan.get('execution_state'), dict)):
                    raise coded_error(ValueError, "AGENT_NO_PAUSED_TASK", 'No paused execution matches this plan')
                session.stop.clear()
                response = await self._execute_plan(session, owner, approval_id, plan_digest, True, resume=True)
                if emit and response.get('ok') and self.deps.llm_client() is not None:
                    await self._emit_confirm_summary(session, response, emit)
                return response
        task = asyncio.create_task(resume_locked())
        self.executions.add(task)
        task.add_done_callback(self._execution_done)
        return await asyncio.shield(task)

    async def _execute_plan(self, session: _Session, owner: str, approval_id: str, plan_digest: str, approved: bool,
                            *, check_cancelled: bool = False, resume: bool = False,
                            keep_task_running: bool = False) -> dict:
        if check_cancelled and session.stop.is_set():
            raise asyncio.CancelledError()
        self.registry.refresh_sources()
        plan = session.data.get('pending')
        discard_paused = not approved and plan and plan.get('resumable') and plan.get('approval_id') == approval_id
        for receipt in session.data["receipts"] if not resume and not discard_paused else ():
            if receipt["approval_id"] == approval_id:
                if receipt["plan_digest"] != plan_digest:
                    raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Approval digest changed")
                return deepcopy(receipt["response"])
        if session.data['status'] == 'executing':
            raise coded_error(ValueError, "AGENT_SESSION_BUSY", 'Execution is still in progress; inspect its receipt before retrying')
        if not plan or plan.get("approval_id") != approval_id or plan.get("plan_digest") != plan_digest:
            raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Approval plan is stale")
        signed = signed_plan(plan)
        if _digest({**signed, "session_id": session.data["session_id"], "owner": session.data["owner"]}) != plan_digest:
            raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Approval integrity check failed")
        if approved and plan.get("recovery_required"):
            raise coded_error(ValueError, "AGENT_RECOVERY_REQUIRED", "Execution outcome uncertain; inspect the library/game before retrying")
        if not approved:
            response = {"ok": True, "cancelled": True}
            if discard_paused:
                report = deepcopy(plan.get('execution_state', {}).get('report') or {})
                if report:
                    response['result'] = {**report, 'ok': False, 'status': 'cancelled'}
        else:
            # Proposal expiry gates initial approval, not the retained history
            # of an already dispatched command. Resume is fresh owner consent
            # to the same sealed remaining targets, never a renewed Task grant.
            if not resume and plan["expires_at"] <= self.deps.clock():
                raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Approval expired; cancel it and create a new plan")
            if plan.get("tool") == "__batch__" and isinstance(plan.get("batch_items"), list):
                return await self._execute_batch_plan(session, owner, approval_id, plan_digest, plan)
            tool = self.tools.get(plan["tool"])
            if tool is None or not tool.mutation:
                raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Approval tool unavailable")
            if resume and not tool.resumable:
                raise coded_error(ValueError, "AGENT_NO_PAUSED_TASK", 'Action does not support receipt-based resume')
            if plan.get('contract_digest') != tool.contract_digest:
                raise coded_error(ValueError, "AGENT_APPROVAL_STALE", 'Action contract changed; cancel and plan again')
            args = validate_arguments(plan["arguments"], tool.schema)
            enforce_creator_project_scope(
                tool.name, tool.domain, args,
                bound_project_id=scoped_creator_project_id(session_data=session.data),
            )
            if tool.authorize:
                if await _invoke(tool.authorize, args, owner) is False:
                    raise PermissionError('Action is not authorized')
            prepared = prepare_action(tool, args, owner) if not resume else None
            if prepared is not None and (prepared.guard != plan['guard']
                    or prepared.assessment.to_dict() != plan.get('assessment')):
                raise coded_error(ValueError, "AGENT_APPROVAL_STALE", 'Game/content state changed; cancel and plan again')
            if tool.prepare is None and tool.guard and tool.guard(args, owner) != plan["guard"]:
                raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Game/content state changed; cancel and plan again")
            if tool.uses_draft:
                checked = session.data["drafts"].get(args["draft_id"])
                if not checked or checked.get("plan_digest") != plan["guard"]:
                    raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Draft changed; review it again")
                args = deepcopy(checked)
            # Authorization callbacks may yield. Cancellation can discard a
            # still-undispatched plan during that wait; only crossing this
            # synchronous boundary grants the write protection below.
            if (check_cancelled and session.stop.is_set()) or session.data.get('pending') is not plan:
                if session.stop.is_set():
                    raise asyncio.CancelledError()
                raise coded_error(ValueError, "AGENT_APPROVAL_STALE", 'Approval plan is stale')
            if check_cancelled and has_queued_steering(session.data, (session.data.get("task") or {}).get("task_id")):
                self._discard_unstarted_plan(session)
                session.data["status"] = "running"
                self._write(session)
                from pydantic_ai import ModelRetry
                raise ModelRetry("Replan with the new user instruction before writing.")
            if check_cancelled:
                grant = session.data.get('authorization')
                if (not grant or grant.get("remaining_steps", 0) <= 0 or grant.get('expires_at', 0) <= self.deps.clock()
                        or not permits(grant, tool, args, stored_assessment(plan))):
                    raise coded_error(PermissionError, "AGENT_AUTHORIZATION_EXPIRED", 'Task authorization no longer covers this prepared command')
                grant["remaining_steps"] -= 1
            execution_deadline = self.deps.clock() + self.EXECUTION_TTL
            session.data["status"] = "executing"
            paused_now = session.data.get("paused_turn")
            if isinstance(paused_now, dict) and paused_now.get("approval_id") == approval_id:
                paused_now["state"] = "executing"
            if tool.execute is not None:
                plan.setdefault('execution_state', {})
            self._write(session)  # Prove durable storage before dispatch.
            try:
                if tool.execute is not None:
                    lease = deepcopy(session.data.get('authorization')) if check_cancelled else None
                    def check_access():
                        if session.stop.is_set():
                            raise ActionExecutionStopped('Execution cancelled; completed targets are retained')
                        live = self.registry.get(tool.name)
                        if live is None or live.contract_digest != plan['contract_digest']:
                            raise ActionExecutionStopped('Action contract changed')
                        if execution_deadline <= self.deps.clock():
                            raise ActionExecutionStopped('Execution confirmation expired; confirm the remaining targets to resume')
                        if lease is not None:
                            current = session.data.get('authorization')
                            keys = ('grant_id', 'mode', 'scope', 'domains', 'expires_at', 'max_steps')
                            if (not current or current['expires_at'] <= self.deps.clock()
                                    or any(current.get(key) != lease.get(key) for key in keys)
                                    or not permits(current, tool, args, stored_assessment(plan))):
                                raise ActionExecutionStopped('Task authorization no longer covers this plan')
                    def checkpoint(state):
                        plan['execution_state'] = deepcopy(state)
                        session.data['updated_at'] = self.deps.clock()
                        self._write(session)
                    context = ActionExecutionContext(plan['approval_id'], deepcopy(plan['execution_state']), checkpoint, check_access)
                    context.check()
                    result = safe_data(await _invoke(tool.execute, deepcopy(plan['prepared']), owner, context))
                else:
                    result = safe_data(await _invoke(tool.handler, args, owner))
                if result.get('recovery_required'):
                    session.data.update(status='recovery_required', updated_at=self.deps.clock())
                    if session.data.get('task'):
                        session.data['task']['status'] = 'recovery_required'
                    session.data.pop('paused_turn', None)
                    plan['recovery_required'] = True
                    self._write(session)
                    return {'ok': False, 'recovery_required': True, 'result': result}
                response = {"ok": result.get("ok", True) is not False, "result": result}
                if result.get("navigation"):
                    response["navigation"] = result["navigation"]
            except asyncio.CancelledError:
                if tool.resumable:
                    logger.warning("resumable agent tool execution cancelled: %s", tool.name)
                    result = {**deepcopy(plan.get('execution_state', {}).get('report') or {}),
                              'ok': False, 'status': 'interrupted',
                              'error_code': 'agent_execution_interrupted',
                              'error': t("webui.services.assistant_agent.execution_interrupted")}
                    response = {'ok': False, 'result': result}
                else:
                    session.data["status"] = "recovery_required"
                    if session.data.get('task'):
                        session.data['task']['status'] = 'recovery_required'
                    session.data.pop('paused_turn', None)
                    plan["recovery_required"] = True
                    self._write(session)
                    raise
            except Exception:
                # Some adapters may write before failing. Retain the plan
                # as uncertain, so a retry cannot duplicate that write.
                logger.exception("agent tool execution failed: %s", tool.name)
                if tool.resumable:
                    result = {**deepcopy(plan.get('execution_state', {}).get('report') or {}),
                              'ok': False, 'status': 'interrupted',
                              'error_code': 'agent_execution_interrupted',
                              'error': t("webui.services.assistant_agent.execution_interrupted")}
                    response = {'ok': False, 'result': result}
                else:
                    session.data["status"] = "recovery_required"
                    if session.data.get('task'):
                        session.data['task']['status'] = 'recovery_required'
                    session.data.pop('paused_turn', None)
                    plan["recovery_required"] = True
                    self._write(session)
                    raise
        resumable = approved and tool.resumable and result.get('status') in {'partial', 'failed', 'cancelled', 'interrupted'}
        if resumable:
            plan.update(resumable=True, execution_status=result['status'])
            response['pending'] = deepcopy(plan)
        elif approved and tool.execute is not None:
            response['pending'] = None
        task = session.data.get('task')
        if task and (task.get('status') == 'approval_required' or resume or discard_paused):
            if not approved:
                task['status'] = 'cancelled'
            elif response['ok'] and keep_task_running and not resumable:
                task['status'] = 'running'
                task['completed_steps'] = task.get('completed_steps', 0) + 1
            else:
                task['status'] = 'completed' if response['ok'] else 'failed'
                if response['ok']:
                    task['completed_steps'] = task.get('completed_steps', 0) + 1
        if resumable and task:
            task['status'] = 'cancelled' if result.get('status') == 'cancelled' else 'paused'
        paused_turn = session.data.get('paused_turn')
        if isinstance(paused_turn, dict) and paused_turn.get('approval_id') == approval_id and approved and response['ok']:
            paused_turn['state'] = 'write_committed'
        session.data['receipts'] = [receipt for receipt in session.data['receipts'] if receipt['approval_id'] != approval_id]
        session.data["receipts"].append({"approval_id": approval_id, "plan_digest": plan_digest,
                                           "response": deepcopy(response), "result": response.get("result"), "at": self.deps.clock()})
        session.data.update(pending=plan if resumable else None, status='paused' if resumable else 'idle', updated_at=self.deps.clock())
        try:
            self._write(session)
        except OSError:
            session.data["status"] = "recovery_required"
            raise
        return response

    async def _execute_batch_plan(
        self,
        session: _Session,
        owner: str,
        approval_id: str,
        plan_digest: str,
        plan: dict,
    ) -> dict:
        return await execute_batch_plan(self, session, owner, approval_id, plan_digest, plan)
