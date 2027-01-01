"""IT-15：法杖持握效果（``weapon_form`` + AC 加值通道 + 法杖装备投影）。

本片的三个缺口来自 I0 分诊 ``worn_ac_bonus`` / ``weapon_bonus_scope``：

* 法杖（``item_type: staff``）不在装备投影里，``worn`` 全成死声明（Staff of
  Power 的豁免/法术攻击加值、Staff of Fire 的抗性都读不到）；
* ``ac_bonus`` 白名单只到 ring/wondrous，Staff of Power 的持握 +2 AC 无法声明；
* 法杖「可作为魔法长棍使用」没有武器档案，``worn`` 的 ``this_weapon`` 加值
  也只能挂在 ``item_type: weapon`` 上——但法杖不是武器，且不在战斗武器表里。

断言落在四个权威出口：加载边界（``validate_item_declarations``）、武器档案
解析（``resolve_weapon_profile``）、聚合（``worn_effects``）、以及派生/战斗
事件（``derive_armor_class`` / 攻击事件）。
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
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_ac_bonus_declaration,
    validate_item_declarations,
    validate_weapon_form_declaration,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.composition import resolve_weapon_profile
from src.rulesets.dnd2024.items.worn import (
    spell_numbers_of,
    worn_effects,
    worn_projection_fields,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


POWER = "item:staff_of_power"
MAGI = "item:staff_of_the_magi"
FIRE_STAFF = "item:staff_of_fire"
PLAIN_STAFF = "item:quarterstaff"
FIGHTER = "stalwart_guardian"
CASTER = "curious_arcanist"
SPELL_ATTACK = "spell:ray_of_frost"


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


def _staff(item_id: str, **extra: Any) -> dict[str, Any]:
    """A synthetic staff that passes the whole internal load boundary."""

    return {
        "schema_version": 1,
        "kind": "item",
        "id": item_id,
        "automation_level": "deterministic",
        "item_type": "staff",
        "rarity": "very_rare",
        "requires_attunement": False,
        "worn": [{"mode": "attack_bonus", "value": 2, "applies_to": "this_weapon"}],
        **extra,
    }


# --------------------------------------------------------------------------
# 1. 数据：两件法杖的新声明与加载边界
# --------------------------------------------------------------------------

def test_staff_of_power_declares_held_bonuses_and_weapon_form(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    item = en.get("item", "staff_of_power")

    assert item["weapon_form"] == "quarterstaff"
    assert item["ac_bonus"] == 2
    assert item["automation_level"] == "guided"
    assert item["guided_choice"] == (
        "player: resolve the spell list and handle Retributive Strike by hand"
    )
    worn = {(row["mode"], tuple(sorted(row))) for row in item["worn"]}
    assert worn == {
        ("save_bonus", ("mode", "value")),
        ("spell_bonus", ("attack", "dc", "mode")),
        ("attack_bonus", ("applies_to", "mode", "value")),
        ("damage_bonus", ("applies_to", "mode", "value")),
    }
    by_mode = {row["mode"]: row for row in item["worn"]}
    assert by_mode["save_bonus"]["value"] == 2
    assert by_mode["spell_bonus"] == {
        "mode": "spell_bonus", "attack": 2, "dc": 0,
    }
    assert by_mode["attack_bonus"] == {
        "mode": "attack_bonus", "value": 2, "applies_to": "this_weapon",
    }
    assert by_mode["damage_bonus"] == {
        "mode": "damage_bonus", "value": 2, "applies_to": "this_weapon",
    }
    zh_item = zh.get("item", "staff_of_power")
    assert zh_item["guided_choice"].startswith("玩家：")
    assert zh_item["guided_choice"] != item["guided_choice"]


def test_staff_of_the_magi_declares_plus_two_quarterstaff_and_spell_attack(
    runtime,
) -> None:
    item = runtime.load_bundle("en").get("item", "staff_of_the_magi")

    assert item["weapon_form"] == "quarterstaff"
    assert "ac_bonus" not in item
    assert {(row["mode"], tuple(sorted(row))) for row in item["worn"]} == {
        ("attack_bonus", ("applies_to", "mode", "value")),
        ("damage_bonus", ("applies_to", "mode", "value")),
        ("spell_bonus", ("attack", "dc", "mode")),
    }
    by_mode = {row["mode"]: row for row in item["worn"]}
    assert by_mode["attack_bonus"]["value"] == 2
    assert by_mode["attack_bonus"]["applies_to"] == "this_weapon"
    assert by_mode["damage_bonus"]["value"] == 2
    assert by_mode["spell_bonus"] == {"mode": "spell_bonus", "attack": 2, "dc": 0}


def test_both_packaged_locales_pass_the_whole_load_boundary(runtime) -> None:
    validate_item_declarations(runtime.load_bundle("en"))
    validate_item_declarations(runtime.load_bundle("zh-CN"))


@pytest.mark.parametrize(
    ("patch", "needle"),
    [
        ({"weapon_form": ""}, "weapon_form must be a non-empty string"),
        ({"weapon_form": 5}, "weapon_form must be a non-empty string"),
        ({"weapon_form": True}, "weapon_form must be a non-empty string"),
    ],
)
def test_weapon_form_must_be_a_non_empty_string(patch, needle) -> None:
    item = _staff("bad_form_staff", **patch)

    with pytest.raises(ItemActivationError) as excinfo:
        validate_weapon_form_declaration(item)
    assert needle in str(excinfo.value)


@pytest.mark.parametrize("item_type", ["armor", "ring", "shield", "focus", "wondrous"])
def test_weapon_form_is_only_allowed_on_a_staff_or_weapon(item_type) -> None:
    item = {
        "id": f"bad_{item_type}", "item_type": item_type, "weapon_form": "quarterstaff",
    }

    with pytest.raises(ItemActivationError) as excinfo:
        validate_weapon_form_declaration(item)
    assert "weapon_form is not allowed on item_type" in str(excinfo.value)


def test_an_enchantment_layer_cannot_declare_a_weapon_form() -> None:
    item = {
        "id": "layer", "item_type": "weapon", "base_kind": "weapon",
        "weapon_form": "quarterstaff",
    }

    with pytest.raises(ItemActivationError) as excinfo:
        validate_weapon_form_declaration(item)
    assert "enchantment layer" in str(excinfo.value)


def test_unknown_weapon_form_is_rejected_at_load(bundle) -> None:
    patched = _PatchedItems(bundle, {
        "test_staff": _staff("test_staff", weapon_form="not_a_weapon"),
    })

    with pytest.raises(ItemActivationError) as excinfo:
        validate_item_declarations(patched)
    assert "unknown weapon_form" in str(excinfo.value)


def test_a_valid_weapon_form_passes_the_whole_boundary(bundle) -> None:
    patched = _PatchedItems(bundle, {
        "test_staff": _staff("test_staff", weapon_form="quarterstaff"),
    })

    validate_item_declarations(patched)


def test_an_item_with_its_own_weapon_profile_must_not_declare_a_weapon_form(
    bundle,
) -> None:
    longsword = dict(bundle.get("item", "longsword"))
    longsword["weapon_form"] = "quarterstaff"
    patched = _PatchedItems(bundle, {"longsword": longsword})

    with pytest.raises(ItemActivationError) as excinfo:
        validate_item_declarations(patched)
    assert "own weapon profile" in str(excinfo.value)


# --------------------------------------------------------------------------
# 2. 边界：this_weapon 加值对 staff 开放的条件，以及 ac_bonus 白名单
# --------------------------------------------------------------------------

def test_a_staff_without_weapon_form_cannot_declare_a_this_weapon_bonus() -> None:
    item = _staff("bare_staff")

    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(item)
    assert "only allowed on a weapon" in str(excinfo.value)


def test_a_staff_with_weapon_form_may_declare_a_this_weapon_bonus() -> None:
    validate_worn_declaration(_staff("quarterstaff_staff", weapon_form="quarterstaff"))


def test_a_weapon_form_without_weapon_form_string_still_fails_the_weapon_gate() -> None:
    """非字符串 ``weapon_form`` 是形状错误：先由 weapon_form 校验报字段名。"""

    item = _staff("bad_form_staff", weapon_form="")

    with pytest.raises(ItemActivationError) as excinfo:
        validate_weapon_form_declaration(item)
    assert "weapon_form must be a non-empty string" in str(excinfo.value)


def test_ac_bonus_is_allowed_on_a_staff_but_still_not_on_other_types() -> None:
    validate_ac_bonus_declaration({"id": "s", "item_type": "staff", "ac_bonus": 2})
    validate_ac_bonus_declaration({"id": "r", "item_type": "ring", "ac_bonus": 1})

    for item_type in ("weapon", "focus", "tool", "rod"):
        with pytest.raises(ItemActivationError) as excinfo:
            validate_ac_bonus_declaration(
                {"id": "x", "item_type": item_type, "ac_bonus": 2},
            )
        assert "ac_bonus is not allowed" in str(excinfo.value)


# --------------------------------------------------------------------------
# 3. 武器档案解析：weapon_form 借用战斗目录里的武器
# --------------------------------------------------------------------------

def test_staves_resolve_the_quarterstaff_profile(bundle) -> None:
    weapons = Dnd2024CombatCatalog.from_bundle(bundle).weapons

    for ref in (POWER, MAGI):
        profile = resolve_weapon_profile(bundle, weapons, ref)
        assert profile == weapons["quarterstaff"], ref
        assert profile["damage"] == "1d6"
        assert profile["damage_type"] == "bludgeoning"
        assert profile["category"] == "simple"


def test_a_staff_without_weapon_form_has_no_weapon_profile(bundle) -> None:
    weapons = Dnd2024CombatCatalog.from_bundle(bundle).weapons

    assert resolve_weapon_profile(bundle, weapons, FIRE_STAFF) is None


def test_magic_weapons_with_a_catalog_profile_resolve_to_it(bundle) -> None:
    """是否有档案只能由数据声明：不在目录、也没写 ``weapon_form`` 就不猜。"""

    weapons = Dnd2024CombatCatalog.from_bundle(bundle).weapons

    assert resolve_weapon_profile(
        bundle, weapons, "item:staff_of_striking",
    ) == weapons["staff_of_striking"]
    assert weapons["staff_of_striking"]["base_weapon"] == "quarterstaff"


def test_a_broken_weapon_form_resolves_to_none(bundle) -> None:
    """运行期 fail closed：加载期已拒，旧存档/合成数据拿不到猜出来的档案。"""

    weapons = Dnd2024CombatCatalog.from_bundle(bundle).weapons
    patched = _PatchedItems(bundle, {
        "test_staff": _staff("test_staff", weapon_form="no_such_weapon"),
    })

    assert resolve_weapon_profile(patched, weapons, "item:test_staff") is None


def test_a_generic_enchantment_layer_still_resolves_its_base_profile(bundle) -> None:
    weapons = Dnd2024CombatCatalog.from_bundle(bundle).weapons

    assert resolve_weapon_profile(
        bundle, weapons, "item:weapon_plus_1", "item:longsword",
    ) == weapons["longsword"]


# --------------------------------------------------------------------------
# 4. 聚合：worn_effects
# --------------------------------------------------------------------------

def test_staff_of_power_aggregates_every_held_bonus(bundle) -> None:
    effects = worn_effects(
        {"equipment_refs": [POWER], "attuned_refs": [POWER]}, bundle,
    )

    assert effects.attack_bonus == {POWER: 2}
    assert effects.damage_bonus == {POWER: 2}
    assert effects.save_bonus == 2
    assert effects.spell_bonus == {"attack": 2, "dc": 0}
    # 键闭集固定（ac_bonus 走顶层字段，不进 worn）。
    assert list(effects.as_payload()) == [
        "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
        "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
        "advantage",
        "weapon_attack_bonus", "weapon_damage_bonus", "weapon_proficiency",
        "speed_grants", "difficult_terrain_immune", "speed_reduction_immune",
        "weapon_riders", "ability_check_bonus", "ignore_cover", "disadvantage",
        "skill_bonus", "darkvision",
        "critical_defense",
    ]


def test_staff_of_the_magi_aggregates_its_weapon_and_spell_attack_bonus(bundle) -> None:
    effects = worn_effects(
        {"equipment_refs": [MAGI], "attuned_refs": [MAGI]}, bundle,
    )

    assert effects.attack_bonus == {MAGI: 2}
    assert effects.damage_bonus == {MAGI: 2}
    assert effects.spell_bonus == {"attack": 2, "dc": 0}
    assert effects.save_bonus == 0


def test_unattuned_staves_grant_nothing(bundle) -> None:
    for ref in (POWER, MAGI):
        effects = worn_effects({"equipment_refs": [ref]}, bundle)
        assert effects.attack_bonus == {}
        assert effects.damage_bonus == {}
        assert effects.save_bonus == 0
        assert effects.spell_bonus == {"attack": 0, "dc": 0}


def test_staff_of_fire_resistance_was_dead_data_and_is_now_readable(bundle) -> None:
    """ST-STAFF-01：main 上 staff 从不进 equipment_refs，抗性声明一直是死的。"""

    effects = worn_effects(
        {"equipment_refs": [FIRE_STAFF], "attuned_refs": [FIRE_STAFF]}, bundle,
    )

    assert effects.resistance == {"fire": FIRE_STAFF}
    assert effects.attack_bonus == {}


# --------------------------------------------------------------------------
# 5. 投影/派生：法杖进装备投影、AC 加值走 derive_armor_class
# --------------------------------------------------------------------------

def _sheet(runtime, preset_id: str, *, equipment=(), attuned=()):
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == preset_id
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Staff Hero"},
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


def _combat(runtime, bundle, sheet, *, position: int = 5):
    instance = GameInstance(
        game_key=("test", "dnd2024-magic-items-it15", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Staff Hero", "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    start = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 60, "armor_class": 5,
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


def test_a_staff_enters_the_canonical_equipment_projection(runtime, bundle) -> None:
    sheet = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(POWER)], attuned=(POWER,),
    )
    canonical = sheet["ruleset_character"]

    assert canonical["equipment"]["item_refs"] == [POWER]
    assert len(canonical["equipment"]["items"]) == 1
    assert canonical["equipment"]["items"][0]["slot"] == "accessory"
    assert sheet["equipment"][0]["slot"] == "accessory"
    assert sheet["equipment"][0]["type"] == "staff"


def test_staff_of_power_adds_two_to_derived_and_view_armor_class(runtime, bundle) -> None:
    base = _reconciled(runtime, bundle, CASTER)
    base_ac = base["ruleset_character"]["derived"]["armor_class"]
    worn = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(POWER)], attuned=(POWER,),
    )

    assert worn["ruleset_character"]["derived"]["armor_class"] == base_ac + 2
    engine, instance = _combat(runtime, bundle, worn)
    view = _view(engine, instance)
    assert view["armor_class"] == base_ac + 2
    assert view["worn"]["save_bonus"] == 2
    assert view["worn"]["spell_bonus"] == {"attack": 2, "dc": 0}
    assert view["worn"]["attack_bonus"] == {POWER: 2}
    assert view["worn"]["damage_bonus"] == {POWER: 2}
    assert (
        view["spell_attack_bonus"]
        == base["ruleset_character"]["derived"]["spell_attack_bonus"] + 2
    )
    assert (
        view["spell_save_dc"]
        == base["ruleset_character"]["derived"]["spell_save_dc"]
    )


def test_an_unattuned_staff_of_power_grants_no_ac_or_worn_bonus(runtime, bundle) -> None:
    base = _reconciled(runtime, bundle, CASTER)
    unattuned = _reconciled(runtime, bundle, CASTER, equipment=[_equip(POWER)])

    assert (
        unattuned["ruleset_character"]["derived"]["armor_class"]
        == base["ruleset_character"]["derived"]["armor_class"]
    )
    engine, instance = _combat(runtime, bundle, unattuned)
    view = _view(engine, instance)
    assert view["worn"]["attack_bonus"] == {}
    assert view["worn"]["save_bonus"] == 0
    assert view["worn"]["spell_bonus"] == {"attack": 0, "dc": 0}
    assert (
        view["spell_attack_bonus"]
        == base["ruleset_character"]["derived"]["spell_attack_bonus"]
    )


def test_out_of_combat_projection_agrees_with_the_combat_view(runtime, bundle) -> None:
    sheet = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(POWER)], attuned=(POWER,),
    )
    canonical = sheet["ruleset_character"]
    derived = canonical["derived"]

    fields = worn_projection_fields(canonical, bundle)
    assert fields["attack_bonus"] == {POWER: 2}
    assert fields["damage_bonus"] == {POWER: 2}
    assert fields["save_bonus"] == 2
    assert spell_numbers_of(canonical, bundle) == {
        "spell_attack_bonus": derived["spell_attack_bonus"] + 2,
        "spell_save_dc": derived["spell_save_dc"],
    }


# --------------------------------------------------------------------------
# 6. 战斗出口：用法杖攻击 = 按 quarterstaff 档案结算 + this_weapon 加值
# --------------------------------------------------------------------------

def test_staff_of_power_strikes_as_a_plus_two_quarterstaff(runtime, bundle) -> None:
    plain = _reconciled(
        runtime, bundle, FIGHTER, equipment=[_equip(PLAIN_STAFF)],
    )
    magic = _reconciled(
        runtime, bundle, FIGHTER, equipment=[_equip(POWER)], attuned=(POWER,),
    )
    plain_engine, plain_instance = _combat(runtime, bundle, plain)
    magic_engine, magic_instance = _combat(runtime, bundle, magic)

    plain_attack = _attack(
        plain_engine, plain_instance, "plain", PLAIN_STAFF, SequenceRng([15, 5]),
    )
    magic_attack = _attack(
        magic_engine, magic_instance, "magic", POWER, SequenceRng([15, 5]),
    )

    assert _check(magic_attack)["modifier"] == _check(plain_attack)["modifier"] + 2
    assert _damage(magic_attack)["amount"] == _damage(plain_attack)["amount"] + 2
    # 常量加值不伪造骰迹：法杖就是一把 1d6 的长棍。
    assert _damage(magic_attack)["rolls"] == _damage(plain_attack)["rolls"] == [5]


def test_the_staff_attack_profile_borrows_the_quarterstaff_shape(runtime, bundle) -> None:
    sheet = _reconciled(
        runtime, bundle, FIGHTER, equipment=[_equip(POWER)], attuned=(POWER,),
    )
    engine, instance = _combat(runtime, bundle, sheet)
    attacks = [
        row
        for action in engine.available_intents(instance, "gm")
        if action.get("type") == "attack"
        for row in action.get("weapons") or []
        if str(row.get("weapon_ref") or "").split("@", 1)[0] == POWER
    ]

    assert len(attacks) == 1
    profile = attacks[0]
    assert profile["id"] == "staff_of_power"
    assert profile["damage"] == "1d6"
    assert profile["damage_type"] == "bludgeoning"
    assert profile["category"] == "simple"
    assert profile["damage_two_handed"] == "1d8"


def test_an_unattuned_staff_of_power_strikes_as_a_plain_quarterstaff(
    runtime, bundle,
) -> None:
    plain = _reconciled(
        runtime, bundle, FIGHTER, equipment=[_equip(PLAIN_STAFF)],
    )
    magic = _reconciled(runtime, bundle, FIGHTER, equipment=[_equip(POWER)])
    plain_engine, plain_instance = _combat(runtime, bundle, plain)
    magic_engine, magic_instance = _combat(runtime, bundle, magic)

    plain_attack = _attack(
        plain_engine, plain_instance, "plain", PLAIN_STAFF, SequenceRng([15, 5]),
    )
    magic_attack = _attack(
        magic_engine, magic_instance, "magic", POWER, SequenceRng([15, 5]),
    )

    assert _check(magic_attack)["modifier"] == _check(plain_attack)["modifier"]
    assert _damage(magic_attack)["amount"] == _damage(plain_attack)["amount"]
    assert _damage(magic_attack)["rolls"] == [5]


def test_staff_of_the_magi_adds_two_to_spell_attack_events(runtime, bundle) -> None:
    base = _reconciled(runtime, bundle, CASTER)
    held = _reconciled(
        runtime, bundle, CASTER, equipment=[_equip(MAGI)], attuned=(MAGI,),
    )
    base_engine, base_instance = _combat(runtime, bundle, base, position=30)
    held_engine, held_instance = _combat(runtime, bundle, held, position=30)

    assert (
        _spell_attack(held_engine, held_instance)["modifier"]
        == _spell_attack(base_engine, base_instance)["modifier"] + 2
    )
    view = _view(held_engine, held_instance)
    assert view["worn"]["attack_bonus"] == {MAGI: 2}
    assert view["worn"]["damage_bonus"] == {MAGI: 2}
    base_derived = base["ruleset_character"]["derived"]
    assert view["spell_attack_bonus"] == base_derived["spell_attack_bonus"] + 2
    assert view["spell_save_dc"] == base_derived["spell_save_dc"]


def _spell_attack(engine, instance) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    events = engine._spell_events(instance, combat, {
        "actor_id": "player:gm", "spell_ref": SPELL_ATTACK,
        "target_id": "enemy:goblin-1", "slot_level": 0,
    }, SequenceRng([17, 3]))
    return next(
        event for event in events if event.get("kind") == "spell_attack"
    )
