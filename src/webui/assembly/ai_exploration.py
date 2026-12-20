"""Server-validated exploration casts an AI-hosted seat may choose this round."""

from __future__ import annotations

from typing import Any

from src.localization.messages import t
from src.rulesets.contracts import AuthoritativeIntentHooks
from src.webui.services.ruleset_gameplay import (
    RulesetGameplayDependencies,
    _active_combat,
    _await_runtime_call,
    _error,
    _seat_actor_id,
    submit_intent,
)


async def ai_exploration_options(
    dependencies: RulesetGameplayDependencies, instance: Any, uid: str,
) -> list[dict[str, Any]]:
    """Server-validated exploration casts an AI-hosted seat may choose this round."""
    rule = dependencies.load_rule_for_game(instance)
    if rule is None or _active_combat(instance) is not None:
        return []
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except ValueError:
        return []
    if not isinstance(runtime, AuthoritativeIntentHooks):
        return []
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if not gm_uid:
        return []
    actions = await _await_runtime_call(runtime, "available_intents", instance, uid)
    cast = next(
        (row for row in actions or []
         if isinstance(row, dict) and row.get("type") == "exploration.cast_spell"),
        None,
    )
    if not isinstance(cast, dict):
        return []
    targets = [
        row for row in cast.get("targets") or []
        if isinstance(row, dict) and row.get("actor_id")
    ]
    expected_version = int(cast.get("expected_version", 0) or 0)
    options: list[dict[str, Any]] = []
    for spell in cast.get("spells") or []:
        if not isinstance(spell, dict) or not spell.get("spell_ref"):
            continue
        levels = sorted({int(level) for level in spell.get("available_slot_levels") or []})
        for slot_level in levels:
            for target in sorted(targets, key=lambda row: str(row.get("actor_id"))):
                intent = {
                    "type": "exploration.cast_spell",
                    "intent_id": (
                        f"ai-exploration:{instance.run_id}:{expected_version}:{uid}:{len(options)}"
                    ),
                    "expected_version": expected_version,
                    "submitted_by": gm_uid,
                    "actor_id": _seat_actor_id(uid),
                    "spell_ref": str(spell["spell_ref"]),
                    "slot_level": slot_level,
                    "target_ids": [str(target["actor_id"])],
                }
                verdict = await _await_runtime_call(runtime, "validate_intent", instance, intent)
                if not isinstance(verdict, dict) or not verdict.get("ok"):
                    continue
                options.append({
                    "intent": intent,
                    "spell_name": str(spell.get("name") or spell["spell_ref"]),
                    "slot_level": slot_level,
                    "target_name": str(target.get("name") or target.get("actor_id")),
                })
                if len(options) >= 24:
                    return options
    return options


async def submit_ai_exploration_intent(
    dependencies: RulesetGameplayDependencies,
    game_key: str,
    uid: str,
    intent: dict[str, Any],
) -> dict[str, Any]:
    """Submit one AI-selected exploration cast under GM automation authority."""
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    gm_uid = str(getattr(instance, "gm_uid", "") or "") if instance is not None else ""
    if not gm_uid:
        return _error("GM_IDENTITY_MISSING", t("webui.services.ruleset_gameplay.gm_identity_missing"))
    return await submit_intent(dependencies, game_key, gm_uid, True, intent)
