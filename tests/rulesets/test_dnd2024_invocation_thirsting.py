"""S0-F34b: Thirsting Blade / Devouring Blade -- attacks counted per weapon.

The SRD grants these "for your pact weapon only": the extra attacks are not
Extra Attack, so they are not a bigger number on the character -- they are a
number attached to one weapon.  These tests pin both halves of that sentence:
the bonded weapon reaches two (three with Devouring Blade), and any other
weapon in the same action still gets the class table's single attack.  A build
that only checked the total would pass while a dagger got the extra swing.

Every count below is read from the real economy after the batch lands, not from
the intent: the whole point of F34b is that the *engine* remembers whose turn
the remaining attacks belong to.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.attack_budget import attack_budget
from src.rulesets.dnd2024.features import option_pool
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

import test_dnd2024_invocation_core as core
from dnd2024_monk_common import addressed_weapon_ref

LOCALE = "en"
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"
PACT = "feature:pact_of_the_blade"
THIRSTING = "feature:thirsting_blade"
DEVOURING = "feature:devouring_blade"
CAPABILITY = "pact_weapon_bind"

SWORD = "item:longsword"
SICKLE = "item:sickle"
DAGGER = "item:dagger"
GOBLIN = "enemy:goblin-1"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def resolver(runtime: Dnd2024Runtime) -> Dnd2024ClassFeatureResolver:
    return Dnd2024ClassFeatureResolver(runtime.load_bundle(LOCALE))


# --------------------------------------------------------------------------
# fixtures


def _carry(instance: Any, runtime: Dnd2024Runtime, ref: str) -> None:
    """Put one more weapon in the character's hands, through the live layer."""

    sheet = instance.get_character_sheet("gm")
    sheet["equipment"].append({
        "name": ref, "item_ref": ref, "type": "weapon", "slot": "off_hand", "qty": 1,
    })
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(
        sheet, frozenset({"equipment"}),
    )


def _warlock(
    runtime: Dnd2024Runtime, *carried: str, level: int = 5,
    features: tuple[str, ...] = (PACT, THIRSTING), cha: int = 18,
) -> tuple[Any, Any]:
    """A Warlock of ``level`` with the given invocations, in combat.

    The target is given enough hit points to survive this file's attacks: the
    subject is *how many* attacks the action pays for, and a goblin that dies
    on the first one would silently answer a different question.
    """

    engine, instance = core._combat(list(features), level=level)
    for ref in carried:
        _carry(instance, runtime, ref)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["abilities"]["cha"] = cha
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(sheet, frozenset())
    state = ruleset_runtime.state(instance)["combat"]
    state["enemies"]["goblin-1"]["hp"] = 40
    state["enemies"]["goblin-1"]["max_hp"] = 40
    return engine, instance


def _bind(engine: Any, instance: Any, ref: str) -> dict[str, Any]:
    return core._cast(engine, instance, {
        "type": "class_capability", "capability_id": CAPABILITY, "item_ref": ref,
    })


def _attack(engine: Any, instance: Any, ref: str = SWORD, **intent: Any) -> dict[str, Any]:
    return core._cast(engine, instance, {
        "type": "attack",
        "weapon_ref": addressed_weapon_ref(instance, "player:gm", ref),
        "target_id": GOBLIN, **intent,
    }, rolls=[15, 4])


def _cost(resolved: dict[str, Any]) -> dict[str, Any]:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.attack.spent"
    )


def _budget(instance: Any) -> tuple[int, int]:
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    return (
        int(economy.get("attacks_remaining", 0) or 0),
        int(economy.get("pact_attacks_remaining", 0) or 0),
    )


def _hit(engine: Any, instance: Any, ref: str = SWORD) -> dict[str, Any]:
    """Attack, land the batch, return the cost event.  Fails if refused."""

    resolved = _attack(engine, instance, ref)
    assert resolved["ok"] is True, resolved
    event = _cost(resolved)
    engine.apply_batch(instance, resolved["event_batch"])
    return event


def _apply_events(instance: Any, engine: Any, events: list[dict[str, Any]]) -> None:
    version = ruleset_runtime.state(instance)["version"]
    applied = engine.apply_batch(instance, {
        "batch_id": f"batch_{uuid.uuid4().hex[:12]}",
        "intent_id": f"intent_{uuid.uuid4().hex[:12]}",
        "expected_version": version,
        "result_version": version + 1,
        "events": events,
    })
    assert applied["applied"] is True, applied


def _current(instance: Any) -> str:
    combat = ruleset_runtime.state(instance)["combat"]
    return str(combat["initiative"][combat["turn_index"]])


def _end_turn(engine: Any, instance: Any) -> None:
    actor_id = _current(instance)
    uid = "gm" if actor_id.startswith("enemy:") else actor_id.split(":", 1)[1]
    version = ruleset_runtime.state(instance)["version"]
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"end-{version}-{actor_id}", "type": "end_turn",
        "expected_version": version, "submitted_by": uid, "actor_id": actor_id,
    }, core.SequenceRng([]))
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])


def _next_turn(engine: Any, instance: Any, actor_id: str = "player:gm") -> None:
    _end_turn(engine, instance)
    for _ in range(12):
        if _current(instance) == actor_id:
            return
        _end_turn(engine, instance)
    raise AssertionError("the requested actor never got a turn")


# --------------------------------------------------------------------------
# 1-3: two attacks with the bonded weapon, and only with it


def test_thirsting_blade_attacks_twice_with_the_pact_weapon(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    applied = _bind(engine, instance, SWORD)
    assert applied["ok"] is True, applied
    engine.apply_batch(instance, applied["event_batch"])
    assert _budget(instance) == (0, 0)

    first = _hit(engine, instance, SWORD)
    # 这次动作值两次，其中一次只能用契约武器：两个数字一起进事件，
    # 归约才可能在第二击时知道剩下那一击的归属。
    assert first["attacks_per_action"] == 2
    assert first["pact_attacks_per_action"] == 1
    assert first["pact_weapon"] is True
    assert _budget(instance) == (1, 1)

    _hit(engine, instance, SWORD)
    assert _budget(instance) == (0, 0)

    third = _attack(engine, instance, SWORD)
    assert third["ok"] is False
    assert core._refusal(third) == "the Attack action is no longer available"


def test_another_weapon_cannot_pay_the_pact_weapons_second_attack(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, DAGGER)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])
    _hit(engine, instance, SWORD)

    refused = _attack(engine, instance, DAGGER)
    assert refused["ok"] is False
    # 不是"动作没了"：额度还在，只是它的归属不是匕首。两句话不能混用。
    assert core._refusal(refused) == (
        "the attacks left in this action are for your pact weapon only"
    )
    # 被拒的攻击不能留下任何记账。
    assert _budget(instance) == (1, 1)


def test_a_dagger_first_leaves_the_pact_weapon_nothing_to_spend(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, DAGGER)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    # 先打匕首：这一击开出的是职业表那份额度（一次），不是契约武器那份。
    dagger = _hit(engine, instance, DAGGER)
    assert dagger["attacks_per_action"] == 1
    assert "pact_attacks_per_action" not in dagger
    assert _budget(instance) == (0, 0)

    refused = _attack(engine, instance, SWORD)
    assert refused["ok"] is False
    assert core._refusal(refused) == "the Attack action is no longer available"


def test_without_a_bond_the_warlock_still_attacks_once(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    # 特性在，绑定不在：次数跟着绑定走，不跟着"选过这条祈唤"走。
    first = _hit(engine, instance, SWORD)
    assert first["attacks_per_action"] == 1
    assert "pact_weapon" not in first

    refused = _attack(engine, instance, SWORD)
    assert refused["ok"] is False
    assert core._refusal(refused) == "the Attack action is no longer available"


def test_the_bond_alone_does_not_buy_the_second_attack(
    runtime: Dnd2024Runtime,
) -> None:
    # 绑定与次数是两件事。这里 5 级、带着 Pact of the Blade、武器也绑上了，
    # 但记录里没有 Thirsting Blade：动作仍只付一次，而 `pact_weapon` 照样为真。
    # 少了这条，代码"读绑定"还是"读声明"两种写法都能过前四条。
    engine, instance = _warlock(runtime, SWORD, features=(PACT,))
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    first = _hit(engine, instance, SWORD)
    assert first["attacks_per_action"] == 1
    assert "pact_attacks_per_action" not in first
    assert first["pact_weapon"] is True
    assert _budget(instance) == (0, 0)


# --------------------------------------------------------------------------
# 5-6: Devouring Blade is three, and it is never four


def test_devouring_blade_makes_it_three(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(
        runtime, SWORD, level=12, features=(PACT, THIRSTING, DEVOURING),
    )
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    first = _hit(engine, instance, SWORD)
    assert first["attacks_per_action"] == 3
    assert first["pact_attacks_per_action"] == 2
    assert _budget(instance) == (2, 2)

    _hit(engine, instance, SWORD)
    _hit(engine, instance, SWORD)
    assert _budget(instance) == (0, 0)

    refused = _attack(engine, instance, SWORD)
    assert refused["ok"] is False
    assert core._refusal(refused) == "the Attack action is no longer available"


def test_devouring_blade_never_stacks_with_another_extra_attack(
    runtime: Dnd2024Runtime, resolver: Dnd2024ClassFeatureResolver,
) -> None:
    engine, instance = _warlock(
        runtime, SWORD, level=12, features=(PACT, THIRSTING, DEVOURING),
    )
    character = instance.get_character_sheet("gm")["ruleset_character"]
    bonded = {"weapon_ref": SWORD, "pact_weapon": True}

    # 职业表已经是三次（Fighter 11 的 Extra Attack (2)）：两者取最大，不相加。
    assert attack_budget(resolver, character, bonded, 3) == (3, 0)
    # 职业表只有一次：三次里只有两次是契约武器专款。
    assert attack_budget(resolver, character, bonded, 1) == (3, 2)
    # 别的武器一份也不拿。
    assert attack_budget(resolver, character, {"weapon_ref": SWORD}, 1) == (1, 0)


# --------------------------------------------------------------------------
# 7: what does *not* spend this budget


def test_a_granted_strike_is_not_paid_from_the_action_budget(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])
    _hit(engine, instance, SWORD)
    assert _budget(instance) == (1, 1)

    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, "player:gm")
    # 用一把*不是*契约武器的武器来问：契约武器的攻击本身当然允许。
    intent = {
        "type": "attack",
        "weapon_ref": addressed_weapon_ref(instance, "player:gm", DAGGER),
        "target_id": GOBLIN,
    }
    # 借机、武艺/疾风连击与授予攻击都不产出 attack.spent，因此也不从这份
    # 额度里付款；调用方用 spends_attack_action 说清楚自己属于哪一类。
    engine._validate_attack(
        instance, combat, intent, actor, spends_attack_action=False,
    )
    with pytest.raises(Exception) as error:
        engine._validate_attack(instance, combat, intent, actor)
    assert "for your pact weapon only" in str(error.value)
    # 两次校验都不动账本：校验是无副作用的。
    assert _budget(instance) == (1, 1)


# --------------------------------------------------------------------------
# 12: the budget follows the bond


def test_rebinding_moves_the_extra_attack_to_the_new_weapon(
    runtime: Dnd2024Runtime,
) -> None:
    # 术士初始包自带一把 sickle：它只出现一次，正好可以当第二把契约武器，
    # 不需要再造一件（同 ref 两件会被绑定判据拒掉）。
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    _next_turn(engine, instance)
    swapped = _bind(engine, instance, SICKLE)
    assert swapped["ok"] is True, swapped
    engine.apply_batch(instance, swapped["event_batch"])

    first = _hit(engine, instance, SICKLE)
    assert first["attacks_per_action"] == 2
    assert _budget(instance) == (1, 1)
    _hit(engine, instance, SICKLE)
    assert _budget(instance) == (0, 0)

    # 旧武器立刻退回职业表那一次：额度读的是当前绑定，不是"曾经绑过"。
    _next_turn(engine, instance)
    old = _hit(engine, instance, SWORD)
    assert old["attacks_per_action"] == 1
    assert "pact_weapon" not in old


# --------------------------------------------------------------------------
# 10-11: the pool refuses them without their prerequisite


def _pool_reasons(
    runtime: Dnd2024Runtime, *, level: int, owned: tuple[str, ...],
) -> dict[str, list[str]]:
    bundle = runtime.load_bundle(LOCALE)
    resolver = Dnd2024ClassFeatureResolver(bundle)
    parent = resolver.catalog.features_by_key[(WARLOCK, POOL)]
    combat = bundle.get("combat_catalog", "srd_combat_core") or {}
    spells = {
        row["id"]: row
        for row in (bundle.get("spell_catalog", "srd_spells") or {}).get("spells") or []
    }
    plan = option_pool.plan_pool(
        resolver=resolver,
        definition=parent,
        character={
            "build": {"level": level, "class_levels": []},
            "features": {"feature_choices": [{
                "owner": WARLOCK, "feature_id": POOL, "choice_id": "invocations",
                "selected_refs": list(owned), "granted_level": level,
            }]},
            "spellcasting": {"class": {"cantrip_refs": list(core.CANTRIPS)}},
        },
        target_level=level,
        track_total=10,
        submitted=None,
        replacement=None,
        spells=spells,
        spell_effects=combat.get("spell_effects") or {},
    )
    assert plan.requirement is not None
    return {row["value"]: row["unavailable_reasons"] for row in plan.requirement["options"]}


def test_thirsting_blade_needs_pact_of_the_blade(runtime: Dnd2024Runtime) -> None:
    reasons = _pool_reasons(runtime, level=5, owned=())
    # 5 级够，前置不够：理由必须说得出是哪一条，而不是笼统地"不可选"。
    assert reasons["feature:thirsting_blade"] == ["prerequisite_invocation"]
    # Devouring 还多一条等级理由（12 级）。
    assert reasons["feature:devouring_blade"] == [
        "level", "prerequisite_invocation",
    ]

    with_pact = _pool_reasons(runtime, level=5, owned=(PACT,))
    assert with_pact["feature:thirsting_blade"] == []


def test_devouring_blade_needs_thirsting_blade(runtime: Dnd2024Runtime) -> None:
    reasons = _pool_reasons(runtime, level=12, owned=(PACT,))
    assert reasons["feature:devouring_blade"] == ["prerequisite_invocation"]

    with_thirsting = _pool_reasons(runtime, level=12, owned=(PACT, THIRSTING))
    assert with_thirsting["feature:devouring_blade"] == []


def test_the_three_blades_have_names_in_both_locales(
    runtime: Dnd2024Runtime,
) -> None:
    """F34a/F34b 新加的三个 id 一度没有任何 label。

    `labels.get(key, key)` 会把缺失回落成蛇形 id，于是选祈唤的面板上原本显示的是
    `pact_of_the_blade` 而不是「刃之魔契」——中英两套词表同时缺，不是中文翻译缺口。
    这条测试钉住三个 id 在 content（英文兜底）与两套 locale 里都有名字。
    """
    expected = {
        "pact_of_the_blade": ("Pact of the Blade", "刃之魔契"),
        "thirsting_blade": ("Thirsting Blade", "饥渴魔刃"),
        "devouring_blade": ("Devouring Blade", "灭世魔刃"),
    }
    for locale in ("en", "zh-CN"):
        catalog = runtime.load_bundle(locale).get(
            "class_feature_catalog", "srd_class_features",
        )
        index = 1 if locale == "zh-CN" else 0
        for feature_id, names in expected.items():
            assert catalog["labels"][feature_id] == names[index]
            # 回落成 id 就说明这条根本没进词表，而不是译名不同。
            assert catalog["labels"][feature_id] != feature_id


def test_action_surge_opens_a_new_budget_instead_of_spending_the_pact_one(
    runtime: Dnd2024Runtime,
) -> None:
    """The two readers must agree when Action Surge and old attacks coexist.

    A Warlock who attacked once with the bonded weapon still has one attack
    left in the action, and it is bonded-weapon only.  Spending Action Surge
    then attacking with another weapon is legal: the surge pays for a *new*
    Attack action.  Checking only "is there an action pool" let validation pass
    while the reducer spent the old bonded-only allowance and raised; it also
    left ``surge_action`` unspent.
    """

    engine, instance = _warlock(runtime, SWORD, DAGGER)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])
    _hit(engine, instance, SWORD)
    assert _budget(instance) == (1, 1)

    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    # Action Surge 已经付过：它留下的池子就在这里，等价于能力已结算。
    economy["surge_action"] = 1

    resolved = _attack(engine, instance, DAGGER)
    assert resolved["ok"] is True, resolved
    cost = _cost(resolved)
    assert cost["resource"] == "surge_action"
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    assert ruleset_runtime.state(instance)["combat"]["economy"]["surge_action"] == 0
    assert _budget(instance) == (0, 0)


def test_a_granted_unarmed_strike_validates_without_the_action_budget(
    runtime: Dnd2024Runtime,
) -> None:
    """The granted-strike validation path must pass ``spends_attack_action=False``.

    ``test_a_granted_strike_is_not_paid_from_the_action_budget`` calls
    ``_validate_attack`` directly with the flag; it never exercised
    ``_validate_capability_unarmed_strike``, the function that actually has to
    pass it.  With the action's remainder bonded-weapon only, a granted
    unarmed strike (Monk's Bonus Unarmed Strike / Flurry) must still validate:
    it spends the Bonus Action, not the Attack action.
    """

    from src.rulesets.dnd2024.features.models import (
        CapabilityAction,
        CapabilityCost,
        FeatureCapability,
    )

    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])
    _hit(engine, instance, SWORD)
    assert _budget(instance) == (1, 1)

    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, "player:gm")
    capability = FeatureCapability(
        id="bonus_unarmed_strike",
        feature_id="feature:martial_arts",
        cost=CapabilityCost(slot="bonus_action"),
        requires_hostile_target=True,
        actions=(CapabilityAction(kind="unarmed_strike", count=1),),
    )
    engine._validate_capability_unarmed_strike(
        instance, combat, {}, actor, capability, GOBLIN,
    )
