"""Rule-neutral Personal-Perspective Epilogue & Session Recap (Stage D).

Implements 02-Roadmap.md §4 & §8:
- Builds a personal end-of-session dossier strictly from what THAT seat is authorized
  to know: their discovered/received evidence facets, their personal notes/hypotheses,
  their personal perception memories (respecting readable_mode), their solved puzzles,
  and their own character status.
- NEVER leaks another seat's unshared evidence, private notes, or GM-only secrets.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping


def build_personal_epilogue(
    instance: Any,
    viewer_uid: str,
    *,
    include_private_notes: bool = True,
) -> dict[str, Any]:
    """Assemble a seat-strict personal recap & epilogue dossier."""
    import src.engine.modules.investigation as investigation
    import src.engine.modules.party_splits as party_splits
    import src.engine.modules.perception as perception
    import src.engine.modules.puzzles as puzzles

    players = getattr(instance, "players", None) or {}
    uid = str(viewer_uid or "").strip()
    if not uid or uid not in players:
        raise ValueError(f"unknown seated player: {uid!r}")

    player = players[uid]
    sheet = instance.get_character_sheet(uid)
    inv = investigation.project_for_viewer(
        instance, uid, viewer_is_gm=False, include_notes=bool(include_private_notes),
    )
    perc = perception.project_for_viewer(instance, uid, viewer_is_gm=False, include_inactive=True)
    puz = puzzles.project_for_viewer(instance, viewer_is_gm=False)
    spl = party_splits.project_for_viewer(instance, uid, viewer_is_gm=False)

    discovered_evidence = [
        {
            "item_id": item["item_id"],
            "title": item["title"],
            "source_location": item.get("source_location", ""),
            "source_round": item.get("source_round", 0),
            "facets": [
                {
                    "facet_id": f["facet_id"],
                    "label": f["label"],
                    "text": f["text"],
                    "acquisition_mode": f.get("acquisition_mode", "discovery"),
                }
                for f in (item.get("facets") or [])
            ],
            "private_notes": [
                str(n.get("text") or "")
                for n in (item.get("private_notes") or [])
                if isinstance(n, Mapping)
            ],
        }
        for item in (inv.get("items") or [])
    ]

    readable = bool(perc.get("readable_mode", False))
    perception_memories = [
        {
            "overlay_id": ov["overlay_id"],
            "round": ov.get("round", 0),
            "kind": ov.get("kind", ""),
            "text": ov["reality_anchor"] if (readable and ov.get("reality_anchor")) else ov["distorted_text"],
            "distorted_text": ov["distorted_text"],
            "reality_anchor": ov.get("reality_anchor", ""),
        }
        for ov in (perc.get("overlays") or [])
    ]

    solved_puzzles = [
        {"puzzle_id": p["puzzle_id"], "title": p["title"], "kind": p["kind"]}
        for p in (puz.get("puzzles") or [])
        if p.get("status") == "solved" and p.get("solved_by") == uid
    ]

    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "viewer_uid": uid,
        "character_id": str(sheet.get("character_id") or uid),
        "character_name": str(player.get("character_name") or uid),
        "status_summary": {
            "hp": sheet.get("hp"),
            "max_hp": sheet.get("max_hp"),
            "sanity": sheet.get("sanity"),
            "max_sanity": sheet.get("max_sanity"),
            "madness_state": sheet.get("madness_state", "sane"),
            "permanent_insanity": bool(sheet.get("permanent_insanity", False)),
            "deceased": bool(sheet.get("deceased", False)),
        },
        "discovered_evidence": discovered_evidence,
        "hypotheses": deepcopy(inv.get("hypotheses") or []) if include_private_notes else [],
        "perception_memories": perception_memories,
        "solved_puzzles": solved_puzzles,
        "remote_messages_count": len(spl.get("messages") or []),
    }
