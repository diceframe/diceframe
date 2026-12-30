"""Foundry JSON/JSONL/YAML -> reviewed:false draft Plan extractor for df_content (T4).

Top-level imports are stdlib only so ``plan_schema`` can import the pure
``check_provenance_shape`` helper without pulling product runtime or YAML. All
product parsing/conversion imports happen lazily inside ``extract_foundry_draft``.

Boundary: never opens LevelDB directories, never executes macros/scripts, never
downloads assets, never uploads content, never fabricates license or rules values.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any, Mapping

from tools.df_content.foundry_spell import map_spell_record

SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
PLUGIN_ID_SAFE_RE = re.compile(r"[^a-z0-9]+")
ID_SLUG_SAFE_RE = re.compile(r"[^a-z0-9_-]+")

_ITEM_CATEGORY_MAP = {
    "weapon": "equipment", "equipment": "equipment", "armor": "equipment",
    "consumable": "consumable", "tool": "tool", "loot": "treasure",
    "treasure": "treasure", "key": "key_item",
}
_SIZE_MAP = {
    "tiny": "tiny", "sm": "small", "sml": "small", "small": "small",
    "med": "medium", "medium": "medium", "lg": "large", "large": "large",
    "huge": "huge", "grg": "gargantuan", "gargantuan": "gargantuan",
}
_CR_FRACTIONS = {0.0: "0", 0.125: "1/8", 0.25: "1/4", 0.5: "1/2"}
ABILITY_KEYS = ("str", "dex", "con", "int", "wis", "cha")


def _strip_html(text: Any) -> str:
    if not isinstance(text, str) or not text:
        return ""
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", "", text, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]*>", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _text_value(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, Mapping):
        return _strip_html(raw.get("value"))
    return ""


def _safe_slug(text: Any, fallback_prefix: str, *, max_len: int = 63, alpha_start: bool = False) -> str:
    raw = str(text or "").strip().lower().replace(" ", "_")
    slug = ID_SLUG_SAFE_RE.sub("_", raw).strip("_-")
    slug = re.sub(r"^[_-]+", "", slug)
    if alpha_start and (not slug or not slug[0].isalpha()):
        slug = f"{fallback_prefix}_{slug}".strip("_")
    if not slug or not re.match(r"^[a-z0-9]", slug):
        digest = hashlib.sha256(str(text or "unnamed").encode("utf-8")).hexdigest()[:8]
        slug = f"{fallback_prefix}_{digest}"
    if alpha_start and not slug[0].isalpha():
        slug = f"e{slug}"
    return slug[:max_len].rstrip("_-") or f"{fallback_prefix}_item"


def _unique_id(base: str, used: set[str], max_len: int) -> str:
    cand = base[:max_len]
    idx = 2
    while cand in used:
        suffix = f"_{idx}"
        cand = base[: max_len - len(suffix)] + suffix
        idx += 1
    used.add(cand)
    return cand


def _plugin_slug(text: str) -> str:
    slug = PLUGIN_ID_SAFE_RE.sub("-", str(text or "").strip().lower()).strip("-")
    return slug if slug and slug[0].isalnum() else "extracted-pack"


def _as_map(val: Any) -> Mapping[str, Any]:
    return val if isinstance(val, Mapping) else {}


def _as_list(val: Any) -> list[Any]:
    return list(val) if isinstance(val, list) else []


def _note_extra(source: Mapping[str, Any], used: set[str], prefix: str, out: list[dict[str, Any]], sid: str, dtype: str, reason: str = "field_not_mapped_to_contract_keys") -> None:
    for key in sorted(k for k in source if isinstance(k, str) and k not in used):
        out.append({"source_id": sid, "document_type": dtype, "field_path": f"{prefix}{key}", "reason_code": reason, "detail": "Field not mapped into native contract keys; review source manually."})


def _note(path: str, code: str, detail: str, out: list[dict[str, Any]], sid: str, dtype: str) -> None:
    out.append({"source_id": sid, "document_type": dtype, "field_path": path, "reason_code": code, "detail": detail})


def _map_monster(raw: Mapping[str, Any], name: str, profile_id: str, ct_enum: tuple[str, ...]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from src.rulesets.dnd2024.statblock_validation import SIZE_CODES

    system: Mapping[str, Any] = _as_map(raw.get("system"))
    sid, dtype = str(raw.get("_id") or profile_id), "Actor"
    unmapped: list[dict[str, Any]] = []
    rec: dict[str, Any] = { "profile_id": profile_id, "name": name[:200] if name else profile_id, "attacks": [], }
    attrs: Mapping[str, Any] = _as_map(system.get("attributes"))
    details: Mapping[str, Any] = _as_map(system.get("details"))
    traits: Mapping[str, Any] = _as_map(system.get("traits"))

    raw_ab: Mapping[str, Any] = _as_map(system.get("abilities"))
    abilities: dict[str, int] = {}
    for k in ABILITY_KEYS:
        entry = raw_ab.get(k)
        val = entry.get("value") if isinstance(entry, Mapping) else entry
        if type(val) is int and 1 <= val <= 30:
            abilities[k] = val
    if len(abilities) == 6:
        rec["abilities"] = abilities
    else:
        _note("system.abilities", "monster_abilities_incomplete", "Need all six integer abilities (str,dex,con,int,wis,cha); author must complete.", unmapped, sid, dtype)

    hp_raw = attrs.get("hp")
    hp_val = None
    if isinstance(hp_raw, Mapping):
        hp_val = hp_raw.get("max") if type(hp_raw.get("max")) is int and hp_raw["max"] > 0 else hp_raw.get("value")
    elif type(hp_raw) is int:
        hp_val = hp_raw
    if type(hp_val) is int and hp_val > 0:
        rec["hp"] = hp_val

    ac_raw = attrs.get("ac")
    ac_val = ac_raw.get("value") if isinstance(ac_raw, Mapping) else ac_raw
    if type(ac_val) is int and 1 <= ac_val <= 40:
        rec["armor_class"] = ac_val

    mv = attrs.get("movement")
    if isinstance(mv, Mapping) and type(mv.get("walk")) is int and mv["walk"] > 0:
        rec["speed"] = mv["walk"]

    cr_raw = details.get("cr")
    cr_code = ""
    if isinstance(cr_raw, str) and cr_raw.strip():
        cands = [cr_raw.strip()]
    elif isinstance(cr_raw, (int, float)) and not isinstance(cr_raw, bool) and math.isfinite(cr_raw) and cr_raw >= 0:
        cands = [_CR_FRACTIONS.get(round(float(cr_raw), 3), str(int(cr_raw)) if float(cr_raw).is_integer() else "")]
    else:
        cands = []
    for c in cands:
        if c in ("0", "1/8", "1/4", "1/2") or (c.isdigit() and 1 <= int(c) <= 30):
            cr_code = c
            break
    if cr_code:
        rec["cr"] = cr_code
    elif cr_raw not in (None, ""):
        _note("system.details.cr", "monster_cr_not_srd_rating", f"CR value {cr_raw!r} is not a standard SRD CR string; omit or correct manually.", unmapped, sid, dtype)

    ct_raw = details.get("type")
    ct_str = str(ct_raw.get("value") or "").strip().lower() if isinstance(ct_raw, Mapping) else str(ct_raw or "").strip().lower()
    if ct_str in ct_enum:
        rec["creature_type"] = ct_str
    elif ct_str:
        _note("system.details.type", "monster_creature_type_not_enum", f"Creature type {ct_str!r} is not in native creature_type enum.", unmapped, sid, dtype)

    size_raw = str(traits.get("size") or "").strip().lower()
    if size_raw in _SIZE_MAP and _SIZE_MAP[size_raw] in SIZE_CODES:
        rec["size"] = _SIZE_MAP[size_raw]

    desc = _text_value(details.get("biography"))
    if desc:
        rec["description"] = desc

    used_sys = {"abilities", "attributes", "details", "traits"}
    used_attr = {"hp", "ac", "movement"}
    used_det = {"cr", "type", "biography"}
    used_traits = {"size"}
    _note_extra(system, used_sys, "system.", unmapped, sid, dtype)
    _note_extra(attrs, used_attr, "system.attributes.", unmapped, sid, dtype)
    _note_extra(details, used_det, "system.details.", unmapped, sid, dtype)
    _note_extra(traits, used_traits, "system.traits.", unmapped, sid, dtype)

    embedded: list[Any] = _as_list(raw.get("items"))
    for idx, item in enumerate(embedded):
        label = str((item or {}).get("name") or idx) if isinstance(item, Mapping) else str(idx)
        _note(f"items[{idx}]", "embedded_actor_item_not_auto_mapped", f"Embedded NPC item/feature {label!r} is not auto-converted into attacks/traits; review and map manually or via mechanics.", unmapped, sid, dtype)
    return rec, unmapped


def extract_foundry_draft(
    input_path: Path,
    *,
    pack_type: str = "",
    plugin_id: str = "",
    license_spdx: str = "",
) -> dict[str, Any]:
    """Extract a local Foundry flat source file into a `reviewed: false` draft Plan.

    Returns `{"ok": bool, "plan": dict | None, "report": dict}`; never raises for
    malformed or unsupported source content (product parser codes are surfaced).
    """
    from src.compat.foundry.compendium import MAX_COMPENDIUM_BYTES, FoundryCompendiumError, parse_compendium_source

    path = Path(input_path)
    base_report: dict[str, Any] = {
        "schema_version": 1, "ok": False, "reviewed": False,
        "source": {"file_name": path.name}, "counts": {}, "entries_mapped": [],
        "skipped": [], "unmapped_fields": [], "script_flags": [], "review_checklist": [],
    }
    if path.is_symlink():
        base_report["errors"] = [{"code": "extract_input_invalid", "message": "input file must not be a symlink"}]
        return {"ok": False, "plan": None, "report": base_report}
    if not path.is_file():
        base_report["errors"] = [{"code": "extract_input_invalid", "message": "input must be an existing flat file (LevelDB pack directories are never opened)"}]
        return {"ok": False, "plan": None, "report": base_report}
    try:
        size = path.stat().st_size
    except OSError as exc:
        base_report["errors"] = [{"code": "extract_input_invalid", "message": f"cannot stat input file: {exc}"}]
        return {"ok": False, "plan": None, "report": base_report}
    if size <= 0 or size > MAX_COMPENDIUM_BYTES:
        base_report["errors"] = [{"code": "extract_input_too_large", "message": f"input size {size} outside 1..{MAX_COMPENDIUM_BYTES} bytes"}]
        return {"ok": False, "plan": None, "report": base_report}
    raw_bytes = path.read_bytes()
    src_sha = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
    base_report["source"]["sha256"] = src_sha

    try:
        parsed = parse_compendium_source(raw_bytes, filename=path.name, pack_type=pack_type)
    except FoundryCompendiumError as exc:
        base_report["errors"] = [{"code": exc.code, "message": exc.detail}]
        return {"ok": False, "plan": None, "report": base_report}

    pack_name = parsed.pack_name or pack_type or path.stem
    pid = _plugin_slug(plugin_id or f"foundry-{parsed.pack_name or path.stem}")
    report = base_report
    report["source"].update({"source_format": parsed.source_format, "pack_name": parsed.pack_name})
    report["ok"] = True

    from src.compat.dnd5e.item_converter import convert_item
    from src.rulesets.builtin import build_default_ruleset_registry
    from src.content_modules.kind_contracts import registered_kind_contracts

    build_default_ruleset_registry()
    contracts = {c.kind: c for c in registered_kind_contracts(owner_runtime="core:dnd2024")}
    item_cats = dict(contracts["item"].enums)["category"]
    spell_schools = dict(contracts["spell"].enums)["school"]
    ct_enum = dict(contracts["monster"].enums)["creature_type"]

    entries: list[dict[str, Any]] = []
    lore_entries: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = report["skipped"]
    unmapped: list[dict[str, Any]] = report["unmapped_fields"]
    used_ids: dict[str, set[str]] = {"item": set(), "spell": set(), "monster": set(), "lore": set()}
    by_type: dict[str, int] = {}

    for rec in parsed.records:
        dt = rec.document_type
        by_type[dt] = by_type.get(dt, 0) + 1
        if rec.contains_script:
            report["script_flags"].append({"source_id": rec.id, "document_type": dt, "name": rec.name, "note": "Embedded scripts/macros are never executed or converted to WASM."})
        raw = rec.raw
        if dt == "Macro":
            skipped.append({"source_id": rec.id, "name": rec.name, "document_type": dt, "reason_code": "macro_scripts_not_converted_to_wasm", "detail": "Macros/scripts are never auto-converted into WASM guests."})
            continue
        if dt in ("Scene", "RollTable", "Playlist"):
            skipped.append({"source_id": rec.id, "name": rec.name, "document_type": dt, "reason_code": "document_type_out_of_scope", "detail": f"{dt} documents are not mapped into content-pack catalog or lorebook records by extract."})
            continue
        if dt == "Actor":
            atype = str(raw.get("type") or "")
            if atype != "npc":
                skipped.append({"source_id": rec.id, "name": rec.name, "document_type": dt, "reason_code": "non_npc_actor_use_character_import", "detail": f"Actor type {atype or '<missing>'!r} is not an npc monster statblock; import PC character sheets through the in-game character import path."})
                continue
            base_id = _unique_id(_safe_slug(raw.get("name"), "npc", alpha_start=True), used_ids["monster"], 63)
            m_rec, m_un = _map_monster(raw, rec.name, base_id, ct_enum)
            entries.append({"kind": "monster", "record": m_rec})
            unmapped.extend(m_un)
            report["entries_mapped"].append({"source_id": rec.id, "name": rec.name, "kind": "monster", "id": base_id})
            continue
        if dt == "JournalEntry":
            pages: list[Any] = _as_list(raw.get("pages"))
            if not pages and isinstance(raw.get("content"), str):
                pages = [{"name": rec.name, "text": {"content": raw["content"]}}]
            page_written = 0
            for pidx, page in enumerate(pages):
                if not isinstance(page, Mapping):
                    skipped.append({"source_id": rec.id, "name": rec.name, "document_type": dt, "reason_code": "journal_page_invalid", "detail": f"pages[{pidx}] is not an object."})
                    continue
                title = str(page.get("name") or rec.name or f"Page {pidx + 1}").strip()[:200]
                ptext = page.get("text")
                content = _strip_html(ptext.get("content") if isinstance(ptext, Mapping) else ptext)
                if not content:
                    skipped.append({"source_id": rec.id, "name": title, "document_type": dt, "reason_code": "journal_page_empty_after_text_strip", "detail": f"Journal page pages[{pidx}] has no plain text after stripping markup."})
                    continue
                lid = _unique_id(_safe_slug(f"{title}_{rec.id[-4:]}", "lore", max_len=64, alpha_start=True), used_ids["lore"], 64)
                lore_entries.append({"id": lid, "name": title, "content": content, "keywords": [title]})
                page_written += 1
            if page_written == 0:
                skipped.append({"source_id": rec.id, "name": rec.name, "document_type": dt, "reason_code": "journal_entry_no_text_pages", "detail": "JournalEntry had no non-empty text pages to convert into a reference lorebook entry."})
            else:
                report["entries_mapped"].append({"source_id": rec.id, "name": rec.name, "kind": "lorebook_entries", "count": page_written})
            continue
        if dt == "Item":
            itype = str(raw.get("type") or "").strip().lower()
            if itype == "spell":
                base_id = _unique_id(_safe_slug(raw.get("name"), "spell", alpha_start=False), used_ids["spell"], 63)
                s_rec, s_tuples = map_spell_record(raw, rec.name, base_id, _strip_html(_text_value(_as_map(raw.get("system")).get("description"))), spell_schools)
                s_rec_unmapped: list[dict[str, Any]] = []
                for fp, rc_code, det in s_tuples:
                    _note(fp, rc_code, det, s_rec_unmapped, rec.id, dt)
                s_un = s_rec_unmapped
                entries.append({"kind": "spell", "record": s_rec})
                unmapped.extend(s_un)
                report["entries_mapped"].append({"source_id": rec.id, "name": rec.name, "kind": "spell", "id": base_id})
            elif itype in _ITEM_CATEGORY_MAP:
                base_id = _unique_id(_safe_slug(raw.get("name"), "item"), used_ids["item"], 63)
                rec_item: dict[str, Any] = {"item_id": base_id, "name": rec.name[:200] if rec.name else base_id, "category": _ITEM_CATEGORY_MAP[itype]}
                if _ITEM_CATEGORY_MAP[itype] not in item_cats:
                    rec_item["category"] = "key_item"
                desc = _text_value(_as_map(raw.get("system")).get("description"))
                if desc:
                    rec_item["description"] = desc
                try:
                    conv = convert_item(raw)
                except Exception:
                    conv = None
                if conv and isinstance(conv.get("catalog_ref"), str) and re.fullmatch(r"item:[a-z0-9][a-z0-9_.-]{0,63}", conv["catalog_ref"]):
                    rec_item["ruleset_item_ref"] = conv["catalog_ref"]
                sys_map: Mapping[str, Any] = _as_map(raw.get("system"))
                used_item_sys = {"description"}
                _note_extra(sys_map, used_item_sys, "system.", unmapped, rec.id, dt, "item_field_outside_native_item_v1_contract")
                if conv and isinstance(conv.get("report"), Mapping):
                    for ref in conv["report"].get("missing_references") or []:
                        if isinstance(ref, Mapping):
                            _note(str(ref.get("path") or "item"), "no_exact_ruleset_item_ref_match", f"Item did not match a shipped ruleset item ref ({ref.get('kind') or 'item'}); set ruleset_item_ref manually only if intended.", unmapped, rec.id, dt)
                entries.append({"kind": "item", "record": rec_item})
                report["entries_mapped"].append({"source_id": rec.id, "name": rec.name, "kind": "item", "id": base_id})
            else:
                skipped.append({"source_id": rec.id, "name": rec.name, "document_type": dt, "reason_code": "item_type_not_native_catalog_kind", "detail": f"Foundry item type {itype or '<missing>'!r} is not mapped to a native item/spell kind (e.g. feats/classes need manual rules or future slices)."})
            continue
        skipped.append({"source_id": rec.id, "name": rec.name, "document_type": dt, "reason_code": "unknown_document_type", "detail": f"Document type {dt!r} is not handled by extract."})

    lorebooks = []
    if lore_entries:
        lb_id = _unique_id(_safe_slug(f"{path.stem}_lore", "lorebook", max_len=95, alpha_start=True), used_ids["lore"], 95)
        lorebooks.append({"id": lb_id, "name": f"{pack_name} Reference Lore Draft"[:200], "entries": lore_entries})

    plan: dict[str, Any] = {
        "schema_version": 1,
        "plugin": {
            "id": pid,
            "name": f"{pack_name} Draft"[:200],
            "version": "0.1.0",
            "license": str(license_spdx or "").strip(),
            "source_note": f"Local df_content extract draft from {path.name} (pack '{pack_name}'); requires human rights and rules review.",
            "default_locale": "en",
            "supported_locales": ["en"],
        },
        "ruleset": {"runtime_id": "core:dnd2024", "minimum_runtime_version": 1},
        "provenance": {
            "kind": "foundry-extract",
            "reviewed": False,
            "source_file_sha256": src_sha,
            "source_format": parsed.source_format,
            "pack_name": parsed.pack_name,
        },
    }
    if entries:
        plan["entries"] = entries
    if lorebooks:
        plan["lorebooks"] = lorebooks

    report["counts"] = {
        "records_total": len(parsed.records), "by_document_type": dict(sorted(by_type.items())),
        "mapped_catalog_entries": len(entries), "mapped_lore_entries": len(lore_entries),
        "lorebooks": len(lorebooks), "skipped": len(skipped), "unmapped_fields": len(unmapped),
        "scripts_flagged": len(report["script_flags"]),
    }
    report["review_checklist"] = [
        "Read unmapped_fields and skipped in this report; nothing unmapped was silently treated as complete.",
        "Review every generated record against your own source and rights; set an explicit plugin.license (no default was invented).",
        "Fill any missing required fields flagged in unmapped_fields (such as spell class_refs or metadata labels) and run plan-check.",
        "Only after manual review set provenance.reviewed to true; doctor refuses extract_plan_not_reviewed until then, and --fix never sets it.",
    ]
    return {"ok": True, "plan": plan, "report": report}
