"""OPEN-S3 communication links: ``sending`` and ``telepathic_bond``.

The engine records delivery state and judgement hooks; content stays
player-authored text.  A PC recipient reads a sending message in their own
panel and may reply once or block the sender for 8 hours; a non-PC recipient
is played by the GM (who also judges a cross-plane delivery, 5% failure).  A
telepathic bond links up to eight willing creatures for an hour and lets
player members message each other directly.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spellbook_items as spellbook
from dnd2024_monk_common import SequenceRng
from src.engine.world_state import clock_from_total_minutes
from src.rulesets.dnd2024.combat.visibility import public_event_batch
from src.rulesets.dnd2024.field import communications as comm
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

GM = "gm"
ALLY = "ally"
BOB = "bob"
SENDING = "spell:sending"
BOND = "spell:telepathic_bond"
LIGHT = "spell:light"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    row = deepcopy(spellbook._wizard_sheet(runtime, level=13, prepared=True))
    block = row["ruleset_character"]["spellcasting"]["class"]
    refs = block.setdefault("prepared_spell_refs", [])
    for ref in (SENDING, BOND, LIGHT):
        if ref not in refs:
            refs.append(ref)
    return row


def _party(runtime: Dnd2024Runtime) -> tuple[Dnd2024FieldEngine, Any]:
    instance = field._instance(
        _sheet(runtime), uid=GM,
        others={ALLY: _sheet(runtime), BOB: _sheet(runtime)},
    )
    instance.players[ALLY]["character_name"] = "Ally"
    instance.players[BOB]["character_name"] = "Bob"
    engine = Dnd2024FieldEngine(
        runtime.load_bundle("en"), EncounterAccess.sandbox(),
    )
    return engine, instance


def _intent(instance: Any, intent_type: str, *, actor: str = GM, **fields: Any) -> dict[str, Any]:
    data = field._intent(instance, intent_type, **fields)
    data["actor_id"] = f"player:{actor}"
    data["submitted_by"] = actor
    return data


def _resolve(
    engine: Dnd2024FieldEngine, instance: Any, intent: dict[str, Any],
    *, rolls: list[int] | None = None,
) -> dict[str, Any]:
    return engine.resolve_intent(instance, intent, SequenceRng(list(rolls or [])))


def _submit(
    engine: Dnd2024FieldEngine, instance: Any, intent: dict[str, Any],
    *, rolls: list[int] | None = None,
) -> list[dict[str, Any]]:
    resolved = _resolve(engine, instance, intent, rolls=rolls)
    return field._apply(engine, instance, resolved)


def _cast_sending(
    engine: Dnd2024FieldEngine, instance: Any, *,
    label: str = "Ally", message: str = "Meet me at the old mill tonight.",
    actor: str = GM, rolls: list[int] | None = None,
) -> list[dict[str, Any]]:
    intent = _intent(
        instance, "cast_spell", actor=actor, spell_ref=SENDING, slot_level=3,
        declarations=[{"kind": "creature", "label": label}], message=message,
    )
    return _submit(engine, instance, intent, rolls=rolls)


def _cast_bond(
    engine: Dnd2024FieldEngine, instance: Any, labels: list[str], *,
    actor: str = GM, ritual: bool = False,
) -> list[dict[str, Any]]:
    fields: dict[str, Any] = {
        "spell_ref": BOND,
        "slot_level": 0 if ritual else 5,
        "declarations": [{"kind": "creature", "label": item} for item in labels],
    }
    if ritual:
        fields["ritual"] = True
    return _submit(engine, instance, _intent(instance, "cast_spell", actor=actor, **fields))


def _of_type(events: list[dict[str, Any]], event_type: str) -> list[dict[str, Any]]:
    return [event for event in events if event.get("type") == event_type]


def _comms(instance: Any) -> dict[str, Any]:
    return field._state(instance).get("comms") or {}


def _view(runtime: Dnd2024Runtime, instance: Any, uid: str) -> dict[str, Any]:
    gm = uid == GM
    return runtime.gameplay_view(instance, viewer_id=uid, viewer_is_gm=gm)


# ---------------------------------------------------------------------------
# content
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["blocked", "failed_cross_plane", "awaiting_gm"])
def test_undelivered_communication_is_only_visible_to_sender_and_gm(status: str) -> None:
    from src.rulesets.dnd2024.field.communications import SENDING_EVENT, public_comm_event

    event = {
        "type": SENDING_EVENT, "sender": "player:sender", "target_actor": "player:recipient",
        "status": status,
    }
    assert public_comm_event(event, viewer_id="recipient") is None
    assert public_comm_event(event, viewer_id="sender") == event
    assert public_comm_event(event, viewer_is_gm=True) == event


def test_both_spells_are_communication_entries(bundle) -> None:
    sending = bundle.get("spell_adjudication", "sending")
    bond = bundle.get("spell_adjudication", "telepathic_bond")
    assert comm.comm_part(sending) == {
        "kind": "comm_link", "channel": "sending",
        "max_words": 25, "block_minutes": 480,
    }
    assert comm.comm_part(bond) == {
        "kind": "comm_link", "channel": "bond",
        "max_targets": 8, "duration_from": "catalog",
    }
    assert sending["targets"] == {"kind": "creature", "required": True, "max": 1}
    assert bond["targets"] == {"kind": "creature", "required": True, "max": 8}
    assert len(sending["hint"]) <= 400 and len(bond["hint"]) <= 400


# ---------------------------------------------------------------------------
# sending: direct player delivery, reply, block
# ---------------------------------------------------------------------------


def test_sending_to_a_player_is_delivered_directly(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    events = _cast_sending(engine, instance, label="Ally", message="Meet me at the mill.")

    spent = _of_type(events, "dnd2024.spell.slot_spent")
    assert len(spent) == 1 and spent[0]["slot_level"] == 3
    assert len(_of_type(events, "dnd2024.spell.cast")) == 1
    sending = _of_type(events, "dnd2024.comm.sending")
    assert len(sending) == 1
    record = sending[0]
    assert record["sender"] == "player:gm"
    assert record["target_actor"] == "player:ally"
    assert record["target_label"] == "Ally"
    assert record["status"] == comm.SENDING_DELIVERED
    assert record["text"] == "Meet me at the mill."
    assert record["sender_name"] == "Hero"
    assert record["target_name"] == "Ally"

    stored = _comms(instance)["messages"][record["message_id"]]
    assert stored["status"] == comm.SENDING_DELIVERED
    assert stored["answered"] is False

    ally = _view(runtime, instance, ALLY)["communications"]
    assert [item["id"] for item in ally["messages"]] == [record["message_id"]]
    item = ally["messages"][0]
    assert item["can_reply"] is True and item["can_block"] is True
    party = {p["actor_id"]: p for p in ally["party"]}
    assert {p["name"] for p in ally["party"]} == {"Hero", "Ally", "Bob"}
    assert party["player:ally"]["self"] is True
    assert party["player:gm"]["self"] is False

    bob = _view(runtime, instance, BOB)["communications"]
    assert bob["messages"] == [] and bob["links"] == []

    gm = _view(runtime, instance, GM)["communications"]
    assert [m["id"] for m in gm["messages"]] == [record["message_id"]]
    assert "can_reply" not in gm["messages"][0]


def test_sending_requires_a_message_and_refuses_it_elsewhere(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    missing = _resolve(engine, instance, _intent(
        instance, "cast_spell", spell_ref=SENDING, slot_level=3,
        declarations=[{"kind": "creature", "label": "Ally"}],
    ))
    assert missing["ok"] is False and missing["code"] == "comm_message_required"

    too_long = _resolve(engine, instance, _intent(
        instance, "cast_spell", spell_ref=SENDING, slot_level=3,
        declarations=[{"kind": "creature", "label": "Ally"}], message="x" * 501,
    ))
    assert too_long["ok"] is False and too_long["code"] == "comm_message_too_long"

    light_with_message = _resolve(engine, instance, _intent(
        instance, "cast_spell", spell_ref=LIGHT, slot_level=0,
        declarations=[{"kind": "object", "label": "staff"}], message="hello",
    ))
    assert light_with_message["ok"] is False
    assert light_with_message["code"] == "comm_message_not_allowed"

    bond_with_message = _resolve(engine, instance, _intent(
        instance, "cast_spell", spell_ref=BOND, slot_level=5,
        declarations=[{"kind": "creature", "label": "Ally"}], message="hello",
    ))
    assert bond_with_message["ok"] is False
    assert bond_with_message["code"] == "comm_message_not_allowed"
    # None of the refusals moved state or spent a slot.
    assert _comms(instance).get("messages") in (None, {})
    assert int(
        field._canonical(instance)["spellcasting"]["class"]["slots_current"].get("3", 0)
    ) > 0


def test_recipient_replies_once_and_the_sender_sees_it(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    events = _cast_sending(engine, instance)
    message_id = _of_type(events, "dnd2024.comm.sending")[0]["message_id"]

    wrong = _resolve(engine, instance, _intent(
        instance, "comm.reply", actor=GM, message_id=message_id, text="Hi",
    ))
    assert wrong["ok"] is False and wrong["code"] == "comm_not_recipient"

    reply_events = _submit(engine, instance, _intent(
        instance, "comm.reply", actor=ALLY, message_id=message_id, text="On my way.",
    ))
    reply = _of_type(reply_events, "dnd2024.comm.reply")[0]
    assert reply["from"] == "player:ally"
    assert reply["status"] == comm.SENDING_DELIVERED
    assert reply["text"] == "On my way."

    stored = _comms(instance)["messages"][message_id]
    assert stored["answered"] is True
    assert stored["reply"]["from"] == "player:ally"
    assert stored["reply"]["from_name"] == "Ally"
    sender_view = _view(runtime, instance, GM)["communications"]["messages"][0]
    assert sender_view["reply"]["text"] == "On my way."
    assert sender_view["answered"] is True
    ally_view = _view(runtime, instance, ALLY)["communications"]["messages"][0]
    assert ally_view["can_reply"] is False

    again = _resolve(engine, instance, _intent(
        instance, "comm.reply", actor=ALLY, message_id=message_id, text="One more",
    ))
    assert again["ok"] is False and again["code"] == "comm_reply_closed"


def test_recipient_blocks_the_sender_for_eight_hours(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    events = _cast_sending(engine, instance)
    message_id = _of_type(events, "dnd2024.comm.sending")[0]["message_id"]
    now = int(field._clock(instance))

    blocked = _submit(engine, instance, _intent(
        instance, "comm.block", actor=ALLY, message_id=message_id,
    ))
    block_event = _of_type(blocked, "dnd2024.comm.blocked")[0]
    assert block_event["blocker"] == "player:ally"
    assert block_event["blocked"] == "player:gm"
    assert block_event["until_minute"] == now + 480

    events = _cast_sending(engine, instance, message="Second try.")
    second = _of_type(events, "dnd2024.comm.sending")[0]
    assert second["status"] == comm.SENDING_BLOCKED
    assert _of_type(events, "dnd2024.spell.cast")
    # The blocked sender still paid the slot and sees the failure.
    gm = _view(runtime, instance, GM)["communications"]
    statuses = {item["id"]: item["status"] for item in gm["messages"]}
    assert statuses[second["message_id"]] == comm.SENDING_BLOCKED
    # The recipient is not shown the blocked attempt.
    ally = _view(runtime, instance, ALLY)["communications"]
    assert second["message_id"] not in {item["id"] for item in ally["messages"]}

    # Eight hours later the block has worn off.
    instance.world_state["clock"] = clock_from_total_minutes(now + 480)
    events = _cast_sending(engine, instance, message="Third try.")
    third = _of_type(events, "dnd2024.comm.sending")[0]
    assert third["status"] == comm.SENDING_DELIVERED


# ---------------------------------------------------------------------------
# non-PC targets and the cross-plane judgement
# ---------------------------------------------------------------------------


def test_non_player_target_is_played_by_the_gm(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    events = _cast_sending(engine, instance, label="Archmage", message="We need help.")
    record = _of_type(events, "dnd2024.comm.sending")[0]
    assert record["target_actor"] == ""
    assert record["status"] == comm.SENDING_AWAITING_GM

    ally = _view(runtime, instance, ALLY)["communications"]
    assert record["message_id"] not in {item["id"] for item in ally["messages"]}
    gm = _view(runtime, instance, GM)["communications"]
    item = next(m for m in gm["messages"] if m["id"] == record["message_id"])
    assert item["can_judge"] is True

    not_gm = _resolve(engine, instance, _intent(
        instance, "comm.reply", actor=ALLY, message_id=record["message_id"], text="Hi",
    ))
    assert not_gm["ok"] is False and not_gm["code"] == "comm_gm_only"

    reply_events = _submit(engine, instance, _intent(
        instance, "comm.reply", actor=GM, message_id=record["message_id"],
        text="The Archmage listens.",
    ))
    reply = _of_type(reply_events, "dnd2024.comm.reply")[0]
    assert reply["status"] == comm.SENDING_DELIVERED
    assert reply["from"] == "gm"
    stored = _comms(instance)["messages"][record["message_id"]]
    assert stored["status"] == comm.SENDING_DELIVERED
    assert stored["reply"]["from_name"] == "Archmage"
    assert stored["reply"]["text"] == "The Archmage listens."


def test_gm_plane_mark_drives_the_five_percent_failure(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    not_gm = _resolve(engine, instance, _intent(
        instance, "comm.plane.set", actor=ALLY, target="Archmage", cross_plane=True,
    ))
    assert not_gm["ok"] is False and not_gm["code"] == "comm_gm_only"

    marked = _submit(engine, instance, _intent(
        instance, "comm.plane.set", actor=GM, target="Archmage", cross_plane=True,
    ))
    assert _of_type(marked, "dnd2024.comm.plane_marked")[0]["key"] == "label:archmage"

    lost = _cast_sending(engine, instance, label="Archmage", message="Hello?",
                         rolls=[1])
    record = _of_type(lost, "dnd2024.comm.sending")[0]
    assert record["status"] == comm.SENDING_FAILED_PLANE
    failed_reply = _resolve(engine, instance, _intent(
        instance, "comm.reply", actor=GM, message_id=record["message_id"],
        cross_plane=True,
    ))
    assert failed_reply["ok"] is False and failed_reply["code"] == "comm_not_delivered"

    arrived = _cast_sending(engine, instance, label="Archmage", message="Second try.",
                            rolls=[2])
    assert _of_type(arrived, "dnd2024.comm.sending")[0]["status"] == comm.SENDING_AWAITING_GM

    # A player target can also be marked: the roll happens at cast time.
    pc_engine, pc_instance = _party(runtime)
    _submit(pc_engine, pc_instance, _intent(
        pc_instance, "comm.plane.set", actor=GM, target="player:ally", cross_plane=True,
    ))
    pc_lost = _cast_sending(pc_engine, pc_instance, label="Ally", message="Ping", rolls=[1])
    pc_record = _of_type(pc_lost, "dnd2024.comm.sending")[0]
    assert pc_record["status"] == comm.SENDING_FAILED_PLANE
    ally = _view(runtime, pc_instance, ALLY)["communications"]
    assert pc_record["message_id"] not in {item["id"] for item in ally["messages"]}
    pc_ok = _cast_sending(pc_engine, pc_instance, label="Ally", message="Ping", rolls=[20])
    assert _of_type(pc_ok, "dnd2024.comm.sending")[0]["status"] == comm.SENDING_DELIVERED


def test_gm_can_clear_a_plane_mark(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    _submit(engine, instance, _intent(
        instance, "comm.plane.set", actor=GM, target="Archmage", cross_plane=True,
    ))
    _submit(engine, instance, _intent(
        instance, "comm.plane.set", actor=GM, target="Archmage", cross_plane=False,
    ))
    assert _comms(instance)["planes"] == []
    events = _cast_sending(engine, instance, label="Archmage", message="Hi", rolls=[1])
    assert _of_type(events, "dnd2024.comm.sending")[0]["status"] == comm.SENDING_AWAITING_GM


# ---------------------------------------------------------------------------
# telepathic bond
# ---------------------------------------------------------------------------


def test_bond_links_willing_players_and_members_message_each_other(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    events = _cast_bond(engine, instance, ["Hero", "Ally", "Old Wizard"])
    link_event = _of_type(events, "dnd2024.comm.link")[0]
    assert link_event["caster"] == "player:gm"
    assert link_event["members"] == ["player:gm", "player:ally"]
    assert link_event["member_names"] == {
        "player:gm": "Hero", "player:ally": "Ally",
    }
    assert link_event["others"] == ["Old Wizard"]
    now = int(field._clock(instance))
    assert link_event["expires_at_minute"] == now + 60
    link_id = link_event["link_id"]

    ally = _view(runtime, instance, ALLY)["communications"]
    assert [link["id"] for link in ally["links"]] == [link_id]
    assert ally["links"][0]["can_send"] is True
    bob = _view(runtime, instance, BOB)["communications"]
    assert bob["links"] == []

    not_member = _resolve(engine, instance, _intent(
        instance, "comm.message", actor=BOB, link_id=link_id, text="Sneaky",
    ))
    assert not_member["ok"] is False and not_member["code"] == "comm_not_member"

    blank = _resolve(engine, instance, _intent(
        instance, "comm.message", actor=ALLY, link_id=link_id, text="   ",
    ))
    assert blank["ok"] is False and blank["code"] == "comm_text_required"

    msg_events = _submit(engine, instance, _intent(
        instance, "comm.message", actor=ALLY, link_id=link_id, text="Flanking left.",
    ))
    message = _of_type(msg_events, "dnd2024.comm.link_message")[0]
    assert message["link_id"] == link_id
    assert message["sender"] == "player:ally"
    assert message["text"] == "Flanking left."
    assert message["members"] == ["player:gm", "player:ally"]

    for uid in (GM, ALLY):
        view = _view(runtime, instance, uid)["communications"]
        bond_messages = [m for m in view["messages"] if m["channel"] == "bond"]
        assert [m["text"] for m in bond_messages] == ["Flanking left."]
    bob_msgs = _view(runtime, instance, BOB)["communications"]["messages"]
    assert bob_msgs == []


def test_bond_can_be_cast_as_a_ritual_without_a_slot(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    before = deepcopy(
        field._canonical(instance)["spellcasting"]["class"]["slots_current"]
    )
    events = _cast_bond(engine, instance, ["Hero", "Ally"], ritual=True)
    cast_event = _of_type(events, "dnd2024.spell.cast")[0]
    assert cast_event["ritual"] is True
    assert cast_event["slot_level"] == 0
    after = field._canonical(instance)["spellcasting"]["class"]["slots_current"]
    assert after == before
    assert len(_of_type(events, "dnd2024.comm.link")) == 1


def test_bond_rejects_more_than_eight_targets(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    resolved = _resolve(engine, instance, _intent(
        instance, "cast_spell", spell_ref=BOND, slot_level=5,
        declarations=[
            {"kind": "creature", "label": f"T{i}"} for i in range(9)
        ],
    ))
    assert resolved["ok"] is False
    assert resolved["code"] == "declaration_ref_invalid"


def test_gm_closes_a_bond_or_it_expires(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    link_id = _of_type(
        _cast_bond(engine, instance, ["Hero", "Ally"]), "dnd2024.comm.link",
    )[0]["link_id"]

    not_gm = _resolve(engine, instance, _intent(
        instance, "comm.link.close", actor=ALLY, link_id=link_id,
    ))
    assert not_gm["ok"] is False and not_gm["code"] == "comm_gm_only"

    closed = _submit(engine, instance, _intent(
        instance, "comm.link.close", actor=GM, link_id=link_id, reason="left the plane",
    ))
    event = _of_type(closed, "dnd2024.comm.link_closed")[0]
    assert event["reason"] == "left the plane"
    assert event["members"] == ["player:gm", "player:ally"]
    link = _comms(instance)["links"][link_id]
    assert link["active"] is False and link["ended_reason"] == "left the plane"
    ally_link = _view(runtime, instance, ALLY)["communications"]["links"][0]
    assert ally_link["active"] is False and ally_link["can_send"] is False

    after_close = _resolve(engine, instance, _intent(
        instance, "comm.message", actor=ALLY, link_id=link_id, text="Hello?",
    ))
    assert after_close["ok"] is False and after_close["code"] == "comm_link_closed"

    second = _of_type(
        _cast_bond(engine, instance, ["Hero", "Ally"]), "dnd2024.comm.link",
    )[0]["link_id"]
    state = field._state(instance)
    expires = _comms(instance)["links"][second]["expires_at_minute"]
    expired = comm.comm_expiry_events(state, expires)
    assert [item["link_id"] for item in expired] == [second]
    assert expired[0]["reason"] == "expired"
    assert comm.comm_expiry_events(state, expires - 1) == []


# ---------------------------------------------------------------------------
# intent envelope + privacy
# ---------------------------------------------------------------------------


def test_comm_intents_refuse_unknown_fields_missing_ids_and_stale_versions(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    extra = _resolve(engine, instance, {
        **field._intent(instance, "comm.plane.set"),
        "actor_id": "player:gm", "submitted_by": GM,
        "target": "Archmage", "cross_plane": True, "bogus": 1,
    })
    assert extra["ok"] is False and extra["code"] == "INVALID_INTENT"

    stale = _resolve(engine, instance, {
        **field._intent(instance, "comm.reply"),
        "actor_id": "player:gm", "submitted_by": GM,
        "message_id": "cm_missing", "expected_version": 999,
    })
    assert stale["ok"] is False and stale["code"] == "INVALID_INTENT"

    missing = _resolve(engine, instance, _intent(
        instance, "comm.reply", actor=GM, message_id="cm_missing", text="hi",
    ))
    assert missing["ok"] is False and missing["code"] == "comm_message_missing"

    bad_version = _resolve(engine, instance, _intent(
        instance, "comm.plane.set", actor=GM, target="x", cross_plane="yes",
    ))
    assert bad_version["ok"] is False and bad_version["code"] == "INVALID_INTENT"


def test_other_players_never_receive_comm_events_or_records(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    sending = _cast_sending(engine, instance, label="Ally", message="Secret plan.")
    message_id = _of_type(sending, "dnd2024.comm.sending")[0]["message_id"]
    reply = _submit(engine, instance, _intent(
        instance, "comm.reply", actor=ALLY, message_id=message_id, text="Understood.",
    ))
    bond = _cast_bond(engine, instance, ["Hero", "Ally"])
    link_message = _submit(engine, instance, _intent(
        instance, "comm.message", actor=ALLY,
        link_id=_of_type(bond, "dnd2024.comm.link")[0]["link_id"], text="Link ping.",
    ))
    events = [*sending, *reply, *bond, *link_message]
    batch = {"events": events}

    bob_batch = public_event_batch(batch, viewer_id=BOB, viewer_is_gm=False)
    assert [
        event for event in bob_batch["events"]
        if event["type"].startswith("dnd2024.comm.")
    ] == []
    ally_batch = public_event_batch(batch, viewer_id=ALLY, viewer_is_gm=False)
    bob_view = _view(runtime, instance, BOB)["communications"]
    assert bob_view["messages"] == [] and bob_view["links"] == []
    # The ally sees the message, the bond and the bond ping; not the GM-only
    # internals beyond what is addressed to them.
    assert {"dnd2024.comm.sending", "dnd2024.comm.link", "dnd2024.comm.link_message"} <= {
        event["type"] for event in ally_batch["events"]
    }
    gm_batch = public_event_batch(batch, viewer_id=GM, viewer_is_gm=True)
    assert len(gm_batch["events"]) == len(events)

    plane = comm.public_comm_event({
        "type": "dnd2024.comm.plane_marked", "key": "label:archmage",
        "cross_plane": True,
    }, viewer_id=ALLY, viewer_is_gm=False)
    assert plane is None
    block_event = {
        "type": "dnd2024.comm.blocked", "blocker": "player:ally",
        "blocked": "player:gm", "until_minute": 900,
    }
    assert comm.public_comm_event(block_event, viewer_id=GM, viewer_is_gm=False) is None
    assert comm.public_comm_event(block_event, viewer_id=ALLY, viewer_is_gm=False)


def test_communication_spells_are_not_available_in_combat(runtime, bundle) -> None:
    engine, instance = _party(runtime)
    message_id = _of_type(
        _cast_sending(engine, instance, label="Ally"), "dnd2024.comm.sending",
    )[0]["message_id"]
    start = _resolve(engine, instance, {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": field._version(instance), "submitted_by": GM,
        "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 18, "armor_class": 12,
            "speed": 30, "position": 5, "initiative_modifier": 2,
            "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": [{
                "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
                "damage": "1d6+2", "damage_type": "slashing", "range": 5,
            }],
        }],
    }, rolls=[1, 1, 20, 1, 1, 1])
    assert start["ok"] is True, start
    assert engine.apply_batch(instance, start["event_batch"])["applied"] is True

    refused = _resolve(engine, instance, _intent(
        instance, "cast_spell", spell_ref=SENDING, slot_level=3,
        declarations=[{"kind": "creature", "label": "Ally"}], message="Hi",
    ))
    assert refused["ok"] is False, refused
    assert refused["code"] == "adjudication_target_kind_not_supported_in_combat", refused
    # Follow-up communication intents still settle while combat is active.
    events = _submit(engine, instance, _intent(
        instance, "comm.reply", actor=ALLY, message_id=message_id, text="In combat.",
    ))
    assert _of_type(events, "dnd2024.comm.reply")
