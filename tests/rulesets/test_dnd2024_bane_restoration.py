"""Bane (1st-level) and Lesser Restoration (2nd-level) + check_penalty_dice save reader."""

from __future__ import annotations

import itertools
from copy import deepcopy

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.catalog import CombatCatalogError, Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.healing_declarations import (
    validate_remove_condition_declaration,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id
from src.rulesets.dnd2024.spells.removal import (
    REMOVE_CONDITION_CHOICES,
    condition_removal_event,
    remove_condition_choices_of,
    remove_condition_refusal,
)

from dnd2024_monk_common import SequenceRng
from tests.rulesets.test_dnd2024_combat import _character, _goblin
from tests.rulesets.test_dnd2024_counterspell import (
    event_of,
    new_combat as counter_combat,
    paladin_sheet,
    pending_of,
    resolve_decision,
)
from tests.rulesets.test_dnd2024_counterspell import (
    cast as counter_cast,
)
from tests.rulesets.test_dnd2024_item_charge_edges import (
    _healer_party,
    _staff_ready,
)
from tests.rulesets.test_dnd2024_save_damage_survival import (
    _pending as rage_pending,
    _rage_ready,
    _resolve_decision as rage_decision,
    _zeroing_hit,
)

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
PLAYER = "player:gm"
ALLY = "player:ally"
ENEMY = "enemy:goblin-1"
_IDS = itertools.count(1)


class FixedRng:
    """Pop queued rolls; return minimum when exhausted (never raises)."""

    def __init__(self, values=()) -> None:
        self.values = list(values)

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum, (value, minimum, maximum)
        return value


def _next_id(prefix: str) -> str:
    return f"{prefix}-{next(_IDS)}"


def _version(instance: GameInstance) -> int:
    return int(ruleset_runtime.state(instance).get("version", 0) or 0)


def _slots(instance: GameInstance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"][
        "spellcasting"
    ]["class"]["slots_current"]


def _canonical(instance: GameInstance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _combat_state(instance: GameInstance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _actor_conditions(instance: GameInstance, actor_id: str) -> dict:
    if actor_id.startswith("enemy:"):
        eid = actor_id.removeprefix("enemy:")
        return _combat_state(instance)["enemies"][eid].get("conditions") or {}
    uid = actor_id.removeprefix("player:")
    return _canonical(instance, uid).get("conditions") or {}


def _apply_events(engine, instance: GameInstance, events: list[dict]) -> None:
    version = _version(instance)
    intent = {"intent_id": _next_id("inj"), "type": "combat.message", "expected_version": version}
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:bane-lr",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True


def _set_turn(engine, instance: GameInstance, actor_id: str = PLAYER) -> None:
    combat = _combat_state(instance)
    indexes = [
        i for i, slot in enumerate(combat.get("turn_slots") or [])
        if str(slot.get("actor_id") or "") == actor_id
    ]
    combat["turn_index"] = (
        indexes[0] if indexes else combat["initiative"].index(actor_id)
    )
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, actor_id),
    )


def _resolve(engine, instance: GameInstance, rng_values=(), **payload) -> dict:
    intent = {
        "intent_id": _next_id(str(payload.get("type") or "intent")),
        "expected_version": _version(instance), "submitted_by": "gm", **payload,
    }
    return engine.resolve_intent(instance, intent, FixedRng(rng_values))


def _validate(engine, instance: GameInstance, **payload) -> dict:
    intent = {
        "intent_id": _next_id("val"), "expected_version": _version(instance),
        "submitted_by": "gm", **payload,
    }
    return engine.validate_intent(instance, intent)


def _run(engine, instance: GameInstance, rng_values=(), **payload) -> dict:
    resolved = _resolve(engine, instance, rng_values, **payload)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _gm_condition(engine, instance: GameInstance, target: str, condition: str) -> None:
    if condition in ("bane", "blessed"):
        # Spell-bound effects are applied by spells (or direct condition events), not gm_condition.
        _apply_events(engine, instance, [{
            "type": "condition.applied", "target_id": target, "condition": condition,
            "source": "spell:bane" if condition == "bane" else "spell:bless",
        }])
        return
    _run(
        engine, instance, type="gm_condition", action="apply",
        target_id=target, condition=condition,
    )


def _caster_sheet() -> dict:
    sheet = _character(RUNTIME, "kindly_bulwark", "Cleric")
    magic = sheet["ruleset_character"]["spellcasting"]["class"]
    prepared = magic.setdefault("prepared_spell_refs", [])
    for ref in ("spell:bane", "spell:lesser_restoration", "spell:cure_wounds", "spell:sacred_flame"):
        if ref not in prepared and ref not in magic.get("cantrip_refs", []):
            prepared.append(ref)
    slots = magic.setdefault("slots_current", {})
    slots.update({"1": 4, "2": 4, "3": 3})
    return sheet


def _combat_setup(*, grid: bool = False, enemies: int = 1):
    engine = Dnd2024CombatEngine(BUNDLE, EncounterAccess.sandbox())
    instance = GameInstance(
        game_key=("test", f"bane-lr-{next(_IDS)}", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    sheet = _caster_sheet()
    ally_sheet = _character(RUNTIME, "stalwart_guardian", "Ally")
    instance.players["gm"] = {"character_name": "Cleric", "character_sheet": sheet}
    instance.players["ally"] = {"character_name": "Ally", "character_sheet": ally_sheet}
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    enemy_rows = []
    for index in range(enemies):
        eid = "goblin-1" if index == 0 else f"goblin-{index + 1}"
        row = _goblin(position=5)
        row["id"] = eid
        row["hp"] = 40
        enemy_rows.append(row)
    start = {
        "type": "combat.start", "enemies": enemy_rows,
        "player_positions": {"gm": 5, "ally": 5},
    }
    if grid:
        from tests.rulesets.test_dnd2024_undead import BOARD
        start["board"] = deepcopy(BOARD)
        start["spatial_positions"] = {
            PLAYER: {"x": 1, "y": 1}, ALLY: {"x": 2, "y": 1}, ENEMY: {"x": 4, "y": 1},
        }
        for index in range(1, enemies):
            eid = f"enemy:goblin-{index + 1}"
            start["spatial_positions"][eid] = {"x": 4 + index, "y": 1}
    _run(engine, instance, **start)
    _set_turn(engine, instance)
    return engine, instance


def _cast_bane_on_enemy(engine, instance: GameInstance, enemy: str = ENEMY) -> None:
    _run(
        engine, instance, [1],
        type="cast_spell", actor_id=PLAYER, spell_ref="spell:bane",
        slot_level=1, target_ids=[enemy],
    )
    _set_turn(engine, instance)


def _checks(resolved_or_events, kind: str | None = None) -> list[dict]:
    events = (
        resolved_or_events["event_batch"]["events"]
        if isinstance(resolved_or_events, dict) and "event_batch" in resolved_or_events
        else resolved_or_events
    )
    return [
        e for e in events
        if e.get("type") == "check.resolved" and (kind is None or e.get("kind") == kind)
    ]


# ---------------------------------------------------------------------------
# 1. Catalog & pure helpers
# ---------------------------------------------------------------------------


def test_catalog_declarations_and_pure_helpers() -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(BUNDLE)
    assert len(catalog.spell_effects) == 109
    assert len(catalog.effects) == 48
    bane = catalog.spell_effects["bane"]
    assert bane["save"] == "cha" and bane["target_count"] == 3
    assert bane["upcast_target_count"] == 1 and bane["concentration"] is True
    lr = catalog.spell_effects["lesser_restoration"]
    assert lr["mode"] == "stabilize" and lr["range_kind"] == "touch"
    assert tuple(lr["remove_condition_choices"]) == REMOVE_CONDITION_CHOICES
    penalty = catalog.effects["bane"]["check_penalty_dice"]
    assert penalty == [{"die": 4, "kinds": ["attack", "saving_throw"]}]

    assert remove_condition_choices_of(None) == ()
    assert remove_condition_choices_of({"remove_condition_choices": "x"}) == ()
    # Non-removal spell refuses any remove_condition key.
    refusal = remove_condition_refusal({}, {"remove_condition": "poisoned"}, {})
    assert refusal is not None and refusal[0] == "remove_condition_not_allowed"
    assert remove_condition_refusal({}, {}, {"poisoned": {}}) is None
    # Declared spell: bad type / non-choice / absent.
    for bad in (None, 123, "frightened", ["poisoned"]):
        refusal = remove_condition_refusal(lr, {"remove_condition": bad}, {"poisoned": {}})
        assert refusal is not None and refusal[0] == "remove_condition_invalid"
    refusal = remove_condition_refusal(lr, {"remove_condition": "poisoned"}, {})
    assert refusal is not None and refusal[0] == "remove_condition_absent"
    assert remove_condition_refusal(
        lr, {"remove_condition": "poisoned"}, {"poisoned": {}},
    ) is None
    ev = condition_removal_event(ALLY, {"remove_condition": "poisoned"})
    assert list(ev) == ["type", "target_id", "condition"]


def test_catalog_rejects_malformed_removal_declaration() -> None:
    for bad in ("poisoned", [], ["unconscious"], ["poisoned", "poisoned"], [123]):
        with pytest.raises(CombatCatalogError):
            validate_remove_condition_declaration(
                {"mode": "stabilize", "remove_condition_choices": bad}, "spell:x",
            )
    # Shape table refuses remove_condition_choices on non-stabilize modes.
    catalog = Dnd2024CombatCatalog.from_bundle(BUNDLE)
    bad_buff = {
        "mode": "buff", "range_kind": "touch", "range": 5,
        "condition": "blessed", "remove_condition_choices": ["poisoned"],
    }
    with pytest.raises(CombatCatalogError):
        catalog.validate_spell_effect("spell:bad_removal", bad_buff)


def test_projection_exposes_remove_condition_choices() -> None:
    engine, instance = _combat_setup()
    action = next(
        a for a in engine.available_intents(instance, "gm")
        if a["type"] == "cast_spell"
    )
    row = next(s for s in action["spells"] if s["spell_ref"] == "spell:lesser_restoration")
    assert row["remove_condition_choices"] == list(REMOVE_CONDITION_CHOICES)
    assert row["target_side"] == "ally"
    bane_row = next(s for s in action["spells"] if s["spell_ref"] == "spell:bane")
    assert "remove_condition_choices" not in bane_row


# ---------------------------------------------------------------------------
# 2. Bane -1d4 on attack and all Bless-mirrored saving throw paths
# ---------------------------------------------------------------------------


def test_bane_cast_applies_condition_and_concentration() -> None:
    engine, instance = _combat_setup()
    before_slots = dict(_slots(instance))
    resolved = _run(
        engine, instance, [1],
        type="cast_spell", actor_id=PLAYER, spell_ref="spell:bane",
        slot_level=1, target_ids=[ENEMY],
    )
    assert "bane" in _actor_conditions(instance, ENEMY)
    assert _slots(instance)["1"] == before_slots["1"] - 1
    conc = _canonical(instance)["spellcasting"]["class"]["concentration"]
    assert conc and conc.get("spell_ref") == "spell:bane"
    applied = [e for e in resolved["event_batch"]["events"] if e["type"] == "condition.applied"]
    assert any(e.get("condition") == "bane" for e in applied)


def test_bane_upcast_increases_target_limit() -> None:
    engine, instance = _combat_setup(enemies=4)
    targets = [ENEMY, "enemy:goblin-2", "enemy:goblin-3", "enemy:goblin-4"]
    # Base 3 targets: 4 targets refused before spending the 3rd-level slot.
    refused = _validate(
        engine, instance, type="cast_spell", actor_id=PLAYER,
        spell_ref="spell:bane", slot_level=1, target_ids=targets,
    )
    assert refused["ok"] is False
    ok = _resolve(
        engine, instance, [1, 1, 1, 1],
        type="cast_spell", actor_id=PLAYER, spell_ref="spell:bane",
        slot_level=3, target_ids=targets,
    )
    assert ok["ok"] is True, ok


def test_bane_attack_roll_penalty_dice() -> None:
    engine, instance = _combat_setup()
    _cast_bane_on_enemy(engine, instance)
    # Enemy attacks gm: d20 = 12, bane d4 = 3.
    _set_turn(engine, instance, ENEMY)
    res = _resolve(
        engine, instance, [12, 3],
        type="attack", actor_id=ENEMY, target_id=PLAYER, attack_id="scimitar",
    )
    assert res["ok"] is True, res
    checks = _checks(res)
    assert checks and checks[0].get("check_penalty") == 3
    assert checks[0]["check_penalty_rolls"] == [{"condition": "bane", "die": 4, "roll": 3}]


def test_bane_saving_throw_penalty_and_clean_rng_trail() -> None:
    engine, instance = _combat_setup()
    _cast_bane_on_enemy(engine, instance)
    # sacred_flame on bane-affected enemy: d20 = 10, bane d4 = 4.
    _set_turn(engine, instance)
    res1 = _resolve(
        engine, instance, [10, 4],
        type="cast_spell", actor_id=PLAYER, spell_ref="spell:sacred_flame",
        slot_level=0, target_ids=[ENEMY],
    )
    assert res1["ok"] is True, res1
    sv1 = _checks(res1, "saving_throw")[0]
    assert sv1["check_penalty"] == 4
    assert sv1["check_penalty_rolls"] == [{"condition": "bane", "die": 4, "roll": 4}]

    # Remove bane condition directly via GM condition removal and re-save with same d20:
    # the d4 must NOT be consumed and the total differs by exactly 4.
    _set_turn(engine, instance)
    _run(engine, instance, type="gm_condition", action="remove", target_id=ENEMY, condition="bane")
    _set_turn(engine, instance)
    res2 = _resolve(
        engine, instance, [10],
        type="cast_spell", actor_id=PLAYER, spell_ref="spell:sacred_flame",
        slot_level=0, target_ids=[ENEMY],
    )
    assert res2["ok"] is True, res2
    sv2 = _checks(res2, "saving_throw")[0]
    assert "check_penalty" not in sv2 and "check_penalty_rolls" not in sv2
    assert sv1["total"] == sv2["total"] - 4
    assert sv1["success"] != sv2["success"] or sv1["target"] != 0


def test_bane_concentration_save_penalty() -> None:
    engine, instance = _combat_setup()
    # Real bless self -> gm has genuine concentration; add bane condition on gm.
    _run(
        engine, instance, [20, 1],
        type="cast_spell", actor_id=PLAYER, spell_ref="spell:bless",
        slot_level=1, target_ids=[PLAYER],
    )
    _gm_condition(engine, instance, PLAYER, "bane")
    _set_turn(engine, instance)
    hp_before = int(_canonical(instance)["resources"]["hp"])
    _set_turn(engine, instance, ENEMY)
    res = _resolve(
        engine, instance, [19, 1, 6, 4],
        type="attack", actor_id=ENEMY, target_id=PLAYER, attack_id="scimitar",
    )
    assert res["ok"] is True, res
    conc_checks = _checks(res, "concentration")
    assert conc_checks, [e["type"] for e in res["event_batch"]["events"]]
    cc = conc_checks[0]
    assert "check_penalty" in cc
    assert cc["check_penalty"] == cc["check_penalty_rolls"][0]["roll"]
    assert engine.apply_batch(instance, res["event_batch"])["applied"] is True
    assert hp_before - int(_canonical(instance)["resources"]["hp"]) > 0


def test_bane_death_save_penalty() -> None:
    engine, instance = _combat_setup()
    canon = _canonical(instance)
    canon["resources"]["hp"] = 0
    canon["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "death_saves": {"successes": 0, "failures": 0},
        "bane": {"source": "spell:bane"},
    }
    _set_turn(engine, instance)
    # d20 = 12, bane d4 = 3 -> death save total 9 (fails), proving subtraction.
    res = _resolve(engine, instance, [12, 3], type="death_save", actor_id=PLAYER)
    assert res["ok"] is True, res
    checks = [e for e in res["event_batch"]["events"] if e["type"] == "check.resolved"]
    ds = next(e for e in checks if e["kind"] == "death_save")
    assert ds["check_penalty"] == 3 and ds["check_penalty_rolls"][0]["condition"] == "bane"
    assert ds["total"] == ds["natural"] + ds["modifier"] - 3 + int(ds.get("aura_bonus", 0) or 0)
    assert ds["success"] is False


def test_bane_relentless_rage_save_penalty() -> None:
    _engine, instance = _rage_ready()
    engine = _engine
    _canonical(instance)["conditions"]["bane"] = {"source": "spell:bane"}
    _zeroing_hit(engine, instance)
    decision = rage_pending(instance, "relentless_rage")[0]
    before_version = _version(instance)
    # Resolve via the real decision entry with queued d20 then d4.
    res = engine.resolve_intent(instance, {
        "intent_id": _next_id("rage-use"), "type": "decision.resolve",
        "expected_version": before_version, "submitted_by": "gm",
        "decision_id": decision["decision_id"], "option": "use",
    }, FixedRng([8, 3]))
    assert res["ok"] is True, res
    checks = [e for e in res["event_batch"]["events"] if e.get("feature_id") == "relentless_rage"]
    assert checks and checks[0]["check_penalty"] == 3
    assert checks[0]["total"] == 8 + checks[0]["modifier"] - 3


def test_bane_counterspell_con_save_penalty() -> None:
    _runtime, engine, instance = counter_combat()
    _gm_condition(engine, instance, PLAYER, "bane")
    # Wizard casts fire_bolt -> enemy counterspell window -> wizard rolls CON save.
    result = counter_cast(engine, instance, "spell:fire_bolt", 0, ["enemy:goblin-1"])
    decision = pending_of(result)[0]
    resolved = resolve_decision(engine, instance, decision, "counter", rolls=[3, 2])
    check = event_of(resolved, "check.resolved")
    assert check["counterspell"] is True and check["ability"] == "con"
    assert check["actor_id"] == PLAYER
    assert check["check_penalty"] == 2
    assert check["check_penalty_rolls"] == [{"condition": "bane", "die": 4, "roll": 2}]
    assert check["total"] == (
        check["natural"] + check["modifier"] - 2
        + int(check.get("aura_bonus", 0) or 0) + int(check.get("item_bonus", 0) or 0)
    )


def test_bane_and_bless_together_and_concentration_drop_removes_bane() -> None:
    # Part 1: same save carries both Bless bonus die and Bane penalty die.
    engine, instance = _combat_setup()
    _run(
        engine, instance, [20, 2],
        type="cast_spell", actor_id=PLAYER, spell_ref="spell:bless",
        slot_level=1, target_ids=[PLAYER],
    )
    _gm_condition(engine, instance, PLAYER, "bane")
    _set_turn(engine, instance, ENEMY)
    res = _resolve(
        engine, instance, [19, 1, 4, 2, 3],
        type="attack", actor_id=ENEMY, target_id=PLAYER, attack_id="scimitar",
    )
    assert res["ok"] is True, res
    conc_checks = _checks(res, "concentration")
    assert conc_checks
    cc = conc_checks[0]
    assert cc["check_bonus"] >= 1 and cc["check_penalty"] >= 1
    assert len(cc["check_bonus_rolls"]) == 1 and len(cc["check_penalty_rolls"]) == 1

    # Part 2: caster really concentrating on bane; failing concentration drops bane from enemy.
    engine2, instance2 = _combat_setup()
    _cast_bane_on_enemy(engine2, instance2)
    assert "bane" in _actor_conditions(instance2, ENEMY)
    _set_turn(engine2, instance2, ENEMY)
    # d20=19 hits, damage d6=1, concentration save d20=1 fails DC>=10 -> bane cascade ends.
    res2 = _resolve(
        engine2, instance2, [19, 1, 1],
        type="attack", actor_id=ENEMY, target_id=PLAYER, attack_id="scimitar",
    )
    assert res2["ok"] is True, res2
    assert engine2.apply_batch(instance2, res2["event_batch"])["applied"] is True
    assert not _canonical(instance2)["spellcasting"]["class"].get("concentration")
    assert "bane" not in _actor_conditions(instance2, ENEMY)


def test_heroic_reroll_recomputations_keep_check_penalty() -> None:
    engine, instance = _combat_setup()
    check = {
        "type": "check.resolved", "kind": "saving_throw", "actor_id": PLAYER,
        "ability": "dex", "rolls": [10], "natural": 10, "modifier": 2,
        "check_bonus": 0, "check_bonus_rolls": [],
        "check_penalty": 3, "check_penalty_rolls": [{"condition": "bane", "die": 4, "roll": 3}],
        "aura_bonus": 0, "item_bonus": 0, "total": 9, "target": 12, "success": False,
    }
    repeat_decision = {
        "actor_id": PLAYER, "check": deepcopy(check),
        "settlement": {"actor_id": PLAYER},
    }
    out_repeat = engine._heroic_finish_repeat_save(
        instance, _combat_state(instance), repeat_decision, [],
        {"spent": True, "rolls": [15], "old_rolls": [10], "die_index": 0, "window_id": "w-1"},
        FixedRng(),
    )
    found_repeat = next(e for e in _checks(out_repeat) if e.get("natural") == 15)
    assert found_repeat["total"] == 15 + 2 - 3

    conc_decision = {
        "actor_id": PLAYER, "check": deepcopy(check),
        "settlement": {"actor_id": PLAYER, "damage": 5, "post_window": False},
    }
    out_conc = engine._heroic_finish_concentration(
        instance, _combat_state(instance), conc_decision, [],
        {"spent": True, "rolls": [15], "old_rolls": [10], "die_index": 0, "window_id": "w-2"},
    )
    found_conc = next(e for e in _checks(out_conc) if e.get("natural") == 15)
    # 15 + 2 - 3 = 14 (check_penalty preserved across reroll).
    assert found_conc["total"] == 15 + 2 - 3


# ---------------------------------------------------------------------------
# 3. Lesser Restoration: combat / field / exploration / item / wish
# ---------------------------------------------------------------------------


def _ally_with_conditions(engine, instance: GameInstance, *codes: str) -> None:
    for code in codes:
        _gm_condition(engine, instance, ALLY, code)


def _lr_intent(**extra) -> dict:
    base = {
        "type": "cast_spell", "actor_id": PLAYER, "spell_ref": "spell:lesser_restoration",
        "slot_level": 2, "target_ids": [ALLY],
    }
    base.update(extra)
    return base


@pytest.mark.parametrize("grid", [False, True])
def test_lesser_restoration_removes_only_chosen_condition(grid: bool) -> None:
    engine, instance = _combat_setup(grid=grid)
    _ally_with_conditions(engine, instance, "poisoned", "blinded")
    _set_turn(engine, instance)
    before2 = _slots(instance)["2"]
    res = _run(
        engine, instance, (), **_lr_intent(remove_condition="poisoned"),
    )
    removed = [e for e in res["event_batch"]["events"] if e["type"] == "condition.removed"]
    assert len(removed) == 1
    assert list(removed[0]) == ["type", "target_id", "condition"]
    assert removed[0] == {"type": "condition.removed", "target_id": ALLY, "condition": "poisoned"}
    conds = _actor_conditions(instance, ALLY)
    assert "poisoned" not in conds and "blinded" in conds
    assert _slots(instance)["2"] == before2 - 1
    # Bonus Action spell spends bonus action, not action.
    economy = _combat_state(instance)["economy"]
    assert int(economy.get("bonus_action", 0) or 0) == 0
    assert int(economy.get("action", 0) or 0) >= 1
    assert not _canonical(instance)["spellcasting"]["class"].get("concentration")


@pytest.mark.parametrize("code", list(REMOVE_CONDITION_CHOICES))
def test_lesser_restoration_each_of_four_conditions(code: str) -> None:
    engine, instance = _combat_setup()
    _ally_with_conditions(engine, instance, code)
    _set_turn(engine, instance)
    _run(engine, instance, **_lr_intent(remove_condition=code))
    assert code not in _actor_conditions(instance, ALLY)


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ({}, "remove_condition_invalid"),
        ({"remove_condition": "unconscious"}, "remove_condition_invalid"),
        ({"remove_condition": 123}, "remove_condition_invalid"),
        ({"remove_condition": "blinded"}, "remove_condition_absent"),
    ],
)
def test_lesser_restoration_refusals_do_not_spend_slot(extra: dict, code: str) -> None:
    engine, instance = _combat_setup()
    _ally_with_conditions(engine, instance, "poisoned")
    _set_turn(engine, instance)
    before2 = _slots(instance)["2"]
    verdict = _validate(engine, instance, **_lr_intent(**extra))
    assert verdict["ok"] is False and verdict["code"] == code, verdict
    resolved = _resolve(engine, instance, (), **_lr_intent(**extra))
    assert resolved["ok"] is False, resolved
    assert _slots(instance)["2"] == before2
    assert "poisoned" in _actor_conditions(instance, ALLY)


def test_non_removal_spell_refuses_remove_condition_key() -> None:
    engine, instance = _combat_setup()
    before2 = _slots(instance)["2"]
    payload = {
        "type": "cast_spell", "actor_id": PLAYER, "spell_ref": "spell:cure_wounds",
        "slot_level": 2, "target_ids": [ALLY], "remove_condition": "poisoned",
    }
    verdict = _validate(engine, instance, **payload)
    assert verdict["ok"] is False and verdict["code"] == "remove_condition_not_allowed", verdict
    assert _slots(instance)["2"] == before2


def test_lesser_restoration_on_zero_hp_ally_and_spare_the_dying_guard_kept() -> None:
    engine, instance = _combat_setup()
    _ally_with_conditions(engine, instance, "poisoned")
    # Down ally to 0 HP (unconscious, not dead) via canonical resource edit.
    ally_canon = _canonical(instance, "ally")
    ally_canon["resources"]["hp"] = 0
    ally_canon["conditions"]["unconscious"] = {"source": "zero_hp"}
    _set_turn(engine, instance)
    _run(engine, instance, **_lr_intent(remove_condition="poisoned"))
    assert "poisoned" not in _actor_conditions(instance, ALLY)

    # Ordinary stabilize (spare_the_dying) still requires a dying target.
    prepared = _canonical(instance)["spellcasting"]["class"]["prepared_spell_refs"]
    if "spell:spare_the_dying" not in prepared:
        cantrips = _canonical(instance)["spellcasting"]["class"].setdefault("cantrip_refs", [])
        cantrips.append("spell:spare_the_dying")
    _set_turn(engine, instance)
    spare = _validate(
        engine, instance, type="cast_spell", actor_id=PLAYER,
        spell_ref="spell:spare_the_dying", slot_level=0, target_ids=[ALLY],
    )
    # ally is at 0 HP -> spare_the_dying is legal here; give it back HP and verify refusal on healthy target.
    assert spare["ok"] is True, spare
    _apply_events(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": ALLY, "delta": 5, "amount": 5,
    }])
    _set_turn(engine, instance)
    spare_healthy = _validate(
        engine, instance, type="cast_spell", actor_id=PLAYER,
        spell_ref="spell:spare_the_dying", slot_level=0, target_ids=[ALLY],
    )
    assert spare_healthy["ok"] is False


def _field_setup() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", f"bane-lr-field-{next(_IDS)}", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    sheet = _caster_sheet()
    ally_sheet = _character(RUNTIME, "stalwart_guardian", "Ally")
    ally_sheet["ruleset_character"].setdefault("conditions", {})["poisoned"] = {"source": "test"}
    instance.players["gm"] = {"character_name": "Cleric", "character_sheet": sheet}
    instance.players["ally"] = {"character_name": "Ally", "character_sheet": ally_sheet}
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    return runtime, instance


def test_lesser_restoration_field_validate_and_resolve() -> None:
    runtime, instance = _field_setup()
    before2 = _slots(instance)["2"]
    good = {
        "type": "cast_spell", "actor_id": PLAYER, "submitted_by": "gm",
        "expected_version": _version(instance),
        "spell_ref": "spell:lesser_restoration",
        "slot_level": 2, "target_ids": [ALLY], "remove_condition": "poisoned",
    }
    v_ok = runtime.validate_intent(instance, dict(good, intent_id=_next_id("fv")))
    assert v_ok["ok"] is True, v_ok
    res = runtime.resolve_intent(
        instance, dict(good, intent_id=_next_id("fr")), FixedRng(),
    )
    assert res["ok"] is True, res
    assert runtime.apply_event_batch(instance, res["event_batch"])["applied"] is True
    assert "poisoned" not in _canonical(instance, "ally").get("conditions", {})
    assert _slots(instance)["2"] == before2 - 1

    # Bad pick in field preview keeps the code and does not spend a slot.
    bad = dict(good, remove_condition="blinded", expected_version=_version(instance), intent_id=_next_id("fb"))
    v_bad = runtime.validate_intent(instance, bad)
    assert v_bad["ok"] is False and v_bad["code"] == "remove_condition_absent", v_bad
    res_bad = runtime.resolve_intent(
        instance, dict(bad, expected_version=_version(instance), intent_id=_next_id("fbr")), FixedRng(),
    )
    assert res_bad["ok"] is False
    assert _slots(instance)["2"] == before2 - 1


def test_lesser_restoration_exploration_preview_and_settlement_agree() -> None:
    from src.rulesets.dnd2024.exploration import Dnd2024ExplorationEngine

    runtime, instance = _field_setup()
    prepared = _canonical(instance)["spellcasting"]["class"]["prepared_spell_refs"]
    assert "spell:lesser_restoration" in prepared
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), locale="en")

    def _exp(pick):
        payload = {
            "type": "exploration.cast_spell", "actor_id": PLAYER, "submitted_by": "gm",
            "spell_ref": "spell:lesser_restoration",
            "slot_level": 2, "target_ids": [ALLY],
        }
        if pick is not None:
            payload["remove_condition"] = pick
        return payload

    def _versioned(payload: dict) -> dict:
        return dict(payload, expected_version=_version(instance), intent_id=_next_id("ex"))

    bad_preview = engine.validate_intent(instance, _versioned(_exp("blinded")))
    assert bad_preview["ok"] is False and bad_preview["code"] == "remove_condition_absent"
    ok_preview = engine.validate_intent(instance, _versioned(_exp("poisoned")))
    assert ok_preview["ok"] is True, ok_preview
    resolved = engine.resolve_intent(instance, _versioned(_exp("poisoned")), FixedRng())
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert "poisoned" not in _canonical(instance, "ally").get("conditions", {})


def test_staff_of_healing_item_cast_lesser_restoration() -> None:
    runtime, instance = _healer_party()
    _staff_ready(runtime, instance, charges=5)
    # Prepare combat with gm (mage) + ally (carries poisoned via GM).
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    _run(engine, instance, type="combat.start", enemies=[_goblin(position=10)], player_positions={"gm": 5, "ally": 5})
    _gm_condition(engine, instance, ALLY, "poisoned")
    _set_turn(engine, instance)
    _canonical(instance, "gm")["attunement"]  # keep linters quiet on instance keys

    # Without remove_condition -> refused, no charge spent.
    missing = _resolve(
        engine, instance, (),
        type="activate_item", actor_id=PLAYER, item_ref="item:staff_of_healing",
        spell="lesser_restoration", target_id=ALLY,
    )
    assert missing["ok"] is False and missing["code"] == "remove_condition_invalid", missing

    # Item row in dock projects remove_condition_choices (checked before economy is spent).
    rows = [
        item for a in engine.available_intents(instance, "gm") if a["type"] == "activate_item"
        for item in a["items"] if item["item_ref"] == "item:staff_of_healing"
    ]
    assert rows
    lr_row = next(s for s in rows[0]["spells"] if s["spell"] == "lesser_restoration")
    assert lr_row["remove_condition_choices"] == list(REMOVE_CONDITION_CHOICES)

    # With remove_condition -> settles and removes poisoned.
    ok = _resolve(
        engine, instance, (),
        type="activate_item", actor_id=PLAYER, item_ref="item:staff_of_healing",
        spell="lesser_restoration", target_id=ALLY, remove_condition="poisoned",
    )
    assert ok["ok"] is True, ok
    assert engine.apply_batch(instance, ok["event_batch"])["applied"] is True
    assert "poisoned" not in _actor_conditions(instance, ALLY)


def test_wish_duplicate_lesser_restoration_removes_chosen_condition() -> None:
    engine, instance = _combat_setup()
    # Give gm 9th-level slot and wish prepared for this check.
    canon = _canonical(instance)
    magic = canon["spellcasting"]["class"]
    magic.setdefault("prepared_spell_refs", []).append("spell:wish")
    magic["slots_current"]["9"] = 1
    _ally_with_conditions(engine, instance, "poisoned", "blinded")
    _set_turn(engine, instance)
    res = _resolve(
        engine, instance, [2, 3, 50],
        type="cast_spell", actor_id=PLAYER, spell_ref="spell:wish", slot_level=9,
        branch="duplicate_spell",
        replicate={
            "spell_ref": "spell:lesser_restoration",
            "target_id": ALLY, "remove_condition": "poisoned",
        },
    )
    assert res["ok"] is True, res
    assert engine.apply_batch(instance, res["event_batch"])["applied"] is True
    conds = _actor_conditions(instance, ALLY)
    assert "poisoned" not in conds and "blinded" in conds
    assert _slots(instance)["9"] == 0


def test_lesser_restoration_exploration_rejects_dead_target_before_remove_condition() -> None:
    from src.rulesets.dnd2024.exploration import Dnd2024ExplorationEngine

    runtime, instance = _field_setup()
    ally_conds = _canonical(instance, "ally").setdefault("conditions", {})
    ally_conds["dead"] = {"died_at": 0}
    engine = Dnd2024ExplorationEngine(runtime.load_bundle("en"), locale="en")
    intent = {
        "type": "exploration.cast_spell", "actor_id": PLAYER, "submitted_by": "gm",
        "spell_ref": "spell:lesser_restoration", "slot_level": 2, "target_ids": [ALLY],
        "expected_version": _version(instance), "intent_id": _next_id("ex-dead"),
    }
    verdict = engine.validate_intent(instance, intent)
    assert verdict["ok"] is False, verdict
    assert "dead" in str(verdict.get("error") or "").lower()
    assert verdict.get("code") != "remove_condition_invalid"


def test_field_wish_duplicate_lesser_restoration_projects_and_removes() -> None:
    from src.rulesets.dnd2024.field.availability import _field_wish_replicate_options
    from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine

    runtime, instance = _field_setup()
    field_engine = Dnd2024FieldEngine(BUNDLE, EncounterAccess.sandbox())
    canon = _canonical(instance)
    magic = canon["spellcasting"]["class"]
    magic.setdefault("prepared_spell_refs", []).append("spell:wish")
    magic["slots_current"]["9"] = 1
    _canonical(instance, "ally")["conditions"] = {
        "poisoned": {"source": "test"}, "blinded": {"source": "test"},
    }
    actor_view = field_engine._actor_view(instance, field_engine.read_state(instance)["combat"], PLAYER)
    options = _field_wish_replicate_options(field_engine, actor_view)
    lr_opt = next(o for o in options if o["spell_ref"] == "spell:lesser_restoration")
    assert lr_opt["remove_condition_choices"] == list(REMOVE_CONDITION_CHOICES)

    base = {
        "type": "cast_spell", "actor_id": PLAYER, "submitted_by": "gm",
        "spell_ref": "spell:wish", "slot_level": 9, "branch": "duplicate_spell",
    }
    missing = dict(
        base,
        replicate={"spell_ref": "spell:lesser_restoration", "target_id": ALLY},
        expected_version=_version(instance), intent_id=_next_id("fw-miss"),
    )
    v_miss = runtime.validate_intent(instance, missing)
    assert v_miss["ok"] is False and v_miss["code"] == "remove_condition_invalid", v_miss

    good = dict(
        base,
        replicate={
            "spell_ref": "spell:lesser_restoration",
            "target_id": ALLY, "remove_condition": "poisoned",
        },
        expected_version=_version(instance), intent_id=_next_id("fw-ok"),
    )
    res = runtime.resolve_intent(instance, good, FixedRng())
    assert res["ok"] is True, res
    assert runtime.apply_event_batch(instance, res["event_batch"])["applied"] is True
    conds = _canonical(instance, "ally").get("conditions", {})
    assert "poisoned" not in conds and "blinded" in conds


def test_item_wish_duplicate_lesser_restoration_projects_and_removes() -> None:
    from src.rulesets.dnd2024.combat.item_cast import item_wish_row_projection
    from tests.rulesets.test_dnd2024_wish import RING_REF, _carry, _set_charges

    runtime, instance = _healer_party()
    bundle = runtime.load_bundle("en")
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    proj = item_wish_row_projection(bundle, "wish", catalog.spell_effects, engine.spells)
    lr_opt = next(o for o in proj["replicate_options"] if o["spell_ref"] == "spell:lesser_restoration")
    assert lr_opt["remove_condition_choices"] == list(REMOVE_CONDITION_CHOICES)

    _carry(runtime, instance, "gm", {RING_REF: 1})
    _set_charges(instance, "gm", RING_REF, 3)
    _run(engine, instance, type="combat.start", enemies=[_goblin(position=10)], player_positions={"gm": 5, "ally": 5})
    _ally_with_conditions(engine, instance, "poisoned", "blinded")
    _set_turn(engine, instance)

    bad = _resolve(
        engine, instance, (),
        type="activate_item", actor_id=PLAYER, item_ref=RING_REF,
        spell="wish", branch="duplicate_spell",
        replicate={"spell_ref": "spell:lesser_restoration", "target_id": ALLY},
    )
    assert bad["ok"] is False and bad["code"] == "remove_condition_invalid", bad

    ok = _resolve(
        engine, instance, (),
        type="activate_item", actor_id=PLAYER, item_ref=RING_REF,
        spell="wish", branch="duplicate_spell",
        replicate={
            "spell_ref": "spell:lesser_restoration",
            "target_id": ALLY, "remove_condition": "poisoned",
        },
    )
    assert ok["ok"] is True, ok
    assert engine.apply_batch(instance, ok["event_batch"])["applied"] is True
    conds = _actor_conditions(instance, ALLY)
    assert "poisoned" not in conds and "blinded" in conds
