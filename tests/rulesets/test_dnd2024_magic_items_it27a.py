"""IT-27a：存量 guided 凭小轴升级批（5 件转 deterministic）。

三条 `worn` 小轴：

* ``ignore_cover``（`applies_to: "spell_attack"`, `value: "half"`）：法术攻击
  无视半掩蔽（战法师魔杖 +1/+2/+3），经 `worn` 投影门控（同调/装备列表/形态），
  只改本次法术攻击的 AC 掩蔽项并在 `check.resolved(kind="spell_attack")` 上写
  `cover_ignored` / `cover_ignored_by`；武器攻击与目标对其他人的掩蔽不变。
* ``ability_check_bonus``：属性检定与技能检定的平坦穿戴加值（幸运石），
  事件写独立字段 `ability_check_bonus`，并在所有重掷/窗口重算中保留；不吃豁免
  与攻击检定（豁免仍走 `save_bonus`）。
* ``armor_proficiency``：穿戴该护甲本身即视为受训（精灵链甲），落在唯一派生
  函数 `derive_armor_training_state` 的 `untrained_armor_worn` 上；力量需求与
  隐匿劣势惩罚不动，其它未受训护甲仍判未受训。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.derivation import derive_armor_training_state
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    WORN_IGNORE_COVER_APPLIES_TO,
    WORN_IGNORE_COVER_LEVELS,
    WORN_MODES,
    WORN_MODE_KEYS,
    WornEffects,
    item_grants_armor_proficiency,
    worn_ability_check_bonus,
    worn_effects,
    worn_ignored_cover_source,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_magic_items_i0b import I0B_IDS  # noqa: E402
from test_dnd2024_magic_items_it20 import SequenceRng  # noqa: E402

WAND_IDS = (
    "wand_of_the_war_mage_plus_1",
    "wand_of_the_war_mage_plus_2",
    "wand_of_the_war_mage_plus_3",
)
WANDS = tuple(f"item:{wid}" for wid in WAND_IDS)
STONE_ID = "stone_of_good_luck"
STONE = f"item:{STONE_ID}"
ELVEN_ID = "elven_chain"
ELVEN = f"item:{ELVEN_ID}"
CHAIN = "item:chain_mail"
IGNORE_ROW = {
    "mode": "ignore_cover", "applies_to": "spell_attack", "value": "half",
}
GOBLIN = "enemy:goblin-1"
PLAYER = "player:gm"

_ITEM_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd"
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


class _PatchedItems:
    """Delegate to the real bundle while substituting synthetic item dicts."""

    def __init__(self, bundle: Any, patches: dict[str, dict[str, Any]]) -> None:
        self._bundle = bundle
        self._patches = patches

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item" and entity_id in self._patches:
            return self._patches[entity_id]
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        return self._bundle.list(kind)

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads((_ITEM_DIR / "content" / "items" / f"{item_id}.json").read_text(encoding="utf-8"))


def _locale_fields(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads((_ITEM_DIR / "locales" / locale / "items" / f"{item_id}.json").read_text(encoding="utf-8"))["fields"]


def _reconciled(
    runtime: Dnd2024Runtime, bundle: Any, preset_id: str, *,
    equipment: tuple[dict[str, Any], ...] = (), attuned: tuple[str, ...] = (),
    str_value: int | None = None,
) -> dict[str, Any]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(p for p in choices["quick_presets"] if p["id"] == preset_id)
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "IT27a Hero"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    for feat in ("feat:savage_attacker", "feat:lucky"):
        if feat in feats:
            feats.remove(feat)
    sheet["equipment"] = [dict(row) for row in equipment]
    sheet["inventory"] = []
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"equipment"}))
    if str_value is not None:
        sheet["ruleset_character"]["abilities"]["str"] = str_value
        Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset())
    return sheet


def _equip(ref: str, kind: str = "wondrous") -> dict[str, Any]:
    row = {"name": ref, "item_ref": ref, "type": kind, "qty": 1}
    if kind == "focus":
        row["slot"] = "main_hand"
    return row


def _combat(
    runtime: Dnd2024Runtime, bundle: Any, sheet: dict[str, Any], *, distance: int = 30,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    instance = GameInstance(
        game_key=("test", "dnd2024-it27a", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "IT27a Hero", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 60, "armor_class": 10,
            "speed": 30, "position": distance, "initiative_modifier": 2,
            "abilities": {
                "str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8,
            },
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": [{
                "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
                "damage": "1d6+2", "damage_type": "slashing", "range": 5,
            }],
        }],
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _set_cover(instance: GameInstance, level: str | None) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    if level is None:
        combat.get("cover", {}).pop(GOBLIN, None)
    else:
        combat.setdefault("cover", {})[GOBLIN] = {"level": level, "source": "gm"}


def _spell_attack(engine: Dnd2024CombatEngine, instance: GameInstance) -> dict[str, Any]:
    combat = ruleset_runtime.state(instance)["combat"]
    events = engine._spell_events(instance, combat, {
        "actor_id": PLAYER, "spell_ref": "spell:ray_of_frost",
        "target_id": GOBLIN, "slot_level": 0,
    }, SequenceRng([17, 3]))
    return next(e for e in events if e.get("kind") == "spell_attack")


# --------------------------------------------------------------------------
# 1. 数据 / 词表 / 计数
# --------------------------------------------------------------------------


def test_vocabulary_and_mode_keys_are_pinned() -> None:
    assert {"ability_check_bonus", "ignore_cover", "armor_proficiency"} <= WORN_MODES
    assert WORN_MODE_KEYS["ability_check_bonus"] == frozenset({"mode", "value"})
    assert WORN_MODE_KEYS["ignore_cover"] == frozenset(
        {"mode", "applies_to", "value"},
    )
    assert WORN_MODE_KEYS["armor_proficiency"] == frozenset({"mode"})
    assert WORN_IGNORE_COVER_APPLIES_TO == {"spell_attack"}
    assert WORN_IGNORE_COVER_LEVELS == {"half"}


@pytest.mark.parametrize("index", range(3))
def test_wand_data_is_deterministic_with_ignore_cover(index: int) -> None:
    raw = _raw_item(WAND_IDS[index])
    assert raw["automation_level"] == "deterministic"
    assert "guided_choice" not in raw
    assert raw["worn"] == [
        {"mode": "spell_bonus", "attack": index + 1, "dc": 0},
        IGNORE_ROW,
    ]
    assert raw["attunement_requirement"] == {
        "any_of": [{"kind": "spellcaster"}],
    }
    assert raw["requires_attunement"] is True


def test_stone_and_elven_chain_data() -> None:
    stone = _raw_item(STONE_ID)
    assert stone["automation_level"] == "deterministic"
    assert "guided_choice" not in stone
    assert stone["worn"] == [
        {"mode": "save_bonus", "value": 1},
        {"mode": "ability_check_bonus", "value": 1},
    ]
    assert stone["requires_attunement"] is True

    chain = _raw_item(ELVEN_ID)
    assert chain["automation_level"] == "deterministic"
    assert "guided_choice" not in chain
    assert chain["worn"] == [{"mode": "armor_proficiency"}]
    assert chain["ac_bonus"] == 1 and chain["ac_base"] == 16
    assert chain["strength_minimum"] == 13
    assert chain["stealth_disadvantage"] is True
    assert chain["requires_attunement"] is False


@pytest.mark.parametrize("item_id", (*WAND_IDS, STONE_ID, ELVEN_ID))
def test_locales_have_no_guided_choice_or_manual_wording(item_id: str) -> None:
    en = _locale_fields("en", item_id)
    zh = _locale_fields("zh-CN", item_id)
    assert "guided_choice" not in en
    assert "guided_choice" not in zh
    assert "by hand" not in en["description"]
    assert "handled by hand" not in en["description"]
    assert "手工" not in zh["description"]
    if item_id in WAND_IDS:
        assert "ignore Half Cover" in en["description"]
        assert "无视半掩护" in zh["description"]
    elif item_id == STONE_ID:
        assert "ability checks" in en["description"]
        assert "属性检定" in zh["description"]
    else:
        assert "trained with this armor" in en["description"]
        assert "视为受训于该护甲" in zh["description"]


def test_bundles_validate_and_counts_after_it27a(runtime, bundle) -> None:
    validate_item_declarations(runtime.load_bundle("en"))
    validate_item_declarations(runtime.load_bundle("zh-CN"))
    items = list(bundle.list("item"))
    magic = [i for i in items if i["rarity"] != "none"]
    scoped = [
        i for i in items
        if str(i.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    tiers: dict[str, int] = {}
    for item in items:
        tiers[item["automation_level"]] = tiers.get(item["automation_level"], 0) + 1
    assert len(items) == 371
    assert len(magic) == 256
    assert len(scoped) == 256
    assert tiers == {"deterministic": 172, "guided": 95, "reference": 104}
    assert len(I0B_IDS) == 88
    for converted in (*WAND_IDS, STONE_ID, ELVEN_ID):
        assert converted not in I0B_IDS


# --------------------------------------------------------------------------
# 2. 声明校验
# --------------------------------------------------------------------------


def _validate_row(row: dict[str, Any], *, item_type: str = "focus") -> None:
    validate_worn_declaration({
        "id": "synthetic", "kind": "item", "item_type": item_type, "worn": [row],
    })


@pytest.mark.parametrize(("row", "item_type"), [
    (IGNORE_ROW, "focus"),
    ({"mode": "ability_check_bonus", "value": 1}, "wondrous"),
    ({"mode": "ability_check_bonus", "value": 3}, "wondrous"),
    ({"mode": "armor_proficiency"}, "armor"),
])
def test_new_worn_rows_are_accepted(row: dict[str, Any], item_type: str) -> None:
    _validate_row(row, item_type=item_type)


@pytest.mark.parametrize(("row", "item_type", "match"), [
    (
        {"mode": "ignore_cover", "applies_to": "weapon_attack", "value": "half"},
        "focus", "applies_to must be spell_attack",
    ),
    (
        {"mode": "ignore_cover", "applies_to": "spell_attack", "value": "three_quarters"},
        "focus", "value must be half",
    ),
    (
        {"mode": "ignore_cover", "applies_to": "spell_attack", "value": True},
        "focus", "value must be half",
    ),
    (
        {"mode": "ignore_cover", "applies_to": "spell_attack"},
        "focus", "value must be half",
    ),
    (
        {**IGNORE_ROW, "bogus": 1},
        "focus", "unknown worn field",
    ),
    (
        {"mode": "ability_check_bonus", "value": 0},
        "wondrous", "value must be an integer between 1 and 3",
    ),
    (
        {"mode": "ability_check_bonus", "value": -1},
        "wondrous", "value must be an integer between 1 and 3",
    ),
    (
        {"mode": "ability_check_bonus", "value": 4},
        "wondrous", "value must be an integer between 1 and 3",
    ),
    (
        {"mode": "ability_check_bonus", "value": True},
        "wondrous", "value must be an integer between 1 and 3",
    ),
    (
        {"mode": "ability_check_bonus", "value": "1"},
        "wondrous", "value must be an integer between 1 and 3",
    ),
    (
        {"mode": "ability_check_bonus"},
        "wondrous", "value must be an integer between 1 and 3",
    ),
    (
        {"mode": "armor_proficiency"},
        "focus", "only allowed on armor",
    ),
    (
        {"mode": "armor_proficiency", "weapons": ["longsword"]},
        "armor", "unknown worn field",
    ),
])
def test_invalid_new_worn_rows_fail_at_load(
    row: dict[str, Any], item_type: str, match: str,
) -> None:
    with pytest.raises(ItemActivationError, match=match):
        _validate_row(row, item_type=item_type)


@pytest.mark.parametrize("rows", [
    [IGNORE_ROW, dict(IGNORE_ROW)],
    [
        {"mode": "ability_check_bonus", "value": 1},
        {"mode": "ability_check_bonus", "value": 2},
    ],
    [{"mode": "armor_proficiency"}, {"mode": "armor_proficiency"}],
])
def test_duplicate_new_worn_rows_are_rejected(rows: list[dict[str, Any]]) -> None:
    item_type = "armor" if rows[0]["mode"] == "armor_proficiency" else "focus"
    with pytest.raises(ItemActivationError, match="duplicate worn mode"):
        validate_worn_declaration({"id": "dup", "item_type": item_type, "worn": rows})


# --------------------------------------------------------------------------
# 3. 聚合与纯读者 fail-closed
# --------------------------------------------------------------------------


def test_wand_ignore_cover_projection_requires_attunement_and_equipment(bundle) -> None:
    unattuned = worn_effects({"equipment_refs": [WANDS[0]]}, bundle)
    assert unattuned.ignore_cover == {}
    assert worn_ignored_cover_source(unattuned.as_payload(), "spell_attack:half") == ""

    equipped = worn_effects(
        {"equipment_refs": [WANDS[0]], "attuned_refs": [WANDS[0]]}, bundle,
    )
    assert equipped.ignore_cover == {"spell_attack:half": WANDS[0]}
    assert worn_ignored_cover_source(
        equipped.as_payload(), "spell_attack:half",
    ) == WANDS[0]

    not_worn = worn_effects({"equipment_refs": [], "attuned_refs": [WANDS[0]]}, bundle)
    assert not_worn.ignore_cover == {}


def test_worn_ability_check_bonus_sums_and_skips_bad_values(bundle) -> None:
    single = worn_effects(
        {"equipment_refs": [STONE], "attuned_refs": [STONE]}, bundle,
    )
    assert single.ability_check_bonus == 1
    assert single.save_bonus == 1
    assert worn_ability_check_bonus({"worn": single.as_payload()}) == 1

    second = {
        "id": "synthetic_check_stone", "kind": "item", "item_type": "wondrous",
        "automation_level": "deterministic", "rarity": "rare",
        "worn": [{"mode": "ability_check_bonus", "value": 2}],
    }
    patched = _PatchedItems(bundle, {"synthetic_check_stone": second})
    two_refs = [STONE, "item:synthetic_check_stone"]
    stacked = worn_effects(
        {"equipment_refs": two_refs, "attuned_refs": [STONE]}, patched,
    )
    assert stacked.ability_check_bonus == 3

    bad = {
        **second,
        "worn": [{"mode": "ability_check_bonus", "value": "2"}],
    }
    patched_bad = _PatchedItems(bundle, {"synthetic_check_stone": bad})
    assert worn_effects(
        {"equipment_refs": two_refs, "attuned_refs": [STONE]}, patched_bad,
    ).ability_check_bonus == 1

    unattuned = worn_effects({"equipment_refs": [STONE]}, bundle)
    assert unattuned.ability_check_bonus == 0
    assert unattuned.save_bonus == 0

    bad_cover_item = {
        "id": "synthetic_bad_cover", "kind": "item", "item_type": "focus",
        "automation_level": "deterministic", "rarity": "rare",
        "worn": [{
            "mode": "ignore_cover", "applies_to": "spell_attack",
            "value": "three_quarters",
        }],
    }
    patched_bad_cover = _PatchedItems(
        bundle, {"synthetic_bad_cover": bad_cover_item},
    )
    assert worn_effects(
        {"equipment_refs": ["item:synthetic_bad_cover"]}, patched_bad_cover,
    ).ignore_cover == {}


def test_pure_readers_fail_closed_on_garbage() -> None:
    assert worn_ignored_cover_source(None, "spell_attack:half") == ""
    assert worn_ignored_cover_source({}, "spell_attack:half") == ""
    assert worn_ignored_cover_source({"ignore_cover": "bad"}, "spell_attack:half") == ""
    assert worn_ignored_cover_source(
        {"ignore_cover": {"spell_attack:half": 7}}, "spell_attack:half",
    ) == ""
    assert worn_ability_check_bonus(None) == 0
    assert worn_ability_check_bonus({}) == 0
    assert worn_ability_check_bonus({"worn": {"ability_check_bonus": True}}) == 0
    assert worn_ability_check_bonus({"worn": {"ability_check_bonus": "2"}}) == 0
    assert item_grants_armor_proficiency(None) is False
    assert item_grants_armor_proficiency({}) is False
    assert item_grants_armor_proficiency({"worn": "bad"}) is False
    assert item_grants_armor_proficiency(_raw_item(ELVEN_ID)) is True
    assert item_grants_armor_proficiency(_raw_item("chain_mail")) is False
    assert item_grants_armor_proficiency(_raw_item(STONE_ID)) is False


# --------------------------------------------------------------------------
# 4. 轴一端到端：法术攻击掩蔽
# --------------------------------------------------------------------------


def test_spell_attack_ignores_half_cover_with_wand(runtime, bundle) -> None:
    plain = _reconciled(runtime, bundle, "curious_arcanist")
    plain_engine, plain_inst = _combat(runtime, bundle, plain)
    _set_cover(plain_inst, "half")
    base = _spell_attack(plain_engine, plain_inst)
    assert base["cover_bonus"] == 2
    assert "cover_ignored" not in base

    for wand_ref in WANDS:
        sheet = _reconciled(
            runtime, bundle, "curious_arcanist",
            equipment=(_equip(wand_ref, "focus"),), attuned=(wand_ref,),
        )
        engine, instance = _combat(runtime, bundle, sheet)
        _set_cover(instance, "half")
        check = _spell_attack(engine, instance)
        assert check["target"] == base["target"] - 2
        assert "cover_bonus" not in check
        assert "cover_sources" not in check
        assert check["cover_ignored"] == "half"
        assert check["cover_ignored_by"] == wand_ref


def test_wand_does_not_ignore_three_quarters_cover(runtime, bundle) -> None:
    wand_ref = WANDS[0]
    sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(wand_ref, "focus"),), attuned=(wand_ref,),
    )
    engine, instance = _combat(runtime, bundle, sheet)
    _set_cover(instance, "three_quarters")
    check = _spell_attack(engine, instance)
    assert check["cover_bonus"] == 5
    assert "cover_ignored" not in check


def test_wand_ignores_nothing_when_no_cover_or_weapon_attack_or_unattuned(runtime, bundle) -> None:
    wand_ref = WANDS[0]
    attuned_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(wand_ref, "focus"),), attuned=(wand_ref,),
    )
    engine, instance = _combat(runtime, bundle, attuned_sheet)

    _set_cover(instance, None)
    no_cover = _spell_attack(engine, instance)
    assert "cover_bonus" not in no_cover
    assert "cover_ignored" not in no_cover

    weapon_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(wand_ref, "focus"),), attuned=(wand_ref,),
    )
    weapon_engine, weapon_inst = _combat(runtime, bundle, weapon_sheet, distance=5)
    _set_cover(weapon_inst, "half")
    version = int(ruleset_runtime.state(weapon_inst)["version"])
    resolved = weapon_engine.resolve_intent(weapon_inst, {
        "intent_id": "it27a-weapon-attack", "type": "attack",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": PLAYER, "target_id": GOBLIN, "weapon_ref": "unarmed_strike",
    }, SequenceRng([15, 3]))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    weapon_check = next(
        e for e in events if e.get("type") == "check.resolved" and e.get("kind") == "attack"
    )
    assert weapon_check["cover_bonus"] == 2
    assert "cover_ignored" not in weapon_check

    plain_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(wand_ref, "focus"),),
    )
    plain_engine, plain_inst = _combat(runtime, bundle, plain_sheet)
    _set_cover(plain_inst, "half")
    check = _spell_attack(plain_engine, plain_inst)
    assert check["cover_bonus"] == 2
    assert "cover_ignored" not in check


# --------------------------------------------------------------------------
# 5. 轴二端到端：属性 / 技能检定加值与重掷
# --------------------------------------------------------------------------


def _ability_roll(engine, instance, *, ability: str = "int") -> dict[str, Any]:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    events = engine._ability_check_events(
        combat, {"ability": ability, "dc": 12, "check_cost": "none"},
        actor, SequenceRng([10]), instance=instance,
    )
    return next(e for e in events if e.get("type") == "check.resolved")


def _skill_roll(engine, instance, *, skill: str = "arcana") -> dict[str, Any]:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    _events, check = engine._skill_check_events(
        instance, combat, actor, SequenceRng([10]),
        skill=skill, dc=12, kind="skill_check", events=[],
    )
    assert check is not None
    return check


def test_stone_boosts_ability_and_skill_checks_but_not_modifier(runtime, bundle) -> None:
    plain_sheet = _reconciled(runtime, bundle, "curious_arcanist")
    stone_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(STONE),), attuned=(STONE,),
    )
    plain_engine, plain_inst = _combat(runtime, bundle, plain_sheet)
    stone_engine, stone_inst = _combat(runtime, bundle, stone_sheet)

    p_ability = _ability_roll(plain_engine, plain_inst)
    s_ability = _ability_roll(stone_engine, stone_inst)
    assert s_ability["modifier"] == p_ability["modifier"]
    assert s_ability["total"] == p_ability["total"] + 1
    assert s_ability["ability_check_bonus"] == 1
    assert "ability_check_bonus" not in p_ability

    p_skill = _skill_roll(plain_engine, plain_inst)
    s_skill = _skill_roll(stone_engine, stone_inst)
    assert s_skill["modifier"] == p_skill["modifier"]
    assert s_skill["total"] == p_skill["total"] + 1
    assert s_skill["ability_check_bonus"] == 1
    assert "ability_check_bonus" not in p_skill


def test_stone_does_not_touch_saving_throw_item_bonus(runtime, bundle) -> None:
    stone_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(STONE),), attuned=(STONE,),
    )
    engine, instance = _combat(runtime, bundle, stone_sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    save = engine._saving_throw_check(
        instance, combat, actor, PLAYER, "dex", 15, GOBLIN, [], SequenceRng([10]),
    )
    # 幸运石的 save_bonus 仍在（item_bonus = 1），但不叠 ability_check_bonus。
    assert "ability_check_bonus" not in save
    assert save.get("item_bonus", 0) == 1


def test_unattuned_stone_adds_nothing_in_combat(runtime, bundle) -> None:
    sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),),
    )
    engine, instance = _combat(runtime, bundle, sheet)
    check = _ability_roll(engine, instance)
    assert "ability_check_bonus" not in check


def test_ability_check_bonus_survives_rerolls_and_window_rerolls(runtime, bundle) -> None:
    stone_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(STONE),), attuned=(STONE,),
    )
    engine, instance = _combat(runtime, bundle, stone_sheet)
    check = _ability_roll(engine, instance)
    assert check["ability_check_bonus"] == 1

    assert engine._check_total(check, 15) == 15 + check["modifier"] + 1
    skill_check = _skill_roll(engine, instance)
    assert engine._check_total(skill_check, 15) == 15 + skill_check["modifier"] + 1

    reroll = {
        "spent": True, "rolls": [15], "old_rolls": list(check["rolls"]),
        "die_index": 0, "window_id": "w-it27a",
    }
    events = engine._heroic_finish_ability_check(
        instance, ruleset_runtime.state(instance)["combat"],
        {"check": check, "decision_id": "d-it27a", "settlement": {}}, [], reroll,
    )
    landed = next(e for e in events if e.get("type") == "check.resolved")
    assert landed["ability_check_bonus"] == 1
    assert landed["total"] == 15 + check["modifier"] + 1

    rerolled = engine._reroll_check(
        {"window_code": "dark_ones_own_luck_check", "reroll_mode": "", "reroll_bonus": 0},
        check, SequenceRng([15]),
    )
    assert rerolled["ability_check_bonus"] == 1
    assert rerolled["total"] == 15 + check["modifier"] + 1


# --------------------------------------------------------------------------
# 6. 轴三端到端：精灵链甲熟练
# --------------------------------------------------------------------------


def test_elven_chain_clears_untrained_but_keeps_other_armor_penalties(
    runtime, bundle,
) -> None:
    elven_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(ELVEN, "armor"),),
    )
    derived = elven_sheet["ruleset_character"]["derived"]["armor_training"]
    assert derived["untrained_armor_worn"] is False
    assert derived["stealth_disadvantage"] is True
    assert derived["speed_penalty"] == 10

    chain_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(CHAIN, "armor"),),
    )
    assert chain_sheet["ruleset_character"]["derived"]["armor_training"][
        "untrained_armor_worn"
    ] is True

    mixed = derive_armor_training_state(
        {"str": 8}, [ELVEN, CHAIN], [], bundle,
    )
    assert mixed["untrained_armor_worn"] is True

    strong = derive_armor_training_state({"str": 16}, [ELVEN], [], bundle)
    assert strong == {
        "untrained_armor_worn": False, "speed_penalty": 0, "stealth_disadvantage": True,
    }


def test_combat_actor_view_has_no_untrained_armor_disadvantage_for_elven_chain(
    runtime, bundle,
) -> None:
    elven_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(ELVEN, "armor"),),
    )
    chain_sheet = _reconciled(
        runtime, bundle, "curious_arcanist",
        equipment=(_equip(CHAIN, "armor"),),
    )
    elven_engine, elven_inst = _combat(runtime, bundle, elven_sheet)
    chain_engine, chain_inst = _combat(runtime, bundle, chain_sheet)

    c_elven = ruleset_runtime.state(elven_inst)["combat"]
    actor_elven = elven_engine._actor_view(elven_inst, c_elven, PLAYER)
    assert actor_elven["armor_training"]["untrained_armor_worn"] is False
    save_elven = elven_engine._saving_throw_check(
        elven_inst, c_elven, actor_elven, PLAYER, "str", 15, GOBLIN, [], SequenceRng([10]),
    )
    assert "advantage_mode" not in save_elven

    c_chain = ruleset_runtime.state(chain_inst)["combat"]
    actor_chain = chain_engine._actor_view(chain_inst, c_chain, PLAYER)
    assert actor_chain["armor_training"]["untrained_armor_worn"] is True
    save_chain = chain_engine._saving_throw_check(
        chain_inst, c_chain, actor_chain, PLAYER, "str", 15, GOBLIN, [], SequenceRng([10, 12]),
    )
    assert save_chain["advantage_mode"] == "disadvantage"
    codes = [
        row.get("code") for row in (save_chain.get("advantage_sources") or [])
        if isinstance(row, dict)
    ]
    assert "untrained_armor" in codes


def test_worn_effects_payload_keeps_fixed_twenty_keys(bundle) -> None:
    payload = WornEffects().as_payload()
    assert list(payload)[-6:] == [
        "ability_check_bonus", "ignore_cover", "disadvantage", "skill_bonus", "darkvision",
        "critical_defense",
    ]
    assert payload["ability_check_bonus"] == 0
    assert payload["ignore_cover"] == {}
    assert payload == worn_effects({"equipment_refs": []}, bundle).as_payload()


def test_stone_noncombat_check_adds_bonus_to_active_skill_and_passive(
    runtime, bundle,
) -> None:
    sheet = _reconciled(
        runtime, bundle, "lucky_scout",
        equipment=(_equip(STONE),), attuned=(STONE,),
    )
    _engine, instance = _combat(runtime, bundle, sheet)
    abilities = sheet["ruleset_character"]["abilities"]
    str_mod = (int(abilities["str"]) - 10) // 2
    skill_values = sheet["ruleset_character"]["proficiencies"]["skill_values"]
    perc_mod = int(skill_values["perception"])

    active_str = runtime.resolve_ability_check(
        instance, "gm", {"ability": "str", "dc": 14}, rng=SequenceRng([10]),
    )
    assert active_str == {
        "rolls": [10], "natural": 10, "modifier": str_mod, "ability": "str",
        "skill": "", "total": 10 + str_mod + 1, "dc": 14,
        "success": (11 + str_mod) >= 14, "ability_check_bonus": 1,
    }
    assert list(active_str) == [
        "rolls", "natural", "modifier", "ability", "skill",
        "total", "dc", "success", "ability_check_bonus",
    ]

    active_skill = runtime.resolve_ability_check(
        instance, "gm", {"skill": "perception", "dc": 13}, rng=SequenceRng([10]),
    )
    assert active_skill["modifier"] == perc_mod
    assert active_skill["ability_check_bonus"] == 1
    assert active_skill["total"] == 10 + perc_mod + 1
    assert active_skill["success"] is True

    # 被动检定：没有石头时 10+mod 差 1 失败，带同调幸运石 +1 后刚好达到 DC。
    passive_dc = 11 + perc_mod
    passive = runtime.resolve_ability_check(
        instance, "gm", {"skill": "perception", "dc": passive_dc, "passive": True},
        rng=SequenceRng([20]),
    )
    assert passive["rolls"] == [] and passive["passive"] is True
    assert passive["total"] == passive_dc and passive["success"] is True
    assert passive["ability_check_bonus"] == 1
    assert list(passive) == [
        "rolls", "passive", "modifier", "ability", "skill",
        "total", "dc", "success", "ability_check_bonus",
    ]

    plain_sheet = _reconciled(runtime, bundle, "lucky_scout")
    _e2, plain_inst = _combat(runtime, bundle, plain_sheet)
    plain_passive = runtime.resolve_ability_check(
        plain_inst, "gm", {"skill": "perception", "dc": passive_dc, "passive": True},
        rng=SequenceRng([20]),
    )
    assert "ability_check_bonus" not in plain_passive
    assert plain_passive["total"] == passive_dc - 1
    assert plain_passive["success"] is False


@pytest.mark.parametrize(
    ("equipped", "attuned", "expected_bonus"),
    [(True, True, 1), (True, False, 0), (False, False, 0)],
)
def test_stone_noncombat_bonus_matches_combat_worn_and_gates(
    runtime, bundle, equipped, attuned, expected_bonus,
) -> None:
    sheet = _reconciled(
        runtime, bundle, "lucky_scout",
        equipment=(_equip(STONE),) if equipped else (),
        attuned=(STONE,) if attuned else (),
    )
    engine, instance = _combat(runtime, bundle, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    combat_bonus = worn_ability_check_bonus(actor)
    res = runtime.resolve_ability_check(
        instance, "gm", {"ability": "dex", "dc": 12}, rng=SequenceRng([10]),
    )
    assert combat_bonus == expected_bonus
    assert res.get("ability_check_bonus", 0) == expected_bonus == combat_bonus
    if not expected_bonus:
        assert "ability_check_bonus" not in res


def test_stone_bonus_reaches_manual_roll_service_create_and_resolve(
    runtime, bundle,
) -> None:
    import asyncio

    from src.webui.services.manual_rolls import (
        ManualRollDependencies,
        ManualRollService,
    )

    sheet = _reconciled(
        runtime, bundle, "lucky_scout",
        equipment=(_equip(STONE),), attuned=(STONE,),
    )
    _engine, instance = _combat(runtime, bundle, sheet)
    perc_mod = int(
        sheet["ruleset_character"]["proficiencies"]["skill_values"]["perception"]
    )
    dc = 11 + perc_mod  # 裸骰 10 差 1 失败，加石头 +1 成功

    async def _save(_inst):
        return None

    service = ManualRollService(ManualRollDependencies(
        lambda key: tuple(key.split("/")), lambda _key: instance, _save, None,
        resolve_check=lambda inst, uid, check: runtime.resolve_ability_check(
            inst, uid, check, rng=SequenceRng([10]),
        ),
    ))
    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-stone", "run_id": instance.run_id,
        "purpose": "check", "target_uids": ["gm"],
        "check": {"skill": "perception", "dc": dc},
    }))
    assert created["ok"] is True, created
    resolved = asyncio.run(service.resolve(
        "test/game", "gm", created["request"]["id"], {"run_id": instance.run_id},
    ))
    assert resolved["ok"] is True, resolved
    assert resolved["result"]["ability_check_bonus"] == 1
    assert resolved["result"]["total"] == dc
    assert resolved["result"]["verdict"] == "success"


@pytest.mark.parametrize(
    ("attuned", "expected_success"),
    [((STONE,), True), ((), False)],
)
def test_dispel_magic_ability_check_includes_stone_bonus_on_boundary(
    attuned, expected_success,
) -> None:
    import test_dnd2024_dispel_magic as dm

    _rt, engine, instance = dm.new_combat(level=7)
    sheet = instance.get_character_sheet("gm")
    equipment = list(sheet.get("equipment") or [])
    equipment.append({"name": "Stone", "item_ref": STONE, "type": "wondrous", "qty": 1})
    sheet["equipment"] = equipment
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    Dnd2024CharacterStateReconciler(
        Dnd2024Runtime().load_bundle("en"),
    ).reconcile(sheet, frozenset({"equipment"}))

    dm.inject_high_level_source(instance, owner="")
    modifier = dm.ability_modifier(dm.canonical(instance)["abilities"]["int"])
    # DC = 10 + 4 = 14：13 + modifier - modifier 需要石头 +1 才能过。
    roll = 13 - modifier
    result = dm.cast(
        engine, instance, "spell:dispel_magic", 3, ["enemy:goblin-1"], rolls=[roll],
    )
    assert result["ok"] is True, result
    check = dm.check_of(result, "ability_check")
    assert check["natural"] == roll
    assert check["modifier"] == modifier
    assert check["total"] == 13 + (1 if expected_success else 0)
    assert check["success"] is expected_success
    base_keys = [
        "type", "kind", "actor_id", "target_id", "ability", "rolls", "natural",
        "modifier", "check_bonus", "check_bonus_rolls", "total", "target",
        "success", "condition",
    ]
    if expected_success:
        assert check["ability_check_bonus"] == 1
        assert list(check) == [*base_keys, "ability_check_bonus"]
        assert "paralyzed" not in dm.enemy_conditions(instance)
    else:
        assert "ability_check_bonus" not in check
        assert list(check) == base_keys
        assert "paralyzed" in dm.enemy_conditions(instance)


def test_armor_proficiency_and_attunement_are_mutually_exclusive_at_load(bundle) -> None:
    row = [{"mode": "armor_proficiency"}]
    base = {"item_type": "armor", "worn": row}
    validate_worn_declaration(dict(base, requires_attunement=False))
    validate_worn_declaration(dict(base))

    with pytest.raises(
        ItemActivationError,
        match="armor_proficiency cannot be combined with requires_attunement",
    ):
        validate_worn_declaration(dict(base, requires_attunement=True))

    # 非护甲原有报错文案保持不变
    with pytest.raises(
        ItemActivationError, match="worn.armor_proficiency is only allowed on armor",
    ):
        validate_worn_declaration({"item_type": "wondrous", "worn": row})

    # 经完整 bundle 声明加载闸门同样拦截（改真实精灵链甲数据而非只看单元函数）
    bad_elven = dict(_raw_item(ELVEN_ID), requires_attunement=True)
    patched_items = [
        bad_elven if row.get("id") == ELVEN_ID else row
        for row in bundle.list("item")
    ]

    class _PatchedListBundle(_PatchedItems):
        def list(self, kind: str):
            return patched_items if kind == "item" else super().list(kind)

    with pytest.raises(
        ItemActivationError,
        match="armor_proficiency cannot be combined with requires_attunement",
    ):
        validate_item_declarations(_PatchedListBundle(bundle, {ELVEN_ID: bad_elven}))

    # 现有精灵链甲免同调声明照常通过
    assert _raw_item(ELVEN_ID).get("requires_attunement") is False


def test_stone_boosts_initiative_and_survives_heroic_reroll(runtime, bundle) -> None:
    attuned_sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),), attuned=(STONE,),
    )
    plain_sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),), attuned=(),
    )
    engine_a, inst_a = _combat(runtime, bundle, attuned_sheet)
    combat_a = ruleset_runtime.state(inst_a)["combat"]
    started_a = next(
        e for batch in ruleset_runtime.read_event_ledger(inst_a)
        for e in (batch.get("events") or ())
        if e.get("type") == "dnd2024.combat.started"
    )
    init_a = next(r for r in started_a["initiative_rolls"] if r["actor_id"] == PLAYER)
    assert init_a["ability_check_bonus"] == 1
    assert init_a["total"] == init_a["roll"] + init_a["modifier"] + 1

    # 未同调时不加值也不写入键
    _engine_p, inst_p = _combat(runtime, bundle, plain_sheet)
    started_p = next(
        e for batch in ruleset_runtime.read_event_ledger(inst_p)
        for e in (batch.get("events") or ())
        if e.get("type") == "dnd2024.combat.started"
    )
    init_p = next(r for r in started_p["initiative_rolls"] if r["actor_id"] == PLAYER)
    assert "ability_check_bonus" not in init_p
    assert init_p["total"] == init_p["roll"] + init_p["modifier"]

    # 英雄灵感重掷先攻：保留 ability_check_bonus 且不重复叠加
    decision = {
        "settlement": {
            "actor_id": PLAYER,
            "context": {
                "intent": {"enemies": [], "player_positions": {}},
                "initiatives": [{
                    "actor_id": PLAYER, "kind": "player", "modifier": 2,
                    "ability_check_bonus": 1, "rolls": [4], "roll": 4,
                    "total": 7, "advantage_mode": "",
                }],
                "enemies": {}, "positions": {}, "dead_actor_ids": [],
                "companions": {}, "offered": [PLAYER],
            },
        },
    }
    out = engine_a._heroic_finish_initiative(
        inst_a, combat_a, decision, [],
        {
            "spent": True, "rolls": [15], "die_index": 0,
            "window_id": "w1", "stamp_suffix": "hi",
        },
        SequenceRng([10]),
    )
    updated_init = next(
        e for e in out if e.get("type") == "dnd2024.combat.started"
    )["initiative_rolls"][0]
    assert updated_init["ability_check_bonus"] == 1
    assert updated_init["total"] == 15 + 2 + 1

    # 迟到加入战斗掷先攻同样享受幸运石 +1
    late_sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),), attuned=(STONE,),
    )
    inst_p.players["late"] = {"character_name": "Late Hero", "character_sheet": late_sheet}
    joined = engine_a.add_player_to_active_combat(inst_p, "late", rng=SequenceRng([12]))
    assert joined["ok"] is True, joined
    join_evt = next(
        e for batch in reversed(ruleset_runtime.read_event_ledger(inst_p))
        for e in (batch.get("events") or ())
        if e.get("type") == "dnd2024.combat.player_joined"
    )
    assert join_evt["ability_check_bonus"] == 1
    assert join_evt["total"] == 12 + join_evt["modifier"] + 1


def test_stone_boosts_escape_and_stabilize_checks(runtime, bundle) -> None:
    attuned_sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),), attuned=(STONE,),
    )
    plain_sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),), attuned=(),
    )
    engine_a, inst_a = _combat(runtime, bundle, attuned_sheet)
    combat_a = ruleset_runtime.state(inst_a)["combat"]
    actor_a = engine_a._actor_view(inst_a, combat_a, PLAYER)
    esc_a = engine_a._ability_only_escape_check(
        actor_a, PLAYER, "str", 12, [], SequenceRng([9]),
    )
    assert esc_a["ability_check_bonus"] == 1
    assert esc_a["total"] == 9 + esc_a["modifier"] + 1

    engine_p, inst_p = _combat(runtime, bundle, plain_sheet)
    combat_p = ruleset_runtime.state(inst_p)["combat"]
    actor_p = engine_p._actor_view(inst_p, combat_p, PLAYER)
    esc_p = engine_p._ability_only_escape_check(
        actor_p, PLAYER, "str", 12, [], SequenceRng([9]),
    )
    assert "ability_check_bonus" not in esc_p
    assert esc_p["total"] == 9 + esc_p["modifier"]

    # Medicine DC 10 稳定检定边界：roll = 9 - medicine 需要 +1 才能过
    med_a = int(actor_a["skill_values"]["medicine"])
    stab_a = engine_a._stabilize_events(
        inst_a, combat_a, {"actor_id": PLAYER, "target_id": PLAYER},
        SequenceRng([9 - med_a, 1]),
    )
    chk_a = next(e for e in stab_a if e.get("type") == "check.resolved")
    assert chk_a["ability_check_bonus"] == 1
    assert chk_a["total"] == 10
    assert chk_a["success"] is True

    med_p = int(actor_p["skill_values"]["medicine"])
    stab_p = engine_p._stabilize_events(
        inst_p, combat_p, {"actor_id": PLAYER, "target_id": PLAYER},
        SequenceRng([9 - med_p]),
    )
    chk_p = next(e for e in stab_p if e.get("type") == "check.resolved")
    assert "ability_check_bonus" not in chk_p
    assert chk_p["total"] == 9
    assert chk_p["success"] is False


def test_stone_passive_perception_and_wild_shape_filter(runtime, bundle) -> None:
    from src.rulesets.dnd2024.checks import settle_ability_check

    base_sheet = _reconciled(runtime, bundle, "curious_arcanist")
    base_passive = int(base_sheet["ruleset_character"]["derived"]["passive_perception"])
    attuned_sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),), attuned=(STONE,),
    )
    assert attuned_sheet["ruleset_character"]["derived"]["passive_perception"] == base_passive + 1

    # 取消同调后协调器必须把被动察觉降回原值（覆盖幂等比较分支）
    attuned_sheet["ruleset_character"]["attunement"] = {"refs": []}
    summary = Dnd2024CharacterStateReconciler(bundle).reconcile(
        attuned_sheet, frozenset({"equipment"}),
    )
    assert summary is not None
    assert attuned_sheet["ruleset_character"]["derived"]["passive_perception"] == base_passive

    # Wild Shape 合并/掉落装备时 checks._worn_check_bonus 不得再吃幸运石
    ws_sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),), attuned=(STONE,),
    )
    canonical = ws_sheet["ruleset_character"]
    assert settle_ability_check(
        canonical, {"ability": "wis", "dc": 10}, SequenceRng([10]), bundle=bundle,
    )["ability_check_bonus"] == 1

    for mode in ("merge", "drop"):
        canonical["forms"] = {
            "active": {
                "form_ref": "monster:wolf", "effect_id": "wild_shape",
                "equipment_modes": {STONE: mode},
            },
        }
        res = settle_ability_check(
            canonical, {"ability": "wis", "dc": 10}, SequenceRng([10]), bundle=bundle,
        )
        assert "ability_check_bonus" not in res

    canonical["forms"]["active"]["equipment_modes"] = {STONE: "wear"}
    res_wear = settle_ability_check(
        canonical, {"ability": "wis", "dc": 10}, SequenceRng([10]), bundle=bundle,
    )
    assert res_wear["ability_check_bonus"] == 1


def test_recent_combat_events_projects_it27a_audit_fields(runtime, bundle) -> None:
    sheet = _reconciled(
        runtime, bundle, "curious_arcanist", equipment=(_equip(STONE),), attuned=(STONE,),
    )
    _engine, instance = _combat(runtime, bundle, sheet)
    ruleset_runtime.event_ledger(instance).append({"events": [{
        "type": "check.resolved", "kind": "spell_attack", "actor_id": PLAYER,
        "target_id": GOBLIN, "natural": 12, "modifier": 5, "total": 17,
        "target": 12, "success": True, "ability_check_bonus": 1,
        "cover_ignored": "half", "cover_ignored_by": WANDS[0],
    }]})
    feed = Dnd2024Runtime._recent_combat_events(instance)
    evt = next(e for e in reversed(feed) if e.get("kind") == "spell_attack")
    assert evt["ability_check_bonus"] == 1
    assert evt["cover_ignored"] == "half"
    assert evt["cover_ignored_by"] == WANDS[0]
