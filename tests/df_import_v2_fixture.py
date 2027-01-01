"""Synthetic, copyright-free Plan v2 (tactical profile) golden fixture.

Pure data + media builder: imports no ruleset or engine modules so it can be
shared by contract tests, compiler/doctor tests and the author skill example.
"""

from __future__ import annotations

import copy
import io
from pathlib import Path
from typing import Any

from PIL import Image

from df_import_fixture import sample_plan


def _png_bytes(color: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def write_golden_media(root: Path) -> dict[str, str]:
    """Write the two packaged source images under ``root/media`` and return paths."""

    media = root / "media"
    media.mkdir(parents=True, exist_ok=True)
    files = {
        "map_harbor": media / "harbor.png",
        "note_img": media / "note.png",
    }
    files["map_harbor"].write_bytes(_png_bytes((40, 100, 150), (400, 300)))
    files["note_img"].write_bytes(_png_bytes((210, 190, 130), (200, 200)))
    return {key: str(path) for key, path in files.items()}


def golden_plan_v2() -> dict[str, Any]:
    """Return a complete tactical Plan v2 accepted by ``check_plan_v2`` with zero issues.

    Exercises all five ``on_complete`` outcome types, milestone advancement to
    level 2, one tactical scene with token/wall and a packaged background image,
    a local NPC entity, two handouts (text-only and illustrated) and two item
    entries.  Copyright-free synthetic harbor setting.
    """

    plan = copy.deepcopy(sample_plan())
    plan["plan_version"] = 2
    plan["runtime"] = "core:dnd2024"
    plan["profile"] = "tactical"

    adventure = plan["adventure"]
    node_map = {node["id"]: node for node in adventure["nodes"]}
    node_map["quiet_shore"]["type"] = "ending"

    adventure["world_seed"]["facts"].append({
        "key": "demo.harbor_rumor",
        "value": "Lanterns dim at the old pier after dusk.",
        "visibility": "gm",
    })
    adventure["milestone_advancement"] = [
        {"milestone_id": "m_clear_cellar", "target_level": 2},
    ]
    adventure["scenes"] = [{
        "scene_id": "harbor_map",
        "name": "Harbor Map",
        "asset_id": "map_harbor",
        "tokens": [
            {"token_id": "tok_master", "x": 100, "y": 120.5, "npc_ref": "npc:harbor_master"},
        ],
        "walls": [
            {"wall_id": "w1", "x0": 0, "y0": 0, "x1": 100, "y1": 0, "door": 1, "door_state": 0},
        ],
    }]
    adventure["npc_entities"] = [{
        "npc_id": "harbor_master",
        "name": "Harbor Master",
        "description": "Keeper of the quay.",
    }]
    adventure["handouts"] = [
        {"handout_id": "note_1", "name": "Torn Note", "description": "A damp note about the cellar hatch."},
        {
            "handout_id": "sketch_2",
            "name": "Pier Sketch",
            "description": "A rough sketch of the cellar hatch.",
            "asset_id": "note_img",
        },
    ]

    node_map["arrival"]["scene_ref"] = "scene:harbor_map"
    node_map["arrival"]["npc_refs"] = ["npc:harbor_master"]
    node_map["arrival"]["gm_notes"] = "Keep tension low."
    node_map["arrival"]["on_complete"] = [
        {"type": "world_op", "op": {"op": "set_fact", "key": "demo.courtesy_done", "value": True}},
        {"type": "reveal", "kind": "handout", "ref": "handout:note_1"},
        {"type": "reveal", "kind": "fact", "ref": "demo.harbor_rumor"},
    ]
    node_map["cellar_rats"]["on_complete"] = [
        {"type": "world_op", "op": {"op": "set_fact", "key": "demo.rats_defeated", "value": True}},
        {"type": "progress_event", "kind": "objective_completed", "id": "o_clear_cellar"},
        {"type": "progress_event", "kind": "milestone_reached", "id": "m_clear_cellar"},
        {"type": "item_reward", "ref": "item:healing_salve", "quantity": 2},
        {"type": "currency_reward", "amount": 25},
        {"type": "reveal", "kind": "handout", "ref": "handout:sketch_2"},
    ]

    plan["media"] = {
        "assets": [
            {
                "asset_id": "map_harbor",
                "kind": "map",
                "handling": "packaged",
                "path": "media/harbor.png",
                "role": "scene_image",
            },
            {
                "asset_id": "note_img",
                "kind": "illustration",
                "handling": "packaged",
                "path": "media/note.png",
                "role": "handout_image",
            },
        ]
    }
    plan["catalogs"]["items"] = [{
        "item_id": "healing_salve",
        "name": "Healing Salve",
        "category": "equipment",
        "description": "A soothing salve.",
        "source_pages": [2],
    }]
    # GM lorebook entries carry source_pages; NPC persona prose lives here.
    plan["world"]["book"]["entries"][0]["source_pages"] = [2]
    return plan
