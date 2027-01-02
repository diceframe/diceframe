"""Compatibility facade and stable registration order for game routes."""

from __future__ import annotations

from aiohttp import web
from src.webui.routes.game_lorebooks import api_game_lorebooks

from src.engine.game_instance import MAX_SAVE_PACKAGE_BYTES

from src.webui.routes.game_route_common import (
    _broadcast_ruleset_change,
    _narration_callbacks,
    _gm_only_inst,
    _should_rebind_player_session,
    _can_delete_save,
)
from src.webui.routes.game_query_routes import (
    api_games,
    api_detail,
    api_gameplay_view,
    api_gameplay_action,
    api_gameplay_slot,
    api_game_adventure_projection,
    api_game_adventure_reveal_image,
    api_game_scene_image_file,
    api_game_scene_image_update,
    api_chars,
    api_log,
    api_player_context,
)
from src.webui.routes.game_control_routes import (
    api_claim_gm_session,
    api_multiplayer_status,
    _health_allowed,
    _system_log_allowed,
    api_game_health,
    api_mark_health_event,
    api_set_solo_mode,
    api_set_narrative_perspective,
    api_set_gm_style,
    api_set_luck_timeout,
    api_set_dice_reveal_mode,
    api_set_reward_policy,
    api_set_player_away,
    api_set_player_control,
    api_set_away_control_policy,
    api_set_player_access,
    api_set_room_password,
    api_private_log,
    api_table_talk,
    api_verify_room_password,
)
from src.webui.routes.game_gameplay_routes import (
    api_gm_command,
    api_rollback,
    api_story_recap,
    api_gm_private_message,
    api_action,
    api_kp_negotiate,
    api_kp_negotiate_adopt,
    api_kp_question,
    api_say,
    api_table_speech,
    _ruleset_gameplay_status,
    _ruleset_requester_is_gm,
    api_ruleset_available_actions,
    api_ruleset_views,
    api_ruleset_temporary_encounter,
    api_combat_action,
    api_combat_scheduler_advance,
    api_ruleset_submit_intent,
    api_ruleset_travel_decide,
    api_ruleset_travel_options,
    api_ruleset_travel_request,
    api_ruleset_travel_resume,
    api_ruleset_scene_revoke,
    api_ruleset_scene_replace,
    api_ruleset_resolve_decision,
    api_luck_decision,
    api_check_reveal,
    api_advance,
    api_payment_create,
    api_payment_resolve,
    api_swipe,
)
from src.webui.routes.game_character_routes import (
    api_char_update,
    api_ruleset_character_profile_update,
    api_ruleset_character_gm_adjust,
    api_ruleset_character_adopt_card,
    _api_live_character_advancement,
    api_live_character_advancement_preview,
    api_live_character_advancement_apply,
    api_live_advancement_control,
    api_live_character_rest,
    api_live_character_rest_pause,
    api_live_character_rest_resume,
    api_live_character_spells,
    api_live_character_rest_options,
    api_live_character_ritual,
    api_live_character_ritual_options,
    api_game_rest_decide,
    api_char_delete,
    api_npc_portrait_update,
    api_npc_standing_portrait_update,
    api_npc_voice_update,
    api_player_create,
    api_seat_token_claim,
    api_seat_token_issue,
    api_sheet_proposals_list,
    api_sheet_proposal_create,
    api_sheet_proposal_resolve,
)
from src.webui.routes.dnd5e_import import (
    api_dnd5e_character_commit,
    api_dnd5e_character_preview,
)
from src.webui.routes.game_package_routes import (
    _SavePackageTooLarge,
    _read_save_upload as _read_save_upload_impl,
    api_export_game,
    api_import_game,
    api_batch_delete_games,
    api_delete_game,
)
from src.webui.routes.game_lifecycle_routes import (
    api_create_game,
    api_reset_game,
    api_restart_game,
    api_switch_world,
    api_create_from_seed,
    api_preview_game,
)
from src.webui.routes.storytelling import (
    api_story_speakers,
    api_merge_story_speakers,
    api_set_story_mode,
    api_set_story_speaker_portrait,
)
from src.webui.routes.manual_roll_routes import (
    api_manual_roll_cancel,
    api_manual_roll_create,
    api_manual_roll_list,
    api_manual_roll_quick,
    api_manual_roll_resolve,
)


async def _read_save_upload(reader) -> bytes:
    """Compatibility wrapper preserving the patchable legacy size constant."""

    return await _read_save_upload_impl(
        reader,
        max_bytes=MAX_SAVE_PACKAGE_BYTES,
    )


async def api_game_content_pack_lock(request: web.Request) -> web.Response:
    """GM-only read of content-pack lock status, current diffs, and repair preview."""
    _inst, denied = _gm_only_inst(request, request.match_info["game_key"])
    if denied is not None:
        return denied
    from src.engine.modules import content_pack_lock
    from src.webui.services import content_pack_lock as lock_service

    return web.json_response({
        "ok": True,
        **content_pack_lock.evaluate(_inst),
        "repair_preview": lock_service.repair_preview(_inst),
    })


async def api_game_content_pack_lock_restamp(request: web.Request) -> web.Response:
    """GM explicit re-stamp adopting current content-pack versions after review."""
    from src.webui.routes._common import _get_api, _require_confirmed_request

    confirm_denied = _require_confirmed_request(request)
    if confirm_denied is not None:
        return confirm_denied
    inst, denied = _gm_only_inst(request, request.match_info["game_key"])
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    from src.engine.modules import ruleset_runtime
    from src.webui.services import content_pack_lock as lock_service

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    status, result = await lock_service.restamp_game_lock(
        inst,
        api.save_game_instance,
        str(body.get("expected_fingerprint") or ""),
        get_instance=lambda: api.get_game_instance(game_key),
    )
    if status == 200:
        state_version = int(ruleset_runtime.read_state(inst).get("version", 0) or 0)
        await _broadcast_ruleset_change(
            request,
            request.match_info["game_key"],
            {"ok": True, "gameplay": {"state_version": state_version}},
        )
    return web.json_response(result, status=status)


def register_games(app: web.Application) -> None:
    from src.webui.routes.resource_recovery import register as register_resource_recovery
    register_resource_recovery(app)
    from src.webui.routes.run_story import register as register_run_story
    register_run_story(app)
    from src.webui.routes.ai_seats import register as register_ai_seats
    register_ai_seats(app)
    from src.webui.routes.check_modes import register as register_check_modes
    register_check_modes(app)
    from src.webui.routes.check_decisions import register as register_check_decisions
    register_check_decisions(app)
    from src.webui.routes.game_preferences import register as register_game_preferences
    register_game_preferences(app)
    app.router.add_get("/api/games", api_games)
    app.router.add_post("/api/games/import", api_import_game)
    app.router.add_get("/api/games/{game_key}", api_detail)
    app.router.add_get("/api/games/{game_key}/gameplay-view", api_gameplay_view)
    app.router.add_post("/api/games/{game_key}/gameplay-actions/{action}", api_gameplay_action)
    app.router.add_get("/api/games/{game_key}/gameplay-slots/{slot}", api_gameplay_slot)
    app.router.add_get("/api/games/{game_key}/adventure", api_game_adventure_projection)
    app.router.add_get("/api/games/{game_key}/adventure-reveals/image", api_game_adventure_reveal_image)
    app.router.add_get("/api/games/{game_key}/scene-image", api_game_scene_image_file)
    app.router.add_get('/api/games/{game_key}/lorebooks', api_game_lorebooks)
    app.router.add_post(
        "/api/games/{game_key}/scene-image", api_game_scene_image_update
    )
    app.router.add_post("/api/games/{game_key}/claim-gm", api_claim_gm_session)
    app.router.add_get("/api/games/{game_key}/multiplayer", api_multiplayer_status)
    app.router.add_get("/api/games/{game_key}/player-context", api_player_context)
    app.router.add_get("/api/games/{game_key}/roll-requests", api_manual_roll_list)
    app.router.add_post("/api/games/{game_key}/roll-requests", api_manual_roll_create)
    app.router.add_post("/api/games/{game_key}/roll-requests/quick", api_manual_roll_quick)
    app.router.add_post("/api/games/{game_key}/roll-requests/{request_id}/roll", api_manual_roll_resolve)
    app.router.add_post("/api/games/{game_key}/roll-requests/{request_id}/cancel", api_manual_roll_cancel)
    app.router.add_get("/api/games/{game_key}/health", api_game_health)
    app.router.add_post(
        "/api/games/{game_key}/health/{event_id}/{action:resolve|ignore}",
        api_mark_health_event,
    )
    app.router.add_post("/api/games/{game_key}/mode", api_set_solo_mode)
    app.router.add_post(
        "/api/games/{game_key}/settings/narrative-perspective",
        api_set_narrative_perspective,
    )
    app.router.add_post(
        "/api/games/{game_key}/settings/gm-style", api_set_gm_style
    )
    app.router.add_post(
        "/api/games/{game_key}/settings/luck-timeout", api_set_luck_timeout
    )
    app.router.add_post(
        "/api/games/{game_key}/settings/dice-reveal-mode", api_set_dice_reveal_mode
    )
    app.router.add_post(
        "/api/games/{game_key}/settings/reward-policy", api_set_reward_policy
    )
    app.router.add_post(
        "/api/games/{game_key}/settings/story-mode", api_set_story_mode
    )
    app.router.add_get(
        "/api/games/{game_key}/story-speakers", api_story_speakers
    )
    app.router.add_post(
        "/api/games/{game_key}/story-speakers/merge", api_merge_story_speakers
    )
    app.router.add_put(
        "/api/games/{game_key}/story-speakers/{speaker_id}/portrait",
        api_set_story_speaker_portrait,
    )
    app.router.add_post(
        "/api/games/{game_key}/players/{user_id}/away", api_set_player_away
    )
    app.router.add_post(
        "/api/games/{game_key}/players/{user_id}/control", api_set_player_control
    )
    app.router.add_post(
        "/api/games/{game_key}/settings/away-control-policy", api_set_away_control_policy
    )
    app.router.add_post("/api/games/{game_key}/player-access", api_set_player_access)
    app.router.add_post("/api/games/create", api_create_game)
    app.router.add_post("/api/games/creation-preview", api_preview_game)
    app.router.add_post("/api/games/create-from-seed", api_create_from_seed)
    app.router.add_post("/api/games/batch-delete", api_batch_delete_games)
    app.router.add_post("/api/games/{game_key}/action", api_action)
    app.router.add_post("/api/games/{game_key}/kp-question", api_kp_question)
    app.router.add_post("/api/games/{game_key}/kp-negotiate", api_kp_negotiate)
    app.router.add_post("/api/games/{game_key}/kp-negotiate/adopt", api_kp_negotiate_adopt)
    app.router.add_get("/api/games/{game_key}/table-talk", api_table_talk)
    app.router.add_post("/api/games/{game_key}/say", api_say)
    app.router.add_get("/api/games/{game_key}/speech", api_table_speech)
    app.router.add_get(
        "/api/games/{game_key}/available-actions", api_ruleset_available_actions
    )
    app.router.add_get("/api/games/{game_key}/views", api_ruleset_views)
    app.router.add_get("/api/games/{game_key}/content-pack-lock", api_game_content_pack_lock)
    app.router.add_post("/api/games/{game_key}/content-pack-lock/restamp", api_game_content_pack_lock_restamp)
    app.router.add_post("/api/games/{game_key}/intents", api_ruleset_submit_intent)
    # 旅程：只读选项 → 申请 → GM 裁决。批准是唯一推进世界时钟的地方。
    app.router.add_get(
        "/api/games/{game_key}/travel/options", api_ruleset_travel_options
    )
    app.router.add_post(
        "/api/games/{game_key}/travel/request", api_ruleset_travel_request
    )
    app.router.add_post(
        "/api/games/{game_key}/travel/decide", api_ruleset_travel_decide
    )
    app.router.add_post(
        "/api/games/{game_key}/travel/resume", api_ruleset_travel_resume
    )
    # 场景修订：只有人类 GM 的专用事务能撤销/替换 open 的随机场景。
    app.router.add_post(
        "/api/games/{game_key}/scene/revoke", api_ruleset_scene_revoke
    )
    app.router.add_post(
        "/api/games/{game_key}/scene/replace", api_ruleset_scene_replace
    )
    app.router.add_post(
        "/api/games/{game_key}/ruleset/temporary-encounter",
        api_ruleset_temporary_encounter,
    )
    app.router.add_post("/api/games/{game_key}/combat/action", api_combat_action)
    app.router.add_post("/api/games/{game_key}/combat/scheduler/advance", api_combat_scheduler_advance)
    app.router.add_post(
        "/api/games/{game_key}/decisions/{decision_id}",
        api_ruleset_resolve_decision,
    )
    app.router.add_post(
        "/api/games/{game_key}/checks/{check_id}/luck", api_luck_decision
    )
    app.router.add_post(
        "/api/games/{game_key}/checks/{check_id}/reveal", api_check_reveal
    )
    app.router.add_post("/api/games/{game_key}/advance", api_advance)
    app.router.add_post("/api/games/{game_key}/gm-command", api_gm_command)
    app.router.add_post("/api/games/{game_key}/rollback", api_rollback)
    app.router.add_post("/api/games/{game_key}/story-recap", api_story_recap)
    app.router.add_get("/api/games/{game_key}/private-log", api_private_log)
    app.router.add_post("/api/games/{game_key}/private-message", api_gm_private_message)
    app.router.add_post(
        "/api/games/{game_key}/payments/{payment_id}", api_payment_resolve
    )
    app.router.add_post("/api/games/{game_key}/payments", api_payment_create)
    app.router.add_get("/api/games/{game_key}/characters", api_chars)
    app.router.add_get("/api/games/{game_key}/log", api_log)
    app.router.add_route("DELETE", "/api/games/{game_key}", api_delete_game)
    app.router.add_get("/api/games/{game_key}/export", api_export_game)
    app.router.add_route(
        "PUT", "/api/games/{game_key}/character/{user_id}", api_char_update
    )
    app.router.add_get(
        "/api/games/{game_key}/sheet-proposals", api_sheet_proposals_list
    )
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/sheet-proposals", api_sheet_proposal_create
    )
    app.router.add_post(
        "/api/games/{game_key}/sheet-proposals/{proposal_id}/resolve", api_sheet_proposal_resolve
    )
    app.router.add_patch(
        "/api/games/{game_key}/character/{user_id}/profile",
        api_ruleset_character_profile_update,
    )
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/gm-adjust",
        api_ruleset_character_gm_adjust,
    )
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/adopt-card",
        api_ruleset_character_adopt_card,
    )
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/advancement/preview",
        api_live_character_advancement_preview,
    )
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/advancement/apply",
        api_live_character_advancement_apply,
    )
    app.router.add_post(
        "/api/games/{game_key}/advancement/control",
        api_live_advancement_control,
    )
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/rest",
        api_live_character_rest,
    )
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/rest/pause",
        api_live_character_rest_pause,
    )
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/rest/resume",
        api_live_character_rest_resume,
    )
    app.router.add_get(
        "/api/games/{game_key}/character/{user_id}/spells",
        api_live_character_spells,
    )
    # 只读：交出长休要求/允许的选择（地形、法术研究），不开启休息会话。
    app.router.add_get(
        "/api/games/{game_key}/character/{user_id}/rest/options",
        api_live_character_rest_options,
    )
    # 队伍级裁决：全员申报后由 DM 决定是否结算，游戏时间只在这里推进。
    app.router.add_post(
        "/api/games/{game_key}/rest/decide",
        api_game_rest_decide,
    )
    # 限时仪式（Magical Cunning）：仪式自己的一分钟在同一次权威写里推进。
    app.router.add_post(
        "/api/games/{game_key}/character/{user_id}/ritual",
        api_live_character_ritual,
    )
    app.router.add_get(
        "/api/games/{game_key}/character/{user_id}/ritual/options",
        api_live_character_ritual_options,
    )
    app.router.add_route(
        "DELETE", "/api/games/{game_key}/character/{user_id}", api_char_delete
    )
    app.router.add_route(
        "PUT", "/api/games/{game_key}/npc/{npc_id}/portrait", api_npc_portrait_update
    )
    app.router.add_route(
        "PUT",
        "/api/games/{game_key}/npc/{npc_id}/standing-portrait",
        api_npc_standing_portrait_update,
    )
    app.router.add_route(
        "PUT", "/api/games/{game_key}/npc/{npc_id}/voice", api_npc_voice_update
    )
    app.router.add_post("/api/games/{game_key}/players", api_player_create)
    app.router.add_post(
        "/api/games/{game_key}/dnd5e/characters/preview",
        api_dnd5e_character_preview,
    )
    app.router.add_post(
        "/api/games/{game_key}/dnd5e/characters/commit",
        api_dnd5e_character_commit,
    )
    app.router.add_post(
        "/api/games/{game_key}/players/{uid}/seat-token", api_seat_token_issue
    )
    app.router.add_post("/api/games/{game_key}/seat-token/claim", api_seat_token_claim)
    app.router.add_post(
        "/api/games/{game_key}/verify-room-password", api_verify_room_password
    )
    app.router.add_post("/api/games/{game_key}/room-password", api_set_room_password)
    app.router.add_post("/api/games/{game_key}/reset", api_reset_game)
    app.router.add_post("/api/games/{game_key}/restart", api_restart_game)
    app.router.add_post("/api/games/{game_key}/switch-world", api_switch_world)
    app.router.add_post(r"/api/games/{game_key}/swipe/{round:\d+}", api_swipe)
    app.router.add_put(r"/api/games/{game_key}/swipe/{round:\d+}", api_swipe)
    from src.webui.routes.game_profiles import register as register_profiles
    register_profiles(app)
    from src.webui.routes.table_chronicle import register as register_table_chronicle
    register_table_chronicle(app)
    from src.webui.routes.investigation import register as register_investigation
    register_investigation(app)
    from src.webui.routes.perception import register as register_perception
    register_perception(app)
    from src.webui.routes.coc7_stage_b import register as register_coc7_stage_b
    register_coc7_stage_b(app)
    from src.webui.routes.stage_c_multiplayer import register as register_stage_c
    register_stage_c(app)
    from src.webui.routes.stage_d_systems import register as register_stage_d
    register_stage_d(app)
