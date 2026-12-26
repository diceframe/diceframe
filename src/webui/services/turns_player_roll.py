"""Solo narrative player-roll confirmation helpers split out of ``turns.py``."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from src.commands.round_checks import CheckPreparationError
from src.engine.economy import has_blocking_economy_decision
from src.engine.game_state import GameState
from src.engine import check_decisions
from src.engine.modules import checks
from src.localization.messages import t

if TYPE_CHECKING:
    from src.engine.game_instance import GameInstance
    from src.webui.services.turns import NarrationDelta, NarrationReset, TurnDependencies, TurnResult

_NS = "webui.services.turns"


def _result(payload: dict[str, Any], status: int = 200) -> dict[str, Any]:
    return {"status": status, "payload": payload}


def player_roll_wait() -> dict[str, Any]:
    return _result({"ok": True, "phase": "awaiting_player_roll", "advanced": False})


def roll_conflict(key: str) -> dict[str, Any]:
    return _result({"ok": False, "error": t(f"{_NS}.{key}"), "error_code": key}, 409)


def player_roll_resolvable(
    dependencies: "TurnDependencies",
    instance: "GameInstance",
    pending: dict[str, Any],
) -> bool:
    if dependencies.prepare_round_checks_ai is None:
        return False
    want_runtime = bool(pending.get("runtime"))
    rule = dependencies.load_rule_for_game(instance)
    if not want_runtime:
        if rule is None:
            return True
        try:
            runtime = dependencies.ruleset_registry.resolve(rule.template)
        except ValueError:
            return True
        return not bool(getattr(getattr(runtime, "capabilities", None), "narrative_checks", False))
    if rule is None:
        return False
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except ValueError:
        return False
    return bool(getattr(getattr(runtime, "capabilities", None), "narrative_checks", False))


async def confirm_player_roll(
    dependencies: "TurnDependencies",
    instance: "GameInstance",
    game_key: str,
    actor_uid: str,
    roll_token: str,
    *,
    on_delta: "NarrationDelta | None",
    on_reset: "NarrationReset | None",
    arm_decision_timeouts: Callable[["TurnDependencies", "GameInstance"], None],
    notify_checks_changed: Callable[["NarrationDelta | None"], Awaitable[None]],
    pending_luck_payload: Callable[["GameInstance"], dict[str, Any]],
    retry_external_economy_effects: Callable[["TurnDependencies", "GameInstance"], Awaitable[None]],
    auto_reward_cap: Callable[["TurnDependencies", "GameInstance"], int],
    visible_economy_proposals: Callable[["GameInstance", str], list[dict[str, Any]]],
    continue_after_decision: Callable[..., Awaitable["TurnResult"]],
) -> "TurnResult":
    # Serialize duplicate clicks across tabs before invoking the runtime RNG.
    async with instance.authoritative_write() as writable:
        pending = checks.player_roll(instance)
        if (
            not writable
            or instance.state != GameState.ACTIVE_JUDGMENT
            or not pending
            or pending["token"] != roll_token
            or dependencies.get_instance(instance.game_key) is not instance
        ):
            return roll_conflict("player_roll_stale")
        if checks.player_roll_waiting(instance):
            prepare = dependencies.prepare_round_checks_ai
            if prepare is None:
                return roll_conflict("player_roll_unavailable")
            try:
                await prepare(instance, roll_token=roll_token)
            except CheckPreparationError:
                return roll_conflict("player_roll_unavailable")
            if checks.player_roll_waiting(instance):
                return roll_conflict("player_roll_unavailable")
        # A repeat after a failed save can resume from the committed dice;
        # once persisted, consume the token so replays cannot reset luck timers.
        await dependencies.save_instance(instance)
        checks.clear_player_roll(instance)
        waiting_for_choice = check_decisions.pending_any(instance)
        if waiting_for_choice:
            arm_decision_timeouts(dependencies, instance)
    await notify_checks_changed(on_delta)
    if waiting_for_choice:
        return _result(pending_luck_payload(instance))
    await retry_external_economy_effects(dependencies, instance)
    if has_blocking_economy_decision(
        instance, auto_reward_gold_cap=auto_reward_cap(dependencies, instance),
    ):
        return _result({
            "ok": True,
            "phase": "economy",
            "advanced": False,
            "check_result": checks.last_check(instance),
            "check_results": list(checks.last_checks(instance)),
            "economy_proposals": visible_economy_proposals(instance, actor_uid),
        })
    return await continue_after_decision(
        dependencies, game_key, actor_uid, {"ok": True, "ready_to_resolve": True},
        on_delta=on_delta, on_reset=on_reset,
    )
