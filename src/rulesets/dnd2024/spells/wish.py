"""Pure leaf helpers for the Wish (``wish``) branch router and its stress.

Kept free of engine / combat / field imports so combat, field, exploration and
item modules can all import it without creating an import cycle.  Intent keys
(``branch``, ``replicate``, ``wish_text``) are read here (parameter ``payload``)
so combat files never grow new ``intent.get(...)`` coupling debt.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .adjudications import adjudication_entry, branch_options, has_branch

WISH_SPELL_ID = "wish"
WISH_SPELL_REF = "spell:wish"
BRANCH_KEY = "branch"
REPLICATE_KEY = "replicate"
TEXT_KEY = "wish_text"
WISH_INTENT_KEYS = frozenset({BRANCH_KEY, REPLICATE_KEY, TEXT_KEY})
MAX_REPLICATE_LEVEL = 8
STRENGTH_SCORE = 3
STRENGTH_DAYS = "2d4"
LOCK_PERCENT = 33
DAMAGE_DIE = 10
LONG_REST_RECOVERY_MINUTES = 2 * 1440
STRESS_CONDITION = "wish_stress"
WEAKNESS_CONDITION = "wish_weakness"
LOCKED_CONDITION = "wish_locked"
MAX_WISH_TEXT = 2000
DUPLICATE_BRANCH = "duplicate_spell"
GM_TEXT_ROUTE = "gm_text"
STRESS_REASON = "wish_stress"

# ``replicate.spell_ref`` is required to name the duplicated spell; every other
# identity / cost / modifier key is server-owned or forbidden by Wish.
REPLICATE_FORBIDDEN_KEYS = frozenset({
    "type", "actor_id", "origin_actor_id", "submitted_by", "intent_id", "expected_version",
    "slot_level", "ritual", "metamagic", "overchannel", "spend_luck",
    "retarget_mark", "gm_override", "branch", "replicate", "wish_text", "item_ref",
})
ITEM_REPLICATE_ALLOWED_KEYS = frozenset({
    "spell_ref", "target_id", "target_ids", "damage_type", "resist_type",
    "remove_condition",
})
_ABILITIES = frozenset({"str", "dex", "con", "int", "wis", "cha"})

# Fallback only for standalone unit tests that do not pass a bundle/entry; all
# engine paths pass the loaded ``wish`` adjudication entry.
_DEFAULT_OPTIONS: tuple[dict[str, Any], ...] = (
    {"id": "duplicate_spell", "route": "duplicate_spell", "max_spell_level": 8},
    {"id": "object_creation", "route": "gm_text", "cost": STRESS_CONDITION, "player_text": "optional"},
    {"id": "instant_health", "route": "gm_text", "cost": STRESS_CONDITION, "player_text": "optional"},
    {"id": "resistance", "route": "gm_text", "cost": STRESS_CONDITION, "player_text": "optional"},
    {"id": "spell_immunity", "route": "gm_text", "cost": STRESS_CONDITION, "player_text": "optional"},
    {"id": "sudden_learning", "route": "gm_text", "cost": STRESS_CONDITION, "player_text": "optional"},
    {"id": "roll_redo", "route": "gm_text", "cost": STRESS_CONDITION, "player_text": "optional"},
    {"id": "reshape_reality", "route": "gm_text", "cost": STRESS_CONDITION, "player_text": "required"},
)


class WishRefusal(Exception):
    """A stable-code refusal for wish validation / routing."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class WishCast:
    branch: str
    option: dict[str, Any]
    replicate: dict[str, Any] | None
    wish_text: str


def has_wish_keys(payload: Any) -> bool:
    return isinstance(payload, Mapping) and any(key in payload for key in WISH_INTENT_KEYS)


def is_wish_entry(entry: Mapping[str, Any] | None) -> bool:
    return has_branch(entry)


def spell_from_catalog(catalog: Any, spell_ref: str) -> dict[str, Any] | None:
    """Find one spell catalog row by full ``spell:<id>`` or bare id."""

    bare = str(spell_ref or "").removeprefix("spell:")
    if not bare or catalog is None:
        return None
    if hasattr(catalog, "list"):
        try:
            sc = catalog.get("spell_catalog", "srd_spells")
        except (TypeError, KeyError, ValueError):
            sc = None
        rows = sc.get("spells") if isinstance(sc, Mapping) else None
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, Mapping) and row.get("id") == bare:
                    return dict(row)
    getter = getattr(catalog, "get", None)
    if callable(getter):
        for key in (f"spell:{bare}", bare):
            try:
                row = getter(key)
            except (TypeError, KeyError, ValueError):
                row = None
            if isinstance(row, Mapping) and "level" in row:
                return dict(row)
    inner = getattr(catalog, "spells", None)
    if isinstance(inner, Mapping) and isinstance(inner.get(bare), Mapping):
        return dict(inner[bare])
    if isinstance(catalog, Mapping) and isinstance(catalog.get(bare), Mapping):
        row = catalog[bare]
        if "level" in row:
            return dict(row)
    return None


def _wish_entry(bundle_or_catalog: Any) -> Mapping[str, Any] | None:
    if isinstance(bundle_or_catalog, Mapping) and "parts" in bundle_or_catalog:
        return bundle_or_catalog
    if bundle_or_catalog is not None and hasattr(bundle_or_catalog, "list"):
        return adjudication_entry(bundle_or_catalog, WISH_SPELL_ID)
    return None


def normalize_wish_cast(
    payload: Mapping[str, Any], bundle_or_catalog: Any = None, *,
    entry: Mapping[str, Any] | None = None, spells: Any = None,
) -> WishCast:
    """Validate branch / replicate / wish_text and return the parsed WishCast."""

    if not isinstance(payload, Mapping):
        raise WishRefusal("wish_branch_invalid", "wish cast payload must be an object")
    options = branch_options(entry or _wish_entry(bundle_or_catalog))
    if not options:
        options = [dict(option) for option in _DEFAULT_OPTIONS]
    raw_branch = payload.get(BRANCH_KEY)
    if not isinstance(raw_branch, str):
        raise WishRefusal("wish_branch_required", "wish requires a branch")
    option = next((row for row in options if row.get("id") == raw_branch), None)
    if option is None:
        choices = ", ".join(str(row.get("id")) for row in options)
        raise WishRefusal("wish_branch_invalid", f"wish branch must be one of: {choices}")

    raw_text = payload.get(TEXT_KEY, "")
    if option.get("route") == DUPLICATE_BRANCH:
        replicate = payload.get(REPLICATE_KEY)
        if not isinstance(replicate, Mapping):
            raise WishRefusal(
                "wish_replicate_invalid", "duplicate_spell branch requires a replicate object"
            )
        forbidden = sorted(set(replicate) & REPLICATE_FORBIDDEN_KEYS)
        if forbidden:
            raise WishRefusal(
                "wish_replicate_invalid",
                f"replicate does not allow field: {forbidden[0]}",
            )
        spell_ref = replicate.get("spell_ref")
        if (
            not isinstance(spell_ref, str)
            or not spell_ref.startswith("spell:")
            or not spell_ref.removeprefix("spell:")
        ):
            raise WishRefusal(
                "wish_replicate_invalid", "replicate.spell_ref must be a spell ref"
            )
        lookup = spells if spells is not None else bundle_or_catalog
        spell = spell_from_catalog(lookup, spell_ref)
        if spell is None:
            raise WishRefusal(
                "wish_replicate_invalid", "replicate.spell_ref is not in the spell catalog"
            )
        level = spell.get("level")
        if isinstance(level, bool) or not isinstance(level, int) or level < 0:
            raise WishRefusal("wish_replicate_invalid", "replicated spell has no valid level")
        max_level = int(option.get("max_spell_level") or MAX_REPLICATE_LEVEL)
        if level > max_level:
            raise WishRefusal(
                "wish_replicate_level_too_high",
                f"wish can only duplicate spells of level {max_level} or lower",
            )
        if raw_text is not None and not isinstance(raw_text, str):
            raise WishRefusal("wish_text_not_allowed", "duplicate branch does not take wish_text")
        if isinstance(raw_text, str) and raw_text.strip():
            raise WishRefusal("wish_text_not_allowed", "duplicate branch does not take wish_text")
        return WishCast(branch=raw_branch, option=dict(option), replicate=dict(replicate), wish_text="")

    if REPLICATE_KEY in payload:
        raise WishRefusal("wish_replicate_not_allowed", "replicate is only allowed on duplicate_spell")
    if not isinstance(raw_text, str):
        raise WishRefusal("wish_statement_invalid", "wish_text must be a string")
    text = raw_text.strip()
    if len(text) > MAX_WISH_TEXT:
        raise WishRefusal(
            "wish_statement_too_long", f"wish_text must be at most {MAX_WISH_TEXT} characters"
        )
    if str(option.get("player_text") or "optional") == "required" and not text:
        raise WishRefusal(
            "wish_statement_required", "this wish branch requires a wish_text statement"
        )
    return WishCast(branch=raw_branch, option=dict(option), replicate=None, wish_text=text)


def replicate_spell_ref(wish_cast: WishCast) -> str:
    return str((wish_cast.replicate or {}).get("spell_ref") or WISH_SPELL_REF)


def replicated_cast_intent(
    wish_cast: WishCast, *, actor_id: str, slot_level: int,
) -> dict[str, Any]:
    base = dict(wish_cast.replicate or {})
    return {
        **base,
        "type": "cast_spell",
        "actor_id": str(actor_id),
        "spell_ref": replicate_spell_ref(wish_cast),
        "slot_level": int(slot_level),
    }


def wish_damage_dice(level: int) -> int:
    return max(0, int(level))


def roll_stress(rng: Any) -> tuple[list[int], int, int, bool]:
    """Fixed order: 2d4 for Strength duration, then d100 for Wish lock."""

    first = int(rng.randint(1, 4))
    second = int(rng.randint(1, 4))
    lock_roll = int(rng.randint(1, 100))
    return [first, second], first + second, lock_roll, lock_roll <= LOCK_PERCENT


def wish_locked_in(conditions: Any) -> bool:
    return isinstance(conditions, Mapping) and LOCKED_CONDITION in conditions


def wish_stress_condition_events(
    actor_id: str, branch: str, *, cast_minute: int, rng: Any,
) -> list[dict[str, Any]]:
    rolls, days, lock_roll, locked = roll_stress(rng)
    events: list[dict[str, Any]] = [
        {
            "type": "condition.applied",
            "target_id": str(actor_id),
            "condition": STRESS_CONDITION,
            "source": WISH_SPELL_REF,
            "source_spell_ref": WISH_SPELL_REF,
            "branch": str(branch),
            "strength_rolls": list(rolls),
            "strength_days": int(days),
            "lock_roll": int(lock_roll),
            "wish_locked": bool(locked),
        },
        {
            "type": "condition.applied",
            "target_id": str(actor_id),
            "condition": WEAKNESS_CONDITION,
            "source": WISH_SPELL_REF,
            "applied_at_minute": int(cast_minute),
            "expires_at_minute": int(cast_minute) + int(days) * 1440,
        },
    ]
    if locked:
        events.append({
            "type": "condition.applied",
            "target_id": str(actor_id),
            "condition": LOCKED_CONDITION,
            "source": WISH_SPELL_REF,
        })
    return events


def apply_wish_long_rest(
    conditions: dict[str, Any], *, now_minute: int | None = None,
) -> list[dict[str, Any]]:
    """Shorten ``wish_weakness`` by 2 days on a Long Rest (called in-place)."""

    meta = conditions.get(WEAKNESS_CONDITION)
    if not isinstance(meta, dict):
        return []
    deadline = meta.get("expires_at_minute")
    if isinstance(deadline, bool) or not isinstance(deadline, int):
        return []
    applied = meta.get("applied_at_minute")
    floor = applied if isinstance(applied, int) and not isinstance(applied, bool) else 0
    if isinstance(now_minute, int) and not isinstance(now_minute, bool):
        floor = max(floor, now_minute)
    after = int(deadline) - LONG_REST_RECOVERY_MINUTES
    if after <= floor:
        conditions.pop(WEAKNESS_CONDITION, None)
        return [{
            "type": "wish_weakness_ended",
            "condition": WEAKNESS_CONDITION,
            "before": deadline,
            "after": after,
        }]
    meta["expires_at_minute"] = after
    return [{
        "type": "reduce_wish_weakness",
        "condition": WEAKNESS_CONDITION,
        "before": deadline,
        "after": after,
    }]


def validate_condition_effect_fields(
    entry: Mapping[str, Any], condition_id: str, error_cls: type[Exception] = ValueError,
) -> None:
    if entry.get("passive_marker") is not None and entry.get("passive_marker") is not True:
        raise error_cls(f"passive_marker must be true: {condition_id}")
    value = entry.get("ability_score_cap")
    if value is None:
        return
    if not isinstance(value, Mapping) or not value:
        raise error_cls(f"ability_score_cap must be a non-empty object: {condition_id}")
    for ability, score in value.items():
        if (
            not isinstance(ability, str)
            or ability not in _ABILITIES
            or isinstance(score, bool)
            or not isinstance(score, int)
            or not 1 <= score <= 30
        ):
            raise error_cls(
                f"ability_score_cap entries must map ability ids to 1..30: {condition_id}"
            )


def _concentration_after(
    actor_view: Mapping[str, Any], cast_events: list[dict[str, Any]], actor_id: str,
) -> Any:
    current = actor_view.get("concentration")
    for event in cast_events:
        if str(event.get("actor_id") or "") != str(actor_id):
            continue
        etype = str(event.get("type") or "")
        if etype == "dnd2024.concentration.ended":
            current = None
        elif etype == "dnd2024.concentration.started":
            current = {
                "spell_ref": event.get("spell_ref"),
                "target_ids": list(event.get("target_ids") or []),
                **({"extended": True} if event.get("extended") else {}),
            }
    return current


def _hp_after(
    actor_view: Mapping[str, Any], cast_events: list[dict[str, Any]], actor_id: str,
) -> int:
    hp = int(actor_view.get("hp", 0) or 0)
    max_hp = int(actor_view.get("max_hp", hp) or hp)
    temp_hp = int(actor_view.get("temp_hp", 0) or 0)
    for event in cast_events:
        if (
            str(event.get("type") or "") != "resource.changed"
            or str(event.get("resource") or "") != "hp"
            or str(event.get("target_id") or "") != str(actor_id)
        ):
            continue
        delta = int(event.get("delta") or 0)
        if delta < 0 and temp_hp > 0 and not event.get("healing") and not event.get("unpreventable"):
            absorbed = min(temp_hp, -delta)
            temp_hp -= absorbed
            delta += absorbed
        hp = max(0, min(max_hp, hp + delta))
    return hp


def wish_stress_tail_events(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_view: Mapping[str, Any],
    cast_events: list[dict[str, Any]], *, slot_level: int, base_level: int, rng: Any,
) -> list[dict[str, Any]]:
    """Necrotic 1d10/spell level after a spell cast under Wish stress."""

    actor_id = str(actor_view.get("actor_id") or "")
    if not actor_id:
        return []
    canonical = engine._canonical_for_actor(instance, actor_id) or {}
    stressed = STRESS_CONDITION in (canonical.get("conditions") or {}) or any(
        event.get("type") == "condition.applied"
        and event.get("condition") == STRESS_CONDITION
        and str(event.get("target_id") or "") == actor_id
        for event in cast_events
    )
    if not stressed:
        return []
    level = int(slot_level) if int(slot_level) > 0 else max(0, int(base_level or 0))
    if level <= 0:
        return []
    rolls = [int(rng.randint(1, DAMAGE_DIE)) for _ in range(level)]
    damage = sum(rolls)
    if damage <= 0:
        return []
    damage_event = {
        "type": "resource.changed",
        "resource": "hp",
        "target_id": actor_id,
        "delta": -damage,
        "amount": damage,
        "damage_type": "necrotic",
        "rolls": rolls,
        "reason": STRESS_REASON,
        "unpreventable": True,
    }
    concentration = _concentration_after(actor_view, cast_events, actor_id)
    conc_events: list[dict[str, Any]] = []
    if concentration:
        hp_remaining = _hp_after(actor_view, cast_events, actor_id) - damage
        if hp_remaining <= 0:
            conc_events = [{
                "type": "dnd2024.concentration.ended",
                "actor_id": actor_id,
                "reason": "incapacitated",
            }]
        else:
            conc_events = engine._concentration_events(
                instance, dict(combat), {**dict(actor_view), "concentration": concentration},
                damage, rng,
                allow_reroll_window=str(combat.get("status") or "") == "active",
            )
    return [damage_event, *conc_events]


__all__ = [
    "BRANCH_KEY",
    "DAMAGE_DIE",
    "DUPLICATE_BRANCH",
    "GM_TEXT_ROUTE",
    "ITEM_REPLICATE_ALLOWED_KEYS",
    "LOCKED_CONDITION",
    "LOCK_PERCENT",
    "LONG_REST_RECOVERY_MINUTES",
    "MAX_REPLICATE_LEVEL",
    "MAX_WISH_TEXT",
    "REPLICATE_FORBIDDEN_KEYS",
    "REPLICATE_KEY",
    "STRENGTH_DAYS",
    "STRENGTH_SCORE",
    "STRESS_CONDITION",
    "TEXT_KEY",
    "WEAKNESS_CONDITION",
    "WISH_INTENT_KEYS",
    "WISH_SPELL_ID",
    "WISH_SPELL_REF",
    "WishCast",
    "WishRefusal",
    "apply_wish_long_rest",
    "has_wish_keys",
    "is_wish_entry",
    "normalize_wish_cast",
    "replicated_cast_intent",
    "replicate_spell_ref",
    "roll_stress",
    "spell_from_catalog",
    "validate_condition_effect_fields",
    "wish_damage_dice",
    "wish_locked_in",
    "wish_stress_condition_events",
    "wish_stress_tail_events",
]
