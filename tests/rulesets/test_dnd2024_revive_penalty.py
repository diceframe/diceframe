"""R2: revive penalty pipeline, raise_dead / resurrection, and GM death-time ruling."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.revive_penalty import (
    REVIVE_PENALTY_MAX,
    apply_revive_penalty,
)
from src.rulesets.dnd2024.combat.revive_window import (
    DEAD_TOO_LONG_ERROR,
    DEATH_TIME_UNKNOWN_ERROR,
)
from src.rulesets.dnd2024.combat.revive_window import revive_window_refusal
from src.rulesets.dnd2024.field.death_time import MAX_DEAD_MINUTES
from src.rulesets.dnd2024.field.revive import (
    IMPLEMENTED_CASTER_COSTS,
    IMPLEMENTED_PENALTIES,
    RAISE_DEAD_MAX_DEAD_MINUTES,
    RESURRECTION_MAX_DEAD_MINUTES,
    RESURRECTION_TAX_MINUTES,
    REVIVE_SEMANTICS,
    is_fully_implemented,
)
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError, stable_batch_id
from src.webui.services.assistant_ruleset_tools import (
    RulesetToolDependencies,
    dnd2024_tools,
)

from dnd2024_monk_common import SequenceRng, monk_instance, start_combat
from tests.rulesets.test_dnd2024_combat import _character
from tests.rulesets.test_dnd2024_revivify import (
    NoRollRng,
    cast_intent,
    cleric_sheet,
    new_combat,
    request,
    resolve,
    set_turn,
    validate,
)

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
MAX_HP_FALLBACK = 40


def _clock(instance: GameInstance, minute: int) -> None:
    instance.world_state = {
        "clock": {"day": minute // 1440 + 1, "minute": minute % 1440},
    }


def _canonical(instance: GameInstance, uid: str) -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _field_setup(
    *, slots: dict | None = None, ally_died_at: int | None = 0,
    clock: int | None = 1000, ally_alive: bool = False,
) -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-revive-penalty", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    caster = _character(runtime, "kindly_bulwark", "Caster")
    magic = caster["ruleset_character"]["spellcasting"]["class"]
    prepared = magic.setdefault("prepared_spell_refs", [])
    for spell_ref in (
        "spell:revivify", "spell:raise_dead", "spell:resurrection",
        "spell:shield_of_faith", "spell:cure_wounds",
    ):
        if spell_ref not in prepared:
            prepared.append(spell_ref)
    magic["slots_current"] = dict(slots or {"1": 1, "3": 1, "5": 1, "7": 1})
    ally = _character(runtime, "stalwart_guardian", "Fallen Ally")
    ally_canonical = ally["ruleset_character"]
    if ally_alive:
        ally_canonical["conditions"] = {}
    else:
        ally_canonical["resources"]["hp"] = 0
        dead: dict = {"source": "death_saves"}
        if ally_died_at is not None:
            dead["died_at"] = int(ally_died_at)
        ally_canonical["conditions"] = {
            "dead": dead,
            "death_saves": {"successes": 0, "failures": 3},
        }
    instance.players["gm"] = {"character_name": "Caster", "character_sheet": caster}
    instance.players["ally"] = {"character_name": "Fallen Ally", "character_sheet": ally}
    assert instance.bind_ruleset_runtime(caster["rule_binding"])
    if clock is not None:
        _clock(instance, clock)
    return runtime, instance


def _field_cast(
    runtime: Dnd2024Runtime, instance: GameInstance, spell_ref: str, slot: int,
    targets: list[str] | None = None, *, uid: str = "gm",
) -> dict:
    state = ruleset_runtime.read_state(instance)
    version = int(state.get("version", 0) or 0)
    intent = {
        "intent_id": f"field-cast:{spell_ref}:{slot}:{version}",
        "type": "cast_spell",
        "expected_version": version,
        "submitted_by": uid,
        "actor_id": f"player:{uid}",
        "spell_ref": spell_ref,
        "slot_level": slot,
        "target_ids": list(targets or ["player:ally"]),
    }
    return runtime.resolve_intent(instance, intent, NoRollRng())


def _apply(runtime: Dnd2024Runtime, instance: GameInstance, resolved: dict) -> list[dict]:
    assert resolved["ok"] is True, resolved
    batch = resolved["event_batch"]
    applied = runtime.apply_event_batch(instance, batch)
    assert applied["applied"] is True, applied
    return batch["events"]


def _of_type(events: list[dict], event_type: str) -> list[dict]:
    return [event for event in events if event.get("type") == event_type]


def _death_time_intent(
    runtime: Dnd2024Runtime, instance: GameInstance, *,
    target: str = "player:ally", dead_minutes: object = 2880,
    submitted_by: str = "gm", extra: dict | None = None,
    expected_version: int | None = None, intent_id: str | None = None,
) -> dict:
    state = ruleset_runtime.read_state(instance)
    version = int(state.get("version", 0) or 0)
    intent = {
        "type": "character.death_time.set",
        "intent_id": intent_id or f"dt:{version}",
        "expected_version": version if expected_version is None else expected_version,
        "submitted_by": submitted_by,
        "target_id": target,
        "dead_minutes": dead_minutes,
    }
    if extra:
        intent.update(extra)
    return intent


def _resolve_death_time(
    runtime: Dnd2024Runtime, instance: GameInstance, **kwargs: object,
) -> dict:
    return runtime.resolve_intent(instance, _death_time_intent(runtime, instance, **kwargs), None)


def _combat_fixture() -> tuple[object, GameInstance]:
    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(runtime, cleric_sheet(runtime, level=5), uid="gm")
    start_combat(engine, instance, position=5)
    set_turn(engine, instance, "player:gm")
    return engine, instance


def _combat_actor(engine: object, instance: GameInstance, uid: str) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, f"player:{uid}")


def _set_penalty(instance: GameInstance, uid: str = "gm", value: int = 4) -> None:
    _canonical(instance, uid)["revive_penalty"] = value


def _attack_check(penalty: int, roll: int = 10) -> dict:
    engine, instance = _combat_fixture()
    if penalty:
        _set_penalty(instance, value=penalty)
    actor = _combat_actor(engine, instance, "gm")
    intent = {
        "intent_id": f"attack:{penalty}",
        "type": "attack",
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "target_id": "enemy:goblin-1",
        "weapon_ref": engine._available_attacks(actor)[0]["weapon_ref"],
    }
    resolved = engine.resolve_intent(instance, request(instance, intent), SequenceRng([roll]))
    assert resolved["ok"] is True, resolved
    return next(
        event for event in resolved["event_batch"]["events"]
        if event.get("type") == "check.resolved" and event.get("kind") == "attack"
    )


def _spell_attack_check(penalty: int) -> dict:
    engine, instance = _combat_fixture()
    if penalty:
        _set_penalty(instance, value=penalty)
    intent = cast_intent(
        targets=["enemy:goblin-1"], slot=1, spell_ref="spell:guiding_bolt",
    )
    intent["intent_id"] = f"spell-attack:{penalty}"
    resolved = engine.resolve_intent(instance, request(instance, intent), SequenceRng([10]))
    assert resolved["ok"] is True, resolved
    return next(
        event for event in resolved["event_batch"]["events"]
        if event.get("type") == "check.resolved" and event.get("kind") == "spell_attack"
    )


# ---------------------------------------------------------------------------
# 1. semantics and data
# ---------------------------------------------------------------------------


def test_semantics_unlock_with_resurrection_tax() -> None:
    assert is_fully_implemented(REVIVE_SEMANTICS["spell:revivify"]) is True
    assert is_fully_implemented(REVIVE_SEMANTICS["spell:raise_dead"]) is True
    assert is_fully_implemented(REVIVE_SEMANTICS["spell:resurrection"]) is True
    assert is_fully_implemented(REVIVE_SEMANTICS["spell:reincarnate"]) is False
    assert is_fully_implemented(REVIVE_SEMANTICS["spell:true_resurrection"]) is False
    assert REVIVE_SEMANTICS["spell:revivify"] == {"hp": 1}
    assert REVIVE_SEMANTICS["spell:resurrection"]["caster_cost"] == "resurrection_tax"
    assert REVIVE_SEMANTICS["spell:raise_dead"]["max_dead_minutes"] == RAISE_DEAD_MAX_DEAD_MINUTES
    assert REVIVE_SEMANTICS["spell:resurrection"]["max_dead_minutes"] == RESURRECTION_MAX_DEAD_MINUTES
    assert IMPLEMENTED_PENALTIES == frozenset({"minus4_rest_decay"})
    assert IMPLEMENTED_CASTER_COSTS == frozenset({"resurrection_tax"})
    assert RESURRECTION_TAX_MINUTES == 525600


def test_resurrection_tax_data_and_flag() -> None:
    catalog = BUNDLE.get("combat_catalog", "srd_combat_core")
    assert "resurrection_tax" in catalog["condition_effects"]
    entry = catalog["condition_effects"]["resurrection_tax"]
    assert entry["blocks_spellcasting"] is True
    assert entry["source_ref"] == "spell:resurrection"
    assert entry["clears_on_long_rest"] is True
    runtime = Dnd2024Runtime()
    catalog_engine = runtime.load_bundle("en").get("combat_catalog", "srd_combat_core")
    assert "resurrection_tax" not in catalog_engine["conditions"]
    for locale, label in (("en", "Resurrection Tax"), ("zh-CN", "复生代价")):
        import json
        from pathlib import Path
        raw = json.loads(Path(
            f"templates/rulesets/dnd2024_srd/locales/{locale}/combat_catalogs/srd_combat_core.json"
        ).read_text(encoding="utf-8"))
        assert raw["fields"]["labels"]["condition.resurrection_tax"] == label


# ---------------------------------------------------------------------------
# 2-5. field revive, penalty, caster cost, windows
# ---------------------------------------------------------------------------


def test_raise_dead_settles_with_penalty_and_full_hp_resurrection() -> None:
    runtime, instance = _field_setup(ally_died_at=500, clock=1000)
    resolved = _field_cast(runtime, instance, "spell:raise_dead", 5)
    events = _apply(runtime, instance, resolved)
    revived = _of_type(events, "dnd2024.character.revived")
    assert len(revived) == 1
    assert revived[0]["hp"] == 1
    assert revived[0]["revive_penalty"] == 4
    assert any(event["type"] == "condition.removed"
               and event["condition"] == "poisoned" for event in events)
    ally = _canonical(instance, "ally")
    assert ally["revive_penalty"] == 4
    assert "dead" not in (ally.get("conditions") or {})
    slots = _canonical(instance, "gm")["spellcasting"]["class"]["slots_current"]
    assert slots["5"] == 0
    assert "resurrection_tax" not in (_canonical(instance, "gm").get("conditions") or {})

    runtime2, instance2 = _field_setup(ally_died_at=0, clock=1000)
    resolved2 = _field_cast(runtime2, instance2, "spell:resurrection", 7)
    events2 = _apply(runtime2, instance2, resolved2)
    revived2 = _of_type(events2, "dnd2024.character.revived")[0]
    assert revived2["hp"] == int(_canonical(instance2, "ally")["resources"]["max_hp"])
    assert revived2["revive_penalty"] == 4
    assert "resurrection_tax" not in (_canonical(instance2, "gm").get("conditions") or {})
    assert _canonical(instance2, "ally")["revive_penalty"] == 4


def test_resurrection_tax_applies_at_365_days_and_blocks_spellcasting() -> None:
    runtime, instance = _field_setup(ally_died_at=0, clock=RESURRECTION_TAX_MINUTES + 10)
    resolved = _field_cast(runtime, instance, "spell:resurrection", 7)
    events = _apply(runtime, instance, resolved)
    tax = [
        event for event in events
        if event["type"] == "condition.applied" and event["condition"] == "resurrection_tax"
    ]
    assert len(tax) == 1
    assert tax[0]["target_id"] == "player:gm"
    assert "source_spell_ref" not in tax[0]
    caster = _canonical(instance, "gm")
    assert "resurrection_tax" in caster["conditions"]
    assert "source_spell_ref" not in caster["conditions"]["resurrection_tax"]
    # Non-spell actions remain free; spellcasting is blocked until a long rest.
    from src.rulesets.dnd2024.combat.check_modes import condition_flags
    catalog = Dnd2024Runtime().load_bundle("en")
    assert condition_flags(
        catalog.get("combat_catalog", "srd_combat_core")["condition_effects"],
        {"resurrection_tax": {}},
    )["blocks_spellcasting"] is True
    blocked = _field_cast(runtime, instance, "spell:shield_of_faith", 1, ["player:gm"])
    assert blocked["ok"] is False
    assert blocked["error"] == "you cannot cast spells until you finish a long rest"
    assert _canonical(instance, "gm")["spellcasting"]["class"]["slots_current"]["1"] == 1
    # Availability projections hide every spell while the tax lasts.
    engine = runtime._combat_engine(instance, None, "en")
    combat = ruleset_runtime.read_state(instance)["combat"]
    actor_view = engine._actor_view(instance, combat, "player:gm")
    economy = {"action": 1, "bonus_action": 1, "reaction": 1}
    assert engine._available_spells(instance, actor_view, economy) == []
    statuses = engine._spell_statuses(instance, actor_view, economy)
    assert statuses and all(row["blocked_reason"] == "long_rest_required" for row in statuses)
    assert engine._reaction_spell_choices(combat, actor_view) == []
    field_actions = engine.available_intents(instance, "gm")
    assert not any(row["type"] == "cast_spell" for row in field_actions)
    # The caster suffers Disadvantage on saves from the tax too.
    engine = runtime._combat_engine(instance, None, "en")
    combat = ruleset_runtime.read_state(instance)["combat"]
    actor = engine._actor_view(instance, combat, "player:gm")
    check = engine._saving_throw_check(
        instance, combat, actor, "player:gm", "dex", 15, "enemy:goblin-1", [],
        SequenceRng([10]),
    )
    assert any(
        source.get("code") == "resurrection_tax" and source.get("mode") == "disadvantage"
        for source in check.get("advantage_sources") or []
    )
    # Unknown death time is refused before any tax logic runs.
    runtime3, instance3 = _field_setup(ally_died_at=None, clock=1000)
    unknown = _field_cast(runtime3, instance3, "spell:resurrection", 7)
    assert unknown["ok"] is False
    assert unknown["code"] == "death_time_unknown"
    assert "resurrection_tax" not in (_canonical(instance3, "gm").get("conditions") or {})


def test_death_window_and_unknown_death_time_refusals() -> None:
    runtime, instance = _field_setup(ally_died_at=0, clock=RAISE_DEAD_MAX_DEAD_MINUTES + 1)
    too_long = _field_cast(runtime, instance, "spell:raise_dead", 5)
    assert too_long["ok"] is False
    assert "dead too long" in too_long["error"]
    assert _canonical(instance, "gm")["spellcasting"]["class"]["slots_current"]["5"] == 1
    assert _canonical(instance, "ally")["conditions"]["dead"]["died_at"] == 0

    runtime2, instance2 = _field_setup(ally_died_at=None, clock=1000)
    version_before = ruleset_runtime.read_state(instance2).get("version", 0)
    unknown = _field_cast(runtime2, instance2, "spell:raise_dead", 5)
    assert unknown["ok"] is False
    assert unknown["code"] == "death_time_unknown"
    assert unknown["error"] == DEATH_TIME_UNKNOWN_ERROR
    assert ruleset_runtime.read_state(instance2).get("version", 0) == version_before
    assert "events" not in unknown
    # Boundary: exactly at the window is allowed.
    runtime3, instance3 = _field_setup(ally_died_at=0, clock=RAISE_DEAD_MAX_DEAD_MINUTES)
    allowed = _field_cast(runtime3, instance3, "spell:raise_dead", 5)
    assert allowed["ok"] is True, allowed
    # Refusal helper keeps the same verdict in one place.
    assert revive_window_refusal(
        {}, combat=None, actor_id="player:ally", now_minute=0, max_dead_minutes=1,
    ) == ("death_time_unknown", DEATH_TIME_UNKNOWN_ERROR)


def test_resurrection_accepts_a_death_before_the_clock_origin() -> None:
    runtime, instance = _field_setup(ally_died_at=None, clock=100)
    # 100 years dead while the clock reads minute 100 -> died_at is negative.
    resolved = _resolve_death_time(runtime, instance, dead_minutes=52560000)
    events = _apply(runtime, instance, resolved)
    set_event = _of_type(events, "dnd2024.character.death_time_set")
    assert len(set_event) == 1
    assert set_event[0]["died_at"] == 100 - 52560000
    dead = _canonical(instance, "ally")["conditions"]["dead"]
    assert dead["died_at"] == 100 - 52560000
    assert dead["died_at_source"] == "gm"
    allowed = _field_cast(runtime, instance, "spell:resurrection", 7)
    assert allowed["ok"] is True, allowed
    assert any(
        event["type"] == "condition.applied" and event["condition"] == "resurrection_tax"
        for event in allowed["event_batch"]["events"]
    )


# ---------------------------------------------------------------------------
# 6-11. D20 penalty consumers and recomputation
# ---------------------------------------------------------------------------


def test_revive_penalty_reduces_weapon_and_spell_attack_totals() -> None:
    base = _attack_check(0)
    penalized = _attack_check(4)
    assert "revive_penalty" not in base
    assert penalized["revive_penalty"] == 4
    assert penalized["total"] == base["total"] - 4
    assert penalized["modifier"] == base["modifier"]

    base_spell = _spell_attack_check(0)
    penalized_spell = _spell_attack_check(4)
    assert "revive_penalty" not in base_spell
    assert penalized_spell["revive_penalty"] == 4
    assert penalized_spell["total"] == base_spell["total"] - 4


def test_revive_penalty_reduces_saves_and_concentration_and_death_saves() -> None:
    engine, instance = new_combat()
    combat = ruleset_runtime.state(instance)["combat"]
    base_actor = _combat_actor(engine, instance, "gm")
    base_save = engine._saving_throw_check(
        instance, combat, base_actor, "player:gm", "dex", 30, "enemy:goblin-1", [],
        SequenceRng([10]),
    )
    base_concentration_target = {**base_actor, "concentration": {"spell_ref": "spell:bless"}}
    base_conc = engine._concentration_events(
        instance, combat, base_concentration_target, 5, SequenceRng([10]),
    )[0]
    base_death = engine._death_save_events(
        instance, combat, {"actor_id": "player:ally"}, SequenceRng([10]),
    )
    base_death_check = next(e for e in base_death if e.get("kind") == "death_save")

    engine2, instance2 = new_combat()
    _set_penalty(instance2, "gm", 4)
    _set_penalty(instance2, "ally", 4)
    combat2 = ruleset_runtime.state(instance2)["combat"]
    actor2 = _combat_actor(engine2, instance2, "gm")
    save2 = engine2._saving_throw_check(
        instance2, combat2, actor2, "player:gm", "dex", 30, "enemy:goblin-1", [],
        SequenceRng([10]),
    )
    assert save2["total"] == base_save["total"] - 4
    assert save2["revive_penalty"] == 4
    conc_target2 = {**actor2, "concentration": {"spell_ref": "spell:bless"}}
    conc2 = engine2._concentration_events(
        instance2, combat2, conc_target2, 5, SequenceRng([10]),
    )[0]
    assert conc2["total"] == base_conc["total"] - 4
    assert conc2["revive_penalty"] == 4
    death2 = engine2._death_save_events(
        instance2, combat2, {"actor_id": "player:ally"}, SequenceRng([10]),
    )
    death_check2 = next(e for e in death2 if e.get("kind") == "death_save")
    assert death_check2["total"] == base_death_check["total"] - 4
    assert death_check2["revive_penalty"] == 4


def test_revive_penalty_reduces_ability_skill_medicine_and_escape_checks() -> None:
    engine, instance = new_combat()
    combat = ruleset_runtime.state(instance)["combat"]
    base_actor = _combat_actor(engine, instance, "gm")
    base_ability = engine._ability_check_events(
        combat, {"ability": "dex", "dc": 15, "check_cost": "none"},
        base_actor, SequenceRng([10]), instance=instance,
    )[0]
    base_skill_events, base_skill = engine._skill_check_events(
        instance, combat, base_actor, SequenceRng([10]),
        skill="medicine", dc=15, kind="escape", events=[],
    )
    assert base_skill is not None and not base_skill_events
    base_medicine = next(
        e for e in engine._stabilize_events(
            instance, combat,
            {"actor_id": "player:gm", "target_id": "player:ally"},
            SequenceRng([10, 1, 1]),
        ) if e.get("kind") == "medicine"
    )
    base_escape = engine._ability_only_escape_check(
        base_actor, "player:gm", "dex", 15, [], SequenceRng([10]),
    )
    base_relentless = next(
        e for e in engine._finish_relentless_rage(
            instance, combat,
            {
                "actor_id": "player:gm", "decision_id": "dec-1", "dc": 15,
                "save_ability": "con",
                "damage_event": {
                    "type": "resource.changed", "resource": "hp",
                    "target_id": "player:gm", "delta": -2, "amount": 2,
                },
            },
            {"option": "use"}, SequenceRng([10]),
        ) if e.get("type") == "check.resolved"
    )

    engine2, instance2 = new_combat()
    _set_penalty(instance2, "gm", 4)
    _set_penalty(instance2, "ally", 4)
    combat2 = ruleset_runtime.state(instance2)["combat"]
    actor2 = _combat_actor(engine2, instance2, "gm")
    ability2 = engine2._ability_check_events(
        combat2, {"ability": "dex", "dc": 15, "check_cost": "none"},
        actor2, SequenceRng([10]), instance=instance2,
    )[0]
    assert ability2["total"] == base_ability["total"] - 4
    assert ability2["revive_penalty"] == 4
    skill_events2, skill2 = engine2._skill_check_events(
        instance2, combat2, actor2, SequenceRng([10]),
        skill="medicine", dc=15, kind="escape", events=[],
    )
    assert skill2 is not None and not skill_events2
    assert skill2["total"] == base_skill["total"] - 4
    assert skill2["revive_penalty"] == 4
    medicine2 = next(
        e for e in engine2._stabilize_events(
            instance2, combat2,
            {"actor_id": "player:gm", "target_id": "player:ally"},
            SequenceRng([10, 1, 1]),
        ) if e.get("kind") == "medicine"
    )
    assert medicine2["total"] == base_medicine["total"] - 4
    assert medicine2["revive_penalty"] == 4
    escape2 = engine2._ability_only_escape_check(
        actor2, "player:gm", "dex", 15, [], SequenceRng([10]),
    )
    assert escape2["total"] == base_escape["total"] - 4
    assert escape2["revive_penalty"] == 4
    relentless2 = next(
        e for e in engine2._finish_relentless_rage(
            instance2, combat2,
            {
                "actor_id": "player:gm", "decision_id": "dec-2", "dc": 15,
                "save_ability": "con",
                "damage_event": {
                    "type": "resource.changed", "resource": "hp",
                    "target_id": "player:gm", "delta": -2, "amount": 2,
                },
            },
            {"option": "use"}, SequenceRng([10]),
        ) if e.get("type") == "check.resolved"
    )
    assert relentless2["total"] == base_relentless["total"] - 4
    assert relentless2["revive_penalty"] == 4


def test_window_recompute_and_reroll_keep_the_revive_penalty() -> None:
    engine, _instance = _combat_fixture()
    check = {"modifier": 3, "check_bonus": 2, "check_penalty": 1, "revive_penalty": 4}
    assert engine._check_total(check, 10) == 10 + 3 + 2 - 1 - 4
    assert engine._check_total({"modifier": 3, "check_bonus": 2, "check_penalty": 1}, 10) == 14

    held = {
        "type": "check.resolved", "kind": "saving_throw", "actor_id": "player:gm",
        "modifier": 2, "target": 10, "total": 8, "revive_penalty": 4,
        "natural": 4, "rolls": [4], "roll_id": "roll-1",
    }
    rerolled = engine._reroll_check(
        {"window_code": "countercharm", "reroll_mode": "", "reroll_bonus": 0},
        held, SequenceRng([15]),
    )
    assert rerolled["revive_penalty"] == 4
    assert rerolled["total"] == 15 + 2 - 4
    assert rerolled["success"] is True

    spent = engine._spend_check_window(
        {"window_code": "cutting_words_check", "resource_id": "bardic_inspiration"},
        {"type": "check.resolved", "kind": "attack", "actor_id": "player:gm",
         "total": 14, "revive_penalty": 4, "modifier": 2, "check_bonus": 0,
         "natural": 12, "target": 15, "success": False},
        2,
    )
    assert spent["revive_penalty"] == 4
    assert spent["total"] == 12


def test_attack_penalty_changes_hit_outcome_when_it_matters() -> None:
    probe = _attack_check(0)
    target = int(probe["target"])
    modifier = int(probe["modifier"])
    roll = target - modifier
    assert 1 <= roll <= 20
    base = _attack_check(0, roll=roll)
    penalized = _attack_check(4, roll=roll)
    assert base["success"] is True
    assert penalized["total"] == base["total"] - 4
    assert penalized["success"] is False


# ---------------------------------------------------------------------------
# 12-14. long rest, reducer validation, replay
# ---------------------------------------------------------------------------


def test_long_rest_decays_revive_penalty_and_clears_resurrection_tax() -> None:
    sheet = deepcopy(cleric_sheet(RUNTIME, level=5))
    canonical = sheet["ruleset_character"]
    canonical["revive_penalty"] = 4
    canonical.setdefault("conditions", {})["resurrection_tax"] = {
        "source": "spell:resurrection",
    }
    rested = Dnd2024RestEngine(BUNDLE).complete_long_rest(deepcopy(sheet))
    assert rested["character"]["revive_penalty"] == 3
    reduced = _of_type(rested["events"], "reduce_revive_penalty")
    assert len(reduced) == 1
    assert (reduced[0]["before"], reduced[0]["after"]) == (4, 3)
    ended = _of_type(rested["events"], "end_spell_effects")
    assert ended and "resurrection_tax" in ended[0]["conditions"]
    assert "resurrection_tax" not in rested["character"]["conditions"]

    # 3 -> 2 -> 1 -> gone; no event once there is nothing to decay.
    for expected in (2, 1):
        sheet["ruleset_character"] = deepcopy(rested["character"])
        rested = Dnd2024RestEngine(BUNDLE).complete_long_rest(deepcopy(sheet))
        assert rested["character"]["revive_penalty"] == expected
    sheet["ruleset_character"] = deepcopy(rested["character"])
    rested = Dnd2024RestEngine(BUNDLE).complete_long_rest(deepcopy(sheet))
    assert "revive_penalty" not in rested["character"]
    assert (rested["character"]["conditions"]["exhaustion"]) == 0
    assert _of_type(rested["events"], "reduce_revive_penalty")[0]["after"] == 0
    sheet["ruleset_character"] = deepcopy(rested["character"])
    rested = Dnd2024RestEngine(BUNDLE).complete_long_rest(deepcopy(sheet))
    assert not _of_type(rested["events"], "reduce_revive_penalty")


def test_revive_penalty_reducer_validates_and_ignores_absent_field() -> None:
    character: dict = {"revive_penalty": 3}
    apply_revive_penalty(character, {"type": "dnd2024.character.revived", "hp": 1})
    assert character["revive_penalty"] == 3
    apply_revive_penalty(character, {"type": "dnd2024.character.revived", "revive_penalty": 4})
    assert character["revive_penalty"] == 4
    apply_revive_penalty(character, {"type": "dnd2024.character.revived", "revive_penalty": 4})
    assert character["revive_penalty"] == 4
    for bad in (0, 5, True, "4", 2.0, None):
        with pytest.raises(EventBatchError, match="revive penalty must be between 1 and 4"):
            apply_revive_penalty({}, {"revive_penalty": bad})
    assert REVIVE_PENALTY_MAX == 4


# ---------------------------------------------------------------------------
# 18-21. GM death-time ruling, projection, agent tool, no-clock deaths
# ---------------------------------------------------------------------------


def test_gm_death_time_ruling_then_revive_and_replay() -> None:
    runtime, instance = _field_setup(ally_died_at=None, clock=5000)
    missing = _field_cast(runtime, instance, "spell:raise_dead", 5)
    assert missing["ok"] is False
    assert missing["code"] == "death_time_unknown"

    intent = _death_time_intent(runtime, instance, dead_minutes=2880)
    resolved = _apply(runtime, instance, runtime.resolve_intent(instance, intent, None))
    set_event = _of_type(resolved, "dnd2024.character.death_time_set")[0]
    assert set_event["target_id"] == "player:ally"
    assert set_event["died_at"] == 5000 - 2880
    assert set_event["dead_minutes"] == 2880
    dead = _canonical(instance, "ally")["conditions"]["dead"]
    assert dead["died_at"] == 2120
    assert dead["source"] == "death_saves"  # the death cause is not overwritten
    assert dead["died_at_source"] == "gm"

    version = ruleset_runtime.read_state(instance).get("version", 0)
    replay = runtime.resolve_intent(instance, intent, None)
    assert replay["ok"] is True
    assert replay.get("replayed") is True
    assert ruleset_runtime.read_state(instance).get("version", 0) == version

    revived_resolved = _field_cast(runtime, instance, "spell:raise_dead", 5)
    revived_events = _apply(runtime, instance, revived_resolved)
    revived = _of_type(revived_events, "dnd2024.character.revived")[0]
    assert revived["revive_penalty"] == 4
    assert _canonical(instance, "ally")["revive_penalty"] == 4


def test_gm_death_time_ruling_refusals() -> None:
    runtime, instance = _field_setup(ally_died_at=None, clock=5000)
    cases = [
        ({"submitted_by": "ally"}, "death_time_gm_only"),
        ({"submitted_by": "ally", "extra": {"probe": 1}}, "death_time_gm_only"),
        ({"target": "enemy:goblin-1"}, "death_time_invalid"),
        ({"target": "player:nobody"}, "death_time_invalid"),
        ({"dead_minutes": True}, "death_time_invalid"),
        ({"dead_minutes": -1}, "death_time_invalid"),
        ({"dead_minutes": "10"}, "death_time_invalid"),
        ({"dead_minutes": MAX_DEAD_MINUTES + 1}, "death_time_invalid"),
        ({"extra": {"bogus": 1}}, "death_time_invalid"),
        ({"expected_version": 99}, "death_time_invalid"),
    ]
    for kwargs, code in cases:
        resolved = _resolve_death_time(runtime, instance, **kwargs)
        assert resolved["ok"] is False, (kwargs, resolved)
        assert resolved["code"] == code, (kwargs, resolved)
    assert "dead" in _canonical(instance, "ally")["conditions"]
    assert "died_at" not in _canonical(instance, "ally")["conditions"]["dead"]
    prepared = runtime.prepare_intent_submission(
        _death_time_intent(runtime, instance), "ally", False,
    )
    assert "actor_id" not in prepared

    # Alive players and already-known death times are refused too.
    _runtime2, alive_instance = _field_setup(ally_alive=True, clock=5000)
    not_dead = _resolve_death_time(_runtime2, alive_instance)
    assert not_dead["ok"] is False and not_dead["code"] == "death_time_invalid"
    _runtime3, known_instance = _field_setup(ally_died_at=0, clock=5000)
    known = _resolve_death_time(_runtime3, known_instance)
    assert known["ok"] is False and known["code"] == "death_time_known"
    assert _canonical(known_instance, "ally")["conditions"]["dead"]["died_at"] == 0


def test_dead_times_projection_and_agent_tool() -> None:
    runtime, instance = _field_setup(ally_died_at=None, clock=5000)
    gm_view = runtime.gameplay_view(instance, viewer_id="", viewer_is_gm=True)
    ally_rows = [row for row in gm_view.get("dead_times", []) if row["target_id"] == "player:ally"]
    assert len(ally_rows) == 1
    assert ally_rows[0]["name"] == "Fallen Ally"
    assert ally_rows[0]["known"] is False
    assert ally_rows[0]["died_at"] is None
    assert ally_rows[0]["dead_minutes"] is None
    player_view = runtime.gameplay_view(instance, viewer_id="ally", viewer_is_gm=False)
    assert player_view.get("dead_times") == []

    captured: dict = {}

    async def submit(game_key, uid, is_gm, intent):
        captured.update(game_key=game_key, uid=uid, is_gm=is_gm, intent=intent)
        return {"ok": True}

    deps = RulesetToolDependencies(
        get_game=lambda _key: instance,
        viewer_for=lambda _game, owner: SimpleNamespace(uid=owner),
        submit_ruleset_intent=submit,
    )
    tools = {tool.name: tool for tool in dnd2024_tools(deps, "core:dnd2024")}
    assert set(tools) == {
        "set_cover", "set_condition", "set_door", "set_surface", "set_death_time",
    }
    tool = tools["set_death_time"]
    assert "death_time_unknown" in tool.instructions
    assert "player:<uid>" in tool.instructions

    forbidden = asyncio.run(tool.handler({
        "game_key": "k", "run_id": instance.run_id,
        "target_id": "player:ally", "dead_minutes": 60,
    }, "ally"))
    assert forbidden["ok"] is False
    assert forbidden["error_code"] == "FORBIDDEN"
    assert "dead_times" not in forbidden
    assert captured == {}

    ok = asyncio.run(tool.handler({
        "game_key": "k", "run_id": instance.run_id,
        "target_id": "player:ally", "dead_minutes": 2880, "note": "three nights",
    }, "gm"))
    assert ok == {"ok": True}
    intent = captured["intent"]
    assert captured["is_gm"] is True
    assert intent["type"] == "character.death_time.set"
    assert intent["submitted_by"] == "gm"
    assert intent["target_id"] == "player:ally"
    assert intent["dead_minutes"] == 2880
    assert intent["note"] == "three nights"
    assert intent["expected_version"] == int(
        ruleset_runtime.read_state(instance).get("version", 0)
    )
    # Apply the captured intent; afterwards the tool refuses to overwrite it.
    _apply(runtime, instance, runtime.resolve_intent(instance, intent, None))
    known = asyncio.run(tool.handler({
        "game_key": "k", "run_id": instance.run_id,
        "target_id": "player:ally", "dead_minutes": 60,
    }, "gm"))
    assert known["ok"] is False
    assert known["error_code"] == "death_time_known"
    invalid = asyncio.run(tool.handler({
        "game_key": "k", "run_id": instance.run_id,
        "target_id": "player:ally", "dead_minutes": True,
    }, "gm"))
    assert invalid["ok"] is False
    assert invalid["error_code"] == "death_time_invalid"
    after = runtime.gameplay_view(instance, viewer_id="", viewer_is_gm=True)
    row = next(r for r in after["dead_times"] if r["target_id"] == "player:ally")
    assert row["known"] is True
    assert row["died_at"] == 5000 - 2880
    assert row["dead_minutes"] == 2880


def test_no_world_clock_death_is_unknown_until_gm_rules() -> None:
    runtime, instance = _field_setup(ally_alive=True, clock=None)
    # No world clock at all -- distinct from a real clock reading minute 0.
    instance.world_state.pop("clock", None)
    engine = runtime._combat_engine(instance, None, "en")
    state = ruleset_runtime.state(instance)
    version = int(state.get("version", 0) or 0)
    intent = {"intent_id": "inject-death", "type": "combat.message",
              "expected_version": version}
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": intent["type"],
        "expected_version": version, "result_version": version + 1,
        "events": [{
            "type": "condition.applied", "target_id": "player:ally",
            "condition": "dead", "source": "test",
        }],
        "source_ref": "test:revive-penalty",
    }
    applied = engine.apply_batch(instance, batch)
    assert applied["applied"] is True, applied
    dead = _canonical(instance, "ally")["conditions"]["dead"]
    assert "died_at" not in dead
    refused = _field_cast(runtime, instance, "spell:raise_dead", 5)
    assert refused["ok"] is False and refused["code"] == "death_time_unknown"

    setter = _resolve_death_time(runtime, instance, dead_minutes=10)
    set_events = _apply(runtime, instance, setter)
    set_event = _of_type(set_events, "dnd2024.character.death_time_set")[0]
    assert set_event["died_at"] == -10
    allowed = _field_cast(runtime, instance, "spell:raise_dead", 5)
    assert allowed["ok"] is True, allowed

    # With a real clock sitting at day 1 00:00, a death does record died_at 0.
    runtime2, instance2 = _field_setup(ally_alive=True, clock=0)
    engine2 = runtime2._combat_engine(instance2, None, "en")
    state2 = ruleset_runtime.state(instance2)
    version2 = int(state2.get("version", 0) or 0)
    intent2 = {"intent_id": "inject-death-2", "type": "combat.message",
               "expected_version": version2}
    batch2 = {
        "batch_id": stable_batch_id(intent2, version2),
        "intent_id": intent2["intent_id"], "intent_type": intent2["type"],
        "expected_version": version2, "result_version": version2 + 1,
        "events": [{
            "type": "condition.applied", "target_id": "player:ally",
            "condition": "dead", "source": "test",
        }],
        "source_ref": "test:revive-penalty",
    }
    assert engine2.apply_batch(instance2, batch2)["applied"] is True
    dead2 = _canonical(instance2, "ally")["conditions"]["dead"]
    assert dead2["died_at"] == 0


def test_exploration_preview_refuses_unknown_death_time() -> None:
    from tests.rulesets.test_dnd2024_exploration_revive import (
        _instance as explore_instance,
        ally_of as explore_ally,
        cast as explore_cast,
    )

    _, instance, engine = explore_instance(slots={"5": 1})
    explore_ally(instance)["conditions"]["dead"].pop("died_at", None)
    resolved = explore_cast(engine, instance, "spell:raise_dead", 5, ["player:ally"])
    assert resolved["ok"] is False
    assert resolved["error"] == DEATH_TIME_UNKNOWN_ERROR
    assert resolved["code"] == "death_time_unknown"
    explore_ally(instance)["conditions"]["dead"]["died_at"] = 0
    instance.world_state = {"clock": {"day": 1, "minute": 100}}
    allowed = explore_cast(engine, instance, "spell:raise_dead", 5, ["player:ally"])
    assert allowed["ok"] is True, allowed
    revived = _of_type(allowed["events"], "dnd2024.character.revived")[0]
    assert revived["revive_penalty"] == 4


# ---------------------------------------------------------------------------
# 22. review follow-ups: field revive targets, offline checks, initiative,
#     death-save tax disadvantage, combat error code, Indomitable Might order
# ---------------------------------------------------------------------------


def test_field_revive_offers_dead_party_members_as_targets() -> None:
    runtime, instance = _field_setup(ally_died_at=0, clock=1000)
    engine = runtime._combat_engine(instance, None, "en")
    actions = engine.available_intents(instance, "gm")
    cast = next(row for row in actions if row["type"] == "cast_spell")
    ally_target = next(t for t in cast["targets"] if t["actor_id"] == "player:ally")
    assert ally_target["is_dead"] is True
    assert any(row["mode"] == "revive" for row in cast["spells"])

    # Without any revive spell in reach the dead ally is not offered.
    prepared = _canonical(instance, "gm")["spellcasting"]["class"]["prepared_spell_refs"]
    prepared[:] = [ref for ref in prepared if ref not in {
        "spell:revivify", "spell:raise_dead", "spell:resurrection",
    }]
    actions2 = engine.available_intents(instance, "gm")
    cast2 = next(row for row in actions2 if row["type"] == "cast_spell")
    assert all(t["actor_id"] != "player:ally" for t in cast2["targets"])


def test_offline_ability_check_applies_penalty_and_tax_disadvantage() -> None:
    runtime, instance = _field_setup(ally_died_at=None, clock=1000)
    canonical = _canonical(instance, "gm")
    canonical["revive_penalty"] = 4
    canonical.setdefault("conditions", {})["resurrection_tax"] = {"source": "spell:resurrection"}
    skill = next(iter(canonical["proficiencies"]["skill_values"]))
    plain = runtime.resolve_ability_check(
        instance, "gm", {"skill": skill, "dc": 1}, rng=SequenceRng([12, 18]),
    )
    assert plain["revive_penalty"] == 4
    assert plain["advantage_mode"] == "disadvantage"
    assert plain["rolls"] == [12, 18]
    assert plain["natural"] == 12
    assert plain["total"] == 12 + int(plain["modifier"]) - 4
    assert "resurrection_tax" in plain["disadvantage_sources"]

    canonical["conditions"].pop("resurrection_tax")
    canonical.pop("revive_penalty")
    clear = runtime.resolve_ability_check(
        instance, "gm", {"skill": skill, "dc": 1}, rng=SequenceRng([12]),
    )
    assert "revive_penalty" not in clear
    assert "disadvantage_sources" not in clear
    assert clear["total"] == 12 + int(clear["modifier"])


def test_initiative_roll_applies_penalty_and_tax_disadvantage() -> None:
    engine, instance = new_combat()
    character = _canonical(instance, "gm")
    character["revive_penalty"] = 4
    base = engine._initiative_roll(deepcopy(character), 5, SequenceRng([12]))
    assert base["revive_penalty"] == 4
    assert base["total"] == 12 + 5 - 4
    assert "advantage_mode" not in base

    character.setdefault("conditions", {})["resurrection_tax"] = {"source": "spell:resurrection"}
    taxed = engine._initiative_roll(deepcopy(character), 5, SequenceRng([12, 18]))
    assert taxed["revive_penalty"] == 4
    assert taxed["advantage_mode"] == "disadvantage"
    assert taxed["rolls"] == [12, 18]
    assert taxed["roll"] == 12
    assert taxed["total"] == 12 + 5 - 4


def test_death_save_gets_tax_disadvantage_and_heroic_reroll_keeps_penalty() -> None:
    engine, instance = new_combat()
    ally = _canonical(instance, "ally")
    ally["revive_penalty"] = 4
    ally.setdefault("conditions", {})["resurrection_tax"] = {"source": "spell:resurrection"}
    combat = ruleset_runtime.state(instance)["combat"]
    events = engine._death_save_events(
        instance, combat, {"actor_id": "player:ally"}, SequenceRng([12, 18]),
    )
    check = next(
        event for event in events
        if event.get("type") == "check.resolved" and event.get("kind") == "death_save"
    )
    assert check["revive_penalty"] == 4
    assert check["advantage_mode"] == "disadvantage"
    assert check["rolls"] == [12, 18]
    assert check["natural"] == 12
    assert check["total"] == 12 + int(check["modifier"]) - 4

    finish = engine._heroic_finish_death_save(
        instance, combat,
        {"check": check, "actor_id": "player:ally", "roll_id": check["roll_id"]},
        [], {"rolls": [19, 3], "spent": True, "die_index": 0, "window_id": "w",
             "old_rolls": [12, 18], "stamp_suffix": "hi"},
        SequenceRng([1]),
    )
    rerolled = next(
        event for event in finish
        if event.get("type") == "check.resolved" and event.get("kind") == "death_save"
    )
    assert rerolled["natural"] == 3
    assert rerolled["revive_penalty"] == 4
    assert rerolled["total"] == 3 + int(rerolled["modifier"]) - 4


def test_combat_unknown_death_time_keeps_structured_error_code() -> None:
    engine, instance = new_combat()
    _canonical(instance, "ally")["conditions"]["dead"].pop("died_at", None)
    intent = cast_intent(
        targets=["player:ally"], slot=3, spell_ref="spell:revivify",
    )
    intent["intent_id"] = "combat-revive-unknown"
    resolved = engine.resolve_intent(instance, request(instance, intent), NoRollRng())
    assert resolved["ok"] is False
    assert resolved["code"] == "death_time_unknown"
    assert resolved["error"] == DEATH_TIME_UNKNOWN_ERROR


def test_indomitable_might_penalty_is_not_applied_twice() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = new_combat()
    sheet = cleric_sheet(runtime, level=5)
    canonical = sheet["ruleset_character"]
    canonical["build"]["class_levels"] = [{"class_ref": "class:barbarian", "level": 20}]
    canonical["abilities"]["str"] = 20
    canonical["revive_penalty"] = 4
    instance.players["gm"]["character_sheet"] = sheet
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, "player:gm")
    check = engine._saving_throw_check(
        instance, combat, actor, "player:gm", "str", 25, "enemy:goblin-1", [],
        SequenceRng([20]),
    )
    # 20 + 3 - 4 = 19 < Strength 20 -> replaced by 20, never 20 - 4.
    assert check["revive_penalty"] == 4
    assert check["total_replaced"] is True
    assert check["total"] == 20
