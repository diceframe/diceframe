"""V1 encounter entry overrides and offline/runtime integration.

Covers ``encounter_profile.enemies[].overrides`` expansion, same-ref entries
with different overrides, merged validation locations, module validation
blockers (with core SRD injected) and the combat preset/``combat.start`` path.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from src.content_modules.refs import parse_content_ref
from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.content.catalog import catalog_from_sources
from src.rulesets.dnd2024.content.contracts import (
    CatalogContractError,
    validate_encounter_profile,
    validate_monster_profile,
)
from src.rulesets.dnd2024.content.encounter import (
    expand_encounter_enemies,
    resolve_encounter,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

ROOT = Path(__file__).resolve().parents[1]
MODULE = "module:test-module"


def _monster(profile_id: str = "test_goblin", **overrides: object) -> dict:
    record: dict[str, object] = {
        "profile_id": profile_id,
        "name": "Test Goblin",
        "source_ref": MODULE,
        "creature_type": "humanoid",
        "size": "medium",
        "cr": "1",
        "xp": 50,
        "hp": 7,
        "armor_class": 13,
        "speed": 30,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "attacks": [
            {
                "id": "scimitar",
                "name": "Scimitar",
                "damage": "1d6+2",
                "attack_bonus": 4,
                "range": 5,
            },
        ],
    }
    record.update(overrides)
    return record


def _variant(profile_id: str, base: str, **fields: object) -> dict:
    record: dict[str, object] = {"profile_id": profile_id, "base": base}
    record.update(fields)
    return record


def _encounter(encounter_id: str, enemies: list[dict]) -> dict:
    return {
        "encounter_id": encounter_id,
        "name": "Override Ambush",
        "source_ref": MODULE,
        "difficulty": "standard",
        "enemies": enemies,
    }


def _catalog(monsters: dict[str, dict], encounters: dict[str, dict] | None = None):
    records: dict[str, dict] = {"monster": monsters}
    if encounters:
        records["encounter_profile"] = encounters
    return catalog_from_sources([(MODULE, records)])


# ---- encounter entry expansion ---------------------------------------------


def test_entry_overrides_apply_to_all_count_copies_and_not_to_catalog() -> None:
    catalog = _catalog({"test_goblin": _monster()})
    instances = expand_encounter_enemies(
        catalog,
        [{
            "ref": "monster:test_goblin",
            "count": 2,
            "overrides": {"hp": 3, "armor_class": 15},
        }],
        default_source=MODULE,
        encounter_id="ambush",
    )
    assert [item["id"] for item in instances] == ["test_goblin_1", "test_goblin_2"]
    assert [item["profile_id"] for item in instances] == ["test_goblin", "test_goblin"]
    for item in instances:
        assert item["hp"] == 3 and item["armor_class"] == 15
        assert item["name"] == "Test Goblin"
    # Catalog record is untouched; another encounter sees base stats.
    assert catalog.resolve(parse_content_ref(
        {"source": MODULE, "kind": "monster", "id": "test_goblin"},
        default_source=MODULE,
    ))["hp"] == 7
    plain = expand_encounter_enemies(
        catalog, [{"ref": "monster:test_goblin"}], default_source=MODULE,
    )
    assert plain[0]["hp"] == 7 and plain[0]["armor_class"] == 13


def test_same_ref_entries_with_different_overrides_do_not_overwrite() -> None:
    catalog = _catalog({"test_goblin": _monster()})
    enemies = [
        {"ref": "monster:test_goblin", "count": 1, "overrides": {"hp": 5}},
        {"ref": "monster:test_goblin", "count": 1, "overrides": {"hp": 9}},
    ]
    first = expand_encounter_enemies(
        catalog, enemies, default_source=MODULE, encounter_id="ambush",
    )
    second = expand_encounter_enemies(
        catalog, enemies, default_source=MODULE, encounter_id="ambush",
    )
    assert [item["id"] for item in first] == ["test_goblin_1", "test_goblin_2"]
    assert [item["hp"] for item in first] == [5, 9]
    assert [item["id"] for item in second] == ["test_goblin_1", "test_goblin_2"]
    assert [item["hp"] for item in second] == [5, 9]
    assert len({item["id"] for item in first}) == 2


def test_entry_overrides_apply_after_variant_resolution() -> None:
    variant = validate_monster_profile(
        _variant("goblin_chief", "monster:test_goblin", overrides={"hp": 14, "armor_class": 16}),
        owner_source=MODULE,
    )
    catalog = _catalog({"test_goblin": _monster(), "goblin_chief": variant})
    resolved = resolve_encounter(catalog, _encounter("chief_ambush", [
        {"ref": "monster:goblin_chief", "count": 1, "overrides": {"hp": 20}},
    ]), default_source=MODULE)
    assert resolved[0]["profile_id"] == "goblin_chief"
    assert resolved[0]["hp"] == 20
    assert resolved[0]["armor_class"] == 16  # variant override still applies
    # Catalog variant remains at its own resolved value.
    plain = resolve_encounter(catalog, _encounter("plain", [
        {"ref": "monster:goblin_chief", "count": 1},
    ]), default_source=MODULE)
    assert plain[0]["hp"] == 14


def test_entry_override_merge_failure_locates_encounter_entry_field() -> None:
    catalog = _catalog({"test_goblin": _monster()})
    encounter = _encounter("ambush", [
        {"ref": "monster:test_goblin", "overrides": {"hp": 0}},
    ])
    with pytest.raises(CatalogContractError) as excinfo:
        resolve_encounter(catalog, encounter, default_source=MODULE)
    message = str(excinfo.value)
    assert "encounter ambush enemies[0].overrides.hp" in message

    bad_attack = _encounter("ambush", [
        {"ref": "monster:test_goblin"},
        {"ref": "monster:test_goblin", "overrides": {"attacks": [
            {"id": "x", "name": "X", "damage": "99d99", "attack_bonus": 50},
        ]}},
    ])
    with pytest.raises(CatalogContractError, match=r"encounter ambush enemies\[1\]\.overrides\.attacks"):
        resolve_encounter(catalog, bad_attack, default_source=MODULE)

    with pytest.raises(CatalogContractError, match=r"enemies\[0\]\.overrides\.hp"):
        expand_encounter_enemies(
            catalog,
            [{"ref": "monster:test_goblin", "overrides": {"hp": 0}}],
            default_source=MODULE,
        )


def test_encounter_override_rejects_bad_raw_shape_via_contract() -> None:
    with pytest.raises(CatalogContractError, match=r"enemies\[0\]\.overrides\.name"):
        validate_encounter_profile(_encounter("ambush", [
            {"ref": "monster:test_goblin", "overrides": {"name": "Renamed"}},
        ]))
    with pytest.raises(CatalogContractError, match=r"enemies\[0\]\.overrides\.hp"):
        validate_encounter_profile(_encounter("ambush", [
            {"ref": "monster:test_goblin", "overrides": {"hp": None}},
        ]))
    with pytest.raises(CatalogContractError, match="unknown field"):
        validate_encounter_profile(_encounter("ambush", [
            {"ref": "monster:test_goblin", "overrides": {"hp": 4}, "extra": 1},
        ]))


# ---- module validation (offline) with core SRD injected -------------------


def _rewrite_module_source(value: object, label: str) -> object:
    if isinstance(value, str):
        return label if value == MODULE else value
    if isinstance(value, list):
        return [_rewrite_module_source(item, label) for item in value]
    if isinstance(value, dict):
        return {
            key: _rewrite_module_source(item, label)
            for key, item in value.items()
        }
    return value


def _write_module(
    tmp_path: Path,
    *,
    plugin_id: str = "variant-module",
    monsters: list[dict],
    encounters: list[dict] | None = None,
) -> Path:
    plugin_dir = tmp_path / plugin_id
    catalog_dir = plugin_dir / "packs" / "dnd2024"
    catalog_dir.mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(json.dumps({
        "schema_version": 1, "id": plugin_id, "name": "Variant Module",
        "version": "1.0.0", "plugin_type": "content-pack",
        "content_profile": "adventure-module", "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"], "contributes": {},
    }), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    label = f"module:{plugin_id}"
    entries = [
        {"kind": "monster", **_rewrite_module_source(record, label)}
        for record in monsters
    ]
    entries.extend(
        {"kind": "encounter_profile", **_rewrite_module_source(record, label)}
        for record in (encounters or [])
    )
    (catalog_dir / "records.json").write_text(
        json.dumps(entries, ensure_ascii=False), encoding="utf-8",
    )
    return plugin_dir


def test_module_validation_accepts_core_based_variant_and_entry_override(tmp_path: Path) -> None:
    from scripts.validate_content_module import validate_module

    plugin_dir = _write_module(
        tmp_path,
        monsters=[_variant(
            "goblin_chief",
            {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
            overrides={"hp": 20, "armor_class": 16},
        )],
        encounters=[_encounter("chief_ambush", [
            {"ref": "monster:goblin_chief", "count": 1, "overrides": {"hp": 25}},
        ])],
    )
    report = validate_module(plugin_dir)
    assert report["ok"] is True, report
    assert report["errors"] == []
    assert report["catalogs"] == [{"directory": "dnd2024", "records": 2}]


def test_module_validation_blocks_bad_variant_and_bad_entry_override(tmp_path: Path) -> None:
    from scripts.validate_content_module import validate_module

    bad_variant = _write_module(
        tmp_path,
        plugin_id="bad-variant",
        monsters=[_variant(
            "goblin_chief",
            {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
            overrides={"hp": 0},
        )],
    )
    report = validate_module(bad_variant)
    assert report["ok"] is False
    assert any(
        "monster goblin_chief overrides.hp" in error for error in report["errors"]
    ), report["errors"]

    missing_core = _write_module(
        tmp_path,
        plugin_id="missing-core-target",
        monsters=[_variant(
            "goblin_chief",
            {"source": "core:srd", "kind": "monster", "id": "not-a-srd-monster"},
        )],
    )
    report = validate_module(missing_core)
    assert report["ok"] is False
    assert any("core:srd" in error and "base" in error for error in report["errors"])

    bad_encounter = _write_module(
        tmp_path,
        plugin_id="bad-encounter",
        monsters=[_monster()],
        encounters=[_encounter("ambush", [
            {"ref": "monster:test_goblin", "overrides": {"hp": 0}},
        ])],
    )
    report = validate_module(bad_encounter)
    assert report["ok"] is False
    assert any(
        "encounter ambush enemies[0].overrides.hp" in error
        for error in report["errors"]
    ), report["errors"]

    raw_bad = _write_module(
        tmp_path,
        plugin_id="raw-bad-variant",
        monsters=[_variant("orphan", "monster:test_goblin", name="  ")],
    )
    report = validate_module(raw_bad)
    assert report["ok"] is False
    assert any("name" in error for error in report["errors"])


def test_offline_validation_injects_core_while_bare_catalog_does_not() -> None:
    from src.rulesets.dnd2024.content.catalog import CatalogLoadError

    variant = validate_monster_profile(
        _variant(
            "goblin_chief",
            {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
        ),
        owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError, match=r"source 'core:srd' is not available"):
        catalog_from_sources([(MODULE, {"monster": {"goblin_chief": variant}})])


def _write_multi_dir_module(tmp_path: Path, plugin_id: str) -> tuple[Path, Path, Path]:
    plugin_dir = tmp_path / plugin_id
    one = plugin_dir / "packs" / "dnd2024_monsters"
    two = plugin_dir / "packs" / "dnd2024_adventures"
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(json.dumps({
        "schema_version": 1, "id": plugin_id, "name": "Multi Dir Module",
        "version": "1.0.0", "plugin_type": "content-pack",
        "content_profile": "adventure-module", "content_delivery_mode": "catalog",
        "ruleset_catalogs": [
            "packs/dnd2024_monsters", "packs/dnd2024_adventures",
        ],
        "contributes": {},
    }), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    return plugin_dir, one, two


def test_module_validation_resolves_variant_across_catalog_directories(
    tmp_path: Path,
) -> None:
    from scripts.validate_content_module import validate_module

    plugin_dir, one, two = _write_multi_dir_module(tmp_path, "multi-dir-module")
    label = "module:multi-dir-module"
    (one / "monsters.json").write_text(json.dumps([
        {"kind": "monster", **_rewrite_module_source(_monster(), label)},
    ]), encoding="utf-8")
    variant = _variant(
        "goblin_chief", "monster:test_goblin", overrides={"hp": 14},
    )
    encounter = _encounter("chief_ambush", [
        {"ref": "monster:goblin_chief", "overrides": {"hp": 16}},
    ])
    (two / "records.json").write_text(json.dumps([
        {"kind": "monster", **_rewrite_module_source(variant, label)},
        {"kind": "encounter_profile", **_rewrite_module_source(encounter, label)},
    ]), encoding="utf-8")

    report = validate_module(plugin_dir)

    assert report["ok"] is True, report
    assert report["errors"] == []
    assert [row["directory"] for row in report["catalogs"]] == [
        "dnd2024_adventures", "dnd2024_monsters",
    ]


def test_module_validation_rejects_duplicate_ref_across_catalog_directories(
    tmp_path: Path,
) -> None:
    from scripts.validate_content_module import validate_module

    plugin_dir, one, two = _write_multi_dir_module(tmp_path, "dup-dir-module")
    label = "module:dup-dir-module"
    record = {"kind": "monster", **_rewrite_module_source(_monster(), label)}
    (one / "monsters.json").write_text(json.dumps([record]), encoding="utf-8")
    (two / "duplicate.json").write_text(json.dumps([record]), encoding="utf-8")

    report = validate_module(plugin_dir)

    assert report["ok"] is False
    assert any(
        "duplicate ref" in error and "dnd2024_adventures,dnd2024_monsters" in error
        for error in report["errors"]
    ), report["errors"]


# ---- runtime preset + combat.start -----------------------------------------


def test_module_encounter_overrides_reach_preset_and_combat_start() -> None:
    monster = validate_monster_profile(_monster(), owner_source=MODULE)
    encounter = _encounter("overridden_ambush", [
        {
            "ref": "monster:test_goblin",
            "count": 2,
            "overrides": {"hp": 4, "armor_class": 15},
        },
    ])
    catalog = catalog_from_sources([(MODULE, {
        "monster": {"test_goblin": monster},
        "encounter_profile": {"overridden_ambush": encounter},
    })])
    runtime = Dnd2024Runtime()
    engine = Dnd2024CombatEngine(
        bundle=runtime.load_bundle("en"),
        encounter_access=EncounterAccess.sandbox(),
        content_catalog=catalog,
        content_source=MODULE,
    )
    presets = {preset["id"]: preset for preset in engine.encounter_presets()}
    assert "overridden_ambush" in presets
    enemies = presets["overridden_ambush"]["enemies"]
    assert [enemy["id"] for enemy in enemies] == ["test_goblin_1", "test_goblin_2"]
    assert all(enemy["hp"] == 4 and enemy["armor_class"] == 15 for enemy in enemies)

    instance = GameInstance(
        game_key=("test", "encounter-overrides", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    quick = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    sheet = runtime.finalize_character(
        None, {**quick["draft"], "locale": "en", "name": "Arden"},
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])

    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-overrides",
        "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "submitted_by": "gm",
        "encounter_preset_id": "overridden_ambush",
        "mode": "sandbox",
    }, random.Random(7))
    assert resolved["ok"] is True, resolved
    started = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.combat.started"
    )
    enemy = started["enemies"]["test_goblin_1"]
    assert enemy["hp"] == 4 and enemy["max_hp"] == 4
    assert enemy["armor_class"] == 15
    assert started["enemies"]["test_goblin_2"]["hp"] == 4


def test_invalid_encounter_override_is_isolated_from_preset_listing_and_combat_start() -> None:
    monster = validate_monster_profile(_monster(), owner_source=MODULE)
    bad = validate_encounter_profile(_encounter("bad_override", [
        {"ref": "monster:test_goblin", "overrides": {"hp": 0}},
    ]))
    good = validate_encounter_profile(_encounter("good_ambush", [
        {"ref": "monster:test_goblin", "overrides": {"hp": 5}},
    ]))
    catalog = catalog_from_sources([(MODULE, {
        "monster": {"test_goblin": monster},
        "encounter_profile": {"bad_override": bad, "good_ambush": good},
    })])
    runtime = Dnd2024Runtime()
    engine = Dnd2024CombatEngine(
        bundle=runtime.load_bundle("en"),
        encounter_access=EncounterAccess.sandbox(),
        content_catalog=catalog,
        content_source=MODULE,
    )

    # Preset listing isolates the broken entry instead of crashing.
    presets = {preset["id"]: preset for preset in engine.encounter_presets()}
    assert "good_ambush" in presets
    assert "bad_override" not in presets
    assert presets["good_ambush"]["enemies"][0]["hp"] == 5

    instance = GameInstance(
        game_key=("test", "bad-encounter-override", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    quick = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    sheet = runtime.finalize_character(
        None, {**quick["draft"], "locale": "en", "name": "Arden"},
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])

    # Gameplay projection and combat.start validation both survive and refuse
    # the isolated preset cleanly instead of raising CatalogContractError.
    view = engine.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    assert "good_ambush" in {preset["id"] for preset in view["encounter_presets"]}
    assert "bad_override" not in {preset["id"] for preset in view["encounter_presets"]}
    intent = {
        "intent_id": "start-bad-override",
        "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "submitted_by": "gm",
        "encounter_preset_id": "bad_override",
        "mode": "sandbox",
    }
    validation = engine.validate_intent(instance, intent)
    assert validation["ok"] is False
    assert "encounter preset is not available" in validation["error"]
    resolved = engine.resolve_intent(instance, intent, random.Random(7))
    assert resolved["ok"] is False
    assert "encounter preset is not available" in resolved["error"]
