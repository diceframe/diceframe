"""Shared manual roll visibility filtering and snapshot-bound index selection.

Used by both ``DiceFrameBridgeService`` and platform adapters (such as
``QQTRPGAdapter``) so every platform enforces identical rules:

1. ``visibility == "private"`` manual roll requests are never listed or
   resolved in a public/group channel; they are accessible only in private DMs
   with an authorized target player.
2. Displaying the pending list and resolving by number share the exact same
   candidate pool and 1-based numbering, and bind each display number to its
   exact ``request_id`` in a snapshot so list drift never rolls the wrong check.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from src.bots.bridge_core.presenters import format_manual_roll_item
from src.engine.visibility_rules import manual_roll_visible_to
from src.localization.messages import t

_PUBLIC_VISIBILITIES = frozenset({"", "party", "public"})


def is_roll_visible_in_channel(
    request: dict[str, Any],
    *,
    is_private_channel: bool,
    actor_uid: str = "",
    viewer_is_gm: bool = False,
) -> bool:
    """Return True iff ``request`` may be exposed in this channel scope.

    Public/group channels fail closed and allow only party/public visibility.
    Private channels enforce ``manual_roll_visible_to`` for the requesting user.
    """
    visibility = str(request.get("visibility") or "party").strip().lower()
    if not is_private_channel:
        return visibility in _PUBLIC_VISIBILITIES
    if visibility in _PUBLIC_VISIBILITIES:
        return True
    if visibility == "private":
        if not actor_uid:
            return False
        return manual_roll_visible_to(
            request,
            viewer_uid=actor_uid,
            viewer_is_gm=bool(viewer_is_gm),
        )
    return False


def visible_pending_rolls(
    listing: dict[str, Any],
    *,
    is_private_channel: bool,
    actor_uid: str = "",
    viewer_is_gm: bool = False,
) -> list[dict[str, Any]]:
    """Return pending non-quick manual roll requests visible in this channel."""
    raw = listing.get("requests") if isinstance(listing.get("requests"), list) else []
    visible: list[dict[str, Any]] = []
    for req in raw:
        if not isinstance(req, dict):
            continue
        if str(req.get("status") or "") != "pending":
            continue
        if str(req.get("source") or "") == "quick":
            continue
        if not is_roll_visible_in_channel(
            req,
            is_private_channel=is_private_channel,
            actor_uid=actor_uid,
            viewer_is_gm=viewer_is_gm,
        ):
            continue
        visible.append(req)
    return visible


def is_roll_actionable_by(request: dict[str, Any], actor_uid: str) -> bool:
    if not actor_uid:
        return False
    targets = [str(uid) for uid in (request.get("target_uids") or []) if str(uid)]
    results = request.get("results") if isinstance(request.get("results"), dict) else {}
    return actor_uid in targets and actor_uid not in results


def actionable_visible_rolls(
    listing: dict[str, Any],
    actor_uid: str,
    *,
    is_private_channel: bool,
    viewer_is_gm: bool = False,
) -> list[dict[str, Any]]:
    return [
        req for req in visible_pending_rolls(
            listing,
            is_private_channel=is_private_channel,
            actor_uid=actor_uid,
            viewer_is_gm=viewer_is_gm,
        )
        if is_roll_actionable_by(req, actor_uid)
    ]


@dataclass(frozen=True)
class RollListSnapshot:
    run_id: str
    ordered_ids: tuple[str, ...]
    created_at: float

    def request_id_for_index(self, index: int) -> str | None:
        if 1 <= index <= len(self.ordered_ids):
            return self.ordered_ids[index - 1]
        return None


@dataclass(frozen=True)
class RollSelectionOutcome:
    """Result of resolving a player's roll-check selection against fresh state."""

    request: dict[str, Any] | None = None
    error_message: str = ""
    clear_snapshot: bool = False


class RollSelectionRegistry:
    """In-memory snapshot map binding displayed list indices to exact request IDs."""

    def __init__(self, *, max_entries: int = 512) -> None:
        self._max_entries = max(16, int(max_entries))
        self._snapshots: dict[tuple[str, str, str], RollListSnapshot] = {}

    @staticmethod
    def _key(scope_key: str, game_key: str, actor_uid: str) -> tuple[str, str, str]:
        return (str(scope_key), str(game_key), str(actor_uid))

    def remember(
        self,
        scope_key: str,
        game_key: str,
        actor_uid: str,
        run_id: str,
        requests: list[dict[str, Any]],
    ) -> RollListSnapshot:
        ordered = tuple(str(req.get("id") or "") for req in requests if str(req.get("id") or ""))
        snapshot = RollListSnapshot(run_id=str(run_id or ""), ordered_ids=ordered, created_at=time.monotonic())
        key = self._key(scope_key, game_key, actor_uid)
        self._snapshots[key] = snapshot
        if len(self._snapshots) > self._max_entries:
            oldest_key = min(self._snapshots.items(), key=lambda item: item[1].created_at)[0]
            self._snapshots.pop(oldest_key, None)
        return snapshot

    def get(self, scope_key: str, game_key: str, actor_uid: str) -> RollListSnapshot | None:
        return self._snapshots.get(self._key(scope_key, game_key, actor_uid))

    def clear(self, scope_key: str, game_key: str, actor_uid: str) -> None:
        self._snapshots.pop(self._key(scope_key, game_key, actor_uid), None)

    def clear_scope(self, scope_key: str) -> None:
        prefix = str(scope_key)
        for key in [k for k in self._snapshots if k[0] == prefix]:
            self._snapshots.pop(key, None)

    def format_list(
        self,
        *,
        scope_key: str,
        game_key: str,
        actor_uid: str,
        listing: dict[str, Any],
        is_private_channel: bool,
        viewer_is_gm: bool = False,
        language: str,
        rollcheck_cmd: str,
    ) -> str:
        items = visible_pending_rolls(
            listing,
            is_private_channel=is_private_channel,
            actor_uid=actor_uid,
            viewer_is_gm=viewer_is_gm,
        )
        if not items:
            self.clear(scope_key, game_key, actor_uid)
            if not is_private_channel:
                self.clear(scope_key, game_key, "")
            return t("bots.bridge_core.service.roll_requests_empty", language)
        run_id = str(listing.get("run_id") or "")
        self.remember(scope_key, game_key, actor_uid, run_id, items)
        if not is_private_channel:
            self.remember(scope_key, game_key, "", run_id, items)
        lines = [t("bots.bridge_core.service.roll_requests_header", language)]
        for idx, req in enumerate(items, 1):
            lines.append(format_manual_roll_item(req, idx, actor_uid, language))
        lines.append(t("bots.bridge_core.service.roll_requests_footer", language, cmd=rollcheck_cmd))
        return "\n".join(lines)

    def select_for_resolve(
        self,
        *,
        scope_key: str,
        game_key: str,
        actor_uid: str,
        listing: dict[str, Any],
        index: int,
        is_private_channel: bool,
        viewer_is_gm: bool = False,
        language: str,
        list_cmd: str,
        rollcheck_cmd: str,
    ) -> RollSelectionOutcome:
        """Select the exact manual roll request to execute, or return a safe error.

        ``index == 0`` means no explicit number was supplied (bare ``rollcheck``
        or bare ``roll``): resolves unambiguously only when exactly one visible
        check awaits ``actor_uid``; otherwise displays the numbered list and
        records a snapshot.

        ``index >= 1`` resolves against the previously shown snapshot if present
        (verifying ``request_id`` is still pending, visible, and actionable), or
        against the identical unified visible list if no snapshot was recorded.
        """
        visible = visible_pending_rolls(
            listing,
            is_private_channel=is_private_channel,
            actor_uid=actor_uid,
            viewer_is_gm=viewer_is_gm,
        )
        run_id = str(listing.get("run_id") or "")
        raw_all = listing.get("requests") if isinstance(listing.get("requests"), list) else []
        by_id: dict[str, dict[str, Any]] = {
            str(req.get("id") or ""): req
            for req in raw_all
            if isinstance(req, dict) and str(req.get("id") or "")
        }

        if index <= 0:
            actionable = [req for req in visible if is_roll_actionable_by(req, actor_uid)]
            if not actionable:
                return RollSelectionOutcome(
                    error_message=t("bots.bridge_core.service.roll_resolve_none", language),
                )
            if len(actionable) == 1:
                return RollSelectionOutcome(request=actionable[0])
            self.remember(scope_key, game_key, actor_uid, run_id, visible)
            if not is_private_channel:
                self.remember(scope_key, game_key, "", run_id, visible)
            lines = [t("bots.bridge_core.service.roll_resolve_ambiguous", language)]
            for idx, req in enumerate(visible, 1):
                lines.append(format_manual_roll_item(req, idx, actor_uid, language))
            lines.append(
                t("bots.bridge_core.service.roll_resolve_pick_hint", language, cmd=rollcheck_cmd),
            )
            return RollSelectionOutcome(error_message="\n".join(lines))

        snapshot = self.get(scope_key, game_key, actor_uid)
        if snapshot is None and not is_private_channel:
            snapshot = self.get(scope_key, game_key, "")
        if snapshot is not None:
            if snapshot.run_id and run_id and snapshot.run_id != run_id:
                return RollSelectionOutcome(
                    error_message=t("bots.bridge_core.service.roll_resolve_stale", language, list_cmd=list_cmd),
                )
            target_id = snapshot.request_id_for_index(index)
            if target_id is None:
                return RollSelectionOutcome(
                    error_message=t(
                        "bots.bridge_core.service.roll_resolve_bad_index",
                        language,
                        index=index,
                        list_cmd=list_cmd,
                    ),
                )
            req = by_id.get(target_id)
            if req is None or not is_roll_visible_in_channel(
                req,
                is_private_channel=is_private_channel,
                actor_uid=actor_uid,
                viewer_is_gm=viewer_is_gm,
            ):
                return RollSelectionOutcome(
                    error_message=t("bots.bridge_core.service.roll_resolve_stale", language, list_cmd=list_cmd),
                )
            if str(req.get("status") or "") != "pending":
                return RollSelectionOutcome(
                    error_message=t(
                        "bots.bridge_core.service.roll_resolve_completed",
                        language,
                        index=index,
                        list_cmd=list_cmd,
                    ),
                )
            return self._validate_actor_target(req, actor_uid, index, language, list_cmd)

        if not visible:
            return RollSelectionOutcome(
                error_message=t("bots.bridge_core.service.roll_resolve_none", language),
            )
        if index > len(visible):
            return RollSelectionOutcome(
                error_message=t(
                    "bots.bridge_core.service.roll_resolve_bad_index",
                    language,
                    index=index,
                    list_cmd=list_cmd,
                ),
            )
        return self._validate_actor_target(visible[index - 1], actor_uid, index, language, list_cmd)

    @staticmethod
    def _validate_actor_target(
        req: dict[str, Any],
        actor_uid: str,
        index: int,
        language: str,
        list_cmd: str,
    ) -> RollSelectionOutcome:
        targets = [str(uid) for uid in (req.get("target_uids") or []) if str(uid)]
        results = req.get("results") if isinstance(req.get("results"), dict) else {}
        if actor_uid not in targets:
            return RollSelectionOutcome(
                error_message=t(
                    "bots.bridge_core.service.roll_resolve_not_target",
                    language,
                    index=index,
                    list_cmd=list_cmd,
                ),
            )
        if actor_uid in results:
            return RollSelectionOutcome(
                error_message=t(
                    "bots.bridge_core.service.roll_resolve_already_rolled",
                    language,
                    index=index,
                    list_cmd=list_cmd,
                ),
            )
        return RollSelectionOutcome(request=req)
