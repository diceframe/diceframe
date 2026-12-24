"""Stateless resolver for professional ruleset rests."""

from __future__ import annotations

import inspect
import secrets
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast

from src.engine import module_hooks
from src.engine.modules import game_config
from src.engine.staged_transaction import StagedGameTransaction, fork_domain_state
from src.engine.modules import ruleset_runtime
from src.engine.world_events import advance_game_time
from src.engine.world_state import clock_to_minutes, world_clock
from src.webui.ruleset_draft_validation import validate_draft_shape
from src.webui.ruleset_rest_projection import (
    REST_VOTES,
    public_rest_session,
    saved_rest_session,
    session_votes,
)
import src.webui.rest_plans as rest_plans
from src.localization.messages import t
from src.webui.errors import error_payload

if TYPE_CHECKING:
    from src.rulesets.registry import RulesetRuntimeRegistry


@dataclass(frozen=True)
class RulesetRestDependencies:
    load_rule_by_id: Callable[[str, str], Any | None]
    ruleset_registry: "RulesetRuntimeRegistry"


@dataclass(frozen=True)
class LiveRulesetRestDependencies:
    get_instance: Callable[[tuple[str, ...]], Any | None]
    parse_game_key: Callable[[str], tuple[str, ...]]
    save_instance: Callable[[Any], Awaitable[None]]
    load_rule_for_game: Callable[[Any], Any | None]
    ruleset_registry: "RulesetRuntimeRegistry"
    # Optional: re-evaluate Adventure gates and process due moments after
    # logical time moves. Rest still works when a caller does not wire it.
    advance_adventure_world: Callable[[Any], Any] | None = None


def resolve(
    dependencies: RulesetRestDependencies,
    rule_id: str,
    body: Any,
    language: str = "",
) -> dict[str, Any]:
    parsed = validate_draft_shape(body)
    character = parsed.get("character")
    rest = parsed.get("rest")
    hit_die_rolls = parsed.get("hit_die_rolls")
    if not isinstance(character, dict):
        raise ValueError("rest character must be a JSON object")
    if rest not in {"short", "long"}:
        raise ValueError("rest must be short or long")
    if hit_die_rolls is not None and not isinstance(hit_die_rolls, dict):
        raise ValueError("hit_die_rolls must be a JSON object")
    rule = dependencies.load_rule_by_id(rule_id, language)
    if rule is None:
        return {"ok": False, "code": "RULE_NOT_FOUND", "error": t("webui.services.ruleset_rest.rule_missing", rule_id=rule_id), "error_code": "RULE_NOT_FOUND"}
    runtime = dependencies.ruleset_registry.resolve(rule.template)
    method = getattr(runtime, "complete_rest", None)
    if not callable(method):
        return {
            "ok": False,
            "code": "RULESET_REST_UNAVAILABLE",
            "error": t("webui.services.ruleset_rest.no_professional_rest"), "error_code": "RULESET_REST_UNAVAILABLE",
        }
    result = method(
        rule, character, rest, hit_die_rolls,
        **_rest_options(runtime, parsed),
    )
    return {"ok": True, "rule_id": rule.rule_id, **result}


def _failure(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error_code": code, "code": code, "error": message, **extra}


def _rest_option_names(runtime: Any) -> frozenset[str]:
    """The ruleset-owned rest option contract; absent means "no extras"."""

    declared = getattr(runtime, "rest_option_names", ())
    if not isinstance(declared, (frozenset, set, tuple, list)):
        return frozenset()
    return frozenset(str(name) for name in declared)


def _rest_options(runtime: Any, parsed: dict[str, Any]) -> dict[str, Any]:
    """Forward only options the runtime explicitly declares.

    D&D's ``attunement`` is not a generic rest field: a ruleset that does not
    declare it never receives the kwarg, so the generic service stays free of
    ruleset-specific parameters.
    """

    return {
        name: parsed[name]
        for name in _rest_option_names(runtime)
        if name in parsed
    }


def prepared_spell_options(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
) -> dict[str, Any]:
    """Read-only preparation candidates for one seat's rest panel.

    A ruleset that does not implement the read (or a non-caster) still answers
    with ``ok: True`` and an empty policy: "this character has nothing to
    prepare" is not an error, and the panel needs to render that state rather
    than a failure banner.
    """

    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None:
        return _failure("GAME_NOT_FOUND", "游戏不存在")
    if user_id not in instance.players:
        return _failure("CHARACTER_NOT_FOUND", "角色不存在")
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return _failure("RULE_NOT_FOUND", "当前游戏规则不存在")
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError) as exc:
        return _failure("RULESET_RUNTIME_UNAVAILABLE", str(exc))
    method = getattr(runtime, "prepared_spell_options", None)
    if not callable(method):
        return {
            "ok": True, "spells": {
                "policy": None, "prepared_capacity": 0, "prepared_spell_refs": [],
                "spellbook_refs": [], "cantrip_capacity": 0, "cantrip_refs": [],
                "cantrips": [], "leveled_spells": [],
            },
        }
    character = instance.get_character_sheet(user_id)
    return {"ok": True, "spells": method(rule, character)}


async def submit_live(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
    body: Any,
) -> dict[str, Any]:
    """Dispatch the authoritative live rest operation for this game mode."""
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None:
        return _failure("GAME_NOT_FOUND", "游戏不存在")
    if game_config.solo_mode(instance):
        return await resolve_live(dependencies, game_key, user_id, body)
    return await resolve_live_party(dependencies, game_key, user_id, body)


def _set_rest_session(instance: Any, session: dict[str, Any]) -> None:
    ruleset_runtime.require_writable(instance)
    state = ruleset_runtime.state(instance)
    if not isinstance(state, dict):
        state = {}
        ruleset_runtime.replace_state(instance, state)
    state["rest_session"] = session


def _rest_hp(character: dict[str, Any]) -> int:
    """The HP the rest engine will gate on: canonical first, legacy card second."""

    canonical = character.get("ruleset_character")
    if isinstance(canonical, dict):
        resources = canonical.get("resources")
        hp = resources.get("hp") if isinstance(resources, dict) else None
        return hp if isinstance(hp, int) and not isinstance(hp, bool) else 0
    return int(character.get("hp", 0) or 0)


def _rest_eligible_uids(instance: Any) -> list[str]:
    """Only present, conscious characters need to opt into a party rest."""

    return sorted(
        uid for uid in instance.players
        if uid not in instance.away_players
        and instance.is_alive(uid)
        and _rest_hp(instance.get_character_sheet(uid)) > 0
    )


def _rest_tick(instance: Any) -> int:
    """Absolute logical minute of the world clock; 0 for an unset clock.

    Rests are stamped with this instead of ``datetime.now()``: the same save has
    to describe the same rest whenever, and from whatever machine, it is read.
    """

    minutes = clock_to_minutes(world_clock(getattr(instance, "world_state", None)))
    return minutes if isinstance(minutes, int) and minutes >= 0 else 0


class _RestDurationError(ValueError):
    """A runtime declared a rest duration the service cannot execute."""

    code = "REST_DURATION_INVALID"


def _rest_duration(
    runtime: Any, rest: str, character: dict[str, Any] | None = None,
) -> int:
    """Minutes this rest consumes for one character, as declared by the runtime.

    A runtime that declares only a ruleset-wide ``rest_duration_minutes(rest)``
    is still accepted; the character-aware form lets a species shorten only its
    own rest without changing the party's value.  A ruleset without the
    declaration models no elapsed time, so it advances nothing.
    """

    method = getattr(runtime, "rest_duration_minutes", None)
    if not callable(method):
        return 0
    positional: list[Any]
    try:
        positional = [
            parameter for parameter in inspect.signature(method).parameters.values()
            if parameter.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]
    except (TypeError, ValueError):
        positional = [None, None]
    if len(positional) >= 2:
        value = method(rest, character)
    else:
        value = method(rest)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _RestDurationError("rest duration must be a non-negative integer")
    return value


def _advance_rest_time(
    dependencies: "LiveRulesetRestDependencies", instance: Any, minutes: int,
) -> None:
    """Move the world clock and let Adventure gates and memory follow.

    The clock is a world op: it settles due events and processes in the same
    commit. Adventure gates and assistant memory are downstream consumers and
    would otherwise never see the time pass.
    """

    advance_game_time(
        instance, minutes,
        advance_adventure_world=dependencies.advance_adventure_world,
    )
    rule = dependencies.load_rule_for_game(instance)
    runtime = (
        dependencies.ruleset_registry.resolve(rule.template)
        if rule is not None else None
    )
    # 时钟跨过角色级休息计划的到期时刻：先结算到期的休息，再做失效清扫，
    # 让休息清掉的状态不被紧接着的清扫当成仍存续。装配层的时间步钩子可能
    # 已经结算过；结算按操作日志幂等。
    if rule is not None and runtime is not None:
        rest_plans.settle_due_rest_plans(instance, runtime=runtime, rule=rule)
    # Rest crosses hours: any field buff whose printed minute has passed must
    # go now, not wait for the next action.  The ruleset exposes one opaque
    # sweep, so this shared service never learns a concrete ruleset's events.
    sweep = getattr(runtime, "expire_world_clock", None)
    if callable(sweep):
        sweep(instance)


def _validate_hit_dice_counts(character: dict[str, Any], requested: Any) -> dict[str, int]:
    if requested is None:
        return {}
    if not isinstance(requested, dict):
        raise ValueError("hit_dice must be a JSON object")
    canonical = character.get("ruleset_character")
    canonical = canonical if isinstance(canonical, dict) else character
    available = canonical.get("resources", {}).get("hit_dice", {})
    if not isinstance(available, dict):
        raise ValueError("character hit dice are missing")
    result: dict[str, int] = {}
    for die, raw_count in requested.items():
        if isinstance(raw_count, bool):
            raise ValueError(f"hit_dice.{die} must be a non-negative integer")
        try:
            count = int(raw_count)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"hit_dice.{die} must be a non-negative integer") from exc
        if count < 0 or count > int(available.get(die, -1)):
            raise ValueError(f"not enough {die} Hit Point Dice")
        try:
            sides = int(str(die).removeprefix("d"))
        except ValueError as exc:
            raise ValueError(f"invalid hit die {die}") from exc
        if sides < 2:
            raise ValueError(f"invalid hit die {die}")
        if count:
            result[str(die)] = count
    return result


def _server_hit_die_rolls(character: dict[str, Any], requested: Any) -> dict[str, list[int]]:
    """Server-side Hit Die rolls, shared with per-character plan settlement."""

    return rest_plans.server_hit_die_rolls(character, requested)


def read_options(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
) -> dict[str, Any]:
    """Describe what a long rest requires or may change, without starting one.

    Read-only by contract: no lock, no revision bump, no rest session.  The
    panel uses this to draw its terrain and study pickers, so it must never be
    able to change the sheet even if the client calls it repeatedly.
    """

    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None:
        return _failure("GAME_NOT_FOUND", "游戏不存在")
    if user_id not in instance.players:
        return _failure("CHARACTER_NOT_FOUND", "角色不存在")
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return _failure("RULE_NOT_FOUND", "当前游戏规则不存在")
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError) as exc:
        return _failure("RULESET_RUNTIME_UNAVAILABLE", str(exc))
    method = getattr(runtime, "rest_options", None)
    if not callable(method):
        # A ruleset that models no rest choices is not an error: the panel
        # simply draws nothing extra.
        return {
            "ok": True,
            "rest_options": {"land_terrain": None, "free_cast": []},
            "rest_session": public_rest_session(instance),
            "rest_plans": rest_plans.public_rest_plans(instance),
        }
    character = instance.get_character_sheet(user_id)
    try:
        options = method(rule, character)
    except ValueError as exc:
        return _failure("REST_OPTIONS_UNAVAILABLE", str(exc))
    return {
        "ok": True,
        "rest_options": options,
        "rest_session": public_rest_session(instance),
        "rest_plans": rest_plans.public_rest_plans(instance),
    }


async def resolve_live(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
    body: Any,
    *,
    advance_time: bool = True,
) -> dict[str, Any]:
    """Resolve one character's rest.

    ``advance_time`` is off when a party settlement calls this per participant:
    the clock moves once for the whole party, at the DM's verdict, not once per
    character.
    """

    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None:
        return _failure("GAME_NOT_FOUND", "游戏不存在")
    async with instance.authoritative_write() as entered:
        if not entered:
            return _failure("REWRITE_IN_PROGRESS", t("webui.services.ruleset_rest.rewriting_wait_and_retry"))
        if dependencies.get_instance(instance.game_key) is not instance:
            return _failure("STALE_RUN", t("webui.services.ruleset_rest.game_restarted_refresh_and_retry"))
        return await _resolve_live_authority(
            dependencies, game_key, user_id, body, instance, advance_time=advance_time,
        )


async def _resolve_live_authority(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
    body: Any,
    instance: Any,
    *,
    advance_time: bool = True,
) -> dict[str, Any]:
    parsed = validate_draft_shape(body)
    rest = parsed.get("rest")
    if rest not in {"short", "long"}:
        return _failure("INVALID_REST", t("webui.services.ruleset_rest.rest_type_invalid"))
    if "hit_die_rolls" in parsed:
        return _failure(
            "CLIENT_ROLLS_FORBIDDEN", t("webui.services.ruleset_rest.dice_rolled_by_server"),
        )
    if rest == "long" and parsed.get("hit_dice"):
        return _failure("INVALID_REST", t("webui.services.ruleset_rest.long_rest_no_hit_dice"))
    if parsed.get("confirm_elapsed_time") is not True:
        return _failure("REST_CONFIRMATION_REQUIRED", t("webui.services.ruleset_rest.confirm_time_advance"))
    operation_id = str(parsed.get("operation_id") or "").strip()
    if not operation_id or len(operation_id) > 160:
        return _failure("INVALID_OPERATION_ID", t("webui.services.ruleset_rest.operation_id_required"))

    if user_id not in instance.players:
        return _failure("CHARACTER_NOT_FOUND", "角色不存在")
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return _failure("RULE_NOT_FOUND", t("webui.services.ruleset_rest.game_rule_missing"))
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError) as exc:
        return _failure("RULESET_RUNTIME_UNAVAILABLE", str(exc))
    method = getattr(runtime, "complete_rest", None)
    if not callable(method):
        return _failure("RULESET_REST_UNAVAILABLE", t("webui.services.ruleset_rest.no_professional_rest"))
    context_validator = getattr(runtime, "validate_rest_context", None)
    if callable(context_validator):
        try:
            context_validator(instance, user_id, rest)
        except ValueError as exc:
            return _failure("REST_NOT_AVAILABLE", str(exc))

    character = instance.get_character_sheet(user_id)
    revision = int(character.get("ruleset_revision", 0) or 0)
    raw_log = character.get("ruleset_operation_log")
    operation_log = deepcopy(raw_log) if isinstance(raw_log, list) else []
    previous = next((
        entry for entry in operation_log
        if isinstance(entry, dict) and entry.get("operation_id") == operation_id
    ), None)
    if previous is not None:
        if previous.get("kind") != "rest":
            return _failure(
                "OPERATION_ID_REUSED", t("webui.services.ruleset_rest.operation_id_reused"),
            )
        return {
            "ok": True, "rule_id": rule.rule_id, "game_key": game_key,
            "user_id": user_id, "revision": revision, "duplicate": True,
            "rest": previous.get("rest"), "events": deepcopy(previous.get("events") or []),
            "character": deepcopy(character),
        }
    raw_expected = parsed.get("expected_revision")
    if isinstance(raw_expected, bool):
        raw_expected = None
    try:
        expected_revision = int(raw_expected)
    except (TypeError, ValueError):
        return _failure(
            "INVALID_CHARACTER_REVISION",
            t("webui.services.ruleset_rest.expected_revision_required"),
        )
    if expected_revision != revision:
        return _failure(
            "STALE_CHARACTER_REVISION", t("webui.services.ruleset_rest.character_updated_elsewhere"),
            revision=revision,
        )
    if _rest_hp(character) < 1:
        return _failure("REST_NOT_AVAILABLE", t("webui.services.ruleset_rest.hp_required"))
    try:
        hit_die_rolls = _server_hit_die_rolls(
            character, parsed.get("hit_dice") if rest == "short" else None,
        )
        result = method(
            rule, character, rest, hit_die_rolls,
            **_rest_options(runtime, parsed),
        )
    except (TypeError, ValueError) as exc:
        return _failure("INVALID_REST", str(exc))
    try:
        # 时长在改任何状态之前就要问清楚：非法声明不该走成「人恢复了、时间没走」。
        minutes = _rest_duration(runtime, rest, character)
    except _RestDurationError as exc:
        return _failure(exc.code, str(exc))
    updated = deepcopy(character)
    updated.update(result["character"])
    updated["ruleset_revision"] = revision + 1
    operation_log.append({
        "operation_id": operation_id,
        "kind": "rest",
        "rest": rest,
        "events": deepcopy(result.get("events") or []),
        "revision": revision + 1,
    })
    updated["ruleset_operation_log"] = operation_log[-32:]
    try:
        ruleset_runtime.require_binding(instance, runtime.runtime_id)
    except ruleset_runtime.RulesetBindingError as exc:
        return _failure(exc.code, str(exc))
    # 推钟后的到期扫描经 apply_event_batch 写 ruleset_runtime 的 state 与事件
    # 账本，advance_adventure_world 还会写 adventure 模块槽；失败回滚必须覆盖
    # 整个持久化域，否则会留下「角色回来了但规则状态已推进」的半结算。
    before_domain = fork_domain_state(instance)
    instance.set_character_sheet(user_id, updated)
    registrar = getattr(runtime, "register_long_rest_heroic_inspiration_transfer", None)
    if callable(registrar):
        try:
            registrar(instance, user_id, character, rest, operation_id)
        except (TypeError, ValueError) as exc:
            instance.replace_persisted_state_from(before_domain)
            return _failure("INVALID_REST", str(exc))
    if advance_time:
        # 单人局没有第二个人可以裁决，玩家即 GM：结算与时间推进同一次权威写。
        try:
            _advance_rest_time(dependencies, instance, minutes)
        except Exception as exc:
            instance.replace_persisted_state_from(before_domain)
            return _failure("REST_TIME_ADVANCE_FAILED", f"游戏时间推进失败：{exc}"[:200])
    try:
        await dependencies.save_instance(instance)
    except Exception:
        instance.replace_persisted_state_from(before_domain)
        raise
    return {
        "ok": True, "rule_id": rule.rule_id, "game_key": game_key,
        "user_id": user_id, "revision": revision + 1, "duplicate": False,
        "rest": rest, "events": deepcopy(result.get("events") or []),
        "source_ref": result.get("source_ref"), "character": deepcopy(updated),
        "duration_minutes": minutes if advance_time else 0,
    }


async def _resolve_plan_action(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
    action: str,
) -> dict[str, Any]:
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None:
        return _failure("GAME_NOT_FOUND", "游戏不存在")
    live = cast(Any, instance)
    async with live.authoritative_write() as entered:
        if not entered:
            return _failure("REWRITE_IN_PROGRESS", t("webui.services.ruleset_rest.rewriting_wait_and_retry"))
        current = dependencies.get_instance(live.game_key)
        if current is not instance:
            return _failure("STALE_RUN", t("webui.services.ruleset_rest.game_restarted_refresh_and_retry"))
        async with live._lock:
            if user_id not in live.players:
                return _failure("CHARACTER_NOT_FOUND", "角色不存在")
            ruleset_runtime.require_writable(live)
            before_domain = fork_domain_state(live)
            plan = (
                rest_plans.pause_plan(live, user_id)
                if action == "pause"
                else rest_plans.resume_plan(live, user_id)
            )
            if plan is None:
                return _failure(
                    "REST_PLAN_NOT_ACTIVE",
                    t("webui.services.ruleset_rest.no_open_rest_plan"),
                )
            try:
                await dependencies.save_instance(live)
            except Exception:
                live.replace_persisted_state_from(before_domain)
                raise
            return {
                "ok": True,
                "rest_plan": plan,
                "rest_plans": rest_plans.public_rest_plans(live),
            }


async def pause_live_rest(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
) -> dict[str, Any]:
    """Interrupt one character's rest plan while keeping its remaining time."""

    return await _resolve_plan_action(dependencies, game_key, user_id, "pause")


async def resume_live_rest(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
) -> dict[str, Any]:
    """Continue a paused rest plan from its preserved remaining time."""

    return await _resolve_plan_action(dependencies, game_key, user_id, "resume")


async def resolve_live_party(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
    body: Any,
) -> dict[str, Any]:
    """Cast one character's ballot (or open a proposal) for a party rest."""

    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None:
        return _failure("GAME_NOT_FOUND", "游戏不存在")
    async with instance.authoritative_write() as entered:
        if not entered:
            return _failure("REWRITE_IN_PROGRESS", t("webui.services.ruleset_rest.rewriting_wait_and_retry"))
        if dependencies.get_instance(instance.game_key) is not instance:
            return _failure("STALE_RUN", t("webui.services.ruleset_rest.game_restarted_refresh_and_retry"))
        return await _resolve_live_party_authority(dependencies, game_key, user_id, body, instance)


def _rest_vote(parsed: dict[str, Any]) -> str | None:
    """The ballot this request casts; callers that omit it agree and join."""

    raw = parsed.get("vote")
    if raw is None:
        return "agree"
    if not isinstance(raw, str) or raw not in REST_VOTES:
        return None
    return raw


async def _resolve_live_party_authority(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
    body: Any,
    instance: Any,
) -> dict[str, Any]:
    parsed = validate_draft_shape(body)
    rest = parsed.get("rest")
    if rest not in {"short", "long"}:
        return _failure("INVALID_REST", t("webui.services.ruleset_rest.rest_type_invalid"))
    vote = _rest_vote(parsed)
    if vote is None:
        return _failure(
            "INVALID_REST_VOTE", t("webui.services.ruleset_rest.rest_vote_invalid"),
        )
    if "hit_die_rolls" in parsed:
        return _failure("CLIENT_ROLLS_FORBIDDEN", t("webui.services.ruleset_rest.dice_rolled_by_server"))
    if rest == "long" and parsed.get("hit_dice"):
        return _failure("INVALID_REST", t("webui.services.ruleset_rest.long_rest_no_hit_dice"))
    if parsed.get("confirm_elapsed_time") is not True:
        return _failure("REST_CONFIRMATION_REQUIRED", t("webui.services.ruleset_rest.confirm_time_advance"))
    operation_id = str(parsed.get("operation_id") or "").strip()
    if not operation_id or len(operation_id) > 160:
        return _failure("INVALID_OPERATION_ID", t("webui.services.ruleset_rest.operation_id_required"))

    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return _failure("RULE_NOT_FOUND", t("webui.services.ruleset_rest.game_rule_missing"))
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError) as exc:
        return _failure("RULESET_RUNTIME_UNAVAILABLE", str(exc))
    method = getattr(runtime, "complete_rest", None)
    if not callable(method):
        return _failure("RULESET_REST_UNAVAILABLE", t("webui.services.ruleset_rest.no_professional_rest"))
    # 只有「同意」票携带休息选项；其它票型没有可执行的选项载荷。
    rest_options = deepcopy(_rest_options(runtime, parsed)) if vote == "agree" else {}
    if vote == "agree":
        options_validator = getattr(runtime, "validate_rest_options", None)
        if callable(options_validator):
            try:
                options_validator(instance, user_id, rest, rest_options)
            except ValueError as exc:
                return _failure("REST_NOT_AVAILABLE", str(exc))
    if module_hooks.combat_view(instance)["combat_active"] or module_hooks.combat_view(instance)["combat_state"] == "active":
        return _failure("REST_NOT_AVAILABLE", t("webui.services.ruleset_rest.no_rest_in_combat"))

    async with instance._lock:
        if user_id not in instance.players:
            return _failure("CHARACTER_NOT_FOUND", "角色不存在")
        character = instance.get_character_sheet(user_id)
        if _rest_hp(character) < 1:
            return _failure("REST_NOT_AVAILABLE", t("webui.services.ruleset_rest.hp_required"))
        try:
            hit_dice = (
                _validate_hit_dice_counts(character, parsed.get("hit_dice"))
                if vote == "agree" and rest == "short" else {}
            )
        except ValueError as exc:
            return _failure("INVALID_REST", str(exc))

        # Work on a copy until the ballot is valid: a rejected vote must not
        # leave a half-written session behind.
        session = deepcopy(saved_rest_session(instance))
        status = str(session.get("status") or "idle")
        if status in {"idle", "completed", "error", "rejected"}:
            eligible_uids = _rest_eligible_uids(instance)
            if not eligible_uids:
                return _failure("REST_NOT_AVAILABLE", t("webui.services.ruleset_rest.no_living_characters"))
            # Preserve a pre-ledger writer's last verdict before replacing its
            # session, so upgrading does not reopen that replay window.
            old_decision = session.get("decision")
            if isinstance(old_decision, dict) and old_decision.get("operation_id"):
                ruleset_runtime.require_writable(instance)
                receipts = ruleset_runtime.state(instance).setdefault("rest_decision_receipts", [])
                if not any(row.get("operation_id") == old_decision["operation_id"] for row in receipts):
                    receipts.append({**deepcopy(old_decision), "session_id": session.get("session_id")})
            session = {
                "status": "collecting",
                "session_id": secrets.token_hex(16),
                "rest": rest,
                "required_uids": eligible_uids,
                "participants": {},
                "votes": {},
                "started_tick": _rest_tick(instance),
            }
        elif str(session.get("rest") or "") != rest:
            return _failure("REST_TYPE_MISMATCH", t("webui.services.ruleset_rest.other_rest_pending"))

        required = {
            uid for uid in session.get("required_uids", [])
            if uid in instance.players and uid not in instance.away_players
            and instance.is_alive(uid)
            and _rest_hp(instance.get_character_sheet(uid)) > 0
        }
        if user_id not in required:
            return _failure("REST_NOT_AVAILABLE", t("webui.services.ruleset_rest.character_not_in_party_rest"))
        ruleset_runtime.require_writable(instance)
        try:
            ruleset_runtime.require_binding(instance, runtime.runtime_id)
        except ruleset_runtime.RulesetBindingError as exc:
            return _failure(exc.code, str(exc))
        session["required_uids"] = sorted(required)
        participants = session.setdefault("participants", {})
        if not isinstance(participants, dict):
            participants = {}
            session["participants"] = participants
        votes = session_votes(session)
        session["votes"] = votes
        previous = participants.get(user_id)
        if isinstance(previous, dict) and previous.get("operation_id") == operation_id:
            return {
                "ok": True, "pending": True, "duplicate": True,
                "rest": rest, "rest_session": public_rest_session(instance),
            }
        revision = int(character.get("ruleset_revision", 0) or 0)
        raw_expected = parsed.get("expected_revision")
        try:
            expected_revision = int(raw_expected)
        except (TypeError, ValueError):
            return _failure("INVALID_CHARACTER_REVISION", t("webui.services.ruleset_rest.expected_revision_required"))
        if vote == "agree":
            if expected_revision != revision:
                return _failure("STALE_CHARACTER_REVISION", t("webui.services.ruleset_rest.character_updated_elsewhere"), revision=revision)
            if rest_plans.open_plan(instance, user_id) is not None:
                return _failure(
                    "REST_ALREADY_RESTING",
                    t("webui.services.ruleset_rest.rest_already_resting"),
                )
        entry: dict[str, Any] = {
            "operation_id": operation_id,
            "expected_revision": expected_revision,
            "vote": vote,
            "submitted_tick": _rest_tick(instance),
        }
        if vote == "agree":
            entry["hit_dice"] = hit_dice
            entry.update(rest_options)
        participants[user_id] = entry
        votes[user_id] = vote

        waiting = sorted(uid for uid in required if uid not in votes)
        disagree = sorted(uid for uid in required if votes.get(uid) == "disagree")
        agree_uids = sorted(uid for uid in required if votes.get(uid) == "agree")
        if waiting or disagree:
            status = "collecting"
            session.pop("awaiting_since_tick", None)
            session.pop("planned_minutes", None)
            session.pop("no_participants", None)
            session["duration_minutes"] = None
        elif not agree_uids:
            status = "completed"
            session["duration_minutes"] = 0
            session["resolved_tick"] = _rest_tick(instance)
            session["no_participants"] = True
            session.pop("awaiting_since_tick", None)
            session.pop("planned_minutes", None)
        else:
            planned: dict[str, int] = {}
            for uid in agree_uids:
                try:
                    planned[uid] = _rest_duration(
                        runtime, rest, instance.get_character_sheet(uid),
                    )
                except _RestDurationError as exc:
                    return _failure(exc.code, str(exc))
            was_awaiting = status == "awaiting_approval"
            status = "awaiting_approval"
            session["planned_minutes"] = planned
            session["duration_minutes"] = min(planned.values())
            session.pop("no_participants", None)
            if not was_awaiting or not isinstance(session.get("awaiting_since_tick"), int):
                session["awaiting_since_tick"] = _rest_tick(instance)
        session["status"] = status
        _set_rest_session(instance, session)
        await dependencies.save_instance(instance)
        if status == "completed":
            return {
                "ok": True, "pending": False, "resolved": True,
                "rest": rest, "rest_session": public_rest_session(instance),
            }
        return {
            "ok": True, "pending": True, "resolved": False,
            **({"awaiting_approval": True} if status == "awaiting_approval" else {}),
            "rest": rest, "rest_session": public_rest_session(instance),
        }


async def decide_live(
    dependencies: LiveRulesetRestDependencies,
    game_key: str,
    user_id: str,
    is_gm: bool,
    body: Any,
) -> dict[str, Any]:
    """DM verdict on a fully submitted party rest.

    Approval is where game time actually moves: the resolution of every
    participant and the clock advance commit together, so a failure in either
    leaves the whole party untouched.
    """

    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None:
        return _failure("GAME_NOT_FOUND", "游戏不存在")
    async with instance.authoritative_write() as entered:
        if not entered:
            return _failure("REWRITE_IN_PROGRESS", "GM 正在重写历史回合，请等待完成后重试")
        if dependencies.get_instance(instance.game_key) is not instance:
            return _failure("STALE_RUN", "对局已重开，请刷新后重试")
        return await _decide_authority(dependencies, instance, game_key, user_id, is_gm, body)


async def _decide_authority(
    dependencies: LiveRulesetRestDependencies,
    instance: Any,
    game_key: str,
    user_id: str,
    is_gm: bool,
    body: Any,
) -> dict[str, Any]:
    # Plan the whole party on an isolated aggregate. Per-character saves must
    # never publish a partially recovered party or a consumed verdict.
    async with instance._lock:
        transaction = StagedGameTransaction(instance)
        staged = transaction.staged

        async def defer_save(_instance: Any) -> None:
            pass

        staged_dependencies = replace(
            dependencies, get_instance=lambda _key: staged, save_instance=defer_save,
        )
        result = await _plan_decision(
            staged_dependencies, staged, game_key, user_id, is_gm, body,
        )
        if result.get("duplicate") or transaction.matches(staged):
            return result
        session = saved_rest_session(staged)
        if not result.get("ok"):
            # A failed time hook may also have changed module-owned outboxes
            # or adventure state. Publish only the failure session, not those
            # effects from the abandoned plan.
            staged.replace_persisted_state_from(transaction.before)
            _set_rest_session(staged, session)
        if session.get("decision", {}).get("operation_id"):
            state = ruleset_runtime.state(staged)
            state.setdefault("rest_decision_receipts", []).append({
                **deepcopy(session["decision"]),
                "session_id": session.get("session_id"),
            })
        transaction.publish(instance)
        try:
            await dependencies.save_instance(instance)
        except BaseException:
            transaction.rollback(instance)
            raise
        return result


async def _plan_decision(
    dependencies: LiveRulesetRestDependencies,
    instance: Any,
    game_key: str,
    user_id: str,
    is_gm: bool,
    body: Any,
) -> dict[str, Any]:
    parsed = validate_draft_shape(body)
    if "approve" not in parsed or not isinstance(parsed.get("approve"), bool):
        return _failure("INVALID_DECISION", "裁决必须明确 approve 为 true 或 false")
    approve = bool(parsed["approve"])
    operation_id = str(parsed.get("operation_id") or "").strip()
    if not operation_id or len(operation_id) > 160:
        return _failure("INVALID_OPERATION_ID", "裁决必须提供有效的 operation_id")
    if not is_gm:
        try:
            rule_for_title = dependencies.load_rule_for_game(instance)
        except Exception:  # noqa: BLE001 - the denial must not depend on rule I/O
            rule_for_title = None
        gm_title = str(
            (getattr(rule_for_title, "template", {}) or {}).get("gm_title") or "GM"
        )
        denied = error_payload(
            "webui.services.ruleset_rest.rest_decision_forbidden",
            gm_title=gm_title,
        )
        return _failure("REST_DECISION_FORBIDDEN", denied["error"])

    async with instance._lock:
        session = saved_rest_session(instance)
        # 幂等要先于状态检查：同一个 operation_id 重放时会话早已离开
        # awaiting_approval，若先判状态就会把一次成功的裁决报成失败。
        decision = session.get("decision")
        decision = deepcopy(decision) if isinstance(decision, dict) else {}
        receipts = ruleset_runtime.read_state(instance).get("rest_decision_receipts", [])
        if decision.get("operation_id") == operation_id or any(
            entry.get("operation_id") == operation_id
            for entry in receipts if isinstance(entry, dict)
        ):
            return {
                "ok": True, "duplicate": True, "rest_session": public_rest_session(instance),
            }
        if str(session.get("status") or "") != "awaiting_approval":
            return _failure("REST_NOT_AWAITING_APPROVAL", "当前没有等待裁决的队伍休息")
        rest = str(session.get("rest") or "")
        if rest not in {"short", "long"}:
            return _failure("INVALID_REST", "休息类型必须是 short 或 long")
        rule = dependencies.load_rule_for_game(instance)
        if rule is None:
            return _failure("RULE_NOT_FOUND", "当前游戏规则不存在")
        try:
            runtime = dependencies.ruleset_registry.resolve(rule.template)
        except (AttributeError, TypeError, ValueError) as exc:
            return _failure("RULESET_RUNTIME_UNAVAILABLE", str(exc))
        try:
            ruleset_runtime.require_writable(instance)
            ruleset_runtime.require_binding(instance, runtime.runtime_id)
        except ruleset_runtime.RulesetBindingError as exc:
            return _failure(exc.code, str(exc))
        decided_at = _rest_tick(instance)
        session["decision"] = {
            "operation_id": operation_id,
            "approve": approve,
            "by": user_id,
            "tick": decided_at,
        }
        if not approve:
            session["status"] = "rejected"
            session.pop("awaiting_since_tick", None)
            _set_rest_session(instance, session)
            await dependencies.save_instance(instance)
            return {
                "ok": True, "rejected": True, "rest_session": public_rest_session(instance),
            }
        required = {
            str(uid) for uid in session.get("required_uids", [])
            if str(uid) in instance.players
        }
        participants = session.get("participants")
        participants = participants if isinstance(participants, dict) else {}
        votes = session_votes(session)
        if (
            not required
            or not required.issubset(votes)
            or any(votes.get(uid) == "disagree" for uid in required)
        ):
            return _failure(
                "REST_NOT_AWAITING_APPROVAL",
                t("webui.services.ruleset_rest.rest_not_ready"),
            )
        agree_uids = sorted(uid for uid in required if votes.get(uid) == "agree")
        if not agree_uids or any(not isinstance(participants.get(uid), dict) for uid in agree_uids):
            return _failure(
                "REST_NOT_AWAITING_APPROVAL",
                t("webui.services.ruleset_rest.rest_not_ready"),
            )
        planned: dict[str, int] = {}
        for uid in agree_uids:
            try:
                planned[uid] = _rest_duration(runtime, rest, instance.get_character_sheet(uid))
            except _RestDurationError as exc:
                return _failure(exc.code, str(exc))
        session["planned_minutes"] = planned
        session["duration_minutes"] = min(planned.values())
        session["status"] = "resolving"
        _set_rest_session(instance, session)
        return await _settle_party(
            dependencies, instance, game_key, user_id, session, rest,
            set(agree_uids), participants, runtime, rule, planned,
        )


class _PartyRestProblem(ValueError):
    """A participant cannot start the voted rest right now."""


async def _party_rest_failed(
    dependencies: LiveRulesetRestDependencies,
    instance: Any,
    session: dict[str, Any],
    message: str,
    before_domain: dict[str, Any],
) -> dict[str, Any]:
    instance.replace_persisted_state_from(before_domain)
    session["status"] = "error"
    session["error"] = message
    _set_rest_session(instance, session)
    await dependencies.save_instance(instance)
    return _failure(
        "PARTY_REST_FAILED", message, rest_session=public_rest_session(instance),
    )


def _logged_rest(character: Any, operation_id: str) -> dict[str, Any] | None:
    raw = character.get("ruleset_operation_log") if isinstance(character, dict) else None
    if not operation_id or not isinstance(raw, list):
        return None
    for entry in reversed(raw):
        if (
            isinstance(entry, dict)
            and entry.get("operation_id") == operation_id
            and entry.get("kind") == "rest"
        ):
            return entry
    return None


async def _settle_party(
    dependencies: LiveRulesetRestDependencies,
    instance: Any,
    game_key: str,
    user_id: str,
    session: dict[str, Any],
    rest: str,
    agree_uids: set[str],
    participants: dict[str, Any],
    runtime: Any,
    rule: Any,
    planned: dict[str, int],
) -> dict[str, Any]:
    """Start one rest plan per agreeing character, then move the clock to the
    first due plan and settle whoever is due; failures roll the whole batch
    back so no partial recovery or clock advance escapes."""

    del game_key
    before_domain = fork_domain_state(instance)
    now = _rest_tick(instance)
    agree = sorted(agree_uids)
    advance_minutes = min((int(planned[uid]) for uid in agree), default=0)
    try:
        plans = rest_plans.saved_plans(instance)
        for uid in agree:
            item = participants.get(uid)
            if not isinstance(item, dict):
                raise _PartyRestProblem(t("webui.services.ruleset_rest.rest_not_ready"))
            character = instance.get_character_sheet(uid)
            if not isinstance(character, dict) or _rest_hp(character) < 1:
                raise _PartyRestProblem(t("webui.services.ruleset_rest.hp_required"))
            revision = int(character.get("ruleset_revision", 0) or 0)
            expected = item.get("expected_revision")
            if isinstance(expected, bool) or not isinstance(expected, int) or expected != revision:
                raise _PartyRestProblem(
                    t("webui.services.ruleset_rest.character_updated_elsewhere")
                )
            minutes = int(planned.get(uid, 0))
            plans[uid] = {
                "user_id": uid,
                "session_id": str(session.get("session_id") or ""),
                "rest": rest,
                "status": "active",
                "started_tick": now,
                "ends_tick": now + minutes,
                "total_minutes": minutes,
                "remaining_minutes": minutes,
                "operation_id": str(item.get("operation_id") or ""),
                "hit_dice": deepcopy(item.get("hit_dice") or {}) if rest == "short" else {},
                "options": _rest_options(runtime, item),
            }
        rest_plans.install_plans(instance, plans)
    except _PartyRestProblem as exc:
        return await _party_rest_failed(
            dependencies, instance, session, str(exc), before_domain,
        )
    try:
        # 时钟推进本身完成到点结算（装配层时间步钩子或 `_advance_rest_time`）。
        _advance_rest_time(dependencies, instance, advance_minutes)
        rest_plans.settle_due_rest_plans(instance, runtime=runtime, rule=rule)
    except Exception as exc:
        # 角色恢复与时间推进是同一次权威写：时钟走不动就整队回滚，
        # 不允许出现「人恢复了但时间没走」的半结算。
        message = t("webui.services.ruleset_rest.time_advance_failed", cause=str(exc))[:200]
        return await _party_rest_failed(
            dependencies, instance, session, message, before_domain,
        )
    current = _rest_tick(instance)
    after = rest_plans.saved_plans(instance)
    for uid in agree:
        plan = after.get(uid) or {}
        if plan.get("status") == "completed":
            continue
        ends = plan.get("ends_tick")
        if isinstance(ends, int) and not isinstance(ends, bool) and ends > current:
            continue  # 还没到点：留给下一个停靠点（例如更长的休息）
        reason = str(plan.get("error") or "") or t(
            "webui.services.ruleset_rest.rest_not_ready"
        )
        return await _party_rest_failed(
            dependencies, instance, session, reason, before_domain,
        )
    session["status"] = "completed"
    session["resolved_tick"] = _rest_tick(instance)
    session["duration_minutes"] = advance_minutes
    session.pop("awaiting_since_tick", None)
    session["error"] = ""
    _set_rest_session(instance, session)
    await dependencies.save_instance(instance)
    party_results: list[dict[str, Any]] = []
    own: dict[str, Any] = {}
    for uid in agree:
        operation_id = str((participants.get(uid) or {}).get("operation_id") or "")
        sheet = instance.get_character_sheet(uid) or {}
        logged = _logged_rest(sheet, operation_id)
        events = deepcopy((logged or {}).get("events") or [])
        party_results.append({
            "user_id": uid,
            "character_name": instance.players[uid].get("character_name", uid),
            "events": events,
            "completed": bool(logged),
            "rest": rest,
        })
        if uid == user_id and logged is not None:
            own = {
                "user_id": uid,
                "revision": int(sheet.get("ruleset_revision", 0) or 0),
                "character": deepcopy(sheet),
                "events": deepcopy(events),
                "rest": rest,
                "rule_id": str(getattr(rule, "rule_id", "") or ""),
            }
    return {
        **own,
        "ok": True,
        "pending": False,
        "resolved": True,
        "duration_minutes": advance_minutes,
        "party_results": party_results,
        "rest_session": public_rest_session(instance),
    }
