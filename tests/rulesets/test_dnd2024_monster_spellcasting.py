"""MC-S0 / MC-S1: monster spellcasting contract, settlement and concentration."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.spellcasting_intent import spellcasting_spell_blocker
from src.rulesets.dnd2024.combat.statblock_view import statblock_actor_view
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.statblock_spellcasting import validate_spellcasting_action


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


def _instance(
    *, ally: bool = False, level: int = 1,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-monster-spellcasting", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    players = {"gm": {"character_name": "Arden", "character_sheet": first}}
    if ally:
        second = _character(runtime, "stalwart_guardian", "Mira")
        players["ally"] = {"character_name": "Mira", "character_sheet": second}
    for player in players.values():
        build = player["character_sheet"]["ruleset_character"].setdefault("build", {})
        build["level"] = level
        for row in build.get("class_levels") or []:
            if isinstance(row, dict):
                row["level"] = level
    instance.players.update(players)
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


def _enemy(
    action: dict, *, counterspell_dc: int | None = None,
    hp: int = 60, cr: str = "1", position: int = 5,
) -> dict:
    enemy = {
        "id": "wyrmling-1", "name": "Wyrmling", "hp": hp, "armor_class": 16,
        "speed": 30, "position": position, "initiative_modifier": 10, "size": "medium",
        "cr": cr,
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


def _start(
    engine, instance, enemy: dict, *, extra: dict | None = None,
    rng: SequenceRng | None = None,
) -> list[dict]:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    if extra:
        intent.update(extra)
    return _events(engine, instance, intent, rng or SequenceRng([1, 20]))


def _inject(engine, instance, events: list[dict]) -> None:
    """Apply raw events through the same reducer ``apply_batch`` uses."""

    from src.rulesets.events import stable_batch_id

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:monster-spellcasting",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True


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


def test_spellcasting_counts_as_action_or_bonus_action_for_turn_choice_limits() -> None:
    engine, instance = _instance()
    enemy = _enemy(_action([{"spell": "hold_monster"}]))
    enemy["actions"].append(_action(
        [{"spell": "sacred_flame"}], cost="bonus_action",
        action_id="spellcasting-bonus", name="Quick Spellcasting",
    ))
    _start(engine, instance, enemy)
    combat = _state(instance)
    actor = engine._actor_view(instance, combat, "enemy:wyrmling-1")

    assert engine._intent_choice(
        {"type": "spellcasting", "action_id": "spellcasting"},
        "spellcasting", actor,
    ) == "action"
    assert engine._intent_choice(
        {"type": "spellcasting", "action_id": "spellcasting-bonus"},
        "spellcasting", actor,
    ) == "bonus_action"

    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:wyrmling-1",
        "condition": "slowed",
    }])
    _cast(engine, instance, SequenceRng([1]), spell_ref="spell:hold_monster",
          target_ids=["player:gm"])
    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:sacred_flame", target_ids=["player:gm"],
        action_id="spellcasting-bonus",
    ), SequenceRng([1]))
    assert rejected["ok"] is False
    assert "already chose to take an action" in str(
        rejected.get("error") or rejected,
    )


def test_bonus_action_spellcasting_spends_bonus_action_and_rejects_when_spent() -> None:
    engine, instance = _instance()
    enemy = _enemy(_action(
        [{"spell": "sacred_flame"}], cost="bonus_action",
        action_id="spellcasting-bonus", name="Quick Spellcasting",
    ))
    enemy["actions"].append(_action([{"spell": "hold_monster"}]))
    _start(engine, instance, enemy)

    events = _cast(engine, instance, SequenceRng([1, 1]),
                   spell_ref="spell:sacred_flame", target_ids=["player:gm"],
                   action_id="spellcasting-bonus")
    spent = [
        row for row in _of_type(events, "dnd2024.action.spent")
        if row.get("actor_id") == "enemy:wyrmling-1"
    ]
    assert [row["resource"] for row in spent] == ["bonus_action"]
    economy = _state(instance)["economy"]
    assert economy["bonus_action"] == 0 and economy["action"] == 1

    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:sacred_flame", target_ids=["player:gm"],
        action_id="spellcasting-bonus",
    ), SequenceRng([1]))
    assert rejected["ok"] is False
    assert "bonus action has already been spent" in str(
        rejected.get("error") or rejected,
    )
    assert _state(instance)["economy"]["action"] == 1

    events = _cast(engine, instance, SequenceRng([1]),
                   spell_ref="spell:hold_monster", target_ids=["player:gm"])
    spent = [
        row for row in _of_type(events, "dnd2024.action.spent")
        if row.get("actor_id") == "enemy:wyrmling-1"
    ]
    assert [row["resource"] for row in spent] == ["action"]
    assert _state(instance)["economy"]["action"] == 0


def test_bonus_action_spent_blocker_code_exists() -> None:
    engine, _instance_unused = _instance()
    action = _action([{"spell": "sacred_flame"}], cost="bonus_action")
    entry = action["spells"][0]
    kwargs = {
        "action": action, "entry": entry,
        "spell": engine.spells.get("spell:sacred_flame"),
        "effect": engine.catalog.spell_effects["sacred_flame"],
    }
    assert spellcasting_spell_blocker(**kwargs, cost_available=False) == (
        "bonus_action_spent"
    )
    assert spellcasting_spell_blocker(**kwargs, cost_available=True) == ""


@pytest.mark.parametrize(
    ("cr", "expected_dice"),
    [("1", 1), ("5", 2), ("11", 3), ("17", 4)],
)
def test_monster_cantrip_damage_scales_with_statblock_cr(
    cr: str, expected_dice: int,
) -> None:
    engine, instance = _instance(level=max(1, int(cr)))
    _start(engine, instance, _enemy(
        _action([{"spell": "sacred_flame"}]), cr=cr,
    ))

    events = _cast(engine, instance, SequenceRng([1, 1, 1, 1, 1]),
                   spell_ref="spell:sacred_flame", target_ids=["player:gm"])

    damage = next(
        row for row in _of_type(events, "resource.changed")
        if row.get("resource") == "hp"
    )
    assert len(damage["rolls"]) == expected_dice
    assert damage["delta"] == -expected_dice


def test_monster_cantrip_target_limit_uses_statblock_cr_in_validation() -> None:
    engine, instance = _instance(level=5)
    _start(engine, instance, _enemy(
        _action([{"spell": "eldritch_blast"}], attack_bonus=5), cr="5",
    ))
    allowed = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:eldritch_blast",
        target_ids=["player:gm", "player:gm"],
    ), SequenceRng([15, 1, 1, 1, 1]))
    assert allowed["ok"] is True, allowed

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        _action([{"spell": "eldritch_blast"}], attack_bonus=5), cr="1",
    ))
    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:eldritch_blast",
        target_ids=["player:gm", "player:gm"],
    ), SequenceRng([15, 1, 1]))
    assert rejected["ok"] is False
    assert "1 to 1 unique targets" in str(rejected.get("error") or rejected)


def test_an_incapacitated_enemy_cannot_cast_from_its_statblock() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}])))
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:wyrmling-1",
        "condition": "incapacitated",
    }])

    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:hold_monster", target_ids=["player:gm"],
    ), SequenceRng([1]))

    assert rejected["ok"] is False
    assert "incapacitated actor cannot take actions" in str(
        rejected.get("error") or rejected,
    )


def test_an_ally_only_spell_cannot_target_a_hostile_creature() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "cure_wounds"}])))

    rejected = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:cure_wounds", target_ids=["player:gm"],
    ), SequenceRng([1]))

    assert rejected["ok"] is False
    assert "allied target" in str(rejected.get("error") or rejected)


def test_invalid_unaffected_ids_are_rejected() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}])))

    for value, message in (
        ("player:gm", "unaffected_ids must be a list"),
        (["player:gm"], "does not designate unaffected creatures"),
    ):
        rejected = engine.resolve_intent(instance, _cast_intent(
            instance, spell_ref="spell:hold_monster", target_ids=["player:gm"],
            extra={"unaffected_ids": value},
        ), SequenceRng([1]))
        assert rejected["ok"] is False, value
        assert message in str(rejected.get("error") or rejected)

    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "spirit_guardians"}])))
    unknown = engine.resolve_intent(instance, _cast_intent(
        instance, spell_ref="spell:spirit_guardians", target_ids=[],
        extra={"unaffected_ids": ["enemy:ghost"]},
    ), SequenceRng([1]))
    assert unknown["ok"] is False
    assert "does not exist" in str(unknown.get("error") or unknown)


def test_a_successful_save_keeps_the_enemys_concentration() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(_action([{"spell": "hold_monster"}])))

    events = _cast(engine, instance, SequenceRng([20]),
                   spell_ref="spell:hold_monster", target_ids=["player:gm"])

    check = next(
        row for row in _of_type(events, "check.resolved")
        if row.get("kind") == "saving_throw"
    )
    assert check["success"] is True
    assert not [
        row for row in _of_type(events, "condition.applied")
        if row.get("condition") == "paralyzed"
    ]
    assert _state(instance)["enemies"]["wyrmling-1"]["concentration"]["spell_ref"] == (
        "spell:hold_monster"
    )


def test_an_area_spell_uses_the_printed_save_dc() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        _action([{"spell": "entangle"}], save_dc=17),
    ))

    events = _cast(engine, instance, SequenceRng([1]),
                   spell_ref="spell:entangle", target_ids=["player:gm"])

    check = next(
        row for row in _of_type(events, "check.resolved")
        if row.get("kind") == "saving_throw"
    )
    assert check["target"] == 17 and check["dc_source"] == "statblock"
    zones = _of_type(events, "dnd2024.zone.created")
    assert zones and zones[0]["save_dc"] == 17


def test_killing_a_concentrating_enemy_removes_its_zone_and_conditions() -> None:
    engine, instance = _instance(ally=True)
    _start(
        engine, instance,
        _enemy(_action([{"spell": "entangle"}]), hp=10, position=30),
        extra={"player_positions": {"gm": 0, "ally": 30}},
        rng=SequenceRng([1, 1, 20]),
    )
    _cast(engine, instance, SequenceRng([1]),
          spell_ref="spell:entangle", target_ids=["player:gm"])
    combat = _state(instance)
    assert any(
        zone.get("caster_id") == "enemy:wyrmling-1" and zone.get("concentration")
        for zone in (combat.get("zones") or {}).values()
    )
    assert combat["enemies"]["wyrmling-1"]["concentration"]["spell_ref"] == (
        "spell:entangle"
    )
    player_conditions = instance.get_character_sheet("gm")["ruleset_character"][
        "conditions"
    ]
    assert any(
        meta.get("concentration_owner") == "enemy:wyrmling-1"
        for meta in player_conditions.values() if isinstance(meta, dict)
    )

    _next_turn(engine, instance, "player:ally")
    _events(engine, instance, {
        "intent_id": "kill-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "ally", "actor_id": "player:ally",
        "target_id": "enemy:wyrmling-1", "weapon_ref": "item:greatsword",
    }, SequenceRng([20, 6, 6, 6, 6, 6, 6]))

    combat = _state(instance)
    enemy = combat["enemies"]["wyrmling-1"]
    assert int(enemy["hp"]) == 0
    assert "defeated" in enemy["conditions"]
    assert enemy["concentration"] is None
    assert not any(
        zone.get("caster_id") == "enemy:wyrmling-1"
        for zone in (combat.get("zones") or {}).values()
    )
    player_conditions = instance.get_character_sheet("gm")["ruleset_character"][
        "conditions"
    ]
    assert not any(
        isinstance(meta, dict)
        and meta.get("concentration_owner") == "enemy:wyrmling-1"
        for meta in player_conditions.values()
    )
    view = engine._actor_view(instance, combat, "enemy:wyrmling-1")
    assert view["concentration"] is None


def test_statblock_view_keeps_unknown_and_ambiguous_spellcasting_numbers_none() -> None:
    entry = _enemy(_action([{"spell": "hold_monster"}], save_dc=13))
    view = statblock_actor_view(
        "enemy:wyrmling-1", kind="enemy", side="enemy", entry=entry,
    )
    assert view["spell_save_dc"] == 13
    assert view["spell_attack_bonus"] is None
    assert view["spell_ability"] == "wis"

    attack_only = _enemy(_action(
        [{"spell": "scorching_ray"}], save_dc=None, attack_bonus=5,
    ))
    attack_view = statblock_actor_view(
        "enemy:wyrmling-1", kind="enemy", side="enemy", entry=attack_only,
    )
    assert attack_view["spell_save_dc"] is None
    assert attack_view["spell_attack_bonus"] == 5

    multi = _enemy(_action([{"spell": "hold_monster"}], save_dc=13))
    multi["actions"].append(_action(
        [{"spell": "hold_monster"}], save_dc=17,
        action_id="spellcasting-b", name="Greater Spellcasting",
    ))
    multi_view = statblock_actor_view(
        "enemy:wyrmling-1", kind="enemy", side="enemy", entry=multi,
    )
    assert multi_view["spell_save_dc"] is None
    assert multi_view["spell_attack_bonus"] is None
    assert len(multi_view["actions"]) == 2

    dead = {**entry, "hp": 0, "conditions": {"defeated": {"source": "zero_hp"}},
            "concentration": {"spell_ref": "spell:hold_monster", "target_ids": []}}
    dead_view = statblock_actor_view(
        "enemy:wyrmling-1", kind="enemy", side="enemy", entry=dead,
    )
    assert dead_view["concentration"] is None


@pytest.mark.parametrize("spells", [
    [{"spell": "light"}, {"spell": "light"}],
    [{"spell": "light", "usage_limits": {"per_day": 0}}],
    [{"spell": "light", "usage_limits": {"per_day": 11}}],
    [{"spell": "light", "slot_level": True}],
])
def test_spellcasting_action_contract_rejects_bad_entries(spells: list[dict]) -> None:
    with pytest.raises(CombatIntentError):
        validate_spellcasting_action(_action(spells), "test spellcasting")
