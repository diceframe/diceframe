"""Review fixes for Goliath Giant Ancestry (legacy pools, reactions, chain, labels).

Covers:
* legacy saves missing ``resources.species`` fail closed in projection and are
  synced by reconciliation, after which settlement succeeds;
* Stone's Endurance / Storm's Thunder are offered on the unified damage
  settlement path (saving-throw and ongoing-tick damage) as "when you take
  damage", not only on attack-hit reactions;
* Storm's retaliation is deferred until the hit damage is committed through a
  ``next_decision`` chain, and never fires when the hit drops the defender;
* Frost's Chill uses its own species condition and coexists with Slow mastery;
* Giant Ancestry option labels come from the locale overlay per rule id;
* Cloud's Jaunt fails closed out of combat (field scope).
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.combat.check_modes import effective_speed
from src.rulesets.dnd2024.combat.reaction_spells import HIT_REACTION_DECISION
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin
from test_dnd2024_channel_control import (
    _apply,
    _canonical,
    _capability,
    _combat,
    _end_turn,
    _intent,
    _of_type,
    _setup,
    _start,
)
from test_dnd2024_species_trait_consumers import _sheet

_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")

_PLAYER = "player:gm"
_ENEMY = "enemy:goblin-1"
_POOL = "giant_ancestry"
_OPTIONS = ("cloud", "fire", "frost", "hill", "stone", "storm")
_TRIGGERS = {
    option: f"species:goliath:{_POOL}_{option}" for option in _OPTIONS
}


def _goliath(option: str) -> dict:
    return _sheet("goliath", {"giant_ancestry": option})


def _started(sheet: dict, *, enemies: list[dict] | None = None):
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=enemies)
    return engine, instance


def _species(instance) -> dict:
    return _canonical(instance)["resources"].get("species") or {}


def _pool(instance) -> dict:
    return _species(instance)[_POOL]


def _offered(engine, instance, capability_id: str) -> dict | None:
    for action in engine.available_intents(instance, "gm"):
        if (
            action.get("type") == "class_capability"
            and action.get("capability_id") == capability_id
        ):
            return action
    return None


def _enemy_hp(instance) -> int:
    return int(_combat(instance)["enemies"]["goblin-1"]["hp"])


def _con_modifier(instance) -> int:
    return ability_modifier(int(_canonical(instance)["abilities"]["con"]))


def _raw_species_spend(engine, instance, resource_id: str) -> dict:
    from src.rulesets.events import stable_batch_id

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"spend-missing-{version}",
        "type": "combat.message",
        "expected_version": version,
    }
    return engine.apply_batch(instance, {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"],
        "intent_type": "combat.message",
        "expected_version": version,
        "result_version": version + 1,
        "events": [{
            "type": "dnd2024.class_resource.spent",
            "actor_id": _PLAYER,
            "resource_id": resource_id,
            "amount": 1,
        }],
        "source_ref": "srd-5.2.1:p24-p27:playing-the-game",
    })


# ---------------------------------------------------------------------------
# 1. Legacy saves missing resources.species
# ---------------------------------------------------------------------------


def test_legacy_goliath_without_species_resources_fails_closed_and_reconciles() -> None:
    from src.rulesets.dnd2024.character.reconciliation import (
        Dnd2024CharacterStateReconciler,
    )
    from src.rulesets.events import EventBatchError

    sheet = deepcopy(_goliath("cloud"))
    sheet["ruleset_character"]["resources"].pop("species", None)
    engine, instance = _started(sheet)
    assert _offered(engine, instance, "giant_ancestry_cloud") is None
    assert _species(instance).get(_POOL) is None
    with pytest.raises(EventBatchError, match="species resource is not initialized"):
        _raw_species_spend(engine, instance, _POOL)

    reconciled = deepcopy(sheet)
    changed = Dnd2024CharacterStateReconciler(_BUNDLE).reconcile(reconciled)
    assert changed is not None
    assert reconciled["ruleset_character"]["resources"]["species"] == {
        _POOL: {
            "current": 2,
            "maximum": 2,
            "source_ref": _TRIGGERS["cloud"],
        },
    }
    assert Dnd2024CharacterStateReconciler(_BUNDLE).reconcile(reconciled) is None

    engine, instance = _started(reconciled)
    entry = _offered(engine, instance, "giant_ancestry_cloud")
    assert entry is not None and entry["available"] is True
    resolved = _capability(
        engine, instance, "giant_ancestry_cloud", teleport_distance=10,
    )
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent",
        "actor_id": _PLAYER,
        "resource_id": _POOL,
        "amount": 1,
    }]
    assert _pool(instance)["current"] == 1


# ---------------------------------------------------------------------------
# 2. Unified damage settlement path (saving throw + ongoing tick)
# ---------------------------------------------------------------------------


def _save_action_enemy() -> dict:
    enemy = goblin(hp=40)
    enemy["actions"] = [{
        "id": "save-0", "name": "Fire Breath", "kind": "save_action",
        "ability": "dex", "dc": 20,
        "on_fail": [{"damage": [{"dice": "1d8", "type": "fire"}]}],
    }]
    return enemy


def _enemy_save_action(engine, instance, *, rolls: list[int]) -> list[dict]:
    current = str(
        ruleset_runtime.state(instance)["combat"]["economy"].get("actor_id") or ""
    )
    if current != _ENEMY:
        _end_turn(engine, instance, _PLAYER)
    resolved = engine.resolve_intent(instance, _intent(
        instance, actor_id=_ENEMY, type="save_action",
        target_id=_PLAYER, action_id="save-0",
    ), SequenceRng(list(rolls)))
    return _apply(engine, instance, resolved)


def _species_reaction_decisions(instance) -> list[dict]:
    return [
        row for row in ruleset_runtime.state(instance)["combat"]["pending_decisions"]
        if row.get("kind") == "trigger_window"
    ]


def _resolve_species_reaction(
    engine, instance, decision: dict, option: str, *, rolls=(),
) -> list[dict]:
    extra = {}
    if option == "use":
        extra["offer_id"] = decision["offers"][0]["offer_id"]
    resolved = engine.resolve_intent(instance, _intent(
        instance, type="decision.resolve",
        decision_id=decision["decision_id"], option=option, **extra,
    ), SequenceRng(list(rolls)))
    return _apply(engine, instance, resolved)


def test_stone_endurance_reaction_is_offered_for_saving_throw_damage() -> None:
    engine, instance = _setup(_goliath("stone"))
    _start(engine, instance, enemies=[_save_action_enemy()])
    before_hp = int(_canonical(instance)["resources"]["hp"])
    con_mod = _con_modifier(instance)

    events = _enemy_save_action(engine, instance, rolls=[1, 8])
    check = next(
        row for row in events
        if row["type"] == "check.resolved" and row["kind"] == "saving_throw"
    )
    assert check["success"] is False
    # 被反应挂起的伤害事件不打进落地事件流/账本：HP 未变时，战报与事件
    # 消费方不能先看到一条已经发生了的伤害；决策收尾时才按最终值提交。
    assert not [
        row for row in events
        if row["type"] == "resource.changed" and row.get("resource") == "hp"
    ]
    ledger_events = ruleset_runtime.event_ledger(instance)[-1]["events"]
    assert not [
        row for row in ledger_events
        if row["type"] == "resource.changed" and row.get("resource") == "hp"
    ]
    pending_events = [
        row for row in ledger_events
        if row["type"] == "dnd2024.decision.pending"
    ]
    assert len(pending_events) == 1
    assert pending_events[0]["kind"] == "trigger_window"
    assert pending_events[0]["trigger"] == "after_damage"
    decisions = _species_reaction_decisions(instance)
    assert len(decisions) == 1
    decision = decisions[0]
    assert decision["max_picks"] == 1
    offer = decision["offers"][0]
    assert offer["kind"] == "feature"
    assert offer["name"] == "Stone's Endurance"
    assert offer["cost"] == {
        "slot": "reaction",
        "resources": [{"id": _POOL, "amount": 1}],
    }
    assert offer["payload"] == {
        "feature_id": _TRIGGERS["stone"],
        "rule_id": "giant_ancestry_stone",
        "trait_id": "giant_ancestry",
        "name": "Stone's Endurance",
        "mode": "reaction_defense",
        "effect_kind": "damage_reduction",
        "reduction_dice": "1d12",
        "reduction_ability": "con",
        "reduction_level_scale": 0,
        "class_level": 0,
        "redirect": {},
        "resource_id": _POOL,
        "resource_amount": 1,
        "source_kind": "species",
    }
    damage_event = decision["trigger_payload"]["damage_event"]
    assert damage_event["amount"] == 8
    assert damage_event["damage_type"] == "fire"
    assert damage_event["source_actor_id"] == _ENEMY
    assert int(_canonical(instance)["resources"]["hp"]) == before_hp
    assert _pool(instance)["current"] == 2
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1

    events = _resolve_species_reaction(
        engine, instance, decision, "use", rolls=[5],
    )
    reduced = next(
        event for event in events if event["type"] == "dnd2024.damage.reduced"
    )
    assert reduced["feature_id"] == _TRIGGERS["stone"]
    assert reduced["original_amount"] == 8
    assert reduced["reduction"] == max(0, 5 + con_mod)
    assert reduced["final_amount"] == max(0, 8 - (5 + con_mod))
    assert any(
        event["type"] == "dnd2024.reaction.spent" and event["actor_id"] == _PLAYER
        for event in events
    )
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent",
        "actor_id": _PLAYER,
        "resource_id": _POOL,
        "amount": 1,
    }]
    damage = next(
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("target_id") == _PLAYER
    )
    assert damage["amount"] == reduced["final_amount"]
    assert int(_canonical(instance)["resources"]["hp"]) == (
        before_hp - reduced["final_amount"]
    )
    assert _pool(instance)["current"] == 1
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0


def test_stone_endurance_decline_lands_the_original_saving_throw_damage() -> None:
    engine, instance = _setup(_goliath("stone"))
    _start(engine, instance, enemies=[_save_action_enemy()])
    before_hp = int(_canonical(instance)["resources"]["hp"])

    _enemy_save_action(engine, instance, rolls=[1, 8])
    decision = _species_reaction_decisions(instance)[0]
    events = _resolve_species_reaction(engine, instance, decision, "decline")
    assert not any(
        event["type"] == "dnd2024.reaction.spent" for event in events
    )
    assert not any(
        event["type"] == "dnd2024.class_resource.spent" for event in events
    )
    assert int(_canonical(instance)["resources"]["hp"]) == before_hp - 8
    assert _pool(instance)["current"] == 2
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1


def test_stone_endurance_reaction_is_offered_for_ongoing_tick_damage() -> None:
    from test_dnd2024_channel_control import _inject

    engine, instance = _started(_goliath("stone"))
    _inject(engine, instance, [{
        "type": "condition.applied",
        "target_id": _PLAYER,
        "condition": "searing_smite_burning",
        "duration": "combat",
        "source_actor_id": _ENEMY,
        "ticks": [{
            "at": "holder_turn_end", "damage": "1d6",
            "damage_type": "fire", "spell_level": 1, "slot_level": 1,
            "source_actor_id": _ENEMY,
        }],
    }])
    before_hp = int(_canonical(instance)["resources"]["hp"])
    _end_turn(engine, instance, _PLAYER)
    decisions = _species_reaction_decisions(instance)
    assert len(decisions) == 1
    assert decisions[0]["offers"][0]["name"] == "Stone's Endurance"
    assert int(_canonical(instance)["resources"]["hp"]) == before_hp

    events = _resolve_species_reaction(
        engine, instance, decisions[0], "use", rolls=[5],
    )
    reduced = next(
        event for event in events if event["type"] == "dnd2024.damage.reduced"
    )
    assert reduced["original_amount"] == 1
    assert reduced["final_amount"] == 0
    assert int(_canonical(instance)["resources"]["hp"]) == before_hp
    assert _pool(instance)["current"] == 1


def test_storm_thunder_reacts_to_saving_throw_damage_from_a_creature() -> None:
    engine, instance = _setup(_goliath("storm"))
    _start(engine, instance, enemies=[_save_action_enemy()])
    before_hp = int(_canonical(instance)["resources"]["hp"])
    enemy_before = _enemy_hp(instance)

    _enemy_save_action(engine, instance, rolls=[1, 8])
    decisions = _species_reaction_decisions(instance)
    assert len(decisions) == 1
    choice = decisions[0]["offers"][0]["payload"]
    assert choice["name"] == "Storm's Thunder"
    assert choice["effect_kind"] == "retaliate_damage"
    assert choice["retaliate_dice"] == "1d8"
    assert choice["retaliate_damage_type"] == "thunder"

    events = _resolve_species_reaction(
        engine, instance, decisions[0], "use", rolls=[5],
    )
    assert int(_canonical(instance)["resources"]["hp"]) == before_hp - 8
    assert _enemy_hp(instance) == enemy_before - 5
    thunder = next(
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("target_id") == _ENEMY
        and event.get("damage_type") == "thunder"
    )
    assert thunder["amount"] == 5
    assert thunder["feature_id"] == _TRIGGERS["storm"]
    assert thunder["source_actor_id"] == _PLAYER
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent",
        "actor_id": _PLAYER,
        "resource_id": _POOL,
        "amount": 1,
    }]
    assert _pool(instance)["current"] == 1
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0


def test_storm_thunder_applies_the_dealers_weakening_penalty() -> None:
    from test_dnd2024_channel_control import _inject

    engine, instance = _setup(_goliath("storm"))
    _start(engine, instance, enemies=[_save_action_enemy()])
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": _PLAYER,
        "condition": "weakening_breath_d6", "duration": "combat",
        "source_actor_id": _ENEMY,
    }])
    enemy_before = _enemy_hp(instance)

    _enemy_save_action(engine, instance, rolls=[1, 8])
    decisions = _species_reaction_decisions(instance)
    assert len(decisions) == 1
    # Storm's Thunder 1d8=5, the Goliath's weakening penalty 1d6=4.
    events = _resolve_species_reaction(
        engine, instance, decisions[0], "use", rolls=[5, 4],
    )
    thunder = next(
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("target_id") == _ENEMY
        and event.get("damage_type") == "thunder"
    )
    assert thunder["damage_roll_penalty"]["sources"] == [{
        "condition_id": "weakening_breath_d6",
        "dice": "-1d6", "rolls": [4], "total": -4,
    }]
    assert thunder["amount"] == 1
    assert _enemy_hp(instance) == enemy_before - 1


def test_storm_thunder_does_not_spend_or_retaliate_when_damage_drops_you() -> None:
    from test_dnd2024_channel_control import _inject

    engine, instance = _started(_goliath("storm"))
    _canonical(instance)["resources"]["hp"] = 5
    enemy_before = _enemy_hp(instance)
    _inject(engine, instance, [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": _PLAYER,
        "source_actor_id": _ENEMY,
        "delta": -10,
        "amount": 10,
        "damage_type": "fire",
    }])
    decisions = _species_reaction_decisions(instance)
    assert len(decisions) == 1
    refused = engine.resolve_intent(instance, _intent(
        instance, type="decision.resolve",
        decision_id=decisions[0]["decision_id"], option="use",
        offer_id=decisions[0]["offers"][0]["offer_id"],
    ), SequenceRng([5]))
    assert refused["ok"] is False
    assert "0 hit points" in str(refused.get("error") or "")
    assert int(_canonical(instance)["resources"]["hp"]) == 5
    events = _resolve_species_reaction(
        engine, instance, decisions[0], "decline",
    )
    assert not any(
        event["type"] == "dnd2024.reaction.spent" for event in events
    )
    assert not any(
        event["type"] == "dnd2024.class_resource.spent" for event in events
    )
    assert int(_canonical(instance)["resources"]["hp"]) == 0
    assert _enemy_hp(instance) == enemy_before
    assert _pool(instance)["current"] == 2
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1


# ---------------------------------------------------------------------------
# 3. Storm's Thunder deferred through the hit decision chain
# ---------------------------------------------------------------------------


def _chain_setup(option: str, *, hp: int | None = None):
    import test_dnd2024_cutting_words as cutting_words

    sheet = _goliath(option)
    if hp is not None:
        sheet["ruleset_character"]["resources"]["hp"] = hp
    bard = cutting_words._class_sheet(
        _RUNTIME, "class:bard",
        ["skill:performance", "skill:persuasion", "skill:stealth"],
        "equipment_package:bard_a", cutting_words.BARD_ABILITIES, 3,
    )
    engine, instance = cutting_words._combat(
        _RUNTIME, {"gm": sheet, "p2": bard}, rolls=[1, 1, 20], enemy_hp=40,
    )
    return cutting_words, engine, instance


def _resolve_pending(
    engine, instance, decision: dict, option: str, *,
    submitted_by: str = "gm", rolls=(), **extra,
) -> list[dict]:
    resolved = engine.resolve_intent(instance, {
        "intent_id": (
            f"resolve-{decision['decision_id']}-{option}-"
            f"{ruleset_runtime.state(instance)['version']}"
        ),
        "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": submitted_by,
        "decision_id": decision["decision_id"],
        "option": option,
        **extra,
    }, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _decline_cutting_words_check(cutting_words, engine, instance) -> dict:
    pending = ruleset_runtime.state(instance)["combat"]["pending_decisions"]
    decision = pending[0]
    assert decision["kind"] == "check_window"
    cutting_words._resolve(
        engine, instance, decision, "decline", by="p2", intent_id="decline-check",
    )
    pending = ruleset_runtime.state(instance)["combat"]["pending_decisions"]
    assert len(pending) == 1
    return pending[0]


def test_storm_retaliation_waits_for_the_damage_window_chain() -> None:
    cutting_words, engine, instance = _chain_setup("storm")
    cutting_words._enemy_attack(engine, instance, [15, 2], target_id=_PLAYER)
    reaction = _decline_cutting_words_check(cutting_words, engine, instance)
    assert reaction["kind"] == HIT_REACTION_DECISION
    assert reaction["next_decision"]["kind"] == "damage_window"
    choice = next(
        row for row in reaction["features"]
        if row["feature_id"] == _TRIGGERS["storm"]
    )
    assert choice["name"] == "Storm's Thunder"

    events = _resolve_pending(
        engine, instance, reaction, "feature",
        feature_id=_TRIGGERS["storm"],
    )
    assert not any(
        event["type"] in {"dnd2024.reaction.spent", "dnd2024.class_resource.spent"}
        for event in events
    )
    assert not any(
        event["type"] == "resource.changed"
        and event.get("damage_type") == "thunder"
        for event in events
    )
    pending = ruleset_runtime.state(instance)["combat"]["pending_decisions"]
    assert len(pending) == 1
    damage_window = pending[0]
    assert damage_window["kind"] == "damage_window"
    assert "deferred_species_retaliation" in damage_window
    assert _pool(instance)["current"] == 2
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1

    events = _resolve_pending(
        engine, instance, damage_window, "decline",
        submitted_by="p2", rolls=[5],
    )
    hit_index = next(
        index for index, event in enumerate(events)
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("target_id") == _PLAYER
    )
    hit = events[hit_index]
    assert hit["amount"] > 0
    thunder_index = next(
        index for index, event in enumerate(events)
        if event["type"] == "resource.changed"
        and event.get("target_id") == _ENEMY
        and event.get("damage_type") == "thunder"
    )
    thunder = events[thunder_index]
    assert thunder["amount"] == 5
    assert thunder["feature_id"] == _TRIGGERS["storm"]
    reaction_index = next(
        index for index, event in enumerate(events)
        if event["type"] == "dnd2024.reaction.spent"
    )
    assert hit_index < reaction_index < thunder_index
    assert _pool(instance)["current"] == 1
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0
    assert _enemy_hp(instance) == 35


def test_storm_chain_retaliation_is_skipped_when_the_hit_drops_the_defender() -> None:
    cutting_words, engine, instance = _chain_setup("storm", hp=3)
    enemy_before = _enemy_hp(instance)
    cutting_words._enemy_attack(engine, instance, [15, 2], target_id=_PLAYER)
    reaction = _decline_cutting_words_check(cutting_words, engine, instance)
    assert reaction["kind"] == HIT_REACTION_DECISION
    _resolve_pending(
        engine, instance, reaction, "feature",
        feature_id=_TRIGGERS["storm"],
    )
    damage_window = ruleset_runtime.state(instance)["combat"]["pending_decisions"][0]
    assert damage_window["kind"] == "damage_window"
    events = _resolve_pending(
        engine, instance, damage_window, "decline",
        submitted_by="p2", rolls=[5],
    )
    assert int(_canonical(instance)["resources"]["hp"]) == 0
    assert _enemy_hp(instance) == enemy_before
    assert not any(
        event["type"] in {"dnd2024.reaction.spent", "dnd2024.class_resource.spent"}
        for event in events
    )
    assert not any(
        event["type"] == "resource.changed"
        and event.get("damage_type") == "thunder"
        for event in events
    )
    assert _pool(instance)["current"] == 2
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1


# ---------------------------------------------------------------------------
# 4. Frost's Chill species condition + Slow mastery coexistence
# ---------------------------------------------------------------------------


def test_frost_chill_coexists_with_slow_mastery_condition() -> None:
    from test_dnd2024_channel_control import _inject
    from test_dnd2024_giant_ancestry import _choose, _rider_setup, _attack

    engine, instance = _rider_setup("frost")
    _inject(engine, instance, [{
        "type": "condition.applied",
        "target_id": _ENEMY,
        "condition": "slowed_10",
        "duration": "combat",
        "source_actor_id": _PLAYER,
        "feature_id": "weapon_mastery",
    }])
    base_speed = int(_combat(instance)["enemies"]["goblin-1"]["speed"])
    _attack(engine, instance, rolls=(15, 2))
    events = _choose(
        engine, instance, {"trigger_id": _TRIGGERS["frost"]}, rolls=[4],
    )
    applied = _of_type(events, "condition.applied")
    assert len(applied) == 1
    assert applied[0]["condition"] == "goliath_frost_chill"
    assert applied[0]["feature_id"] == _TRIGGERS["frost"]
    conditions = _combat(instance)["enemies"]["goblin-1"]["conditions"]
    assert set(conditions) >= {"slowed_10", "goliath_frost_chill"}
    assert conditions["slowed_10"]["feature_id"] == "weapon_mastery"
    assert conditions["goliath_frost_chill"]["feature_id"] == _TRIGGERS["frost"]
    assert conditions["goliath_frost_chill"]["duration"] == "attacker_next_turn_start"
    assert effective_speed(
        engine.catalog.conditions, conditions, base_speed,
    ) == base_speed - 20

    _end_turn(engine, instance, _PLAYER)
    _end_turn(engine, instance, _ENEMY)
    conditions = _combat(instance)["enemies"]["goblin-1"]["conditions"]
    assert "goliath_frost_chill" not in conditions
    assert "slowed_10" in conditions
    assert effective_speed(
        engine.catalog.conditions, conditions, base_speed,
    ) == base_speed - 10


# ---------------------------------------------------------------------------
# 5. Per-option localized labels
# ---------------------------------------------------------------------------


def test_giant_ancestry_option_labels_are_per_option_and_localized() -> None:
    from test_dnd2024_giant_ancestry import (
        _attack,
        _hit_player_reaction_setup,
        _hit_reaction,
        _reaction_choices,
        _rider_setup,
        _row,
    )

    expected_en = {
        "cloud": "Cloud's Jaunt",
        "fire": "Fire's Burn",
        "frost": "Frost's Chill",
        "hill": "Hill's Tumble",
        "stone": "Stone's Endurance",
        "storm": "Storm's Thunder",
    }
    expected_zh = {
        "cloud": "云之远迹",
        "fire": "火之灼烧",
        "frost": "霜之寒触",
        "hill": "山之倾覆",
        "stone": "石之坚韧",
        "storm": "风暴之雷",
    }
    zh_bundle = _RUNTIME.load_bundle("zh-CN")
    en_species = _BUNDLE.get("species", "goliath")
    zh_species = zh_bundle.get("species", "goliath")
    for option in _OPTIONS:
        rule_id = f"{_POOL}_{option}"
        assert en_species["labels"][rule_id] == expected_en[option]
        assert zh_species["labels"][rule_id] == expected_zh[option]

    # Bonus Action capability: Cloud's Jaunt.
    engine, instance = _started(_goliath("cloud"))
    entry = _offered(engine, instance, "giant_ancestry_cloud")
    assert entry is not None
    assert entry["label"] == "Cloud's Jaunt"
    assert entry["label"] != "Giant Ancestry"

    # On-hit rider rows: Fire / Frost / Hill.
    for option in ("fire", "frost", "hill"):
        engine, instance = _rider_setup(option)
        _attack(engine, instance, rolls=(15, 2))
        rider = _row(instance, _TRIGGERS[option])
        assert rider is not None
        assert rider["name"] == expected_en[option]

    # On-damaged reaction choices: Stone / Storm.
    for option in ("stone", "storm"):
        engine, instance = _hit_player_reaction_setup(option, enemy_hp=40)
        choice = next(
            row for row in _reaction_choices(engine, instance)
            if row["feature_id"] == _TRIGGERS[option]
        )
        assert choice["name"] == expected_en[option]


# ---------------------------------------------------------------------------
# 6. Cloud's Jaunt field scope fails closed
# ---------------------------------------------------------------------------


def test_cloud_jaunt_fails_closed_out_of_combat() -> None:
    from src.engine.game_instance import GameInstance
    from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
    from src.rulesets.dnd2024.field.scope import (
        FIELD_ACTION_UNSUPPORTED,
        UNSUPPORTED,
        classify,
    )
    from src.rulesets.dnd2024.features.combat import species_capability_projection
    from src.rulesets.dnd2024.play import EncounterAccess

    sheet = _goliath("cloud")
    owners, _labels, _definitions = species_capability_projection(
        _BUNDLE, sheet["ruleset_character"],
    )
    capabilities = {
        capability.id: capability
        for owner in owners for capability in owner.capabilities
    }
    decision = classify(
        {
            "type": "class_capability",
            "actor_id": _PLAYER,
            "capability_id": "giant_ancestry_cloud",
        },
        spell_effects={}, spells={}, capabilities=capabilities,
    )
    assert decision.kind == UNSUPPORTED
    assert decision.code == FIELD_ACTION_UNSUPPORTED
    assert decision.reason == "capability_kind_unsupported"

    instance = GameInstance(
        game_key=("test", "dnd2024-goliath-field", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Hero", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    engine = Dnd2024FieldEngine(_BUNDLE, EncounterAccess.sandbox())
    resolved = engine.resolve_intent(instance, {
        "intent_id": "field-cloud-jaunt",
        "type": "class_capability",
        "expected_version": 0,
        "submitted_by": "gm",
        "actor_id": _PLAYER,
        "capability_id": "giant_ancestry_cloud",
    }, SequenceRng([]))
    assert resolved["ok"] is False
    assert resolved["code"] == FIELD_ACTION_UNSUPPORTED
    pool = instance.get_character_sheet("gm")["ruleset_character"]["resources"][
        "species"
    ][_POOL]
    assert pool["current"] == 2
