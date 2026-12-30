"""Regression tests for Adventure v2 AI context, investigation contracts, and examples."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.engine.modules import (
    ruleset_runtime,
)
from src.rulesets.dnd2024.play.contracts import resolve_v2_encounter_access
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


class _Inst:
    def __init__(self) -> None:
        self.modules = {"ruleset_runtime": ruleset_runtime.fresh()}
        self.language = "zh-CN"


def _make_local_bundle(
    root: Path,
    name: str,
    encounter_ref: str,
    ref_policy: str | None = "adventure-local",
    *,
    presets: list[dict[str, Any]] | None = None,
) -> Path:
    d = root / name
    (d / "content" / "encounters").mkdir(parents=True)
    (d / "locales" / "zh-CN").mkdir(parents=True)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "adventure_id": f"test:{name}",
        "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2",
        "world_policy": "portable",
        "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
        "default_locale": "zh-CN",
        "supported_locales": ["zh-CN"],
    }
    if ref_policy:
        manifest["reference_policy"] = ref_policy
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    adv = {
        "schema_version": 1,
        "kind": "adventure",
        "id": name,
        "name": name,
        "source_ref": "test:suite",
        "automation_level": "deterministic",
        "format": "diceframe:adventure-graph-v2",
        "start_node_ids": ["n1"],
        "nodes": [
            {
                "id": "n1",
                "type": "encounter",
                "name": "Bridge Ambush",
                "description": "Goblins attack on the bridge.",
                "encounter_ref": encounter_ref,
                "transitions": [],
            }
        ],
    }
    (d / "adventure.json").write_text(json.dumps(adv), encoding="utf-8")
    if presets is None:
        presets = [
            {
                "id": "local_preset",
                "difficulty": "standard",
                "enemies": [
                    {
                        "id": "g1",
                        "profile_id": "goblin_minion",
                        "hp": 7,
                        "armor_class": 12,
                        "speed": 30,
                        "position": 25,
                        "initiative_modifier": 2,
                        "abilities": {"str": 8, "dex": 15, "con": 10, "int": 10, "wis": 8, "cha": 8},
                        "saving_throws": {"str": -1, "dex": 2, "con": 0, "int": 0, "wis": -1, "cha": -1},
                        "attacks": [
                            {
                                "id": "dagger",
                                "attack_bonus": 4,
                                "damage": "1d4+2",
                                "damage_type": "piercing",
                                "range": 5,
                                "long_range": 60,
                            }
                        ],
                    }
                ],
            }
        ]
    cat = {
        "schema_version": 1,
        "kind": "encounter_catalog",
        "id": "local_pack",
        "name": "Embedded Encounter Catalog",
        "source_ref": "test:suite",
        "automation_level": "deterministic",
        "presets": presets,
    }
    (d / "content" / "encounters" / "local.json").write_text(json.dumps(cat), encoding="utf-8")
    return d


# ---- A1: unified self-contained encounter_ref -------------------------------


def test_a1_local_policy_allows_embedded_profile_preset_ref(tmp_path: Path) -> None:
    _make_local_bundle(tmp_path, "profile_pkg", "encounter_profile:local_preset", "adventure-local")
    bundle = AdventureBundleLoader(tmp_path).load("profile_pkg")
    inst = _Inst()
    prog = {"adventure_id": bundle.manifest.adventure_id, "active_nodes": ["n1"], "completed_nodes": []}
    access = resolve_v2_encounter_access(inst, bundle.adventure, prog, bundle=bundle)
    assert access.mode == "story"
    assert access.encounter_preset_id == "local_preset"
    assert access.unprepared is False

    rt = Dnd2024Runtime()
    rt.load_adventure = lambda _i, _l="", _b=bundle: _b  # type: ignore[method-assign]
    engine = rt._combat_engine(inst, access, "zh-CN")
    assert engine._preset(access.encounter_preset_id) is not None


def test_a1_local_policy_rejects_unknown_profile_preset_ref(tmp_path: Path) -> None:
    _make_local_bundle(tmp_path, "bad_profile_pkg", "encounter_profile:missing_preset", "adventure-local")
    with pytest.raises(AdventureBundleError, match="unresolved local reference"):
        AdventureBundleLoader(tmp_path).load("bad_profile_pkg")


def test_a1_catalog_ref_resolves_single_preset_with_bundle_and_marks_unprepared_without(tmp_path: Path) -> None:
    _make_local_bundle(tmp_path, "catalog_pkg", "encounter_catalog:local_pack", "adventure-local")
    bundle = AdventureBundleLoader(tmp_path).load("catalog_pkg")
    inst = _Inst()
    prog = {"adventure_id": bundle.manifest.adventure_id, "active_nodes": ["n1"], "completed_nodes": []}

    access_with_bundle = resolve_v2_encounter_access(inst, bundle.adventure, prog, bundle=bundle)
    assert access_with_bundle.mode == "story"
    assert access_with_bundle.encounter_preset_id == "local_preset"
    assert access_with_bundle.unprepared is False

    access_without_bundle = resolve_v2_encounter_access(inst, bundle.adventure, prog)
    assert access_without_bundle.mode == "story"
    assert access_without_bundle.encounter_preset_id == ""
    assert access_without_bundle.unprepared is True
