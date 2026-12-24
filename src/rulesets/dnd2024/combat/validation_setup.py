"""Combat-start declaration checks split out of ``combat/validation.py``.

These three validators run before a combat starts (positions, mounted players,
Initiative-time choices) and share one trait: they only read the intent and
the instance's players, never combat state.  Keeping them in their own mixin
lets the main validator stay under the size ratchet.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..features.resources import resource_state
from ..surprise import surprise_record
from .primitives import (
    INITIATIVE_CHOICES,
    CombatIntentError,
    actor_kind as _actor_kind,
    canonical as _canonical,
)


class CombatValidationSetupMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        features: Any

    def _validate_initiative_choices(self, instance: Any, intent: dict[str, Any]) -> None:
        """Validate the Initiative-time declarations before any dice are rolled.

        A declaration is a yes/no for an optional feature.  It cannot name
        another player, cannot spell out an amount, and cannot be made when the
        feature is missing or its Long Rest charge is already spent -- all three
        would otherwise turn into a free resource on the next replay.
        """

        raw = intent.get("initiative_choices")
        if raw is None:
            return
        if not isinstance(raw, dict):
            raise CombatIntentError("initiative choices must be an object")
        for actor_id, entry in raw.items():
            actor = str(actor_id)
            kind, raw_id = _actor_kind(actor)
            if kind != "player" or raw_id not in instance.players:
                raise CombatIntentError("initiative choices can only name a player")
            if not isinstance(entry, dict):
                raise CombatIntentError("an initiative choice entry must be an object")
            unknown = sorted(set(entry) - INITIATIVE_CHOICES)
            if unknown:
                raise CombatIntentError(f"unknown initiative choice: {unknown[0]}")
            for value in entry.values():
                if value is not True and value is not False:
                    raise CombatIntentError("initiative choices only accept true or false")
            character = _canonical(instance.get_character_sheet(raw_id))
            for choice in sorted(INITIATIVE_CHOICES):
                if entry.get(choice) is not True:
                    continue
                if not self.features.has_feature(character, choice):
                    raise CombatIntentError(f"this character cannot use {choice}")
                if int(resource_state(character, choice).get("current", 0) or 0) < 1:
                    raise CombatIntentError(f"{choice} is already spent")

    def _validate_surprise(self, instance: Any, intent: dict[str, Any]) -> None:
        """Validate the Surprise declaration before Initiative is rolled.

        ``actor_ids`` names who was caught unaware and ``reason`` is the GM's
        basis, kept for the event record (2024 Surprise = Initiative with
        Disadvantage, not a lost turn).  Player ids must exist; enemy ids are
        checked for shape here and against the staged roster in resolution
        (a preset expands its enemies only there).
        """

        raw = surprise_record(intent)
        if raw is None:
            return
        if not isinstance(raw, dict) or set(raw) - {"actor_ids", "reason"}:
            raise CombatIntentError("surprise must be an object with actor_ids and reason")
        actor_ids = raw.get("actor_ids")
        if not isinstance(actor_ids, list) or not actor_ids:
            raise CombatIntentError("surprise.actor_ids must be a non-empty list")
        for item in actor_ids:
            if not isinstance(item, str) or ":" not in item:
                raise CombatIntentError("surprise.actor_ids must name a player or enemy")
            kind, rest = item.split(":", 1)
            if kind not in {"player", "enemy"} or not rest:
                raise CombatIntentError("surprise.actor_ids must name a player or enemy")
            if kind == "player" and rest not in instance.players:
                raise CombatIntentError("surprise names an unknown player")
        reason = str(raw.get("reason") or "").strip()
        if not reason or len(reason) > 200:
            raise CombatIntentError("surprise.reason must be 1 to 200 characters")

    @staticmethod
    def _validate_player_positions(instance: Any, positions: Any) -> None:
        if positions is None:
            return
        if not isinstance(positions, dict) or len(positions) > len(instance.players):
            raise CombatIntentError("player_positions must map current players to positions")
        for uid, value in positions.items():
            if uid not in instance.players:
                raise CombatIntentError("player_positions contains an unknown player")
            if isinstance(value, bool) or not isinstance(value, int) or not -10000 <= value <= 10000:
                raise CombatIntentError("player position is invalid")

    @staticmethod
    def _validate_mounted_players(instance: Any, mounted_player_ids: Any) -> None:
        """骑乘声明只接受在场玩家 id。

        骑乘目前只回答一个问题："骑枪是否还需要两只手"。因此它按遭遇声明、
        随遭遇结束，不做持久化；未知或重复的 id 一律拒绝，避免客户端用列表
        长度或花式 id 绕过边界。
        """

        if mounted_player_ids is None:
            return
        if not isinstance(mounted_player_ids, list):
            raise CombatIntentError("mounted_player_ids must be an array")
        seen: set[str] = set()
        for uid in mounted_player_ids:
            if not isinstance(uid, str) or not uid or uid not in instance.players:
                raise CombatIntentError("mounted_player_ids contains an unknown player")
            if uid in seen:
                raise CombatIntentError("mounted_player_ids contains a duplicate")
            seen.add(uid)
