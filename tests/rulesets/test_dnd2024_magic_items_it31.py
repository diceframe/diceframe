"""IT-31：方案 D 穿戴检定 / 黑暗视觉 / 条件豁免优势小轴批。

三件物品均为完整 deterministic（无 guided_choice）：
* Gloves of Thievery（#90，新落盘）：`worn` 新 mode `skill_bonus`
  （`skill: sleight_of_hand, value: 5`），战斗 `_skill_check_events` 与非战斗
  `settle_ability_check` 唯一入口按 `skill` 读取。
* Goggles of Night（#91，新落盘）：`worn` 新 mode `darkvision`（`range_ft: 60`），
  经 `apply_worn_darkvision_senses` 合并进 actor view `senses`（有基础黑暗视觉则
  在其射程上加），由 `effective_obscurement` / `attack_mode` 真实消费。
* Periapt of Health（#136，guided 转 det）：`worn.advantage` 新作用域
  `save_condition:poisoned`，在 `_saving_throw_sources` 经 `save_purpose_conditions`
  同时覆盖「避免施加中毒」与「重复豁免结束中毒」。
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat.item_save_effects import item_save_effect_events
from src.rulesets.dnd2024.combat.obscurement import sense_map
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    VALUE_MODES,
    WORN_MODE_KEYS,
    WORN_MODES,
    WornEffects,
    advantage_save_condition_id,
    apply_worn_darkvision_senses,
    is_advantage_scope,
    worn_ability_check_bonus,
    worn_effects,
    worn_save_advantage_sources,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from dnd2024_monk_common import SequenceRng, monk_instance
from test_dnd2024_channel_control import _inject
from test_dnd2024_magic_items_i0b import I0B_IDS
from test_dnd2024_magic_items_it12 import goblin
from test_dnd2024_magic_items_it27a import _reconciled

GLOVES_ID = "gloves_of_thievery"
GLOVES = f"item:{GLOVES_ID}"
GOGGLES_ID = "goggles_of_night"
GOGGLES = f"item:{GOGGLES_ID}"
PERIAPT_ID = "periapt_of_health"
PERIAPT = f"item:{PERIAPT_ID}"
STONE = "item:stone_of_good_luck"
PLAYER = "player:gm"
GOBLIN = "enemy:goblin-1"

PREV_20_KEYS = [
    "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
    "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
    "advantage", "weapon_attack_bonus", "weapon_damage_bonus",
    "weapon_proficiency", "speed_grants", "difficult_terrain_immune",
    "speed_reduction_immune", "weapon_riders", "ability_check_bonus",
    "ignore_cover", "disadvantage",
]

_ITEM_DIR = Path(__file__).resolve().parents[2] / "templates" / "rulesets" / "dnd2024_srd"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads(
        (_ITEM_DIR / "content" / "items" / f"{item_id}.json").read_text(encoding="utf-8")
    )


def _locale_fields(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads(
        (
            _ITEM_DIR / "locales" / locale / "items" / f"{item_id}.json"
        ).read_text(encoding="utf-8")
    )["fields"]


def _version(instance: Any) -> int:
    return int(ruleset_runtime.state(instance).get("version", 0) or 0)


def _equip(ref: str, bundle: Any) -> dict[str, Any]:
    item = bundle.get("item", ref.removeprefix("item:"))
    kind = str(item["item_type"]) if isinstance(item, dict) else "wondrous"
    return {"name": ref, "item_ref": ref, "type": kind, "qty": 1}


def _start_combat(
    runtime: Dnd2024Runtime, bundle: Any, sheet: dict[str, Any], *,
    position: int = 30, init_values: list[int] | None = None,
) -> tuple[Any, Any]:
    engine, instance = monk_instance(runtime, sheet)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-it31", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=position, hp=80)],
    }, SequenceRng(init_values or [20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _gloves_combat(runtime, bundle, *, equipment: tuple[dict[str, Any], ...] | None = None):
    eq = (_equip(GLOVES, bundle),) if equipment is None else equipment
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=eq, attuned=())
    return _start_combat(runtime, bundle, sheet)


def _perceive_like_skill_intent(instance: Any, tag: str, **overrides: Any) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": f"it31-chk-{tag}", "type": "ability_check",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": PLAYER, "skill": "sleight_of_hand", "dc": 14,
        "check_cost": "none",
    }
    intent.update(overrides)
    return intent


class _StubBundle:
    """Minimal item table for runtime fail-closed aggregation checks."""

    def __init__(self, items: dict[str, dict[str, Any]]) -> None:
        self._items = items

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item":
            return self._items.get(entity_id)
        return None


# ---------------------------------------------------------------------------
# A. 词表、键序、计数、数据与本地化
# ---------------------------------------------------------------------------


def test_vocabulary_and_payload_tail_keys() -> None:
    assert {"skill_bonus", "darkvision"} <= WORN_MODES
    assert WORN_MODE_KEYS["skill_bonus"] == frozenset({"mode", "skill", "value"})
    assert WORN_MODE_KEYS["darkvision"] == frozenset({"mode", "range_ft"})
    assert "skill_bonus" not in VALUE_MODES
    assert "darkvision" not in VALUE_MODES
    payload = WornEffects().as_payload()
    assert list(payload)[:20] == PREV_20_KEYS
    assert list(payload)[20:] == ["skill_bonus", "darkvision", "critical_defense"]
    assert payload["skill_bonus"] == {}
    assert payload["darkvision"] == []


def test_counts_and_srd_coverage_after_it31(bundle) -> None:
    validate_item_declarations(bundle)
    items = list(bundle.list("item"))
    magic = [i for i in items if i.get("rarity") != "none"]
    scoped = [
        i for i in items
        if str(i.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    assert len(items) == 375
    assert len(magic) == 260
    assert len(scoped) == 260
    tiers: dict[str, int] = {}
    for item in items:
        tier = str(item["automation_level"])
        tiers[tier] = tiers.get(tier, 0) + 1
    assert tiers == {"deterministic": 177, "guided": 94, "reference": 104}
    assert len(I0B_IDS) == 87
    assert {GLOVES_ID, GOGGLES_ID, PERIAPT_ID}.isdisjoint(set(I0B_IDS))
    covered = {
        int(str(i["srd_scope"]).rsplit(":", 1)[1])
        for i in items if ":magic-item:" in str(i.get("srd_scope") or "")
    }
    assert len(covered) == 199
    assert {90, 91, 136} <= covered


@pytest.mark.parametrize(
    ("item_id", "srd_scope", "rarity", "attunement", "worn"),
    [
        (
            GLOVES_ID, "srd-5.2.1:p224:magic-item:90", "uncommon", False,
            [{"mode": "skill_bonus", "skill": "sleight_of_hand", "value": 5}],
        ),
        (
            GOGGLES_ID, "srd-5.2.1:p224:magic-item:91", "uncommon", False,
            [{"mode": "darkvision", "range_ft": 60}],
        ),
        (
            PERIAPT_ID, "srd-5.2.1:p234:magic-item:136", "uncommon", True,
            [{"mode": "advantage", "scope": "save_condition:poisoned"}],
        ),
    ],
)
def test_item_data_and_bilingual_locale(
    bundle, item_id, srd_scope, rarity, attunement, worn,
) -> None:
    raw = _raw_item(item_id)
    assert raw["automation_level"] == "deterministic"
    assert "guided_choice" not in raw
    assert raw["srd_scope"] == srd_scope
    assert raw["rarity"] == rarity
    assert raw["item_type"] == "wondrous"
    assert raw["requires_attunement"] is attunement
    assert raw["worn"] == worn

    loaded = bundle.get("item", item_id)
    zh_loaded = Dnd2024Runtime().load_bundle("zh-CN").get("item", item_id)
    assert loaded["worn"] == worn
    assert loaded["automation_level"] == "deterministic"
    en_loc = _locale_fields("en", item_id)
    zh_loc = _locale_fields("zh-CN", item_id)
    assert "guided_choice" not in en_loc and "guided_choice" not in zh_loc
    assert "guided_choice" not in loaded
    assert loaded["name"] == en_loc["name"] == raw.get("name", loaded["name"])
    assert zh_loaded["name"] == zh_loc["name"] != en_loc["name"]
    assert en_loc["description"] and zh_loc["description"]
    assert zh_loc["description"] != en_loc["description"]
    assert "by hand" not in en_loc["description"]
    assert "手工" not in zh_loc["description"]


def test_periapt_keeps_healing_charge_and_recharge(bundle) -> None:
    item = bundle.get("item", PERIAPT_ID)
    assert item["activation"]["effect"] == {"mode": "healing", "healing": "2d4+2"}
    assert item["activation"]["cost"] == "action"
    assert item["activation"]["charge_cost"] == 1
    assert item["charges"] == {"max": 1}
    assert item["recharge"] == {"on": "dawn", "amount": 1}


# ---------------------------------------------------------------------------
# B. skill_bonus 声明校验与运行期 fail closed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [1, 5, 10])
def test_skill_bonus_valid_values_and_multiple_skills(value: int) -> None:
    rows = [
        {"mode": "skill_bonus", "skill": "sleight_of_hand", "value": value},
        {"mode": "skill_bonus", "skill": "stealth", "value": 2},
    ]
    validate_worn_declaration(
        {"item_type": "wondrous", "worn": rows},
        skill_ids={"sleight_of_hand", "stealth"},
    )


@pytest.mark.parametrize(
    "value", [0, -1, 11, 100, True, False, 1.5, "5", None],
)
def test_skill_bonus_rejects_bad_values(value: Any) -> None:
    with pytest.raises(ItemActivationError, match="skill_bonus value"):
        validate_worn_declaration({
            "item_type": "wondrous",
            "worn": [{"mode": "skill_bonus", "skill": "sleight_of_hand", "value": value}],
        })


def test_skill_bonus_rejects_missing_value_and_extra_keys() -> None:
    with pytest.raises(ItemActivationError, match="skill_bonus value"):
        validate_worn_declaration({
            "item_type": "wondrous",
            "worn": [{"mode": "skill_bonus", "skill": "sleight_of_hand"}],
        })
    with pytest.raises(ItemActivationError, match="unknown worn field"):
        validate_worn_declaration({
            "item_type": "wondrous",
            "worn": [{
                "mode": "skill_bonus", "skill": "sleight_of_hand", "value": 5,
                "applies_to": "this_weapon",
            }],
        })


@pytest.mark.parametrize("skill", ["", "Sleight", "bad skill", "1skill", 7, None])
def test_skill_bonus_rejects_malformed_skill_ids(skill: Any) -> None:
    with pytest.raises(ItemActivationError, match="skill_bonus skill"):
        validate_worn_declaration({
            "item_type": "wondrous",
            "worn": [{"mode": "skill_bonus", "skill": skill, "value": 5}],
        })


def test_skill_bonus_checks_catalog_and_duplicates() -> None:
    with pytest.raises(ItemActivationError, match="unknown skill"):
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [
                {"mode": "skill_bonus", "skill": "not_a_skill", "value": 5},
            ]},
            skill_ids={"sleight_of_hand"},
        )
    with pytest.raises(ItemActivationError, match="duplicate worn mode"):
        validate_worn_declaration({
            "item_type": "wondrous",
            "worn": [
                {"mode": "skill_bonus", "skill": "sleight_of_hand", "value": 5},
                {"mode": "skill_bonus", "skill": "sleight_of_hand", "value": 3},
            ],
        })


def test_skill_bonus_never_leaks_into_save_or_flat_ability_bonus() -> None:
    sb = _StubBundle({
        "g": {
            "id": "g", "item_type": "wondrous", "requires_attunement": False,
            "worn": [
                {"mode": "skill_bonus", "skill": "sleight_of_hand", "value": 5},
                {"mode": "skill_bonus", "skill": "stealth", "value": 99},
                {"mode": "skill_bonus", "skill": 7, "value": 3},
            ],
        },
    })
    eff = worn_effects({"equipment_refs": ["item:g"], "attuned_refs": []}, sb)
    assert eff.skill_bonus == {"sleight_of_hand": 5}
    assert eff.save_bonus == 0
    assert eff.ability_check_bonus == 0
    assert worn_ability_check_bonus({"worn": eff.as_payload()}) == 0
    assert worn_ability_check_bonus({"worn": eff.as_payload()}, skill="stealth") == 0
    # 未穿戴或穿戴未同调均需同调物品时整条跳过（共享 equipment 循环的同调门控）。
    sb_req = _StubBundle({
        "g": {
            "id": "g", "item_type": "wondrous", "requires_attunement": True,
            "worn": [{"mode": "skill_bonus", "skill": "sleight_of_hand", "value": 5}],
        },
    })
    unattuned = worn_effects(
        {"equipment_refs": ["item:g"], "attuned_refs": []}, sb_req,
    )
    assert unattuned.skill_bonus == {}


# ---------------------------------------------------------------------------
# C. skill_bonus 真实战斗与非战斗检定
# ---------------------------------------------------------------------------


def test_gloves_sleight_of_hand_check_via_real_intent(runtime, bundle) -> None:
    engine, instance = _gloves_combat(runtime, bundle)
    result = engine.resolve_intent(
        instance, _perceive_like_skill_intent(instance, "gloves-hit"),
        SequenceRng([5]),
    )
    assert result["ok"] is True, result
    check = next(e for e in result["event_batch"]["events"] if e.get("type") == "check.resolved")
    base_mod = int(
        instance.get_character_sheet("gm")["ruleset_character"]["proficiencies"]["skill_values"]["sleight_of_hand"]
    )
    assert check["rolls"] == [5] and check["natural"] == 5
    assert check["modifier"] == base_mod
    assert check["ability_check_bonus"] == 5
    assert check["total"] == 5 + base_mod + 5
    assert check["ability"] == "sleight_of_hand" and check["skill"] == "sleight_of_hand"
    assert "advantage_mode" not in check
    # IT-31 在键序中的位置与原 ability_check_bonus 完全一致（插在 success/roll_id 之后）。
    assert list(check)[-3:] == ["ability_check_bonus", "skill", "effective_ability"]


@pytest.mark.parametrize(
    ("overrides", "bonus_expected"),
    [
        ({"skill": "perception"}, 0),
        ({"skill": "stealth"}, 0),
        ({"ability": "dex", "skill": None}, 0),
    ],
)
def test_gloves_do_not_apply_to_other_skills_or_bare_ability(
    runtime, bundle, overrides, bonus_expected,
) -> None:
    engine, instance = _gloves_combat(runtime, bundle)
    intent = _perceive_like_skill_intent(instance, "other", **overrides)
    if intent.get("skill") is None:
        intent.pop("skill", None)
    result = engine.resolve_intent(instance, intent, SequenceRng([11]))
    assert result["ok"] is True, result
    check = next(e for e in result["event_batch"]["events"] if e.get("type") == "check.resolved")
    assert check["rolls"] == [11]
    assert check["total"] == 11 + check["modifier"]
    assert int(check.get("ability_check_bonus") or 0) == bonus_expected


def test_gloves_in_inventory_only_grant_nothing(runtime, bundle) -> None:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(), attuned=())
    sheet["inventory"] = [
        {"name": GLOVES, "item_ref": GLOVES, "type": "wondrous", "qty": 1},
    ]
    Dnd2024CharacterStateReconciler(bundle).reconcile(
        sheet, frozenset({"inventory", "equipment"}),
    )
    engine, instance = _start_combat(runtime, bundle, sheet)
    result = engine.resolve_intent(
        instance, _perceive_like_skill_intent(instance, "inv"), SequenceRng([10]),
    )
    assert result["ok"] is True, result
    check = next(e for e in result["event_batch"]["events"] if e.get("type") == "check.resolved")
    assert "ability_check_bonus" not in check
    assert check["total"] == 10 + check["modifier"]


@pytest.mark.parametrize(("natural", "delta_dc", "success"), [(10, 15, True), (10, 16, False)])
def test_gloves_dc_boundary_exact(runtime, bundle, natural, delta_dc, success) -> None:
    engine, instance = _gloves_combat(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    base_mod = int(
        instance.get_character_sheet("gm")["ruleset_character"]["proficiencies"]["skill_values"]["sleight_of_hand"]
    )
    dc = base_mod + delta_dc
    result = engine.resolve_intent(
        instance,
        _perceive_like_skill_intent(instance, f"dc-{delta_dc}", dc=dc),
        SequenceRng([natural]),
    )
    assert result["ok"] is True, result
    check = next(e for e in result["event_batch"]["events"] if e.get("type") == "check.resolved")
    assert check["success"] is success
    assert check["total"] == natural + base_mod + 5


def test_gloves_stack_with_flat_ability_check_bonus(runtime, bundle) -> None:
    # Stone of Good Luck 需同调；装备列表允许多条 accessory 共存。
    sheet = _reconciled(
        runtime, bundle, "stalwart_guardian",
        equipment=(_equip(GLOVES, bundle), _equip(STONE, bundle)),
        attuned=(STONE,),
    )
    engine, instance = _start_combat(runtime, bundle, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    _, sleight = engine._skill_check_events(
        instance, combat, view, SequenceRng([12]), skill="sleight_of_hand", dc=20,
        kind="skill_check", events=[],
    )
    _, perception = engine._skill_check_events(
        instance, combat, view, SequenceRng([12]), skill="perception", dc=20,
        kind="skill_check", events=[],
    )
    assert sleight is not None and perception is not None
    assert sleight["ability_check_bonus"] == 6
    assert sleight["total"] == 12 + sleight["modifier"] + 6
    assert perception["ability_check_bonus"] == 1
    assert perception["total"] == 12 + perception["modifier"] + 1


def test_gloves_non_combat_active_passive_and_manual_roll_service(runtime, bundle) -> None:
    from src.webui.services.manual_rolls import (
        ManualRollDependencies,
        ManualRollService,
    )

    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(_equip(GLOVES, bundle),))
    engine, instance = _start_combat(runtime, bundle, sheet)
    base_mod = int(
        sheet["ruleset_character"]["proficiencies"]["skill_values"]["sleight_of_hand"]
    )

    active = runtime.resolve_ability_check(
        instance, "gm", {"skill": "sleight_of_hand", "dc": base_mod + 15},
        rng=SequenceRng([10]),
    )
    assert active["natural"] == 10 and active["ability_check_bonus"] == 5
    assert active["total"] == base_mod + 15 and active["success"] is True
    assert list(active)[-1] == "ability_check_bonus"

    passive = runtime.resolve_ability_check(
        instance, "gm", {
            "skill": "sleight_of_hand", "dc": 10 + base_mod + 5, "passive": True,
        }, rng=SequenceRng([1]),
    )
    assert passive["passive"] is True and passive["rolls"] == []
    assert passive["ability_check_bonus"] == 5
    assert passive["total"] == 10 + base_mod + 5 and passive["success"] is True
    assert "ability_check_bonus" in list(passive)[list(passive).index("success"):]

    bare = runtime.resolve_ability_check(
        instance, "gm", {"ability": "dex", "dc": 12}, rng=SequenceRng([8]),
    )
    assert "ability_check_bonus" not in bare

    async def _save(_inst):
        return None

    service = ManualRollService(ManualRollDependencies(
        lambda key: tuple(key.split("/")), lambda _key: instance, _save, None,
        resolve_check=lambda inst, uid, check: runtime.resolve_ability_check(
            inst, uid, check, rng=SequenceRng([10]),
        ),
    ))
    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-it31-gloves", "run_id": instance.run_id,
        "purpose": "check", "target_uids": ["gm"],
        "check": {"skill": "sleight_of_hand", "dc": base_mod + 15},
    }))
    assert created["ok"] is True, created
    resolved = asyncio.run(service.resolve(
        "test/game", "gm", created["request"]["id"], {"run_id": instance.run_id},
    ))
    assert resolved["ok"] is True, resolved
    assert resolved["result"]["ability_check_bonus"] == 5
    assert resolved["result"]["total"] == base_mod + 15
    assert resolved["result"]["verdict"] == "success"
    assert engine is not None


# ---------------------------------------------------------------------------
# D. darkvision 校验、感官投影与真实黑暗视野/攻击
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("feet", [1, 60, 600])
def test_darkvision_valid_range(feet: int) -> None:
    validate_worn_declaration({
        "item_type": "wondrous", "worn": [{"mode": "darkvision", "range_ft": feet}],
    })


@pytest.mark.parametrize(
    "feet", [0, -10, 601, True, False, 60.5, "60", None],
)
def test_darkvision_rejects_bad_range(feet: Any) -> None:
    with pytest.raises(ItemActivationError, match="darkvision range_ft"):
        validate_worn_declaration({
            "item_type": "wondrous",
            "worn": [{"mode": "darkvision", "range_ft": feet}],
        })


def test_darkvision_rejects_duplicate_rows_and_runtime_fail_closed() -> None:
    with pytest.raises(ItemActivationError, match="duplicate worn mode"):
        validate_worn_declaration({
            "item_type": "wondrous",
            "worn": [
                {"mode": "darkvision", "range_ft": 60},
                {"mode": "darkvision", "range_ft": 120},
            ],
        })
    sb = _StubBundle({
        "g": {
            "id": "g", "item_type": "wondrous", "requires_attunement": False,
            "worn": [
                {"mode": "darkvision", "range_ft": 0},
                {"mode": "darkvision", "range_ft": True},
                {"mode": "darkvision", "range_ft": "60"},
                {"mode": "darkvision", "range_ft": 60},
            ],
        },
    })
    eff = worn_effects({"equipment_refs": ["item:g"]}, sb)
    assert eff.darkvision == [{"range_ft": 60, "source": "item:g"}]
    assert eff.save_bonus == 0


@pytest.mark.parametrize(
    ("preset", "base_range"),
    [("stalwart_guardian", 0), ("kindly_bulwark", 120), ("woodland_guide", 60)],
)
def test_goggles_darkvision_ranges_by_species(runtime, bundle, preset, base_range) -> None:
    plain_sheet = _reconciled(runtime, bundle, preset, equipment=())
    engine, instance = _start_combat(runtime, bundle, plain_sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    plain_senses = engine._actor_view(instance, combat, PLAYER)["senses"]
    assert sense_map(plain_senses).get("darkvision", 0) == base_range

    g_sheet = _reconciled(
        runtime, bundle, preset, equipment=(_equip(GOGGLES, bundle),),
    )
    engine2, inst2 = _start_combat(runtime, bundle, g_sheet)
    combat2 = ruleset_runtime.state(inst2)["combat"]
    senses = engine2._actor_view(inst2, combat2, PLAYER)["senses"]
    assert sense_map(senses).get("darkvision", 0) == base_range + 60
    row = next(r for r in senses if r.get("source") == GOGGLES)
    assert row == {"code": "darkvision", "range_ft": base_range + 60, "source": GOGGLES}
    if base_range:
        # 物种原行保留用于溯源；总射程由取 max 的合并行给出。
        assert any(
            r.get("code") == "darkvision" and r.get("range_ft") == base_range
            for r in senses
        )


def _dark_zone(*, magical: bool) -> dict[str, Any]:
    return {
        "type": "dnd2024.zone.created", "zone_id": "z-dark", "kind": "sphere",
        "level": "heavily", "origin": 0, "radius_ft": 100, "magical": magical,
        "spell_ref": "spell:darkness", "caster_id": "player:gm",
        "concentration": False, "rounds_left": 10,
    }


def _set_positions(combat: dict[str, Any], observer_ft: int, target_ft: int) -> None:
    positions = combat.setdefault("positions", {})
    positions[PLAYER] = observer_ft
    positions[GOBLIN] = target_ft


def test_goggles_obscurement_range_boundary_and_magical_darkness(runtime, bundle) -> None:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(_equip(GOGGLES, bundle),))
    engine, instance = _start_combat(runtime, bundle, sheet)
    _inject(engine, instance, [_dark_zone(magical=False)])
    combat = ruleset_runtime.state(instance)["combat"]
    _set_positions(combat, 10, 50)  # distance 40 <= 60，且在区域内
    near = engine.effective_obscurement(instance, combat, PLAYER, GOBLIN)
    assert near["level"] == "lightly" and near["blocks_sight"] is False
    assert near["bypass"] == "darkvision"

    _set_positions(combat, 10, 80)  # distance 70 > 60，仍在半径 100 的区域内
    far = engine.effective_obscurement(instance, combat, PLAYER, GOBLIN)
    assert far["level"] == "heavily" and far["blocks_sight"] is True

    # 无镜人类对照：同位置 45 尺处就是看不见。
    human = _reconciled(runtime, bundle, "stalwart_guardian", equipment=())
    e_h, i_h = _start_combat(runtime, bundle, human)
    _inject(e_h, i_h, [_dark_zone(magical=False)])
    hc = ruleset_runtime.state(i_h)["combat"]
    _set_positions(hc, 10, 50)
    plain = e_h.effective_obscurement(i_h, hc, PLAYER, GOBLIN)
    assert plain["level"] == "heavily" and plain["blocks_sight"] is True

    # 魔法黑暗不可被普通黑暗视觉穿透。
    _inject(engine, instance, [_dark_zone(magical=True)])
    combat = ruleset_runtime.state(instance)["combat"]
    _set_positions(combat, 5, 10)
    magic = engine.effective_obscurement(instance, combat, PLAYER, GOBLIN)
    assert magic["blocks_sight"] is True
    assert magic["bypass"] == "darkvision_fails_magical_darkness"


def test_goggles_darkvision_does_not_stack_between_two_pairs(runtime, bundle) -> None:
    sheet = _reconciled(
        runtime, bundle, "stalwart_guardian",
        equipment=(_equip(GOGGLES, bundle), _equip(GOGGLES, bundle)),
    )
    engine, instance = _start_combat(runtime, bundle, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    senses = engine._actor_view(instance, combat, PLAYER)["senses"]
    assert sense_map(senses).get("darkvision") == 60


@pytest.mark.parametrize(
    ("with_goggles", "has_obscured_disadvantage", "expected_rolls"),
    [(False, True, 1), (True, False, 2)],
)
def test_goggles_real_attack_obscured_target_sources(
    runtime, bundle, with_goggles, has_obscured_disadvantage, expected_rolls,
) -> None:
    gear = (_equip(GOGGLES, bundle),) if with_goggles else ()
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=gear)
    engine, instance = _start_combat(runtime, bundle, sheet, position=5)
    _inject(engine, instance, [_dark_zone(magical=False)])
    combat = ruleset_runtime.state(instance)["combat"]
    _set_positions(combat, 5, 5)
    result = engine.resolve_intent(instance, {
        "intent_id": "dark-atk", "type": "attack", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": PLAYER, "target_id": GOBLIN,
        "weapon_ref": "unarmed_strike",
    }, SequenceRng([15, 15, 3, 3]))
    assert result["ok"] is True, result
    check = next(
        e for e in result["event_batch"]["events"]
        if e.get("type") == "check.resolved" and e.get("kind") == "attack"
    )
    codes = [row["code"] for row in check["advantage_sources"]]
    assert ("obscured_target" in codes) is has_obscured_disadvantage
    assert len(check["rolls"]) == expected_rolls


def test_darkvision_sense_merge_idempotent_and_unequip_restores() -> None:
    original = [{"code": "darkvision", "range_ft": 120, "source": "species:dwarf"}]
    view: dict[str, Any] = {
        "senses": [dict(r) for r in original],
        "worn": {"darkvision": [{"range_ft": 60, "source": GOGGLES}]},
    }
    apply_worn_darkvision_senses(view)
    once = copy.deepcopy(view["senses"])
    apply_worn_darkvision_senses(view)
    assert view["senses"] == once
    assert sense_map(view["senses"])["darkvision"] == 180

    view["worn"]["darkvision"] = []
    apply_worn_darkvision_senses(view)
    assert view["senses"] == original
    assert "worn_darkvision_base" not in view


def test_darkvision_unequipped_goggles_leave_view_senses_untouched(runtime, bundle) -> None:
    sheet = _reconciled(runtime, bundle, "kindly_bulwark", equipment=())
    engine, instance = _start_combat(runtime, bundle, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    expected = list(view["senses"])
    assert "worn_darkvision_base" not in view
    assert sense_map(expected)["darkvision"] == 120


# ---------------------------------------------------------------------------
# E. save_condition 作用域校验与 Periapt of Health 双阶段豁免
# ---------------------------------------------------------------------------


def test_save_condition_scope_validation_and_legacy_error_text() -> None:
    assert advantage_save_condition_id("save_condition:poisoned") == "poisoned"
    assert advantage_save_condition_id("save_condition:") == ""
    assert advantage_save_condition_id("save_condition:Bad") == ""
    assert advantage_save_condition_id("save_condition:a:b") == ""
    assert is_advantage_scope("save_condition:poisoned")
    assert not is_advantage_scope("save_condition:")
    assert not is_advantage_scope("save_condition:poisoned:extra")

    validate_worn_declaration(
        {"item_type": "wondrous", "worn": [
            {"mode": "advantage", "scope": "save_condition:poisoned"},
        ]},
        condition_ids={"poisoned"},
    )
    with pytest.raises(ItemActivationError, match="unknown condition"):
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [
                {"mode": "advantage", "scope": "save_condition:not_a_cond"},
            ]},
            condition_ids={"poisoned"},
        )
    # condition_ids=None 与既有 condition_immunity 约定一致：不凭空猜目录，只判形状。
    validate_worn_declaration(
        {"item_type": "wondrous", "worn": [
            {"mode": "advantage", "scope": "save_condition:pack_custom_state"},
        ]},
        condition_ids=None,
    )
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration({
            "item_type": "wondrous", "worn": [
                {"mode": "advantage", "scope": "save_condition:"},
            ],
        })
    assert "save_condition" in str(excinfo.value)

    with pytest.raises(ItemActivationError) as legacy:
        validate_worn_declaration({
            "item_type": "ring", "worn": [{"mode": "advantage", "scope": "not_a_scope"}],
        })
    assert str(legacy.value) == (
        "worn.scope must be initiative, spell_save, skill:<skill_id> "
        "or skill:<skill_id>:<qualifier>"
    )
    with pytest.raises(ItemActivationError, match="unknown skill"):
        validate_worn_declaration(
            {"item_type": "ring", "worn": [{"mode": "advantage", "scope": "skill:bad_skill"}]},
            skill_ids={"stealth"},
        )
    with pytest.raises(ItemActivationError, match="duplicate worn mode"):
        validate_worn_declaration(
            {"item_type": "wondrous", "worn": [
                {"mode": "advantage", "scope": "save_condition:poisoned"},
                {"mode": "advantage", "scope": "save_condition:poisoned"},
            ]},
            condition_ids={"poisoned"},
        )


@pytest.mark.parametrize(
    "purpose",
    [
        "poisoned", ["poisoned", "blinded"], ("poisoned",),
        {"condition": "poisoned"}, {"against_condition": "poisoned"}, {"code": "poisoned"},
    ],
)
def test_worn_save_advantage_sources_purpose_shapes(purpose: Any) -> None:
    worn = {"advantage": {"save_condition:poisoned": PERIAPT}}
    assert worn_save_advantage_sources(worn, purpose) == [
        {"code": PERIAPT, "mode": "advantage"},
    ]


def test_worn_save_advantage_sources_sorting_and_empty() -> None:
    worn = {"advantage": {
        "save_condition:poisoned": "item:p", "save_condition:blinded": "item:b",
    }}
    assert worn_save_advantage_sources(worn, ["poisoned", "blinded"]) == [
        {"code": "item:b", "mode": "advantage"},
        {"code": "item:p", "mode": "advantage"},
    ]
    assert worn_save_advantage_sources(worn, "") == []
    assert worn_save_advantage_sources(worn, None) == []
    assert worn_save_advantage_sources(None, "poisoned") == []


def _poison_save_decl(*, dc: int, condition: str = "poisoned") -> dict[str, Any]:
    effect: dict[str, Any] = {
        "mode": "save", "ability": "con", "dc": dc,
        "condition": condition, "duration_minutes": 60, "range_ft": 30,
    }
    if condition == "poisoned":
        effect["repeat_save"] = "holder_turn_end"
    item = {
        "item_type": "wondrous",
        "activation": {"cost": "action", "target": "creature", "effect": effect},
    }
    decl = validate_activation_declaration(item)
    assert decl is not None
    return decl


def _periapt_setup(runtime, bundle, *, equipped: bool = True, attuned: bool = True):
    eq = (_equip(PERIAPT, bundle),) if equipped else ()
    sheet = _reconciled(
        runtime, bundle, "stalwart_guardian", equipment=eq,
        attuned=(PERIAPT,) if attuned else (),
    )
    return _start_combat(runtime, bundle, sheet, position=30)


def test_periapt_poisoned_save_avoidance_attuned_vs_unattuned(runtime, bundle) -> None:
    # 避免中毒施加：同调护符掷两颗骰并取高成功避过中毒；未同调只掷一颗失败中毒。
    for label, attuned, expect_avoid in [
        ("attuned", True, True), ("unattuned", False, False),
    ]:
        engine, instance = _periapt_setup(runtime, bundle, attuned=attuned)
        combat = ruleset_runtime.state(instance)["combat"]
        target = engine._actor_view(instance, combat, PLAYER)
        dc = int(target["saving_throws"]["con"]) + 8
        decl = _poison_save_decl(dc=dc)
        events = item_save_effect_events(
            engine, instance, combat, decl, item_ref="item:test_venom",
            target_id=PLAYER, source_actor_id=GOBLIN, target=target,
            rng=SequenceRng([2, 10] + [3] * 10),
        )
        check = next(e for e in events if e["type"] == "check.resolved")
        applied = [e for e in events if e["type"] == "condition.applied"]
        if expect_avoid:
            assert check["rolls"] == [2, 10] and check["natural"] == 10
            assert check["success"] is True and check["advantage_mode"] == "advantage"
            assert check["advantage_sources"] == [{"code": PERIAPT, "mode": "advantage"}]
            assert applied == [] and label == "attuned"
        else:
            assert check["rolls"] == [2] and check["natural"] == 2
            assert check["success"] is False and "advantage_mode" not in check
            assert len(applied) == 1 and applied[0]["condition"] == "poisoned"


@pytest.mark.parametrize("mode_kind", ["fire_save", "blinded_save", "spell_vs_poison_without_condition"])
def test_periapt_does_not_grant_advantage_outside_poisoned_saves(runtime, bundle, mode_kind) -> None:
    engine, instance = _periapt_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    target = engine._actor_view(instance, combat, PLAYER)
    if mode_kind == "fire_save":
        decl = validate_activation_declaration({
            "item_type": "wondrous",
            "activation": {
                "cost": "action", "target": "creature",
                "effect": {
                    "mode": "save", "ability": "dex", "dc": 15, "damage": "8d6",
                    "damage_type": "fire", "range_ft": 30,
                },
            },
        })
        rng = SequenceRng([7] + [3] * 12)
    elif mode_kind == "blinded_save":
        decl = _poison_save_decl(dc=int(target["saving_throws"]["con"]) + 8, condition="blinded")
        rng = SequenceRng([7] + [3] * 12)
    else:
        # ability_check / 非豁免路径没有 purpose 也不走 _saving_throw_sources。
        engine_view = engine._actor_view(instance, combat, PLAYER)
        _, check = engine._skill_check_events(
            instance, combat, engine_view, SequenceRng([7]), skill="survival", dc=15,
            kind="skill_check", events=[],
        )
        assert check is not None and check["rolls"] == [7]
        assert all(r.get("code") != PERIAPT for r in (check.get("advantage_sources") or []))
        return
    events = item_save_effect_events(
        engine, instance, combat, decl, item_ref="item:other_effect",
        target_id=PLAYER, source_actor_id=GOBLIN, target=target, rng=rng,
    )
    check = next(e for e in events if e["type"] == "check.resolved")
    assert check["rolls"] == [7]
    assert all(r.get("code") != PERIAPT for r in (check.get("advantage_sources") or []))


@pytest.mark.parametrize(
    ("attuned", "expected_rolls", "expected_success"),
    [(True, 2, True), (False, 1, False)],
)
def test_periapt_repeat_save_at_real_turn_end(
    runtime, bundle, attuned, expected_rolls, expected_success,
) -> None:
    engine, instance = _periapt_setup(runtime, bundle, attuned=attuned)
    combat = ruleset_runtime.state(instance)["combat"]
    target = engine._actor_view(instance, combat, PLAYER)
    dc = int(target["saving_throws"]["con"]) + 8
    decl = _poison_save_decl(dc=dc)
    # 先让佩戴者中上中毒（同调时两颗骰都很小也失败），再推进到本人回合结束做重复豁免。
    apply_rng = SequenceRng([2, 3] + [3] * 10)
    apply_events = item_save_effect_events(
        engine, instance, combat, decl, item_ref="item:test_venom",
        target_id=PLAYER, source_actor_id=GOBLIN, target=target, rng=apply_rng,
    )
    assert any(e["type"] == "condition.applied" for e in apply_events)
    _inject(engine, instance, apply_events)

    end_turn = engine.resolve_intent(instance, {
        "intent_id": "end-for-repeat", "type": "end_turn",
        "expected_version": _version(instance), "submitted_by": "gm", "actor_id": PLAYER,
    }, SequenceRng([3] * 40 if not attuned else [18] * 40))
    assert end_turn["ok"] is True, end_turn
    assert engine.apply_batch(instance, end_turn["event_batch"])["applied"] is True
    removed = [
        e for e in end_turn["event_batch"]["events"]
        if e["type"] == "condition.removed" and e.get("condition") == "poisoned"
    ]
    assert (len(removed) == 1) is expected_success
    if expected_success:
        assert removed[0]["reason"] == "save_repeat"
    repeats = [e for e in end_turn["event_batch"]["events"] if e.get("repeat_save")]
    assert len(repeats) == 1
    check = repeats[0]
    assert len(check["rolls"]) == expected_rolls
    assert check["success"] is expected_success
    if attuned:
        assert check["advantage_mode"] == "advantage"
        assert {"code": PERIAPT, "mode": "advantage"} in check["advantage_sources"]
    else:
        assert "advantage_mode" not in check


def test_worn_effects_projects_save_condition_scope(bundle) -> None:
    eff = worn_effects(
        {"equipment_refs": [PERIAPT], "attuned_refs": [PERIAPT]}, bundle,
    )
    assert eff.advantage == {"save_condition:poisoned": PERIAPT}
    assert "save_condition:poisoned" not in eff.spell_bonus
    # spell_save / initiative 轴不会误读 save_condition 作用域。
    assert worn_save_advantage_sources(eff.as_payload(), "charmed") == []
    assert ability_modifier(10) == 0

def test_darkvision_strongest_grant_wins_among_multiple_sources() -> None:
    view: dict[str, Any] = {
        "senses": [],
        "worn": {"darkvision": [
            {"range_ft": 30, "source": "item:a"}, {"range_ft": 90, "source": "item:b"},
        ]},
    }
    apply_worn_darkvision_senses(view)
    assert view["senses"] == [
        {"code": "darkvision", "range_ft": 90, "source": "item:b"},
    ]


def test_refresh_worn_after_shape_updates_darkvision(runtime, bundle) -> None:
    from src.rulesets.dnd2024.items.worn import refresh_worn_after_shape

    sheet = _reconciled(
        runtime, bundle, "stalwart_guardian", equipment=(_equip(GOGGLES, bundle),),
    )
    engine, instance = _start_combat(runtime, bundle, sheet)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    assert sense_map(view["senses"])["darkvision"] == 60

    # 形态过滤把夜视镜从装备里剥掉：refresh 后黑暗视觉不能残留。
    view["equipment_refs"] = []
    character = sheet["ruleset_character"]
    refresh_worn_after_shape(view, character, bundle)
    assert "darkvision" not in sense_map(view["senses"])
    assert sense_map(view["senses"]).get("darkvision", 0) == 0
