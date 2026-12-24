"""PR-4: out-of-combat durations, concentration and the shared expiry sweep.

Every assertion goes through the runtime/engine boundary the web layer uses:
a field cast produces one event batch, the service moves the clock in the same
transaction, and a runtime-owned sweep turns elapsed minutes into ordinary
ledger-backed ``condition.removed`` events.  No combat is active in this file.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id
from src.webui.services import ruleset_transactions
from src.engine.world_events import advance_game_time


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    loaded = runtime.load_bundle("en")
    loaded.entities["item"].setdefault(
        "potion_of_healing", deepcopy(field.POTION_DEFINITION),
    )
    # Test-local narrative entry: batch 1 has no one-minute concentration
    # spell, and the field expiry tests use Guidance as that sample.
    loaded.entities.setdefault("spell_narrative", {}).setdefault("guidance", {
        "schema_version": 1, "kind": "spell_narrative", "id": "guidance",
        "source_ref": "srd-5.2.1:p1:guidance", "automation_level": "guided",
        "spell": "guidance", "summary": "test narrative entry",
        "targets": {"kind": "self", "required": False, "max": 1},
        "auto_facts": [],
    })
    return loaded


@pytest.fixture(scope="module")
def sheets(runtime: Dnd2024Runtime, bundle) -> dict[str, dict]:
    return field.sheets.__wrapped__(runtime, bundle)


def _prepared(sheet: dict, spell_ref: str) -> dict:
    copied = deepcopy(sheet)
    block = copied["ruleset_character"]["spellcasting"]["class"]
    prepared = block.setdefault("prepared_spell_refs", [])
    if spell_ref not in prepared:
        prepared.append(spell_ref)
    return copied


def _concentration(instance: Any, uid: str = "gm") -> dict:
    spellcasting = field._canonical(instance, uid).get("spellcasting") or {}
    holder = spellcasting.get("class")
    if not isinstance(holder, dict):
        holder = spellcasting
    return holder.get("concentration") or {}


def _inject(instance: Any, events: list[dict[str, Any]]) -> None:
    """Install a state fact through the same ledger path a real cast uses."""

    version = field._version(instance)
    intent = {
        "intent_id": f"field-inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:field:expiry",
    }
    assert Dnd2024Runtime().apply_event_batch(instance, batch)["applied"] is True


def test_sweep_is_a_noop_before_any_ruleset_state_is_materialised(
    bundle, sheets,
) -> None:
    instance = field._instance(sheets["fighter2"])

    result = Dnd2024Runtime().expire_world_clock(instance)

    assert result["ok"] is True
    assert result["applied"] is False
    assert result["event_batches"] == []


def test_invisibility_gets_a_sixty_minute_deadline(bundle, sheets) -> None:
    engine, instance = field._setup(bundle, _prepared(sheets["wizard5"], "spell:invisibility"))
    now = field._clock(instance)

    resolved = field._resolve(
        engine, instance,
        field._intent(instance, "cast_spell", spell_ref="spell:invisibility",
                      slot_level=2, target_id="self"),
    )
    events = field._apply(engine, instance, resolved)

    applied = field._of_type(events, "condition.applied")
    assert len(applied) == 1
    assert applied[0]["expires_at_minute"] == now + 60
    assert applied[0]["concentration_owner"] == "player:gm"
    conditions = field._canonical(instance).get("conditions") or {}
    assert conditions["invisible"]["expires_at_minute"] == now + 60
    assert _concentration(instance)["expires_at_minute"] == now + 60


def test_guidance_concentration_expires_after_one_minute(bundle, sheets) -> None:
    engine, instance = field._setup(bundle, _prepared(sheets["cleric5"], "spell:guidance"))
    now = field._clock(instance)

    _resolved, events = field._narrative_cast(
        engine, instance, spell_ref="spell:guidance", slot_level=0,
    )

    started = field._of_type(events, "dnd2024.concentration.started")
    assert len(started) == 1
    assert started[0]["expires_at_minute"] == now + 1
    assert _concentration(instance)["spell_ref"] == "spell:guidance"
    assert _concentration(instance)["expires_at_minute"] == now + 1


def test_one_round_fills_one_minute_and_is_swept(bundle, sheets) -> None:
    from src.rulesets.dnd2024.field.expiry import minutes_for_effect

    effect = {"mode": "buff", "condition": "test:buff", "condition_duration": "one_round"}
    spell = {"duration": "1 round"}
    assert minutes_for_effect(effect, spell, 0) == 1

    _engine, instance = field._setup(bundle, sheets["fighter2"])
    now = field._clock(instance)
    _inject(instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "test:buff", "duration": "one_round",
        "source_actor_id": "player:gm", "expires_at_minute": now + 1,
    }])
    assert "test:buff" in (field._canonical(instance).get("conditions") or {})

    advance_game_time(instance, 1)
    runtime = Dnd2024Runtime()
    result = runtime.expire_world_clock(instance)

    assert result["applied"] is True
    batch = result["event_batches"][0]
    removed = field._of_type(batch["events"], "condition.removed")
    assert any(
        item.get("condition") == "test:buff" and item.get("reason") == "duration expired"
        for item in removed
    )
    assert "test:buff" not in (field._canonical(instance).get("conditions") or {})


def test_clock_advance_removes_conditions_without_combat(bundle, sheets) -> None:
    _engine, instance = field._setup(bundle, sheets["fighter2"])
    now = field._clock(instance)
    _inject(instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "test:longstrider", "duration": "1_hour",
        "source_actor_id": "player:gm", "expires_at_minute": now + 2,
    }])
    advance_game_time(instance, 2)
    runtime = Dnd2024Runtime()

    result = runtime.expire_world_clock(instance)
    batch = result["event_batches"][0]

    assert any(
        item.get("condition") == "test:longstrider"
        and item.get("reason") == "duration expired"
        for item in batch["events"]
    )
    assert "test:longstrider" not in (field._canonical(instance).get("conditions") or {})
    field._field_clean(instance)


def test_field_deadline_overrides_a_combat_stamped_one() -> None:
    from src.rulesets.dnd2024.field.expiry import stamp_field_expiry

    events = [{
        "type": "condition.applied", "condition": "test:buff",
        "source_spell_ref": "spell:test",
        "expires_at_minute": 105,  # combat floor, pre-advance clock
    }]

    stamp_field_expiry(
        events, now_minute=110, spell_ref="spell:test",
        spell={"duration": "1 minute"},
        effect={"mode": "buff", "condition": "test:buff"},
        slot_level=0,
    )

    assert events[0]["expires_at_minute"] == 111


def test_a_second_concentration_replaces_the_first(bundle, sheets) -> None:
    engine, instance = field._setup(
        bundle, _prepared(_prepared(sheets["cleric5"], "spell:guidance"),
                          "spell:detect_magic"),
    )
    field._narrative_cast(engine, instance, spell_ref="spell:guidance", slot_level=0)

    _resolved, _reserve_events, record = field._reserve(
        engine, instance, spell_ref="spell:detect_magic", slot_level=1,
    )
    second = field._confirm(engine, instance, record)
    events = field._apply(engine, instance, second)

    ended = field._of_type(events, "dnd2024.concentration.ended")
    assert any(item.get("reason") == "new_concentration_spell" for item in ended)
    assert _concentration(instance)["spell_ref"] == "spell:detect_magic"
    assert _concentration(instance)["expires_at_minute"] == field._clock(instance) + 10


def test_incapacitated_holder_loses_field_concentration(bundle, sheets) -> None:
    engine, instance = field._setup(bundle, sheets["fighter2"])
    _inject(instance, [{
        "type": "dnd2024.concentration.started", "actor_id": "player:gm",
        "spell_ref": "spell:guidance", "target_ids": ["player:gm"],
        "expires_at_minute": field._clock(instance) + 1,
    }, {
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "incapacitated", "source_actor_id": "",
    }])

    runtime = Dnd2024Runtime()
    swept = runtime.expire_world_clock(instance)
    assert swept["ok"] is True
    events = swept["event_batches"][0]["events"]
    ended = field._of_type(events, "dnd2024.concentration.ended")
    assert any(item.get("reason") == "incapacitated" for item in ended)
    assert not _concentration(instance)


@pytest.mark.asyncio
async def test_transaction_sweeps_deadlines_after_it_moves_the_clock(
    bundle, sheets,
) -> None:
    runtime = Dnd2024Runtime()
    sheet = _prepared(sheets["wizard5"], "spell:identify")
    instance = field._instance(sheet)
    now = field._clock(instance)
    _inject(instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "test:one-minute", "duration": "1_minute",
        "source_actor_id": "player:gm", "expires_at_minute": now + 1,
    }])

    reserve = await field._submit_reserve(
        instance, runtime, spell_ref="spell:identify", slot_level=1,
        declarations=[{"kind": "object", "label": "a sealed letter"}],
    )
    assert reserve.ok is True, reserve.error
    outcome = await field._submit_confirm(
        instance, runtime, reserve.result["reservation"],
    )

    assert outcome.ok is True, outcome.error
    assert outcome.result["time_advanced_minutes"] == 1
    batches = outcome.result["world_expiry_batches"]
    assert len(batches) == 1
    removed = field._of_type(batches[0]["events"], "condition.removed")
    assert any(
        item.get("condition") == "test:one-minute"
        and item.get("reason") == "duration expired"
        for item in removed
    )
    assert "test:one-minute" not in (field._canonical(instance).get("conditions") or {})


@pytest.mark.asyncio
async def test_failing_sweep_rolls_back_the_whole_transaction(
    bundle, sheets, monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = Dnd2024Runtime()
    sheet = _prepared(sheets["wizard5"], "spell:identify")
    instance = field._instance(sheet)
    now = field._clock(instance)
    reserve = await field._submit_reserve(
        instance, runtime, spell_ref="spell:identify", slot_level=1,
        declarations=[{"kind": "object", "label": "a sealed letter"}],
    )
    assert reserve.ok is True, reserve.error
    record = reserve.result["reservation"]
    _inject(instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "test:one-minute", "duration": "1_minute",
        "source_actor_id": "player:gm", "expires_at_minute": now + 1,
    }])
    staged_state = deepcopy(field._canonical(instance))

    def _fail(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("sweep is unavailable")

    monkeypatch.setattr(runtime, "expire_world_clock", _fail)
    outcome = await field._submit_confirm(instance, runtime, record)

    assert outcome.ok is False
    assert outcome.committed is False
    assert outcome.error["code"] == "INTENT_REJECTED"
    assert field._clock(instance) == now
    assert field._canonical(instance) == staged_state
