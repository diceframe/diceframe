"""Read-only projections for game lists, detail views, logs, and health."""

from __future__ import annotations

from src.engine.modules import game_config

from src.commands.round_failure import get_round_failure, project_round_failure
from src.engine import check_decisions

import logging
from dataclasses import dataclass
from typing import Any, Callable

from src.commands import gm_review_flow
from src.gameplays.builtin import DEFAULT_GAMEPLAYS
from src.engine.game_instance import GameState
from src.engine.health import health_payload
from src.engine.language import DEFAULT_LANGUAGE, localized_field, normalize_language
from src.engine import module_hooks
from src.engine.modules import (
    adventure_runtime_state,
    checks,
    economy_state,
    progression_state,
    room_access,
    ruleset_runtime,
    session_stats,
    social_phone,
)
from src.engine.player_control import away_control_policy
from src.engine.visibility_rules import manual_roll_visible_to, proposal_visible_to
from src.llm.parser import sanitize_narration
from src.rulesets.contracts import GameDetailProjectionRuntime
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.character_card_projection import display_level
from src.webui.errors import error_payload
from src.webui.services._common import _GAME_KEY_SEP
from src.webui.economy_history import project_economy_transactions
from src.webui.services.rest_activity import rest_activity
from src.webui.table_surface_projection import table_surface_projection
from src.webui.ruleset_rest_projection import public_rest_session
from src.game_profiles.projection import routing_descriptor

logger = logging.getLogger("trpg")

_NS = "webui.services.game_queries"


@dataclass(frozen=True)
class GameQueryDependencies:
    list_instances: Callable[[], list[Any]]
    get_instance: Callable[[tuple[str, ...]], Any | None]
    parse_game_key: Callable[[str], tuple[str, ...]]
    load_world_template: Callable[[str], dict[str, Any] | None] | None
    load_rule_for_game: Callable[[Any], Any | None]
    ruleset_registry: RulesetRuntimeRegistry


def projected_rule_id(
    dependencies: GameQueryDependencies,
    instance: Any,
) -> str:
    """Resolve a legacy save's effective rule ID without modifying the save."""

    rule_id = str(getattr(instance, "rule_id", "") or "").strip()
    if rule_id:
        return rule_id
    try:
        template = (
            dependencies.load_world_template(str(instance.world_id or ""))
            if dependencies.load_world_template
            else None
        )
        rule_id = str((template or {}).get("default_rule") or "").strip()
    except Exception:
        logger.warning(
            "读取旧对局的默认规则失败: %s",
            getattr(instance, "world_id", ""),
            exc_info=True,
        )
    return rule_id or "freeform_fantasy"


def _projected_rule_name(
    dependencies: GameQueryDependencies,
    instance: Any,
) -> str:
    """Resolve the localized display name declared by the active rule template."""
    try:
        rule = dependencies.load_rule_for_game(instance)
    except Exception:
        rule = None
    template = getattr(rule, "template", None) if rule is not None else None
    if not isinstance(template, dict):
        return ""
    lang = normalize_language(getattr(instance, "language", DEFAULT_LANGUAGE))
    raw = (
        localized_field(template, "rule_name", lang)
        or localized_field(template, "name", lang)
        or template.get("rule_name_en")
    )
    return str(raw or "").strip()[:64]


def _party_preview(instance: Any, *, limit: int = 4) -> list[dict[str, Any]]:
    """Compact public roster preview for homepage archive cards (no private state)."""
    players = getattr(instance, "players", None)
    if not isinstance(players, dict):
        return []
    preview: list[dict[str, Any]] = []
    for uid, raw_player in list(players.items())[:limit]:
        player = raw_player if isinstance(raw_player, dict) else {}
        sheet = player.get("character_sheet")
        sheet_dict = sheet if isinstance(sheet, dict) else {}
        name = str(
            player.get("character_name")
            or sheet_dict.get("character_name")
            or uid
        ).strip()
        portrait = sheet_dict.get("portrait")
        # A save may hold any JSON value here; only a displayable level survives
        # (see ``display_level``), and an unusable one omits the field entirely.
        level_val: int | None = None
        ruleset_char = sheet_dict.get("ruleset_character")
        if isinstance(ruleset_char, dict):
            prog = ruleset_char.get("progression")
            if isinstance(prog, dict):
                level_val = display_level(prog.get("level"))
        if level_val is None:
            level_val = display_level(sheet_dict.get("level"))
        item: dict[str, Any] = {
            "user_id": str(uid),
            "character_name": name,
            "portrait": dict(portrait) if isinstance(portrait, dict) and portrait else None,
        }
        if level_val is not None:
            item["level"] = level_val
        preview.append(item)
    return preview


def _last_public_recap(instance: Any, *, max_chars: int = 120) -> str:
    """Return a short single-line excerpt of the latest public narration."""
    log = getattr(instance, "log", None)
    if not isinstance(log, list):
        return ""
    for entry in reversed(log):
        if not isinstance(entry, dict):
            continue
        cleaned = clean_public_narration(entry.get("gm_response", ""))
        collapsed = " ".join(cleaned.split())
        if collapsed:
            return collapsed if len(collapsed) <= max_chars else f"{collapsed[: max_chars - 1].rstrip()}…"
    return ""


def _public_play_mode(instance: Any) -> str:
    """Play mode for public projections; degrade instead of breaking the list.

    A single legacy/unsupported module state (or a corrupt slot on an old save)
    must not take the whole archive or detail response down with it.
    """
    try:
        return str(adventure_runtime_state.play_mode(instance) or "free")
    except Exception:
        return "free"


def _game_summary(dependencies: GameQueryDependencies, instance: Any) -> dict[str, Any]:
    """Full archive-card row for one save (read-only projection)."""
    multiplayer = instance.multiplayer_status()
    return {
        "game_key": _GAME_KEY_SEP.join(instance.game_key),
        "world_id": instance.world_id,
        "world_name": instance.world_name,
        "rule_id": projected_rule_id(dependencies, instance),
        "rule_name": _projected_rule_name(dependencies, instance),
        "gm_title": projected_gm_title(dependencies, instance),
        "scene_image": dict(module_hooks.read_value(instance, module_hooks.SCENE_IMAGE) or {}),
        "map_background": dict(module_hooks.read_value(instance, module_hooks.MAP_BACKGROUND) or {}),
        "group_name": instance.group_name,
        "state": instance.state.value,
        "round_number": progression_state.round_value(instance),
        "player_count": len(instance.players),
        "max_players": max(1, int(room_access.max_players(instance) or 6)),
        "party_preview": _party_preview(instance),
        "last_recap": _last_public_recap(instance),
        "play_mode": _public_play_mode(instance),
        "combat_active": module_hooks.combat_view(instance)["combat_active"],
        "scene": module_hooks.narrative_view(instance)["scene"],
        "total_llm_calls": session_stats.total_llm_calls(instance),
        "total_tokens": session_stats.total_tokens(instance),
        "started_at": session_stats.started_at(instance),
        "last_activity": session_stats.last_activity(instance),
        "seed_code": game_config.seed_code(instance),
        "language": normalize_language(
            getattr(instance, "language", DEFAULT_LANGUAGE)
        ),
        "solo_mode": game_config.solo_mode(instance),
        "narrative_perspective": module_hooks.narration_preferences(instance)["narrative_perspective"],
        "gm_uid": instance.gm_uid or "",
        "ready_count": multiplayer["ready_count"],
        "alive_count": multiplayer["alive_count"],
    }


def _degraded_game_summary(instance: Any) -> dict[str, Any] | None:
    """Identity-only row for a save whose full projection raised (F03).

    The save stays listed with the values that could be read safely; every
    other field is omitted rather than invented, and nothing is written back.
    """
    try:
        game_key = getattr(instance, "game_key", ()) or ()
        state = getattr(instance, "state", None)
        row: dict[str, Any] = {
            "game_key": _GAME_KEY_SEP.join(str(part) for part in game_key),
            "world_id": getattr(instance, "world_id", None),
            "world_name": str(getattr(instance, "world_name", "") or ""),
            "state": str(getattr(state, "value", "") or ""),
        }
        players = getattr(instance, "players", None)
        if isinstance(players, dict):
            row["player_count"] = len(players)
        return row
    except Exception:  # noqa: BLE001 - the fallback must not break the lobby either
        logger.warning(
            "对局列表降级条目构建失败，已跳过: %s",
            getattr(instance, "world_id", ""),
            exc_info=True,
        )
        return None


def list_games(dependencies: GameQueryDependencies) -> dict[str, Any]:
    active = []
    for instance in dependencies.list_instances():
        try:
            active.append(_game_summary(dependencies, instance))
        except Exception:  # noqa: BLE001 - one corrupt save must not empty the lobby (F03)
            logger.warning(
                "对局列表投影失败，降级为基础条目: world_id=%s",
                getattr(instance, "world_id", ""),
                exc_info=True,
            )
            degraded = _degraded_game_summary(instance)
            if degraded is not None:
                active.append(degraded)
    active.sort(
        key=lambda game: str(
            game.get("last_activity") or game.get("started_at") or ""
        ),
        reverse=True,
    )
    return {"games": active, "total": len(active)}


def _combat_extension_projection(
    instance: Any, dependencies: Any, viewer_uid: str,
) -> dict[str, Any] | None:
    """声明了 combat 能力的规则返回动作/资源/调度器投影；其余返回 None。"""

    from src.webui.services import combat_extension as combat_extension_service

    try:
        rule = dependencies.load_rule_for_game(instance)
    except Exception:
        return None
    if rule is None:
        return None
    viewer_is_gm = bool(viewer_uid) and viewer_uid == (instance.gm_uid or "")
    return combat_extension_service.combat_extension_projection(
        instance, rule, viewer_uid=viewer_uid, viewer_is_gm=viewer_is_gm,
    )


# What a visitor who holds no seat may see before joining: enough to render
# the join page, nothing about who sits at the table or how the story goes.
LOBBY_DETAIL_FIELDS = (
    "game_key", "player_access_open", "player_count", "max_players",
    "has_room_password", "world_name", "scene", "rule_id", "solo_mode",
)
# Lobby fields that carry story text: behind a room password they are only for
# visitors who already passed it (hold a valid room_token).
LOBBY_NARRATIVE_FIELDS = ("scene",)
LOBBY_MULTIPLAYER_FIELDS = (
    "state", "round_number", "solo_mode", "player_count", "max_players",
    "ready_count", "alive_count", "active_count", "away_count", "ai_count",
    "unclaimed_count", "can_accept_actions", "can_advance", "action_count",
    "pending_action_count", "player_access_open",
)


# The public ruleset bootstrap a visitor needs to build a character (mirrors
# the P2P bridge's JOIN_CHARACTER_FIELDS). No roster, sheets or NPCs.
JOIN_CHARACTER_FIELDS = (
    "rule_attrs", "rule_attrs_total", "rule_classes",
    "rule_special_stats", "rule_meta", "ruleset_runtime",
)


def join_characters(characters: dict[str, Any]) -> dict[str, Any]:
    projected: dict[str, Any] = {"players": [], "npcs": []}
    for key in JOIN_CHARACTER_FIELDS:
        if key in characters:
            projected[key] = characters[key]
    return projected


def projected_gm_title(
    dependencies: GameQueryDependencies,
    instance: Any,
) -> str:
    """Resolve the display host title declared by the active rule (e.g. DM / KP / GM)."""
    try:
        rule = dependencies.load_rule_for_game(instance)
    except Exception:
        rule = None
    template = getattr(rule, "template", None) if rule is not None else None
    if isinstance(template, dict):
        declared = str(template.get("gm_title") or "").strip()
        if declared:
            return declared[:24]
    return "GM"


def lobby_detail(detail: dict[str, Any]) -> dict[str, Any]:
    """Project a full detail down to the visitor lobby view (no identities)."""

    lobby = {key: detail[key] for key in LOBBY_DETAIL_FIELDS if key in detail}
    multiplayer = detail.get("multiplayer")
    if isinstance(multiplayer, dict):
        lobby["multiplayer"] = {
            key: multiplayer[key] for key in LOBBY_MULTIPLAYER_FIELDS if key in multiplayer
        }
    lobby["viewer"] = {"kind": "outsider"}
    return lobby


def game_detail(
    dependencies: GameQueryDependencies,
    game_key: str,
    viewer_uid: str = "",
    viewer_is_gm: bool = False,
) -> dict[str, Any] | None:
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return None
    effective_gm = bool(
        viewer_is_gm or (bool(viewer_uid) and viewer_uid == (instance.gm_uid or ""))
    )
    economy_proposals = [
        dict(proposal)
        for proposal in (economy_state.state(instance).get("proposals", []) or [])
        if isinstance(proposal, dict)
        and proposal.get("status") == "pending"
        and proposal_visible_to(
            proposal, viewer_uid=viewer_uid, viewer_is_gm=effective_gm,
        )
    ]
    ui_view, default_stage_view = _projected_gameplay_meta(dependencies, instance)
    detail = {
        "game_key": _GAME_KEY_SEP.join(instance.game_key),
        "run_id": instance.run_id,
        "world_id": instance.world_id or "",
        "rule_id": projected_rule_id(dependencies, instance),
        "gm_title": projected_gm_title(dependencies, instance),
        "scene_image": dict(module_hooks.read_value(instance, module_hooks.SCENE_IMAGE) or {}),
        "map_background": dict(module_hooks.read_value(instance, module_hooks.MAP_BACKGROUND) or {}),
        "world_name": instance.world_name,
        "group_name": instance.group_name,
        "state": instance.state.value,
        "round_number": progression_state.round_value(instance),
        # 本轮是否正在生成。前端据此先显示「GM 正在结算」，而不是让玩家点下去
        # 才收到 409——先说清楚比事后解释便宜。只报"真在飞的回合"：一次发言或
        # 一次存档这样的短暂写锁不算，否则界面会闪。
        "processing": bool(instance.round_processing_in_flight()),
        "player_count": len(instance.players),
        "scene": module_hooks.narrative_view(instance)["scene"],
        "total_llm_calls": session_stats.total_llm_calls(instance),
        "total_tokens": session_stats.total_tokens(instance),
        "started_at": session_stats.started_at(instance),
        "last_activity": session_stats.last_activity(instance),
        "seed_code": game_config.seed_code(instance),
        "language": normalize_language(
            getattr(instance, "language", DEFAULT_LANGUAGE)
        ),
        "gm_uid": instance.gm_uid or "",
        "player_access_open": bool(room_access.player_access_open(instance)),
        # 房间级暂离语义（pause 默认 / ai_takeover）：前端房间设置要显示当前值。
        "away_control_policy": away_control_policy(instance),
        "has_room_password": bool(room_access.has_room_password(instance)),
        "economy_reward_policy": dict(
            economy_state.reward_policy(instance) or {}
        ),
        "combat_extension": _combat_extension_projection(instance, dependencies, viewer_uid),
        "quick_actions": module_hooks.read(instance, module_hooks.QUICK_ACTIONS),
        "quick_actions_enabled": module_hooks.ask(module_hooks.STATE_READ, instance, module_hooks.QUICK_ACTIONS_ENABLED, default=True),
        "push_quick_confirm": module_hooks.ask(module_hooks.STATE_READ, instance, module_hooks.PUSH_QUICK_CONFIRM, default=True),
        "economy_proposals": economy_proposals,
        "economy_transactions": project_economy_transactions(
            instance, viewer_uid=viewer_uid, viewer_is_gm=effective_gm,
        ),
        # 未定价购买意图（只读投影，回合内存，不入库）：前端渲染成“待报价”
        # 卡片，GM 一键开单 / 玩家自助出价，把静默断链变成可完成的操作。
        "pending_purchase_quotes": [
            {
                "payer_uid": str(intent.get("payer_uid") or ""),
                "target": str(intent.get("target") or ""),
                "quantity": max(1, int(intent.get("quantity") or 1)),
            }
            for intent in (getattr(instance, "round_unpriced_purchase_intents", None) or [])
            if isinstance(intent, dict) and intent.get("payer_uid") and intent.get("target")
        ],
        "pending_player_roll": checks.public_player_roll(instance, viewer_uid if effective_gm else ""),
        "pending_luck_decisions": instance.pending_luck_checks(),
        "pending_push_decisions": check_decisions.pending(instance),
        "round_check_results": (
            [dict(item) for item in checks.last_checks(instance)]
            if (
                instance.state == GameState.ACTIVE_JUDGMENT
                and checks.round_checks_prepared(instance)
            )
            else []
        ),
        "difficulty": game_config.difficulty(instance),
        "solo_mode": game_config.solo_mode(instance),
        "narrative_perspective": module_hooks.narration_preferences(instance)["narrative_perspective"],
        "story_mode": module_hooks.ask(module_hooks.STATE_READ, instance, module_hooks.STORY_MODE, default="prose"),
        # custom_instructions 可能包含剧透级 GM 笔记：gm_style_override 只下发给 GM。
        "gm_style_override": (
            module_hooks.narration_preferences(instance)["gm_style_override"]
            if viewer_is_gm or (viewer_uid and viewer_uid == (instance.gm_uid or ""))
            else None
        ),
        "max_players": room_access.max_players(instance),
        "multiplayer": instance.multiplayer_status(),
        "rest_session": public_rest_session(instance),
        "rest_activity": rest_activity(instance),
        "run_lifecycle": module_hooks.read_value(instance, module_hooks.RUN_LIFECYCLE_VIEW) or {'status': 'playing'},
        "gm_workspace_revision": module_hooks.gm_workspace_revision(instance) if viewer_is_gm else None,
        "gm_review": gm_review_flow.project_for_gm(instance) if effective_gm else None,
        "plot_tracker": (
            instance.plot_tracker.to_dict() if instance.plot_tracker else None
        ),
        "recap": _public_recap(instance),
        "token_budget_bump": module_hooks.read_value(instance, module_hooks.TOKEN_BUDGET_BUMP),
        "adventure_binding": dict(
            getattr(instance, "adventure_binding", {}) or {}
        ),
        "play_mode": _public_play_mode(instance),
        "ui_view": ui_view,
        "default_stage_view": default_stage_view,
        "phone_unread": _projected_phone_unread(instance, viewer_uid),
        "game_profile": routing_descriptor(instance),
        "manual_rolls": _public_manual_rolls(instance, viewer_uid),
        "last_round_failure": project_round_failure(
            get_round_failure(instance),
            viewer_is_gm=effective_gm,
        ),
    }
    if ruleset_runtime.binding(instance):
        binding = dict(ruleset_runtime.binding(instance))
        rule = dependencies.load_rule_for_game(instance)
        runtime = None
        if rule is not None:
            try:
                binding = {
                    **binding,
                    **dependencies.ruleset_registry.describe(rule.template).to_dict(),
                }
                runtime = dependencies.ruleset_registry.resolve(rule.template)
            except ValueError:
                logger.warning(
                    "对局规则运行时元数据不可用: %s",
                    instance.game_key,
                    exc_info=True,
                )
        detail["ruleset_runtime"] = binding
        if isinstance(runtime, GameDetailProjectionRuntime):
            detail.update(runtime.game_detail_projection(instance))
    try:
        loaded_rule = dependencies.load_rule_for_game(instance)
        rule_template = getattr(loaded_rule, "template", None) if loaded_rule is not None else None
        detail["table_surface"] = table_surface_projection(
            instance,
            rule_template if isinstance(rule_template, dict) else None,
            combat_extension=detail.get("combat_extension"),
            multiplayer=detail.get("multiplayer"),
            quick_actions=detail.get("quick_actions"),
            viewer_uid=viewer_uid,
        )
    except Exception:  # noqa: BLE001 - visual HUD summary must never break game_detail
        logger.warning("Failed to build table surface projection: %s", instance.game_key, exc_info=True)
    is_gm_viewer = bool(viewer_is_gm or (viewer_uid and viewer_uid == (instance.gm_uid or "")))
    chronicle_kind = (
        module_hooks.TABLE_CHRONICLE_PROJECTION_GM
        if is_gm_viewer
        else module_hooks.TABLE_CHRONICLE_PROJECTION_PLAYER
    )
    chronicle_view = module_hooks.read_value(instance, chronicle_kind)
    if chronicle_view is not None:
        detail["table_chronicle"] = chronicle_view
    detail["bonds"] = _project_bonds(instance, viewer_is_gm=is_gm_viewer)
    return detail


def _attitude_tier(score: int) -> str:
    if score <= -40:
        return "hostile"
    if score <= -15:
        return "wary"
    if score < 15:
        return "neutral"
    if score < 45:
        return "friendly"
    if score < 75:
        return "close"
    return "devoted"


def _projected_gameplay_meta(
    dependencies: GameQueryDependencies,
    instance: Any,
) -> tuple[str, bool]:
    mode_id = _public_play_mode(instance)
    provider_registry = getattr(dependencies, "gameplay_provider_registry", None)
    mode = None
    if provider_registry is not None:
        mode = provider_registry.gameplays.get(mode_id)
    if mode is None:
        mode = DEFAULT_GAMEPLAYS.get(mode_id)
    if mode is None:
        return ("tabletop", False)
    return (mode.ui_view, bool(mode.default_stage_view))


def _projected_phone_unread(instance: Any, viewer_uid: str = "") -> int:
    if not game_config.solo_mode(instance):
        return social_phone.unread_count(instance, viewer_uid) if viewer_uid else 0
    raw = module_hooks.ask(module_hooks.STATE_READ, instance, "social_phone_unread", default=0)
    if isinstance(raw, bool):
        return 0
    try:
        return max(0, int(raw or 0))
    except (TypeError, ValueError):
        return 0


def _project_bonds(instance: Any, *, viewer_is_gm: bool) -> list[dict[str, Any]]:
    """Project authoritative affection scores & plot relations into ruleset-agnostic bond cards."""
    rows: dict[str, dict[str, Any]] = {}
    raw_scores = module_hooks.read_value(instance, module_hooks.AFFECTION_SCORES) or {}
    show_score = bool(viewer_is_gm or game_config.solo_mode(instance))
    pre_scores: dict[str, Any] | None = None
    log = getattr(instance, "log", None)
    if isinstance(log, list) and log and isinstance(log[-1], dict):
        raw_pre = log[-1].get("pre_affection")
        if isinstance(raw_pre, dict) and isinstance(raw_pre.get("scores"), dict):
            pre_scores = raw_pre["scores"]
        elif int(log[-1].get("round", 0) or 0) > 0:
            # Rounds that started with empty scores omit pre_affection.
            pre_scores = {}
    for subject, val in raw_scores.items():
        row: dict[str, Any] = {
            "subject": subject,
            "tier": _attitude_tier(val),
            "source": "affection",
        }
        if show_score:
            row["score"] = val
            if pre_scores is not None:
                prev = pre_scores.get(subject, 0)
                if type(prev) is int and val != prev:
                    row["last_delta"] = val - prev
        rows[subject] = row
    pt = getattr(instance, "plot_tracker", None)
    relations = getattr(pt, "relations", None) if pt else None
    if isinstance(relations, dict):
        for rel in relations.values():
            npc_name = str(getattr(rel, "npc_name", "") or (rel.get("npc_name") if isinstance(rel, dict) else "")).strip()
            tier = str(getattr(rel, "tier", "") or (rel.get("tier") if isinstance(rel, dict) else "")).strip().lower()
            if not npc_name:
                continue
            if npc_name not in rows:
                rows[npc_name] = {
                    "subject": npc_name,
                    "tier": tier or "neutral",
                    "source": "relation",
                }
            elif tier and rows[npc_name]["tier"] == "neutral":
                rows[npc_name]["tier"] = tier
    return list(rows.values())


def _public_manual_rolls(instance: Any, viewer_uid: str) -> list[dict[str, Any]]:
    """Project resolved manual rolls for the shared timeline without exposing private rolls."""

    viewer = str(viewer_uid or "")
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    projected: list[dict[str, Any]] = []
    for request in checks.manual_roll_requests(instance):
        if not isinstance(request, dict) or not isinstance(request.get("results"), dict):
            continue
        target_uids = [str(uid) for uid in request.get("target_uids") or [] if str(uid)]
        if not manual_roll_visible_to(
            request, viewer_uid=viewer, viewer_is_gm=bool(viewer) and viewer == gm_uid,
        ):
            continue
        results = {
            str(uid): {
                "total": result.get("total"),
                "rolls": list(result.get("rolls") or []),
                "modifier": result.get("modifier", 0),
                "natural": result.get("natural"),
                "faces": list(result.get("faces") or []),
                "target": result.get("target"),
                "comparison": result.get("comparison"),
                "verdict": result.get("verdict"),
            }
            for uid, result in request["results"].items()
            if str(uid) in target_uids and isinstance(result, dict)
        }
        if not results:
            continue
        projected.append({
            "id": str(request.get("id") or ""),
            "round_number": int(request.get("round_number", 0) or 0),
            "label": str(request.get("label") or ""),
            "formula": str(request.get("formula") or ""),
            "purpose": str(request.get("purpose") or "free"),
            "target": request.get("target"),
            "comparison": str(request.get("comparison") or "at_least"),
            "status": str(request.get("status") or "pending"),
            "target_names": {
                uid: str((request.get("target_names") or {}).get(uid) or uid)
                for uid in results
            },
            "results": results,
            "created_at": str(request.get("created_at") or ""),
        })
    projected.sort(key=lambda item: (item["round_number"], item["created_at"], item["id"]))
    return projected


def clean_public_narration(text: str) -> str:
    """Return public narration without structured tags after the separator."""

    return sanitize_narration(str(text or ""))


def _public_recap(instance: Any) -> dict[str, Any]:
    """Build a public recap without exposing private logs."""

    def action_view(action: dict) -> dict[str, Any] | None:
        if not isinstance(action, dict):
            return None
        user_id = str(action.get("user_id") or "")
        if user_id == "system":
            return None
        name = (
            instance.players.get(user_id, {}).get("character_name")
            or user_id
            or "冒险者"
        )
        action_text = str(action.get("text") or "").strip()
        if not action_text:
            return None
        signature = f"{user_id}:{action.get('timestamp') or action_text[:32]}"
        return {
            "character_name": name,
            "text": action_text,
            "signature": signature,
            "source": str(action.get("source") or ""),
            "dice_pending": bool(action.get("dice_pending")),
            "dice_roll_source": str(action.get("dice_roll_source") or ""),
        }

    recent_rounds: list[dict[str, Any]] = []
    for entry in (instance.log or [])[-3:]:
        actions = [
            view
            for action in entry.get("actions", []) or []
            if (view := action_view(action))
        ]
        recent_rounds.append({
            "round": entry.get("round", "?"),
            "actions": actions,
            "gm_response": clean_public_narration(entry.get("gm_response", "")),
            "state_changes": list(entry.get("state_changes", []) or []),
        })
    pending_actions = [
        view
        for action in (instance.action_queue or [])
        if (view := action_view(action))
    ]
    return {
        "narrative": clean_public_narration(
            (module_hooks.narrative_view(instance)["summary"] or {}).get("narrative") or ""
        ),
        "key_facts": list(module_hooks.narrative_view(instance)["key_facts"] or [])[-8:],
        "recent_rounds": recent_rounds,
        "pending_actions": pending_actions,
        "current_scene": module_hooks.narrative_view(instance)["scene"],
        "round_number": progression_state.round_value(instance),
    }


def multiplayer_status(
    dependencies: GameQueryDependencies,
    game_key: str,
) -> dict[str, Any]:
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return error_payload(f"{_NS}.game_not_found", code="game_not_found")
    return {"ok": True, **instance.multiplayer_status()}


def player_context(
    *, preview: bool = False, delegate: bool = False, user_id: str = "",
) -> dict[str, Any]:
    """Project server-authenticated player context without accepting client claims."""

    return {
        "ok": True,
        "preview": bool(preview),
        "delegate": bool(delegate),
        "user_id": user_id,
    }


def private_log(
    dependencies: GameQueryDependencies,
    game_key: str,
) -> dict[str, Any]:
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return error_payload(f"{_NS}.game_not_found", code="game_not_found")
    return {"ok": True, "messages": _private_log_messages(instance)[-50:]}


def private_log_for_user(
    dependencies: GameQueryDependencies,
    game_key: str,
    user_id: str,
) -> dict[str, Any]:
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return error_payload(f"{_NS}.game_not_found", code="game_not_found")
    if user_id not in instance.players:
        return error_payload(f"{_NS}.player_not_found", code="player_not_found")
    return {
        "ok": True,
        "messages": _private_log_messages(instance, user_id)[-50:],
    }


def table_talk(
    dependencies: GameQueryDependencies,
    game_key: str,
) -> dict[str, Any]:
    """Return the bounded public table-talk channel, separate from round logs."""

    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return error_payload(f"{_NS}.game_not_found", code="game_not_found")
    exchanges = [
        dict(item)
        for item in module_hooks.read(instance, module_hooks.TABLE_TALK)
        if isinstance(item, dict) and item.get("visibility") == "party"
    ]
    return {"ok": True, "exchanges": exchanges[-50:]}


def _private_log_messages(
    instance: Any, only_user_id: str = "",
) -> list[dict[str, Any]]:
    def player_name(user_id: str) -> str:
        return (
            instance.players.get(user_id, {}).get("character_name") or user_id
        )

    messages: list[dict[str, Any]] = []
    for user_id, items in (module_hooks.read_value(instance, module_hooks.PRIVATE_LOG) or {}).items():
        if only_user_id and user_id != only_user_id:
            continue
        for item in items or []:
            messages.append({
                "user_id": user_id,
                "character_name": player_name(user_id),
                "round": item.get("round", 0),
                "text": item.get("text", ""),
                "source": item.get("source", "system"),
                "timestamp": item.get("timestamp", ""),
            })
    messages.sort(
        key=lambda item: (
            int(item.get("round", 0) or 0),
            str(item.get("timestamp", "")),
        )
    )
    return messages


def game_health(
    dependencies: GameQueryDependencies,
    game_key: str,
    include_resolved: bool = False,
) -> dict[str, Any]:
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if not instance:
        return error_payload(f"{_NS}.game_not_found", code="game_not_found")
    return health_payload(instance, include_resolved)
