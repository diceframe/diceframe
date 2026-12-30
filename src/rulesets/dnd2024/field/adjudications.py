"""Open-cast adjudication settlement, reducer, material advisory and GM reply.

A spell declaration's ``parts`` are settled in one cast batch:

* ``auto_fact`` parts become scene facts / long effects during settlement;
* an optional ``gm_text`` part leaves one pending free-text request that the
  GM resolves through ``spell.adjudication.resolve``.

Nothing here defers costs: slot / action / concentration / clock / auto facts
are already paid before the request exists, and a GM reply never costs, refunds
or rewrites state other than the reply text and status.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from ..combat.primitives import CombatIntentError
from ..spells.adjudications import (
    branch_option,
    branch_options,
    has_branch,
    world_effect_part,
)
from ..spells.wish import GM_TEXT_ROUTE, wish_stress_condition_events
from ..spells.casting import spell_caster, spell_cost_events
from ..spells.casting_time_modes import casting_time_mode_declaration, has_casting_time_modes
from ..spells.feat_spells import concentration_holder
from .communications import comm_cast_events, validate_comm_cast
from .expiry import minutes_for_narrative, narrative_is_permanent
from .facts_schema import DEFAULT_SCENE_ID
from .refs import DeclarationRefError, validate_declaration_refs
from .world_effects import MAX_ACTIVE, active_world_effect_count, world_effect_cast_events

REQUESTED_EVENT = "dnd2024.spell.adjudication.requested"
RESOLVED_EVENT = "dnd2024.spell.adjudication.resolved"
RESOLVE_INTENT_TYPE = "spell.adjudication.resolve"
MAX_PENDING = 50
MAX_RESOLVED = 20
MAX_TEXT = 2000
ADJUDICATION_EVENT_TYPES = frozenset({REQUESTED_EVENT, RESOLVED_EVENT})

_MATERIAL_STOPWORDS = frozenset({
    "the", "and", "for", "with", "worth", "which", "spell", "consumes",
    "consumed", "some", "that", "this", "other", "from", "into", "each",
    "your", "you", "are", "can", "not", "any", "one", "used", "using",
    "must", "value", "total", "plus", "such", "than", "or", "of", "a",
    "an", "at", "least", "is", "it", "to", "in", "on",
})


class AdjudicationRefusal(Exception):
    """A stable-code refusal for adjudication validation / resolution."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _record_map(state: Mapping[str, Any]) -> dict[str, Any]:
    raw = state.get("adjudications")
    return raw if isinstance(raw, dict) else {}


def pending_count(state: Mapping[str, Any]) -> int:
    records = _record_map(state)
    return sum(
        1 for item in records.values()
        if isinstance(item, Mapping) and str(item.get("status") or "") == "pending"
    )


def has_gm_text(entry: Mapping[str, Any]) -> bool:
    return any(
        isinstance(part, Mapping) and part.get("kind") == "gm_text"
        for part in entry.get("parts") or ()
    ) or any(
        option.get("route") == GM_TEXT_ROUTE for option in branch_options(entry)
    )


def needs_gm_request(
    entry: Mapping[str, Any], payload: Mapping[str, Any] | None = None,
) -> bool:
    if has_branch(entry):
        option = branch_option(entry, str((payload or {}).get("branch") or ""))
        return option is not None and option.get("route") == GM_TEXT_ROUTE
    return has_gm_text(entry)


def adjudication_id_for(intent_id: str, spell_ref: str) -> str:
    digest = hashlib.sha256(f"{intent_id}|{spell_ref}".encode("utf-8")).hexdigest()
    return f"sa_{digest[:16]}"


def active_scene_id(state: Mapping[str, Any] | None) -> str:
    """The scene a new fact belongs to: the active one, else the default."""

    scenes = state.get("scenes") if isinstance(state, Mapping) else None
    if isinstance(scenes, Mapping):
        for scene_id, scene in scenes.items():
            if isinstance(scene, Mapping) and scene.get("active") is True:
                return str(scene_id)
    return DEFAULT_SCENE_ID


def viewer_actor_id(viewer_id: str) -> str:
    """Normalise a bare user id or full actor id to the actor-id form."""

    value = str(viewer_id or "")
    if value.startswith(("player:", "companion:")):
        return value
    return f"player:{value.removeprefix('player:')}"


def public_adjudication_event(
    event: Mapping[str, Any], *, viewer_id: str = "", viewer_is_gm: bool = False,
) -> dict[str, Any] | None:
    """Project one event for a viewer, redacting adjudication privacy.

    Non-adjudication events pass through untouched.  A non-GM viewer keeps
    only their own requests/replies, and never sees the GM-only material
    advisory.  An empty ``viewer_id`` is not the caster of anything.
    """

    event_type = str(event.get("type") or "")
    if event_type not in ADJUDICATION_EVENT_TYPES:
        return dict(event)
    if viewer_is_gm:
        return dict(event)
    viewer = viewer_actor_id(viewer_id) if str(viewer_id or "") else ""
    if not viewer or str(event.get("actor_id") or "") != viewer:
        return None
    if event_type == REQUESTED_EVENT:
        redacted = dict(event)
        redacted.pop("material_check", None)
        return redacted
    return dict(event)


def adjudication_target_ids(intent: Mapping[str, Any]) -> list[str]:
    """Normalise ``target_id`` / ``target_ids`` for an adjudication cast."""

    raw_targets = intent.get("target_ids")
    values = raw_targets if isinstance(raw_targets, list) else [intent.get("target_id")]
    return [str(item) for item in values if str(item or "")]


def validate_adjudication_holders(
    instance: Any, entry: Mapping[str, Any], *, actor_id: str,
    target_ids: list[str],
) -> None:
    """Refuse long-effect parts that would land on a non-player actor.

    Long-lived effects live on canonical player characters only; the reducer
    rejects any other holder, so validation must refuse the cast up front
    instead of letting a validated batch fail during ``apply_batch``.
    """

    players = getattr(instance, "players", None) or {}
    for part in entry.get("parts") or ():
        if not isinstance(part, Mapping) or part.get("kind") != "auto_fact":
            continue
        slot = str(part.get("slot") or "")
        if slot not in {"caster.long_effect", "target.long_effect"}:
            continue
        if slot == "caster.long_effect":
            holder = str(actor_id or "")
        else:
            holder = next(
                (
                    str(item) for item in target_ids
                    if str(item).startswith(("player:", "companion:"))
                ),
                "",
            )
        uid = holder.removeprefix("player:")
        if not holder.startswith("player:") or uid not in players:
            raise AdjudicationRefusal(
                "adjudication_long_effect_holder_unsupported",
                "long-lived spell effects can only be held by a player character",
            )


def _declarations(entry: Mapping[str, Any], intent: Mapping[str, Any]) -> list[dict[str, Any]]:
    targets = entry.get("targets") or {}
    required = bool(targets.get("required"))
    limit = int(targets.get("max") or 1)
    raw = intent.get("declarations")
    if not required:
        if raw not in (None, []):
            raise AdjudicationRefusal(
                "adjudication_declarations_not_allowed",
                "this spell does not accept target declarations",
            )
        return []
    if raw is None or (isinstance(raw, (list, tuple)) and not raw):
        raise AdjudicationRefusal(
            "adjudication_declarations_required",
            "this spell requires at least one target declaration",
        )
    try:
        rows = validate_declaration_refs(raw, limit=limit)
    except DeclarationRefError as exc:
        raise AdjudicationRefusal(exc.code, str(exc)) from None
    if not rows:
        raise AdjudicationRefusal(
            "adjudication_declarations_required",
            "this spell requires at least one target declaration",
        )
    return rows


def cast_declarations(entry: Mapping[str, Any], intent: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Validate and normalize the target declarations of an adjudication cast."""

    return _declarations(entry, intent)


def validate_adjudication_cast(
    state: Mapping[str, Any], entry: Mapping[str, Any], intent: Mapping[str, Any],
    *, gm_request: bool | None = None,
) -> None:
    """Validate a cast for an adjudication spell before any state changes."""

    _declarations(entry, intent)
    validate_comm_cast(entry, intent)
    open_request = needs_gm_request(entry, intent) if gm_request is None else bool(gm_request)
    if open_request and pending_count(state) >= MAX_PENDING:
        raise AdjudicationRefusal(
            "adjudications_full",
            "too many adjudications are waiting for the GM",
        )
    if world_effect_part(entry) is not None and active_world_effect_count(state) >= MAX_ACTIVE:
        raise AdjudicationRefusal(
            "world_effects_full",
            "too many active world effects",
        )


def _owned_item_rows(instance: Any, actor_id: str) -> list[tuple[str, Mapping[str, Any]]]:
    uid = str(actor_id or "").removeprefix("player:")
    players = getattr(instance, "players", None)
    if not uid or not isinstance(players, Mapping) or uid not in players:
        return []
    player = players.get(uid)
    sheet = player.get("character_sheet") if isinstance(player, Mapping) else None
    if not isinstance(sheet, Mapping):
        return []
    rows: list[tuple[str, Mapping[str, Any]]] = []
    for bucket in ("inventory", "equipment"):
        entries = sheet.get(bucket)
        if isinstance(entries, list):
            rows.extend((bucket, row) for row in entries if isinstance(row, Mapping))
    return rows


def validate_adjudication_declaration_items(
    instance: Any, entry: Mapping[str, Any], intent: Mapping[str, Any], *,
    actor_id: str,
) -> None:
    """Refuse item-bound declarations the caster does not own.

    Only the caster's own live inventory/equipment rows count; binding an item
    in a scene or another creature's possession stays label-only narrative.
    """

    declarations = cast_declarations(entry, intent)
    wanted = [
        str(row.get("item_instance_id") or "")
        for row in declarations
        if row.get("item_instance_id")
    ]
    if not wanted:
        return
    owned = {
        str(row.get("instance_id") or "")
        for _bucket, row in _owned_item_rows(instance, actor_id)
    }
    for instance_id in wanted:
        if instance_id not in owned:
            raise AdjudicationRefusal(
                "adjudication_item_not_owned",
                "the declared item is not owned by the caster",
            )


def describe_adjudication_declarations(
    instance: Any, actor_id: str, declarations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Add server-resolved item identity to item-bound declaration rows."""

    by_id: dict[str, Mapping[str, Any]] = {}
    for _bucket, row in _owned_item_rows(instance, actor_id):
        instance_id = str(row.get("instance_id") or "")
        if instance_id and instance_id not in by_id:
            by_id[instance_id] = row
    described: list[dict[str, Any]] = []
    for declaration in declarations:
        row = dict(declaration)
        instance_id = str(row.get("item_instance_id") or "")
        if instance_id and instance_id in by_id:
            item = by_id[instance_id]
            item_ref = str(item.get("item_ref") or "")
            if item_ref:
                row["item_ref"] = item_ref
            item_name = str(item.get("name") or "")
            if item_name:
                row["item_name"] = item_name
        described.append(row)
    return described


_SCENE_EFFECT_SLOTS = frozenset({"scene.object_effects", "scene.area_effects"})


def validate_adjudication_durations(
    entry: Mapping[str, Any], spell: Mapping[str, Any],
) -> None:
    """Refuse an object/area auto fact whose catalog duration has no length."""

    for part in entry.get("parts") or ():
        if not isinstance(part, Mapping) or part.get("kind") != "auto_fact":
            continue
        if str(part.get("slot") or "") not in _SCENE_EFFECT_SLOTS:
            continue
        value = part.get("value")
        if not isinstance(value, Mapping) or value.get("duration_from") != "catalog":
            continue
        if (
            minutes_for_narrative(dict(spell)) is None
            and not narrative_is_permanent(dict(spell))
        ):
            raise AdjudicationRefusal(
                "field_action_unsupported",
                "this effect has no world-clock duration out of combat",
            )


# ---------------------------------------------------------------------------
# material advisory (never blocking)
# ---------------------------------------------------------------------------


def _material_keywords(material_text: str) -> list[str]:
    words = re.findall(r"[a-z]{3,}", material_text.lower())
    return [word for word in words if word not in _MATERIAL_STOPWORDS]


def _collect_owned(
    engine: Any, instance: Any, actor_id: str,
) -> tuple[list[str], set[str]]:
    texts: list[str] = []
    types: set[str] = set()

    def add_row(row: Any) -> None:
        if isinstance(row, Mapping):
            for key in ("name", "item_ref", "base_item_ref", "type", "item_type"):
                value = row.get(key)
                if isinstance(value, str) and value.strip():
                    texts.append(value.strip().lower())
            raw_type = row.get("type") or row.get("item_type")
            if isinstance(raw_type, str) and raw_type.strip():
                types.add(raw_type.strip().lower())
        elif isinstance(row, str) and row.strip():
            texts.append(row.strip().lower())

    def add_rows(rows: Any) -> None:
        if isinstance(rows, list):
            for row in rows:
                add_row(row)
        elif isinstance(rows, Mapping):
            for key in ("item_refs", "items", "item_grants"):
                add_rows(rows.get(key))

    if actor_id.startswith("player:"):
        uid = actor_id.split(":", 1)[1]
        sheet = instance.get_character_sheet(uid) if uid in instance.players else None
        if isinstance(sheet, Mapping):
            add_rows(sheet.get("equipment"))
            add_rows(sheet.get("inventory"))
            nested = sheet.get("ruleset_character")
            if isinstance(nested, Mapping):
                add_rows(nested.get("equipment"))
                add_rows(nested.get("inventory"))
    canonical = engine._canonical_for_actor(instance, actor_id) or {}
    if isinstance(canonical, Mapping):
        add_rows(canonical.get("equipment"))
        add_rows(canonical.get("inventory"))
    return texts, types


def material_check(
    engine: Any, instance: Any, actor_id: str, spell: Mapping[str, Any],
) -> str:
    """Advisory only: ok if the character plausibly carries the components."""

    components = [str(item) for item in (spell.get("components") or [])]
    if "M" not in components:
        return "ok"
    texts, types = _collect_owned(engine, instance, actor_id)
    if not texts:
        return "needs_gm"
    joined = " ".join(texts)
    has_focus = (
        "focus" in types
        or any(
            "focus" in text or "component_pouch" in text or "component pouch" in text
            for text in texts
        )
    )
    expensive = bool(spell.get("material_cost_specified")) or bool(
        spell.get("material_consumed")
    )
    if not expensive and has_focus:
        return "ok"
    keywords = _material_keywords(str(spell.get("material_text") or ""))
    if keywords and any(word in joined for word in keywords):
        return "ok"
    return "needs_gm"


# ---------------------------------------------------------------------------
# settlement events
# ---------------------------------------------------------------------------


def _long_effect_actor_id(
    part: Mapping[str, Any], actor_id: str, target_ids: list[str],
) -> str:
    if str(part.get("slot") or "") == "caster.long_effect":
        holder = actor_id
    else:
        holder = next(
            (target_id for target_id in target_ids if target_id.startswith("player:")),
            "",
        )
        if not holder:
            raise CombatIntentError("target.long_effect requires an explicit player target")
        return holder
    if not holder.startswith("player:"):
        raise CombatIntentError("long-lived spell effects require a player caster")
    return holder


def adjudication_effect_events(
    engine: Any, instance: Any, intent: Mapping[str, Any],
    *, actor_id: str, spell_ref: str, spell: Mapping[str, Any],
    entry: Mapping[str, Any], slot_level: int, target_ids: list[str],
    adjudication_id: str, now_minute: int, clock_offset_minutes: int,
    scene_id: str | None = None, branch: str = "", wish_text: str = "",
    rng: Any = None,
) -> list[dict[str, Any]]:
    """The auto-fact events followed by the optional GM free-text request."""

    spell_id = spell_ref.removeprefix("spell:")
    declarations = cast_declarations(entry, intent)
    described_declarations = describe_adjudication_declarations(
        instance, actor_id, declarations,
    )
    if has_casting_time_modes(spell_id):
        described_declarations = [
            row for row in described_declarations if row.get("kind") != "casting_time"
        ]
        mode_declaration = casting_time_mode_declaration(spell_id, intent)
        if mode_declaration is not None:
            described_declarations.append(mode_declaration)
    state = engine.read_state(instance)
    if scene_id is None:
        scene_id = active_scene_id(state)
    events: list[dict[str, Any]] = []
    auto_summary: list[dict[str, Any]] = []
    for index, part in enumerate(entry.get("parts") or ()):
        if not isinstance(part, Mapping):
            continue
        part_kind = str(part.get("kind") or "")
        if part_kind == "world_effect":
            effect_code = str(part.get("effect") or spell_id)
            visibility = str(part.get("visibility") or "public")
            effect_detail = dict(part.get("detail") or {})
            created = now_minute + int(clock_offset_minutes)
            duration_kind = "until_cleared"
            expires_at: int | None = None
            by_slot = part.get("duration_by_slot")
            if isinstance(by_slot, Mapping):
                duration_slot = (
                    int(slot_level) if int(slot_level) > 0
                    else int(spell.get("level") or 0)
                )
                slot_minutes = by_slot.get(str(duration_slot))
                if isinstance(slot_minutes, bool) or not isinstance(slot_minutes, int):
                    raise CombatIntentError(
                        "spell adjudication duration has no world-clock length"
                    )
                duration_kind = "timed"
                expires_at = created + int(slot_minutes)
            elif part.get("duration_from") == "catalog":
                minutes = minutes_for_narrative(dict(spell))
                if minutes is not None:
                    duration_kind = "timed"
                    expires_at = created + int(minutes)
                elif narrative_is_permanent(dict(spell)):
                    duration_kind = "until_dispelled"
                else:
                    raise CombatIntentError(
                        "spell adjudication duration has no world-clock length"
                    )
            events.extend(world_effect_cast_events(
                adjudication_id=adjudication_id,
                effect_id=f"{adjudication_id}:we:{index}",
                effect=effect_code,
                spell_ref=spell_ref,
                actor_id=actor_id,
                slot_level=int(slot_level),
                declarations=declarations,
                detail=effect_detail,
                visibility=visibility,
                duration_kind=duration_kind,
                expires_at_minute=expires_at,
                created_at_minute=created,
            ))
            continue
        if part_kind == "comm_link":
            duration_minutes: int | None = None
            if str(part.get("channel") or "") == "bond":
                duration_minutes = minutes_for_narrative(dict(spell))
                if duration_minutes is None:
                    raise CombatIntentError(
                        "telepathic bond has no world-clock duration"
                    )
            events.extend(comm_cast_events(
                instance, state, intent,
                actor_id=actor_id, spell_ref=spell_ref, entry=entry,
                declarations=[dict(item) for item in declarations],
                adjudication_id=adjudication_id,
                at_minute=now_minute + int(clock_offset_minutes),
                rng=rng, duration_minutes=duration_minutes,
            ))
            continue
        if part_kind != "auto_fact":
            continue
        slot = str(part.get("slot") or "")
        target = str(part.get("target") or "")
        fact_id = str(part.get("id") or "")
        value = deepcopy(dict(part.get("value") or {}))
        duration_from = value.pop("duration_from", None)
        minutes = minutes_for_narrative(dict(spell)) if duration_from == "catalog" else None
        deadline = (
            now_minute + int(clock_offset_minutes) + int(minutes)
            if minutes is not None else None
        )
        if slot == "scene.light_sources":
            # One stored fact per cast: the static template id would make a
            # second Light / Continual Flame overwrite the first one.
            stored_id = f"{fact_id or spell_id}.{adjudication_id}"
            label = value.get("label") or str(spell.get("name") or spell_id)
            row: dict[str, Any] = {
                "id": stored_id,
                "label": str(label),
                "radius_ft": int(value.get("radius_ft") or 0),
                "level": str(value.get("level") or ""),
                "ref": str(value.get("ref") or f"spell:{spell_id}"),
                # The item is touched by the caster, so combat anchors the
                # light at the caster's seat until the GM clears the fact.
                "anchor_actor_id": str(actor_id),
                "visibility": "public",
            }
            if value.get("dim_radius_ft") is not None:
                row["dim_radius_ft"] = int(value["dim_radius_ft"])
            if deadline is not None:
                row["expires_at_minute"] = deadline
            events.append({
                "type": "dnd2024.scene.fact_set",
                "scene_id": scene_id,
                "fact_kind": "light_sources",
                "fact_id": stored_id,
                "value": row,
                "label": "",
                "visibility": "public",
            })
            auto_summary.append({
                "slot": slot, "target": target, "id": fact_id, "fact_id": stored_id,
            })
        elif slot == "scene.ambient_light":
            visibility = str(value.get("visibility") or "public")
            events.append({
                "type": "dnd2024.scene.fact_set",
                "scene_id": scene_id,
                "fact_kind": "ambient_light",
                "fact_id": "",
                "value": {"level": str(value.get("level") or ""), "visibility": visibility},
                "label": "",
                "visibility": visibility,
            })
            auto_summary.append({
                "slot": slot, "target": target, "id": fact_id, "fact_id": "",
            })
        elif slot in _SCENE_EFFECT_SLOTS:
            stored_id = f"{fact_id or spell_id}.{adjudication_id}"
            label = ""
            if target == "declared" and declarations:
                label = str(declarations[0].get("label") or "")
            if not label:
                label = str(value.get("label") or spell.get("name") or spell_id)
            visibility = str(value.get("visibility") or "public")
            effect_row: dict[str, Any] = {
                "id": stored_id,
                "label": label,
                "effect": str(value.get("effect") or ""),
                "ref": spell_ref,
                "source_actor_id": actor_id,
                "adjudication_id": adjudication_id,
                "visibility": visibility,
            }
            if slot == "scene.area_effects":
                effect_row["radius_ft"] = int(value.get("radius_ft") or 0)
            detail = value.get("detail")
            if isinstance(detail, Mapping) and detail:
                effect_row["detail"] = deepcopy(dict(detail))
            if deadline is not None:
                effect_row["expires_at_minute"] = deadline
            elif duration_from == "catalog" and not narrative_is_permanent(dict(spell)):
                raise CombatIntentError(
                    "spell adjudication duration has no world-clock length"
                )
            fact_kind = slot.removeprefix("scene.")
            events.append({
                "type": "dnd2024.scene.fact_set",
                "scene_id": scene_id,
                "fact_kind": fact_kind,
                "fact_id": stored_id,
                "value": effect_row,
                "label": "",
                "visibility": visibility,
            })
            auto_summary.append({
                "slot": slot, "target": target, "id": fact_id, "fact_id": stored_id,
            })
        else:
            effect_actor_id = _long_effect_actor_id(part, actor_id, list(target_ids))
            effect_id = f"{adjudication_id}:{index}"
            long_visibility = value.get("visibility")
            payload: dict[str, Any] = {
                "expires_at": deadline,
                "detail": deepcopy(value.get("detail") or {}),
                "source": {
                    "type": "spell", "ref": spell_ref,
                    "adjudication_id": adjudication_id,
                },
                "kind": "spell",
            }
            if deadline is None:
                payload["duration"] = (
                    "until_dispelled" if duration_from == "catalog" else "permanent"
                )
            if long_visibility in {"public", "gm"}:
                payload["visibility"] = str(long_visibility)
            events.append({
                "type": "dnd2024.long_effect.applied",
                "actor_id": effect_actor_id,
                "effect_id": effect_id,
                "effect": payload,
            })
            auto_summary.append({
                "slot": slot, "target": target, "id": fact_id,
                "fact_id": effect_id,
            })

    open_request = (
        needs_gm_request(entry, {"branch": branch})
        if has_branch(entry) else has_gm_text(entry)
    )
    if open_request:
        request_event: dict[str, Any] = {
            "type": REQUESTED_EVENT,
            "adjudication_id": adjudication_id,
            "actor_id": actor_id,
            "spell_ref": spell_ref,
            "slot_level": int(slot_level),
            "ritual": bool(intent.get("ritual")),
            "target_ids": list(target_ids),
            "declarations": described_declarations,
            "auto_facts": auto_summary,
            "material_check": material_check(engine, instance, actor_id, spell),
            "created_at_minute": now_minute + int(clock_offset_minutes),
        }
        if has_branch(entry):
            request_event["branch"] = str(branch or "")
            request_event["wish_text"] = str(wish_text or "")
        events.append(request_event)
        if has_branch(entry):
            if rng is None:
                raise CombatIntentError("wish stress requires an rng source")
            events.extend(wish_stress_condition_events(
                actor_id, str(branch or ""),
                cast_minute=int(now_minute) + int(clock_offset_minutes), rng=rng,
            ))
    return events


def adjudication_cast_events(
    engine: Any, instance: Any, combat: Mapping[str, Any], intent: Mapping[str, Any],
    *, spell_ref: str, spell: Mapping[str, Any], entry: Mapping[str, Any],
    slot_level: int, target_ids: list[str], clock_offset_minutes: int,
    actor_id: str, adjudication_id: str, pay_cost: bool = True,
    rng: Any = None, branch: str = "", wish_text: str = "",
) -> list[dict[str, Any]]:
    """Settle one adjudication cast: cost, concentration, cast, auto facts, request."""

    actor_view = engine._actor_view(instance, combat, actor_id)
    now_minute = int(engine._logical_minutes(instance))
    ritual = bool(intent.get("ritual"))
    events: list[dict[str, Any]] = []
    # Casting ends old "ends on a spell cast" spells exactly like the combat
    # frame does; an adjudication cast is still a spell cast.
    events.extend(engine._spell_end_trigger_events(actor_view, "spell_cast"))
    ended_owners = {
        str(event.get("actor_id") or "")
        for event in events
        if event.get("type") == "dnd2024.concentration.ended"
    }
    if not ritual and pay_cost:
        caster = spell_caster(actor_view, spell_ref)
        events.extend(spell_cost_events(caster, spell, int(slot_level)))
    if bool(spell.get("concentration")):
        canonical = deepcopy(engine._canonical_for_actor(instance, actor_id))
        if (
            concentration_holder(canonical).get("concentration")
            and actor_id not in ended_owners
        ):
            events.append({
                "type": "dnd2024.concentration.ended", "actor_id": actor_id,
                "reason": "new_concentration_spell",
            })
        started: dict[str, Any] = {
            "type": "dnd2024.concentration.started", "actor_id": actor_id,
            "spell_ref": spell_ref, "target_ids": list(target_ids),
            "adjudication_id": adjudication_id,
        }
        minutes = minutes_for_narrative(dict(spell))
        if minutes is None:
            if not narrative_is_permanent(dict(spell)):
                raise CombatIntentError("concentration has no world-clock duration")
        else:
            started["expires_at_minute"] = (
                now_minute + int(clock_offset_minutes) + int(minutes)
            )
        events.append(started)
    cast_event: dict[str, Any] = {
        "type": "dnd2024.spell.cast", "actor_id": actor_id,
        "spell_ref": spell_ref, "slot_level": int(slot_level),
        "target_ids": list(target_ids), "context": "field",
        "adjudication_id": adjudication_id,
    }
    if ritual:
        cast_event["ritual"] = True
    if branch:
        cast_event["branch"] = str(branch)
    events.append(cast_event)
    events.extend(adjudication_effect_events(
        engine, instance, intent,
        actor_id=actor_id, spell_ref=spell_ref, spell=spell, entry=entry,
        slot_level=int(slot_level), target_ids=list(target_ids),
        adjudication_id=adjudication_id,
        now_minute=now_minute, clock_offset_minutes=int(clock_offset_minutes),
        branch=branch, wish_text=wish_text, rng=rng,
    ))
    return events


# ---------------------------------------------------------------------------
# GM resolve intent
# ---------------------------------------------------------------------------


def _resolve_request(
    instance: Any, state: Mapping[str, Any], intent: Any,
) -> tuple[dict[str, Any], str]:
    if not isinstance(intent, Mapping):
        raise AdjudicationRefusal("INVALID_INTENT", "intent must be an object")
    intent_id = str(intent.get("intent_id") or "").strip()
    if not intent_id or len(intent_id) > 120:
        raise AdjudicationRefusal(
            "INVALID_INTENT", "intent_id is required and must be at most 120 characters"
        )
    expected = intent.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int):
        raise AdjudicationRefusal("INVALID_INTENT", "expected_version must be an integer")
    current = int(state.get("version", 0) or 0)
    if expected != current:
        raise AdjudicationRefusal(
            "INVALID_INTENT", f"state version conflict: expected {expected}, current {current}"
        )
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if not gm_uid or str(intent.get("submitted_by") or "") != gm_uid:
        raise AdjudicationRefusal(
            "adjudication_gm_only", "only the GM can answer a spell adjudication"
        )
    raw_id = intent.get("adjudication_id")
    adjudication_id = raw_id.strip() if isinstance(raw_id, str) else ""
    records = state.get("adjudications")
    record = records.get(adjudication_id) if isinstance(records, Mapping) else None
    if not adjudication_id or not isinstance(record, dict):
        raise AdjudicationRefusal("adjudication_missing", "adjudication does not exist")
    if str(record.get("status") or "") != "pending":
        raise AdjudicationRefusal(
            "adjudication_not_pending", "this adjudication has already been answered"
        )
    raw_text = intent.get("text")
    if raw_text is None:
        text = ""
    elif not isinstance(raw_text, str):
        raise AdjudicationRefusal("adjudication_text_invalid", "text must be a string")
    else:
        text = raw_text.strip()
        if len(text) > MAX_TEXT:
            raise AdjudicationRefusal(
                "adjudication_text_too_long",
                f"text must be at most {MAX_TEXT} characters",
            )
    return record, text


def validate_adjudication_resolve(
    instance: Any, state: Mapping[str, Any], intent: Any,
) -> None:
    _resolve_request(instance, state, intent)


def adjudication_resolve_events(
    instance: Any, state: Mapping[str, Any], intent: Any, *, now_minute: int,
) -> list[dict[str, Any]]:
    record, text = _resolve_request(instance, state, intent)
    return [{
        "type": RESOLVED_EVENT,
        "adjudication_id": str(record.get("adjudication_id") or ""),
        "actor_id": str(record.get("actor_id") or ""),
        "spell_ref": str(record.get("spell_ref") or ""),
        "text": text,
        "resolved_at_minute": int(now_minute),
    }]


# ---------------------------------------------------------------------------
# reducer
# ---------------------------------------------------------------------------


def _prune_resolved(records: dict[str, Any]) -> None:
    resolved = [
        key for key, item in records.items()
        if isinstance(item, Mapping) and str(item.get("status") or "") == "resolved"
    ]
    while len(resolved) > MAX_RESOLVED:
        records.pop(resolved.pop(0), None)


def reduce_adjudication_event(
    snapshot: dict[str, Any], event: Mapping[str, Any],
) -> bool:
    event_type = str(event.get("type") or "")
    if event_type not in {REQUESTED_EVENT, RESOLVED_EVENT}:
        return False
    state = snapshot.get("ruleset_state")
    if not isinstance(state, dict):
        raise EventBatchError("ruleset_state is not an object")
    raw = state.get("adjudications")
    if raw is None:
        records: dict[str, Any] = {}
        state["adjudications"] = records
    elif isinstance(raw, dict):
        records = raw
    else:
        raise EventBatchError("adjudications is not an object")

    adjudication_id = str(event.get("adjudication_id") or "").strip()
    if not adjudication_id:
        raise EventBatchError("adjudication event needs an adjudication_id")

    if event_type == RESOLVED_EVENT:
        record = records.get(adjudication_id)
        if not isinstance(record, dict):
            return True
        if str(record.get("status") or "") != "pending":
            return True
        record["text"] = str(event.get("text") or "")
        resolved_at = event.get("resolved_at_minute")
        if isinstance(resolved_at, bool) or not isinstance(resolved_at, int):
            raise EventBatchError("resolved event needs an integer resolved_at_minute")
        record["resolved_at_minute"] = resolved_at
        record["status"] = "resolved"
        _prune_resolved(records)
        return True

    if adjudication_id in records:
        # Replay / duplicate id never overwrites an existing record (in
        # particular a resolved answer).
        return True
    pending = sum(
        1 for item in records.values()
        if isinstance(item, Mapping) and str(item.get("status") or "") == "pending"
    )
    if pending >= MAX_PENDING:
        raise EventBatchError("pending adjudications are full")
    record = {
        "adjudication_id": adjudication_id,
        "actor_id": str(event.get("actor_id") or ""),
        "spell_ref": str(event.get("spell_ref") or ""),
        "slot_level": int(event.get("slot_level") or 0),
        "ritual": bool(event.get("ritual")),
        "target_ids": [str(item) for item in (event.get("target_ids") or []) if str(item)],
        "declarations": deepcopy(list(event.get("declarations") or [])),
        "auto_facts": deepcopy(list(event.get("auto_facts") or [])),
        "material_check": str(event.get("material_check") or "ok"),
        "created_at_minute": int(event.get("created_at_minute") or 0),
        "branch": str(event.get("branch") or ""),
        "request_text": str(event.get("wish_text") or ""),
        "status": "pending",
    }
    records[adjudication_id] = record
    _prune_resolved(records)
    return True


__all__ = [
    "ADJUDICATION_EVENT_TYPES",
    "AdjudicationRefusal",
    "MAX_PENDING",
    "MAX_RESOLVED",
    "MAX_TEXT",
    "REQUESTED_EVENT",
    "RESOLVED_EVENT",
    "RESOLVE_INTENT_TYPE",
    "active_scene_id",
    "adjudication_cast_events",
    "adjudication_effect_events",
    "adjudication_id_for",
    "adjudication_resolve_events",
    "adjudication_target_ids",
    "cast_declarations",
    "describe_adjudication_declarations",
    "has_gm_text",
    "material_check",
    "needs_gm_request",
    "pending_count",
    "public_adjudication_event",
    "reduce_adjudication_event",
    "validate_adjudication_cast",
    "validate_adjudication_declaration_items",
    "validate_adjudication_durations",
    "validate_adjudication_holders",
    "validate_adjudication_resolve",
    "viewer_actor_id",
]
