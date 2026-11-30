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
    if not resolved_language:
        try:
            project = host.read_creator_project(owner_id, project_id).get("project") or {}
            manifest = json.loads((project.get("files") or {}).get("plugin.json") or "{}")
            resolved_language = str(manifest.get("default_locale") or "")
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            resolved_language = ""
    resolved_language = resolved_language or "zh-CN"
    resolved_rule = str(rule_id or "").strip() or "dnd2024_srd"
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
    player["control"] = "human"
    return {"ok": True, "player": player}