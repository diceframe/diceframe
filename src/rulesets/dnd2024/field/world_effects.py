"""Cross-scene world effect records: casts, GM writes, expiry and views.

Six high-level spells leave a standing world-level mark: planar ally, planar
binding, gate, awaken, imprisonment and sequester.  Those marks outlive a
scene and may target non-player creatures, so they cannot live in
``scenes[*].facts`` or ``target.long_effect``.  This module owns the light
registry ``ruleset_state["world_effects"]``: cast registration (from an
adjudication ``world_effect`` part), GM manual registration/clear, expiry and
concentration cleanup, plus the viewer-aware projection.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from ..spells.adjudications import (
    ADJUDICATION_KIND,
    AdjudicationConfigError,
    validate_world_effect_detail,
    world_effect_part,
)
from .refs import DECLARATION_KINDS, DeclarationRefError, validate_declaration_refs

STARTED_EVENT = "dnd2024.world_effect.started"
ENDED_EVENT = "dnd2024.world_effect.ended"
SET_INTENT_TYPE = "world_effect.set"
CLEAR_INTENT_TYPE = "world_effect.clear"
WORLD_EFFECT_INTENT_TYPES = frozenset({SET_INTENT_TYPE, CLEAR_INTENT_TYPE})
WORLD_EFFECT_EVENT_TYPES = frozenset({STARTED_EVENT, ENDED_EVENT})
MAX_ACTIVE = 50
MAX_ENDED = 20
MAX_DURATION_MINUTES = 527040
MAX_INTENT_ID = 120
MAX_ACTOR_ID = 120
MAX_LABEL = 80
MAX_EFFECT_ID = 160
MANUAL_EFFECT_PREFIX = "manual:"
_EFFECT_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
_SET_FIELDS = frozenset({
    "type", "intent_id", "expected_version", "submitted_by", "world_effect",
})
_CLEAR_FIELDS = frozenset({
    "type", "intent_id", "expected_version", "submitted_by", "effect_id",
})
_EFFECT_FIELDS = frozenset({
    "effect", "visibility", "actor_id", "slot_level", "label",
    "duration_minutes", "detail",
})


class WorldEffectRefusal(Exception):
    """A stable-code refusal for world effect validation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _record_map(state: Mapping[str, Any] | None) -> dict[str, Any]:
    raw = state.get("world_effects") if isinstance(state, Mapping) else None
    return raw if isinstance(raw, dict) else {}


def active_world_effect_count(state: Mapping[str, Any] | None) -> int:
    return sum(
        1 for item in _record_map(state).values()
        if isinstance(item, Mapping) and str(item.get("status") or "") == "active"
    )


def _ended_sort_minute(item: Mapping[str, Any]) -> int:
    """When an ended record ended; legacy records without it fall back to start."""

    ended = item.get("ended_at_minute")
    if isinstance(ended, int) and not isinstance(ended, bool):
        return int(ended)
    created = item.get("created_at_minute")
    return int(created) if isinstance(created, int) and not isinstance(created, bool) else 0


def _prune_ended(records: dict[str, Any]) -> None:
    ended = [
        (_ended_sort_minute(item), index, key)
        for index, (key, item) in enumerate(records.items())
        if isinstance(item, Mapping) and str(item.get("status") or "") == "ended"
    ]
    if len(ended) <= MAX_ENDED:
        return
    ended.sort(key=lambda row: (row[0], row[1]))
    for _ended_at, _index, key in ended[: len(ended) - MAX_ENDED]:
        records.pop(key, None)


def _declared_effects(bundle: Any) -> dict[str, dict[str, Any]]:
    """Every catalog declaration that carries a world_effect part, by code."""

    declared: dict[str, dict[str, Any]] = {}
    if bundle is None:
        return declared
    for entry in bundle.list(ADJUDICATION_KIND):
        if not isinstance(entry, Mapping):
            continue
        part = world_effect_part(entry)
        if part is None:
            continue
        code = str(part.get("effect") or entry.get("id") or "")
        if code:
            declared[code] = part
    return declared


def _spell_row(spells: Any, spell_ref: str) -> dict[str, Any] | None:
    if spells is None:
        return None
    row = spells.get(spell_ref)
    return dict(row) if isinstance(row, Mapping) else None


def _header(intent: Any, state: Mapping[str, Any], allowed: frozenset[str]) -> tuple[str, int]:
    if not isinstance(intent, Mapping):
        raise WorldEffectRefusal("world_effect_invalid", "intent must be an object")
    intent_id = str(intent.get("intent_id") or "").strip()
    if not intent_id or len(intent_id) > MAX_INTENT_ID:
        raise WorldEffectRefusal(
            "world_effect_invalid",
            f"intent_id is required and must be at most {MAX_INTENT_ID} characters",
        )
    expected = intent.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int):
        raise WorldEffectRefusal("world_effect_invalid", "expected_version must be an integer")
    current = int(state.get("version", 0) or 0)
    if expected != current:
        raise WorldEffectRefusal(
            "world_effect_invalid",
            f"state version conflict: expected {expected}, current {current}",
        )
    extra = sorted(str(key) for key in intent if key not in allowed)
    if extra:
        raise WorldEffectRefusal(
            "world_effect_invalid", f"unknown fields: {', '.join(extra)}"
        )
    return intent_id, expected


def _require_gm(submitted_by: str, gm_uid: str) -> None:
    if not gm_uid or str(submitted_by or "") != gm_uid:
        raise WorldEffectRefusal(
            "world_effect_gm_only", "only the GM can record or clear world effects"
        )


def _validate_set(
    state: Mapping[str, Any], intent: Mapping[str, Any], bundle: Any, spells: Any,
) -> dict[str, Any]:
    intent_id, _expected = _header(intent, state, _SET_FIELDS)
    raw = intent.get("world_effect")
    if not isinstance(raw, Mapping):
        raise WorldEffectRefusal("world_effect_invalid", "world_effect must be an object")
    extra = sorted(str(key) for key in raw if key not in _EFFECT_FIELDS)
    if extra:
        raise WorldEffectRefusal(
            "world_effect_invalid", f"unknown world_effect fields: {', '.join(extra)}"
        )
    effect = raw.get("effect")
    if (
        not isinstance(effect, str)
        or len(effect) > 64
        or not _EFFECT_CODE_RE.fullmatch(effect)
    ):
        raise WorldEffectRefusal(
            "world_effect_invalid", "world_effect.effect is required and must be a spell id"
        )
    declared = _declared_effects(bundle)
    part = declared.get(effect)
    spell_ref = f"spell:{effect}"
    spell = _spell_row(spells, spell_ref)
    if part is None or spell is None:
        allowed = ", ".join(sorted(declared)) or "(none)"
        raise WorldEffectRefusal(
            "world_effect_unknown",
            f"unknown world effect {effect!r}; declared effects: {allowed}",
        )
    visibility = raw.get("visibility")
    if visibility is None:
        visibility = str(part.get("visibility") or "public")
    elif visibility not in {"public", "gm"}:
        raise WorldEffectRefusal(
            "world_effect_invalid", "world_effect.visibility must be public or gm"
        )
    actor_id = raw.get("actor_id")
    if actor_id is None:
        actor_id = ""
    elif not isinstance(actor_id, str) or len(actor_id.strip()) > MAX_ACTOR_ID:
        raise WorldEffectRefusal(
            "world_effect_invalid",
            f"world_effect.actor_id must be a string of at most {MAX_ACTOR_ID} characters",
        )
    else:
        actor_id = actor_id.strip()
    base_slot = int(spell.get("level") or 0)
    slot_level = raw.get("slot_level")
    if slot_level is None:
        slot_level = base_slot
    elif (
        isinstance(slot_level, bool)
        or not isinstance(slot_level, int)
        or not base_slot <= slot_level <= 9
    ):
        raise WorldEffectRefusal(
            "world_effect_invalid",
            f"world_effect.slot_level must be an integer between {base_slot} and 9",
        )
    by_slot = part.get("duration_by_slot")
    if isinstance(by_slot, Mapping) and str(slot_level) not in by_slot:
        raise WorldEffectRefusal(
            "world_effect_invalid",
            f"world_effect.slot_level {slot_level} has no duration for {effect}",
        )
    declarations: list[dict[str, Any]] = []
    raw_label = raw.get("label")
    if raw_label is not None:
        if not isinstance(raw_label, str):
            raise WorldEffectRefusal("world_effect_invalid", "world_effect.label must be a string")
        label = raw_label.strip()
        if not label or len(label) > MAX_LABEL:
            raise WorldEffectRefusal(
                "world_effect_invalid",
                f"world_effect.label must be 1 to {MAX_LABEL} characters",
            )
        entry = bundle.get(ADJUDICATION_KIND, effect) if bundle is not None else None
        target_row = entry.get("targets") if isinstance(entry, Mapping) else None
        target_kind = (
            str(target_row.get("kind") or "other")
            if isinstance(target_row, Mapping) else "other"
        )
        if target_kind not in DECLARATION_KINDS:
            target_kind = "other"
        try:
            declarations = validate_declaration_refs([{
                "kind": target_kind, "label": label, "gm_confirmed": True,
            }])
        except DeclarationRefError as exc:
            raise WorldEffectRefusal("world_effect_invalid", str(exc)) from None
    duration_minutes = raw.get("duration_minutes")
    if duration_minutes is not None and (
        isinstance(duration_minutes, bool)
        or not isinstance(duration_minutes, int)
        or not 1 <= duration_minutes <= MAX_DURATION_MINUTES
    ):
        raise WorldEffectRefusal(
            "world_effect_invalid",
            f"world_effect.duration_minutes must be an integer between 1 and {MAX_DURATION_MINUTES}",
        )
    raw_detail = raw.get("detail")
    if raw_detail is None:
        detail = deepcopy(dict(part.get("detail") or {}))
    else:
        try:
            detail = deepcopy(validate_world_effect_detail(
                raw_detail if isinstance(raw_detail, dict) else None,
                "world_effect.detail",
            ))
        except AdjudicationConfigError as exc:
            raise WorldEffectRefusal("world_effect_invalid", str(exc)) from None
    if active_world_effect_count(state) >= MAX_ACTIVE:
        raise WorldEffectRefusal("world_effects_full", "too many active world effects")
    return {
        "type": SET_INTENT_TYPE,
        "intent_id": intent_id,
        "effect_id": f"{MANUAL_EFFECT_PREFIX}{intent_id}",
        "effect": effect,
        "spell_ref": spell_ref,
        "spell": dict(spell),
        "part": dict(part),
        "visibility": str(visibility),
        "actor_id": actor_id,
        "slot_level": int(slot_level),
        "declarations": declarations,
        "detail": detail,
        "duration_minutes": duration_minutes,
    }


def _validate_clear(state: Mapping[str, Any], intent: Mapping[str, Any]) -> dict[str, Any]:
    intent_id, _expected = _header(intent, state, _CLEAR_FIELDS)
    raw_id = intent.get("effect_id")
    effect_id = raw_id.strip() if isinstance(raw_id, str) else ""
    if not effect_id or len(effect_id) > MAX_EFFECT_ID:
        raise WorldEffectRefusal(
            "world_effect_invalid",
            f"effect_id is required and must be at most {MAX_EFFECT_ID} characters",
        )
    record = _record_map(state).get(effect_id)
    if not isinstance(record, Mapping):
        raise WorldEffectRefusal(
            "world_effect_missing", "world effect does not exist"
        )
    if str(record.get("status") or "") != "active":
        raise WorldEffectRefusal(
            "world_effect_not_active", "this world effect has already ended"
        )
    return {
        "type": CLEAR_INTENT_TYPE,
        "intent_id": intent_id,
        "effect_id": effect_id,
        "visibility": str(record.get("visibility") or "public"),
    }


def validate_world_effect_intent(
    state: Mapping[str, Any], intent: Any, bundle: Any, spells: Any, *,
    submitted_by: str = "", gm_uid: str = "",
) -> dict[str, Any]:
    """Validate a ``world_effect.set`` / ``world_effect.clear`` intent."""

    if not isinstance(intent, Mapping):
        raise WorldEffectRefusal("world_effect_invalid", "intent must be an object")
    intent_type = str(intent.get("type") or "")
    if intent_type not in WORLD_EFFECT_INTENT_TYPES:
        raise WorldEffectRefusal("world_effect_invalid", "not a world effect intent")
    if not isinstance(state, Mapping):
        state = {}
    if intent_type == CLEAR_INTENT_TYPE:
        _require_gm(submitted_by, gm_uid)
        return _validate_clear(state, intent)
    _require_gm(submitted_by, gm_uid)
    return _validate_set(state, intent, bundle, spells)


def world_effect_cast_events(
    *, adjudication_id: str, effect_id: str, effect: str, spell_ref: str,
    actor_id: str, slot_level: int, declarations: list[dict[str, Any]],
    detail: Mapping[str, Any], visibility: str, duration_kind: str,
    expires_at_minute: int | None, created_at_minute: int,
) -> list[dict[str, Any]]:
    """The ``world_effect.started`` event of an adjudication cast."""

    event: dict[str, Any] = {
        "type": STARTED_EVENT,
        "effect_id": effect_id,
        "effect": effect,
        "spell_ref": spell_ref,
        "actor_id": actor_id,
        "slot_level": int(slot_level),
        "adjudication_id": adjudication_id,
        "source": "cast",
        "declarations": deepcopy(declarations),
        "detail": deepcopy(dict(detail)),
        "visibility": visibility,
        "duration_kind": duration_kind,
        "created_at_minute": int(created_at_minute),
    }
    if isinstance(expires_at_minute, int) and not isinstance(expires_at_minute, bool):
        event["expires_at_minute"] = int(expires_at_minute)
    return [event]


def world_effect_set_events(
    action: Mapping[str, Any], *, now_minute: int,
    catalog_minutes: int | None = None, catalog_permanent: bool = False,
) -> list[dict[str, Any]]:
    """The ``world_effect.started`` event of a GM manual registration."""

    raw_part = action.get("part")
    part: Mapping[str, Any] = raw_part if isinstance(raw_part, Mapping) else {}
    duration_kind = "until_cleared"
    minutes: int | None = None
    override = action.get("duration_minutes")
    if isinstance(override, int) and not isinstance(override, bool):
        duration_kind = "timed"
        minutes = int(override)
    elif isinstance(part.get("duration_by_slot"), Mapping):
        raw = part["duration_by_slot"].get(str(action.get("slot_level")))
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise WorldEffectRefusal(
                "world_effect_invalid", "world effect slot has no duration"
            )
        duration_kind = "timed"
        minutes = int(raw)
    elif part.get("duration_from") == "catalog":
        if catalog_minutes is not None:
            duration_kind = "timed"
            minutes = int(catalog_minutes)
        elif catalog_permanent:
            duration_kind = "until_dispelled"
        else:
            raise WorldEffectRefusal(
                "world_effect_invalid", "world effect has no world-clock duration"
            )
    created = int(now_minute)
    event: dict[str, Any] = {
        "type": STARTED_EVENT,
        "effect_id": str(action.get("effect_id") or ""),
        "effect": str(action.get("effect") or ""),
        "spell_ref": str(action.get("spell_ref") or ""),
        "actor_id": str(action.get("actor_id") or ""),
        "slot_level": int(action.get("slot_level") or 0),
        "adjudication_id": "",
        "source": "gm",
        "declarations": deepcopy(list(action.get("declarations") or [])),
        "detail": deepcopy(dict(action.get("detail") or {})),
        "visibility": str(action.get("visibility") or "public"),
        "duration_kind": duration_kind,
        "created_at_minute": created,
    }
    if minutes is not None:
        event["expires_at_minute"] = created + minutes
    return [event]


def world_effect_clear_events(
    action: Mapping[str, Any], *, now_minute: int,
) -> list[dict[str, Any]]:
    """The ``world_effect.ended`` event of a GM clear."""

    return [{
        "type": ENDED_EVENT,
        "effect_id": str(action.get("effect_id") or ""),
        "reason": "cleared",
        "ended_at_minute": int(now_minute),
        "visibility": str(action.get("visibility") or "public"),
    }]


def world_effect_expiry_events(
    state: Mapping[str, Any] | None, now_minute: int, *,
    skip_adjudication_ids: frozenset[str] | set[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Ended events for active world effects whose deadline has passed.

    ``skip_adjudication_ids`` lists adjudication casts whose concentration is
    ending in the same sweep: their world effect is ended through that single
    ``concentration.ended`` event (which writes the expiry time and reason),
    so emitting a second ``world_effect.ended`` would be a duplicate.
    """

    events: list[dict[str, Any]] = []
    for effect_id, record in _record_map(state).items():
        if not isinstance(record, Mapping):
            continue
        if str(record.get("status") or "") != "active":
            continue
        if str(record.get("adjudication_id") or "") in skip_adjudication_ids:
            continue
        expires = record.get("expires_at_minute")
        if isinstance(expires, bool) or not isinstance(expires, int):
            continue
        if int(now_minute) < expires:
            continue
        events.append({
            "type": ENDED_EVENT,
            "effect_id": str(effect_id),
            "reason": "expired",
            "ended_at_minute": int(now_minute),
            "visibility": str(record.get("visibility") or "public"),
        })
    return events


def reduce_world_effect_event(
    snapshot: dict[str, Any], event: Mapping[str, Any],
) -> bool:
    """Apply one ``dnd2024.world_effect.*`` event; idempotent on replay."""

    event_type = str(event.get("type") or "")
    if event_type not in WORLD_EFFECT_EVENT_TYPES:
        return False
    state = snapshot.get("ruleset_state")
    if not isinstance(state, dict):
        raise EventBatchError("ruleset_state is not an object")
    raw = state.get("world_effects")
    if raw is None:
        records: dict[str, Any] = {}
        state["world_effects"] = records
    elif isinstance(raw, dict):
        records = raw
    else:
        raise EventBatchError("world_effects is not an object")
    effect_id = str(event.get("effect_id") or "").strip()
    if not effect_id:
        raise EventBatchError("world effect event needs an effect_id")
    if event_type == STARTED_EVENT:
        if effect_id in records:
            return True
        if active_world_effect_count(state) >= MAX_ACTIVE:
            raise EventBatchError("world effects are full")
        record: dict[str, Any] = {
            "effect_id": effect_id,
            "effect": str(event.get("effect") or ""),
            "spell_ref": str(event.get("spell_ref") or ""),
            "actor_id": str(event.get("actor_id") or ""),
            "slot_level": int(event.get("slot_level") or 0),
            "adjudication_id": str(event.get("adjudication_id") or ""),
            "source": str(event.get("source") or "cast"),
            "declarations": deepcopy(list(event.get("declarations") or [])),
            "detail": deepcopy(dict(event.get("detail") or {})),
            "visibility": str(event.get("visibility") or "public"),
            "status": "active",
            "duration_kind": str(event.get("duration_kind") or "until_cleared"),
            "created_at_minute": int(event.get("created_at_minute") or 0),
        }
        expires = event.get("expires_at_minute")
        if isinstance(expires, int) and not isinstance(expires, bool):
            record["expires_at_minute"] = int(expires)
        records[effect_id] = record
        _prune_ended(records)
        return True
    existing = records.get(effect_id)
    if not isinstance(existing, dict):
        return True
    if str(existing.get("status") or "") != "active":
        return True
    ended_at = event.get("ended_at_minute")
    if isinstance(ended_at, bool) or not isinstance(ended_at, int):
        raise EventBatchError("world effect ended event needs an integer ended_at_minute")
    existing["status"] = "ended"
    existing["ended_at_minute"] = int(ended_at)
    existing["end_reason"] = str(event.get("reason") or "")
    _prune_ended(records)
    return True


def end_adjudication_world_effects(
    snapshot: Mapping[str, Any], adjudication_id: str, *,
    reason: str = "concentration_ended", expired: bool = False,
) -> None:
    """End world effects a concentration adjudication cast registered.

    Called from ``_reduce_concentration_ended`` right after the scene-fact
    cleanup; no extra event is appended because ``concentration.ended`` is
    already in the stream and replaying it must land on the same state.
    Natural duration expiry stamps the same ``expired`` reason and end time
    the dedicated ``world_effect.ended`` path would have written; a broken
    concentration ends with its own reason and the batch's world minute, so
    the ended history never sorts as minute 0.
    """

    target_id = str(adjudication_id or "")
    if not target_id:
        return
    state = snapshot.get("ruleset_state")
    if not isinstance(state, dict):
        return
    records = state.get("world_effects")
    if not isinstance(records, dict):
        return
    raw_now = snapshot.get("now_minute")
    now_minute = (
        int(raw_now)
        if isinstance(raw_now, int) and not isinstance(raw_now, bool)
        else None
    )
    for record in records.values():
        if not isinstance(record, dict):
            continue
        if (
            str(record.get("status") or "") == "active"
            and str(record.get("adjudication_id") or "") == target_id
        ):
            record["status"] = "ended"
            record["end_reason"] = "expired" if expired else str(reason)
            if now_minute is not None:
                record["ended_at_minute"] = now_minute
            elif not isinstance(record.get("ended_at_minute"), int):
                created = record.get("created_at_minute")
                if isinstance(created, int) and not isinstance(created, bool):
                    record["ended_at_minute"] = int(created)
    _prune_ended(records)


def public_world_effect_event(
    event: dict[str, Any], *, viewer_is_gm: bool = False,
) -> dict[str, Any] | None:
    """Drop a GM-only world effect event for player-sided projections."""

    if str(event.get("type") or "") not in WORLD_EFFECT_EVENT_TYPES:
        return event
    # 白名单：非 GM 只能看到明确标成 public 的世界效果事件（缺字段也丢弃）。
    if not viewer_is_gm and str(event.get("visibility") or "") != "public":
        return None
    return event


def _world_effect_options(bundle: Any, spells: Any) -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = []
    if bundle is None:
        return options
    for entry in bundle.list(ADJUDICATION_KIND):
        if not isinstance(entry, Mapping):
            continue
        part = world_effect_part(entry)
        if part is None:
            continue
        effect = str(part.get("effect") or entry.get("id") or "")
        if not effect:
            continue
        spell_ref = f"spell:{effect}"
        spell = _spell_row(spells, spell_ref)
        raw_targets = entry.get("targets")
        targets: Mapping[str, Any] = raw_targets if isinstance(raw_targets, Mapping) else {}
        by_slot = part.get("duration_by_slot")
        slot_levels = (
            sorted(int(key) for key in by_slot) if isinstance(by_slot, Mapping) else []
        )
        options.append({
            "effect": effect,
            "spell_ref": spell_ref,
            "name": str(spell.get("name") or effect) if spell else effect,
            "visibility": str(part.get("visibility") or "public"),
            "target_kind": str(targets.get("kind") or "other"),
            "slot_levels": slot_levels,
        })
    options.sort(key=lambda row: row["effect"])
    return options


def world_effects_view(
    state: Mapping[str, Any] | None, bundle: Any, spells: Any, *,
    viewer_id: str = "", viewer_is_gm: bool = False,
) -> dict[str, Any]:
    """Viewer-aware projection: GM sees all records and registration options."""

    del viewer_id
    records = _record_map(state)
    active_rows: list[dict[str, Any]] = []
    ended_rows: list[dict[str, Any]] = []
    for effect_id, record in records.items():
        if not isinstance(record, Mapping):
            continue
        visibility = str(record.get("visibility") or "public")
        if not viewer_is_gm and visibility != "public":
            continue
        spell_ref = str(record.get("spell_ref") or "")
        spell = _spell_row(spells, spell_ref)
        item: dict[str, Any] = {
            "effect_id": str(record.get("effect_id") or effect_id),
            "effect": str(record.get("effect") or ""),
            "spell_ref": spell_ref,
            "spell_name": str(spell.get("name") or "") if spell else "",
            "source": str(record.get("source") or "cast"),
            "actor_id": str(record.get("actor_id") or ""),
            "slot_level": int(record.get("slot_level") or 0),
            "adjudication_id": str(record.get("adjudication_id") or ""),
            "declarations": deepcopy(list(record.get("declarations") or [])),
            "detail": deepcopy(dict(record.get("detail") or {})),
            "visibility": visibility,
            "status": str(record.get("status") or "active"),
            "duration_kind": str(record.get("duration_kind") or "until_cleared"),
            "created_at_minute": int(record.get("created_at_minute") or 0),
        }
        expires = record.get("expires_at_minute")
        if isinstance(expires, int) and not isinstance(expires, bool):
            item["expires_at_minute"] = int(expires)
        ended_at = record.get("ended_at_minute")
        if isinstance(ended_at, int) and not isinstance(ended_at, bool):
            item["ended_at_minute"] = int(ended_at)
        if "end_reason" in record:
            item["end_reason"] = str(record.get("end_reason") or "")
        if item["status"] == "active":
            active_rows.append(item)
        else:
            ended_rows.append(item)
    active_rows.sort(key=lambda row: row["created_at_minute"])
    ended_rows.sort(key=_ended_sort_minute, reverse=True)
    return {
        "effects": active_rows + ended_rows,
        "options": _world_effect_options(bundle, spells) if viewer_is_gm else [],
    }


__all__ = [
    "CLEAR_INTENT_TYPE",
    "ENDED_EVENT",
    "MANUAL_EFFECT_PREFIX",
    "MAX_ACTIVE",
    "MAX_DURATION_MINUTES",
    "MAX_ENDED",
    "SET_INTENT_TYPE",
    "STARTED_EVENT",
    "WORLD_EFFECT_EVENT_TYPES",
    "WORLD_EFFECT_INTENT_TYPES",
    "WorldEffectRefusal",
    "active_world_effect_count",
    "end_adjudication_world_effects",
    "public_world_effect_event",
    "reduce_world_effect_event",
    "validate_world_effect_intent",
    "world_effect_cast_events",
    "world_effect_clear_events",
    "world_effect_expiry_events",
    "world_effect_set_events",
    "world_effects_view",
]
