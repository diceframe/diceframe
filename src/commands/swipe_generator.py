"""Swipe 候选叙事生成。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from src.adventures.graph_v2 import ADVENTURE_GRAPH_FORMAT_V2
from src.commands.economy_effects import (
    currency_labels_for_rule,
    defer_narrative_effects,
    has_economy_proposal,
    has_unpriced_intent_without_free_grant,
    pending_decision_notice,
    unbacked_purchase_notice,
    unbacked_payment_notice,
    unpriced_purchase_notice,
    should_warn_unbacked_payment,
)
from src.engine.economy import (
    filter_unconfirmed_purchase_grants,
    round_purchase_grant_protection_snapshot,
)
from src.engine.state_mutation_legality import allowed_narrative_player_uids
from src.engine import combat_narrative, module_hooks, progression
from src.commands.narrative_quality import _public_output_text, quality_repair_instruction
from src.commands.protocol_repair import repair_malformed_protocol_response
from src.commands.round_actions import collect_gm_directives_text, format_check_results_constraint
from src.commands.round_effects import (
    apply_confirmed_items,
    apply_growth_rewards,
    apply_memory_delta,
    apply_puzzle_updates,
    filter_unbacked_confirmed_items,
    store_private_messages,
    update_quick_actions,
)
from src.engine.state_mutation_legality import format_state_mutations_block
from src.llm.world_prompt import (
    format_world_events_block,
    format_world_legality_block,
    format_world_state_block,
    world_projection_scope,
)
from src.commands.state_recap import build_state_change_messages, replay_state_baseline
from src.commands.state_update_applier import StateUpdateApplier, discard_unresolved_player_damage
from src.commands.tag_parser import parse_tag_state
from src.commands.story_output import ensure_story_response, bound_story_response, story_limit
from src.engine.game_instance import GameInstance, restore_players
from src.engine.modules import adventure_runtime_state, progression_state, ruleset_runtime, session_stats
from src.engine.round_snapshots import (
    changed_npc_ids, restore_narrative_state, restore_round_npcs, rewind_narrative_preflight,
)
from src.engine.world_state import ensure_world_state
from src.engine.economy import queue_effect_group, reconcile_rollback_snapshot, reverse_round_economy
from src.imagegen.storyboards import normalize_scene_panels, storyboard_panel_metadata, storyboard_source_revision
from src.knowledge.spoiler_guard import detect_spoiler_leaks
from src.llm.context_builder import lore_char_budget
from src.llm.parser import normalize_tag_protocol, sanitize_narration
from src.llm.turn_policy import discover_provider_capabilities
from src.lorebook.retrieval import LoreRetriever

logger = logging.getLogger("trpg")


class SwipeGenerator:
    """为指定历史轮次重新生成一个候选叙事。"""

    def __init__(
        self,
        llm_client: Any,
        matcher: Any,
        prompt: Any,
        state_applier: StateUpdateApplier,
        load_world_template: Callable[[str, str], dict | None],
        ensure_matcher_for_world: Callable[[str, str], None],
        narrative_max_tokens: int,
        get_instance: Callable[[tuple], GameInstance | None] | None = None,
        save_instance: Callable[[GameInstance], Any] | None = None,
        lore_retriever: Any | None = None,
        progression_resolver: Any | None = None,
        memory_store: Any | None = None,
    ):
        self.llm_client = llm_client
        self.matcher = matcher
        self.lore_retriever = lore_retriever or LoreRetriever(matcher)
        self.prompt = prompt
        self.state_applier = state_applier
        self.load_world_template = load_world_template
        self.ensure_matcher_for_world = ensure_matcher_for_world
        self.narrative_max_tokens = narrative_max_tokens
        self.get_instance = get_instance
        self.save_instance = save_instance
        self._progression = progression_resolver
        self.memory_store = memory_store
        # 生图调度回调（GameHandler 注入）：swipe 叙事带新 SCENE_IMAGE 时重新生成该回合图片
        self._scene_image_hook = None

    def set_scene_image_hook(self, hook) -> None:
        self._scene_image_hook = hook

    async def generate(
        self,
        instance: GameInstance,
        round_num: int,
        *,
        guidance: str = "",
        temp_offset: float = 0.0,
    ) -> str | None:
        """Run the complete historical rewrite under the shared process barrier."""

        if instance._process_lock.locked():
            logger.warning(
                "process_round/swipe 进行中，跳过并发 generate_swipe: %s",
                instance.game_key,
            )
            return None
        async with instance.historical_rewrite() as rewrite_entered:
            if not rewrite_entered:
                return None
            async with instance._process_lock:
                session_stats.require_writable(instance)
                adventure_runtime_state.require_writable(instance)
                module_hooks.preflight(instance, module_hooks.NARRATIVE_VIEW)
                expected_run_id = instance.run_id
                before = type(instance).from_dict(deepcopy(instance.to_dict()))
                before.log = deepcopy(instance.log)
                staged = type(instance).from_dict(deepcopy(instance.to_dict()))
                staged.log = deepcopy(instance.log)
                staged.round_unpriced_purchase_intents = deepcopy(
                    getattr(instance, "round_unpriced_purchase_intents", []) or [],
                )
                pending_memory_delta: dict[str, Any] = {}
                narration, scene_payload = await self._generate_locked(
                    staged, round_num, guidance=guidance, temp_offset=temp_offset,
                    memory_delta_out=pending_memory_delta,
                )
                if narration is None:
                    return None
                if self.get_instance:
                    current = self.get_instance(instance.game_key)
                    if current is not instance or getattr(current, "run_id", None) != expected_run_id:
                        return None
                instance.replace_persisted_state_from(staged)
                try:
                    if self.save_instance is not None:
                        await self.save_instance(instance)
                except Exception:
                    instance.replace_persisted_state_from(before)
                    raise
                if self.memory_store and any(pending_memory_delta.get(k) for k in ("add", "update", "forget")):
                    from types import SimpleNamespace

                    await apply_memory_delta(
                        instance,
                        SimpleNamespace(memory_delta=pending_memory_delta),
                        self.memory_store,
                    )
                if scene_payload and self._scene_image_hook:
                    try:
                        self._scene_image_hook(
                            instance,
                            str(scene_payload.get("prompt") or ""),
                            int(scene_payload.get("round", round_num) or round_num),
                            force=True,
                            panels=scene_payload.get("panels") or [],
                            compressed_count=int(scene_payload.get("compressed_count") or 0),
                        )
                    except Exception:
                        logger.exception("Swipe 场景图调度失败 (round=%d)", round_num)
                return narration

    async def _generate_locked(
        self,
        instance: GameInstance,
        round_num: int,
        *,
        guidance: str = "",
        temp_offset: float = 0.0,
        memory_delta_out: dict[str, Any] | None = None,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """为指定轮生成一个新 swipe（最多 5 个）。"""
        target_entry = None
        target_idx = -1
        for i, entry in enumerate(instance.log):
            if entry.get("round") == round_num:
                target_entry = entry
                target_idx = i
                break
        if not target_entry:
            return None, None
        from src.engine.modules import resource_recovery, skill_growth
        skill_growth.rewind_preflight(instance, round_num)
        resource_recovery.rewind_preflight(instance, round_num)
        rewind_narrative_preflight(instance, target_entry)

        swipes = target_entry.get("swipes", [])
        if len(swipes) >= 5:
            logger.warning("Swipe 已达上限 (5), round=%d", round_num)
            return None, None
        progression.require_writable(instance)
        session_stats.require_writable(instance)
        if not swipes:
            swipes = [target_entry.get("gm_response", "")]
            target_entry["swipes"] = swipes

        progress_snapshot = target_entry.get("pre_adventure_progress")
        snapshot = target_entry.get("pre_state_snapshot", {})
        if ((instance.adventure_binding or {}).get("format") == ADVENTURE_GRAPH_FORMAT_V2
                and (not isinstance(progress_snapshot, dict) or not isinstance(snapshot, dict) or not snapshot)):
            logger.warning("Cannot rewrite v2 adventure without its pre-round snapshots: %s round=%s",
                           instance.game_key, round_num)
            return None, None
        is_latest_log_entry = target_idx == len(instance.log) - 1
        if snapshot:
            # ADR 0003 branch cut: rounds after the rewritten target belong to
            # the discarded branch. Their log entries are dropped together
            # with their economy (reverse_round_economy withdraws every
            # settlement at or after the target round), and the replay
            # continues from the target round itself.
            instance.log = [
                entry for entry in instance.log
                if int(entry.get("round", 0) or 0) <= round_num
            ]
            module_hooks.run(module_hooks.ROUND_REWIND_BEGIN, instance, round_num)
            progression.rewind_for_replay(instance, round_num)
            reverse_round_economy(instance, round_num)
            restore_players(instance, reconcile_rollback_snapshot(instance, snapshot, round_num))
            # Restore T3 (post-planner/post-combat, pre-narration) NPC state so
            # Swipe aligns with pre_state_snapshot, before ROUND_REWIND_RESTORE
            # applies combat-extension source field rollbacks.
            restore_round_npcs(instance, target_entry, swipe=True, branch_cut=not is_latest_log_entry)
            module_hooks.run(
                module_hooks.ROUND_REWIND_RESTORE, instance, target_entry, round_num,
                module_hooks.REWIND_SOURCE_SWIPE,
            )
            # 世界真相同属被丢弃的分支：swipe 切回目标轮时，本轮之后写入的
            # world ops 一起撤销（ADR 0003 整轮语义）。
            world_snapshot = target_entry.get("pre_world_state")
            if isinstance(world_snapshot, dict) and world_snapshot:
                instance.world_state = ensure_world_state(world_snapshot)
            # 叙事记忆同属被改写的分支：先回到本轮之前，再叠加新版本的效果。否则旧版本
            # 的已确认事项和剧情决策会留在原地，和新版本一起进入之后的上下文。
            restore_narrative_state(instance, target_entry.get("pre_narrative_state"))
            logger.info("Swipe: 已恢复 pre-state snapshot (round=%d)", round_num)

        raw_player_actions_text = "; ".join(
            a.get("text", "") for a in target_entry.get("actions", [])
            if a.get("user_id") in instance.players
        )
        actions_text = raw_player_actions_text + format_check_results_constraint(
            instance, list(target_entry.get("check_results") or [])
        )
        if instance.world_id:
            self.ensure_matcher_for_world(instance.world_id, instance.language)
        # 与正常回合同一个 LoreRetriever：swipe 在 staged 克隆上重放同一轮，计时器
        # 语义与正常回合一致（匹配结果随后经 replace_persisted_state_from 写回）。
        action_actor_uids = sorted({
            str(action.get("user_id") or "")
            for action in target_entry.get("actions", [])
            if str(action.get("user_id") or "") in instance.players
        })
        rule_ctx = self.prompt.load_swipe_rule_context(instance, self.load_world_template)
        combat_model_s = rule_ctx.combat_model
        world_data = rule_ctx.world_data
        currency_labels = currency_labels_for_rule(rule_ctx.rule)

        provider_name = self.llm_client.default if getattr(self, "llm_client", None) else ""
        world_lore_budget = int((world_data or {}).get("lorebook_token_budget", 0) or 0)
        lorebook_matches = await self.lore_retriever.retrieve(
            instance, actions_text, action_actor_uids=action_actor_uids,
            overall_budget=lore_char_budget(provider_name, lorebook_budget=world_lore_budget),
        )
        active_sealed_terms = tuple(
            getattr(self.lore_retriever, "last_active_sealed_terms", None)
            or getattr(instance, "_active_spoiler_sealed_terms", ())
            or ()
        )

        gm_prompt = self.prompt.compose_gm_prompt(
            instance, rule_ctx.rule_appendix, world_data=rule_ctx.world_data,
        )
        pending_combat_event_ids = combat_narrative.pending_event_ids(instance)
        pending_combat_events_text = combat_narrative.format_pending_events(instance)
        gm_directives_text, _ = collect_gm_directives_text(instance)
        world_location, world_participants = world_projection_scope(instance, action_actor_uids)
        world_state_text = format_world_state_block(
            instance, viewer_is_gm=True,
            location=world_location, participants=world_participants,
        )
        world_legality_text = format_world_legality_block(instance)
        state_mutations_text = format_state_mutations_block(instance)
        if state_mutations_text:
            world_legality_text = (
                f"{world_legality_text}\n\n{state_mutations_text}"
                if world_legality_text
                else state_mutations_text
            )
        world_events_text = format_world_events_block(instance)

        # 构建上下文（仅使用目标轮之前的日志），不临时改写共享 instance.log。
        context = await self.prompt.build_user_context(
            instance,
            gm_prompt,
            lorebook_matches,
            actions_text,
            provider_name=provider_name,
            world_data=world_data,
            history_override=instance.log[:target_idx],
            perception_actions=target_entry.get("actions", []),
            directives_text=gm_directives_text,
            world_state_text=world_state_text,
            world_legality_text=world_legality_text,
            world_events_text=world_events_text,
            authoritative_events_text=pending_combat_events_text,
            provider_capabilities=discover_provider_capabilities(self.llm_client),
        )

        guidance_clean = str(guidance or "").strip()[:240]
        if guidance_clean:
            context = (
                f"{context}\n\n---\n\n"
                "## One-Shot Narration Style Guidance (This Take Only)\n"
                "Rewrite the narration of this exact outcome with the following style note "
                "without changing any dice rolls, mechanical outcomes, or state changes:\n"
                f"{guidance_clean}"
            )
        clamped_offset = max(0.0, min(0.5, float(temp_offset or 0.0)))
        temperature = min(1.3, 0.9 + clamped_offset)

        response = await self.llm_client.call(
            system_prompt=gm_prompt,
            user_message=context,
            temperature=temperature,
            max_tokens=self.narrative_max_tokens,
        )
        response = await repair_malformed_protocol_response(
            self.llm_client,
            response,
            system_prompt=gm_prompt,
            user_message=context,
            language=instance.language,
            temperature=temperature,
            max_tokens=self.narrative_max_tokens,
        )
        response.content = normalize_tag_protocol(response.content)
        response = await ensure_story_response(
            instance, response, self.llm_client, system_prompt=gm_prompt,
            user_message=context, max_tokens=self.narrative_max_tokens,
            round_number=round_num, revision=len(swipes),
        )

        narration = response.content
        if "---" in response.content:
            narration = response.content.split("---", 1)[0].strip()
        narration = sanitize_narration(narration)
        data = parse_tag_state(response.content, combat_model_s)
        if active_sealed_terms:
            leak_issues = detect_spoiler_leaks(
                _public_output_text(
                    type("_SwipeResp", (), {"narration": narration})(),
                    data,
                ),
                active_sealed_terms,
                allowed_context=raw_player_actions_text,
            )
            if leak_issues:
                repair_note = quality_repair_instruction(instance.language, leak_issues)
                repaired = await self.llm_client.call(
                    system_prompt=gm_prompt,
                    user_message=f"{context}\n\n---\n\n{repair_note}",
                    temperature=max(0.4, temperature - 0.2),
                    max_tokens=self.narrative_max_tokens,
                )
                repaired = await repair_malformed_protocol_response(
                    self.llm_client,
                    repaired,
                    system_prompt=gm_prompt,
                    user_message=context,
                    language=instance.language,
                    temperature=max(0.4, temperature - 0.2),
                    max_tokens=self.narrative_max_tokens,
                )
                repaired.content = normalize_tag_protocol(repaired.content)
                repaired = await ensure_story_response(
                    instance, repaired, self.llm_client, system_prompt=gm_prompt,
                    user_message=context, max_tokens=self.narrative_max_tokens,
                    round_number=round_num, revision=len(swipes),
                )
                response = repaired
                narration = response.content
                if "---" in response.content:
                    narration = response.content.split("---", 1)[0].strip()
                narration = sanitize_narration(narration)
                data = parse_tag_state(response.content, combat_model_s)
        if getattr(response, "story", None):
            bound_story_response(response, data, limit=story_limit(instance.language))
            narration = response.narration
        allowed_uids = allowed_narrative_player_uids(
            instance, actions=target_entry.get("actions") or [],
        )
        discarded_damage = discard_unresolved_player_damage(
            instance,
            data.get("state_update", {}),
            check_results=target_entry.get("check_results") or [],
            allowed_player_uids=allowed_uids,
        )
        if any(item.get("authorized", True) for item in discarded_damage) and data.get("confirmed"):
            logger.warning(
                "Suppressed unverified swipe CONFIRMED items after unresolved damage rejection: game=%s round=%d count=%d",
                instance.game_key,
                round_num,
                len(data.get("confirmed") or []),
            )
            data["confirmed"] = []
        system_changes: list[str] = []
        if should_warn_unbacked_payment(
            narration, data, instance.language,
            currency_labels=currency_labels,
        ):
            system_changes.append(unbacked_payment_notice(instance.language))
        if "unpriced_purchase_intents" in target_entry:
            unpriced_purchase_intents = [
                dict(item)
                for item in (target_entry.get("unpriced_purchase_intents") or [])
                if isinstance(item, dict)
            ]
        elif is_latest_log_entry:
            unpriced_purchase_intents = [
                dict(item)
                for item in (getattr(instance, "round_unpriced_purchase_intents", None) or [])
                if isinstance(item, dict)
            ]
        else:
            unpriced_purchase_intents = []
        protected_purchase_items, protected_ambiguous_payers = (
            round_purchase_grant_protection_snapshot(instance, round_num)
        )
        # Snapshot FREE_GRANT coverage BEFORE filter_unconfirmed_purchase_grants
        # consumes the ephemeral ``free_grants`` list from data["state_update"].
        needs_unpriced_notice = has_unpriced_intent_without_free_grant(
            unpriced_purchase_intents, data,
        )
        dropped_purchase_items = filter_unconfirmed_purchase_grants(
            instance,
            data,
            unpriced_purchase_intents=unpriced_purchase_intents,
            protected_purchase_items=protected_purchase_items,
            protected_ambiguous_payers=protected_ambiguous_payers,
        )
        if needs_unpriced_notice:
            system_changes.append(unpriced_purchase_notice(instance.language))
        elif dropped_purchase_items:
            system_changes.append(unbacked_purchase_notice(instance.language))
        deferred_effects = defer_narrative_effects(
            data, response,
            defer_state_update=True,
        )
        economy_pending = has_economy_proposal(data)
        if economy_pending:
            system_changes.append(pending_decision_notice(instance.language))

        # The detached replay has no live planner state. Only this entry's
        # receipts describe the mutations already present in its snapshot.
        replay_receipts = target_entry.get("planner_item_receipts") if snapshot else None
        module_hooks.record(
            instance, module_hooks.STATE_MUTATIONS,
            deepcopy(replay_receipts) if isinstance(replay_receipts, list) else [],
        )
        public_state_before = replay_state_baseline(instance)
        npcs_before_rewrite = deepcopy(instance.npcs)
        queued_proposals: list[dict[str, Any]] = []
        rejected_state_ops: list[dict[str, Any]] = []
        if data.get("state_update"):
            queued_proposals = self.state_applier.apply_state_update(
                instance,
                data.get("state_update", {}),
                allowed_player_uids=allowed_uids,
                rejected_ops_out=rejected_state_ops,
            )
        if deferred_effects:
            deferred_effects["allowed_player_uids"] = (
                sorted(allowed_uids) if allowed_uids is not None else None
            )
            if deferred_effects.get("discoveries"):
                deferred_effects["discovery_context"] = {
                    "narration": str(narration or ""),
                    "actions": deepcopy(target_entry.get("actions") or []),
                    "public_state_before": deepcopy(public_state_before),
                    "replay_checks": deepcopy(list(target_entry.get("check_results") or [])),
                    "round_number": int(round_num),
                }
            queue_effect_group(instance, queued_proposals, deferred_effects)
        # 旧版本的叙事效果已随上面的回退撤销；新版本的 CONFIRMED / PUZZLE 与正常回合
        # 一样在这里落地（此前 swipe 从不应用它们，只是一直继承旧版本的）。
        filter_unbacked_confirmed_items(
            instance,
            data,
            public_state_before=public_state_before,
            rejected_ops=rejected_state_ops,
            allowed_player_uids=allowed_uids,
            actions=target_entry.get("actions") or [],
        )
        apply_confirmed_items(instance, data)
        apply_puzzle_updates(instance, data)
        from src.commands.investigation_round import settle_discoveries

        settle_discoveries(instance, data, narration, target_entry.get("actions") or [],
                           public_state_before, allowed_uids, deferred=bool(deferred_effects),
                           opening=round_num == 0, replay_checks=list(target_entry.get("check_results") or []),
                           round_number=int(round_num))
        # Re-apply generic XP-level growth for this rewritten non-opening round
        # only when pre_state_snapshot actually restored XP (legacy saves
        # without xp snapshots must not double-grant) and the run is not bound
        # to an authoritative ruleset runtime (e.g. D&D 2024). Note: deferred
        # economy rounds already moved bonus XP out of data["xp_rewards"], so
        # base +10 XP still applies immediately just like a normal round.
        growth_system = rule_ctx.rule.growth_system if rule_ctx.rule else "xp_level"
        if snapshot and round_num > 0 and growth_system == "skill_improvement":
            module_hooks.run(module_hooks.SETTLED_SKILL_USE, instance, rule_ctx.rule,
                             list(target_entry.get("check_results") or []))
        is_authoritative_ruleset = bool(ruleset_runtime.bound_runtime_id(instance)) or (
            bool(rule_ctx.rule)
            and isinstance(getattr(rule_ctx.rule, "template", None), dict)
            and rule_ctx.rule.template.get("ruleset_level") == "authoritative"
        )
        snapshot_restored_xp = isinstance(snapshot, dict) and any(
            isinstance(entry_snap, dict) and "xp" in entry_snap
            for uid, entry_snap in snapshot.items()
            if uid in instance.players
        )
        if (
            self._progression is not None
            and not is_authoritative_ruleset
            and snapshot_restored_xp
            and growth_system == "xp_level"
            and int(round_num) > 0
            and bool(action_actor_uids)
        ):
            system_changes.extend(
                apply_growth_rewards(
                    instance,
                    data,
                    response,
                    rule_ctx.rule,
                    self._progression,
                    runtime=None,
                )
            )
        plot_update = data.get("plot_update")
        if isinstance(plot_update, dict) and "adventure_completion" in plot_update:
            plot_update = dict(plot_update)
            plot_update.pop("adventure_completion", None)
        if plot_update and instance.plot_tracker:
            try:
                instance.plot_tracker.apply_update(
                    plot_update, progression_state.round_value(instance))
            except Exception:
                logger.exception("Swipe 剧情更新异常，已跳过 (round=%d)", round_num)
        response.info_asymmetry = dict(data.get("info_asymmetry") or {})
        response.memory_delta = dict(data.get("memory_delta") or {})
        if data.get("quick_actions"):
            update_quick_actions(instance, data)
        if response.info_asymmetry:
            store_private_messages(instance, response)
        if memory_delta_out is not None and any(
            response.memory_delta.get(k) for k in ("add", "update", "forget")
        ):
            memory_delta_out.clear()
            memory_delta_out.update(deepcopy(response.memory_delta))

        # Keep planner ownership, replace only the discarded narration's writes.
        # Do not claim unrelated NPCs already present when the rewrite began.
        initial = target_entry.get("pre_npcs")
        planned = target_entry.get("pre_state_npcs")
        if snapshot and isinstance(initial, dict) and isinstance(planned, dict):
            target_entry["changed_npc_ids"] = sorted(
                changed_npc_ids(initial, planned) | changed_npc_ids(npcs_before_rewrite, instance.npcs)
            )
        await instance.finish_judgment_with_swipe(
            narration, round_num,
            state_changes=build_state_change_messages(instance, public_state_before, data) + system_changes,
            story=getattr(response, "story", None),
            adventure_completion_candidate=(
                data.get("plot_update", {}).get("adventure_completion")
                if isinstance(data.get("plot_update"), dict) else None
            ),
        )
        combat_narrative.consume_pending_events(
            instance, pending_combat_event_ids,
        )
        scene_payload = None
        swipe_prompt = str(data.get("scene_image_prompt") or "").strip()
        swipe_panels = data.get("scene_panels")
        normalized_panels, compressed_count = normalize_scene_panels(
            swipe_panels, merge_same_location=False,
        )
        # A swipe is a new public-story revision. Keep its storyboard draft
        # beside the narration (never derive it later from an old image).
        original_panels = deepcopy(target_entry.get("scene_panels") or [])
        original_prompt = str(target_entry.get("scene_image_prompt") or "")
        target_entry["scene_panels"] = normalized_panels
        target_entry["scene_image_prompt"] = swipe_prompt[:300]
        target_entry["scene_panel_meta"] = storyboard_panel_metadata(
            normalized_panels,
            narration=str(target_entry.get("gm_response") or ""),
            actions=target_entry.get("actions") or [],
            current_scene=str(module_hooks.narrative_view(instance)["scene"] or ""),
            source_revision=storyboard_source_revision(target_entry),
        )
        prompt_history = target_entry.setdefault("swipe_scene_image_prompts", [])
        if not isinstance(prompt_history, list):
            prompt_history = []
            target_entry["swipe_scene_image_prompts"] = prompt_history
        while len(prompt_history) < len(target_entry.get("swipes", [])) - 1:
            prompt_history.append(original_prompt if not prompt_history else "")
        prompt_history.append(swipe_prompt[:300])
        swipe_panel_history = target_entry.setdefault("swipe_scene_panels", [])
        if not isinstance(swipe_panel_history, list):
            swipe_panel_history = []
            target_entry["swipe_scene_panels"] = swipe_panel_history
        # The first item corresponds to the original swipe; subsequent items
        # follow the same order as the public ``swipes`` text list.
        while len(swipe_panel_history) < len(target_entry.get("swipes", [])) - 1:
            swipe_panel_history.append(deepcopy(original_panels) if not swipe_panel_history else [])
        swipe_panel_history.append(deepcopy(normalized_panels))
        if not normalized_panels:
            target_entry.pop("scene_panel_meta", None)
        if swipe_prompt or normalized_panels:
            scene_payload = {
                "prompt": swipe_prompt,
                "round": round_num,
                "panels": normalized_panels,
                "compressed_count": compressed_count,
            }
        logger.info("Swipe 生成: round=%d swipe=%d/%d", round_num,
                    len(swipes) + 1, len(swipes) + 1)
        return narration, scene_payload

    async def continue_narration(self, instance: GameInstance, round_num: int) -> str | None:
        """Extend the latest GM narration in place without advancing round, checks, or state."""
        if instance._process_lock.locked():
            return None
        async with instance._process_lock:
            if not instance.log:
                return None
            target_entry = None
            for entry in reversed(instance.log):
                if int(entry.get("round", 0) or 0) == int(round_num):
                    target_entry = entry
                    break
            if target_entry is None or target_entry is not instance.log[-1]:
                return None
            existing = str(target_entry.get("gm_response") or "").strip()
            if not existing:
                return None
            rule_ctx = self.prompt.load_swipe_rule_context(instance, self.load_world_template)
            gm_prompt = self.prompt.compose_gm_prompt(
                instance, rule_ctx.rule_appendix, world_data=rule_ctx.world_data,
            )
            prompt_user = (
                "Continue the following GM narration seamlessly from where it stopped. "
                "Write only the continuation prose (1-2 concise paragraphs). "
                "Do not repeat earlier sentences, do not advance to a new turn, "
                "do not ask for new dice rolls, and do not output state tags.\n\n"
                f"{existing}"
            )
            response = await self.llm_client.call(
                system_prompt=gm_prompt,
                user_message=prompt_user,
                temperature=0.85,
                max_tokens=max(240, min(600, int(self.narrative_max_tokens or 600))),
            )
            addition = str(getattr(response, "content", "") or "")
            if "---" in addition:
                addition = addition.split("---", 1)[0]
            addition = sanitize_narration(addition).strip()
            if not addition:
                return existing
            merged = f"{existing}\n\n{addition}"
            target_entry["gm_response"] = merged
            target_entry.pop("story", None)
            swipes = target_entry.get("swipes")
            cur_idx = int(target_entry.get("current_swipe") or 0)
            if isinstance(swipes, list) and swipes:
                if 0 <= cur_idx < len(swipes):
                    swipes[cur_idx] = merged
            swipe_stories = target_entry.get("swipe_stories")
            if isinstance(swipe_stories, list) and 0 <= cur_idx < len(swipe_stories):
                swipe_stories[cur_idx] = None
            from src.engine.modules import session_stats
            if isinstance(getattr(instance, "modules", None), dict):
                session_stats.touch(instance)
            if self.save_instance is not None:
                await self.save_instance(instance)
            return merged

    async def edit_narration(self, instance: GameInstance, round_num: int, text: str) -> str | None:
        """Edit the GM narration text for a round without altering rolls or authoritative state."""
        cleaned = str(text or "").strip()
        if not cleaned or instance._process_lock.locked():
            return None
        async with instance._process_lock:
            target_entry = None
            for entry in reversed(instance.log):
                if int(entry.get("round", 0) or 0) == int(round_num):
                    target_entry = entry
                    break
            if target_entry is None:
                return None
            cleaned = sanitize_narration(cleaned)
            target_entry["gm_response"] = cleaned
            target_entry.pop("story", None)
            swipes = target_entry.get("swipes")
            cur_idx = int(target_entry.get("current_swipe") or 0)
            if isinstance(swipes, list) and swipes:
                if 0 <= cur_idx < len(swipes):
                    swipes[cur_idx] = cleaned
            swipe_stories = target_entry.get("swipe_stories")
            if isinstance(swipe_stories, list) and 0 <= cur_idx < len(swipe_stories):
                swipe_stories[cur_idx] = None
            from src.engine.modules import session_stats
            if isinstance(getattr(instance, "modules", None), dict):
                session_stats.touch(instance)
            if self.save_instance is not None:
                await self.save_instance(instance)
            return cleaned

    async def draft_party_backstory(self, instance: GameInstance, current: str = "") -> str:
        """Synthesize a concise shared party backstory draft from existing characters (not persisted)."""
        lines: list[str] = []
        for player in (instance.players or {}).values():
            if isinstance(player, dict):
                name = str(player.get("character_name") or "").strip()
                sheet = player.get("character_sheet") or {}
            else:
                name = str(getattr(player, "character_name", "") or "").strip()
                sheet = getattr(player, "character_sheet", None) or {}
            if not isinstance(sheet, dict):
                sheet = {}
            bg = str(sheet.get("background") or sheet.get("backstory") or sheet.get("bio") or "").strip()
            role = " / ".join(
                str(sheet.get(k) or "").strip()
                for k in ("race", "class", "occupation")
                if str(sheet.get(k) or "").strip()
            )
            if name:
                lines.append(f"- {name}" + (f" ({role})" if role else "") + (f": {bg[:240]}" if bg else ""))
        if not lines:
            return str(current or "").strip()
        lang_hint = "Write in Simplified Chinese." if str(instance.language or "").startswith("zh") else f"Write in language: {instance.language or 'en'}."
        prompt = (
            f"Draft a concise shared party backstory (2-4 sentences, <= 220 words) explaining how these "
            f"characters met and why they travel together. {lang_hint} Return only the draft text.\n\n"
            + "\n".join(lines)
        )
        if str(current or "").strip():
            prompt += f"\n\nExisting notes to incorporate:\n{str(current).strip()[:300]}"
        response = await self.llm_client.call(
            system_prompt="You are a concise tabletop RPG co-writer.",
            user_message=prompt,
            temperature=0.8,
            max_tokens=400,
        )
        return sanitize_narration(str(getattr(response, "content", "") or "")).strip()[:800]
