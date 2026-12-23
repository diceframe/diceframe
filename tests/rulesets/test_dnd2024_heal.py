"""S0-SP: Heal and Power Word Heal.

Both spells stay inside the existing ``healing`` mode: Heal restores a fixed
70 Hit Points (+10 per slot above 6) and ends Blinded / Deafened / Poisoned;
Power Word Heal restores every missing Hit Point, ends Charmed / Frightened /
Paralyzed / Poisoned / Stunned, and lets a prone target spend its Reaction to
stand up.  These tests pin the declaration/normalisation contract, the event
stream (main heal, condition removal, reaction stand-up), the reducer state,
and the out-of-combat (field) settlement.
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.effect_items import (
    normalize_spell_effect,
    validate_effect_item,
)
from src.rulesets.dnd2024.combat.healing_declarations import (
    validate_healing_declaration,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.spell_healing import POWER_WORD_HEAL_DECISION
from src.rulesets.dnd2024.combat.spell_shapes import Resolution, Side, shape_of
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng
import test_dnd2024_channel_healing as H
import test_dnd2024_summons as S

PLAYER = "player:gm"
ALLY = "player:ally"
ENEMY = "enemy:goblin-1"
HEAL = "spell:heal"
POWER_WORD_HEAL = "spell:power_word_heal"
FIVE_CONDITIONS = ("charmed", "frightened", "paralyzed", "poisoned", "stunned")


@lru_cache(maxsize=None)
def _sheet() -> dict:
    """A level-17 cleric with both spells prepared (all slots, Life Domain)."""

    sheet = H._cleric_sheet(S.BUNDLE, 17)
    magic = sheet["ruleset_character"]["spellcasting"]["class"]
    prepared = magic.setdefault("prepared_spell_refs", [])
    for ref in (HEAL, POWER_WORD_HEAL):
        if ref not in prepared:
            prepared.append(ref)
    return sheet


def _combat() -> tuple[object, object]:
    engine, instance = S._instance(deepcopy(_sheet()))
    instance.players["ally"] = {
        "character_name": "Ally", "character_sheet": deepcopy(_sheet()),
    }
    S._start(
        engine, instance, positions={"gm": 5, "ally": 5},
        enemies=[S.goblin(position=30, hp=100)], rolls=(3, 20, 2, 15),
    )
    S._fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _canonical(instance, uid: str = "ally") -> dict:
    return S._canonical(instance, uid)


def _conditions(instance, uid: str = "ally") -> dict:
    return _canonical(instance, uid).setdefault("conditions", {})


def _put_conditions(instance, *codes: str, uid: str = "ally") -> None:
    conditions = _conditions(instance, uid)
    for code in codes:
        conditions[code] = {"source": "probe"}


def _hp_changes(events: list[dict], target: str) -> list[dict]:
    return [
        event for event in events
        if event.get("type") == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("target_id") == target
    ]


def _main_heal(events: list[dict], target: str = ALLY) -> dict:
    rows = [
        event for event in _hp_changes(events, target)
        if "feature_id" not in event
    ]
    assert len(rows) == 1, rows
    return rows[0]


def _riders(events: list[dict], target: str = ALLY) -> list[dict]:
    return [
        event for event in _hp_changes(events, target)
        if event.get("feature_id")
    ]


def _removed(events: list[dict], target: str = ALLY) -> list[dict]:
    return [
        event for event in events
        if event.get("type") == "condition.removed"
        and event.get("target_id") == target
    ]


def _cast(engine, instance, spell: str, slot: int, target: str = ALLY) -> list[dict]:
    resolved = S._cast_intent(
        engine, instance, spell=spell, slot=slot, targets=[target], rolls=[],
    )
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _cast_error(engine, instance, spell: str, slot: int, target: str) -> str:
    resolved = S._cast_intent(
        engine, instance, spell=spell, slot=slot, targets=[target], rolls=[],
    )
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _pending(instance) -> list[dict]:
    return list(
        ruleset_runtime.state(instance)["combat"].get("pending_decisions") or []
    )


def _pending_stand(instance) -> dict:
    pending = [
        item for item in _pending(instance)
        if item.get("kind") == POWER_WORD_HEAL_DECISION
    ]
    assert len(pending) == 1, pending
    return pending[0]


def _decide(
    engine, instance, decision: dict, option: str, *, submitted_by: str = "ally",
) -> list[dict]:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"decide-{decision['decision_id']}-{option}",
        "type": "decision.resolve",
        "expected_version": version,
        "submitted_by": submitted_by,
        "decision_id": decision["decision_id"],
        "option": option,
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _decide_error(
    engine, instance, decision: dict, option: str, *, submitted_by: str,
) -> str:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"forged-{decision['decision_id']}-{option}",
        "type": "decision.resolve",
        "expected_version": version,
        "submitted_by": submitted_by,
        "decision_id": decision["decision_id"],
        "option": option,
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


# ---------------------------------------------------------------------------
# A. declaration, shape and normalisation
# ---------------------------------------------------------------------------


def test_the_two_spells_are_healing_shaped_automatic_ally_spells() -> None:
    effects = S._shipped_effects()
    for spell_id in ("heal", "power_word_heal"):
        shape = shape_of(effects[spell_id])
        assert shape.resolution is Resolution.AUTOMATIC
        assert shape.side is Side.ALLY
        assert shape.window.value == "cast"


def test_heal_normalizes_to_flat_heal_and_three_ended_conditions() -> None:
    _, items = normalize_spell_effect(S._shipped_effects()["heal"])
    assert [item["heal"] for item in items if "heal" in item] == [{"dice": "70"}]
    assert [
        item["remove_condition"] for item in items if "remove_condition" in item
    ] == [["blinded", "deafened", "poisoned"]]
    for item in items:
        validate_effect_item(item, "heal")


def test_power_word_heal_normalizes_to_a_full_heal_with_the_prone_rider() -> None:
    effect = S._shipped_effects()["power_word_heal"]
    assert effect["removes_conditions"] == [*FIVE_CONDITIONS, "prone"]
    _, items = normalize_spell_effect(effect)
    assert [item["heal"] for item in items if "heal" in item] == [{
        "full": True, "prone_reaction_stand": True,
    }]
    # 倒地归条件化骑手，不能再作为无条件 remove_condition 落下去。
    assert [
        item["remove_condition"] for item in items if "remove_condition" in item
    ] == [list(FIVE_CONDITIONS)]
    for item in items:
        validate_effect_item(item, "power_word_heal")


def test_a_full_heal_does_not_take_dice_or_scaling_keys() -> None:
    base = S._shipped_effects()["power_word_heal"]
    cases = [
        ({**base, "upcast_flat": 5}, "combat spell full healing does not take upcast_flat: probe"),
        ({**base, "upcast_healing": "2d4"}, "combat spell full healing does not take upcast_healing: probe"),
        ({**base, "add_spell_ability": True}, "combat spell full healing does not take add_spell_ability: probe"),
        ({**base, "prone_reaction_stand": "yes"}, "combat spell prone_reaction_stand must be a boolean: probe"),
    ]
    for effect, expected in cases:
        with pytest.raises(CombatCatalogError) as excinfo:
            validate_healing_declaration(effect, "probe")
        assert str(excinfo.value) == expected


@pytest.mark.parametrize(
    ("effect", "expected"),
    [
        ({"mode": "healing", "healing": ""}, "combat spell healing is invalid: probe"),
        ({"mode": "healing", "healing": "1d"}, "combat spell healing is invalid: probe"),
        ({"mode": "healing", "healing": 70}, "combat spell healing is invalid: probe"),
        (
            {"mode": "healing", "healing": "70", "upcast_healing": "2d8",
             "range_kind": "feet", "range": 60},
            "combat spell flat healing does not take upcast_healing: probe",
        ),
        (
            {"mode": "healing", "healing": "2d8", "upcast_flat": 5,
             "range_kind": "feet", "range": 60},
            "combat spell dice healing does not take upcast_flat: probe",
        ),
        (
            {"mode": "healing", "healing": "2d8", "add_spell_ability": "yes",
             "range_kind": "feet", "range": 60},
            "combat spell add_spell_ability must be a boolean: probe",
        ),
    ],
)
def test_healing_declarations_reject_malformed_values(effect, expected) -> None:
    with pytest.raises(CombatCatalogError) as excinfo:
        validate_healing_declaration(effect, "probe")
    assert str(excinfo.value) == expected


def test_the_loader_refuses_power_word_heal_with_a_flat_upcast_bonus() -> None:
    effect = {
        **S._shipped_effects()["power_word_heal"], "upcast_flat": 5,
    }
    bundle = S._bundle_with_effect("power_word_heal", effect)
    with pytest.raises(
        CombatCatalogError, match="full healing does not take upcast_flat",
    ):
        Dnd2024CombatCatalog.from_bundle(bundle)


@pytest.mark.parametrize(
    ("removes", "expected"),
    [
        (
            "poisoned",
            "combat spell removed conditions are invalid: probe",
        ),
        (
            [],
            "combat spell removed conditions are invalid: probe",
        ),
        (
            ["poisoned", "poisoned"],
            "combat spell removed conditions are invalid: probe",
        ),
        (
            ["Poisoned"],
            "combat spell removed conditions are invalid: probe",
        ),
        (
            [3],
            "combat spell removed conditions are invalid: probe",
        ),
        (
            ["not_a_condition"],
            "combat spell removed condition is not declared: probe -> not_a_condition",
        ),
    ],
)
def test_healing_declarations_reject_bad_removes_conditions(
    removes, expected: str,
) -> None:
    effect = {
        "mode": "healing", "healing": "70", "removes_conditions": removes,
        "range_kind": "feet", "range": 60,
    }
    with pytest.raises(CombatCatalogError) as excinfo:
        validate_healing_declaration(effect, "probe", {"poisoned", "prone"})
    assert str(excinfo.value) == expected


@pytest.mark.parametrize(
    ("removes", "match"),
    [
        ("poisoned", "removed conditions are invalid"),
        ([], "removed conditions are invalid"),
        (["poisoned", "poisoned"], "removed conditions are invalid"),
        (["not_a_condition"], "removed condition is not declared"),
    ],
)
def test_the_loader_refuses_malformed_heal_removes_conditions(
    removes, match: str,
) -> None:
    effect = {**S._shipped_effects()["heal"], "removes_conditions": removes}
    bundle = S._bundle_with_effect("heal", effect)
    with pytest.raises(CombatCatalogError, match=match):
        Dnd2024CombatCatalog.from_bundle(bundle)


def test_prone_reaction_stand_requires_the_declaration_to_remove_prone() -> None:
    effect = {
        **S._shipped_effects()["power_word_heal"],
        "removes_conditions": list(FIVE_CONDITIONS),
    }
    with pytest.raises(
        CombatCatalogError,
        match="prone_reaction_stand requires prone in removes_conditions",
    ):
        validate_healing_declaration(
            effect, "power_word_heal",
            {*FIVE_CONDITIONS, "prone"},
        )
    with pytest.raises(
        CombatCatalogError,
        match="prone_reaction_stand requires prone in removes_conditions",
    ):
        Dnd2024CombatCatalog.from_bundle(
            S._bundle_with_effect("power_word_heal", effect),
        )


def test_normalize_rejects_a_string_removes_conditions() -> None:
    effect = {**S._shipped_effects()["heal"], "removes_conditions": "poisoned"}
    with pytest.raises(CombatIntentError, match="removes_conditions"):
        normalize_spell_effect(effect)
    with pytest.raises(CombatIntentError, match="removes_conditions"):
        normalize_spell_effect({
            **S._shipped_effects()["heal"],
            "removes_conditions": ["poisoned", "poisoned"],
        })


def test_the_heal_item_requires_exactly_one_source_variant() -> None:
    with pytest.raises(CombatIntentError, match="heal takes dice or full, not both"):
        validate_effect_item({"heal": {"dice": "1d8", "full": True}}, "probe")
    with pytest.raises(CombatIntentError, match="heal needs dice"):
        validate_effect_item({"heal": {"add_ability": True}}, "probe")
    with pytest.raises(CombatIntentError, match="heal full must be true"):
        validate_effect_item({"heal": {"full": False}}, "probe")
    with pytest.raises(
        CombatIntentError, match="heal prone_reaction_stand must be a boolean",
    ):
        validate_effect_item(
            {"heal": {"dice": "1d8", "prone_reaction_stand": "yes"}}, "probe",
        )
    validate_effect_item({"heal": {"full": True}}, "probe")
    validate_effect_item({"heal": {"dice": "70"}}, "probe")


# ---------------------------------------------------------------------------
# B. Heal settlement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("slot", "expected_amount", "expected_rider"),
    [(6, 70, 8), (7, 80, 9), (9, 100, 11)],
)
def test_heal_restores_70_plus_10_per_slot_above_sixth(
    slot: int, expected_amount: int, expected_rider: int,
) -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 10
    slots_before = dict(
        _canonical(instance, "gm")["spellcasting"]["class"]["slots_current"],
    )
    events = _cast(engine, instance, HEAL, slot)

    main = _main_heal(events)
    assert main["delta"] == expected_amount
    assert main["amount"] == expected_amount
    assert main["healing"] is True
    assert main["rolls"] == []
    riders = _riders(events)
    assert len(riders) == 1
    assert riders[0]["feature_id"] == "disciple_of_life"
    assert riders[0]["amount"] == expected_rider
    slots = _canonical(instance, "gm")["spellcasting"]["class"]["slots_current"]
    assert slots[str(slot)] == slots_before[str(slot)] - 1
    assert _canonical(instance)["resources"]["hp"] == (
        min(122, 10 + expected_amount + expected_rider)
    )


def test_heal_caps_at_max_hp_while_keeping_the_full_amount_on_the_event() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 100
    events = _cast(engine, instance, HEAL, 6)
    main = _main_heal(events)
    assert main["amount"] == 70
    assert _canonical(instance)["resources"]["hp"] == 122


def test_heal_ends_only_the_present_conditions_in_its_list() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 20
    _put_conditions(instance, "blinded", "deafened", "poisoned", "prone", "charmed")
    events = _cast(engine, instance, HEAL, 6)

    assert [event["condition"] for event in _removed(events)] == [
        "blinded", "deafened", "poisoned",
    ]
    conditions = _conditions(instance)
    assert "blinded" not in conditions
    assert "deafened" not in conditions
    assert "poisoned" not in conditions
    assert "prone" in conditions
    assert "charmed" in conditions


def test_heal_does_not_emit_condition_removal_for_absent_conditions() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 20
    _put_conditions(instance, "poisoned")
    events = _cast(engine, instance, HEAL, 6)
    assert [event["condition"] for event in _removed(events)] == ["poisoned"]


def test_heal_blocked_by_cannot_regain_hp_still_ends_conditions() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 10
    _put_conditions(instance, "blinded", "poisoned", "cannot_regain_hp")
    events = _cast(engine, instance, HEAL, 6)

    main = _main_heal(events)
    assert main["delta"] == 0
    assert main["amount"] == 0
    assert main["blocked_by"] == "cannot_regain_hp"
    assert _riders(events) == []
    assert [event["condition"] for event in _removed(events)] == [
        "blinded", "poisoned",
    ]
    conditions = _conditions(instance)
    assert "blinded" not in conditions and "poisoned" not in conditions
    assert _canonical(instance)["resources"]["hp"] == 10


def test_heal_wakes_a_downed_ally_but_leaves_prone_alone() -> None:
    engine, instance = _combat()
    target = _canonical(instance)
    target["resources"]["hp"] = 0
    conditions = target.setdefault("conditions", {})
    conditions.update({
        "unconscious": {"source": "zero_hp"},
        "stable": {"source": "probe"},
        "death_saves": {"successes": 1, "failures": 2},
        "prone": {"source": "probe"},
    })
    events = _cast(engine, instance, HEAL, 6)

    assert _main_heal(events)["delta"] == 70
    conditions = _conditions(instance)
    assert "unconscious" not in conditions
    assert "stable" not in conditions
    assert conditions["death_saves"] == {"successes": 0, "failures": 0}
    assert "prone" in conditions
    hp = _canonical(instance)["resources"]["hp"]
    assert hp == min(122, 70 + 8)


def test_heal_refuses_enemy_and_dead_targets() -> None:
    engine, instance = _combat()
    assert _cast_error(engine, instance, HEAL, 6, ENEMY) == (
        "healing and beneficial spells require an allied target"
    )
    _put_conditions(instance, "dead")
    assert _cast_error(engine, instance, HEAL, 6, ALLY) == (
        "dead targets require a resurrection effect"
    )


def test_heal_requires_the_target_within_60_feet() -> None:
    engine, instance = _combat()
    S._combat(instance)["positions"][ALLY] = 100
    assert _cast_error(engine, instance, HEAL, 6, ALLY) == (
        "target is out of range (95 > 60 feet)"
    )


# ---------------------------------------------------------------------------
# C. Power Word Heal settlement
# ---------------------------------------------------------------------------


def test_power_word_heal_restores_every_missing_hit_point() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 5
    slots_before = dict(
        _canonical(instance, "gm")["spellcasting"]["class"]["slots_current"],
    )
    events = _cast(engine, instance, POWER_WORD_HEAL, 9)

    main = _main_heal(events)
    assert main["delta"] == 117
    assert main["amount"] == 117
    assert main["healing"] is True
    assert main["rolls"] == []
    assert _canonical(instance)["resources"]["hp"] == 122
    slots = _canonical(instance, "gm")["spellcasting"]["class"]["slots_current"]
    assert slots["9"] == slots_before["9"] - 1


def test_power_word_heal_ends_the_five_named_conditions_and_keeps_the_rest() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 40
    _put_conditions(instance, *FIVE_CONDITIONS, "blinded")
    events = _cast(engine, instance, POWER_WORD_HEAL, 9)

    assert [event["condition"] for event in _removed(events)] == list(
        FIVE_CONDITIONS,
    )
    conditions = _conditions(instance)
    assert all(code not in conditions for code in FIVE_CONDITIONS)
    assert "blinded" in conditions
    assert _canonical(instance)["resources"]["hp"] == 122


def test_power_word_heal_at_full_hp_still_ends_conditions_without_a_rider() -> None:
    engine, instance = _combat()
    _put_conditions(instance, *FIVE_CONDITIONS)
    events = _cast(engine, instance, POWER_WORD_HEAL, 9)

    main = _main_heal(events)
    assert main["delta"] == 0 and main["amount"] == 0
    assert _riders(events) == []
    assert _canonical(instance)["resources"]["hp"] == 122
    assert all(code not in _conditions(instance) for code in FIVE_CONDITIONS)


def test_power_word_heal_prone_target_chooses_whether_to_spend_reaction() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 50
    _put_conditions(instance, "prone")
    assert S._combat(instance)["reactions"][ALLY] == 1

    events = _cast(engine, instance, POWER_WORD_HEAL, 9)

    # 施法本身绝不替另一个角色花反应：只开一个等目标决定的窗口。
    assert not any(
        event.get("type") == "dnd2024.reaction.spent" for event in events
    )
    assert not [
        event for event in _removed(events)
        if event.get("condition") == "prone"
    ]
    assert "prone" in _conditions(instance)
    assert S._combat(instance)["reactions"][ALLY] == 1
    decision = _pending_stand(instance)
    assert decision["actor_id"] == ALLY
    assert decision["target_id"] == ALLY
    assert decision["assigned_to"] == "ally"
    assert decision["options"] == ["resolve", "decline"]

    # 窗口未决时，施法者不能继续行动或结束回合。
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    blocked = engine.resolve_intent(instance, {
        "intent_id": "end-turn-while-pending", "type": "end_turn",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": PLAYER,
    }, SequenceRng([]))
    assert blocked["ok"] is False
    assert blocked["error"] == "resolve the target's reaction decision first"

    # 目标即使不在自己回合也看得到这个待决窗口。
    actions = engine.available_intents(instance, "ally")
    decision_action = next(
        action for action in actions if action["type"] == "decision.resolve"
    )
    assert decision_action["decisions"][0]["decision_id"] == decision["decision_id"]
    # 施法者/别人不能替人类目标同意。
    assert _decide_error(
        engine, instance, decision, "resolve", submitted_by="gm",
    ) == "only the assigned actor can resolve this spell decision"

    decided = _decide(engine, instance, decision, "resolve", submitted_by="ally")
    spent = [
        event for event in decided
        if event.get("type") == "dnd2024.reaction.spent"
    ]
    assert spent == [{"type": "dnd2024.reaction.spent", "actor_id": ALLY}]
    prone_removals = [
        event for event in _removed(decided)
        if event.get("condition") == "prone"
    ]
    assert prone_removals == [{
        "type": "condition.removed", "target_id": ALLY,
        "condition": "prone", "reason": "power_word_heal",
    }]
    assert decided.index(spent[0]) < decided.index(prone_removals[0])
    assert "prone" not in _conditions(instance)
    assert S._combat(instance)["reactions"][ALLY] == 0
    assert _pending(instance) == []


def test_power_word_heal_prone_target_can_decline_the_reaction() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 50
    _put_conditions(instance, "prone")

    _cast(engine, instance, POWER_WORD_HEAL, 9)
    decision = _pending_stand(instance)
    decided = _decide(engine, instance, decision, "decline", submitted_by="ally")

    assert not any(
        event.get("type") == "dnd2024.reaction.spent" for event in decided
    )
    assert not [
        event for event in _removed(decided)
        if event.get("condition") == "prone"
    ]
    assert "prone" in _conditions(instance)
    assert S._combat(instance)["reactions"][ALLY] == 1
    assert _pending(instance) == []


def test_power_word_heal_stale_stand_decision_fails_closed() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 50
    _put_conditions(instance, "prone")

    _cast(engine, instance, POWER_WORD_HEAL, 9)
    decision = _pending_stand(instance)
    # 开窗后反应被别处花掉：同意也不能再扣一次或移除倒地。
    S._combat(instance)["reactions"][ALLY] = 0
    decided = _decide(engine, instance, decision, "resolve", submitted_by="ally")

    assert not any(
        event.get("type") == "dnd2024.reaction.spent" for event in decided
    )
    assert not [
        event for event in _removed(decided)
        if event.get("condition") == "prone"
    ]
    assert "prone" in _conditions(instance)
    assert S._combat(instance)["reactions"][ALLY] == 0
    assert _pending(instance) == []


def test_power_word_heal_at_full_hp_and_prone_still_offers_to_stand() -> None:
    engine, instance = _combat()
    _put_conditions(instance, "prone")
    events = _cast(engine, instance, POWER_WORD_HEAL, 9)

    main = _main_heal(events)
    assert main["delta"] == 0 and main["amount"] == 0
    assert _riders(events) == []
    decision = _pending_stand(instance)
    assert decision["actor_id"] == ALLY

    decided = _decide(engine, instance, decision, "resolve", submitted_by="ally")
    assert any(
        event.get("type") == "dnd2024.reaction.spent" and event["actor_id"] == ALLY
        for event in decided
    )
    assert "prone" not in _conditions(instance)
    assert _canonical(instance)["resources"]["hp"] == 122
    assert S._combat(instance)["reactions"][ALLY] == 0


@pytest.mark.parametrize(
    ("case", "setup"),
    [
        ("already-spent", "spent"),
        ("reaction-blocked", "blocked"),
        ("still-incapacitated", "incapacitated"),
    ],
)
def test_power_word_heal_leaves_prone_when_the_reaction_cannot_be_used(
    case: str, setup: str,
) -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 50
    if setup == "spent":
        S._combat(instance)["reactions"][ALLY] = 0
        _put_conditions(instance, "prone")
    elif setup == "blocked":
        _put_conditions(instance, "prone", "reaction_blocked")
    else:
        _put_conditions(instance, "prone", "incapacitated")
    reactions_before = S._combat(instance)["reactions"][ALLY]
    events = _cast(engine, instance, POWER_WORD_HEAL, 9)

    assert not [
        event for event in events
        if event.get("type") == "dnd2024.reaction.spent"
    ]
    assert not any(
        event.get("type") == "dnd2024.decision.pending" for event in events
    )
    assert not [
        event for event in _removed(events)
        if event.get("condition") == "prone"
    ]
    assert "prone" in _conditions(instance)
    assert _pending(instance) == []
    assert S._combat(instance)["reactions"][ALLY] == reactions_before


def test_power_word_heal_frees_paralysis_before_judging_the_reaction_stand(
) -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 50
    _put_conditions(instance, "paralyzed", "stunned", "prone")
    _cast(engine, instance, POWER_WORD_HEAL, 9)

    conditions = _conditions(instance)
    assert "paralyzed" not in conditions and "stunned" not in conditions
    assert "prone" in conditions
    decision = _pending_stand(instance)
    decided = _decide(engine, instance, decision, "resolve", submitted_by="ally")

    assert any(
        event.get("type") == "dnd2024.reaction.spent" and event["actor_id"] == ALLY
        for event in decided
    )
    assert "prone" not in _conditions(instance)
    assert S._combat(instance)["reactions"][ALLY] == 0


def test_power_word_heal_downed_prone_target_stands_after_being_revived() -> None:
    engine, instance = _combat()
    target = _canonical(instance)
    target["resources"]["hp"] = 0
    target.setdefault("conditions", {}).update({
        "unconscious": {"source": "zero_hp"},
        "stable": {"source": "probe"},
        "prone": {"source": "probe"},
        "death_saves": {"successes": 0, "failures": 1},
    })
    events = _cast(engine, instance, POWER_WORD_HEAL, 9)

    assert _main_heal(events)["delta"] == 122
    conditions = _conditions(instance)
    assert "unconscious" not in conditions
    assert "stable" not in conditions
    assert "prone" in conditions
    decision = _pending_stand(instance)
    decided = _decide(engine, instance, decision, "resolve", submitted_by="ally")
    assert any(
        event.get("type") == "dnd2024.reaction.spent" and event["actor_id"] == ALLY
        for event in decided
    )
    conditions = _conditions(instance)
    assert "prone" not in conditions
    assert _canonical(instance)["resources"]["hp"] == 122
    assert S._combat(instance)["reactions"][ALLY] == 0


def test_power_word_heal_blocked_by_cannot_regain_hp_still_ends_conditions() -> None:
    engine, instance = _combat()
    _canonical(instance)["resources"]["hp"] = 10
    S._combat(instance)["reactions"][ALLY] = 0
    _put_conditions(instance, "charmed", "poisoned", "prone", "cannot_regain_hp")
    events = _cast(engine, instance, POWER_WORD_HEAL, 9)

    main = _main_heal(events)
    assert main["delta"] == 0 and main["blocked_by"] == "cannot_regain_hp"
    assert _riders(events) == []
    assert [event["condition"] for event in _removed(events)] == [
        "charmed", "poisoned",
    ]
    assert "prone" in _conditions(instance)
    assert _canonical(instance)["resources"]["hp"] == 10


def test_power_word_heal_on_a_companion_opens_and_auto_resolves_its_decision(
) -> None:
    import test_dnd2024_combat as C

    engine, instance = S._instance(deepcopy(_sheet()))
    C._seed_companion(instance, C._companion("mira", "Mira", hp=20))
    S._start(
        engine, instance, positions={"gm": 5},
        enemies=[S.goblin(position=30, hp=100)], rolls=(3, 20, 2, 15),
    )
    S._fresh_turn(engine, instance, PLAYER)
    companion_id = "companion:mira"
    companion = (
        ruleset_runtime.state(instance)["party"]["companions"]["mira"]
        ["ruleset_character"]
    )
    companion["resources"]["hp"] = 5
    companion["conditions"] = {"prone": {"source": "probe"}}
    assert S._combat(instance)["reactions"][companion_id] == 1

    events = _cast(engine, instance, POWER_WORD_HEAL, 9, target=companion_id)

    assert _main_heal(events, companion_id)["delta"] == 15
    decision = _pending_stand(instance)
    assert decision["actor_id"] == companion_id
    assert decision["assigned_to"] == "gm"
    assert "prone" in companion["conditions"]
    assert not any(
        event.get("type") == "dnd2024.reaction.spent" for event in events
    )

    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None
    assert automatic["type"] == "decision.resolve"
    assert automatic["option"] == "resolve"
    resolved = engine.resolve_intent(instance, automatic, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    decided = resolved["event_batch"]["events"]
    assert any(
        event.get("type") == "dnd2024.reaction.spent"
        and event["actor_id"] == companion_id
        for event in decided
    )
    companion = (
        ruleset_runtime.state(instance)["party"]["companions"]["mira"]
        ["ruleset_character"]
    )
    assert companion["resources"]["hp"] == 20
    assert "prone" not in companion["conditions"]
    assert S._combat(instance)["reactions"][companion_id] == 0
    assert _pending(instance) == []


def test_power_word_heal_on_a_summon_opens_and_auto_resolves_its_decision(
) -> None:
    engine, instance = _combat()
    record = S._bat_record()
    record["hp"] = 0
    record["max_hp"] = 1
    record["conditions"] = {"prone": {"source": "probe"}}
    S._inject(engine, instance, [{
        "type": "dnd2024.summon.created",
        "summon_id": S.FAMILIAR_ID,
        "actor_id": S.FAMILIAR,
        "owner_actor_id": PLAYER,
        "source_spell_ref": "spell:find_familiar",
        "effect_id": "find_familiar",
        "record": record,
        "replaces": True,
        "placement": {"position": 10},
        "initiative": {
            "mode": "own", "roll": 15, "modifier": 2, "total": 17,
            "joined_late": True,
        },
    }])
    S._fresh_turn(engine, instance, PLAYER)
    assert S._combat(instance)["reactions"][S.FAMILIAR] == 1

    events = _cast(engine, instance, POWER_WORD_HEAL, 9, target=S.FAMILIAR)

    assert _main_heal(events, S.FAMILIAR)["delta"] == 1
    decision = _pending_stand(instance)
    assert decision["actor_id"] == S.FAMILIAR
    assert decision["assigned_to"] == "gm"
    assert "prone" in ruleset_runtime.state(instance)["party"]["summons"][
        S.FAMILIAR_ID
    ]["conditions"]

    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None
    assert automatic["type"] == "decision.resolve"
    assert automatic["option"] == "resolve"
    resolved = engine.resolve_intent(instance, automatic, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    summon = ruleset_runtime.state(instance)["party"]["summons"][S.FAMILIAR_ID]
    assert summon["hp"] == 1
    assert "prone" not in summon["conditions"]
    assert S._combat(instance)["reactions"][S.FAMILIAR] == 0
    assert _pending(instance) == []


def test_power_word_heal_refuses_a_dead_or_enemy_target() -> None:
    engine, instance = _combat()
    assert _cast_error(engine, instance, POWER_WORD_HEAL, 9, ENEMY) == (
        "healing and beneficial spells require an allied target"
    )
    _put_conditions(instance, "dead")
    assert _cast_error(engine, instance, POWER_WORD_HEAL, 9, ALLY) == (
        "dead targets require a resurrection effect"
    )


def test_an_incapacitated_caster_cannot_cast_heal_or_power_word_heal() -> None:
    engine, instance = _combat()
    _put_conditions(instance, "paralyzed", uid="gm")
    assert _cast_error(engine, instance, HEAL, 6, ALLY) == (
        "an incapacitated actor cannot take actions"
    )
    assert _cast_error(engine, instance, POWER_WORD_HEAL, 9, ALLY) == (
        "an incapacitated actor cannot take actions"
    )


# ---------------------------------------------------------------------------
# D. projection and out-of-combat (field) settlement
# ---------------------------------------------------------------------------


def test_available_spells_project_both_as_healing_rows() -> None:
    engine, instance = _combat()
    rows = {}
    for action in engine.available_intents(instance, "gm"):
        if action.get("type") != "cast_spell":
            continue
        for spell in action.get("spells") or []:
            if spell.get("spell_ref") in {HEAL, POWER_WORD_HEAL}:
                rows[spell["spell_ref"]] = spell
    assert set(rows) == {HEAL, POWER_WORD_HEAL}
    for spell in rows.values():
        assert spell["mode"] == "healing"
        assert spell["target_side"] == "ally"
        assert spell["range"] == 60
        assert spell["target_count"] == 1
    assert rows[HEAL]["level"] == 6
    assert 6 in rows[HEAL]["available_slot_levels"]
    assert rows[POWER_WORD_HEAL]["level"] == 9
    assert 9 in rows[POWER_WORD_HEAL]["available_slot_levels"]


def _field_instance() -> tuple[Dnd2024FieldEngine, GameInstance]:
    engine = Dnd2024FieldEngine(S.BUNDLE, EncounterAccess.sandbox())
    instance = GameInstance(
        game_key=("test", "dnd2024-heal", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    sheet = deepcopy(_sheet())
    instance.players["gm"] = {
        "character_name": "Hero", "character_sheet": sheet,
    }
    instance.players["ally"] = {
        "character_name": "Ally", "character_sheet": deepcopy(sheet),
    }
    assert instance.bind_ruleset_runtime(
        sheet["ruleset_character"]["rule_binding"],
    )
    return engine, instance


def _field_cast(
    engine, instance, spell: str, slot: int, target: str,
) -> tuple[dict, list[dict]]:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"field-{spell}-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": PLAYER, "spell_ref": spell, "slot_level": slot,
        "target_ids": [target],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved, resolved["event_batch"]["events"]


def test_heal_settles_out_of_combat_with_slot_cost_and_time() -> None:
    engine, instance = _field_instance()
    target = S._canonical(instance, "ally")
    target["resources"]["hp"] = 20
    target.setdefault("conditions", {}).update({
        "blinded": {"source": "probe"},
        "poisoned": {"source": "probe"},
        "prone": {"source": "probe"},
    })
    resolved, events = _field_cast(engine, instance, HEAL, 6, ALLY)

    assert int(resolved["time_cost_seconds"]) == 6
    main = _main_heal(events)
    assert main["delta"] == 70
    assert [event["condition"] for event in _removed(events)] == [
        "blinded", "poisoned",
    ]
    assert not any(
        event.get("type") == "dnd2024.action.spent" for event in events
    )
    cast = [
        event for event in events if event.get("type") == "dnd2024.spell.cast"
    ]
    assert cast and cast[0]["context"] == "field"
    ally = S._canonical(instance, "ally")
    assert ally["resources"]["hp"] == min(122, 20 + 70 + 8)
    assert "blinded" not in ally["conditions"]
    assert "poisoned" not in ally["conditions"]
    # Heal does not carry the prone stand-up rider.
    assert "prone" in ally["conditions"]
    assert not any(
        event.get("type") == "dnd2024.decision.pending" for event in events
    )
    assert ruleset_runtime.state(instance)["combat"].get("status") != "active"


def test_power_word_heal_out_of_combat_restores_hp_without_a_reaction_event(
) -> None:
    engine, instance = _field_instance()
    target = S._canonical(instance, "ally")
    target["resources"]["hp"] = 5
    target.setdefault("conditions", {}).update({
        "charmed": {"source": "probe"},
        "prone": {"source": "probe"},
    })
    resolved, events = _field_cast(engine, instance, POWER_WORD_HEAL, 9, ALLY)

    assert int(resolved["time_cost_seconds"]) == 6
    assert _main_heal(events)["delta"] == 117
    assert not any(
        event.get("type") == "dnd2024.reaction.spent" for event in events
    )
    assert not any(
        event.get("type") == "dnd2024.decision.pending" for event in events
    )
    ally = S._canonical(instance, "ally")
    assert ally["resources"]["hp"] == 122
    assert "charmed" not in ally["conditions"]
    # Out of combat there is no reaction economy: the prone target stands
    # without a reaction budget, and no decision waits in the ledger.
    assert "prone" not in ally["conditions"]
    assert not ruleset_runtime.state(instance)["combat"].get("pending_decisions")
    assert ruleset_runtime.state(instance)["combat"].get("status") != "active"
