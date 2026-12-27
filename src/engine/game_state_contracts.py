"""Typed contracts for generic game persistence and context boundaries.

These types describe stable top-level shapes. Ruleset-owned, plugin-owned and
legacy extension payloads remain intentionally opaque at the generic engine
boundary; the owning runtime validates their internal mechanics.
"""

from __future__ import annotations

from typing import Any, TypedDict

from src.engine.contracts import (
    ActionRecord,
    PlayerData,
    RoundLogEntry,
)


# Intentionally opaque at the generic engine boundary.
OpaqueState = dict[str, Any]


class PlayerRollbackState(TypedDict, total=False):
    """Compatibility snapshot of player fields that a round swipe may restore."""

    hp: Any
    max_hp: Any
    gold: Any
    xp: Any
    level: Any
    deceased: Any
    death_round: Any
    death_cause: Any
    death_saves: Any
    status: Any
    madness: Any
    sanity: Any
    max_sanity: Any
    luck: Any
    max_luck: Any
    mana: Any
    max_mana: Any
    mp: Any
    max_mp: Any
    attributes: Any
    skills: Any
    level_up_points: Any
    attr_points_max: Any
    currency: Any
    resources: Any
    spells_known: Any
    inventory: Any
    equipment: Any
    key_items: Any
    cyberware: Any


PlayerRollbackSnapshot = dict[str, PlayerRollbackState]


CharacterSheetView = TypedDict(
    "CharacterSheetView",
    {
        "hp": Any,
        "max_hp": Any,
        "class": Any,
        "race": Any,
        "level": Any,
        "xp": Any,
        "gold": Any,
        "attributes": Any,
        "equipment": Any,
        "skills": Any,
        "inventory": Any,
        "key_items": Any,
        "background": Any,
        "deceased": bool,
        "_modifiers": dict[str, int],
        "_armor": int,
        "_special_stats": dict[str, int],
        "_madness": dict[str, Any],
        # Optional ruleset projection of the player-authored narrative profile
        # (personality / backstory / ideals ...) the narrator may portray.  It
        # is presentation text only and never a mechanical input; the writing
        # ruleset decides which fields it exposes and how tightly it truncates
        # (see ``src.rulesets.dnd2024.narrative_profile``).
        "narrative_profile": dict[str, str],
    },
    total=False,
)


class PlayerContextView(TypedDict, total=False):
    character_name: str
    attendance: str
    character_sheet: CharacterSheetView
    # 席位控制器（human / ai / unclaimed）。投影是否对外暴露由各消费者决定，
    # 这里只固定字段契约，见 src.engine.player_control。
    control: OpaqueState


class GameContextView(TypedDict, total=False):
    world_name: str
    round_number: int
    scene: str
    game_time: str
    difficulty: str
    language: str
    players: dict[str, PlayerContextView]
    away_players: list[str]
    npcs: dict[str, OpaqueState]
    combat_state: str
    initiative_order: list[str]
    initiative_current: int
    quick_actions: list[str]
    attendance_note: str
    combat_active: bool
    solo_mode: bool
    puzzles: OpaqueState


class GamePersistedState(TypedDict, total=False):
    """Stable top-level save projection produced by ``GameStateCodec``."""

    instance_schema_version: int
    run_id: str
    memory_namespace: str
    game_key: list[str]
    world_id: str | None
    rule_id: str
    adventure_binding: OpaqueState
    world_name: str
    group_name: str
    state: str
    players: dict[str, PlayerData]
    npcs: dict[str, OpaqueState]
    action_queue: list[ActionRecord]
    pending_actions: list[ActionRecord]
    ready_players: list[str]
    away_players: list[str]
    log: list[RoundLogEntry]
    world_state: OpaqueState
    language: str
    gm_uid: str
    modules: dict[str, dict[str, Any]]
    puzzles: OpaqueState
    plot_tracker: OpaqueState
