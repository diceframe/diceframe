"""Authenticated application commands; gameplay facade only composes this owner."""
from __future__ import annotations

import logging
import asyncio
from copy import deepcopy
from dataclasses import dataclass
from collections.abc import Callable, Awaitable
from typing import Any

from src.adventures.free_actions import free_action_world_ops
from src.engine.modules import adventure_runtime_state, economy_state, tactical_scene
from src.localization.messages import t

logger = logging.getLogger('trpg')


@dataclass(frozen=True)
class AdventureCommandDependencies:
    save: Callable[[Any], Awaitable[None]]
    complete: Callable[..., dict] | None
    request_choice: Callable[..., dict] | None
    admission: Callable[[], dict | None]
    binding: Callable[[], Awaitable[dict | None]]
    get_instance: Callable[[Any], Any] | None = None
    close: Callable[..., dict] | None = None


async def execute(deps: AdventureCommandDependencies, instance: Any, body: dict,
                  actor_uid: str, *, is_gm: bool) -> dict:
    kind = body['type']
    if kind == 'adventure.node.complete' and not is_gm:
        return {'ok': False, 'code': 'GM_ONLY', 'error': t("webui.services.adventure_commands.confirm_gm_only"), "error_code": "GM_ONLY"}
    if kind == 'adventure.completion_suggestion.dismiss':
        if not is_gm:
            return {'ok': False, 'code': 'GM_ONLY', 'error': t("webui.services.adventure_commands.dismiss_gm_only"), "error_code": "GM_ONLY"}
        if set(body) != {'type', 'proposal_id'}:
            return {'ok': False, 'code': 'INVALID_ADVENTURE_COMMAND', "error_code": "INVALID_ADVENTURE_COMMAND", 'error': t("webui.services.adventure_commands.unexpected_command_field")}
        proposal_id = body.get('proposal_id')
        if not isinstance(proposal_id, str) or not proposal_id or len(proposal_id) > 80:
            return {'ok': False, 'code': 'INVALID_ADVENTURE_COMMAND', "error_code": "INVALID_ADVENTURE_COMMAND", 'error': t("webui.services.adventure_commands.proposal_id_invalid")}
        async with instance.authoritative_write() as write_entered, instance._lock:
            if not write_entered:
                return {"ok": False, "error_code": "REWRITE_IN_PROGRESS", "code": "REWRITE_IN_PROGRESS", "error": t("webui.services.adventure_commands.rewrite_in_progress")}
            if deps.get_instance is not None and deps.get_instance(instance.game_key) is not instance:
                return {"ok": False, "error_code": "STALE_RUN", "code": "STALE_RUN", "error": t("webui.services.adventure_commands.game_run_replaced")}
            error = deps.admission()
            if error:
                return error
            adventure_runtime_state.require_writable(instance)
            error = await deps.binding()
            if error:
                return error
            binding = getattr(instance, 'adventure_binding', None)
            if not isinstance(binding, dict) or binding.get('format') != 'diceframe:adventure-graph-v2':
                return {'ok': False, 'code': 'ADVENTURE_RUNTIME_UNAVAILABLE', "error_code": "ADVENTURE_RUNTIME_UNAVAILABLE", 'error': t("webui.services.adventure_commands.adventure_v2_runtime_unavailable")}
            before = deepcopy(adventure_runtime_state.progress(instance))
            try:
                node_id = adventure_runtime_state.dismiss_completion_suggestion(instance, proposal_id)
                if node_id is None:
                    return {'ok': False, 'code': 'SUGGESTION_NOT_FOUND', 'error': t("webui.services.adventure_commands.suggestion_handled_or_missing"), "error_code": "SUGGESTION_NOT_FOUND"}
                await deps.save(instance)
            except BaseException as exc:
                adventure_runtime_state.replace_progress(instance, before)
                if isinstance(exc, asyncio.CancelledError) or not isinstance(exc, Exception):
                    raise
                logger.exception('Adventure suggestion dismissal failed and was restored')
                return {'ok': False, 'code': 'ADVENTURE_NODE_FAILED', 'error': t("webui.services.adventure_commands.save_failed_suggestion_restored"), "error_code": "ADVENTURE_NODE_FAILED"}
        return {'ok': True, 'result': {'completion_suggestion_dismissed': {'proposal_id': proposal_id, 'node_id': node_id}}}
    if kind == 'adventure.node.close':
        if not is_gm:
            return {'ok': False, 'code': 'GM_ONLY', 'error': t("webui.services.adventure_commands.close_gm_only"), "error_code": "GM_ONLY"}
        if set(body) - {'type', 'node_id', 'outcome', 'reason', 'resolution_ref'}:
            return {'ok': False, 'code': 'INVALID_ADVENTURE_COMMAND', "error_code": "INVALID_ADVENTURE_COMMAND", 'error': t("webui.services.adventure_commands.unexpected_command_field")}
        node_id, outcome, reason = body.get('node_id'), body.get('outcome'), body.get('reason')
        resolution_ref = body.get('resolution_ref', '')
        if (not isinstance(node_id, str) or not node_id.strip()
                or outcome not in {'failed', 'closed'}
                or not isinstance(reason, str) or not reason.strip()
                or not isinstance(resolution_ref, str)):
            return {'ok': False, 'code': 'INVALID_ADVENTURE_COMMAND', "error_code": "INVALID_ADVENTURE_COMMAND", 'error': t("webui.services.adventure_commands.invalid_close_body")}
        if deps.close is None:
            return {'ok': False, 'code': 'ADVENTURE_RUNTIME_UNAVAILABLE', "error_code": "ADVENTURE_RUNTIME_UNAVAILABLE", 'error': t("webui.services.adventure_commands.close_unavailable")}
        async with instance.authoritative_write() as write_entered, instance._lock:
            if not write_entered:
                return {"ok": False, "error_code": "REWRITE_IN_PROGRESS", "code": "REWRITE_IN_PROGRESS", "error": t("webui.services.adventure_commands.rewrite_in_progress")}
            if deps.get_instance is not None and deps.get_instance(instance.game_key) is not instance:
                return {"ok": False, "error_code": "STALE_RUN", "code": "STALE_RUN", "error": t("webui.services.adventure_commands.game_run_replaced")}
            error = deps.admission()
            if error:
                return error
            adventure_runtime_state.require_writable(instance)
            error = await deps.binding()
            if error:
                return error
            before = {
                "world_state": deepcopy(instance.world_state),
                "adventure_progress": deepcopy(adventure_runtime_state.progress(instance)),
                "economy": deepcopy(economy_state.state(instance)),
                "tactical_scene": tactical_scene.snapshot(instance),
            }
            try:
                result = deps.close(instance, node_id.strip(), outcome=outcome,
                                    reason=reason, resolution_ref=resolution_ref)
                await deps.save(instance)
            except BaseException as exc:
                instance.world_state = before["world_state"]
                adventure_runtime_state.replace_progress(instance, before["adventure_progress"])
                economy_state.replace_state(instance, before["economy"])
                tactical_scene.restore(instance, before["tactical_scene"])
                if isinstance(exc, asyncio.CancelledError) or not isinstance(exc, Exception):
                    raise
                if isinstance(exc, (ValueError, KeyError, TypeError)):
                    return {'ok': False, 'code': 'ADVENTURE_NODE_REJECTED', "error_code": "ADVENTURE_NODE_REJECTED", 'error': str(exc)}
                logger.exception('Adventure closure failed and was restored')
                return {'ok': False, 'code': 'ADVENTURE_NODE_FAILED', 'error': t("webui.services.adventure_commands.settlement_failed_state_restored"), "error_code": "ADVENTURE_NODE_FAILED"}
        return {'ok': True, 'result': {'adventure_node_closed': result}}

    if kind == 'adventure.free_action.apply':
        if not is_gm:
            return {'ok': False, 'code': 'GM_ONLY', 'error': t("webui.services.adventure_commands.free_action_gm_only"), "error_code": "GM_ONLY"}
        if set(body) - {'type', 'facts'}:
            return {'ok': False, 'code': 'INVALID_ADVENTURE_COMMAND', "error_code": "INVALID_ADVENTURE_COMMAND", 'error': t("webui.services.adventure_commands.unexpected_command_field")}
        try:
            ops = free_action_world_ops(body.get('facts'))
        except ValueError as exc:
            return {'ok': False, 'code': 'INVALID_ADVENTURE_COMMAND', "error_code": "INVALID_ADVENTURE_COMMAND", 'error': str(exc)}
        async with instance.authoritative_write() as write_entered, instance._lock:
            if not write_entered:
                return {"ok": False, "error_code": "REWRITE_IN_PROGRESS", "code": "REWRITE_IN_PROGRESS", "error": t("webui.services.adventure_commands.rewrite_in_progress")}
            if deps.get_instance is not None and deps.get_instance(instance.game_key) is not instance:
                return {"ok": False, "error_code": "STALE_RUN", "code": "STALE_RUN", "error": t("webui.services.adventure_commands.game_run_replaced")}
            error = deps.admission()
            if error:
                return error
            adventure_runtime_state.require_writable(instance)
            before_world = deepcopy(instance.world_state)
            try:
                from src.engine.world_state import apply_world_ops

                summary = apply_world_ops(instance, ops)
                await deps.save(instance)
            except BaseException as exc:
                instance.world_state = before_world
                if isinstance(exc, asyncio.CancelledError) or not isinstance(exc, Exception):
                    raise
                if isinstance(exc, (ValueError, KeyError, TypeError)):
                    return {'ok': False, 'code': 'ADVENTURE_NODE_REJECTED', "error_code": "ADVENTURE_NODE_REJECTED", 'error': str(exc)}
                logger.exception('Free-action consequence failed and was restored')
                return {'ok': False, 'code': 'ADVENTURE_NODE_FAILED', 'error': t("webui.services.adventure_commands.settlement_failed_state_restored"), "error_code": "ADVENTURE_NODE_FAILED"}
        return {'ok': True, 'result': {'free_action_consequences': {'facts': ops, 'revision': summary['revision']}}}

    if kind not in {'adventure.node.complete', 'adventure.choice.request'}:
        return {'ok': False, 'code': 'INVALID_ADVENTURE_COMMAND', "error_code": "INVALID_ADVENTURE_COMMAND", 'error': t("webui.services.adventure_commands.unknown_command")}
    if set(body) - {'type', 'node_id', 'choice_id'}:
        return {'ok': False, 'code': 'INVALID_ADVENTURE_COMMAND', "error_code": "INVALID_ADVENTURE_COMMAND", 'error': t("webui.services.adventure_commands.unexpected_command_field")}
    node_id, choice_id = body.get('node_id'), body.get('choice_id', '')
    if not isinstance(node_id, str) or not node_id.strip() or not isinstance(choice_id, str):
        return {'ok': False, 'code': 'INVALID_ADVENTURE_NODE', "error_code": "INVALID_ADVENTURE_NODE", 'error': t("webui.services.adventure_commands.node_choice_invalid")}
    callback = deps.complete if kind == 'adventure.node.complete' else deps.request_choice
    if callback is None:
        return {'ok': False, 'code': 'ADVENTURE_RUNTIME_UNAVAILABLE', "error_code": "ADVENTURE_RUNTIME_UNAVAILABLE", 'error': t("webui.services.adventure_commands.adventure_runtime_unavailable")}
    async with instance.authoritative_write() as write_entered, instance._lock:
        if not write_entered:
            return {"ok": False, "error_code": "REWRITE_IN_PROGRESS", "code": "REWRITE_IN_PROGRESS", "error": t("webui.services.adventure_commands.rewrite_in_progress")}
        if deps.get_instance is not None and deps.get_instance(instance.game_key) is not instance:
            return {"ok": False, "error_code": "STALE_RUN", "code": "STALE_RUN", "error": t("webui.services.adventure_commands.game_run_replaced")}
        error = deps.admission()
        if error:
            return error
        adventure_runtime_state.require_writable(instance)
        error = await deps.binding()
        if error:
            return error
        before = {
            "world_state": deepcopy(instance.world_state),
            "adventure_progress": deepcopy(adventure_runtime_state.progress(instance)),
            "economy": deepcopy(economy_state.state(instance)),
            "tactical_scene": tactical_scene.snapshot(instance),
        }
        try:
            if kind == 'adventure.node.complete':
                args = (instance, node_id.strip(), actor_uid, actor_uid)
                result = callback(*args, choice_id=choice_id) if choice_id else callback(*args)
            else:
                result = callback(instance, node_id.strip(), choice_id, actor_uid)
            await deps.save(instance)
        except BaseException as exc:
            instance.world_state = before["world_state"]
            adventure_runtime_state.replace_progress(instance, before["adventure_progress"])
            economy_state.replace_state(instance, before["economy"])
            tactical_scene.restore(instance, before["tactical_scene"])
            if isinstance(exc, asyncio.CancelledError) or not isinstance(exc, Exception):
                raise
            if isinstance(exc, (ValueError, KeyError, TypeError)):
                return {'ok': False, 'code': 'ADVENTURE_NODE_REJECTED', "error_code": "ADVENTURE_NODE_REJECTED", 'error': str(exc)}
            logger.exception('Adventure command failed and was restored')
            return {'ok': False, 'code': 'ADVENTURE_NODE_FAILED', 'error': t("webui.services.adventure_commands.settlement_failed_state_restored"), "error_code": "ADVENTURE_NODE_FAILED"}
    return {'ok': True, 'result': {'adventure_node' if kind == 'adventure.node.complete' else 'adventure_choice_request': result}}
