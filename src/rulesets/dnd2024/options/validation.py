"""Write side of the rules-option envelope: the guard, and the stable codes.

The asymmetry with :mod:`values` is deliberate.  A read degrades because a save
is a historical fact and must stay openable; a **write** is a fresh claim, so
anything the catalog cannot honour is rejected outright.  Silently clamping
``die`` to 8 or ignoring an unknown key would produce the worst of both worlds:
the table believes a rule is configured and nothing changes.

Each rejection carries a stable ``code``.  The web layer turns an intent error's
``str()`` into a message, and the front end matches on those strings, so the
code travels as a prefix rather than relying on prose that will be reworded.
"""

from __future__ import annotations

from typing import Any

from .catalog import OPTIONS_BY_KEY
from .values import (
    OPTIONS_SCHEMA_VERSION,
    raw_stored_option,
    stored_option_value,
)

UNKNOWN_KEY = "RULES_OPTION_UNKNOWN_KEY"
UNSUPPORTED_VALUE = "RULES_OPTION_UNSUPPORTED_VALUE"
INVALID_VALUE = "RULES_OPTION_INVALID_VALUE"
LOCKED_IN_COMBAT = "RULES_OPTION_LOCKED_IN_COMBAT"
GM_ONLY = "RULES_OPTION_GM_ONLY"


class RulesOptionError(ValueError):
    """A rejected option write, carrying the stable code the client matches."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code

    def __str__(self) -> str:
        return f"{self.code}: {super().__str__()}"


def require_gm(*, is_gm: bool) -> None:
    """Reject a table-rule write from anyone but the GM.

    Permission is a campaign fact, so the check happens where the intent is
    validated; the *code* lives here with the others so the client has one
    vocabulary to match.  Two failures that look identical to the player ("the
    button did nothing") must not be reported with the same string.
    """

    if not is_gm:
        raise RulesOptionError(GM_ONLY, "only the GM can change table rules")


def next_revision(state: dict[str, Any]) -> int:
    """The revision a successful change would carry (it only grows on a change)."""

    options = state.get("options")
    if not isinstance(options, dict):
        return 1
    revision = options.get("revision", 0)
    return (revision if type(revision) is int else 0) + 1


def validate_option_change(
    state: dict[str, Any], *, key: str, value: Any,
) -> int:
    """Check one write against the catalog, returning its ``revision``.

    Order matters: the key must exist, then the value must be a legal *shape*
    for that key, then it must be a supported value, then the combat guard.  A
    wrong type reported as "unsupported value" would send a client looking for
    a missing option instead of a malformed one.
    """

    entry = OPTIONS_BY_KEY.get(str(key))
    if entry is None:
        raise RulesOptionError(UNKNOWN_KEY, f"unknown rules option: {key}")

    if entry["kind"] == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise RulesOptionError(INVALID_VALUE, f"{key} expects an integer")
    elif not isinstance(value, str):
        raise RulesOptionError(INVALID_VALUE, f"{key} expects a string")

    if value not in entry["supported"]:
        raise RulesOptionError(
            UNSUPPORTED_VALUE, f"{key} does not accept {value!r}",
        )

    combat = state.get("combat")
    if (
        entry["affects_active_combat"]
        and isinstance(combat, dict)
        and str(combat.get("status") or "") == "active"
    ):
        # 夹击技术上可以中途开（只影响之后的攻击），但不允许会更省事、更好解释：
        # 否则玩家会问"上一轮那次为什么没有优势"，而"那时候还没开"在桌上听起来
        # 像临时改规则。
        raise RulesOptionError(
            LOCKED_IN_COMBAT, f"{key} cannot change while combat is active",
        )

    return next_revision(state)


def option_change_event(
    state: dict[str, Any], *, key: str, value: Any, submitted_by: str,
) -> dict[str, Any] | None:
    """The change event, or ``None`` when the write is a no-op.

    Key order is part of the event contract: ``type, option_key, from, to, by,
    revision``.  A repeated write does not raise and does not emit: the table
    asked for a state it already has, so there is nothing to record and nothing
    for the UI to invalidate.

    One exception, and it is not a no-op in disguise: a save may still hold an
    override this build refuses to apply (``opposite_sides`` written by a newer
    build).  Its *effective* value is already the default, so an idempotence
    check on the effective value alone would never let the table clear it, and
    the "fell back to the default" notice would stay forever.  Matching the
    stored override too makes writing the default the one action that cleans it.
    """

    effective = _current(state, key)
    if effective == value and raw_stored_option(state, key) in (None, value):
        return None
    return {
        "type": "dnd2024.rules.option_changed",
        "option_key": str(key),
        "from": effective,
        "to": value,
        "by": str(submitted_by),
        "revision": next_revision(state),
    }


def apply_option_change(state: dict[str, Any], event: dict[str, Any]) -> None:
    """Reduce one change event into the state's options slot.

    Writing a value back to its default *removes* the override instead of
    storing it, so the slot keeps its one invariant: it holds only what differs
    from the default.  Without that, clearing a stale override (see
    :func:`option_change_event`) would trade a value this build rejects for a
    redundant copy of the default, and "no key" would stop meaning "default".
    """

    options = state.get("options")
    if not isinstance(options, dict):
        options = {"schema_version": OPTIONS_SCHEMA_VERSION, "revision": 0, "values": {}}
        state["options"] = options
    values = options.get("values")
    if not isinstance(values, dict):
        values = {}
        options["values"] = values
    key = str(event["option_key"])
    entry = OPTIONS_BY_KEY.get(key)
    if entry is not None and event["to"] == entry["default"]:
        values.pop(key, None)
    else:
        values[key] = event["to"]
    revision = event.get("revision")
    options["revision"] = int(revision) if type(revision) is int else 0


def _current(state: dict[str, Any], key: str) -> Any:
    return stored_option_value(state, key)
