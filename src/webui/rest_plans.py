"""Per-character rest plans settled when the world clock reaches them.

A party rest used to resolve every participant and move the clock in one
atomic step.  Characters now own their rest: an agreeing voter gets a plan
with its own ``ends_tick`` so different rest lengths can finish at different
moments while everyone shares one world clock.  Time is the only trigger:
whoever advances the clock (the rest service, travel, a round) crosses a
plan's ``ends_tick`` and the plan settles there, once and idempotently.

Plans live in ``ruleset_runtime.state["rest_plans"]`` keyed by user id.
Sheets are still updated through the ruleset runtime's ``complete_rest`` and
stamped into ``ruleset_operation_log`` so the existing replay protection
covers both the old single-character path and the plan path.

Interruption preserves progress: :func:`pause_plan` converts the remaining
time into ``remaining_minutes`` and clears ``ends_tick``; :func:`resume_plan`
re-anchors it to the current clock.  A plan that cannot settle for a transient
reason (for example the character dropped to 0 HP) is paused the same way
instead of being dropped, so progress is never silently destroyed.
"""

from __future__ import annotations

import inspect
import secrets
from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime
from src.engine.world.contracts import clock_from_total_minutes
from src.engine.world_state import clock_to_minutes, world_clock

REST_PLANS_KEY = "rest_plans"
OPEN_STATUSES = frozenset({"active", "paused"})


def current_tick(instance: Any) -> int:
    """Absolute logical minute of the world clock; 0 for an unset clock."""

    minutes = clock_to_minutes(world_clock(getattr(instance, "world_state", None)))
    return minutes if isinstance(minutes, int) and minutes >= 0 else 0


def _read_plans(instance: Any) -> dict[str, dict[str, Any]]:
    state = ruleset_runtime.read_state(instance)
    raw = state.get(REST_PLANS_KEY) if isinstance(state, dict) else None
    if not isinstance(raw, dict):
        return {}
    plans: dict[str, dict[str, Any]] = {}
    for uid, plan in raw.items():
        if isinstance(uid, str) and uid and isinstance(plan, dict):
            plans[uid] = deepcopy(plan)
    return plans


def _write_plans(instance: Any, plans: dict[str, dict[str, Any]]) -> None:
    ruleset_runtime.require_writable(instance)
    state = ruleset_runtime.state(instance)
    if not isinstance(state, dict):
        state = {}
        ruleset_runtime.replace_state(instance, state)
    state[REST_PLANS_KEY] = plans


def saved_plans(instance: Any) -> dict[str, dict[str, Any]]:
    """A copy of every stored rest plan, keyed by user id (read-only)."""

    return _read_plans(instance)


def open_plan(instance: Any, user_id: str) -> dict[str, Any] | None:
    """The active or paused plan of one character, if any."""

    plan = _read_plans(instance).get(str(user_id))
    if isinstance(plan, dict) and plan.get("status") in OPEN_STATUSES:
        return plan
    return None


def has_open_plans(instance: Any) -> bool:
    return any(
        isinstance(plan, dict) and plan.get("status") in OPEN_STATUSES
        for plan in _read_plans(instance).values()
    )


def install_plans(instance: Any, plans: dict[str, dict[str, Any]]) -> None:
    """Write exactly these plans (used by the vote settlement transaction)."""

    _write_plans(instance, {
        str(uid): deepcopy(plan) for uid, plan in plans.items() if isinstance(plan, dict)
    })


def pause_plan(
    instance: Any, user_id: str, *, now_tick: int | None = None,
) -> dict[str, Any] | None:
    """Interrupt a running rest while keeping its remaining time."""

    plans = _read_plans(instance)
    plan = plans.get(str(user_id))
    if not isinstance(plan, dict) or plan.get("status") != "active":
        return None
    now = current_tick(instance) if now_tick is None else int(now_tick)
    ends = plan.get("ends_tick")
    remaining = 0 if isinstance(ends, bool) or not isinstance(ends, int) else max(0, ends - now)
    plan["status"] = "paused"
    plan["remaining_minutes"] = remaining
    plan["ends_tick"] = None
    _write_plans(instance, plans)
    return deepcopy(plan)


def resume_plan(
    instance: Any, user_id: str, *, now_tick: int | None = None,
) -> dict[str, Any] | None:
    """Continue a paused rest from its preserved remaining time."""

    plans = _read_plans(instance)
    plan = plans.get(str(user_id))
    if not isinstance(plan, dict) or plan.get("status") != "paused":
        return None
    now = current_tick(instance) if now_tick is None else int(now_tick)
    raw = plan.get("remaining_minutes")
    remaining = int(raw) if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else 0
    plan["status"] = "active"
    plan["ends_tick"] = now + remaining
    plan["error"] = ""
    _write_plans(instance, plans)
    return deepcopy(plan)


def validate_hit_die_counts(character: dict[str, Any], requested: Any) -> dict[str, int]:
    """Check requested counts against the character's current Hit Point Dice."""

    if requested is None:
        return {}
    if not isinstance(requested, dict):
        raise ValueError("hit_dice must be a JSON object")
    canonical = character.get("ruleset_character")
    canonical = canonical if isinstance(canonical, dict) else character
    available = canonical.get("resources", {}).get("hit_dice", {})
    if not isinstance(available, dict):
        raise ValueError("character hit dice are missing")
    counts: dict[str, int] = {}
    for die, raw_count in requested.items():
        if isinstance(raw_count, bool) or not isinstance(raw_count, (int, str)):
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
        counts[str(die)] = count
    return counts


def server_hit_die_rolls(character: dict[str, Any], requested: Any) -> dict[str, list[int]]:
    """Server-side Hit Die rolls for the counts a player submitted."""

    counts = validate_hit_die_counts(character, requested)
    return {
        die: [secrets.randbelow(int(die.removeprefix("d"))) + 1 for _ in range(count)]
        for die, count in counts.items()
    }


def _logged_rest(character: dict[str, Any], operation_id: str) -> dict[str, Any] | None:
    raw = character.get("ruleset_operation_log")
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


def _settle_one(
    instance: Any,
    runtime: Any,
    rule: Any,
    uid: str,
    plan: dict[str, Any],
    character: dict[str, Any],
    operation_id: str,
    now: int,
    finish: Any,
) -> dict[str, Any]:
    rest = str(plan.get("rest") or "")
    if rest not in {"short", "long"}:
        raise ValueError("rest plan has an invalid rest type")
    raw_hit_dice = plan.get("hit_dice") if rest == "short" else {}
    hit_dice = raw_hit_dice if isinstance(raw_hit_dice, dict) else {}
    rolls = server_hit_die_rolls(character, hit_dice)
    options = plan.get("options")
    options = dict(options) if isinstance(options, dict) else {}
    try:
        params = inspect.signature(finish).parameters
        if "instance" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        ):
            options["instance"] = instance
        if "now_minute" in params:
            options["now_minute"] = now
    except (TypeError, ValueError):
        pass
    result = finish(rule, character, rest, rolls, **options)
    events = deepcopy(result.get("events") or [])
    updated = deepcopy(character)
    updated.update(result["character"])
    revision = int(character.get("ruleset_revision", 0) or 0) + 1
    updated["ruleset_revision"] = revision
    raw_log = character.get("ruleset_operation_log")
    log = deepcopy(raw_log) if isinstance(raw_log, list) else []
    log.append({
        "operation_id": operation_id,
        "kind": "rest",
        "rest": rest,
        "events": deepcopy(events),
        "revision": revision,
    })
    updated["ruleset_operation_log"] = log[-32:]
    registrar = getattr(runtime, "register_long_rest_heroic_inspiration_transfer", None)
    if callable(registrar):
        registrar(instance, uid, character, rest, operation_id)
    instance.set_character_sheet(uid, updated)
    settled_plan = deepcopy(plan)
    settled_plan.update({
        "status": "completed",
        "remaining_minutes": 0,
        "settled_tick": now,
        "error": "",
    })
    return {
        "user_id": uid,
        "plan": settled_plan,
        "events": events,
        "revision": revision,
        "character": deepcopy(updated),
        "rest": rest,
        "operation_id": operation_id,
        "source_ref": result.get("source_ref", ""),
    }


def settle_due_rest_plans(
    instance: Any,
    *,
    runtime: Any,
    rule: Any,
    target_minutes: int | None = None,
) -> list[dict[str, Any]]:
    """Settle every active plan whose ``ends_tick`` the clock has reached.

    Called from the shared post-time-step hook and from the rest service's own
    clock advance.  Each plan settles at most once: an operation-log entry for
    its ``operation_id`` marks it complete even if the caller retries after a
    crash mid-write.  A plan that fails to settle is paused with its error, so
    a later resume can retry without losing the remaining minutes.
    """

    if runtime is None or rule is None:
        return []
    finish = getattr(runtime, "complete_rest", None)
    if not callable(finish):
        return []
    target = current_tick(instance) if target_minutes is None else int(target_minutes)
    plans = _read_plans(instance)
    due: list[tuple[int, str]] = []
    for uid, plan in plans.items():
        if not isinstance(plan, dict) or plan.get("status") != "active":
            continue
        ends = plan.get("ends_tick")
        if isinstance(ends, bool) or not isinstance(ends, int):
            continue
        if ends <= target:
            due.append((ends, uid))
    if not due:
        return []
    due.sort()
    settled: list[dict[str, Any]] = []
    changed = False
    for _ends, uid in due:
        due_plan = plans.get(uid)
        if not isinstance(due_plan, dict):
            continue
        character = instance.get_character_sheet(uid)
        if not isinstance(character, dict):
            continue
        plan = due_plan
        operation_id = str(plan.get("operation_id") or "")
        logged = _logged_rest(character, operation_id)
        if logged is not None:
            plan["status"] = "completed"
            plan["remaining_minutes"] = 0
            plan["settled_tick"] = target
            plan["error"] = ""
            changed = True
            settled.append({
                "user_id": uid,
                "plan": deepcopy(plan),
                "events": deepcopy(logged.get("events") or []),
                "revision": int(character.get("ruleset_revision", 0) or 0),
                "character": deepcopy(character),
                "rest": plan.get("rest"),
                "operation_id": operation_id,
            })
            continue
        try:
            outcome = _settle_one(
                instance, runtime, rule, uid, plan, character,
                operation_id, target, finish,
            )
        except (TypeError, ValueError) as exc:
            ends = plan.get("ends_tick")
            remaining = max(1, int(ends) - target) if isinstance(ends, int) and not isinstance(ends, bool) else 1
            plan["status"] = "paused"
            plan["remaining_minutes"] = remaining
            plan["ends_tick"] = None
            plan["error"] = str(exc)[:200]
            changed = True
            continue
        plans[uid] = outcome.pop("plan")
        settled.append(outcome)
        changed = True
    if changed:
        _write_plans(instance, plans)
    return settled


def public_rest_plans(instance: Any) -> list[dict[str, Any]]:
    """Read-only projection of per-character rest plans for the panel/client."""

    plans = _read_plans(instance)
    players = getattr(instance, "players", None)
    players = players if isinstance(players, dict) else {}

    def clock_of(tick: Any) -> dict[str, int] | None:
        if isinstance(tick, bool) or not isinstance(tick, int) or tick < 0:
            return None
        return clock_from_total_minutes(tick)

    now = current_tick(instance)
    rows: list[dict[str, Any]] = []
    for uid in sorted(plans):
        if uid not in players:
            continue
        plan = plans[uid]
        player = players.get(uid) or {}
        ends = plan.get("ends_tick")
        status = plan.get("status")
        raw_remaining = plan.get("remaining_minutes")
        if status == "active" and isinstance(ends, int) and not isinstance(ends, bool):
            remaining: int | None = max(0, ends - now)
        elif status == "completed":
            remaining = 0
        elif isinstance(raw_remaining, int) and not isinstance(raw_remaining, bool):
            remaining = int(raw_remaining)
        else:
            remaining = None
        rows.append({
            "user_id": uid,
            "character_name": str(player.get("character_name") or uid),
            "rest": plan.get("rest"),
            "status": plan.get("status"),
            "started_clock": clock_of(plan.get("started_tick")),
            "ends_clock": clock_of(plan.get("ends_tick")),
            "remaining_minutes": remaining,
            "error": str(plan.get("error") or ""),
        })
    return rows
