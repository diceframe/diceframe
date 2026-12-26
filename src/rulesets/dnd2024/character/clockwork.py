"""Clockwork devices: the Rock Gnome's created Tiny objects (Gnomish Lineage).

A Rock Gnome can spend 10 minutes casting *Prestidigitation* to create a Tiny
clockwork device (AC 5, 1 HP).  Each device is fixed to one Prestidigitation
effect (and, when that effect has inner choices, one option) at creation; it
lasts 8 hours, can be activated with a Bonus Action and a touch by its creator
or another creature, and can be dismantled with a touch as a Utilize action.
At most three such devices exist at a time.

The device is a character-scoped record on the canonical character
(``ruleset_character.clockwork_devices``), not a combat object: its lifetime
spans fights and rests.  Everything here is pure -- no state, no dice and no
import of the combat package; the combat and field layers turn these records
into events and capability views.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: Canonical character key holding one character's clockwork devices.
CLOCKWORK_DEVICES_KEY = "clockwork_devices"

#: Prestidigitation effects a device may reproduce.  An empty tuple means the
#: effect has no inner choice; the function code is then the bare effect id.
#: A choice is fixed when the device is created (SRD: "If the chosen effect has
#: options within it, you choose one of those options for the device when you
#: create it").
CLOCKWORK_DEVICE_FUNCTIONS: dict[str, tuple[str, ...]] = {
    "sensory_effect": (),
    "fire_play": ("ignite", "snuff"),
    "clean_or_soil": ("clean", "soil"),
    "minor_sensation": ("chill", "warm", "flavor"),
    "magic_mark": ("color", "mark", "symbol"),
    "minor_creation": ("trinket", "image"),
}

#: Sizes a clockwork device declaration may state.
CLOCKWORK_DEVICE_SIZES = ("tiny",)

#: Declared positive-integer fields of a ``clockwork_device`` effect.
CLOCKWORK_DEVICE_COUNT_KEYS = (
    "minutes", "lifetime_minutes", "max_devices", "armor_class", "hit_points",
)


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def clockwork_function_codes() -> tuple[str, ...]:
    """Every legal device function code, in declaration order."""

    codes: list[str] = []
    for effect, options in CLOCKWORK_DEVICE_FUNCTIONS.items():
        if options:
            codes.extend(f"{effect}:{option}" for option in options)
        else:
            codes.append(effect)
    return tuple(codes)


def clockwork_function_code(effect: str, option: str = "") -> str:
    """The canonical function code for one effect/option pair."""

    return f"{effect}:{option}" if option else str(effect)


def parse_clockwork_function(raw: Any) -> tuple[str, str] | None:
    """``(effect, option)`` for one legal function code, or ``None``.

    The code is the chain's persisted form: ``fire_play:ignite`` for an effect
    with inner choices, the bare effect id (``sensory_effect``) otherwise.  A
    malformed code fails closed instead of being guessed into the closest
    effect.
    """

    if not isinstance(raw, str) or not raw:
        return None
    effect, separator, option = raw.partition(":")
    options = CLOCKWORK_DEVICE_FUNCTIONS.get(effect)
    if options is None:
        return None
    if not options:
        return (effect, "") if not separator else None
    if not separator or option not in options:
        return None
    return (effect, option)


def is_clockwork_function(raw: Any) -> bool:
    return parse_clockwork_function(raw) is not None


def clockwork_device_problem(effect: Mapping[str, Any]) -> str:
    """The first declaration problem of a ``clockwork_device`` effect, or ``""``."""

    for key in CLOCKWORK_DEVICE_COUNT_KEYS:
        if not _positive_int(effect.get(key)):
            return f"{key} must be a positive integer"
    size = effect.get("size")
    if not isinstance(size, str) or size not in CLOCKWORK_DEVICE_SIZES:
        return "size must be a known size"
    return ""


def clockwork_devices(character: Any) -> dict[str, dict[str, Any]]:
    """The raw device records stored on one canonical character."""

    raw = character.get(CLOCKWORK_DEVICES_KEY) if isinstance(character, Mapping) else None
    if not isinstance(raw, Mapping):
        return {}
    return {
        str(key): dict(value)
        for key, value in raw.items()
        if isinstance(value, Mapping)
    }


def device_expires_at(record: Mapping[str, Any]) -> int | None:
    value = record.get("expires_at")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return int(value)


def clockwork_device_live(record: Mapping[str, Any], now_minutes: int) -> bool:
    """Whether a device record is still in existence at ``now_minutes``."""

    expires = device_expires_at(record)
    return expires is not None and int(now_minutes) < expires


def live_clockwork_devices(
    character: Any, now_minutes: int,
) -> dict[str, dict[str, Any]]:
    """One character's unexpired devices (a corrupt deadline fails closed)."""

    return {
        key: row
        for key, row in clockwork_devices(character).items()
        if clockwork_device_live(row, now_minutes)
    }


def next_clockwork_device_id(character: Any, owner_uid: str) -> str:
    """A deterministic new device id, unique across characters."""

    prefix = f"clockwork_device:{str(owner_uid)}:"
    highest = 0
    for key in clockwork_devices(character):
        if not key.startswith(prefix):
            continue
        tail = key[len(prefix):]
        if tail.isdigit():
            highest = max(highest, int(tail))
    return f"{prefix}{highest + 1}"


def clockwork_device_record(
    *,
    device_id: str,
    effect: str,
    option: str,
    created_at: int,
    lifetime_minutes: int,
    armor_class: int,
    hit_points: int,
    size: str,
    source_ref: str,
) -> dict[str, Any]:
    """The canonical record one creation writes."""

    created = int(created_at)
    return {
        "id": str(device_id),
        "effect": str(effect),
        "option": str(option),
        "created_at": created,
        "expires_at": created + int(lifetime_minutes),
        "armor_class": int(armor_class),
        "hit_points": int(hit_points),
        "size": str(size),
        "source_ref": str(source_ref),
    }


__all__ = [
    "CLOCKWORK_DEVICES_KEY",
    "CLOCKWORK_DEVICE_COUNT_KEYS",
    "CLOCKWORK_DEVICE_FUNCTIONS",
    "CLOCKWORK_DEVICE_SIZES",
    "clockwork_device_live",
    "clockwork_device_problem",
    "clockwork_device_record",
    "clockwork_devices",
    "clockwork_function_code",
    "clockwork_function_codes",
    "device_expires_at",
    "is_clockwork_function",
    "live_clockwork_devices",
    "next_clockwork_device_id",
    "parse_clockwork_function",
]
