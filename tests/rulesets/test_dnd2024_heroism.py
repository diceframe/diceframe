"""Heroism: a spell whose condition had no definition at all.

``spell_effects.heroism`` has always named ``condition: "heroism"`` while the
registry held no such entry.  Casting it still emitted a ``condition.applied``
for a code nothing declared, so both halves of the printed text were missing:
"immune to the Frightened condition" and "gains Temporary Hit Points equal to
your spellcasting ability modifier at the start of each of its turns".

The declaration goes where every other lasting spell effect lives -- a
``condition_effects`` entry of its own (``kind: "effect"``, ``source_ref``),
not a spell-only branch.  What is pinned:

* the entry is declared (its spell reference resolves, and the state is real);
* the cast bakes the caster's spellcasting ability modifier into the tick row
  (the turn boundary has no caster to look up);
* the temp HP is paid at the *start* of the holder's turn and not at the end,
  the condition survives the payout (``persist``), and the pool keeps the
  larger value rather than replacing it;
* Frightened is blocked as an immunity (a ``condition.blocked`` receipt, no
  state created) and nothing else is;
* shapes that cannot mean anything fail at load, not at the table.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.action_adapter import spell_ability_modifier
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.ongoing_effects import stamp_persistent_effect
from src.rulesets.dnd2024.combat.primitives import (
    CombatIntentError,
    canonical,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id

from test_dnd2024_paladin_auras import (
    apply_events,
    conditions_of,
    events_of,
    new_combat,
    real_cast,
)
from test_dnd2024_sp5_persistent_effects import _end_turn

# 15, 14, 13, 12, 10, 8 是标准阵列；魅力 15 → +2，圣武士的施法属性是魅力。
ABILITIES = {"str": 14, "dex": 10, "con": 13, "int": 8, "wis": 12, "cha": 15}
CHARISMA_MODIFIER = 2


def _heroism_combat():
    return new_combat(paladin_level=7, paladin_abilities=ABILITIES)


def _temp_hp(instance, uid: str = "gm") -> int:
    resources = canonical(instance.get_character_sheet(uid))["resources"]
    return int(resources.get("temp_hp", 0) or 0)


def _cast_heroism(engine, instance) -> dict:
    return real_cast(engine, instance, "gm", "spell:heroism", "player:gm")


def _applied_with_receipts(engine, instance, events: list[dict]) -> list[dict]:
    """Apply one raw event list and return the batch that actually landed.

    ``apply_batch`` filters immunity before the ledger sees anything, so the
    receipts (``condition.blocked``) exist only on its return value -- the
    request list still names the condition that never took.
    """

    version = int(ruleset_runtime.state(instance)["version"])
    intent = {
        "intent_id": f"test:{version}", "expected_version": version,
        "type": "gm_condition", "submitted_by": "gm",
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "gm_condition",
        "expected_version": version, "result_version": version + 1,
        "events": [
            {"type": "intent.submitted", "intent_type": "gm_condition",
             "actor_id": "player:gm", "submitted_by": "gm"},
            *events,
        ],
        "source_ref": "test",
    }
    result = engine.apply_batch(instance, batch)
    assert result["applied"], result
    return result["event_batch"]["events"]


def _frighten(engine, instance) -> list[dict]:
    return _applied_with_receipts(engine, instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "frightened", "source_actor_id": "enemy:goblin-1",
    }])


# --------------------------------------------------------------------------
# declaration
# --------------------------------------------------------------------------


def test_heroism_is_a_declared_state_with_a_named_source() -> None:
    _, engine, _ = _heroism_combat()
    entry = engine.catalog.effects["heroism"]

    assert entry["kind"] == "effect"
    assert entry["source_ref"] == "spell:heroism"
    assert entry["immune_conditions"] == ["frightened"]
    assert entry["tick"] == {
        "at": "holder_turn_start", "temp_hp": "spell_ability", "persist": True,
    }
    # 合并视图是解释器读的那一张：状态码必须在里面，而且与效果条目是同一条。
    assert engine.catalog.conditions["heroism"] == entry
    # 引用不再悬空：`spell_effects.heroism.condition` 指到的东西存在。
    assert (
        engine.catalog.spell_effects["heroism"]["condition"]
        in engine.catalog.conditions
    )


# --------------------------------------------------------------------------
# the cast stamps the caster's spellcasting modifier
# --------------------------------------------------------------------------


def test_the_cast_stamps_the_temp_hp_tick_with_the_casters_spellcasting_modifier() -> None:
    _, engine, instance = _heroism_combat()
    applied = [
        event for event in events_of(_cast_heroism(engine, instance))
        if event["type"] == "condition.applied" and event.get("condition") == "heroism"
    ]

    assert len(applied) == 1
    row = applied[0]["ticks"][0]
    # 键序是契约：`at` 在先，`persist` 只在声明时写、排在最后。
    assert list(row) == ["at", "temp_hp", "source_actor_id", "persist"]
    assert row == {
        "at": "holder_turn_start",
        "temp_hp": CHARISMA_MODIFIER,
        "source_actor_id": "player:gm",
        "persist": True,
    }
    # 读实例的那一侧也看得到（盖章写进 canonical 状态，不是只挂在事件上）。
    stored = conditions_of(engine, instance, "player:gm")["heroism"]
    assert stored["ticks"] == [row]


def test_the_modifier_is_the_cast_ability_not_the_highest_ability() -> None:
    """`spell_ability` 决定读哪一格；没有施法属性是 0，不是 KeyError。"""

    wizard = {
        "spell_ability": "int",
        "abilities": {"int": 8, "cha": 15, "wis": 14, "str": 15},
    }
    assert spell_ability_modifier(wizard) == -1
    assert spell_ability_modifier({"abilities": {"cha": 15}}) == 0


def test_a_temp_hp_tick_needs_its_caster_at_the_stamp() -> None:
    """没有施法者就没有"施法属性调整值"可烤——宁可报错也不写一个 0。"""

    _, engine, _ = _heroism_combat()
    applied: dict = {"condition": "heroism", "source_actor_id": "player:gm"}
    with pytest.raises(CombatIntentError):
        stamp_persistent_effect(
            applied, engine.catalog.effects["heroism"],
            {"conditions": {}}, "concentration", 1,
            now_minute=0, spell_level=1,
        )
    assert "ticks" not in applied


# --------------------------------------------------------------------------
# the turn-start payout
# --------------------------------------------------------------------------


def test_the_temp_hp_is_paid_at_the_start_of_the_holders_turn_only() -> None:
    _, engine, instance = _heroism_combat()
    _cast_heroism(engine, instance)

    # 自己回合结束时不是"回合开始"：不付款。
    gm_end = _end_turn(engine, instance, "player:gm")
    assert not [
        event for event in gm_end
        if event.get("type") == "resource.changed"
        and event.get("resource") == "temp_hp"
    ]
    assert _temp_hp(instance) == 0

    # 下一回合回到它自己：回合开始付款，条件留着（persist）。
    back = _end_turn(engine, instance, "enemy:goblin-1")
    grants = [
        event for event in back
        if event.get("type") == "resource.changed"
        and event.get("resource") == "temp_hp"
    ]
    assert grants == [{
        "type": "resource.changed", "resource": "temp_hp",
        "target_id": "player:gm", "source_actor_id": "player:gm",
        "delta": CHARISMA_MODIFIER, "amount": CHARISMA_MODIFIER,
    }]
    assert _temp_hp(instance) == CHARISMA_MODIFIER
    assert "heroism" in conditions_of(engine, instance, "player:gm")


def test_the_payout_keeps_a_larger_pool_and_does_not_replace_it() -> None:
    _, engine, instance = _heroism_combat()
    _cast_heroism(engine, instance)
    # 先带着更高的临时生命值（例如另一条来源给的）。
    apply_events(engine, instance, [{
        "type": "resource.changed", "resource": "temp_hp",
        "target_id": "player:gm", "delta": 5, "amount": 5,
    }])
    assert _temp_hp(instance) == 5

    _end_turn(engine, instance, "player:gm")
    events = _end_turn(engine, instance, "enemy:goblin-1")

    assert any(
        event.get("type") == "resource.changed"
        and event.get("resource") == "temp_hp"
        and event.get("amount") == CHARISMA_MODIFIER
        for event in events
    )
    assert _temp_hp(instance) == 5


# --------------------------------------------------------------------------
# the immunity
# --------------------------------------------------------------------------


def test_heroism_blocks_frightened_and_leaves_other_conditions_alone() -> None:
    _, engine, instance = _heroism_combat()
    _cast_heroism(engine, instance)

    _frighten(engine, instance)
    # 「拦截」不是「先落下再压住」：状态从未建立。
    assert "frightened" not in conditions_of(engine, instance, "player:gm")

    # 另一条条件照常落地：免疫点名的是 frightened，不是所有条件。
    apply_events(engine, instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "poisoned", "source_actor_id": "enemy:goblin-1",
    }])
    assert "poisoned" in conditions_of(engine, instance, "player:gm")


def test_the_block_receipt_names_the_state_that_granted_it() -> None:
    _, engine, instance = _heroism_combat()
    _cast_heroism(engine, instance)

    receipts = [
        event for event in _frighten(engine, instance)
        if event["type"] == "condition.blocked"
    ]

    assert receipts == [{
        "type": "condition.blocked",
        "target_id": "player:gm",
        "condition": "frightened",
        "reason": "immune",
        "blocked_by": "heroism",
        "source_actor_id": "enemy:goblin-1",
    }]


def test_without_heroism_frightened_lands() -> None:
    """对照组：同一位圣武士（7 级，还没有勇气光环）不带 heroism 时会中招。"""

    _, engine, instance = _heroism_combat()
    apply_events(engine, instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "frightened", "source_actor_id": "enemy:goblin-1",
    }])
    assert "frightened" in conditions_of(engine, instance, "player:gm")


# --------------------------------------------------------------------------
# load-time rejection
# --------------------------------------------------------------------------


def _catalog_with(mutate) -> Dnd2024CombatCatalog:
    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    entities = deepcopy(bundle.entities)
    effects = entities["combat_catalog"]["srd_combat_core"]["condition_effects"]
    mutate(effects["heroism"])
    return Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))


@pytest.mark.parametrize(
    "mutate",
    [
        # 值域只有 "spell_ability"：骰式与定值都会把"谁来算"推给作者。
        lambda entry: entry["tick"].update({"temp_hp": "1d4"}),
        lambda entry: entry["tick"].update({"temp_hp": 3}),
        # 一行 tick 不能既给临时血又造成伤害。
        lambda entry: entry["tick"].update({"damage": "1d6", "damage_type": "fire"}),
        # 免疫表：空、列自己、重复、拼错。
        lambda entry: entry.update({"immune_conditions": []}),
        lambda entry: entry.update({"immune_conditions": ["heroism"]}),
        lambda entry: entry.update({"immune_conditions": ["frightened", "frightened"]}),
        lambda entry: entry.update({"immune_conditions": ["frightend"]}),
    ],
)
def test_malformed_heroism_declarations_fail_closed(mutate) -> None:
    with pytest.raises(CombatCatalogError):
        _catalog_with(mutate)


def test_a_spell_naming_an_undeclared_condition_fails_at_load() -> None:
    """`heroism` 的悬空引用是一个装载期错误，不是运行时才发现的空壳。"""

    runtime = Dnd2024Runtime()
    bundle = runtime.load_bundle("en")
    entities = deepcopy(bundle.entities)
    effects = entities["combat_catalog"]["srd_combat_core"]["spell_effects"]
    effects["bless"] = {**effects["bless"], "condition": "blessd"}

    with pytest.raises(CombatCatalogError, match="bless"):
        Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))
