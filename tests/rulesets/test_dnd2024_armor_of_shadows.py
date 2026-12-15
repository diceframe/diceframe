"""Armor of Shadows: a free cast whose target is the caster, and nobody else.

The invocation's own text is the authority here.  Mage Armor keeps targeting
any willing creature when it is cast from a slot, and that effect row is shared
by both casts -- so the "on yourself" restriction cannot be written on the
spell.  It names the source that pays for the cast instead.  These tests fail
if the restriction moves back onto the shared effect, or if the free row
silently becomes an ordinary spell-slot route.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.invocation_effects import free_cast_self_only
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

import test_dnd2024_failed_d20_windows as failed
import test_dnd2024_free_casting as free_casting
import test_dnd2024_invocation_core as invocation_core

LOCALE = "en"
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"
INVOCATION = "feature:armor_of_shadows"
MAGE_ARMOR = "spell:mage_armor"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def resolver(runtime: Dnd2024Runtime) -> Dnd2024ClassFeatureResolver:
    return Dnd2024ClassFeatureResolver(runtime.load_bundle(LOCALE))


def _declared(resolver: Dnd2024ClassFeatureResolver) -> Any:
    return resolver.catalog.features_by_key[(WARLOCK, "armor_of_shadows")]


def test_the_declaration_is_the_srd_one_and_the_pool_offers_it(
    resolver: Dnd2024ClassFeatureResolver,
) -> None:
    declared = _declared(resolver)
    # SRD 5.2.1 原文没有 "Prerequisite" 行：1 级邪术师就能选。
    assert declared.minimum_level == 1
    assert declared.owner == WARLOCK
    assert declared.parameters["invocation_effect_status"] == "complete"
    assert declared.parameters["free_cast_slots"] == [
        "armor_of_shadows:1:unlimited:0:spell:mage_armor",
    ]
    assert declared.parameters["invocation_free_cast_self_only"] is True
    # 池子必须把它列进白名单：声明了却不在白名单里，玩家永远看不到（F-2 的
    # 反向校验，这里是数据一侧的同一件事）。
    pool = resolver.catalog.features_by_key[(WARLOCK, POOL)]
    assert INVOCATION in pool.choice.enabled_options


def test_the_restriction_is_not_written_on_the_shared_spell(
    runtime: Dnd2024Runtime,
) -> None:
    # 卡在池子之外：Mage Armor 的效果行由法师的普通施放共用，给它加
    # target_scope: self 会把法师的"碰一个自愿生物"一起改掉。
    effect = Dnd2024CombatCatalog.from_bundle(runtime.load_bundle(LOCALE)).spell_effects[
        "mage_armor"
    ]
    assert "target_scope" not in effect


def _cast_mage_armor(engine: Any, instance: Any, **intent: Any) -> dict[str, Any]:
    return invocation_core._cast(engine, instance, {
        "type": "cast_spell", "spell_ref": MAGE_ARMOR, "slot_level": 0,
        "target_id": "player:gm", **intent,
    })


def test_the_free_cast_reaches_the_caster() -> None:
    engine, instance = invocation_core._combat([INVOCATION])

    resolved = _cast_mage_armor(engine, instance)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert "mage_armored" in (canonical.get("conditions") or {})
    # 无限次的免槽行不扣次数；动作仍然要付。
    assert not any(
        event["type"] == "dnd2024.free_cast.spent"
        for event in resolved["event_batch"]["events"]
    )
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 0


def test_the_free_cast_refuses_any_target_but_the_caster() -> None:
    engine, instance = invocation_core._combat([INVOCATION])

    resolved = _cast_mage_armor(engine, instance, target_id="enemy:goblin-1")
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == "this free cast can only target the caster"
    # 被拒的施法什么都不付。
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 1


def test_the_free_row_is_not_a_spell_slot_route() -> None:
    # 免槽行让这个法术"可以施放"，不等于邪术师学会了它：用契约槽给盟友套
    # Mage Armor 是这次祈唤从未授予的能力。
    engine, instance = invocation_core._combat([INVOCATION])

    resolved = _cast_mage_armor(engine, instance, slot_level=1)
    assert resolved["ok"] is False
    assert invocation_core._refusal(resolved) == "this spell has no spell-slot route"
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 1
    assert not economy.get("slot_spell_cast")


def _warlock_sheet(runtime: Dnd2024Runtime, level: int = 2) -> dict[str, Any]:
    sheet = free_casting._sheet(runtime, WARLOCK, level)
    canonical = sheet["ruleset_character"]
    canonical.setdefault("features", {})["feature_choices"] = [{
        "owner": WARLOCK,
        "feature_id": POOL,
        "choice_id": "invocations",
        "selected_refs": [INVOCATION],
        "granted_level": level,
    }]
    return sheet


def _exploration_cast(
    engine: Any, instance: Any, *, slot_level: int = 0,
    target_ids: list[str] | None = None,
) -> dict[str, Any]:
    state = ruleset_runtime.state(instance)
    return engine.resolve_intent(instance, {
        "intent_id": f"armor-of-shadows-{state.get('version', 0)}",
        "type": "exploration.cast_spell",
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "expected_version": state.get("version", 0),
        "spell_ref": MAGE_ARMOR,
        "slot_level": slot_level,
        "target_ids": target_ids if target_ids is not None else ["player:gm"],
    }, failed.SequenceRng([4] * 16))


def test_exploration_lets_the_caster_arm_themselves(
    runtime: Dnd2024Runtime,
) -> None:
    _, instance = failed.monk_instance(runtime, _warlock_sheet(runtime))
    engine = runtime._exploration_engine(LOCALE)
    resolved = _exploration_cast(engine, instance)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert "mage_armored" in (canonical.get("conditions") or {})


def test_exploration_refuses_a_target_that_is_not_the_caster(
    runtime: Dnd2024Runtime,
) -> None:
    _, instance = failed.monk_instance(runtime, _warlock_sheet(runtime))
    engine = runtime._exploration_engine(LOCALE)
    resolved = _exploration_cast(engine, instance, target_ids=["enemy:goblin-1"])
    assert resolved["ok"] is False
    assert "only target the caster" in str(resolved.get("error") or "")


def test_exploration_has_no_slot_route_for_the_granted_spell(
    runtime: Dnd2024Runtime,
) -> None:
    _, instance = failed.monk_instance(runtime, _warlock_sheet(runtime))
    engine = runtime._exploration_engine(LOCALE)
    resolved = _exploration_cast(engine, instance, slot_level=1)
    assert resolved["ok"] is False
    assert "no spell-slot route" in str(resolved.get("error") or "")


def _spell_row(engine: Any, instance: Any, spell_ref: str) -> dict[str, Any]:
    option = next(
        item for item in engine.available_intents(instance, "gm")
        if item["type"] == "cast_spell"
    )
    return next(row for row in option["spells"] if row["spell_ref"] == spell_ref)


def test_the_panel_offers_no_other_target_for_the_self_limited_cast() -> None:
    engine, instance = invocation_core._combat([INVOCATION])
    row = _spell_row(engine, instance, MAGE_ARMOR)
    # 这名角色没有第二条施放路径，唯一的免槽行自限，所以面板把候选收成自己。
    assert row["target_scope"] == "self"
    assert row["available_slot_levels"] == [0]


def test_the_same_spell_keeps_its_ally_targets_for_a_wizard(
    runtime: Dnd2024Runtime,
) -> None:
    # 同一个 Mage Armor、同一张效果行：法师（法术精通）没有被这条祈唤限制，
    # 面板必须继续给出盟友。这条用例是"限制随来源走，不随法术走"的反证。
    sheet = free_casting._sheet(
        runtime, "class:wizard", 18, free_cast={"spell_mastery_1": MAGE_ARMOR},
    )
    engine, instance = free_casting._combat(runtime, sheet)
    row = _spell_row(engine, instance, MAGE_ARMOR)
    assert "target_scope" not in row
    # 法师的法术位路径不受影响：面板照旧列出真实槽位。
    assert 1 in row["available_slot_levels"]


class _FeatureBook:
    """Just enough of the resolver to answer the two questions the gate asks."""

    def __init__(self, owned: dict[str, dict[str, Any]]) -> None:
        self._owned = owned

    def has_feature(self, character: Any, feature_id: str) -> bool:
        return feature_id in self._owned

    def feature_value(
        self, character: Any, feature_id: str, key: str, default: Any = None,
    ) -> Any:
        return self._owned[feature_id].get(key, default)


def test_the_gate_follows_the_slot_that_pays_not_the_spell() -> None:
    rows = [
        {"spell_ref": MAGE_ARMOR, "slot_id": "self_only", "feature_id": "feature:self_only"},
        {"spell_ref": MAGE_ARMOR, "slot_id": "open", "feature_id": "feature:open"},
    ]
    book = _FeatureBook({
        "feature:self_only": {"invocation_free_cast_self_only": True},
        "feature:open": {},
    })

    assert free_cast_self_only(book, {}, rows, 0, MAGE_ARMOR, "self_only") is True
    # 同一法术的另一个来源不受牵连。
    assert free_cast_self_only(book, {}, rows, 0, MAGE_ARMOR, "open") is False
    # 用槽施放时没有"免槽行"这回事。
    assert free_cast_self_only(book, {}, rows, 1, MAGE_ARMOR, "self_only") is False
    # 没付任何一个槽（例如专长来源）时不猜。
    assert free_cast_self_only(book, {}, rows, 0, MAGE_ARMOR, "") is False
