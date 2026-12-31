"""Full canonical stat-block custom monsters through Plan -> build -> doctor."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from df_import_fixture import build_sample, sample_plan
from tools.df_import.doctor import doctor
from tools.df_import.plan import check_plan


def _full_wyrm() -> dict:
    return {
        "profile_id": "cinder_wyrm",
        "name": "Cinder Wyrm",
        "description": "A winged salamander with a roaring breath; lair roar is adjudicated by the GM.",
        "creature_type": "dragon",
        "hp": 136,
        "armor_class": 18,
        "speed": 40,
        "speeds": {"walk": 40, "fly": 80},
        "abilities": {"str": 20, "dex": 14, "con": 18, "int": 12, "wis": 14, "cha": 18},
        "saving_throws": {"dex": 10, "con": 12},
        "skills": {"perception": 6, "stealth": 4},
        "senses": {"darkvision": 60},
        "passive_perception": 16,
        "resist_damage_types": ["fire"],
        "cr": 9,
        "xp": 5000,
        "attacks": [{
            "id": "bite", "name": "Bite", "damage": "2d10+5",
            "attack_bonus": 11, "range": 10, "damage_type": "fire",
        }],
        "actions": [{
            "id": "multi", "name": "Multiattack", "kind": "multiattack",
            "repeat": {"attack_id": "bite", "count": 2},
        }],
        "traits": [{
            "id": "pack_tactics", "name": "Pack Tactics",
            "text": "Has advantage when an ally is within 5 feet of the target.",
        }],
        "ability_rules": [
            {
                "id": "heated_scales", "name": "Heated Scales",
                "text": "Natural armor is reinforced by heat.",
                "trigger": "passive",
                "effects": [{"modifier": {"armor_class": 1}}],
            },
            {
                "id": "pack_tactics", "trait_id": "pack_tactics",
                "trigger": "passive",
                "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
                "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
            },
        ],
        "legendary_action_uses": 3,
        "legendary_actions": [
            {
                "id": "wing", "name": "Wing Attack", "cost": 1,
                "description": "Make a wing strike against a nearby foe.",
                "effect": {"kind": "attack", "attack_ids": ["bite"]},
            },
            {
                "id": "lair_roar", "name": "Lair Roar", "cost": 2,
                "description": "Lair roar: GM adjudicates terrain rumble and morale.",
                "effect": {"kind": "not_automated"},
            },
        ],
        "reactions": [{
            "id": "parry", "name": "Parry", "kind": "ac_bonus",
            "bonus": 3, "description": "Add 3 to AC against one attack.",
        }],
        "source_pages": [4, 5],
    }


def _blocker_codes(plan: dict) -> set[str]:
    return {
        item["code"] for item in check_plan(plan)
        if item["severity"] == "blocker"
    }


def test_full_custom_monster_passes_plan_check_and_survives_build(tmp_path: Path) -> None:
    plan = sample_plan()
    wyrm = _full_wyrm()
    plan["catalogs"]["monsters"].append(wyrm)
    assert check_plan(plan) == []

    build_dir = build_sample(tmp_path, plan)
    monsters = json.loads((build_dir / "packs/dnd2024/monsters.json").read_text(encoding="utf-8"))
    built = next(row for row in monsters if row.get("profile_id") == "cinder_wyrm")
    assert built["kind"] == "monster"
    assert built["source_ref"] == f"module:{plan['module']['plugin_id']}"
    assert "source_pages" not in built
    for key, value in wyrm.items():
        if key == "source_pages":
            continue
        assert built[key] == value, f"build dropped or rewrote stat-block field {key}"

    report = doctor(plan, build_dir, work_root=build_dir.parent, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["catalog_contract"] is True


def test_local_variant_can_base_on_full_custom_monster_and_run_smoke(tmp_path: Path) -> None:
    plan = sample_plan()
    plan["catalogs"]["monsters"].append(_full_wyrm())
    plan["catalogs"]["monsters"].append({
        "profile_id": "cinder_wyrm_elder",
        "name": "Elder Cinder Wyrm",
        "base": "monster:cinder_wyrm",
        "overrides": {"hp": 160, "armor_class": 19},
        "source_pages": [6],
    })
    plan["catalogs"]["encounters"][0]["enemies"] = [
        {"ref": "monster:cinder_wyrm_elder", "count": 1},
    ]
    plan["catalogs"]["encounters"][1]["enemies"] = [
        {"ref": "monster:cinder_wyrm", "count": 1},
    ]
    assert check_plan(plan) == []

    build_dir = build_sample(tmp_path, plan)
    report = doctor(plan, build_dir, work_root=build_dir.parent, run_smoke_checks=True)
    assert report["checks"]["catalog_contract"] is True, report["issues"]
    assert report["checks"]["combat"] is True, report["issues"]
    assert report["smoke"]["ok"] is True
    assert report["ok"] is True, report["issues"]


def test_full_npc_statblock_supports_canonical_keys(tmp_path: Path) -> None:
    plan = sample_plan()
    plan["catalogs"]["npcs"].append({
        "statblock_id": "ember_sage",
        "name": "Ember Sage",
        "description": "Keeper of the ash library.",
        "hp": 44,
        "armor_class": 15,
        "speed": 30,
        "speeds": {"walk": 30, "fly": 30},
        "abilities": {"str": 10, "dex": 14, "con": 12, "int": 18, "wis": 15, "cha": 14},
        "skills": {"arcana": 8},
        "senses": {"darkvision": 30},
        "attacks": [{
            "id": "cinder_bolt", "name": "Cinder Bolt", "damage": "2d6+4",
            "attack_bonus": 8, "range": 60,
        }],
        "actions": [{
            "id": "multi", "name": "Multiattack", "kind": "multiattack",
            "combo": [{"attack_id": "cinder_bolt", "count": 1}],
        }],
        "source_pages": [3],
    })
    assert check_plan(plan) == []
    build_dir = build_sample(tmp_path, plan)
    npcs = json.loads((build_dir / "packs/dnd2024/npcs.json").read_text(encoding="utf-8"))
    built = next(row for row in npcs if row.get("statblock_id") == "ember_sage")
    assert built["skills"] == {"arcana": 8}
    assert built["speeds"] == {"walk": 30, "fly": 30}
    assert built["actions"][0]["combo"] == [{"attack_id": "cinder_bolt", "count": 1}]
    report = doctor(plan, build_dir, work_root=build_dir.parent, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]


def test_full_record_rejects_runtime_unknown_and_invalid_mechanics() -> None:
    base = sample_plan()
    for key, bad in (
        ("max_hp", 999),
        ("position", [1, 2]),
        ("custom_rider", {"damage": "1d6"}),
    ):
        plan = copy.deepcopy(base)
        monster = copy.deepcopy(_full_wyrm())
        monster[key] = bad
        plan["catalogs"]["monsters"].append(monster)
        assert "plan_unknown_field" in _blocker_codes(plan), key

    for mutate in (
        lambda m: m.update({"attacks": [{"id": "bite", "name": "Bite", "damage": "lots", "attack_bonus": 5, "range": 5}]}),
        lambda m: m["actions"][0].update({"kind": "psychic_wave"}),
        lambda m: m.update({"hp": -3}),
        lambda m: m["ability_rules"][0].update({"trigger": "on_cast"}),
    ):
        plan = copy.deepcopy(base)
        monster = copy.deepcopy(_full_wyrm())
        mutate(monster)
        plan["catalogs"]["monsters"].append(monster)
        assert "plan_field_invalid" in _blocker_codes(plan)


def test_unsupported_mechanic_explicit_degradation_keeps_doctor_green(tmp_path: Path) -> None:
    plan = sample_plan()
    plan["catalogs"]["monsters"].append(_full_wyrm())
    plan["degradations"].append({
        "id": "deg_lair_roar",
        "kind": "unmodeled_ability",
        "target": "catalog:monster:cinder_wyrm",
        "source_pages": [5],
        "what": "Lair Roar terrain rumble uses legendary not_automated option and description text.",
        "where": "description",
    })
    assert check_plan(plan) == []
    build_dir = build_sample(tmp_path, plan)
    report = doctor(plan, build_dir, work_root=build_dir.parent, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["degradations"] is True
