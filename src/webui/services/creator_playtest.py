"""Author playtest: install, enable, then start a game with a starter character.

The creator workbench owns authoring; this module owns the local "can I play
what I just made?" loop. It reuses the public WebAPI surface (install, plugin
control, module detail, ruleset builder, game creation) instead of reaching
into private members, and it refuses to guess a character sheet for rules that
do not ship a quick preset.
"""

from __future__ import annotations

import json
import time
from typing import Any

from src.localization.messages import t
from src.webui.errors import error_payload


def _fail(key: str, code: str, **params: object) -> dict[str, Any]:
    return error_payload(f"webui.services.creator_playtest.{key}", code=code, **params)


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
) -> dict[str, Any]:
    installed = await host.install_creator_project(
        owner_id, project_id, expected_revision=expected_revision,
    )
    if not installed.get("ok"):
        return {key: value for key, value in installed.items() if key != "install"}
    pack = installed.get("install") or {}
    if pack.get("ok") is False:
        return _fail("install_failed", "playtest_install_failed", detail=str(pack.get("error") or ""))
    module_id = str(pack.get("id") or "")
    if not module_id:
        return _fail("install_failed", "playtest_install_failed", detail="missing pack id")
    if pack.get("enabled") is not True:
        started = await host.control_plugin(module_id, "start")
        if (
            started.get("ok") is False
            or started.get("enabled") is False
            or started.get("status") == "failed"
        ):
            return _fail("enable_failed", "playtest_enable_failed", detail=str(started.get("error") or ""))
    detail = host.module_detail(module_id)
    adventures = list((detail.get("module") or {}).get("adventures") or [])
    if not detail.get("ok") or not adventures:
        return _fail("no_adventure", "playtest_no_adventure")
    adventure = adventures[0]
    adventure_id = str(adventure.get("adventure_id") or "")
    resolved_language = str(language or "").strip()
    manifest: dict[str, Any] = {}
    try:
        project = host.read_creator_project(owner_id, project_id).get("project") or {}
        raw_manifest = (project.get("files") or {}).get("plugin.json") or "{}"
        parsed_manifest = json.loads(raw_manifest)
        manifest = parsed_manifest if isinstance(parsed_manifest, dict) else {}
        resolved_language = resolved_language or str(manifest.get("default_locale") or "")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        pass
    resolved_language = resolved_language or "zh-CN"
    resolved_rule = str(rule_id or "").strip() or _default_rule_id(
        host, resolved_language, manifest,
    )
    if not resolved_rule:
        return _fail("unsupported", "playtest_unsupported")
    starter = starter_character(host, resolved_rule, resolved_language)
    if not starter.get("ok"):
        return starter
    try:
        project = host.read_creator_project(owner_id, project_id).get("project") or {}
        project_name = str(project.get("name") or module_id)
    except (KeyError, TypeError):
        project_name = module_id
    result = await host.create_game(
        f"custom_{time.time_ns()}",
        game_name=t("webui.services.creator_playtest.game_name", name=project_name),
        rule_id=resolved_rule,
        solo=True,
        players=[starter["player"]],
        custom_world=True,
        language=resolved_language,
        adventure_id=adventure_id,
        adventure_source_kind="plugin",
        adventure_source_id=module_id,
    )
    if not result.get("ok", False):
        return result
    return {
        "ok": True,
        "game_key": str(result.get("game_key") or ""),
        "module_id": module_id,
        "adventure_id": adventure_id,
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
    finalized = host.ruleset_builder_finalize(rule_id, preset.get("draft") or {}, language)
    if not finalized.get("ok"):
        return _fail("unsupported", "playtest_unsupported", detail=str(finalized.get("error") or ""))
    player = dict(finalized.get("character") or {})
    player["character_name"] = str(
        preset.get("name")
        or player.get("character_name")
        or t("webui.services.creator_playtest.starter_name")
    )
    return {"ok": True, "player": player}