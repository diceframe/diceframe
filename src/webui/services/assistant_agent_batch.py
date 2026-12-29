"""Batch approval proposal/execution and legacy confirmation summary helpers.

Split out of ``assistant_agent.py`` to keep the session orchestrator under the
architecture line ceiling while preserving identical authorization, scope, and
receipt semantics.
"""
from __future__ import annotations

import inspect
import json
import logging
import uuid
from copy import deepcopy
from typing import Any, Callable

from src.localization.messages import t
from src.tool_arguments import validate_arguments
from src.webui.services.assistant_action_plans import prepare_action, signed_plan
from src.webui.services.assistant_agent_contracts import AgentTool, _digest, coded_error, safe_data
from src.webui.services.assistant_creator_reads import creator_write_observation
from src.webui.services.assistant_task_checkpoint import (
    enforce_creator_project_scope,
    scoped_creator_project_id,
)

logger = logging.getLogger("trpg")


async def _invoke(callback, *args):
    result = callback(*args)
    return await result if inspect.isawaitable(result) else result


def build_batch_proposal(
    runtime: Any,
    session: Any,
    items: list[tuple[AgentTool, dict]],
    owner: str,
    language: str,
    *,
    write: bool = True,
) -> dict:
    """Bundle multiple deferred mutations into one signed batch approval plan."""
    batch_items: list[dict] = []
    preview_targets: list[dict] = []
    for idx, (tool, args) in enumerate(items):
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
        entry: dict[str, Any] = {
            "id": f"step_{idx + 1}",
            "tool": tool.name,
            "label": tool.label,
            "arguments": deepcopy(args),
            "guard": guard,
            "contract_digest": tool.contract_digest,
        }
        if preview:
            entry["preview"] = deepcopy(preview)
        if prepared is not None:
            entry["prepared"] = deepcopy(prepared.payload)
            entry["assessment"] = prepared.assessment.to_dict()
        batch_items.append(entry)
        target_label = str(
            (preview or {}).get("target_name")
            or args.get("path")
            or args.get("name")
            or tool.label
            or tool.name
        )
        preview_targets.append({
            "id": entry["id"],
            "label": f"{tool.label}: {target_label}" if target_label != tool.label else tool.label,
            "tool": tool.name,
            "status": "pending",
        })
    plan = {
        "approval_id": uuid.uuid4().hex,
        "tool": "__batch__",
        "label": t("webui.services.assistant_agent.batch_approval_label", language, count=len(batch_items)),
        "arguments": {"count": len(batch_items), "tools": [item["tool"] for item in batch_items]},
        "expires_at": runtime.deps.clock() + runtime.APPROVAL_TTL,
        "guard": _digest([item["guard"] for item in batch_items]),
        "batch_items": batch_items,
        "preview": {"targets": preview_targets, "total": len(batch_items)},
    }
    plan["plan_digest"] = _digest({**signed_plan(plan), "session_id": session.data["session_id"], "owner": session.data["owner"]})
    session.data.update(pending=plan, status="approval_required")
    if write:
        runtime._write(session)
    return deepcopy(plan)


async def execute_batch_plan(
    runtime: Any,
    session: Any,
    owner: str,
    approval_id: str,
    plan_digest: str,
    plan: dict,
) -> dict:
    """Execute a signed batch of owner-approved mutations sequentially with per-item receipts."""
    items = plan.get("batch_items") or []
    if not items:
        raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Batch approval plan has no items")
    bound_pid = scoped_creator_project_id(session_data=session.data)
    # Pre-validate every batch item BEFORE transitioning status to "executing"
    # so a stale contract/draft/permission error never leaves the session stuck.
    validated_steps: list[tuple[dict[str, Any], Any, dict[str, Any]]] = []
    for entry in items:
        tool = runtime.tools.get(entry.get("tool", ""))
        if tool is None or not tool.mutation:
            raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Approval tool unavailable")
        if entry.get("contract_digest") != tool.contract_digest:
            raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Action contract changed; cancel and plan again")
        args = validate_arguments(entry.get("arguments", {}), tool.schema)
        enforce_creator_project_scope(tool.name, tool.domain, args, bound_project_id=bound_pid)
        if tool.authorize and await _invoke(tool.authorize, args, owner) is False:
            raise PermissionError("Action is not authorized")
        if tool.uses_draft:
            checked = session.data["drafts"].get(args["draft_id"])
            if not checked or checked.get("plan_digest") != entry.get("guard"):
                raise coded_error(ValueError, "AGENT_APPROVAL_STALE", "Draft changed; review it again")
            args = deepcopy(checked)
        validated_steps.append((entry, tool, args))

    session.data["status"] = "executing"
    runtime._write(session)
    targets: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0
    last_navigation = None
    for entry, tool, args in validated_steps:
        try:
            res = safe_data(await _invoke(tool.handler, args, owner))
            ok = res.get("ok", True) is not False
            if ok:
                succeeded += 1
                if res.get("navigation"):
                    last_navigation = res["navigation"]
            else:
                failed += 1
            results.append({"id": entry.get("id"), "tool": tool.name, "ok": ok, "result": res})
            target_item: dict[str, Any] = {
                "id": entry.get("id"),
                "label": entry.get("label") or tool.name,
                "status": "succeeded" if ok else "failed",
            }
            if not ok:
                target_item["error"] = res.get("error")
                target_item["error_code"] = res.get("error_code") or "agent_batch_item_failed"
            targets.append(target_item)
        except Exception as exc:
            logger.exception("batch agent tool failed: %s", tool.name)
            failed += 1
            results.append({
                "id": entry.get("id"),
                "tool": tool.name,
                "ok": False,
                "error_code": "agent_batch_item_failed",
                "error": str(exc),
            })
            targets.append({
                "id": entry.get("id"),
                "label": entry.get("label") or tool.name,
                "status": "failed",
                "error_code": "agent_batch_item_failed",
                "error": str(exc),
            })
    all_ok = failed == 0
    agg_result = {
        "ok": all_ok,
        "status": "completed" if all_ok else ("partial" if succeeded > 0 else "failed"),
        "total": len(items),
        "success_count": succeeded,
        "failed_count": failed,
        "targets": targets,
        "results": results,
    }
    response: dict[str, Any] = {"ok": all_ok, "result": agg_result}
    if last_navigation:
        response["navigation"] = last_navigation
    task = session.data.get("task")
    if task and task.get("status") == "approval_required":
        task["status"] = "completed" if all_ok else "failed"
        task["completed_steps"] = task.get("completed_steps", 0) + succeeded
    session.data["receipts"] = [r for r in session.data["receipts"] if r["approval_id"] != approval_id]
    session.data["receipts"].append({
        "approval_id": approval_id,
        "plan_digest": plan_digest,
        "response": deepcopy(response),
        "result": agg_result,
        "at": runtime.deps.clock(),
    })
    session.data.update(pending=None, status="idle", updated_at=runtime.deps.clock())
    runtime._write(session)
    return response


async def emit_confirm_summary(deps: Any, response: dict, emit: Callable) -> None:
    """Run one lightweight AI turn after a confirmed mutation to summarise what changed."""
    try:
        client = (deps.fold_llm_client() if deps.fold_llm_client else None) or deps.llm_client()
        if client is None:
            return
        result_summary = json.dumps(
            safe_data(creator_write_observation(response.get("result", {}))),
            ensure_ascii=False,
        )[:1500]
        system = (
            "A project mutation just completed. Write 1-3 sentences in the conversation language "
            "summarising what changed. Be specific: name files, scenes, NPCs, rules or tools added/modified. "
            "No tools. No questions."
        )
        user_msg = f"Tool result: {result_summary}\n\nSummarise the completed change."
        resp = await client.call_tools(system, user_msg, tools=[], max_tokens=512, force_tool_choice=False)
        text = getattr(resp, "content", "") or ""
        if isinstance(text, str) and text.strip():
            await emit("delta", {"delta": text.strip()})
    except Exception:
        pass
