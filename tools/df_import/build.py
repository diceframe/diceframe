"""Deterministic Plan -> single content-pack plugin directory builder.

One imported module/chapter becomes ONE ``content-pack`` plugin that carries the
adventure package (v2 graph), the DnD 2024 catalogs (monster / encounter /
npc_statblock), the world template and the GM Book resource.  All product
defaults are forced here so the author agent cannot get them wrong:

* adventure package ``required_runtime`` is always ``core:dnd2024``
* ``reference_policy`` is never written
* ``recommended_world_id`` equals the world template ``world_id``
* every catalog record gets ``source_ref: module:<plugin_id>``
* only ``.json`` files are written (never media or source files)
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path
from typing import Any

from tools.df_import.plan import (
    PlanError,
    normalize_plan,
    plan_digest,
    require_valid_plan,
)
from tools.df_import.plan_schema import is_variant_record

ADVENTURE_FORMAT_V2 = "diceframe:adventure-graph-v2"
REQUIRED_RUNTIME = {"id": "core:dnd2024", "minimum_version": 1}
WORLD_RULE_DEFAULT = "dnd2024_srd"
CATALOG_DIR = "packs/dnd2024"
CONFIG_SCHEMA = {
    "type": "object",
    "properties": {
        "enabled": {
            "type": "boolean",
            "default": False,
            "ui": {"control": "switch"},
        },
    },
}


def build(plan: dict[str, Any], out_dir: str | Path) -> dict[str, Any]:
    """Validate ``plan`` and write the plugin tree into ``out_dir``."""

    normalized = require_valid_plan(plan)
    target = Path(out_dir)
    _prepare_target(target, str(normalized["module"]["plugin_id"]))
    files = render_plugin_files(normalized)
    root = target.resolve()
    for relative, payload in files.items():
        path = (target / relative).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise PlanError(f"refusing to write outside --out: {relative}") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_dumps(payload), encoding="utf-8", newline="\n")
    return {
        "ok": True,
        "plugin_id": normalized["module"]["plugin_id"],
        "adventure_id": normalized["module"]["adventure_id"],
        "world_id": normalized.get("world", {}).get("world_id", ""),
        "out_dir": str(target),
        "plan_digest": plan_digest(normalized),
        "files": sorted(files),
    }


def render_plugin_files(plan: dict[str, Any]) -> dict[str, Any]:
    """Return ``{relative_path: json_payload}`` for a normalized plan."""

    normalized = normalize_plan(plan)
    module = normalized["module"]
    plugin_id = str(module["plugin_id"])
    adventure_id = str(module.get("adventure_id") or f"plugin:{plugin_id}")
    language = str(module["language"])
    version = str(module["version"])
    adventure = normalized.get("adventure") or {}
    world = normalized.get("world") or {}
    catalogs = normalized.get("catalogs") or {}
    chapter_dir = _chapter_dir(module, adventure)

    files: dict[str, Any] = {}
    files["plugin.json"] = _plugin_manifest(
        normalized, plugin_id, chapter_dir, _has_catalogs(catalogs), bool(world),
    )
    files["config.schema.json"] = dict(CONFIG_SCHEMA)

    manifest = {
        "schema_version": 1,
        "adventure_id": adventure_id,
        "version": version,
        "format": ADVENTURE_FORMAT_V2,
        "world_policy": str(module.get("world_policy") or "fixed"),
        "recommended_world_id": str(world.get("world_id") or ""),
        "required_runtime": dict(REQUIRED_RUNTIME),
        "default_locale": language,
        "supported_locales": [language],
    }
    files[f"adventures/{chapter_dir}/manifest.json"] = manifest
    files[f"adventures/{chapter_dir}/adventure.json"] = _adventure_graph(
        normalized, plugin_id, chapter_dir, str(world.get("world_id") or ""),
    )
    files[f"adventures/{chapter_dir}/locales/{language}/adventure.json"] = {
        "locale_schema_version": 1,
        "locale": language,
        "target": {"kind": "adventure", "id": chapter_dir},
        "fields": {
            "name": str(adventure.get("name") or ""),
            "summary": str(adventure.get("summary") or ""),
        },
    }

    if _has_catalogs(catalogs):
        files[f"{CATALOG_DIR}/monsters.json"] = [
            _catalog_record("monster", record, plugin_id, "profile_id")
            for record in catalogs.get("monsters") or []
        ]
        files[f"{CATALOG_DIR}/encounters.json"] = [
            _catalog_record("encounter_profile", record, plugin_id, "encounter_id")
            for record in catalogs.get("encounters") or []
        ]
        files[f"{CATALOG_DIR}/npcs.json"] = [
            _catalog_record("npc_statblock", record, plugin_id, "statblock_id")
            for record in catalogs.get("npcs") or []
        ]

    if world:
        world_id = str(world.get("world_id") or "")
        template = world.get("template") or {}
        book = world.get("book")
        world_template: dict[str, Any] = {
            "id": world_id,
            "world_id": world_id,
            "world_name": str(template.get("world_name") or ""),
            "language": str(template.get("language") or language),
            "description": str(template.get("description") or ""),
            "world_setting": str(template.get("world_setting") or ""),
            "starter_scene": str(template.get("starter_scene") or ""),
            "default_rule": str(template.get("default_rule") or WORLD_RULE_DEFAULT),
        }
        if isinstance(book, dict) and book.get("entries"):
            book_id = str(book["id"])
            # World schema v3: the World references its primary Book instead of
            # embedding entries.  Normal game creation resolves this declared
            # Book and binds it to the run without any private book_bindings.
            world_template["world_schema_version"] = 3
            world_template["primary_lorebook_ref"] = (
                f"module:{plugin_id}:lorebook:{book_id}"
            )
            files[f"content/lorebooks/{book_id}.json"] = {
                "id": book_id,
                "name": str(book.get("name") or ""),
                "language": str(template.get("language") or language),
                "entries": _book_entries(book.get("entries") or []),
            }
        else:
            world_template["starter_lorebook"] = []
        files[f"content/worlds/{world_id}.json"] = world_template
    return files


def _has_catalogs(catalogs: dict[str, Any]) -> bool:
    return any(catalogs.get(field) for field in ("monsters", "encounters", "npcs"))


def _plugin_manifest(
    plan: dict[str, Any],
    plugin_id: str,
    chapter_dir: str,
    has_catalogs: bool,
    has_world: bool,
) -> dict[str, Any]:
    module = plan["module"]
    adventure = plan.get("adventure") or {}
    contributes: dict[str, list[str]] = {}
    if has_world:
        contributes["world_templates"] = ["content/worlds/*.json"]
        book = (plan.get("world") or {}).get("book")
        if isinstance(book, dict) and book.get("entries"):
            contributes["lorebooks"] = ["content/lorebooks/*.json"]
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": str(module.get("name") or ""),
        "version": str(module["version"]),
        "description": str(module.get("description") or adventure.get("summary") or module.get("name") or ""),
        "plugin_type": "content-pack",
        "content_profile": "adventure-module",
        "content_delivery_mode": "catalog",
        "config_schema": "config.schema.json",
        "adventure_packages": [f"adventures/{chapter_dir}"],
        "capabilities": ["content.world"] if has_world else [],
        "permissions": ["content.read"],
        "contributes": contributes,
        "default_locale": str(module["language"]),
    }
    if has_catalogs:
        manifest["ruleset_catalogs"] = [CATALOG_DIR]
    return manifest


def _adventure_graph(plan: dict[str, Any], plugin_id: str, chapter_dir: str, world_id: str) -> dict[str, Any]:
    adventure = plan.get("adventure") or {}
    graph: dict[str, Any] = {
        "schema_version": 2,
        "kind": "adventure",
        "id": chapter_dir,
        "source_ref": f"module:{plugin_id}",
        "automation_level": str(adventure.get("automation_level") or "guided"),
        "format": ADVENTURE_FORMAT_V2,
        "name": str(adventure.get("name") or ""),
        "summary": str(adventure.get("summary") or ""),
    }
    if adventure.get("estimated_minutes") is not None:
        graph["estimated_minutes"] = adventure["estimated_minutes"]
    if adventure.get("recommended_level"):
        graph["recommended_level"] = str(adventure["recommended_level"])
    if world_id:
        graph["recommended_world_id"] = world_id
    graph["chapters"] = [
        {"id": str(chapter.get("id")), "name": str(chapter.get("name") or "")}
        for chapter in adventure.get("chapters") or []
        if isinstance(chapter, dict)
    ]
    graph["nodes"] = [_node(node) for node in adventure.get("nodes") or [] if isinstance(node, dict)]
    graph["objectives"] = [
        {
            "id": str(item["id"]),
            "name": str(item.get("name") or ""),
            "visibility": str(item.get("visibility") or "public"),
            "node_ids": list(item.get("node_ids") or []),
        }
        for item in adventure.get("objectives") or []
        if isinstance(item, dict)
    ]
    graph["milestones"] = [
        {
            "id": str(item["id"]),
            "name": str(item.get("name") or ""),
            "visibility": str(item.get("visibility") or "public"),
            "node_ids": list(item.get("node_ids") or []),
        }
        for item in adventure.get("milestones") or []
        if isinstance(item, dict)
    ]
    graph["start_node_ids"] = list(adventure.get("start_node_ids") or [])
    seed = adventure.get("world_seed") or {}
    graph["world_seed"] = {
        "entities": [dict(item) for item in seed.get("entities") or []],
        "relations": [dict(item) for item in seed.get("relations") or []],
        "facts": [
            {
                "key": str(fact["key"]),
                "value": fact.get("value"),
                "visibility": str(fact.get("visibility") or "gm"),
            }
            for fact in seed.get("facts") or []
            if isinstance(fact, dict)
        ],
        "processes": [dict(item) for item in seed.get("processes") or []],
    }
    return graph


def _node(node: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": str(node["id"]),
        "type": str(node["type"]),
    }
    if node.get("chapter_id") is not None:
        result["chapter_id"] = str(node["chapter_id"])
    result["visibility"] = str(node.get("visibility") or "public")
    result["optional"] = bool(node.get("optional", False))
    result["name"] = str(node.get("name") or "")
    result["description"] = str(node.get("description") or "")
    for ref_field in ("scene_ref", "encounter_ref"):
        if node.get(ref_field):
            result[ref_field] = str(node[ref_field])
    if node.get("npc_refs"):
        result["npc_refs"] = [str(ref) for ref in node["npc_refs"]]
    if node.get("choice_mode") == "exclusive":
        result["choice_mode"] = "exclusive"
    result["transitions"] = [_transition(item) for item in node.get("transitions") or [] if isinstance(item, dict)]
    result["on_complete"] = [dict(item) for item in node.get("on_complete") or [] if isinstance(item, dict)]
    return result


def _transition(transition: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {"to": str(transition["to"])}
    if transition.get("conditions"):
        result["conditions"] = [dict(item) for item in transition["conditions"] if isinstance(item, dict)]
    if transition.get("choice_id"):
        result["choice_id"] = str(transition["choice_id"])
    if transition.get("choice_label"):
        result["choice_label"] = str(transition["choice_label"])
    return result


def _variant_catalog_record(
    kind: str, record: dict[str, Any], plugin_id: str, id_field: str,
) -> dict[str, Any]:
    """Keep a variant record's author fields; the catalog loader resolves it."""

    if not record.get(id_field):
        raise PlanError(f"{kind} variant record requires {id_field}")
    if "base" not in record:
        raise PlanError(f"{kind} variant record requires base")
    payload: dict[str, Any] = {
        "kind": kind,
        id_field: str(record[id_field]),
        "source_ref": f"module:{plugin_id}",
        "base": copy.deepcopy(record.get("base")),
    }
    if "name" in record:
        payload["name"] = str(record.get("name") or "")
    if "overrides" in record:
        payload["overrides"] = copy.deepcopy(record.get("overrides"))
    if "description" in record:
        payload["description"] = str(record.get("description") or "")
    ordered = {"kind": kind, id_field: payload[id_field]}
    if "name" in payload:
        ordered["name"] = payload["name"]
    ordered["source_ref"] = payload["source_ref"]
    for key, value in payload.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


def _catalog_record(kind: str, record: dict[str, Any], plugin_id: str, id_field: str) -> dict[str, Any]:
    if kind in ("monster", "npc_statblock") and is_variant_record(record):
        return _variant_catalog_record(kind, record, plugin_id, id_field)
    allowed = {
        "monster": (
            "profile_id", "name", "hp", "armor_class", "speed", "abilities",
            "attacks", "description", "creature_type", "ability_rules",
        ),
        "npc_statblock": (
            "statblock_id", "name", "hp", "armor_class", "speed", "abilities",
            "attacks", "description", "creature_type", "ability_rules",
        ),
        "encounter_profile": ("encounter_id", "name", "difficulty", "enemies", "description"),
    }[kind]
    if not record.get(id_field) or not record.get("name"):
        raise PlanError(f"{kind} record requires {id_field} and name")
    payload: dict[str, Any] = {"kind": kind}
    for field in allowed:
        if field == "description":
            payload[field] = str(record.get(field) or "")
        elif field == "attacks":
            payload[field] = [
                {
                    "id": str(attack["id"]),
                    "name": str(attack["name"]),
                    "damage": str(attack["damage"]),
                    "attack_bonus": int(attack["attack_bonus"]),
                    "range": int(attack["range"]),
                }
                for attack in record.get("attacks") or []
                if isinstance(attack, dict)
            ]
        elif field == "enemies":
            entries: list[dict[str, Any]] = []
            for enemy in record.get("enemies") or []:
                if not isinstance(enemy, dict):
                    continue
                entry: dict[str, Any] = {
                    "ref": str(enemy["ref"]),
                    "count": int(enemy["count"]),
                }
                if "overrides" in enemy:
                    entry["overrides"] = copy.deepcopy(enemy.get("overrides"))
                entries.append(entry)
            payload[field] = entries
        elif field == "abilities":
            payload[field] = {
                key: int(record["abilities"][key])
                for key in ("str", "dex", "con", "int", "wis", "cha")
            }
        elif field == "ability_rules":
            if field in record:
                payload[field] = copy.deepcopy(record.get(field))
        elif field in record:
            payload[field] = record[field]
    payload["source_ref"] = f"module:{plugin_id}"
    # keep a stable key order: kind, id field, name, source_ref, then the rest
    ordered: dict[str, Any] = {
        "kind": kind,
        id_field: payload[id_field],
        "name": payload["name"],
        "source_ref": payload["source_ref"],
    }
    for key, value in payload.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


def _book_entries(entries: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            continue
        row: dict[str, Any] = {
            "id": str(entry["id"]),
            "uid": index,
            "name": str(entry.get("name") or ""),
        }
        if entry.get("type"):
            row["type"] = str(entry["type"])
        row["keywords"] = [str(item) for item in entry.get("keywords") or []]
        row["content"] = str(entry.get("content") or "")
        row["visibility"] = str(entry.get("visibility") or "gm")
        rows.append(row)
    return rows


def _chapter_dir(module: dict[str, Any], adventure: dict[str, Any]) -> str:
    explicit = str(module.get("chapter_dir") or "").strip()
    if explicit:
        return explicit
    chapters = adventure.get("chapters") or []
    if chapters and isinstance(chapters[0], dict) and chapters[0].get("id"):
        return str(chapters[0]["id"])
    return "chapter"


def _prepare_target(target: Path, plugin_id: str) -> None:
    if target.exists():
        if not target.is_dir():
            raise PlanError(f"out path is not a directory: {target}")
        entries = list(target.iterdir())
        if entries:
            manifest = target / "plugin.json"
            existing_id = ""
            if manifest.is_file():
                try:
                    existing_id = str(json.loads(manifest.read_text(encoding="utf-8")).get("id") or "")
                except (OSError, json.JSONDecodeError):
                    existing_id = ""
            if existing_id != plugin_id:
                raise PlanError(
                    f"out directory {target} is not empty and is not a build of {plugin_id!r}"
                )
            shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)


def _dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


__all__ = ["CATALOG_DIR", "build", "render_plugin_files"]
