"""S0-SP revive: death clock, revive window, Gentle Repose (remains freeze).

Gentle Repose's headline effect is that time spent under it does not count
against the revival time limit.  These tests pin the whole chain: a death
records ``died_at`` on the ``dead`` condition, ``gentle_repose`` freezes the
remains object for 10 days (protects it from becoming undead and pauses the
window), and ``revivify`` enforces its 1-minute window against the effective
dead span in both combat and the field engine.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.effect_items import (
    normalize_spell_effect,
    validate_effect_item,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.scene_objects import (
    PAUSED_MINUTES,
    PRESERVED_SINCE,
    PRESERVED_UNTIL,
)
from src.rulesets.dnd2024.combat.spell_shapes import (
    SPELL_MODE_SHAPES,
    Resolution,
    Side,
    shape_of,
)
from src.rulesets.dnd2024.combat.revive_window import (
    DEAD_TOO_LONG_ERROR,
    DEATH_TIME_UNKNOWN_ERROR,
    effective_dead_minutes,
)
from src.rulesets.events import stable_batch_id

from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng

from tests.rulesets.test_dnd2024_revivify import (
    NoRollRng,
    catalog_bundle,
    cast_intent,
    new_combat,
    resolve,
    set_turn,
    validate,
)

BUNDLE = Dnd2024Runtime().load_bundle("en")

PLAYER = "player:gm"
ALLY = "player:ally"
ENEMY = "enemy:goblin-1"
REMAINS = "remains:player:ally"
BONES = "remains:test:bones"


# --- helpers ---------------------------------------------------------------


def _clock(instance, absolute_minute: int) -> None:
    minute = int(absolute_minute)
    instance.world_state = {
        "clock": {"day": minute // 1440 + 1, "minute": minute % 1440},
    }


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _combat(instance) -> dict:
    return _state(instance)["combat"]


def _canonical(instance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _objects(instance) -> dict:
    return _combat(instance).get("scene_objects") or {}


def _prepared(instance) -> None:
    magic = _canonical(instance)["spellcasting"]["class"]
    refs = magic.setdefault("prepared_spell_refs", [])
    for ref in ("spell:gentle_repose", "spell:animate_dead"):
        if ref not in refs:
            refs.append(ref)


def _inject(engine, instance, events: list[dict]) -> list[dict]:
    version = int(_state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:revive",
    }
    result = engine.apply_batch(instance, batch)
    assert result["applied"] is True
    return result["event_batch"]["events"]


def _inject_remains(
    engine, instance, object_id: str = REMAINS, *, position: int = 0,
    kind: str = "remains.corpse", size: str = "medium",
    provenance: str = "defeated:player:ally", creature_type: str = "humanoid",
    state: str = "available", consumed_by: str = "", attrs: dict | None = None,
) -> str:
    record = {
        "id": object_id, "kind": kind, "location": {"position": int(position)},
        "size": size, "provenance": provenance,
        "attrs": {"creature_type": creature_type, **(attrs or {})},
        "state": state,
    }
    if consumed_by:
        record["consumed_by"] = consumed_by
    _inject(engine, instance, [{
        "type": "dnd2024.scene_object.created", "object": record,
    }])
    return object_id


def _make_dead(instance, *, died_at: int | None, uid: str = "ally") -> None:
    canonical = _canonical(instance, uid)
    canonical["resources"]["hp"] = 0
    dead: dict = {"source": "death_saves"}
    if died_at is not None:
        dead["died_at"] = int(died_at)
    canonical["conditions"] = {
        "dead": dead,
        "death_saves": {"successes": 0, "failures": 3},
    }


def _cast_raw(
    engine, instance, *, spell: str = "spell:gentle_repose", slot: int = 2,
    targets: list[str] | None = None, rng=None, **payload,
):
    intent = cast_intent(
        targets=[] if targets is None else list(targets),
        slot=slot, spell_ref=spell,
    )
    intent.update(payload)
    version = int(_state(instance).get("version", 0) or 0)
    intent["intent_id"] = f"cast:{spell}:{slot}:{version}:{len(payload)}"
    intent["expected_version"] = version
    return engine.resolve_intent(instance, intent, rng or NoRollRng())


def _cast_ok(engine, instance, **kwargs) -> dict:
    resolved = _cast_raw(engine, instance, **kwargs)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return resolved


def _cast_error(engine, instance, **kwargs) -> str:
    resolved = _cast_raw(engine, instance, **kwargs)
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _events(resolved: dict) -> list[dict]:
    return resolved["event_batch"]["events"]


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event["type"] == kind]


def _preserved_event(events: list[dict]) -> dict:
    rows = _of_type(events, "dnd2024.scene_object.preserved")
    assert len(rows) == 1, events
    return rows[0]


# --- A. declarations and shapes -------------------------------------------


def test_gentle_repose_and_revive_window_are_declared_and_normalized() -> None:
    effects = BUNDLE.get("combat_catalog", "srd_combat_core")["spell_effects"]
    catalog = Dnd2024CombatCatalog.from_bundle(BUNDLE)

    assert catalog.spell_effects["gentle_repose"] == {
        "mode": "preserve", "range_kind": "touch", "range": 5,
        "preserve_minutes": 14400,
    }
    assert catalog.spell_effects["revivify"] == {
        "mode": "revive", "range": 5, "range_kind": "touch",
        "max_dead_minutes": 1,
    }
    assert normalize_spell_effect(effects["gentle_repose"])[1] == [
        {"preserve": {"minutes": 14400}},
    ]
    assert normalize_spell_effect(effects["revivify"])[1] == [
        {"revive": {"max_dead_minutes": 1}},
    ]
    shape = shape_of(effects["gentle_repose"])
    assert shape.resolution is Resolution.AUTOMATIC
    assert shape.side is Side.ALLY
    assert shape.preserve_target is True
    assert "max_dead_minutes" in SPELL_MODE_SHAPES["revive"].keys
    validate_effect_item({"preserve": {"minutes": 14400}}, "gentle_repose")


@pytest.mark.parametrize(
    ("spell", "key", "bad", "message"),
    [
        ("gentle_repose", "preserve_minutes", 0,
         "combat spell preserve_minutes must be a positive integer"),
        ("gentle_repose", "preserve_minutes", -1,
         "combat spell preserve_minutes must be a positive integer"),
        ("gentle_repose", "preserve_minutes", "10",
         "combat spell preserve_minutes must be a positive integer"),
        ("revivify", "max_dead_minutes", 0,
         "combat spell revive max_dead_minutes must be a positive integer"),
        ("revivify", "max_dead_minutes", True,
         "combat spell revive max_dead_minutes must be a positive integer"),
    ],
)
def test_preserve_and_window_declarations_reject_bad_values(
    spell: str, key: str, bad, message: str,
) -> None:
    effects = deepcopy(BUNDLE.get("combat_catalog", "srd_combat_core")["spell_effects"])
    effects[spell][key] = bad
    with pytest.raises(CombatCatalogError, match=message):
        Dnd2024CombatCatalog.from_bundle(
            catalog_bundle(BUNDLE, spell_effects=effects),
        )


def test_preserve_item_requires_positive_minutes() -> None:
    for bad in ({"minutes": 0}, {"minutes": True}, {"minutes": "14400"}, {}):
        with pytest.raises(CombatIntentError):
            validate_effect_item({"preserve": bad}, "gentle_repose")


# --- B. death clock --------------------------------------------------------


def test_damage_death_stamps_died_at_and_creates_remains() -> None:
    engine, instance = new_combat()
    _clock(instance, 600)
    canonical = _canonical(instance, "ally")
    canonical["resources"]["hp"] = 0
    canonical["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "death_saves": {"successes": 0, "failures": 2},
    }
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": ALLY,
        "delta": -5, "amount": 5, "damage_type": "necrotic",
        "critical": False, "rolls": [], "source_actor_id": PLAYER,
    }])

    dead = _canonical(instance, "ally")["conditions"]["dead"]
    assert dead == {"source": "damage_at_zero_hp", "died_at": 600}
    assert REMAINS in _objects(instance)
    assert _objects(instance)[REMAINS]["kind"] == "remains.corpse"


def test_death_save_death_stamps_died_at() -> None:
    engine, instance = new_combat()
    _clock(instance, 720)
    _inject(engine, instance, [{
        "type": "dnd2024.death_save.resolved", "actor_id": ALLY,
        "roll": 1, "successes": 0, "failures": 3,
        "stable": False, "dead": True, "hp": 0,
    }])
    dead = _canonical(instance, "ally")["conditions"]["dead"]
    assert dead == {"source": "death_saves", "died_at": 720}


def test_condition_applied_death_stamps_died_at_once() -> None:
    engine, instance = new_combat()
    _clock(instance, 800)
    canonical = _canonical(instance, "ally")
    canonical["conditions"] = {}
    canonical["resources"]["hp"] = 1
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY, "condition": "dead",
    }])
    dead = _canonical(instance, "ally")["conditions"]["dead"]
    assert dead.get("died_at") == 800
    # 再次施加不覆盖首次死亡时刻。
    _clock(instance, 900)
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY, "condition": "dead",
    }])
    assert _canonical(instance, "ally")["conditions"]["dead"]["died_at"] == 800


# --- C. Gentle Repose cast and validation ---------------------------------


def test_gentle_repose_preserves_an_available_remains() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 100)
    _inject_remains(engine, instance, REMAINS, position=0)
    set_turn(engine, instance, PLAYER)
    slot_before = _canonical(instance)["spellcasting"]["class"]["slots_current"]["2"]

    resolved = _cast_ok(
        engine, instance, spell="spell:gentle_repose", slot=2,
        preserve_remains=REMAINS,
    )

    event = _preserved_event(_events(resolved))
    assert event == {
        "type": "dnd2024.scene_object.preserved", "object_id": REMAINS,
        "preserved_since": 100, "preserved_until": 100 + 14400,
        "paused_minutes": 0,
    }
    attrs = _objects(instance)[REMAINS]["attrs"]
    assert attrs[PRESERVED_SINCE] == 100
    assert attrs[PRESERVED_UNTIL] == 14500
    assert attrs[PAUSED_MINUTES] == 0
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["2"] == slot_before - 1
    assert _combat(instance)["economy"]["action"] == 0


def test_gentle_repose_accepts_bones_too() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 50)
    _inject_remains(
        engine, instance, BONES, position=0, kind="remains.bones",
        provenance="authored",
    )
    set_turn(engine, instance, PLAYER)
    resolved = _cast_ok(
        engine, instance, spell="spell:gentle_repose", slot=2,
        preserve_remains=BONES,
    )
    assert _preserved_event(_events(resolved))["object_id"] == BONES


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({}, "a preserve cast needs one remains object id"),
        ({"preserve_remains": ""}, "a preserve cast needs one remains object id"),
        ({"preserve_remains": 5}, "a preserve cast needs one remains object id"),
        ({"preserve_remains": "remains:missing"},
         "unknown scene object: 'remains:missing'"),
    ],
)
def test_gentle_repose_rejects_missing_or_unknown_target(
    payload: dict, message: str,
) -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 100)
    set_turn(engine, instance, PLAYER)
    error = _cast_error(
        engine, instance, spell="spell:gentle_repose", slot=2, **payload,
    )
    assert error == message


def test_gentle_repose_rejects_consumed_and_out_of_range_remains() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 100)
    _inject_remains(
        engine, instance, "remains:test:used", position=0,
        provenance="authored", state="consumed", consumed_by="summon:x",
    )
    _inject_remains(
        engine, instance, "remains:test:far", position=30,
        provenance="authored",
    )
    set_turn(engine, instance, PLAYER)
    assert _cast_error(
        engine, instance, spell="spell:gentle_repose", slot=2,
        preserve_remains="remains:test:used",
    ) == "that remains was already used"
    assert _cast_error(
        engine, instance, spell="spell:gentle_repose", slot=2,
        preserve_remains="remains:test:far",
    ) == "that remains is out of this spell's range"


def test_preserve_payload_is_refused_on_other_spells() -> None:
    engine, instance = new_combat()
    # Keep the death inside Revivify's window so the payload check is what fails.
    _clock(instance, 0)
    error = _cast_error(
        engine, instance, spell="spell:revivify", slot=3, targets=[ALLY],
        preserve_remains=REMAINS,
    )
    assert error == "this spell does not preserve remains"


# --- D. pause arithmetic: extend, settle, renew ---------------------------


def test_gentle_repose_extends_while_active_and_settles_after_expiry() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 100)
    _inject_remains(engine, instance, REMAINS, position=0)

    set_turn(engine, instance, PLAYER)
    _cast_ok(engine, instance, spell="spell:gentle_repose", slot=2,
             preserve_remains=REMAINS)
    assert _objects(instance)[REMAINS]["attrs"][PRESERVED_UNTIL] == 14500

    # 仍在保护期内重施：只延长截止，起点与暂停数不变。
    _clock(instance, 500)
    set_turn(engine, instance, PLAYER)
    _cast_ok(engine, instance, spell="spell:gentle_repose", slot=2,
             preserve_remains=REMAINS)
    attrs = _objects(instance)[REMAINS]["attrs"]
    assert attrs[PRESERVED_SINCE] == 100
    assert attrs[PRESERVED_UNTIL] == 500 + 14400
    assert attrs[PAUSED_MINUTES] == 0

    # 过期后重施：旧段完整重叠并入 paused_minutes，再起新段。
    _clock(instance, 20000)
    set_turn(engine, instance, PLAYER)
    _cast_ok(engine, instance, spell="spell:gentle_repose", slot=2,
             preserve_remains=REMAINS)
    attrs = _objects(instance)[REMAINS]["attrs"]
    assert attrs[PRESERVED_SINCE] == 20000
    assert attrs[PRESERVED_UNTIL] == 20000 + 14400
    assert attrs[PAUSED_MINUTES] == (500 + 14400) - 100


def test_effective_dead_minutes_subtracts_paused_intervals() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 100)
    _inject_remains(engine, instance, REMAINS, position=0)
    set_turn(engine, instance, PLAYER)
    _cast_ok(engine, instance, spell="spell:gentle_repose", slot=2,
             preserve_remains=REMAINS)
    dead = {"source": "death_saves", "died_at": 100}
    # 保护到 14500；此刻钟面 500 → 有效死亡时长仍是 0。
    assert effective_dead_minutes(
        dead, combat=_combat(instance), actor_id=ALLY, now_minute=500,
    ) == 0
    # 保护过期后 2 分钟 → 有效死亡时长 2。
    assert effective_dead_minutes(
        dead, combat=_combat(instance), actor_id=ALLY, now_minute=14502,
    ) == 2


# --- E. revive window end-to-end ------------------------------------------


def test_revivify_rejects_a_target_dead_for_more_than_one_minute() -> None:
    engine, instance = new_combat()
    _clock(instance, 102)
    _make_dead(instance, died_at=100)
    result = validate(
        engine, instance,
        **cast_intent(targets=[ALLY], slot=3, spell_ref="spell:revivify"),
    )
    assert result["ok"] is False
    assert result["error"] == DEAD_TOO_LONG_ERROR


def test_gentle_repose_pauses_the_revivify_window() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 100)
    _make_dead(instance, died_at=100)
    _inject_remains(engine, instance, REMAINS, position=0)
    set_turn(engine, instance, PLAYER)
    _cast_ok(engine, instance, spell="spell:gentle_repose", slot=2,
             preserve_remains=REMAINS)

    # 五个多小时后，若没有防腐早已超窗；保护期内暂停计时。
    _clock(instance, 500)
    set_turn(engine, instance, PLAYER)
    resolved = _cast_ok(
        engine, instance, spell="spell:revivify", slot=3, targets=[ALLY],
    )
    revived = _of_type(_events(resolved), "dnd2024.character.revived")
    assert len(revived) == 1 and revived[0]["actor_id"] == ALLY
    assert "dead" not in _canonical(instance, "ally")["conditions"]
    assert REMAINS not in _objects(instance)


def test_expired_gentle_repose_no_longer_pauses_the_revivify_window() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 100)
    _make_dead(instance, died_at=100)
    _inject_remains(engine, instance, REMAINS, position=0)
    set_turn(engine, instance, PLAYER)
    _cast_ok(engine, instance, spell="spell:gentle_repose", slot=2,
             preserve_remains=REMAINS)

    # 保护在 14500 到期；到 14502 时有效死亡时长 = 2 分钟 > 1。
    _clock(instance, 14502)
    set_turn(engine, instance, PLAYER)
    result = validate(
        engine, instance,
        **cast_intent(targets=[ALLY], slot=3, spell_ref="spell:revivify"),
    )
    assert result["ok"] is False
    assert result["error"] == DEAD_TOO_LONG_ERROR


def test_revivify_refuses_legacy_dead_without_died_at() -> None:
    engine, instance = new_combat()
    _clock(instance, 100000)  # 很久之后，旧状态没有 died_at → 未知，不再放行
    _canonical(instance, "ally")["conditions"]["dead"].pop("died_at", None)
    assert "died_at" not in _canonical(instance, "ally")["conditions"]["dead"]
    result = validate(
        engine, instance,
        **cast_intent(targets=[ALLY], slot=3, spell_ref="spell:revivify"),
    )
    assert result["ok"] is False
    assert result["error"] == DEATH_TIME_UNKNOWN_ERROR


def test_field_revivify_enforces_the_same_window() -> None:
    from tests.rulesets.test_dnd2024_exploration_revive import (
        _instance as explore_instance,
        ally_of as explore_ally,
        cast as explore_cast,
    )

    _, instance, engine = explore_instance(slots={"3": 1})
    instance.world_state = {"clock": {"day": 1, "minute": 100}}
    explore_ally(instance)["conditions"]["dead"]["died_at"] = 98
    resolved = explore_cast(engine, instance, "spell:revivify", 3, [ALLY])
    assert resolved["ok"] is False
    assert resolved["error"] == DEAD_TOO_LONG_ERROR

    _, ok_instance, ok_engine = explore_instance(slots={"3": 1})
    ok_instance.world_state = {"clock": {"day": 1, "minute": 100}}
    explore_ally(ok_instance)["conditions"]["dead"]["died_at"] = 99
    resolved = explore_cast(ok_engine, ok_instance, "spell:revivify", 3, [ALLY])
    assert resolved["ok"] is True, resolved


# --- F. protection from becoming undead -----------------------------------


def test_protected_remains_cannot_be_animated_until_the_spell_expires() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    _clock(instance, 100)
    _inject_remains(engine, instance, BONES, position=0, kind="remains.bones",
                    provenance="authored")
    set_turn(engine, instance, PLAYER)
    _cast_ok(engine, instance, spell="spell:gentle_repose", slot=2,
             preserve_remains=BONES)

    set_turn(engine, instance, PLAYER)
    error = _cast_error(
        engine, instance, spell="spell:animate_dead", slot=3,
        targets=[PLAYER], summon_remains=[BONES],
    )
    assert error == "protected remains cannot become undead"

    # 10 天保护到期后可以正常造亡灵，且保护对象随后被消耗。
    _clock(instance, 100 + 14400 + 1)
    set_turn(engine, instance, PLAYER)
    _canonical(instance)["spellcasting"]["class"]["slots_current"]["3"] = 1
    resolved = _cast_ok(
        engine, instance, spell="spell:animate_dead", slot=3,
        targets=[PLAYER], summon_remains=[BONES],
        rng=SequenceRng([10, 10, 10, 10]),
    )
    assert _of_type(_events(resolved), "dnd2024.summon.created")
    assert _objects(instance)[BONES]["state"] == "consumed"
    set_turn(engine, instance, PLAYER)
    assert _cast_error(
        engine, instance, spell="spell:gentle_repose", slot=2,
        preserve_remains=BONES,
    ) == "that remains was already used"


# --- G. projection ---------------------------------------------------------


def test_available_spells_project_gentle_repose_as_a_preserve_row() -> None:
    engine, instance = new_combat()
    _prepared(instance)
    actor = engine._actor_view(instance, _combat(instance), PLAYER)
    rows = engine._available_spells(
        instance, actor, engine._fresh_economy(actor),
    )
    row = next(item for item in rows if item["spell_ref"] == "spell:gentle_repose")
    assert row["mode"] == "preserve"
    assert row["target_side"] == "ally"
    assert row["range"] == 5
    assert row["level"] == 2
