"""Synthetic, copyright-free Import Plan fixture shared by df_import tests."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any


def sample_plan() -> dict[str, Any]:
    """Return a small valid two-encounter plan (no copyrighted content)."""

    return {
        "plan_version": 1,
        "module": {
            "plugin_id": "demo-isle-ch1",
            "adventure_id": "plugin:demo-isle-ch1",
            "name": "Demo Isle Chapter One",
            "version": "0.1.0",
            "language": "en",
            "runtime": "core:dnd2024",
            "world_policy": "fixed",
            "description": "Synthetic chapter for importer tests.",
            "chapter_dir": "demo_ch1",
            "source_policy": {
                "forced_opening": True,
                "invent_endings": False,
                "value_conflict": "source_wins",
                "unmodeled": "text_only",
            },
        },
        "source": {
            "files": [{"path": "demo.pdf", "sha256": "0" * 64, "pages_total": 2}],
            "sections": [{"section_id": "ch1", "pages": [1, 2], "deferred": False}],
        },
        "world": {
            "world_id": "demo_isle",
            "template": {
                "world_name": "Demo Isle",
                "language": "en",
                "description": "A small synthetic island setting for importer tests.",
                "world_setting": "A quiet harbor and a cellar beneath the old watchtower.",
                "starter_scene": "You arrive at the harbor at dusk as the lanterns are lit.",
                "default_rule": "dnd2024_srd",
            },
            "book": {
                "id": "gm-notes",
                "name": "Demo Isle GM Notes",
                "entries": [{
                    "id": "gm_cellar_secret",
                    "name": "Cellar Secret",
                    "type": "location",
                    "tier": "background",
                    "keywords": ["cellar", "hatch"],
                    "content": "Behind the crates in the cellar there is a hidden iron hatch.",
                    "visibility": "gm",
                    "source_pages": [2],
                }],
            },
        },
        "adventure": {
            "name": "Demo Isle Chapter One",
            "summary": "A short synthetic adventure used by importer tests.",
            "automation_level": "guided",
            "chapters": [{"id": "ch1", "name": "Chapter One"}],
            "start_node_ids": ["arrival", "gm_notes"],
            "nodes": [
                {
                    "id": "arrival",
                    "type": "scene",
                    "chapter_id": "ch1",
                    "visibility": "public",
                    "optional": False,
                    "name": "Arrival at the Harbor",
                    "description": "You step off the boat onto the quiet dock.",
                    "source_pages": [1],
                    "transitions": [{"to": "cellar_rats"}],
                    "on_complete": [],
                },
                {
                    "id": "cellar_rats",
                    "type": "encounter",
                    "chapter_id": "ch1",
                    "visibility": "public",
                    "optional": False,
                    "name": "Rats in the Cellar",
                    "description": "A sewer rat scurries out from behind the crates.",
                    "source_pages": [2],
                    "encounter_ref": "encounter_profile:cellar_rats",
                    "transitions": [{"to": "quiet_shore"}],
                    "on_complete": [
                        {"type": "world_op", "op": {"op": "set_fact", "key": "demo.rats_defeated", "value": True}},
                        {"type": "progress_event", "kind": "objective_completed", "id": "o_clear_cellar"},
                        {"type": "progress_event", "kind": "milestone_reached", "id": "m_clear_cellar"},
                    ],
                },
                {
                    "id": "quiet_shore",
                    "type": "scene",
                    "chapter_id": "ch1",
                    "visibility": "public",
                    "optional": False,
                    "name": "Quiet Shore",
                    "description": "The trail ends on a stretch of dark shingle.",
                    "source_pages": [2],
                    "transitions": [],
                    "on_complete": [],
                },
                {
                    "id": "gm_notes",
                    "type": "reference",
                    "chapter_id": "ch1",
                    "visibility": "gm",
                    "optional": True,
                    "name": "GM Notes",
                    "description": "The sewer rat guards the hidden iron hatch behind the crates.",
                    "source_pages": [2],
                    "transitions": [],
                    "on_complete": [],
                },
            ],
            "objectives": [{
                "id": "o_clear_cellar",
                "name": "Clear the cellar",
                "visibility": "public",
                "node_ids": ["cellar_rats"],
            }],
            "milestones": [{
                "id": "m_clear_cellar",
                "name": "Cellar cleared",
                "visibility": "public",
                "node_ids": ["cellar_rats"],
            }],
            "world_seed": {
                "entities": [],
                "relations": [],
                "facts": [{"key": "demo.rats_defeated", "value": False, "visibility": "gm"}],
                "processes": [],
            },
        },
        "catalogs": {
            "monsters": [
                {
                    "profile_id": "sewer_rat",
                    "name": "Sewer Rat",
                    "hp": 7,
                    "armor_class": 12,
                    "speed": 30,
                    "abilities": {"str": 8, "dex": 14, "con": 10, "int": 2, "wis": 10, "cha": 4},
                    "attacks": [{"id": "bite", "name": "Bite", "damage": "1d4+2", "attack_bonus": 4, "range": 5}],
                    "description": "A dog-sized rat with wet fur and yellow teeth.",
                    "creature_type": "beast",
                    "source_pages": [2],
                },
                {
                    "profile_id": "dock_crab",
                    "name": "Dock Crab",
                    "hp": 5,
                    "armor_class": 13,
                    "speed": 20,
                    "abilities": {"str": 10, "dex": 12, "con": 10, "int": 1, "wis": 8, "cha": 4},
                    "attacks": [{"id": "pincer", "name": "Pincer", "damage": "1d4+1", "attack_bonus": 3, "range": 5}],
                    "description": "A pale crab that clicks its claws across the planks.",
                    "creature_type": "beast",
                    "source_pages": [1],
                },
            ],
            "encounters": [
                {
                    "encounter_id": "cellar_rats",
                    "name": "Cellar Rats",
                    "difficulty": "standard",
                    "enemies": [{"ref": "monster:sewer_rat", "count": 1}],
                    "description": "A single sewer rat defends the cellar.",
                    "source_pages": [2],
                },
                {
                    "encounter_id": "dock_crabs",
                    "name": "Dock Crabs",
                    "difficulty": "story",
                    "enemies": [{"ref": "monster:dock_crab", "count": 1}],
                    "description": "A dock crab scuttles across the planks.",
                    "source_pages": [1],
                },
            ],
            "npcs": [{
                "statblock_id": "innkeeper_vale",
                "name": "Innkeeper Vale",
                "hp": 10,
                "armor_class": 11,
                "speed": 30,
                "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 12},
                "attacks": [{"id": "club", "name": "Club", "damage": "1d4", "attack_bonus": 2, "range": 5}],
                "description": "A cheerful innkeeper who knows every ship in the harbor.",
                "creature_type": "humanoid",
                "source_pages": [1],
            }],
        },
        "media": {"assets": []},
        "degradations": [{
            "id": "d01",
            "kind": "unmodeled_ability",
            "target": "catalog:monster:sewer_rat",
            "source_pages": [2],
            "what": "Disease on bite is kept as description text.",
            "where": "description",
        }],
        "decisions": [{
            "id": "policy_forced_opening",
            "kind": "policy",
            "source_pages": [1],
            "what": "Made the opening rat encounter unavoidable.",
            "why": "source_policy.forced_opening=true",
        }],
        "open_questions": [{
            "id": "q_guard_schedule",
            "blocking": False,
            "what": "The guard schedule is not stated.",
            "handling": "Kept as narrative text.",
        }],
        "verification": {
            "smoke_encounters": ["cellar_rats", "dock_crabs"],
            "expected_ending": False,
            "expected_terminal_nodes": ["quiet_shore"],
        },
    }


def featured_plan() -> dict[str, Any]:
    """Sample plan with S4 authoring features: ability_rules, variant, override."""

    plan = sample_plan()
    plan["catalogs"]["monsters"][0]["ability_rules"] = [{
        "id": "moss_hide",
        "name": "Moss Hide",
        "text": "Damp moss turns aside the first blow.",
        "trigger": "passive",
        "effects": [{"modifier": {"armor_class": 1}}],
    }]
    plan["catalogs"]["monsters"].append({
        "profile_id": "goblin_scout",
        "name": "Goblin Scout",
        "base": {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
        "overrides": {
            "hp": 9,
            "ability_rules": [{
                "id": "pack_call",
                "name": "Pack Call",
                "text": "The scout has advantage when an ally is within 5 feet of the target.",
                "trigger": "passive",
                "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
                "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
            }],
        },
        "source_pages": [1],
    })
    plan["catalogs"]["npcs"][0]["ability_rules"] = [{
        "id": "swift_wings",
        "name": "Swift Wings",
        "text": "The innkeeper can fly briefly.",
        "trigger": "passive",
        "effects": [{"modifier": {"speed": {"fly": 20}}}],
    }]
    plan["catalogs"]["encounters"][0]["enemies"][0]["overrides"] = {"hp": 9}
    return plan


def mutated_plan(**changes: Any) -> dict[str, Any]:
    """Return a sample plan with top-level keys replaced (deep copied)."""

    plan = copy.deepcopy(sample_plan())
    plan.update(changes)
    return plan


def node_by_id(plan: dict[str, Any], node_id: str) -> dict[str, Any]:
    for node in plan["adventure"]["nodes"]:
        if node["id"] == node_id:
            return node
    raise KeyError(node_id)


def build_sample(tmp_path: Path, plan: dict[str, Any] | None = None) -> Path:
    from tools.df_import.build import build

    source = copy.deepcopy(plan) if plan is not None else sample_plan()
    plugin_id = str(source["module"]["plugin_id"])
    target = tmp_path / "build" / plugin_id
    build(source, target)
    return target
