"""IT-21：矮人两件套 —— Belt of Dwarvenkind（#20）与 Dwarven Thrower（#67）。

本片补上 I0 遗留的「矮人两件套」。两个新物品都落在 ``guided``：
- ``belt_of_dwarvenkind``：新增 ``worn.mode = "ability_bonus"``（体质 +2 上限 20），
  余下语言、游说优势、黑暗视觉、毒素抗性与中毒豁免优势由玩家手工处理；
- ``dwarven_thrower``：以 ``base_weapon: warhammer`` 继承武器档案并补投掷
  20/60 尺，持握 +3 攻击/伤害走 ``this_weapon``，同调前置为「矮人或已同调
  矮人腰带者」；远程命中额外力场伤害与回手起初为 guided（IT-23 起远程
  额外力场伤害改为自动，guided_choice 只剩回手）。

用例覆盖：原始数据与双语 locale、计数分层与武器目录、档案继承与投掷射程、
`ability_bonus` 加载期形状校验/聚合/战斗与派生视图、同调前置的物种或腰带
分支，以及战斗攻击的 +3 加值与伤害。
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from src.rulesets.dnd2024.character.attunement import (
    apply_short_rest_attunement,
    attuned_refs,
    attunement_requirement_text,
    character_meets_attunement_requirement,
    normalise_attunement_requirement,
)
from src.rulesets.dnd2024.character.primitives import ability_modifier
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.features.equipment import Dnd2024EquipmentCatalog
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.worn import effective_abilities, worn_effects
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_magic_items_it20 import (  # noqa: E402
    SequenceRng,
    _attack_events,
    _combat_with,
)

BELT = "item:belt_of_dwarvenkind"
THROWER = "item:dwarven_thrower"
PLAYER = "player:gm"

_ITEMS_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "content" / "items"
)
_LOCALES_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "locales"
)

_BELT_GUIDED = (
    "player: track Dwarvish, Persuasion Advantage against dwarves and "
    "duergar, the daily beard, and the non-dwarf benefits (Darkvision, "
    "Poison Resistance, Poisoned save Advantage) by hand"
)
_THROWER_GUIDED = (
    "player: track the return to hand after the attack by hand"
)

#: 完整 worn payload 键序（第 17 键 ``ability_bonus`` 落在 ``set_ability`` 后）。
_PAYLOAD_KEYS = [
    "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
    "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
    "advantage", "weapon_attack_bonus", "weapon_damage_bonus",
    "weapon_proficiency", "speed_grants", "difficult_terrain_immune",
    "speed_reduction_immune", "weapon_riders", "ability_check_bonus", "ignore_cover",
    "disadvantage", "skill_bonus", "darkvision",
    "critical_defense",
]


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads(
        (_ITEMS_DIR / f"{item_id}.json").read_text(encoding="utf-8"),
    )


def _raw_locale(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads(
        (_LOCALES_DIR / locale / "items" / f"{item_id}.json").read_text(
            encoding="utf-8",
        ),
    )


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
        return [self._patches.get(str(row.get("id") or ""), row) for row in rows]

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _patched_belt(bundle, rows: list[dict[str, Any]]) -> Any:
    item = deepcopy(bundle.get("item", "belt_of_dwarvenkind"))
    item["worn"] = rows
    return _PatchedItems(bundle, {"belt_of_dwarvenkind": item})


# --------------------------------------------------------------------------
# 1. 数据、计数与本地化
# --------------------------------------------------------------------------

def test_dwarven_pair_raw_items_declare_expected_fields() -> None:
    assert _raw_item("belt_of_dwarvenkind") == {
        "schema_version": 1,
        "kind": "item",
        "id": "belt_of_dwarvenkind",
        "source_ref": "dmg-2024:treasure:belt-of-dwarvenkind",
        "srd_scope": "srd-5.2.1:p213:magic-item:20",
        "automation_level": "guided",
        "guided_choice": _BELT_GUIDED,
        "item_type": "wondrous",
        "worn": [
            {"mode": "ability_bonus", "ability": "con", "value": 2, "maximum": 20},
        ],
        "rarity": "rare",
        "requires_attunement": True,
    }
    assert _raw_item("dwarven_thrower") == {
        "schema_version": 1,
        "kind": "item",
        "id": "dwarven_thrower",
        "source_ref": "dmg-2024:treasure:dwarven-thrower",
        "srd_scope": "srd-5.2.1:p219:magic-item:67",
        "automation_level": "guided",
        "guided_choice": _THROWER_GUIDED,
        "item_type": "weapon",
        "damage": "1d8",
        "worn": [
            {"mode": "attack_bonus", "value": 3, "applies_to": "this_weapon"},
            {"mode": "damage_bonus", "value": 3, "applies_to": "this_weapon"},
        ],
        "weapon_riders": [
            {
                "on": "hit",
                "dice": "1d8",
                "damage_type": "force",
                "attack_kinds": ["ranged_weapon"],
                "except_creature_types": ["giant"],
            },
            {
                "on": "hit",
                "dice": "2d8",
                "damage_type": "force",
                "attack_kinds": ["ranged_weapon"],
                "vs_creature_types": ["giant"],
            },
        ],
        "rarity": "very_rare",
        "requires_attunement": True,
        "attunement_requirement": {
            "any_of": [
                {"kind": "species", "id": "dwarf"},
                {"kind": "attuned_to", "ref": "item:belt_of_dwarvenkind"},
            ],
        },
    }


def test_dwarven_pair_lands_as_two_guided_magic_items(runtime, bundle) -> None:
    validate_item_declarations(bundle)
    validate_item_declarations(runtime.load_bundle("zh-CN"))
    items = list(bundle.list("item"))
    magic = [item for item in items if item["rarity"] != "none"]
    tiers: dict[str, int] = {}
    for item in items:
        tier = item["automation_level"]
        tiers[tier] = tiers.get(tier, 0) + 1

    assert len(items) == 372
    assert len(magic) == 257
    assert tiers == {"deterministic": 174, "guided": 94, "reference": 104}
    scoped = [
        item for item in items
        if str(item.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    assert len(scoped) == 257
    covered = {
        int(item["srd_scope"].rsplit(":", 1)[1])
        for item in items
        if ":magic-item:" in str(item.get("srd_scope") or "")
    }
    assert {20, 67} <= covered

    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    assert len(catalog.weapons) == 68
    assert "dwarven_thrower" in catalog.weapons


def test_dwarven_pair_locales_are_bilingual_and_narrow_the_manual_part(
    runtime,
) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    expectations = [
        (
            "belt_of_dwarvenkind", "Belt of Dwarvenkind", "矮人腰带",
            "Constitution increases by 2, to a maximum of 20",
            "体质提升 2，至多提升至 20",
        ),
        (
            "dwarven_thrower", "Dwarven Thrower", "矮人飞锤",
            "normal range of 20 feet and a long range of 60 feet",
            "常规射程 20 尺、最大射程 60 尺",
        ),
    ]
    for item_id, en_name, zh_name, en_clause, zh_clause in expectations:
        en_item = en.get("item", item_id)
        zh_item = zh.get("item", item_id)
        assert en_item["name"] == en_name
        assert zh_item["name"] == zh_name
        assert en_item["guided_choice"] == _raw_item(item_id)["guided_choice"]
        assert en_item["guided_choice"] == en_item["guided_choice"].strip()
        assert zh_item["guided_choice"].startswith("玩家：")
        assert zh_item["guided_choice"] != en_item["guided_choice"]
        assert en_item["automation_level"] == zh_item["automation_level"] == "guided"
        assert en_item["rarity"] == zh_item["rarity"]
        for locale in ("en", "zh-CN"):
            fields = _raw_locale(locale, item_id)["fields"]
            assert set(fields) == {"name", "guided_choice", "description"}
        en_description = _raw_locale("en", item_id)["fields"]["description"]
        zh_description = _raw_locale("zh-CN", item_id)["fields"]["description"]
        assert en_description.startswith(f"{en_name}: ")
        assert zh_description.startswith(f"{zh_name}：")
        assert en_clause in en_description
        assert zh_clause in zh_description
        assert "handled by hand" in en_description
        assert "需手工处理" in zh_description

    belt_zh = zh.get("item", "belt_of_dwarvenkind")["description"]
    assert "黑暗视觉" in belt_zh
    assert "毒素伤害的抗性" in belt_zh
    thrower_zh = zh.get("item", "dwarven_thrower")["description"]
    assert "1d8 点力场伤害" in thrower_zh
    assert "已同调矮人腰带者" in thrower_zh
    assert "轻型" not in belt_zh  # 原文没有轻型词条，旧文案偏差不再带回


# --------------------------------------------------------------------------
# 2. 武器档案继承与持握加值
# --------------------------------------------------------------------------

def test_dwarven_thrower_inherits_warhammer_and_adds_thrown_range(bundle) -> None:
    raw = bundle.get("combat_catalog", "srd_combat_core")["weapons"]
    assert raw["dwarven_thrower"] == {
        "base_weapon": "warhammer", "thrown_range": 20, "long_range": 60,
    }
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    expected = {
        **catalog.weapons["warhammer"],
        "base_weapon": "warhammer", "thrown_range": 20, "long_range": 60,
    }
    assert catalog.weapons["dwarven_thrower"] == expected
    assert expected["damage"] == "1d8"
    assert expected["damage_type"] == "bludgeoning"
    assert expected["mastery"] == "push"
    assert expected["damage_two_handed"] == "1d10"
    assert expected["two_handed"] is False
    assert Dnd2024EquipmentCatalog.from_bundle(bundle).weapons[
        "dwarven_thrower"
    ] == expected


def test_dwarven_thrower_gives_this_weapon_plus_three_only_when_attuned(
    bundle,
) -> None:
    attuned = worn_effects(
        {"equipment_refs": [THROWER], "attuned_refs": [THROWER]}, bundle,
    )
    assert attuned.attack_bonus == {THROWER: 3}
    assert attuned.damage_bonus == {THROWER: 3}
    assert attuned.ability_bonus == {}
    assert attuned.as_payload()["attack_bonus"] == {THROWER: 3}
    assert attuned.as_payload()["damage_bonus"] == {THROWER: 3}

    unattuned = worn_effects({"equipment_refs": [THROWER]}, bundle)
    assert unattuned.attack_bonus == {} and unattuned.damage_bonus == {}
    assert worn_effects(
        {"equipment_refs": [], "attuned_refs": [THROWER]}, bundle,
    ).attack_bonus == {}


# --------------------------------------------------------------------------
# 3. ability_bonus：闭集校验、聚合与上限
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("rows", "match"),
    [
        (
            [{"mode": "ability_bonus", "ability": "con", "value": 2}],
            "worn.maximum must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "con", "value": 0, "maximum": 20}],
            "worn.value must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "con", "value": 31, "maximum": 20}],
            "worn.value must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "con", "value": True, "maximum": 20}],
            "worn.value must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "con", "value": "2", "maximum": 20}],
            "worn.value must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "con", "maximum": 20}],
            "worn.value must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "con", "value": 2, "maximum": 0}],
            "worn.maximum must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "con", "value": 2, "maximum": 31}],
            "worn.maximum must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "con", "value": 2, "maximum": True}],
            "worn.maximum must be an integer between 1 and 30",
        ),
        (
            [{"mode": "ability_bonus", "ability": "luck", "value": 2, "maximum": 20}],
            "unknown ability: 'luck'",
        ),
        (
            [{"mode": "ability_bonus", "value": 2, "maximum": 20}],
            "unknown ability: None",
        ),
        (
            [{
                "mode": "ability_bonus", "ability": "con",
                "value": 2, "maximum": 20, "score": 21,
            }],
            "unknown worn field: score",
        ),
        (
            [
                {"mode": "ability_bonus", "ability": "con", "value": 2, "maximum": 20},
                {"mode": "ability_bonus", "ability": "con", "value": 1, "maximum": 25},
            ],
            "duplicate worn mode: ability_bonus con",
        ),
    ],
)
def test_malformed_ability_bonus_rows_fail_closed_at_load(
    bundle, rows, match: str,
) -> None:
    patched = _patched_belt(bundle, rows)

    with pytest.raises(ItemActivationError, match=match):
        validate_item_declarations(patched)


@pytest.mark.parametrize(
    ("base", "expected"), [(10, 12), (18, 20), (19, 20), (20, 20), (22, 22)],
)
def test_effective_abilities_adds_bonus_capped_and_never_lowers(
    base: int, expected: int,
) -> None:
    merged = effective_abilities(
        {"con": base, "str": 10},
        None,
        {"con": {"value": 2, "maximum": 20}},
    )

    assert merged == {"con": expected, "str": 10}


def test_effective_abilities_skips_malformed_ability_bonus_payloads() -> None:
    bad_payloads = [
        {"con": {"value": 0, "maximum": 20}},
        {"con": {"value": 2}},
        {"con": {"value": 2, "maximum": 31}},
        {"con": {"value": True, "maximum": 20}},
        {"luck": {"value": 2, "maximum": 20}},
        {"con": "plus two"},
    ]
    for payload in bad_payloads:
        assert effective_abilities({"con": 10}, None, payload) == {"con": 10}


def test_belt_projects_capped_constitution_bonus_only_when_attuned(bundle) -> None:
    effects = worn_effects(
        {"equipment_refs": [BELT], "attuned_refs": [BELT]}, bundle,
    )
    assert effects.ability_bonus == {"con": [{"value": 2, "maximum": 20}]}
    payload = effects.as_payload()
    assert list(payload) == _PAYLOAD_KEYS
    assert payload["ability_bonus"] == {"con": [{"value": 2, "maximum": 20}]}
    assert payload["set_ability"] == {}

    assert worn_effects({"equipment_refs": [BELT]}, bundle).ability_bonus == {}
    assert worn_effects(
        {"equipment_refs": [], "attuned_refs": [BELT]}, bundle,
    ).ability_bonus == {}


def test_distinct_ability_bonuses_coexist_and_same_ability_keeps_candidates(
    bundle,
) -> None:
    patched = _patched_belt(bundle, [
        {"mode": "ability_bonus", "ability": "con", "value": 2, "maximum": 20},
        {"mode": "ability_bonus", "ability": "str", "value": 1, "maximum": 20},
    ])
    validate_item_declarations(patched)
    effects = worn_effects(
        {"equipment_refs": [BELT], "attuned_refs": [BELT]}, patched,
    )
    assert effects.ability_bonus == {
        "con": [{"value": 2, "maximum": 20}],
        "str": [{"value": 1, "maximum": 20}],
    }

    other = deepcopy(bundle.get("item", "ring_of_protection"))
    other["worn"] = [
        {"mode": "ability_bonus", "ability": "con", "value": 1, "maximum": 25},
    ]
    two_items = _PatchedItems(bundle, {"ring_of_protection": other})
    for order in ([BELT, "item:ring_of_protection"], ["item:ring_of_protection", BELT]):
        combined = worn_effects(
            {"equipment_refs": order, "attuned_refs": order}, two_items,
        )
        candidates = combined.ability_bonus["con"]
        assert sorted(
            (row["value"], row["maximum"]) for row in candidates
        ) == [(1, 25), (2, 20)], "candidates must not depend on equipment order"
        # CON 20 时 `{2,20}` 只给到 20，`{1,25}` 给到 21：按元组选"更大加值"
        # 会丢掉真正有效的后一条。
        assert effective_abilities(
            {"con": 20}, None, combined.ability_bonus,
        ) == {"con": 21}
        assert effective_abilities(
            {"con": 18}, None, combined.ability_bonus,
        ) == {"con": 20}


def test_same_value_different_maximum_breaks_ties_by_current_score(bundle) -> None:
    patched = _patched_belt(bundle, [
        {"mode": "ability_bonus", "ability": "con", "value": 2, "maximum": 20},
    ])
    validate_item_declarations(patched)
    other = deepcopy(bundle.get("item", "ring_of_protection"))
    other["worn"] = [
        {"mode": "ability_bonus", "ability": "con", "value": 2, "maximum": 22},
    ]
    two_items = _PatchedItems(bundle, {"ring_of_protection": other})
    for order in ([BELT, "item:ring_of_protection"], ["item:ring_of_protection", BELT]):
        combined = worn_effects(
            {"equipment_refs": order, "attuned_refs": order}, two_items,
        )
        assert effective_abilities(
            {"con": 20}, None, combined.ability_bonus,
        ) == {"con": 22}
        assert effective_abilities(
            {"con": 18}, None, combined.ability_bonus,
        ) == {"con": 20}


def test_set_ability_runs_before_ability_bonus() -> None:
    """Order is fixed: ``set_ability`` replaces the base, then the capped bonus adds.

    If the bonus ran first, CON 10 + 2 = 12 and the gauntlets' "becomes 18"
    would win the max and lose the +2; the declared order gives 18 + 2 -> 20.
    """

    merged = effective_abilities(
        {"con": 10},
        {"con": 18},
        {"con": [{"value": 2, "maximum": 20}]},
    )
    assert merged == {"con": 20}
    # 上限仍封顶：18 + 2 夹在 19 上限时是 19，而不是 20 或 18。
    assert effective_abilities(
        {"con": 10},
        {"con": 18},
        {"con": [{"value": 2, "maximum": 19}]},
    ) == {"con": 19}


# --------------------------------------------------------------------------
# 4. 视图与派生：战斗读取上限后的属性，对账走同一份结果
# --------------------------------------------------------------------------

def _combat_view(runtime, equipment=(), attuned=()):
    from test_dnd2024_worn_defense import _combat_instance, _equip, _view

    engine, instance = _combat_instance(
        runtime, [_equip(ref) for ref in equipment], attuned=tuple(attuned),
    )
    return _view(engine, instance)


def _sheet(runtime, *, equipment=(), attuned=()) -> tuple[dict, dict]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Dwarven Hero"},
    )
    character = sheet["ruleset_character"]
    feats = character["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [dict(row) for row in equipment]
    sheet["inventory"] = []
    character["attunement"] = {"refs": list(attuned)}
    return sheet, character


def test_combat_view_and_derived_sheet_apply_belt_con_bonus(runtime) -> None:
    bare_view = _combat_view(runtime)
    belt_view = _combat_view(runtime, [BELT], [BELT])
    base_con = bare_view["abilities"]["con"]
    assert belt_view["abilities"]["con"] == min(base_con + 2, 20)
    assert belt_view["worn"]["ability_bonus"] == {
        "con": [{"value": 2, "maximum": 20}],
    }
    unattuned = _combat_view(runtime, [BELT], [])
    assert unattuned["worn"]["ability_bonus"] == {}
    assert unattuned["abilities"]["con"] == base_con

    bundle = runtime.load_bundle("en")
    belt_equipment = [{"name": "belt_of_dwarvenkind", "item_ref": BELT}]
    bare_sheet, bare_character = _sheet(runtime)
    Dnd2024CharacterStateReconciler(bundle).reconcile(
        bare_sheet, frozenset({"equipment"}),
    )
    belt_sheet, belt_character = _sheet(
        runtime, equipment=belt_equipment, attuned=(BELT,),
    )
    Dnd2024CharacterStateReconciler(bundle).reconcile(
        belt_sheet, frozenset({"equipment"}),
    )
    canonical_con = bare_character["abilities"]["con"]
    expected_delta = (
        ability_modifier(min(canonical_con + 2, 20))
        - ability_modifier(canonical_con)
    )
    assert belt_character["abilities"]["con"] == canonical_con
    assert (
        belt_character["derived"]["saving_throws"]["con"]
        == bare_character["derived"]["saving_throws"]["con"] + expected_delta
    )


# --------------------------------------------------------------------------
# 5. 同调前置：矮人或已同调矮人腰带，以及文本投影
# --------------------------------------------------------------------------

def test_dwarven_thrower_attunement_requirement_accepts_dwarf_or_belt_bearer(
    runtime,
) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    requirement = normalise_attunement_requirement(
        en.get("item", "dwarven_thrower"),
    )
    assert requirement == {
        "any_of": [
            {"kind": "species", "id": "dwarf"},
            {"kind": "attuned_to", "ref": "item:belt_of_dwarvenkind"},
        ],
    }

    def canonical(species: str, attuned: tuple[str, ...] = ()) -> dict[str, Any]:
        return {
            "identity": {"species_ref": f"species:{species}"},
            "attunement": {"refs": list(attuned)},
        }

    assert character_meets_attunement_requirement(
        canonical("dwarf"), en, requirement,
    ) is True
    assert character_meets_attunement_requirement(
        canonical("human", (BELT,)), en, requirement,
    ) is True
    assert character_meets_attunement_requirement(
        canonical("human"), en, requirement,
    ) is False
    assert character_meets_attunement_requirement(
        canonical("human", ("item:longsword_plus_1",)), en, requirement,
    ) is False
    assert attunement_requirement_text(en, requirement) == (
        "Requires attunement by a Dwarf or a creature attuned to "
        "Belt of Dwarvenkind"
    )
    assert attunement_requirement_text(zh, requirement) == (
        "需由矮人或已同调矮人腰带的生物同调"
    )


def test_unbinding_belt_cascades_to_thrower_for_non_dwarf(runtime) -> None:
    sheet, character = _sheet(runtime, equipment=[
        {"name": "belt_of_dwarvenkind", "item_ref": BELT},
        {"name": "dwarven_thrower", "item_ref": THROWER},
    ])
    character["attunement"] = {"refs": [BELT, THROWER]}

    result = runtime.complete_rest(
        None, sheet, "short", {}, attunement={"unattune": BELT},
    )

    events = result["events"]
    assert [event["type"] for event in events] == [
        "unattune_item", "unattune_item",
    ]
    assert events[0]["item_ref"] == BELT and events[0]["reason"] == "manual"
    assert events[1]["item_ref"] == THROWER
    assert events[1]["reason"] == "requirement_unmet"
    assert attuned_refs(result["character"]["ruleset_character"]) == set()


def test_dwarf_keeps_thrower_after_unbinding_belt(runtime) -> None:
    bundle = runtime.load_bundle("en")
    canonical: dict[str, Any] = {
        "identity": {"species_ref": "species:dwarf"},
        "attunement": {"refs": [BELT, THROWER]},
    }

    events = apply_short_rest_attunement(
        canonical, None, {"unattune": BELT}, bundle, None,
    )

    assert events == [{
        "type": "unattune_item", "item_ref": BELT,
        "instance_id": "", "reason": "manual",
    }]
    assert attuned_refs(canonical) == {THROWER}


# --------------------------------------------------------------------------
# 6. 战斗攻击：+3 加值与投掷射程不利
# --------------------------------------------------------------------------

def _hit_check(resolved: dict[str, Any]) -> dict[str, Any]:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "check.resolved" and event.get("kind") == "attack"
    )


def _hp_event(resolved: dict[str, Any]) -> dict[str, Any]:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
    )


def test_dwarven_thrower_attack_adds_plus_three_and_uses_thrown_range(
    runtime,
) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(runtime.load_bundle("en"))
    profile = catalog.weapons["dwarven_thrower"]
    engine, instance = _combat_with(
        runtime, THROWER, distance=15, abilities={"str": 18},
    )
    assert engine.attack_range_disadvantage(profile, 15) is False
    assert engine.attack_range_disadvantage(profile, 25) is True

    resolved = _attack_events(
        engine, instance, THROWER, SequenceRng([15, 4, 5]),
    )
    assert _hit_check(resolved)["modifier"] == 9  # 力量 +4、熟练 +2、武器 +3
    hit = _hp_event(resolved)
    assert hit["amount"] == 11  # 1d8(4) + 力量 4 + 武器 3
    assert hit["damage_type"] == "bludgeoning"
    # IT-23 起远程命中的额外 1d8 力场伤害自动结算。
    riders = [
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed"
        and event.get("feature_id") == "weapon_rider"
    ]
    assert len(riders) == 1
    assert riders[0]["amount"] == 5
    assert riders[0]["damage_type"] == "force"
