"""Authenticated Web/API boundary for authoritative ruleset gameplay intents."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import random
import secrets
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping

from src.webui.ruleset_draft_validation import validate_draft_shape
from src.adventures import binding_matches
from src.engine import module_hooks, progression
from src.engine.module_state import ModuleStateError
from src.engine.modules import (
    adventure_runtime_state,
    combat_transcript,
    economy_state,
    ruleset_runtime,
    session_stats,
    tactical_scene,
)
from src.engine.staged_transaction import fork_domain_state
from src.tactical_scene.codec import decode_tactical_scene_document
from src.tactical_scene.contract import TacticalSceneContractError
from src.tactical_scene.ops import PLACEABLE_UPDATE, TacticalSceneOpError
from src.webui.scene_board import scene_ambient, scene_lights
from src.webui.services.tactical_scene_ops import Broadcast, _broadcast_projection
from src.engine.action_gate import (
    GateRequest, ROUND_PROCESSING, SOURCE_INTENT, STRUCTURED_INTENT_POLICY,
    check_not_judging, check_seat_exists, evaluate,
)
from src.rulesets.automation import advance_automatic_intents
from src.rulesets.combat_narration import narrate_combat_batches, project_applied_batch
from src.rulesets.contracts import (
    AdventureBindingMigrationRuntime,
    AuthoritativeIntentHooks,
    AutomaticIntentRuntime,
    IntentResultProjectionRuntime,
    HostedIntentChoiceRuntime,
    TemporaryEncounterPlannerRuntime,
)
from src.rulesets.registry import RulesetRuntimeRegistry
from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter
from src.llm.seat_policy import SeatRuntime
from src.webui.services import adventure_commands, hosted_combat, ruleset_transactions
from src.localization.messages import t
from src.webui.errors import error_payload


logger = logging.getLogger("trpg")

_NS = "webui.services.ruleset_gameplay"


def _RNG_UNSET() -> Any:  # pragma: no cover - identity sentinel, never called
    raise NotImplementedError


def _default_rng() -> Any:
    return random.Random(secrets.randbits(128))


async def _await_runtime_call(runtime: Any, method: str, *args: Any) -> Any:
    """把可能阻塞的外部 ruleset RPC 卸到工作线程（P1-04）。

    RemoteRulesetRuntimeAdapter 的 stdio 等待是有界的同步阻塞；直接在事件
    循环上调用会拖住所有其它请求。进程内 runtime 会就地改写 instance 共享
    状态，必须留在事件循环上执行，不得移入线程。
    """
    call = getattr(runtime, method)
    if isinstance(runtime, RemoteRulesetRuntimeAdapter):
        return await asyncio.to_thread(call, *args)
    return call(*args)


@dataclass(frozen=True)
class RulesetGameplayDependencies:
    get_instance: Callable[[tuple[str, ...]], Any | None]
    parse_game_key: Callable[[str], tuple[str, ...]]
    load_rule_for_game: Callable[[Any], Any | None]
    ruleset_registry: RulesetRuntimeRegistry
    resolve_adventure_binding: Callable[..., dict[str, Any]]
    save_instance: Callable[[Any], Awaitable[None]]
    apply_memory_delta: Callable[[str, dict[str, Any], int], Awaitable[Any]] | None
    # AI 临时遭遇等只读 LLM 提案使用；None 表示环境没有可用的 AI 服务商。
    resolve_llm_client: Callable[[], Any | None] | None = None
    # Existing authoritative-intent HTTP seam for Adventure v2 completion.
    # The callback is explicit so this service never reaches through WebAPI.
    complete_adventure_node: Callable[[Any, str, str, str], dict[str, Any]] | None = None
    request_adventure_choice: Callable[[Any, str, str, str], dict[str, Any]] | None = None
    seat_runtime: SeatRuntime | None = None
    # 组合根晚绑定的 SSE 广播器：写回成功后按 viewer 白名单广播场景投影。
    # None 表示未接线——写回照常落库，只是不广播（与 scene-03 一致）。
    resolve_broadcast: Callable[[], Any | None] | None = None
    # 服务端权威 RNG 工厂。默认每个意图从 OS 熵取 128bit 种子的 random.Random：
    # - 可序列化（getstate DTO）：外部 ruleset runtime 的 stdio 适配器必须能
    #   把 rng 传给子进程——SystemRandom 显式不支持 getstate，直接崩溃（P0）；
    # - 不可预测：种子完全来自服务端熵，客户端选择的 intent_id 无法预知骰面；
    # - 幂等重试：收据身份只含规范化的 intent payload（不含 rng 状态），
    #   同 intent 重试命中同一收据，不重算也不产生"新骰面"。
    # 需要确定性回放的部署可显式注入 rng_factory。
    rng_factory: Callable[[], Any] = _RNG_UNSET
    # 共享世界时钟推进钩子；与 rest/ritual/travel 同一接缝。
    advance_adventure_world: Callable[[Any], Any] | None = None
    # L3c：可选的机制沙箱 hook 服务与按 runtime id 解析的效果绑定。
    # 两者为 None 时旧路径零变化（不加载目录、不调用 guest）。
    mechanics: Any | None = None
    mechanics_binding: Callable[[str], Any | None] | None = None

    def __post_init__(self) -> None:
        if self.rng_factory is _RNG_UNSET:
            # 构造期才解析模块接缝：测试可以 monkeypatch _default_rng。
            object.__setattr__(self, "rng_factory", _default_rng)


def _error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_code": code, "code": code, "error": message}


def _gate_error(code: str, message: str) -> dict[str, Any]:
    # Authority-gate rejections use the same shape as every other error body.
    return _error(code, message)


def _intent_write_error(
    instance: Any, requester_id: str, requester_is_gm: bool = False,
) -> dict[str, Any] | None:
    """Check live admission under the state lock, before any transaction writes."""
    code = evaluate(
        instance,
        GateRequest(actor_uid=requester_id, source=SOURCE_INTENT, requester_is_gm=requester_is_gm),
        STRUCTURED_INTENT_POLICY,
    )
    if not code:
        return None
    return _error(
        code, t("webui.services.ruleset_gameplay.round_processing_retry_later") if code == ROUND_PROCESSING else t("webui.services.ruleset_gameplay.player_not_in_game"),
    )


def _seat_actor_id(uid: str) -> str:
    """Map a seat uid to its authoritative combat actor identity.

    ``player:<uid>`` is the actor identity convention the engine and the ruleset
    layer already share (``src/engine/checks.py`` and
    ``src/webui/services/combat_extension.py`` build the same string).  Generic
    code must not import the concrete ruleset, so this one string convention is
    kept here and used only to answer "is it this seat's turn right now?".
    """

    return f"player:{uid}"


def _active_combat(instance: Any) -> dict[str, Any] | None:
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat") if isinstance(state, dict) else None
    if isinstance(combat, dict) and combat.get("status") == "active":
        return combat
    return None


def current_hosted_seat(dependencies: RulesetGameplayDependencies, instance: Any) -> str | None:
    if _active_combat(instance) is None:
        return None
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return None
    runtime = dependencies.ruleset_registry.resolve(rule.template)
    if not isinstance(runtime, HostedIntentChoiceRuntime):
        return None
    pending = runtime.next_automatic_intent(instance)
    actor = str((pending or {}).get("actor_id") or "")
    return actor.removeprefix("player:") if actor.startswith("player:") else None


async def _narrate_combat_beats(
    dependencies: RulesetGameplayDependencies, runtime: Any, instance: Any, batches: list[dict[str, Any]],
) -> None:
    await narrate_combat_batches(
        runtime, instance, batches,
        resolve_llm_client=dependencies.resolve_llm_client,
        save_instance=dependencies.save_instance,
        is_combat_active=lambda target: _active_combat(target) is not None,
    )


def _project_public_batch(
    runtime: Any, instance: Any, batch: dict[str, Any], applied: dict[str, Any],
) -> None:
    if applied.get("applied"):
        project_applied_batch(runtime, instance, batch)


def _automatic_segment(
    runtime: Any, instance: Any, rng: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The bounded server-owned automation ladder, or nothing without one."""

    if not isinstance(runtime, AutomaticIntentRuntime):
        return [], []
    return advance_automatic_intents(
        runtime, instance, rng,
        on_applied=lambda batch, applied: _project_public_batch(
            runtime, instance, batch, applied,
        ),
    )


async def _project_batch_memory(
    dependencies: RulesetGameplayDependencies,
    runtime: Any,
    instance: Any,
    batches: list[dict[str, Any]],
) -> None:
    """Best-effort long-term memory projection of already-persisted batches."""

    if not dependencies.apply_memory_delta or not batches:
        return
    memories: list[dict[str, Any]] = []
    for batch in batches:
        try:
            deltas = await _await_runtime_call(
                runtime, "memory_deltas_from_event_batch", batch, instance,
            )
        except Exception:
            logger.exception("Ruleset memory delta extraction failed")
            continue
        if isinstance(deltas, list):
            memories.extend(deltas)
    for memory in memories:
        try:
            await dependencies.apply_memory_delta(
                instance.memory_namespace, {"add": [memory]},
                progression.current_round(instance),
            )
        except Exception:
            # Long-term memory is a derived projection of the persisted
            # EventBatch. A projection failure must not roll back or
            # contradict the already-saved authoritative campaign state.
            logger.exception("Ruleset chapter-summary memory projection failed")


def _context(
    dependencies: RulesetGameplayDependencies,
    game_key: str,
    requester_id: str,
    requester_is_gm: bool,
    *, adventure_command: bool = False,
) -> tuple[Any, Any, Any, str, dict[str, Any] | None]:
    instance = dependencies.get_instance(
        dependencies.parse_game_key(game_key)
    )
    if instance is None:
        return None, None, None, "", _error("GAME_NOT_FOUND", t("webui.errors.game_not_found"))
    if not requester_id:
        return instance, None, None, "", _error("AUTH_REQUIRED", t("webui.services.ruleset_gameplay.game_session_required"))
    effective_requester = str(instance.gm_uid or "") if requester_is_gm else requester_id
    if not effective_requester:
        return instance, None, None, "", _error("GM_IDENTITY_MISSING", t("webui.services.ruleset_gameplay.gm_identity_missing"))
    code = evaluate(
        instance,
        GateRequest(actor_uid=requester_id, source=SOURCE_INTENT, requester_is_gm=requester_is_gm),
        # Shared by queries too. Write admission runs under the state lock,
        # after application-command authorization, to avoid a stale phase check.
        (check_seat_exists,),
    )
    if code:
        return instance, None, None, "", _error(code, t("webui.services.ruleset_gameplay.player_not_in_game"))
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return instance, None, None, effective_requester, _error(
            "RULE_NOT_FOUND", t("webui.services.ruleset_gameplay.game_rule_missing"),
        )
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except ValueError as exc:
        return instance, rule, None, effective_requester, _error(
            "RULESET_RUNTIME_UNAVAILABLE", str(exc),
        )
    if not runtime.capabilities.authoritative_intents and not adventure_command:
        return instance, rule, runtime, effective_requester, _error(
            "RULESET_INTENTS_UNAVAILABLE", t("webui.services.ruleset_gameplay.rule_uses_free_text_rounds"),
        )
    if not adventure_command or runtime.capabilities.versioned_state:
        binding = dict(ruleset_runtime.read_binding(instance) or {})
        if (
            binding.get("id") != runtime.runtime_id
            or not ruleset_runtime.binding_contract_compatible(binding, runtime)
        ):
            return instance, rule, runtime, effective_requester, _error(
                "RULESET_BINDING_MISMATCH", t("webui.services.ruleset_gameplay.save_not_bound_to_runtime"),
            )
    return instance, rule, runtime, effective_requester, None


def _combat_indices(instance: Any) -> tuple[int, int]:
    combat = _active_combat(instance) or {}
    raw_round = combat.get("round", 0)
    raw_turn = combat.get("turn_index", 0)
    round_index = raw_round if isinstance(raw_round, int) and not isinstance(raw_round, bool) else 0
    turn_index = raw_turn if isinstance(raw_turn, int) and not isinstance(raw_turn, bool) else 0
    return int(round_index), int(turn_index)


def mechanics_response_overlay(
    dependencies: RulesetGameplayDependencies,
    instance: Any,
    requester_id: str,
    requester_is_gm: bool,
) -> dict[str, Any]:
    """Additive mechanics projection (``mechanics_derived`` / ``mechanics_actions``).

    Only active when a hook service is injected and the requester owns a
    player entity.  Any failure is swallowed so the legacy gameplay response
    is never broken by a sandbox contribution.
    """

    service = dependencies.mechanics
    if service is None or not requester_id:
        return {}
    players = getattr(instance, "players", None)
    if not isinstance(players, Mapping) or requester_id not in players:
        return {}
    round_index, turn_index = _combat_indices(instance)
    subject_ref = f"player:{requester_id}"
    locale = str(getattr(instance, "language", "") or "en")
    overlay: dict[str, Any] = {}
    try:
        derived = service.derive_overlay(
            instance,
            subject_ref=subject_ref,
            viewer_is_gm=requester_is_gm,
            locale=locale,
            round_index=round_index,
            turn_index=turn_index,
        )
        overlay["mechanics_derived"] = dict(derived.derived)
    except Exception:
        logger.debug("mechanics derive overlay skipped", exc_info=True)
    try:
        actions = service.available_actions(
            instance,
            subject_ref=subject_ref,
            viewer_is_gm=requester_is_gm,
            locale=locale,
            scope="actor",
            round_index=round_index,
            turn_index=turn_index,
        )
        overlay["mechanics_actions"] = [dict(item) for item in actions.actions]
    except Exception:
        logger.debug("mechanics actions overlay skipped", exc_info=True)
    return overlay


async def _response(
    dependencies: RulesetGameplayDependencies,
    rule: Any,
    runtime: Any,
    instance: Any,
    requester_id: str,
    *, requester_is_gm: bool = False, result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    view = await _await_runtime_call(runtime, "gameplay_view", instance, requester_id, requester_is_gm)
    if isinstance(view, dict):
        view["combat_transcript"] = combat_transcript.visible(instance)
    actions = await _await_runtime_call(runtime, "available_intents", instance, requester_id)
    payload: dict[str, Any] = {
        "ok": True,
        "game_key": "|".join(instance.game_key),
        "rule_id": str(rule.rule_id),
        "ruleset_runtime": dependencies.ruleset_registry.describe(
            rule.template
        ).to_dict(),
        "gameplay": view,
        "available_actions": actions,
    }
    if result is not None:
        payload["result"] = await _viewer_result(
            runtime, instance, result, requester_id, requester_is_gm,
        )
    payload.update(mechanics_response_overlay(dependencies, instance, requester_id, requester_is_gm))
    return payload


async def _response_for_live_instance(
    dependencies: RulesetGameplayDependencies,
    rule: Any,
    runtime: Any,
    instance: Any,
    requester_id: str,
    *, requester_is_gm: bool = False, result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(runtime, RemoteRulesetRuntimeAdapter):
        async with instance._lock:
            target = fork_domain_state(instance)
    else:
        target = instance
    return await _response(
        dependencies, rule, runtime, target, requester_id,
        requester_is_gm=requester_is_gm, result=result,
    )


async def _viewer_result(
    runtime: Any, instance: Any, result: dict[str, Any],
    viewer_id: str, viewer_is_gm: bool,
) -> dict[str, Any]:
    """Let the ruleset decide what a viewer may see of a raw intent payload."""

    if isinstance(runtime, IntentResultProjectionRuntime):
        return await _await_runtime_call(
            runtime, "project_intent_result", instance, result, viewer_id, viewer_is_gm,
        )
    return result


def _restore_adventure_node_before_image(instance: Any, before: dict[str, Any]) -> None:
    """Put back world truth, Adventure progress and economy in capture order."""
    for field, value in before.items():
        if value is None:
            continue
        if field == "adventure_progress":
            adventure_runtime_state.replace_progress(instance, value)
        elif field == "economy":
            economy_state.replace_state(instance, value)
        else:
            setattr(instance, field, value)


async def _ensure_compatible_adventure_binding(
    dependencies: RulesetGameplayDependencies,
    runtime: Any,
    instance: Any,
) -> dict[str, Any] | None:
    binding = dict(getattr(instance, "adventure_binding", {}) or {})
    if not binding:
        return None
    try:
        args = (
            str(binding.get("adventure_id") or ""),
            runtime,
            str(getattr(instance, "world_id", "") or ""),
            str(getattr(instance, "language", "") or ""),
            str(binding.get("source_kind") or ""),
            str(binding.get("source_id") or ""),
        )
        try:
            expected = dependencies.resolve_adventure_binding(
                *args, rule_id=str(getattr(instance, "rule_id", "") or ""),
            )
        except TypeError:
            try:
                expected = dependencies.resolve_adventure_binding(*args)
            except TypeError:
                # Older standalone harnesses expose the original four-argument
                # resolver.  Production composition always uses the rule-aware
                # signature above; this branch cannot select a rule in a real
                # WebAPI process.
                expected = dependencies.resolve_adventure_binding(*args[:4])
    except ValueError as exc:
        return _error("INCOMPATIBLE_ADVENTURE", str(exc))
    # FIX-02 §4.2：形状感知比较——旧存档的 5 字段绑定与重新解析出的来源感知
    # 绑定视为同一包；只有包身份真的变了才进入迁移/失败路径。
    if binding_matches(binding, expected):
        return None
    if not isinstance(runtime, AdventureBindingMigrationRuntime):
        return _error(
            "INCOMPATIBLE_ADVENTURE",
            "bound adventure package is missing or has changed",
        )
    migrated = runtime.migrate_adventure_binding(instance, expected)
    if migrated is None:
        return _error(
            "INCOMPATIBLE_ADVENTURE",
            "bound adventure package is missing or has changed",
        )
    if migrated:
        await dependencies.save_instance(instance)
    return None



async def plan_temporary_encounter(
    dependencies: RulesetGameplayDependencies,
    game_key: str,
    requester_id: str,
    requester_is_gm: bool = False,
) -> dict[str, Any]:
    """AI 临时遭遇提案（GM-only，只读）：生成 → GM 预览 → 确认后才 combat.start。

    本函数不改 combat、不加 state version、不写 EventBatch / adventure /
    encounter catalog；生成失败完全无副作用。
    """

    instance, rule, runtime, effective_requester, error = _context(
        dependencies, game_key, requester_id, requester_is_gm,
    )
    if error:
        return error
    if not requester_is_gm:
        return _error("GM_ONLY", t("webui.services.ruleset_gameplay.temporary_encounter_gm_only"))
    if not isinstance(runtime, TemporaryEncounterPlannerRuntime):
        return _error(
            "TEMPORARY_ENCOUNTER_UNAVAILABLE",
            t("webui.services.ruleset_gameplay.temporary_encounter_unsupported"),
        )
    async with instance._lock:
        binding_error = await _ensure_compatible_adventure_binding(
            dependencies, runtime, instance,
        )
        if binding_error:
            return binding_error
        view = runtime.gameplay_view(instance, effective_requester, True)
        view_data = view if isinstance(view, dict) else {}
        access = view_data.get("encounter_access")
        combat = view_data.get("combat")
        request = view_data.get("encounter_request")
        if isinstance(combat, dict) and combat.get("status") == "active":
            return _error("COMBAT_ACTIVE", t("webui.services.ruleset_gameplay.combat_in_progress"))
        request_pending = isinstance(request, dict) and request.get("status") == "pending"
        # 标准自由对局没有叙事层 encounter_request；GM 从战斗工具
        # 明确点击 AI 生成时，sandbox capability 本身就是授权条件。
        # 活动冒险的未准备状态仍必须有待处理敌情，不能静默绕过剧情门槛。
        access_mode = str(access.get("mode") or "") if isinstance(access, dict) else ""
        if not request_pending and access_mode != "sandbox":
            return _error(
                "NO_PENDING_ENCOUNTER",
                t("webui.services.ruleset_gameplay.no_hostile_situation"),
            )
        if not isinstance(access, dict) or str(access.get("mode") or "") == "story":
            # 正式剧情遭遇永远优先：有绑定 preset 时绝不能用临时生成绕过。
            return _error(
                "STORY_ENCOUNTER_BOUND",
                t("webui.services.ruleset_gameplay.story_has_formal_encounter"),
            )
        requested_preset_id = (
            str(request.get("encounter_preset_id") or "")
            if isinstance(request, dict) and request_pending else ""
        )
        available_preset_ids = {
            str(item.get("id") or "")
            for item in (view_data.get("encounter_presets") or [])
            if isinstance(item, dict)
        }
        if requested_preset_id and requested_preset_id in available_preset_ids:
            return _error(
                "ENCOUNTER_ALREADY_PREPARED",
                t("webui.services.ruleset_gameplay.encounter_already_matched"),
            )
    llm_client = (
        dependencies.resolve_llm_client() if dependencies.resolve_llm_client else None
    )
    if llm_client is None:
        return _error("LLM_NOT_CONFIGURED", t("webui.services.ruleset_gameplay.no_ai_provider"))
    try:
        proposal = await runtime.plan_temporary_encounter(instance, llm_client)
    except ValueError as exc:
        return _error("TEMPORARY_ENCOUNTER_INVALID", str(exc))
    except Exception:
        logger.exception("AI temporary encounter planning failed")
        return _error(
            "LLM_REQUEST_FAILED",
            t("webui.services.ruleset_gameplay.temporary_encounter_ai_failed"),
        )
    if not isinstance(proposal, dict):
        return _error(
            "TEMPORARY_ENCOUNTER_INVALID",
            t("webui.services.ruleset_gameplay.temporary_encounter_invalid"),
        )
    return {"ok": True, "encounter": proposal}


async def available_actions(
    dependencies: RulesetGameplayDependencies,
    game_key: str,
    requester_id: str,
    requester_is_gm: bool = False,
) -> dict[str, Any]:
    instance, rule, runtime, effective_requester, error = _context(
        dependencies, game_key, requester_id, requester_is_gm,
    )
    if error:
        return error
    async with instance._lock:
        binding_error = await _ensure_compatible_adventure_binding(
            dependencies, runtime, instance,
        )
        if binding_error:
            return binding_error
        if isinstance(runtime, RemoteRulesetRuntimeAdapter):
            snapshot = fork_domain_state(instance)
        else:
            return await _response(
                dependencies, rule, runtime, instance, effective_requester,
                requester_is_gm=requester_is_gm,
            )
    return await _response(
        dependencies, rule, runtime, snapshot, effective_requester,
        requester_is_gm=requester_is_gm,
    )

class _SceneBoardError(ValueError):
    """The active scene cannot supply a square grid board."""


def _token_actor_id(token: Any) -> str:
    """The DiceFrame actor named by a token's explicit reference, never by name."""

    if not isinstance(token, dict):
        return ""
    ref = token.get("actor_ref")
    if not isinstance(ref, dict):
        return ""
    raw_id = str(ref.get("id") or "")
    if raw_id.startswith(("player:", "companion:", "enemy:")):
        return raw_id
    kind = str(ref.get("kind") or "")
    if kind in {"player", "companion", "enemy"} and raw_id:
        return f"{kind}:{raw_id}"
    return ""


def _scene_board_terrain(document: Mapping[str, Any]) -> dict[str, Any]:
    """The map's own ground, as the scene recorded it.

    It lives in ``flags`` because that is where a scene says something only one
    ruleset understands; the host does not interpret it, it only moves it into
    the board the ruleset reads.  Cells that are not a pair of integers are
    dropped here rather than refused: the ruleset already validates whatever
    reaches its board, and a hand-edited scene that names a stray cell should
    not make the whole combat unstartable.

    Empty for every scene that predates the layer, which is what keeps old
    saves replaying unchanged.  A level whose list is empty is dropped, so the
    board never claims "this map is clear here" -- it simply says nothing.
    """

    flags = document.get("flags") or {}
    block = (flags.get("dnd2024") or {}).get("board_terrain") or {}
    if not isinstance(block, Mapping):
        return {}
    terrain: dict[str, Any] = {}
    difficult = _int_cells(block.get("difficult"))
    if difficult:
        terrain["difficult"] = difficult
    obscured = block.get("obscured")
    if isinstance(obscured, Mapping):
        levels = {
            str(level): cells
            for level, raw_cells in obscured.items()
            if (cells := _int_cells(raw_cells))
        }
        if levels:
            terrain["obscured"] = levels
    deep_water = _int_cells(block.get("deep_water"))
    if deep_water:
        terrain["deep_water"] = deep_water
    return terrain


def _int_cells(raw: Any) -> list[list[int]]:
    """Whole cells from a stored list, dropping anything that is not one."""

    if not isinstance(raw, list):
        return []
    cells: list[list[int]] = []
    for cell in raw:
        if not isinstance(cell, (list, tuple)) or len(cell) != 2:
            continue
        x, y = cell
        if isinstance(x, int) and isinstance(y, int):
            cells.append([x, y])
    return cells


def _scene_grid_start(
    instance: Any,
    runtime: Any | None = None,
    *,
    scene_ref: str = "",
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Take the bound scene's square grid snapshot for an explicit combat.start.

    The ruleset never imports the scene package; this application service hands
    the grid over as plain data.  Pixels are converted to cells here.

    ``scene_ref`` names the board explicitly, which is how an encounter map is
    used without ever making it active.  An unknown ref is an error rather than
    a fall back to the active scene: a caller that asked for a board and got a
    different one has no way to notice, and the fight would start on the map
    the party was exploring.
    """

    if not scene_ref:
        scene_ref = tactical_scene.active_scene_ref(instance)
    if not isinstance(scene_ref, str) or not scene_ref:
        raise _SceneBoardError("no active Tactical Scene is bound")
    raw = tactical_scene.scenes(instance).get(scene_ref)
    if not isinstance(raw, dict):
        raise _SceneBoardError("the bound Tactical Scene is missing")
    try:
        document = decode_tactical_scene_document(raw)
    except TacticalSceneContractError as exc:
        raise _SceneBoardError(f"the bound Tactical Scene is invalid: {exc}") from exc
    grid = document["grid"]
    if str(grid.get("type") or "") != "square":
        raise _SceneBoardError("the bound scene is not a square grid")
    cell_px = int(grid.get("size") or 0)
    if cell_px <= 0:
        raise _SceneBoardError("the bound scene has no usable grid size")
    dimensions = document["dimensions"]
    width = int(dimensions["width"]) // cell_px
    height = int(dimensions["height"]) // cell_px
    if width <= 0 or height <= 0:
        raise _SceneBoardError("the bound scene has no complete grid cells")
    distance = float(grid.get("distance") or 0.0)
    cell_size = int(round(distance)) if distance > 0 else 5
    walls: list[dict[str, Any]] = []
    for key, wall in (document["placeables"].get("walls") or {}).items():
        restrictions = wall.get("restrictions") or {}
        endpoints = wall.get("endpoints") or {}
        walls.append({
            # The wall's stable identity, not its coordinates: a GM can drag an
            # endpoint mid-campaign, and a door state must survive that.
            "id": str(wall.get("canonical_id") or key),
            "x0": float(endpoints["x0"]) / cell_px,
            "y0": float(endpoints["y0"]) / cell_px,
            "x1": float(endpoints["x1"]) / cell_px,
            "y1": float(endpoints["y1"]) / cell_px,
            # 装配层不解释墙的语义，只回答「零不零」。FVTT 把 restriction 存成
            # 0/10/20/30/40（v12）或 0/1/2（早期导出），两套语汇唯一的共同点
            # 是「零 = 不挡」，所以归零在这一处发生，引擎往后只认布尔。
            "blocks_movement": int(restrictions.get("move", 0) or 0) != 0,
            "blocks_sight": int(restrictions.get("sight", 0) or 0) != 0,
            "blocks_light": int(restrictions.get("light", 0) or 0) != 0,
            # 门同样保留原始整数：`door` 是类型（0 无 / 1 门 / 2 暗门），
            # `door_state` 是状态（0 关 / 1 开 / 2 锁）。把它们变成词是
            # `normalize_board` 的事，那一步才知道「开」意味着四通道归零。
            "door": int(wall.get("door", 0) or 0) != 0,
            "door_state": int(wall.get("door_state", 0) or 0),
        })
    positions: dict[str, dict[str, Any]] = {}
    for token in (document["placeables"].get("tokens") or {}).values():
        actor_id = _token_actor_id(token)
        if not actor_id:
            continue
        anchor = token["position"]
        size = token.get("size") or {}
        positions[actor_id] = {
            "x": int(float(anchor["x"]) // cell_px),
            "y": int(float(anchor["y"]) // cell_px),
            "footprint": {
                "w": max(1, math.ceil(float(size.get("width") or 1))),
                "h": max(1, math.ceil(float(size.get("height") or 1))),
            },
        }
    # The ruleset owns its distance metric; the generic host never names one.
    # Runtimes that support grid combat must declare it, otherwise the generic
    # board says "grid" and the runtime's own board contract decides.
    distance_metric = str(
        getattr(runtime, "distance_metric", "") or "grid"
    )
    terrain = _scene_board_terrain(document)
    board = {
        "id": scene_ref, "width": width, "height": height,
        "cell_size": cell_size, "distance_metric": distance_metric, "walls": walls,
        # Only a scene that marks ground carries a terrain block; absence is
        # "this map has none", which is every board that predates it.
        **({"terrain": terrain} if terrain else {}),
        # The scene's baseline light and its lamps travel with the walls: all
        # are scene facts frozen here for a replay that has no scene to read.
        "ambient": scene_ambient(document),
        "lights": scene_lights(document, cell_px),
        # The revision captured here is the write-back fence: if the scene
        # moves under the combat, the final positions are not written back.
        "scene_revision": tactical_scene.revision(instance),
    }
    return board, positions


def _bind_grid_start_input(runtime: Any, instance: Any, intent: dict[str, Any]) -> dict[str, Any] | None:
    """Attach the scene-owned board; a client can never forge one."""

    if str(intent.get("type") or "") != "combat.start":
        return None
    intent.pop("board", None)
    intent.pop("spatial_positions", None)
    if str(intent.get("position_mode") or "") != "grid":
        intent.pop("position_mode", None)
        return None
    modes = getattr(getattr(runtime, "capabilities", None), "combat_spatial_modes", ())
    if "grid" not in modes:
        return _error("SPATIAL_MODE_UNAVAILABLE", "this rules runtime does not declare grid combat")
    requested = str(intent.pop("scene_ref", "") or "").strip()
    if requested and not _encounter_map_scene(instance, requested):
        # The ref only chooses which board to read; the board itself still comes
        # from the scene.  Refusing anything without the wilderness flag keeps a
        # client from opening a scene the encounter compiler never built.
        return _error(
            "TACTICAL_SCENE_BOARD_UNAVAILABLE",
            t("webui.services.ruleset_gameplay.scene_ref_not_an_encounter_map"),
        )
    try:
        board, positions = _scene_grid_start(instance, runtime, scene_ref=requested)
    except _SceneBoardError as exc:
        return _error("TACTICAL_SCENE_BOARD_UNAVAILABLE", str(exc))
    intent["board"] = board
    intent["spatial_positions"] = positions
    return None


def _encounter_map_scene(instance: Any, scene_ref: str) -> bool:
    """Whether ``scene_ref`` is an encounter map this game owns.

    Two conditions, both already recorded by the compiler: the scene exists in
    this instance, and it was built from a wilderness map definition.  A scene
    the GM authored by hand is not one of these, so it can only be started the
    old way, through ``active_scene_ref``.
    """

    raw = tactical_scene.scenes(instance).get(scene_ref)
    if not isinstance(raw, dict):
        return False
    flags = raw.get("flags") or {}
    block = flags.get("dnd2024") if isinstance(flags, dict) else None
    if not isinstance(block, dict):
        return False
    return isinstance(block.get("wilderness_variant"), dict)


def _ended_grid_combat(instance: Any) -> dict[str, Any] | None:
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat") if isinstance(state, dict) else None
    if not isinstance(combat, dict) or str(combat.get("status") or "") != "ended":
        return None
    if str(combat.get("position_mode") or "") != "grid":
        return None
    if not isinstance(combat.get("board"), dict):
        return None
    return combat


def _scene_write_plan(instance: Any, requester_is_gm: bool) -> dict[str, Any] | None:
    """Collect the placeable updates that leaving a grid combat owes the scene.

    ``None`` means nothing to do; ``{"error": result}`` is a refusal; otherwise
    the plan is ``{"scene_id", "revision", "updates"}``.  No state is written.
    """

    if not requester_is_gm:
        return None
    combat = _ended_grid_combat(instance)
    if combat is None:
        return None
    board = combat["board"]
    scene_ref = str(board.get("id") or "")
    expected = board.get("scene_revision")
    if not scene_ref:
        return {"error": {"ok": False, "code": "tactical_scene_not_found", "scene_id": None},
                "error_code": "tactical_scene_not_found"}
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 0:
        # A grid combat started before this fence existed never captured one;
        # never guess a revision just to make the write succeed.
        return {"error": {
            "ok": False, "code": "tactical_scene_revision_unknown",
            "scene_id": scene_ref,
        }, "error_code": "tactical_scene_revision_unknown"}
    raw = tactical_scene.scenes(instance).get(scene_ref)
    if not isinstance(raw, dict):
        return {"error": {
            "ok": False, "code": "tactical_scene_not_found", "scene_id": scene_ref,
        }, "error_code": "tactical_scene_not_found"}
    try:
        document = decode_tactical_scene_document(raw)
    except TacticalSceneContractError:
        return {"error": {
            "ok": False, "code": "tactical_scene_invalid_payload", "scene_id": scene_ref,
        }, "error_code": "tactical_scene_invalid_payload"}
    cell_px = int(document["grid"].get("size") or 0)
    if cell_px <= 0:
        return {"error": {
            "ok": False, "code": "tactical_scene_invalid_payload", "scene_id": scene_ref,
        }, "error_code": "tactical_scene_invalid_payload"}
    positions = combat.get("spatial_position") or {}
    updates: list[tuple[str, dict[str, Any]]] = []
    for token_id, token in sorted((document["placeables"].get("tokens") or {}).items()):
        actor_id = _token_actor_id(token)
        position = positions.get(actor_id) if actor_id else None
        if not isinstance(position, dict):
            continue
        moved = deepcopy(token)
        current_position = moved.get("position") or {}
        new_x = int(position["x"]) * cell_px
        new_y = int(position["y"]) * cell_px
        if current_position.get("x") == new_x and current_position.get("y") == new_y:
            continue
        moved["position"] = {**current_position, "x": new_x, "y": new_y}
        updates.append((str(token_id), moved))
    return {"scene_id": scene_ref, "revision": expected, "updates": updates}


async def _apply_scene_write_plan(
    instance: Any, plan: dict[str, Any],
    save_instance: Callable[[Any], Awaitable[None]],
) -> dict[str, Any]:
    """Apply one plan atomically; the caller already holds ``instance._lock``."""

    scene_ref = plan["scene_id"]
    expected = plan["revision"]
    updates = plan["updates"]
    if not updates:
        return {"ok": True, "scene_id": scene_ref, "revision": expected, "tokens": []}
    try:
        before = tactical_scene.snapshot(instance)
    except ModuleStateError:
        return {
            "ok": False, "code": "tactical_scene_invalid_payload",
            "scene_id": scene_ref,
        }
    revision = expected
    written: list[str] = []
    try:
        for token_id, moved in updates:
            summary = tactical_scene.apply_op(
                instance,
                {
                    "kind": PLACEABLE_UPDATE, "scene_id": scene_ref,
                    "collection": "tokens", "placeable_id": token_id,
                    "placeable": moved,
                },
                expected_revision=revision,
            )
            revision = int(summary["revision"])
            written.append(token_id)
    except TacticalSceneOpError as exc:
        # Stale revision or an invalid token: write nothing at all.
        tactical_scene.restore(instance, before)
        return {"ok": False, "code": exc.code, "scene_id": scene_ref}
    try:
        await save_instance(instance)
    except asyncio.CancelledError:
        tactical_scene.restore(instance, before)
        raise
    except Exception:
        tactical_scene.restore(instance, before)
        return {"ok": False, "code": "save_failed", "scene_id": scene_ref}
    return {
        "ok": True, "scene_id": scene_ref, "revision": revision, "tokens": written,
    }


async def write_back_combat_positions(
    instance: Any, *,
    get_instance: Callable[[Any], Any | None],
    save_instance: Callable[[Any], Awaitable[None]],
    requester_is_gm: bool,
    broadcast: Broadcast | None = None,
) -> dict[str, Any] | None:
    """Write final grid positions back to the bound scene after combat ends.

    Leaving combat hands authority back to the scene.  Every token whose
    explicit actor reference names a participant is moved through the
    ``placeable_update`` operation, fenced by the slot revision captured at
    combat start: if the scene changed during the combat nothing is written
    and the conflict is reported instead of being silently overwritten.
    Returns ``None`` when there is nothing to sync.
    """

    if not requester_is_gm:
        return None
    event: dict[str, Any] | None = None
    async with instance.authoritative_write() as entered:
        if not entered:
            return {"ok": False, "code": "rewrite_in_progress"}
        current = get_instance(instance.game_key)
        if current is None or current is not instance:
            return {"ok": False, "code": "stale_run"}
        async with instance._lock:
            plan = _scene_write_plan(instance, requester_is_gm)
            if plan is None:
                return None
            if "error" in plan:
                return plan["error"]
            sync = await _apply_scene_write_plan(instance, plan, save_instance)
            event = _scene_write_event(instance, sync)
    await _emit_scene_write_broadcast(broadcast, instance, event)
    return sync


def _scene_write_event(instance: Any, sync: dict[str, Any] | None) -> dict[str, Any] | None:
    """Snapshot the committed scene projection while the caller holds the lock.

    ``None`` means nothing changed on the scene, so there is nothing to broadcast.
    """

    if not sync or not sync.get("ok") or not sync.get("tokens"):
        return None
    scene_id = str(sync.get("scene_id") or "")
    raw = tactical_scene.scenes(instance).get(scene_id)
    document: dict[str, Any] | None = None
    if isinstance(raw, dict):
        try:
            document = decode_tactical_scene_document(raw)
        except (ModuleStateError, TacticalSceneContractError):
            document = None
    return {
        "game_key": "|".join(instance.game_key),
        "scene_id": scene_id,
        "revision": int(sync["revision"]),
        "document": document,
    }


async def _emit_scene_write_broadcast(
    broadcast: Broadcast | None,
    instance: Any,
    event: dict[str, Any] | None,
) -> None:
    """Best-effort scene-03 projection after the write is durable and locks are free."""

    if broadcast is None or event is None:
        return
    summary = {
        "scene_id": event["scene_id"],
        "revision": event["revision"],
        "operation": PLACEABLE_UPDATE,
    }
    try:
        await _broadcast_projection(
            broadcast, event["game_key"], instance, summary, event["document"],
        )
    except Exception:
        # The scene write is already durable; a failed projection must not turn
        # the committed intent into an error response.
        logger.exception("Scene write-back broadcast failed")


def _scene_write_gm_author(
    instance: Any, intent: dict[str, Any], requester_is_gm: bool,
) -> bool:
    # combat.end is GM-gated by the ruleset; a GM identity is GM authority even
    # when the transport did not flag the request as an owner session.
    return requester_is_gm or (
        str(intent.get("submitted_by") or "") == str(getattr(instance, "gm_uid", "") or "")
    )


def _scene_sync_needed(
    instance: Any, intent: dict[str, Any], combat_was_active: bool,
) -> bool:
    """Explicit ``combat.end`` or a fight that ended itself inside ``apply_batch``.

    Victory / party_defeated close the combat from the ruleset's own resolution;
    the transition is only new when the combat was active before this intent.
    """

    if str(intent.get("type") or "") == "combat.end":
        return True
    return combat_was_active and _ended_grid_combat(instance) is not None


def _scene_sync_author(
    instance: Any, intent: dict[str, Any], requester_is_gm: bool, combat_was_active: bool,
) -> bool:
    """Who authorizes this write-back.

    ``combat.end`` is attributed to its GM author.  An automatic victory is
    authored by the system observing the end, so a seat's killing blow still
    releases the scene without granting that seat scene-edit authority.
    """

    if str(intent.get("type") or "") == "combat.end":
        return _scene_write_gm_author(instance, intent, requester_is_gm)
    return _scene_sync_needed(instance, intent, combat_was_active)


async def _sync_scene_after_combat_end(
    dependencies: RulesetGameplayDependencies,
    instance: Any,
    intent: dict[str, Any],
    result: dict[str, Any],
    requester_is_gm: bool,
    *,
    combat_was_active: bool = False,
) -> None:
    """Hosted path: locks are free, so reuse the full authoritative entry."""

    if not _scene_sync_needed(instance, intent, combat_was_active):
        return
    broadcast = (
        dependencies.resolve_broadcast() if dependencies.resolve_broadcast else None
    )
    try:
        sync = await write_back_combat_positions(
            instance,
            get_instance=dependencies.get_instance,
            save_instance=dependencies.save_instance,
            requester_is_gm=_scene_sync_author(
                instance, intent, requester_is_gm, combat_was_active,
            ),
            broadcast=broadcast,
        )
    except Exception:
        logger.exception("Scene write-back after combat end failed")
        sync = {"ok": False, "code": "scene_writeback_failed"}
    if sync is not None:
        result["scene_sync"] = sync


def _preview_seed(intent: dict[str, Any]) -> int:
    """同一载荷的预览必须给出同一批骰面，否则覆盖层看起来像在骗人。

    只取**机械字段**：`intent_id` / `expected_version` / `submitted_by` 被排除——
    客户端每次尝试都会换一个 id，同一个法术放在同一处就是同一次预览。

    `entropy` / `entropy_source` 同样排除，而且理由更硬：熵是手势的指纹，若它参与
    预览种子，预览就会随每次手势变化——玩家可以反复预览直到看见想要的骰面再提交，
    "熵能被影响但不能被控制"当场失效。预览永远只用载荷机械字段，与那一次的流无关。
    """

    material = {
        key: value for key, value in intent.items()
        if key not in {
            "intent_id", "expected_version", "submitted_by",
            "entropy", "entropy_source",
        }
    }
    digest = hashlib.sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":"), default=str)
        .encode("utf-8")
    ).digest()
    return int.from_bytes(digest[:8], "big")


async def _preview_cast(
    instance: Any, runtime: Any, intent: dict[str, Any],
    requester_id: str, requester_is_gm: bool,
) -> dict[str, Any]:
    """在隔离副本上把这次施放算完，只返回事件，不应用、不落盘。

    "这次会罩住谁"在本仓只有一个答案（`area_intersects_position`），所以预览
    去问同一条链，而不是另算一份几何：校验、豁免、结算全都真的跑，唯一跳过的是
    最后一步 `apply_batch`。用 `fork_domain_state` 而不是"小心不要写"把这条
    保证变成结构性的——被解析的对象从来不是活的那个聚合。

    预览仍然是"替这个座位出手"的一次询问，所以写入路径的两件事它也照做：

    - actor 归一由调用方先做（`prepare_intent_submission`：非 GM 一律
      `player:<自己>`）。不做的话，客户端省略 `actor_id` 时预览会以"不是你的回合"
      拒绝一次真实施放会接受的施法；
    - `project_intent_result` 按观看者投影。写路径从不把原始批次发给非 GM
      （`visibility.public_intent_result` 会摘掉怪物数据块与 GM-only 的决策窗口），
      预览不投影就等于开了一条绕过它的旁路。
    - 非 GM **只拿名单**，不拿批次。批次里有每只怪的豁免加值与法术 DC——属性表
      是 GM 专属的；真实施放后看到它们是花了法术位的，而预览免费、可重复，
      批次一出服务端就成了一条零成本的侦察通道。前端本来就只读 `result.affected`。
    """

    if isinstance(runtime, RemoteRulesetRuntimeAdapter):
        # 远程运行时的 resolve 是同步 IPC（写路径用 `asyncio.to_thread` 跑它）；
        # fork 也要在锁内，与 `_response_for_live_instance` / `available_actions`
        # 的既有约定一致。
        async with instance._lock:
            staged = fork_domain_state(instance)
            version = int(ruleset_runtime.state(instance)["version"])
    else:
        staged = fork_domain_state(instance)
        version = int(ruleset_runtime.state(instance)["version"])
    rng = random.Random(_preview_seed(intent))
    try:
        if isinstance(runtime, RemoteRulesetRuntimeAdapter):
            resolved = await asyncio.to_thread(runtime.preview_intent, staged, intent, rng)
        else:
            resolved = runtime.resolve_intent(staged, intent, rng)
    except Exception:  # 运行时的契约是"坏意图是返回值"，这里兜住违约
        logger.exception("preview resolution raised for %s", intent.get("type"))
        return {
            **_error("PREVIEW_FAILED", "the preview could not be computed"),
            "preview": True,
        }
    if not resolved.get("ok"):
        return {
            **_error(
                str(resolved.get("code") or "INTENT_REJECTED"),
                str(resolved.get("error") or "intent was rejected"),
            ),
            "preview": True,
        }
    projected = await _viewer_result(
        runtime, instance,
        # `preview` 让 ruleset 的投影知道这是一次预览：它据此把"会罩住谁"
        # （`view.preview_affected`）算进结果。写路径不带这个键，所以名单
        # 只出现在预览上。取回后去掉标记，客户端只看顶层那个 `preview`。
        {"resolved_event_batches": [resolved["event_batch"]], "preview": True},
        requester_id, requester_is_gm,
    )
    if isinstance(projected, dict):
        projected.pop("preview", None)
        if not requester_is_gm:
            for key in ("resolved_event_batches", "event_batch"):
                projected.pop(key, None)
    return {
        "ok": True,
        "preview": True,
        # 客户端拿它和自己的 version 比：不一致说明这局在预览和确认之间动过，
        # 那份覆盖集合已经不作数了。它必须是**被预览的那一份**——投影是 `await`，
        # 等它回来再读活实例，这局可能已经推进了一版，客户端就比不出来了。
        "version": version,
        # `applied` 明写成 False：同一个 handler 的其它响应靠它区分"这次写成了"。
        "result": {**projected, "applied": False},
    }


async def _submit_mechanics_action(
    dependencies: RulesetGameplayDependencies,
    instance: Any,
    rule: Any,
    runtime: Any,
    requester_id: str,
    requester_is_gm: bool,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    """Route one ``mechanics.action`` intent through the staged runner (L3c)."""

    if dependencies.mechanics is None or dependencies.mechanics_binding is None:
        return _error(
            "mechanics_unavailable",
            t("webui.services.ruleset_gameplay.mechanics_unavailable"),
        )
    runtime_id = str(getattr(runtime, "runtime_id", "") or "")
    binding = dependencies.mechanics_binding(runtime_id)
    if binding is None:
        return _error(
            "mechanics_unavailable",
            t("webui.services.ruleset_gameplay.mechanics_unavailable"),
        )
    effective_requester = str(instance.gm_uid or "") if requester_is_gm else requester_id
    raw_intent = deepcopy(dict(body))
    raw_intent.pop("preview", None)
    raw_intent["submitted_by"] = effective_requester
    round_index, turn_index = _combat_indices(instance)

    async def preflight() -> dict[str, Any] | None:
        current = dependencies.get_instance(instance.game_key)
        if current is None or current is not instance:
            return _error("GAME_CHANGED", t("webui.services.ruleset_gameplay.game_replaced_refresh"))
        admission = _intent_write_error(current, requester_id, requester_is_gm)
        if admission:
            return admission
        if (
            ruleset_runtime.bound_runtime_id(current) != runtime.runtime_id
            or not ruleset_runtime.binding_contract_compatible(
                ruleset_runtime.read_binding(current), runtime,
            )
        ):
            return _error(
                "RULESET_BINDING_MISMATCH",
                t("webui.services.ruleset_gameplay.save_not_bound_to_runtime"),
            )
        progression.require_writable(current)
        session_stats.require_writable(current)
        ruleset_runtime.require_writable(current)
        if not current.run_writable():
            return _error(
                "run_not_writable",
                t("webui.services.ruleset_gameplay.run_not_writable"),
            )
        module_hooks.run(module_hooks.SEAT_PREFLIGHT, current)
        return await _ensure_compatible_adventure_binding(dependencies, runtime, current)

    outcome = await ruleset_transactions.execute_mechanics_action_transaction(
        instance,
        runtime,
        raw_intent,
        effective_requester=effective_requester,
        requester_is_gm=requester_is_gm,
        preflight=preflight,
        save_instance=dependencies.save_instance,
        mechanics=dependencies.mechanics,
        binding=binding,
        round_index=round_index,
        turn_index=turn_index,
        is_combat_active=lambda target: _active_combat(target) is not None,
    )
    if not outcome.ok:
        return outcome.error or _error("INTENT_REJECTED", "mechanics action was rejected")
    return await _response_for_live_instance(
        dependencies, rule, runtime, instance, effective_requester,
        requester_is_gm=requester_is_gm, result=outcome.result,
    )


async def submit_intent(
    dependencies: RulesetGameplayDependencies,
    game_key: str,
    requester_id: str,
    requester_is_gm: bool,
    body: Any,
) -> dict[str, Any]:
    is_adventure_command = isinstance(body, dict) and body.get('type') in {
        'adventure.node.complete', 'adventure.choice.request',
        'adventure.completion_suggestion.dismiss',
    }
    instance, rule, runtime, effective_requester, error = _context(
        dependencies, game_key, requester_id, requester_is_gm, adventure_command=is_adventure_command)
    if error:
        return error
    # 续走是 GM 的世界事务：关场景、结算耗时并推进时钟，不能走通用意图入口。
    if isinstance(body, dict) and str(body.get("type") or "") == "travel.resume":
        return _error("TRAVEL_REQUIRES_TRAVEL_ENDPOINT", "travel.resume must be submitted through the travel endpoint")
    # Adventure v2 completion is a GM-authorized application command that
    # deliberately reuses the normal authenticated intent endpoint.  It is not
    # a ruleset runtime event and therefore must be dispatched before the
    # concrete runtime validates its own intent vocabulary.
    if is_adventure_command:
        command = await adventure_commands.execute(
            adventure_commands.AdventureCommandDependencies(
                save=dependencies.save_instance,
                complete=dependencies.complete_adventure_node,
                request_choice=dependencies.request_adventure_choice,
                admission=lambda: _intent_write_error(instance, requester_id, requester_is_gm),
                binding=lambda: _ensure_compatible_adventure_binding(dependencies, runtime, instance),
                get_instance=dependencies.get_instance,
            ), instance, body, effective_requester, is_gm=requester_is_gm,
        )
        if not command["ok"]:
            return command
        return await _response_for_live_instance(
            dependencies, rule, runtime, instance, effective_requester,
            requester_is_gm=requester_is_gm, result=command["result"],
        )

    if isinstance(body, Mapping) and str(body.get("type") or "") == "mechanics.action":
        return await _submit_mechanics_action(
            dependencies, instance, rule, runtime, requester_id, requester_is_gm, body,
        )

    try:
        raw_intent = deepcopy(validate_draft_shape(body))
    except ValueError as exc:
        return _error("INVALID_INTENT_SHAPE", str(exc))
    raw_intent["submitted_by"] = effective_requester
    if not isinstance(runtime, AuthoritativeIntentHooks):
        return _error(
            "RULESET_INTENT_HOOKS_UNAVAILABLE",
            t("webui.services.ruleset_gameplay.runtime_missing_requester_boundary"),
        )
    if raw_intent.pop("preview", False):
        # 预览是只读的：问同一条链（否则就是第二套几何），但绝不落盘。
        # 只对施法有意义——其它意图没有"覆盖谁"可看，接受它只会让客户端以为
        # 自己预览到了东西。
        if str(raw_intent.get("type") or "") not in {
            "cast_spell", "class_capability",
        }:
            return _error(
                "PREVIEW_UNSUPPORTED",
                "only cast_spell and class_capability can be previewed",
            )
        # 不写盘，但仍然是"替这个座位出手"的询问：座位与"正在判定中"两道门要和
        # 写入一致，否则预览会承诺一次必然被拒的施放（`require_writable` 那几道
        # 关卡是关于"能不能写"，预览跳过它们不产生偏差）。
        admission = _intent_write_error(instance, requester_id, requester_is_gm)
        if admission:
            return {**admission, "preview": True}
        # 写入路径在规划阶段做同样的归一（`ruleset_transactions`）；预览要预测的
        # 是**真实施放**会做什么，所以这一步不能省。
        prepared = runtime.prepare_intent_submission(
            raw_intent, effective_requester, requester_is_gm, instance,
        )
        if not isinstance(prepared, dict):
            return {
                **_error("INVALID_INTENT_SHAPE", "runtime returned invalid prepared intent"),
                "preview": True,
            }
        return await _preview_cast(
            instance, runtime, prepared, effective_requester, requester_is_gm,
        )
    is_sequential_action = str(raw_intent.get("type") or "") == "sequential_action"

    async def preflight() -> dict[str, Any] | None:
        current = dependencies.get_instance(instance.game_key)
        if current is None or current is not instance:
            return _error("GAME_CHANGED", t("webui.services.ruleset_gameplay.game_replaced_refresh"))
        admission = _intent_write_error(current, requester_id, requester_is_gm)
        if admission:
            return admission
        if (
            ruleset_runtime.bound_runtime_id(current) != runtime.runtime_id
            or not ruleset_runtime.binding_contract_compatible(
                ruleset_runtime.read_binding(current), runtime,
            )
        ):
            return _error(
                "RULESET_BINDING_MISMATCH",
                t("webui.services.ruleset_gameplay.save_not_bound_to_runtime"),
            )
        progression.require_writable(current)
        session_stats.require_writable(current)
        ruleset_runtime.require_writable(current)
        if not current.run_writable():
            return _error(
                "run_not_writable",
                t("webui.services.ruleset_gameplay.run_not_writable"),
            )
        module_hooks.run(module_hooks.SEAT_PREFLIGHT, current)
        return await _ensure_compatible_adventure_binding(dependencies, runtime, current)

    if dependencies.seat_runtime is not None and isinstance(runtime, HostedIntentChoiceRuntime) and not is_sequential_action:
        def _prepare_hosted_initial(staged: Any, draft: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
            prepared = runtime.prepare_intent_submission(
                deepcopy(draft), effective_requester, requester_is_gm, staged,
            )
            if not isinstance(prepared, dict):
                return None, _error("INVALID_INTENT_SHAPE", "runtime returned invalid prepared intent")
            board_error = _bind_grid_start_input(runtime, staged, prepared)
            if board_error:
                return None, board_error
            return prepared, None

        def _mark_hosted_seat(staged: Any) -> None:
            if (
                not requester_is_gm
                and effective_requester in staged.players
                and not module_hooks.seat_has_acted(staged, effective_requester)
            ):
                module_hooks.run(
                    module_hooks.SEAT_ACTED, staged, effective_requester,
                    module_hooks.SEAT_SOURCE_INTENT,
                )

        planned = await hosted_combat.plan_and_commit(
            instance, runtime, dependencies.seat_runtime, preflight=preflight,
            save=dependencies.save_instance, initial_intent=raw_intent,
            prepare_initial=_prepare_hosted_initial,
            on_initial_applied=_mark_hosted_seat,
            rng_factory=dependencies.rng_factory,
            is_combat_active=lambda target: _active_combat(target) is not None,
            project_batch=lambda staged, b, a: _project_public_batch(runtime, staged, b, a),
        )
        if not planned.get("ok"):
            return planned
        result = planned["result"]
        if planned.get("committed") and planned.get("applied"):
            await _project_batch_memory(dependencies, runtime, instance, planned["batches"])
            await _sync_scene_after_combat_end(
                dependencies, instance, planned.get("intent") or raw_intent, result,
                requester_is_gm,
                combat_was_active=bool(planned.get("combat_was_active", False)),
            )
            await _narrate_combat_beats(dependencies, runtime, instance, planned.get("batches") or [])
        return await _response_for_live_instance(
            dependencies, rule, runtime, instance, effective_requester,
            requester_is_gm=requester_is_gm, result=result,
        )

    outcome = await ruleset_transactions.execute_intent_transaction(
        instance,
        runtime,
        raw_intent,
        effective_requester=effective_requester,
        requester_is_gm=requester_is_gm,
        preflight=preflight,
        bind_grid_start=_bind_grid_start_input,
        project_public_batch=_project_public_batch,
        automatic_segment=_automatic_segment,
        save_instance=dependencies.save_instance,
        rng_factory=dependencies.rng_factory,
        is_combat_active=lambda target: _active_combat(target) is not None,
        advance_adventure_world=dependencies.advance_adventure_world,
    )
    if not outcome.ok:
        return outcome.error or _error("INTENT_REJECTED", "intent was rejected")
    result = outcome.result or {}
    if outcome.committed and outcome.applied:
        memory_target = outcome.post_snapshot if outcome.post_snapshot is not None else instance
        await _project_batch_memory(
            dependencies, runtime, memory_target, list(outcome.memory_batches),
        )
        await _sync_scene_after_combat_end(
            dependencies, instance, outcome.intent, result, requester_is_gm,
            combat_was_active=outcome.combat_was_active,
        )
        await _narrate_combat_beats(dependencies, runtime, instance, list(outcome.memory_batches or []))
    return await _response_for_live_instance(
        dependencies, rule, runtime, instance, effective_requester,
        requester_is_gm=requester_is_gm, result=result,
    )


async def resume_authoritative_combat(
    dependencies: RulesetGameplayDependencies,
    game_key: str,
    seat_uid: str,
) -> dict[str, Any]:
    """控制权变更后，立刻把该席位的权威回合走完。

    这是 B8 的唯一入口：``next_automatic_intent()`` 已经能识别
    「此刻由 AI 托管的 ``player:<uid>``」，这里只补上触发时机——控制权刚写入
    就复用同一条确定性自动阶梯，直到轮到真人、战斗结束或没有自动意图为止，
    而不是等某个人再点一次攻击。

    ``handled=False`` 表示本局不是权威意图运行时（例如自由文本规则），调用方
    应当继续走探索回合的推进边界。**绝不**替不属于该席位的 actor 出手：只有
    ``next_automatic_intent()`` 现在给出的 actor 就是该席位时才继续，所以
    "当前 actor 不是这个 PC" 时不会有任何状态变化（B17 第二种情形）。

    失败时回滚整段事务并返回结构化错误，不半提交（B19）。
    """

    instance = dependencies.get_instance(
        dependencies.parse_game_key(game_key)
    )
    if instance is None:
        return {
            "ok": False, "handled": True, "resumed": False,
            "error_code": "GAME_NOT_FOUND", "error": t("webui.errors.game_not_found"),
        }
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        # 没有规则就没有权威意图；交给探索回合的边界处理。
        return {"ok": True, "handled": False, "resumed": False, "reason": "no_rule"}
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except ValueError as exc:
        return {
            "ok": False, "handled": True, "resumed": False,
            "error_code": "RULESET_RUNTIME_UNAVAILABLE", "error": str(exc),
        }
    if not runtime.capabilities.authoritative_intents or _active_combat(instance) is None:
        return {
            "ok": True, "handled": False, "resumed": False,
            "reason": "not_authoritative_combat",
        }
    if not isinstance(runtime, AutomaticIntentRuntime):
        return {
            "ok": True, "handled": True, "resumed": False,
            "reason": "no_automatic_intent_runtime",
        }

    async def resume_preflight() -> dict[str, Any] | None:
        current = dependencies.get_instance(instance.game_key)
        if current is None or current is not instance:
            return _error("GAME_CHANGED", t("webui.services.ruleset_gameplay.game_replaced_refresh"))
        code = check_not_judging(current, GateRequest(actor_uid=seat_uid, source=SOURCE_INTENT))
        if code:
            return _error(code, t("webui.services.ruleset_gameplay.round_processing_retry_later"))
        if (
            ruleset_runtime.bound_runtime_id(current) != runtime.runtime_id
            or not ruleset_runtime.binding_contract_compatible(
                ruleset_runtime.read_binding(current), runtime,
            )
        ):
            return _error(
                "RULESET_BINDING_MISMATCH",
                t("webui.services.ruleset_gameplay.save_not_bound_to_runtime"),
            )
        progression.require_writable(current)
        session_stats.require_writable(current)
        ruleset_runtime.require_writable(current)
        # The automatic ladder is a gameplay write.  It must respect the same
        # ENDED/frozen-run gate as authoritative_write(administrative=False),
        # rather than relying on the commit gate alone (or bypassing it).
        if not current.run_writable():
            return _error(
                "run_not_writable",
                t("webui.services.ruleset_gameplay.run_not_writable"),
            )
        return await _ensure_compatible_adventure_binding(dependencies, runtime, current)

    if dependencies.seat_runtime is not None and isinstance(runtime, HostedIntentChoiceRuntime):
        planned = await hosted_combat.plan_and_commit(
            instance, runtime, dependencies.seat_runtime, preflight=resume_preflight,
            save=dependencies.save_instance, resume_uid=seat_uid,
            rng_factory=dependencies.rng_factory,
            project_batch=lambda staged, b, a: _project_public_batch(runtime, staged, b, a),
        )
        if planned.get("ok") and planned.get("resumed"):
            await _project_batch_memory(dependencies, runtime, instance, planned["batches"])
            await _narrate_combat_beats(dependencies, runtime, instance, planned.get("batches") or [])
            return {"ok": True, "handled": True, "resumed": True,
                    "automatic_event_batches": planned["result"]["automatic_event_batches"],
                    "automatic_results": planned["result"]["automatic_results"]}
        return {**planned, "handled": True, "resumed": False,
                **({"error_code": planned.get("code")} if not planned.get("ok") else {})}

    resume_outcome = await ruleset_transactions.execute_automatic_resume_transaction(
        instance,
        runtime,
        game_key=game_key,
        seat_uid=seat_uid,
        expected_actor_id=_seat_actor_id(seat_uid),
        preflight=resume_preflight,
        automatic_segment=_automatic_segment,
        save_instance=dependencies.save_instance,
        rng_factory=dependencies.rng_factory,
    )
    if not resume_outcome.ok:
        return resume_outcome.error or {
            **error_payload(f"{_NS}.automatic_turn_failed", code="AUTOMATIC_TURN_FAILED"),
            "code": "AUTOMATIC_TURN_FAILED",
            "handled": True, "resumed": False,
        }
    if not resume_outcome.resumed:
        return {
            "ok": True, "handled": True, "resumed": False,
            "reason": resume_outcome.reason or "not_this_seat",
        }
    automatic_batches = list(resume_outcome.automatic_batches)
    automatic_results = list(resume_outcome.automatic_results)
    projection_target = (
        resume_outcome.post_snapshot if resume_outcome.post_snapshot is not None else instance
    )
    await _project_batch_memory(
        dependencies, runtime, projection_target, automatic_batches,
    )
    await _narrate_combat_beats(dependencies, runtime, instance, automatic_batches)
    # Seat-control callers are not necessarily the GM: project as that seat.
    return {
        "ok": True,
        "handled": True,
        "resumed": True,
        **await _viewer_result(
            runtime, projection_target,
            {
                "automatic_event_batches": automatic_batches,
                "automatic_results": automatic_results,
            },
            seat_uid, False,
        ),
    }

