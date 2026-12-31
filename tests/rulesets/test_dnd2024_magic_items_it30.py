"""IT-30：对己检定优势/劣势小轴批（C 候选）。

覆盖三件物品与三根轴：
* Spellguard Shield（#208）：`worn` `advantage` `spell_save` + 新 `disadvantage`
  `spell_attack`，只让投向持有者的**法术攻击**有劣势（武器攻击不受影响）。
* Cloak of Elvenkind（#42）：`worn` `advantage` `skill:stealth` + 新 `disadvantage`
  `skill:perception`，由 `ability_check` 可选 `skill` + `perceive_actor_id` 走
  `_skill_check_events` 唯一技能检定结算消费。
* Potion of Heroism（#153）：guided 翻正 deterministic，`mode: "condition"`
  （`blessed` 60 分钟、无专注）并列 `temp_hp: 10`，战斗与探索双入口共用事件工厂。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.world_events import advance_world_time
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat.activation_effects import activation_effect_events
from src.rulesets.dnd2024.combat.check_modes import attack_mode, policy
from src.rulesets.dnd2024.combat.primitives import (
    ability_check_actor_id,
    ability_check_intent_id,
    ability_check_perceive_id,
    ability_check_skill,
)
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    WORN_DISADVANTAGE_SCOPES,
    WORN_MODE_KEYS,
    WORN_MODES,
    WornEffects,
    is_disadvantage_scope,
    worn_disadvantage_sources,
    worn_effects,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from test_dnd2024_magic_items_i0b import I0B_IDS
from test_dnd2024_magic_items_it12 import goblin
from test_dnd2024_magic_items_it27a import _equip, _reconciled
from test_dnd2024_monster_spellcasting import (
    _action,
    _cast,
    _enemy,
    _instance as ms_instance,
    _next_turn,
    _start as ms_start,
)
from test_dnd2024_item_resistance import _at, _party as resistance_party
from dnd2024_monk_common import SequenceRng, monk_instance

SHIELD_ID = "spellguard_shield"
SHIELD = f"item:{SHIELD_ID}"
CLOAK_ID = "cloak_of_elvenkind"
CLOAK = f"item:{CLOAK_ID}"
HERO_ID = "potion_of_heroism"
HERO = f"item:{HERO_ID}"
PLAYER = "player:gm"
ALLY = "player:ally"
GOBLIN = "enemy:goblin-1"
WYRMLING = "enemy:wyrmling-1"

_ITEM_DIR = Path(__file__).resolve().parents[2] / "templates" / "rulesets" / "dnd2024_srd"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads((_ITEM_DIR / "content" / "items" / f"{item_id}.json").read_text(encoding="utf-8"))


def _locale_fields(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads((_ITEM_DIR / "locales" / locale / "items" / f"{item_id}.json").read_text(encoding="utf-8"))["fields"]


def _version(instance: Any) -> int:
    return int(ruleset_runtime.state(instance).get("version", 0) or 0)


class _PatchedItems:
    """Delegate to the real bundle while substituting synthetic item dicts."""

    def __init__(self, bundle: Any, patches: dict[str, dict[str, Any]]) -> None:
        self._bundle = bundle
        self._patches = patches

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item" and entity_id in self._patches:
            return copy.deepcopy(self._patches[entity_id])
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        return self._bundle.list(kind)

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _patch_item(item_id: str, patcher) -> _PatchedItems:
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime

    real = Dnd2024Runtime().load_bundle("en")
    item = copy.deepcopy(real.get("item", item_id))
    patcher(item)
    return _PatchedItems(real, {item_id: item})


# ---------------------------------------------------------------------------
# A. Data, vocabulary, counts, locales
# ---------------------------------------------------------------------------


def test_vocabularies_and_payload_keys() -> None:
    assert "disadvantage" in WORN_MODES
    assert WORN_MODE_KEYS["disadvantage"] == frozenset({"mode", "scope"})
    assert WORN_DISADVANTAGE_SCOPES == {"spell_attack", "skill:perception"}
    assert list(WornEffects().as_payload())[-6:] == [
        "ability_check_bonus", "ignore_cover", "disadvantage",
        "skill_bonus", "darkvision",
        "critical_defense",
    ]
    assert WornEffects().as_payload()["disadvantage"] == {}


def test_counts_after_it30(bundle) -> None:
    items = list(bundle.list("item"))
    magic = [i for i in items if i["rarity"] != "none"]
    scoped = [
        i for i in items
        if str(i.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    assert len(items) == 371
    assert len(magic) == 256
    assert len(scoped) == 256
    tiers: dict[str, int] = {}
    for item in items:
        tiers[item["automation_level"]] = tiers.get(item["automation_level"], 0) + 1
    assert tiers == {"deterministic": 172, "guided": 95, "reference": 104}
    assert len(I0B_IDS) == 88
    assert SHIELD not in I0B_IDS and CLOAK not in I0B_IDS


@pytest.mark.parametrize(
    ("item_id", "rarity", "item_type", "srd_scope"),
    [
        (SHIELD_ID, "very_rare", "shield", "srd-5.2.1:p244:magic-item:208"),
        (CLOAK_ID, "uncommon", "wondrous", "srd-5.2.1:p215:magic-item:42"),
    ],
)
def test_new_worn_items_shape(
    item_id: str, rarity: str, item_type: str, srd_scope: str, bundle,
) -> None:
    raw = _raw_item(item_id)
    assert raw["automation_level"] == "deterministic"
    assert "guided_choice" not in raw
    assert raw["rarity"] == rarity and raw["item_type"] == item_type
    assert raw["requires_attunement"] is True
    assert raw["srd_scope"] == srd_scope
    assert bundle.get("item", item_id)["worn"] == raw["worn"]
    if item_id == SHIELD_ID:
        assert raw["ac_bonus"] == 2
        assert raw["worn"] == [
            {"mode": "advantage", "scope": "spell_save"},
            {"mode": "disadvantage", "scope": "spell_attack"},
        ]
    else:
        assert raw["worn"] == [
            {"mode": "advantage", "scope": "skill:stealth"},
            {"mode": "disadvantage", "scope": "skill:perception"},
        ]


@pytest.mark.parametrize("item_id", [SHIELD_ID, CLOAK_ID, HERO_ID])
def test_locales_for_it30_items(item_id: str) -> None:
    en = _locale_fields("en", item_id)
    zh = _locale_fields("zh-CN", item_id)
    assert "guided_choice" not in en and "guided_choice" not in zh
    assert en["description"].startswith(en["name"] + ":")
    assert zh["description"].startswith(zh["name"] + "：")
    assert en["description"] != zh["description"]
    assert all(ord(ch) < 0x2E80 for ch in en["name"] + en["description"])


def test_heroism_is_deterministic_with_condition_and_temp_hp(bundle) -> None:
    raw = _raw_item(HERO_ID)
    assert raw["automation_level"] == "deterministic"
    assert "guided_choice" not in raw
    assert raw["consumable"] is True and not raw.get("requires_attunement")
    item = bundle.get("item", HERO_ID)
    assert item["automation_level"] == "deterministic" and "guided_choice" not in item
    assert item["activation"] == {
        "cost": "bonus_action", "target": "ally",
        "effect": {
            "mode": "condition", "condition": "blessed",
            "duration_minutes": 60, "temp_hp": 10,
        },
    }
    decl = validate_activation_declaration(item)
    assert decl is not None
    assert list(decl["effect"]) == ["mode", "condition", "temp_hp", "duration_minutes"]
    assert decl["effect"] == item["activation"]["effect"]


# ---------------------------------------------------------------------------
# B. worn.disadvantage validation & aggregation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("scope", ["spell_attack", "skill:perception"])
def test_disadvantage_valid_scopes(scope: str) -> None:
    item = {
        "id": "synthetic", "item_type": "wondrous",
        "worn": [{"mode": "disadvantage", "scope": scope}],
    }
    validate_worn_declaration(item)
    assert is_disadvantage_scope(scope) is True


@pytest.mark.parametrize("scope", [
    "weapon_attack", "initiative", "spell_save", "skill:stealth",
    "skill:perception:sight", "skill:unknown_skill", "", None, 7, True, ["spell_attack"],
])
def test_disadvantage_invalid_scopes_rejected(scope: Any) -> None:
    item = {
        "id": "bad", "item_type": "wondrous",
        "worn": [{"mode": "disadvantage", "scope": scope}],
    }
    with pytest.raises(ItemActivationError, match="worn.disadvantage scope"):
        validate_worn_declaration(item)
    assert is_disadvantage_scope(scope) is False


def test_disadvantage_rejects_extra_keys_and_duplicates() -> None:
    with pytest.raises(ItemActivationError, match="unknown worn field"):
        validate_worn_declaration({
            "worn": [{"mode": "disadvantage", "scope": "spell_attack", "value": 1}],
        })
    with pytest.raises(ItemActivationError, match="duplicate worn mode"):
        validate_worn_declaration({
            "worn": [
                {"mode": "disadvantage", "scope": "spell_attack"},
                {"mode": "disadvantage", "scope": "spell_attack"},
            ],
        })


def test_worn_disadvantage_requires_equipment_and_attunement(bundle) -> None:
    actor_attuned = {"equipment_refs": [SHIELD], "attuned_refs": [SHIELD]}
    assert worn_effects(actor_attuned, bundle).disadvantage == {"spell_attack": SHIELD}
    # 未同调：整组跳过
    unattuned = worn_effects({"equipment_refs": [SHIELD], "attuned_refs": []}, bundle)
    assert unattuned.disadvantage == {} and unattuned.advantage == {}
    # 只在背包/未穿戴：不投影
    not_worn = worn_effects({"equipment_refs": [], "attuned_refs": [SHIELD]}, bundle)
    assert not_worn.disadvantage == {}
    # 与精灵斗篷作用域不同：两件同时穿戴可以共存
    both = worn_effects(
        {"equipment_refs": [SHIELD, CLOAK], "attuned_refs": [SHIELD, CLOAK]},
        bundle,
    )
    assert both.disadvantage == {
        "spell_attack": SHIELD, "skill:perception": CLOAK,
    }


def test_worn_disadvantage_runtime_fail_closed_and_reader_shapes() -> None:
    bad_bundle = _patch_item(SHIELD_ID, lambda item: item.update(
        worn=[{"mode": "disadvantage", "scope": "not_a_scope"}],
    ))
    agg = worn_effects(
        {"equipment_refs": [SHIELD], "attuned_refs": [SHIELD]}, bad_bundle,
    )
    assert agg.disadvantage == {}

    assert worn_disadvantage_sources(None, "spell_attack") == []
    assert worn_disadvantage_sources({}, "spell_attack") == []
    assert worn_disadvantage_sources({"disadvantage": "bad"}, "spell_attack") == []
    assert worn_disadvantage_sources({"disadvantage": {"spell_attack": 7}}, "spell_attack") == []
    worn = {"disadvantage": {"spell_attack": SHIELD, "skill:perception": CLOAK}}
    assert worn_disadvantage_sources(worn, "spell_attack", "spell_attack", "skill:perception") == [
        {"code": SHIELD, "mode": "disadvantage"},
        {"code": CLOAK, "mode": "disadvantage"},
    ]


def test_same_disadvantage_scope_first_item_wins(bundle) -> None:
    patched = copy.deepcopy(bundle.get("item", SHIELD_ID))
    other_id = "second_spellguard"
    second = {**copy.deepcopy(patched), "id": other_id}
    base = bundle
    patch_bundle = _PatchedItems(base, {SHIELD_ID: patched, other_id: second})
    agg = worn_effects(
        {
            "equipment_refs": [SHIELD, f"item:{other_id}"],
            "attuned_refs": [SHIELD, f"item:{other_id}"],
        },
        patch_bundle,
    )
    assert agg.disadvantage == {"spell_attack": SHIELD}


# ---------------------------------------------------------------------------
# Real-entry combat helpers
# ---------------------------------------------------------------------------


def _scorching_ray_enemy(*, position: int = 30) -> dict[str, Any]:
    row = _enemy(_action([{"spell": "scorching_ray"}], attack_bonus=5), position=position)
    # 同时带一把弯刀，方便对同一目标做「武器攻击不吃法术守卫」的对照
    row["attacks"] = goblin()["attacks"]
    return row


def _spellguard_combat(
    runtime: Dnd2024Runtime, bundle: Any, *,
    equipped: bool = True, attuned: bool = True, position: int = 30,
) -> tuple[Any, Any]:
    equipment = (_equip(SHIELD, "shield"),) if equipped else ()
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=equipment,
                        attuned=(SHIELD,) if attuned else ())
    if not equipped:
        sheet["inventory"] = [dict(_equip(SHIELD, "shield"))]
        Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    engine, instance = ms_instance()
    instance.players["gm"]["character_sheet"] = sheet
    ms_start(engine, instance, _scorching_ray_enemy(position=position))
    _next_turn(engine, instance, WYRMLING)
    return engine, instance


def _enemy_spell_ray_checks(engine: Any, instance: Any, rng_values: list[int]) -> list[dict]:
    events = _cast(
        engine, instance, SequenceRng(rng_values),
        spell_ref="spell:scorching_ray", target_ids=[PLAYER] * 3,
    )
    return [e for e in events if e.get("type") == "check.resolved" and e.get("kind") == "spell_attack"]


def _two_player_combat(
    runtime: Dnd2024Runtime, bundle: Any, sheet_gm: dict[str, Any], *,
    ally_preset: str = "curious_arcanist",
) -> tuple[Any, Any]:
    ally_sheet = _reconciled(runtime, bundle, ally_preset)
    engine, instance = monk_instance(runtime, sheet_gm)
    instance.players["ally"] = {"character_name": "Mira", "character_sheet": ally_sheet}
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-two-p", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin()],
    }, SequenceRng([5, 20, 1, 1]))
    assert resolved["ok"], resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _advance_to(engine: Any, instance: Any, actor_id: str) -> None:
    for index in range(20):
        combat = ruleset_runtime.state(instance)["combat"]
        current = str(combat.get("economy", {}).get("actor_id") or "")
        if current == actor_id:
            return
        owner = current.split(":", 1)[0]
        submitted_by = "gm" if owner != "player" else current.split(":", 1)[1]
        resolved = engine.resolve_intent(instance, {
            "intent_id": f"end-{index}-{_version(instance)}", "type": "end_turn",
            "expected_version": _version(instance), "submitted_by": submitted_by,
            "actor_id": current,
        }, SequenceRng([5, 5, 5]))
        assert resolved["ok"], resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    raise AssertionError(f"never reached turn of {actor_id}")


# ---------------------------------------------------------------------------
# C. Spellguard Shield mechanics
# ---------------------------------------------------------------------------


def test_spellguard_disadvantages_every_ray_of_hostile_spell_attack(
    runtime, bundle,
) -> None:
    engine, instance = _spellguard_combat(runtime, bundle)
    # 掷骰串：每道射线 2 颗 d20（劣势），中间无重击后补骰（第一轮控制不要天然 20）
    checks = _enemy_spell_ray_checks(engine, instance, [18, 4, 17, 6, 19, 8, 1, 1, 1, 1, 1, 1])
    assert len(checks) == 3
    for check in checks:
        assert check["advantage_mode"] == "disadvantage"
        assert check["advantage_sources"] == [
            {"code": SHIELD, "mode": "disadvantage"},
        ]
        assert len(check["rolls"]) == 2


@pytest.mark.parametrize(
    ("equipped", "attuned"),
    [(True, False), (False, False)],
)
def test_spellguard_requires_equipped_and_attuned_for_spell_attack_disadvantage(
    runtime, bundle, equipped: bool, attuned: bool,
) -> None:
    engine, instance = _spellguard_combat(runtime, bundle, equipped=equipped, attuned=attuned)
    checks = _enemy_spell_ray_checks(engine, instance, [14, 1, 1, 1, 1, 1, 1, 1, 1])
    assert len(checks) == 3
    for check in checks:
        sources = check.get("advantage_sources") or []
        assert all(row.get("code") != SHIELD for row in sources)
        assert check.get("advantage_mode") != "disadvantage" or sources


def test_spellguard_does_not_disadvantage_weapon_attacks(runtime, bundle) -> None:
    engine, instance = _spellguard_combat(runtime, bundle, position=5)
    # 当前是 wyrmling 回合，用弯刀（武器攻击）打持盾玩家
    resolved = engine.resolve_intent(instance, {
        "intent_id": "wpn-vs-shield", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": WYRMLING, "target_id": PLAYER, "attack_id": "scimitar",
    }, SequenceRng([12]))
    assert resolved["ok"] is True, resolved
    checks = [
        e for e in resolved["event_batch"]["events"]
        if e.get("type") == "check.resolved"
    ]
    assert len(checks) == 1
    sources = checks[0].get("advantage_sources") or []
    assert all(row.get("code") != SHIELD for row in sources)


def test_spellguard_spell_save_advantage_still_applies(runtime, bundle) -> None:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(_equip(SHIELD, "shield"),),
                        attuned=(SHIELD,))
    engine, instance = monk_instance(runtime, sheet)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-sg-save", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin()],
    }, SequenceRng([20]))
    assert resolved["ok"]
    engine.apply_batch(instance, resolved["event_batch"])
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    save_vs_spell = engine._saving_throw_check(
        instance, combat, view, PLAYER, "dex", 15, WYRMLING, [],
        SequenceRng([3, 18]), against_spell=True,
    )
    assert save_vs_spell["advantage_mode"] == "advantage"
    assert {"code": SHIELD, "mode": "advantage"} in save_vs_spell["advantage_sources"]
    save_plain = engine._saving_throw_check(
        instance, combat, view, PLAYER, "dex", 15, WYRMLING, [],
        SequenceRng([11]), against_spell=False,
    )
    assert save_plain.get("advantage_mode") is None


def test_attack_mode_spell_attack_flag_and_cancellation(runtime, bundle) -> None:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian")
    engine, instance = monk_instance(runtime, sheet)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-am", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin()],
    }, SequenceRng([20]))
    assert started["ok"]
    engine.apply_batch(instance, started["event_batch"])
    combat = ruleset_runtime.state(instance)["combat"]
    attacker = engine._actor_view(instance, combat, PLAYER)
    real_target = engine._actor_view(instance, combat, GOBLIN)
    target = {
        **real_target,
        "worn": {"disadvantage": {"spell_attack": SHIELD}},
    }
    # 不走 positions 分支，只测 worn.disadvantage 与 spell_attack 标志的交互
    no_pos_combat = {**combat, "positions": None}
    weapon_mode = attack_mode(engine, instance, attacker, target, False, combat=no_pos_combat)
    assert all(s.get("code") != SHIELD for s in weapon_mode["sources"])
    spell_mode = attack_mode(
        engine, instance, attacker, target, False, combat=no_pos_combat, spell_attack=True,
    )
    assert spell_mode["mode"] == "disadvantage"
    assert {"code": SHIELD, "mode": "disadvantage"} in spell_mode["sources"]
    cancelled = attack_mode(
        engine, instance, attacker, target, False, combat=no_pos_combat,
        spell_attack=True, extra_sources=({"code": "test_adv", "mode": "advantage"},),
    )
    assert cancelled["mode"] == ""


def test_policy_spell_preview_marks_spellguard_disadvantage(runtime, bundle, monkeypatch) -> None:
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(_equip(SHIELD, "shield"),),
                        attuned=(SHIELD,))
    engine, instance = monk_instance(runtime, sheet)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-prev", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin()],
    }, SequenceRng([20]))
    engine.apply_batch(instance, resolved["event_batch"])
    _advance_to(engine, instance, PLAYER)

    # policy 只预览 `available_intents` 给出的法术攻击；桩掉 available/validate 以隔离
    # 预览合成自身，检验 policy 那一处 attack_mode 确实传了 spell_attack=True。
    fake_spell = {
        "spell_ref": "spell:ray_of_frost", "mode": "spell_attack",
        "available_slot_levels": [0], "name": "Ray of Frost",
    }
    monkeypatch.setattr(engine, "available_intents", lambda _inst, _uid: [{
        "type": "cast_spell", "spells": [fake_spell], "targets": [{"actor_id": PLAYER}],
    }])
    monkeypatch.setattr(engine, "validate_intent", lambda _inst, _intent: {"ok": True})
    previews = [
        p for p in policy(engine, instance, "gm")["previews"] if "spell_ref" in p
    ]
    assert len(previews) == 1
    assert previews[0]["mode"] == "disadvantage"
    assert {"code": SHIELD, "mode": "disadvantage"} in previews[0]["sources"]


# ---------------------------------------------------------------------------
# D. Cloak of Elvenkind mechanics via ability_check
# ---------------------------------------------------------------------------


def _cloak_setup(runtime, bundle, *, attuned: bool = True):
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=(_equip(CLOAK),),
                        attuned=(CLOAK,) if attuned else ())
    return _two_player_combat(runtime, bundle, sheet)


def _perceive_intent(instance: Any, **overrides: Any) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": f"perc-{_version(instance)}-{overrides.get('tag', '')}",
        "type": "ability_check", "expected_version": _version(instance),
        "submitted_by": "ally", "actor_id": ALLY,
        "skill": "perception", "perceive_actor_id": PLAYER,
        "dc": 14, "check_cost": "none",
    }
    intent.update(overrides)
    intent.pop("tag", None)
    return intent


def test_cloak_perception_check_has_disadvantage_via_real_intent(runtime, bundle) -> None:
    engine, instance = _cloak_setup(runtime, bundle)
    _advance_to(engine, instance, ALLY)
    intent = _perceive_intent(instance)
    result = engine.resolve_intent(instance, intent, SequenceRng([18, 3]))
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    checks = [e for e in result["event_batch"]["events"] if e.get("type") == "check.resolved"]
    assert len(checks) == 1
    check = checks[0]
    assert list(check) == [
        "type", "kind", "actor_id", "ability", "rolls", "natural", "modifier",
        "total", "target", "success", "roll_id", "skill", "effective_ability",
        "advantage_mode", "advantage_sources",
    ]
    assert check["kind"] == "ability_check" and check["skill"] == "perception"
    assert check["rolls"] == [18, 3] and check["natural"] == 3
    assert check["advantage_mode"] == "disadvantage"
    assert check["advantage_sources"] == [{"code": CLOAK, "mode": "disadvantage"}]
    # check_cost="none" 不扣动作槽
    assert [e for e in result["event_batch"]["events"] if e["type"] == "dnd2024.action.spent"] == []


def test_cloak_also_gives_stealth_advantage_to_wearer(runtime, bundle) -> None:
    engine, instance = _cloak_setup(runtime, bundle)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    _, check = engine._skill_check_events(
        instance, combat, view, SequenceRng([4, 17]), skill="stealth", dc=12,
        kind="hide", events=[],
    )
    assert check is not None and check["advantage_mode"] == "advantage"
    assert {"code": CLOAK, "mode": "advantage"} in check["advantage_sources"]


def test_perception_without_perceive_target_or_unattuned_cloak_is_straight_roll(
    runtime, bundle,
) -> None:
    # 未同调精灵斗篷：别人感知佩戴者不劣势
    engine, instance = _cloak_setup(runtime, bundle, attuned=False)
    _advance_to(engine, instance, ALLY)
    r1 = engine.resolve_intent(instance, _perceive_intent(instance, tag="unatt"), SequenceRng([11]))
    assert r1["ok"] is True, r1
    checks1 = [e for e in r1["event_batch"]["events"] if e.get("type") == "check.resolved"]
    assert checks1[0]["rolls"] == [11] and "advantage_mode" not in checks1[0]
    engine.apply_batch(instance, r1["event_batch"])

    # 同调了，但感知对象是没有斗篷的哥布林：不吃斗篷劣势
    r2 = engine.resolve_intent(instance, _perceive_intent(
        instance, tag="gob", perceive_actor_id=GOBLIN,
    ), SequenceRng([12]))
    assert r2["ok"] is True, r2
    checks2 = [e for e in r2["event_batch"]["events"] if e.get("type") == "check.resolved"]
    assert checks2[0]["rolls"] == [12] and "advantage_mode" not in checks2[0]
    engine.apply_batch(instance, r2["event_batch"])

    # 同调了，但只是带 skill 的普通检定（没写 perceive_actor_id）：也不注入被察劣势
    r3 = engine.resolve_intent(instance, _perceive_intent(
        instance, tag="plain-skill", perceive_actor_id=None,
    ), SequenceRng([13]))
    assert r3["ok"] is True, r3
    # perceive_actor_id=None 在读取器里读作空串
    checks3 = [e for e in r3["event_batch"]["events"] if e.get("type") == "check.resolved"]
    assert checks3[0]["rolls"] == [13] and "advantage_mode" not in checks3[0]


def test_ability_check_with_action_cost_pays_action_once(runtime, bundle) -> None:
    engine, instance = _cloak_setup(runtime, bundle)
    _advance_to(engine, instance, ALLY)
    intent = _perceive_intent(instance, tag="paid", check_cost="action")
    result = engine.resolve_intent(instance, intent, SequenceRng([18, 5]))
    assert result["ok"] is True, result
    spent = [e for e in result["event_batch"]["events"] if e["type"] == "dnd2024.action.spent"]
    assert len(spent) == 1 and spent[0]["resource"] == "action"
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    # 动作已花：第二次用 action 成本的检定必须被拒绝，且不再掷骰
    again = engine.resolve_intent(instance, _perceive_intent(
        instance, tag="paid2", check_cost="action",
    ), SequenceRng([18, 5]))
    assert again["ok"] is False


@pytest.mark.parametrize(
    ("overrides", "expected_error"),
    [
        ({"skill": "", "ability": "wis"}, "only allowed on a perception check"),
        ({"skill": "insight"}, "only allowed on a perception check"),
        ({"perceive_actor_id": ALLY}, "must name another creature"),
        ({"perceive_actor_id": "enemy:does-not-exist"}, ""),
        ({"ability": "wis"}, "either ability or skill"),
        ({"skill": "not_a_skill"}, "not a known skill"),
        ({"skill": 123, "ability": ""}, "canonical ability"),
    ],
)
def test_ability_check_bad_skill_or_perceive_rejected_without_work(
    runtime, bundle, monkeypatch, overrides: dict[str, Any], expected_error: str,
) -> None:
    engine, instance = _cloak_setup(runtime, bundle)
    _advance_to(engine, instance, ALLY)

    # 证明被拒绝的坏输入「压根没干活」：技能检定函数一次都不许被调用
    def _forbid_skill_check(*_a, **_k):
        raise AssertionError("skill check ran for a rejected intent")

    monkeypatch.setattr(engine, "_skill_check_events", _forbid_skill_check)
    validation = engine.validate_intent(instance, _perceive_intent(instance, **overrides))
    assert validation["ok"] is False, overrides
    if expected_error:
        assert expected_error in str(validation.get("error"))


def test_bare_ability_check_payload_is_unchanged(runtime, bundle) -> None:
    engine, instance = _cloak_setup(runtime, bundle)
    _advance_to(engine, instance, ALLY)
    intent = _perceive_intent(instance, tag="bare", skill="", ability="wis", perceive_actor_id=None)
    result = engine.resolve_intent(instance, intent, SequenceRng([14]))
    assert result["ok"] is True, result
    checks = [e for e in result["event_batch"]["events"] if e.get("type") == "check.resolved"]
    assert len(checks) == 1
    assert list(checks[0]) == [
        "type", "kind", "actor_id", "ability", "rolls", "natural", "modifier",
        "total", "target", "success", "roll_id",
    ]
    assert checks[0]["ability"] == "wis" and checks[0]["rolls"] == [14]


def test_ability_check_payload_accessors() -> None:
    assert ability_check_skill({"skill": " perception "}) == "perception"
    assert ability_check_skill({"skill": 7}) == ""
    assert ability_check_perceive_id({"perceive_actor_id": " p2 "}) == "p2"
    assert ability_check_perceive_id({}) == ""
    assert ability_check_actor_id({"actor_id": " player:gm "}) == "player:gm"
    assert ability_check_intent_id({"intent_id": " i1 "}) == "i1"


# ---------------------------------------------------------------------------
# E. Potion of Heroism composite activation (validation + both engines)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_value", [0, -1, True, False, 1.5, "10", None])
def test_condition_temp_hp_payload_must_be_positive_int(bad_value: Any) -> None:
    effect = {"mode": "condition", "condition": "blessed", "duration_minutes": 60,
              "temp_hp": bad_value}
    item = {"id": "bad_combo", "item_type": "potion", "consumable": True,
            "activation": {"cost": "bonus_action", "target": "self", "effect": effect}}
    with pytest.raises(ItemActivationError, match="temp_hp must be a positive integer"):
        validate_activation_declaration(item)


def test_temp_hp_mode_still_rejects_condition_fields() -> None:
    item = {
        "id": "bad_temp", "item_type": "potion",
        "activation": {
            "cost": "action", "target": "self",
            "effect": {"mode": "temp_hp", "temp_hp": 5, "condition": "blessed"},
        },
    }
    with pytest.raises(ItemActivationError, match="unknown activation.effect field"):
        validate_activation_declaration(item)


def test_condition_effect_accepts_blessed_but_immunity_still_rejects_it() -> None:
    # activation.effect.condition 可施加 condition_effects（blessed），
    # 而 worn.condition_immunity 仍只允许核心 conditions（不能免疫祝福术效应码）。
    bundle = Dnd2024Runtime().load_bundle("en")
    validate_item_declarations(bundle)
    catalog_raw = bundle.get("combat_catalog", "srd_combat_core")
    assert "blessed" in catalog_raw["condition_effects"]
    assert "blessed" not in catalog_raw["conditions"]
    item_ok = {
        "id": "ok_blessed", "item_type": "potion",
        "activation": {
            "cost": "bonus_action", "target": "self",
            "effect": {"mode": "condition", "condition": "blessed", "duration_minutes": 60},
        },
    }
    validate_activation_declaration(
        item_ok, condition_ids=["invisible"], effect_condition_ids=["invisible", "blessed"],
    )
    with pytest.raises(ItemActivationError, match="unknown condition"):
        validate_activation_declaration(item_ok, condition_ids=["invisible"])
    with pytest.raises(ItemActivationError, match="unknown condition"):
        validate_worn_declaration(
            {"worn": [{"mode": "condition_immunity", "conditions": ["blessed"]}]},
            condition_ids=list(catalog_raw["conditions"]),
        )


def test_single_temp_hp_mode_still_emits_only_one_event(bundle) -> None:
    item = {
        "activation": {"cost": "action", "target": "self", "effect": {"mode": "temp_hp", "temp_hp": 7}},
    }
    events = activation_effect_events(
        item["activation"], item_ref="item:x", target_id=PLAYER, source_actor_id=PLAYER,
        target={"hp": 5, "max_hp": 10}, rng=SequenceRng([]), now_minute=0,
    )
    assert len(events) == 1 and events[0]["resource"] == "temp_hp"


def test_activation_effect_events_exact_two_event_shape_and_key_order(bundle) -> None:
    item = bundle.get("item", HERO_ID)
    events = activation_effect_events(
        item["activation"], item_ref=HERO, target_id=PLAYER, source_actor_id=PLAYER,
        target={"hp": 12, "max_hp": 12}, rng=SequenceRng([]), now_minute=100,
    )
    assert [e["type"] for e in events] == ["resource.changed", "condition.applied"]
    assert list(events[0]) == [
        "type", "resource", "target_id", "delta", "amount", "rolls",
        "source_actor_id", "item_ref",
    ]
    assert list(events[1]) == [
        "type", "target_id", "condition", "duration_minutes",
        "expires_at_minute", "source_actor_id", "item_ref",
    ]
    assert events[0]["amount"] == 10 and events[0]["delta"] == 10 and events[0]["rolls"] == []
    assert events[1]["expires_at_minute"] == 160 and events[1]["condition"] == "blessed"


def _combat_potion_setup(runtime, bundle):
    sheet = _reconciled(runtime, bundle, "stalwart_guardian", equipment=())
    sheet["inventory"] = [{"name": "Potion of Heroism", "item_ref": HERO, "type": "potion", "qty": 1}]
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    return _two_player_combat(runtime, bundle, sheet)


def test_combat_real_activate_item_lands_temp_hp_and_nonconcentration_bless(
    runtime, bundle,
) -> None:
    engine, instance = _combat_potion_setup(runtime, bundle)
    _advance_to(engine, instance, PLAYER)
    _at(instance, 30)
    result = engine.resolve_intent(instance, {
        "intent_id": "drink-hero-c", "type": "activate_item",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": PLAYER, "item_ref": HERO,
    }, SequenceRng([]))
    assert result["ok"] is True, result
    events = result["event_batch"]["events"]
    types = [e["type"] for e in events]
    assert types == [
        "intent.submitted", "dnd2024.action.spent", "dnd2024.item.consumed",
        "resource.changed", "condition.applied", "dnd2024.item.activated",
    ]
    assert not [e for e in events if "concentration" in e["type"]]
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True

    rc = instance.get_character_sheet("gm")["ruleset_character"]
    assert rc["resources"]["temp_hp"] == 10
    blessed = rc["conditions"]["blessed"]
    assert blessed["duration_minutes"] == 60 and blessed["expires_at_minute"] == 90
    assert "turns_remaining" not in blessed
    assert not rc.get("concentration")

    # 喝下后的下一次豁免真的掷出祝福术 d4（blessed 在条件目录 check_bonus_dice 中）
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, PLAYER)
    # d20=12, d4=3
    save = engine._saving_throw_check(
        instance, combat, view, PLAYER, "con", 12, WYRMLING, [],
        SequenceRng([12, 3]), against_spell=False,
    )
    assert save["check_bonus"] >= 3
    assert any(row["condition"] == "blessed" and row["die"] == 4 for row in save["check_bonus_rolls"])


def _exploration_potion_setup():
    # item_resistance._party 只往 bundle 注入抗性药/治疗药替身，不碰 potion_of_heroism，
    # 所以 bundle 里的英勇药水就是打包目录里的真实新条目。
    _rt, instance = resistance_party()
    _at(instance, 100)
    bundle = Dnd2024Runtime().load_bundle("en")
    return bundle, instance


def test_exploration_real_activate_item_lands_both_effects_on_ally_and_self() -> None:
    bundle, instance = _exploration_potion_setup()
    sheet = instance.get_character_sheet("gm")
    sheet["inventory"] = [
        {"name": "Potion of Heroism", "item_ref": HERO, "type": "potion", "qty": 2},
        {"name": "Potion of Healing", "item_ref": "item:potion_of_healing", "type": "potion", "qty": 1},
    ]
    Dnd2024CharacterStateReconciler(bundle).reconcile(sheet, frozenset({"inventory"}))
    engine = Dnd2024ExplorationEngine(bundle, "en")

    def submit(intent_id: str, item_ref: str, target: str = PLAYER, rng: SequenceRng | None = None) -> dict:
        return engine.resolve_intent(instance, {
            "intent_id": intent_id, "type": "exploration.activate_item",
            "expected_version": _version(instance), "submitted_by": "gm",
            "actor_id": PLAYER, "target_id": target, "item_ref": item_ref,
        }, rng or SequenceRng([]))

    # 第 1 瓶给队友 Mira 喝：两人状态各自独立
    r1 = submit("exp-hero-1", HERO, "player:ally")
    assert r1["ok"] is True, r1
    assert [e["type"] for e in r1["event_batch"]["events"] if e["type"] != "intent.submitted"] == [
        "dnd2024.item.consumed", "resource.changed", "condition.applied", "dnd2024.item.activated",
    ]
    assert engine.apply_batch(instance, r1["event_batch"])["applied"] is True
    ally_rc = instance.players["ally"]["character_sheet"]["ruleset_character"]
    gm_rc = instance.get_character_sheet("gm")["ruleset_character"]
    assert ally_rc["resources"]["temp_hp"] == 10 and "blessed" in ally_rc["conditions"]
    assert gm_rc["resources"].get("temp_hp", 0) == 0 and "blessed" not in (gm_rc.get("conditions") or {})
    assert ally_rc["conditions"]["blessed"]["expires_at_minute"] == 160
    assert not ally_rc.get("concentration")

    # 第 2 瓶给自己喝：挂到同一时刻 160 到期
    r2 = submit("exp-hero-2", HERO, PLAYER)
    assert r2["ok"] is True, r2
    assert engine.apply_batch(instance, r2["event_batch"])["applied"] is True
    gm_rc = instance.get_character_sheet("gm")["ruleset_character"]
    assert gm_rc["conditions"]["blessed"]["expires_at_minute"] == 160
    assert gm_rc["resources"]["temp_hp"] == 10

    # 世界钟推进 60 分钟后，用一瓶**非祝福**治疗药水触发探索自动清扫：
    # 两人的过期 blessed 都被 condition.removed 扫掉，而 10 点临时生命按仓库通用池保留。
    advance_world_time(instance, 60)
    trigger = submit("exp-heal-trigger", "item:potion_of_healing", PLAYER, SequenceRng([2, 3]))
    assert trigger["ok"] is True, trigger
    removed = [
        (e["target_id"], e.get("condition"), e.get("reason"))
        for e in trigger["event_batch"]["events"]
        if e["type"] == "condition.removed"
    ]
    assert ("player:gm", "blessed", "duration expired") in removed
    assert ("player:ally", "blessed", "duration expired") in removed
    assert engine.apply_batch(instance, trigger["event_batch"])["applied"] is True
    gm_rc = instance.get_character_sheet("gm")["ruleset_character"]
    ally_rc = instance.players["ally"]["character_sheet"]["ruleset_character"]
    assert "blessed" not in (gm_rc.get("conditions") or {})
    assert "blessed" not in (ally_rc.get("conditions") or {})
    assert gm_rc["resources"]["temp_hp"] == 10 and ally_rc["resources"]["temp_hp"] == 10


def test_skill_perception_delegates_window_offer_with_disadvantage_sources(
    runtime, bundle, monkeypatch,
) -> None:
    engine, instance = _cloak_setup(runtime, bundle)
    _advance_to(engine, instance, ALLY)
    captured: list[tuple[dict[str, Any], dict[str, Any]]] = []

    def _fake_offer(_instance: Any, _combat: Any, _roller: Any, check: dict, settlement: dict):
        captured.append((check, settlement))
        return {
            "decision_id": "dec-it30-test", "window_code": "test_offer",
            "actor_id": check["actor_id"], "assigned_to": "gm",
        }

    monkeypatch.setattr(engine, "_ability_check_window_offer", _fake_offer)
    result = engine.resolve_intent(instance, _perceive_intent(instance, tag="win"), SequenceRng([18, 3]))
    assert result["ok"] is True, result
    events = result["event_batch"]["events"]
    assert [e["type"] for e in events] == ["intent.submitted", "dnd2024.decision.pending"]
    assert len(captured) == 1
    held_check, settlement = captured[0]
    # 交给窗口暂存的 check 已带齐斗篷劣势来源与两颗骰，窗口结算不会丢掉它
    assert held_check["rolls"] == [18, 3]
    assert held_check["advantage_mode"] == "disadvantage"
    assert held_check["advantage_sources"] == [{"code": CLOAK, "mode": "disadvantage"}]
    assert settlement["kind"] == "ability_check"
