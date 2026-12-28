"""Communication links (OPEN-S3): ``sending`` messages and ``telepathic_bond``.

The engine records delivery state and the judgement hooks; the content stays
player-authored text.  A PC recipient reads a short message in their own panel
and may reply once or block the sender for eight hours; a non-PC recipient is
played by the GM.  A telepathic bond links up to eight willing creatures for an
hour: player members message each other directly over any distance on the same
plane, and the GM closes the link if a member leaves that plane.

State is kept under ``ruleset_state["comms"]``::

    {
      "messages": {id: message},
      "links": {id: link},
      "blocks": {"<blocker>|<blocked>": {"blocker": ..., "blocked": ...,
                                        "until_minute": int}},
      "planes": [target key, ...],
    }

A ``sending`` message is ``{id, channel: "sending", spell_ref, sender,
sender_name, target_label, target_actor, target_name, status, text, at_minute,
block_minutes, answered, reply}`` with ``status`` one of ``delivered``,
``awaiting_gm``, ``blocked`` or ``failed_cross_plane``.  A bond message is
``{id, channel: "bond", link_id, sender, sender_name, text, at_minute}`` and a
link is ``{id, spell_ref, caster, members, member_names, others,
created_minute, expires_at_minute, active, ended_reason}``.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from ..combat.primitives import CombatIntentError
from ..spells.adjudications import comm_part

COMM_INTENT_TYPES = frozenset({
    "comm.reply", "comm.block", "comm.message", "comm.link.close",
    "comm.plane.set",
})
SENDING_EVENT = "dnd2024.comm.sending"
LINK_EVENT = "dnd2024.comm.link"
LINK_MESSAGE_EVENT = "dnd2024.comm.link_message"
REPLY_EVENT = "dnd2024.comm.reply"
BLOCKED_EVENT = "dnd2024.comm.blocked"
LINK_CLOSED_EVENT = "dnd2024.comm.link_closed"
PLANE_MARKED_EVENT = "dnd2024.comm.plane_marked"
COMM_EVENT_TYPES = frozenset({
    SENDING_EVENT, LINK_EVENT, LINK_MESSAGE_EVENT, REPLY_EVENT,
    BLOCKED_EVENT, LINK_CLOSED_EVENT, PLANE_MARKED_EVENT,
})
SENDING_DELIVERED = "delivered"
SENDING_AWAITING_GM = "awaiting_gm"
SENDING_BLOCKED = "blocked"
SENDING_FAILED_PLANE = "failed_cross_plane"
MAX_TEXT = 500
DEFAULT_BLOCK_MINUTES = 480

_INTENT_FIELDS: dict[str, frozenset[str]] = {
    "comm.reply": frozenset({
        "type", "intent_id", "expected_version", "submitted_by", "actor_id",
        "message_id", "text", "cross_plane",
    }),
    "comm.block": frozenset({
        "type", "intent_id", "expected_version", "submitted_by", "actor_id",
        "message_id",
    }),
    "comm.message": frozenset({
        "type", "intent_id", "expected_version", "submitted_by", "actor_id",
        "link_id", "text",
    }),
    "comm.link.close": frozenset({
        "type", "intent_id", "expected_version", "submitted_by", "actor_id",
        "link_id", "reason",
    }),
    "comm.plane.set": frozenset({
        "type", "intent_id", "expected_version", "submitted_by", "actor_id",
        "target", "cross_plane",
    }),
}


class CommRefusal(Exception):
    """A refused communication intent; ``code`` is a stable snake_case code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _empty_comms() -> dict[str, Any]:
    return {"messages": {}, "links": {}, "blocks": {}, "planes": []}


def _comms(state: Any, *, create: bool = False) -> dict[str, Any]:
    if not isinstance(state, dict):
        return _empty_comms()
    raw = state.get("comms")
    if not isinstance(raw, dict):
        if not create:
            return _empty_comms()
        raw = _empty_comms()
        state["comms"] = raw
    for key, empty in (("messages", {}), ("links", {}), ("blocks", {}), ("planes", [])):
        if not isinstance(raw.get(key), type(empty)):
            if not create:
                raw = dict(raw)
                raw[key] = empty
            else:
                raw[key] = empty
    return raw


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _player_name(instance: Any, uid: str) -> str:
    players = getattr(instance, "players", None) or {}
    player = players.get(uid) if isinstance(players, Mapping) else None
    name = player.get("character_name") if isinstance(player, Mapping) else None
    return name.strip() if isinstance(name, str) and name.strip() else str(uid)


def _actor_name(instance: Any, actor_id: str) -> str:
    text = str(actor_id or "")
    if text.startswith("player:"):
        return _player_name(instance, text.removeprefix("player:"))
    return text


def resolve_player_target(instance: Any, label: str) -> str:
    """``player:<uid>`` when ``label`` names exactly one seated player."""

    text = _text(label)
    if not text:
        return ""
    players = getattr(instance, "players", None) or {}
    lowered = text.casefold()
    matches: list[str] = []
    for raw_uid, player in players.items():
        uid = str(raw_uid)
        names = {uid.casefold(), f"player:{uid}".casefold()}
        name = player.get("character_name") if isinstance(player, Mapping) else None
        if isinstance(name, str) and name.strip():
            names.add(name.strip().casefold())
        if lowered in names:
            matches.append(f"player:{uid}")
    return matches[0] if len(matches) == 1 else ""


def _declared_player(instance: Any, declaration: Mapping[str, Any]) -> str:
    anchor = _text(declaration.get("anchor"))
    if anchor.startswith("player:"):
        uid = anchor.removeprefix("player:")
        players = getattr(instance, "players", None) or {}
        return anchor if uid in players else ""
    return resolve_player_target(instance, _text(declaration.get("label")))


def _plane_key(target: str) -> str:
    """Canonical key of a cross-plane mark: actor ids stay, labels get a tag."""

    text = _text(target)
    prefix, _, rest = text.partition(":")
    if prefix in {"player", "companion", "enemy"} and rest.strip():
        return text
    return f"label:{text.casefold()}"


def _sending_plane_key(target_actor: str, label: str) -> str:
    return target_actor or _plane_key(label)


def _block_key(blocker: str, blocked: str) -> str:
    return f"{blocker}|{blocked}"


def _collapse(text: str) -> str:
    return " ".join(text.split())


# ---------------------------------------------------------------------------
# cast validation and settlement
# ---------------------------------------------------------------------------


def validate_comm_cast(
    entry: Mapping[str, Any], intent: Mapping[str, Any],
) -> None:
    """Validate the communication-specific part of a cast intent."""

    comm = comm_part(entry)
    raw_message = intent.get("message")
    if comm is None:
        if raw_message not in (None, ""):
            raise CommRefusal(
                "comm_message_not_allowed",
                "only communication spells accept a message",
            )
        return
    channel = str(comm.get("channel") or "")
    if channel == "sending":
        if not isinstance(raw_message, str) or not raw_message.strip():
            raise CommRefusal("comm_message_required", "sending requires a message")
        if len(raw_message.strip()) > MAX_TEXT:
            raise CommRefusal(
                "comm_message_too_long",
                f"message must be at most {MAX_TEXT} characters",
            )
        return
    if raw_message not in (None, ""):
        raise CommRefusal(
            "comm_message_not_allowed",
            "only sending takes a message; bond casts link the declared creatures",
        )


def comm_cast_events(
    instance: Any, state: Mapping[str, Any], intent: Mapping[str, Any], *,
    actor_id: str, spell_ref: str, entry: Mapping[str, Any],
    declarations: list[Mapping[str, Any]], adjudication_id: str, at_minute: int,
    rng: Any, duration_minutes: int | None = None,
) -> list[dict[str, Any]]:
    """The communication record events a comm_link cast leaves behind."""

    comm = comm_part(entry) or {}
    channel = str(comm.get("channel") or "")
    comms = _comms(state)
    if channel == "sending":
        declaration = declarations[0] if declarations else {}
        label = _text(declaration.get("label"))
        target_actor = _declared_player(instance, declaration)
        text = _text(intent.get("message"))
        status = SENDING_AWAITING_GM if not target_actor else SENDING_DELIVERED
        if target_actor:
            block = (comms.get("blocks") or {}).get(
                _block_key(target_actor, actor_id)
            )
            if (
                isinstance(block, Mapping)
                and int(block.get("until_minute") or 0) > int(at_minute)
            ):
                status = SENDING_BLOCKED
        if status in {SENDING_DELIVERED, SENDING_AWAITING_GM}:
            key = _sending_plane_key(target_actor, label)
            planes = comms.get("planes") or ()
            if key in planes:
                if rng is None:
                    raise CombatIntentError(
                        "cross-plane delivery needs a random source"
                    )
                if int(rng.randint(1, 20)) == 1:
                    status = SENDING_FAILED_PLANE
        return [{
            "type": SENDING_EVENT,
            "message_id": f"cm_{adjudication_id}",
            "spell_ref": spell_ref,
            "sender": actor_id,
            "sender_name": _actor_name(instance, actor_id),
            "target_label": label,
            "target_actor": target_actor,
            "target_name": _actor_name(instance, target_actor) if target_actor else label,
            "status": status,
            "text": text,
            "at_minute": int(at_minute),
            "block_minutes": int(comm.get("block_minutes") or DEFAULT_BLOCK_MINUTES),
        }]
    if channel == "bond":
        if duration_minutes is None:
            raise CombatIntentError("telepathic bond has no world-clock duration")
        minutes = int(duration_minutes)
        members: list[str] = []
        member_names: dict[str, str] = {}
        others: list[str] = []
        for declaration in declarations:
            label = _text(declaration.get("label"))
            target = _declared_player(instance, declaration)
            if target:
                if target not in members:
                    members.append(target)
                    member_names[target] = _actor_name(instance, target)
            elif label and label not in others:
                others.append(label)
        return [{
            "type": LINK_EVENT,
            "link_id": f"lk_{adjudication_id}",
            "spell_ref": spell_ref,
            "caster": actor_id,
            "members": members,
            "member_names": member_names,
            "others": others,
            "created_minute": int(at_minute),
            "expires_at_minute": int(at_minute) + int(minutes),
        }]
    raise CombatIntentError("communication part has no channel")


# ---------------------------------------------------------------------------
# follow-up intents: reply / block / link message / close / plane marks
# ---------------------------------------------------------------------------


def _validate_envelope(instance: Any, state: Mapping[str, Any], intent: Any) -> str:
    if not isinstance(intent, Mapping):
        raise CommRefusal("INVALID_INTENT", "intent must be an object")
    intent_type = str(intent.get("type") or "")
    if intent_type not in COMM_INTENT_TYPES:
        raise CommRefusal("INVALID_INTENT", "not a communication intent")
    extra = sorted(str(key) for key in intent if key not in _INTENT_FIELDS[intent_type])
    if extra:
        raise CommRefusal("INVALID_INTENT", f"unknown fields: {', '.join(extra)}")
    intent_id = str(intent.get("intent_id") or "").strip()
    if not intent_id or len(intent_id) > 120:
        raise CommRefusal(
            "INVALID_INTENT", "intent_id is required and must be at most 120 characters"
        )
    expected = intent.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int):
        raise CommRefusal("INVALID_INTENT", "expected_version must be an integer")
    current = int((state or {}).get("version", 0) or 0)
    if expected != current:
        raise CommRefusal(
            "INVALID_INTENT", f"state version conflict: expected {expected}, current {current}"
        )
    return intent_type


def _gm_uid(instance: Any) -> str:
    return str(getattr(instance, "gm_uid", "") or "")


def _is_gm(instance: Any, intent: Mapping[str, Any]) -> bool:
    gm = _gm_uid(instance)
    return bool(gm) and str(intent.get("submitted_by") or "") == gm


def _own_player(instance: Any, intent: Mapping[str, Any]) -> str:
    actor_id = str(intent.get("actor_id") or "")
    players = getattr(instance, "players", None) or {}
    if not actor_id.startswith("player:"):
        raise CommRefusal("comm_player_only", "a player character must submit this")
    uid = actor_id.removeprefix("player:")
    if uid not in players:
        raise CommRefusal("comm_actor_unknown", "actor does not exist")
    if str(intent.get("submitted_by") or "") != uid:
        raise CommRefusal("comm_not_owner", "a player can only act for their own character")
    return actor_id


def _reply_text(intent: Mapping[str, Any], *, required: bool) -> str:
    raw = intent.get("text")
    if raw is None:
        text = ""
    elif not isinstance(raw, str):
        raise CommRefusal("INVALID_INTENT", "text must be a string")
    else:
        text = raw.strip()
    if required and not text:
        raise CommRefusal("comm_text_required", "a reply needs some text")
    if len(text) > MAX_TEXT:
        raise CommRefusal(
            "comm_text_too_long", f"text must be at most {MAX_TEXT} characters"
        )
    return text


def _cross_plane_flag(intent: Mapping[str, Any]) -> bool:
    raw = intent.get("cross_plane")
    if raw is None:
        return False
    if not isinstance(raw, bool):
        raise CommRefusal("INVALID_INTENT", "cross_plane must be a boolean")
    return raw


def validate_comm_intent(
    instance: Any, state: Mapping[str, Any], intent: Any,
) -> dict[str, Any]:
    """Validate one follow-up communication intent; return its normalized action."""

    intent_type = _validate_envelope(instance, state, intent)
    comms = _comms(state)
    messages = comms.get("messages") or {}
    links = comms.get("links") or {}
    if intent_type == "comm.reply":
        message_id = _text(intent.get("message_id"))
        message = messages.get(message_id)
        if not message_id or not isinstance(message, Mapping):
            raise CommRefusal("comm_message_missing", "message does not exist")
        if str(message.get("channel") or "") != "sending":
            raise CommRefusal("comm_message_missing", "only a sending message takes a reply")
        if message.get("answered"):
            raise CommRefusal("comm_reply_closed", "this message is already answered")
        status = str(message.get("status") or "")
        cross_plane = _cross_plane_flag(intent)
        if status == SENDING_AWAITING_GM:
            if not _is_gm(instance, intent):
                raise CommRefusal("comm_gm_only", "only the GM can play this target")
            text = _reply_text(intent, required=False)
            return {
                "type": intent_type, "message_id": message_id, "text": text,
                "cross_plane": cross_plane,
            }
        if status != SENDING_DELIVERED:
            raise CommRefusal("comm_not_delivered", "this message was not delivered")
        target_actor = _text(message.get("target_actor"))
        if target_actor:
            if cross_plane:
                raise CommRefusal(
                    "INVALID_INTENT", "cross_plane only applies to a GM delivery judgement"
                )
            actor_id = _own_player(instance, intent)
            if actor_id != target_actor:
                raise CommRefusal("comm_not_recipient", "only the recipient can reply")
            text = _reply_text(intent, required=True)
            return {
                "type": intent_type, "message_id": message_id, "text": text,
                "cross_plane": False,
            }
        if not _is_gm(instance, intent):
            raise CommRefusal("comm_gm_only", "only the GM can reply for a non-player target")
        if cross_plane:
            raise CommRefusal(
                "INVALID_INTENT", "cross_plane only applies before delivery is confirmed"
            )
        text = _reply_text(intent, required=False)
        return {
            "type": intent_type, "message_id": message_id, "text": text,
            "cross_plane": False,
        }
    if intent_type == "comm.block":
        actor_id = _own_player(instance, intent)
        message_id = _text(intent.get("message_id"))
        message = messages.get(message_id)
        if not message_id or not isinstance(message, Mapping):
            raise CommRefusal("comm_message_missing", "message does not exist")
        if str(message.get("channel") or "") != "sending":
            raise CommRefusal("comm_message_missing", "only a sending message can be blocked")
        if str(message.get("status") or "") != SENDING_DELIVERED:
            raise CommRefusal("comm_not_delivered", "this message was not delivered")
        if _text(message.get("target_actor")) != actor_id:
            raise CommRefusal("comm_not_recipient", "only the recipient can block the sender")
        return {"type": intent_type, "message_id": message_id, "actor_id": actor_id}
    if intent_type == "comm.message":
        actor_id = _own_player(instance, intent)
        link_id = _text(intent.get("link_id"))
        link = links.get(link_id)
        if not link_id or not isinstance(link, Mapping):
            raise CommRefusal("comm_link_missing", "telepathic link does not exist")
        if not link.get("active"):
            raise CommRefusal("comm_link_closed", "this telepathic link has closed")
        expires = link.get("expires_at_minute")
        if (
            isinstance(expires, int) and not isinstance(expires, bool)
            and _intent_minute(instance) >= expires
        ):
            raise CommRefusal("comm_link_closed", "this telepathic link has expired")
        members = [str(item) for item in (link.get("members") or [])]
        if actor_id not in members:
            raise CommRefusal("comm_not_member", "only a link member can send over it")
        text = _reply_text(intent, required=True)
        return {"type": intent_type, "link_id": link_id, "actor_id": actor_id, "text": text}
    if intent_type == "comm.link.close":
        if not _is_gm(instance, intent):
            raise CommRefusal("comm_gm_only", "only the GM can close a telepathic link")
        link_id = _text(intent.get("link_id"))
        link = links.get(link_id)
        if not link_id or not isinstance(link, Mapping):
            raise CommRefusal("comm_link_missing", "telepathic link does not exist")
        if not link.get("active"):
            raise CommRefusal("comm_link_closed", "this telepathic link has closed")
        reason = _text(intent.get("reason")) or "gm"
        if len(reason) > 80:
            raise CommRefusal("INVALID_INTENT", "reason must be at most 80 characters")
        return {"type": intent_type, "link_id": link_id, "reason": reason}
    # comm.plane.set
    if not _is_gm(instance, intent):
        raise CommRefusal("comm_gm_only", "only the GM can judge planes")
    target = _text(intent.get("target"))
    if not target or len(target) > 120:
        raise CommRefusal("INVALID_INTENT", "target must be 1 to 120 characters")
    cross_plane = intent.get("cross_plane")
    if not isinstance(cross_plane, bool):
        raise CommRefusal("INVALID_INTENT", "cross_plane must be a boolean")
    return {"type": intent_type, "target": target, "key": _plane_key(target),
            "cross_plane": cross_plane}


def _intent_minute(instance: Any) -> int:
    from src.engine.world.contracts import clock_minutes

    try:
        holder = getattr(instance, "world_state", None)
        raw = holder.get("clock") if isinstance(holder, dict) else None
        return int(clock_minutes(raw))
    except Exception:
        return 0


def comm_intent_events(
    instance: Any, state: Mapping[str, Any], intent: Mapping[str, Any], *,
    at_minute: int, rng: Any,
) -> list[dict[str, Any]]:
    """The single event a validated communication follow-up leaves behind."""

    action = validate_comm_intent(instance, state, intent)
    comms = _comms(state)
    intent_type = str(action["type"])
    if intent_type == "comm.reply":
        message = (comms.get("messages") or {}).get(action["message_id"]) or {}
        status = str(message.get("status") or "")
        new_status = status
        if status == SENDING_AWAITING_GM and action["cross_plane"]:
            if rng is None:
                raise CombatIntentError("cross-plane delivery needs a random source")
            new_status = (
                SENDING_FAILED_PLANE if int(rng.randint(1, 20)) == 1
                else SENDING_DELIVERED
            )
        elif status == SENDING_AWAITING_GM:
            new_status = SENDING_DELIVERED
        text = action["text"]
        keep_text = "" if new_status == SENDING_FAILED_PLANE else text
        from_id = str(message.get("target_actor") or "") or "gm"
        return [{
            "type": REPLY_EVENT,
            "message_id": action["message_id"],
            "from": from_id,
            "from_name": str(message.get("target_name") or "GM"),
            "sender": str(message.get("sender") or ""),
            "target_actor": str(message.get("target_actor") or ""),
            "text": keep_text,
            "status": new_status,
            "at_minute": int(at_minute),
        }]
    if intent_type == "comm.block":
        message = (comms.get("messages") or {}).get(action["message_id"]) or {}
        minutes = int(message.get("block_minutes") or DEFAULT_BLOCK_MINUTES)
        actor_id = str(action["actor_id"])
        blocked = str(message.get("sender") or "")
        return [{
            "type": BLOCKED_EVENT,
            "blocker": actor_id,
            "blocked": blocked,
            "until_minute": int(at_minute) + minutes,
            "at_minute": int(at_minute),
        }]
    if intent_type == "comm.message":
        link = (comms.get("links") or {}).get(action["link_id"]) or {}
        link_id = str(action["link_id"])
        count = sum(
            1 for item in (comms.get("messages") or {}).values()
            if isinstance(item, Mapping) and item.get("link_id") == link_id
        )
        return [{
            "type": LINK_MESSAGE_EVENT,
            "message_id": f"bm_{link_id}_{count}",
            "link_id": link_id,
            "sender": str(action["actor_id"]),
            "sender_name": _actor_name(instance, str(action["actor_id"])),
            "text": action["text"],
            "at_minute": int(at_minute),
            "members": [str(item) for item in (link.get("members") or [])],
        }]
    if intent_type == "comm.link.close":
        link = (comms.get("links") or {}).get(action["link_id"]) or {}
        return [{
            "type": LINK_CLOSED_EVENT,
            "link_id": str(action["link_id"]),
            "reason": action["reason"],
            "caster": str(link.get("caster") or ""),
            "at_minute": int(at_minute),
            "members": [str(item) for item in (link.get("members") or [])],
        }]
    return [{
        "type": PLANE_MARKED_EVENT,
        "key": action["key"],
        "cross_plane": action["cross_plane"],
        "target": action["target"],
        "at_minute": int(at_minute),
    }]


# ---------------------------------------------------------------------------
# expiry
# ---------------------------------------------------------------------------


def comm_expiry_events(state: Mapping[str, Any], now_minute: int) -> list[dict[str, Any]]:
    """Close links whose world-clock hour has run out."""

    comms = _comms(state)
    events: list[dict[str, Any]] = []
    for link_id, link in (comms.get("links") or {}).items():
        if not isinstance(link, Mapping) or not link.get("active"):
            continue
        expires = link.get("expires_at_minute")
        if (
            isinstance(expires, int) and not isinstance(expires, bool)
            and int(now_minute) >= expires
        ):
            events.append({
                "type": LINK_CLOSED_EVENT,
                "link_id": str(link_id),
                "reason": "expired",
                "caster": str(link.get("caster") or ""),
                "at_minute": int(now_minute),
                "members": [str(item) for item in (link.get("members") or [])],
            })
    return events


# ---------------------------------------------------------------------------
# reducer
# ---------------------------------------------------------------------------


def reduce_comm_event(snapshot: dict[str, Any], event: Mapping[str, Any]) -> bool:
    event_type = str(event.get("type") or "")
    if event_type not in COMM_EVENT_TYPES:
        return False
    state = snapshot.get("ruleset_state")
    if not isinstance(state, dict):
        raise EventBatchError("ruleset_state is not an object")
    comms = _comms(state, create=True)
    messages = comms["messages"]
    links = comms["links"]
    if event_type == SENDING_EVENT:
        message_id = str(event.get("message_id") or "")
        if not message_id:
            raise EventBatchError("comm sending event needs a message_id")
        if message_id in messages:
            return True
        messages[message_id] = {
            "id": message_id,
            "channel": "sending",
            "spell_ref": str(event.get("spell_ref") or ""),
            "sender": str(event.get("sender") or ""),
            "sender_name": str(event.get("sender_name") or ""),
            "target_label": str(event.get("target_label") or ""),
            "target_actor": str(event.get("target_actor") or ""),
            "target_name": str(event.get("target_name") or ""),
            "status": str(event.get("status") or SENDING_AWAITING_GM),
            "text": str(event.get("text") or ""),
            "at_minute": int(event.get("at_minute") or 0),
            "block_minutes": int(event.get("block_minutes") or DEFAULT_BLOCK_MINUTES),
            "answered": False,
            "reply": None,
        }
        return True
    if event_type == LINK_EVENT:
        link_id = str(event.get("link_id") or "")
        if not link_id:
            raise EventBatchError("comm link event needs a link_id")
        if link_id in links:
            return True
        links[link_id] = {
            "id": link_id,
            "spell_ref": str(event.get("spell_ref") or ""),
            "caster": str(event.get("caster") or ""),
            "members": [str(item) for item in (event.get("members") or [])],
            "member_names": deepcopy(dict(event.get("member_names") or {})),
            "others": [str(item) for item in (event.get("others") or [])],
            "created_minute": int(event.get("created_minute") or 0),
            "expires_at_minute": int(event.get("expires_at_minute") or 0),
            "active": True,
            "ended_reason": "",
        }
        return True
    if event_type == LINK_MESSAGE_EVENT:
        message_id = str(event.get("message_id") or "")
        if not message_id:
            raise EventBatchError("comm link message needs a message_id")
        if message_id in messages:
            return True
        messages[message_id] = {
            "id": message_id,
            "channel": "bond",
            "link_id": str(event.get("link_id") or ""),
            "sender": str(event.get("sender") or ""),
            "sender_name": str(event.get("sender_name") or ""),
            "text": str(event.get("text") or ""),
            "at_minute": int(event.get("at_minute") or 0),
        }
        return True
    if event_type == REPLY_EVENT:
        message = messages.get(str(event.get("message_id") or ""))
        if not isinstance(message, dict) or message.get("answered"):
            return True
        message["status"] = str(event.get("status") or message.get("status") or "")
        message["answered"] = True
        text = str(event.get("text") or "")
        message["reply"] = (
            {
                "from": str(event.get("from") or ""),
                "from_name": str(event.get("from_name") or ""),
                "text": text,
                "at_minute": int(event.get("at_minute") or 0),
            }
            if text else None
        )
        return True
    if event_type == BLOCKED_EVENT:
        blocker = str(event.get("blocker") or "")
        blocked = str(event.get("blocked") or "")
        if not blocker or not blocked:
            raise EventBatchError("comm blocked event needs both actors")
        blocks = comms["blocks"]
        blocks[_block_key(blocker, blocked)] = {
            "blocker": blocker,
            "blocked": blocked,
            "until_minute": int(event.get("until_minute") or 0),
        }
        return True
    if event_type == LINK_CLOSED_EVENT:
        link = links.get(str(event.get("link_id") or ""))
        if not isinstance(link, dict):
            return True
        if not link.get("active"):
            return True
        link["active"] = False
        link["ended_reason"] = str(event.get("reason") or "gm")
        return True
    # PLANE_MARKED_EVENT
    key = str(event.get("key") or "")
    if not key:
        raise EventBatchError("comm plane event needs a key")
    planes = [str(item) for item in comms["planes"] if str(item) != key]
    if event.get("cross_plane"):
        planes.append(key)
    comms["planes"] = sorted(planes)
    return True


# ---------------------------------------------------------------------------
# viewer projection
# ---------------------------------------------------------------------------


def _viewer_actor(viewer_id: str) -> str:
    value = str(viewer_id or "")
    if value.startswith(("player:", "companion:")):
        return value
    return f"player:{value.removeprefix('player:')}"


def _sending_visible(message: Mapping[str, Any], viewer: str) -> bool:
    return bool(viewer) and (
        viewer == str(message.get("sender") or "")
        or (
            viewer == str(message.get("target_actor") or "")
            and message.get("status") == SENDING_DELIVERED
        )
    )


def public_comm_event(
    event: Mapping[str, Any], *, viewer_id: str = "", viewer_is_gm: bool = False,
) -> dict[str, Any] | None:
    """One event as a non-GM viewer may see it; ``None`` drops it entirely."""

    event_type = str(event.get("type") or "")
    if event_type not in COMM_EVENT_TYPES or viewer_is_gm:
        return dict(event)
    viewer = _viewer_actor(viewer_id)
    if not viewer:
        return None
    if event_type == SENDING_EVENT:
        return dict(event) if _sending_visible(event, viewer) else None
    if event_type == LINK_EVENT:
        members = [str(item) for item in (event.get("members") or [])]
        if viewer in members or viewer == str(event.get("caster") or ""):
            return dict(event)
        return None
    if event_type == LINK_MESSAGE_EVENT:
        members = [str(item) for item in (event.get("members") or [])]
        return dict(event) if viewer in members else None
    if event_type == REPLY_EVENT:
        allowed = {
            str(event.get("sender") or ""),
            str(event.get("target_actor") or ""),
            str(event.get("from") or ""),
        }
        return dict(event) if viewer in allowed else None
    if event_type == BLOCKED_EVENT:
        return dict(event) if viewer == str(event.get("blocker") or "") else None
    if event_type == LINK_CLOSED_EVENT:
        members = [str(item) for item in (event.get("members") or [])]
        caster = str(event.get("caster") or "")
        return dict(event) if viewer in members or viewer == caster else None
    return None


def comms_view(
    state: Mapping[str, Any] | None, *, viewer_id: str = "",
    viewer_is_gm: bool = False, instance: Any = None,
) -> dict[str, Any]:
    """The communication records one viewer may see, with the party picker."""

    comms = _comms(state)
    viewer = _viewer_actor(viewer_id)
    links = {
        str(link_id): link
        for link_id, link in (comms.get("links") or {}).items()
        if isinstance(link, Mapping)
    }
    messages: list[dict[str, Any]] = []
    for message_id, message in (comms.get("messages") or {}).items():
        if not isinstance(message, Mapping):
            continue
        channel = str(message.get("channel") or "")
        if channel == "sending":
            sender = str(message.get("sender") or "")
            target_actor = str(message.get("target_actor") or "")
            if not viewer_is_gm and not _sending_visible(message, viewer):
                continue
            item = {
                "id": str(message.get("id") or message_id),
                "channel": "sending",
                "spell_ref": str(message.get("spell_ref") or ""),
                "sender": sender,
                "sender_name": str(message.get("sender_name") or ""),
                "target_label": str(message.get("target_label") or ""),
                "target_actor": target_actor,
                "target_name": str(message.get("target_name") or ""),
                "status": str(message.get("status") or ""),
                "text": str(message.get("text") or ""),
                "at_minute": int(message.get("at_minute") or 0),
                "answered": bool(message.get("answered")),
                "reply": deepcopy(message.get("reply")),
            }
            if viewer_is_gm and item["status"] == SENDING_AWAITING_GM:
                item["can_judge"] = True
            if viewer == target_actor and item["status"] == SENDING_DELIVERED:
                item["can_reply"] = not item["answered"]
                item["can_block"] = True
            if viewer_is_gm and item["status"] == SENDING_DELIVERED and not target_actor:
                item["can_reply"] = not item["answered"]
            messages.append(item)
        elif channel == "bond":
            link = links.get(str(message.get("link_id") or ""))
            if not viewer_is_gm:
                if not isinstance(link, Mapping):
                    continue
                if viewer not in [str(item) for item in (link.get("members") or [])]:
                    continue
            messages.append({
                "id": str(message.get("id") or message_id),
                "channel": "bond",
                "link_id": str(message.get("link_id") or ""),
                "spell_ref": str(link.get("spell_ref") or "") if isinstance(link, Mapping) else "",
                "sender": str(message.get("sender") or ""),
                "sender_name": str(message.get("sender_name") or ""),
                "text": str(message.get("text") or ""),
                "at_minute": int(message.get("at_minute") or 0),
            })
    projected_links: list[dict[str, Any]] = []
    for link_id, link in links.items():
        members = [str(item) for item in (link.get("members") or [])]
        caster = str(link.get("caster") or "")
        if not viewer_is_gm and viewer not in members and viewer != caster:
            continue
        projected_links.append({
            "id": link_id,
            "spell_ref": str(link.get("spell_ref") or ""),
            "caster": caster,
            "members": members,
            "member_names": deepcopy(dict(link.get("member_names") or {})),
            "others": [str(item) for item in (link.get("others") or [])],
            "created_minute": int(link.get("created_minute") or 0),
            "expires_at_minute": int(link.get("expires_at_minute") or 0),
            "active": bool(link.get("active")),
            "ended_reason": str(link.get("ended_reason") or ""),
            "can_send": bool(link.get("active")) and viewer in members,
        })
    party: list[dict[str, Any]] = []
    players = getattr(instance, "players", None) or {}
    if isinstance(players, Mapping):
        for uid in sorted(str(item) for item in players):
            actor_id = f"player:{uid}"
            party.append({
                "actor_id": actor_id,
                "name": _player_name(instance, uid),
                "self": actor_id == viewer,
            })
    return {
        "messages": messages,
        "links": projected_links,
        "party": party,
        "is_gm": bool(viewer_is_gm),
        **(
            {"planes": [str(item) for item in (comms.get("planes") or [])]}
            if viewer_is_gm else {}
        ),
    }


__all__ = [
    "BLOCKED_EVENT",
    "COMM_EVENT_TYPES",
    "COMM_INTENT_TYPES",
    "CommRefusal",
    "LINK_CLOSED_EVENT",
    "LINK_EVENT",
    "LINK_MESSAGE_EVENT",
    "MAX_TEXT",
    "PLANE_MARKED_EVENT",
    "REPLY_EVENT",
    "SENDING_EVENT",
    "comm_cast_events",
    "comm_expiry_events",
    "comm_intent_events",
    "comms_view",
    "public_comm_event",
    "reduce_comm_event",
    "resolve_player_target",
    "validate_comm_cast",
    "validate_comm_intent",
]
