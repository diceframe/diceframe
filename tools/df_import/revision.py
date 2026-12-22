"""Deterministic re-import revision helpers (A4).

Re-importing an already delivered module must never silently overwrite the
installed package: existing saves stay bound to the old package (with its
plugin id, adventure id, world template id and content digest), while the new
build is delivered under a fresh ``plugin_id`` / ``world_id`` / version.

This module derives those new identifiers from a plan and the artifacts
already present in a run directory, and writes nothing on its own.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any

from tools.df_import.plan import PlanError, normalize_plan

_PLUGIN_REVISION_RE = re.compile(
    r"^(?P<base>[a-z0-9]+(?:-[a-z0-9]+)*?)-r(?P<rev>[0-9]+)$",
)
_WORLD_REVISION_RE = re.compile(
    r"^(?P<base>[a-z0-9][a-z0-9_.-]*?)_r(?P<rev>[0-9]+)$",
)
_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def next_plugin_revision(plugin_id: str, existing_plugin_ids: set[str]) -> tuple[str, int, str]:
    """Return ``(base_id, revision_number, new_plugin_id)``.

    The original un-suffixed plugin id counts as revision 1; the next free
    ``-rN`` suffix is used, taking every already built/packaged id into
    account.
    """

    match = _PLUGIN_REVISION_RE.fullmatch(plugin_id)
    if match:
        base = match.group("base")
        highest = int(match.group("rev"))
    else:
        base = plugin_id
        highest = 1
    for existing in existing_plugin_ids:
        if existing == base:
            highest = max(highest, 1)
            continue
        existing_match = _PLUGIN_REVISION_RE.fullmatch(existing)
        if existing_match and existing_match.group("base") == base:
            highest = max(highest, int(existing_match.group("rev")))
    revision = highest + 1
    candidate = f"{base}-r{revision}"
    while candidate in existing_plugin_ids:
        revision += 1
        candidate = f"{base}-r{revision}"
    return base, revision, candidate


def next_world_id(world_id: str, *, revision: int, existing_world_ids: set[str]) -> str:
    """Return a fresh stable world template id for one re-import revision."""

    match = _WORLD_REVISION_RE.fullmatch(world_id)
    base = match.group("base") if match else world_id
    candidate_revision = max(1, revision)
    candidate = f"{base}_r{candidate_revision}"
    while candidate in existing_world_ids:
        candidate_revision += 1
        candidate = f"{base}_r{candidate_revision}"
    return candidate


def next_version(version: str, *, explicit: str = "") -> str:
    """Bump the patch component (or use an explicit replacement version)."""

    previous = str(version or "").strip()
    if explicit:
        replacement = str(explicit).strip()
        if not replacement:
            raise PlanError("revised version must not be blank")
        if replacement == previous:
            raise PlanError(
                f"revised version must differ from the previous version {previous!r}",
            )
        return replacement
    match = _SEMVER_RE.fullmatch(previous)
    if not match:
        raise PlanError(
            f"cannot auto-bump non-semver version {previous!r}; pass --version",
        )
    return f"{int(match.group(1))}.{int(match.group(2))}.{int(match.group(3)) + 1}"


def revise_plan(
    plan: dict[str, Any],
    *,
    existing_plugin_ids: set[str] | tuple[str, ...] = (),
    existing_world_ids: set[str] | tuple[str, ...] = (),
    version: str = "",
) -> dict[str, Any]:
    """Return a normalized copy of ``plan`` for a new re-import revision.

    Updates ``module.plugin_id``, ``module.adventure_id``, ``module.version``
    and (when a world section exists) ``world.world_id``.  The source world id
    is preserved in the world template's display fields; only the stable id
    changes so the old package can stay installed alongside the new one
    (``world_template`` ids are globally unique across plugins).
    """

    normalized = normalize_plan(plan)
    module = normalized.get("module")
    if not isinstance(module, dict):
        raise PlanError("plan has no module object to revise")
    plugin_id = str(module.get("plugin_id") or "")
    if not plugin_id:
        raise PlanError("plan module has no plugin_id to revise")
    previous_version = str(module.get("version") or "")

    known_plugins = {str(item) for item in existing_plugin_ids if item}
    known_plugins.add(plugin_id)
    _base, revision, new_plugin_id = next_plugin_revision(plugin_id, known_plugins)
    if new_plugin_id == plugin_id:
        raise PlanError(f"could not derive a fresh plugin id from {plugin_id!r}")
    module["plugin_id"] = new_plugin_id
    module["adventure_id"] = f"plugin:{new_plugin_id}"

    world = normalized.get("world")
    if isinstance(world, dict):
        world_id = str(world.get("world_id") or "")
        if world_id:
            known_worlds = {str(item) for item in existing_world_ids if item}
            known_worlds.add(world_id)
            world["world_id"] = next_world_id(
                world_id, revision=revision, existing_world_ids=known_worlds,
            )
    module["version"] = next_version(previous_version, explicit=version)
    return normalized


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _collect_dir_ids(build_dir: Path, plugin_ids: set[str], world_ids: set[str]) -> None:
    manifest = _read_json(build_dir / "plugin.json")
    if isinstance(manifest, dict) and manifest.get("id"):
        plugin_ids.add(str(manifest["id"]))
    worlds_dir = build_dir / "content" / "worlds"
    if worlds_dir.is_dir():
        for path in sorted(worlds_dir.glob("*.json")):
            payload = _read_json(path)
            if isinstance(payload, dict):
                for field in ("world_id", "id"):
                    if payload.get(field):
                        world_ids.add(str(payload[field]))
                        break


def _collect_archive_ids(archive_path: Path, plugin_ids: set[str], world_ids: set[str]) -> None:
    try:
        with zipfile.ZipFile(archive_path) as archive:
            names = archive.namelist()
            plugin_manifests = [name for name in names if name.endswith("/plugin.json")]
            for name in plugin_manifests:
                try:
                    payload = json.loads(archive.read(name).decode("utf-8"))
                except (KeyError, UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if isinstance(payload, dict) and payload.get("id"):
                    plugin_ids.add(str(payload["id"]))
            for name in names:
                if "/content/worlds/" not in name or not name.endswith(".json"):
                    continue
                try:
                    payload = json.loads(archive.read(name).decode("utf-8"))
                except (KeyError, UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if isinstance(payload, dict):
                    for field in ("world_id", "id"):
                        if payload.get(field):
                            world_ids.add(str(payload[field]))
                            break
    except (OSError, zipfile.BadZipFile):
        return


def collect_existing_ids(run_dir: str | Path) -> tuple[set[str], set[str]]:
    """Collect plugin ids and world ids already built/packaged under ``run_dir``."""

    root = Path(run_dir)
    plugin_ids: set[str] = set()
    world_ids: set[str] = set()
    build_root = root / "build"
    if build_root.is_dir():
        for path in sorted(build_root.iterdir()):
            if path.is_dir() and (path / "plugin.json").is_file():
                _collect_dir_ids(path, plugin_ids, world_ids)
    dist_root = root / "dist"
    if dist_root.is_dir():
        for archive in sorted(dist_root.glob("*.dfplugin")):
            _collect_archive_ids(archive, plugin_ids, world_ids)
    return plugin_ids, world_ids


__all__ = [
    "collect_existing_ids",
    "next_plugin_revision",
    "next_version",
    "next_world_id",
    "revise_plan",
]
