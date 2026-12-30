"""Generic LLM/presentation projection for a game instance."""

from __future__ import annotations

from src.engine.modules import game_config

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from src.engine.game_state_contracts import (
    CharacterSheetView,
    GameContextView,
    PlayerContextView,
)
from src.engine.language import normalize_language
from src.localization.messages import t
from src.engine.persona_profile import persona_profile_excerpt
from src.engine import module_hooks


if TYPE_CHECKING:
    from src.engine.game_instance import GameInstance


CharacterSheetProjector = Callable[[dict[str, Any]], CharacterSheetView]


def _project_generic_character_sheet(character_sheet: dict[str, Any]) -> CharacterSheetView:
    """Copy presentation fields without inventing ruleset mechanics."""
    sheet: CharacterSheetView = {
        "hp": character_sheet.get("hp", 0),
        "max_hp": character_sheet.get("max_hp", 0),
        "class": character_sheet.get("class", ""),
        "race": character_sheet.get("race", ""),
        "level": character_sheet.get("level", 1),
        "xp": character_sheet.get("xp", 0),
        "gold": character_sheet.get("gold", 0),
        "attributes": character_sheet.get("attributes", {}),
        "equipment": character_sheet.get("equipment", []),
        "skills": character_sheet.get("skills", []),
        "inventory": character_sheet.get("inventory", []),
        "key_items": character_sheet.get("key_items", []),
    }
    if character_sheet.get("background"):
        sheet["background"] = character_sheet["background"]
    narrative = persona_profile_excerpt(character_sheet)
    if narrative:
        sheet["narrative_profile"] = narrative
    if character_sheet.get("deceased"):
        sheet["deceased"] = True
    return sheet


class GameContextProjector:
    """Build the compact generic state view consumed by LLM context code."""

    @staticmethod
    def project(
        instance: GameInstance,
        *,
        character_sheet_projector: CharacterSheetProjector | None = None,
    ) -> GameContextView:
        from src.engine.modules import progression_state

        project_sheet = character_sheet_projector or _project_generic_character_sheet
        players_view: dict[str, PlayerContextView] = {}
        for uid, player_data in instance.players.items():
            character_sheet = player_data.get("character_sheet", {})
            sheet = project_sheet(character_sheet)
            players_view[uid] = {
                "character_name": player_data.get("character_name", ""),
                "attendance": "away" if uid in instance.away_players else "active",
                "character_sheet": sheet,
            }

        away_names = [
            instance.players.get(uid, {}).get("character_name") or uid
            for uid in sorted(instance.away_players)
            if uid in instance.players and instance.is_alive(uid)
        ]
        state: GameContextView = {
            "world_name": instance.world_name,
            "round_number": progression_state.round_value(instance),
            "scene": module_hooks.narrative_view(instance)["scene"],
            "game_time": module_hooks.narrative_view(instance)["game_time"],
            "difficulty": game_config.difficulty(instance),
            "language": normalize_language(instance.language),
            "players": players_view,
            "away_players": away_names,
            "npcs": instance.npcs,
            "combat_state": module_hooks.combat_view(instance)["combat_state"],
            "initiative_order": module_hooks.combat_view(instance)["initiative_order"],
            "initiative_current": module_hooks.combat_view(instance)["initiative_current"],
            "quick_actions": module_hooks.read(instance, module_hooks.QUICK_ACTIONS),
        }
        if away_names:
            state["attendance_note"] = t(
                "engine.game_context_projector.attendance_note",
                instance.language,
            )
        if module_hooks.combat_view(instance)["combat_state"] == "active":
            state["combat_active"] = True
        if game_config.solo_mode(instance):
            state["solo_mode"] = True
        if instance.puzzle_manager and hasattr(instance.puzzle_manager, "to_active_dict"):
            puzzles = instance.puzzle_manager.to_active_dict()
            if puzzles:
                state["puzzles"] = puzzles
        return state
