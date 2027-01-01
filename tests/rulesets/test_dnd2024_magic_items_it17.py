"""IT-17：静态穿戴速度轴（``worn.speed_grant`` / 两个移动免疫）。

分诊 §10 的 ``speed_modifier`` 里先落静态穿戴的一支：``worn`` 现在可以授予
飞行/游泳速度（固定尺数或等于速度），以及困难地形免疫与减速免疫；首批落盘
#179 善泳戒指（deterministic）与 #169 自由行动戒指（guided：魔法限定的
麻痹/束缚免疫不在本轴）。

断言落在五个权威出口：加载边界（``validate_item_declarations`` / 聚合
``worn_effects``）、视图投影（``apply_worn_projection`` 与形态刷新）、
回合经济（``engine._fresh_economy`` / ``economy_speed_fields``）、
地形读者（``terrain.swim_speed_of`` / ``terrain.difficult_terrain_immune``）
与 ``effective_speed``。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat import terrain as terrain_rules
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.check_modes import (
    economy_base_speed,
    economy_speed_fields,
    effective_speed,
)
from src.rulesets.dnd2024.combat.condition_rules import SPEED_GRANT_MODES
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    WORN_SPEED_GRANT_MODES,
    apply_worn_projection,
    merge_worn_speed_base,
    refresh_worn_after_shape,
    worn_effects,
    worn_flag,
    worn_projection_fields,
    worn_speed_grants,
)
from src.rulesets.dnd2024.forms import wild_shape_state
from src.rulesets.dnd2024.monsters import MonsterCatalog
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


SWIMMING = "item:ring_of_swimming"
FREE_ACTION = "item:ring_of_free_action"
SWIM_ITEM = "ring_of_swimming"
FREE_ITEM = "ring_of_free_action"
FIGHTER = "stalwart_guardian"
PLAYER = "player:gm"


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum, f"{value} not in [{minimum}, {maximum}]"
        return value


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


class _PatchedItems:
    """只替换 ``get``/``list`` 的物品补丁包，其余委托给真 bundle。"""

    def __init__(self, bundle: Any, patches: dict[str, dict]) -> None:
        self._bundle = bundle
        self._patches = patches

    def get(self, kind: str, entity_id: str = ""):
        patched = self._patches.get(entity_id) if kind == "item" else None
        if patched is not None:
            return patched
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        rows = self._bundle.list(kind)
        if kind != "item":
            return rows
        seen: set[str] = set()
        out: list[Any] = []
        for row in rows:
            item_id = str(row.get("id") or "")
            seen.add(item_id)
            out.append(self._patches.get(item_id, row))
        out.extend(
            patch for item_id, patch in self._patches.items()
            if item_id not in seen
        )
        return out

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _probe_item(item_id: str, worn: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "kind": "item",
        "id": item_id,
        "automation_level": "deterministic",
        "item_type": "wondrous",
        "rarity": "common",
        "requires_attunement": False,
        "worn": worn,
    }


# --------------------------------------------------------------------------
# 1. 数据与本地化
# --------------------------------------------------------------------------

def test_ring_of_swimming_declares_swim_speed_40(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    item = en.get("item", SWIM_ITEM)

    assert item["automation_level"] == "deterministic"
    assert item["item_type"] == "ring"
    assert item["rarity"] == "uncommon"
    assert item["requires_attunement"] is False
    assert item["source_ref"] == "dmg-2024:treasure:ring-of-swimming"
    assert item["srd_scope"] == "srd-5.2.1:p239:magic-item:179"
    assert item["worn"] == [{"mode": "speed_grant", "speed": "swim", "feet": 40}]

    zh_item = zh.get("item", SWIM_ITEM)
    assert item["name"] == "Ring of Swimming"
    assert zh_item["name"] == "善泳戒指"
    assert "Swim Speed" in item["description"] and "40" in item["description"]
    assert "游泳速度" in zh_item["description"] and "40" in zh_item["description"]
    assert zh_item["description"] != item["description"]


def test_ring_of_free_action_declares_movement_immunities(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    item = en.get("item", FREE_ITEM)

    # 魔法限定的麻痹/束缚免疫不在本轴：整件物品 guided，前两句仍确定性生效。
    assert item["automation_level"] == "guided"
    assert item["guided_choice"].startswith("player: ")
    assert item["item_type"] == "ring"
    assert item["rarity"] == "rare"
    assert item["requires_attunement"] is True
    assert item["source_ref"] == "dmg-2024:treasure:ring-of-free-action"
    assert item["srd_scope"] == "srd-5.2.1:p238:magic-item:169"
    assert item["worn"] == [
        {"mode": "difficult_terrain_immune"},
        {"mode": "speed_reduction_immune"},
    ]

    zh_item = zh.get("item", FREE_ITEM)
    assert item["name"] == "Ring of Free Action"
    assert zh_item["name"] == "自由行动戒指"
    assert zh_item["guided_choice"].startswith("玩家：")
    assert "Difficult Terrain" in item["description"]
    assert "困难地形" in zh_item["description"]
    assert zh_item["description"] != item["description"]


# --------------------------------------------------------------------------
# 2. 加载期：speed_grant 与两个免疫标志的形状校验
# --------------------------------------------------------------------------

def test_valid_speed_grants_and_flags_are_accepted(bundle) -> None:
    validate_worn_declaration(
        {"item_type": "ring", "worn": [{"mode": "speed_grant", "speed": "swim", "feet": 40}]},
    )
    validate_worn_declaration(
        {"item_type": "ring", "worn": [
            {"mode": "speed_grant", "speed": "fly", "equal_to": "speed"},
            {"mode": "speed_grant", "speed": "swim", "feet": 60},
            {"mode": "difficult_terrain_immune"},
            {"mode": "speed_reduction_immune"},
        ]},
    )
    validate_item_declarations(bundle)


@pytest.mark.parametrize(("row", "match"), [
    ({"mode": "speed_grant"}, "unknown speed: None"),
    ({"mode": "speed_grant", "speed": "swim"},
     "worn.speed_grant needs exactly one of feet or equal_to"),
    ({"mode": "speed_grant", "speed": "swim", "feet": 40, "equal_to": "speed"},
     "worn.speed_grant needs exactly one of feet or equal_to"),
    ({"mode": "speed_grant", "speed": "climb", "feet": 30}, "unknown speed: 'climb'"),
    ({"mode": "speed_grant", "speed": "fly", "feet": 0},
     "worn.feet must be an integer from 1 to 600"),
    ({"mode": "speed_grant", "speed": "fly", "feet": 601},
     "worn.feet must be an integer from 1 to 600"),
    ({"mode": "speed_grant", "speed": "fly", "feet": True},
     "worn.feet must be an integer from 1 to 600"),
    ({"mode": "speed_grant", "speed": "fly", "feet": 60.0},
     "worn.feet must be an integer from 1 to 600"),
    ({"mode": "speed_grant", "speed": "fly", "equal_to": "walk"},
     "worn.equal_to must be speed"),
    ({"mode": "speed_grant", "speed": "fly", "feet": 60, "hover": True},
     "unknown worn field: hover"),
])
def test_malformed_speed_grant_rows_fail_at_load(row: dict, match: str) -> None:
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration({"item_type": "wondrous", "worn": [row]})
    assert match in str(excinfo.value)


def test_speed_grant_duplicates_one_type_but_allows_two_types() -> None:
    validate_worn_declaration(
        {"item_type": "wondrous", "worn": [
            {"mode": "speed_grant", "speed": "swim", "feet": 40},
            {"mode": "speed_grant", "speed": "fly", "feet": 60},
        ]},
    )
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [
                {"mode": "speed_grant", "speed": "swim", "feet": 40},
                {"mode": "speed_grant", "speed": "swim", "equal_to": "speed"},
            ]},
        )
    assert "duplicate worn mode: speed_grant swim" in str(excinfo.value)


@pytest.mark.parametrize("mode", ["difficult_terrain_immune", "speed_reduction_immune"])
def test_boolean_movement_flags_are_singletons(mode: str) -> None:
    validate_worn_declaration(
        {"item_type": "wondrous", "worn": [{"mode": mode}]},
    )
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [{"mode": mode}, {"mode": mode}]},
        )
    assert f"duplicate worn mode: {mode}" in str(excinfo.value)


# --------------------------------------------------------------------------
# 3. 聚合：十五键 payload、同调门控、速度类型取高
# --------------------------------------------------------------------------

def test_worn_speed_grant_modes_mirror_the_catalog_set() -> None:
    """``items/`` 不能反向 import ``combat/``，副本必须与目录钉在一起。"""

    assert WORN_SPEED_GRANT_MODES == SPEED_GRANT_MODES


def test_worn_payload_carries_sixteen_keys_in_order(bundle) -> None:
    payload = worn_effects(
        {"equipment_refs": [FREE_ACTION], "attuned_refs": [FREE_ACTION]}, bundle,
    ).as_payload()

    assert list(payload) == [
        "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
        "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
        "advantage",
        "weapon_attack_bonus", "weapon_damage_bonus", "weapon_proficiency",
        "speed_grants", "difficult_terrain_immune", "speed_reduction_immune",
        "weapon_riders", "ability_check_bonus", "ignore_cover", "disadvantage",
        "skill_bonus", "darkvision",
        "critical_defense",
    ]
    assert payload["speed_grants"] == []
    assert payload["ability_bonus"] == {}
    assert payload["difficult_terrain_immune"] is True
    assert payload["speed_reduction_immune"] is True
    assert payload["weapon_riders"] == {}


def test_ring_of_swimming_needs_no_attunement_but_free_action_does(bundle) -> None:
    swim = worn_effects(
        {"equipment_refs": [SWIMMING], "attuned_refs": []}, bundle,
    )
    assert swim.speed_grants == [{"speed": "swim", "feet": 40}]
    assert swim.difficult_terrain_immune is False
    assert swim.speed_reduction_immune is False

    unattuned = worn_effects(
        {"equipment_refs": [FREE_ACTION], "attuned_refs": []}, bundle,
    )
    assert unattuned.difficult_terrain_immune is False
    assert unattuned.speed_reduction_immune is False

    attuned = worn_effects(
        {"equipment_refs": [FREE_ACTION], "attuned_refs": [FREE_ACTION]}, bundle,
    )
    assert attuned.difficult_terrain_immune is True
    assert attuned.speed_reduction_immune is True


def test_worn_speed_grants_takes_the_highest_per_type_and_resolves_equal_to() -> None:
    worn = {"speed_grants": [
        {"speed": "swim", "feet": 40},
        {"speed": "swim", "feet": 60},
        {"speed": "fly", "equal_to": "speed"},
        {"speed": "climb", "feet": 20},
        {"speed": "fly", "feet": True},
        {"speed": "swim", "feet": 40, "equal_to": "speed"},
        {"speed": "swim", "feet": 0},
    ]}
    assert worn_speed_grants(worn, speed=35) == {"swim": 60, "fly": 35}
    assert worn_speed_grants(None, speed=35) == {}
    assert worn_speed_grants({"speed_grants": "swim"}, speed=35) == {}


def test_worn_flag_only_reads_boolean_true() -> None:
    assert worn_flag({"difficult_terrain_immune": True}, "difficult_terrain_immune") is True
    assert worn_flag({"difficult_terrain_immune": 1}, "difficult_terrain_immune") is False
    assert worn_flag({}, "speed_reduction_immune") is False
    assert worn_flag(None, "speed_reduction_immune") is False


def test_out_of_combat_projection_exposes_worn_speed_fields(bundle, runtime) -> None:
    sheet = _reconciled(
        runtime, bundle, FIGHTER,
        equipment=[_equip(SWIMMING), _equip(FREE_ACTION)],
        attuned=(FREE_ACTION,),
    )
    fields = worn_projection_fields(sheet["ruleset_character"], bundle)

    # 角色卡派生同样带上穿戴授予的游泳速度，不只在战斗视图里成立。
    assert sheet["ruleset_character"]["derived"]["swim_speed"] == 40
    assert fields["speed_grants"] == [{"speed": "swim", "feet": 40}]
    assert fields["difficult_terrain_immune"] is True
    assert fields["speed_reduction_immune"] is True


# --------------------------------------------------------------------------
# 4. 视图与形态：合并取高、形态丢弃物品后重算
# --------------------------------------------------------------------------

def _bare_view(**overrides: Any) -> dict[str, Any]:
    view = {
        "speed": 30, "swim_speed": 0, "fly_speed": 0,
        "abilities": {}, "conditions": {},
    }
    view.update(overrides)
    return view


def test_apply_worn_projection_adds_worn_speed_grants(bundle) -> None:
    view = apply_worn_projection(
        _bare_view(swim_speed=10, equipment_refs=[SWIMMING], attuned_refs=[]),
        {}, bundle,
    )

    assert view["swim_speed"] == 40
    assert view["fly_speed"] == 0
    assert view["worn"]["speed_grants"] == [{"speed": "swim", "feet": 40}]


def test_worn_speed_grant_takes_max_with_existing_or_higher_speed(bundle) -> None:
    higher = apply_worn_projection(
        _bare_view(swim_speed=60, equipment_refs=[SWIMMING], attuned_refs=[]),
        {}, bundle,
    )
    assert higher["swim_speed"] == 60


def test_equal_to_speed_grant_follows_the_view_speed(bundle) -> None:
    patched = _PatchedItems(bundle, {
        "test_swim_equal": _probe_item("test_swim_equal", [
            {"mode": "speed_grant", "speed": "swim", "equal_to": "speed"},
        ]),
    })
    view = apply_worn_projection(
        _bare_view(
            speed=25, equipment_refs=["item:test_swim_equal"], attuned_refs=[],
        ),
        {}, patched,
    )
    assert view["swim_speed"] == 25


def test_a_shape_drops_the_worn_grant_instead_of_inheriting_it(bundle) -> None:
    view = apply_worn_projection(
        _bare_view(equipment_refs=[SWIMMING], attuned_refs=[]), {}, bundle,
    )
    assert view["swim_speed"] == 40

    # 形态过滤掉戒指：基准回到 0，worn 授予不得残留。
    view["equipment_refs"] = []
    merge_worn_speed_base(view, swim=0, fly=0)
    refresh_worn_after_shape(view, {}, bundle)
    assert view["swim_speed"] == 0
    assert view["worn"]["speed_grants"] == []


def test_shape_drops_swim_speed_derived_from_the_ring(bundle, runtime) -> None:
    sheet = _reconciled(runtime, bundle, FIGHTER, equipment=[_equip(SWIMMING)])
    character = sheet["ruleset_character"]
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    view = engine._player_view(PLAYER, character)
    assert view["swim_speed"] == 40

    view["equipment_refs"] = []
    view["equipment_items"] = []
    merge_worn_speed_base(view)
    refresh_worn_after_shape(view, character, bundle)
    assert view["swim_speed"] == 0


def test_a_shape_with_its_own_speeds_keeps_the_ring_but_takes_the_higher(bundle) -> None:
    view = apply_worn_projection(
        _bare_view(equipment_refs=[SWIMMING], attuned_refs=[]), {}, bundle,
    )
    merge_worn_speed_base(view, swim=50, fly=60)
    refresh_worn_after_shape(view, {}, bundle)

    assert view["swim_speed"] == 50
    assert view["fly_speed"] == 60
    assert view["worn"]["speed_grants"] == [{"speed": "swim", "feet": 40}]


def test_shaped_view_recomputes_worn_grants_through_the_form_merge(
    monkeypatch, bundle,
) -> None:
    wolf = MonsterCatalog(json.loads(Path(
        "templates/rulesets/dnd2024_srd/content/monster_catalogs/srd_monsters.json"
    ).read_text(encoding="utf-8"))).get("wolf")
    assert wolf is not None
    # 给形态加一条更快的飞行速度：形态自身的速度必须进入基准，不能被重算抹掉。
    wolf = {**wolf, "speeds": {"walk": 40, "fly": 60}}
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    monkeypatch.setattr(
        type(engine), "_statblock_by_ref", lambda self, ref: wolf,
    )
    panel = {
        "abilities": {
            "str": 8, "dex": 12, "con": 14, "int": 13, "wis": 16, "cha": 10,
        },
        "armor_class": 13, "speed": 30, "senses": {}, "size": "medium",
        "creature_type": "humanoid", "saving_throws": {"int": 3, "wis": 5},
        "skill_values": {"perception": 5}, "attacks": [], "max_hp": 17,
        "hit_dice": "2d8", "languages": ["Common"],
    }

    def character(modes: dict[str, str]) -> dict:
        return {
            "abilities": panel["abilities"],
            "proficiencies": {},
            "equipment": {"item_refs": [SWIMMING]},
            "derived": {},
            "forms": {"active": wild_shape_state(
                wolf, druid_level=2, beast_spells=False, equipment_modes=modes,
            ).as_payload()},
        }

    def view() -> dict:
        base = apply_worn_projection(
            {
                **panel, "equipment_refs": [SWIMMING], "equipment_items": [],
                "hands": {}, "conditions": {}, "attuned_refs": [],
            },
            {}, bundle,
        )
        assert base["swim_speed"] == 40
        return base

    merged = engine._shaped_view(view(), character({"*": "merge"}))
    assert merged["speed"] == 40
    assert merged["fly_speed"] == 60
    assert merged["swim_speed"] == 0
    assert merged["worn"]["speed_grants"] == []

    worn = engine._shaped_view(view(), character({SWIMMING: "wear"}))
    assert worn["speed"] == 40
    assert worn["fly_speed"] == 60
    assert worn["swim_speed"] == 40
    assert worn["worn"]["speed_grants"] == [{"speed": "swim", "feet": 40}]


# --------------------------------------------------------------------------
# 5. 经济与地形：回合快照携带速度类型与免疫
# --------------------------------------------------------------------------

def test_worn_flags_and_grants_reach_economy_speed_fields(bundle) -> None:
    payload = worn_effects(
        {"equipment_refs": [SWIMMING, FREE_ACTION], "attuned_refs": [FREE_ACTION]},
        bundle,
    ).as_payload()
    actor = {"actor_id": PLAYER, "speed": 30, "worn": payload}
    fields = economy_speed_fields({}, {}, speed=30, actor=actor)

    assert fields == {
        "swim_speed": 40, "fly_speed": 0, "difficult_terrain_immune": True,
    }
    assert economy_base_speed({}, {}, actor) == 30

    fly_worn = {"speed_grants": [{"speed": "fly", "feet": 60}]}
    assert economy_base_speed(
        {}, {}, {"actor_id": PLAYER, "speed": 30, "worn": fly_worn},
    ) == 60


def test_worn_reduction_immunity_blocks_reductions_but_not_zero() -> None:
    registry = {
        "hamstrung": {"speed_modifier": -15},
        "long_strider": {"speed_modifier": 10},
        "slowed": {"speed_halved": True},
        "hasted": {"speed_doubled": True},
        "paralyzed": {"speed_zero": True},
    }
    free = {"speed_reduction_immune": True}
    assert effective_speed(registry, {"hamstrung": {}}, 30, worn=free) == 30
    assert effective_speed(registry, {"slowed": {}}, 30, worn=free) == 30
    assert effective_speed(registry, {"slowed": {}}, 30, zone_halved=True, worn=free) == 30
    assert effective_speed(registry, {"hamstrung": {}, "slowed": {}}, 30) == 7
    # 正加值与翻倍照算；速度为 0 不是削减，仍压在最前。
    assert effective_speed(
        registry, {"long_strider": {}, "hasted": {}}, 30, worn=free,
    ) == 80
    assert effective_speed(registry, {"paralyzed": {}}, 30, worn=free) == 0


def test_engine_fresh_economy_reads_worn_immunities(bundle, runtime) -> None:
    sheet = _reconciled(
        runtime, bundle, FIGHTER,
        equipment=[_equip(FREE_ACTION), _equip(SWIMMING)],
        attuned=(FREE_ACTION,),
    )
    engine, instance = _combat(runtime, bundle, sheet)
    base = _view(engine, instance)
    assert base["speed"] == 30
    assert base["swim_speed"] == 40

    slowed = {**base, "conditions": {"slowed": {}}}
    economy = engine._fresh_economy(slowed)
    assert economy["speed"] == 30
    assert economy["swim_speed"] == 40
    assert economy["difficult_terrain_immune"] is True

    bare_sheet = _reconciled(runtime, bundle, FIGHTER)
    bare_engine, bare_instance = _combat(runtime, bundle, bare_sheet)
    bare_view = _view(bare_engine, bare_instance)
    bare_slowed = {**bare_view, "conditions": {"slowed": {}}}
    assert bare_engine._fresh_economy(bare_slowed)["speed"] == 15


# --------------------------------------------------------------------------
# 6. 战斗端：视图、经济与地形消费者
# --------------------------------------------------------------------------

def _sheet(runtime, preset_id: str, *, equipment=(), attuned=()):
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == preset_id
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Swimmer"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [dict(row) for row in equipment]
    sheet["inventory"] = []
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    return sheet


def _reconciled(runtime, bundle, preset_id: str, *, equipment=(), attuned=()):
    sheet = _sheet(runtime, preset_id, equipment=equipment, attuned=attuned)
    Dnd2024CharacterStateReconciler(bundle).reconcile(
        sheet, frozenset({"equipment"}),
    )
    return sheet


def _equip(item_ref: str) -> dict:
    return {"name": item_ref.removeprefix("item:"), "item_ref": item_ref}


def _combat(runtime, bundle, sheet):
    instance = GameInstance(
        game_key=("test", "dnd2024-magic-items-it17", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Swimmer", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    start = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 80, "armor_class": 5,
            "speed": 30, "position": 30, "initiative_modifier": 2,
            "abilities": {
                "str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8,
            },
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": [{
                "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
                "damage": "1d6+2", "damage_type": "slashing", "range": 5,
            }],
        }],
    }
    resolved = engine.resolve_intent(instance, start, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _view(engine, instance, actor_id: str = PLAYER) -> dict:
    from src.engine.modules import ruleset_runtime

    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, actor_id)


def test_battle_view_and_economy_carry_worn_speeds_and_immunities(
    bundle, runtime,
) -> None:
    from src.engine.modules import ruleset_runtime

    sheet = _reconciled(
        runtime, bundle, FIGHTER,
        equipment=[_equip(SWIMMING), _equip(FREE_ACTION)],
        attuned=(FREE_ACTION,),
    )
    engine, instance = _combat(runtime, bundle, sheet)
    view = _view(engine, instance)

    assert view["speed"] == 30
    assert view["swim_speed"] == 40
    assert view["fly_speed"] == 0
    assert view["worn"]["speed_grants"] == [{"speed": "swim", "feet": 40}]
    assert view["worn"]["difficult_terrain_immune"] is True
    assert view["worn"]["speed_reduction_immune"] is True

    combat = ruleset_runtime.state(instance)["combat"]
    economy = combat["economy"]
    assert economy["swim_speed"] == 40
    assert economy["difficult_terrain_immune"] is True
    assert terrain_rules.swim_speed_of(combat, PLAYER) == 40
    assert terrain_rules.difficult_terrain_immune(combat, PLAYER) is True


def test_unattuned_free_action_ring_gives_nothing_in_combat(bundle, runtime) -> None:
    from src.engine.modules import ruleset_runtime

    sheet = _reconciled(
        runtime, bundle, FIGHTER, equipment=[_equip(FREE_ACTION)],
    )
    engine, instance = _combat(runtime, bundle, sheet)
    view = _view(engine, instance)

    assert view["worn"]["difficult_terrain_immune"] is False
    assert view["worn"]["speed_reduction_immune"] is False
    combat = ruleset_runtime.state(instance)["combat"]
    assert terrain_rules.difficult_terrain_immune(combat, PLAYER) is False
    assert combat["economy"]["swim_speed"] == 0
