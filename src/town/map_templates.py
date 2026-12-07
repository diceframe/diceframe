"""Reusable HD-2D Map Layout Templates for DiceFrame Worlds (/town).

Supports both built-in curated starter templates (showcasing the expanded 12 building
archetypes + 20 interactive 3D world props) and player-saved custom templates persisted
under `data/towns/asset_library/map_templates.json`.

Zero runtime CJK string literals: all localized labels live in frontend `copy.ts`.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import secrets
import time
from typing import Any

from .gameplay import ensure_gameplay_state
from .map_ai import PROP_CATALOG, VALID_PROP_KINDS, is_building_prop_kind

VALID_TOPOLOGIES = frozenset(
    {"river_valley", "snow_hollow", "island_ring", "peninsula", "twin_rivers", "ring_town"}
)

_PROP_META_BY_KIND: dict[str, dict[str, Any]] = {item["kind"]: item for item in PROP_CATALOG}

BUILTIN_MAP_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": "tpl_grand_market",
        "builtin": True,
        "nameKey": "tplGrandMarket",
        "topology": "ring_town",
        "seed": "MARKET-RING-2026",
        "recommendedThemes": ["qingyun", "mistbrook"],
        "props": [
            {"kind": "build_store", "label": "Central Emporium", "x": 1960, "y": 540, "rotY": 0},
            {"kind": "build_apothecary", "label": "Herbal Apothecary", "x": 860, "y": 540, "rotY": 0},
            {"kind": "build_watchtower", "label": "Clock Watchtower", "x": 1410, "y": 290, "rotY": 0},
            {"kind": "stone_well", "label": "Plaza Well", "x": 1420, "y": 760, "rotY": 0},
            {"kind": "stall", "label": "Spice Stall", "x": 1220, "y": 710, "rotY": 0},
            {"kind": "stall", "label": "Silk Stall", "x": 1620, "y": 710, "rotY": 0},
            {"kind": "stall", "label": "Bakery Stall", "x": 1420, "y": 910, "rotY": 0},
            {"kind": "noticeboard", "label": "Market Noticeboard", "x": 1310, "y": 830, "rotY": 0},
            {"kind": "wind_lantern", "label": "Festival Lantern", "x": 1240, "y": 620, "rotY": 0},
            {"kind": "wind_lantern", "label": "Festival Lantern", "x": 1600, "y": 620, "rotY": 0},
            {"kind": "bench", "label": "Plaza Bench", "x": 1520, "y": 840, "rotY": 0},
            {"kind": "barrel_stack", "label": "Merchant Barrels", "x": 1760, "y": 660, "rotY": 0},
        ],
    },
    {
        "id": "tpl_frontier_fort",
        "builtin": True,
        "nameKey": "tplFrontierFort",
        "topology": "river_valley",
        "seed": "FRONTIER-KEEP-408",
        "recommendedThemes": ["mistbrook", "snow_village"],
        "props": [
            {"kind": "build_gatehouse", "label": "East Gatehouse", "x": 2220, "y": 760, "rotY": 0},
            {"kind": "build_watchtower", "label": "North Watchtower", "x": 1820, "y": 320, "rotY": 0},
            {"kind": "build_council", "label": "Garrison Hall", "x": 1540, "y": 440, "rotY": 0},
            {"kind": "build_smithy", "label": "Armory Forge", "x": 2080, "y": 1100, "rotY": 0},
            {"kind": "brazier", "label": "Gate Brazier", "x": 2080, "y": 680, "rotY": 0},
            {"kind": "brazier", "label": "Gate Brazier", "x": 2080, "y": 850, "rotY": 0},
            {"kind": "camp_tent", "label": "Scout Tent", "x": 620, "y": 540, "rotY": 0},
            {"kind": "camp_tent", "label": "Supply Tent", "x": 620, "y": 980, "rotY": 0},
            {"kind": "campfire", "label": "Watch Campfire", "x": 760, "y": 760, "rotY": 0},
            {"kind": "supply_crate", "label": "Ration Crates", "x": 1740, "y": 860, "rotY": 0},
            {"kind": "signpost", "label": "Frontier Signpost", "x": 1460, "y": 760, "rotY": 0},
            {"kind": "wood_fence", "label": "Barricade Fence", "x": 1960, "y": 620, "rotY": 0},
        ],
    },
    {
        "id": "tpl_sanctuary_grove",
        "builtin": True,
        "nameKey": "tplSanctuaryGrove",
        "topology": "snow_hollow",
        "seed": "SANCTUARY-719",
        "recommendedThemes": ["snow_village", "qingyun"],
        "props": [
            {"kind": "build_shrine", "label": "Moonlit Shrine", "x": 1380, "y": 290, "rotY": 0},
            {"kind": "build_archive", "label": "Scripture Library", "x": 860, "y": 460, "rotY": 0},
            {"kind": "build_apothecary", "label": "Sanctuary Clinic", "x": 1900, "y": 460, "rotY": 0},
            {"kind": "altar", "label": "Votive Altar", "x": 1380, "y": 560, "rotY": 0},
            {"kind": "statue", "label": "Guardian Statue", "x": 1380, "y": 760, "rotY": 0},
            {"kind": "stone_table", "label": "Courtyard Tea Table", "x": 1160, "y": 780, "rotY": 0},
            {"kind": "stone_table", "label": "Courtyard Tea Table", "x": 1600, "y": 780, "rotY": 0},
            {"kind": "flower_bed", "label": "Herb Garden", "x": 1180, "y": 640, "rotY": 0},
            {"kind": "flower_bed", "label": "Herb Garden", "x": 1580, "y": 640, "rotY": 0},
            {"kind": "wind_lantern", "label": "Shrine Lantern", "x": 1280, "y": 520, "rotY": 0},
            {"kind": "wind_lantern", "label": "Shrine Lantern", "x": 1480, "y": 520, "rotY": 0},
            {"kind": "stone_well", "label": "Sacred Well", "x": 1380, "y": 960, "rotY": 0},
        ],
    },
    {
        "id": "tpl_castaway_harbor",
        "builtin": True,
        "nameKey": "tplCastawayHarbor",
        "topology": "island_ring",
        "seed": "CASTAWAY-COVE-518",
        "recommendedThemes": ["tropical_island"],
        "props": [
            {"kind": "build_watchtower", "label": "Signal Lighthouse", "x": 1380, "y": 420, "rotY": 0},
            {"kind": "build_dockhouse", "label": "Harbor Boathouse", "x": 920, "y": 1020, "rotY": 0},
            {"kind": "build_hut", "label": "West Beach Hut", "x": 760, "y": 680, "rotY": 0},
            {"kind": "build_hut", "label": "East Palm Hut", "x": 1980, "y": 680, "rotY": 0},
            {"kind": "campfire", "label": "Signal Campfire", "x": 1380, "y": 760, "rotY": 0},
            {"kind": "camp_tent", "label": "Survivor Tent", "x": 1180, "y": 740, "rotY": 0},
            {"kind": "camp_tent", "label": "Survivor Tent", "x": 1580, "y": 740, "rotY": 0},
            {"kind": "wooden_boat", "label": "Beached Skiff", "x": 1140, "y": 1120, "rotY": 0},
            {"kind": "supply_crate", "label": "Washed-up Supply", "x": 1460, "y": 890, "rotY": 0},
            {"kind": "drying_rack", "label": "Fish Drying Rack", "x": 1020, "y": 900, "rotY": 0},
            {"kind": "barrel_stack", "label": "Freshwater Barrels", "x": 1280, "y": 860, "rotY": 0},
        ],
    },
    {
        "id": "tpl_twilight_fair",
        "builtin": True,
        "nameKey": "tplTwilightFair",
        "topology": "twin_rivers",
        "seed": "TWILIGHT-FAIR-909",
        "recommendedThemes": ["qingyun", "mistbrook"],
        "props": [
            {"kind": "build_tavern", "label": "Riverside Tavern", "x": 1520, "y": 380, "rotY": 0},
            {"kind": "build_shrine", "label": "Lantern Pavilion", "x": 1520, "y": 1140, "rotY": 0},
            {"kind": "build_store", "label": "Night Curio Shop", "x": 2080, "y": 760, "rotY": 0},
            {"kind": "wind_lantern", "label": "Night Lantern", "x": 1360, "y": 640, "rotY": 0},
            {"kind": "wind_lantern", "label": "Night Lantern", "x": 1680, "y": 640, "rotY": 0},
            {"kind": "wind_lantern", "label": "Night Lantern", "x": 1360, "y": 880, "rotY": 0},
            {"kind": "wind_lantern", "label": "Night Lantern", "x": 1680, "y": 880, "rotY": 0},
            {"kind": "stall", "label": "Lantern Stall", "x": 1240, "y": 760, "rotY": 0},
            {"kind": "stall", "label": "Tea & Snack Stall", "x": 1800, "y": 760, "rotY": 0},
            {"kind": "stone_table", "label": "Moonlight Table", "x": 1520, "y": 760, "rotY": 0},
            {"kind": "brazier", "label": "Plaza Firebowl", "x": 1520, "y": 620, "rotY": 0},
            {"kind": "flower_bed", "label": "Lotus Planter", "x": 1520, "y": 900, "rotY": 0},
        ],
    },
    {
        "id": "tpl_blank_peninsula",
        "builtin": True,
        "nameKey": "tplBlankPeninsula",
        "topology": "peninsula",
        "seed": "CANVAS-101",
        "recommendedThemes": ["qingyun", "mistbrook", "snow_village", "tropical_island"],
        "props": [],
    },
)


def _templates_file(data_dir: Path) -> Path:
    root = Path(data_dir) / "towns" / "asset_library"
    root.mkdir(parents=True, exist_ok=True)
    return root / "map_templates.json"


def _load_custom_templates(data_dir: Path) -> list[dict[str, Any]]:
    path = _templates_file(data_dir)
    if not path.is_file():
        return []
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(parsed, list):
            return [t for t in parsed if isinstance(t, dict) and t.get("id")]
    except Exception:
        pass
    return []


def _save_custom_templates(data_dir: Path, templates: list[dict[str, Any]]) -> None:
    path = _templates_file(data_dir)
    path.write_text(json.dumps(templates, ensure_ascii=False, indent=2), encoding="utf-8")


def _normalize_template_props(raw_props: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in (raw_props or [])[:120]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "bench").strip().lower()
        if kind not in VALID_PROP_KINDS:
            continue
        out.append(
            {
                "kind": kind,
                "label": str(item.get("label") or kind).strip()[:40],
                "x": max(48, min(4096, int(item.get("x", 1380)))),
                "y": max(48, min(4096, int(item.get("y", 760)))),
                "scale": max(0.3, min(3.0, float(item.get("scale", 1.0)))),
                "rotY": float(item.get("rotY", 0.0)) % 360.0,
                "imageUrl": str(item.get("imageUrl") or "").strip()[:240],
            }
        )
    return out


def list_map_templates(data_dir: Path) -> list[dict[str, Any]]:
    """Return built-in starter templates + user-saved custom reusable templates."""
    items: list[dict[str, Any]] = []
    for tpl in BUILTIN_MAP_TEMPLATES:
        entry = copy.deepcopy(tpl)
        props = entry.get("props") or []
        entry["buildingCount"] = sum(1 for p in props if is_building_prop_kind(str(p.get("kind") or "")))
        entry["propCount"] = len(props) - entry["buildingCount"]
        items.append(entry)

    for raw in _load_custom_templates(data_dir):
        entry = copy.deepcopy(raw)
        entry["builtin"] = False
        props = entry.get("props") or []
        entry["buildingCount"] = sum(1 for p in props if is_building_prop_kind(str(p.get("kind") or "")))
        entry["propCount"] = len(props) - entry["buildingCount"]
        items.append(entry)
    return items


def save_map_template(
    data_dir: Path,
    *,
    name: str,
    description: str = "",
    theme_id: str = "",
    topology: str = "river_valley",
    seed: str = "",
    decor_props: list[dict[str, Any]] | None = None,
    template_id: str = "",
) -> dict[str, Any]:
    """Save or update a reusable custom map template from a town layout."""
    clean_name = str(name or "").strip()[:48]
    if not clean_name:
        return {"ok": False, "code": "missing_template_name"}

    clean_topo = str(topology or "river_valley").strip().lower()
    if clean_topo not in VALID_TOPOLOGIES:
        clean_topo = "river_valley"

    clean_props = _normalize_template_props(list(decor_props or []))
    custom = _load_custom_templates(data_dir)

    clean_id = "".join(ch for ch in str(template_id or "") if ch.isalnum() or ch in {"-", "_"})[:40]
    if not clean_id or clean_id.startswith("tpl_"):
        clean_id = f"utpl-{secrets.token_hex(4)}"

    entry = {
        "id": clean_id,
        "builtin": False,
        "name": clean_name,
        "description": str(description or "").strip()[:160],
        "themeId": str(theme_id or "").strip()[:32],
        "topology": clean_topo,
        "seed": str(seed or "").strip()[:40],
        "props": clean_props,
        "buildingCount": sum(1 for p in clean_props if is_building_prop_kind(p["kind"])),
        "propCount": sum(1 for p in clean_props if not is_building_prop_kind(p["kind"])),
        "updatedAt": int(time.time() * 1000),
    }

    existing_idx = next((i for i, t in enumerate(custom) if t.get("id") == clean_id), -1)
    if existing_idx >= 0:
        custom[existing_idx] = entry
    else:
        custom.insert(0, entry)
        del custom[40:]
    _save_custom_templates(data_dir, custom)
    return {"ok": True, "template": entry, "templates": list_map_templates(data_dir)}


def delete_map_template(data_dir: Path, template_id: str) -> dict[str, Any]:
    clean_id = str(template_id or "").strip()
    if not clean_id or clean_id.startswith("tpl_"):
        return {"ok": False, "code": "cannot_delete_builtin_template"}
    custom = _load_custom_templates(data_dir)
    kept = [t for t in custom if t.get("id") != clean_id]
    if len(kept) == len(custom):
        return {"ok": False, "code": "template_not_found"}
    _save_custom_templates(data_dir, kept)
    return {"ok": True, "templates": list_map_templates(data_dir)}


def sync_custom_building_locations(town: dict[str, Any]) -> None:
    """Keep `town['locations']` synchronized with player-placed custom 3D buildings so AI uses them."""
    ensure_gameplay_state(town)
    base_locs = [
        loc
        for loc in (town.get("locations") or [])
        if isinstance(loc, dict) and not loc.get("customBuilding")
    ]
    custom_locs: list[dict[str, Any]] = []
    building_count = 0
    prop_count = 0

    for prop in town.get("decorProps") or []:
        if not isinstance(prop, dict):
            continue
        kind = str(prop.get("kind") or "").strip().lower()
        if is_building_prop_kind(kind):
            building_count += 1
            pid = str(prop.get("id") or "")
            label = str(prop.get("label") or kind).strip()[:40]
            custom_locs.append(
                {
                    "id": pid,
                    "name": label,
                    "description": f"{label} ({kind})",
                    "indoor": True,
                    "customBuilding": True,
                    "buildingKind": kind,
                    "x": int(prop.get("x", 1380)),
                    "y": int(prop.get("y", 760)),
                }
            )
        else:
            prop_count += 1

    town["locations"] = [*base_locs, *custom_locs]
    base_decor = max(20, int(town.get("decorScore", 50)))
    town["decorScore"] = min(300, max(base_decor, 40 + building_count * 12 + prop_count * 4))


def apply_map_template_to_town(
    data_dir: Path,
    town: dict[str, Any],
    template_id: str,
    *,
    replace_existing: bool = True,
    apply_seed: bool = False,
) -> dict[str, Any]:
    """Apply a built-in or user-saved map template onto an active town save."""
    ensure_gameplay_state(town)
    all_tpls = list_map_templates(data_dir)
    tpl = next((t for t in all_tpls if t.get("id") == template_id), None)
    if tpl is None:
        return {"ok": False, "code": "template_not_found"}

    topo = str(tpl.get("topology") or "").strip().lower()
    if topo in VALID_TOPOLOGIES:
        town["hd2dTopology"] = topo
    if apply_seed and str(tpl.get("seed") or "").strip():
        town["seed"] = str(tpl["seed"]).strip()[:40]

    active_zone = str(town.get("activeZoneId") or "main")
    if replace_existing:
        existing = [
            p for p in (town.get("decorProps") or [])
            if str(p.get("zoneId") or "main") != active_zone
        ]
    else:
        existing = list(town.get("decorProps") or [])

    for item in tpl.get("props") or []:
        kind = str(item.get("kind") or "bench").strip().lower()
        if kind not in VALID_PROP_KINDS:
            continue
        meta = _PROP_META_BY_KIND.get(kind, {})
        existing.append(
            {
                "id": f"prop-{secrets.token_hex(4)}",
                "kind": kind,
                "isNightLight": bool(meta.get("isNightLight", False)),
                "label": str(item.get("label") or kind).strip()[:40],
                "imageUrl": str(item.get("imageUrl") or "").strip()[:240],
                "x": int(item.get("x", 1380)),
                "y": int(item.get("y", 760)),
                "scale": float(item.get("scale", 1.0)),
                "rotY": float(item.get("rotY", 0.0)) % 360.0,
                "zoneId": active_zone,
            }
        )

    town["decorProps"] = existing[:120]
    town["activeMapTemplateId"] = str(tpl["id"])
    sync_custom_building_locations(town)
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "template": tpl, "decorProps": town["decorProps"]}
