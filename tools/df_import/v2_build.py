"""Plan v2 (D&D ``tactical`` profile) deterministic compiler into one content pack.

Compiles a validated Plan v2 into a self-contained plugin tree:

- bundle root ``adventures/<chapter_dir>/`` carries ``reference_policy`` set to
  ``adventure-local`` in its manifest, the pure v2 graph in ``adventure.json``
  (Plan-only compile keys stripped by ``graph_v2_from_plan``) and portable
  entities under ``content/`` (``advancement_table``, ``scene``, ``npc``,
  ``handout`` and at most one ``encounter_catalog`` with expanded stat blocks);
- scene backgrounds and handout images are copied inside the bundle under
  ``assets/`` and referenced by bundle-relative paths (``background_asset`` on
  scene entities and ``image`` on handout entities), so runtime background
  materialization and reveal image reads never leave the bundle root;
- the plugin root keeps ``packs/dnd2024`` catalogs, the v3 world template bound
  to its primary lorebook and ``contributes.scene_images`` / ``portraits``.
"""

from __future__ import annotations

import copy
import io
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from PIL import Image, UnidentifiedImageError

from src.compat.foundry.import_plan import sanitize_scene_document
from src.content_modules.refs import PORTABLE_SCENE_SCHEMA
from tools.df_import.build import (
    ADVENTURE_FORMAT_V2,
    CATALOG_DIR,
    CONFIG_SCHEMA,
    REQUIRED_RUNTIME,
    WORLD_RULE_DEFAULT,
    _book_entries,
    _catalog_record,
    _chapter_dir,
    _dumps,
    _prepare_target,
    validate_packaged_image,
)
from tools.df_import.plan import plan_digest
from tools.df_import.plan_check_v2 import check_plan_v2
from tools.df_import.plan_schema import (
    HANDOUT_MEDIA_ROLE,
    MEDIA_IMAGE_SUFFIXES,
    MEDIA_PACKAGE_ROLES_V2,
    PlanError,
)
from tools.df_import.plan_v2 import (
    graph_v2_from_plan,
    normalize_plan_v2,
    source_library_has_content,
)
from tools.df_import.v2_source import compile_source_library

_PLUGIN_ASSET_DIRS = {"scene_image": "assets/scenes", "portrait": "assets/portraits"}
_PLUGIN_ASSET_PATTERNS = {"scene_image": "assets/scenes/*", "portrait": "assets/portraits/*"}
_IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
_MAX_HANDOUT_BYTES = 8 * 1024 * 1024
_MAX_HANDOUT_SIDE = 8192
_MAX_HANDOUT_PIXELS = 40_000_000



def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}

def _validate_handout_image(target_path: str, data: bytes) -> None:
    """Validate a packaged ``handout_image`` binary (fail closed like v1 images)."""

    normalized = str(target_path or "").replace("\\", "/")
    parts = PurePosixPath(normalized).parts
    if (
        not normalized
        or normalized.startswith("/")
        or any(part in {"", ".", ".."} for part in parts)
        or not normalized.startswith("assets/handouts/")
    ):
        raise PlanError(f"packaged handout_image path is invalid: {target_path!r}")
    suffix = PurePosixPath(normalized).suffix.lower()
    expected_format = _IMAGE_FORMATS.get(suffix)
    if expected_format is None:
        raise PlanError(f"packaged handout_image has an unsupported suffix: {target_path!r}")
    if not data or len(data) > _MAX_HANDOUT_BYTES:
        raise PlanError(f"packaged handout_image size is out of range: {target_path!r} ({len(data)} bytes)")
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            if image.format != expected_format:
                raise PlanError(f"packaged handout_image content does not match extension: {target_path}")
            if (
                width < 1
                or height < 1
                or width > _MAX_HANDOUT_SIDE
                or height > _MAX_HANDOUT_SIDE
                or width * height > _MAX_HANDOUT_PIXELS
            ):
                raise PlanError(f"packaged handout_image dimensions are out of range: {width}x{height}")
            image.verify()
    except PlanError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise PlanError(f"packaged handout_image is not readable: {target_path} ({exc})") from exc


def _packaged_specs_v2(plan: Mapping[str, Any]) -> list[dict[str, str]]:
    media = plan.get("media")
    raw_assets = media.get("assets") if isinstance(media, Mapping) else None
    specs: list[dict[str, str]] = []
    for asset in raw_assets or []:
        if not isinstance(asset, Mapping) or asset.get("handling") != "packaged":
            continue
        role = str(asset.get("role") or "")
        if role not in MEDIA_PACKAGE_ROLES_V2:
            raise PlanError(f"packaged media role is invalid for tactical v2: {role!r}")
        asset_id = str(asset.get("asset_id") or "")
        source = str(asset.get("path") or "").replace("\\", "/").strip()
        suffix = PurePosixPath(source).suffix.lower()
        if not asset_id or "/" in asset_id or "\\" in asset_id or ".." in asset_id:
            raise PlanError(f"packaged asset id is invalid: {asset_id!r}")
        if suffix not in MEDIA_IMAGE_SUFFIXES:
            raise PlanError(f"packaged media must be a PNG/JPEG/WebP image: {source!r}")
        if role == HANDOUT_MEDIA_ROLE:
            bundle_rel = f"assets/handouts/{asset_id}{suffix}"
            plugin_rel = ""
            family = ""
            pattern = ""
        else:
            plugin_rel = f"{_PLUGIN_ASSET_DIRS[role]}/{asset_id}{suffix}"
            bundle_rel = f"assets/scenes/{asset_id}{suffix}" if role == "scene_image" else ""
            family = "scene_images" if role == "scene_image" else "portraits"
            pattern = _PLUGIN_ASSET_PATTERNS[role]
        spec = {
            "asset_id": asset_id,
            "role": role,
            "source_path": source,
            "target_path": plugin_rel,
            "bundle_path": bundle_rel,
            "family": family,
            "pattern": pattern,
        }
        specs.append(spec)
    return specs


def _read_packaged_binaries(
    specs: list[dict[str, str]], source_root: str | Path | None,
) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """Return ``(plugin_binaries, bundle_rel_binaries)`` keyed by relative path."""

    if not specs:
        return {}, {}
    if source_root is None:
        raise PlanError(
            "plan packages media assets; pass the run directory that holds media/ (source_root)"
        )
    run_root = Path(source_root).resolve()
    media_root = (run_root / "media").resolve()
    plugin_binaries: dict[str, bytes] = {}
    bundle_binaries: dict[str, bytes] = {}
    for spec in specs:
        raw_source = run_root / spec["source_path"]
        if raw_source.is_symlink():
            raise PlanError(f"packaged media must not be a symlink: {spec['source_path']}")
        source = raw_source.resolve()
        try:
            source.relative_to(media_root)
        except ValueError as exc:
            raise PlanError(f"packaged media must stay under media/: {spec['source_path']!r}") from exc
        if not source.is_file():
            raise PlanError(f"packaged media source file is missing: {spec['source_path']}")
        data = source.read_bytes()
        role = spec["role"]
        if role == HANDOUT_MEDIA_ROLE:
            _validate_handout_image(f"assets/handouts/{spec['asset_id']}{source.suffix.lower()}", data)
            bundle_binaries[spec["bundle_path"]] = data
        else:
            validate_packaged_image(role, spec["target_path"], data)
            plugin_binaries[spec["target_path"]] = data
            if spec["bundle_path"]:
                bundle_binaries[spec["bundle_path"]] = data
    return plugin_binaries, bundle_binaries


def _manifest_plugin_v2(
    plan: Mapping[str, Any], specs: list[dict[str, str]],
) -> dict[str, Any]:
    module = _mapping(plan.get("module"))
    adventure = _mapping(plan.get("adventure"))
    world = _mapping(plan.get("world"))
    catalogs = _mapping(plan.get("catalogs"))
    plugin_id = str(module.get("plugin_id") or "")
    chapter_dir = _chapter_dir(dict(module), dict(adventure))
    language = str(module.get("language") or "")

    contributes: dict[str, list[str]] = {}
    if world:
        contributes["world_templates"] = ["content/worlds/*.json"]
        book = world.get("book")
        if (
            isinstance(book, Mapping)
            and book.get("entries")
            and not source_library_has_content(plan)
        ):
            contributes["lorebooks"] = ["content/lorebooks/*.json"]
    roles = {spec["role"] for spec in specs}
    if "portrait" in roles:
        contributes["portraits"] = [_PLUGIN_ASSET_PATTERNS["portrait"]]
    if "scene_image" in roles:
        contributes["scene_images"] = [_PLUGIN_ASSET_PATTERNS["scene_image"]]
    capabilities = ["content.world"] if world else []
    if "scene_image" in roles:
        capabilities.append("content.scene-image")

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": plugin_id,
        "name": str(module.get("name") or ""),
        "version": str(module.get("version") or "0.0.0"),
        "description": str(
            module.get("description") or adventure.get("summary") or module.get("name") or ""
        ),
        "plugin_type": "content-pack",
        "content_profile": "adventure-module",
        "content_delivery_mode": "catalog",
        "config_schema": "config.schema.json",
        "adventure_packages": [f"adventures/{chapter_dir}"],
        "capabilities": capabilities,
        "permissions": ["content.read"],
        "contributes": contributes,
        "default_locale": language,
        "supported_locales": [language],
    }
    if any(catalogs.get(field) for field in ("monsters", "encounters", "npcs", "items")):
        manifest["ruleset_catalogs"] = [CATALOG_DIR]
    return manifest


def _token_v2(row: Mapping[str, Any], plugin_id: str) -> dict[str, Any]:
    token: dict[str, Any] = {
        "schema_version": 1,
        "kind": "token",
        "canonical_id": str(row.get("token_id") or ""),
        "position": {"x": float(row.get("x") or 0), "y": float(row.get("y") or 0)},
        "disposition": int(row.get("disposition", 0) or 0),
        "hidden": bool(row.get("hidden", False)),
    }
    npc_ref = row.get("npc_ref")
    if isinstance(npc_ref, str) and ":" in npc_ref:
        token["actor_ref"] = {
            "source_kind": "module",
            "source_id": plugin_id,
            "kind": "npc",
            "id": npc_ref.split(":", 1)[1],
        }
    return token


def _wall_v2(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "kind": "wall",
        "canonical_id": str(row.get("wall_id") or ""),
        "endpoints": {
            "x0": float(row.get("x0") or 0),
            "y0": float(row.get("y0") or 0),
            "x1": float(row.get("x1") or 0),
            "y1": float(row.get("y1") or 0),
        },
        "door": int(row.get("door", 0) or 0),
        "door_state": int(row.get("door_state", 0) or 0),
    }


def _entity_envelope(kind: str, entity_id: str, plugin_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "kind": kind,
        "id": entity_id,
        "source_ref": f"module:{plugin_id}",
        "automation_level": "deterministic",
    }


def _scene_entity(row: Mapping[str, Any], plugin_id: str, spec: Mapping[str, str]) -> dict[str, Any]:
    scene_id = str(row.get("scene_id") or "")
    display_name = str(row.get("name") or scene_id)
    payload = {
        "schema_version": 1,
        "kind": "scene",
        "canonical_id": scene_id,
        "display_name": display_name,
        "placeables": {
            "tokens": {
                str(t.get("token_id")): _token_v2(t, plugin_id)
                for t in row.get("tokens") or []
                if isinstance(t, Mapping)
            },
            "walls": {
                str(w.get("wall_id")): _wall_v2(w)
                for w in row.get("walls") or []
                if isinstance(w, Mapping)
            },
        },
    }
    clean_payload, _scrubbed = sanitize_scene_document(payload)
    entity = _entity_envelope("scene", scene_id, plugin_id)
    entity["name"] = display_name
    entity["spec"] = PORTABLE_SCENE_SCHEMA
    entity["tactical_scene"] = clean_payload
    entity["background_asset"] = spec["bundle_path"]
    # R2-3：场景持驻 NPC 由场景 token 的 npc_ref 推导（去重保序），供自由场景
    # 投影（scene_projection 的 anchor.npc_refs）与场景资源引用复用同一份声明。
    npc_refs: list[str] = []
    for token in row.get("tokens") or []:
        if not isinstance(token, Mapping):
            continue
        ref = str(token.get("npc_ref") or "")
        if ref.startswith("npc:") and len(ref) > 4 and ref not in npc_refs:
            npc_refs.append(ref)
    if npc_refs:
        entity["npc_refs"] = npc_refs
    if isinstance(row.get("source_refs"), list) and row["source_refs"]:
        entity["source_refs"] = copy.deepcopy(row["source_refs"])
    return entity


def _advancement_entity(rows: list[Any], plugin_id: str) -> dict[str, Any]:
    entity = _entity_envelope("advancement_table", "milestone_advancement", plugin_id)
    entity["milestones"] = copy.deepcopy(rows)
    return entity


def _npc_entity(row: Mapping[str, Any], plugin_id: str) -> dict[str, Any]:
    entity = _entity_envelope("npc", str(row.get("npc_id") or ""), plugin_id)
    entity["automation_level"] = "guided"
    entity["name"] = str(row.get("name") or "")
    entity["description"] = str(row.get("description") or "")
    if isinstance(row.get("source_refs"), list) and row["source_refs"]:
        entity["source_refs"] = copy.deepcopy(row["source_refs"])
    if isinstance(row.get("actor_view"), dict) and row["actor_view"]:
        entity["actor_view"] = copy.deepcopy(row["actor_view"])
    return entity


def _handout_entity(
    row: Mapping[str, Any], plugin_id: str, asset_spec: Mapping[str, str] | None,
) -> dict[str, Any]:
    entity = _entity_envelope("handout", str(row.get("handout_id") or ""), plugin_id)
    entity["automation_level"] = "guided"
    entity["name"] = str(row.get("name") or "")
    entity["description"] = str(row.get("description") or "")
    if asset_spec is not None:
        entity["image"] = asset_spec["bundle_path"]
    return entity


def _write_json(root: Path, relative: str, payload: Any, written: list[str]) -> None:
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise PlanError(f"refusing to write outside --out: {relative}") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_dumps(payload), encoding="utf-8", newline="\n")
    written.append(relative)


def _write_bytes(root: Path, relative: str, payload: bytes, written: list[str]) -> None:
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise PlanError(f"refusing to write outside --out: {relative}") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    written.append(relative)


def _expanded_encounter_presets(
    target: Path, normalized: Mapping[str, Any], plugin_id: str,
) -> list[dict[str, Any]]:
    catalogs = _mapping(normalized.get("catalogs"))
    raw_encounters = catalogs.get("encounters") or []
    if not raw_encounters:
        return []
    from src.rulesets.dnd2024.combat.preset_enemies import resolve_preset_enemies
    from src.rulesets.dnd2024.content.catalog import (
        DndContentCatalog,
        core_catalog_sources,
        load_catalog_dir,
        validate_catalog_source,
    )

    module_source_label = f"module:{plugin_id}"
    source = load_catalog_dir(target / CATALOG_DIR, source_label=module_source_label)
    validate_catalog_source([source])
    catalog = DndContentCatalog([source, *core_catalog_sources()])
    presets: list[dict[str, Any]] = []
    for record in raw_encounters:
        if not isinstance(record, Mapping):
            continue
        encounter_id = str(record.get("encounter_id") or "")
        difficulty = str(record.get("difficulty") or "standard")
        preset_input = {
            "id": encounter_id,
            "name": str(record.get("name") or encounter_id),
            "description": str(record.get("description") or ""),
            "difficulty": difficulty,
            "source_ref": module_source_label,
            "enemies": copy.deepcopy(record.get("enemies") or []),
        }
        expanded = resolve_preset_enemies(
            preset_input, {}, content_catalog=catalog, content_source=module_source_label,
        )
        presets.append({**preset_input, "enemies": copy.deepcopy(list(expanded or []))})
    return presets


def build_v2(
    plan: dict[str, Any],
    out_dir: str | Path,
    *,
    source_root: str | Path | None = None,
) -> dict[str, Any]:
    """Compile a Plan v2 into ``out_dir`` (must be a directory named after ``plugin_id``)."""

    raw = dict(plan) if isinstance(plan, dict) else {}
    plan_issues = check_plan_v2(raw)
    blockers = [item for item in plan_issues if item.get("severity") == "blocker"]
    if blockers:
        first = blockers[0]
        raise PlanError(
            f"{len(blockers)} plan blocker(s); first: {first.get('path')}: {first.get('message')}"
        )
    normalized = normalize_plan_v2(raw)
    module = normalized["module"]
    adventure = normalized["adventure"]
    plugin_id = str(module["plugin_id"])
    adventure_id = str(module.get("adventure_id") or f"plugin:{plugin_id}")
    language = str(module["language"])
    world = _mapping(normalized.get("world"))
    catalogs = _mapping(normalized.get("catalogs"))
    chapter_dir = _chapter_dir(dict(module), dict(adventure))
    world_id = str(world.get("world_id") or "")
    target = Path(out_dir)
    source_backed = source_library_has_content(normalized)
    compiled_source = compile_source_library(normalized, plugin_id) if source_backed else None

    specs = _packaged_specs_v2(normalized)
    plugin_binaries, bundle_binaries = _read_packaged_binaries(specs, source_root)
    bundle_specs = {spec["asset_id"]: spec for spec in specs}
    handout_specs = {
        spec["asset_id"]: spec for spec in specs if spec["role"] == HANDOUT_MEDIA_ROLE
    }

    bundle_manifest = {
        "schema_version": 1,
        "adventure_id": adventure_id,
        "version": str(module.get("version") or "0.0.0"),
        "format": ADVENTURE_FORMAT_V2,
        "world_policy": str(module.get("world_policy") or "fixed"),
        "recommended_world_id": world_id,
        "required_runtime": dict(REQUIRED_RUNTIME),
        "default_locale": language,
        "supported_locales": [language],
        "reference_policy": "adventure-local",
    }
    if source_backed:
        # R3a-2：仅声明结构化形式能力的包由 bundle 自己选择 structured recipe；
        # 旧 Plan/旧 book-backed 包缺省保持 legacy。
        bundle_manifest["context_recipe"] = "structured"

    files: dict[str, Any] = {
        "plugin.json": _manifest_plugin_v2(normalized, specs),
        "config.schema.json": copy.deepcopy(CONFIG_SCHEMA),
        f"adventures/{chapter_dir}/manifest.json": bundle_manifest,
        f"adventures/{chapter_dir}/adventure.json": graph_v2_from_plan(normalized),
        f"adventures/{chapter_dir}/locales/{language}/adventure.json": {
            "locale_schema_version": 1,
            "locale": language,
            "target": {"kind": "adventure", "id": chapter_dir},
            "fields": {
                "name": str(adventure.get("name") or ""),
                "summary": str(adventure.get("summary") or ""),
            },
        },
    }

    bundle_root_rel = f"adventures/{chapter_dir}"
    if adventure.get("milestone_advancement"):
        files[f"{bundle_root_rel}/content/advancement.json"] = _advancement_entity(
            list(adventure["milestone_advancement"]), plugin_id,
        )
    for row in adventure.get("scenes") or []:
        if isinstance(row, Mapping):
            spec = bundle_specs.get(str(row.get("asset_id") or ""), {})
            files[f"{bundle_root_rel}/content/scenes/{row.get('scene_id')}.json"] = _scene_entity(
                row, plugin_id, spec,
            )
    for row in adventure.get("npc_entities") or []:
        if isinstance(row, Mapping):
            files[f"{bundle_root_rel}/content/npcs/{row.get('npc_id')}.json"] = _npc_entity(
                row, plugin_id,
            )
    for row in adventure.get("handouts") or []:
        if isinstance(row, Mapping):
            aid = str(row.get("asset_id") or "")
            files[f"{bundle_root_rel}/content/handouts/{row.get('handout_id')}.json"] = _handout_entity(
                row, plugin_id, handout_specs.get(aid) if aid else None,
            )
    if compiled_source is not None:
        for relative, entity in compiled_source["files"].items():
            files[f"{bundle_root_rel}/{relative}"] = entity

    if any(catalogs.get(field) for field in ("monsters", "encounters", "npcs", "items")):
        files[f"{CATALOG_DIR}/monsters.json"] = [
            _catalog_record("monster", record, plugin_id, "profile_id")
            for record in catalogs.get("monsters") or []
        ]
        files[f"{CATALOG_DIR}/encounters.json"] = [
            _catalog_record("encounter_profile", record, plugin_id, "encounter_id")
            for record in catalogs.get("encounters") or []
        ]
        files[f"{CATALOG_DIR}/npcs.json"] = [
            _catalog_record("npc_statblock", record, plugin_id, "statblock_id")
            for record in catalogs.get("npcs") or []
        ]
        if catalogs.get("items"):
            files[f"{CATALOG_DIR}/items.json"] = [
                _catalog_record("item", record, plugin_id, "item_id")
                for record in catalogs.get("items") or []
            ]

    if world and world_id:
        template = _mapping(world.get("template"))
        book = world.get("book")
        world_template: dict[str, Any] = {
            "id": world_id,
            "world_id": world_id,
            "world_name": str(template.get("world_name") or ""),
            "language": str(template.get("language") or language),
            "description": str(template.get("description") or ""),
            "world_setting": str(template.get("world_setting") or ""),
            "starter_scene": str(template.get("starter_scene") or ""),
            "default_rule": str(template.get("default_rule") or WORLD_RULE_DEFAULT),
        }
        scene_refs = [
            {"kind": "asset", "path": spec["target_path"]}
            for spec in specs
            if spec["role"] == "scene_image"
        ]
        if scene_refs:
            world_template["scene_image"] = scene_refs[0]
            if len(scene_refs) > 1:
                world_template["scene_images"] = scene_refs
        # R2-1：派生展示文本的出处（粗粒度 source_pages；裁决 2027-01-02）。
        # 写入 v3 world 定义的保留 ``source`` 键（WorldDraft.source），不进 fields。
        template_source_pages = template.get("source_pages")
        if isinstance(template_source_pages, list) and template_source_pages:
            world_template["source"] = {"source_pages": [int(p) for p in template_source_pages]}
        if isinstance(book, Mapping) and book.get("entries") and not source_backed:
            book_id = str(book.get("id") or "")
            portrait_paths = {
                spec["asset_id"]: spec["target_path"]
                for spec in specs
                if spec["role"] == "portrait"
            }
            world_template["world_schema_version"] = 3
            world_template["primary_lorebook_ref"] = f"module:{plugin_id}:lorebook:{book_id}"
            files[f"content/lorebooks/{book_id}.json"] = {
                "id": book_id,
                "name": str(book.get("name") or ""),
                "language": str(template.get("language") or language),
                "entries": _book_entries(book.get("entries") or [], portrait_paths),
            }
        else:
            world_template["starter_lorebook"] = []
        files[f"content/worlds/{world_id}.json"] = world_template

    _prepare_target(target, plugin_id)
    root = target.resolve()
    written: list[str] = []
    for relative, payload in files.items():
        _write_json(root, relative, payload, written)
    for relative, payload in plugin_binaries.items():
        _write_bytes(root, relative, payload, written)
    for relative, payload in bundle_binaries.items():
        _write_bytes(root, f"{bundle_root_rel}/{relative}", payload, written)

    presets = _expanded_encounter_presets(target, normalized, plugin_id)
    if presets:
        catalog_entity = _entity_envelope("encounter_catalog", "encounters", plugin_id)
        catalog_entity["name"] = str(adventure.get("name") or adventure_id)
        catalog_entity["presets"] = presets
        _write_json(
            root, f"{bundle_root_rel}/content/encounters/catalog.json", catalog_entity, written,
        )

    result = {
        "ok": True,
        "plugin_id": plugin_id,
        "adventure_id": adventure_id,
        "world_id": world_id,
        "out_dir": str(target),
        "plan_digest": plan_digest(normalized),
        "files": sorted(written),
        "assets": [
            {
                "asset_id": spec["asset_id"],
                "role": spec["role"],
                "path": spec["target_path"] or f"{bundle_root_rel}/{spec['bundle_path']}",
            }
            for spec in specs
        ],
    }
    if compiled_source is not None:
        # 只出计数字段，不回显块身份/正文/标题。
        result["source_report"] = copy.deepcopy(compiled_source["counts"])
    return result


__all__ = ["build_v2"]
