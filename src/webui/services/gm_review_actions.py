"""WebUI service actions for GM human review and manual takeover turns."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from src.localization.messages import t

_NS = "webui.services.turns"


def _result(payload: dict[str, Any], status: int = 200) -> dict[str, Any]:
    return {"payload": payload, "status": status}


def _gm_review_error_status(code: str) -> int:
    if code in {"game_not_found", "draft_not_found"}:
        return 404
    if code in {"gm_only"}:
        return 403
    if code in {
        "draft_already_resolved",
        "draft_already_decided",
        "round_processing_busy",
        "stale_run",
        "economy_decision_pending",
        "invalid_game_state",
        "human_takeover_required",
        "human_review_not_active",
        "no_actions_to_regenerate",
        "round_not_processed",
        "draft_not_staged",
    }:
        return 409
    return 400


async def decide_gm_draft(
    dependencies: Any,
    game_key: str,
    draft_id: str,
    *,
    decision: str,
    edited_public_narration: str | None = None,
    edited_private_deliveries: dict[str, str] | None = None,
    reason: str = "",
    post_settle: Callable[[Any, str], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Approve or reject a staged GM draft via the unified settlement boundary."""
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return _result({"ok": False, "error": t(f"{_NS}.game_not_found"), "error_code": "game_not_found"}, 404)
    clean_dec = str(decision or "").strip().casefold()
    if clean_dec not in {"approve", "reject"}:
        return _result({
            "ok": False,
            "error": t("webui.routes.table_chronicle.invalid_request"),
            "error_code": "invalid_draft_decision",
        }, 400)
    if clean_dec == "approve":
        approver = dependencies.approve_gm_draft
        if approver is None:
            return _result({
                "ok": False,
                "error": t("webui.routes.table_chronicle.invalid_request"),
                "error_code": "gm_review_unavailable",
            }, 503)
        res = await approver(
            instance,
            draft_id,
            edited_public_narration=edited_public_narration,
            edited_private_deliveries=edited_private_deliveries,
            reason=reason,
        )
        if not res.get("ok"):
            code = str(res.get("error_code") or res.get("reason") or "draft_rejected")
            return _result({**res, "error_code": code}, _gm_review_error_status(code))
        if post_settle is not None:
            await post_settle(instance, game_key)
        return _result(res, 200)

    rejector = dependencies.reject_gm_draft
    if rejector is None:
        return _result({
            "ok": False,
            "error": t("webui.routes.table_chronicle.invalid_request"),
            "error_code": "gm_review_unavailable",
        }, 503)
    res = await rejector(instance, draft_id, reason=reason)
    if not res.get("ok"):
        code = str(res.get("error_code") or res.get("reason") or "draft_rejected")
        return _result({**res, "error_code": code}, _gm_review_error_status(code))
    return _result(res, 200)


async def regenerate_gm_draft(
    dependencies: Any,
    game_key: str,
    *,
    guidance: str = "",
) -> dict[str, Any]:
    """Reject any open draft and generate a fresh GM review draft with optional guidance."""
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return _result({"ok": False, "error": t(f"{_NS}.game_not_found"), "error_code": "game_not_found"}, 404)
    regenerator = dependencies.regenerate_gm_draft
    if regenerator is None:
        return _result({
            "ok": False,
            "error": t("webui.routes.table_chronicle.invalid_request"),
            "error_code": "gm_review_unavailable",
        }, 503)
    res = await regenerator(instance, guidance=guidance)
    if not res.get("ok"):
        code = str(res.get("error_code") or res.get("reason") or "draft_regenerate_failed")
        return _result({**res, "error_code": code}, _gm_review_error_status(code))
    return _result(res, 200)


async def submit_manual_gm_turn(
    dependencies: Any,
    game_key: str,
    *,
    post_settle: Callable[[Any, str], Awaitable[None]] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Commit a human-authored turn during human_full takeover through the unified settlement boundary."""
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return _result({"ok": False, "error": t(f"{_NS}.game_not_found"), "error_code": "game_not_found"}, 404)
    submitter = dependencies.submit_manual_gm_turn
    if submitter is None:
        return _result({
            "ok": False,
            "error": t("webui.routes.table_chronicle.invalid_request"),
            "error_code": "gm_review_unavailable",
        }, 503)
    res = await submitter(instance, **kwargs)
    if not res.get("ok"):
        code = str(res.get("error_code") or res.get("reason") or "manual_turn_rejected")
        return _result({**res, "error_code": code}, _gm_review_error_status(code))
    if post_settle is not None:
        await post_settle(instance, game_key)
    return _result(res, 200)
