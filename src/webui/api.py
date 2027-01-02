"""WebUI 后端 API -- 为六个管理页面提供 JSON 数据接口。"""

from __future__ import annotations

from src.engine.modules import adventure_runtime_state, economy_state, game_config, tactical_scene
from src.adventures.outcomes import OutcomeError
from src.adventures.progress import ChoiceRequired, ProgressError
from src.adventures.road_schedule import road_scenes_for_save
from src.assistant_agent_limits import DEFAULT_ASSISTANT_AGENT_MAX_TOKENS, DEFAULT_TASK_MAX_TOKENS
from src.generation_limits import DEFAULT_TEXT_GEN_MAX_TOKENS

import logging
import tempfile
from copy import deepcopy
from pathlib import Path
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from src.engine.economy import resolve_auto_reward_policy
from src.engine.game_instance import GameRegistry
from src.engine.game_state import GameState
from src.engine.memory_outbox import pending_memory_deliveries, pending_memory_reversals
from src.creator.manuscript import is_manuscript_path, manuscript_text_allowed
from src.creator.worker_jobs import MAX_LEASE_SECONDS, MAX_RESULT_BYTES, WorkerJobError
from src.creator.worker import WorkerPolicy, run_worker
from src.creator.tool_test import run_project_tool_test

from src.engine.participant_view import Viewer
from src.lorebook.store import LorebookStore
from src.memory.delta import MemoryStore
from src.rules.adventure_progression_config import derived_adventure_progression
from src.rules.rule_system import RuleSystem
from src.rulesets.builtin import (
    build_default_ruleset_registry,
)
from src.rulesets.plugin_runtime_source import PluginRulesetRuntimeSource
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui import content_sources, rule_loading
from src.webui.generation_api import GenerationApiMixin
from src.webui.gm_review_api import GmReviewApiMixin
from src.webui.rest_api import RestApiMixin
from src.webui.services import adventures, character_cards, characters, content_pack_maps, game_queries, generation, kp_questions, lorebooks, maps, turns, worlds, rules, ruleset_advancement, ruleset_builder, ruleset_gameplay, ruleset_rest, plugins, modules, tunnel, assistant, legal
from src.webui.services import lorebook_usage
from src.webui.services import foundry_import as foundry_import_service
from src.webui.services import builder_context as builder_context_service
from src.webui.services import tactical_scene_read as tactical_scene_read_service
from src.webui.services import tactical_scene_ops as tactical_scene_ops_service
from src.webui.services import tactical_scene_proposal as tactical_scene_proposal_service
from src.webui.services import map_scene_conversion, portable_scene_import as portable_scene_import_service
from src.webui.services.ui_actions import UiActionDependencies, dispatch_ui_action
from src.webui.services import combat_extension as combat_extension_service
from src.webui.services import adventure_rewards, adventure_runtime
from src.webui.services import creator_playtest
from src.gameplays.contracts import GameplayProviderRegistry, project_gameplay_view
from src.game_preferences import UNSET
from src.commands import adventure_effects
from src.commands.scene_transition import SceneTransitionNarrator
from src.webui.services import ruleset_characters
from src.webui.services import ruleset_ritual
from src.webui.services import ruleset_scene, ruleset_travel
from src.webui.services import character_card_import, content_sync
from src.lorebook.sync import LorebookSyncExporter, LorebookSyncImporter
from src.webui.services import module_import_adapters
from src.webui.views_api import ViewsApiMixin
from src.webui.services._common import _parse_game_key
from src.webui.assembly import (
    AssistantAgentAssemblyDependencies,
    ContentCreatorDomainDependencies,
    GameDomainDependencies,
    PlatformDomainDependencies,
    assemble_assistant_agent,
    assemble_content_creator_domain,
    assemble_game_domain,
    assemble_platform_domain,
)
from src.webui.assembly.platform_domain import voice_profile_exists
from src.webui.errors import error_payload

# Preserve the existing public import used by callers while the service owns the value.
CANONICAL_ENTRY_DEFAULTS = lorebooks.CANONICAL_ENTRY_DEFAULTS

logger = logging.getLogger("trpg")

def can_modify_character(session_uid: str, target_uid: str, gm_uid: str, owner: bool = False) -> bool:
    """角色卡更新/删除权限：仅本人、该局 GM 或已登录 owner 可改，空身份拒绝。"""
    if not session_uid:
        return False
    return session_uid == target_uid or session_uid == gm_uid or owner


def _ruleset_tool_builders() -> dict[str, Any]:
    """Which agent tools each opted-in runtime offers.

    The mapping lives here because this is the only layer allowed to name a
    concrete ruleset (`scripts/architecture_fitness.py` keeps the generic
    service modules runtime-agnostic).  It is keyed by runtime id, the same key
    the domain table uses, so 「这个 runtime 有没有工具」只有一个答案来源。

    A runtime listed in `_agent_ruleset_runtime_ids()` but missing here offers
    nothing: silence is the safe default.  A test holds the two lists equal, so
    a new opt-in cannot ship without its builder unnoticed.
    """

    from src.webui.services.assistant_ruleset_tools import dnd2024_tools

    return {"core:dnd2024": dnd2024_tools}


class WebAPI(GenerationApiMixin, RestApiMixin, GmReviewApiMixin, ViewsApiMixin):
    """WebUI 数据接口，供前端页面调用。

    方法签名保持简单，便于通过 HTTP/WebSocket 暴露。
    所有返回值为 JSON 可序列化的字典。
    """

    async def legal_document(self, document_name: str, language: str) -> dict[str, Any]:
        return await self._legal.document(document_name, language)

    async def fetch_public_content_text(self, path: str, *, force_refresh: bool = False, allow_cached: bool = True) -> str:
        return await self._content.fetch_text(
            path,
            force_refresh=force_refresh,
            allow_cached=allow_cached,
        )

    def public_content_disk_age(self, path: str) -> float | None:
        """公共内容磁盘缓存文件的年龄（秒）；无缓存返回 None。"""
        return self._content.disk_cache_age(path)

    async def fetch_public_content_json(self, path: str, *, force_refresh: bool = False, allow_cached: bool = True) -> dict[str, Any] | None:
        return await self._content.fetch_json(
            path,
            force_refresh=force_refresh,
            allow_cached=allow_cached,
        )

    async def current_legal_documents(self) -> dict[str, Any]:
        return await self._legal.current_documents()

    def legal_acceptance_payload(self, documents: dict[str, Any], language: str) -> dict[str, dict[str, str]]:
        return legal.acceptance_payload(documents, language)

    def legal_accepted(self, state: dict[str, Any], documents: dict[str, Any] | None = None) -> bool:
        return legal.accepted(state, documents)

    def record_legal_acceptance(
        self,
        state: dict[str, Any],
        *,
        acceptance: dict[str, Any],
        documents: dict[str, Any],
        accepted_at: str,
    ) -> None:
        return legal.record_acceptance(
            state,
            acceptance=acceptance,
            documents=documents,
            accepted_at=accepted_at,
        )

    def legal_bundle_version(self, documents: dict[str, Any]) -> str:
        return legal.bundle_version(documents)

    def __init__(self, registry: GameRegistry, lorebook: LorebookStore,
                 memory: MemoryStore, rules_dir: Path,
                 handler=None, llm_client=None, worlds_dir: Path | None = None,
                 adventures_dir: Path | None = None,
                 character_gen_max_tokens: int = 4096,
                 text_gen_max_tokens: int = DEFAULT_TEXT_GEN_MAX_TOKENS, plugin_host=None, hub_client=None,
                 speech_service=None, asr_service=None, imagegen_service=None,
                 ruleset_registry: RulesetRuntimeRegistry | None = None,
                 gameplay_provider_registry: GameplayProviderRegistry | None = None,
                 content_cache_dir: Path | None = None,
                 content_mirrors: Any | None = None,
                 config_state: dict | None = None,
                 save_config: Callable[[], None] | None = None,
                 assistant_agent_max_tokens: int = DEFAULT_ASSISTANT_AGENT_MAX_TOKENS,
                 assistant_agent_task_max_tokens: int = DEFAULT_TASK_MAX_TOKENS,
                 creator_sandbox_backend: Callable | None = None):
        self._reg = registry
        self._creator_sandbox_backend = creator_sandbox_backend
        self._lore = lorebook
        self._mem = memory
        self._rules_dir = rules_dir
        self._handler = handler
        self._gameplay_providers = gameplay_provider_registry or GameplayProviderRegistry()
        self._config_state = config_state if config_state is not None else {}
        self._save_config = save_config or (lambda: None)
        handler_rulesets = getattr(handler, "ruleset_registry", None)
        self._ruleset_registry: RulesetRuntimeRegistry = (
            ruleset_registry or handler_rulesets or build_default_ruleset_registry()
        )
        self._connection_pool: Any | None = None
        self._llm_client = llm_client
        self._worlds_dir = worlds_dir or (Path(__file__).parent.parent.parent / "templates" / "worlds")
        self._dnd_module_catalogs: list[tuple[str, Any]] = []
        self.character_gen_max_tokens = character_gen_max_tokens
        self.text_gen_max_tokens = text_gen_max_tokens
        self._plugins = plugin_host
        self._hub = hub_client
        self._speech = speech_service
        self._asr = asr_service
        self._imagegen = imagegen_service

        self.data_dir = data_dir = self._reg.save_dir.parent

        platform = assemble_platform_domain(
            PlatformDomainDependencies(
                data_dir=data_dir,
                registry=self._reg,
                config_state=lambda: getattr(self, "_config_state", {}),
                save_config=lambda: getattr(self, "_save_config")(),
                llm_client=self._llm_client,
                get_llm_client=lambda: self._llm_client,
                llm_configuration_error=self._llm_configuration_error,
                plugin_host=self._plugins,
                get_plugin_host=lambda: self._plugins,
                get_avatar_file=lambda asset_id: self.avatar_file(asset_id),
                get_generated_image_file=lambda asset_id: self.generated_image_file(asset_id),
                hub_client=self._hub,
                speech_service=self._speech,
                asr_service=self._asr,
                imagegen_service=self._imagegen,
                content_cache_dir=content_cache_dir,
                content_mirrors=content_mirrors,
                text_gen_max_tokens=self.text_gen_max_tokens,
                get_game_instance=self.get_game_instance,
                load_world_template=self._load_world_template,
                get_rule_template=self.get_rule_template,
                update_map_background=self.update_map_background,
                read_character_cards_strict=lambda: character_cards._read_cards(
                    self._character_card_dependencies, strict=True,
                ),
                list_plugins=self.list_plugins,
                plugin_asset_path=self.plugin_asset_path,
            )
        )
        self._platform_domain = platform
        self._content = platform.content
        self._legal = platform.legal
        self._avatars = platform.avatars
        self._standing_portraits = platform.standing_portraits
        self._scene_images = platform.scene_images
        self._map_backgrounds = platform.map_backgrounds
        self._content_map_dependencies = platform.content_map_dependencies
        self._bot_access = platform.bot_access
        self._bot_extensions = platform.bot_extensions
        self._plugin_host_dependencies = platform.plugin_host_dependencies
        self._assistant_dependencies = platform.assistant_dependencies
        self._connection_dependencies = platform.connection_dependencies
        self._tunnel_dependencies = platform.tunnel_dependencies
        self._hub_service = platform.hub_service
        self._web_speech = platform.web_speech
        self._web_asr = platform.web_asr
        self._system = platform.system
        self._announcements = platform.announcements
        self._generated_images = platform.generated_images

        content_domain = assemble_content_creator_domain(
            ContentCreatorDomainDependencies(
                data_dir=data_dir,
                registry=self._reg,
                lorebook=self._lore,
                rules_dir=self._rules_dir,
                worlds_dir=self._worlds_dir,
                adventures_dir=adventures_dir,
                builtin_adventures_dir=(
                    Path(__file__).parent.parent.parent / "templates" / "adventures"
                ).resolve(),
                ruleset_registry=self._ruleset_registry,
                handler=self._handler,
                plugin_host=self._plugins,
                llm_client=self._llm_client,
                character_gen_max_tokens=self.character_gen_max_tokens,
                text_gen_max_tokens=self.text_gen_max_tokens,
                load_rule_by_id=self._load_rule_by_id,
                load_rule_for_game=self._load_rule_for_game,
                load_runtime_for_game=self._load_runtime_for_game,
                llm_configuration_error=self._llm_configuration_error,
                get_game_instance=self.get_game_instance,
                list_games=self.list_games,
                module_content_sources=self.module_content_sources,
                sync_plugin_adventure_sources=self._sync_plugin_adventure_sources,
                queue_adventure_reward_intents=self._queue_adventure_reward_intents,
                validate_portrait=lambda portrait: characters._validated_portrait(
                    self._character_dependencies.assets, portrait,
                ),
                plugin_host_dependencies=self._plugin_host_dependencies,
                avatars=self._avatars,
                scene_images=self._scene_images,
                generated_images=self._generated_images,
                content_map_dependencies=self._content_map_dependencies,
                update_world=self.update_world,
                update_character_card=self.update_character_card,
                get_world_definition=self.get_world_definition,
                save_lorebook_entry=self.save_lorebook_entry,
                list_lorebooks=self.list_lorebooks,
                rebuild_lorebook_index=self._rebuild_lorebook_index,
                get_adventure_resolver=lambda: self._adventure_resolver,
                get_character_card_dependencies=lambda: self._character_card_dependencies,
                get_world_dependencies=lambda: self._world_dependencies,
                get_lorebook_dependencies=lambda: self._lorebook_dependencies(),
                get_plugin_host=lambda: self._plugins,
            )
        )
        self._content_creator_domain = content_domain
        self._creator_projects = content_domain.creator_projects
        self._creator_worker_jobs = content_domain.creator_worker_jobs
        self._builtin_adventures_dir = content_domain.builtin_adventures_dir
        self._adventure_resolver = content_domain.adventure_resolver
        self._adventure_source_registry = content_domain.adventure_source_registry
        self._adventure_loader = content_domain.adventure_loader
        self._character_cards_path = content_domain.character_cards_path
        self._ruleset_character_dependencies = content_domain.ruleset_character_dependencies
        self._character_card_dependencies = content_domain.character_card_dependencies
        self._card_advancement_dependencies = content_domain.card_advancement_dependencies
        self._tavern_import = content_domain.tavern_import
        self._module_dependencies = content_domain.module_dependencies
        from src.webui.services.content_stores import ContentStores
        self.content_stores = ContentStores(data_dir, plugin_host, self.refresh_content_sources) if plugin_host is not None else None
        self._adventure_runtime_dependencies = content_domain.adventure_runtime_dependencies
        self._world_dependencies = content_domain.world_dependencies
        self._plugin_content_dependencies = content_domain.plugin_content_dependencies
        self._plugin_lifecycle_dependencies = content_domain.plugin_lifecycle_dependencies
        self._plugin_export_dependencies = content_domain.plugin_export_dependencies
        self._adventure_dependencies = content_domain.adventure_dependencies
        self.content_text_review = content_domain.content_text_review
        self.module_resources_service = content_domain.module_resources_service
        self.module_forks_service = content_domain.module_forks_service
        self._generation_dependencies = content_domain.generation_dependencies
        self._rule_dependencies = content_domain.rule_dependencies
        self._ruleset_builder_dependencies = content_domain.ruleset_builder_dependencies
        self._lore_preview = content_domain.lore_preview
        self._game_lorebooks = content_domain.game_lorebooks
        self._metadata_recovery = content_domain.metadata_recovery
        self._content_recovery = content_domain.content_recovery

        game_domain = assemble_game_domain(
            GameDomainDependencies(
                registry=self._reg,
                lorebook=self._lore,
                memory=self._mem,
                rules_dir=self._rules_dir,
                worlds_dir=self._worlds_dir,
                ruleset_registry=self._ruleset_registry,
                handler=self._handler,
                llm_client=self._llm_client,
                get_llm_client=lambda: self._llm_client,
                plugin_host=self._plugins,
                config_state=lambda: getattr(self, "_config_state", {}),
                has_config_state=config_state is not None,
                load_world_template=self._load_world_template,
                load_rule_by_id=self._load_rule_by_id,
                load_rule_for_game=self._load_rule_for_game,
                load_runtime_for_game=self._load_runtime_for_game,
                resolve_ruleset_check=self._resolve_ruleset_check,
                llm_configuration_error=self._llm_configuration_error,
                get_game_instance=self.get_game_instance,
                avatar_file=lambda asset_id: self.avatar_file(asset_id),
                save_avatar_upload=self.save_avatar_upload,
                generated_image_file=lambda asset_id: self.generated_image_file(asset_id),
                standing_portrait_file=lambda asset_id: self.standing_portrait_file(asset_id),
                map_background_file=self.map_background_file,
                resolve_scene_image_file=self.resolve_scene_image_file,
                resolve_map_background_file=self.resolve_map_background_file,
                save_scene_image_upload=self.save_scene_image_upload,
                save_map_background_upload=self.save_map_background_upload,
                resolve_default_scene_image=self.resolve_default_scene_image,
                list_default_scene_images=self._scene_images.default_candidates,
                materialize_scene_image=self.materialize_scene_image,
                validate_map_background_selection=self.validate_map_background_selection,
                voice_profile_exists=lambda voice: voice_profile_exists(self._speech, voice),
                character_card_dependencies=self._character_card_dependencies,
                adventure_runtime_dependencies=self._adventure_runtime_dependencies,
                adventure_dependencies=self._adventure_dependencies,
                plugin_content_dependencies=self._plugin_content_dependencies,
                sync_plugin_adventure_sources=self._sync_plugin_adventure_sources,
                bind_carried_game=lambda candidate: self._game_lorebooks.bind_carried_game(candidate),
                prepare_adventure_draft=lambda draft: self.review_adventure_script(draft),
                refresh_game_lorebook_index=self._refresh_game_lorebook_index,
                drain_economy_outbox=self._drain_economy_outbox,
                resolve_broadcast=lambda: self._write_broadcast(None),
                resolve_pending_dice=self.resolve_pending_dice_for_game,
                roll_for_game=self.roll_for_game,
                resolve_luck_decision=self.resolve_luck_decision,
                decline_pending_luck=self.decline_pending_luck,
                economy_auto_reward_settings=self.economy_auto_reward_settings,
                resolve_reward=self.resolve_reward_as_gm,
                settle_adventure_completion=self._settle_adventure_completion_for,
                create_player=lambda *args, **kwargs: self.create_player(*args, **kwargs),
                cleanup_orphan_game_templates=self.cleanup_orphan_game_templates,
                get_adventure_dependencies=lambda: self._adventure_dependencies,
                get_adventure_runtime_dependencies=(
                    lambda: self._adventure_runtime_dependencies
                ),
                get_character_card_dependencies=(
                    lambda: self._character_card_dependencies
                ),
                get_character_dependencies=lambda: self._character_dependencies,
                get_plugin_host=lambda: self._plugins,
                get_turn_dependencies=lambda: self._turn_dependencies,
                get_ruleset_gameplay_dependencies=(
                    lambda: self._ruleset_gameplay_dependencies
                ),
            )
        )
        self._game_domain = game_domain
        self._ai_seat_runtime = game_domain.ai_seat_runtime
        self._ai_seats = game_domain.ai_seats
        self._check_decisions = game_domain.check_decisions
        self._game_preferences = game_domain.game_preferences
        self.resource_recovery = game_domain.resource_recovery
        self.run_story = game_domain.run_story
        self._check_modes = game_domain.check_modes
        self._game_query_dependencies = game_domain.game_query_dependencies
        self._tactical_scene_read_dependencies = game_domain.tactical_scene_read_dependencies
        self._tactical_scene_ops_dependencies = game_domain.tactical_scene_ops_dependencies
        self.encounter_map_dependencies = game_domain.encounter_map_dependencies
        self._foundry_import_dependencies = game_domain.foundry_import_dependencies
        self._character_dependencies = game_domain.character_dependencies
        self._storytelling = game_domain.storytelling
        self._ruleset_advancement_dependencies = game_domain.ruleset_advancement_dependencies
        self._live_advancement_dependencies = game_domain.live_advancement_dependencies
        self._ruleset_rest_dependencies = game_domain.ruleset_rest_dependencies
        self._live_ruleset_rest_dependencies = game_domain.live_ruleset_rest_dependencies
        self._live_ruleset_ritual_dependencies = game_domain.live_ruleset_ritual_dependencies
        self._memory_service = game_domain.memory_service
        self._game_logs = game_domain.game_logs
        self._game_packages = game_domain.game_packages
        self._game_controls = game_domain.game_controls
        self._manual_rolls = game_domain.manual_rolls
        self._profile_games = game_domain.profile_games
        self._check_reveals = game_domain.check_reveals
        self._seat_tokens = game_domain.seat_tokens
        self._game_master = game_domain.game_master
        self._game_media = game_domain.game_media
        self._kp_questions = game_domain.kp_questions
        # Bound, not wrapped: pure forwards, same shape as `run_story` below.
        self.say_at_table = game_domain.table_speech.say
        self.read_table_speech = game_domain.table_speech.list_speech
        self.scene_context_provider = game_domain.scene_context_provider
        self._ruleset_gameplay_dependencies = game_domain.ruleset_gameplay_dependencies
        self._hosted_combat_scheduler = game_domain.hosted_combat_scheduler
        self._turn_dependencies = game_domain.turn_dependencies
        self._map_dependencies = game_domain.map_dependencies
        self._game_lifecycle = game_domain.game_lifecycle
        self._explicit_selection = getattr(game_domain, "explicit_selection", None)
        preview_deps = getattr(self._explicit_selection, "preview_dependencies", None)
        if self._explicit_selection is not None and hasattr(self._explicit_selection, "set_preview_overrides"):
            self._explicit_selection.set_preview_overrides(lambda: {"load_rule": self._load_rule_by_id, "ruleset_registry": self._ruleset_registry})
        self._builder_coordinator = builder_context_service.BuilderContextCoordinator(
            store=builder_context_service.BuilderContextStore(), preview=self.game_creation_preview,
            get_runtimes=lambda: list(self._plugins.plugins.values()) if self._plugins else (),
            digest_of=getattr(preview_deps, "package_digest", None) or (lambda _rt: ""),
            plugin_host=lambda: self._plugins, refresh_sources=self.refresh_content_sources,
        )

        agent_bundle = assemble_assistant_agent(
            AssistantAgentAssemblyDependencies(
                data_dir=data_dir,
                lorebook=self._lore,
                save_instance=self._reg.save,
                get_llm_client=lambda: self._llm_client,
                get_fold_llm_client=lambda: getattr(self._handler, "check_llm_client", None) or self._llm_client,
                llm_configuration_error=self._llm_configuration_error,
                get_game_instance=self.get_game_instance,
                game_detail=self.game_detail,
                create_game=self.create_game,
                set_player_control=self.set_player_control,
                submit_action=self.submit_action,
                generate_text=self.generate_text,
                review_content_text=self.review_content_text,
                commit_content_text=self.commit_content_text,
                generate_rule=self.generate_rule,
                generate_generated_image=self.generate_generated_image,
                list_worlds=self.list_worlds,
                list_world_templates=self.list_world_templates,
                clone_world_from_template=self.clone_world_from_template,
                update_world=self.update_world,
                list_lorebooks=self.list_lorebooks,
                list_lorebook_bindings=self.list_lorebook_bindings,
                create_lorebook=self.create_lorebook,
                update_lorebook=self.update_lorebook,
                export_lorebook=self.export_lorebook,
                preview_lorebook_import=self.preview_lorebook_import,
                commit_lorebook_plan=self.commit_lorebook_plan,
                list_lorebook_entries=self.list_lorebook_entries,
                save_lorebook_entry=self.save_lorebook_entry,
                list_adventures=self.list_adventures,
                copy_adventure=self.copy_adventure,
                adventure_detail=self.adventure_detail, resolve_adventure_bundle=lambda inst: adventure_runtime.resolve_instance_adventure(self._adventure_runtime_dependencies, inst),
                list_character_cards=self.list_character_cards,
                update_character_card=self.update_character_card,
                list_rules=self.list_rules,
                get_rule_template=self.get_rule_template,
                list_games=self.list_games,
                list_plugins=self.list_plugins,
                list_plugin_tools=self.list_plugin_tools,
                invoke_plugin_tool=self.invoke_plugin_tool,
                update_plugin_config=self.update_plugin_config,
                creator_projects=self._creator_projects,
                creator_worker_jobs=self._creator_worker_jobs,
                run_creator_worker=self.run_creator_worker,
                build_creator_project=self.build_creator_project,
                content_recovery=self._content_recovery,
                metadata_recovery=self._metadata_recovery,
                game_lorebooks=self._game_lorebooks,
                world_snapshot=lambda identity: worlds.authoring_recovery_snapshot(
                    self._world_dependencies, identity,
                ),
                card_snapshot=lambda identity: character_cards.authoring_recovery_snapshot(
                    self._character_card_dependencies, identity,
                ),
                game_adventure_projection=self.game_adventure_projection,
                ruleset_submit_intent=self.ruleset_submit_intent,
                run_story=self.run_story,
                resource_recovery=self.resource_recovery,
                ruleset_rest_submit_live=self.ruleset_rest_submit_live,
                ruleset_rest_decide=self.ruleset_rest_decide,
                game_preferences=self.game_preferences,
                update_game_preferences=self.update_game_preferences,
                ruleset_available_actions=self.ruleset_available_actions,
                create_manual_roll_request=self.create_manual_roll_request,
                ruleset_check_options=self._ruleset_check_options,
                tactical_scene_read=self.tactical_scene_read,
                tactical_scene_apply=self.tactical_scene_apply,
                foundry_import_preview=self.foundry_import_preview,
                foundry_import_commit=self.foundry_import_commit,
                ruleset_condition_catalog=self._ruleset_condition_catalog,
                agent_ruleset_runtime_ids=self._agent_ruleset_runtime_ids,
                ruleset_agent_tools=self._ruleset_agent_tools,
                visible_ruleset_domains=self._visible_ruleset_domains,
                max_tokens=assistant_agent_max_tokens,
                task_max_tokens=assistant_agent_task_max_tokens,
            )
        )
        self.application_actions = agent_bundle.application_actions
        self._ruleset_agent_sources = agent_bundle.ruleset_agent_sources
        self._ruleset_agent_domains = agent_bundle.ruleset_agent_domains
        self._assistant_agent = agent_bundle.assistant_agent

    def register_application_actions(self, actions):
        """Owning modules extend the live action directory without Agent changes."""
        for action in actions:
            self.application_actions.register(action)

    # ---- 跨域共享辅助 ----

    def _llm_configuration_status(self) -> dict[str, Any]:
        """检查当前主模型配置；兼容不暴露 providers 的测试或第三方客户端。"""
        client = self._llm_client
        if client is None:
            return {"ready": False, "missing": ["client"], "provider": ""}

        providers = getattr(client, "providers", None)
        if not isinstance(providers, dict):
            return {
                "ready": True,
                "missing": [],
                "provider": str(getattr(client, "default", "") or ""),
            }

        default = str(getattr(client, "default", "") or "")
        provider = providers.get(default)
        if provider is None and providers:
            provider = next(iter(providers.values()))
        if provider is None:
            return {"ready": False, "missing": ["provider"], "provider": default}

        missing: list[str] = []
        if not str(getattr(provider, "base_url", "") or "").strip():
            missing.append("base_url")
        if not str(getattr(provider, "model_name", "") or "").strip():
            missing.append("model")
        return {
            "ready": not missing,
            "missing": missing,
            "provider": str(getattr(provider, "provider_name", default) or default),
        }

    def _llm_configuration_error(self, language: str = "zh-CN") -> dict[str, Any] | None:
        """为所有依赖主模型的 WebUI 域生成一致的未配置错误。"""
        status = self._llm_configuration_status()
        if status["ready"]:
            return None
        english = str(language or "").lower().startswith("en")
        message = (
            "The main model is not configured. Add an AI provider in Settings "
            "and assign a main model before continuing."
            if english
            else "尚未配置主模型，请先在设置页添加 AI 服务商并选择主模型。"
        )
        return {
            "ok": False,
            "error_code": "llm_not_configured",
            "error": message,
            "missing": status["missing"],
        }

    # ---- 规则辅助 ----

    def list_gameplays(self) -> dict[str, Any]:
        """W2「规则与玩法」页：玩法模式只读投影（不暴露 provider 实现）。

        数据源合并两处事实：内置 TRPG 模式（``DEFAULT_GAMEPLAYS``，核心管线
        直接管，始终可用）与外部 provider 注册的扩展玩法（接线不完整如实
        标注，fail closed）。
        """

        from src.gameplays.builtin import DEFAULT_GAMEPLAYS

        registry = self._gameplay_providers
        rows: dict[str, dict[str, Any]] = {}
        for mode_id in sorted(DEFAULT_GAMEPLAYS.mode_ids()):
            mode = DEFAULT_GAMEPLAYS.get(mode_id)
            if mode is None:
                continue
            rows[mode_id] = {
                "mode_id": mode.mode_id,
                "progression_mode": mode.progression_mode,
                "bot_surface": mode.bot_surface,
                "source": "builtin",
                "available": True,
            }
        for mode_id in sorted(registry.gameplays.mode_ids()):
            if mode_id in rows:
                continue
            mode = registry.gameplays.get(mode_id)
            if mode is None:
                continue
            provider_registered = registry.get(mode_id) is not None
            turn_driver_bound = registry.driver_for(mode_id) is not None
            rows[mode_id] = {
                "mode_id": mode.mode_id,
                "progression_mode": mode.progression_mode,
                "bot_surface": mode.bot_surface,
                "source": "provider",
                "provider_registered": provider_registered,
                "turn_driver_bound": turn_driver_bound,
                # fail closed 可见性：接线不完整的玩法如实标注，不冒充可用。
                "available": provider_registered and turn_driver_bound,
            }
        return {"ok": True, "gameplays": sorted(rows.values(), key=lambda row: row["mode_id"])}

    def list_plugins(self) -> dict[str, Any]:
        return plugins.list_plugins(self._plugin_host_dependencies)

    def list_plugin_dependencies(self) -> dict[str, Any]:
        return plugins.list_plugin_dependencies(self._plugin_host_dependencies)

    def list_modules(self) -> dict[str, Any]:
        return modules.list_modules(self._module_dependencies)

    async def list_module_marketplace(
        self, keyword: str = "", ruleset: str = "",
    ) -> dict[str, Any]:
        """Online content-module catalogue for the modules view (FIX-06 §8)."""

        return await modules.module_marketplace(
            self._module_dependencies, keyword=keyword, ruleset=ruleset,
        )

    def module_detail(self, module_id: str, *, viewer_is_gm: bool = True) -> dict[str, Any]:
        return modules.module_detail(self._module_dependencies, module_id, viewer_is_gm=viewer_is_gm)

    def module_cover_file(self, module_id: str) -> str:
        """已安装内容包的封面文件路径（只读本机，不出站）。"""

        return modules.module_cover_path(self._module_dependencies, module_id)

    def module_resources(self, module_id: str) -> dict[str, Any]:
        return self.module_resources_service.list(module_id)

    def module_resource(self, module_id: str, selector: dict, language: str = "") -> dict[str, Any]:
        return self.module_resources_service.read(module_id, selector, language)

    def module_resource_asset(self, module_id: str, selector: dict) -> Path:
        return self.module_resources_service.asset_path(module_id, selector)

    def preview_module_fork(self, module_id: str, selector: dict, language: str = "") -> dict[str, Any]:
        return self.module_forks_service.preview(module_id, selector, language)

    def review_module_fork(self, module_id: str, draft: dict) -> dict[str, Any]:
        return self.module_forks_service.review(module_id, draft)

    def commit_module_fork(self, module_id: str, body: dict) -> dict[str, Any]:
        return self.module_forks_service.commit(module_id, body)

    def module_adventures(self, module_id: str) -> dict[str, Any]:
        return modules.module_adventures(self._module_dependencies, module_id)

    def module_lorebooks(self, module_id: str, *, viewer_is_gm: bool = True) -> dict[str, Any]:
        return modules.module_lorebooks(self._module_dependencies, module_id, viewer_is_gm=viewer_is_gm)

    def module_content(
        self, module_id: str, kind: str, key: str, language: str = "",
        *, viewer_is_gm: bool = True,
    ) -> dict[str, Any]:
        return modules.module_content(
            self._module_dependencies, module_id, kind, key, language=language,
            viewer_is_gm=viewer_is_gm,
        )

    def module_compatibility(self, module_id: str) -> dict[str, Any]:
        return modules.module_compatibility(self._module_dependencies, module_id)

    def module_usages(self, module_id: str) -> dict[str, Any]:
        return modules.module_usages(self._module_dependencies, module_id)

    def module_impact_preview(self, module_id: str, *, action: str = "update") -> dict[str, Any]:
        return modules.module_impact_preview(self._module_dependencies, module_id, action=action)

    def _acquisition_runtime_versions(self) -> dict[str, int] | None:
        deps = self._module_dependencies
        registry = getattr(deps, "ruleset_registry", None)
        if registry is None:
            return None
        lister = getattr(registry, "list_runtimes", None)
        if not callable(lister):
            return None
        try:
            runtimes = lister()
        except Exception:  # noqa: BLE001 - non-fatal read-only lookup
            return None
        out: dict[str, int] = {}
        for rt in runtimes or ():
            rt_id = str(getattr(rt, "runtime_id", "") or "").strip()
            raw_ver = getattr(rt, "runtime_version", 1)
            if rt_id and not isinstance(raw_ver, bool):
                try:
                    out[rt_id] = int(raw_ver or 1)
                except (TypeError, ValueError):
                    continue
        return out

    async def _acquisition_store_candidates(
        self,
    ) -> tuple[list[dict[str, Any]], dict[tuple[str, str], tuple[str, dict[str, Any]]], list[dict[str, str]]]:
        stores = self.content_stores
        if stores is None:
            return [], {}, []
        items: list[dict[str, Any]] = []
        raw_map: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        errors: list[dict[str, str]] = []
        try:
            subscriptions = stores.subscriptions()
        except Exception as exc:  # noqa: BLE001 - keep read-only plan non-fatal per store
            return [], {}, [{"store_id": "", "error": str(exc)}]
        for sub in subscriptions:
            store_id = str(sub.get("id") or "").strip()
            store_url = str(sub.get("url") or "").strip()
            if not store_id:
                continue
            try:
                data = await stores.browse(store_id, remember_covers=False)
            except Exception as exc:  # noqa: BLE001 - keep read-only plan non-fatal per store
                errors.append({"store_id": store_id, "error": str(exc)})
                continue
            for row in data.get("entries") or ():
                if not isinstance(row, dict):
                    continue
                pid = str(row.get("id") or "").strip()
                artifact = row.get("artifact") if isinstance(row.get("artifact"), dict) else {}
                items.append({
                    "id": pid,
                    "source_id": store_id,
                    "channel_kind": "static_store",
                    "version": str(row.get("version") or ""),
                    "plugin_type": "content-pack",
                    "trust_level": "community",
                    "installable": row.get("status") == "active",
                    "verification_error": "" if row.get("status") == "active" else str(row.get("status") or ""),
                    "sha256": str(artifact.get("sha256") or ""),
                })
                if pid and store_url:
                    raw_map[(store_id, pid)] = (store_url, row)
        return items, raw_map, errors

    async def plan_module_acquisition(self, body: dict[str, Any]) -> dict[str, Any]:
        """Read-only explainable acquisition plan (F02); never downloads or installs packages."""

        from src.webui.services.acquisition_plan import plan_marketplace_acquisition

        deps = self._module_dependencies

        async def _store_candidates() -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
            items, _raw_map, errors = await self._acquisition_store_candidates()
            return items, errors

        return await plan_marketplace_acquisition(
            plugin_host=deps.plugin_host,
            list_marketplace_plugins=deps.list_marketplace_plugins,
            list_store_candidates=_store_candidates,
            impact_preview=lambda mid: modules.module_impact_preview(deps, mid, action="update"),
            installed_ruleset_versions=self._acquisition_runtime_versions,
            body=body,
        )

    async def execute_module_acquisition(self, body: dict[str, Any]) -> dict[str, Any]:
        """Confirmed grouped acquisition (F03); delegates staging verification & journal rollback."""

        from urllib.parse import urljoin

        from src.plugin_host.package_limits import MAX_PLUGIN_PACKAGE_BYTES
        from src.webui.services.acquisition_execute import (
            execute_grouped_acquisition,
            validate_acquisition_execute_body,
        )
        from src.webui.services.acquisition_plan import AcquisitionPlanRequest, build_acquisition_plan

        request, err = validate_acquisition_execute_body(body)
        if request is None:
            return {"ok": False, "error_code": err, "idempotent_replay": False, "recovery_attempted": False}

        deps = self._module_dependencies
        host = deps.plugin_host
        if host is None or deps.list_marketplace_plugins is None:
            return {
                "ok": False,
                "error_code": "MODULE_MARKETPLACE_UNAVAILABLE",
                "idempotent_replay": False,
                "recovery_attempted": False,
            }

        listing = await deps.list_marketplace_plugins()
        if not isinstance(listing, dict) or not listing.get("ok"):
            return {
                "ok": False,
                "error_code": "MODULE_MARKETPLACE_UNAVAILABLE",
                "idempotent_replay": False,
                "recovery_attempted": False,
            }
        source_meta = listing.get("source") if isinstance(listing.get("source"), dict) else {}
        default_source = str(source_meta.get("id") or "marketplace").strip() or "marketplace"
        candidates = [dict(item) for item in (listing.get("plugins") or ()) if isinstance(item, dict)]
        market_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        for item in candidates:
            manifest = item.get("manifest") if isinstance(item.get("manifest"), dict) else {}
            pid = str(manifest.get("id") or item.get("id") or "").strip()
            src = str(item.get("source_id") or default_source).strip() or default_source
            if pid:
                market_by_key.setdefault((src, pid), item)

        store_items, store_raw_map, _store_errors = await self._acquisition_store_candidates()
        candidates.extend(store_items)

        def _build(
            package_id: str,
            *,
            preferred_source_id: str = "",
            source_choices: dict[str, str] | None = None,
            overwrite: bool = False,
            local_payloads: list[bytes] = (),
        ) -> dict[str, Any]:
            return build_acquisition_plan(
                AcquisitionPlanRequest(
                    package_id=package_id,
                    preferred_source_id=preferred_source_id,
                    source_choices=source_choices or {},
                    overwrite=overwrite,
                    local_payloads=local_payloads,
                ),
                plugin_host=host,
                candidates=candidates,
                impact_preview=lambda mid: modules.module_impact_preview(deps, mid, action="update"),
                installed_ruleset_versions=self._acquisition_runtime_versions,
                default_source=default_source,
            )

        async def _fetch_package(step: dict[str, Any], *, timeout: Any) -> bytes:
            key = (str(step.get("source_id") or default_source), str(step.get("id") or ""))
            if key in market_by_key:
                marketplace = getattr(host, "marketplace", None)
                downloader = getattr(marketplace, "download_release", None)
                if not callable(downloader):
                    raise ValueError("marketplace archive download is unavailable")
                return bytes(await downloader(market_by_key[key], timeout=timeout))
            if key in store_raw_map and self.content_stores is not None:
                store_url, row = store_raw_map[key]
                artifact = row.get("artifact") if isinstance(row.get("artifact"), dict) else {}
                archive_url = urljoin(store_url, str(artifact.get("path") or ""))
                return bytes(await self.content_stores.fetch(
                    archive_url, max_bytes=MAX_PLUGIN_PACKAGE_BYTES, archive=True,
                ))
            raise ValueError(f"candidate not found for {key[0]}:{key[1]}")

        data_dir = Path(getattr(host, "data_dir", "."))
        return await execute_grouped_acquisition(
            request,
            plugin_host=host,
            data_dir=data_dir,
            build_plan=_build,
            fetch_package=_fetch_package,
        )

    def preview_module_import(self, payload: bytes) -> dict[str, Any]:
        if self._plugins is None:
            return error_payload("webui.api.plugin_host_disabled", code="plugin_host_disabled")
        # FIX-01 §3.3：预览与安装共用同一套深度校验（真实解压 + Adventure/catalog
        # 真装载），所以"预览显示 blocker"与"直接 API 安装被拒"结论一致。
        return self._plugins.validate_package(
            payload,
            lambda directory, manifest: modules.preview_module_install(
                self._module_dependencies, manifest, directory=directory,
            ),
        )

    def preview_external_module_import(
        self, payload: bytes, source_name: str = "",
    ) -> dict[str, Any]:
        """Preview a data-only external VTT module; never executes its runtime."""

        return module_import_adapters.preview_external_module_import(
            payload, source_name=source_name,
        )

    def validate_module_package(
        self, directory: Any, manifest: dict[str, Any],
    ) -> None:
        """Install-transaction hook: refuse the package when it has blockers."""

        modules.validate_module_directory(
            self._module_dependencies, directory, manifest,
            require_content_pack=False,
        )

    def guard_module_mutation(
        self,
        plugin_id: str,
        action: str,
        *,
        emergency_revoke: bool = False,
        expected_impact_fingerprint: str = "",
    ) -> None:
        """Package-mutation hook shared by every install/uninstall/disable path."""

        modules.assert_module_action_allowed(
            self._module_dependencies,
            plugin_id,
            action,
            emergency_revoke=emergency_revoke,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    def attach_package_hooks(self, plugin_host: Any) -> None:
        """Wire the FIX-01 install-transaction hooks onto the plugin host.

        单一接线点：bootstrap 与测试共用，保证本地导入 / 市场安装 / 覆盖安装 /
        后台自动更新 / 卸载都经过同一条校验与 bound-save guard。
        """

        plugin_host.set_package_hooks(
            package_validator=self.validate_module_package,
            content_module_guard=self.guard_module_mutation,
        )

    def attach_plugin_ruleset_runtime_source(self, plugin_host: Any) -> dict[str, Any]:
        """T3 组合根接线点：外部规则 runtime 插件 ↔ RulesetRuntimeRegistry。

        构建同步桥、挂到 plugin_host 的生命周期通知上，并立即做一次初始
        同步（启动期 ``discover()`` 早于本接线，不会触发通知）。返回初始
        同步报告（registered/removed/failed），供启动日志与验收记录使用。
        """

        source = PluginRulesetRuntimeSource(self._ruleset_registry)
        plugin_host.set_ruleset_runtime_listener(lambda: source.sync(plugin_host))
        self._plugin_ruleset_runtime_source = source
        return source.sync(plugin_host)

    def adopt_plugin_ruleset_runtime_source(self, previous: "WebAPI") -> None:
        """Transfer source ownership after a model/API-only rebuild commits.

        The registry is deliberately reused by the subsystem factory. Keep the
        existing listener and transports, and prevent teardown of the old API
        from closing the source now owned by its replacement.
        """
        source = getattr(previous, "_plugin_ruleset_runtime_source", None)
        if source is None:
            return
        if self._ruleset_registry is not previous._ruleset_registry:
            raise ValueError("plugin runtime source requires the same ruleset registry")
        self._plugin_ruleset_runtime_source = source
        previous._plugin_ruleset_runtime_source = None

    def close_plugin_ruleset_runtime_source(self) -> None:
        """关闭同步桥持有的全部外部 runtime 子进程（组合根 teardown 调用）。"""

        source = getattr(self, "_plugin_ruleset_runtime_source", None)
        if source is not None:
            source.close()

    async def get_official_announcement(self, language: str = "zh-CN") -> dict[str, Any]:
        return await self._announcements.fetch(language)

    async def hub_preferences(self, language: str = "zh-CN") -> dict[str, Any]:
        return await self._hub_service.preferences(language)

    async def update_hub_preferences(
        self,
        telemetry_enabled: bool,
        legal_acceptance: dict[str, Any] | None = None,
        language: str = "zh-CN",
    ) -> dict[str, Any]:
        return await self._hub_service.update_preferences(
            telemetry_enabled, legal_acceptance, language,
        )

    async def delete_hub_identity(self) -> dict[str, Any]:
        return await self._hub_service.delete_identity()

    async def create_rendezvous_room(self, peer_count: int) -> dict[str, Any]:
        return await self._hub_service.create_rendezvous_room(peer_count)

    async def rendezvous_config(self) -> dict[str, Any]:
        return await self._hub_service.rendezvous_config()

    async def hub_plugin_detail(self, plugin_id: str) -> dict[str, Any]:
        return await self._hub_service.plugin_detail(plugin_id)

    async def hub_plugin_readme(self, plugin_id: str) -> dict[str, Any]:
        return await self._hub_service.plugin_readme(plugin_id)

    async def hub_plugin_ratings(self, plugin_id: str) -> dict[str, Any]:
        return await self._hub_service.plugin_ratings(plugin_id)

    async def set_hub_plugin_like(self, plugin_id: str, liked: bool) -> dict[str, Any]:
        return await self._hub_service.set_plugin_like(plugin_id, liked)

    async def set_hub_plugin_rating(
        self, plugin_id: str, stars: int | None, tags: list[str] | None = None
    ) -> dict[str, Any]:
        return await self._hub_service.set_plugin_rating(plugin_id, stars, tags)

    async def assistant_chat(self, response, messages: list[dict], language: str = "zh-CN") -> None:
        return await assistant.chat_stream(
            self._assistant_dependencies,
            response,
            messages,
            language,
        )

    async def assistant_agent_run(self, owner, messages, language, context, session_id, emit):
        return await self._assistant_agent.run(owner, messages, language, context, session_id, emit)

    def assistant_agent_attach(self, owner, session_id, name, text):
        return self._assistant_agent.attach(owner, session_id, name, text)

    async def assistant_agent_confirm(
        self, owner, session_id, approval_id, plan_digest, approved, emit=None, *, continue_task=None,
    ):
        return await self._assistant_agent.confirm(
            owner, session_id, approval_id, plan_digest, approved, emit=emit, continue_task=continue_task,
        )

    async def assistant_agent_review(self, owner, session_id, draft_id, draft):
        return await self._assistant_agent.review(owner, session_id, draft_id, draft)

    def assistant_agent_session(self, owner, session_id):
        return self._assistant_agent.snapshot(owner, session_id)

    def assistant_agent_capabilities(self, owner, query='', domain='', offset=0, game_key=''):
        return self._assistant_agent.capabilities(
            owner, query, domain, offset, game_key=game_key)

    async def assistant_agent_resume(self, owner, session_id, approval_id, plan_digest, emit=None):
        return await self._assistant_agent.resume(owner, session_id, approval_id, plan_digest, emit=emit)

    def assistant_agent_authorize(self, owner, session_id, mode, scope, domains, max_steps):
        return self._assistant_agent.authorize(owner, session_id, mode, scope, domains, max_steps)

    def assistant_agent_cancel(self, owner, session_id):
        return self._assistant_agent.cancel(owner, session_id)

    def assistant_agent_steer(self, owner, session_id, text):
        return self._assistant_agent.steer(owner, session_id, text)

    async def assistant_agent_plan(self, owner, tool, arguments, session_id=''):
        return await self._assistant_agent.plan(owner, tool, arguments, session_id)

    def assistant_content_operations(self, owner):
        return self._content_recovery.list_operations(owner)

    def game_lorebook_selection(self, owner, game_key):
        return self._game_lorebooks.selection(game_key, owner, owner_authenticated=True)

    async def close_assistant_agent(self):
        await self._assistant_agent.close()

    def list_plugin_types(self) -> dict[str, Any]:
        return plugins.list_plugin_types()

    def list_plugin_ui(self) -> dict[str, Any]:
        describe_action = getattr(getattr(self, "application_actions", None), "describe", None)
        return plugins.list_plugin_ui(plugins.PluginHostDependencies(
            plugin_host=self._plugins,
            describe_action=describe_action if callable(describe_action) else None,
        ))

    def prebuilt_plugin_ui_descriptor(self, plugin_id: str) -> dict[str, Any]:
        return plugins.prebuilt_ui_descriptor(
            plugins.PluginHostDependencies(plugin_host=self._plugins), plugin_id,
        )

    def project_plugin_ui(
        self, plugin_id: str, projection: dict[str, Any],
    ) -> dict[str, Any]:
        describe_action = getattr(getattr(self, "application_actions", None), "describe", None)
        return plugins.project_plugin_ui(
            plugins.PluginHostDependencies(
                plugin_host=self._plugins,
                describe_action=describe_action if callable(describe_action) else None,
            ),
            plugin_id,
            projection,
        )

    async def dispatch_ui_action(
        self, action_name: str, owner_id: str, arguments: Any,
    ) -> dict[str, Any]:
        return await dispatch_ui_action(
            UiActionDependencies(self.application_actions),
            action_name,
            owner_id,
            arguments,
        )

    def list_creator_projects(self, owner_id: str) -> dict[str, Any]:
        return self._creator_projects.list(owner_id)

    def list_creator_worker_jobs(
        self, owner_id: str, project_id: str | None = None,
    ) -> dict[str, Any]:
        return self._creator_worker_jobs.list(owner_id, project_id)

    async def run_creator_worker(
        self,
        owner_id: str,
        project_id: str,
        *,
        expected_revision: int,
        command: list[str],
        cwd: str = ".",
        source_trust: str = "trusted",
        idempotency_key: str | None = None,
        policy: WorkerPolicy | None = None,
    ) -> dict[str, Any]:
        """Run one revision-scoped Creator command and persist its receipt."""

        # 回执上限与执行预算必须同源：输出预算超过 MAX_RESULT_BYTES 会让成功任务
        # 在 complete() 落盘时才失败。stdout/stderr 各自截断到预算，所以预算取
        # 回执上限的一半再减去信封余量，保证两路满载时回执 JSON 仍在限内。
        # 租约必须覆盖执行超时，否则超时收尾必撞租约过期异常。
        worker_policy = policy or WorkerPolicy(output_bytes=MAX_RESULT_BYTES // 2 - 512)
        project = self._creator_projects.read(owner_id, project_id)["project"]
        if project.get("revision") != expected_revision:
            raise ValueError("工程版本已变化，请重新读取后再执行 worker")
        created = self._creator_worker_jobs.create(
            owner_id, project_id, command,
            cwd=cwd, source_trust=source_trust,
            idempotency_key=idempotency_key,
        )
        row = created["job"]
        if created.get("reused") and row.get("status") == "completed":
            return {"ok": True, "reused": True, "job": row, "result": row.get("result")}
        claim = self._creator_worker_jobs.claim(
            owner_id, row["id"],
            lease_seconds=min(int(worker_policy.timeout_seconds) + 30, MAX_LEASE_SECONDS),
        )
        with tempfile.TemporaryDirectory(
            prefix=f"creator-worker-{project_id}-",
            dir=str(self._reg.save_dir.parent),
        ) as workspace_name:
            workspace = Path(workspace_name).resolve()
            for relative, content in (project.get("files") or {}).items():
                target = (workspace / str(relative).replace("\\", "/")).resolve()
                if workspace not in target.parents:
                    self._creator_worker_jobs.fail(
                        owner_id, row["id"], claim["lease_id"], "worker file escaped workspace",
                    )
                    raise ValueError("工程文件路径越界")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(str(content), encoding="utf-8")
            try:
                result = await run_worker(
                    command,
                    project_root=workspace,
                    cwd=cwd,
                    policy=worker_policy,
                    source_trust=source_trust,
                )
            except Exception as exc:
                receipt = self._creator_worker_jobs.fail(
                    owner_id, row["id"], claim["lease_id"], str(exc),
                )
                return {
                    "ok": False,
                    "job": receipt["job"],
                    "error": str(exc),
                    "error_code": "creator_job_failed",
                }
        # 收尾调用自身也可能失败（租约过期 / 回执超限）；此时返回结构化错误，
        # 不让 WorkerJobError 冒泡成路由 409，把回执永久卡在 running。
        last_known = claim["job"]
        try:
            if result.get("status") == "timeout":
                receipt = self._creator_worker_jobs.fail(
                    owner_id, row["id"], claim["lease_id"], "worker timed out", timeout=True,
                )
            else:
                receipt = self._creator_worker_jobs.complete(
                    owner_id, row["id"], claim["lease_id"], result,
                )
        except WorkerJobError as exc:
            return {"ok": False, "job": last_known, "error": str(exc), "error_code": "creator_job_failed"}
        return {"ok": bool(result.get("ok")), "job": receipt["job"], "result": result}

    async def test_creator_tool(
        self,
        owner_id: str,
        project_id: str,
        *,
        expected_revision: int,
        tool: Any,
        arguments: Any = None,
    ) -> dict[str, Any]:
        """Run one JSON-RPC tool call against the project's own tool plugin.

        The author's entrypoint is untrusted code, so the call only runs when a
        sandbox backend was injected at composition; otherwise it fails closed.
        """
        return await run_project_tool_test(
            self._creator_projects, owner_id, project_id,
            expected_revision=expected_revision, tool=tool, arguments=arguments,
            sandbox_backend=self._creator_sandbox_backend,
            base_dir=self._reg.save_dir.parent,
        )

    def create_creator_project(
        self, owner_id: str, name: str, source: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return self._creator_projects.create(owner_id, name, source=source)

    def read_creator_project(self, owner_id: str, project_id: str) -> dict[str, Any]:
        return self._creator_projects.read(owner_id, project_id)

    def inspect_creator_project(self, owner_id: str, project_id: str, *, offset: int = 0,
                                expected_revision: int | None = None,
                                manuscript_only: bool = False) -> dict[str, Any]:
        return self._creator_projects.inspect(
            owner_id, project_id, offset=offset, expected_revision=expected_revision,
            allow_path=is_manuscript_path if manuscript_only else None,
        )

    def read_creator_project_file(self, owner_id: str, project_id: str, *, expected_revision: int,
                                  path: str, offset: int = 0, max_chars: int | None = None,
                                  manuscript_only: bool = False) -> dict[str, Any]:
        allow_path = is_manuscript_path if manuscript_only else None
        allow_text = manuscript_text_allowed if manuscript_only else None
        if max_chars is None:
            return self._creator_projects.read_file(
                owner_id, project_id, expected_revision=expected_revision, path=path, offset=offset,
                allow_path=allow_path, allow_text=allow_text,
            )
        return self._creator_projects.read_file(
            owner_id, project_id, expected_revision=expected_revision, path=path, offset=offset,
            max_chars=max_chars, allow_path=allow_path, allow_text=allow_text,
        )

    def update_creator_project(
        self,
        owner_id: str,
        project_id: str,
        *,
        expected_revision: int,
        files: dict[str, str] | None = None,
        remove: list[str] | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        return self._creator_projects.update(
            owner_id,
            project_id,
            expected_revision=expected_revision,
            files=files,
            remove=remove,
            name=name,
        )

    def undo_creator_project(
        self,
        owner_id: str,
        project_id: str,
        *,
        expected_revision: int,
        to_revision: int | None = None,
    ) -> dict[str, Any]:
        return self._creator_projects.undo(
            owner_id,
            project_id,
            expected_revision=expected_revision,
            to_revision=to_revision,
        )

    def validate_creator_project(self, owner_id: str, project_id: str) -> dict[str, Any]:
        return self._creator_projects.validate(owner_id, project_id)

    def preview_creator_project(self, owner_id: str, project_id: str) -> dict[str, Any]:
        return self._creator_projects.preview(owner_id, project_id)

    def delete_creator_project(self, owner_id: str, project_id: str) -> dict[str, Any]:
        return self._creator_projects.delete(owner_id, project_id)

    def build_creator_project(
        self, owner_id: str, project_id: str, *, expected_revision: int,
    ) -> dict[str, Any]:
        result = self._creator_projects.build(
            owner_id, project_id, expected_revision=expected_revision,
        )
        if not result.get("ok") or self._plugins is None:
            if result.get("ok") and self._plugins is None:
                return error_payload(
                    "webui.api.plugin_host_disabled_package_precheck",
                    code="plugin_host_disabled",
                )
            return result
        payload = result["payload"]
        try:
            checked = self._plugins.validate_package(
                payload, lambda _directory, manifest: {
                    "ok": True,
                    "id": str(manifest.get("id") or ""),
                    "version": str(manifest.get("version") or ""),
                },
            )
        except ValueError as exc:
            return {
                "ok": False,
                "error": str(exc),
                "error_code": "creator_package_invalid",
                "project_id": result["project_id"],
                "revision": result["revision"],
                "digest": result["digest"],
            }
        return {key: value for key, value in result.items() if key != "payload"} | {
            "validation": checked,
            "payload": payload,
        }

    def prepare_creator_playtest(
        self, owner_id: str, project_id: str, *, expected_revision: int,
        adventure_id: str, language: str,
    ) -> dict[str, Any]:
        from src.plugin_host.contributions import ContributionDeclarationError

        built = self._creator_projects.build(owner_id, project_id, expected_revision=expected_revision)
        if not built.get("ok"):
            return built
        if self._plugins is None:
            return error_payload("webui.api.plugin_host_disabled_package_precheck", code="plugin_host_disabled")
        try:
            prepared = self._plugins.validate_package(built["payload"], lambda directory, manifest:
                creator_playtest.prepare_snapshot(
                    self.data_dir, directory, manifest, source_id=built["artifact_sha256"],
                    adventure_id=adventure_id, language=language,
                ))
        except ContributionDeclarationError:
            return {
                **error_payload(
                    "webui.services.creator_playtest.global_contributions",
                    code="playtest_global_contributions",
                ),
                "revision": built["revision"],
            }
        return {**prepared, "revision": built["revision"], "manifest": built["manifest"]}

    def prepare_creator_submission(
        self, owner_id: str, project_id: str, *, expected_revision: int,
    ) -> dict[str, Any]:
        """Return release metadata only; uploading remains an explicit user action."""

        result = self.build_creator_project(
            owner_id, project_id, expected_revision=expected_revision,
        )
        if not result.get("ok"):
            return result
        manifest = result.get("manifest") if isinstance(result.get("manifest"), dict) else {}
        version = str(manifest.get("version") or "0.0.0")
        return {
            key: value for key, value in result.items() if key not in {"payload"}
        } | {
            "submission": {
                "filename": result.get("filename", ""),
                "release_tag": f"v{version}",
                "artifact_sha256": result.get("artifact_sha256", ""),
                "revision": result.get("revision"),
                "requires_manual_upload": True,
                "requires_user_review": True,
            },
        }

    async def install_creator_project(
        self, owner_id: str, project_id: str, *, expected_revision: int,
    ) -> dict[str, Any]:
        """把当前工程构建产物直接装进本机插件目录（作者自装）。

        走与发布/市场安装完全相同的宿主安装通道（含深度包校验与收据），
        overwrite=True 让反复改稿后的重装更新本地版本。
        """
        result = self.build_creator_project(
            owner_id, project_id, expected_revision=expected_revision,
        )
        if not result.get("ok"):
            return {key: value for key, value in result.items() if key != "payload"}
        installed = await self.install_plugin(result["payload"], overwrite=True)
        return {
            key: value for key, value in result.items() if key != "payload"
        } | {"install": installed}

    def list_speech_voices(self, *, include_personal: bool = True) -> dict[str, Any]:
        return self._web_speech.list_voices(include_personal=include_personal)

    def list_personal_speech_profiles(self) -> dict[str, Any]:
        return self._web_speech.list_personal_profiles()

    def save_personal_speech_profile(
        self,
        profile_id: str,
        values: dict[str, Any],
        *,
        file_data: str = "",
        file_name: str = "",
    ) -> dict[str, Any]:
        return self._web_speech.save_personal_profile(
            profile_id,
            values,
            file_data=file_data,
            file_name=file_name,
        )

    def delete_personal_speech_profile(self, profile_id: str) -> dict[str, Any]:
        return self._web_speech.delete_personal_profile(profile_id)

    async def synthesize_speech(
        self,
        game_key: str,
        user_id: str,
        text: str,
        voice: str = "",
        language: str = "zh-CN",
        speed: float = 1.0,
        owner: bool = False,
    ):
        return await self._web_speech.synthesize(
            game_key, user_id, text, voice, language, speed, owner,
        )

    async def test_speech(
        self,
        text: str,
        voice: str = "",
        language: str = "zh-CN",
        speed: float = 1.0,
    ):
        return await self._web_speech.test_synthesis(
            text, voice, language, speed,
        )

    async def preview_speech(
        self,
        voice: str = "",
        language: str = "zh-CN",
        speed: float = 1.0,
        *,
        include_personal: bool = True,
    ):
        return await self._web_speech.preview_voice(
            voice, language, speed, include_personal=include_personal,
        )

    def local_tts_status(self) -> dict[str, Any]:
        return self._web_speech.local_tts_status()

    async def install_local_tts(self, *, custom_source_url: str = "") -> dict[str, Any]:
        return await self._web_speech.install_local_tts(custom_source_url=custom_source_url)

    def uninstall_local_tts(self) -> dict[str, Any]:
        return self._web_speech.uninstall_local_tts()

    async def install_local_tts_runtime(self) -> dict[str, Any]:
        return await self._web_speech.install_local_tts_runtime()

    async def refresh_speech_voices(self) -> dict[str, Any]:
        return await self._web_speech.refresh_remote_voices()

    async def transcribe_speech(
        self,
        game_key: str,
        user_id: str,
        audio: bytes,
        content_type: str,
        language: str = "",
        owner: bool = False,
    ):
        return await self._web_asr.transcribe(
            game_key, user_id, audio, content_type, language, owner,
        )

    async def test_transcription(self, audio: bytes, content_type: str, language: str = ""):
        return await self._web_asr.test_transcription(
            audio, content_type, language,
        )

    async def rescan_plugins(self) -> dict[str, Any]:
        return await plugins.rescan_plugins(self._plugin_host_dependencies)

    def publish_tunnel_url(self, plugin_id: str, url: str) -> dict[str, Any]:
        return tunnel.publish_tunnel_url(self._tunnel_dependencies, plugin_id, url)

    def release_tunnel_url(self, plugin_id: str) -> dict[str, Any]:
        return tunnel.release_tunnel_url(self._tunnel_dependencies, plugin_id)

    def tunnel_status(self) -> dict[str, Any]:
        return tunnel.tunnel_status(self._tunnel_dependencies)

    def authenticate_plugin_token(self, token: str) -> dict[str, Any] | None:
        """校验插件进程内部 Token，返回插件身份（复用 plugin_host）。"""
        if not self._plugins:
            return None
        return self._plugins.authenticate_api_token(token)

    def plugin_detail(self, plugin_id: str) -> dict[str, Any]:
        return plugins.plugin_detail(self._plugin_host_dependencies, plugin_id)

    def read_plugin_docs(self, plugin_id: str, *, locale: str = "") -> dict[str, Any]:
        return plugins.read_plugin_docs(self._plugin_host_dependencies, plugin_id, locale=locale)

    def legacy_game_allows_plugin(self, plugin_id: str) -> bool:
        return plugins.legacy_game_allows_plugin(self._plugin_host_dependencies, plugin_id)

    def plugin_rulebook_accessible_for_game(
        self, plugin_id: str, *, is_legacy: bool = False,
    ) -> bool:
        return plugins.plugin_rulebook_accessible_for_game(
            self._plugin_host_dependencies, plugin_id, is_legacy=is_legacy,
        )

    def list_plugin_rulebooks(self, plugin_id: str, *, viewer_is_gm: bool = False) -> dict[str, Any]:
        return plugins.list_plugin_rulebooks(
            self._plugin_host_dependencies, plugin_id, viewer_is_gm=viewer_is_gm,
        )

    def read_plugin_rulebook(
        self, plugin_id: str, book_id: str, *, viewer_is_gm: bool = False,
    ) -> dict[str, Any]:
        return plugins.read_plugin_rulebook(
            self._plugin_host_dependencies, plugin_id, book_id,
            viewer_is_gm=viewer_is_gm,
        )

    @staticmethod
    def _revoke_summary(preview: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, int]]:
        exact = list(preview.get("exact_games") or [])
        conservative = list(preview.get("conservative_games") or [])
        lock_only = list(preview.get("lock_only_games") or [])
        seen: set[str] = set()
        merged: list[dict[str, Any]] = []
        for group_name, items in (
            ("exact", exact),
            ("conservative", conservative),
            ("legacy_lock_only", lock_only),
        ):
            for row in items:
                key = str(row.get("game_key") or "")
                if key and key in seen:
                    continue
                if key:
                    seen.add(key)
                merged.append({**row, "impact_kind": group_name})
        return merged, {
            "exact_count": len(exact),
            "conservative_count": len(conservative),
            "lock_only_count": len(lock_only),
        }

    async def update_plugin_config(
        self,
        plugin_id: str,
        changes: dict[str, Any],
        *,
        emergency_revoke: bool = False,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        disabling = changes.get("enabled") is False
        affected_on_revoke: list[dict[str, Any]] = []
        affected_summary: dict[str, int] = {}
        if disabling:
            if emergency_revoke:
                preview = modules.module_impact_preview(
                    self._module_dependencies, plugin_id, action="disable",
                )
                affected_on_revoke, affected_summary = self._revoke_summary(preview)
            else:
                modules.assert_module_action_allowed(
                    self._module_dependencies,
                    plugin_id,
                    "disable",
                    expected_impact_fingerprint=expected_impact_fingerprint,
                )
        result = await plugins.update_plugin_config(
            self._plugin_lifecycle_dependencies,
            plugin_id,
            changes,
            emergency_revoke=emergency_revoke,
            expected_impact_fingerprint=expected_impact_fingerprint,
            enforce_guard=disabling,
        )
        if result.get("ok"):
            # FIX-07：启用/禁用会改变模块贡献的内容 → 立刻刷新来源与 catalog 链，
            # 否则"启用模组后马上开局"会解析不到它的冒险（解析不得依赖
            # "碰巧同步过 registry"，与 §3.6 同一原则）。
            self.refresh_content_sources()
            if disabling and emergency_revoke:
                result["emergency_revoked"] = True
                result["affected_games"] = affected_on_revoke
                result["affected_summary"] = affected_summary
        return result

    async def control_plugin(
        self,
        plugin_id: str,
        action: str,
        *,
        emergency_revoke: bool = False,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        stopping = action == "stop"
        affected_on_revoke: list[dict[str, Any]] = []
        affected_summary: dict[str, int] = {}
        if stopping:
            if emergency_revoke:
                preview = modules.module_impact_preview(
                    self._module_dependencies, plugin_id, action="stop",
                )
                affected_on_revoke, affected_summary = self._revoke_summary(preview)
            else:
                modules.assert_module_action_allowed(
                    self._module_dependencies,
                    plugin_id,
                    "stop",
                    expected_impact_fingerprint=expected_impact_fingerprint,
                )
        result = await plugins.control_plugin(
            self._plugin_lifecycle_dependencies,
            plugin_id,
            action,
            emergency_revoke=emergency_revoke,
            expected_impact_fingerprint=expected_impact_fingerprint,
            enforce_guard=stopping,
        )
        if result.get("ok"):
            self.refresh_content_sources()
            if stopping and emergency_revoke:
                result["emergency_revoked"] = True
                result["affected_games"] = affected_on_revoke
                result["affected_summary"] = affected_summary
        return result

    async def install_plugin(
        self,
        payload: bytes,
        overwrite: bool = False,
        expected_plugin_type: str = "",
        *,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        result = await plugins.install_plugin(
            self._plugin_lifecycle_dependencies,
            payload,
            overwrite,
            expected_plugin_type=expected_plugin_type,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )
        if result.get("ok"):
            self.refresh_content_sources()
        return result

    async def install_plugin_group(
        self,
        payloads: list[bytes],
        overwrite: bool = False,
        *,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        result = await plugins.install_plugin_group(
            self._plugin_lifecycle_dependencies,
            payloads,
            overwrite,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )
        if result.get("ok"):
            self.refresh_content_sources()
        return result

    async def list_plugin_marketplace(self) -> dict[str, Any]:
        return await plugins.list_plugin_marketplace(
            self._plugin_host_dependencies,
        )

    async def install_marketplace_plugin(
        self,
        plugin_id: str,
        overwrite: bool = False,
        expected_plugin_type: str = "",
        *,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        result = await plugins.install_marketplace_plugin(
            self._plugin_lifecycle_dependencies,
            plugin_id,
            overwrite,
            expected_plugin_type=expected_plugin_type,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )
        if result.get("ok"):
            self.refresh_content_sources()
        return result

    async def import_module(
        self,
        payload: bytes,
        overwrite: bool = False,
        *,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        """Install a local content-module package through the canonical host.

        FIX-01 §3.1：模组安装面只接受 data-only content-pack——类型门在服务端
        package inspection 之后强制（前端分类不可信）。
        """

        return await self.install_plugin(
            payload,
            overwrite,
            expected_plugin_type=modules.MODULE_PLUGIN_TYPE,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    async def install_marketplace_module(
        self,
        module_id: str,
        overwrite: bool = False,
        *,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        """Install a marketplace content module through the canonical host."""

        return await self.install_marketplace_plugin(
            module_id,
            overwrite,
            expected_plugin_type=modules.MODULE_PLUGIN_TYPE,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    async def update_marketplace_plugin(
        self,
        plugin_id: str,
        *,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        modules.assert_module_action_allowed(
            self._module_dependencies,
            plugin_id,
            "update",
            expected_impact_fingerprint=expected_impact_fingerprint,
        )
        result = await plugins.update_marketplace_plugin(
            self._plugin_lifecycle_dependencies,
            plugin_id,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )
        if result.get("ok"):
            # 与市场安装 / 覆盖安装一致：新版本的内容和冒险立刻可解析。
            self.refresh_content_sources()
        return result

    async def uninstall_plugin(
        self,
        plugin_id: str,
        delete_data: bool = False,
        *,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        modules.assert_module_action_allowed(
            self._module_dependencies,
            plugin_id,
            "uninstall",
            expected_impact_fingerprint=expected_impact_fingerprint,
        )
        result = await plugins.uninstall_plugin(
            self._plugin_lifecycle_dependencies,
            plugin_id,
            delete_data,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )
        if result.get("ok"):
            self.refresh_content_sources()
        return result

    def list_plugin_mirrors(self) -> dict[str, Any]:
        return plugins.list_plugin_mirrors(self._plugin_host_dependencies)

    def add_plugin_mirror(self, data: dict[str, Any]) -> dict[str, Any]:
        return plugins.add_plugin_mirror(self._plugin_host_dependencies, data)

    def update_plugin_mirror(self, mirror_id: str, data: dict[str, Any]) -> dict[str, Any]:
        return plugins.update_plugin_mirror(
            self._plugin_host_dependencies, mirror_id, data,
        )

    def delete_plugin_mirror(self, mirror_id: str) -> dict[str, Any]:
        return plugins.delete_plugin_mirror(
            self._plugin_host_dependencies, mirror_id,
        )

    async def test_plugin_mirror(self, mirror_id: str = "") -> dict[str, Any]:
        return await plugins.test_plugin_mirror(
            self._plugin_host_dependencies, mirror_id,
        )

    def clear_plugin_card_cache(self, plugin_id: str) -> dict[str, Any]:
        return plugins.clear_plugin_card_cache(
            self._plugin_host_dependencies, plugin_id,
        )

    def list_plugin_contributions(self, kind: str = "") -> dict[str, Any]:
        return plugins.list_plugin_contributions(
            self._plugin_host_dependencies, kind,
        )

    def list_plugin_themes(self) -> dict[str, Any]:
        return plugins.list_plugin_themes(self._plugin_host_dependencies)

    def list_plugin_tools(self) -> dict[str, Any]:
        return plugins.list_plugin_tools(self._plugin_host_dependencies)

    async def invoke_plugin_tool(
        self,
        plugin_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await plugins.invoke_plugin_tool(
            self._plugin_host_dependencies,
            plugin_id,
            tool_name,
            arguments,
            context,
        )

    def list_plugin_content(self, kind: str = "", world_id: str = "", rule_id: str = "", language: str = "") -> dict[str, Any]:
        return plugins.list_plugin_content(
            self._plugin_host_dependencies,
            kind,
            world_id,
            rule_id,
            language,
        )

    def sync_plugin_lorebooks(self) -> dict[str, Any]:
        """同步已启用插件的世界模板世界书到世界书库（幂等）。"""
        return plugins.sync_plugin_lorebooks(self._plugin_content_dependencies)

    def cleanup_plugin_lorebook(self, plugin_id: str) -> dict[str, Any]:
        """删除某插件灌入的、未被用户改动的世界书条目。"""
        return plugins.cleanup_plugin_lorebook(
            self._plugin_content_dependencies, plugin_id,
        )

    def import_plugin_content(
        self,
        kind: str,
        resource_id: str,
        plugin_id: str = "",
        target_world_id: str = "",
        overwrite: bool = False,
        target_book_id: str = "",
    ) -> dict[str, Any]:
        return plugins.import_plugin_content(
            self._plugin_content_dependencies,
            kind,
            resource_id,
            plugin_id,
            target_world_id,
            overwrite,
            target_book_id=target_book_id,
        )

    def import_all_plugin_content(
        self,
        plugin_id: str,
        target_world_id: str = "",
        target_book_id: str = "",
    ) -> dict[str, Any]:
        return plugins.import_all_plugin_content(
            self._plugin_content_dependencies,
            plugin_id,
            target_world_id,
            target_book_id=target_book_id,
        )

    def export_content_pack(
        self,
        plugin_id: str,
        name: str,
        version: str,
        description: str,
        world_id: str = "",
        card_ids: list[str] | None = None,
        rule_id: str = "",
        flat: bool = False,
        include_portraits: bool = True,
        include_scene_images: bool = True,
        world_scene_image: dict[str, Any] | None = None,
        rule_scene_image: dict[str, Any] | None = None,
        include_map: bool = True,
        map_background: dict[str, Any] | None = None,
        map_icons: list[dict[str, Any]] | None = None,
        language: str = "",
        adventure_ids: list[str] | None = None,
        lorebook_ids: list[str] | None = None,
        adventure_refs: list[dict[str, str]] | None = None,
        cover_data: str = "",
        cover_filename: str = "",
        supported_locales: list[str] | None = None,
        *,
        license: str = "",
        license_text: str = "",
    ) -> dict[str, Any]:
        return plugins.export_content_pack(
            self._plugin_export_dependencies,
            plugin_id, name, version, description, world_id, card_ids, rule_id, flat,
            include_portraits, include_scene_images, world_scene_image, rule_scene_image,
            include_map, map_background, map_icons, language,
            adventure_ids, lorebook_ids, adventure_refs,
            cover_data=cover_data, cover_filename=cover_filename,
            supported_locales=supported_locales,
            license=license, license_text=license_text,
        )

    def package_content_map(
        self,
        plugin_id: str,
        pack_name: str,
        world: dict[str, Any],
        entries: list[dict[str, Any]],
        files: dict[str, str | bytes],
        *,
        background_selection: dict[str, Any] | None = None,
        icon_uploads: list[dict[str, Any]] | None = None,
    ):
        """Package map contributions through the WebAPI cross-domain facade."""
        return content_pack_maps.package_content_map(
            self._content_map_dependencies,
            plugin_id,
            pack_name,
            world,
            entries,
            files,
            background_selection=background_selection,
            icon_uploads=icon_uploads,
        )

    def plugin_asset_path(self, plugin_id: str, relative_path: str) -> Path:
        return plugins.plugin_asset_path(
            self._plugin_host_dependencies, plugin_id, relative_path,
        )

    async def check_updates(self, include_prerelease: bool | None = None) -> dict[str, Any]:
        return await self._system.check_updates(include_prerelease)

    def runtime_log_status(self) -> dict[str, Any]:
        return self._system.runtime_log_status()

    def clear_runtime_logs(self) -> dict[str, Any]:
        return self._system.clear_runtime_logs()

    def export_runtime_logs(self) -> tuple[bytes, int]:
        return self._system.export_runtime_logs()

    def _load_world_template(self, world_id: str, language: str = "") -> dict[str, Any] | None:
        return rule_loading.load_world_template(self._worlds_dir, self._plugins, world_id, language)

    def _load_rule_for_game(self, inst) -> RuleSystem | None:
        return rule_loading.load_rule_for_game(
            inst, self._worlds_dir, self._load_world_template, self._load_rule_by_id,
        )

    def _resolve_ruleset_check(self, instance: Any, uid: str, check: dict[str, Any]):
        return rule_loading.resolve_ruleset_check(self._load_runtime_for_game, instance, uid, check)

    def _ruleset_check_options(self, instance: Any, uid: str) -> dict[str, Any] | None:
        """G4：这套规则允许这个角色做哪些属性/技能检定。

        返回值是三态，因为"不支持检定"和"支持但没有词表"是两件事：

        - ``None``：运行时没有 ``resolve_ability_check``，本规则根本不能检定
          → 工具必须拒绝（否则会建出一条玩家掷不动的待掷请求）。
        - ``{}``：能检定但没声明词表 → 工具跳过预检，交给服务/结算。
        - ``{abilities, skills}``：词表由规则集回答。

        工具不内置 6 属性 / 18 技能：那是 dnd2024 的形状，写进 `games` 域就会
        让别的规则集看见 D&D 的词表。
        """

        try:
            runtime = self._load_runtime_for_game(instance)
        except Exception:  # noqa: BLE001 - 解析失败等于没有这个能力
            return None
        if not callable(getattr(runtime, "resolve_ability_check", None)):
            return None
        hook = getattr(runtime, "ability_check_options", None)
        return hook(instance, uid) if callable(hook) else {}

    def _ruleset_condition_catalog(self, instance: Any) -> list[dict[str, Any]]:
        """The states a GM may hand out in this game, as its ruleset defines them.

        与人类 GM 面板同源：都读 `gameplay_view` 的 `condition_catalog`，所以
        目录只有一份投影。runtime 没有这个投影时返回空表——工具据此拒绝
        "施加"，而不是凭空的通用条件清单冒充规则书。
        """

        try:
            runtime = self._load_runtime_for_game(instance)
        except Exception:  # noqa: BLE001 - 解析失败等于没有目录
            return []
        view = getattr(runtime, "gameplay_view", None)
        if not callable(view):
            return []
        try:
            projection = view(instance, viewer_id="", viewer_is_gm=True) or {}
        except Exception:  # noqa: BLE001 - 投影失败不编造目录
            return []
        combat = projection.get("combat") or {}
        return [row for row in (combat.get("condition_catalog") or []) if isinstance(row, dict)]

    def _ruleset_agent_tools(self, deps: Any, runtime_id: str) -> tuple[Any, ...]:
        """One runtime's tools; a runtime without a builder offers none."""

        builder = _ruleset_tool_builders().get(str(runtime_id))
        return tuple(builder(deps, runtime_id)) if builder else ()

    def _agent_ruleset_runtime_ids(self) -> tuple[str, ...]:
        return rule_loading.AGENT_RULESET_RUNTIME_IDS

    def _visible_ruleset_domains(self, owner: str, context: dict) -> frozenset[str]:
        return rule_loading.visible_ruleset_domains(
            self._reg.get, self._load_runtime_for_game, self._ruleset_agent_domains, owner, context,
        )

    def visible_ruleset_domains(self, owner: str, context: dict) -> frozenset[str]:
        """Public wrapper for server-proven ruleset domain visibility (no private penetration)."""
        return self._visible_ruleset_domains(owner, context)

    def _load_runtime_for_game(self, inst):
        return rule_loading.load_runtime_for_game(inst, self._load_rule_for_game, self._ruleset_registry)

    def _queue_adventure_reward_intents(
        self, instance: Any, intents: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        return adventure_rewards.queue_adventure_reward_intents(instance, intents)

    def _load_rule_by_id(self, rule_id: str, language: str = "") -> RuleSystem | None:
        return rule_loading.load_rule_by_id(self._rules_dir, self._plugins, rule_id, language)

    # ---- 游戏总览 ----

    def list_games(self) -> dict[str, Any]:
        return game_queries.list_games(self._game_query_dependencies)

    def game_detail(
        self,
        game_key: str,
        viewer_uid: str = "",
        viewer_is_gm: bool = False,
    ) -> dict[str, Any] | None:
        return game_queries.game_detail(
            self._game_query_dependencies,
            game_key,
            viewer_uid,
            viewer_is_gm,
        )

    def tactical_scene_read(
        self, game_key: str, viewer: Viewer, scene_id: str | None = None,
    ) -> dict[str, Any]:
        return tactical_scene_read_service.tactical_scene_read(
            self._tactical_scene_read_dependencies, game_key, viewer, scene_id,
        )

    def tactical_scene_list(self, game_key: str, viewer: Viewer) -> dict[str, Any]:
        return tactical_scene_read_service.tactical_scene_list(
            self._tactical_scene_read_dependencies, game_key, viewer,
        )

    async def tactical_scene_apply(
        self, game_key: str, viewer: Viewer, op: dict,
        *, expected_revision: Any, broadcast: Any = None,
    ) -> dict[str, Any]:
        return await tactical_scene_ops_service.apply_tactical_scene_op(
            self._tactical_scene_ops_dependencies, game_key, viewer, op,
            expected_revision=expected_revision,
            broadcast=self._write_broadcast(broadcast),
        )

    async def tactical_scene_materialize(
        self, game_key: str, viewer: Viewer, *, scene_ref: str, activate: bool = True, broadcast: Any = None,
    ) -> dict[str, Any]:
        return await portable_scene_import_service.materialize_adventure_scene(
            self._tactical_scene_ops_dependencies, self._adventure_runtime_dependencies.resolve_binding,
            game_key, viewer, scene_ref=scene_ref, activate=activate, broadcast=self._write_broadcast(broadcast),
        )

    async def propose_tactical_scene(self, game_key: str, viewer: Viewer, *, hint: str = "") -> dict[str, Any]:
        service = tactical_scene_proposal_service
        return await service.propose_tactical_scene(
            service.TacticalSceneProposalDependencies(
                get_instance=self.get_game_instance, generate_text=self.generate_text,
            ),
            game_key, viewer, hint=hint,
        )

    async def convert_map_background_to_tactical_scene(
        self, game_key: str, viewer: Viewer, *, intent: Any, broadcast: Any = None,
    ) -> dict[str, Any]:
        return await map_scene_conversion.convert_map_background_to_scene(
            self._tactical_scene_ops_dependencies, self.resolve_map_background_file,
            game_key, viewer, intent=intent, broadcast=self._write_broadcast(broadcast),
            resolve_background_asset=self.resolve_map_background_asset_ref)

    def foundry_import_preview(
        self, game_key: str, viewer: Viewer, scene: Any, *, source_version: Any,
    ) -> dict[str, Any]:
        return foundry_import_service.preview(
            self._foundry_import_dependencies, game_key, viewer, scene,
            source_version=source_version,
        )

    async def foundry_import_commit(
        self, game_key: str, viewer: Viewer, plan: Any, *,
        plan_digest: Any, policies: Any, operation_id: Any, broadcast: Any = None,
    ) -> dict[str, Any]:
        return await foundry_import_service.commit(
            self._foundry_import_dependencies, game_key, viewer, plan,
            plan_digest=plan_digest, policies=policies,
            operation_id=operation_id,
            broadcast=self._write_broadcast(broadcast),
        )

    def attach_connection_pool(self, pool: Any) -> None:
        """组合根接线点：Agent 写路径与 HTTP 写共用同一个 SSE 广播器。

        bootstrap 在创建 api 与连接池之后调用。Agent 动作没有 transport，拿不到
        ``request.app``，所以广播器只能在这里晚绑定。传 None 只清除接线；未接线
        时 Agent 写照常落库，只是不广播。
        """

        self._connection_pool = pool

    def _write_broadcast(self, broadcast: Any) -> Any:
        """显式传入的广播器优先，否则回落到组合根接线的连接池。"""

        if broadcast is not None:
            return broadcast
        pool = self._connection_pool
        return pool.broadcast if pool is not None else None

    def gameplay_view(self, game_key: str, viewer_uid: str, viewer_is_gm: bool = False) -> dict[str, Any]:
        """Project an owner-supplied non-TRPG gameplay view.

        This boundary deliberately does not infer a provider from the mode
        name or fall back to the narrative TRPG view.  Built-in narrative
        modes keep their existing endpoint; external providers are registered
        explicitly by the composition root.
        """

        instance = self.get_game_instance(game_key)
        if instance is None:
            return {"ok": False, "code": "GAME_NOT_FOUND", "read_only": True}
        mode_id = str(adventure_runtime_state.play_mode(instance) or "free")
        result = project_gameplay_view(
            self._gameplay_providers,
            mode_id,
            instance,
            str(viewer_uid or ""),
            viewer_is_gm=bool(viewer_is_gm),
        )
        if result.get("ok") and isinstance(result.get("view"), dict):
            view = dict(result["view"])
            raw_ui = view.get("ui")
            if raw_ui is not None:
                try:
                    from src.webui.ui_extension_probe import (
                        normalize_declarative_descriptor,
                        project_declarative_descriptor,
                    )

                    descriptor = normalize_declarative_descriptor(raw_ui)
                    view["ui"] = project_declarative_descriptor(descriptor, view)
                except (TypeError, ValueError) as exc:
                    return {
                        "ok": False,
                        "code": "GAMEPLAY_VIEW_UNAVAILABLE",
                        "mode_id": mode_id,
                        "read_only": True,
                        "diagnostic": str(exc),
                    }
            result["view"] = view
        return result

    async def gameplay_action(
        self,
        game_key: str,
        viewer_uid: str,
        viewer_is_gm: bool,
        action: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        instance = self.get_game_instance(game_key)
        if instance is None:
            return {"ok": False, "code": "GAME_NOT_FOUND"}
        mode_id = str(adventure_runtime_state.play_mode(instance) or "free")
        try:
            result = await self._gameplay_providers.dispatch_action(
                mode_id, instance, str(viewer_uid or ""), bool(viewer_is_gm), action, arguments,
            )
        except (KeyError, TypeError, ValueError) as exc:
            return {
                "ok": False,
                "code": "GAMEPLAY_ACTION_UNAVAILABLE",
                "error_code": "GAMEPLAY_ACTION_UNAVAILABLE",
                "mode_id": mode_id,
                "error": str(exc),
            }
        return {"ok": True, "mode_id": mode_id, "result": result}

    def gameplay_slot(
        self, game_key: str, viewer_uid: str, viewer_is_gm: bool, slot: str,
    ) -> dict[str, Any]:
        """Project an owner-defined create/character/GM slot for a bound mode."""

        instance = self.get_game_instance(game_key)
        if instance is None:
            return {"ok": False, "code": "GAME_NOT_FOUND", "read_only": True}
        mode_id = str(adventure_runtime_state.play_mode(instance) or "free")
        try:
            self._gameplay_providers.validate_instance(mode_id, instance)
            view = self._gameplay_providers.project_slot(
                mode_id, instance, str(viewer_uid or ""), bool(viewer_is_gm), slot,
            )
        except (KeyError, TypeError, ValueError) as exc:
            return {
                "ok": False,
                "code": "GAMEPLAY_SLOT_UNAVAILABLE",
                "mode_id": mode_id,
                "slot": slot,
                "read_only": True,
                "diagnostic": str(exc),
            }
        return {
            "ok": True,
            "mode_id": mode_id,
            "slot": slot,
            "read_only": bool(view.get("read_only", False)),
            "view": view,
        }

    def game_adventure_projection(
        self, game_key: str, *, viewer_is_gm: bool, viewer_uid: str = "",
    ) -> dict[str, Any] | None:
        """Read the bound adventure through the viewer-safe projection seam."""

        instance = self.get_game_instance(game_key)
        if instance is None:
            return None
        self._sync_plugin_adventure_sources()
        return adventures.game_adventure_projection(
            self._adventure_dependencies, instance, viewer_is_gm=viewer_is_gm, viewer_uid=viewer_uid, game_key=game_key,
        )

    def game_adventure_reveal_image(self, game_key: str, viewer: Any, ref: str) -> Path | None:
        instance = self.get_game_instance(game_key)
        return adventures.game_reveal_image(self._adventure_dependencies, instance, viewer_is_gm=viewer.is_gm, viewer_uid=viewer.uid, viewer_is_member=viewer.is_member, ref=ref) if instance is not None else None

    def get_game_instance(self, game_key: str):
        """Resolve a public game key without exposing registry/parser internals."""

        return self._reg.get(_parse_game_key(game_key))

    def game_profile_catalog(self):
        from src.game_profiles.registry import catalog
        return {'ok': True, 'profiles': catalog()}

    async def create_profile_game(self, body):
        return await self._profile_games.create(body)

    def game_profile_view(self, game_key, uid, is_gm, actor_uid=''):
        return self._profile_games.view(self.get_game_instance(game_key), uid, is_gm, actor_uid)

    async def submit_profile_action(self, game_key, uid, is_gm, body):
        instance = self.get_game_instance(game_key)
        if instance is None: raise ValueError('game does not exist')
        return await self._profile_games.act(instance, uid, is_gm, body)

    def manual_roll_requests(self, game_key: str, user_id: str, *, is_gm: bool = False):
        return self._manual_rolls.list(game_key, user_id, is_gm=is_gm)

    async def create_manual_roll_request(self, game_key, user_id, body, *, is_gm: bool = False):
        return await self._manual_rolls.create(game_key, user_id, body, is_gm=is_gm)

    async def resolve_manual_roll_request(self, game_key, user_id, request_id, body, *, is_gm: bool = False):
        return await self._manual_rolls.resolve(game_key, user_id, request_id, body, is_gm=is_gm)

    async def cancel_manual_roll_request(self, game_key, user_id, request_id, body, *, is_gm: bool = False):
        return await self._manual_rolls.cancel(game_key, user_id, request_id, body, is_gm=is_gm)

    async def quick_manual_roll(self, game_key, user_id, body, *, is_gm: bool = False):
        return await self._manual_rolls.quick_roll(game_key, user_id, body, is_gm=is_gm)

    async def reveal_check(self, game_key: str, check_id: str, user_id: str):
        return await self._check_reveals.reveal(game_key, check_id, user_id)

    async def issue_seat_token(
        self, game_key: str, uid: str, *, requester_uid: str, owner: bool, rotate: bool = False,
        bound_sessions: int = 0, check_token: str = "",
    ) -> dict:
        return await self._seat_tokens.issue_for_gm(
            game_key, uid, requester_uid=requester_uid, owner=owner, rotate=rotate,
            bound_sessions=bound_sessions, check_token=check_token,
        )

    async def claim_seat_token(self, game_key: str, *, session_uid: str) -> dict:
        return await self._seat_tokens.claim(game_key, session_uid=session_uid)

    async def save_game_instance(self, instance) -> None:
        """Persist an already-authorized aggregate through the application facade."""

        await self._reg.save(instance)

    async def generate_game_swipe(self, instance, round_number: int, *, guidance: str = "", temp_offset: float = 0.0) -> str:
        """Generate an alternate narration without exposing the command handler."""

        return await self._handler.generate_swipe(instance, round_number, guidance=guidance, temp_offset=temp_offset)

    def saved_game_access(self, game_key: str) -> dict[str, Any]:
        return self._game_packages.saved_game_access(game_key)

    def save_package_state_path(self, game_key: str) -> Path:
        return self._reg.save_package_state_path(_parse_game_key(game_key))

    def export_game_package(self, game_key: str) -> dict[str, Any]:
        return self._game_packages.export_game_package(game_key)

    async def import_game_package(self, payload: bytes) -> dict[str, Any]:
        return await self._game_packages.import_game_package(payload)

    def delete_game(self, game_key: str) -> dict[str, Any]:
        return self._game_lifecycle.delete_game(game_key)

    async def get_bot_bind_token(self, game_key: str, rotate: bool = False) -> dict[str, Any]:
        return await self._bot_access.get_bind_token(game_key, rotate)

    async def verify_bot_bind_game(self, game_key: str, bind_token: str, group_id: str = "") -> dict[str, Any]:
        return await self._bot_access.verify_bind_game(game_key, bind_token, group_id)

    def bot_binding_status(self, game_key: str) -> dict[str, Any]: return self._bot_access.binding_status(game_key, list_plugins=self.list_plugins)

    def bot_actor_allowed(self, game_key: str, user_id: str) -> bool:
        return self._bot_access.actor_allowed(game_key, user_id)

    def bot_surface(self, game_key: str) -> str:
        return self._bot_access.surface_for_game(game_key)

    def bot_extension_capabilities(self) -> dict[str, Any]:
        return self._bot_extensions.capabilities()

    async def apply_bot_extensions(self, stage: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._bot_extensions.apply(stage, payload)

    def bot_extension_asset_path(self, plugin_id: str, relative_path: str) -> Path:
        return self._bot_extensions.asset_path(plugin_id, relative_path)

    def bot_bridge_card_path(self, name: str) -> Path:
        return self._bot_extensions.bridge_card_path(name)

    def multiplayer_status(self, game_key: str) -> dict[str, Any]:
        return game_queries.multiplayer_status(
            self._game_query_dependencies,
            game_key,
        )

    def player_context(
        self, *, preview: bool = False, delegate: bool = False, user_id: str = "",
    ) -> dict[str, Any]:
        return game_queries.player_context(
            preview=preview, delegate=delegate, user_id=user_id,
        )

    async def set_player_away(self, game_key: str, user_id: str, away: bool) -> dict[str, Any]:
        return await self._game_controls.set_player_away(game_key, user_id, away)

    async def set_player_control(self, game_key: str, user_id: str, mode: str) -> dict[str, Any]:
        return await self._game_controls.set_player_control(game_key, user_id, mode)

    def ai_seat_settings(self, game_key: str) -> dict[str, Any]:
        return self._ai_seats.read(game_key)

    def check_mode_settings(self, game_key: str, viewer: Any) -> dict[str, Any]:
        return self._check_modes.read(game_key, viewer)

    async def update_check_mode_settings(self, game_key: str, viewer: Any, uid: str, operation: str, body: Any) -> dict[str, Any]:
        return await self._check_modes.update(game_key, viewer, uid, operation, body)

    async def close_hosted_combat(self) -> None:
        if self._hosted_combat_scheduler is not None:
            await self._hosted_combat_scheduler.close()

    def close_speech(self) -> None:
        if self._speech is not None and hasattr(self._speech, "close"):
            self._speech.close()

    async def update_ai_seat_settings(self, game_key: str, body: Any, uid: str | None = None) -> dict[str, Any]:
        return await self._ai_seats.update(game_key, body, uid)

    async def retry_ai_seat(self, game_key: str, uid: str) -> dict[str, Any]:
        return await self._ai_seats.retry(game_key, uid)

    async def set_away_control_policy(self, game_key: str, policy: str) -> dict[str, Any]:
        return await self._game_controls.set_away_control_policy(game_key, policy)

    async def set_player_access(self, game_key: str, open_access: bool) -> dict[str, Any]:
        return await self._game_controls.set_player_access(game_key, open_access)

    def check_request_for_action(
        self,
        game_key: str,
        user_id: str,
        text: str,
        selected_attribute: str = "",
        selected_skill: str = "",
        target_text: str = "",
    ) -> dict[str, Any] | None:
        return self._game_controls.check_request_for_action(
            game_key, user_id, text, selected_attribute, selected_skill, target_text
        )

    def roll_for_game(self, game_key: str) -> dict[str, Any]:
        return self._game_controls.roll_for_game(game_key)

    async def resolve_pending_dice_for_game(self, game_key: str, user_id: str = "", source: str = "system") -> dict[str, Any]:
        return await self._game_controls.resolve_pending_dice(game_key, user_id, source)

    async def resolve_luck_decision(self, game_key: str, check_id: str, actor_uid: str, spend: bool) -> dict[str, Any]:
        return await self._game_controls.resolve_luck_decision(
            game_key, check_id, actor_uid, spend,
        )

    async def decline_pending_luck(self, game_key: str) -> dict[str, Any]:
        return await self._game_controls.decline_pending_luck(game_key)

    async def submit_action(self, game_key: str, actor_uid: str, text: str, **kwargs) -> turns.TurnResult:
        return await turns.submit_action(
            self._turn_dependencies,
            game_key,
            actor_uid,
            text,
            **kwargs,
        )

    async def ask_kp_question(
        self,
        game_key: str,
        actor_uid: str,
        question: str,
        visibility: Literal["private", "party"] = "private",
    ) -> kp_questions.KPQuestionResult:
        return await self._kp_questions.ask(
            game_key, actor_uid, question, visibility,
        )

    async def negotiate_kp_question(
        self,
        game_key: str,
        actor_uid: str,
        message: str,
        history: list[dict[str, str]] | None = None,
        *,
        topic: str = "",
    ) -> kp_questions.KPQuestionResult:
        return await self._kp_questions.negotiate(
            game_key, actor_uid, message, history, topic=topic,
        )

    async def adopt_kp_ruling(
        self,
        game_key: str,
        actor_uid: str,
        ruling_memo: str,
        *,
        condition: str = "",
        summary: str = "",
    ) -> kp_questions.KPQuestionResult:
        return await self._kp_questions.adopt_ruling(
            game_key, actor_uid, ruling_memo, condition=condition, summary=summary,
        )

    async def resolve_luck_and_continue(
        self,
        game_key: str,
        check_id: str,
        actor_uid: str,
        spend: bool,
        **kwargs,
    ) -> turns.TurnResult:
        return await turns.resolve_luck_and_continue(
            self._turn_dependencies,
            game_key,
            check_id,
            actor_uid,
            spend,
            **kwargs,
        )

    async def resolve_push_and_continue(self, game_key: str, check_id: str, viewer: Any, operation: str, body: Any, **kwargs) -> turns.TurnResult:
        decision = await self._check_decisions.update(game_key, check_id, viewer, operation, body)
        inst = self.get_game_instance(game_key)
        uid = inst.gm_uid if viewer.is_gm and inst is not None else viewer.uid
        return await turns.continue_after_decision(self._turn_dependencies, game_key, uid, decision, **kwargs)

    def game_preferences(self, game_key: str, viewer: Any, *, include_defaults: bool = False) -> dict:
        return self._game_preferences.get(game_key, viewer, include_defaults=include_defaults)

    async def update_game_preferences(self, game_key: str, viewer: Any, values: Any, **kwargs) -> turns.TurnResult:
        result = await self._game_preferences.update(game_key, viewer, values)
        if result.get('ok') and result.get('closed_push_decisions'):
            inst = self.get_game_instance(game_key)
            try:
                resumed = await turns.continue_after_decision(self._turn_dependencies, game_key,
                    inst.gm_uid if inst is not None else viewer.uid, result, **kwargs)
            except Exception:
                logger.exception('Preferences saved but round continuation failed: %s', game_key)
                resumed = {'payload': {'ok': False, 'error_code': 'RESUME_FAILED'}}
            # Preferences are already durable; a subsequent generation failure
            # must not make the UI revert the switch.
            return {'payload': {**result, 'resume': resumed['payload']}, 'status': 200}
        status = 200 if result.get('ok') else {'GAME_NOT_FOUND': 404, 'GM_ONLY': 403,
            'REWRITE_IN_PROGRESS': 409, 'STALE_RUN': 409, 'ROUND_PROCESSING': 409, 'SAVE_FAILED': 500}.get(result.get('error_code'), 422)
        return {'payload': result, 'status': status}

    async def advance_turn(self, game_key: str, actor_uid: str, **kwargs) -> turns.TurnResult:
        return await turns.advance_round(
            self._turn_dependencies,
            game_key,
            actor_uid,
            **kwargs,
        )

    def private_log(self, game_key: str) -> dict[str, Any]:
        return game_queries.private_log(self._game_query_dependencies, game_key)

    def private_log_for_user(self, game_key: str, user_id: str) -> dict[str, Any]:
        return game_queries.private_log_for_user(
            self._game_query_dependencies,
            game_key,
            user_id,
        )

    def table_talk(self, game_key: str) -> dict[str, Any]:
        return game_queries.table_talk(self._game_query_dependencies, game_key)

    def game_health(self, game_key: str, include_resolved: bool = False) -> dict[str, Any]:
        return game_queries.game_health(
            self._game_query_dependencies,
            game_key,
            include_resolved,
        )

    async def set_solo_mode(self, game_key: str, solo: bool) -> dict[str, Any]:
        return await self._game_controls.set_solo_mode(game_key, solo)

    async def set_narrative_perspective(
        self, game_key: str, perspective: str,
    ) -> dict[str, Any]:
        return await self._game_controls.set_narrative_perspective(
            game_key, perspective,
        )

    async def set_gm_style(self, game_key: str, raw: Any) -> dict[str, Any]:
        return await self._game_controls.set_gm_style(game_key, raw)

    async def mark_game_health_event(
        self,
        game_key: str,
        event_id: str,
        *,
        resolved: bool = False,
        ignored: bool = False,
    ) -> dict[str, Any]:
        return await self._game_controls.mark_health_event(
            game_key, event_id, resolved=resolved, ignored=ignored,
        )

    async def gm_command(self, game_key: str, command: str, mode: str = "note") -> dict[str, Any]:
        return await self._game_master.command(game_key, command, mode)

    async def rollback_round(self, game_key: str) -> dict[str, Any]:
        return await self._game_master.rollback_round(game_key)

    async def generate_story_recap(self, game_key: str) -> dict[str, Any]:
        return await self._game_master.generate_story_recap(game_key)

    async def gm_private_message(self, game_key: str, user_id: str, text: str) -> dict[str, Any]:
        return await self._game_master.private_message(game_key, user_id, text)

    # ---- 角色卡库 ----

    def list_character_cards(self) -> dict[str, Any]:
        return character_cards.list_character_cards(self._character_card_dependencies)

    def list_shareable_character_cards(self) -> dict[str, Any]:
        return character_cards.list_shareable_character_cards(self._character_card_dependencies)

    def save_character_card(self, character: dict) -> dict[str, Any]:
        return character_cards.save_character_card(
            self._character_card_dependencies, character,
        )

    def update_character_card(
        self,
        card_id: str,
        patch: dict[str, Any],
        *,
        expected_owner_scope: str | None = None,
    ) -> dict[str, Any]:
        return character_cards.update_character_card(
            self._character_card_dependencies,
            card_id,
            patch,
            expected_owner_scope=expected_owner_scope,
        )

    def delete_character_card(
        self,
        card_id: str,
        *,
        expected_owner_scope: str | None = None,
    ) -> dict[str, Any]:
        return character_cards.delete_character_card(
            self._character_card_dependencies,
            card_id,
            expected_owner_scope=expected_owner_scope,
        )

    async def import_character_card(self, file_data: str = "", file_name: str = "card.json",
                                    target: str = "character_card", world_id: str = "",
                                    include_character_book: bool = True,
                                    character_uid: str = "") -> dict[str, Any]:
        return await character_cards.import_character_card(
            self._character_card_dependencies,
            file_data,
            file_name,
            target,
            world_id,
            include_character_book=include_character_book,
            character_uid=character_uid,
        )

    def export_character_cards(self, card_ids: list[str]) -> dict[str, Any]:
        return character_cards.export_character_cards(
            self._character_card_dependencies, card_ids,
        )

    def _card_import_dependencies(self) -> character_card_import.CardImportDependencies:
        deps = self._character_card_dependencies
        return character_card_import.CardImportDependencies(
            read_cards=lambda: character_cards.read_library(deps),
            write_cards=lambda cards: character_cards.write_library(deps, cards),
            lock=lambda: character_cards.library_lock(deps),
            to_card=character_cards.to_library_card,
            new_card_id=character_cards.new_card_id,
            is_ruleset_card=deps.is_ruleset_card,
            lorebook=deps.lorebook,
        )

    def _content_sync_dependencies(self) -> content_sync.ContentSyncDependencies:
        def importers(pushed_by_device: str) -> dict[str, Any]:
            found: dict[str, Any] = {
                "character-card": character_card_import.CardSyncImporter(
                    self._card_import_dependencies(), pushed_by_device=pushed_by_device,
                ),
            }
            if self._lore is not None:
                found["lorebook-v3"] = LorebookSyncImporter(self._lore)
            return found

        def exporters() -> dict[str, Any]:
            found: dict[str, Any] = {
                "character-card": character_card_import.CardSyncExporter(self._card_import_dependencies()),
            }
            if self._lore is not None:
                found["lorebook-v3"] = LorebookSyncExporter(self._lore)
            return found

        return content_sync.ContentSyncDependencies(importers=importers, exporters=exporters)

    def preview_content_import(self, body: dict[str, Any], *, pushed_by_device: str = "") -> dict[str, Any]:
        return content_sync.preview_import(
            self._content_sync_dependencies(), body, pushed_by_device=pushed_by_device,
        )

    def commit_content_import(self, body: dict[str, Any], *, pushed_by_device: str = "") -> dict[str, Any]:
        return content_sync.commit_import(
            self._content_sync_dependencies(), body, pushed_by_device=pushed_by_device,
        )

    def content_status(self, body: dict[str, Any]) -> dict[str, Any]:
        return content_sync.content_status(self._content_sync_dependencies(), body)

    def list_content(self, body: dict[str, Any], *, max_limit: int) -> dict[str, Any]:
        return content_sync.list_content(self._content_sync_dependencies(), body, max_limit=max_limit)

    def export_content(self, body: dict[str, Any], *, server_instance_id: str) -> dict[str, Any]:
        return content_sync.export_content(
            self._content_sync_dependencies(), body, server_instance_id=server_instance_id,
        )

    def preview_character_card_import(self, body: dict[str, Any]) -> dict[str, Any]:
        return character_card_import.preview_card_import(self._card_import_dependencies(), body)

    def commit_character_card_plan(
        self, body: dict[str, Any], *, pushed_by_device: str = "",
    ) -> dict[str, Any]:
        return character_card_import.commit_card_import(
            self._card_import_dependencies(), body, pushed_by_device=pushed_by_device,
        )

    def update_ruleset_character_card_profile(
        self, card_id: str, patch: dict[str, Any],
    ) -> dict[str, Any]:
        return ruleset_characters.update_character_card_profile(
            self._ruleset_character_dependencies, card_id, patch,
        )

    def preview_character_card_advancement(
        self, card_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        return ruleset_advancement.preview_card(
            self._card_advancement_dependencies, card_id, body,
        )

    def apply_character_card_advancement(
        self, card_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        return ruleset_advancement.apply_card(
            self._card_advancement_dependencies, card_id, body,
        )

    def pending_character_card_choices(self, card_id: str) -> dict[str, Any]:
        return ruleset_advancement.pending_card_choices(
            self._card_advancement_dependencies, card_id,
        )

    def complete_character_card_choices(
        self, card_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        return ruleset_advancement.complete_card_choices(
            self._card_advancement_dependencies, card_id, body,
        )

    # ---- 世界编辑器 ----

    def list_worlds(self) -> dict[str, Any]:
        # 确保已启用插件的世界模板世界书已同步（幂等）
        if self._plugins:
            try:
                plugins.sync_plugin_lorebooks(self._plugin_content_dependencies)
            except Exception:
                logger.warning("list_worlds 同步插件世界书失败，已跳过", exc_info=True)
        return worlds.list_worlds(self._world_dependencies)

    def create_world(
        self, name: str, description: str = "", language: str = "",
        *, world_setting: str | None = None, starter_scene: str | None = None,
    ) -> dict[str, Any]:
        return worlds.create_world(
            self._world_dependencies, name, description, language,
            world_setting=world_setting, starter_scene=starter_scene,
        )

    def update_world(
        self, world_id: str, name: str, description: str = "", language: str = "",
        *, world_setting: str | None = None, starter_scene: str | None = None,
    ) -> dict[str, Any]:
        return worlds.update_world(
            self._world_dependencies, world_id, name, description, language,
            world_setting=world_setting, starter_scene=starter_scene,
        )

    def get_world_definition(self, world_id: str, language: str = "") -> dict[str, Any]:
        return worlds.get_world_definition(self._world_dependencies, world_id, language)

    def clone_world_from_template(self, template_id: str, name: str = "") -> dict[str, Any]:
        return worlds.clone_world_from_template(
            self._world_dependencies, template_id, name,
        )

    def update_world_gm_style(self, world_id: str, raw: dict | None = None) -> dict[str, Any]:
        return worlds.update_world_gm_style(
            self._world_dependencies, world_id, raw,
        )

    def set_user_world_scene_image(self, world_id: str, scene_image: dict | None = None) -> dict[str, Any]:
        return worlds.set_user_world_scene_image(
            self._world_dependencies, world_id, scene_image,
        )

    def list_entries(self, world_id: str, entry_type: str | None = None) -> dict[str, Any]:
        return worlds.list_entries(
            self._world_dependencies, world_id, entry_type,
        )

    def search_entries(self, world_id: str, keyword: str) -> dict[str, Any]:
        return worlds.search_entries(self._world_dependencies, world_id, keyword)

    def get_entry(self, entry_id: str) -> dict[str, Any] | None:
        return worlds.get_entry(self._world_dependencies, entry_id)

    def save_entry(self, entry: dict) -> dict[str, Any]:
        return worlds.save_entry(self._world_dependencies, entry)

    def import_entries(self, world_id: str, entries: list) -> dict[str, Any]:
        return worlds.import_entries(self._world_dependencies, world_id, entries)

    def _lorebook_dependencies(self) -> lorebooks.LorebookDependencies:
        registry = getattr(self, "_reg", None)
        handler = getattr(self, "_handler", None)
        return lorebooks.LorebookDependencies(
            lorebook=self._lore,
            get_instance=lambda key: (
                registry.get(_parse_game_key(key)) if registry is not None and key else None
            ),
            get_lore_retriever=lambda: getattr(handler, "lore_retriever", None),
        )

    def _lorebook_usage_dependencies(self) -> lorebook_usage.LorebookUsageDependencies:
        registry = getattr(self, "_reg", None)
        return lorebook_usage.LorebookUsageDependencies(
            lorebook=self._lore,
            get_instance=lambda key: (
                registry.get(_parse_game_key(key)) if registry is not None and key else None
            ),
        )

    def list_lorebooks(self, world_id: str = "", game_key: str = "", include_all: bool = False) -> dict[str, Any]:
        return lorebooks.list_lorebooks(self._lorebook_dependencies(), world_id, game_key, include_all=include_all)

    def lorebook_usage_summary(self, game_key: str = "", viewer: str = "gm") -> dict[str, Any]:
        return lorebook_usage.usage_summary(
            self._lorebook_usage_dependencies(), game_key, viewer,
        )

    def create_lorebook(self, book: dict[str, Any]) -> dict[str, Any]:
        return lorebooks.create_lorebook(self._lorebook_dependencies(), book)

    def update_lorebook(self, book_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        return lorebooks.update_lorebook(self._lorebook_dependencies(), book_id, updates)

    def delete_lorebook(self, book_id: str) -> dict[str, Any]:
        return lorebooks.delete_lorebook(self._lorebook_dependencies(), book_id)

    def list_lorebook_bindings(self, book_id: str) -> dict[str, Any]:
        return lorebooks.list_lorebook_bindings(self._lorebook_dependencies(), book_id)

    def create_lorebook_binding(self, book_id: str, binding: dict[str, Any]) -> dict[str, Any]:
        return lorebooks.create_lorebook_binding(self._lorebook_dependencies(), book_id, binding)

    def update_lorebook_binding(self, binding_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        return lorebooks.update_lorebook_binding(self._lorebook_dependencies(), binding_id, updates)

    def delete_lorebook_binding(self, binding_id: str) -> dict[str, Any]:
        return lorebooks.delete_lorebook_binding(self._lorebook_dependencies(), binding_id)

    def list_lorebook_entries(self, book_id: str) -> dict[str, Any]:
        return lorebooks.list_lorebook_entries(self._lorebook_dependencies(), book_id)

    def save_lorebook_entry(self, book_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        return lorebooks.save_lorebook_entry(self._lorebook_dependencies(), book_id, entry)

    def move_lorebook_entry(
        self, book_id: str, entry_id: str, target_book_id: str,
    ) -> dict[str, Any]:
        return lorebooks.move_lorebook_entry(self._lorebook_dependencies(), book_id, entry_id, target_book_id)

    def delete_lorebook_entry(self, book_id: str, entry_id: str) -> dict[str, Any]:
        return lorebooks.delete_lorebook_entry(self._lorebook_dependencies(), book_id, entry_id)

    def export_lorebook(self, book_id: str) -> dict[str, Any]:
        return lorebooks.export_lorebook(self._lorebook_dependencies(), book_id)

    async def lorebook_activation_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await lorebooks.lorebook_activation_preview(self._lorebook_dependencies(), payload)

    def preview_lorebook_import(self, payload: dict[str, Any]) -> dict[str, Any]:
        return lorebooks.preview_lorebook_import(self._lorebook_dependencies(), payload)

    def commit_lorebook_import(
        self,
        payload: dict[str, Any],
        binding: dict[str, Any] | None = None,
        book_id: str | None = None,
        plan_digest: str = "",
        duplicate_policy: str = "update",
    ) -> dict[str, Any]:
        return lorebooks.commit_lorebook_import(
            self._lorebook_dependencies(), payload, binding, book_id,
            plan_digest, duplicate_policy,
        )

    def commit_lorebook_plan(self, body: dict[str, Any]) -> dict[str, Any]:
        return lorebooks.commit_lorebook_plan(self._lorebook_dependencies(), body)

    async def generate_lorebook_entries(
        self, world_id: str, prompt: str, language: str = "", book_id: str = "", game_key: str = "", *, fallback_language: str = "",
    ) -> dict[str, Any]:
        return await worlds.generate_lorebook_entries(
            self._world_dependencies, world_id, prompt, language, book_id, game_key, fallback_language=fallback_language,
        )

    def update_entry(self, entry_id: str, updates: dict) -> dict[str, Any]:
        return worlds.update_entry(self._world_dependencies, entry_id, updates)

    def delete_entry(self, entry_id: str) -> dict[str, Any]:
        return worlds.delete_entry(self._world_dependencies, entry_id)

    def delete_world(self, world_id: str) -> dict[str, Any]:
        return worlds.delete_world(self._world_dependencies, world_id)

    def preview_lore_visibility(
        self,
        world_id: str,
        viewer: str,
        game_key: str | None = None,
    ) -> dict[str, Any]:
        return self._lore_preview.preview(world_id, viewer, game_key)

    def _rebuild_lorebook_index(self, world_id: str) -> None:
        worlds.rebuild_lorebook_index(self._world_dependencies, world_id)

    def _refresh_game_lorebook_index(self, world_id: str) -> None:
        self._handler._last_matcher_world_id = None
        self._rebuild_lorebook_index(world_id)

    # ---- 角色管理 ----

    def list_characters(self, game_key: str, *, viewer_is_gm: bool) -> dict[str, Any]:
        return characters.list_characters(self._character_dependencies, game_key, viewer_is_gm=viewer_is_gm)

    def character_schema(self, rule_id: str, language: str = "") -> dict[str, Any]:
        return characters.character_schema(self._character_dependencies, rule_id, language)

    def get_character(self, game_key: str, user_id: str) -> dict[str, Any] | None:
        return characters.get_character(self._character_dependencies, game_key, user_id)

    async def update_character(self, game_key: str, user_id: str, updates: dict, *, gm_authority: bool = False) -> dict[str, Any]:
        return await characters.update_character(self._character_dependencies, game_key, user_id, updates, gm_authority=gm_authority)

    async def update_ruleset_character_profile(self, game_key: str, user_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        return await ruleset_characters.update_live_character_profile(self._ruleset_character_dependencies, game_key, user_id, patch)

    async def gm_adjust_ruleset_character(self, game_key: str, user_id: str, patch: dict[str, Any], *, gm_authority: bool) -> dict[str, Any]:
        return await ruleset_characters.gm_adjust_live_character(self._ruleset_character_dependencies, game_key, user_id, patch, gm_authority=gm_authority)

    async def adopt_ruleset_character_card(
        self, game_key: str, user_id: str, card_id: str, *, gm_authority: bool,
    ) -> dict[str, Any]:
        """Adopt a library card by id; classic games apply it server-side.

        ``gm_authority`` is the caller's: once the seat has acted a
        player-side caller gets ``ADOPT_REQUIRES_GM`` on either path.
        """
        card = next(
            (
                item for item in self.list_character_cards()["cards"]
                if card_id and card_id in {str(item.get("id") or ""), str(item.get("card_id") or "")}
            ),
            None,
        )
        if card is not None:
            instance = self.get_game_instance(game_key)
            target_rule = (
                self._character_dependencies.rules.load_rule_for_game(instance)
                if instance is not None
                else None
            )
            source_rule_id = str(card.get("rule_id") or "").strip()
            target_rule_id = str(getattr(target_rule, "rule_id", "") or "").strip()
            if source_rule_id and target_rule_id and source_rule_id != target_rule_id:
                return {
                    **error_payload("webui.api.incompatible_ruleset_character", code="INCOMPATIBLE_RULESET_CHARACTER"),
                    "source_rule_id": source_rule_id,
                    "target_rule_id": target_rule_id,
                }
            result = await characters.adopt_library_card(
                self._character_dependencies, game_key, user_id, card,
                gm_authority=gm_authority,
            )
            if result.get("error_code") != "RULESET_CHARACTER_OPERATION_REQUIRED":
                return result

        return await ruleset_characters.adopt_character_card(
            self._ruleset_character_dependencies, game_key, user_id, card_id,
            gm_authority=gm_authority,
        )

    def preview_live_character_advancement(
        self, game_key: str, user_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        return ruleset_advancement.preview_live(
            self._live_advancement_dependencies, game_key, user_id, body,
        )

    def live_character_spell_options(
        self, game_key: str, user_id: str,
    ) -> dict[str, Any]:
        return ruleset_rest.prepared_spell_options(
            self._live_ruleset_rest_dependencies, game_key, user_id,
        )

    async def apply_live_character_advancement(
        self, game_key: str, user_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        return await ruleset_advancement.apply_live(
            self._live_advancement_dependencies, game_key, user_id, body,
        )

    def live_advancement_status(self, game_key: str) -> dict[str, Any]:
        return ruleset_advancement.live_status(
            self._live_advancement_dependencies, game_key,
        )

    async def control_live_advancement(
        self, game_key: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        return await ruleset_advancement.control_live(
            self._live_advancement_dependencies, game_key, body,
        )

    async def update_npc_portrait(self, game_key: str, npc_id: str, portrait: Any) -> dict[str, Any]:
        return await characters.update_npc_portrait(
            self._character_dependencies, game_key, npc_id, portrait,
        )

    async def update_npc_standing_portrait(
        self, game_key: str, npc_id: str,
        standing_portrait: Any = characters.UNCHANGED,
        expressions: Any = characters.UNCHANGED,
    ) -> dict[str, Any]:
        return await characters.update_npc_standing_portrait(
            self._character_dependencies, game_key, npc_id,
            standing_portrait, expressions,
        )

    async def update_npc_voice(
        self, game_key: str, npc_id: str, voice_profile: Any,
    ) -> dict[str, Any]:
        return await characters.update_npc_voice(
            self._character_dependencies, game_key, npc_id, voice_profile,
        )

    async def set_story_mode(self, game_key: str, mode: Any) -> dict[str, Any]:
        return await self._storytelling.set_mode(game_key, mode)

    async def set_story_speaker_portrait(
        self, game_key: str, speaker_id: str, portrait: Any,
    ) -> dict[str, Any]:
        return await self._storytelling.set_portrait(game_key, speaker_id, portrait)

    def list_story_speakers(self, game_key: str) -> dict[str, Any]:
        return self._storytelling.list_speakers(game_key)

    async def merge_story_speakers(self, game_key: str, source: Any, target: Any) -> dict[str, Any]:
        return await self._storytelling.merge_speakers(game_key, source, target)

    async def resolve_payment(self, game_key: str, payment_id: str, accepted: bool, session_uid: str = "") -> dict[str, Any]:
        return await characters.resolve_payment(
            self._character_dependencies,
            game_key,
            payment_id,
            accepted,
            session_uid,
        )

    async def resolve_reward_as_gm(self, game_key: str, payment_id: str, session_uid: str = "") -> dict[str, Any]:
        """Settle one narrative reward through the standard payment-confirm path.

        Used by the round-completion auto-settler: the authority chain
        (ledger, deferred effects, save) is the manual confirmation path —
        only the GM click is removed for qualifying rewards.
        """

        return await self.resolve_payment(game_key, payment_id, True, session_uid)

    def economy_auto_reward_settings(self, instance: Any = None) -> tuple[bool, int]:
        """按局解析奖励自动结算 (enabled, gold_cap)。

        优先级：本局 GM 覆盖（economy_state.reward_policy）→ 规则模板
        economy_defaults（D&D 金币与 COC 美元的量级不同）→ 服务器全局配置
        兜底。规则模板读取失败时按无默认值处理，不影响本局覆盖与全局兜底。
        """

        state = self._config_state if isinstance(self._config_state, dict) else {}
        global_enabled = bool(state.get("economy_auto_reward_enabled", True))
        global_cap = max(1, int(state.get("economy_auto_reward_gold_cap", 500) or 500))
        if instance is None:
            return (global_enabled, global_cap)
        rule_template: Any = None
        try:
            rule = self._load_rule_for_game(instance)
            rule_template = getattr(rule, "template", None)
        except Exception:
            logger.warning("读取规则模板奖励默认值失败，回退全局配置", exc_info=True)
        return resolve_auto_reward_policy(
            game_policy=economy_state.reward_policy(instance),
            rule_template=rule_template,
            global_enabled=global_enabled,
            global_cap=global_cap,
        )

    async def _settle_adventure_completion_for(self, instance: Any) -> dict[str, Any] | None:
        """回合提交后结算叙事者节点完成提议（GAL 轨道 P6）。

        规则未声明 ``adventure_progression`` 时只有单人局默认自动确认，其余
        对局提议保持 advisory-only。确认走标准完成事务（gates / world ops /
        ending 冻结 / 奖励出口，全有或全无回滚）；场景过渡叙事为纯文本，
        不向叙事者开放状态写权。
        """

        try:
            rule = self._load_rule_for_game(instance)
        except Exception:
            logger.warning("读取规则失败，跳过节点完成提议结算", exc_info=True)
            return None
        config = derived_adventure_progression(getattr(rule, "adventure_progression", None), solo_mode=game_config.solo_mode(instance))
        if config is None or not getattr(config, "auto_confirm_completion", False):
            return None

        async def confirm(node_id: str) -> dict[str, Any]:
            # 与 GM 命令（adventure_commands.execute）同一并发边界：authoritative
            # write + instance lock + STALE_RUN 检查 + 判定中拒绝；被拒时按
            # settle 契约丢弃提议。
            async with instance.authoritative_write() as write_entered, instance._lock:
                if not write_entered:
                    raise RuntimeError("historical rewrite is in progress")
                if self._reg.get(instance.game_key) is not instance:
                    raise RuntimeError("game run was replaced")
                if instance.state == GameState.ACTIVE_JUDGMENT:
                    # Another round is being judged; confirming now could reach
                    # an ending under it.  Keep the proposal: that round's own
                    # settlement retries it once the round has committed.
                    raise RuntimeError("a round is being judged")
                before = adventure_runtime.capture_completion_before_image(instance)
                try:
                    try:
                        result = adventure_runtime.complete_adventure_node(
                            self._adventure_runtime_dependencies,
                            instance,
                            node_id,
                            actor_uid="narrator-auto", automatic_choice=True,
                        )
                    except ChoiceRequired as exc:
                        raise adventure_effects.AdventureCompletionDeferred(str(exc)) from exc
                    except (
                        adventure_runtime.AdventureRuntimeError,
                        ProgressError,
                        OutcomeError,
                        # Deterministic failures of the transaction itself (e.g.
                        # WorldStateError from world ops) reject the proposal like
                        # the GM command does; retrying them would block the queue.
                        ValueError,
                        KeyError,
                        TypeError,
                    ) as exc:
                        raise adventure_effects.AdventureCompletionRejected(
                            str(exc),
                        ) from exc
                    # Persist the authority mutation before narration runs.  A
                    # failed save restores the full before-image so the
                    # proposal remains recoverable and can be retried.
                    await self._reg.save(instance)
                    return result
                except BaseException:
                    adventure_runtime.restore_completion_before_image(instance, before)
                    raise

        async def discard(node_id: str) -> None:
            """Drop a rejected proposal under the same authority boundary.

            A failed confirmation still mutates the proposal queue.  Keep that
            cleanup serialized with node completion and persist it immediately;
            otherwise a restart can resurrect a proposal rejected in memory.
            """

            async with instance.authoritative_write() as write_entered, instance._lock:
                if not write_entered:
                    raise RuntimeError("historical rewrite is in progress")
                if self._reg.get(instance.game_key) is not instance:
                    raise RuntimeError("game run was replaced")
                before_progress = deepcopy(adventure_runtime_state.progress(instance))
                try:
                    adventure_runtime.discard_completion_suggestion(instance, node_id)
                    await self._reg.save(instance)
                except BaseException:
                    adventure_runtime.restore_completion_progress_before_image(
                        instance, before_progress,
                    )
                    raise

        narration_fn = None
        if getattr(config, "activation_narration", False):
            narrator = SceneTransitionNarrator(
                self._llm_client,
                getattr(self._handler, "prompt_composer", None),
            )

            async def narration_fn(result: dict[str, Any], activated_nodes: list[str]) -> str:
                return await narrator.narrate(
                    instance, completed_node_id=str(result.get("node_id") or ""),
                )

        settlement = await adventure_effects.settle_adventure_completion(
            instance,
            config=config,
            confirm=confirm,
            discard=discard,
            narration=narration_fn,
        )
        if settlement is None:
            return None
        return {
            "node_id": settlement.node_id,
            "activated_nodes": settlement.activated_nodes,
            "transition_narration": settlement.transition_narration,
        }

    async def set_economy_reward_policy(
        self, game_key: str, policy: dict[str, Any],
    ) -> dict[str, Any]:
        instance = self.get_game_instance(game_key)
        if instance is None:
            return error_payload("webui.api.game_not_found", code="game_not_found")
        try:
            instance.configure_session(economy_reward_policy=policy)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "error_code": "invalid_settings"}
        await self.save_game_instance(instance)
        return {"ok": True, "economy_reward_policy": economy_state.reward_policy(instance)}

    async def combat_extension_scheduler_advance(self, game_key: str) -> dict[str, Any]:
        """通用战斗扩展：GM 推进 ATB 时间（gauge 累积至有人就绪）。"""

        instance = self.get_game_instance(game_key)
        if instance is None:
            return {"code": "GAME_NOT_FOUND", **error_payload("webui.api.game_not_found", code="GAME_NOT_FOUND")}
        async with instance.authoritative_write() as entered:
            if not entered:
                return error_payload("webui.api.rewriting_wait_and_retry", code="REWRITE_IN_PROGRESS")
            if self.get_game_instance(game_key) is not instance:
                return error_payload("webui.api.game_restarted_refresh_and_retry", code="STALE_RUN")
            async with instance._lock:
                rule = self._load_rule_for_game(instance)
                result = combat_extension_service.scheduler_advance(instance, rule)
            if result.get("ok"):
                await self.save_game_instance(instance)
            return result

    async def combat_extension_action(
        self, game_key: str, intent: dict[str, Any], *,
        session_uid: str, viewer_is_gm: bool,
    ) -> dict[str, Any]:
        """通用战斗扩展：结算一次动作 intent（数值全部服务端求值）。"""

        instance = self.get_game_instance(game_key)
        if instance is None:
            return {"code": "GAME_NOT_FOUND", **error_payload("webui.api.game_not_found", code="GAME_NOT_FOUND")}
        async with instance.authoritative_write() as entered:
            if not entered:
                return error_payload("webui.api.rewriting_wait_and_retry", code="REWRITE_IN_PROGRESS")
            if self.get_game_instance(game_key) is not instance:
                return error_payload("webui.api.game_restarted_refresh_and_retry", code="STALE_RUN")
            async with instance._lock:
                rule = self._load_rule_for_game(instance)
                result = combat_extension_service.resolve_combat_action(
                    instance, rule, intent,
                    actor_uid=session_uid, viewer_is_gm=viewer_is_gm,
                )
            if result.get("ok"):
                await self.save_game_instance(instance)
            return result

    async def create_payment_proposal(
        self,
        game_key: str,
        *,
        payer_uid: str,
        amount: int,
        reason: str = "",
        recipient_uid: str = "",
        items: list[str] | None = None,
        source: str = "gm_manual",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        return await characters.create_payment_proposal(
            self._character_dependencies,
            game_key,
            payer_uid=payer_uid,
            amount=amount,
            reason=reason,
            recipient_uid=recipient_uid,
            items=items,
            source=source,
            idempotency_key=idempotency_key,
        )

    async def _drain_economy_outbox(self, instance: Any) -> bool:
        return await characters.drain_economy_outbox(
            self._character_dependencies, instance,
        )

    async def drain_economy_outbox(self, game_key: str) -> bool:
        instance = self.get_game_instance(game_key)
        if instance is None:
            return False
        return await self._drain_economy_outbox(instance)

    async def recover_economy_outboxes(self, instances: list[Any]) -> int:
        recovered = 0
        for instance in instances:
            had_pending = bool(
                pending_memory_deliveries(instance)
                or pending_memory_reversals(instance)
            )
            if had_pending and await self._drain_economy_outbox(instance):
                recovered += 1
        return recovered

    async def delete_character(
        self, game_key: str, user_id: str, *, gm_authority: bool,
    ) -> dict[str, Any]:
        return await characters.delete_character(
            self._character_dependencies, game_key, user_id,
            gm_authority=gm_authority,
        )

    async def create_player(self, game_key: str, character: dict,
                           force_uid: str = "", assign_new_id: bool = False,
                           *, seat_token_uid: str = "", require_seat_proof: bool = False) -> dict[str, Any]:
        return await characters.create_player(
            self._character_dependencies,
            game_key,
            character,
            force_uid,
            assign_new_id,
            seat_token_uid=seat_token_uid,
            require_seat_proof=require_seat_proof,
        )

    def save_avatar_upload(self, file_data: str, file_name: str = "") -> dict[str, Any]:
        return self._avatars.save_upload(file_data, file_name)

    def avatar_file(self, asset_id: str) -> Path | None:
        return self._avatars.file(asset_id)

    def list_user_avatars(self) -> dict[str, Any]:
        return self._avatars.list_user_avatars()

    def delete_avatar(self, asset_id: str) -> dict[str, Any]:
        return self._avatars.delete(asset_id)

    # GAL P8：立绘资产（透明保留、content-addressed，见 standing_portraits）。
    def save_standing_portrait_upload(self, file_data: str, file_name: str = "") -> dict[str, Any]:
        return self._standing_portraits.save_upload(file_data, file_name)

    def standing_portrait_file(self, asset_id: str) -> Path | None:
        return self._standing_portraits.file(asset_id)

    def delete_standing_portrait(self, asset_id: str) -> dict[str, Any]:
        return self._standing_portraits.delete(asset_id)

    def image_generation_status(self) -> dict[str, Any]:
        return self._generated_images.public_config()

    async def optimize_image_prompt(self, **request: Any) -> dict[str, Any]:
        return await self._generated_images.optimize_prompt(**request)

    def storyboard_draft(self, game_key: str, user_id: str, round_number: int = 0) -> dict[str, Any]:
        return self._generated_images.storyboard_draft(game_key, user_id, round_number)

    async def analyze_storyboard(self, game_key: str, user_id: str, round_number: int = 0, panel_count: int | None = None) -> dict[str, Any]:
        return await self._generated_images.analyze_storyboard(game_key, user_id, round_number, panel_count)

    def preview_image_prompt(self, game_key: str, user_id: str, prompt: str, panels: Any = None) -> dict[str, Any]:
        return self._generated_images.preview_prompt(game_key, user_id, prompt, panels)

    async def generate_generated_image(self, **request: Any) -> dict[str, Any]:
        return await self._generated_images.generate_image(**request)

    async def generate_current_round_image(
        self, game_key: str, user_id: str, prompt: str, round_number: int,
        panels: Any = None, use_avatar_references: bool = False,
        panel_count: int | None = None,
        combine_avatar_references: bool = True,
    ) -> dict[str, Any]:
        return await self._generated_images.generate_current_round(
            game_key, user_id, prompt, round_number, panels, use_avatar_references, panel_count,
            combine_avatar_references,
        )

    def list_game_generated_images(
        self, game_key: str, user_id: str, *, purpose: str = "", viewer_is_gm: bool = False,
    ) -> list[dict[str, Any]]:
        return self._generated_images.list_game_images(
            game_key, user_id, purpose=purpose, viewer_is_gm=viewer_is_gm,
        )

    async def use_generated_image_as_map_background(
        self, game_key: str, user_id: str, asset_id: str,
    ) -> dict[str, Any]:
        return await self._generated_images.use_as_map_background(
            game_key, user_id, asset_id,
        )

    def generated_image_file(self, asset_id: str) -> Path | None:
        return self._generated_images.image_file(asset_id)

    def save_scene_image_upload(self, file_data: str, file_name: str = "") -> dict[str, Any]:
        return self._scene_images.save_upload(file_data, file_name)

    def scene_image_file(self, asset_id: str) -> Path | None:
        return self._scene_images.file(asset_id)

    def validate_scene_image_ref(self, reference: Any) -> dict[str, str]:
        return self._scene_images.validate(reference)

    def resolve_default_scene_image(
        self,
        world_id: str = "",
        rule_id: str = "",
        selection_key: str = "",
    ) -> dict[str, str]:
        return self._scene_images.resolve_default(world_id, rule_id, selection_key)

    def materialize_scene_image(self, reference: Any) -> dict[str, str]:
        return self._scene_images.materialize(reference)

    def resolve_scene_image_file(self, reference: Any) -> Path | None:
        return self._scene_images.resolve_file(reference)

    def package_scene_image(
        self,
        reference: Any,
        files: dict[str, str | bytes],
    ) -> dict[str, str] | None:
        return self._scene_images.package(reference, files)

    def save_map_background_upload(self, file_data: str, file_name: str = "") -> dict[str, Any]:
        return self._map_backgrounds.save_upload(file_data, file_name)

    def map_background_file(self, asset_id: str) -> Path | None:
        return self._map_backgrounds.file(asset_id)

    def validate_map_background_selection(self, selection: Any) -> dict[str, str]:
        return self._map_backgrounds.validate(selection)

    def resolve_map_background_file(self, selection: Any) -> Path | None:
        return self._map_backgrounds.resolve_file(selection)

    def resolve_map_background_asset_ref(
        self, selection: Any,
    ) -> tuple[dict[str, str], Path | None] | None:
        return self._map_backgrounds.resolve_scene_asset_ref(selection)

    # ---- 剧情日志 ----

    def get_log(
        self,
        game_key: str,
        page: int = 1,
        per_page: int = 50,
        include_internal: bool = False,
    ) -> dict[str, Any]:
        return self._game_logs.get_log(
            game_key, page, per_page, include_internal,
        )

    def get_statistics(self, game_key: str) -> dict[str, Any]:
        return self._game_logs.get_statistics(game_key)

    # ---- 规则配置 ----

    def list_rules(self, language: str = "") -> dict[str, Any]:
        return rules.list_rules(self._rule_dependencies, language)

    def save_custom_rule(self, data: dict[str, Any]) -> dict[str, Any]:
        return rules.save_custom_rule(self._rule_dependencies, data)

    def get_rule_template(self, rule_id: str, language: str = "") -> dict[str, Any]:
        return rules.get_rule_template(self._rule_dependencies, rule_id, language)

    def update_custom_rule(self, rule_id: str, template: dict[str, Any]) -> dict[str, Any]:
        return rules.update_custom_rule(self._rule_dependencies, rule_id, template)

    def delete_custom_rule(self, rule_id: str) -> dict[str, Any]:
        return rules.delete_custom_rule(self._rule_dependencies, rule_id)

    def ruleset_experience(self, rule_id: str, language: str = "") -> dict[str, Any]:
        return ruleset_builder.experience(self._ruleset_builder_dependencies, rule_id, language)

    def _builder_call(self, op: str, rule_id: str, draft: Any, language: str, owner_uid: str) -> dict[str, Any]:
        try:
            instance = self._builder_coordinator.resolve(draft, owner_uid, rule_id)
        except builder_context_service.BuilderContextRejected as rejected:
            return rejected.payload
        return getattr(ruleset_builder, op)(self._ruleset_builder_dependencies, rule_id, draft, language, instance=instance)

    def ruleset_builder_choices(self, rule_id: str, draft: Any, language: str = "", owner_uid: str = "") -> dict[str, Any]:
        return self._builder_call("choices", rule_id, draft, language, owner_uid)

    def ruleset_builder_validate(self, rule_id: str, draft: Any, language: str = "", owner_uid: str = "") -> dict[str, Any]:
        return self._builder_call("validate", rule_id, draft, language, owner_uid)

    def ruleset_builder_derive(self, rule_id: str, draft: Any, language: str = "", owner_uid: str = "") -> dict[str, Any]:
        return self._builder_call("derive", rule_id, draft, language, owner_uid)

    def ruleset_builder_finalize(self, rule_id: str, draft: Any, language: str = "", owner_uid: str = "") -> dict[str, Any]:
        return self._builder_call("finalize", rule_id, draft, language, owner_uid)

    def ruleset_progression(self, rule_id: str, class_ref: str, start_level: int = 1, end_level: int = 20, language: str = "") -> dict[str, Any]:
        return ruleset_advancement.progression(self._ruleset_advancement_dependencies, rule_id, class_ref, start_level, end_level, language)

    def ruleset_advancement_preview(
        self, rule_id: str, body: dict[str, Any], language: str = "",
    ) -> dict[str, Any]:
        return ruleset_advancement.preview(
            self._ruleset_advancement_dependencies, rule_id, body, language,
        )

    def ruleset_advancement_apply(
        self, rule_id: str, body: dict[str, Any], language: str = "",
    ) -> dict[str, Any]:
        return ruleset_advancement.apply(
            self._ruleset_advancement_dependencies, rule_id, body, language,
        )

    async def ruleset_ritual_resolve_live(
        self, game_key: str, user_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        """Perform a timed ritual; the rite's own minutes move the clock."""
        return await ruleset_ritual.resolve_live(
            self._live_ruleset_ritual_dependencies, game_key, user_id, body,
        )

    def ruleset_ritual_options(
        self, game_key: str, user_id: str,
    ) -> dict[str, Any]:
        """Read-only list of rituals this character could perform right now."""
        return ruleset_ritual.read_options(
            self._live_ruleset_ritual_dependencies, game_key, user_id,
        )

    @property
    def _travel_dependencies(self) -> ruleset_travel.TravelDependencies:
        # Positional on purpose: the service documents each field; restating it here would drift.
        return ruleset_travel.TravelDependencies(
            self._map_dependencies, self._load_rule_for_game, self._ruleset_registry, self._reg.save,
            lambda i: road_scenes_for_save(i, self._adventure_runtime_dependencies.resolve_binding),
            self._game_domain.after_time_step, self._game_domain.plan_camp_rests)

    async def ruleset_travel_options(self, game_key: str, uid: str, is_gm: bool, *, transport: str = "foot", pace: str = "normal") -> dict[str, Any]:
        return await ruleset_travel.options_live(self._travel_dependencies, game_key, uid, is_gm, transport=transport, pace=pace)

    async def ruleset_travel_request(self, game_key: str, uid: str, is_gm: bool, body: dict[str, Any]) -> dict[str, Any]:
        return await ruleset_travel.request_live(self._travel_dependencies, game_key, uid, is_gm, body)

    async def ruleset_travel_decide(self, game_key: str, uid: str, body: dict[str, Any]) -> dict[str, Any]:
        return await ruleset_travel.decide_live(self._travel_dependencies, game_key, body)

    async def ruleset_travel_resume(self, game_key: str, uid: str, body: dict[str, Any]) -> dict[str, Any]:
        return await ruleset_travel.resume_live(self._travel_dependencies, game_key, uid, body)

    async def ruleset_scene_revoke(self, game_key: str, uid: str, body: dict[str, Any]) -> dict[str, Any]:
        return await ruleset_scene.revoke_live(self._travel_dependencies, game_key, uid, body)

    async def ruleset_scene_replace(self, game_key: str, uid: str, body: dict[str, Any]) -> dict[str, Any]:
        return await ruleset_scene.replace_live(self._travel_dependencies, game_key, uid, body)

    async def ruleset_available_actions(
        self, game_key: str, requester_id: str, requester_is_gm: bool = False,
    ) -> dict[str, Any]:
        return await ruleset_gameplay.available_actions(
            self._ruleset_gameplay_dependencies,
            game_key,
            requester_id,
            requester_is_gm,
        )

    async def ruleset_submit_intent(
        self, game_key: str, requester_id: str, requester_is_gm: bool,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        return await ruleset_gameplay.submit_intent(
            self._ruleset_gameplay_dependencies,
            game_key,
            requester_id,
            requester_is_gm,
            body,
        )

    async def ruleset_plan_temporary_encounter(
        self, game_key: str, requester_id: str, requester_is_gm: bool,
    ) -> dict[str, Any]:
        return await ruleset_gameplay.plan_temporary_encounter(
            self._ruleset_gameplay_dependencies,
            game_key,
            requester_id,
            requester_is_gm,
        )

    # ---- 世界模板 ----

    def refresh_content_sources(self) -> None:
        """Recompute plugin adventure sources + module catalogs from host state.

        FIX-07：安装 / 启用 / 停用 / 卸载 / 启动都经过这一个刷新入口。解析与目录
        读取都不得依赖"碰巧同步过 registry"（§3.6 同一原则）——否则"启用模组后
        马上开局"或"重启后马上开局"会解析不到模组的冒险包。
        """

        self._sync_plugin_adventure_sources()
        self._sync_module_catalogs()
        from src.webui.services import content_pack_lock as content_pack_lock_service
        content_pack_lock_service.clear_digest_cache()

    def _sync_plugin_adventure_sources(self) -> None:
        if self._adventure_source_registry is None or self._plugins is None:
            return
        # B05: explicit-games-only candidates never enter the legacy global
        # adventure registry (old games must not see them).
        content_sources.sync_plugin_adventure_sources(
            self._adventure_source_registry, self._plugins.global_scope_plugins(),
        )

    def _sync_module_catalogs(self) -> None:
        if self._plugins is None:
            return
        # B05: explicit-games-only candidates stay out of the global module
        # catalog chain (old games and the global compendium never consume them).
        self._dnd_module_catalogs, self._composed_core_catalogs = content_sources.composed_catalog_sources(
            self._plugins.global_scope_plugins(), ruleset_registry=self._ruleset_registry,
        )

    def module_catalog(self) -> Any:
        """DNDMOD-04：合并的模块内容目录（每次调用前同步）。"""

        self._sync_plugin_adventure_sources()
        self._sync_module_catalogs()
        return content_sources.module_catalog(self._dnd_module_catalogs, getattr(self, "_composed_core_catalogs", None))

    def module_content_sources(self, instance: Any = None) -> list[tuple[str, Any]]:
        """FIX-03 §5.1：模组 catalog 来源链，绑定冒险所属模块优先。"""

        from src.webui.content_scope import instance_module_sources
        scoped = instance_module_sources(self._plugins, instance, ruleset_registry=self._ruleset_registry)
        if scoped is not None:
            return content_sources.ordered_module_sources(scoped, instance)
        self._sync_module_catalogs()
        return content_sources.ordered_module_sources(self._dnd_module_catalogs, instance)

    def list_adventures(
        self, rule_id: str = "", world_id: str = "", language: str = "",
    ) -> dict[str, Any]:
        self._sync_plugin_adventure_sources()
        return adventures.list_adventures(
            self._adventure_dependencies,
            rule_id,
            world_id,
            language,
        )

    def adventure_detail(self, adventure_id: str, language: str = "") -> dict[str, Any]:
        self._sync_plugin_adventure_sources()
        return adventures.adventure_detail(
            self._adventure_dependencies,
            adventure_id,
            language,
        )

    def copy_adventure(
        self, adventure_id: str, body: dict[str, Any], language: str = "",
    ) -> dict[str, Any]:
        return adventures.copy_adventure(
            self._adventure_dependencies,
            adventure_id,
            body,
            language,
        )

    def create_adventure(
        self, body: dict[str, Any], language: str = "",
    ) -> dict[str, Any]:
        return adventures.create_adventure(
            self._adventure_dependencies,
            body,
            language,
        )

    def update_adventure(
        self, adventure_id: str, body: dict[str, Any], language: str = "",
    ) -> dict[str, Any]:
        return adventures.update_adventure(
            self._adventure_dependencies,
            adventure_id,
            body,
            language,
        )

    def delete_adventure(self, adventure_id: str) -> dict[str, Any]:
        return adventures.delete_adventure(
            self._adventure_dependencies,
            adventure_id,
        )

    def export_adventure(self, adventure_id: str) -> tuple[str, bytes]:
        return adventures.export_adventure(
            self._adventure_dependencies,
            adventure_id,
        )

    def import_adventure(
        self, payload: bytes, directory_id: str = "",
    ) -> dict[str, Any]:
        return adventures.import_adventure(
            self._adventure_dependencies,
            payload,
            directory_id,
        )

    def preview_adventure_script(self, payload: bytes, filename: str, language: str = "") -> dict[str, Any]:
        from src.webui.services import adventure_script_import
        return adventure_script_import.preview(self._adventure_dependencies, payload, filename, language)

    def prepare_adventure_script_source(self, payload: bytes, filename: str, language: str = "") -> dict[str, Any]:
        from src.adventures.external_import import parse_import
        return parse_import(payload, filename, self._adventure_dependencies.default_runtime_requirement(), language)

    def preview_content_text(self, text: str, filename: str, language: str = "") -> dict[str, Any]:
        return self.content_text_review.preview(text, filename, language)

    def review_content_text(self, draft: dict[str, Any]) -> dict[str, Any]:
        return self.content_text_review.review(draft)

    def commit_content_text(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.content_text_review.commit(body)

    def review_adventure_script(self, draft: dict[str, Any]) -> dict[str, Any]:
        from src.webui.services import adventure_script_import
        return adventure_script_import.review(self._adventure_dependencies, draft)

    async def organize_adventure_script(
        self, draft: dict[str, Any], instructions: str, language: str,
        emit: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> dict[str, Any]:
        from src.webui.services.adventure_ai_import import AdventureAiImportDependencies, organize
        dependencies = AdventureAiImportDependencies(self.generate_text, self.review_adventure_script)
        return await organize(dependencies, draft, instructions, language, emit)

    def commit_adventure_script(self, draft: dict[str, Any]) -> dict[str, Any]:
        from src.webui.services import adventure_script_import
        return adventure_script_import.commit(self._adventure_dependencies, draft)

    def list_world_templates(self, language: str = "") -> dict[str, Any]:
        # 确保已启用插件的世界模板世界书已同步（幂等）
        if self._plugins:
            try:
                plugins.sync_plugin_lorebooks(self._plugin_content_dependencies)
            except Exception:
                logger.warning("list_world_templates 同步插件世界书失败，已跳过", exc_info=True)
        return worlds.list_world_templates(self._world_dependencies, language)

    def cleanup_orphan_game_templates(self, world_id: str = "") -> int:
        return worlds.cleanup_orphan_game_templates(
            self._world_dependencies, world_id,
        )

    # ---- 创建游戏 ----

    def open_builder_context(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._builder_coordinator.open(payload)

    def set_plugin_availability_scope(self, plugin_id: str, scope: str) -> dict[str, Any]:
        return self._builder_coordinator.set_availability_scope(plugin_id, scope)

    def game_creation_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._explicit_selection.preview(payload)

    async def create_game(self, world_id: str, game_name: str = "",
                           group_name: str = "Web端", rule_id: str = "",
                           solo: bool = False,
                           lorebook_world_id: str = "",
                           difficulty: str = "standard",
                           description: str = "",
                           create_lorebook: bool = False,
                           blank_lorebook: bool = False,
                           source_world_id: str = "",
                           players: list[dict] | None = None,
                           custom_world: bool = False,
                           gm_uid: str = "",
                           room_password: str = "",
                           language: str = "",
                           scene_image: dict[str, Any] | None = None,
                           map_background: dict[str, Any] | None = None,
                           adventure_id: str = "",
                           adventure_source_kind: str = "",
                           adventure_source_id: str = "",
                           play_mode: str = "",
                           player_roll_mode: Any = UNSET,
                           narrative_perspective: Any = UNSET,
                           story_mode: Any = UNSET,
                           gm_style_override: Any = UNSET,
                           advancement_mode: Any = UNSET,
                           advancement_authority: Any = UNSET,
                           unclaimed_control_default: str = "",
                           world_ref: dict[str, Any] | None = None,
                           book_bindings: list[dict[str, Any]] | None = None,
                           module_selection: Any = None, selection_revision: str = "",
                           creation_request_id: str = "") -> dict[str, Any]:
        return await self._game_lifecycle.create_game(
            world_id=world_id, game_name=game_name, group_name=group_name,
            rule_id=rule_id, solo=solo, lorebook_world_id=lorebook_world_id,
            difficulty=difficulty, description=description,
            create_lorebook=create_lorebook, blank_lorebook=blank_lorebook,
            source_world_id=source_world_id, players=players,
            custom_world=custom_world, gm_uid=gm_uid,
            room_password=room_password, language=language,
            scene_image=scene_image, map_background=map_background,
            adventure_id=adventure_id,
            adventure_source_kind=adventure_source_kind,
            adventure_source_id=adventure_source_id,
            play_mode=play_mode,
            player_roll_mode=player_roll_mode,
            narrative_perspective=narrative_perspective,
            story_mode=story_mode,
            gm_style_override=gm_style_override,
            advancement_mode=advancement_mode,
            advancement_authority=advancement_authority,
            unclaimed_control_default=unclaimed_control_default,
            world_ref=world_ref, book_bindings=book_bindings,
            module_selection=module_selection, selection_revision=selection_revision, creation_request_id=creation_request_id,
        )

    # ---- 重开引用码 ----

    async def reset_game(self, game_key: str) -> dict[str, Any]:
        return await self._game_lifecycle.reset_game(game_key)

    async def restart_game(self, game_key: str) -> dict[str, Any]:
        return await self._game_lifecycle.restart_game(game_key)

    async def switch_world(self, game_key: str, world_id: str) -> dict[str, Any]:
        return await self._game_media.switch_world(game_key, world_id)

    async def create_from_seed(self, seed_code: str, solo: bool = False,
                               players: list[dict] | None = None,
                               gm_uid: str = "",
                               language: str = "",
                               scene_image: dict[str, Any] | None = None,
                               narrative_perspective: str = "",
                               story_mode: str = "") -> dict[str, Any]:
        return await self._game_lifecycle.create_from_seed(
            seed_code=seed_code, solo=solo, players=players, gm_uid=gm_uid,
            language=language, scene_image=scene_image,
            narrative_perspective=narrative_perspective,
            story_mode=story_mode,
        )

    async def update_scene_image(
        self,
        game_key: str,
        reference: dict[str, Any] | None = None,
        *,
        use_default: bool = False,
    ) -> dict[str, Any]:
        return await self._game_media.update_scene_image(
            game_key, reference, use_default=use_default,
        )

    async def update_map_background(
        self,
        game_key: str,
        selection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await maps.update_map_background(
            self._map_dependencies,
            game_key,
            selection,
        )

    # ---- AI 生成 ----

    async def test_connection(self, base_url: str, api_key: str,
                              model: str, proxy_url: str = "",
                              api_format: str = "openai") -> dict[str, Any]:
        return await generation.test_connection(
            self._connection_dependencies,
            base_url,
            api_key,
            model,
            proxy_url,
            api_format,
        )

    async def list_models(self, base_url: str, api_key: str,
                          proxy_url: str = "", api_format: str = "openai") -> dict[str, Any]:
        return await generation.list_models(
            self._connection_dependencies,
            base_url,
            api_key,
            proxy_url,
            api_format,
        )

    # ---- 内存 ----

    def list_memories(self, game_key: str, keyword: str = "",
                      limit: int = 20, offset: int = 0, *,
                      viewer_is_gm: bool = False) -> dict[str, Any]:
        """列出记忆；默认按玩家安全面过滤（GM 私有记忆需显式 viewer_is_gm）。"""

        return self._memory_service.list(
            game_key, keyword, limit, offset, viewer_is_gm=bool(viewer_is_gm),
        )

    async def update_memory(self, game_key: str, entry_id: int, updates: dict[str, Any]) -> dict[str, Any]:
        return await self._memory_service.update(game_key, entry_id, updates)

    async def delete_memory(self, game_key: str, entry_id: int) -> dict[str, Any]:
        return await self._memory_service.delete(game_key, entry_id)

    def export_game_memories(self, game_key: str) -> list[dict[str, Any]]:
        return self._memory_service.export_entries(game_key)

    async def replace_game_memories(self, game_key: str, entries: list[dict[str, Any]]) -> int:
        return await self._memory_service.replace_entries(game_key, entries)

    async def refresh_after_restore(
        self,
        *,
        restore_secrets: bool = False,
        reload_config: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Refresh in-memory SQLite connections, game registry, and config state after a full restore."""
        from src.webui.restore_admission import refresh_runtime_after_restore

        return await refresh_runtime_after_restore(
            data_dir=self.data_dir,
            rules_dir=self._rules_dir,
            worlds_dir=self._worlds_dir,
            registry=self._reg,
            lorebook=self._lore,
            memory=self._mem,
            config_state=self._config_state,
            restore_secrets=restore_secrets,
            reload_config=reload_config,
            refresh_content_sources=self.refresh_content_sources,
        )

    async def import_tavern_card(self, file_path: str = "", file_data: str = "",
                                 file_name: str = "card.png", game_key: str = "") -> dict[str, Any]:
        return await self._tavern_import.import_card(
            file_path, file_data, file_name, game_key,
        )

    # ----

    def get_map_locations(self, game_key: str, *, viewer: Viewer) -> dict[str, Any]:
        return maps.get_map_locations(self._map_dependencies, game_key, viewer=viewer)

    def map_background_asset(self, game_key: str, asset_id: str) -> Path | None:
        return maps.map_background_asset(
            self._map_dependencies,
            game_key,
            asset_id,
        )

    @staticmethod
    def _parse_key(game_key: str) -> tuple:
        return _parse_game_key(game_key)
