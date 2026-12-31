"""Map stored portrait references onto tactical scene token ``texture`` asset refs.

Pure data boundary: only locally materialized references (``upload`` avatars and
``generated`` images) become scene ``AssetRef`` dicts. Everything else returns
``None`` so the board keeps its circle/initials fallback. Plugin portraits are
materialized into local uploads at their write/binding edges before they reach
this module, so scene documents never embed ``/api/plugins/assets`` URLs.
"""

from __future__ import annotations

import re
from typing import Any


_SAFE_ASSET_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def portrait_asset_ref(portrait: Any) -> dict[str, str] | None:
    if not isinstance(portrait, dict):
        return None
    kind = str(portrait.get("kind") or "")
    asset_id = str(portrait.get("asset_id") or "")
    if kind not in {"upload", "generated"} or not _SAFE_ASSET_ID.fullmatch(asset_id):
        return None
    directory = "avatars" if kind == "upload" else "generated-images"
    return {
        "asset_id": asset_id,
        "digest": asset_id,
        "source_path": f"{directory}/{asset_id}",
        "mime": "image/webp",
    }


def player_portrait_texture(instance: Any, uid: str) -> dict[str, str] | None:
    players = getattr(instance, "players", None)
    if not isinstance(players, dict):
        return None
    row = players.get(str(uid))
    if not isinstance(row, dict):
        return None
    sheet = row.get("character_sheet")
    if not isinstance(sheet, dict):
        return None
    return portrait_asset_ref(sheet.get("portrait"))


def npc_portrait_texture(instance: Any, npc_id: str) -> dict[str, str] | None:
    npcs = getattr(instance, "npcs", None)
    if not isinstance(npcs, dict):
        return None
    target = str(npc_id or "")
    if not target:
        return None
    row = npcs.get(target)
    if not isinstance(row, dict):
        for candidate in npcs.values():
            if (
                isinstance(candidate, dict)
                and str(candidate.get("id") or candidate.get("npc_id") or "") == target
            ):
                row = candidate
                break
    if not isinstance(row, dict):
        return None
    return portrait_asset_ref(row.get("portrait"))
