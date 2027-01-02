"""Start an adventure playtest from an immutable, private project snapshot."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any

from src.adventures.bundle import AdventureBundleLoader, LoadedAdventureBundle
from src.adventures.registry import AdventureSource, PLAYTEST_SOURCE_KIND, is_playtest_source
from src.adventures.reveals import validate_handout_image_path
from src.engine.language import normalize_language
from src.localization.messages import t
from src.plugin_host.contributions import NEAR_MISS_MANIFEST_KEYS
from src.plugin_host.manifest_validation import validate_adventure_packages
from src.webui.errors import error_payload

SOURCE_KIND = PLAYTEST_SOURCE_KIND


def _fail(key: str, code: str, **params: object) -> dict[str, Any]:
    return error_payload(f"webui.services.creator_playtest.{key}", code=code, **params)


def _loader(directory: Path, manifest: dict[str, Any]) -> AdventureBundleLoader | None:
    declared = validate_adventure_packages(manifest, directory)
    if declared is None:
        return None
    root, directories = declared
    return AdventureBundleLoader(root, allowed_directory_ids=directories)


def snapshot_source(data_dir: Path, kind: str, source_id: str) -> AdventureSource | None:
    """Resolve only an exact private binding. Drafts are absent from catalogue searches."""
    if not is_playtest_source(kind, source_id):
        return None
    directory = data_dir / "creator_playtests" / source_id
    if directory.is_symlink():
        return None
    try:
        manifest = json.loads((directory / "plugin.json").read_text(encoding="utf-8"))
        loader = _loader(directory, manifest) if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        return None
    return AdventureSource(kind, source_id, loader) if loader else None


_UNISOLATED_MANIFEST_KEYS = (
    "ruleset_catalogs",
    "entrypoint",
    "declared_contributions",
    "wasm",
    "wasm_entry",
    "hooks",
    "ruleset_runtime",
    "ruleset_runtimes",
    "prebuilt_ui",
    "rulebooks",
    "lorebooks",
)
_MEDIA_ENTITY_KINDS = ("adventure", "scene", "npc", "map_location", "handout")


def _has_unisolated_contributions(manifest: dict[str, Any]) -> bool:
    """Reject any manifest declaring package-wide or unisolated runtime capabilities."""
    plugin_type = str(manifest.get("plugin_type") or "").strip()
    if plugin_type and plugin_type != "content-pack":
        return True
    for key in NEAR_MISS_MANIFEST_KEYS:
        if key in manifest:
            return True
    for key in _UNISOLATED_MANIFEST_KEYS:
        if manifest.get(key):
            return True
    contributes = manifest.get("contributes")
    if isinstance(contributes, dict) and any(contributes.values()):
        return True
    return False


def _iter_bundle_image_refs(bundle: LoadedAdventureBundle) -> list[str]:
    refs: list[str] = []
    for kind in _MEDIA_ENTITY_KINDS:
        for entity in bundle.entities.get(kind, {}).values():
            if not isinstance(entity, dict):
                continue
            raw = entity.get("image")
            if isinstance(raw, str) and raw.strip():
                refs.append(raw.strip())
    handouts_file = bundle.root / "handouts.json"
    if handouts_file.is_file() and not handouts_file.is_symlink():
        try:
            payload = json.loads(handouts_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
        if isinstance(payload, dict):
            rows = payload.get("handout")
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict):
                        raw = row.get("image")
                        if isinstance(raw, str) and raw.strip():
                            refs.append(raw.strip())
    return refs


def _path_has_symlink(root: Path, rel: str) -> bool:
    """Check every intermediate directory and leaf component BEFORE resolve()."""
    current = root
    for part in Path(rel).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _missing_media_assets(bundles: list[LoadedAdventureBundle]) -> list[str]:
    missing: list[str] = []
    for bundle in bundles:
        root_resolved = bundle.root.resolve()
        for raw_ref in _iter_bundle_image_refs(bundle):
            lowered = raw_ref.lower()
            if lowered.startswith(("http://", "https://", "data:")):
                continue
            try:
                rel = validate_handout_image_path(raw_ref)
            except ValueError:
                missing.append(raw_ref)
                continue
            if _path_has_symlink(bundle.root, rel):
                missing.append(rel)
                continue
            target = (bundle.root / rel).resolve()
            if not target.is_relative_to(root_resolved) or not target.is_file():
                missing.append(rel)
    return list(dict.fromkeys(missing))


def prepare_snapshot(
    data_dir: Path, directory: Path, manifest: dict[str, Any], *, source_id: str,
    adventure_id: str, language: str,
) -> dict[str, Any]:
    if not manifest.get("adventure_packages"):
        return _fail("no_adventure", "playtest_no_adventure")
    # Package-level runtime contributions are composed globally. Applying them
    # in the workshop would also change existing games using the installed pack.
    if _has_unisolated_contributions(manifest):
        return _fail("global_contributions", "playtest_global_contributions")
    loader = _loader(directory, manifest)
    if loader is None:
        return _fail("no_adventure", "playtest_no_adventure")
    bundles = loader.list(normalize_language(language or manifest.get("default_locale")))
    if not bundles:
        return _fail("no_adventure", "playtest_no_adventure")
    choices = [{
        "adventure_id": bundle.manifest.adventure_id,
        "name": str(bundle.adventure.get("name") or bundle.manifest.adventure_id),
        "world_id": bundle.manifest.recommended_world_id if bundle.manifest.world_policy == "fixed" else "",
    } for bundle in bundles]
    if len({row["adventure_id"] for row in choices}) != len(choices):
        return _fail("duplicate_adventure", "playtest_duplicate_adventure")
    if not adventure_id and len(choices) > 1:
        return {"ok": True, "adventures": choices}
    if adventure_id and not any(row["adventure_id"] == adventure_id for row in choices):
        return _fail("unknown_adventure", "playtest_unknown_adventure")
    selected_bundles = [
        bundle for bundle in bundles if not adventure_id or bundle.manifest.adventure_id == adventure_id
    ]
    missing_media = _missing_media_assets(selected_bundles)
    if missing_media:
        result = _fail("missing_media", "playtest_missing_media", assets=", ".join(missing_media[:5]))
        result["missing_media"] = missing_media[:16]
        return result
    if not is_playtest_source(SOURCE_KIND, source_id):
        raise ValueError("invalid playtest artifact identity")
    parent = data_dir / "creator_playtests"
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / source_id
    if not destination.exists():
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            staged = Path(temporary) / "package"
            shutil.copytree(directory, staged)
            try:
                staged.rename(destination)
            except OSError:
                if snapshot_source(data_dir, SOURCE_KIND, source_id) is None:
                    raise
    if snapshot_source(data_dir, SOURCE_KIND, source_id) is None:
        return _fail("snapshot_unavailable", "playtest_snapshot_unavailable")
    return {"ok": True, "adventures": choices, "source_kind": SOURCE_KIND, "source_id": source_id}


def _manifest_rule_labels(manifest: dict[str, Any]) -> list[str]:
    """Rule family labels the project declares, in author preference order."""

    labels: list[str] = []
    raw = manifest.get("compatible_rulesets")
    if isinstance(raw, list):
        labels.extend(str(item) for item in raw if isinstance(item, str))
    requires = manifest.get("requires")
    requested = requires.get("rulesets") if isinstance(requires, dict) else None
    if isinstance(requested, list):
        for item in requested:
            value = item.get("id") if isinstance(item, dict) else item
            if isinstance(value, str):
                labels.append(value)
    normalized: list[str] = []
    for label in labels:
        text = label.strip().casefold()
        if text.startswith("core:"):
            text = text[len("core:"):]
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _label_matches_rule(rule_id: str, label: str) -> bool:
    canonical = rule_id.casefold()
    if canonical == label:
        return True
    return canonical.startswith(f"{label}_") or canonical.startswith(f"{label}-")


def _supports_quick_preset(host: Any, rule_id: str, language: str) -> bool:
    choices_fn = getattr(host, "ruleset_builder_choices", None)
    if not callable(choices_fn):
        return True
    try:
        choices = choices_fn(rule_id, {}, language)
    except Exception:  # noqa: BLE001 - treat probe failure as unsupported
        return False
    if not isinstance(choices, dict) or not choices.get("ok"):
        return False
    presets = (choices.get("choices") or {}).get("quick_presets") or []
    return bool(presets)


def _default_rule_id(
    host: Any, language: str, manifest: dict[str, Any],
) -> str:
    """Prefer a listed rule that supports starter presets; never guess a concrete ruleset."""

    lister = getattr(host, "list_rules", None)
    rules: list[str] = []
    if callable(lister):
        try:
            listing = lister(language)
        except Exception:  # noqa: BLE001 - a listing failure returns empty below
            listing = {}
        seen: set[str] = set()
        for item in (listing or {}).get("rules") or []:
            rule_id = str((item or {}).get("rule_id") or "").strip() if isinstance(item, dict) else ""
            if rule_id and rule_id not in seen:
                seen.add(rule_id)
                rules.append(rule_id)
    if not rules:
        return ""
    preferred: list[str] = []
    for label in _manifest_rule_labels(manifest):
        for rule_id in rules:
            if _label_matches_rule(rule_id, label) and rule_id not in preferred:
                preferred.append(rule_id)
    ordered = [*preferred, *(rule_id for rule_id in sorted(rules) if rule_id not in preferred)]
    for candidate in ordered:
        if _supports_quick_preset(host, candidate, language):
            return candidate
    return ordered[0]


async def playtest(
    host: Any,
    owner_id: str,
    project_id: str,
    *,
    expected_revision: int,
    rule_id: str = "",
    language: str = "",
    adventure_id: str = "",
) -> dict[str, Any]:
    prepared = await asyncio.to_thread(
        host.prepare_creator_playtest, owner_id, project_id,
        expected_revision=expected_revision, adventure_id=adventure_id, language=language,
    )
    if not prepared.get("ok"):
        return prepared
    adventures = prepared["adventures"]
    if not adventure_id and len(adventures) > 1:
        return {"ok": True, "selection_required": True, "adventures": adventures,
                "revision": prepared["revision"]}
    adventure = next(
        (row for row in adventures if not adventure_id or row["adventure_id"] == adventure_id), None,
    )
    if adventure is None:
        return _fail("unknown_adventure", "playtest_unknown_adventure")
    manifest = prepared["manifest"]
    module_id = str(manifest.get("id") or "")
    resolved_language = normalize_language(language or manifest.get("default_locale"))
    resolved_rule = str(rule_id or "").strip() or _default_rule_id(
        host, resolved_language, manifest,
    )
    if not resolved_rule:
        return _fail("unsupported", "playtest_unsupported")
    starter = starter_character(host, resolved_rule, resolved_language)
    if not starter.get("ok"):
        return starter
    project_name = str(manifest.get("name") or module_id)
    world_id = str(adventure.get("world_id") or "")
    result = await host.create_game(
        world_id or f"custom_{time.time_ns()}",
        game_name=t("webui.services.creator_playtest.game_name", name=project_name),
        rule_id=resolved_rule,
        solo=True,
        players=[starter["player"]],
        custom_world=not world_id,
        language=resolved_language,
        adventure_id=adventure["adventure_id"],
        adventure_source_kind=SOURCE_KIND,
        adventure_source_id=prepared["source_id"],
    )
    if not result.get("ok", False):
        return result
    return {
        "ok": True,
        "game_key": str(result.get("game_key") or ""),
        "module_id": module_id,
        "adventure_id": adventure["adventure_id"],
        "source_kind": SOURCE_KIND,
        "source_id": prepared["source_id"],
        "revision": prepared["revision"],
        "playtest": True,
    }


def starter_character(host: Any, rule_id: str, language: str) -> dict[str, Any]:
    """Build one starter character from the rule's quick preset."""
    choices = host.ruleset_builder_choices(rule_id, {}, language)
    if not choices.get("ok"):
        return _fail("unsupported", "playtest_unsupported", detail=str(choices.get("error") or ""))
    presets = list((choices.get("choices") or {}).get("quick_presets") or [])
    if not presets:
        return _fail("unsupported", "playtest_unsupported")
    preset = presets[0] or {}
    draft = dict(preset.get("draft") or {})
    name = str(draft.get("name") or preset.get("name") or t("webui.services.creator_playtest.starter_name"))
    draft["name"] = name
    finalized = host.ruleset_builder_finalize(rule_id, draft, language)
    if not finalized.get("ok"):
        return _fail("unsupported", "playtest_unsupported", detail=str(finalized.get("error") or ""))
    player = dict(finalized.get("character") or {})
    player["character_name"] = str(player.get("character_name") or name)
    return {"ok": True, "player": player}
