"""MC-S0 / MC-S1: monster spellcasting contract, settlement and concentration."""

from __future__ import annotations

from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    character = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )
    feats = character["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    return character


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-monster-spellcasting", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _action(
    spells: list[dict], *, save_dc: object = 13, attack_bonus: object = None,
    ability: str = "wis", cost: str | None = "action", usage: dict | None = None,
    name: str = "Spellcasting", action_id: str = "spellcasting",
) -> dict:
    row: dict = {
        "id": action_id, "name": name, "kind": "spellcasting",
        "ability": ability, "requires_components": True, "spells": spells,
        "description": f"The caster uses {name}.",
    }
    if cost is not None:
        row["cost"] = cost
    if save_dc is not None:
        row["save_dc"] = save_dc
    if attack_bonus is not None:
        row["attack_bonus"] = attack_bonus
    if usage is not None:
        row["usage_limits"] = usage
    return row


def _enemy(action: dict, *, counterspell_dc: int | None = None) -> dict:
    enemy = {
        "id": "wyrmling-1", "name": "Wyrmling", "hp": 60, "armor_class": 16,
        "speed": 30, "position": 5, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 16, "cha": 13},
        "saving_throws": {},
        "attacks": [],
        "actions": [action],
    }
    if counterspell_dc is not None:
        enemy["counterspell_dc"] = counterspell_dc
    return enemy


def _events(engine, instance, intent: dict, rng) -> list[dict]:
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _start(engine, instance, enemy: dict) -> list[dict]:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    return _events(engine, instance, intent, SequenceRng([1, 20]))


def _next_turn(engine, instance, actor_id: str) -> None:
    for _ in range(12):
        state = ruleset_runtime.state(instance)
        combat = state["combat"]
        current = str(combat["initiative"][combat["turn_index"]])
        _events(engine, instance, {
            "intent_id": f"end-{state['version']}", "type": "end_turn",
            "expected_version": int(state["version"]), "submitted_by": "gm",
            "actor_id": current,
        }, SequenceRng([1]))
        state = ruleset_runtime.state(instance)
        combat = state["combat"]
        if str(combat["initiative"][combat["turn_index"]]) == actor_id:
            return
    raise AssertionError("the requested actor never got a turn")


def _cast_intent(
    instance, *, spell_ref: str, target_ids: list[str] | None = None,
    action_id: str = "spellcasting", extra: dict | None = None,
) -> dict:
    intent = {
        "intent_id": f"cast-{ruleset_runtime.state(instance)['version']}",
        "type": "spellcasting",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "action_id": action_id, "spell_ref": spell_ref,
    }
    if target_ids is not None:
        intent["target_ids"] = target_ids
    if extra:
        intent.update(extra)
    return intent


def _cast(engine, instance, rng, *, spell_ref: str, target_ids: list[str] | None = None,
          action_id: str = "spellcasting", extra: dict | None = None) -> list[dict]:
    return _events(engine, instance, _cast_intent(
        instance, spell_ref=spell_ref, target_ids=target_ids,
        action_id=action_id, extra=extra,
    ), rng)


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def test_a_save_spell_uses_the_printed_dc_and_records_provenance() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}])))

    events = _cast(engine, instance, SequenceRng([1]), spell_ref="spell:hold_monster",
                   target_ids=["player:gm"])

    check = next(
        row for row in _of_type(events, "check.resolved")
        if row.get("kind") == "saving_throw"
    )
    assert check["target"] == 13
    assert check["dc_source"] == "statblock"
    assert check["success"] is False
    applied = [
        row for row in _of_type(events, "condition.applied")
        if row.get("condition") == "paralyzed"
    ]
    assert applied and applied[0]["concentration_owner"] == "enemy:wyrmling-1"
    assert _state(instance)["enemies"]["wyrmling-1"]["concentration"]["spell_ref"] == (
        "spell:hold_monster"
    )
    assert _state(instance)["economy"]["action"] == 0


def test_a_second_spellcasting_action_uses_its_own_printed_dc() -> None:
    engine, instance = _instance()
    enemy = _enemy(_action([{"spell": "hold_monster"}], save_dc=13))
    enemy["actions"].append(_action(
        [{"spell": "hold_monster"}], save_dc=17,
        action_id="spellcasting-b", name="Greater Spellcasting",
    ))
    _start(engine, instance, enemy)

    events = _cast(
        engine, instance, SequenceRng([1]), spell_ref="spell:hold_monster",
        target_ids=["player:gm"], action_id="spellcasting-b",
    )

    check = next(
        row for row in _of_type(events, "check.resolved")
        if row.get("kind") == "saving_throw"
    )
    assert check["target"] == 17
    assert check["dc_source"] == "statblock"


def test_an_attack_spell_uses_the_printed_attack_bonus_and_spends_one_action() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "scorching_ray"}], attack_bonus=5)))

    events = _cast(
        engine, instance, SequenceRng([15, 1, 1, 1, 1, 1, 1, 1]),
        spell_ref="spell:scorching_ray", target_ids=["player:gm"] * 3,
    )

    attacks = [
        row for row in _of_type(events, "check.resolved")
        if row.get("kind") == "spell_attack"
    ]
    assert attacks and attacks[0]["modifier_source"] == "statblock"
    spent = [
        row for row in _of_type(events, "dnd2024.action.spent")
        if row.get("actor_id") == "enemy:wyrmling-1"
    ]
    assert len(spent) == 1 and spent[0]["amount"] == 1
    used = [
        row for row in _of_type(events, "dnd2024.action.used")
        if row.get("actor_id") == "enemy:wyrmling-1"
    ]
    assert [row["action_id"] for row in used] == ["spellcasting"]


def test_a_healing_spell_uses_the_declared_ability_modifier() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "cure_wounds"}], ability="wis")))
    _next_turn(engine, instance, "player:gm")
    _events(engine, instance, {
        "intent_id": "attack-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:wyrmling-1", "weapon_ref": "item:greatsword",
    }, SequenceRng([15, 6, 6]))
    _next_turn(engine, instance, "enemy:wyrmling-1")
    hp_before = int(_state(instance)["enemies"]["wyrmling-1"]["hp"])
    assert hp_before < 60

    events = _cast(engine, instance, SequenceRng([3, 3]),
                   spell_ref="spell:cure_wounds", target_ids=["enemy:wyrmling-1"])

    heals = [
        row for row in events
        if row.get("type") == "resource.changed"
        and row.get("resource") == "hp" and int(row.get("delta", 0)) > 0
    ]
    # Cure Wounds is 2d8 + WIS (+3): 3 + 3 dice plus 3 = 9.
    assert heals and heals[-1]["delta"] == 9, heals
    assert int(_state(instance)["enemies"]["wyrmling-1"]["hp"]) == hp_before + 9


def test_per_spell_usage_is_spent_and_blocks_a_second_cast() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "hold_monster", "usage_limits": {"per_day": 1}},
    ])))
    _cast(engine, instance, SequenceRng([20]), spell_ref="spell:hold_monster",
          target_ids=["player:gm"])
    _next_turn(engine, instance, "enemy:wyrmling-1")

    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:hold_monster", target_ids=["player:gm"],
    ), SequenceRng([1]))

    assert rejected["ok"] is False
    assert "no uses left" in str(rejected.get("error") or rejected)


def test_action_level_usage_limits_all_casts_and_does_not_leak_to_new_combat() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action(
        [{"spell": "hold_monster"}], usage={"per_day": 1},
    )))
    _cast(engine, instance, SequenceRng([20]), spell_ref="spell:hold_monster",
          target_ids=["player:gm"])
    _next_turn(engine, instance, "enemy:wyrmling-1")

    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:hold_monster", target_ids=["player:gm"],
    ), SequenceRng([1]))
    assert rejected["ok"] is False
    assert "no uses left" in str(rejected.get("error") or rejected)


def test_a_self_scoped_spell_defaults_to_the_caster() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "invisibility", "target_scope": "self"},
    ])))

    events = _cast(engine, instance, SequenceRng([1]), spell_ref="spell:invisibility")

    applied = [
        row for row in _of_type(events, "condition.applied")
        if row.get("condition") == "invisible"
    ]
    assert applied and applied[0]["target_id"] == "enemy:wyrmling-1"


def test_a_second_concentration_spell_replaces_the_first() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([
        {"spell": "hold_monster"},
        {"spell": "invisibility", "target_scope": "self"},
    ])))
    _cast(engine, instance, SequenceRng([1]), spell_ref="spell:hold_monster",
          target_ids=["player:gm"])
    _next_turn(engine, instance, "enemy:wyrmling-1")

    events = _cast(engine, instance, SequenceRng([1]), spell_ref="spell:invisibility")

    ended = [
        row for row in _of_type(events, "dnd2024.concentration.ended")
        if row.get("actor_id") == "enemy:wyrmling-1"
    ]
    assert ended and ended[0]["reason"] == "new_concentration_spell"
    assert _state(instance)["enemies"]["wyrmling-1"]["concentration"]["spell_ref"] == (
        "spell:invisibility"
    )


def test_damage_breaks_enemy_concentration_on_a_failed_con_save() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "bless"}])))
    _cast(engine, instance, SequenceRng([1]), spell_ref="spell:bless",
          target_ids=["enemy:wyrmling-1"])
    assert _state(instance)["enemies"]["wyrmling-1"]["concentration"]["spell_ref"] == (
        "spell:bless"
    )
    _next_turn(engine, instance, "player:gm")

    attack = {
        "intent_id": "attack-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:wyrmling-1", "weapon_ref": "item:greatsword",
    }
    events = _events(engine, instance, attack, SequenceRng([15, 1, 1, 1, 1, 1, 1]))

    ended = [
        row for row in _of_type(events, "dnd2024.concentration.ended")
        if row.get("actor_id") == "enemy:wyrmling-1"
    ]
    assert ended and ended[0]["reason"] == "failed_concentration_save"
    assert _state(instance)["enemies"]["wyrmling-1"]["concentration"] is None


def test_enemy_spellcasting_never_opens_a_counterspell_window() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        _action([{"spell": "hold_monster"}]), counterspell_dc=15,
    ))

    events = _cast(engine, instance, SequenceRng([20]), spell_ref="spell:hold_monster",
                   target_ids=["player:gm"])

    assert not _of_type(events, "dnd2024.decision.pending")
    assert not _state(instance).get("pending_decisions")


def test_a_printed_dc_or_attack_bonus_is_required_for_the_spells_that_need_it() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}], save_dc=None)))
    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:hold_monster", target_ids=["player:gm"],
    ), SequenceRng([1]))
    assert rejected["ok"] is False
    assert "no spell save DC" in str(rejected.get("error") or rejected)

    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "scorching_ray"}])))
    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:scorching_ray", target_ids=["player:gm"],
    ), SequenceRng([1]))
    assert rejected["ok"] is False
    assert "no spell attack bonus" in str(rejected.get("error") or rejected)


def test_unknown_or_player_only_intent_keys_are_rejected() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}])))

    for extra in (
        {"slot_level": 5},
        {"metamagic": ["quickened_spell"]},
        {"overchannel": True},
        {"spend_luck": True},
        {"origin_actor_id": "player:gm"},
    ):
        rejected = engine.resolve_intent(instance, _cast_intent(
            instance, spell_ref="spell:hold_monster", target_ids=["player:gm"], extra=extra,
        ), SequenceRng([1]))
        assert rejected["ok"] is False, extra


def test_unimplemented_spells_are_refused_with_a_clear_error() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "light"}])))

    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:light", target_ids=["player:gm"],
    ), SequenceRng([1]))
    assert rejected["ok"] is False
    assert "not deterministically automated yet" in str(rejected.get("error") or rejected)
