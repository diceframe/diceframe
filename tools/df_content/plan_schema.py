"""Plan schema constants and pure stdlib shape checks for df_content.

Plan is the single source of truth. This module has zero third-party or ``src/``
imports so structural rejections are instant and never touch product code or disk.
"""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
from typing import Any, Mapping

PLAN_SCHEMA_VERSION = 1
MAX_PLAN_BYTES = 16 * 1024 * 1024

PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CONTRIBUTION_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
CUSTOM_KIND_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
CANONICAL_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,95}$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
PLUGIN_DEP_VERSION_RE = re.compile(r"^\d+(?:\.\d+){0,2}$")
ENTRY_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RUNTIME_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{1,95}$")

LICENSE_PLACEHOLDERS = frozenset({"", "todo", "tbd", "unknown", "n/a", "na", "-", "none"})
LORE_TIERS = frozenset({"core", "background", "archived"})
LORE_MATCH_MODES = frozenset({"any", "all", "not_any", "not_all"})
LORE_TYPES = frozenset({"other", "npc", "item", "spell", "class"})

from tools.df_content.guest_template import MECHANICS_PLAN_JSON_SCHEMA, check_mechanics_shape
from tools.df_content.plan_provenance import PROVENANCE_JSON_SCHEMA, check_provenance_shape

PLAN_TOP_KEYS = frozenset({
    "schema_version", "plugin", "ruleset", "requires_plugins",
    "entries", "patches", "custom_kinds", "lorebooks", "views", "view_locales", "mechanics", "provenance",
})
# Reserved for future slices not yet enabled (currently none after T3).
FUTURE_SLICE_TOP_KEYS: dict[str, str] = {}
PLUGIN_KEYS = frozenset({
    "id", "name", "version", "license", "description", "license_url",
    "source_note", "default_locale", "supported_locales", "min_app_version",
})
MIN_APP_VERSION_RE = re.compile(r"^\d+\.\d+(?:\.\d+)?$")
VIEW_LOCALE_TAG_RE = re.compile(r"^[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*$")
VIEWS_ITEM_KEYS = frozenset({"contribution_id", "templates", "views"})
RULESET_KEYS = frozenset({"runtime_id", "minimum_runtime_version", "maximum_version"})
REQUIRES_PLUGIN_KEYS = frozenset({"id", "minimum_version"})
ENTRY_KEYS = frozenset({"kind", "record"})

CUSTOM_KIND_PLAN_KEYS = frozenset({
    "content_kind", "contribution_id", "record_id_field", "keys", "required_keys",
    "enums", "ref_fields", "directory", "schema_version", "variant", "composition", "target", "records",
})
# Keys copied verbatim into the manifest `content` contribution (records excluded).
CUSTOM_KIND_CONTRIBUTION_KEYS = frozenset({
    "kind", "contribution_id", "content_kind", "schema_version", "record_id_field",
    "keys", "required_keys", "enums", "ref_fields", "directory", "target", "variant", "composition",
})

PATCH_PLAN_KEYS = frozenset({
    "patch_id", "target_ref", "expected", "suggested_priority", "after",
    "optional", "operations", "contribution_id", "target",
})
PATCH_CONTRIBUTION_PATCH_KEYS = frozenset({
    "patch_id", "target_ref", "expected", "suggested_priority", "after", "optional", "operations",
})
PATCH_TARGET_REF_KEYS = frozenset({"source_kind", "source_id", "kind", "id"})

LOREBOOK_KEYS = frozenset({"id", "name", "description", "default_locale", "entries"})
LORE_ENTRY_KEYS = frozenset({
    "id", "name", "content", "keywords", "tier", "match_mode", "order", "type",
})


_WINDOWS_FORBIDDEN_CHARS = frozenset('<>:"|?*')


def is_safe_relative_directory(raw: Any) -> bool:
    """Validate a pack-relative directory aligned with normalize_relative_content_directory.

    Additionally rejects backslashes, colons/drive prefixes, and any platform anchor
    so Windows drive-relative paths like ``C:/evil`` never slip through on any OS.
    """
    if not isinstance(raw, str) or raw != raw.strip() or not raw:
        return False
    if "\\" in raw or ":" in raw:
        return False
    if Path(raw).anchor or PureWindowsPath(raw).anchor or PurePosixPath(raw).is_absolute():
        return False
    parts = raw.split("/")
    for part in parts:
        if not part or part in (".", ".."):
            return False
        if part.endswith((".", " ")) or part.startswith(" "):
            return False
        if any(ord(ch) < 32 or ch in _WINDOWS_FORBIDDEN_CHARS for ch in part):
            return False
    return True


def is_safe_relative_file_path(raw: Any) -> bool:
    """Validate a pack-relative file path (e.g. ``packs/rt/item.json``)."""
    return is_safe_relative_directory(raw)


def _is_int(value: Any) -> bool:
    return type(value) is int


def _err(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


def _unknown_fields(obj: Mapping[str, Any], allowed: frozenset[str], path: str) -> list[dict[str, str]]:
    extra = sorted(str(k) for k in obj if k not in allowed)
    return [_err("plan_unknown_field", f"{path}.{k}", f"unexpected field {k!r}") for k in extra]


def _nonempty_str(obj: Mapping[str, Any], key: str, path: str, code: str) -> list[dict[str, str]]:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        return [_err(code, f"{path}.{key}", f"{key} must be a non-empty string")]
    return []


def _valid_contribution_id(value: Any, path: str) -> list[dict[str, str]]:
    if (
        not isinstance(value, str)
        or not CONTRIBUTION_ID_RE.fullmatch(value)
        or value.startswith("legacy-")
    ):
        return [_err("contribution_id_invalid", path, "contribution_id must match ^[a-z][a-z0-9_-]{1,63}$ without legacy- prefix")]
    return []


def check_plan_shape(plan: Any, *, default_runtime_id: str = "core:dnd2024") -> list[dict[str, str]]:
    """Pure structural validation; returns only error-severity issue dicts."""
    if not isinstance(plan, Mapping):
        return [_err("plan_root_not_object", "$", "plan root must be a JSON object")]
    errors: list[dict[str, str]] = _unknown_fields(plan, PLAN_TOP_KEYS | frozenset(FUTURE_SLICE_TOP_KEYS), "$")
    for key, slice_name in sorted(FUTURE_SLICE_TOP_KEYS.items()):
        if key in plan:
            errors.append(_err("t1_feature_not_supported", f"$.{key}", f"{key} belongs to slice {slice_name} and is not enabled yet"))
    if "schema_version" not in plan or not _is_int(plan.get("schema_version")) or plan["schema_version"] != PLAN_SCHEMA_VERSION:
        errors.append(_err("plan_schema_version_invalid", "$.schema_version", "schema_version must be integer 1"))

    errors.extend(_check_plugin(plan.get("plugin")))
    if "ruleset" in plan:
        errors.extend(_check_ruleset(plan.get("ruleset")))
    if "requires_plugins" in plan:
        raw_deps = plan.get("requires_plugins")
        if not isinstance(raw_deps, list):
            errors.append(_err("requires_plugins_invalid", "$.requires_plugins", "requires_plugins must be a list"))
        else:
            seen_deps: set[str] = set()
            for idx, dep in enumerate(raw_deps):
                dpath = f"$.requires_plugins[{idx}]"
                if not isinstance(dep, Mapping):
                    errors.append(_err("requires_plugins_invalid", dpath, "dependency entry must be an object"))
                    continue
                errors.extend(_unknown_fields(dep, REQUIRES_PLUGIN_KEYS, dpath))
                did = dep.get("id")
                if not isinstance(did, str) or not PLUGIN_ID_RE.fullmatch(did):
                    errors.append(_err("requires_plugin_id_invalid", f"{dpath}.id", "dependency id must be a valid plugin id"))
                elif did in seen_deps:
                    errors.append(_err("requires_plugin_duplicate", f"{dpath}.id", f"duplicate dependency {did}"))
                else:
                    seen_deps.add(did)
                if "minimum_version" in dep:
                    mv = dep.get("minimum_version")
                    if not isinstance(mv, str) or not PLUGIN_DEP_VERSION_RE.fullmatch(mv):
                        errors.append(_err("requires_plugin_version_invalid", f"{dpath}.minimum_version", "minimum_version must look like '1.0' or '1.2.0'"))

    errors.extend(_check_entries(plan.get("entries", [])))
    errors.extend(_check_custom_kinds(plan.get("custom_kinds", [])))
    errors.extend(_check_lorebooks(plan.get("lorebooks", [])))
    custom_cids = _custom_kind_contribution_ids(plan.get("custom_kinds"))
    custom_cids = _custom_kind_contribution_ids(plan.get("custom_kinds"))
    raw_rs = plan.get("ruleset") if isinstance(plan.get("ruleset"), Mapping) else {}
    eff_rt = str(raw_rs.get("runtime_id") or default_runtime_id) if isinstance(raw_rs.get("runtime_id") or default_runtime_id, str) else default_runtime_id
    raw_min_rt = raw_rs.get("minimum_runtime_version", 1)
    eff_min_rt = raw_min_rt if _is_int(raw_min_rt) and raw_min_rt >= 1 else 1
    errors.extend(_check_patches(
        plan.get("patches", []),
        custom_contrib_ids=custom_cids,
        default_runtime_id=eff_rt,
        default_min_runtime_version=eff_min_rt,
    ))
    errors.extend(_check_views(plan.get("views", []), plan.get("view_locales")))
    if "mechanics" in plan:
        errors.extend(check_mechanics_shape(plan["mechanics"]))
    if "provenance" in plan:
        errors.extend(check_provenance_shape(plan["provenance"]))
    return errors


def _custom_kind_contribution_ids(raw: Any) -> set[str]:
    return {i["contribution_id"] for i in raw if isinstance(i, Mapping) and isinstance(i.get("contribution_id"), str)} if isinstance(raw, list) else set()


def _check_plugin(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, Mapping):
        return [_err("plugin_metadata_required", "$.plugin", "plugin must be an object")]
    path = "$.plugin"
    errors = _unknown_fields(raw, PLUGIN_KEYS, path)
    errors.extend(_nonempty_str(raw, "id", path, "plugin_id_invalid"))
    pid = raw.get("id")
    if isinstance(pid, str) and pid.strip() and not PLUGIN_ID_RE.fullmatch(pid):
        errors.append(_err("plugin_id_invalid", f"{path}.id", "plugin.id must match ^[a-z0-9]+(?:-[a-z0-9]+)*$"))
    errors.extend(_nonempty_str(raw, "name", path, "plugin_name_required"))
    if "name" in raw and isinstance(raw["name"], str) and len(raw["name"]) > 200:
        errors.append(_err("plugin_name_too_long", f"{path}.name", "plugin.name must be <= 200 characters"))
    mv = raw.get("version")
    if not isinstance(mv, str) or not VERSION_RE.fullmatch(mv):
        errors.append(_err("plugin_version_invalid", f"{path}.version", "version must be three-part semver like 1.0.0"))
    lic = raw.get("license")
    if not isinstance(lic, str) or lic.strip().lower() in LICENSE_PLACEHOLDERS or lic.startswith("<"):
        errors.append(_err("license_required", f"{path}.license", "explicit license is required (no silent default); set an SPDX id or clear license statement"))
    for opt in ("description", "license_url", "source_note"):
        if opt in raw and (not isinstance(raw[opt], str) or len(raw[opt]) > 2000):
            errors.append(_err("plugin_text_field_invalid", f"{path}.{opt}", f"{opt} must be a string <= 2000 characters"))
    if "default_locale" in raw and (not isinstance(raw["default_locale"], str) or not re.fullmatch(r"^[a-z]{2,3}(?:-[a-zA-Z0-9]{2,8})*$", raw["default_locale"])):
        errors.append(_err("default_locale_invalid", f"{path}.default_locale", "default_locale must be a BCP-47 tag"))
    if "supported_locales" in raw:
        sl = raw["supported_locales"]
        if not isinstance(sl, list) or not sl or any(not isinstance(x, str) or not x.strip() for x in sl):
            errors.append(_err("supported_locales_invalid", f"{path}.supported_locales", "supported_locales must be a non-empty list of tags"))
    if "min_app_version" in raw:
        mva = raw["min_app_version"]
        if not isinstance(mva, str) or not MIN_APP_VERSION_RE.fullmatch(mva):
            errors.append(_err("min_app_version_invalid", f"{path}.min_app_version", "min_app_version must be a version string like 5.1.0"))
    return errors


def _check_ruleset(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, Mapping):
        return [_err("ruleset_binding_invalid", "$.ruleset", "ruleset must be an object")]
    path = "$.ruleset"
    errors = _unknown_fields(raw, RULESET_KEYS, path)
    rid = raw.get("runtime_id", "core:dnd2024")
    if not isinstance(rid, str) or not RUNTIME_ID_RE.fullmatch(rid):
        errors.append(_err("ruleset_runtime_id_invalid", f"{path}.runtime_id", "runtime_id format invalid"))
    for key in ("minimum_runtime_version", "maximum_version"):
        if key in raw and (not _is_int(raw[key]) or raw[key] < 1):
            errors.append(_err("ruleset_version_bound_invalid", f"{path}.{key}", f"{key} must be a positive integer (not bool)"))
    lo = raw.get("minimum_runtime_version", 1)
    hi = raw.get("maximum_version")
    if _is_int(lo) and _is_int(hi) and hi < lo:
        errors.append(_err("ruleset_version_range_invalid", path, "maximum_version must be >= minimum_runtime_version"))
    return errors


def _check_entries(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return [_err("entries_not_list", "$.entries", "entries must be a list")]
    errors: list[dict[str, str]] = []
    for idx, item in enumerate(raw):
        path = f"$.entries[{idx}]"
        if not isinstance(item, Mapping):
            errors.append(_err("entry_not_object", path, "entry must be an object"))
            continue
        if "mode" in item:
            code = "lore_mode_not_supported_use_lorebooks" if item.get("mode") == "lore" else "plan_unknown_field"
            errors.append(_err(code, f"{path}.mode", "mode is not supported on entries; native catalog records omit mode, reference text uses top-level lorebooks"))
        errors.extend(_unknown_fields(item, ENTRY_KEYS, path))
        errors.extend(_nonempty_str(item, "kind", path, "entry_kind_required"))
        rec = item.get("record")
        if not isinstance(rec, Mapping):
            errors.append(_err("entry_record_not_object", f"{path}.record", "record must be an object"))
        else:
            if "kind" in rec:
                errors.append(_err("record_kind_reserved", f"{path}.record.kind", "record.kind is filled by the generator from entries[].kind"))
            if "source_ref" in rec:
                errors.append(_err("record_source_ref_reserved", f"{path}.record.source_ref", "record.source_ref is set automatically to module:<plugin_id>"))
    return errors


def _check_custom_kinds(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return [_err("custom_kinds_not_list", "$.custom_kinds", "custom_kinds must be a list")]
    errors: list[dict[str, str]] = []
    seen_kinds: set[str] = set()
    seen_contribs: set[str] = set()
    for idx, item in enumerate(raw):
        path = f"$.custom_kinds[{idx}]"
        if not isinstance(item, Mapping):
            errors.append(_err("custom_kind_not_object", path, "custom kind entry must be an object"))
            continue
        errors.extend(_unknown_fields(item, CUSTOM_KIND_PLAN_KEYS, path))
        kind = item.get("content_kind")
        if not isinstance(kind, str) or not CUSTOM_KIND_RE.fullmatch(kind):
            errors.append(_err("content_kind_name_invalid", f"{path}.content_kind", "content_kind must match ^[a-z][a-z0-9_]{1,47}$"))
        elif kind in seen_kinds:
            errors.append(_err("content_kind_duplicate", f"{path}.content_kind", f"duplicate content_kind {kind}"))
        else:
            seen_kinds.add(kind)
        if "contribution_id" in item:
            errors.extend(_valid_contribution_id(item["contribution_id"], f"{path}.contribution_id"))
            cid = item.get("contribution_id")
            if isinstance(cid, str) and cid in seen_contribs:
                errors.append(_err("contribution_id_duplicate", f"{path}.contribution_id", f"duplicate contribution_id {cid}"))
            elif isinstance(cid, str):
                seen_contribs.add(cid)
        rid_field = item.get("record_id_field")
        if not isinstance(rid_field, str) or not rid_field:
            errors.append(_err("record_id_field_invalid", f"{path}.record_id_field", "record_id_field must be a non-empty string"))
        keys = item.get("keys")
        req = item.get("required_keys")
        if not isinstance(keys, list) or not keys or any(not isinstance(k, str) or not k for k in keys) or len(set(keys)) != len(keys):
            errors.append(_err("custom_kind_keys_invalid", f"{path}.keys", "keys must be a non-empty list of unique strings"))
        else:
            if isinstance(rid_field, str) and rid_field not in keys:
                errors.append(_err("custom_kind_id_not_in_keys", f"{path}.keys", "record_id_field must be listed in keys"))
            if not isinstance(req, list) or any(not isinstance(k, str) or k not in keys for k in req):
                errors.append(_err("custom_kind_required_keys_invalid", f"{path}.required_keys", "required_keys must be strings drawn from keys"))
            if "enums" in item and not isinstance(item["enums"], Mapping):
                errors.append(_err("custom_kind_enums_invalid", f"{path}.enums", "enums must be an object mapping field names to string lists"))
            if "directory" in item and not is_safe_relative_directory(item["directory"]):
                errors.append(_err("custom_kind_directory_invalid", f"{path}.directory", "directory must be a safe relative package directory"))
            records = item.get("records")
            if not isinstance(records, list) or not records:
                errors.append(_err("custom_records_required", f"{path}.records", "records must be a non-empty list of objects"))
            else:
                seen_ids: set[Any] = set()
                for ridx, rec in enumerate(records):
                    rpath = f"{path}.records[{ridx}]"
                    if not isinstance(rec, Mapping):
                        errors.append(_err("custom_record_not_object", rpath, "record must be an object"))
                        continue
                    for k in sorted(rec):
                        if k not in keys:
                            errors.append(_err("custom_record_unknown_field", f"{rpath}.{k}", f"field {k!r} is not declared in keys"))
                    for rk in req if isinstance(req, list) else []:
                        if rk not in rec:
                            errors.append(_err("custom_record_missing_field", f"{rpath}.{rk}", f"required field {rk!r} is missing"))
                    if isinstance(rid_field, str) and rid_field in rec:
                        rid_val = rec[rid_field]
                        if not isinstance(rid_val, str):
                            errors.append(_err("custom_record_id_invalid", f"{rpath}.{rid_field}", "record id must be a string matching ^[a-z][a-z0-9_-]{0,95}$"))
                        elif not CANONICAL_ID_RE.fullmatch(rid_val):
                            errors.append(_err("custom_record_id_invalid", f"{rpath}.{rid_field}", "record id must be lowercase canonical id ^[a-z][a-z0-9_-]{0,95}$"))
                        else:
                            if rid_val in seen_ids:
                                errors.append(_err("custom_record_duplicate_id", f"{rpath}.{rid_field}", f"duplicate record id {rid_val}"))
                            seen_ids.add(rid_val)
    return errors


def _check_lorebooks(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return [_err("lorebooks_not_list", "$.lorebooks", "lorebooks must be a list")]
    errors: list[dict[str, str]] = []
    seen_books: set[str] = set()
    for idx, book in enumerate(raw):
        path = f"$.lorebooks[{idx}]"
        if not isinstance(book, Mapping):
            errors.append(_err("lorebook_not_object", path, "lorebook must be an object"))
            continue
        errors.extend(_unknown_fields(book, LOREBOOK_KEYS, path))
        bid = book.get("id")
        if not isinstance(bid, str) or not CANONICAL_ID_RE.fullmatch(bid):
            errors.append(_err("lorebook_id_invalid", f"{path}.id", "lorebook id must be a canonical id ^[a-z][a-z0-9_-]{0,95}$"))
        elif bid in seen_books:
            errors.append(_err("lorebook_id_duplicate", f"{path}.id", f"duplicate lorebook id {bid}"))
        else:
            seen_books.add(bid)
        errors.extend(_nonempty_str(book, "name", path, "lorebook_name_required"))
        if "entries" not in book or not isinstance(book["entries"], list) or not book["entries"]:
            errors.append(_err("lorebook_entries_required", f"{path}.entries", "entries must be a non-empty list"))
            continue
        seen_eids: set[str] = set()
        for eidx, ent in enumerate(book["entries"]):
            epath = f"{path}.entries[{eidx}]"
            if not isinstance(ent, Mapping):
                errors.append(_err("lore_entry_not_object", epath, "entry must be an object"))
                continue
            errors.extend(_unknown_fields(ent, LORE_ENTRY_KEYS, epath))
            eid = ent.get("id")
            if not isinstance(eid, str) or not ENTRY_SLUG_RE.fullmatch(eid):
                errors.append(_err("lore_entry_id_invalid", f"{epath}.id", "entry id must match ^[A-Za-z0-9_-]{1,64}$"))
            elif eid in seen_eids:
                errors.append(_err("lore_entry_duplicate_id", f"{epath}.id", f"duplicate entry id {eid}"))
            else:
                seen_eids.add(eid)
            for field in ("name", "content"):
                errors.extend(_nonempty_str(ent, field, epath, f"lore_entry_{field}_required"))
            if "keywords" in ent and (not isinstance(ent["keywords"], list) or any(not isinstance(k, str) or not k.strip() for k in ent["keywords"])):
                errors.append(_err("lore_entry_keywords_invalid", f"{epath}.keywords", "keywords must be a list of non-empty strings"))
            if "tier" in ent and ent["tier"] not in LORE_TIERS:
                errors.append(_err("lore_entry_tier_invalid", f"{epath}.tier", "tier must be core, background or archived"))
            if "match_mode" in ent and ent["match_mode"] not in LORE_MATCH_MODES:
                errors.append(_err("lore_entry_match_mode_invalid", f"{epath}.match_mode", "match_mode must be any, all, not_any or not_all"))
            if "order" in ent and not _is_int(ent["order"]):
                errors.append(_err("lore_entry_order_invalid", f"{epath}.order", "order must be an integer"))
    return errors


def _check_patches(
    raw: Any,
    *,
    custom_contrib_ids: set[str] | None = None,
    default_runtime_id: str = "core:dnd2024",
    default_min_runtime_version: int = 1,
) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return [_err("patches_not_list", "$.patches", "patches must be a list")]
    errors: list[dict[str, str]] = []
    seen_pids: set[str] = set()
    seen_contrib_targets: dict[str, str] = {}
    custom_ids = custom_contrib_ids or set()
    default_target = {
        "scope": "ruleset",
        "runtime_id": default_runtime_id,
        "minimum_runtime_version": default_min_runtime_version,
    }
    for idx, item in enumerate(raw):
        path = f"$.patches[{idx}]"
        if not isinstance(item, Mapping):
            errors.append(_err("patch_not_object", path, "patch must be an object"))
            continue
        errors.extend(_unknown_fields(item, PATCH_PLAN_KEYS, path))
        pid = item.get("patch_id")
        if not isinstance(pid, str) or not re.fullmatch(r"^[a-zA-Z0-9_-]{1,64}$", pid):
            errors.append(_err("patch_id_invalid", f"{path}.patch_id", "patch_id must match ^[a-zA-Z0-9_-]{1,64}$"))
        elif pid in seen_pids:
            errors.append(_err("patch_id_duplicate", f"{path}.patch_id", f"duplicate patch_id {pid}"))
        else:
            seen_pids.add(pid)
        raw_target = item.get("target")
        if "target" in item and not isinstance(raw_target, Mapping):
            errors.append(_err("patch_target_invalid", f"{path}.target", "target must be an object"))
            eff_target: Mapping[str, Any] | None = None
        else:
            eff_target = raw_target if isinstance(raw_target, Mapping) else default_target
        tkey: str | None = None
        if eff_target is not None:
            try:
                tkey = json.dumps(dict(eff_target), sort_keys=True, ensure_ascii=False)
            except (TypeError, ValueError):
                errors.append(_err("patch_target_invalid", f"{path}.target", "target must be JSON-serializable"))
        cid: str | None = None
        cid_valid = False
        if "contribution_id" in item:
            cid_errs = _valid_contribution_id(item["contribution_id"], f"{path}.contribution_id")
            errors.extend(cid_errs)
            if not cid_errs:
                cid = str(item["contribution_id"])
                cid_valid = True
        else:
            cid = "patches"
            cid_valid = True
        if cid_valid and cid is not None:
            if cid in custom_ids:
                errors.append(_err("contribution_id_duplicate", f"{path}.contribution_id", f"contribution_id {cid} also used by a custom kind"))
            elif tkey is not None:
                prev_tkey = seen_contrib_targets.get(cid)
                if prev_tkey is None:
                    seen_contrib_targets[cid] = tkey
                elif prev_tkey != tkey:
                    errors.append(_err(
                        "contribution_id_duplicate",
                        f"{path}.contribution_id",
                        f"contribution_id {cid} points to a different target within patches",
                    ))
        ref = item.get("target_ref")
        if not isinstance(ref, Mapping):
            errors.append(_err("patch_target_ref_invalid", f"{path}.target_ref", "target_ref must be an object"))
        else:
            errors.extend(_unknown_fields(ref, PATCH_TARGET_REF_KEYS, f"{path}.target_ref"))
            sk = ref.get("source_kind")
            if sk not in {"core", "module"}:
                errors.append(_err("patch_source_kind_invalid", f"{path}.target_ref.source_kind", "source_kind must be core or module"))
            for rk in ("source_id", "kind", "id"):
                errors.extend(_nonempty_str(ref, rk, f"{path}.target_ref", "patch_target_ref_field_missing"))
        ops = item.get("operations")
        if not isinstance(ops, list) or not ops:
            errors.append(_err("patch_operations_required", f"{path}.operations", "operations must be a non-empty list"))
        else:
            for oidx, op in enumerate(ops):
                if not isinstance(op, Mapping) or not isinstance(op.get("op"), str) or not isinstance(op.get("field"), str):
                    errors.append(_err("patch_operation_invalid", f"{path}.operations[{oidx}]", "each operation needs string 'op' and 'field'"))
        if "expected" in item and not isinstance(item["expected"], Mapping):
            errors.append(_err("patch_expected_invalid", f"{path}.expected", "expected must be an object with schema_version or digest"))
        if "optional" in item and type(item["optional"]) is not bool:
            errors.append(_err("patch_optional_invalid", f"{path}.optional", "optional must be a boolean"))
    return errors


def _check_views(raw_views: Any, raw_locales: Any) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    if not isinstance(raw_views, list):
        return [_err("views_not_list", "$.views", "views must be a list of view contribution objects")]
    for idx, item in enumerate(raw_views):
        path = f"$.views[{idx}]"
        if not isinstance(item, Mapping):
            errors.append(_err("views_item_not_object", path, "view contribution must be an object"))
            continue
        errors.extend(_unknown_fields(item, VIEWS_ITEM_KEYS, path))
        if "contribution_id" in item:
            errors.extend(_valid_contribution_id(item["contribution_id"], f"{path}.contribution_id"))
        if "templates" not in item or not isinstance(item["templates"], Mapping):
            errors.append(_err("views_templates_invalid", f"{path}.templates", "templates must be a JSON object (may be empty only if views list is empty)"))
        if "views" not in item or not isinstance(item["views"], list):
            errors.append(_err("views_bindings_invalid", f"{path}.views", "views must be a list of view binding objects"))
        elif isinstance(item.get("views"), list) and item["views"] and isinstance(item.get("templates"), Mapping) and not item["templates"]:
            errors.append(_err("views_templates_required", path, "non-empty views bindings require non-empty templates"))
    if raw_locales is not None:
        if not isinstance(raw_locales, Mapping):
            errors.append(_err("view_locales_invalid", "$.view_locales", "view_locales must map locale tags to string tables"))
        else:
            for tag in sorted(raw_locales, key=str):
                table = raw_locales[tag]
                lpath = f"$.view_locales.{tag}"
                if not isinstance(tag, str) or not VIEW_LOCALE_TAG_RE.fullmatch(tag):
                    errors.append(_err("view_locale_tag_invalid", lpath, "locale key must be a safe BCP-47 tag like en or zh-CN"))
                    continue
                if not isinstance(table, Mapping) or not table or any(
                    not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip()
                    for k, v in table.items()
                ):
                    errors.append(_err("view_locale_strings_invalid", lpath, "locale string table must map non-empty keys to non-empty strings"))
    return errors


_PLAN_RECORD_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["kind", "record"],
    "properties": {"kind": {"type": "string"}, "record": {"type": "object"}},
}

PLAN_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "DiceFrame content pack author Plan (T1-T3)", "type": "object",
    "additionalProperties": False, "required": ["schema_version", "plugin"],
    "properties": { "schema_version": {"const": 1},
        "plugin": { "type": "object", "additionalProperties": False,
            "required": ["id", "name", "version", "license"],
            "properties": { "id": {"type": "string", "pattern": PLUGIN_ID_RE.pattern},
                "name": {"type": "string", "minLength": 1, "maxLength": 200},
                "version": {"type": "string", "pattern": VERSION_RE.pattern},
                "license": {"type": "string", "minLength": 1, "description": "Required explicit SPDX id or clear license statement; never defaulted"},
                "license_url": {"type": "string"}, "description": {"type": "string"},
                "source_note": {"type": "string"}, "default_locale": {"type": "string"},
                "min_app_version": {"type": "string"},
                "supported_locales": {"type": "array", "minItems": 1, "items": {"type": "string"}},
            },
        },
        "ruleset": {
            "type": "object", "additionalProperties": False, "properties": { "runtime_id": {"type": "string"},
                "minimum_runtime_version": {"type": "integer", "minimum": 1},
                "maximum_version": {"type": "integer", "minimum": 1},
            },
        },
        "requires_plugins": { "type": "array",
            "items": { "type": "object", "additionalProperties": False, "required": ["id"],
                "properties": {"id": {"type": "string"}, "minimum_version": {"type": "string", "default": "1.0"}},
            },
        },
        "entries": {"type": "array", "items": _PLAN_RECORD_SCHEMA},
        "patches": { "type": "array",
            "items": { "type": "object", "additionalProperties": False, "required": ["patch_id", "target_ref", "operations"],
                "properties": { "patch_id": {"type": "string"}, "contribution_id": {"type": "string"}, "target": {"type": "object"},
                    "target_ref": { "type": "object", "additionalProperties": False, "required": ["source_kind", "source_id", "kind", "id"],
                        "properties": { "source_kind": {"enum": ["core", "module"]}, "source_id": {"type": "string"}, "kind": {"type": "string"}, "id": {"type": "string"} },
                    },
                    "expected": {"type": "object"},
                    "operations": {"type": "array", "minItems": 1, "items": {"type": "object"}},
                    "optional": {"type": "boolean"}, "after": {"type": "array", "items": {"type": "string"}},
                    "suggested_priority": {"type": "integer"},
                },
            },
        },
        "custom_kinds": {"type": "array", "items": {"type": "object"}},
        "lorebooks": {"type": "array", "items": {"type": "object"}},
        "views": {"type": "array", "items": {"type": "object"}}, "view_locales": {"type": "object"},
        "mechanics": MECHANICS_PLAN_JSON_SCHEMA, "provenance": PROVENANCE_JSON_SCHEMA,
    },
}
