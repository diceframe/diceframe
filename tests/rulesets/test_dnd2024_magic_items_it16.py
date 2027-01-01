"""IT-16：射手护腕（``weapon_bonus_scope`` + ``weapon_proficiency``）。

分诊 §10 #29 的缺口是两项：``worn`` 的武器加值只认 ``this_weapon``，无法
表达「用长弓与短弓造成伤害 +2」；物品也不能只授予某几把武器的熟练项
（角色只有类别熟练）。本片把 ``worn.applies_to`` 扩成 ``weapon:<weapon_id>``
并新增 ``worn.weapon_proficiency``，落盘 #29 射手护腕。

断言落在四个权威出口：加载边界（``validate_item_declarations``）、聚合
（``worn_effects``）、战斗攻击事件（命中加值与伤害常量）、以及双引擎
投影（``worn_projection_fields`` / actor view）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.equipment_view import (
    weapon_profile_inputs,
    worn_attack_bonus,
    worn_damage_bonus,
)
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    worn_effects,
    worn_projection_fields,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


BRACERS = "item:bracers_of_archery"
LONGBOW = "item:longbow"
SHORTBOW = "item:shortbow"
LONGSWORD = "item:longsword"
CASTER = "curious_arcanist"
FIGHTER = "stalwart_guardian"
WEAPONS = ("longbow", "shortbow", "dagger", "longsword", "quarterstaff")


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


def _patched(bundle, item_id: str, mutate) -> _PatchedItems:
    item = dict(bundle.get("item", item_id))
    mutate(item)
    return _PatchedItems(bundle, {item_id: item})


def _worn_row(**overrides: Any) -> dict[str, Any]:
    row = {"mode": "damage_bonus", "value": 2, "applies_to": "weapon:longbow"}
    row.update(overrides)
    return row


def _scope_item(item_id: str, worn: list[dict[str, Any]]) -> dict[str, Any]:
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

def test_bracers_of_archery_declares_scoped_damage_and_proficiency(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    item = en.get("item", "bracers_of_archery")

    assert item["automation_level"] == "deterministic"
    assert item["item_type"] == "wondrous"
    assert item["rarity"] == "uncommon"
    assert item["requires_attunement"] is True
    assert item["source_ref"] == "dmg-2024:treasure:bracers-of-archery"
    assert item["srd_scope"] == "srd-5.2.1:p214:magic-item:29"
    assert item["worn"] == [
        {"mode": "damage_bonus", "value": 2, "applies_to": "weapon:longbow"},
        {"mode": "damage_bonus", "value": 2, "applies_to": "weapon:shortbow"},
        {"mode": "weapon_proficiency", "weapons": ["longbow", "shortbow"]},
    ]

    en_name = item["name"]
    en_desc = item["description"]
    zh_item = zh.get("item", "bracers_of_archery")
    zh_name = zh_item["name"]
    zh_desc = zh_item["description"]
    assert en_name == "Bracers of Archery"
    assert zh_name == "射手护腕"
    assert "Longbow" in en_desc and "Shortbow" in en_desc and "+2" in en_desc
    assert "长弓" in zh_desc and "短弓" in zh_desc and "+2" in zh_desc
    assert zh_desc != en_desc


# --------------------------------------------------------------------------
# 2. 加载期：weapon:<id> 作用域与 weapon_proficiency 的形状 / 目录校验
# --------------------------------------------------------------------------

def test_scoped_weapon_bonus_is_accepted_on_wondrous_items() -> None:
    validate_worn_declaration(
        {"item_type": "wondrous", "worn": [_worn_row()]},
        weapon_ids=WEAPONS,
    )
    validate_worn_declaration(
        {
            "item_type": "wondrous",
            "worn": [
                {"mode": "attack_bonus", "value": 1, "applies_to": "weapon:shortbow"},
            ],
        },
        weapon_ids=WEAPONS,
    )
    # 没有战斗目录表时只验形状，目录名由运行期 fail closed 跳过。
    validate_worn_declaration(
        {"item_type": "wondrous", "worn": [_worn_row()]},
        weapon_ids=None,
    )


@pytest.mark.parametrize(
    "scope",
    ["all_attacks", "weapon:", "weapon:Longbow", "weapon:long-bow", "weapon:a:b"],
)
def test_malformed_weapon_scope_fails_at_load(scope: str) -> None:
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [_worn_row(applies_to=scope)]},
            weapon_ids=WEAPONS,
        )
    assert "worn.applies_to must be this_weapon or weapon:<id>" in str(excinfo.value)


def test_unknown_weapon_scope_fails_against_the_bundle_catalog() -> None:
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [_worn_row(applies_to="weapon:cannon")]},
            weapon_ids=WEAPONS,
        )
    assert "unknown weapon: 'cannon'" in str(excinfo.value)


def test_this_weapon_still_requires_a_weapon_or_weapon_form() -> None:
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {
                "item_type": "wondrous",
                "worn": [_worn_row(applies_to="this_weapon", mode="attack_bonus")],
            },
            weapon_ids=WEAPONS,
        )
    assert "worn mode attack_bonus is only allowed on a weapon" in str(excinfo.value)


def test_two_scopes_on_one_item_are_allowed_but_the_same_scope_is_duplicated() -> None:
    validate_worn_declaration(
        {
            "item_type": "wondrous",
            "worn": [
                _worn_row(),
                _worn_row(applies_to="weapon:shortbow"),
            ],
        },
        weapon_ids=WEAPONS,
    )
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [_worn_row(), _worn_row()]},
            weapon_ids=WEAPONS,
        )
    assert "duplicate worn mode: damage_bonus weapon:longbow" in str(excinfo.value)


def test_weapon_proficiency_requires_non_empty_weapon_list() -> None:
    validate_worn_declaration(
        {
            "item_type": "wondrous",
            "worn": [
                {"mode": "weapon_proficiency", "weapons": ["longbow", "shortbow"]},
            ],
        },
        weapon_ids=WEAPONS,
    )
    for declared in ([], "longbow", None):
        with pytest.raises(ItemActivationError) as excinfo:
            validate_worn_declaration(
                {
                    "item_type": "wondrous",
                    "worn": [{"mode": "weapon_proficiency", "weapons": declared}],
                },
                weapon_ids=WEAPONS,
            )
        assert "worn.weapons must be a non-empty array" in str(excinfo.value)


@pytest.mark.parametrize(
    "declared",
    [["longbow", 3], [""], ["longbow", "longbow"]],
)
def test_bad_weapon_proficiency_entries_fail_at_load(declared: list) -> None:
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {
                "item_type": "wondrous",
                "worn": [{"mode": "weapon_proficiency", "weapons": declared}],
            },
            weapon_ids=WEAPONS,
        )
    message = str(excinfo.value)
    assert (
        "worn.weapons must contain strings" in message
        or "duplicate weapon: 'longbow'" in message
    )


@pytest.mark.parametrize("weapon_id", ["cannon", "Longbow"])
def test_unknown_or_malformed_weapon_id_in_proficiency_fails(weapon_id: str) -> None:
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {
                "item_type": "wondrous",
                "worn": [{"mode": "weapon_proficiency", "weapons": [weapon_id]}],
            },
            weapon_ids=WEAPONS,
        )
    assert f"unknown weapon: {weapon_id!r}" in str(excinfo.value)


def test_weapon_proficiency_rejects_extra_fields_and_duplicate_rows() -> None:
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {
                "item_type": "wondrous",
                "worn": [{
                    "mode": "weapon_proficiency", "weapons": ["longbow"], "note": 1,
                }],
            },
        )
    assert "unknown worn field: note" in str(excinfo.value)

    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(
            {
                "item_type": "wondrous",
                "worn": [
                    {"mode": "weapon_proficiency", "weapons": ["longbow"]},
                    {"mode": "weapon_proficiency", "weapons": ["shortbow"]},
                ],
            },
        )
    assert "duplicate worn mode: weapon_proficiency" in str(excinfo.value)


def test_bundle_load_boundary_rejects_unknown_weapon_in_real_item(bundle) -> None:
    patched = _patched(
        bundle, "bracers_of_archery",
        lambda item: item.__setitem__(
            "worn", [_worn_row(applies_to="weapon:cannon")],
        ),
    )
    with pytest.raises(ItemActivationError) as excinfo:
        validate_item_declarations(patched)
    assert "unknown weapon: 'cannon'" in str(excinfo.value)

    patched = _patched(
        bundle, "bracers_of_archery",
        lambda item: item.__setitem__(
            "worn", [{"mode": "weapon_proficiency", "weapons": ["cannon"]}],
        ),
    )
    with pytest.raises(ItemActivationError) as excinfo:
        validate_item_declarations(patched)
    assert "unknown weapon: 'cannon'" in str(excinfo.value)


# --------------------------------------------------------------------------
# 3. 聚合：新字段、同调门控、多来源求和与先到先得
# --------------------------------------------------------------------------

def test_attuned_bracers_project_scoped_damage_and_weapon_proficiency(bundle) -> None:
    effects = worn_effects(
        {"equipment_refs": [BRACERS], "attuned_refs": [BRACERS]}, bundle,
    )

    assert effects.weapon_damage_bonus == {"longbow": 2, "shortbow": 2}
    assert effects.weapon_proficiency == {
        "longbow": BRACERS, "shortbow": BRACERS,
    }
    assert effects.attack_bonus == {}
    assert effects.damage_bonus == {}
    payload = effects.as_payload()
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
    assert payload["weapon_damage_bonus"] == {"longbow": 2, "shortbow": 2}


def test_unattuned_or_unequipped_bracers_grant_nothing(bundle) -> None:
    unattuned = worn_effects({"equipment_refs": [BRACERS]}, bundle)
    unequipped = worn_effects(
        {"equipment_refs": [], "attuned_refs": [BRACERS]}, bundle,
    )

    for effects in (unattuned, unequipped):
        assert effects.weapon_damage_bonus == {}
        assert effects.weapon_proficiency == {}
        assert effects.weapon_attack_bonus == {}


def test_scoped_bonuses_sum_and_proficiency_keeps_the_first_source(bundle) -> None:
    first = _scope_item("test_bow_scope_a", [
        {"mode": "attack_bonus", "value": 1, "applies_to": "weapon:longbow"},
        {"mode": "damage_bonus", "value": 1, "applies_to": "weapon:longbow"},
        {"mode": "weapon_proficiency", "weapons": ["longbow"]},
    ])
    second = _scope_item("test_bow_scope_b", [
        {"mode": "attack_bonus", "value": 2, "applies_to": "weapon:longbow"},
        {"mode": "damage_bonus", "value": 3, "applies_to": "weapon:longbow"},
        {"mode": "weapon_proficiency", "weapons": ["longbow", "shortbow"]},
    ])
    patched = _PatchedItems(bundle, {
        "test_bow_scope_a": first, "test_bow_scope_b": second,
    })
    effects = worn_effects(
        {
            "equipment_refs": ["item:test_bow_scope_a", "item:test_bow_scope_b"],
            "attuned_refs": [],
        },
        patched,
    )

    assert effects.weapon_attack_bonus == {"longbow": 3}
    assert effects.weapon_damage_bonus == {"longbow": 4}
    assert effects.weapon_proficiency == {
        "longbow": "item:test_bow_scope_a",
        "shortbow": "item:test_bow_scope_b",
    }


def test_worn_weapon_bonus_readers_combine_this_weapon_and_scope(bundle) -> None:
    payload = worn_effects(
        {"equipment_refs": [BRACERS], "attuned_refs": [BRACERS]}, bundle,
    ).as_payload()
    actor = {"worn": {**payload, "attack_bonus": {"item:longbow": 1}}}

    weapon = {"weapon_ref": "item:longbow@inst-1", "id": "longbow"}
    assert worn_attack_bonus(actor, weapon) == 1
    assert worn_damage_bonus(actor, weapon) == 2
    # 实例后缀只影响 this_weapon 查表；weapon:<id> 按身份匹配。
    assert worn_damage_bonus(actor, {"weapon_ref": "item:shortbow", "id": "shortbow"}) == 2
    assert worn_damage_bonus(actor, {"weapon_ref": "item:dagger", "id": "dagger"}) == 0


def test_a_plus_one_longbow_layer_keeps_the_longbow_identity(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    actor = {"equipment_items": [{
        "item_ref": "item:weapon_plus_1",
        "base_item_ref": "item:longbow",
        "instance_id": "inst-1",
    }]}
    rows = weapon_profile_inputs(actor, bundle, catalog.weapons)

    assert len(rows) == 1
    weapon_ref, item_ref, instance_id, weapon_id, profile, _name = rows[0]
    assert item_ref == "item:weapon_plus_1"
    assert instance_id == "inst-1"
    assert weapon_id == "longbow"
    assert profile["damage"] == "1d8"
    # 护腕的 weapon:longbow 作用域按身份命中 +1 长弓；this_weapon 再叠加层的 +1。
    bracers = worn_effects(
        {"equipment_refs": [BRACERS], "attuned_refs": [BRACERS]}, bundle,
    )
    actor["worn"] = bracers.as_payload()
    weapon = {"weapon_ref": weapon_ref, "id": weapon_id}
    assert worn_damage_bonus(actor, weapon) == 2
    assert worn_attack_bonus(actor, weapon) == 0


def test_out_of_combat_projection_exposes_bracers(bundle, runtime) -> None:
    sheet = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(BRACERS)], attuned=(BRACERS,),
    )
    fields = worn_projection_fields(sheet["ruleset_character"], bundle)

    assert fields["weapon_damage_bonus"] == {"longbow": 2, "shortbow": 2}
    assert fields["weapon_proficiency"] == {
        "longbow": BRACERS, "shortbow": BRACERS,
    }


# --------------------------------------------------------------------------
# 4. 战斗出口：命中熟练 + 伤害常量
# --------------------------------------------------------------------------

def _sheet(runtime, preset_id: str, *, equipment=(), attuned=(), arrows=0):
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == preset_id
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Archery Hero"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [dict(row) for row in equipment]
    sheet["inventory"] = (
        [{"name": "Arrows", "item_ref": "item:arrows", "type": "gear", "qty": arrows}]
        if arrows else []
    )
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    return sheet


def _reconciled(runtime, bundle, preset_id: str, *, equipment=(), attuned=(), arrows=0):
    sheet = _sheet(
        runtime, preset_id, equipment=equipment, attuned=attuned, arrows=arrows,
    )
    Dnd2024CharacterStateReconciler(bundle).reconcile(
        sheet, frozenset({"equipment"}),
    )
    return sheet


def _equip(item_ref: str) -> dict:
    return {"name": item_ref.removeprefix("item:"), "item_ref": item_ref}


def _combat(runtime, bundle, sheet, *, position: int = 30):
    instance = GameInstance(
        game_key=("test", "dnd2024-magic-items-it16", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Archery Hero", "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    start = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 80, "armor_class": 5,
            "speed": 30, "position": position, "initiative_modifier": 2,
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


def _view(engine, instance, actor_id: str = "player:gm") -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, actor_id)


def _attack(engine, instance, intent_id: str, weapon_ref: str, rng) -> dict:
    intent = {
        "intent_id": intent_id, "type": "attack", "expected_version": 1,
        "submitted_by": "gm", "actor_id": "player:gm", "target_id": "enemy:goblin-1",
        "weapon_ref": weapon_ref,
    }
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    return resolved


def _check(resolved: dict) -> dict:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event.get("type") == "check.resolved" and event.get("kind") == "attack"
    )


def _damage(resolved: dict) -> dict:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed" and event["resource"] == "hp"
    )


def _combat_attack(
    runtime, bundle, preset_id: str, weapon_ref: str, *,
    attuned_bracers: bool, position: int = 30, intent_id: str = "attack",
):
    equipment = [_equip(weapon_ref)]
    attuned = ()
    if attuned_bracers:
        equipment.append(_equip(BRACERS))
        attuned = (BRACERS,)
    sheet = _reconciled(
        runtime, bundle, preset_id, equipment=equipment, attuned=attuned, arrows=20,
    )
    engine, instance = _combat(runtime, bundle, sheet, position=position)
    return _attack(engine, instance, intent_id, weapon_ref, SequenceRng([15, 5]))


def test_unproficient_wizard_gains_longbow_proficiency_and_damage_from_bracers(
    runtime, bundle,
) -> None:
    plain = _combat_attack(runtime, bundle, CASTER, LONGBOW, attuned_bracers=False)
    boosted = _combat_attack(runtime, bundle, CASTER, LONGBOW, attuned_bracers=True)

    # 法师只有 simple 熟练：长弓是 martial，未穿护腕时没有熟练加值；护腕授予
    # longbow 熟练（+PB=2）并给伤害 +2 常量。
    assert _check(boosted)["modifier"] == _check(plain)["modifier"] + 2
    assert _damage(boosted)["amount"] == _damage(plain)["amount"] + 2
    assert _damage(boosted)["rolls"] == _damage(plain)["rolls"] == [5]


def test_unattuned_bracers_give_neither_proficiency_nor_damage(
    runtime, bundle,
) -> None:
    plain = _combat_attack(runtime, bundle, CASTER, LONGBOW, attuned_bracers=False)
    sheet = _reconciled(
        runtime, bundle, CASTER,
        equipment=[_equip(LONGBOW), _equip(BRACERS)], arrows=20,
    )
    engine, instance = _combat(runtime, bundle, sheet)
    unattuned = _attack(engine, instance, "unattuned", LONGBOW, SequenceRng([15, 5]))

    assert _check(unattuned)["modifier"] == _check(plain)["modifier"]
    assert _damage(unattuned)["amount"] == _damage(plain)["amount"]


def test_shortbow_damage_bonus_applies_without_changing_proficiency(
    runtime, bundle,
) -> None:
    plain = _combat_attack(runtime, bundle, CASTER, SHORTBOW, attuned_bracers=False)
    boosted = _combat_attack(runtime, bundle, CASTER, SHORTBOW, attuned_bracers=True)

    # 法师本来就有 simple 熟练（短弓），护腕只加伤害 +2，不重复加熟练。
    assert _check(boosted)["modifier"] == _check(plain)["modifier"]
    assert _damage(boosted)["amount"] == _damage(plain)["amount"] + 2


def test_proficient_fighter_gets_damage_bonus_without_double_proficiency(
    runtime, bundle,
) -> None:
    plain = _combat_attack(runtime, bundle, FIGHTER, LONGBOW, attuned_bracers=False)
    boosted = _combat_attack(runtime, bundle, FIGHTER, LONGBOW, attuned_bracers=True)

    assert _check(boosted)["modifier"] == _check(plain)["modifier"]
    assert _damage(boosted)["amount"] == _damage(plain)["amount"] + 2


def test_bracers_do_not_buff_non_bow_weapons_or_grant_their_proficiency(
    runtime, bundle,
) -> None:
    plain = _combat_attack(
        runtime, bundle, CASTER, LONGSWORD, attuned_bracers=False, position=5,
    )
    boosted = _combat_attack(
        runtime, bundle, CASTER, LONGSWORD, attuned_bracers=True, position=5,
    )

    # 长剑既不在 weapon:longbow/shortbow 作用域，也没有被授予熟练。
    assert _check(boosted)["modifier"] == _check(plain)["modifier"]
    assert _damage(boosted)["amount"] == _damage(plain)["amount"]


def test_battle_view_carries_scoped_bonuses_and_proficiencies(runtime, bundle) -> None:
    sheet = _reconciled(
        runtime, bundle, CASTER,
        equipment=[_equip(LONGBOW), _equip(BRACERS)], attuned=(BRACERS,), arrows=20,
    )
    engine, instance = _combat(runtime, bundle, sheet)
    view = _view(engine, instance)

    assert view["worn"]["weapon_damage_bonus"] == {"longbow": 2, "shortbow": 2}
    assert view["worn"]["weapon_proficiency"] == {
        "longbow": BRACERS, "shortbow": BRACERS,
    }
    assert view["worn"]["attack_bonus"] == {}
    assert view["worn"]["damage_bonus"] == {}
