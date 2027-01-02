"""Adventure catalogue and server-owned compatibility resolution."""

from __future__ import annotations

import io
import json
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from src.adventures.registry import AdventureSource, AdventureSourceRegistry
from src.adventures.resolver import (
    AdventureResolution,
    AdventureResolver,
    AdventureSourceConflict,
    binding_matches,
    binding_source,
    binding_uses_source,
    is_source_aware_binding,
)
from src.adventures import (
    AdventureBundleError,
    AdventureBundleLoader,
    LoadedAdventureBundle,
    adventure_display_text,
    is_builtin_adventure_directory,
)
from src.adventures.gates import gates_satisfied
from src.adventures.progress import ending_node_id
from src.adventures.reveals import (
    handout_entity_id,
    project_handout_reveals,
    reveal_visible_to,
    stored_reveals,
    validate_handout_image_path,
)
from src.adventures.scene_context import project_scene_objectives
from src.adventures.graph_v2 import (
    ADVENTURE_GRAPH_FORMAT_V2,
    AdventureGraphV2Error,
    project_graph_v2,
    validate_graph_v2,
)
from src.engine.language import DEFAULT_LANGUAGE, localized_text, normalize_language
from src.engine.modules import affection, adventure_runtime_state, game_config
from src.engine.world.read import world_entities
from src.rulesets.registry import RulesetRuntimeRegistry

_DIRECTORY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
_PACKAGE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]*$")
MAX_ADVENTURE_PACKAGE_BYTES = 5 * 1024 * 1024
MAX_ADVENTURE_FILE_BYTES = 1024 * 1024
MAX_ADVENTURE_FILES = 256


@dataclass(frozen=True)
class AdventureDependencies:
    adventure_loader: AdventureBundleLoader | AdventureResolver
    list_instances: Callable[[], list[Any]]
    load_rule_by_id: Callable[[str, str], Any | None]
    ruleset_registry: RulesetRuntimeRegistry
    default_runtime_requirement: Callable[[], dict[str, Any]]
    builtin_adventures_dir: Path | None = None
    # MOD-02 的跨来源目录是可选依赖：保留 standalone 测试与旧嵌入的
    # 单一 loader 构造方式，同时让 WebAPI 可以解析 content-pack 来源。
    adventure_registry: AdventureSourceRegistry | None = None
    # FIX-02 §4.1：唯一 resolver（来源互斥 + 明确来源 + 冲突 fail closed）。
    # 给出时优先于 registry/loader 两条旧路径。
    adventure_resolver: AdventureResolver | None = None
    # 保护磁盘上已持久化（含暂停/已结束/未加载）的存档，避免误删或覆写绑定中的自定义冒险包。
    list_save_metadata: Callable[[], list[dict[str, Any]]] | None = None


def _user_adventure_root(
    dependencies: AdventureDependencies,
    *,
    create: bool = False,
) -> Path:
    """Return the writable user source without falling back to builtin data.

    The resolver deliberately keeps a registered user source even before its
    directory exists.  Authoring code must use that explicit source; the
    resolver's compatibility ``adventures_dir`` property is allowed to fall
    back to builtin only for legacy read paths.
    """

    resolver = dependencies.adventure_resolver
    if resolver is None and isinstance(dependencies.adventure_loader, AdventureResolver):
        resolver = dependencies.adventure_loader
    if resolver is not None:
        source = resolver.source_for("user")
        if source is None:
            raise ValueError("custom adventures require a registered user Adventure source")
        root = source.loader.adventures_dir
    else:
        root = dependencies.adventure_loader.adventures_dir
        builtin_root = dependencies.builtin_adventures_dir
        if builtin_root is not None and root.resolve() == Path(builtin_root).resolve():
            raise ValueError("custom adventures require a separate user Adventure source")
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def _runtime_for_rule(
    dependencies: AdventureDependencies,
    rule_id: str,
    language: str,
) -> Any | None:
    rule = dependencies.load_rule_by_id(
        str(rule_id or "").strip(), language,
    )
    if rule is None:
        return None
    try:
        return dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError):
        return None


def _compatibility(
    bundle: LoadedAdventureBundle, runtime: Any | None, world_id: str,
    rule_id: str = "",
) -> tuple[str, list[str]]:
    from src.adventures.compatibility import compatibility_reasons
    reasons = compatibility_reasons(bundle.manifest, runtime, world_id, rule_id)
    return ("compatible" if not reasons else "incompatible", reasons)


def list_adventures(
    dependencies: AdventureDependencies,
    rule_id: str = "",
    world_id: str = "",
    language: str = "",
) -> dict[str, Any]:
    runtime = _runtime_for_rule(dependencies, rule_id, language)
    try:
        resolutions = _list_resolutions(dependencies, language)
    except AdventureBundleError as exc:
        return {"ok": False, "error_code": "ADVENTURE_CATALOG_INVALID", "error": str(exc)}
    items: list[dict[str, Any]] = []
    required_rule_names: dict[str, str] = {}
    for resolution in resolutions:
        bundle = resolution.bundle
        status, reasons = _compatibility(bundle, runtime, world_id, rule_id)
        adventure = bundle.adventure
        usages = _bound_games(dependencies, resolution)
        builtin = resolution.source_kind == "builtin" or _is_builtin_bundle(
            dependencies, bundle,
        )
        name, summary = adventure_display_text(adventure, str(adventure["id"]))
        required_rule_id = bundle.manifest.required_rule_id
        required_rule_name = ""
        if required_rule_id:
            if required_rule_id not in required_rule_names:
                rule = dependencies.load_rule_by_id(required_rule_id, language)
                required_rule_names[required_rule_id] = str(
                    getattr(rule, "rule_name", "") or required_rule_id
                )
            required_rule_name = required_rule_names[required_rule_id]
        items.append({
            "adventure_id": bundle.manifest.adventure_id,
            "version": bundle.manifest.version,
            "format": bundle.manifest.format,
            "content_locale": bundle.locale,
            "supported_locales": list(bundle.manifest.supported_locales),
            "world_policy": bundle.manifest.world_policy,
            "recommended_world_id": bundle.manifest.recommended_world_id,
            "required_rule_id": required_rule_id,
            "required_rule_name": required_rule_name,
            "required_runtime": {
                "id": bundle.manifest.required_runtime_id,
                "minimum_version": bundle.manifest.required_runtime_version,
            },
            "name": name,
            "summary": summary,
            "estimated_minutes": int(adventure.get("estimated_minutes", 0) or 0),
            "compatibility": status,
            "incompatibility_reasons": reasons,
            "directory_id": bundle.root.name,
            "source": "builtin" if builtin else "custom",
            "source_kind": resolution.source_kind,
            "source_id": resolution.source_id,
            "custom": not builtin,
            # A plugin/builtin package is never directly editable, even when it
            # is not bound to a save; the UI must offer Copy/Fork instead.
            "editable": _user_owned_package(dependencies, resolution) and not usages,
            "in_use": len(usages),
        })
    conflicts = _source_conflicts(dependencies, language)
    result: dict[str, Any] = {"ok": True, "adventures": items}
    if conflicts:
        # §4.2：重名必须显式暴露给 UI（recovery），不静默挑一个来源。
        result["source_conflicts"] = conflicts
    return result


def _list_resolutions(
    dependencies: AdventureDependencies,
    language: str = "",
) -> list[AdventureResolution]:
    resolver = dependencies.adventure_resolver
    if resolver is not None:
        return resolver.list_resolutions(language)
    registry = dependencies.adventure_registry
    if registry is not None:
        return [
            AdventureResolution(bundle, source.kind, source.source_id)
            for bundle, source in registry.list(language)
        ]
    return [
        AdventureResolution(bundle, "", "")
        for bundle in dependencies.adventure_loader.list(language)
    ]


def _source_conflicts(
    dependencies: AdventureDependencies,
    language: str = "",
) -> dict[str, list[str]]:
    resolver = dependencies.adventure_resolver
    if resolver is not None:
        try:
            return resolver.conflicts(language)
        except Exception:  # noqa: BLE001 - 冲突信息是诊断，不影响目录本身
            return {}
    registry = dependencies.adventure_registry
    if registry is not None:
        try:
            return registry.conflicts(language)
        except Exception:  # noqa: BLE001
            return {}
    return {}


def _bound_games(
    dependencies: AdventureDependencies,
    resolution: AdventureResolution,
    *,
    fail_closed: bool = False,
) -> list[str]:
    def matches(binding: dict[str, Any]) -> bool:
        if str(binding.get("adventure_id") or "") != resolution.adventure_id:
            return False
        return binding_uses_source(binding, resolution.source_kind, resolution.source_id)

    bound: list[str] = []
    seen: set[str] = set()
    for instance in dependencies.list_instances():
        if not matches(getattr(instance, "adventure_binding", {}) or {}):
            continue
        key = "|".join(instance.game_key)
        if key not in seen:
            seen.add(key)
            bound.append(key)
    scanner = getattr(dependencies, "list_save_metadata", None)
    if callable(scanner):
        try:
            entries = scanner() or []
        except Exception as exc:  # noqa: BLE001 - 列表读取容错，破坏性写删 fail closed
            if fail_closed:
                raise PermissionError(
                    "unable to verify persisted save bindings; refusing destructive operation"
                ) from exc
            entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if fail_closed and entry.get("metadata_readable") is False:
                raise PermissionError(
                    "a persisted save has unreadable metadata; refusing destructive operation"
                )
            if not matches(entry):
                continue
            key = str(entry.get("game_key") or "")
            if key and key not in seen:
                seen.add(key)
                bound.append(key)
    return bound


def _is_builtin_bundle(
    dependencies: AdventureDependencies,
    bundle: LoadedAdventureBundle,
) -> bool:
    builtin_root = dependencies.builtin_adventures_dir
    return is_builtin_adventure_directory(bundle.root) or (
        isinstance(builtin_root, Path)
        and bundle.root.parent.resolve() == builtin_root.resolve()
    )


def _user_owned_package(
    dependencies: AdventureDependencies,
    resolution: AdventureResolution,
) -> bool:
    """Whether this server may overwrite or delete the resolved package.

    Only an explicit ``user`` source owns writable files.  ``builtin`` and
    ``plugin`` packages are read-only and must be copied into the user source
    first.  A legacy single-loader resolution carries no source identity, so
    ownership is then proven by the real path (after ``resolve()``) living
    inside the writable user root — never by assuming "unknown" means user.
    """

    if resolution.source_kind and resolution.source_kind != "user":
        return False
    if _is_builtin_bundle(dependencies, resolution.bundle):
        return False
    try:
        user_root = _user_adventure_root(dependencies).resolve()
    except (OSError, ValueError):
        # No verifiable writable user source: fail closed.
        return False
    root = resolution.bundle.root.resolve()
    return root != user_root and root.is_relative_to(user_root)


def _writable_user_package(
    dependencies: AdventureDependencies,
    adventure_id: str,
    language: str = "",
) -> AdventureResolution:
    """Resolve an edit/delete target and enforce user-source ownership first."""

    resolution = _resolve_with_source(dependencies, adventure_id, language)
    if not _user_owned_package(dependencies, resolution):
        if resolution.source_kind == "plugin":
            raise PermissionError(
                "plugin adventures are read-only; copy the package into user "
                "adventures before editing or deleting it"
            )
        if (
            resolution.source_kind == "builtin"
            or _is_builtin_bundle(dependencies, resolution.bundle)
        ):
            raise PermissionError(
                "built-in adventures must be copied before editing or deleting"
            )
        raise PermissionError(
            "adventure is not owned by the user adventure directory; copy the "
            "package before editing or deleting it"
        )
    return resolution


def _resolve_bundle(
    dependencies: AdventureDependencies,
    adventure_id: str,
    language: str = "",
) -> LoadedAdventureBundle:
    return _resolve_with_source(dependencies, adventure_id, language).bundle


def _resolve_with_source(
    dependencies: AdventureDependencies,
    adventure_id: str,
    language: str = "",
    *,
    source_kind: str = "",
    source_id: str = "",
) -> AdventureResolution:
    """Resolve through the single resolver (FIX-02 §4.1).

    ``AdventureSourceConflict`` (id 跨来源重名且未指定来源) 以
    :class:`ValueError` 形式向上冒泡：调用方必须 fail closed 并给出 recovery，
    不允许静默挑一个来源。
    """

    try:
        if dependencies.adventure_resolver is not None:
            return dependencies.adventure_resolver.resolve_with_source(
                str(adventure_id or ""), language,
                source_kind=source_kind, source_id=source_id,
            )
        # 组合根也可能把 resolver 作为 adventure_loader 传进来（同一对象同时提供
        # loader 表面与来源感知解析）。
        loader = dependencies.adventure_loader
        resolve_with_source = getattr(loader, "resolve_with_source", None)
        if callable(resolve_with_source):
            return resolve_with_source(
                str(adventure_id or ""), language,
                source_kind=source_kind, source_id=source_id,
            )
        if dependencies.adventure_registry is not None:
            bundle, source = dependencies.adventure_registry.resolve(
                str(adventure_id or ""), language,
                source_kind=source_kind, source_id=source_id,
            )
            return AdventureResolution(bundle, source.kind, source.source_id)
        bundle = loader.resolve(str(adventure_id or ""), language)
        return AdventureResolution(bundle, "", "")
    except AdventureBundleError as exc:
        raise ValueError(str(exc)) from exc


def _json_files(root: Path) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for path in sorted(root.rglob("*.json")):
        relative = path.relative_to(root).as_posix()
        result[relative] = json.loads(path.read_text(encoding="utf-8"))
    return result


def adventure_bundle_files(bundle: LoadedAdventureBundle) -> dict[str, Any]:
    """Portable editable JSON snapshot of an already validated owner bundle."""
    return _json_files(bundle.root)


def adventure_detail(
    dependencies: AdventureDependencies,
    adventure_id: str,
    language: str = "",
) -> dict[str, Any]:
    resolution = _resolve_with_source(dependencies, adventure_id, language)
    bundle = resolution.bundle
    usages = _bound_games(dependencies, resolution)
    builtin = _is_builtin_bundle(dependencies, bundle)
    return {
        "ok": True,
        "adventure": {
            "adventure_id": bundle.manifest.adventure_id,
            "directory_id": bundle.root.name,
            "version": bundle.manifest.version,
            "format": bundle.manifest.format,
            "content_digest": bundle.content_digest,
            "custom": not builtin,
            "source_kind": resolution.source_kind,
            "source_id": resolution.source_id,
            "editable": _user_owned_package(dependencies, resolution) and not usages,
            "bound_games": usages,
            "files": _json_files(bundle.root),
        },
    }


def validate_directory_id(value: Any) -> str:
    directory_id = str(value or "").strip().lower()
    if not _DIRECTORY_ID_RE.fullmatch(directory_id):
        raise ValueError("adventure directory_id must use lowercase canonical characters")
    return directory_id


def _validate_package_id(value: Any) -> str:
    adventure_id = str(value or "").strip()
    if not _PACKAGE_ID_RE.fullmatch(adventure_id) or adventure_id.startswith("core:"):
        raise ValueError("custom adventure_id must be canonical and must not use the core namespace")
    return adventure_id


def _ensure_identity_available(
    dependencies: AdventureDependencies,
    adventure_id: str,
) -> None:
    for bundle in dependencies.adventure_loader.list(""):
        if bundle.manifest.adventure_id == adventure_id:
            raise ValueError(f"adventure identity already exists: {adventure_id}")


def _write_json_files(root: Path, files: Any) -> None:
    if not isinstance(files, dict) or not files or len(files) > MAX_ADVENTURE_FILES:
        raise ValueError("adventure files must be a non-empty bounded object")
    total = 0
    for raw_name, value in files.items():
        name = str(raw_name or "").replace("\\", "/")
        relative = PurePosixPath(name)
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or relative.suffix != ".json"
            or not relative.parts
        ):
            raise ValueError(f"invalid adventure file path: {name}")
        payload = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")
        if len(payload) > MAX_ADVENTURE_FILE_BYTES:
            raise ValueError(f"adventure file is too large: {name}")
        total += len(payload)
        if total > MAX_ADVENTURE_PACKAGE_BYTES:
            raise ValueError("adventure package is too large")
        target = root.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)


def _validated_stage(
    dependencies: AdventureDependencies,
    directory_id: str,
    files: dict[str, Any],
) -> tuple[Path, Any]:
    parent = _user_adventure_root(dependencies).parent
    parent.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.TemporaryDirectory(prefix="diceframe-adventure-", dir=parent)
    root = Path(temporary.name) / directory_id
    root.mkdir()
    try:
        _write_json_files(root, files)
        bundle = AdventureBundleLoader(Path(temporary.name)).load(directory_id, "")
    except Exception:
        temporary.cleanup()
        raise
    return root, temporary


def copy_adventure(
    dependencies: AdventureDependencies,
    adventure_id: str,
    body: dict[str, Any],
    language: str = "",
) -> dict[str, Any]:
    source = _resolve_bundle(dependencies, adventure_id, language)
    directory_id = validate_directory_id(body.get("directory_id"))
    user_root = _user_adventure_root(dependencies)
    target = user_root / directory_id
    if target.exists():
        raise ValueError(f"adventure directory already exists: {directory_id}")
    new_id = _validate_package_id(body.get("adventure_id") or f"user:{directory_id}")
    _ensure_identity_available(dependencies, new_id)
    files = _json_files(source.root)
    manifest = dict(files.get("manifest.json") or {})
    manifest.update({
        "adventure_id": new_id,
        "version": str(body.get("version") or "1.0.0").strip(),
        "custom": True,
        "source_adventure_id": source.manifest.adventure_id,
    })
    files["manifest.json"] = manifest
    requested_locale = str(body.get("locale") or "").replace("_", "-")
    locale = (
        requested_locale
        if requested_locale in source.manifest.supported_locales
        else source.manifest.default_locale
    )
    locale_path = f"locales/{locale}/adventure.json"
    locale_file = files.get(locale_path)
    if isinstance(locale_file, dict):
        fields = locale_file.setdefault("fields", {})
        tutorial = fields.setdefault("tutorial", {}) if isinstance(fields, dict) else {}
        if isinstance(tutorial, dict):
            if str(body.get("name") or "").strip():
                tutorial["name"] = str(body["name"]).strip()
            if str(body.get("summary") or "").strip():
                tutorial["summary"] = str(body["summary"]).strip()
    staged, temporary = _validated_stage(dependencies, directory_id, files)
    try:
        user_root.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged), str(target))
    finally:
        temporary.cleanup()
    bundle = dependencies.adventure_loader.resolve(new_id, language)
    return {
        "ok": True,
        "adventure_id": bundle.manifest.adventure_id,
        "directory_id": directory_id,
        "content_digest": bundle.content_digest,
    }


def review_native_adventure_fork(dependencies: AdventureDependencies, payload: dict[str, Any], directory_id: str,
                                source: LoadedAdventureBundle | None = None) -> dict[str, Any]:
    """Validate an editable native snapshot in its original graph format."""
    from copy import deepcopy
    if source is not None and any(path.is_file() and path.suffix.lower() != ".json" for path in source.root.rglob("*")):
        raise ValueError("native adventure Fork currently requires a JSON-only package; copy declared module images separately")
    directory = validate_directory_id(directory_id)
    identity = f"user:{directory}"
    _ensure_identity_available(dependencies, identity)
    if (_user_adventure_root(dependencies) / directory).exists():
        raise ValueError("adventure target already exists")
    files = deepcopy(payload.get("files"))
    if not isinstance(files, dict) or not isinstance(files.get("manifest.json"), dict):
        raise ValueError("native adventure files are required")
    manifest = files["manifest.json"]
    manifest.update({"adventure_id": identity, "custom": True})
    # Locale projections must show the reviewed name too; otherwise an overlay
    # silently hides the user's edit when the copied adventure is selected.
    graph = files.get("adventure.json")
    if isinstance(graph, dict):
        name = adventure_display_text(graph)[0]
        for value in files.values():
            if isinstance(value, dict) and value.get("target", {}).get("kind") == "adventure":
                fields = value.get("fields", {})
                if name and isinstance(fields, dict):
                    if isinstance(fields.get("tutorial"), dict):
                        fields["tutorial"]["name"] = name
                    elif "name" in fields:
                        fields["name"] = name
    staged, temporary = _validated_stage(dependencies, directory, files)
    try:
        bundle = AdventureBundleLoader(staged.parent).load(directory)
        return {"directory_id": directory, "files": files, "format": bundle.manifest.format}
    finally:
        temporary.cleanup()


def create_native_adventure_fork(dependencies: AdventureDependencies, payload: dict[str, Any], directory_id: str,
                                source: LoadedAdventureBundle) -> dict[str, Any]:
    checked = review_native_adventure_fork(dependencies, payload, directory_id, source)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in checked["files"].items():
            archive.writestr(f"{directory_id}/{name}", json.dumps(value, ensure_ascii=False))
    return import_adventure(dependencies, output.getvalue(), directory_id)


def create_adventure(
    dependencies: AdventureDependencies,
    body: dict[str, Any],
    language: str = "",
) -> dict[str, Any]:
    """Create a small, valid user package that can be expanded in the editor.

    The package is intentionally data-only.  A new package starts with one scene
    and one chapter so it can be selected immediately, while all rich content is
    optional and can be added later through the structured editor.
    """
    directory_id = validate_directory_id(body.get("directory_id"))
    user_root = _user_adventure_root(dependencies)
    target = user_root / directory_id
    if target.exists():
        raise ValueError(f"adventure directory already exists: {directory_id}")
    adventure_id = _validate_package_id(body.get("adventure_id") or f"user:{directory_id}")
    _ensure_identity_available(dependencies, adventure_id)
    name = str(body.get("name") or "未命名冒险").strip()
    summary = str(body.get("summary") or "").strip()
    world_policy = str(body.get("world_policy") or "portable").strip()
    if world_policy not in {"fixed", "portable", "agnostic"}:
        raise ValueError("world_policy must be fixed, portable, or agnostic")
    world_id = str(body.get("recommended_world_id") or "").strip()
    if world_policy == "fixed" and not world_id:
        raise ValueError("fixed adventures require recommended_world_id")
    stem = directory_id
    scene_id = f"{stem}_opening"
    chapter_id = "chapter_1"
    step_id = "opening"
    source_ref = f"diceframe-user:{adventure_id}"
    raw_runtime = body.get("required_runtime")
    runtime_requirement = (
        dict(raw_runtime)
        if isinstance(raw_runtime, dict)
        else dict(dependencies.default_runtime_requirement())
    )
    runtime_id = str(runtime_requirement.get("id") or "").strip()
    raw_minimum_version = runtime_requirement.get("minimum_version", 1)
    if not runtime_id:
        raise ValueError("required_runtime.id must not be empty")
    if isinstance(raw_minimum_version, bool):
        raise ValueError("required_runtime.minimum_version must be a positive integer")
    try:
        minimum_runtime_version = int(raw_minimum_version)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "required_runtime.minimum_version must be a positive integer"
        ) from exc
    if minimum_runtime_version < 1:
        raise ValueError("required_runtime.minimum_version must be a positive integer")
    resolved_locale = normalize_language(language) if str(language or "").strip() else DEFAULT_LANGUAGE
    shipped_locales = (("zh-CN", "开场场景"), ("en", "Opening Scene"))
    supported_locales = [locale for locale, _ in shipped_locales]
    default_locale = "zh-CN" if resolved_locale == "zh-CN" else "en"
    opening_name = localized_text(resolved_locale, {
        "zh-CN": "开场",
        "en": "Opening",
        "ja": "導入",
        "de": "Auftakt",
        "ru": "Начало",
    })
    opening_desc = localized_text(resolved_locale, {
        "zh-CN": "冒险从这里开始。",
        "en": "The adventure begins here.",
        "ja": "冒険はここから始まる。",
        "de": "Das Abenteuer beginnt hier.",
        "ru": "Приключение начинается здесь.",
    })
    files: dict[str, Any] = {
        "manifest.json": {
            "schema_version": 1,
            "adventure_id": adventure_id,
            "version": str(body.get("version") or "1.0.0").strip(),
            "format": ADVENTURE_GRAPH_FORMAT_V2,
            "reference_policy": "adventure-local",
            "world_policy": world_policy,
            "recommended_world_id": world_id,
            "required_runtime": {
                "id": runtime_id,
                "minimum_version": minimum_runtime_version,
            },
            "default_locale": default_locale,
            "supported_locales": supported_locales,
            "custom": True,
        },
        "adventure.json": {
            "schema_version": 1,
            "kind": "adventure",
            "id": stem,
            "source_ref": source_ref,
            "name": name, "summary": summary,
            "recommended_world_id": world_id,
            "automation_level": "guided",
            "estimated_minutes": int(body.get("estimated_minutes", 60) or 60),
            "format": ADVENTURE_GRAPH_FORMAT_V2,
            "start_node_ids": [step_id],
            "chapters": [{"id": chapter_id}],
            "nodes": [{
                "id": step_id, "type": "scene", "chapter_id": chapter_id,
                "name": opening_name,
                "description": opening_desc,
                "scene_ref": f"scene:{scene_id}", "visibility": "public",
                "transitions": [], "on_complete": [],
            }],
            "objectives": [], "milestones": [],
        },
        f"content/scenes/{scene_id}.json": {
            "schema_version": 1,
            "kind": "scene",
            "id": scene_id,
            "source_ref": source_ref,
            "automation_level": "guided",
            "npc_refs": [],
        },
    }
    for locale, scene_name in shipped_locales:
        files[f"locales/{locale}/adventure.json"] = {
            "locale_schema_version": 1, "locale": locale,
            "target": {"kind": "adventure", "id": stem}, "fields": {},
        }
        files[f"locales/{locale}/scenes/{scene_id}.json"] = {
            "locale_schema_version": 1, "locale": locale,
            "target": {"kind": "scene", "id": scene_id},
            "fields": {"name": scene_name, "description": ""},
        }
    staged, temporary = _validated_stage(dependencies, directory_id, files)
    try:
        user_root.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged), str(target))
    finally:
        temporary.cleanup()
    bundle = dependencies.adventure_loader.resolve(adventure_id, language)
    return {"ok": True, "adventure_id": adventure_id, "directory_id": directory_id, "content_digest": bundle.content_digest}


def update_adventure(
    dependencies: AdventureDependencies,
    adventure_id: str,
    body: dict[str, Any],
    language: str = "",
) -> dict[str, Any]:
    # Ownership is validated before any staging or filesystem change: builtin
    # and plugin packages may only be edited after an explicit Copy/Fork.
    resolution = _writable_user_package(dependencies, adventure_id, language)
    current = resolution.bundle
    usages = _bound_games(dependencies, resolution, fail_closed=True)
    if usages:
        raise PermissionError("adventure is bound to a save and cannot be edited")
    files = body.get("files")
    if not isinstance(files, dict):
        raise ValueError("adventure files are required")
    manifest = files.get("manifest.json")
    if not isinstance(manifest, dict) or str(manifest.get("adventure_id") or "") != adventure_id:
        raise ValueError("editing cannot change canonical adventure identity")
    if current.manifest.reference_policy and manifest.get("reference_policy") != current.manifest.reference_policy:
        raise ValueError("editing cannot change the adventure reference policy")
    staged, temporary = _validated_stage(
        dependencies, current.root.name, files,
    )
    backup = current.root.with_name(f".{current.root.name}.backup")
    try:
        if backup.exists():
            shutil.rmtree(backup)
        current.root.replace(backup)
        try:
            shutil.move(str(staged), str(current.root))
        except Exception:
            backup.replace(current.root)
            raise
        shutil.rmtree(backup)
    finally:
        temporary.cleanup()
    updated = dependencies.adventure_loader.resolve(adventure_id, language)
    return {"ok": True, "content_digest": updated.content_digest}


def delete_adventure(
    dependencies: AdventureDependencies,
    adventure_id: str,
) -> dict[str, Any]:
    # Ownership is validated before ``rmtree``; a plugin package must never be
    # deleted by an adventure-management call.
    resolution = _writable_user_package(dependencies, adventure_id)
    bundle = resolution.bundle
    usages = _bound_games(dependencies, resolution, fail_closed=True)
    if usages:
        raise PermissionError("adventure is bound to a save and cannot be deleted")
    shutil.rmtree(bundle.root)
    return {"ok": True, "deleted": bundle.manifest.adventure_id}


def export_adventure(
    dependencies: AdventureDependencies,
    adventure_id: str,
) -> tuple[str, bytes]:
    bundle = _resolve_bundle(dependencies, adventure_id)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(bundle.root.rglob("*.json")):
            archive.write(path, f"{bundle.root.name}/{path.relative_to(bundle.root).as_posix()}")
    return f"{bundle.root.name}.dfadventure.zip", output.getvalue()


def import_adventure(
    dependencies: AdventureDependencies,
    payload: bytes,
    directory_id: str = "",
) -> dict[str, Any]:
    if not payload or len(payload) > MAX_ADVENTURE_PACKAGE_BYTES:
        raise ValueError("adventure package is empty or too large")
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as exc:
        raise ValueError("adventure package is not a valid ZIP file") from exc
    files: dict[str, Any] = {}
    roots: set[str] = set()
    total = 0
    with archive:
        members = [item for item in archive.infolist() if not item.is_dir()]
        if not members or len(members) > MAX_ADVENTURE_FILES:
            raise ValueError("adventure package contains an invalid number of files")
        for member in members:
            path = PurePosixPath(member.filename.replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts or path.suffix != ".json":
                raise ValueError(f"invalid adventure archive path: {member.filename}")
            roots.add(path.parts[0] if len(path.parts) > 1 else "")
        if len(roots) != 1:
            raise ValueError("adventure ZIP must contain exactly one package directory")
        root = next(iter(roots))
        for member in members:
            path = PurePosixPath(member.filename.replace("\\", "/"))
            relative = PurePosixPath(*path.parts[1:]) if root else path
            if member.file_size > MAX_ADVENTURE_FILE_BYTES:
                raise ValueError("adventure package expands beyond the size limit")
            total += member.file_size
            if total > MAX_ADVENTURE_PACKAGE_BYTES:
                raise ValueError("adventure package expands beyond the size limit")
            raw = archive.read(member)
            if len(raw) != member.file_size:
                raise ValueError("adventure package expands beyond the size limit")
            try:
                files[relative.as_posix()] = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"invalid adventure JSON: {relative.as_posix()}") from exc
    manifest = files.get("manifest.json")
    if not isinstance(manifest, dict):
        raise ValueError("adventure package is missing manifest.json")
    adventure_id = _validate_package_id(manifest.get("adventure_id"))
    _ensure_identity_available(dependencies, adventure_id)
    wanted_directory = validate_directory_id(directory_id or root)
    user_root = _user_adventure_root(dependencies)
    target = user_root / wanted_directory
    if target.exists():
        raise ValueError(f"adventure directory already exists: {wanted_directory}")
    manifest["custom"] = True
    files["manifest.json"] = manifest
    staged, temporary = _validated_stage(
        dependencies, wanted_directory, files,
    )
    try:
        user_root.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged), str(target))
    finally:
        temporary.cleanup()
    imported = dependencies.adventure_loader.resolve(adventure_id, "")
    return {
        "ok": True,
        "adventure_id": adventure_id,
        "directory_id": wanted_directory,
        "content_digest": imported.content_digest,
    }


def _resolve_binding_resolution(
    dependencies: AdventureDependencies,
    binding: Any,
    language: str = "",
) -> AdventureResolution:
    """Resolve the package a **persisted binding** refers to (FIX-02 §4.2)."""

    resolver = dependencies.adventure_resolver
    if resolver is not None:
        return resolver.resolve_binding(binding, language)
    source_kind, source_id = binding_source(binding)
    return _resolve_with_source(
        dependencies,
        str((binding or {}).get("adventure_id") or "") if isinstance(binding, dict) else "",
        language,
        source_kind=source_kind,
        source_id=source_id,
    )


def resolve_binding(
    dependencies: AdventureDependencies,
    adventure_id: str,
    rule_id: str,
    world_id: str,
    language: str,
    source_kind: str = "",
    source_id: str = "",
) -> dict[str, Any]:
    runtime = _runtime_for_rule(dependencies, rule_id, language)
    return resolve_binding_for_runtime(
        dependencies, adventure_id, runtime, world_id, language,
        source_kind=source_kind, source_id=source_id, rule_id=rule_id,
    )


def resolve_binding_for_runtime(
    dependencies: AdventureDependencies,
    adventure_id: str,
    runtime: Any | None,
    world_id: str, language: str,
    *, source_kind: str = "", source_id: str = "", rule_id: str = "",
) -> dict[str, Any]:
    """Resolve the package for a NEW binding and return its source-aware identity.

    FIX-02 §4.2：新绑定带 ``source_kind``/``source_id``，因此"同一个
    adventure_id 存在于多个来源"时后来也能明确解析回同一个包。
    """

    wanted = str(adventure_id or "").strip()
    if not wanted:
        return {}
    try:
        resolution = _resolve_with_source(
            dependencies, wanted, language,
            source_kind=source_kind, source_id=source_id,
        )
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    status, reasons = _compatibility(resolution.bundle, runtime, world_id, rule_id)
    if status != "compatible":
        raise ValueError(f"adventure package is incompatible: {', '.join(reasons)}")
    return resolution.binding(world_id)


def game_adventure_projection(
    dependencies: AdventureDependencies,
    instance: Any,
    *,
    viewer_is_gm: bool,
    viewer_uid: str = "",
    game_key: str = "",
) -> dict[str, Any]:
    """Return only the bound v2 graph that this viewer may inspect.

    This is deliberately game-scoped rather than reusing the owner catalogue
    endpoint: package files may contain GM material, while this projection
    applies the v2 visibility boundary before an HTTP response exists.
    """

    binding = dict(getattr(instance, "adventure_binding", {}) or {})
    locale = str(getattr(instance, "language", "") or "")
    public_binding = {
        key: str(binding.get(key) or "")
        for key in ("adventure_id", "version", "format", "content_digest")
        if binding.get(key)
    }
    if not public_binding.get("adventure_id"):
        return {"ok": True, "adventure": None}
    if is_source_aware_binding(binding):
        source_kind, source_id = binding_source(binding)
        public_binding["source_kind"] = source_kind
        public_binding["source_id"] = source_id

    # FIX-02 §4.2：按 binding 的来源身份解析。旧绑定（无来源）在当前唯一时正常，
    # 跨来源重名时 fail closed —— 不静默挑一个，交给 recovery UI。
    try:
        resolution = _resolve_binding_resolution(dependencies, binding, locale)
    except AdventureSourceConflict as exc:
        return {
            "ok": True,
            "adventure": {
                "binding": public_binding,
                "available": False,
                "reason": "source_conflict",
                "sources": [source.label() for source in exc.sources],
            },
        }
    except ValueError:
        return {
            "ok": True,
            "adventure": {
                "binding": public_binding,
                "available": False,
                "reason": "package_unavailable",
            },
        }

    bundle = resolution.bundle
    # A changed package must never silently become the content of an existing
    # save. The normal gameplay guard makes the same fail-closed decision.
    expected = resolution.binding(str(getattr(instance, "world_id", "") or ""))
    if not binding_matches(binding, expected):
        reason = (
            "source_changed"
            if is_source_aware_binding(binding)
            and binding_source(binding)
            != (expected.get("source_kind"), expected.get("source_id"))
            else "binding_changed"
        )
        return {
            "ok": True,
            "adventure": {
                "binding": public_binding,
                "available": False,
                "reason": reason,
            },
        }
    if bundle.manifest.format != ADVENTURE_GRAPH_FORMAT_V2:
        return {
            "ok": True,
            "adventure": {
                "binding": public_binding,
                "available": True,
                "format": bundle.manifest.format,
                "projection": None,
            },
        }
    try:
        # Locale overlays may replace display fields. Revalidate the final
        # loaded graph so visibility defaults and its fail-closed contract are
        # applied to exactly the data that will be projected.
        graph = validate_graph_v2(bundle.adventure)
    except AdventureGraphV2Error:
        return {
            "ok": True,
            "adventure": {
                "binding": public_binding,
                "available": False,
                "reason": "package_invalid",
            },
        }
    projection = project_graph_v2(graph, viewer_is_gm=viewer_is_gm)
    visible_node_ids = {
        str(node.get("id") or "")
        for node in projection.get("nodes", [])
        if isinstance(node, dict)
    }
    progress = adventure_runtime_state.progress_snapshot(instance)
    progress = progress if isinstance(progress, dict) else {}
    active_nodes = [
        node_id
        for node_id in progress.get("active_nodes", [])
        if isinstance(node_id, str) and node_id in visible_node_ids
    ]
    # The client receives only server-derived, viewer-safe active identities.
    # It never infers completable nodes from graph transitions.
    projection["progress"] = {"active_nodes": active_nodes}
    ending_id = ending_node_id(progress)
    if ending_id:
        # Everyone learns the adventure ended; a hidden ending keeps its identity private.
        projection["progress"]["ended"] = True
        if ending_id in visible_node_ids:
            projection["progress"]["ending_node_id"] = ending_id
    if viewer_is_gm:
        suggestions = progress.get("completion_suggestions")
        projected_suggestions = [
            {
                "proposal_id": row["proposal_id"],
                "node_id": row["node_id"],
                "reason": row["reason"],
                "evidence_rounds": list(row["evidence_rounds"]),
            }
            for row in suggestions[:64]
            if isinstance(row, dict)
            and isinstance(row.get("proposal_id"), str)
            and 1 <= len(row["proposal_id"]) <= 80
            and isinstance(row.get("node_id"), str)
            and row["node_id"] in active_nodes
            and isinstance(row.get("reason"), str) and 0 < len(row["reason"]) <= 500
            and isinstance(row.get("evidence_rounds"), list)
            and 1 <= len(row["evidence_rounds"]) <= 5
            and all(isinstance(round_number, int) and not isinstance(round_number, bool)
                    and round_number >= 0 for round_number in row["evidence_rounds"])
        ] if isinstance(suggestions, list) else []
        if projected_suggestions:
            projection["progress"]["completion_suggestions"] = projected_suggestions
    visible_choices = {node['id']: {transition.get('choice_id') for transition in node.get('transitions', [])} for node in projection['nodes'] if node.get('choice_mode') == 'exclusive'}
    if visible_choices:
        raw_nodes_by_id = {
            str(node.get("id") or ""): node
            for node in graph.get("nodes", [])
            if isinstance(node, dict)
        }
        entities = world_entities(getattr(instance, "world_state", None))
        npcs = getattr(instance, "npcs", None)
        known_npcs = npcs if isinstance(npcs, dict) else {}
        is_solo = bool(game_config.solo_mode(instance))
        for node in projection.get("nodes", []):
            if node.get("choice_mode") != "exclusive":
                continue
            raw_node = raw_nodes_by_id.get(str(node.get("id") or ""), {})
            raw_by_choice = {
                str(item.get("choice_id") or ""): item
                for item in raw_node.get("transitions", [])
                if isinstance(item, dict)
            }
            enriched_transitions: list[dict[str, Any]] = []
            for transition in node.get("transitions", []):
                choice_id = str(transition.get("choice_id") or "")
                raw_transition = raw_by_choice.get(choice_id)
                raw_conditions = list(raw_transition.get("conditions") or []) if isinstance(raw_transition, dict) else []
                available = gates_satisfied(
                    raw_conditions,
                    instance=instance,
                    progress=progress,
                    rules_evaluator=None,
                )
                lock_hints: list[dict[str, Any]] = []
                if not available:
                    for gate in raw_conditions:
                        if not isinstance(gate, dict) or gate.get("type") != "affection.score":
                            continue
                        subject = str(gate.get("id") or "")
                        entity = entities.get(subject)
                        entity_is_gm_only = isinstance(entity, dict) and str(entity.get("visibility") or "public") == "gm"
                        is_public_subject = viewer_is_gm or (
                            not entity_is_gm_only
                            and (
                                is_solo
                                or subject in known_npcs
                                or (isinstance(entity, dict) and str(entity.get("visibility") or "public") == "public")
                            )
                        )
                        if not is_public_subject:
                            continue
                        current_score = affection.score(instance, subject)
                        required_score = int(gate["value"])
                        if current_score is None or current_score < required_score:
                            lock_hints.append({
                                "type": "affection.score",
                                "subject": subject,
                                "required": required_score,
                                "current": current_score,
                            })
                enriched_transitions.append({
                    **transition,
                    "available": available,
                    "lock_hints": lock_hints,
                })
            node["transitions"] = enriched_transitions
        selected = progress.get('selected_choices', {})
        projection['progress']['selected_choices'] = {node_id: choice for node_id, choice in selected.items() if node_id in visible_choices and choice in visible_choices[node_id]} if isinstance(selected, dict) else {}
        requests = progress.get('choice_requests', [])
        projection['progress']['choice_requests'] = [dict(row) for row in requests[:256] if isinstance(row, dict) and set(row) == {'node_id', 'choice_id', 'actor_uid'} and row['node_id'] in active_nodes and row['choice_id'] in visible_choices.get(row['node_id'], set()) and (viewer_is_gm or row['actor_uid'] == viewer_uid)] if isinstance(requests, list) else []
    public_key = game_key or (
        "|".join(str(part) for part in instance.game_key)
        if isinstance(getattr(instance, "game_key", None), tuple)
        else str(getattr(instance, "game_key", "") or "")
    )
    handout_entities = (bundle.entities or {}).get("handout", {})
    return {
        "ok": True,
        "adventure": {
            "binding": public_binding,
            "available": True,
            "format": bundle.manifest.format,
            "projection": projection,
            "reveals": project_handout_reveals(
                stored_reveals(instance), handout_entities,
                viewer_is_gm=viewer_is_gm, viewer_uid=viewer_uid,
                game_key=public_key,
            ),
            "scene_objectives": project_scene_objectives(graph, progress, viewer_is_gm=viewer_is_gm),
        },
    }


def game_reveal_image(
    dependencies: AdventureDependencies,
    instance: Any,
    *,
    viewer_is_gm: bool,
    viewer_uid: str,
    viewer_is_member: bool,
    ref: str,
) -> Path | None:
    """Resolve a revealed handout image for an authorized viewer only.

    Every failure (non-member, unrevealed, wrong audience, missing image,
    traversal path, changed package) returns ``None`` so the route answers a
    uniform 404 without disclosing whether the handout exists.
    """
    if instance is None or not (viewer_is_member or viewer_is_gm):
        return None
    if not isinstance(ref, str) or not ref.startswith("handout:") or len(ref) > 140:
        return None
    record = stored_reveals(instance).get(ref)
    if (
        not isinstance(record, dict)
        or record.get("kind") != "handout"
        or record.get("ref") != ref
    ):
        return None
    if not reveal_visible_to(record, is_gm=viewer_is_gm, uid=viewer_uid):
        return None
    binding = dict(getattr(instance, "adventure_binding", {}) or {})
    if not binding.get("adventure_id"):
        return None
    try:
        locale = str(getattr(instance, "language", "") or "")
        resolution = _resolve_binding_resolution(dependencies, binding, locale)
        expected = resolution.binding(str(getattr(instance, "world_id", "") or ""))
        if not binding_matches(binding, expected):
            return None
        bundle = resolution.bundle
        entities = (bundle.entities or {}).get("handout", {})
        entity = entities.get(handout_entity_id(ref)) if isinstance(entities, dict) else None
        if not isinstance(entity, dict) or entity.get("image") is None:
            return None
        relative = validate_handout_image_path(entity["image"])
        root = Path(bundle.root).resolve()
        target = (root / relative).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            return None
    except (ValueError, OSError):
        return None
    return target
