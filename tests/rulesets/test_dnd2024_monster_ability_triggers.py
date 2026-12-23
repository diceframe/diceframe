"""MONSTER-ABILITIES S1: passive roll consumers, on_hit / on_damaged, uses ledger.

Drives the real engine per intent and checks the event ledger: the rule events
carry ``source_feature`` (``rule_source_code``: a migrated ``trait_id`` or
``trait:<rule_id>``), the ledger lives in ``enemy["usage"]["ability_rules"]``,
and every failed path leaves uses, dice and events untouched.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.ability_rules import (
    RULE_CASCADE_LIMIT,
    AbilityRuleContext,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id

MULTI_TWO_CLAWS = [{
    "id": "multiattack", "name": "Multiattack", "kind": "multiattack",
    "repeat": {"attack_id": "claw-0", "count": 2},
}]


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum, (minimum, value, maximum)
        return value


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _instance(preset_id: str = "stalwart_guardian") -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "monster-ability-triggers", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, preset_id, "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _enemy(
    rules: list[dict] | None = None, *,
    hp: int = 40, damage: str = "1d6+2", dmg_type: str = "slashing",
    attacks: list[dict] | None = None, actions: list[dict] | None = None,
    traits: list[dict] | None = None, idx: int = 1, position: int = 5,
    armor_class: int = 13, attack_bonus: int = 30,
    size: str = "medium", creature_type: str = "fiend",
) -> dict:
    row: dict = {
        "id": f"fiend-{idx}", "name": "Fiend", "hp": hp, "armor_class": armor_class,
        "speed": 30, "position": position,
        "initiative_modifier": 10 if idx == 1 else 0, "size": size,
        "creature_type": creature_type,
        "abilities": {
            "str": 14, "dex": 12, "con": 14, "int": 10, "wis": 12, "cha": 12,
        },
        "saving_throws": {},
        "attacks": attacks if attacks is not None else [{
            "id": "claw-0", "name": "Claw", "attack_bonus": attack_bonus,
            "damage": [{"dice": damage, "type": dmg_type}],
            "range": 5, "long_range": 5,
        }],
        "traits": traits or [],
        "ability_rules": rules or [],
    }
    if actions is not None:
        row["actions"] = actions
    return row


def _version(instance: GameInstance) -> int:
    return int(ruleset_runtime.state(instance)["version"])


def _events(engine, instance, intent: dict, rng) -> list[dict]:
    if isinstance(rng, list):
        rng = SequenceRng(list(rng))
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved.get("ok") is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied.get("applied") is True, applied
    return resolved["event_batch"]["events"]


def _start(engine, instance, enemies: list[dict], rolls: list[int],
           positions: dict | None = None) -> list[dict]:
    intent: dict = {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm", "enemies": enemies,
    }
    if positions is not None:
        intent["player_positions"] = positions
    return _events(engine, instance, intent, SequenceRng(list(rolls)))


def _enemy_attack(engine, instance, rolls, *, actor="enemy:fiend-1",
                  target="player:gm", attack_id="claw-0", rng=None) -> list[dict]:
    intent = {
        "intent_id": f"atk-{_version(instance)}", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": actor, "target_id": target, "attack_id": attack_id,
    }
    return _events(engine, instance, intent, rng if rng is not None else list(rolls))


def _player_attack(engine, instance, rolls, *, rng=None) -> list[dict]:
    intent = {
        "intent_id": f"patk-{_version(instance)}", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": "enemy:fiend-1",
        "weapon_ref": "unarmed_strike",
    }
    return _events(engine, instance, intent, rng if rng is not None else list(rolls))


def _multiattack(engine, instance, rolls) -> list[dict]:
    intent = {
        "intent_id": f"ma-{_version(instance)}", "type": "multiattack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:fiend-1", "target_id": "player:gm",
        "action_id": "multiattack",
    }
    return _events(engine, instance, intent, list(rolls))


def _move(engine, instance, distance: int = 20) -> list[dict]:
    intent = {
        "intent_id": f"move-{_version(instance)}", "type": "move",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:fiend-1", "distance": distance,
    }
    return _events(engine, instance, intent, SequenceRng([]))


def _end_turn(engine, instance, actor_id: str, rolls=()) -> list[dict]:
    intent = {
        "intent_id": f"end-{actor_id}-{_version(instance)}", "type": "end_turn",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": actor_id,
    }
    return _events(engine, instance, intent, SequenceRng(list(rolls)))


def _inject(engine, instance, events: list[dict]) -> None:
    version = _version(instance)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _enemy_state(instance, idx: int = 1) -> dict:
    return _combat(instance)["enemies"][f"fiend-{idx}"]


def _of(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _hp(events: list[dict], target_id: str) -> list[dict]:
    return [
        event for event in _of(events, "resource.changed")
        if event.get("target_id") == target_id and event.get("resource", "hp") == "hp"
    ]


def _rule_hp(events: list[dict], feature: str) -> list[dict]:
    return [
        event for event in _of(events, "resource.changed")
        if event.get("resource", "hp") == "hp"
        and event.get("source_feature") == feature
    ]


def _featured(events: list[dict]) -> list[dict]:
    """Rule-produced effect events (the ledger's own used event excluded)."""

    return [
        event for event in events
        if "source_feature" in event
        and not str(event.get("type") or "").startswith("dnd2024.ability_rule.")
    ]


def _saves(events: list[dict]) -> list[dict]:
    return [
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "saving_throw"
    ]


def _player_attack_check(events: list[dict]) -> dict:
    return next(
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "attack"
    )


def _player_resources(instance) -> dict:
    return instance.players["gm"]["character_sheet"]["ruleset_character"]["resources"]


# ---------------------------------------------------------------------------
# Fixtures shared by several rule families
# ---------------------------------------------------------------------------

PACK_RULE = [{
    "id": "pack_leader", "name": "Pack Leader", "text": "Hunts in a pack.",
    "trigger": "passive",
    "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
    "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
}]
PACK_AS_MIGRATED = [{
    "id": "pack_tactics", "trait_id": "pack_tactics", "trigger": "passive",
    "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
    "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
}]
SAVE_RULE = [{
    "id": "warded", "name": "Warded", "text": "Warded against spells.",
    "trigger": "passive", "when": {"roll": "save", "against": "spell"},
    "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
}]
SAVE_AS_MIGRATED = [{
    "id": "magic_resistance", "trait_id": "magic_resistance", "trigger": "passive",
    "when": {"roll": "save", "against": "spell"},
    "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
}]
FLUTTER_RULE = [{
    "id": "flutter", "name": "Flutter", "text": "Never provokes.",
    "trigger": "passive", "effects": [{"modifier": {"opportunity_attacks": "none"}}],
}]


# ---------------------------------------------------------------------------
# 1. Passive rules: attack rolls
# ---------------------------------------------------------------------------


def test_passive_attack_rule_grants_advantage_with_an_ally_beside_the_target() -> None:
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(PACK_RULE), _enemy(idx=2, position=5)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 3])

    check = _player_attack_check(events)
    assert check["advantage_mode"] == "advantage"
    assert [row["code"] for row in check["advantage_sources"]] == ["trait:pack_leader"]


def test_passive_attack_rule_needs_an_ally_within_5ft() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(PACK_RULE)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2])

    check = _player_attack_check(events)
    assert check["advantage_mode"] == ""
    assert check["advantage_sources"] == []
    assert check["rolls"] == [15]


def test_pack_tactics_trait_alone_uses_the_default_declaration() -> None:
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(traits=[{"id": "pack_tactics"}]), _enemy(idx=2, position=5)],
           [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 3])

    check = _player_attack_check(events)
    assert check["advantage_mode"] == "advantage"
    assert [row["code"] for row in check["advantage_sources"]] == ["pack_tactics"]


def test_passive_attack_rule_then_default_pack_tactics_report_in_order() -> None:
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(PACK_RULE, traits=[{"id": "pack_tactics"}]),
            _enemy(idx=2, position=5)],
           [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 3])

    check = _player_attack_check(events)
    assert [row["code"] for row in check["advantage_sources"]] == [
        "trait:pack_leader", "pack_tactics",
    ]


def test_explicit_pack_tactics_rule_replaces_the_default_declaration() -> None:
    # An explicit trait_id=pack_tactics row replaces the default declaration:
    # the rule is the only source (reported once), and if the explicit row
    # grants no advantage the trait grants none either.
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(PACK_AS_MIGRATED, traits=[{"id": "pack_tactics"}]),
            _enemy(idx=2, position=5)],
           [1, 20])
    events = _enemy_attack(engine, instance, [15, 2, 3])
    check = _player_attack_check(events)
    assert [row["code"] for row in check["advantage_sources"]] == ["pack_tactics"]
    assert check["advantage_mode"] == "advantage"

    static_row = [{
        "id": "pack_tactics", "trait_id": "pack_tactics", "trigger": "passive",
        "effects": [{"modifier": {"armor_class": 1}}],
    }]
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(static_row, traits=[{"id": "pack_tactics"}]),
            _enemy(idx=2, position=5)],
           [1, 20])
    events = _enemy_attack(engine, instance, [15, 2])
    check = _player_attack_check(events)
    assert check["advantage_sources"] == []
    assert engine._actor_view(instance, _combat(instance), "enemy:fiend-1")[
        "armor_class"
    ] == 14


# ---------------------------------------------------------------------------
# 2. Passive rules: saving throws
# ---------------------------------------------------------------------------


def _saves_for(engine, instance, *, against_spell: bool) -> tuple[dict, dict]:
    combat = _combat(instance)
    view = engine._actor_view(instance, combat, "enemy:fiend-1")
    rolls = [3, 18] if against_spell else [3]
    spell = engine._saving_throw_check(
        instance, combat, view, "enemy:fiend-1", "dex", 15, "player:gm",
        [], SequenceRng(list(rolls)), against_spell=against_spell,
    )
    plain = engine._saving_throw_check(
        instance, combat, view, "enemy:fiend-1", "dex", 15, "player:gm",
        [], SequenceRng([3]),
    )
    return spell, plain


def test_passive_save_rule_grants_advantage_only_against_spells() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(SAVE_RULE)], [1, 20])

    spell, _plain = _saves_for(engine, instance, against_spell=True)

    assert spell["advantage_mode"] == "advantage"
    assert [row["code"] for row in spell["advantage_sources"]] == ["trait:warded"]
    assert spell["rolls"] == [3, 18]

    combat = _combat(instance)
    view = engine._actor_view(instance, combat, "enemy:fiend-1")
    breathing = engine._saving_throw_check(
        instance, combat, view, "enemy:fiend-1", "dex", 15, "player:gm",
        [], SequenceRng([3]),
    )
    assert breathing.get("advantage_mode") is None
    assert breathing.get("advantage_sources") in (None, [])
    assert breathing["rolls"] == [3]


def test_magic_resistance_trait_alone_uses_the_default_declaration() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(traits=[{"id": "magic_resistance"}])], [1, 20])

    spell, _plain = _saves_for(engine, instance, against_spell=True)

    assert [row["code"] for row in spell["advantage_sources"]] == ["magic_resistance"]


def test_passive_save_rule_then_default_magic_resistance_report_in_order() -> None:
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(SAVE_RULE, traits=[{"id": "magic_resistance"}])], [1, 20])

    spell, _plain = _saves_for(engine, instance, against_spell=True)

    assert [row["code"] for row in spell["advantage_sources"]] == [
        "trait:warded", "magic_resistance",
    ]


def test_explicit_magic_resistance_rule_replaces_the_default_declaration() -> None:
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(SAVE_AS_MIGRATED, traits=[{"id": "magic_resistance"}])], [1, 20])
    spell, _ = _saves_for(engine, instance, against_spell=True)
    assert [row["code"] for row in spell["advantage_sources"]] == ["magic_resistance"]

    static_row = [{
        "id": "magic_resistance", "trait_id": "magic_resistance",
        "trigger": "passive", "effects": [{"modifier": {"armor_class": 1}}],
    }]
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(static_row, traits=[{"id": "magic_resistance"}])], [1, 20])
    spell, _ = _saves_for(engine, instance, against_spell=True)
    combat = _combat(instance)
    view = engine._actor_view(instance, combat, "enemy:fiend-1")
    breathing = engine._saving_throw_check(
        instance, combat, view, "enemy:fiend-1", "dex", 15, "player:gm",
        [], SequenceRng([3]), against_spell=True,
    )
    assert breathing.get("advantage_sources") in (None, [])
    assert breathing["rolls"] == [3]


# ---------------------------------------------------------------------------
# 3. Passive rules: opportunity attacks
# ---------------------------------------------------------------------------


def _pending_kinds(events: list[dict]) -> list[str]:
    return [
        str(event.get("kind")) for event in _of(events, "dnd2024.decision.pending")
    ]


def test_passive_opportunity_attacks_none_waives_the_opportunity_attack() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(FLUTTER_RULE)], [1, 20])

    events = _move(engine, instance, 20)

    assert _pending_kinds(events) == []
    assert _of(events, "dnd2024.position.changed")


def test_flyby_trait_alone_uses_the_default_declaration() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(traits=[{"id": "flyby"}])], [1, 20])

    events = _move(engine, instance, 20)

    assert _pending_kinds(events) == []


def test_explicit_flyby_rule_suppresses_the_default_waiver() -> None:
    static_row = [{
        "id": "flyby", "trait_id": "flyby", "trigger": "passive",
        "effects": [{"modifier": {"armor_class": 1}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(static_row, traits=[{"id": "flyby"}])], [1, 20])

    events = _move(engine, instance, 20)

    assert _pending_kinds(events) == ["opportunity_attack"]


def test_explicit_flyby_rule_with_opportunity_attacks_none_waives() -> None:
    waiving = [{
        "id": "flyby", "trait_id": "flyby", "trigger": "passive",
        "effects": [{"modifier": {"opportunity_attacks": "none"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(waiving, traits=[{"id": "flyby"}])], [1, 20])

    events = _move(engine, instance, 20)

    assert _pending_kinds(events) == []


def test_without_flyby_or_rule_leaving_reach_provokes() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy()], [1, 20])

    events = _move(engine, instance, 20)

    assert _pending_kinds(events) == ["opportunity_attack"]


# ---------------------------------------------------------------------------
# 4. on_hit rules
# ---------------------------------------------------------------------------


def test_on_hit_appends_damage_after_the_weapon_hit() -> None:
    rules = [{
        "id": "zap", "name": "Zap", "text": "Zaps.", "trigger": "on_hit",
        "effects": [{"damage": {"dice": "1d6", "type": "fire"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 4])

    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.attack.spent", "check.resolved",
        "resource.changed", "resource.changed",
    ]
    main, rule = events[3], events[4]
    assert main["delta"] == -4 and main["damage_type"] == "slashing"
    assert "source_feature" not in main
    assert rule == {
        "type": "resource.changed", "resource": "hp",
        "target_id": "player:gm", "delta": -4, "amount": 4,
        "damage_type": "fire", "critical": False, "rolls": [4],
        "source_actor_id": "enemy:fiend-1", "source_feature": "trait:zap",
    }
    assert not _of(events, "dnd2024.ability_rule.used")
    assert _enemy_state(instance).get("usage") is None
    assert _player_resources(instance)["hp"] == 4


VENOM = [{
    "id": "venom", "name": "Venom", "text": "Bite poisons.", "trigger": "on_hit",
    "when": {"attack_kind": "melee"}, "uses": {"per_turn": True},
    "effects": [
        {
            "gate": {"save": {"ability": "con", "dc": 12}},
            "damage": {
                "dice": "1d6", "type": "poison", "half_on_success": True,
            },
        },
        {"condition": {"code": "poisoned"}},
    ],
}]


def test_on_hit_gate_save_failure_lands_damage_and_condition() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(VENOM)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 1, 4])

    after_main = events[4:]
    assert [event["type"] for event in after_main] == [
        "dnd2024.ability_rule.used", "check.resolved",
        "resource.changed", "condition.applied",
    ]
    used, check, damage, condition = after_main
    assert used == {
        "type": "dnd2024.ability_rule.used", "actor_id": "enemy:fiend-1",
        "rule_id": "venom", "source_feature": "trait:venom",
        "scope": "per_turn", "round": 1, "turn_index": 0,
    }
    assert check["kind"] == "saving_throw"
    assert check["actor_id"] == "player:gm"
    assert check["ability"] == "con" and check["target"] == 12
    assert check["success"] is False and check["rolls"] == [1]
    assert check["source_actor_id"] == "enemy:fiend-1"
    assert check["source_feature"] == "trait:venom"
    assert damage["delta"] == -4 and damage["amount"] == 4
    assert damage["damage_type"] == "poison" and damage["rolls"] == [4]
    assert damage["source_feature"] == "trait:venom"
    assert condition["condition"] == "poisoned"
    assert condition["source_feature"] == "trait:venom"
    assert condition["source_actor_id"] == "enemy:fiend-1"
    assert _player_resources(instance)["hp"] == 4


def test_on_hit_gate_save_success_halves_half_on_success_damage() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(VENOM)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 20, 3])

    check, damage = _saves(events)[0], _rule_hp(events, "trait:venom")[0]
    assert check["success"] is True and check["rolls"] == [20]
    # The d6 is still rolled (3) and only then halved: floor(3 / 2) = 1.
    assert damage["rolls"] == [3]
    assert damage["amount"] == 1 and damage["delta"] == -1
    assert damage["source_feature"] == "trait:venom"
    # A condition that carries no gate of its own still lands on a save.
    applied = _of(events, "condition.applied")
    assert [event["condition"] for event in applied] == ["poisoned"]
    assert applied[0]["source_feature"] == "trait:venom"
    assert _player_resources(instance)["hp"] == 7


def test_on_hit_gate_save_success_skips_items_without_half_on_success() -> None:
    rules = [{
        "id": "clean", "name": "Clean", "text": "A second chance.", "trigger": "on_hit",
        "targets": "self",
        "effects": [
            {"remove_condition": ["frightened"]},
            {
                "gate": {"save": {"ability": "con", "dc": 5}},
                "condition": {"code": "prone"},
            },
            {
                "gate": {"save": {"ability": "con", "dc": 5}},
                "damage": {"dice": "1d4", "type": "fire"},
            },
        ],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="1d4-4")], [1, 20])
    rng = SequenceRng([15, 2, 20, 20])

    events = _enemy_attack(engine, instance, [], rng=rng)

    checks = _saves(events)
    assert len(checks) == 2
    assert all(row["success"] is True for row in checks)
    assert all(row["actor_id"] == "enemy:fiend-1" for row in checks)
    assert all(row["source_feature"] == "trait:clean" for row in checks)
    assert _rule_hp(events, "trait:clean") == []
    assert not _of(events, "condition.applied")
    assert not _of(events, "condition.removed")
    # Only the two save dice were rolled: the successful save ended the item
    # before any damage die.
    assert rng.values == []


def test_on_hit_self_target_applies_condition_and_removes_present_conditions() -> None:
    rules = [{
        "id": "frenzy", "name": "Frenzy", "text": "Frenzies.", "trigger": "on_hit",
        "targets": "self",
        "effects": [
            {"condition": {"code": "poisoned"}},
            {"remove_condition": ["frightened", "poisoned"]},
        ],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="1d4-4")], [1, 20])
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:fiend-1",
        "condition": "poisoned", "duration": "combat",
    }])

    events = _enemy_attack(engine, instance, [15, 2])

    applied = _of(events, "condition.applied")
    removed = _of(events, "condition.removed")
    assert [(row["target_id"], row["condition"]) for row in applied] == [
        ("enemy:fiend-1", "poisoned"),
    ]
    assert applied[0]["source_feature"] == "trait:frenzy"
    assert applied[0]["source_actor_id"] == "enemy:fiend-1"
    # Only conditions the target really had are removed; the fresh poisoned
    # from this batch is not re-read (the renderer uses the pre-batch view),
    # so the injected one is listed once and frightened never appears.
    assert [(row["target_id"], row["condition"]) for row in removed] == [
        ("enemy:fiend-1", "poisoned"),
    ]
    assert removed[0]["source_feature"] == "trait:frenzy"
    assert _enemy_state(instance)["conditions"] == {}


def test_on_hit_remove_condition_ignores_absent_conditions() -> None:
    rules = [{
        "id": "cleanse", "name": "Cleanse", "text": "Shakes it off.",
        "trigger": "on_hit", "targets": "self",
        "effects": [{"remove_condition": ["frightened", "poisoned"]}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="1d4-4")], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2])

    assert not _of(events, "condition.removed")
    assert not _featured(events)


def test_on_hit_self_target_deals_damage_then_heals_in_item_order() -> None:
    rules = [{
        "id": "cycle", "name": "Cycle", "text": "Burns and mends.", "trigger": "on_hit",
        "targets": "self",
        "effects": [
            {"damage": {"dice": "1d4", "type": "force"}},
            {"heal": {"dice": "1d4"}},
        ],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="1d4-4")], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 3, 1])

    rule_events = _featured(events)
    assert [event["target_id"] for event in rule_events] == [
        "enemy:fiend-1", "enemy:fiend-1",
    ]
    assert [event["source_feature"] for event in rule_events] == [
        "trait:cycle", "trait:cycle",
    ]
    damage, heal = rule_events
    assert damage["delta"] == -3 and damage["damage_type"] == "force"
    assert damage["source_actor_id"] == "enemy:fiend-1"
    assert heal["delta"] == 1 and heal["amount"] == 1
    assert heal["healing"] is True and heal["rolls"] == [1]
    assert _enemy_state(instance)["hp"] == 38
    # The 0-damage claw still hit the player for nothing; the rule never did.
    assert [event["delta"] for event in _hp(events, "player:gm")] == [0]


@pytest.mark.parametrize(("when", "fires"), [
    ({"attack_kind": "melee"}, True),
    ({"attack_kind": "any"}, True),
    (None, True),
    ({"attack_kind": "ranged"}, False),
])
def test_on_hit_attack_kind_filter_for_a_melee_weapon(when, fires) -> None:
    rule: dict = {
        "id": "zap", "name": "Zap", "text": "Zaps.", "trigger": "on_hit",
        "uses": {"per_turn": True},
        "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
    }
    if when is not None:
        rule["when"] = when
    engine, instance = _instance()
    _start(engine, instance, [_enemy([rule])], [1, 20])
    rng = SequenceRng([15, 2, 3])

    events = _enemy_attack(engine, instance, [], rng=rng)

    hit = _rule_hp(events, "trait:zap")
    if fires:
        assert [event["amount"] for event in hit] == [3]
        assert _of(events, "dnd2024.ability_rule.used")
        assert _enemy_state(instance)["usage"]["ability_rules"]["zap"] == {
            "ready": True, "used_turn": 0,
        }
        assert rng.values == []
    else:
        assert hit == []
        assert not _of(events, "dnd2024.ability_rule.used")
        assert _enemy_state(instance).get("usage") is None
        assert rng.values == [3]


BOW = [{
    "id": "bow-0", "name": "Bow", "attack_bonus": 30,
    "damage": [{"dice": "1d4-4", "type": "piercing"}],
    "range": 60, "long_range": 120,
}]


@pytest.mark.parametrize(("when", "fires"), [
    ({"attack_kind": "ranged"}, True),
    ({"attack_kind": "any"}, True),
    (None, True),
    ({"attack_kind": "melee"}, False),
])
def test_on_hit_attack_kind_filter_for_a_ranged_weapon(when, fires) -> None:
    rule: dict = {
        "id": "shoot", "name": "Shoot", "text": "Shoots.", "trigger": "on_hit",
        "uses": {"per_turn": True},
        "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
    }
    if when is not None:
        rule["when"] = when
    engine, instance = _instance()
    _start(engine, instance, [_enemy([rule], attacks=BOW, position=20)], [1, 20])
    rng = SequenceRng([15, 2, 3])

    events = _enemy_attack(engine, instance, [], attack_id="bow-0", rng=rng)

    hit = _rule_hp(events, "trait:shoot")
    if fires:
        assert [event["amount"] for event in hit] == [3]
        assert rng.values == []
    else:
        assert hit == []
        assert _enemy_state(instance).get("usage") is None
        assert rng.values == [3]


def test_on_hit_is_skipped_when_the_hit_reduces_the_target_to_0() -> None:
    rules = [
        {
            "id": "zap", "name": "Zap", "text": "Zaps the target.", "trigger": "on_hit",
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
        {
            "id": "feast", "name": "Feast", "text": "Heals itself.", "trigger": "on_hit",
            "targets": "self", "uses": {"per_turn": True},
            "effects": [{"condition": {"code": "poisoned"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="4d6")], [1, 20])

    events = _enemy_attack(engine, instance, [15, 4, 4, 4, 4])

    main = _hp(events, "player:gm")[0]
    assert main["amount"] == 16 and main["delta"] == -16
    assert _player_resources(instance)["hp"] == 0
    assert not _featured(events)
    assert not _of(events, "dnd2024.ability_rule.used")
    assert _enemy_state(instance).get("usage") is None
    assert _enemy_state(instance).get("conditions") in (None, {})
    assert _hp(events, "enemy:fiend-1") == []


def test_on_hit_still_fires_on_a_zero_damage_hit_while_the_target_lives() -> None:
    rules = [{
        "id": "zing", "name": "Zing", "text": "Zaps.", "trigger": "on_hit",
        "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="1d4-4")], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 3])

    main = _hp(events, "player:gm")[0]
    assert main["amount"] == 0 and main["delta"] == 0
    assert "source_feature" not in main
    rule = _rule_hp(events, "trait:zing")
    assert [event["amount"] for event in rule] == [3]


def test_on_hit_does_not_fire_for_save_action_damage() -> None:
    action = {
        "id": "save-0", "name": "Acid Breath", "kind": "save_action",
        "ability": "dex", "dc": 11,
        "on_fail": [{"damage": [{"dice": "1d4", "type": "acid"}]}],
        "usage_limits": {"recharge": {"from": 5, "to": 6}},
    }
    breath = [{
        "id": "breath", "name": "Breath", "text": "Recharges.", "trigger": "on_hit",
        "uses": {"recharge": {"from": 5, "to": 6}},
        "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(breath, actions=[action])], [1, 20])

    events = _events(engine, instance, {
        "intent_id": "sa-1", "type": "save_action",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:fiend-1", "target_id": "player:gm",
        "action_id": "save-0",
    }, [3, 3])

    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.action.spent", "dnd2024.action.used",
        "check.resolved", "resource.changed",
    ]
    damage = events[-1]
    assert damage["amount"] == 3 and damage["damage_type"] == "acid"
    assert "source_feature" not in damage
    assert _enemy_state(instance)["usage"] == {
        "save-0": {"used": 1, "available": False},
    }


def test_spell_attack_path_does_not_enter_the_on_hit_hook() -> None:
    # The caster cannot carry ability_rules, and the spell-attack path must not
    # be mistaken for a weapon hit: no rule event of any kind appears.
    rules = [
        {
            "id": "zap", "name": "Zap", "text": "Zaps.", "trigger": "on_hit",
            "targets": "self",
            "effects": [{"condition": {"code": "poisoned"}}],
        },
        {
            "id": "burn", "name": "Burn", "text": "Burns.", "trigger": "on_damaged",
            "when": {"melee_only": True},
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
    ]
    engine, instance = _instance("curious_arcanist")
    _start(engine, instance,
           [_enemy(rules, position=30, armor_class=5, attacks=[])], [20, 1])

    events = _events(engine, instance, {
        "intent_id": "c1", "type": "cast_spell",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": "enemy:fiend-1",
        "spell_ref": "spell:ray_of_frost", "slot_level": 0,
    }, [15, 3, 3])

    assert any(
        event["type"] == "check.resolved" and event.get("kind") == "spell_attack"
        for event in events
    )
    damage = _hp(events, "enemy:fiend-1")[0]
    assert damage["amount"] == 3 and damage["damage_type"] == "cold"
    assert not any(
        str(event.get("type") or "").startswith("dnd2024.ability_rule")
        for event in events
    )
    assert not _featured(events)
    assert _enemy_state(instance).get("usage") is None
    assert "poisoned" not in (_enemy_state(instance).get("conditions") or {})


# ---------------------------------------------------------------------------
# on_hit: ordering, gate RNG order and render payloads
# ---------------------------------------------------------------------------


def test_on_hit_rules_and_items_follow_declaration_order() -> None:
    rules = [
        {
            "id": "first", "name": "First", "text": "First.", "trigger": "on_hit",
            "effects": [
                {"damage": {"dice": "1d4", "type": "fire"}},
                {"condition": {"code": "prone"}},
            ],
        },
        {
            "id": "second", "name": "Second", "text": "Second.", "trigger": "on_hit",
            "effects": [{
                "gate": {"save": {"ability": "con", "dc": 30}},
                "damage": {"dice": "1d4", "type": "cold", "half_on_success": True},
            }],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="1d4-4")], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 3, 20, 4])

    rule_events = _featured(events)
    assert [event["type"] for event in rule_events] == [
        "resource.changed", "condition.applied", "check.resolved",
        "resource.changed",
    ]
    assert [event["source_feature"] for event in rule_events] == [
        "trait:first", "trait:first", "trait:second", "trait:second",
    ]
    assert rule_events[0]["damage_type"] == "fire"
    assert rule_events[1]["condition"] == "prone"
    assert rule_events[2]["success"] is False
    assert rule_events[3]["damage_type"] == "cold"
    assert rule_events[3]["amount"] == 4


def test_settlement_sorts_targets_by_actor_id_and_gates_each_one() -> None:
    # S1 selects at most one target per rule, so the actor_id ordering and the
    # per-target gate-then-damage dice order are checked at the settlement
    # entry point with an explicitly unsorted target list.
    rule = {
        "id": "nova", "name": "Nova", "text": "Bursts.", "trigger": "on_hit",
        "effects": [{
            "gate": {"save": {"ability": "dex", "dc": 30}},
            "damage": {"dice": "1d4", "type": "fire"},
        }],
    }
    engine, instance = _instance()
    _start(engine, instance, [_enemy(), _enemy(idx=2, position=10)], [1, 20])
    combat = _combat(instance)
    owner = engine._actor_view(instance, combat, "enemy:fiend-1")
    rng = SequenceRng([20, 2, 20, 3])

    events, produced = engine._settle_ability_rule(
        instance, combat, owner, "enemy:fiend-1", rule,
        ["enemy:fiend-2", "enemy:fiend-1"], rng, AbilityRuleContext(),
    )

    assert [(event["type"], event.get("actor_id") or event.get("target_id"),
             event.get("rolls")) for event in events] == [
        ("check.resolved", "enemy:fiend-1", [20]),
        ("resource.changed", "enemy:fiend-1", [2]),
        ("check.resolved", "enemy:fiend-2", [20]),
        ("resource.changed", "enemy:fiend-2", [3]),
    ]
    assert [event["amount"] for event, _hp_before in produced] == [2, 3]
    assert rng.values == []
    assert not owner.get("usage")
    assert "usage" not in _enemy_state(instance)


def test_gate_save_rolls_before_rule_damage_dice() -> None:
    rules = [{
        "id": "zap", "name": "Zap", "text": "Zaps.", "trigger": "on_hit",
        "effects": [{
            "gate": {"save": {"ability": "con", "dc": 30}},
            "damage": {"dice": "1d6", "type": "cold", "half_on_success": True},
        }],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="1d4-4")], [1, 20])
    rng = SequenceRng([15, 2, 20, 4])

    events = _enemy_attack(engine, instance, [], rng=rng)

    # If the damage die were rolled first it would receive 20 (not a d6).
    check = _saves(events)[0]
    damage = _rule_hp(events, "trait:zap")[0]
    assert check["rolls"] == [20] and check["success"] is False
    assert damage["rolls"] == [4] and damage["amount"] == 4
    assert rng.values == []


def test_on_hit_push_temp_hp_and_condition_render_shapes() -> None:
    rules = [{
        "id": "shove", "name": "Shove", "text": "Shoves.", "trigger": "on_hit",
        "effects": [
            {"push": {"feet": 10, "size_at_most": "large"}},
            {"temp_hp": {"flat": 3}},
            {
                "condition": {
                    "code": "frightened", "escape_dc": 13,
                    "escape_checks": ["wis"],
                },
                "lifetime": {"rounds": 2, "ends_on": "turn_start"},
            },
            {"remove_condition": ["poisoned"]},
        ],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2])

    pushed, temp_hp, applied = _of(events, "dnd2024.position.changed")[0], \
        _of(events, "resource.changed")[1], _of(events, "condition.applied")[0]
    assert pushed == {
        "type": "dnd2024.position.changed", "actor_id": "player:gm",
        "feet": 10, "away_from": "enemy:fiend-1", "distance": -10,
        "forced": True, "source_rider": "push", "source_feature": "trait:shove",
    }
    assert temp_hp == {
        "type": "resource.changed", "resource": "temp_hp",
        "target_id": "player:gm", "delta": 3, "amount": 3, "rolls": [],
        "source_actor_id": "enemy:fiend-1", "source_feature": "trait:shove",
    }
    assert applied == {
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "frightened", "duration": "combat",
        "source_actor_id": "enemy:fiend-1", "source_feature": "trait:shove",
        "turns_remaining": 2, "ends_on": "turn_start",
        "escape_dc": 13, "escape_checks": ["wis"],
    }
    assert not _of(events, "condition.removed")
    assert _combat(instance)["positions"]["player:gm"] == -10


def test_on_hit_push_size_limit_filters_only_out_the_push() -> None:
    rules = [{
        "id": "shove", "name": "Shove", "text": "Shoves.", "trigger": "on_hit",
        "effects": [
            {"push": {"feet": 10, "size_at_most": "small"}},
            {"damage": {"dice": "1d4", "type": "force"}},
        ],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 3])

    assert not _of(events, "dnd2024.position.changed")
    assert _combat(instance)["positions"]["player:gm"] == 0
    assert [event["amount"] for event in _rule_hp(events, "trait:shove")] == [3]


def test_on_hit_temp_hp_flat_then_dice_keep_the_higher_value() -> None:
    rules = [{
        "id": "ward", "name": "Ward", "text": "Wards.", "trigger": "on_hit",
        "effects": [
            {"temp_hp": {"flat": 3}},
            {"temp_hp": {"dice": "1d4"}},
        ],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 4])

    temp = [
        event for event in _of(events, "resource.changed")
        if event.get("resource") == "temp_hp"
    ]
    assert [(row["amount"], row["rolls"]) for row in temp] == [(3, []), (4, [4])]
    assert all(row["source_feature"] == "trait:ward" for row in temp)
    assert _player_resources(instance)["temp_hp"] == 4


# ---------------------------------------------------------------------------
# 5. on_damaged rules
# ---------------------------------------------------------------------------


def test_on_damaged_default_target_is_the_source() -> None:
    rules = [{
        "id": "retort", "name": "Retort", "text": "Strikes back.",
        "trigger": "on_damaged",
        "effects": [
            {"damage": {"dice": "1d4", "type": "piercing"}},
            {"heal": {"dice": "1d4"}},
        ],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])

    events = _player_attack(engine, instance, [15, 1, 2])

    main = _hp(events, "enemy:fiend-1")[0]
    assert main["amount"] == 4 and main["damage_type"] == "bludgeoning"
    rule_events = _featured(events)
    assert [event["target_id"] for event in rule_events] == [
        "player:gm", "player:gm",
    ]
    assert [event["source_feature"] for event in rule_events] == [
        "trait:retort", "trait:retort",
    ]
    damage, heal = rule_events
    assert damage["delta"] == -1 and damage["damage_type"] == "piercing"
    assert damage["source_actor_id"] == "enemy:fiend-1"
    assert heal["delta"] == 2 and heal["healing"] is True and heal["rolls"] == [2]
    assert _enemy_state(instance)["hp"] == 36
    assert _player_resources(instance)["hp"] == 12


def test_on_damaged_self_target_heals_the_wounded_monster() -> None:
    rules = [{
        "id": "mend", "name": "Mend", "text": "Mends itself.",
        "trigger": "on_damaged", "targets": "self",
        "effects": [{"heal": {"dice": "1d4"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])

    events = _player_attack(engine, instance, [15, 3])

    heal = _rule_hp(events, "trait:mend")[0]
    assert heal["target_id"] == "enemy:fiend-1"
    assert heal["delta"] == 3 and heal["healing"] is True
    assert heal["rolls"] == [3] and heal["source_actor_id"] == "enemy:fiend-1"
    assert _enemy_state(instance)["hp"] == 39


def test_on_damaged_when_damage_type_in_filters() -> None:
    rules = [{
        "id": "retort", "name": "Retort", "text": "Hates blunt blows.",
        "trigger": "on_damaged", "when": {"damage_type_in": ["fire", "cold"]},
        "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])

    events = _player_attack(engine, instance, [15])

    assert _featured(events) == []
    assert _player_resources(instance)["hp"] == 12


def test_on_damaged_melee_only_accepts_a_weapon_hit() -> None:
    rules = [{
        "id": "retort", "name": "Retort", "text": "Strikes back.",
        "trigger": "on_damaged", "when": {"melee_only": True},
        "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])

    events = _player_attack(engine, instance, [15])

    assert [event["target_id"] for event in _featured(events)] == ["player:gm"]


def _fire_action(dice: str = "2d6") -> dict:
    return {
        "id": "save-0", "name": "Fire Breath", "kind": "save_action",
        "ability": "dex", "dc": 11,
        "on_fail": [{"damage": [{"dice": dice, "type": "fire"}]}],
    }


def _settle_save_on_enemy(engine, instance, *, target_id="enemy:fiend-2",
                          actor_id="enemy:fiend-1", action=None,
                          rolls=(1, 3, 3, 4, 2)) -> list[dict]:
    events: list[dict] = []
    engine._settle_save_action_for_target(
        instance, _combat(instance), action or _fire_action(), "save-0",
        actor_id, target_id, events, SequenceRng(list(rolls)),
    )
    return events


def test_on_damaged_melee_only_rejects_save_action_damage() -> None:
    rules = [
        {
            "id": "blade_bane", "name": "Blade Bane", "text": "Only blades.",
            "trigger": "on_damaged", "when": {"melee_only": True},
            "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
        },
        {
            "id": "burn_bane", "name": "Burn Bane", "text": "Hates fire.",
            "trigger": "on_damaged", "when": {"damage_type_in": ["fire"]},
            "effects": [{"damage": {"dice": "1d4", "type": "cold"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(position=20), _enemy(rules, idx=2, position=5)], [1, 20])

    events = _settle_save_on_enemy(engine, instance)

    assert _saves(events)[0]["success"] is False
    main = _hp(events, "enemy:fiend-2")[0]
    assert main["amount"] == 6 and main["damage_type"] == "fire"
    assert [event["source_feature"] for event in _featured(events)] == [
        "trait:burn_bane",
    ]
    retort = _featured(events)[0]
    assert retort["target_id"] == "enemy:fiend-1"
    assert retort["damage_type"] == "cold" and retort["amount"] == 4


def test_on_damaged_source_within_ft_uses_distance() -> None:
    rules = [{
        "id": "retort", "name": "Retort", "text": "Short reach.",
        "trigger": "on_damaged", "when": {"source_within_ft": 5},
        "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
    }]
    # Player at 0, monster at 5: the unarmed hit lands from within 5 feet.
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])
    events = _player_attack(engine, instance, [15])
    assert [event["target_id"] for event in _featured(events)] == ["player:gm"]

    # Source at 20, victim at 5: 15 feet apart, out of the 5-foot reach.
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(position=20), _enemy(rules, idx=2, position=5)], [1, 20])
    events = _settle_save_on_enemy(engine, instance)
    assert _featured(events) == []


def test_on_damaged_is_skipped_when_the_blow_reduces_the_monster_to_0() -> None:
    rules = [{
        "id": "retort", "name": "Retort", "text": "Strikes back.",
        "trigger": "on_damaged",
        "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=3)], [20, 1])

    events = _player_attack(engine, instance, [15])

    assert _enemy_state(instance)["hp"] == 0
    assert _of(events, "dnd2024.combat.ended")
    assert _featured(events) == []
    assert _player_resources(instance)["hp"] == 12


def test_on_damaged_is_skipped_when_no_hp_was_actually_lost() -> None:
    rules = [{
        "id": "retort", "name": "Retort", "text": "Strikes back.",
        "trigger": "on_damaged",
        "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [1, 20])
    rng = SequenceRng([4])

    events = engine._ability_damage_events(
        instance, _combat(instance), {
            "type": "resource.changed", "resource": "hp",
            "target_id": "enemy:fiend-1", "delta": 0, "amount": 3,
            "damage_type": "fire", "source_actor_id": "player:gm",
        },
        rng=rng, ctx=AbilityRuleContext(), depth=0, melee=True,
    )

    assert events == []
    assert rng.values == [4]


def test_resisted_damage_that_still_costs_hp_triggers_on_damaged() -> None:
    rules = [
        {
            "id": "hardy", "name": "Hardy", "text": "Shrugs off blows.",
            "trigger": "passive",
            "effects": [{"modifier": {"resistance": ["bludgeoning"]}}],
        },
        {
            "id": "retort", "name": "Retort", "text": "Strikes back.",
            "trigger": "on_damaged", "when": {"damage_type_in": ["bludgeoning"]},
            "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])

    events = _player_attack(engine, instance, [15])

    main = _hp(events, "enemy:fiend-1")[0]
    assert main["amount"] == 2 and main.get("resisted") is True
    assert [event["target_id"] for event in _featured(events)] == ["player:gm"]
    assert _enemy_state(instance)["hp"] == 38


def test_on_damaged_without_a_creature_source_keeps_only_self_rules() -> None:
    rules = [
        {
            "id": "to_source", "name": "To Source", "text": "Retort.",
            "trigger": "on_damaged",
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
        {
            "id": "self_melee", "name": "Self Melee", "text": "Melee only.",
            "trigger": "on_damaged", "targets": "self",
            "when": {"melee_only": True},
            "effects": [{"condition": {"code": "prone"}}],
        },
        {
            "id": "self_range", "name": "Self Range", "text": "Close only.",
            "trigger": "on_damaged", "targets": "self",
            "when": {"source_within_ft": 30},
            "effects": [{"condition": {"code": "restrained"}}],
        },
        {
            "id": "self_fire", "name": "Self Fire", "text": "Burns.",
            "trigger": "on_damaged", "targets": "self",
            "when": {"damage_type_in": ["fire"]},
            "effects": [{"condition": {"code": "poisoned"}}],
        },
        {
            "id": "self_any", "name": "Self Any", "text": "Always.",
            "trigger": "on_damaged", "targets": "self",
            "effects": [{"condition": {"code": "frightened"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [1, 20])
    rng = SequenceRng([4])

    events = engine._ability_damage_events(
        instance, _combat(instance), {
            "type": "resource.changed", "resource": "hp",
            "target_id": "enemy:fiend-1", "delta": -3, "amount": 3,
            "damage_type": "fire",
        },
        rng=rng, ctx=AbilityRuleContext(), depth=0, melee=True,
    )

    applied = _of(events, "condition.applied")
    assert [event["source_feature"] for event in applied] == [
        "trait:self_fire", "trait:self_any",
    ]
    assert [event["condition"] for event in applied] == ["poisoned", "frightened"]
    assert all(event["target_id"] == "enemy:fiend-1" for event in applied)
    assert all(event["source_actor_id"] == "enemy:fiend-1" for event in applied)
    assert not _of(events, "resource.changed")
    assert rng.values == [4]

    # A source id naming no actor behaves the same as no source at all.
    missing = engine._ability_damage_events(
        instance, _combat(instance), {
            "type": "resource.changed", "resource": "hp",
            "target_id": "enemy:fiend-1", "delta": -3, "amount": 3,
            "damage_type": "fire", "source_actor_id": "enemy:ghost",
        },
        rng=SequenceRng([4]), ctx=AbilityRuleContext(), depth=0, melee=True,
    )
    assert [event["source_feature"] for event in _of(missing, "condition.applied")] == [
        "trait:self_fire", "trait:self_any",
    ]


def test_on_damaged_cascade_stops_at_depth_eight() -> None:
    rules = [
        {
            "id": "lashing", "name": "Lashing", "text": "Whips itself.",
            "trigger": "on_hit", "targets": "self",
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
        {
            "id": "backlash", "name": "Backlash", "text": "Backlashes.",
            "trigger": "on_damaged", "targets": "source",
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=100, damage="1d4-4")], [1, 20])
    rng = SequenceRng([15, 2] + [3] * 8)

    events = _enemy_attack(engine, instance, [], rng=rng)

    def self_hits(rows):
        return [event for event in _hp(rows, "enemy:fiend-1")]

    hits = self_hits(events)
    # One on_hit blow plus seven cascaded on_damaged blows; the eighth would
    # exceed RULE_CASCADE_LIMIT and is skipped without rolling.
    assert len(hits) == RULE_CASCADE_LIMIT
    assert [event["source_feature"] for event in hits] == [
        "trait:lashing",
    ] + ["trait:backlash"] * (RULE_CASCADE_LIMIT - 1)
    assert all(event["amount"] == 3 for event in hits)
    assert all(event["target_id"] == "enemy:fiend-1" for event in hits)
    assert _enemy_state(instance)["hp"] == 100 - 3 * RULE_CASCADE_LIMIT
    assert _player_resources(instance)["hp"] == 12
    assert rng.values == []


def test_rule_produced_damage_is_accounted_once_for_on_damaged() -> None:
    # The rule's own damage must reduce the predicted ledger exactly once:
    # 5 HP - 3 = 2 HP still alive, so the victim's on_damaged heal fires.
    # Subtracting those 3 twice would predict 0 HP and suppress the trigger.
    rules = [
        {
            "id": "lashing", "name": "Lashing", "text": "Whips itself.",
            "trigger": "on_hit", "targets": "self",
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
        {
            "id": "ward", "name": "Ward", "text": "Heals when hurt.",
            "trigger": "on_damaged", "targets": "self",
            "effects": [{"heal": {"dice": "1d4"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=5, damage="1d4-4")], [1, 20])
    rng = SequenceRng([15, 2, 3, 1])

    events = _enemy_attack(engine, instance, [], rng=rng)

    featured = _featured(events)
    assert [
        (event["source_feature"], event.get("amount"), event.get("healing"))
        for event in featured
    ] == [
        ("trait:lashing", 3, None),
        ("trait:ward", 1, True),
    ]
    assert rng.values == []


def test_on_damaged_save_action_damage_runs_retorts_in_declaration_order() -> None:
    rules = [
        {
            "id": "retort_a", "name": "Retort A", "text": "First.",
            "trigger": "on_damaged", "when": {"damage_type_in": ["fire"]},
            "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
        },
        {
            "id": "retort_b", "name": "Retort B", "text": "Second.",
            "trigger": "on_damaged",
            "effects": [{"damage": {"dice": "1d4", "type": "cold"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(position=20), _enemy(rules, idx=2, position=5)], [1, 20])

    events = _settle_save_on_enemy(engine, instance)

    assert [event["type"] for event in events] == [
        "check.resolved", "resource.changed", "resource.changed",
        "resource.changed",
    ]
    check = events[0]
    assert check["kind"] == "saving_throw" and check["success"] is False
    assert "source_feature" not in check
    fire = events[1]
    assert fire["target_id"] == "enemy:fiend-2" and fire["amount"] == 6
    assert fire["damage_type"] == "fire" and fire["source_actor_id"] == "enemy:fiend-1"
    assert "source_feature" not in fire
    retorts = _featured(events)
    assert [(row["source_feature"], row["damage_type"], row["amount"])
            for row in retorts] == [
        ("trait:retort_a", "piercing", 4),
        ("trait:retort_b", "cold", 2),
    ]
    assert all(row["target_id"] == "enemy:fiend-1" for row in retorts)


@pytest.mark.parametrize(("dc", "roll", "success", "amount", "damage_roll"), [
    (30, 20, False, 3, 3),
    (5, 20, True, 1, 3),
    (5, 1, False, 3, 3),
])
def test_on_damaged_retort_gate_save_and_half_on_success(
    dc, roll, success, amount, damage_roll,
) -> None:
    rules = [{
        "id": "retort", "name": "Retort", "text": "Strikes back.",
        "trigger": "on_damaged",
        "effects": [{
            "gate": {"save": {"ability": "dex", "dc": dc}},
            "damage": {
                "dice": "1d4", "type": "piercing", "half_on_success": True,
            },
        }],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])

    events = _player_attack(engine, instance, [15, roll, damage_roll])

    check = _saves(events)[0]
    assert check["success"] is success and check["rolls"] == [roll]
    assert check["actor_id"] == "player:gm"
    assert check["source_feature"] == "trait:retort"
    hit = _rule_hp(events, "trait:retort")[0]
    assert hit["amount"] == amount and hit["delta"] == -amount
    assert hit["rolls"] == [damage_roll]
    # The half is applied after the die is rolled: floor(3 / 2) = 1.
    assert hit["target_id"] == "player:gm"


# ---------------------------------------------------------------------------
# 6. uses: per_turn / recharge ledger
# ---------------------------------------------------------------------------

THORN_PER_TURN = [{
    "id": "thorn", "name": "Thorn", "text": "Pricks once per turn.",
    "trigger": "on_hit", "uses": {"per_turn": True},
    "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
}]


def test_per_turn_rule_triggers_once_per_turn_and_resets_next_turn() -> None:
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(THORN_PER_TURN, damage="1d4-4", actions=MULTI_TWO_CLAWS)],
           [1, 20])

    first = _multiattack(engine, instance, [15, 2, 4, 15, 2])

    used = _of(first, "dnd2024.ability_rule.used")
    assert used == [{
        "type": "dnd2024.ability_rule.used", "actor_id": "enemy:fiend-1",
        "rule_id": "thorn", "source_feature": "trait:thorn",
        "scope": "per_turn", "round": 1, "turn_index": 0,
    }]
    assert [event["amount"] for event in _rule_hp(first, "trait:thorn")] == [4]
    assert _enemy_state(instance)["usage"]["ability_rules"] == {
        "thorn": {"ready": True, "used_turn": 0},
    }
    assert _player_resources(instance)["hp"] == 8

    _end_turn(engine, instance, "enemy:fiend-1")
    second = _end_turn(engine, instance, "player:gm", [])

    reset = _of(second, "dnd2024.ability_rule.reset")
    assert reset == [{
        "type": "dnd2024.ability_rule.reset", "actor_id": "enemy:fiend-1",
        "rule_id": "thorn", "source_feature": "trait:thorn",
    }]
    assert _of(second, "dnd2024.ability_rule.recharge_rolled") == []
    assert _enemy_state(instance)["usage"]["ability_rules"] == {
        "thorn": {"ready": True, "used_turn": None},
    }
    # Turn-start order: existing turn events first, then the rule reset.
    turn_index = next(
        index for index, event in enumerate(second)
        if event.get("type") == "dnd2024.turn.advanced"
    )
    assert second.index(reset[0]) > turn_index

    third = _multiattack(engine, instance, [15, 2, 3, 15, 2])

    used_again = _of(third, "dnd2024.ability_rule.used")
    assert len(used_again) == 1
    assert used_again[0]["round"] == 2 and used_again[0]["turn_index"] == 0
    assert [event["amount"] for event in _rule_hp(third, "trait:thorn")] == [3]
    assert _enemy_state(instance)["usage"]["ability_rules"]["thorn"] == {
        "ready": True, "used_turn": 0,
    }
    assert _player_resources(instance)["hp"] == 5


def test_per_turn_rule_does_not_trigger_on_another_creatures_turn() -> None:
    rules = [{
        "id": "thorn", "name": "Thorn", "text": "Pricks once per turn.",
        "trigger": "on_damaged", "uses": {"per_turn": True},
        "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])

    events = _player_attack(engine, instance, [15])

    assert not _of(events, "dnd2024.ability_rule.used")
    assert _featured(events) == []
    assert _player_resources(instance)["hp"] == 12
    assert _enemy_state(instance).get("usage") is None


def test_on_damaged_per_turn_rule_can_trigger_on_the_monsters_own_turn() -> None:
    rules = [
        {
            "id": "lashing", "name": "Lashing", "text": "Whips itself.",
            "trigger": "on_hit", "targets": "self",
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
        {
            "id": "thorn", "name": "Thorn", "text": "Pricks once per turn.",
            "trigger": "on_damaged", "uses": {"per_turn": True},
            "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, hp=100, damage="1d4-4")], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 3, 1])

    used = _of(events, "dnd2024.ability_rule.used")
    assert [(row["rule_id"], row["scope"], row["turn_index"]) for row in used] == [
        ("thorn", "per_turn", 0),
    ]
    lash = _rule_hp(events, "trait:lashing")[0]
    prick = _rule_hp(events, "trait:thorn")[0]
    assert lash["target_id"] == "enemy:fiend-1" and lash["amount"] == 3
    assert prick["target_id"] == "enemy:fiend-1" and prick["amount"] == 1
    assert prick["source_actor_id"] == "enemy:fiend-1"
    assert events.index(used[0]) > events.index(lash)
    assert events.index(prick) > events.index(used[0])
    assert _enemy_state(instance)["usage"]["ability_rules"]["thorn"] == {
        "ready": True, "used_turn": 0,
    }


BREATH_RECHARGE = [{
    "id": "breath", "name": "Breath", "text": "Recharges on 5-6.",
    "trigger": "on_hit", "uses": {"recharge": {"from": 5, "to": 6}},
    "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
}]


def test_recharge_rule_starts_ready_is_spent_and_rolls_only_when_spent() -> None:
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(BREATH_RECHARGE, damage="1d4-4", actions=MULTI_TWO_CLAWS)],
           [1, 20])
    assert "usage" not in _enemy_state(instance)

    first = _multiattack(engine, instance, [15, 2, 4, 15, 2])

    used = _of(first, "dnd2024.ability_rule.used")
    assert used == [{
        "type": "dnd2024.ability_rule.used", "actor_id": "enemy:fiend-1",
        "rule_id": "breath", "source_feature": "trait:breath",
        "scope": "recharge", "round": 1, "turn_index": 0,
    }]
    # The second hit in the same batch sees the rule is spent.
    assert [event["amount"] for event in _rule_hp(first, "trait:breath")] == [4]
    assert _enemy_state(instance)["usage"]["ability_rules"] == {
        "breath": {"ready": False, "used_turn": None},
    }

    # No roll while the rule is still ready at its owner's first turn.
    end_enemy = _end_turn(engine, instance, "enemy:fiend-1")
    assert _of(end_enemy, "dnd2024.ability_rule.recharge_rolled") == []

    # Round 2: the spent rule rolls 1, outside [5, 6] and stays spent.
    roll_low = _end_turn(engine, instance, "player:gm", [1])
    assert [(row["roll"], row["from"], row["to"]) for row in
            _of(roll_low, "dnd2024.ability_rule.recharge_rolled")] == [(1, 5, 6)]
    assert _of(roll_low, "dnd2024.ability_rule.recharge_rolled")[0][
        "source_feature"
    ] == "trait:breath"
    assert _enemy_state(instance)["usage"]["ability_rules"] == {
        "breath": {"ready": False, "used_turn": None},
    }

    # Round 3: the spent rule rolls 6, returns ready, and no dice are consumed
    # at round 4 because a ready rule never rolls.
    _end_turn(engine, instance, "enemy:fiend-1")
    roll_high = _end_turn(engine, instance, "player:gm", [6])
    assert [(row["roll"], row["rule_id"]) for row in
            _of(roll_high, "dnd2024.ability_rule.recharge_rolled")] == [(6, "breath")]
    assert _enemy_state(instance)["usage"]["ability_rules"] == {
        "breath": {"ready": True, "used_turn": None},
    }

    _end_turn(engine, instance, "enemy:fiend-1")
    quiet = _end_turn(engine, instance, "player:gm", [])
    assert _of(quiet, "dnd2024.ability_rule.recharge_rolled") == []

    # Back in its own turn the rule fires again and is spent again.
    again = _multiattack(engine, instance, [15, 2, 4, 15, 2])
    assert [event["amount"] for event in _rule_hp(again, "trait:breath")] == [4]
    assert _enemy_state(instance)["usage"]["ability_rules"] == {
        "breath": {"ready": False, "used_turn": None},
    }
    assert _player_resources(instance)["hp"] == 4


@pytest.mark.parametrize(("window", "roll", "ready"), [
    ((5, 6), 1, False),
    ((5, 6), 4, False),
    ((5, 6), 5, True),
    ((5, 6), 6, True),
    ((2, 3), 1, False),
    ((2, 3), 2, True),
    ((2, 3), 3, True),
    ((2, 3), 4, False),
])
def test_recharge_window_boundaries(window, roll, ready) -> None:
    low, high = window
    rules = [{
        "id": "breath", "name": "Breath", "text": "Recharges.",
        "trigger": "on_hit", "uses": {"recharge": {"from": low, "to": high}},
        "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance,
           [_enemy(rules, damage="1d4-4", actions=MULTI_TWO_CLAWS)], [1, 20])
    _multiattack(engine, instance, [15, 2, 4, 15, 2])
    assert _enemy_state(instance)["usage"]["ability_rules"]["breath"]["ready"] is False

    _end_turn(engine, instance, "enemy:fiend-1")
    turn = _end_turn(engine, instance, "player:gm", [roll])

    rolled = _of(turn, "dnd2024.ability_rule.recharge_rolled")
    assert [(row["roll"], row["from"], row["to"]) for row in rolled] == [
        (roll, low, high),
    ]
    assert _enemy_state(instance)["usage"]["ability_rules"]["breath"] == {
        "ready": ready, "used_turn": None,
    }


COMBO_ACTION = {
    "id": "save-0", "name": "Acid Breath", "kind": "save_action",
    "ability": "dex", "dc": 11,
    "on_fail": [{"damage": [{"dice": "1d4", "type": "acid"}]}],
    "usage_limits": {"recharge": {"from": 5, "to": 6}},
}
COMBO_CLAW_ACTION = [{
    "id": "multiattack", "name": "Multiattack", "kind": "multiattack",
    "combo": [
        {"attack_id": "claw-0", "count": 1},
        {"action_id": "save-0", "count": 1},
    ],
}]


def test_rule_recharge_roll_comes_after_action_recharge() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(
        BREATH_RECHARGE, damage="1d4-4", actions=[COMBO_ACTION, *COMBO_CLAW_ACTION],
    )], [1, 20])

    multi = _multiattack(engine, instance, [15, 2, 4, 1, 3])

    assert [event["source_feature"] for event in _featured(multi)] == ["trait:breath"]
    usage = _enemy_state(instance)["usage"]
    assert usage["ability_rules"] == {
        "breath": {"ready": False, "used_turn": None},
    }
    assert usage["save-0"] == {"used": 1, "available": False}

    _end_turn(engine, instance, "enemy:fiend-1")
    turn = _end_turn(engine, instance, "player:gm", [6, 5])

    types = [event["type"] for event in turn]
    action_at = types.index("dnd2024.action.recharge_rolled")
    rule_at = types.index("dnd2024.ability_rule.recharge_rolled")
    assert types.index("dnd2024.turn.advanced") < action_at < rule_at
    action_roll = turn[action_at]
    rule_roll = turn[rule_at]
    assert (action_roll["roll"], action_roll["from"], action_roll["to"]) == (6, 5, 6)
    assert (rule_roll["roll"], rule_roll["from"], rule_roll["to"]) == (5, 5, 6)
    assert rule_roll["rule_id"] == "breath"
    assert rule_roll["source_feature"] == "trait:breath"
    usage = _enemy_state(instance)["usage"]
    assert usage["ability_rules"]["breath"]["ready"] is True
    assert usage["save-0"]["available"] is True


def test_spent_rules_roll_in_declaration_order_and_ready_ones_stay_silent() -> None:
    second = {
        "id": "second", "name": "Second", "text": "Also recharges.",
        "trigger": "on_hit", "uses": {"recharge": {"from": 4, "to": 6}},
        "effects": [{"damage": {"dice": "1d4", "type": "cold"}}],
    }
    engine, instance = _instance()
    _start(engine, instance, [_enemy(
        [BREATH_RECHARGE[0], second], damage="1d4-4", actions=MULTI_TWO_CLAWS,
    )], [1, 20])

    first = _multiattack(engine, instance, [15, 2, 4, 3, 15, 2])

    # Hit one spends both rules in declaration order; hit two spends neither.
    assert [event["source_feature"] for event in _featured(first)] == [
        "trait:breath", "trait:second",
    ]
    usage = _enemy_state(instance)["usage"]["ability_rules"]
    assert usage == {
        "breath": {"ready": False, "used_turn": None},
        "second": {"ready": False, "used_turn": None},
    }

    _end_turn(engine, instance, "enemy:fiend-1")
    round_two = _end_turn(engine, instance, "player:gm", [3, 4])

    rolled = _of(round_two, "dnd2024.ability_rule.recharge_rolled")
    assert [(row["rule_id"], row["roll"], row["from"], row["to"]) for row in rolled] == [
        ("breath", 3, 5, 6), ("second", 4, 4, 6),
    ]
    usage = _enemy_state(instance)["usage"]["ability_rules"]
    assert usage == {
        "breath": {"ready": False, "used_turn": None},
        "second": {"ready": True, "used_turn": None},
    }

    # Only the still-spent rule rolls at the next turn start.
    _end_turn(engine, instance, "enemy:fiend-1")
    round_three = _end_turn(engine, instance, "player:gm", [5])
    rolled = _of(round_three, "dnd2024.ability_rule.recharge_rolled")
    assert [(row["rule_id"], row["roll"]) for row in rolled] == [("breath", 5)]
    assert _enemy_state(instance)["usage"]["ability_rules"] == {
        "breath": {"ready": True, "used_turn": None},
        "second": {"ready": True, "used_turn": None},
    }


def test_failed_gate_does_not_consume_uses_roll_or_emit() -> None:
    rules = [{
        "id": "smite", "name": "Smite", "text": "Smites the dead.",
        "trigger": "on_hit", "uses": {"per_turn": True},
        "effects": [{
            "gate": {"creature_types": ["undead"], "size_at_most": "small"},
            "damage": {"dice": "1d6", "type": "radiant"},
        }],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [1, 20])
    rng = SequenceRng([15, 2])

    events = _enemy_attack(engine, instance, [], rng=rng)

    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.attack.spent", "check.resolved",
        "resource.changed",
    ]
    assert _enemy_state(instance).get("usage") is None
    assert rng.values == []


def test_failed_when_does_not_consume_uses() -> None:
    rules = [{
        "id": "snipe", "name": "Snipe", "text": "Only at range.",
        "trigger": "on_hit", "when": {"attack_kind": "ranged"},
        "uses": {"per_turn": True},
        "effects": [{"damage": {"dice": "1d6", "type": "piercing"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2])

    assert not _of(events, "dnd2024.ability_rule.used")
    assert _featured(events) == []
    assert _enemy_state(instance).get("usage") is None


def test_gate_admitted_target_consumes_even_when_the_save_succeeds() -> None:
    # The gate admitted the target and a save was rolled: the rule fired, so
    # the per-turn use is spent even though the failed-to-half damage item is
    # skipped on a successful save.
    rules = [{
        "id": "hex", "name": "Hex", "text": "Holds once per turn.",
        "trigger": "on_hit", "targets": "self", "uses": {"per_turn": True},
        "effects": [{
            "gate": {"save": {"ability": "con", "dc": 5}},
            "condition": {"code": "poisoned"},
        }],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules, damage="1d4-4")], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2, 20])

    assert [row["success"] for row in _saves(events)] == [True]
    assert not _of(events, "condition.applied")
    assert _enemy_state(instance)["usage"]["ability_rules"]["hex"] == {
        "ready": True, "used_turn": 0,
    }


def test_usage_ledger_shape_is_projected_and_survives_reload() -> None:
    rules = [
        BREATH_RECHARGE[0],
        {
            "id": "lash", "name": "Lash", "text": "Whips itself.",
            "trigger": "on_hit", "targets": "self", "uses": {"per_turn": True},
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
        {
            "id": "thorn", "name": "Thorn", "text": "Pricks once per turn.",
            "trigger": "on_damaged", "uses": {"per_turn": True},
            "effects": [{"damage": {"dice": "1d4", "type": "piercing"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(
        rules, damage="1d4-4", actions=MULTI_TWO_CLAWS,
    )], [1, 20])

    _multiattack(engine, instance, [15, 2, 4, 3, 1, 15, 2])

    expected = {
        "breath": {"ready": False, "used_turn": None},
        "lash": {"ready": True, "used_turn": 0},
        "thorn": {"ready": True, "used_turn": 0},
    }
    combat = _combat(instance)
    assert _enemy_state(instance)["usage"] == {"ability_rules": expected}
    assert "ability_rules" not in combat
    view = engine._actor_view(instance, combat, "enemy:fiend-1")
    assert view["usage"] == {"ability_rules": expected}
    assert _enemy_state(instance)["hp"] == 36

    loaded = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
    loaded_combat = ruleset_runtime.state(loaded)["combat"]
    assert loaded_combat["enemies"]["fiend-1"]["usage"] == {"ability_rules": expected}
    assert engine._actor_view(loaded, loaded_combat, "enemy:fiend-1")["usage"] == {
        "ability_rules": expected,
    }


@pytest.mark.parametrize("kind", ["recharge", "per_turn"])
def test_replaying_a_batch_does_not_spend_twice_or_reroll(kind) -> None:
    uses = (
        {"recharge": {"from": 5, "to": 6}} if kind == "recharge"
        else {"per_turn": True}
    )
    rules = [{
        "id": "breath", "name": "Breath", "text": "Once.", "trigger": "on_hit",
        "uses": uses, "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(
        rules, damage="1d4-4", actions=MULTI_TWO_CLAWS,
    )], [1, 20])
    intent = {
        "intent_id": "ma-replay", "type": "multiattack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:fiend-1", "target_id": "player:gm",
        "action_id": "multiattack",
    }
    rng = SequenceRng([15, 2, 4, 15, 2])
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True
    batch = resolved["event_batch"]

    assert engine.apply_batch(instance, batch)["applied"] is True
    after_first = json.dumps(_enemy_state(instance)["usage"], sort_keys=True)
    ledgers = len(ruleset_runtime.event_ledger(instance))
    hp_after_first = _player_resources(instance)["hp"]

    assert engine.apply_batch(instance, batch)["applied"] is False
    assert json.dumps(_enemy_state(instance)["usage"], sort_keys=True) == after_first
    assert len(ruleset_runtime.event_ledger(instance)) == ledgers
    assert _player_resources(instance)["hp"] == hp_after_first
    assert rng.values == []
    usage = _enemy_state(instance)["usage"]["ability_rules"]["breath"]
    assert usage == (
        {"ready": False, "used_turn": None} if kind == "recharge"
        else {"ready": True, "used_turn": 0}
    )


# ---------------------------------------------------------------------------
# 7. Determinism and no-rule baseline
# ---------------------------------------------------------------------------


def test_no_rule_flow_event_sequence_is_unchanged() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy()], [1, 20])

    events = _enemy_attack(engine, instance, [15, 2])

    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.attack.spent", "check.resolved",
        "resource.changed",
    ]
    assert not _featured(events)
    assert _hp(events, "player:gm") == [{
        "type": "resource.changed", "resource": "hp", "target_id": "player:gm",
        "delta": -4, "amount": 4, "damage_type": "slashing",
        "critical": False, "rolls": [2], "source_actor_id": "enemy:fiend-1",
    }]
    assert "usage" not in _enemy_state(instance)
    assert _player_resources(instance)["hp"] == 8


def test_fixed_seed_replays_the_same_rule_events() -> None:
    def run() -> list[dict]:
        engine, instance = _instance()
        _start(engine, instance, [_enemy(VENOM)], [1, 20])
        rng = random.Random(7)
        events = _enemy_attack(engine, instance, [], rng=rng)
        return events

    first, second = run(), run()
    assert first == second
    assert [event["type"] for event in first[4:]] == [
        "dnd2024.ability_rule.used", "check.resolved", "resource.changed",
        "condition.applied",
    ]


# ---------------------------------------------------------------------------
# 8. S1 residual wiring: every HP damage path reaches on_damaged; reactions
#    and hit triggers reach on_hit / on_damaged; enemy/summon temp HP.
# ---------------------------------------------------------------------------


def _spell_intent(instance, *, spell_ref: str, slot_level: int,
                  target_id: str | None = None,
                  target_ids: list[str] | None = None,
                  intent_id: str = "cast-1", actor_id: str = "player:gm") -> dict:
    intent: dict = {
        "intent_id": intent_id, "type": "cast_spell",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": actor_id, "spell_ref": spell_ref, "slot_level": slot_level,
    }
    if target_ids is not None:
        intent["target_ids"] = target_ids
    else:
        intent["target_id"] = target_id
    return intent


def test_spell_attack_damage_triggers_on_damaged_but_never_on_hit() -> None:
    rules = [
        {
            "id": "zap", "name": "Zap", "text": "Zaps its attacker.",
            "trigger": "on_hit", "targets": "self",
            "effects": [{"condition": {"code": "poisoned"}}],
        },
        {
            "id": "frost_burn", "name": "Frost Burn", "text": "Retorts to cold.",
            "trigger": "on_damaged", "when": {"damage_type_in": ["cold"]},
            "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
        },
        {
            "id": "melee_burn", "name": "Melee Burn", "text": "Only blades.",
            "trigger": "on_damaged", "when": {"melee_only": True},
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
    ]
    engine, instance = _instance("curious_arcanist")
    _start(engine, instance,
           [_enemy(rules, position=30, armor_class=5, attacks=[])], [20, 1])

    events = _events(engine, instance, _spell_intent(
        instance, spell_ref="spell:ray_of_frost", slot_level=0,
        target_id="enemy:fiend-1",
    ), [15, 3, 3, 4])

    featured = _featured(events)
    assert [event["source_feature"] for event in featured] == ["trait:frost_burn"]
    retort = featured[0]
    assert retort["target_id"] == "player:gm"
    assert retort["damage_type"] == "fire" and retort["amount"] == 3
    assert retort["source_actor_id"] == "enemy:fiend-1"
    assert "poisoned" not in (_enemy_state(instance).get("conditions") or {})
    assert _enemy_state(instance).get("usage") is None


def test_saving_throw_spell_damage_triggers_on_damaged() -> None:
    rules = [
        {
            "id": "radiant_burn", "name": "Radiant Burn", "text": "Burns bright.",
            "trigger": "on_damaged", "when": {"damage_type_in": ["radiant"]},
            "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
        },
        {
            "id": "melee_burn", "name": "Melee Burn", "text": "Only blades.",
            "trigger": "on_damaged", "when": {"melee_only": True},
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
    ]
    engine, instance = _instance("kindly_bulwark")
    _start(engine, instance,
           [_enemy(rules, position=30, attacks=[])], [20, 1])

    events = _events(engine, instance, _spell_intent(
        instance, spell_ref="spell:sacred_flame", slot_level=0,
        target_id="enemy:fiend-1",
    ), [1, 6, 3])

    assert _saves(events)[0]["success"] is False
    main = _hp(events, "enemy:fiend-1")[0]
    assert main["amount"] == 6 and main["damage_type"] == "radiant"
    featured = _featured(events)
    assert [event["source_feature"] for event in featured] == ["trait:radiant_burn"]
    assert featured[0]["target_id"] == "player:gm"
    assert featured[0]["amount"] == 3
    assert _enemy_state(instance).get("usage") is None


def test_automatic_spell_damage_each_bolt_reaches_on_damaged() -> None:
    rules = [{
        "id": "missile_burn", "name": "Missile Burn", "text": "Hates force.",
        "trigger": "on_damaged", "when": {"damage_type_in": ["force"]},
        "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
    }]
    engine, instance = _instance("curious_arcanist")
    _start(engine, instance,
           [_enemy(rules, position=30, attacks=[])], [20, 1])

    events = _events(engine, instance, _spell_intent(
        instance, spell_ref="spell:magic_missile", slot_level=1,
        target_ids=["enemy:fiend-1", "enemy:fiend-1", "enemy:fiend-1"],
    ), [1, 2, 3, 1, 2, 3])

    main = _hp(events, "enemy:fiend-1")
    assert [event["amount"] for event in main] == [2, 3, 4]
    featured = _rule_hp(events, "trait:missile_burn")
    assert [event["target_id"] for event in featured] == ["player:gm"] * 3
    assert [event["damage_type"] for event in featured] == ["fire"] * 3
    assert _enemy_state(instance)["hp"] == 40 - 9
    assert _enemy_state(instance).get("usage") is None


def test_persistent_tick_damage_reaches_the_holder_on_damaged_rule() -> None:
    rules = [
        {
            "id": "acid_burn", "name": "Acid Burn", "text": "Hates acid.",
            "trigger": "on_damaged", "when": {"damage_type_in": ["acid"]},
            "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
        },
        {
            "id": "melee_burn", "name": "Melee Burn", "text": "Only blades.",
            "trigger": "on_damaged", "when": {"melee_only": True},
            "effects": [{"damage": {"dice": "1d4", "type": "force"}}],
        },
    ]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:fiend-1",
        "condition": "acid_arrow_acid", "source_actor_id": "player:gm",
        "source_spell_ref": "spell:acid_arrow", "duration": "target_turn_end",
        "ticks": [{
            "at": "holder_turn_end", "damage": "1d4", "damage_type": "acid",
            "upcast_damage": "1d4", "slot_level": 2, "spell_level": 2,
            "source_actor_id": "player:gm",
        }],
    }])

    _end_turn(engine, instance, "player:gm")
    events = _end_turn(engine, instance, "enemy:fiend-1", [2, 3])

    assert _hp(events, "enemy:fiend-1")[0]["damage_type"] == "acid"
    featured = _featured(events)
    assert [event["source_feature"] for event in featured] == ["trait:acid_burn"]
    assert featured[0]["target_id"] == "player:gm"
    assert featured[0]["damage_type"] == "fire" and featured[0]["amount"] == 3
    assert events.index(_hp(events, "enemy:fiend-1")[0]) < events.index(featured[0])


def test_reaction_reduction_landing_a_hit_fires_the_attackers_on_hit_rule() -> None:
    from dnd2024_monk_common import monk_instance, monk_sheet

    rules = [{
        "id": "followup", "name": "Followup", "text": "Presses the hit.",
        "trigger": "on_hit",
        "effects": [{"damage": {"dice": "1d4", "type": "fire"}}],
    }]
    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(runtime, monk_sheet(runtime, level=3))
    _start(engine, instance, [_enemy(rules)], [20, 1])

    before_hp = engine._actor_view(instance, _combat(instance), "player:gm")["hp"]
    _end_turn(engine, instance, "player:gm")
    _enemy_attack(engine, instance, [15, 6])
    decision = _combat(instance)["pending_decisions"][0]
    assert decision["kind"] == "hit_reaction_spell"
    resolved = engine.resolve_intent(instance, {
        "intent_id": "deflect-1", "type": "decision.resolve",
        "decision_id": decision["decision_id"],
        "expected_version": _version(instance), "submitted_by": "gm",
        "option": "feature", "feature_id": "deflect_attacks",
    }, SequenceRng([1, 3]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    events = resolved["event_batch"]["events"]

    landed = next(
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and event.get("target_id") == "player:gm"
    )
    assert landed["amount"] > 0
    featured = _featured(events)
    assert [event["source_feature"] for event in featured] == ["trait:followup"]
    assert featured[0]["target_id"] == "player:gm"
    assert featured[0]["damage_type"] == "fire" and featured[0]["amount"] == 3
    assert events.index(featured[0]) > events.index(landed)
    after_hp = engine._actor_view(instance, _combat(instance), "player:gm")["hp"]
    assert before_hp - after_hp == landed["amount"] + featured[0]["amount"]


def test_hit_trigger_rider_damage_fires_the_victims_on_damaged_rule() -> None:
    from test_dnd2024_channel_control import _cleric_sheet
    from test_dnd2024_hit_trigger_window import _attack, _choose, _combat as _window_combat

    bundle = Dnd2024Runtime().load_bundle("en")
    engine, instance = _window_combat(_cleric_sheet(bundle, 7))
    enemy = ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]
    enemy["ability_rules"] = [{
        "id": "rider_retort", "name": "Rider Retort", "text": "Hates radiance.",
        "trigger": "on_damaged", "when": {"damage_type_in": ["radiant"]},
        "effects": [{"damage": {"dice": "1d4", "type": "cold"}}],
    }]
    _attack(engine, instance, weapon="item:mace", decline=False)

    events = _choose(
        engine, instance,
        {"trigger_id": "feature:divine_strike", "damage_type": "radiant"},
        rolls=[5, 3],
    )

    featured = _featured(events)
    assert [event["source_feature"] for event in featured] == ["trait:rider_retort"]
    assert featured[0]["target_id"] == "player:gm"
    assert featured[0]["damage_type"] == "cold" and featured[0]["amount"] == 3


def test_enemy_temp_hp_from_a_rule_absorbs_later_damage_and_is_visible() -> None:
    rules = [{
        "id": "ice_shell", "name": "Ice Shell", "text": "Frost armour.",
        "trigger": "on_damaged", "targets": "self",
        "effects": [{"temp_hp": {"flat": 5}}],
    }]
    engine, instance = _instance()
    _start(engine, instance, [_enemy(rules)], [20, 1])

    first = _player_attack(engine, instance, [15])
    grants = [
        event for event in _of(first, "resource.changed")
        if event.get("resource") == "temp_hp"
    ]
    assert len(grants) == 1
    assert grants[0]["target_id"] == "enemy:fiend-1"
    assert grants[0]["amount"] == 5 and grants[0]["delta"] == 5
    assert grants[0]["source_feature"] == "trait:ice_shell"
    assert _enemy_state(instance)["hp"] == 36
    assert _enemy_state(instance)["temp_hp"] == 5
    view = engine._actor_view(instance, _combat(instance), "enemy:fiend-1")
    assert view["temp_hp"] == 5
    assert view["hp"] == 36

    _combat(instance)["economy"]["attacks_remaining"] = 1
    second = _player_attack(engine, instance, [15])
    # 4 damage is fully absorbed by 5 temp HP: hp unchanged, temp down to 1.
    assert _rule_hp(second, "trait:ice_shell") == []
    assert _hp(second, "enemy:fiend-1")[0]["amount"] == 4
    assert _enemy_state(instance)["hp"] == 36
    assert _enemy_state(instance)["temp_hp"] == 1

    _combat(instance)["economy"]["attacks_remaining"] = 1
    third = _player_attack(engine, instance, [15])
    # 1 point absorbed, 3 points land on HP; the rule fires again and grants 5.
    assert _enemy_state(instance)["hp"] == 33
    assert _enemy_state(instance)["temp_hp"] == 5
    assert [event["source_feature"] for event in _featured(third)] == [
        "trait:ice_shell",
    ]


def test_reducer_temp_hp_and_absorption_for_enemies_and_summons() -> None:
    from src.rulesets.dnd2024.combat.reducer_health import (
        apply_hp_change,
        apply_temp_hp_change,
    )
    from src.rulesets.events import EventBatchError

    snapshot = {
        "ruleset_state": {
            "combat": {"enemies": {"goblin-1": {"hp": 20, "max_hp": 20}}},
            "party": {"summons": {"wolf-1": {"hp": 20, "max_hp": 20}}},
        },
    }
    apply_temp_hp_change(snapshot, {
        "type": "resource.changed", "resource": "temp_hp",
        "target_id": "enemy:goblin-1", "amount": 5,
    })
    apply_temp_hp_change(snapshot, {
        "type": "resource.changed", "resource": "temp_hp",
        "target_id": "summon:wolf-1", "amount": 4,
    })
    enemies = snapshot["ruleset_state"]["combat"]["enemies"]
    summons = snapshot["ruleset_state"]["party"]["summons"]
    assert enemies["goblin-1"]["temp_hp"] == 5
    assert summons["wolf-1"]["temp_hp"] == 4  # keep-max keeps the higher value
    assert summons["wolf-1"]["hp"] == 20

    apply_hp_change(snapshot, {
        "type": "resource.changed", "resource": "hp",
        "target_id": "enemy:goblin-1", "delta": -7, "healing": False,
    }, None)
    assert enemies["goblin-1"]["temp_hp"] == 0
    assert enemies["goblin-1"]["hp"] == 18

    apply_hp_change(snapshot, {
        "type": "resource.changed", "resource": "hp",
        "target_id": "summon:wolf-1", "delta": -3, "healing": False,
    }, None)
    assert summons["wolf-1"]["temp_hp"] == 1
    assert summons["wolf-1"]["hp"] == 20

    for target_id in ("enemy:missing-1", "summon:missing-1", "object:x"):
        with pytest.raises(EventBatchError, match="temp HP target actor is invalid"):
            apply_temp_hp_change(snapshot, {
                "type": "resource.changed", "resource": "temp_hp",
                "target_id": target_id, "amount": 2,
            })
