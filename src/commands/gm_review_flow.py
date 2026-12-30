"""GM human review & manual takeover orchestration extracted from round_processor.

Keeps core flow modules decoupled from the optional ``gm_review`` capability
module and keeps ``round_processor.py`` within the architecture file-size budget.
"""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from typing import Any

from src.commands.economy_effects import currency_labels_for_rule
from src.commands.round_actions import ensure_round_managers
from src.commands.tag_parser import parse_tag_state
from src.engine import combat_narrative, module_hooks
from src.engine.economy import (
    has_blocking_economy_decision,
    purchase_grant_ambiguity_snapshot,
    purchase_grant_protection_snapshot,
)
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import (
    adventure_runtime_state,
    checks,
    gm_review,
    progression_state,
    round_safety,
    ruleset_runtime,
    session_stats,
)
from src.llm.parser import sanitize_narration


def is_human_takeover(instance: GameInstance) -> bool:
    return gm_review.takeover_mode(instance) == "human_full"


def is_human_review_mode(instance: GameInstance) -> bool:
    return gm_review.takeover_mode(instance) == "human_review"


def is_human_review_pending(instance: GameInstance) -> bool:
    return gm_review.takeover_mode(instance) == "human_review" and gm_review.has_pending_draft(instance)


def project_for_gm(instance: GameInstance) -> dict[str, Any]:
    return gm_review.project_for_gm(instance)


def guard_round_start(instance: GameInstance) -> str | None:
    """Validate writable gm_review state and return a block reason if AI round should pause."""
    gm_review.require_writable(instance)
    review_mode = gm_review.takeover_mode(instance)
    if review_mode == "human_full":
        return "human_takeover"
    if review_mode == "human_review" and gm_review.has_pending_draft(instance):
        return "gm_review_pending"
    return None


async def maybe_stage_human_review_draft(
    processor: Any,
    instance: GameInstance,
    *,
    response: Any,
    data: dict[str, Any],
    director_proposal_data: dict[str, Any],
    allowed_uids: set[str] | None,
    consumed_directive_ids: set[str],
    pending_combat_event_ids: list[str],
    protected_purchase_items: dict[str, set[str]] | None,
    protected_ambiguous_payers: set[str] | None,
    expected_run_id: str,
    guidance: str,
) -> bool:
    """Persist a pending draft and return True when human_review intercepts publication."""
    if gm_review.takeover_mode(instance) != "human_review":
        return False
    raw_private = dict(data.get("info_asymmetry") or {})
    if not raw_private and isinstance(getattr(response, "info_asymmetry", None), dict):
        raw_private = dict(response.info_asymmetry)
    settlement_payload = {
        "narration": str(getattr(response, "narration", "") or ""),
        "data": deepcopy(data),
        "story": deepcopy(getattr(response, "story", None)),
        "system_notices": list(getattr(response, "system_notices", []) or []),
        "total_tokens": int(getattr(response, "total_tokens", 0) or 0),
        "token_budget_initial": int(getattr(response, "token_budget_initial", 0) or 0),
        "token_budget_used": int(getattr(response, "token_budget_used", 0) or 0),
        "is_narration_only": bool(getattr(response, "is_narration_only", False)),
        "director_proposal_data": deepcopy(director_proposal_data),
        "allowed_player_uids": sorted(allowed_uids) if allowed_uids is not None else None,
        "consumed_directive_ids": sorted(consumed_directive_ids),
        "pending_combat_event_ids": list(pending_combat_event_ids),
        "protected_purchase_items": {
            str(k): sorted(str(v) for v in vals)
            for k, vals in (protected_purchase_items or {}).items()
        },
        "protected_ambiguous_payers": sorted(
            str(v) for v in (protected_ambiguous_payers or set())
        ),
        "expected_run_id": str(expected_run_id),
        "state_mutations": deepcopy(list(module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or [])),
        "pre_mutation_public_state": deepcopy(
            module_hooks.read_value(instance, module_hooks.PRE_MUTATION_PUBLIC_STATE)
        ),
        "round_unpriced_purchase_intents": deepcopy(
            list(getattr(instance, "round_unpriced_purchase_intents", None) or [])
        ),
        "replay_checks": deepcopy(list(checks.last_checks(instance) or [])),
    }
    gm_review.stage_draft(
        instance,
        public_narration=sanitize_narration(str(getattr(response, "narration", "") or "")),
        private_deliveries=raw_private,
        author="ai",
        settlement_payload=settlement_payload,
        guidance=guidance,
    )
    await processor.registry.save(instance)
    instance.record_save_success()
    return True


async def approve_gm_draft(
    processor: Any,
    instance: GameInstance,
    draft_id: str,
    *,
    edited_public_narration: str | None = None,
    edited_private_deliveries: dict[str, str] | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Approve a staged GM review draft through the unified settlement boundary (exactly once)."""
    instance = processor.registry.get(instance.game_key) or instance
    progression_state.require_writable(instance)
    session_stats.require_writable(instance)
    checks.require_writable(instance)
    round_safety.require_writable(instance)
    adventure_runtime_state.require_writable(instance)
    ruleset_runtime.require_writable(instance)
    gm_review.require_writable(instance)
    module_hooks.preflight(instance, module_hooks.NARRATIVE_VIEW)

    if instance._process_lock.locked():
        return {"ok": False, "error_code": "round_processing_busy", "reason": "round_processing_busy"}

    async with instance._process_lock:
        draft = gm_review.get_draft(instance, draft_id)
        if not isinstance(draft, dict):
            return {"ok": False, "error_code": "draft_not_found", "reason": "draft_not_found"}
        if draft.get("status") != "pending" or bool(draft.get("settled")):
            return {
                "ok": False,
                "error_code": "draft_already_resolved",
                "reason": "draft_already_resolved",
                "already_decided": True,
                "draft": gm_review._public_draft_view(draft),
            }
        payload = draft.get("settlement_payload")
        payload_dict = deepcopy(payload) if isinstance(payload, dict) else {}
        expected_run_id = str(payload_dict.get("expected_run_id") or "")
        if expected_run_id and expected_run_id != instance.run_id:
            return {"ok": False, "error_code": "stale_run", "reason": "stale_run"}
        if has_blocking_economy_decision(instance):
            return {
                "ok": False,
                "error_code": "economy_decision_pending",
                "reason": "economy_decision_pending",
            }
        if instance.state == GameState.ACTIVE_ACTION:
            await instance.advance_round()
        if instance.state != GameState.ACTIVE_JUDGMENT:
            return {"ok": False, "error_code": "invalid_game_state", "reason": "invalid_game_state"}

        data = deepcopy(payload_dict.get("data")) if isinstance(payload_dict.get("data"), dict) else {
            "state_update": {"players": {}, "npcs": {}, "scene_change": "", "loot": []},
            "memory_delta": {"add": [], "update": [], "forget": []},
            "info_asymmetry": dict(draft.get("private_deliveries") or {}),
            "plot_update": {"quests": [], "relations": [], "decisions": [], "adventure_completion": None},
            "xp_rewards": {},
            "milestone_grants": [],
            "growth_skills": [],
            "scene_image_prompt": "",
            "scene_panels": [],
        }
        narration_text = (
            str(edited_public_narration).strip()
            if edited_public_narration is not None
            else str(payload_dict.get("narration") or draft.get("public_narration") or "").strip()
        )
        if edited_private_deliveries is not None:
            cleaned_priv = {
                str(u).strip(): str(v).strip()
                for u, v in edited_private_deliveries.items()
                if str(u).strip() and str(v).strip()
            }
            data["info_asymmetry"] = cleaned_priv
        else:
            cleaned_priv = dict(data.get("info_asymmetry") or draft.get("private_deliveries") or {})
            data["info_asymmetry"] = cleaned_priv

        response = SimpleNamespace(
            narration=narration_text,
            state_update=deepcopy(data.get("state_update") or {}),
            memory_delta=deepcopy(data.get("memory_delta") or {"add": [], "update": [], "forget": []}),
            info_asymmetry=dict(cleaned_priv),
            plot_update=deepcopy(data.get("plot_update") or {"quests": [], "relations": [], "decisions": []}),
            story=deepcopy(payload_dict.get("story")),
            system_notices=list(payload_dict.get("system_notices") or []),
            total_tokens=int(payload_dict.get("total_tokens", 0) or 0),
            token_budget_initial=int(payload_dict.get("token_budget_initial", 0) or 0),
            token_budget_used=int(payload_dict.get("token_budget_used", 0) or 0),
            is_narration_only=bool(payload_dict.get("is_narration_only", False)),
        )

        rule_ctx = processor._prompt.load_rule_context(instance, processor._load_world_template)
        runtime = processor._ruleset_runtime(instance)
        currency_labels = currency_labels_for_rule(rule_ctx.rule)
        allowed_raw = payload_dict.get("allowed_player_uids")
        allowed_uids = (
            {str(u) for u in allowed_raw if str(u)}
            if isinstance(allowed_raw, list)
            else processor._allowed_narrative_player_uids(instance)
        )
        protected_items_raw = payload_dict.get("protected_purchase_items")
        protected_purchase_items = (
            {str(k): {str(x) for x in v} for k, v in protected_items_raw.items() if isinstance(v, list)}
            if isinstance(protected_items_raw, dict)
            else purchase_grant_protection_snapshot(instance)
        )
        protected_ambiguous_raw = payload_dict.get("protected_ambiguous_payers")
        protected_ambiguous_payers = (
            {str(x) for x in protected_ambiguous_raw}
            if isinstance(protected_ambiguous_raw, list)
            else purchase_grant_ambiguity_snapshot(instance)
        )
        # Restore transient anti-replay state if the process restarted or
        # the instance was reloaded after staging the draft.
        saved_mutations = payload_dict.get("state_mutations")
        if (
            isinstance(saved_mutations, list)
            and saved_mutations
            and not (module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or [])
        ):
            module_hooks.record(instance, module_hooks.STATE_MUTATIONS, deepcopy(saved_mutations))
        saved_pre_mut = payload_dict.get("pre_mutation_public_state")
        if (
            isinstance(saved_pre_mut, dict)
            and module_hooks.read_value(instance, module_hooks.PRE_MUTATION_PUBLIC_STATE) is None
        ):
            module_hooks.record(
                instance, module_hooks.PRE_MUTATION_PUBLIC_STATE, deepcopy(saved_pre_mut),
            )
        saved_unpriced = payload_dict.get("round_unpriced_purchase_intents")
        if (
            isinstance(saved_unpriced, list)
            and saved_unpriced
            and not getattr(instance, "round_unpriced_purchase_intents", None)
        ):
            instance.round_unpriced_purchase_intents = deepcopy(saved_unpriced)
        saved_checks = payload_dict.get("replay_checks")
        if (
            isinstance(saved_checks, list)
            and saved_checks
            and not checks.last_checks(instance)
        ):
            checks.replace_last_checks(instance, deepcopy(saved_checks))
            if not checks.last_check(instance):
                checks.replace_last_check(instance, deepcopy(saved_checks[-1]))

        current_round = int(progression_state.round_value(instance))
        settled_holder: dict[str, Any] = {}

        def _mark_settled() -> None:
            res = gm_review.mark_draft_settled(
                instance,
                draft_id=draft_id,
                settled_round=current_round,
                edited_public_narration=narration_text,
                edited_private_deliveries=cleaned_priv,
                reason=reason,
            )
            if not res.get("ok"):
                raise ValueError(str(res.get("reason") or "draft_already_resolved"))
            settled_holder["result"] = res

        narration, info_asymmetry = await processor._settle_and_publish_round(
            instance,
            response=response,
            data=data,
            rule=rule_ctx.rule,
            runtime=runtime,
            allowed_uids=allowed_uids,
            director_proposal_data=dict(payload_dict.get("director_proposal_data") or {}),
            consumed_directive_ids={str(x) for x in (payload_dict.get("consumed_directive_ids") or [])},
            pending_combat_event_ids=list(payload_dict.get("pending_combat_event_ids") or []),
            protected_purchase_items=protected_purchase_items,
            protected_ambiguous_payers=protected_ambiguous_payers,
            currency_labels=currency_labels,
            before_commit=_mark_settled,
        )
        return {
            "ok": True,
            "already_decided": False,
            "draft": (settled_holder.get("result") or {}).get("draft"),
            "narration": narration,
            "info_asymmetry": info_asymmetry,
            "round_number": progression_state.round_value(instance),
            "state": instance.state.value,
        }


async def reject_gm_draft(
    processor: Any,
    instance: GameInstance,
    draft_id: str,
    *,
    reason: str = "",
) -> dict[str, Any]:
    """Reject a pending draft with zero state residue and restore ACTIVE_ACTION."""
    instance = processor.registry.get(instance.game_key) or instance
    gm_review.require_writable(instance)
    if instance._process_lock.locked():
        return {"ok": False, "error_code": "round_processing_busy", "reason": "round_processing_busy"}

    async with instance._process_lock:
        res = gm_review.reject_draft(instance, draft_id=draft_id, reason=reason)
        if not res.get("ok"):
            err_code = str(res.get("reason") or "draft_already_resolved")
            return {**res, "error_code": err_code}
        if instance.state == GameState.ACTIVE_JUDGMENT:
            await instance.abort_round_processing()
        await processor.registry.save(instance)
        instance.record_save_success()
        return {
            "ok": True,
            "already_decided": False,
            "draft": res["draft"],
            "state": instance.state.value,
            "round_number": progression_state.round_value(instance),
        }


async def regenerate_gm_draft(
    processor: Any,
    instance: GameInstance,
    *,
    guidance: str = "",
    round_not_processed_cls: type[Exception],
) -> dict[str, Any]:
    """Discard any pending draft (if present) and stage a fresh AI draft with optional GM guidance."""
    instance = processor.registry.get(instance.game_key) or instance
    gm_review.require_writable(instance)
    if gm_review.takeover_mode(instance) != "human_review":
        return {"ok": False, "error_code": "human_review_not_active", "reason": "human_review_not_active"}

    for pending in gm_review.pending_drafts(instance):
        rej = await reject_gm_draft(
            processor, instance, str(pending.get("draft_id") or ""), reason=str(guidance or "regenerated"),
        )
        if not rej.get("ok"):
            return rej

    if not instance.action_queue:
        return {"ok": False, "error_code": "no_actions_to_regenerate", "reason": "no_actions_to_regenerate"}

    if instance.state == GameState.ACTIVE_ACTION:
        advanced = await instance.advance_round()
        if not advanced:
            return {"ok": False, "error_code": "invalid_game_state", "reason": "invalid_game_state"}

    try:
        await processor.process_round(instance, review_guidance=str(guidance or "").strip())
    except round_not_processed_cls as exc:
        if getattr(exc, "reason", "") != "gm_review_pending":
            return {"ok": False, "error_code": "round_not_processed", "reason": getattr(exc, "reason", "")}

    pending_after = gm_review.pending_drafts(instance)
    if not pending_after:
        return {"ok": False, "error_code": "draft_not_staged", "reason": "draft_not_staged"}
    latest = gm_review._public_draft_view(pending_after[-1])
    return {
        "ok": True,
        "draft": latest,
        "gm_review": gm_review.project_for_gm(instance),
        "state": instance.state.value,
        "round_number": progression_state.round_value(instance),
    }


async def submit_manual_gm_turn(
    processor: Any,
    instance: GameInstance,
    *,
    public_narration: str = "",
    private_deliveries: dict[str, str] | None = None,
    state_update: dict[str, Any] | None = None,
    confirmed: list[str] | None = None,
    plot_update: dict[str, Any] | None = None,
    quick_actions: list[str] | None = None,
    discoveries: list[dict[str, Any]] | None = None,
    raw_text: str = "",
) -> dict[str, Any]:
    """Author and settle a human GM turn in human_full takeover mode via the unified settlement boundary."""
    instance = processor.registry.get(instance.game_key) or instance
    progression_state.require_writable(instance)
    session_stats.require_writable(instance)
    checks.require_writable(instance)
    round_safety.require_writable(instance)
    adventure_runtime_state.require_writable(instance)
    ruleset_runtime.require_writable(instance)
    gm_review.require_writable(instance)
    module_hooks.preflight(instance, module_hooks.NARRATIVE_VIEW)

    if gm_review.takeover_mode(instance) != "human_full":
        return {"ok": False, "error_code": "human_takeover_required", "reason": "human_takeover_required"}
    raw_str = str(raw_text or "").strip()
    narration_str = str(public_narration or "").strip()
    if not narration_str and not raw_str:
        return {"ok": False, "error_code": "manual_turn_empty", "reason": "manual_turn_empty"}
    if has_blocking_economy_decision(instance):
        return {"ok": False, "error_code": "economy_decision_pending", "reason": "economy_decision_pending"}
    if instance._process_lock.locked():
        return {"ok": False, "error_code": "round_processing_busy", "reason": "round_processing_busy"}

    async with instance._process_lock:
        if instance.state == GameState.ACTIVE_ACTION:
            await instance.advance_round()
        if instance.state != GameState.ACTIVE_JUDGMENT:
            return {"ok": False, "error_code": "invalid_game_state", "reason": "invalid_game_state"}

        ensure_round_managers(instance)
        rule_ctx = processor._prompt.load_rule_context(instance, processor._load_world_template)
        runtime = processor._ruleset_runtime(instance)
        currency_labels = currency_labels_for_rule(rule_ctx.rule)
        protected_purchase_items = purchase_grant_protection_snapshot(instance)
        protected_ambiguous_payers = purchase_grant_ambiguity_snapshot(instance)
        pending_combat_event_ids = combat_narrative.pending_event_ids(instance)

        if raw_str:
            data = parse_tag_state(raw_str, combat_model=rule_ctx.combat_model)
            if not narration_str:
                narration_str = sanitize_narration(raw_str).strip()
        else:
            data = {
                "state_update": {"players": {}, "npcs": {}, "scene_change": "", "loot": []},
                "memory_delta": {"add": [], "update": [], "forget": []},
                "info_asymmetry": {},
                "plot_update": {"quests": [], "relations": [], "decisions": [], "adventure_completion": None},
                "xp_rewards": {},
                "milestone_grants": [],
                "growth_skills": [],
                "scene_image_prompt": "",
                "scene_panels": [],
            }

        if isinstance(state_update, dict):
            su = data.setdefault("state_update", {"players": {}, "npcs": {}, "scene_change": "", "loot": []})
            for k, v in state_update.items():
                if k == "players" and isinstance(v, dict):
                    players_map = su.setdefault("players", {})
                    for puid, pupd in v.items():
                        if isinstance(pupd, dict):
                            normalized = dict(pupd)
                            if "hp_delta" in normalized and "hp_change" not in normalized:
                                normalized["hp_change"] = normalized.pop("hp_delta")
                            players_map[str(puid)] = normalized
                elif k == "npcs" and isinstance(v, dict):
                    su.setdefault("npcs", {}).update(deepcopy(v))
                else:
                    su[k] = deepcopy(v)
        if isinstance(private_deliveries, dict):
            priv = data.setdefault("info_asymmetry", {})
            for uid, txt in private_deliveries.items():
                if str(uid).strip() and str(txt).strip():
                    priv[str(uid).strip()] = str(txt).strip()
        if isinstance(confirmed, list):
            data["confirmed"] = [str(item).strip() for item in confirmed if str(item).strip()]
        if isinstance(plot_update, dict):
            data["plot_update"] = deepcopy(plot_update)
        if isinstance(quick_actions, list):
            data["quick_actions"] = [str(item).strip() for item in quick_actions if str(item).strip()]
        if isinstance(discoveries, list):
            data["discoveries"] = deepcopy(discoveries)

        response = SimpleNamespace(
            narration=narration_str,
            state_update=deepcopy(data.get("state_update") or {}),
            memory_delta=deepcopy(data.get("memory_delta") or {"add": [], "update": [], "forget": []}),
            info_asymmetry=dict(data.get("info_asymmetry") or {}),
            plot_update=deepcopy(data.get("plot_update") or {"quests": [], "relations": [], "decisions": []}),
            story=None,
            system_notices=[],
            total_tokens=0,
            token_budget_initial=0,
            token_budget_used=0,
            is_narration_only=False,
        )
        allowed_uids = set(instance.players.keys()) if instance.players else None
        narration, info_asymmetry = await processor._settle_and_publish_round(
            instance,
            response=response,
            data=data,
            rule=rule_ctx.rule,
            runtime=runtime,
            allowed_uids=allowed_uids,
            director_proposal_data={},
            consumed_directive_ids=set(),
            pending_combat_event_ids=list(pending_combat_event_ids),
            protected_purchase_items=protected_purchase_items,
            protected_ambiguous_payers=protected_ambiguous_payers,
            currency_labels=currency_labels,
            trust_human_gm_state=True,
        )
        return {
            "ok": True,
            "narration": narration,
            "info_asymmetry": info_asymmetry,
            "round_number": progression_state.round_value(instance),
            "state": instance.state.value,
        }
