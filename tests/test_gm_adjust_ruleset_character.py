"""Tests for GM-only audited adjustments on ruleset-authoritative characters."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from types import SimpleNamespace
from typing import Any

from src.webui.services import ruleset_characters


class _FakeAuthoritativeWrite:
    async def __aenter__(self) -> bool:
        return True

    async def __aexit__(self, *_args: Any) -> bool:
        return False


class _FakeRuntime:
    runtime_id = "dnd2024"
    capabilities = SimpleNamespace(character_lifecycle="rules_aware")

    def project_legacy_character(self, canonical: dict[str, Any]) -> dict[str, Any]:
        return {
            "character_name": canonical["identity"]["name"],
            "hp": canonical["resources"]["hp"],
            "max_hp": canonical["resources"]["max_hp"],
            "attributes": deepcopy(canonical["abilities"]),
            "gold": canonical["equipment"]["coins_gp"],
            "armor_class": canonical["derived"]["armor_class"],
        }


class _FakeInstance:
    def __init__(self, sheet: dict[str, Any], combat: dict[str, Any] | None = None) -> None:
        self.players = {"u1": {"character_name": "Hero", "character_sheet": deepcopy(sheet)}}
        self.modules = {"ruleset_runtime": {"schema_version": 1, "state": {"combat": combat}}} if combat else {}

    def authoritative_write(self) -> _FakeAuthoritativeWrite:
        return _FakeAuthoritativeWrite()

    def get_character_sheet(self, uid: str) -> dict[str, Any]:
        return deepcopy(self.players[uid]["character_sheet"])

    def set_character_sheet(self, uid: str, sheet: dict[str, Any]) -> None:
        self.players[uid]["character_sheet"] = deepcopy(sheet)

    def put_player(self, uid: str, payload: dict[str, Any]) -> None:
        self.players[uid] = deepcopy(payload)


def _sample_sheet() -> dict[str, Any]:
    return {
        "character_name": "Hero",
        "hp": 8,
        "max_hp": 12,
        "gold": 15,
        "ruleset_character": {
            "rule_binding": {"runtime_id": "dnd2024", "runtime_version": 1},
            "identity": {"name": "Hero"},
            "abilities": {"str": 14, "dex": 12, "con": 14, "int": 10, "wis": 10, "cha": 10},
            "ability_modifiers": {"str": 2, "dex": 1, "con": 2, "int": 0, "wis": 0, "cha": 0},
            "resources": {"hp": 8, "max_hp": 12, "temp_hp": 0},
            "equipment": {"coins_gp": 15},
            "derived": {"armor_class": 15, "initiative": 1, "passive_perception": 10},
            "proficiencies": {"saving_throws": {"dex": 1, "wis": 0}},
        },
    }


def _deps(instance: _FakeInstance, saved: list[Any]) -> ruleset_characters.RulesetCharacterDependencies:
    runtime = _FakeRuntime()

    async def _save(inst: Any) -> None:
        saved.append(inst)

    return ruleset_characters.RulesetCharacterDependencies(
        get_instance=lambda _key: instance,
        parse_game_key=lambda key: tuple(key.split("|")),
        save_instance=_save,
        load_rule_by_id=lambda _rid, _lang: SimpleNamespace(template={}),
        load_rule_for_game=lambda _inst: SimpleNamespace(template={}),
        ruleset_registry=SimpleNamespace(resolve=lambda _tpl: runtime, get=lambda *_a, **_kw: runtime),  # type: ignore[arg-type]
        read_cards=lambda: [],
        write_cards=lambda _cards: None,
        validate_portrait=lambda p: p,
    )


def test_gm_adjust_rejects_non_gm() -> None:
    inst = _FakeInstance(_sample_sheet())
    saved: list[Any] = []
    res = asyncio.run(
        ruleset_characters.gm_adjust_live_character(
            _deps(inst, saved), "web|g1|bot", "u1", {"hp": 10}, gm_authority=False,
        )
    )
    assert res["ok"] is False
    assert res["error_code"] == "gm_only"
    assert not saved


def test_gm_adjust_updates_hp_gold_abilities_and_active_combat_mirror() -> None:
    combat = {"status": "active", "actors": [{"actor_id": "player:u1", "hp": 8, "max_hp": 12}]}
    inst = _FakeInstance(_sample_sheet(), combat=combat)
    saved: list[Any] = []
    res = asyncio.run(
        ruleset_characters.gm_adjust_live_character(
            _deps(inst, saved),
            "web|g1|bot",
            "u1",
            {"max_hp": 20, "hp": 18, "temp_hp": 5, "gold": 250, "abilities": {"dex": 16, "wis": 14}},
            gm_authority=True,
        )
    )
    assert res["ok"] is True
    assert len(saved) == 1
    char = res["character"]
    assert char["hp"] == 18
    assert char["max_hp"] == 20
    assert char["temp_hp"] == 5
    assert char["gold"] == 250
    canonical = char["ruleset_character"]
    assert canonical["abilities"]["dex"] == 16
    assert canonical["ability_modifiers"]["dex"] == 3
    assert canonical["derived"]["initiative"] == 3
    assert canonical["derived"]["passive_perception"] == 12
    assert combat["actors"][0]["hp"] == 18
    assert combat["actors"][0]["max_hp"] == 20
    assert combat["actors"][0]["temp_hp"] == 5


def test_gm_adjust_rejects_unknown_fields_and_out_of_bounds() -> None:
    inst = _FakeInstance(_sample_sheet())
    saved: list[Any] = []
    res_unknown = asyncio.run(
        ruleset_characters.gm_adjust_live_character(
            _deps(inst, saved), "web|g1|bot", "u1", {"evil_field": 1}, gm_authority=True,
        )
    )
    assert res_unknown["ok"] is False
    assert res_unknown["error_code"] == "invalid_gm_adjustment"

    res_oob = asyncio.run(
        ruleset_characters.gm_adjust_live_character(
            _deps(inst, saved), "web|g1|bot", "u1", {"hp": 99}, gm_authority=True,
        )
    )
    assert res_oob["ok"] is False
    assert res_oob["error_code"] == "invalid_gm_adjustment"
    assert not saved

def test_gm_adjust_restoring_hp_revives_dead_character_and_combat_actor() -> None:
    sheet = _sample_sheet()
    sheet.update(hp=0, deceased=True, status="dead", death_round=4)
    canonical = sheet["ruleset_character"]
    canonical["resources"]["hp"] = 0
    canonical["conditions"] = {
        "dead": {"source": "death_saves"},
        "unconscious": {},
        "stable": {},
        "death_saves": {"successes": 0, "failures": 3},
    }
    combat = {
        "status": "active",
        "actors": [{
            "actor_id": "player:u1", "hp": 0, "max_hp": 12, "is_dead": True,
            "conditions": {"dead": {"source": "death_saves"}, "unconscious": {}},
        }],
    }
    inst = _FakeInstance(sheet, combat=combat)
    saved: list[Any] = []
    res = asyncio.run(
        ruleset_characters.gm_adjust_live_character(
            _deps(inst, saved), "web|g1|bot", "u1", {"hp": 6}, gm_authority=True,
        )
    )
    assert res["ok"] is True
    assert res["adjusted"]["revived"] is True
    char = res["character"]
    assert char["hp"] == 6
    assert char["deceased"] is False
    assert char["status"] == "active"
    assert "death_round" not in char
    assert "death_saves" not in char
    conditions = inst.get_character_sheet("u1")["ruleset_character"]["conditions"]
    for condition in ("dead", "unconscious", "stable", "death_saves"):
        assert condition not in conditions
    actor = combat["actors"][0]
    assert actor["hp"] == 6
    assert actor["is_dead"] is False
    assert "dead" not in actor["conditions"]
    assert "unconscious" not in actor["conditions"]
