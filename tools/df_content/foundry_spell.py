"""Foundry Spell Item -> native spell draft record mapper (pure stdlib, T4).

Returns the draft record plus plain ``(field_path, reason_code, detail)`` tuples
so the caller owns report assembly and there is no module import cycle.
"""
from __future__ import annotations

import math
from typing import Any, Mapping
import re

CLASS_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_SPELL_SCHOOL_ALIASES = {
    "abj": "abjuration", "con": "conjuration", "div": "divination", "enc": "enchantment",
    "evo": "evocation", "ill": "illusion", "nec": "necromancy", "trs": "transmutation",
}


def _note_tuple(path: str, code: str, detail: str) -> tuple[str, str, str]:
    return (path, code, detail)


def _as_map(val: Any) -> Mapping[str, Any]:
    return val if isinstance(val, Mapping) else {}


def map_spell_record(raw: Mapping[str, Any], name: str, spell_id: str, description_text: str, school_enum: tuple[str, ...]) -> tuple[dict[str, Any], list[tuple[str, str, str]]]:
    system: Mapping[str, Any] = _as_map(raw.get("system"))
    unmapped: list[tuple[str, str, str]] = []
    used_sys = {"level", "school", "description"}
    rec: dict[str, Any] = {
        "id": spell_id, "name": name[:200] if name else spell_id,
        "description": description_text,
    }
    level = system.get("level")
    if type(level) is int and 0 <= level <= 9:
        rec["level"] = level
    else:
        unmapped.append(_note_tuple("system.level", "spell_level_missing_or_invalid", "Spell level must be an integer 0..9; author must fill before review passes.", ))

    school_raw = str(system.get("school") or "").strip().lower()
    school = school_raw if school_raw in school_enum else _SPELL_SCHOOL_ALIASES.get(school_raw, "")
    if school in school_enum:
        rec["school"] = school
    else:
        unmapped.append(_note_tuple("system.school", "spell_school_unmapped", f"School {school_raw!r} is not in the spell school enum; fill manually.", ))

    casting = _spell_time_string(system.get("activation") or system.get("time"), ("action", "bonus", "reaction"), "action")
    if isinstance(system.get("casting_time"), str) and system["casting_time"].strip():
        casting = system["casting_time"].strip()
    if casting:
        rec["casting_time"] = casting
        used_sys.add("activation")
        used_sys.add("time")
        used_sys.add("casting_time")
    else:
        unmapped.append(_note_tuple("system.activation", "spell_casting_time_missing", "casting_time could not be derived; author must provide non-empty short label.", ))

    range_text = _range_string(system.get("range"))
    if range_text:
        rec["range"] = range_text
        used_sys.add("range")
    else:
        unmapped.append(_note_tuple("system.range", "spell_range_missing", "range could not be derived; author must provide non-empty label.", ))

    dur_text = _duration_string(system.get("duration"))
    if dur_text:
        rec["duration"] = dur_text
    else:
        unmapped.append(_note_tuple("system.duration", "spell_duration_missing", "duration could not be derived; author must provide label.", ))

    raw_comp = system.get("components")
    used_sys.update({"components", "ritual", "concentration", "duration", "materials"})
    comps: list[str] = []
    if isinstance(raw_comp, Mapping):
        for flag, tag in (("vocal", "V"), ("somatic", "S"), ("material", "M")):
            if raw_comp.get(flag) is True:
                comps.append(tag)
        ritual = bool(raw_comp.get("ritual")) if "ritual" in raw_comp else False
    elif isinstance(raw_comp, list):
        comps = [c for c in raw_comp if c in ("V", "S", "M")]
        ritual = bool(system.get("ritual")) if isinstance(system.get("ritual"), bool) else False
    else:
        ritual = bool(system.get("ritual")) if isinstance(system.get("ritual"), bool) else False
    if isinstance(system.get("ritual"), bool):
        ritual = system["ritual"]
    if comps:
        rec["components"] = comps
    else:
        unmapped.append(_note_tuple("system.components", "spell_components_missing", "No V/S/M components derived; author must confirm components (at least one required by host).", ))
    rec["ritual"] = ritual
    conc = system.get("concentration")
    if not isinstance(conc, bool) and isinstance(system.get("duration"), Mapping):
        conc = system["duration"].get("concentration")
    rec["concentration"] = bool(conc) if isinstance(conc, bool) else False

    mats = system.get("materials")
    mat_text = str(mats.get("value") or "").strip() if isinstance(mats, Mapping) else ""
    rec["material_consumed"] = bool(mats.get("consumed")) if isinstance(mats, Mapping) and isinstance(mats.get("consumed"), bool) else False
    rec["material_cost_specified"] = bool(mat_text)
    if mat_text:
        rec["material_text"] = mat_text

    cls_raw = system.get("class") or system.get("classIdentifier") or ""
    used_sys.update({"class", "classIdentifier"})
    cls_str = str(cls_raw).strip().lower() if isinstance(cls_raw, str) else ""
    if cls_str.startswith("class:"):
        cls_ref = cls_str
    elif CLASS_SLUG_RE.fullmatch(cls_str):
        cls_ref = f"class:{cls_str}"
    else:
        cls_ref = ""
    if cls_ref and CLASS_SLUG_RE.fullmatch(cls_ref[6:]):
        rec["class_refs"] = [cls_ref]
    else:
        unmapped.append(_note_tuple("system.class", "spell_class_refs_requires_author_review", "Host spell contract requires non-empty class_refs; Foundry spell items often omit class list. Author must fill before review passes.", ))

    if system.get("damage") or system.get("activities"):
        unmapped.append(_note_tuple("system.damage", "spell_mechanics_effect_not_auto_mapped", "Damage/activity mechanics are not auto-converted into combat spell effect templates; author must map effect manually or keep spell metadata only.", ))
        used_sys.update({"damage", "activities"})
    for key in sorted(k for k in system if isinstance(k, str) and k not in used_sys):
        unmapped.append(_note_tuple(f"system.{key}", "not_mapped_to_spell_contract_keys", "Field not mapped into spell contract keys; review manually."))
    return rec, unmapped


def _spell_time_string(raw: Any, types: tuple[str, ...], default_unit: str) -> str:
    if not isinstance(raw, Mapping):
        return ""
    val = raw.get("value")
    unit = str(raw.get("type") or raw.get("unit") or default_unit).strip()
    if unit not in types and unit != default_unit:
        unit = unit or default_unit
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0:
        n = int(val) if float(val).is_integer() else val
        return f"{n} {unit}" + ("s" if n != 1 and not unit.endswith("s") else "")
    return ""


def _range_string(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if not isinstance(raw, Mapping):
        return ""
    units = str(raw.get("units") or raw.get("unit") or "feet").strip().lower()
    if units in ("touch", "self"):
        return units.capitalize() if units == "touch" else "Self"
    val = raw.get("value")
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0:
        n = int(val) if float(val).is_integer() else val
        unit_label = "feet" if units in ("ft", "foot", "feet") else (units or "feet")
        return f"{n} {unit_label}"
    return ""


def _duration_string(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if not isinstance(raw, Mapping):
        return ""
    units = str(raw.get("units") or raw.get("unit") or "").strip().lower()
    val = raw.get("value")
    if units in ("inst", "instantaneous"):
        return "Instantaneous"
    if units in ("spec", "special"):
        return "Special"
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0 and units:
        n = int(val) if float(val).is_integer() else val
        return f"{n} {units}" + ("s" if n != 1 and not units.endswith("s") else "")
    return ""
