"""Read side of the rules-option envelope.

Two rules, and they are asymmetric on purpose:

* **The store holds only non-default values.**  A missing key means "default",
  so adding a new option never needs a state migration, and an old save is
  readable by definition.  ``revision`` exists for cache invalidation and the
  change event, not for optimistic concurrency.
* **Reads fail soft.**  A value written by a newer build, or by a pack that has
  since been uninstalled, degrades to the catalog default and is reported by
  :func:`degraded_options`.  Raising here would make an existing save
  unopenable; silently pretending the value still applies would make the table
  believe a rule is on when it is not.

Writes are the opposite: unknown keys, unknown values and out-of-range numbers
are rejected rather than coerced.  See ``validate_option_change``.
"""

from __future__ import annotations

from typing import Any

from src.engine.modules import ruleset_runtime

from .catalog import CATALOG, OPTIONS_BY_KEY, RulesOptionEntry

OPTIONS_SCHEMA_VERSION = 1

_MISSING = object()


def effective_value(entry: RulesOptionEntry, value: Any) -> Any:
    """The catalog's own object for ``value``, or ``_MISSING``.

    Returning the *catalog's* object rather than the stored one is not
    pedantry: ``4.0 == 4``, so a hand-edited save that serialised ``die`` as a
    float would otherwise read as usable and later reach ``randint`` as a
    float.  Match by equality, hand back the declared value, and the type is
    right by construction.
    """

    for candidate in entry["supported"]:
        if candidate == value:
            return candidate
    return _MISSING


def default_option_values() -> dict[str, str | int]:
    """Every declared default, in catalog order."""

    return {entry["key"]: entry["default"] for entry in CATALOG}


def empty_options_state() -> dict[str, Any]:
    """A fresh options slot: versioned, zero revisions, no overrides."""

    return {"schema_version": OPTIONS_SCHEMA_VERSION, "revision": 0, "values": {}}


def raw_option_values(instance: Any) -> dict[str, Any]:
    """The stored overrides, without validation or degradation."""

    return raw_option_values_from_state(ruleset_runtime.read_state(instance))


def raw_option_values_from_state(state: dict[str, Any]) -> dict[str, Any]:
    """Same as :func:`raw_option_values`, for a state the caller already read."""

    options = state.get("options")
    if not isinstance(options, dict):
        return {}
    values = options.get("values")
    return values if isinstance(values, dict) else {}


def option_values(instance: Any) -> dict[str, str | int]:
    """Every option's effective value, defaults filled in.

    One state read per call so a caller that needs three keys does not pay for
    three projections.  ``ruleset_runtime.read_state`` deep-copies the whole
    slot including the event ledger, so repeating it inside a per-attack path
    is measurable; callers on a hot path should pass the result down instead.
    """

    return option_values_from_state(ruleset_runtime.read_state(instance))


def option_values_from_state(state: dict[str, Any]) -> dict[str, str | int]:
    """Same as :func:`option_values`, for a state the caller already read."""

    options = state.get("options")
    stored = options.get("values") if isinstance(options, dict) else None
    if not isinstance(stored, dict):
        stored = {}
    effective: dict[str, str | int] = {}
    for entry in CATALOG:
        usable = effective_value(entry, stored.get(entry["key"], entry["default"]))
        effective[entry["key"]] = entry["default"] if usable is _MISSING else usable
    return effective


def stored_option_value(state: dict[str, Any], key: str) -> str | int:
    """The effective value of one option, from a state the caller already read.

    Same degradation as :func:`option_value`; the write path uses this so the
    ``from`` it reports in a change event is the value the table is actually
    looking at, not the raw override left behind by a build that has since
    stopped accepting it.
    """

    entry = _entry(key)
    options = state.get("options")
    values = options.get("values") if isinstance(options, dict) else None
    stored = values.get(str(key)) if isinstance(values, dict) else None
    usable = effective_value(entry, entry["default"] if stored is None else stored)
    return entry["default"] if usable is _MISSING else usable


def raw_stored_option(state: dict[str, Any], key: str) -> Any | None:
    """The override as written, or ``None`` when the save carries none.

    No catalog value is ``None``, so the absence marker is unambiguous.  The
    write path needs it to tell "already this value" apart from "already this
    value *and* a stale override that this build refuses to apply".
    """

    options = state.get("options")
    values = options.get("values") if isinstance(options, dict) else None
    return values.get(str(key)) if isinstance(values, dict) else None


def option_value(instance: Any, key: str) -> str | int:
    """The effective value of one option.

    ``KeyError`` for a key that is not in the catalog: that is a programming
    error at the call site, not a table configuration.  A stored value the
    catalog no longer accepts degrades to the default instead of raising --
    the save is a historical fact and must stay openable.
    """

    entry = _entry(key)
    stored = raw_option_values(instance)
    usable = effective_value(entry, stored.get(key, entry["default"]))
    return entry["default"] if usable is _MISSING else usable


def degraded_options(instance: Any) -> list[str]:
    """Keys whose stored value is not usable by this build.

    Covers both shapes of rot: a key this catalog does not know at all, and a
    key it knows but whose stored value it no longer accepts.  Both keep the
    save openable and both must be shown to the table -- a rule that silently
    stopped applying is worse than one that visibly fell back.

    Only the second shape is clearable through the intent surface.  Writing a
    legal value drops the override (``apply_option_change`` removes the key
    when it equals the default), but ``validate_option_change`` refuses a key
    it does not know, so an unknown key left behind by a newer build keeps
    being reported until something edits the save directly.  That asymmetry is
    the point: the alternative is a write path that can be told to delete
    arbitrary keys.
    """

    degraded: list[str] = []
    for key, value in raw_option_values(instance).items():
        entry = OPTIONS_BY_KEY.get(str(key))
        if entry is None or effective_value(entry, value) is _MISSING:
            degraded.append(str(key))
    return sorted(degraded)


def _entry(key: str) -> RulesOptionEntry:
    try:
        return OPTIONS_BY_KEY[key]
    except KeyError:
        raise KeyError(f"unknown rules option: {key}") from None


def rules_options_view(
    instance: Any, state: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Every option as the table may see it: key, current value, and what else
    the catalog would accept.

    This is a projection, not the store: it carries the defaults and the value
    vocabulary so a settings panel can render without a second request, and it
    is safe for the whole table.  "The GM turned something on" is not a secret
    -- an unexplained change to the numbers is what makes players suspect the
    engine is cheating on someone's behalf.

    ``state`` is for a caller that already holds one: ``gameplay_view`` reads
    the slot once and then builds this view, and reading it again here would
    deep-copy the whole event ledger a second time for three small keys.
    """

    stored = (
        raw_option_values_from_state(state) if state is not None
        else raw_option_values(instance)
    )
    view: list[dict[str, Any]] = []
    for entry in CATALOG:
        usable = effective_value(entry, stored.get(entry["key"], entry["default"]))
        value = entry["default"] if usable is _MISSING else usable
        view.append({
            "key": entry["key"],
            "kind": entry["kind"],
            "value": value,
            "default": entry["default"],
            "values": list(entry["values"]),
            "supported": list(entry["supported"]),
            "origin": entry["origin"],
            "degraded": usable is _MISSING,
        })
    return view
