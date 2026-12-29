"""Reader and load-time validator for open spell adjudication declarations.

A ``spell_adjudication`` entry describes the branches of a cast that are not
settled by ``spell_effects``:

* ``auto_fact`` parts carry deterministic scene / long-effect facts that the
  engine applies as part of the cast;
* an optional ``gm_text`` part opens one free-text request for the GM.

Every entry is validated at bundle load.  The declaration is presentation /
adjudication metadata, never a combat ``spell_effects`` row: it does not change
the spell catalog count and mechanics never read prose from it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

ADJUDICATION_KIND = "spell_adjudication"
ADJUDICATION_KINDS = frozenset({ADJUDICATION_KIND})
MAX_HINT = 400
MAX_PARTS = 8
MAX_TARGETS = 8

TARGET_KINDS = frozenset({"self", "object", "place", "creature", "other"})
AUTO_FACT_SLOTS = frozenset({
    "scene.light_sources",
    "scene.ambient_light",
    "scene.object_effects",
    "scene.area_effects",
    "caster.long_effect",
    "target.long_effect",
})
AUTO_FACT_TARGETS = frozenset({"caster", "declared", "scene"})
VISIBILITIES = frozenset({"public", "gm"})
FORBIDDEN_KEYS = frozenset({
    "python", "javascript", "script", "code", "eval", "module", "callable",
})
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")

_ENTRY_FIELDS = frozenset({
    "schema_version", "kind", "id", "source_ref", "automation_level", "spell",
    "hint", "targets", "parts", "content_pack",
})
_TARGET_FIELDS = frozenset({"kind", "required", "max"})
_AUTO_FACT_FIELDS = frozenset({"kind", "slot", "target", "id", "value"})
_GM_TEXT_FIELDS = frozenset({"kind"})
_LIGHT_VALUE_FIELDS = frozenset({
    "label", "radius_ft", "level", "ref", "dim_radius_ft", "duration_from",
})
_AMBIENT_VALUE_FIELDS = frozenset({"level", "visibility", "duration_from"})
_OBJECT_VALUE_FIELDS = frozenset({
    "label", "effect", "detail", "duration_from", "visibility",
})
_AREA_VALUE_FIELDS = frozenset({
    "label", "effect", "detail", "radius_ft", "duration_from", "visibility",
})
_LONG_VALUE_FIELDS = frozenset({"detail", "duration_from", "visibility"})
#: Communication entries carry one ``comm_link`` part instead of facts/text.
COMM_CHANNELS = frozenset({"sending", "bond"})
_COMM_PART_FIELDS = frozenset({
    "kind", "channel", "max_words", "block_minutes", "max_targets",
    "duration_from",
})
_EFFECT_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")


class AdjudicationConfigError(ValueError):
    """Raised when a bundled spell-adjudication declaration is malformed."""


def _text(value: Any, name: str, *, max_len: int = 120) -> str:
    if not isinstance(value, str):
        raise AdjudicationConfigError(f"{name} must be a string")
    text = value.strip()
    if not text or len(text) > max_len:
        raise AdjudicationConfigError(
            f"{name} must be 1 to {max_len} characters"
        )
    return text


def _reject_forbidden(value: Any, path: str) -> None:
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            key = str(raw_key)
            if key.endswith("_ref") or key.endswith("_refs"):
                raise AdjudicationConfigError(
                    f"{path}.{key} is not allowed in an adjudication value"
                )
            if key in FORBIDDEN_KEYS:
                raise AdjudicationConfigError(
                    f"{path}.{key} is not allowed in an adjudication value"
                )
            _reject_forbidden(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_forbidden(child, f"{path}[{index}]")


def _closed(value: Any, allowed: frozenset[str], path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise AdjudicationConfigError(f"{path} must be an object")
    out = {str(key): item for key, item in value.items()}
    extra = sorted(set(out) - allowed)
    if extra:
        raise AdjudicationConfigError(
            f"{path} has unknown field: {extra[0]!r}"
        )
    return out


def _duration_from(value: dict[str, Any], path: str) -> None:
    if "duration_from" in value and value["duration_from"] != "catalog":
        raise AdjudicationConfigError(
            f"{path}.duration_from must be 'catalog'"
        )


def _validate_light_value(value: Any, spell_id: str, path: str) -> None:
    row = _closed(value, _LIGHT_VALUE_FIELDS, path)
    radius = row.get("radius_ft")
    if isinstance(radius, bool) or not isinstance(radius, int) or not 5 <= radius <= 120:
        raise AdjudicationConfigError(
            f"{path}.radius_ft must be an integer between 5 and 120"
        )
    if row.get("level") not in {"bright", "dim"}:
        raise AdjudicationConfigError(f"{path}.level must be bright or dim")
    if row.get("dim_radius_ft") is not None:
        extra_dim = row.get("dim_radius_ft")
        if (
            isinstance(extra_dim, bool)
            or not isinstance(extra_dim, int)
            or not 0 <= extra_dim <= 300
        ):
            raise AdjudicationConfigError(
                f"{path}.dim_radius_ft must be an integer between 0 and 300"
            )
    if row.get("ref") != f"spell:{spell_id}":
        raise AdjudicationConfigError(
            f"{path}.ref must be 'spell:{spell_id}'"
        )
    if row.get("label") is not None:
        _text(row.get("label"), f"{path}.label", max_len=80)
    _duration_from(row, path)


def _validate_ambient_value(value: Any, path: str) -> None:
    row = _closed(value, _AMBIENT_VALUE_FIELDS, path)
    if row.get("level") not in {"bright", "dim", "dark"}:
        raise AdjudicationConfigError(
            f"{path}.level must be bright, dim, or dark"
        )
    if "visibility" in row and row["visibility"] not in VISIBILITIES:
        raise AdjudicationConfigError(
            f"{path}.visibility must be public or gm"
        )
    _duration_from(row, path)


def _validate_effect_value(value: Any, path: str, *, area: bool) -> None:
    row = _closed(value, _AREA_VALUE_FIELDS if area else _OBJECT_VALUE_FIELDS, path)
    effect = row.get("effect")
    if (
        not isinstance(effect, str)
        or len(effect) > 64
        or not _EFFECT_CODE_RE.fullmatch(effect)
    ):
        raise AdjudicationConfigError(
            f"{path}.effect must match [a-z0-9][a-z0-9_.-]*"
        )
    if row.get("label") is not None:
        _text(row.get("label"), f"{path}.label", max_len=80)
    if "detail" in row and not isinstance(row["detail"], Mapping):
        raise AdjudicationConfigError(f"{path}.detail must be an object")
    if area:
        radius = row.get("radius_ft")
        if isinstance(radius, bool) or not isinstance(radius, int) or not 5 <= radius <= 300:
            raise AdjudicationConfigError(
                f"{path}.radius_ft must be an integer between 5 and 300"
            )
    if "visibility" in row and row["visibility"] not in VISIBILITIES:
        raise AdjudicationConfigError(
            f"{path}.visibility must be public or gm"
        )
    _duration_from(row, path)


def _validate_long_value(value: Any, path: str) -> None:
    row = _closed(value, _LONG_VALUE_FIELDS, path)
    if "detail" in row and not isinstance(row["detail"], Mapping):
        raise AdjudicationConfigError(f"{path}.detail must be an object")
    if "visibility" in row and row["visibility"] not in VISIBILITIES:
        raise AdjudicationConfigError(
            f"{path}.visibility must be public or gm"
        )
    _duration_from(row, path)


def _validate_auto_fact(part: Any, spell_id: str, *, required: bool, path: str) -> None:
    row = _closed(part, _AUTO_FACT_FIELDS, path)
    slot = row.get("slot")
    if slot not in AUTO_FACT_SLOTS:
        raise AdjudicationConfigError(
            f"{path}.slot must be one of {sorted(AUTO_FACT_SLOTS)}"
        )
    target = row.get("target")
    if target not in AUTO_FACT_TARGETS:
        raise AdjudicationConfigError(
            f"{path}.target must be one of {sorted(AUTO_FACT_TARGETS)}"
        )
    if target == "declared" and not required:
        raise AdjudicationConfigError(
            f"{path}.target 'declared' requires targets.required to be true"
        )
    fact_id = row.get("id")
    if not isinstance(fact_id, str) or not _ID_RE.fullmatch(fact_id) or len(fact_id) > 120:
        raise AdjudicationConfigError(
            f"{path}.id must match [a-z0-9][a-z0-9_.-]*"
        )
    value = row.get("value")
    if not isinstance(value, Mapping):
        raise AdjudicationConfigError(f"{path}.value must be an object")
    _reject_forbidden(value, f"{path}.value")
    if slot == "scene.light_sources":
        _validate_light_value(value, spell_id, f"{path}.value")
    elif slot == "scene.ambient_light":
        _validate_ambient_value(value, f"{path}.value")
    elif slot in {"scene.object_effects", "scene.area_effects"}:
        _validate_effect_value(
            value, f"{path}.value", area=slot == "scene.area_effects",
        )
    else:
        _validate_long_value(value, f"{path}.value")


def _validate_comm_part(part: Any, path: str) -> None:
    """Validate the single ``comm_link`` part of a communication spell."""

    row = _closed(part, _COMM_PART_FIELDS, path)
    channel = row.get("channel")
    if channel not in COMM_CHANNELS:
        raise AdjudicationConfigError(
            f"{path}.channel must be one of {sorted(COMM_CHANNELS)}"
        )
    if channel == "sending":
        if "duration_from" in row:
            raise AdjudicationConfigError(
                f"{path}.duration_from is not allowed for a sending entry"
            )
        words = row.get("max_words")
        if isinstance(words, bool) or not isinstance(words, int) or not 1 <= words <= 100:
            raise AdjudicationConfigError(
                f"{path}.max_words must be an integer between 1 and 100"
            )
        block = row.get("block_minutes")
        if isinstance(block, bool) or not isinstance(block, int) or not 1 <= block <= 1440:
            raise AdjudicationConfigError(
                f"{path}.block_minutes must be an integer between 1 and 1440"
            )
        return
    if "max_words" in row or "block_minutes" in row:
        raise AdjudicationConfigError(
            f"{path}.max_words / block_minutes are not allowed for a bond entry"
        )
    targets = row.get("max_targets")
    if isinstance(targets, bool) or not isinstance(targets, int) or not 1 <= targets <= MAX_TARGETS:
        raise AdjudicationConfigError(
            f"{path}.max_targets must be an integer between 1 and {MAX_TARGETS}"
        )
    _duration_from(row, path)


def comm_part(entry: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The communication part of an adjudication entry, or ``None``."""

    if not isinstance(entry, Mapping):
        return None
    for part in entry.get("parts") or ():
        if isinstance(part, Mapping) and part.get("kind") == "comm_link":
            return dict(part)
    return None


def validate_adjudication_entry(entry: Mapping[str, Any], spell_ids: set[str] | frozenset[str]) -> None:
    """Validate one declaration against the 339-spell catalog ids."""

    name = "spell_adjudication"
    row = _closed(entry, _ENTRY_FIELDS, name)
    if row.get("schema_version") != 1:
        raise AdjudicationConfigError("schema_version must be 1")
    if row.get("kind") != ADJUDICATION_KIND:
        raise AdjudicationConfigError(f"kind must be {ADJUDICATION_KIND!r}")
    if row.get("automation_level") != "guided":
        raise AdjudicationConfigError("automation_level must be 'guided'")
    spell_id = row.get("id")
    if not isinstance(spell_id, str) or not _ID_RE.fullmatch(spell_id):
        raise AdjudicationConfigError("id must match [a-z0-9][a-z0-9_.-]*")
    if spell_id not in spell_ids:
        raise AdjudicationConfigError(f"id is not a catalog spell: {spell_id!r}")
    if row.get("spell") != spell_id:
        raise AdjudicationConfigError("spell must equal id")
    _text(row.get("source_ref"), "source_ref")
    hint = row.get("hint")
    if not isinstance(hint, str) or not hint.strip() or len(hint.strip()) > MAX_HINT:
        raise AdjudicationConfigError(
            f"hint must be 1 to {MAX_HINT} characters"
        )
    targets = _closed(row.get("targets"), _TARGET_FIELDS, "targets")
    kind = targets.get("kind")
    if kind not in TARGET_KINDS:
        raise AdjudicationConfigError(
            f"targets.kind must be one of {sorted(TARGET_KINDS)}"
        )
    required = targets.get("required")
    if not isinstance(required, bool):
        raise AdjudicationConfigError("targets.required must be a boolean")
    expected_required = kind != "self"
    if required is not expected_required:
        raise AdjudicationConfigError(
            "targets.required must be false for self and true otherwise"
        )
    maximum = targets.get("max")
    if (
        isinstance(maximum, bool)
        or not isinstance(maximum, int)
        or not 1 <= maximum <= MAX_TARGETS
    ):
        raise AdjudicationConfigError(
            f"targets.max must be an integer between 1 and {MAX_TARGETS}"
        )
    parts = row.get("parts")
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise AdjudicationConfigError(
            f"parts must be an array of 1 to {MAX_PARTS} entries"
        )
    gm_text_count = 0
    comm_count = 0
    for index, part in enumerate(parts):
        path = f"parts[{index}]"
        if not isinstance(part, Mapping):
            raise AdjudicationConfigError(f"{path} must be an object")
        part_kind = part.get("kind")
        if part_kind == "gm_text":
            _closed(part, _GM_TEXT_FIELDS, path)
            gm_text_count += 1
            continue
        if part_kind == "auto_fact":
            _validate_auto_fact(part, spell_id, required=required, path=path)
            continue
        if part_kind == "comm_link":
            _validate_comm_part(part, path)
            comm_count += 1
            continue
        raise AdjudicationConfigError(
            f"{path}.kind must be 'auto_fact', 'gm_text' or 'comm_link'"
        )
    if gm_text_count > 1:
        raise AdjudicationConfigError("at most one gm_text part is allowed")
    if comm_count:
        if comm_count > 1 or len(parts) != 1:
            raise AdjudicationConfigError(
                "a communication entry carries exactly one comm_link part and no other parts"
            )
        comm = comm_part({"parts": parts}) or {}
        if comm.get("channel") == "bond":
            max_targets = int(parts[0].get("max_targets") or 0)
            if max_targets > maximum:
                raise AdjudicationConfigError(
                    "comm_link.max_targets must not exceed targets.max"
                )


def _catalog_ids(bundle: Any) -> set[str]:
    raw = bundle.get("spell_catalog", "srd_spells")
    rows = raw.get("spells") if isinstance(raw, Mapping) else None
    if not isinstance(rows, list):
        raise AdjudicationConfigError("spell catalog is required to validate adjudications")
    ids = {
        str(row.get("id") or "")
        for row in rows
        if isinstance(row, Mapping) and row.get("id")
    }
    if not ids:
        raise AdjudicationConfigError("spell catalog is empty")
    return ids


def validate_adjudication_entities(bundle: Any) -> None:
    """Validate every bundled adjudication entry; called at bundle load."""

    entries = bundle.list(ADJUDICATION_KIND)
    if not entries:
        return
    spell_ids = _catalog_ids(bundle)
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise AdjudicationConfigError(
                "spell adjudication declaration must be an object"
            )
        validate_adjudication_entry(entry, spell_ids)


def validate_adjudications(bundle: Any) -> None:
    """Public alias kept next to the description validator."""

    validate_adjudication_entities(bundle)


def spell_adjudication_ids(bundle: Any) -> frozenset[str]:
    """Bare ids of all bundled adjudication spells (memoised)."""

    def build() -> frozenset[str]:
        return frozenset(
            str(entry.get("id") or "")
            for entry in bundle.list(ADJUDICATION_KIND)
            if isinstance(entry, Mapping) and entry.get("id")
        )

    return bundle.derived("dnd2024.spell_adjudication_ids", build)


def adjudication_entry(bundle: Any, spell_id: str) -> dict[str, Any] | None:
    """The declaration for one spell id/ref, or ``None``."""

    bare = str(spell_id or "").removeprefix("spell:")
    if not bare:
        return None
    entry = bundle.get(ADJUDICATION_KIND, bare)
    return entry if isinstance(entry, dict) else None


__all__ = [
    "ADJUDICATION_KIND",
    "ADJUDICATION_KINDS",
    "AUTO_FACT_SLOTS",
    "AUTO_FACT_TARGETS",
    "AdjudicationConfigError",
    "MAX_HINT",
    "MAX_PARTS",
    "MAX_TARGETS",
    "TARGET_KINDS",
    "VISIBILITIES",
    "adjudication_entry",
    "comm_part",
    "spell_adjudication_ids",
    "validate_adjudication_entities",
    "validate_adjudication_entry",
    "validate_adjudications",
]
