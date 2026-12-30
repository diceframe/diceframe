"""游戏开始、恢复、重置与重开流程。"""

from __future__ import annotations

from src.engine.modules import economy_state
from src.engine.modules import game_config

import asyncio
import logging
import copy
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from src.commands.protocol_repair import repair_malformed_protocol_response
from src.commands.economy_effects import (
    currency_labels_for_rule,
    defer_narrative_effects,
    has_economy_proposal,
    pending_decision_notice,
    should_warn_unbacked_payment,
    unbacked_purchase_notice,
    unbacked_payment_notice,
)
from src.engine.economy import filter_unconfirmed_purchase_grants
from src.commands.state_update_applier import StateUpdateApplier
from src.commands.tag_parser import (
    parse_tag_state,
)
from src.commands.tag_json import extract_narration_from_response
from src.commands.tag_summary import summarize_tags
from src.engine import progression, module_hooks
from src.engine.character_utils import reset_character_for_restart
from src.engine.economy import queue_effect_group
from src.engine.game_instance import GameInstance, GameRegistry, GameState
from src.engine.language import localized_text, normalize_language

from src.engine.narrative_perspective import narrative_perspective_instruction
from src.gameplays.builtin import DEFAULT_GAMEPLAYS
from src.llm.parser import normalize_tag_protocol, sanitize_narration
from src.rulesets.contracts import (
    LiveAdvancementPolicyRuntime,
    NarrativeProfileRuntime,
    RunLifecycleRuntime,
)

logger = logging.getLogger("trpg")

#: Characters one seat's narrator excerpt may add to the opening prompt.  The
#: ruleset already bounds the excerpt (see ``NarrativeProfileRuntime``); this
#: second bound keeps a full party's worth of biographies small, because the
#: opening prompt is not the place to spend the whole context budget.
NARRATIVE_LINE_CHARS = 240


class RunInitializationError(RuntimeError):
    """Initializing the new-run candidate failed (adventure or ruleset step).

    Raised before the registry swap, so the previous run is still current and
    untouched.  ``code`` is the stable application error code to report.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class GameLifecycle:
    """负责游戏生命周期操作，避免 GameHandler 承担所有流程细节。"""

    def __init__(
        self,
        registry: GameRegistry,
        llm_client: Any,
        prompt: Any,
        state_applier: StateUpdateApplier,
        ensure_matcher_for_world: Callable[[str, str], None],
        create_game: Callable[..., Awaitable[GameInstance]],
        load_world_template: Callable[[str, str], dict | None],
        narrative_max_tokens: int,
        brief_max_tokens: int,
        memory_store: Any | None = None,
    ):
        self.registry = registry
        self.llm_client = llm_client
        self.prompt = prompt
        self.state_applier = state_applier
        self.ensure_matcher_for_world = ensure_matcher_for_world
        self.create_game = create_game
        self.load_world_template = load_world_template
        self.narrative_max_tokens = narrative_max_tokens
        self.brief_max_tokens = brief_max_tokens
        self.memory_store = memory_store
        self._run_transition_locks: dict[tuple[str, ...], asyncio.Lock] = {}
        # Optional application seam (Adventure v2 progress + world seed). It is
        # injected by the composition root because adventure resolution lives
        # above this command layer; ``None`` keeps v1 / unbound behaviour.
        self._initialize_adventure_run: Callable[[GameInstance], Any] | None = None

    def set_adventure_run_initializer(
        self, callback: Callable[[GameInstance], Any] | None,
    ) -> None:
        """Attach the same Adventure v2 run initializer that game creation uses."""

        self._initialize_adventure_run = callback

    async def _clear_session_memory(self, instance: GameInstance) -> None:
        """Compatibility hook; run namespaces now provide memory isolation.

        Physical deletion is intentionally not part of the transition commit:
        a cleanup failure must not expose an earlier run or leave a half-reset
        aggregate. Old namespaces can be collected independently.
        """
        clear = getattr(self.memory_store, "clear_game", None)
        if not callable(clear):
            return
        try:
            namespaces = {instance.memory_namespace, str(instance.game_key)}
            for namespace in namespaces:
                result = clear(namespace)
                if hasattr(result, "__await__"):
                    await result
        except Exception:
            # Isolation is already guaranteed by the new namespace. Cleanup is
            # storage hygiene and may be retried without rolling back the run.
            logger.warning(
                "旧 run 记忆清理失败，已保持命名空间隔离: game=%s run=%s",
                instance.game_key,
                instance.run_id,
                exc_info=True,
            )

    async def _new_run_candidate(
        self,
        source: GameInstance,
        *,
        preserve_players: bool,
    ) -> GameInstance:
        from src.engine.modules import adventure_runtime_state, content_binding, progression_state, ruleset_runtime

        ruleset_runtime.require_writable(source)
        adventure_runtime_state.require_writable(source)
        content_binding.require_writable(source)
        game_config.require_writable(source)
        economy_state.require_writable(source)
        module_hooks.run(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, source)
        # Read only after the slot preflight above.
        source_play_mode = adventure_runtime_state.play_mode(source)
        # Read the source run's content identity before creating anything, so
        # an unreadable slot cannot leave a half-built candidate.
        source_world_ref = content_binding.world_ref(source)
        source_book_refs = content_binding.book_refs(source)
        try:
            source_advancement = self._live_advancement_policy(source)
        except Exception as exc:
            raise RunInitializationError(
                "RULESET_RUNTIME_INIT_FAILED", str(exc),
            ) from exc
        candidate = await self.create_game(
            source.game_key,
            world_id=source.world_id,
            world_name=source.world_name,
            group_name=source.group_name,
            seed_code=game_config.seed_code(source),
            rule_id=source.rule_id,
            difficulty=game_config.difficulty(source),
            language=normalize_language(source.language),
            fresh_instance=True,
        )
        ruleset_runtime.require_writable(candidate)
        adventure_runtime_state.require_writable(candidate)
        candidate.configure_session(
            solo_mode=game_config.solo_mode(source),
            entry_point=game_config.entry_point(source),
            gm_uid=source.gm_uid,
            economy_reward_policy=dict(economy_state.reward_policy(source) or {}),
        )
        source_currency_system = game_config.currency_system(source)
        if source_currency_system is not None:
            game_config.replace_currency_context(
                candidate,
                game_config.currency_label(source),
                source_currency_system,
            )
        else:
            # A legacy save has no game-scoped currency snapshot. Keep its
            # historical rule fallback instead of adopting a later world edit
            # during restart.
            game_config.clear_currency_context(candidate)
        # Perspective, GM style, luck timeout and dice reveal mode; the old
        # field-by-field copy dropped dice_reveal_mode.
        from src.engine.modules import room_access

        room_access.replace_max_players(candidate, room_access.max_players(source))
        room_access.replace_player_access_open(candidate, room_access.player_access_open(source))
        room_access.replace_bot_bind_token(candidate, room_access.bot_bind_token(source))
        room_access.copy_room_password(candidate, source)
        ruleset_runtime.copy_binding_for_new_run(candidate, source)
        candidate.adventure_binding = copy.deepcopy(source.adventure_binding)
        # A new run of the same game keeps its identity: play mode and the
        # source-aware World/Book refs selected at creation.  Lorebook binding
        # rows are game-scoped (same game_key), so the refs stay valid.
        adventure_runtime_state.replace_play_mode(candidate, source_play_mode)
        # The gameplay package owns the progression contract, as at creation:
        # a GAL run restarted keeps scene progression and its ending freeze.
        gameplay = DEFAULT_GAMEPLAYS.get(source_play_mode)
        progression_state.set_mode(
            candidate,
            gameplay.progression_mode if gameplay is not None else progression_state.NARRATIVE_ROUND,
        )
        content_binding.require_writable(candidate)
        if source_world_ref:
            content_binding.set_world_ref(candidate, source_world_ref)
        for ref in source_book_refs:
            content_binding.add_book_ref(candidate, ref)
        # Run module hooks after ruleset/adventure/content bindings are copied so
        # hooks such as content_pack_lock inspect the complete candidate domain.
        module_hooks.run(module_hooks.INSTANCE_NEW_RUN, candidate, source)
        if preserve_players:
            players = copy.deepcopy(source.players)
            for pdata in players.values():
                pdata["character_sheet"] = reset_character_for_restart(
                    pdata.get("character_sheet", {})
                )
            candidate.replace_players(players)
            # Same seats, same share links: carry their credentials over.
            room_access.copy_seat_credentials(candidate, source)
        # Same step as game creation: v2 progress + atomic world seed on the
        # unpublished candidate.  It runs before the ruleset projection so an
        # unresolvable adventure is reported as such.  Any failure here aborts
        # before the registry swap: the previous run stays current, untouched.
        if self._initialize_adventure_run is not None:
            try:
                self._initialize_adventure_run(candidate)
            except Exception as exc:
                raise RunInitializationError(
                    "ADVENTURE_RUNTIME_INIT_FAILED", str(exc),
                ) from exc
        try:
            self._initialize_ruleset_run(
                candidate,
                preserve_characters=preserve_players,
            )
            # Initializing the run rebuilds the ruleset state, which is where
            # the live advancement policy lives; put the table's choice back.
            self._restore_live_advancement_policy(candidate, source_advancement)
        except Exception as exc:
            raise RunInitializationError(
                "RULESET_RUNTIME_INIT_FAILED", str(exc),
            ) from exc
        return candidate

    def _narrative_profile_runtime(self, instance: GameInstance):
        """The bound ruleset's narrator-profile hook, when it declares one."""

        accessor = getattr(self.prompt, "runtime", None)
        if not callable(accessor):
            return None
        runtime = accessor(instance)
        return runtime if isinstance(runtime, NarrativeProfileRuntime) else None

    def _opening_player_lines(self, instance: GameInstance) -> str:
        """The party block of the opening prompt, one line per seat.

        The bound ruleset contributes the authored narrative excerpt (bounded), so
        the opening scene can use the character the player actually wrote instead
        of only race / class / background name.
        """

        narrative_runtime = self._narrative_profile_runtime(instance)
        lines: list[str] = []
        for pdata in instance.players.values():
            cs = pdata.get("character_sheet", {})
            line = (
                f"- {pdata.get('character_name', '冒险者')}："
                f"{cs.get('race', '人类')} {cs.get('class', '冒险者')}"
                f"；背景：{cs.get('background', '') or '未填写'}"
            )
            narrative = self._narrative_profile_line(narrative_runtime, cs)
            if narrative:
                line += f"；人物资料：{narrative}"
            lines.append(line)
        return "\n".join(lines) if lines else "尚未创建角色"

    @staticmethod
    def _narrative_profile_line(runtime: Any, character_sheet: dict) -> str:
        """One small "key=value" excerpt for the opening narration prompt.

        The ruleset decides which profile fields are narrator material and bounds
        them; this side only keeps the whole excerpt small enough that a long
        biography cannot crowd out the rest of the opening prompt.
        """

        if runtime is None or not isinstance(character_sheet, dict):
            return ""
        try:
            excerpt = runtime.character_narrative_profile(character_sheet)
        except Exception:
            # The excerpt is presentation only: never block opening a game.
            logger.warning("读取角色人物资料失败，已跳过", exc_info=True)
            return ""
        if not isinstance(excerpt, dict):
            return ""
        parts = [
            f"{key}={value}" for key, value in excerpt.items()
            if isinstance(value, str) and value.strip()
        ]
        return "；".join(parts)[:NARRATIVE_LINE_CHARS].strip()

    def _bound_ruleset_runtime(self, instance: GameInstance) -> Any:
        """The runtime this save is bound to, or ``None`` (legacy / unregistered)."""
        from src.engine.modules import ruleset_runtime

        binding = dict(ruleset_runtime.binding(instance) or {})
        runtime_id = str(binding.get("id") or "")
        ruleset_registry = getattr(getattr(self, "prompt", None), "ruleset_registry", None)
        if not runtime_id or runtime_id == "core:legacy" or ruleset_registry is None:
            return None
        return ruleset_registry.get(
            runtime_id,
            minimum_version=int(binding.get("version", 1) or 1),
        )

    def _live_advancement_policy(self, instance: GameInstance) -> dict[str, str] | None:
        """The ruleset-owned advancement policy of ``instance``; ``None`` if it has none."""
        runtime = self._bound_ruleset_runtime(instance)
        if not isinstance(runtime, LiveAdvancementPolicyRuntime):
            return None
        policy = runtime.live_advancement_policy(instance)
        return {"mode": policy["mode"], "authority": policy["authority"]}

    def _restore_live_advancement_policy(
        self, candidate: GameInstance, policy: dict[str, str] | None,
    ) -> None:
        if policy is None:
            return
        runtime = self._bound_ruleset_runtime(candidate)
        if isinstance(runtime, LiveAdvancementPolicyRuntime):
            runtime.configure_live_advancement(
                candidate, policy["mode"], policy["authority"],
            )

    def _initialize_ruleset_run(
        self,
        candidate: GameInstance,
        *,
        preserve_characters: bool,
    ) -> None:
        runtime = self._bound_ruleset_runtime(candidate)
        if isinstance(runtime, RunLifecycleRuntime):
            runtime.initialize_new_run(
                candidate,
                preserve_characters=preserve_characters,
            )

    async def start_game(
        self,
        instance: GameInstance,
        *,
        publish: bool = True,
        persist: bool = True,
    ) -> str:
        async with instance.authoritative_write() as entered:
            if not entered:
                raise ValueError('this run is read-only')
            return await self._start_game(instance, publish=publish, persist=persist)

    async def _start_game(
        self,
        instance: GameInstance,
        *,
        publish: bool = True,
        persist: bool = True,
    ) -> str:
        """激活游戏，生成开场叙事，进入第一轮。"""
        from src.engine.modules import checks, round_safety, session_stats

        progression.require_writable(instance)
        session_stats.require_writable(instance)
        checks.require_writable(instance)
        round_safety.require_writable(instance)
        module_hooks.preflight(instance, module_hooks.NARRATIVE_VIEW)
        await instance.activate()
        await instance.start_round()
        if publish:
            self.registry.register(instance)

        if instance.world_id:
            self.ensure_matcher_for_world(instance.world_id, instance.language)

        rule_ctx = self.prompt.load_rule_context(instance, self.load_world_template)
        gm_prompt = self.prompt.compose_gm_prompt(
            instance, rule_ctx.rule_appendix, world_data=rule_ctx.world_data,
        )
        world_data = rule_ctx.world_data or {}
        currency_labels = currency_labels_for_rule(rule_ctx.rule)
        world_description = world_data.get("description", "")
        world_setting = world_data.get("world_setting", "")
        starter_scene = world_data.get("starter_scene", "")
        sandbox_world = bool(world_data.get("sandbox"))
        players_text = self._opening_player_lines(instance)
        if sandbox_world:
            opening_instruction = localized_text(
                instance.language,
                {
                    "en": (
                        "This is an intentionally blank freeform sandbox with no preset canon, era, "
                        "location, factions, or NPCs. Use only the player character names and backgrounds "
                        "to establish a minimal opening situation, and leave room for the players to define "
                        "the world through play. Do not assume a tavern, medieval fantasy, or any other genre "
                        "unless a character concept establishes it.\n\n"
                        "Write a concise 100-150 word opening that offers an immediate choice."
                    ),
                    "zh-CN": (
                        "这是一个有意保持空白的自由沙盒，没有预设时代、地点、阵营、NPC 或固定世界观。"
                        "只根据玩家已经填写的角色姓名与背景建立最少的开场事实，并允许玩家在行动中继续定义世界。"
                        "除非角色设定明确提到，否则不得默认套用酒馆、中世纪奇幻或其他固定题材。"
                        "\n\n请用 100 至 150 字给出一个简洁、可立即行动的开场。"
                    ),
                    "ja": (
                        "これは意図的に空白のフリーフォームサンドボックスで、事前設定された世界観・時代・"
                        "場所・派閥・NPC はない。プレイヤーが入力したキャラクター名と背景だけを使って、"
                        "最小限のオープニング状況を構築し、プレイを通じて世界を定義していく余地を残すこと。"
                        "キャラクターコンセプトで明示されない限り、酒場や中世ファンタジーなどのジャンルを"
                        "勝手に想定しない。\n\n簡潔な 100〜150 字の、すぐ行動できるオープニングを書くこと。"
                    ),
                    "de": (
                        "Dies ist eine bewusst leere Freiform-Sandbox ohne vorgegebenen Kanon, Zeitalter, "
                        "Ort, Fraktionen oder NPCs. Nutze nur die Namen und Hintergründe der Spielfiguren, "
                        "um eine minimale Ausgangssituation zu etablieren, und lass Raum für die Spieler, "
                        "die Welt durch ihr Spiel selbst zu definieren. Nimm keine Taverne, mittelalterliche "
                        "Fantasy oder ein anderes Genre an, sofern ein Charakterkonzept es nicht ausdrücklich vorgibt.\n\n"
                        "Schreibe eine knappe Eröffnung von 100-150 Wörtern, die eine unmittelbare Wahl bietet."
                    ),
                },
            )
        else:
            opening_instruction = localized_text(
                instance.language,
                {
                    "en": (
                        "The game has just started. As GM, strictly follow the world setting, era, "
                        "location, and genre above. Describe the opening scene, introduce the "
                        "current environment, and make clear where the player characters are. "
                        "Do not switch to another genre, city, or era without cause.\n\n"
                        "Write about 120-180 English words for the opening scene and naturally "
                        "mention the player character names."
                    ),
                    "zh-CN": (
                        "游戏刚刚开始，请作为 GM 严格沿用上面的世界设定、时代、地点和题材，"
                        "描述开场场景，介绍当前环境和玩家所在的位置。不得无端切换到其他题材、城市或时代。"
                        "\n\n请用 150 字左右描述开场场景，并自然点出玩家角色名。"
                    ),
                    "ja": (
                        "ゲームは始まったばかり。GM として上記の世界設定・時代・場所・ジャンルを厳密に守り、"
                        "オープニングシーンを描写し、現在の環境を紹介し、プレイヤーキャラクターの位置を明確にすること。"
                        "理由なく別のジャンル・都市・時代に切り替えてはならない。\n\n"
                        "120〜180 語程度のオープニングシーンを書き、プレイヤーキャラクター名を自然に言及すること。"
                    ),
                    "de": (
                        "Das Spiel hat gerade erst begonnen. Halte dich als GM strikt an die obige "
                        "Weltbeschreibung, Zeitalter, Ort und Genre. Beschreibe die Eröffnungsszene, "
                        "stelle die aktuelle Umgebung vor und mache klar, wo sich die Spielfiguren befinden. "
                        "Wechsle nicht ohne Grund zu einem anderen Genre, einer anderen Stadt oder Zeit.\n\n"
                        "Schreibe etwa 120-180 Wörter für die Eröffnungsszene und erwähne die Namen der "
                        "Spielfiguren auf natürliche Weise."
                    ),
                },
            )
        opening_instruction += "\n\n" + narrative_perspective_instruction(
            instance, instance.language,
        )
        _welcome_label_sets = {
            "en": {
                "world": "[Current World]", "name": "Name", "summary": "Summary",
                "setting": "World setting", "starter": "Starter scene", "none": "none",
                "players": "[Player Characters]", "opening": "[Opening Scene]",
            },
            "zh-CN": {
                "world": "【当前世界】", "name": "名称", "summary": "简介",
                "setting": "世界设定", "starter": "模板开场", "none": "无",
                "players": "【玩家角色】", "opening": "【开场场景】",
            },
            "ja": {
                "world": "【現在の世界】", "name": "名称", "summary": "概要",
                "setting": "世界設定", "starter": "テンプレート開幕", "none": "なし",
                "players": "【プレイヤーキャラクター】", "opening": "【オープニングシーン】",
            },
            "de": {
                "world": "[Aktuelle Welt]", "name": "Name", "summary": "Zusammenfassung",
                "setting": "Weltbeschreibung", "starter": "Vorlagen-Eröffnung", "none": "keine",
                "players": "[Spielfiguren]", "opening": "[Eröffnungsszene]",
            },
        }
        welcome_labels = _welcome_label_sets.get(
            normalize_language(instance.language), _welcome_label_sets["zh-CN"],
        )
        none_label = welcome_labels["none"]
        welcome_context = (
            f"{gm_prompt}\n\n"
            f"{welcome_labels['world']}\n"
            f"{welcome_labels['name']}：{instance.world_name}\n"
            f"{welcome_labels['summary']}：{world_description or none_label}\n"
            f"{welcome_labels['setting']}：{world_setting or none_label}\n"
            f"{welcome_labels['starter']}：{starter_scene or none_label}\n\n"
            f"{welcome_labels['players']}\n{players_text}\n\n"
            f"{welcome_labels['opening']}\n"
            f"{opening_instruction}"
        )

        scene_context = self.prompt.scene_context_text(instance)
        if scene_context:
            welcome_context = scene_context + "\n\n---\n\n" + welcome_context

        response = None
        opening_story = None
        try:
            response = await self.llm_client.call(
                system_prompt=gm_prompt,
                user_message=welcome_context,
                temperature=0.8,
                max_tokens=self.narrative_max_tokens,
            )
            response = await repair_malformed_protocol_response(
                self.llm_client,
                response,
                system_prompt=gm_prompt,
                user_message=welcome_context,
                language=instance.language,
                temperature=0.8,
                max_tokens=self.narrative_max_tokens,
            )
            response.content = normalize_tag_protocol(response.content)
            from src.commands.story_output import ensure_story_response, bound_story_response, story_limit
            response = await ensure_story_response(
                instance, response, self.llm_client, system_prompt=gm_prompt,
                user_message=welcome_context, max_tokens=self.narrative_max_tokens, round_number=0,
            )
            narration = extract_narration_from_response(response)
            if "---" in response.content:
                narration = response.content.split("---", 1)[0].strip()
            narration = sanitize_narration(narration)
            # 开场标签同样需要落地到 instance：NPC 登记、场景、首次战利品等。
            start_data = parse_tag_state(response.content, rule_ctx.combat_model)
            if getattr(response, "story", None):
                bound_story_response(response, start_data, limit=story_limit(instance.language))
                opening_story = response.story
                narration = response.narration
        except Exception:
            logger.exception("开场叙事生成失败，已保存可继续的兜底开场")
            narration = localized_text(
                instance.language,
                {
                    "en": (
                        f"{instance.world_name} is ready. The opening narration could not be "
                        "generated, but your game and characters have been saved. Configure or "
                        "retry the model service, then continue when you are ready."
                    ),
                    "zh-CN": (
                        f"《{instance.world_name}》已经创建，角色与存档均已保存。"
                        "本次开场叙事生成失败；请检查模型服务后继续游戏或重试。"
                    ),
                    "ja": (
                        f"『{instance.world_name}』を作成し、キャラクターとセーブを保存しました。"
                        "オープニング生成に失敗したため、モデル設定を確認してから続行または再試行してください。"
                    ),
                    "de": (
                        f"{instance.world_name} ist bereit. Die Eröffnungserzählung konnte nicht "
                        "generiert werden, aber dein Spiel und deine Charaktere wurden gespeichert. "
                        "Konfiguriere den Modelldienst oder versuche es erneut und fahre dann fort."
                    ),
                },
            )
            start_data = {}
        system_changes: list[str] = []
        economy_pending = bool(response is not None and has_economy_proposal(start_data))
        if should_warn_unbacked_payment(
            narration, start_data, instance.language,
            currency_labels=currency_labels,
        ):
            system_changes.append(unbacked_payment_notice(instance.language))
        dropped_purchase_items = filter_unconfirmed_purchase_grants(instance, start_data)
        if dropped_purchase_items:
            system_changes.append(unbacked_purchase_notice(instance.language))
        deferred_effects = (
            defer_narrative_effects(start_data, response)
            if response is not None else {}
        )
        if economy_pending:
            system_changes.append(pending_decision_notice(instance.language))
        queued_proposals: list[dict[str, Any]] = []
        if start_data.get("state_update"):
            queued_proposals = self.state_applier.apply_state_update(
                instance, start_data["state_update"],
            )
        if deferred_effects:
            deferred_effects["allowed_player_uids"] = None
            queue_effect_group(instance, queued_proposals, deferred_effects)
        # A freshly created run has no tracker yet (it is lazily built for the
        # first round); create it now so the opening plot_update is not lost.
        instance.ensure_round_managers()
        if start_data.get("plot_update") and instance.plot_tracker:
            try:
                instance.plot_tracker.apply_update(start_data["plot_update"], 0)
            except Exception:
                logger.exception("开场剧情更新异常，已跳过")
        if start_data.get("quick_actions"):
            instance.set_quick_actions(start_data["quick_actions"])
        scene = (start_data.get("state_update") or {}).get("scene_change", "")
        start_label = localized_text(
            getattr(instance, "language", ""),
            {"en": "Game Start", "zh-CN": "游戏开始", "ja": "ゲーム開始", "de": "Spielbeginn"},
        )
        instance.set_scene(scene or start_label)
        from src.commands.investigation_round import settle_discoveries

        settle_discoveries(instance, start_data, narration, [], {}, None,
                           opening=True, deferred=bool(deferred_effects))
        if response is not None:
            instance.record_llm_usage(response.total_tokens)
        instance.append_log_entry({
            "round": 0,
            "actions": [{"user_id": "system", "text": start_label}],
            "gm_response": narration,
            "state_changes": system_changes,
            "tags_summary": summarize_tags(start_data),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **({"story": opening_story} if opening_story is not None else {}),
        })
        if persist:
            await self.registry.save(instance)
        return narration

    async def resume_game(self, instance: GameInstance) -> str:
        async with instance.authoritative_write() as entered:
            if not entered:
                raise ValueError('this run is read-only')
            return await self._resume_game(instance)

    async def _resume_game(self, instance: GameInstance) -> str:
        """从 PAUSED 状态恢复游戏，生成「上回说到」续接叙事。"""
        progression.require_writable(instance)
        if instance.state != GameState.PAUSED:
            await instance.activate()
            return ""

        recent_log = instance.log[-5:] if instance.log else []
        if not recent_log:
            await instance.start_round()
            return ""

        gm_prompt = self.prompt.compose_gm_prompt(instance, include_plot=True)
        history_text = "\n".join(
            f"Round {e.get('round','?')}: {sanitize_narration(e.get('gm_response',''))[:100]}"
            for e in recent_log
        )

        current_scene = module_hooks.narrative_view(instance)["scene"]
        resume_prompt = localized_text(
            instance.language,
            {
                "en": (
                    "You are the GM of a TRPG game that has just resumed from pause. "
                    "Write a brief 'Previously on...' continuation in English, under 80 words. "
                    "Summarize the latest events and naturally lead into the current scene.\n\n"
                    f"Recent log:\n{history_text}\n\n"
                    f"Current scene: {current_scene}\n"
                    f"Alive players: {', '.join(instance.alive_players) if instance.alive_players else 'none'}\n\n"
                    "Output narration only, without a JSON block."
                ),
                "zh-CN": (
                    f"你是 TRPG 的 GM，游戏刚刚从暂停中恢复。请生成一段不超过100字的「上回说到」续接叙事，"
                    f"概括最近发生的事情并自然推进到当前场景。\n\n"
                    f"最近日志：\n{history_text}\n\n"
                    f"当前场景：{current_scene}\n"
                    f"存活玩家：{', '.join(instance.alive_players) if instance.alive_players else '无'}\n\n"
                    f"请直接输出叙事文本（不要 JSON 块）。"
                ),
                "ja": (
                    "あなたは TRPG の GM。ゲームは一時停止から再開したばかり。"
                    "「これまでのあらすじ」として、80 語以内の日本語の続きのナレーションを書くこと。"
                    "直近の出来事をまとめ、現在のシーンへ自然につなぐこと。\n\n"
                    f"最近のログ：\n{history_text}\n\n"
                    f"現在のシーン：{current_scene}\n"
                    f"生存プレイヤー：{', '.join(instance.alive_players) if instance.alive_players else 'なし'}\n\n"
                    "ナレーションのみを出力し、JSON ブロックを付けないこと。"
                ),
                "de": (
                    "Du bist der GM eines TRPG-Spiels, das gerade aus der Pause fortgesetzt wurde. "
                    "Schreibe eine kurze 'Bisher geschah...'-Fortsetzung auf Deutsch, unter 80 Wörtern. "
                    "Fasse die letzten Ereignisse zusammen und leite natürlich zur aktuellen Szene über.\n\n"
                    f"Letztes Protokoll:\n{history_text}\n\n"
                    f"Aktuelle Szene: {current_scene}\n"
                    f"Lebende Spieler: {', '.join(instance.alive_players) if instance.alive_players else 'keine'}\n\n"
                    "Gib nur die Erzählung aus, ohne JSON-Block."
                ),
            },
        )

        try:
            response = await self.llm_client.call(
                system_prompt=gm_prompt,
                user_message="\n\n---\n\n".join(filter(None, (self.prompt.scene_context_text(instance), resume_prompt))),
                temperature=0.6,
                max_tokens=self.brief_max_tokens,
            )
            resume_narration = sanitize_narration(response.narration or response.content)
        except Exception:
            logger.exception("续接叙事生成失败")
            current_scene = module_hooks.narrative_view(instance)["scene"]
            resume_narration = localized_text(
                instance.language,
                {
                    "en": f"The GM is back online. Current scene: {current_scene}. Continue when ready.",
                    "zh-CN": f"GM 已重新上线。当前场景：{current_scene}。输入 /go 继续冒险。",
                    "ja": f"GM は再起動した。現在のシーン：{current_scene}。/go で冒険を続行。",
                    "de": f"Der GM ist wieder online. Aktuelle Szene: {current_scene}. Fahre fort, wenn du bereit bist.",
                },
            )

        await instance.start_round()
        await self.registry.save(instance)
        return resume_narration

    async def reset_game(self, instance: GameInstance) -> GameInstance:
        transition_lock = self._run_transition_locks.setdefault(
            instance.game_key, asyncio.Lock(),
        )
        async with transition_lock:
            current = self.registry.get(instance.game_key) or instance
            async with current.authoritative_write() as entered:
                if not entered:
                    raise RunInitializationError('RUN_READ_ONLY', '本局正在结团或已结束；请创建独立新局以保留档案')
                async with current._process_lock:
                    async with current._lock:
                        return await self._replace_run(current, preserve_players=False)

    async def _replace_run(
        self,
        previous: GameInstance,
        *,
        preserve_players: bool,
    ) -> GameInstance:
        progression.require_writable(previous)
        candidate = await self._new_run_candidate(
            previous, preserve_players=preserve_players,
        )
        await self._start_reset_instance(candidate)
        candidate.record_llm_usage(calls=1)
        if self.registry.get(previous.game_key) is not previous:
            raise RuntimeError("对局已在重开过程中发生变化，请刷新后重试")
        await self.registry.replace_current(previous, candidate)
        await self._clear_session_memory(previous)
        return candidate

    async def restart_game(self, instance: GameInstance) -> GameInstance:
        """重开世界：重置剧情/场景/日志，保留所有角色卡（回满 HP 和状态）。"""
        transition_lock = self._run_transition_locks.setdefault(
            instance.game_key, asyncio.Lock(),
        )
        async with transition_lock:
            current = self.registry.get(instance.game_key) or instance
            if not current.players:
                raise ValueError("重开世界需要至少 1 名角色")
            async with current.authoritative_write() as entered:
                if not entered:
                    raise RunInitializationError('RUN_READ_ONLY', '本局正在结团或已结束；请创建独立新局以保留档案')
                async with current._process_lock:
                    # Freeze every old-run aggregate write through the atomic swap.
                    # A waiter holding a stale reference resumes afterwards and is
                    # rejected by its registry-identity fence.
                    async with current._lock:
                        return await self._replace_run(current, preserve_players=True)

    async def _start_reset_instance(self, instance: GameInstance) -> str:
        """Resume the gameplay stack already bound to this save."""
        from src.engine.modules import adventure_runtime_state, ruleset_runtime

        adventure_runtime_state.require_writable(instance)
        module_hooks.preflight(instance, module_hooks.NARRATIVE_VIEW)
        runtime_id = str((ruleset_runtime.binding(instance) or {}).get("id") or "")
        if not runtime_id or runtime_id == "core:legacy":
            return await self.start_game(instance, publish=False, persist=False)
        await instance.activate()
        world = self.load_world_template(instance.world_id, instance.language) or {}
        initial_scene = str(world.get("starter_scene") or instance.world_name or "").strip()
        if initial_scene:
            instance.set_scene(initial_scene)
        return ""
