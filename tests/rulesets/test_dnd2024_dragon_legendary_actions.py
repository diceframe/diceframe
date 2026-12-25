"""S0-MM14 C3: the remaining dragon legendary actions, settled by the real engine.

Each option is parsed from its printed sentence by the importer and fed to a
stat-block enemy through ``combat.start`` and the legendary action window.
Assertions read the event ledger, the authoritative condition ledger and the
shared roll helpers, not hand-built payloads.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.check_modes import condition_flags, effective_speed
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_srd_importer import IMP


@dataclass
class Rng:
    values: list[int]
    default_max: bool = True

    def randint(self, minimum: int, maximum: int) -> int:
        if self.values:
            value = self.values.pop(0)
        elif self.default_max:
            value = maximum
        else:
            value = minimum
        assert minimum <= value <= maximum, (minimum, value, maximum)
        return value


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-dragon-la", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


SCORCHING = (
    "Dexterity Saving Throw: DC 16, one creature the dragon can see within 120 feet. "
    "Failure: 27 (6d8) Fire damage, and the target's Speed is halved until the end of "
    "its next turn."
)
FREEZING = (
    "Constitution Saving Throw: DC 14, each creature in a 30-foot-radius Sphere "
    "[Area of Effect]|XPHB|Sphere centered on a point the dragon can see within 120 feet. "
    "Failure: 7 (2d6) Cold damage, and the target's Speed is 0 until the end of the "
    "target's next turn."
)
CLOUD = (
    "Dexterity Saving Throw: DC 17, one creature the dragon can see within 120 feet. "
    "Failure: 22 (4d10) Poison damage, and the target has Disadvantage on saving throws "
    "to maintain Concentration until the end of its next turn."
)
GIGGLING = (
    "Charisma Saving Throw: DC 17, one creature the dragon can see within 90 feet. "
    "Failure: 24 (7d6) Psychic damage. Until the end of its next turn, the target rolls "
    "1d6 whenever it makes an ability check or attack roll and subtracts the number "
    "rolled from the D20 Test."
)
NOXIOUS = (
    "Constitution Saving Throw: DC 17, each creature in a 20-foot-radius Sphere "
    "[Area of Effect]|XPHB|Sphere centered on a point the dragon can see within 90 feet. "
    "Failure: 7 (2d6) Poison damage, and the target takes a -2 penalty to AC until the "
    "end of its next turn."
)
COLD_GALE = (
    "Dexterity Saving Throw: DC 19, each creature in a 60-foot-long, 10-foot-wide Line. "
    "Failure: 14 (4d6) Cold damage, and the target is pushed up to 30 feet straight away "
    "from the dragon. Success: Half damage only."
)
CLOAKED = (
    "The dragon uses Spellcasting to cast Invisibility on itself, and it can fly up to "
    "half its Fly Speed. The dragon can't take this action again until the start of "
    "its next turn."
)
BLUE_SPELLCASTING = (
    "The dragon casts one of the following spells, requiring no Material components and "
    "using Charisma as the spellcasting ability (spell save DC 18):\n\n"
    "- **At Will:** Detect Magic, Invisibility, Mage Hand, Shatter\n"
    "- **1/Day Each:** Scrying, Sending"
)


def _la_option(
    name: str, desc: str, *, spellcasting: str | None = None,
    attacks: list[dict] | None = None,
) -> list[dict]:
    actions: list[dict] = []
    if spellcasting is not None:
        actions.append({
            "name": "Spellcasting", "action_type": "ACTION", "desc": spellcasting,
        })
    actions.append({
        "name": name, "action_type": "LEGENDARY_ACTION", "desc": desc,
        "legendary_action_cost": 1,
    })
    rows = IMP.parse_legendary_actions({"actions": actions, "traits": []}, attacks or [])
    assert len(rows) == 1, rows
    return rows


def _enemy(
    options: list[dict], *, attacks: list[dict] | None = None,
    speeds: dict[str, int] | None = None, hp: int = 200,
    armor_class: int = 18, position: int = 5, enemy_id: str = "dragon-1",
    name: str = "Test Dragon", senses: dict[str, int] | None = None,
) -> dict:
    enemy: dict[str, Any] = {
        "id": enemy_id, "name": name, "hp": hp, "max_hp": hp,
        "armor_class": armor_class, "speed": 30, "position": position,
        "initiative_modifier": -10, "size": "huge", "cr": "1/4",
        "abilities": {"str": 25, "dex": 10, "con": 23, "int": 16, "wis": 15, "cha": 20},
        "saving_throws": {},
        "attacks": attacks if attacks is not None else [{
            "id": "rend-0", "name": "Rend", "attack_bonus": 5,
            "damage": [{"dice": "1d4", "type": "slashing"}], "range": 5,
        }],
        "actions": [],
        "legendary_action_uses": 3,
        "legendary_actions": options,
    }
    if speeds is not None:
        enemy["speeds"] = speeds
    if senses is not None:
        enemy["senses"] = senses
    return enemy


def _events(
    engine: Dnd2024CombatEngine, instance: GameInstance, intent: dict,
    rng: Rng | None = None,
) -> list[dict]:
    resolved = engine.resolve_intent(instance, intent, rng or Rng([]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _of(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _state(instance: GameInstance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _start(
    engine: Dnd2024CombatEngine, instance: GameInstance,
    enemies: list[dict], *, board: dict | None = None,
    spatial_positions: dict | None = None,
) -> list[dict]:
    intent: dict[str, Any] = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemies,
    }
    if board is not None:
        intent["board"] = board
        intent["player_positions"] = {"gm": 0}
        intent["spatial_positions"] = spatial_positions
    values = [
        20 if uid == "gm" else 1 for uid in sorted(instance.players)
    ] + [1] * len(enemies)
    return _events(engine, instance, intent, Rng(values))


def _end_current(engine: Dnd2024CombatEngine, instance: GameInstance) -> list[dict]:
    state = ruleset_runtime.state(instance)
    current = _state(instance)["initiative"][_state(instance)["turn_index"]]
    submitter = (
        current.removeprefix("player:") if current.startswith("player:") else "gm"
    )
    return _events(engine, instance, {
        "intent_id": f"end-{state['version']}", "type": "end_turn",
        "expected_version": int(state["version"]), "submitted_by": submitter,
        "actor_id": current,
    })


def _open_window(engine: Dnd2024CombatEngine, instance: GameInstance) -> list[dict]:
    events = _end_current(engine, instance)
    assert _of(events, "dnd2024.legendary_window.opened"), events
    return events


def _la_intent(
    instance: GameInstance, option_id: str, extra: dict | None = None,
    *, actor_id: str = "enemy:dragon-1",
) -> dict:
    state = ruleset_runtime.state(instance)
    window = _state(instance)["legendary_window"]
    intent: dict[str, Any] = {
        "intent_id": f"la-{state['version']}",
        "type": "legendary_action",
        "expected_version": int(state["version"]),
        "submitted_by": "gm",
        "window_id": window["window_id"],
        "actor_id": actor_id,
        "option_id": option_id,
    }
    if extra:
        intent.update(extra)
    return intent


def _la(
    engine: Dnd2024CombatEngine, instance: GameInstance, option_id: str,
    extra: dict | None = None, rng: Rng | None = None,
) -> list[dict]:
    return _events(engine, instance, _la_intent(instance, option_id, extra), rng)


def _player_conditions(engine: Dnd2024CombatEngine, instance: GameInstance) -> dict:
    combat = _state(instance)
    return engine._actor_view(instance, combat, "player:gm")["conditions"]


def _window_row(engine: Dnd2024CombatEngine, instance: GameInstance, option_id: str) -> dict:
    rows = engine.available_intents(instance, "gm")
    return next(
        row for row in rows
        if row.get("type") == "legendary_action" and row.get("option_id") == option_id
    )


# ---------------------------------------------------------------------------
# Scorching Sands: fire damage + Speed halved until the target's next turn
# ---------------------------------------------------------------------------


def test_scorching_sands_halves_speed_and_expires_at_target_turn_end() -> None:
    engine, instance = _instance()
    options = _la_option("Scorching Sands", SCORCHING)
    assert options[0]["effect"] == {
        "kind": "save_action", "ability": "dex", "dc": 16,
        "on_fail": [
            {"damage": [{"dice": "6d8", "type": "fire"}]},
            {"condition": {"code": "scorching_sands"},
             "lifetime": {"duration": "target_turn_end"}},
        ],
        "range_ft": 120, "requires_sight": True,
    }
    _start(engine, instance, [_enemy(options)])
    _open_window(engine, instance)
    row = _window_row(engine, instance, "scorching-sands")
    assert row["effect_kind"] == "save_action" and row["available"] is True
    assert row["range_ft"] == 120 and row["requires_sight"] is True

    events = _la(
        engine, instance, "scorching-sands",
        {"target_ids": ["player:gm"]}, Rng([], default_max=False),
    )

    save = next(
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "saving_throw"
    )
    assert save["ability"] == "dex" and save["target"] == 16 and save["success"] is False
    hp = [
        event for event in _of(events, "resource.changed")
        if event.get("resource") == "hp" and event.get("target_id") == "player:gm"
    ]
    assert hp and hp[0]["delta"] == -6
    applied = _of(events, "condition.applied")
    assert len(applied) == 1
    assert applied[0]["condition"] == "scorching_sands"
    assert applied[0]["duration"] == "target_turn_end"
    conditions = _player_conditions(engine, instance)
    assert "scorching_sands" in conditions
    assert condition_flags(engine.catalog.conditions, conditions)["speed_halved"] is True
    assert effective_speed(engine.catalog.conditions, conditions, 30) == 15
    used = _of(events, "dnd2024.legendary_action.used")
    assert len(used) == 1
    assert used[0]["option_id"] == "scorching-sands" and used[0]["cost"] == 1
    # The window closes and advances to the dragon's own turn, whose start
    # refills the pool back to 3.
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 3
    assert _state(instance)["legendary_window"] is None
    assert _state(instance)["initiative"][_state(instance)["turn_index"]] == "enemy:dragon-1"

    _end_current(engine, instance)  # dragon's own turn -> player's turn
    _end_current(engine, instance)  # player's next turn ends
    # The dragon's pool refilled and its option lock cleared on its own turn,
    # so ending the player's turn opens a fresh window before the turn advances.
    if _state(instance).get("legendary_window") is not None:
        state = ruleset_runtime.state(instance)
        _events(engine, instance, {
            "intent_id": f"skip-{state['version']}",
            "type": "legendary_action.skip",
            "expected_version": int(state["version"]),
            "submitted_by": "gm",
            "window_id": _state(instance)["legendary_window"]["window_id"],
        })
    # Turn-end expiry runs when the turn actually advances (after the window).
    assert "scorching_sands" not in _player_conditions(engine, instance)


def test_scorching_sands_success_leaves_no_damage_or_condition() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_enemy(_la_option("Scorching Sands", SCORCHING))])
    _open_window(engine, instance)

    events = _la(
        engine, instance, "scorching-sands",
        {"target_ids": ["player:gm"]}, Rng([20], default_max=False),
    )

    save = next(
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "saving_throw"
    )
    assert save["success"] is True
    assert not _of(events, "condition.applied")
    assert _player_conditions(engine, instance) == {}


# ---------------------------------------------------------------------------
# Freezing Burst: sphere cold damage + Speed 0 until the target's next turn
# ---------------------------------------------------------------------------


def test_freezing_burst_is_a_sphere_and_zeroes_speed() -> None:
    engine, instance = _instance()
    options = _la_option("Freezing Burst", FREEZING)
    effect = options[0]["effect"]
    assert effect["area"] == {"shape": "sphere", "size_ft": 30}
    assert effect["range_ft"] == 120 and effect["requires_sight"] is True
    assert effect["on_fail"][0] == {"damage": [{"dice": "2d6", "type": "cold"}]}
    assert effect["on_fail"][1]["condition"]["code"] == "freezing_burst"
    _start(engine, instance, [_enemy(options)])
    _open_window(engine, instance)

    events = _la(
        engine, instance, "freezing-burst",
        {"target_ids": ["player:gm"]}, Rng([], default_max=False),
    )

    save = next(
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "saving_throw"
    )
    assert save["ability"] == "con" and save["target"] == 14 and save["success"] is False
    applied = _of(events, "condition.applied")
    assert [event["condition"] for event in applied] == ["freezing_burst"]
    conditions = _player_conditions(engine, instance)
    assert condition_flags(engine.catalog.conditions, conditions)["speed_zero"] is True
    assert effective_speed(engine.catalog.conditions, conditions, 30) == 0


# ---------------------------------------------------------------------------
# Cloud of Insects: poison damage + Disadvantage on concentration saves
# ---------------------------------------------------------------------------


def test_cloud_of_insects_gives_disadvantage_on_concentration_saves() -> None:
    engine, instance = _instance()
    options = _la_option("Cloud of Insects", CLOUD)
    _start(engine, instance, [_enemy(options)])
    _open_window(engine, instance)

    events = _la(
        engine, instance, "cloud-of-insects",
        {"target_ids": ["player:gm"]}, Rng([], default_max=False),
    )

    applied = _of(events, "condition.applied")
    assert [event["condition"] for event in applied] == ["cloud_of_insects"]
    assert engine.catalog.conditions["cloud_of_insects"]["check_modes"] == [
        {"surface": "concentration", "mode": "disadvantage"},
    ]

    combat = _state(instance)
    target = engine._actor_view(instance, combat, "player:gm")
    target["concentration"] = {"spell_ref": "spell:bless"}
    events = engine._concentration_events(instance, combat, target, 10, Rng([15, 5]))
    check = events[0]
    assert check["kind"] == "concentration"
    assert check["rolls"] == [15, 5]
    assert check["natural"] == 5
    assert check["disadvantage_sources"] == [
        {"code": "cloud_of_insects", "mode": "disadvantage"},
    ]

    # Without the condition the same first die is used alone: no second d20.
    target["conditions"] = {}
    clean = engine._concentration_events(instance, combat, target, 10, Rng([15, 5]))
    assert clean[0]["rolls"] == [15]
    assert clean[0]["natural"] == 15
    assert "disadvantage_sources" not in clean[0]


# ---------------------------------------------------------------------------
# Giggling Magic: psychic damage + 1d6/1d8 subtracted from ability checks and
# attack rolls
# ---------------------------------------------------------------------------


def test_giggling_magic_penalty_die_applies_to_ability_checks_and_attack_rolls() -> None:
    engine, instance = _instance()
    options = _la_option("Giggling Magic", GIGGLING)
    effect = options[0]["effect"]
    assert effect["on_fail"][0] == {"damage": [{"dice": "7d6", "type": "psychic"}]}
    assert effect["on_fail"][1]["condition"]["code"] == "giggling_magic_d6"
    assert engine.catalog.conditions["giggling_magic_d6"]["check_penalty_dice"] == [
        {"die": 6, "kinds": ["ability_check", "attack"]},
    ]
    _start(engine, instance, [_enemy(options)])
    _open_window(engine, instance)

    events = _la(
        engine, instance, "giggling-magic",
        {"target_ids": ["player:gm"]}, Rng([], default_max=False),
    )
    assert [event["condition"] for event in _of(events, "condition.applied")] == [
        "giggling_magic_d6",
    ]
    assert "giggling_magic_d6" in _player_conditions(engine, instance)

    # The window closes and advances to the dragon; pass its turn back to the
    # player so the cursed target rolls its own checks.
    _end_current(engine, instance)
    assert _state(instance)["initiative"][_state(instance)["turn_index"]] == "player:gm"

    actor = engine._actor_view(instance, _state(instance), "player:gm")
    modifier = ability_modifier(int(actor["abilities"]["str"]))
    check_events = _events(engine, instance, {
        "intent_id": "ac-1", "type": "ability_check",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "ability": "str", "dc": 10, "check_cost": "none",
    }, Rng([10, 4]))
    check = next(
        event for event in _of(check_events, "check.resolved")
        if event.get("kind") == "ability_check"
    )
    assert check["check_penalty"] == 4
    assert check["check_penalty_rolls"] == [
        {"condition": "giggling_magic_d6", "die": 6, "roll": 4},
    ]
    assert check["total"] == 10 + modifier - 4

    rows = engine.available_intents(instance, "gm")
    attack_row = next(row for row in rows if row.get("type") == "attack")
    weapon_ref = str(attack_row["weapons"][0]["weapon_ref"])
    attack_events = _events(engine, instance, {
        "intent_id": "atk-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:dragon-1", "weapon_ref": weapon_ref,
    }, Rng([15, 3, 1, 1, 1, 1], default_max=False))
    attack = next(
        event for event in _of(attack_events, "check.resolved")
        if event.get("kind") == "attack"
    )
    assert attack["natural"] == 15
    assert attack["check_penalty"] == 3
    assert attack["check_penalty_rolls"] == [
        {"condition": "giggling_magic_d6", "die": 6, "roll": 3},
    ]
    assert attack["total"] == (
        15 + int(attack["modifier"]) + int(attack["check_bonus"]) - 3
    )


def test_ancient_giggling_magic_uses_a_d8_penalty_die() -> None:
    options = _la_option("Giggling Magic", GIGGLING.replace("1d6", "1d8"))
    effect = options[0]["effect"]
    assert effect["on_fail"][1]["condition"]["code"] == "giggling_magic_d8"
    engine, _instance_ = _instance()
    assert engine.catalog.conditions["giggling_magic_d8"]["check_penalty_dice"] == [
        {"die": 8, "kinds": ["ability_check", "attack"]},
    ]


# ---------------------------------------------------------------------------
# Noxious Miasma: poison damage + -2 AC until the target's next turn
# ---------------------------------------------------------------------------


def test_noxious_miasma_penalizes_armor_class() -> None:
    engine, instance = _instance()
    options = _la_option("Noxious Miasma", NOXIOUS)
    effect = options[0]["effect"]
    assert effect["area"] == {"shape": "sphere", "size_ft": 20}
    assert effect["on_fail"][1]["condition"]["code"] == "noxious_miasma"
    assert engine.catalog.conditions["noxious_miasma"]["armor_class_bonus"] == -2
    _start(engine, instance, [_enemy(options)])
    _open_window(engine, instance)

    events = _la(
        engine, instance, "noxious-miasma",
        {"target_ids": ["player:gm"]}, Rng([], default_max=False),
    )
    assert [event["condition"] for event in _of(events, "condition.applied")] == [
        "noxious_miasma",
    ]
    combat = _state(instance)
    target = engine._actor_view(instance, combat, "player:gm")
    base_ac = int(target["armor_class"])
    assert effective_armor_class(target, engine.catalog.conditions) == base_ac - 2

    # The window closed and advanced to the dragon's own turn: an attack total
    # that would miss the printed AC hits because of the -2 penalty.
    assert combat["initiative"][combat["turn_index"]] == "enemy:dragon-1"
    natural = base_ac - 1 - 5
    assert 1 <= natural <= 20, (base_ac, natural)
    attack_events = _events(engine, instance, {
        "intent_id": "dragon-atk-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:dragon-1",
        "target_id": "player:gm", "attack_id": "rend-0",
    }, Rng([natural, 1], default_max=False))
    attack = next(
        event for event in _of(attack_events, "check.resolved")
        if event.get("kind") == "attack"
    )
    assert attack["target"] == base_ac - 2
    assert attack["success"] is True


# ---------------------------------------------------------------------------
# Cold Gale: line cold damage + push on failure, half damage on success
# ---------------------------------------------------------------------------


def test_cold_gale_pushes_on_failure_and_halves_damage_on_success() -> None:
    engine, instance = _instance()
    options = _la_option("Cold Gale", COLD_GALE)
    effect = options[0]["effect"]
    assert effect["area"] == {"shape": "line", "size_ft": 60, "width_ft": 10}
    assert effect["on_fail"] == [
        {"damage": [{"dice": "4d6", "type": "cold"}]},
        {"push": 30},
    ]
    assert effect["on_success"] == [{"damage": [{"dice": "2d6", "type": "cold"}]}]
    _start(engine, instance, [_enemy(options)])
    _open_window(engine, instance)

    failed = _la(
        engine, instance, "cold-gale",
        {"target_ids": ["player:gm"]}, Rng([], default_max=False),
    )
    save = next(
        event for event in _of(failed, "check.resolved")
        if event.get("kind") == "saving_throw"
    )
    assert save["ability"] == "dex" and save["target"] == 19 and save["success"] is False
    hp = [
        event for event in _of(failed, "resource.changed")
        if event.get("resource") == "hp" and event.get("target_id") == "player:gm"
    ]
    assert hp and hp[0]["delta"] == -4
    pushes = [
        event for event in _of(failed, "dnd2024.position.changed")
        if event.get("actor_id") == "player:gm"
    ]
    assert pushes and pushes[0]["feet"] == 30
    assert pushes[0]["away_from"] == "enemy:dragon-1"
    assert not _of(failed, "condition.applied")

    engine2, instance2 = _instance()
    _start(engine2, instance2, [_enemy(_la_option("Cold Gale", COLD_GALE))])
    _open_window(engine2, instance2)
    succeeded = _la(
        engine2, instance2, "cold-gale",
        {"target_ids": ["player:gm"]}, Rng([20], default_max=False),
    )
    save2 = next(
        event for event in _of(succeeded, "check.resolved")
        if event.get("kind") == "saving_throw"
    )
    assert save2["success"] is True
    hp2 = [
        event for event in _of(succeeded, "resource.changed")
        if event.get("resource") == "hp" and event.get("target_id") == "player:gm"
    ]
    assert hp2 and hp2[0]["delta"] == -2
    assert not [
        event for event in _of(succeeded, "dnd2024.position.changed")
        if event.get("actor_id") == "player:gm"
    ]


# ---------------------------------------------------------------------------
# Cloaked Flight: Invisibility on itself, then fly half its Fly Speed
# ---------------------------------------------------------------------------


def _cloaked_enemy(*, senses: dict[str, int] | None = None) -> dict:
    options = _la_option(
        "Cloaked Flight", CLOAKED, spellcasting=BLUE_SPELLCASTING,
    )
    return _enemy(
        options, speeds={"walk": 40, "fly": 80}, senses=senses,
    )


def test_cloaked_flight_casts_invisibility_then_flies_half_fly_speed() -> None:
    engine, instance = _instance()
    options = _la_option("Cloaked Flight", CLOAKED, spellcasting=BLUE_SPELLCASTING)
    assert options[0]["effect"] == {
        "kind": "spellcasting", "spell": "invisibility", "ability": "cha",
        "save_dc": 18, "requires_components": True, "target_scope": "self",
        "displacement": {"kind": "move", "fraction": "half", "provokes": True},
    }
    _start(engine, instance, [_cloaked_enemy()])
    _open_window(engine, instance)
    row = _window_row(engine, instance, "cloaked-flight")
    assert row["effect_kind"] == "spellcasting" and row["available"] is True
    assert row["spell"] == "invisibility" and row["target_scope"] == "self"
    assert row["displacement"] == {"kind": "move", "fraction": "half", "provokes": True}

    # A move beyond half the Fly Speed (80 / 2 = 40) is refused.
    rejected = engine.validate_intent(instance, _la_intent(
        instance, "cloaked-flight", {"distance": 45},
    ))
    assert rejected["ok"] is False
    assert "half its Speed" in str(rejected.get("error") or "")

    events = _la(engine, instance, "cloaked-flight", {"distance": 40})

    applied = [
        event for event in _of(events, "condition.applied")
        if event.get("condition") == "invisible"
    ]
    assert len(applied) == 1
    assert applied[0]["target_id"] == "enemy:dragon-1"
    assert _state(instance)["enemies"]["dragon-1"]["concentration"]["spell_ref"] == (
        "spell:invisibility"
    )
    moves = _of(events, "dnd2024.position.changed")
    assert len(moves) == 1
    assert moves[0]["actor_id"] == "enemy:dragon-1"
    assert moves[0]["distance"] == 40 and moves[0]["movement_cost"] == 0
    assert _state(instance)["positions"]["enemy:dragon-1"] == 45
    # The adjacent player cannot see the invisible dragon: no Opportunity Attack.
    assert not _of(events, "dnd2024.decision.pending")
    assert not _of(events, "dnd2024.action.spent")
    used = _of(events, "dnd2024.legendary_action.used")
    assert len(used) == 1
    assert used[0]["option_id"] == "cloaked-flight" and used[0]["cost"] == 1
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 3
    assert _state(instance)["legendary_window"] is None
    assert _state(instance)["initiative"][_state(instance)["turn_index"]] == "enemy:dragon-1"


def test_cloaked_flight_provokes_when_the_threat_can_see_invisible() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_cloaked_enemy()])
    instance.get_character_sheet("gm")["ruleset_character"].setdefault(
        "conditions", {},
    )["see_invisibility"] = {"source": "test"}
    _open_window(engine, instance)

    events = _la(engine, instance, "cloaked-flight", {"distance": 40})

    decisions = _of(events, "dnd2024.decision.pending")
    assert len(decisions) == 1
    assert decisions[0]["kind"] == "opportunity_attack"
    assert decisions[0]["threat_actor_ids"] == ["player:gm"]
    assert decisions[0]["movement"]["distance"] == 40
    # The movement is held by the decision; the window is settling, not closed.
    window = _state(instance)["legendary_window"]
    assert window["phase"] == "settling"

    resolved = _events(engine, instance, {
        "intent_id": "decline-oa", "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
        "decision_id": decisions[0]["decision_id"],
        "option": "decline",
    })
    assert _of(resolved, "dnd2024.decision.cleared")
    moves = [
        event for event in _of(resolved, "dnd2024.position.changed")
        if event.get("actor_id") == "enemy:dragon-1"
    ]
    assert len(moves) == 1 and moves[0]["distance"] == 40
    assert len(_of(resolved, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["legendary_window"] is None
    assert _state(instance)["positions"]["enemy:dragon-1"] == 45


def test_cloaked_flight_can_stay_in_place_when_no_landing_cell_is_free() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_cloaked_enemy()], board={
        "id": "scene:tiny", "width": 2, "height": 1, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }, spatial_positions={
        "player:gm": {"x": 0, "y": 0}, "enemy:dragon-1": {"x": 1, "y": 0},
    })
    # "can fly up to half its Fly Speed" includes 0 feet: even on a board with
    # no free landing cell the self-cast stays available, in place.
    _open_window(engine, instance)
    row = _window_row(engine, instance, "cloaked-flight")
    assert row["available"] is True

    events = _la(engine, instance, "cloaked-flight", {"target_cell": {"x": 1, "y": 0}})

    assert [
        event for event in _of(events, "condition.applied")
        if event.get("condition") == "invisible"
    ]
    assert _state(instance)["spatial_position"]["enemy:dragon-1"]["x"] == 1


def test_grid_cloaked_flight_uses_target_cell_and_fly_budget() -> None:
    engine, instance = _instance()
    board = {
        "id": "scene:test-hall", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    _start(
        engine, instance, [_cloaked_enemy()], board=board,
        spatial_positions={
            "player:gm": {"x": 1, "y": 1}, "enemy:dragon-1": {"x": 3, "y": 1},
        },
    )
    _open_window(engine, instance)
    # Half the Fly Speed (80 / 2 = 40 ft = 8 cells) bounds the landing cell.
    too_far = engine.validate_intent(instance, _la_intent(
        instance, "cloaked-flight", {"target_cell": {"x": 11, "y": 9}},
    ))
    assert too_far["ok"] is False
    occupied = engine.validate_intent(instance, _la_intent(
        instance, "cloaked-flight", {"target_cell": {"x": 1, "y": 1}},
    ))
    assert occupied["ok"] is False
    good = _la_intent(instance, "cloaked-flight", {"target_cell": {"x": 5, "y": 1}})
    assert engine.validate_intent(instance, good)["ok"] is True
    stay = _la_intent(instance, "cloaked-flight", {"target_cell": {"x": 3, "y": 1}})
    assert engine.validate_intent(instance, stay)["ok"] is True

    events = _events(engine, instance, good, Rng([]))
    moves = _of(events, "dnd2024.position.changed")
    assert len(moves) == 1
    assert moves[0]["actor_id"] == "enemy:dragon-1"
    assert moves[0]["target_cell"] == {"x": 5, "y": 1}
    assert _state(instance)["spatial_position"]["enemy:dragon-1"]["x"] == 5


def test_cloaked_flight_validation_rejects_unknown_fields_and_missing_landing() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_cloaked_enemy()])
    _open_window(engine, instance)
    missing = engine.validate_intent(instance, _la_intent(instance, "cloaked-flight"))
    assert missing["ok"] is False
    assert "distance" in str(missing.get("error") or "")
    stay = engine.validate_intent(instance, _la_intent(
        instance, "cloaked-flight", {"distance": 0},
    ))
    assert stay["ok"] is True
    unknown = engine.validate_intent(instance, _la_intent(
        instance, "cloaked-flight", {"distance": 20, "target_ids": ["player:gm"], "x": 1},
    ))
    assert unknown["ok"] is False
    assert "unknown field" in str(unknown.get("error") or "")


def test_invisible_legendary_flight_measures_the_sense_range_to_the_dragon() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_cloaked_enemy()])
    combat = _state(instance)
    combat["positions"]["player:gm"] = 30
    combat["positions"]["enemy:dragon-1"] = 5
    threat = {
        "actor_id": "player:gm", "conditions": {},
        "senses": {"blindsight": 10},
    }
    # 25 feet: outside Blindsight 10, so the invisible dragon is unseen.
    assert engine._sees_invisible(combat, threat, "enemy:dragon-1") is False
    combat["positions"]["player:gm"] = 10
    # 5 feet: inside Blindsight 10, so the threat counts.
    assert engine._sees_invisible(combat, threat, "enemy:dragon-1") is True


def test_automatic_intent_can_choose_cloaked_flight_without_wedging() -> None:
    engine, instance = _instance()
    _start(engine, instance, [_cloaked_enemy()])
    _open_window(engine, instance)

    automatic = engine.next_automatic_intent(instance)

    assert automatic is not None
    assert automatic["type"] == "legendary_action"
    assert automatic["option_id"] == "cloaked-flight"
    assert "distance" in automatic or "target_cell" in automatic


@pytest.mark.parametrize("bad_cell", [
    {},
    {"x": 0},
    {"y": 0},
    {"x": False, "y": False},
    {"x": "abc", "y": 0},
])
def test_grid_legendary_displacement_rejects_malformed_target_cell(
    bad_cell: dict[str, object],
) -> None:
    engine, instance = _instance()
    _start(engine, instance, [_cloaked_enemy()])
    combat = _state(instance)
    combat["grid"] = {"width": 10, "height": 10, "cell_size_ft": 5}
    combat["spatial_positions"] = {
        "player:gm": {"x": 2, "y": 0},
        "enemy:dragon-1": {"x": 0, "y": 0},
    }
    _open_window(engine, instance)

    rejected = engine.validate_intent(instance, _la_intent(
        instance, "cloaked-flight", {"target_cell": bad_cell},
    ))
    assert rejected["ok"] is False
    assert "target_cell" in str(rejected.get("error") or "")
