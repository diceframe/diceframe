"""Enrich detached D&D character sheets for the narrator."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle

from ..narrative_profile import narrative_profile_excerpt
from .item_descriptions import enrich_llm_item_rows

logger = logging.getLogger("trpg")


def project_llm_character_sheets(
    players: Mapping[str, Any], instance: Any, bundle: LoadedRulesetBundle,
) -> None:
    from src.commands.item_instances import ItemIdentityError, ensure_item_instance_ids

    for uid, player in players.items():
        source = instance.get_character_sheet(uid)
        canonical = source.get("ruleset_character")
        sheet = player.get("character_sheet")
        if not isinstance(canonical, dict) or not isinstance(sheet, dict):
            continue

        # Legacy projections may share inventory rows with the stored sheet.
        # Allocate prompt handles only after detaching those rows.
        sheet = deepcopy(sheet)
        player["character_sheet"] = sheet
        resources = canonical.get("resources") or {}
        sheet["hp"] = int(resources.get("hp", 0) or 0)
        sheet["max_hp"] = int(resources.get("max_hp", 0) or 0)
        sheet["conditions"] = deepcopy(canonical.get("conditions") or {})
        sheet["spellcasting"] = deepcopy(canonical.get("spellcasting") or {})
        sheet["derived"] = deepcopy(canonical.get("derived") or {})
        sheet["item_instance_sequence"] = source.get("item_instance_sequence", 0)
        try:
            ensure_item_instance_ids(sheet)
        except ItemIdentityError:
            logger.warning("Invalid item identity in the ruleset prompt projection", exc_info=True)
        sheet.pop("item_instance_sequence", None)
        enrich_llm_item_rows(sheet, canonical, bundle)
        if narrative := narrative_profile_excerpt(source):
            sheet["narrative_profile"] = narrative
