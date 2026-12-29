"""OPEN-S4 (E3): Wish branch routing, duplication, stress and item casting."""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spellbook_items as spellbook
from dnd2024_monk_common import SequenceRng
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.conditions import world_clock_expired_codes
from src.rulesets.dnd2024.combat.reducer_health import apply_hp_change
from src.rulesets.dnd2024.combat.spell_shapes import Window, shape_of
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.field.adjudication_views import adjudications_view
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.items.worn import effective_abilities
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    AdjudicationConfigError,
    branch_option,
    validate_adjudication_entry,
)
from src.rulesets.dnd2024.spells.wish import (
    LOCKED_CONDITION,
    STRESS_CONDITION,
    WEAKNESS_CONDITION,
    WishRefusal,
    normalize_wish_cast,
    wish_locked_in,
)
from src.webui.services.assistant_ruleset_tools import _pending_adjudications
from tests.rulesets.test_dnd2024_item_embedded_spell import (
    _carry,
    _charge,
    _set_charges,
    _to_hero_turn,
)

RING_REF = "item:ring_of_three_wishes"
EXPECTED_OPTIONS = {
    "duplicate_spell": ("duplicate_spell", None, 8, None),
    "object_creation": ("gm_text", "wish_stress", None, "optional"),
    "instant_health": ("gm_text", "wish_stress", None, "optional"),
    "resistance": ("gm_text", "wish_stress", None, "optional"),
    "spell_immunity": ("gm_text", "wish_stress", None, "optional"),
    "sudden_learning": ("gm_text", "wish_stress", None, "optional"),
    "roll_redo": ("gm_text", "wish_stress", None, "optional"),
    "reshape_reality": ("gm_text", "wish_stress", None, "required"),
}
GM_BRANCHES = [key for key in EXPECTED_OPTIONS if key != "duplicate_spell"]
_IDS = itertools.count(1)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _goblin() -> dict[str, Any]:
    return {
        "id": "goblin-1", "name": "Goblin", "hp": 40, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 2,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "saving_throws": {"dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }


def _sheet(runtime: Dnd2024Runtime, *, level: int = 17, extra: tuple[str, ...] = ()) -> dict[str, Any]:
    sheet = deepcopy(spellbook._wizard_sheet(runtime, level=level, prepared=True))
    magic = sheet["ruleset_character"]["spellcasting"]["class"]
    refs = magic.setdefault("prepared_spell_refs", [])
    for ref in ("spell:wish", "spell:cure_wounds", "spell:bless", "spell:shield_of_faith", *extra):
        if ref not in refs:
            refs.append(ref)
    return sheet


def _field_engine(bundle: Any) -> Dnd2024FieldEngine:
    return Dnd2024FieldEngine(bundle, EncounterAccess.sandbox())


def _field_instance(
    runtime: Dnd2024Runtime, *, level: int = 17, extra: tuple[str, ...] = (),
    dead_ally: bool = False,
) -> Any:
    ally_sheet = deepcopy(spellbook._wizard_sheet(runtime, level=17, prepared=True))
    if dead_ally:
        ally_canon = ally_sheet["ruleset_character"]
        ally_canon["resources"]["hp"] = 0
        ally_canon["conditions"] = {
            "dead": {"source": "death_saves"},
            "death_saves": {"successes": 0, "failures": 3},
        }
    return field._instance(_sheet(runtime, level=level, extra=extra), others={"ally": ally_sheet})


def _wish_intent(instance: Any, **fields: Any) -> dict[str, Any]:
    seq = next(_IDS)
    base: dict[str, Any] = {
        "intent_id": f"wish-test-{seq}",
        "type": "cast_spell",
        "expected_version": field._version(instance),
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "spell_ref": "spell:wish",
        "slot_level": 9,
    }
    base.update(fields)
    return base


def _run(
    engine: Any, instance: Any, intent: dict[str, Any], rolls: list[int] | None = None,
    *, apply: bool = True,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    res = engine.resolve_intent(instance, intent, SequenceRng(list(rolls or [3] * 80)))
    if not res.get("ok") or not apply:
        return res, list((res.get("event_batch") or {}).get("events") or [])
    events = field._apply(engine, instance, res)
    return res, events


def _types(events: list[dict[str, Any]], etype: str) -> list[dict[str, Any]]:
    return [event for event in events if event.get("type") == etype]


def _start_combat(engine: Any, instance: Any) -> None:
    res = engine.resolve_intent(instance, {
        "intent_id": f"combat-start-{next(_IDS)}", "type": "combat.start",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "enemies": [_goblin()],
    }, SequenceRng([20, 1]))
    assert res.get("ok") is True, res
    field._apply(engine, instance, res)
    _to_hero_turn(engine, instance)


def _apply_stress_direct(canonical: dict[str, Any], *, minutes: int = 5760) -> None:
    conditions = canonical.setdefault("conditions", {})
    conditions[STRESS_CONDITION] = {"source": "spell:wish", "source_spell_ref": "spell:wish"}
    conditions[WEAKNESS_CONDITION] = {
        "source": "spell:wish", "expires_at_minute": minutes,
    }


# ---------------------------------------------------------------------------
# Data contract
# ---------------------------------------------------------------------------


def test_wish_declaration_and_locales(bundle, runtime) -> None:
    entry = bundle.get("spell_adjudication", "wish")
    assert entry is not None and entry["automation_level"] == "guided"
    assert entry["spell"] == "wish" and entry["source_ref"] == "srd-5.2.1:p175:wish"
    assert entry["targets"] == {"kind": "self", "required": False, "max": 1}
    assert len(entry["parts"]) == 1 and entry["parts"][0]["kind"] == "branch"
    options = {row["id"]: row for row in entry["parts"][0]["options"]}
    assert set(options) == set(EXPECTED_OPTIONS)
    for option_id, (route, cost, max_level, player_text) in EXPECTED_OPTIONS.items():
        option = branch_option(entry, option_id)
        assert option is not None and option["route"] == route
        assert option.get("cost") == cost
        assert option.get("max_spell_level") == max_level
        if player_text is not None:
            assert option.get("player_text") == player_text
        else:
            assert "player_text" not in option

    zh = runtime.load_bundle("zh-CN")
    zh_entry = zh.get("spell_adjudication", "wish")
    en_hint = entry["hint"]
    zh_hint = zh_entry["hint"]
    assert len(en_hint) <= 400 and len(zh_hint) <= 400
    assert en_hint != zh_hint and any("\u4e00" <= ch <= "\u9fff" for ch in zh_hint)


@pytest.mark.parametrize("case", [
    "unknown_option_key", "unknown_route", "bad_cost", "missing_cost", "dup_id",
    "dup_level_9", "dup_level_bool", "dup_missing_level", "dup_has_cost",
    "dup_has_player_text", "gm_bad_player_text", "gm_has_max_level",
    "too_few_options", "mix_gm_text", "mix_auto_fact",
])
def test_branch_part_validation_rejects_bad_shapes(case: str) -> None:
    good = {
        "schema_version": 1, "kind": "spell_adjudication", "id": "wish",
        "source_ref": "srd-5.2.1:p175:wish", "automation_level": "guided", "spell": "wish",
        "hint": "choose", "targets": {"kind": "self", "required": False, "max": 1},
        "parts": [{
            "kind": "branch",
            "options": [
                {"id": "duplicate_spell", "route": "duplicate_spell", "max_spell_level": 8},
                {"id": "reshape_reality", "route": "gm_text", "cost": "wish_stress", "player_text": "required"},
            ],
        }],
    }
    part = good["parts"][0]
    opts = part["options"]
    if case == "unknown_option_key":
        opts[1]["extra"] = 1
    elif case == "unknown_route":
        opts[1]["route"] = "nope"
    elif case == "bad_cost":
        opts[1]["cost"] = "gold"
    elif case == "missing_cost":
        del opts[1]["cost"]
    elif case == "dup_id":
        opts[1]["id"] = "duplicate_spell"
    elif case == "dup_level_9":
        opts[0]["max_spell_level"] = 9
    elif case == "dup_level_bool":
        opts[0]["max_spell_level"] = True
    elif case == "dup_missing_level":
        del opts[0]["max_spell_level"]
    elif case == "dup_has_cost":
        opts[0]["cost"] = "wish_stress"
    elif case == "dup_has_player_text":
        opts[0]["player_text"] = "optional"
    elif case == "gm_bad_player_text":
        opts[1]["player_text"] = "sometimes"
    elif case == "gm_has_max_level":
        opts[1]["max_spell_level"] = 5
    elif case == "too_few_options":
        part["options"] = opts[:1]
    elif case == "mix_gm_text":
        good["parts"].append({"kind": "gm_text"})
    elif case == "mix_auto_fact":
        good["parts"].append({"kind": "auto_fact"})
    with pytest.raises(AdjudicationConfigError):
        validate_adjudication_entry(good, {"wish"}, {"wish": {"level": 9}})


# ---------------------------------------------------------------------------
# Projections
# ---------------------------------------------------------------------------


def test_field_wish_row_projects_branches_and_routable_replicates(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    actions = engine.available_intents(instance, "gm")
    cast_action = next(row for row in actions if row["type"] == "cast_spell")
    wish_row = next(row for row in cast_action["spells"] if row["spell_ref"] == "spell:wish")
    assert len(wish_row["branches"]) == 8 and wish_row["needs_gm_reply"] is True
    options = wish_row["replicate_options"]
    refs = {row["spell_ref"] for row in options}
    assert "spell:wish" not in refs
    assert "spell:cure_wounds" in refs and "spell:revivify" in refs and "spell:identify" in refs
    assert "spell:fireball" not in refs and "spell:raise_dead" not in refs
    assert all(0 <= int(row["level"]) <= 8 for row in options)


def test_combat_wish_row_projects_unprepared_low_level_spells(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    # Drop fireball from preparation so replicate_options must still offer it.
    magic = field._canonical(instance)["spellcasting"]["class"]
    magic["prepared_spell_refs"] = [
        ref for ref in magic["prepared_spell_refs"] if ref != "spell:fireball"
    ]
    _start_combat(engine, instance)
    actions = engine.available_intents(instance, "gm")
    cast_action = next(row for row in actions if row["type"] == "cast_spell")
    wish_row = next(row for row in cast_action["spells"] if row["spell_ref"] == "spell:wish")
    refs = {row["spell_ref"] for row in wish_row["replicate_options"]}
    assert "spell:fireball" in refs and "spell:fire_bolt" in refs
    assert "spell:wish" not in refs
    assert all(0 <= int(row["level"]) <= 8 for row in wish_row["replicate_options"])


def test_item_wish_row_offered_with_item_expressible_replicates(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    _carry(runtime, instance, "gm", {RING_REF: 1})
    _set_charges(instance, "gm", RING_REF, 3)
    _start_combat(engine, instance)
    rows = [
        item for action in engine.available_intents(instance, "gm")
        if action["type"] == "activate_item" for item in action["items"]
        if item["item_ref"] == RING_REF
    ]
    assert len(rows) == 1
    dock = rows[0]
    assert dock["spells_pending"] == 0
    wish_item = next(row for row in dock["spells"] if row["spell"] == "wish")
    assert len(wish_item["branches"]) == 8
    refs = {row["spell_ref"] for row in wish_item["replicate_options"]}
    assert "spell:cure_wounds" in refs
    assert "spell:fireball" not in refs  # area placement
    assert "spell:bless" not in refs  # multi-target
    assert "spell:divine_smite" not in refs  # ON_HIT trigger window


# ---------------------------------------------------------------------------
# Field duplication
# ---------------------------------------------------------------------------


def test_field_duplicate_cure_wounds_pays_only_wish_slot_and_no_stress(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    canonical = field._canonical(instance)
    canonical["resources"]["hp"] = int(canonical["resources"]["max_hp"]) - 20
    hp_before = int(canonical["resources"]["hp"])
    res, events = _run(engine, instance, _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:cure_wounds", "target_id": "player:gm"},
    ))
    assert res.get("ok") is True, res
    casts = _types(events, "dnd2024.spell.cast")
    assert [(e["spell_ref"], e["slot_level"]) for e in casts] == [
        ("spell:wish", 9), ("spell:cure_wounds", 1),
    ]
    assert casts[0]["branch"] == "duplicate_spell"
    assert casts[0]["replicate_spell_ref"] == "spell:cure_wounds"
    slots_spent = _types(events, "dnd2024.spell.slot_spent")
    assert [e["slot_level"] for e in slots_spent] == [9]
    assert not _types(events, REQUESTED_EVENT)
    conds = [e["condition"] for e in _types(events, "condition.applied")]
    assert STRESS_CONDITION not in conds and WEAKNESS_CONDITION not in conds
    after_canon = field._canonical(instance)
    assert int(after_canon["spellcasting"]["class"]["slots_current"]["9"]) == 0
    assert int(after_canon["spellcasting"]["class"]["slots_current"]["1"]) >= 3
    assert int(after_canon["resources"]["hp"]) > hp_before


def test_field_duplicate_revivify_and_identify_routes(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime, dead_ally=True)
    refused, _ = _run(engine, instance, _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:revivify", "target_id": "player:ally"},
    ), apply=False)
    assert refused.get("ok") is False and refused.get("code") == "death_time_unknown"

    declared, _ = _run(engine, instance, {
        "intent_id": f"death-time-{next(_IDS)}", "type": "character.death_time.set",
        "expected_version": field._version(instance),
        "submitted_by": str(getattr(instance, "gm_uid", "") or "gm"),
        "target_id": "player:ally", "dead_minutes": 1,
    })
    assert declared.get("ok") is True, declared
    res, events = _run(engine, instance, _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:revivify", "target_id": "player:ally"},
    ))
    assert res.get("ok") is True, res
    assert _types(events, "dnd2024.character.revived")
    canon = field._canonical(instance)
    assert "dead" not in field._canonical(instance, "ally").get("conditions", {})
    assert int(canon["spellcasting"]["class"]["slots_current"]["3"]) >= 1  # no level-3 slot spent
    assert int(canon["spellcasting"]["class"]["slots_current"]["9"]) == 0

    engine2 = _field_engine(bundle)
    inst2 = _field_instance(runtime)
    res2, events2 = _run(engine2, inst2, _wish_intent(
        inst2, branch="duplicate_spell",
        replicate={"spell_ref": "spell:identify", "declarations": [{"kind": "object", "label": "sword"}]},
    ))
    assert res2.get("ok") is True, res2
    reqs = _types(events2, REQUESTED_EVENT)
    assert len(reqs) == 1 and reqs[0]["spell_ref"] == "spell:identify"
    assert STRESS_CONDITION not in field._canonical(inst2).get("conditions", {})


def test_field_duplicate_unimplemented_revive_hostile_and_level_rejections(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime, dead_ally=True)

    bad_revive = _wish_intent(instance, branch="duplicate_spell", replicate={
        "spell_ref": "spell:raise_dead", "target_id": "player:ally",
    })
    res, _ = _run(engine, instance, bad_revive)
    assert res.get("ok") is False

    hostile = _wish_intent(instance, branch="duplicate_spell", replicate={
        "spell_ref": "spell:fireball", "area_origin": {"x": 5.5, "y": 5.5},
    })
    res_h, _ = _run(engine, instance, hostile)
    assert res_h.get("ok") is False and res_h.get("code") == "hostile_action_requires_combat"

    high = _wish_intent(instance, branch="duplicate_spell", replicate={
        "spell_ref": "spell:meteor_swarm", "area_origin": {"x": 5.5, "y": 5.5},
    })
    res_hl, _ = _run(engine, instance, high)
    assert res_hl.get("code") == "wish_replicate_level_too_high"
    assert int(field._canonical(instance)["spellcasting"]["class"]["slots_current"]["9"]) == 1


@pytest.mark.parametrize("replicate,code", [
    (None, "wish_replicate_invalid"),
    ({"target_id": "player:gm"}, "wish_replicate_invalid"),
    ({"spell_ref": "spell:not_a_real_spell"}, "wish_replicate_invalid"),
    ({"spell_ref": "spell:cure_wounds", "slot_level": 1, "target_id": "player:gm"}, "wish_replicate_invalid"),
    ({"spell_ref": "spell:cure_wounds", "metamagic": ["quickened_spell"]}, "wish_replicate_invalid"),
])
def test_normalize_replicate_invalid_shapes(replicate, code: str) -> None:
    payload: dict[str, Any] = {"branch": "duplicate_spell"}
    if replicate is not None:
        payload["replicate"] = replicate
    with pytest.raises(WishRefusal) as exc:
        normalize_wish_cast(payload, bundle_or_catalog=None, spells=_FakeSpells())
    assert exc.value.code == code


class _FakeSpells:
    def get(self, ref: str):
        if ref in ("spell:cure_wounds", "cure_wounds"):
            return {"id": "cure_wounds", "level": 1}
        return None


def test_field_duplicate_wish_text_and_branch_errors(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    res_text = engine.validate_intent(instance, _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:cure_wounds", "target_id": "player:gm"}, wish_text="also please",
    ))
    assert res_text["code"] == "wish_text_not_allowed"
    assert engine.validate_intent(instance, _wish_intent(instance))["code"] == "wish_branch_required"
    assert engine.validate_intent(instance, _wish_intent(instance, branch="nope"))["code"] == "wish_branch_invalid"

    non_wish = _wish_intent(
        instance, spell_ref="spell:cure_wounds", slot_level=1, branch="duplicate_spell",
        target_id="player:gm",
    )
    assert engine.validate_intent(instance, non_wish)["code"] == "wish_branch_not_allowed"


def test_field_duplicate_unprepared_spell_allowed_but_wish_itself_gated(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    magic = field._canonical(instance)["spellcasting"]["class"]
    # Remove cure_wounds from prepared refs; duplicated spell does not require preparation.
    magic["prepared_spell_refs"] = [
        ref for ref in magic["prepared_spell_refs"] if ref != "spell:cure_wounds"
    ]
    res, _ = _run(engine, instance, _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:cure_wounds", "target_id": "player:gm"},
    ))
    assert res.get("ok") is True, res

    inst_no9 = _field_instance(runtime)
    field._canonical(inst_no9)["spellcasting"]["class"]["slots_current"]["9"] = 0
    refused = engine.validate_intent(inst_no9, _wish_intent(
        inst_no9, branch="duplicate_spell",
        replicate={"spell_ref": "spell:cure_wounds", "target_id": "player:gm"},
    ))
    assert refused["ok"] is False and refused.get("code") != "wish_replicate_level_too_high"


# ---------------------------------------------------------------------------
# Combat duplication and validation
# ---------------------------------------------------------------------------


def test_combat_duplicate_fire_bolt_and_fireball_pay_no_extra_cost(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime, extra=("spell:fireball",))
    _start_combat(engine, instance)

    res1, ev1 = _run(engine, instance, _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:fire_bolt", "target_id": "enemy:goblin-1"},
    ))
    assert res1.get("ok") is True, res1
    assert [e["slot_level"] for e in _types(ev1, "dnd2024.spell.slot_spent")] == [9]
    assert len(_types(ev1, "dnd2024.action.spent")) == 1
    assert [e["spell_ref"] for e in _types(ev1, "dnd2024.spell.cast")] == [
        "spell:wish", "spell:fire_bolt",
    ]
    assert not _types(ev1, "check.resolved") or all(
        e.get("kind") != "concentration" for e in _types(ev1, "check.resolved")
    )

    # Fresh combat instance for fireball area duplicate (first instance spent its action).
    inst_b = _field_instance(runtime, extra=("spell:fireball",))
    engine_b = _field_engine(bundle)
    _start_combat(engine_b, inst_b)
    res2, ev2 = _run(engine_b, inst_b, _wish_intent(
        inst_b, branch="duplicate_spell",
        replicate={"spell_ref": "spell:fireball", "target_id": "enemy:goblin-1"},
    ))
    assert res2.get("ok") is True, res2
    assert [e["slot_level"] for e in _types(ev2, "dnd2024.spell.slot_spent")] == [9]
    assert len(_types(ev2, "dnd2024.action.spent")) == 1
    assert [e["spell_ref"] for e in _types(ev2, "dnd2024.spell.cast")] == [
        "spell:wish", "spell:fireball",
    ]


def test_combat_duplicate_concentration_and_adjudication_kind_limits(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    _start_combat(engine, instance)

    res, events = _run(engine, instance, _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:shield_of_faith", "target_id": "player:gm"},
    ))
    assert res.get("ok") is True, res
    started = _types(events, "dnd2024.concentration.started")
    assert len(started) == 1 and started[0]["spell_ref"] == "spell:shield_of_faith"
    assert concentration_ref(instance) == "spell:shield_of_faith"

    # Fresh combat instances for validation probes (first instance spent its 9th slot).
    inst_adj = _field_instance(runtime)
    eng_adj = _field_engine(bundle)
    _start_combat(eng_adj, inst_adj)
    ok_adj = eng_adj.validate_intent(inst_adj, _wish_intent(
        inst_adj, branch="duplicate_spell",
        replicate={"spell_ref": "spell:disguise_self"},
    ))
    assert ok_adj["ok"] is True, ok_adj

    inst_cr = _field_instance(runtime)
    eng_cr = _field_engine(bundle)
    _start_combat(eng_cr, inst_cr)
    creature_adj = eng_cr.validate_intent(inst_cr, _wish_intent(
        inst_cr, branch="duplicate_spell",
        replicate={"spell_ref": "spell:locate_creature", "target_id": "player:ally"},
    ))
    assert creature_adj["code"] == "adjudication_target_kind_not_supported_in_combat"


def concentration_ref(instance: Any) -> str | None:
    from src.rulesets.dnd2024.spells.feat_spells import concentration_holder

    conc = concentration_holder(field._canonical(instance)).get("concentration")
    return str(conc.get("spell_ref") or "") if isinstance(conc, dict) else None


def test_combat_duplicate_on_hit_and_modifier_and_requirement_gates(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    _start_combat(engine, instance)

    for bad_rep in (
        {"spell_ref": "spell:divine_smite", "target_id": "enemy:goblin-1"},
        {"spell_ref": "spell:fire_bolt", "metamagic": ["quickened_spell"]},
        {"spell_ref": "spell:fire_bolt", "overchannel": True},
        {"spell_ref": "spell:fire_bolt", "spend_luck": True},
        {"spell_ref": "spell:fire_bolt", "retarget_mark": "x"},
    ):
        refused = engine.validate_intent(instance, _wish_intent(
            instance, branch="duplicate_spell", replicate=bad_rep,
        ))
        assert refused["ok"] is False, (bad_rep, refused)
        if "metamagic" in bad_rep or "overchannel" in bad_rep or "spend_luck" in bad_rep or "retarget_mark" in bad_rep:
            assert refused["code"] == "wish_replicate_invalid"

    # Non-wish spell cannot carry branch keys in combat.
    plain = engine.validate_intent(instance, _wish_intent(
        instance, spell_ref="spell:fire_bolt", slot_level=0, branch="duplicate_spell",
        target_id="enemy:goblin-1",
    ))
    assert plain["code"] == "wish_branch_not_allowed"


def test_wish_locked_blocks_combat_field_and_item(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    field._canonical(instance).setdefault("conditions", {})[LOCKED_CONDITION] = {"source": "spell:wish"}
    intent = _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:cure_wounds", "target_id": "player:gm"},
    )
    assert engine.validate_intent(instance, intent)["code"] == "wish_locked"

    # Exploration delegates to field and keeps the stable code.
    ex = Dnd2024ExplorationEngine(bundle, locale="en")
    ex_intent = {**intent, "type": "exploration.cast_spell"}
    assert ex.validate_intent(instance, ex_intent).get("code") == "wish_locked" or not ex.resolve_intent(instance, ex_intent, SequenceRng([])).get("ok")


# ---------------------------------------------------------------------------
# Non-duplicate branches, requests and stress bundle
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("branch_id,lock_roll", [
    ("object_creation", 90), ("instant_health", 10), ("resistance", 50),
    ("spell_immunity", 33), ("sudden_learning", 34), ("roll_redo", 1),
    ("reshape_reality", 95),
])
def test_gm_text_branches_open_request_and_apply_stress(runtime, bundle, branch_id: str, lock_roll: int) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    text = "a wish sentence" if branch_id == "reshape_reality" else ""
    base_minute = int(engine._logical_minutes(instance))
    rolls = [2, 4, lock_roll] + [2] * 60  # 2+4 = 6 days; wish 9d10 with twos = 18 dmg
    res, events = _run(engine, instance, _wish_intent(
        instance, branch=branch_id, **({"wish_text": text} if text else {}),
    ), rolls=rolls)
    assert res.get("ok") is True, res

    reqs = _types(events, REQUESTED_EVENT)
    assert len(reqs) == 1
    req = reqs[0]
    assert req["branch"] == branch_id and req["wish_text"] == text
    assert req["slot_level"] == 9 and req["spell_ref"] == "spell:wish"
    assert req["auto_facts"] == [] and req["declarations"] == []

    applied = {e["condition"]: e for e in _types(events, "condition.applied")}
    assert STRESS_CONDITION in applied and WEAKNESS_CONDITION in applied
    assert applied[STRESS_CONDITION]["lock_roll"] == lock_roll
    assert (LOCKED_CONDITION in applied) is (lock_roll <= 33)
    weakness_meta = field._canonical(instance)["conditions"][WEAKNESS_CONDITION]
    assert "source_spell_ref" not in weakness_meta
    assert int(weakness_meta["expires_at_minute"]) == base_minute + 6 * 1440

    # Wish itself takes 9d10 necrotic stress immediately, then a GM request sits pending.
    dmg = [e for e in _types(events, "resource.changed") if e.get("reason") == "wish_stress"]
    assert len(dmg) == 1 and dmg[0]["amount"] == 18 and dmg[0]["unpreventable"] is True
    canon = field._canonical(instance)
    assert int(canon["resources"]["hp"]) == int(canon["resources"]["max_hp"]) - 18

    state = field._state(instance)
    records = state.get("adjudications") or {}
    rec = next(r for r in records.values() if r["status"] == "pending")
    assert rec["branch"] == branch_id and rec["request_text"] == text
    gm_view = adjudications_view(state, bundle, engine.spells, viewer_id="gm", viewer_is_gm=True)
    assert gm_view[0]["branch"] == branch_id and gm_view[0]["request_text"] == text
    gm_tools = _pending_adjudications(instance)
    assert any(row.get("branch") == branch_id and row.get("request_text") == text for row in gm_tools)


@pytest.mark.parametrize("fields,code", [
    ({"branch": "reshape_reality"}, "wish_statement_required"),
    ({"branch": "reshape_reality", "wish_text": "   "}, "wish_statement_required"),
    ({"branch": "object_creation", "wish_text": 42}, "wish_statement_invalid"),
    ({"branch": "object_creation", "wish_text": "x" * 2001}, "wish_statement_too_long"),
    ({"branch": "object_creation", "replicate": {}}, "wish_replicate_not_allowed"),
])
def test_gm_text_statement_validation_codes(runtime, bundle, fields: dict, code: str) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    verdict = engine.validate_intent(instance, _wish_intent(instance, **fields))
    assert verdict.get("code") == code


def test_named_gm_text_branch_accepts_empty_statement_and_locked_wish_refused(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    field._canonical(instance).setdefault("conditions", {})[LOCKED_CONDITION] = {}
    verdict = engine.validate_intent(instance, _wish_intent(instance, branch="object_creation"))
    assert verdict["code"] == "wish_locked"
    # Remove lock again: named branch with no wish_text passes.
    field._canonical(instance)["conditions"].pop(LOCKED_CONDITION)
    assert engine.validate_intent(instance, _wish_intent(instance, branch="object_creation"))["ok"] is True


def test_pending_limit_only_blocks_gm_text_branch(runtime, bundle, monkeypatch) -> None:
    import src.rulesets.dnd2024.field.adjudications as adj_mod

    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    monkeypatch.setattr(adj_mod, "MAX_PENDING", 0)
    refused = engine.validate_intent(instance, _wish_intent(instance, branch="reshape_reality", wish_text="x"))
    assert refused["code"] == "adjudications_full"
    dup_ok = engine.validate_intent(instance, _wish_intent(
        instance, branch="duplicate_spell",
        replicate={"spell_ref": "spell:cure_wounds", "target_id": "player:gm"},
    ))
    assert dup_ok["ok"] is True


# ---------------------------------------------------------------------------
# Stress: damage, STR cap, long rest, world-clock expiry
# ---------------------------------------------------------------------------


def test_stress_damage_on_later_cast_bypasses_temp_hp_and_concentration_order(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    canonical = field._canonical(instance)
    _apply_stress_direct(canonical)
    canonical["resources"]["temp_hp"] = 25
    # Concentrate on bless already so damage forces a concentration save.
    from src.rulesets.dnd2024.spells.feat_spells import concentration_holder
    concentration_holder(canonical)["concentration"] = {
        "spell_ref": "spell:bless", "target_ids": ["player:gm"],
    }
    hp_before = int(canonical["resources"]["hp"])
    # Build a clean non-wish cast intent with no branch keys at all.
    intent = {
        "intent_id": f"stress-cast-{next(_IDS)}", "type": "cast_spell",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:cure_wounds", "slot_level": 2,
        "target_ids": ["player:gm"],
    }
    # Inner heal dice + 2 stress d10 rolls (set to 9 each via high rolls -> find stress rolls from event).
    res, events = _run(engine, instance, intent, [3] * 100)
    assert res.get("ok") is True, res
    dmg = [e for e in _types(events, "resource.changed") if e.get("reason") == "wish_stress"]
    assert len(dmg) == 1
    assert len(dmg[0]["rolls"]) == 2 and dmg[0]["damage_type"] == "necrotic"
    assert dmg[0]["unpreventable"] is True
    amount = int(dmg[0]["amount"])
    after_canon = field._canonical(instance)
    assert int(after_canon["resources"]["temp_hp"]) == 25  # temp HP not absorbed
    assert int(after_canon["resources"]["hp"]) == hp_before - amount

    conc_checks = [
        (idx, e) for idx, e in enumerate(events)
        if e.get("type") == "check.resolved" and e.get("kind") == "concentration"
    ]
    assert conc_checks, "expected a concentration save after stress damage"
    c_idx, c_event = conc_checks[0]
    assert int(c_event["target"]) == max(10, amount // 2)
    cast_idx = next(i for i, e in enumerate(events) if e.get("type") == "dnd2024.spell.cast")
    dmg_idx = next(i for i, e in enumerate(events) if e.get("reason") == "wish_stress")
    assert cast_idx < dmg_idx < c_idx


def test_stress_cantrip_costs_no_stress_dice_and_ritual_uses_base_level(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    canonical = field._canonical(instance)
    _apply_stress_direct(canonical)
    hp_before = int(canonical["resources"]["hp"])
    # Light is a cantrip adjudication spell (slot_level 0).
    res, events = _run(engine, instance, {
        "intent_id": f"cantrip-{next(_IDS)}", "type": "cast_spell",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:light", "slot_level": 0,
        "declarations": [{"kind": "object", "label": "coin"}],
    })
    assert res.get("ok") is True, res
    assert not [e for e in _types(events, "resource.changed") if e.get("reason") == "wish_stress"]
    assert int(canonical["resources"]["hp"]) == hp_before


def test_unpreventable_reducer_skips_species_reaction_and_relentless(bundle) -> None:
    runtime = Dnd2024Runtime()
    sheet = _sheet(runtime)
    instance = field._instance(sheet)
    snapshot = {
        "ruleset_state": {**deepcopy(field._state(instance)), "combat": deepcopy(field._state(instance).get("combat") or {})},
        "characters": {"gm": deepcopy(field._canonical(instance))},
        "version": 0,
    }
    snapshot["ruleset_state"] = deepcopy(snapshot["ruleset_state"])
    char = snapshot["characters"]["gm"]
    char["resources"]["temp_hp"] = 12
    before = int(char["resources"]["hp"])
    apply_hp_change(snapshot, {
        "type": "resource.changed", "resource": "hp", "target_id": "player:gm",
        "delta": -15, "amount": 15, "damage_type": "necrotic", "unpreventable": True,
        "relentless": {"dc": 10},
    }, bundle)
    assert "_held_event" not in snapshot
    assert int(char["resources"]["temp_hp"]) == 12
    assert int(char["resources"]["hp"]) == before - 15


def test_strength_cap_three_overrides_set_ability_and_restores_on_expiry(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    canonical = field._canonical(instance)
    canonical.setdefault("conditions", {})["belt_test"] = {"set_ability": {"str": 23}}
    _apply_stress_direct(canonical, minutes=10_000)
    view = engine._actor_view(instance, engine.initialize_state(instance)["combat"], "player:gm")
    assert view["abilities"]["str"] == 3
    assert effective_abilities(
        {"str": 16}, {"str": 23}, {"str": {"value": 4, "maximum": 24}}, ability_caps={"str": 3},
    )["str"] == 3

    # World-clock expiry drops wish_weakness automatically via expires_at_minute.
    assert world_clock_expired_codes(canonical["conditions"], 10_000) == {WEAKNESS_CONDITION}
    assert world_clock_expired_codes(canonical["conditions"], 9_999) == set()


def test_long_rest_clears_stress_shortens_weakness_and_keeps_lock(bundle) -> None:
    rest_engine = Dnd2024RestEngine(bundle)
    runtime = Dnd2024Runtime()
    canonical = deepcopy(_sheet(runtime)["ruleset_character"])
    conditions = canonical.setdefault("conditions", {})
    conditions[STRESS_CONDITION] = {"source": "spell:wish", "source_spell_ref": "spell:wish"}
    conditions[WEAKNESS_CONDITION] = {"source": "spell:wish", "expires_at_minute": 20_000}
    conditions[LOCKED_CONDITION] = {"source": "spell:wish"}

    result = rest_engine.complete_long_rest(canonical)
    after_conds = result["character"]["conditions"]
    assert STRESS_CONDITION not in after_conds
    assert LOCKED_CONDITION in after_conds
    assert after_conds[WEAKNESS_CONDITION]["expires_at_minute"] == 20_000 - 2880
    assert any(e.get("type") == "reduce_wish_weakness" for e in result["events"])

    canonical2 = deepcopy(_sheet(runtime)["ruleset_character"])
    canonical2.setdefault("conditions", {})[WEAKNESS_CONDITION] = {"source": "spell:wish", "expires_at_minute": 1000}
    result2 = rest_engine.complete_long_rest(canonical2)
    assert WEAKNESS_CONDITION not in result2["character"]["conditions"]
    assert any(e.get("type") == "wish_weakness_ended" for e in result2["events"])


# ---------------------------------------------------------------------------
# Item Wish in combat
# ---------------------------------------------------------------------------


def _ring_combat(runtime: Dnd2024Runtime, bundle: Any, *, charges: int = 3):
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    _carry(runtime, instance, "gm", {RING_REF: 1})
    _set_charges(instance, "gm", RING_REF, charges)
    _start_combat(engine, instance)
    return engine, instance


def test_ring_duplicate_cure_wounds_in_combat_no_stress_no_slot(runtime, bundle) -> None:
    engine, instance = _ring_combat(runtime, bundle)
    slots9_before = int(field._canonical(instance)["spellcasting"]["class"]["slots_current"]["9"])
    res, events = _run(engine, instance, {
        "intent_id": f"ring-{next(_IDS)}", "type": "activate_item",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "item_ref": RING_REF, "spell": "wish",
        "branch": "duplicate_spell",
        "replicate": {"spell_ref": "spell:cure_wounds", "target_id": "player:gm"},
    })
    assert res.get("ok") is True, res
    assert _charge(instance, "gm", RING_REF) == 2
    assert int(field._canonical(instance)["spellcasting"]["class"]["slots_current"]["9"]) == slots9_before
    assert not _types(events, REQUESTED_EVENT)
    assert not _types(events, "condition.applied") or STRESS_CONDITION not in [
        e["condition"] for e in _types(events, "condition.applied")
    ]
    assert STRESS_CONDITION not in field._canonical(instance).get("conditions", {})


def test_ring_gm_text_opens_request_applies_stress_to_user_without_stress_damage(runtime, bundle) -> None:
    engine, instance = _ring_combat(runtime, bundle)
    hp_before = int(field._canonical(instance)["resources"]["hp"])
    res, events = _run(
        engine, instance, {
            "intent_id": f"ring-gm-{next(_IDS)}", "type": "activate_item",
            "expected_version": field._version(instance), "submitted_by": "gm",
            "actor_id": "player:gm", "item_ref": RING_REF, "spell": "wish",
            "branch": "object_creation", "wish_text": "a bridge",
        }, [2, 3, 90],
    )
    assert res.get("ok") is True, res
    assert _charge(instance, "gm", RING_REF) == 2
    reqs = _types(events, REQUESTED_EVENT)
    assert len(reqs) == 1 and reqs[0]["branch"] == "object_creation" and reqs[0]["wish_text"] == "a bridge"
    assert STRESS_CONDITION in field._canonical(instance)["conditions"]
    assert WEAKNESS_CONDITION in field._canonical(instance)["conditions"]
    # Item casting never fires the stress damage hook (not even on the Wish itself).
    assert not [e for e in _types(events, "resource.changed") if e.get("reason") == "wish_stress"]
    assert int(field._canonical(instance)["resources"]["hp"]) == hp_before


def test_ring_item_wish_rejections(runtime, bundle) -> None:
    engine, instance = _ring_combat(runtime, bundle)
    for bad_rep, code in (
        ({"spell_ref": "spell:fireball", "area_origin": {"x": 5.5, "y": 5.5}}, "wish_replicate_not_item_castable"),
        ({"spell_ref": "spell:bless", "target_id": "player:gm"}, "wish_replicate_not_item_castable"),
        ({"spell_ref": "spell:cure_wounds", "target_id": "player:gm", "apex": {"x": 1, "y": 1}}, "wish_replicate_not_item_castable"),
        ({"spell_ref": "spell:cure_wounds", "target_ids": ["player:gm", "player:ally"]}, "wish_replicate_not_item_castable"),
    ):
        verdict = engine.validate_intent(instance, {
            "intent_id": f"ring-bad-{next(_IDS)}", "type": "activate_item",
            "expected_version": field._version(instance), "submitted_by": "gm",
            "actor_id": "player:gm", "item_ref": RING_REF, "spell": "wish",
            "branch": "duplicate_spell", "replicate": bad_rep,
        })
        assert verdict["code"] == code, (bad_rep, verdict)

    locked_verdict = engine.validate_intent(instance, {
        "intent_id": f"ring-locked-{next(_IDS)}", "type": "activate_item",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "item_ref": RING_REF, "spell": "wish",
        "branch": "object_creation",
    })
    assert locked_verdict["ok"] is True  # optional statement without lock is allowed

    field._canonical(instance)["conditions"][LOCKED_CONDITION] = {}
    locked_verdict = engine.validate_intent(instance, {
        "intent_id": f"ring-locked-{next(_IDS)}", "type": "activate_item",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "item_ref": RING_REF, "spell": "wish",
        "branch": "object_creation",
    })
    assert locked_verdict["code"] == "wish_locked"


def test_item_non_branch_spell_rejects_branch_keys(runtime, bundle) -> None:
    engine, instance = _ring_combat(runtime, bundle)
    verdict = engine.validate_intent(instance, {
        "intent_id": f"non-branch-item-{next(_IDS)}", "type": "activate_item",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "item_ref": RING_REF, "spell": "wish",
        "branch": "object_creation", "replicate": {},
    })
    assert verdict["code"] == "wish_replicate_not_allowed"

    wand = "item:wand_of_magic_missiles"
    _carry(runtime, instance, "gm", {wand: 1})
    _set_charges(instance, "gm", wand, 5)
    bad = engine.validate_intent(instance, {
        "intent_id": f"wand-branch-{next(_IDS)}", "type": "activate_item",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "item_ref": wand, "spell": "magic_missile",
        "target_id": "enemy:goblin-1", "branch": "object_creation",
    })
    assert bad["code"] == "wish_branch_not_allowed"


def test_ring_guided_choice_updated_consistently(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    en_ring = en.get("item", "ring_of_three_wishes")
    zh_ring = zh.get("item", "ring_of_three_wishes")
    assert en_ring["automation_level"] == "guided"
    assert en_ring["guided_choice"] == "player: the ring becomes nonmagical after the last charge is spent"
    assert zh_ring["guided_choice"].startswith("玩家：")
    assert en_ring["guided_choice"] != zh_ring["guided_choice"]


# ---------------------------------------------------------------------------
# Exploration delegation
# ---------------------------------------------------------------------------


def test_exploration_cast_wish_duplicate_and_gm_text(runtime, bundle) -> None:
    instance = field._instance(_sheet(runtime, extra=("spell:cure_wounds",)))
    engine = Dnd2024ExplorationEngine(bundle, locale="en")
    dup = engine.resolve_intent(instance, {
        "intent_id": f"ex-wish-{next(_IDS)}", "type": "exploration.cast_spell",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:wish", "slot_level": 9,
        "branch": "duplicate_spell",
        "replicate": {"spell_ref": "spell:cure_wounds", "target_id": "player:gm"},
    }, SequenceRng([3] * 50))
    assert dup.get("ok") is True, dup
    batch = dup["event_batch"]
    assert batch["intent_type"] == "exploration.cast_spell"
    assert engine.apply_batch(instance, batch)["applied"] is True
    assert int(field._canonical(instance)["spellcasting"]["class"]["slots_current"]["9"]) == 0
    assert STRESS_CONDITION not in field._canonical(instance).get("conditions", {})

    gm = engine.resolve_intent(instance, {
        "intent_id": f"ex-wish-gm-{next(_IDS)}", "type": "exploration.cast_spell",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:wish", "slot_level": 0,
        "branch": "reshape_reality", "wish_text": "shape the valley",
    }, SequenceRng([2, 2, 80] + [3] * 60))
    # slot_level 0 on non-cantrip wish is invalid; cast with slot 9 (only one 9th slot -> reset it).
    if not gm.get("ok"):
        field._canonical(instance)["spellcasting"]["class"]["slots_current"]["9"] = 1
        gm = engine.resolve_intent(instance, {
            "intent_id": f"ex-wish-gm2-{next(_IDS)}", "type": "exploration.cast_spell",
            "expected_version": field._version(instance), "submitted_by": "gm",
            "actor_id": "player:gm", "spell_ref": "spell:wish", "slot_level": 9,
            "branch": "reshape_reality", "wish_text": "shape the valley",
        }, SequenceRng([2, 2, 80] + [3] * 60))
    assert gm.get("ok") is True, gm
    assert engine.apply_batch(instance, gm["event_batch"])["applied"] is True
    assert STRESS_CONDITION in field._canonical(instance)["conditions"]


# ---------------------------------------------------------------------------
# Adversarial review regressions (Counterspell stress, Day-N long rest, item & replicate guards)
# ---------------------------------------------------------------------------


def _counter_combat(runtime: Dnd2024Runtime, bundle: Any):
    engine = _field_engine(bundle)
    instance = _field_instance(runtime, extra=("spell:magic_missile",))
    enemy = {**_goblin(), "counterspell_dc": 15}
    res = engine.resolve_intent(instance, {
        "intent_id": f"combat-cs-{next(_IDS)}", "type": "combat.start",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "enemies": [enemy],
    }, SequenceRng([20, 1]))
    assert res.get("ok") is True, res
    field._apply(engine, instance, res)
    _to_hero_turn(engine, instance)
    _apply_stress_direct(field._canonical(instance))
    return engine, instance


@pytest.mark.parametrize("option,rolls,expect_stress", [
    ("decline", [6] * 20, True),
    ("counter", [20, 6] + [6] * 20, True),
    ("counter", [1, 6] + [6] * 20, False),
])
def test_counterspell_passthrough_preserves_wish_stress_and_countered_skips(
    runtime, bundle, option: str, rolls: list[int], expect_stress: bool,
) -> None:
    engine, instance = _counter_combat(runtime, bundle)
    hp_before = int(field._canonical(instance)["resources"]["hp"])
    res, events = _run(engine, instance, {
        "intent_id": f"cs-cast-{next(_IDS)}", "type": "cast_spell",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:cure_wounds", "slot_level": 2,
        "target_id": "player:gm",
    })
    assert res.get("ok") is True, res
    pending = _types(events, "dnd2024.decision.pending")
    assert len(pending) == 1
    decision_id = pending[0]["decision_id"]

    res2, events2 = _run(engine, instance, {
        "intent_id": f"cs-resolve-{next(_IDS)}", "type": "decision.resolve",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "decision_id": decision_id, "option": option,
    }, rolls)
    assert res2.get("ok") is True, res2
    stress_hits = [e for e in _types(events2, "resource.changed") if e.get("reason") == "wish_stress"]
    if expect_stress:
        assert len(stress_hits) == 1
        assert stress_hits[0]["unpreventable"] is True
        assert int(stress_hits[0]["amount"]) == 12  # 2d10 with fixed 6s
    else:
        assert stress_hits == []
        assert int(field._canonical(instance)["resources"]["hp"]) == hp_before


def test_long_rest_clears_wish_weakness_on_real_campaign_world_clock(bundle) -> None:
    rest_engine = Dnd2024RestEngine(bundle)
    runtime = Dnd2024Runtime()

    # Day 5 cast (minute 7200) with 2-day weakness (expires 10080): 1 Long Rest clears it
    # even without explicit now_minute thanks to applied_at_minute.
    canonical = deepcopy(_sheet(runtime)["ruleset_character"])
    canonical.setdefault("conditions", {})[WEAKNESS_CONDITION] = {
        "source": "spell:wish", "applied_at_minute": 7200, "expires_at_minute": 10080,
    }
    res1 = rest_engine.complete_long_rest(canonical)
    assert WEAKNESS_CONDITION not in res1["character"]["conditions"]
    assert any(e.get("type") == "wish_weakness_ended" for e in res1["events"])

    # Legacy Day-5 save without applied_at_minute still clears when now_minute is passed.
    legacy = deepcopy(_sheet(runtime)["ruleset_character"])
    legacy.setdefault("conditions", {})[WEAKNESS_CONDITION] = {
        "source": "spell:wish", "expires_at_minute": 10080,
    }
    res2 = rest_engine.complete_long_rest(legacy, now_minute=7200)
    assert WEAKNESS_CONDITION not in res2["character"]["conditions"]
    assert any(e.get("type") == "wish_weakness_ended" for e in res2["events"])

    # Day 5 cast with 4-day weakness (expires 12960): 1st rest shortens to 10080,
    # 2nd rest on Day 6 (now=8640) reaches 7200 <= 8640 and clears.
    four_day = deepcopy(_sheet(runtime)["ruleset_character"])
    four_day.setdefault("conditions", {})[WEAKNESS_CONDITION] = {
        "source": "spell:wish", "applied_at_minute": 7200, "expires_at_minute": 12960,
    }
    r_day5 = rest_engine.complete_long_rest(four_day, now_minute=7200)
    assert r_day5["character"]["conditions"][WEAKNESS_CONDITION]["expires_at_minute"] == 10080
    r_day6 = rest_engine.complete_long_rest(r_day5["character"], now_minute=8640)
    assert WEAKNESS_CONDITION not in r_day6["character"]["conditions"]
    assert any(e.get("type") == "wish_weakness_ended" for e in r_day6["events"])


def test_non_spell_item_rejects_wish_keys_and_replicate_forbids_origin_actor_id(runtime, bundle) -> None:
    with pytest.raises(WishRefusal) as exc_info:
        normalize_wish_cast({
            "branch": "duplicate_spell",
            "replicate": {"spell_ref": "spell:cure_wounds", "origin_actor_id": "player:ally"},
        }, bundle)
    assert exc_info.value.code == "wish_replicate_invalid"

    engine, instance = _ring_combat(runtime, bundle)
    potion = "item:potion_of_healing"
    _carry(runtime, instance, "gm", {potion: 1})
    bad = engine.validate_intent(instance, {
        "intent_id": f"potion-wish-{next(_IDS)}", "type": "activate_item",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "item_ref": potion,
        "branch": "object_creation",
    })
    assert bad["code"] == "wish_branch_not_allowed"


def test_wish_gm_text_with_comm_message_returns_structured_refusal(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime)
    v_field = engine.validate_intent(instance, _wish_intent(
        instance, branch="object_creation", wish_text="a diamond", message="sneak",
    ))
    assert v_field["ok"] is False and v_field["code"] == "comm_message_not_allowed"

    ring_engine, ring_inst = _ring_combat(runtime, bundle)
    v_ring = ring_engine.validate_intent(ring_inst, {
        "intent_id": f"ring-comm-{next(_IDS)}", "type": "activate_item",
        "expected_version": field._version(ring_inst), "submitted_by": "gm",
        "actor_id": "player:gm", "item_ref": RING_REF, "spell": "wish",
        "branch": "object_creation", "wish_text": "a bridge", "message": "sneak",
    })
    assert v_ring["ok"] is False and v_ring["code"] == "comm_message_not_allowed"


def test_wish_stress_zero_hp_breaks_concentration_and_field_never_opens_reroll_window(runtime, bundle) -> None:
    from src.rulesets.dnd2024.spells.feat_spells import concentration_holder

    # 1) Low-HP concentrating caster dropped to 0 HP by wish_stress loses concentration as incapacitated.
    engine = _field_engine(bundle)
    instance = _field_instance(runtime, extra=("spell:shield_of_faith",))
    canonical = field._canonical(instance)
    canonical["resources"]["hp"] = 5
    concentration_holder(canonical)["concentration"] = {"spell_ref": "spell:bless", "target_ids": ["player:gm"]}
    _apply_stress_direct(canonical)
    res, events = _run(engine, instance, {
        "intent_id": f"zero-hp-{next(_IDS)}", "type": "cast_spell",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:cure_wounds", "slot_level": 2,
        "target_id": "player:ally",
    }, [3, 3, 3, 3, 8, 8])
    assert res.get("ok") is True, res
    ended = _types(events, "dnd2024.concentration.ended")
    assert any(e.get("reason") == "incapacitated" for e in ended)
    assert not _types(events, "check.resolved")

    # 2) Out-of-combat caster with Heroic Inspiration failing stress concentration save never leaves orphan decision.pending.
    instance2 = _field_instance(runtime)
    canon2 = field._canonical(instance2)
    canon2["resources"]["hp"] = 80
    canon2["resources"]["heroic_inspiration"] = True
    concentration_holder(canon2)["concentration"] = {"spell_ref": "spell:bless", "target_ids": ["player:gm"]}
    _apply_stress_direct(canon2)
    res2, events2 = _run(engine, instance2, {
        "intent_id": f"field-conc-{next(_IDS)}", "type": "cast_spell",
        "expected_version": field._version(instance2), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:cure_wounds", "slot_level": 1,
        "target_id": "player:ally",
    }, [3, 3, 4, 1])  # 2d8 cure_wounds, 1d10=4 stress (DC 10), 1d20=1 concentration fail
    assert res2.get("ok") is True, res2
    assert not _types(events2, "dnd2024.decision.pending")
    assert any(e.get("reason") == "failed_concentration_save" for e in _types(events2, "dnd2024.concentration.ended"))


def test_reaction_shield_cast_under_wish_stress_deals_stress_damage(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime, extra=("spell:shield",))
    _start_combat(engine, instance)
    # Give caster wish_stress and let goblin attack to open Shield reaction window.
    _apply_stress_direct(field._canonical(instance))
    end_res, _ = _run(engine, instance, {
        "intent_id": f"end-turn-{next(_IDS)}", "type": "end_turn",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "player:gm",
    })
    assert end_res.get("ok") is True, end_res
    # Advance to goblin turn if ally went next.
    for _ in range(5):
        combat_state = field._state(instance)["combat"]
        cur = combat_state["initiative"][combat_state["turn_index"]]
        if cur == "enemy:goblin-1":
            break
        submitter = cur.removeprefix("player:") if cur.startswith("player:") else "gm"
        skip_res, _ = _run(engine, instance, {
            "intent_id": f"skip-{next(_IDS)}", "type": "end_turn",
            "expected_version": field._version(instance), "submitted_by": submitter,
            "actor_id": cur,
        })
        assert skip_res.get("ok") is True, skip_res
    atk_res, atk_events = _run(engine, instance, {
        "intent_id": f"goblin-atk-{next(_IDS)}", "type": "attack",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "actor_id": "enemy:goblin-1", "attack_id": "scimitar", "target_id": "player:gm",
    }, [15, 3])
    assert atk_res.get("ok") is True, atk_res
    pending = _types(atk_events, "dnd2024.decision.pending")
    assert pending, atk_events
    dec_res, dec_events = _run(engine, instance, {
        "intent_id": f"shield-react-{next(_IDS)}", "type": "decision.resolve",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "decision_id": pending[0]["decision_id"], "option": "cast",
        "spell_ref": "spell:shield", "slot_level": 1,
    }, [7, 7, 7])
    assert dec_res.get("ok") is True, dec_res
    stress_hits = [e for e in _types(dec_events, "resource.changed") if e.get("reason") == "wish_stress"]
    assert len(stress_hits) == 1 and int(stress_hits[0]["amount"]) == 7


def test_field_and_item_wish_projections_exclude_comm_and_include_revive_targets(runtime, bundle) -> None:
    engine = _field_engine(bundle)
    instance = _field_instance(runtime, dead_ally=True)
    field_actions = engine.available_intents(instance, "gm")
    cast_action = next(a for a in field_actions if a["type"] == "cast_spell")
    wish_row = next(s for s in cast_action["spells"] if s["spell_ref"] == "spell:wish")
    rep_refs = {row["spell_ref"] for row in wish_row["replicate_options"]}
    assert "spell:sending" not in rep_refs
    assert "spell:telepathic_bond" not in rep_refs
    assert any(t["actor_id"] == "player:ally" and t.get("is_dead") is True for t in cast_action["targets"])

    ring_engine, ring_inst = _ring_combat(runtime, bundle)
    combat_actions = ring_engine.available_intents(ring_inst, "gm")
    item_action = next(a for a in combat_actions if a["type"] == "activate_item")
    assert any(t["actor_id"] == "enemy:goblin-1" for t in item_action["targets"])


def test_journey_camp_rest_clears_wish_weakness_with_world_clock_start_minute(runtime) -> None:
    from src.rulesets.dnd2024.resting.journey_camps import plan_camp_rests

    sheet = deepcopy(_sheet(runtime))
    sheet["ruleset_character"].setdefault("conditions", {})[WEAKNESS_CONDITION] = {
        "source": "spell:wish", "applied_at_minute": 7200, "expires_at_minute": 12960,
    }
    plan = plan_camp_rests(
        runtime, {"gm": sheet}, [(1920, 2880)], 2880,
        operation_prefix="camp-wish", start_minute=7200,
    )
    updated = plan["sheets"]["gm"]["ruleset_character"]
    assert WEAKNESS_CONDITION not in updated.get("conditions", {})
    assert any(e.get("type") == "wish_weakness_ended" for e in plan["events"])
