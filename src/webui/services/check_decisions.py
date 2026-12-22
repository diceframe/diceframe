"""Atomic application boundary for post-roll decisions and guarded re-rolls."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from src.engine import check_decisions
from src.engine.game_state import GameState
from src.engine.participant_view import Viewer
from src.engine.staged_transaction import StagedGameTransaction
from src.webui.errors import error_payload

_NS = "webui.services.check_decisions"

#: Push operations reserved for the table's Keeper. Every other operation in
#: ``check_decisions.change`` belongs to the seat that owns the check.
KEEPER_OPERATIONS = frozenset({"offer", "reject"})

#: Every refusal of this feature carries a message as well as a stable code:
#: the WebUI must never render a bare status line. The catalog key is resolved
#: per request so the message follows the negotiated language, while the stable
#: code lets the client localize it too.
_REFUSALS: dict[str, Callable[[], dict]] = {
    "GAME_NOT_FOUND": lambda: {
        **error_payload(f"{_NS}.game_not_found", code="GAME_NOT_FOUND"),
        "code": "GAME_NOT_FOUND",
    },
    "PREVIEW_READ_ONLY": lambda: {
        **error_payload(f"{_NS}.preview_read_only", code="PREVIEW_READ_ONLY"),
        "code": "PREVIEW_READ_ONLY",
    },
    "PUSH_FORBIDDEN": lambda: {
        **error_payload(f"{_NS}.push_forbidden", code="PUSH_FORBIDDEN"),
        "code": "PUSH_FORBIDDEN",
    },
    "PUSH_INVALID_REQUEST": lambda: {
        **error_payload(f"{_NS}.push_invalid_request", code="PUSH_INVALID_REQUEST"),
        "code": "PUSH_INVALID_REQUEST",
    },
    "PUSH_INVALID_OR_STALE": lambda: {
        **error_payload(f"{_NS}.push_invalid_or_stale", code="PUSH_INVALID_OR_STALE"),
        "code": "PUSH_INVALID_OR_STALE",
    },
    "REWRITE_IN_PROGRESS": lambda: {
        **error_payload(f"{_NS}.rewrite_in_progress", code="REWRITE_IN_PROGRESS"),
        "code": "REWRITE_IN_PROGRESS",
    },
    "STALE_RUN": lambda: {
        **error_payload(f"{_NS}.stale_run", code="STALE_RUN"),
        "code": "STALE_RUN",
    },
}


def refusal(code: str) -> dict:
    """One Push refusal payload; the transport only adds the HTTP status."""
    return _REFUSALS[code]()


@dataclass(frozen=True)
class CheckDecisionDependencies:
    get_instance: Callable[[str], Any | None]
    save_instance: Callable[[Any], Awaitable[None]]


def decision_payload(inst: Any, result: dict) -> dict:
    luck = inst.pending_luck_checks()
    push = check_decisions.pending(inst)
    done = inst.state != GameState.ACTIVE_JUDGMENT
    return {**result, "phase": "done" if done else "luck" if luck or push else "ready",
            "pending_luck_decisions": luck, "pending_push_decisions": push,
            "ready_to_resolve": not done and not luck and not push, "round_already_resolved": done}


def keeper_uid(instance: Any) -> str:
    return str(getattr(instance, "gm_uid", "") or "")


def acting_uid(instance: Any, viewer: Viewer, operation: str) -> str:
    """The identity a Push command acts as.

    ``Viewer`` is the *read* identity: an owner-authenticated client that plays a
    seat resolves as GM there (docs/ARCHITECTURE_CN.md 12F), and player share
    keeps viewer identity and acting player identity apart (38.2). A Push
    decision is a command, so the seat the request names wins. The Keeper
    identity only applies to Keeper-only operations, or to a Keeper whose own
    seat owns the check.
    """
    gm_uid = keeper_uid(instance)
    if operation in KEEPER_OPERATIONS:
        return gm_uid if viewer.is_gm else ""
    seat_uid = str(viewer.uid or "")
    if seat_uid and seat_uid in (getattr(instance, "players", None) or {}):
        return seat_uid
    return gm_uid if viewer.is_gm else ""


class CheckDecisionService:
    def __init__(self, dependencies: CheckDecisionDependencies):
        self.deps = dependencies

    async def update(self, key: str, check_id: str, viewer: Viewer, operation: str, body: Any) -> dict:
        inst = self.deps.get_instance(key)
        if inst is None:
            return refusal("GAME_NOT_FOUND")
        gm_uid = keeper_uid(inst)
        if operation == "self" and not viewer.is_gm:
            return refusal("PUSH_FORBIDDEN")
        uid = acting_uid(inst, viewer, operation)
        if not uid or (uid != gm_uid and uid not in inst.players):
            return refusal("PUSH_FORBIDDEN")
        if not isinstance(body, dict) or body.keys() - {"run_id", "round_number", "expected_revision", "reason", "consequence"}:
            return refusal("PUSH_INVALID_REQUEST")
        try:
            async with inst.authoritative_write() as entered:
                if not entered:
                    return refusal("REWRITE_IN_PROGRESS")
                async with inst._lock:
                    if self.deps.get_instance(key) is not inst:
                        return refusal("STALE_RUN")
                    transaction = StagedGameTransaction(inst)
                    result = check_decisions.change(transaction.staged, check_id, uid, operation,
                        run_id=body.get("run_id"), round_number=body.get("round_number"),
                        expected_revision=body.get("expected_revision"), reason=body.get("reason"), consequence=body.get("consequence"),
                        viewer_is_gm=viewer.is_gm)
                    transaction.publish(inst)
                    try:
                        await self.deps.save_instance(inst)
                    except BaseException:
                        transaction.rollback(inst)
                        raise
                    # Runtime timers belong to the live instance; cancel after persistence.
                    inst._cancel_luck_timer(check_id)
                    return decision_payload(inst, {"ok": True, "check_result": result})
        except PermissionError:
            return refusal("PUSH_FORBIDDEN")
        except ValueError:
            return refusal("PUSH_INVALID_OR_STALE")
