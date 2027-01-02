"""Top-level first-party D&D 2024 runtime boundary."""

from __future__ import annotations

from src.engine import module_hooks
from src.engine.dice_rng import server_rng

import logging
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.adventures import (
    ADVENTURE_GRAPH_FORMAT,
    AdventureResolver,
    LoadedAdventureBundle,
    binding_matches,
)
from src.adventures.graph_v2 import (
    ADVENTURE_GRAPH_FORMAT_V2,
    AdventureGraphV2Error,
    validate_graph_v2,
)
from src.engine import progression
from src.engine.legacy_game_projection import project_legacy_game_context
from src.engine.modules import adventure_runtime_state, legacy_combat, module_selection as sel_mod, ruleset_runtime
from .forms import cr_cap, eligible_forms, known_form_count, validate_selection
from src.engine.staged_transaction import fork_domain_state
from src.rulesets.dnd2024.adventure_migrations import (
    apply_unreleased_adventure_binding_migration,
)
from src.rulesets.bundle import LoadedRulesetBundle, RulesetBundleLoader
from src.rulesets.contracts import RulesetCapabilities
import src.rulesets.dnd2024.advancement_access as advancement_access
import src.rulesets.dnd2024.projections as projections
from src.rulesets.dnd2024.binding import rule_binding
from src.rulesets.dnd2024.character.attunement import attunement_state_for_projection
from src.rulesets.dnd2024.character.builder import Dnd2024CharacterBuilder
from src.rulesets.dnd2024.character.authoring.runtime_mixin import CharacterRuntimeMixin
from src.rulesets.dnd2024.character.llm_projection import project_llm_character_sheets
from src.rulesets.dnd2024.character.health_display import sync_health_display
from src.rulesets.dnd2024.character.primitives import ABILITY_IDS
from src.rulesets.dnd2024.character.species_rules import species_rest_duration_minutes
from src.rulesets.dnd2024.checks import settle_ability_check
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
    merge_live_character_projection,
)
from src.rulesets.dnd2024.character.permanent_modifiers import apply_item_permanent_effect, preserve_permanent_modifiers
from src.rulesets.dnd2024.narrative_profile import narrative_profile_excerpt
from src.rulesets.dnd2024.campaign import CAMPAIGN_INTENT_TYPES, Dnd2024CampaignEngine
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.field import Dnd2024FieldEngine, expire_world_clock
from src.rulesets.dnd2024.field.adjudication_views import attach_gameplay_views
import src.rulesets.dnd2024.combat.visibility as combat_visibility
from src.rulesets.dnd2024.combat import spatial as combat_spatial
from src.rulesets.dnd2024.combat import view as combat_view
from src.rulesets.dnd2024.combat.primitives import batch_starts_combat, current_turn_slot
from src.rulesets.dnd2024.combat.readiness import required_encounter_player_ids
from src.rulesets.dnd2024.content.catalog import DndContentCatalog
from src.rulesets.dnd2024.content.provider import (
    DndContentCatalogProvider,
    adventure_local_records,
)
from src.rulesets.dnd2024.content.rewards import reward_intents_from_outcome
from src.rulesets.dnd2024.encounters import EncounterPricing, scene_card
import src.rulesets.dnd2024.encounters.preview as encounter_preview
from src.rulesets.dnd2024.exploration import (
    EXPLORATION_INTENT_TYPES, Dnd2024ExplorationEngine,
    travel_options as exploration_travel_options,
)
from src.rulesets.dnd2024.exploration.event_tables import journey_content
from src.rulesets.dnd2024.exploration.scene_revision import SCENE_REVISION_INTENT_TYPES, resolve_revision
from src.rulesets.dnd2024.director import Dnd2024Director
from src.rulesets.dnd2024.director.planner import (
    plan_adventure_choice,
    plan_encounter_preset,
)
from src.rulesets.dnd2024.director.temporary_encounter import plan_temporary_encounter
from src.rulesets.dnd2024.companions import project_party_companions
from src.rulesets.dnd2024.director.turn import plan_director_fallback, request_enemies
from src.rulesets.dnd2024.play import (
    EncounterAccess,
    combat_narrative_projection,
    is_public_story_milestone,
    public_timeline_projection,
    resolve_story_encounter_access,
    resolve_v2_encounter_access,
)
from src.rulesets.dnd2024.progression import (
    Dnd2024AdvancementEngine,
    Dnd2024ProgressionCatalog,
    ProgressionCatalogError,
)
from src.rulesets.dnd2024.resting import Dnd2024RestEngine
from src.rulesets.dnd2024.resting.option_timing import check_rest_option_timing
from src.rulesets.dnd2024.spells import Dnd2024SpellSelection, SpellCatalogError
from src.rulesets.dnd2024.spells.species_spells import carry_species_cantrips
from src.rulesets.dnd2024.resting.species_cantrips import validate_species_cantrip_request
from src.rulesets.dnd2024 import adventure_validation  # noqa: F401  (MOD-01: 注册 adventure mechanics validator)


logger = logging.getLogger(__name__)


def _normalize_legacy_check_bonus(event: dict[str, Any]) -> dict[str, Any]:
    """Map pre-1C ``bless_bonus`` evidence onto the current public contract.

    Baseline check events stored the single Bless d4 as an integer
    ``bless_bonus`` and already folded it into ``total``, with no roll trace.
    Current consumers read ``check_bonus``.  Normalizing here -- in the
    presentation projection, not the persisted ledger -- keeps old saves
    readable without rewriting history.  Only the already-known bonus is
    mapped; the absent d4 trace is not fabricated.  A zero or absent bonus is
    returned unchanged, and an event that already carries ``check_bonus`` wins.
    """

    if "check_bonus" in event or "bless_bonus" not in event:
        return event
    try:
        bonus = int(event.get("bless_bonus") or 0)
    except (TypeError, ValueError):
        return event
    if bonus <= 0:
        return event
    normalized = dict(event)
    normalized["check_bonus"] = bonus
    return normalized


def _validate_class_feature_effects(bundle: LoadedRulesetBundle) -> None:
    """Every declared `effect_items` entry must be a legal v2 item.

    Done at load time, in the assembly layer, so a broken declaration fails
    where the content is read rather than the first time a feature is used.
    `features.models` only checks "array of objects" — it cannot import
    `combat.effect_items` at module scope without creating a cycle, and this
    runtime already depends on combat, so the semantic check belongs here.
    """

    from src.rulesets.dnd2024.combat.effect_items import validate_effect_item

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if "effect_items" in node:
                items = node["effect_items"]
                if not isinstance(items, list):
                    raise ValueError(f"{path}.effect_items must be an array")
                label = str(node.get("id") or path)
                for index, item in enumerate(items):
                    validate_effect_item(item, f"{label}.effect_items[{index}]")
            for key, value in node.items():
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")

    for kind in ("class_feature_catalog", "subclass_catalog"):
        for entity in bundle.list(kind):
            walk(entity, kind)

@dataclass(frozen=True, slots=True)
class _Dnd2024Capabilities(RulesetCapabilities):
    """D&D 2024 adds its declared spatial modes to the shared capability DTO.

    Kept here (rather than changing the generic contract) so the grid slice
    declares capability without widening the ruleset boundary for everyone.
    """

    combat_spatial_modes: tuple[str, ...] = ("theater", "zone", "grid")


class Dnd2024Runtime(CharacterRuntimeMixin):
    def scene_objective_context(self, instance: Any, *, viewer_is_gm: bool) -> dict[str, Any]:
        from src.engine.staged_transaction import fork_domain_state
        snapshot = fork_domain_state(instance)
        campaign = self._campaign_engine(snapshot, snapshot.language).gameplay_view(
            snapshot, '__public_scene__', viewer_is_gm,
        )
        step = (campaign.get('tutorial') or {}).get('current_step')
        if not step:
            return {}
        return {'current_nodes': [{'name': str(step.get('title') or '')[:160],
                                   'description': str(step.get('narration') or '')[:800]}],
                'objectives': [{'name': str(step.get('objective') or '')[:240], 'status': 'active'}]}

    def finale_preflight(self, instance: Any) -> list[str]:
        from src.rulesets.dnd2024.finale import preflight
        return preflight(instance)

    def settle_finale(self, instance: Any, receipt_id: str) -> dict[str, Any]:
        from src.rulesets.dnd2024.finale import settle
        return settle(instance, receipt_id)

    runtime_id = "core:dnd2024"
    runtime_version = 1
    expire_world_clock = expire_world_clock
    # The generic scene-to-board bridge reads this metadata; the D&D 2024 grid
    # contract is the only owner of its distance metric.
    distance_metric = combat_spatial.DISTANCE_METRIC
    # 显式 rest option 契约：generic rest service 只转发这里声明的请求字段；
    # 未声明该能力的 ruleset 不会收到 D&D 专属的 attunement / prepared_spells /
    # land_terrain / free_cast / recovery 参数。land_terrain 是 Circle of the Land
    # 每次长休必须记录的选择；prepared_spells 是一次准备替换（长休按职业策略、
    # 短休按特性预算如 Memorize Spell）；free_cast 是 Spell Mastery 在长休研究
    # 法术书时换掉的那一项；recovery 是短休的恢复预算；book_of_shadows 是
    # Pact of the Tome 在短休或长休结束时重唤影之书的选择；
    # species_cantrips 是 High Elf 长休时换一个物种戏法（S4）。
    rest_option_names = frozenset(
        {"attunement", "prepared_spells", "land_terrain", "free_cast", "recovery",
         "hunter_options", "wild_shape_forms", "book_of_shadows", "species_cantrips"}
    )
    capabilities = _Dnd2024Capabilities(
        experience_profile="dnd2024",
        character_builder="professional",
        character_lifecycle="rules_aware",
        authoritative_intents=True,
        deterministic_combat=True,
        automatic_intents=True,
        world_clock_expiry=True,
        versioned_state=True,
        session_zero=True,
        tutorial_coach=True,
        narrative_turns=True,
        adventure_formats=(ADVENTURE_GRAPH_FORMAT, ADVENTURE_GRAPH_FORMAT_V2),
        character_workbench=True,
    )

    def initialize_new_run(
        self, instance: Any, *, preserve_characters: bool,
    ) -> None:
        """Materialize a clean campaign projection for reset/restart."""

        ruleset_runtime.require_writable(instance)
        ruleset_runtime.replace_state(instance, {"state_schema_version": 1})
        self._campaign_engine(
            instance, str(getattr(instance, "language", "") or ""),
        ).initialize_state(instance)

    def __init__(
        self, bundles_dir: str | Path | None = None, *,
        adventures_dir: str | Path | None = None,
        director_mode: str = "assist",
    ):
        default = Path(__file__).resolve().parents[3] / "templates" / "rulesets"
        self._loader = RulesetBundleLoader(bundles_dir or default)
        self._bundle_cache: dict[str, LoadedRulesetBundle] = {}
        default_adventures = (
            Path(__file__).resolve().parents[3] / "templates" / "adventures"
        )
        adventures = adventures_dir or default_adventures
        # FIX-02 §4.1：runtime 不再自己持有"另一个 loader"。默认建一个单目录
        # resolver（standalone / 测试用；随应用发布的目录语义上是 builtin），
        # 生产由组合根注入全局唯一 resolver（set_adventure_resolver），因此
        # WebAPI 与 runtime 解析到同一个包。
        self._adventure_loader = AdventureResolver.single_directory(
            adventures,
            source_kind="user" if adventures_dir else "builtin",
        )
        # FIX-03 §5.2：模组 catalog 来源由组合根注入（默认无模组）。
        self._module_content_sources: Any = None
        self._composed_core_sources: Any = None
        self._director = Dnd2024Director(director_mode if director_mode in {"auto", "assist", "manual"} else "assist")

    def set_adventure_resolver(self, resolver: Any) -> None:
        """Adopt the application's unique AdventureResolver (composition injection)."""

        if resolver is None:
            return
        self._adventure_loader = resolver

    def set_module_content_sources(self, provider: Any) -> None:
        """Adopt module catalog sources; chain order stays owned by runtime (FIX-03 §5.2)."""
        self._module_content_sources = provider

    def set_composed_core_sources(self, provider: Any) -> None:
        self._composed_core_sources = provider

    def owning_module_id(self, instance: Any) -> str:
        """The content-pack module that owns the instance's bound adventure."""

        binding = getattr(instance, "adventure_binding", None)
        if not isinstance(binding, dict):
            return ""
        if str(binding.get("source_kind") or "") != "plugin":
            return ""
        return str(binding.get("source_id") or "")

    def _bound_adventure_or_none(self, instance: Any, locale: str) -> Any:
        """The bound adventure, or None when it cannot be resolved.

        内容目录只是"能解析出什么内容"的视图：绑定的冒险包缺失/变更时，游戏本身
        由战斗/战役路径 fail closed（``load_adventure`` 抛错），但目录链不应该跟着
        崩掉——模组内容仍然可解析（recovery / 诊断场景）。
        """

        try:
            return self.load_adventure(instance, locale)
        except Exception:  # noqa: BLE001 - 目录链对缺失冒险降级
            return None

    def content_catalog(self, instance: Any) -> DndContentCatalog:
        """The runtime's ordered content catalog chain (§5.1).

        adventure-local（绑定冒险里 catalog 形状的内容）→ owning module → 其它
        模组 → core D&D content。组合根只注入模组来源。
        """

        locale = str(getattr(instance, "language", "") or "")
        adventure = self._bound_adventure_or_none(instance, locale)
        provider = DndContentCatalogProvider(
            module_sources=self._module_content_sources,
            core_sources=lambda _instance: self._core_content_sources(),
            composed_core_sources=self._composed_core_sources, strict=bool(instance is not None and (getattr(instance, "allowed_package_ids", None) is not None or sel_mod.inspect_selection(instance).get("mode") in (sel_mod.MODE_EXPLICIT, sel_mod.MODE_PROTECTED_INVALID))),
        )
        return provider.catalog_for(
            instance,
            owning_module_id=self.owning_module_id(instance),
            adventure_label=(
                f"adventure:{adventure.manifest.adventure_id}"
                if adventure is not None else ""
            ),
            adventure_records=(
                adventure_local_records(
                    adventure.entities,
                    source_label=(
                        f"adventure:{adventure.manifest.adventure_id}"
                        if adventure is not None else ""
                    ),
                )
                if adventure is not None else None
            ),
        )

    def adventure_reward_intents(
        self, instance: Any, outcome: Mapping[str, Any], *, recipient_uid: str = "", locale: str = "",
    ) -> list[dict[str, Any]]:
        """FIX-03 §5.5：adventure outcome 的 item_reward → 权威奖励 intent（只投影不写 inventory）。"""
        return reward_intents_from_outcome(
            self.content_catalog(instance), dict(outcome or {}),
            default_source=self.adventure_content_source(instance), recipient_uid=str(recipient_uid or ""),
        )

    def adventure_content_source(self, instance: Any) -> str:
        """Default source for v1 bare refs: the owning module, else the adventure."""
        owning = self.owning_module_id(instance)
        if owning:
            return f"module:{owning}"
        locale = str(getattr(instance, "language", "") or "")
        adventure = self._bound_adventure_or_none(instance, locale)
        return f"adventure:{adventure.manifest.adventure_id}" if adventure is not None else ""

    def _core_content_sources(self) -> list[Any]:
        """Core D&D content contributed by the ruleset bundle itself (``core:srd``)."""
        from src.rulesets.dnd2024.content.catalog import core_catalog_sources
        return list(core_catalog_sources())

    def core_content_sources(self) -> list[Any]:
        return self._core_content_sources()

    def composed_catalog_validator(self) -> Any:
        from src.rulesets.dnd2024.content.catalog import validate_composed_catalog_records
        return validate_composed_catalog_records

    def adventure_rules_evaluator(self, instance: Any) -> Any:
        """FIX-04 §6.4：``rules.*`` gate 的 D&D adapter（证据不足 = 不放行）。

        只读权威状态，不掷骰、不改状态；未知 outcome id 返回 False（不猜）。
        """

        def evaluator(gate_type: str, gate_id: str, expected: Any) -> bool:
            try:
                if gate_type == "rules.party_level":
                    return self._party_level(instance) >= int(expected or 0)
                if gate_type == "rules.item_possession":
                    return self._party_has_item(instance, gate_id) is bool(expected)
                if gate_type == "rules.outcome":
                    return self._rules_outcome(instance, gate_id) == str(expected or "")
            except Exception:  # noqa: BLE001 - 读取失败 = 证据不足 = 不满足
                return False
            return False

        return evaluator

    @staticmethod
    def _party_level(instance: Any) -> int:
        def level_of(sheet: Any) -> int:
            sheet = sheet if isinstance(sheet, dict) else {}
            raw_canonical = sheet.get("ruleset_character")
            canonical: dict[str, Any] = raw_canonical if isinstance(raw_canonical, dict) else {}
            raw_build = canonical.get("build")
            build: dict[str, Any] = raw_build if isinstance(raw_build, dict) else {}
            levels = build.get("class_levels") or sheet.get("class_levels") or []
            highest = max(
                (
                    int(row.get("level", 0) or 0)
                    for row in levels
                    if isinstance(row, dict)
                ),
                default=0,
            )
            try:
                return max(highest, int(sheet.get("level", 0) or 0))
            except (TypeError, ValueError):
                return highest

        return max(
            (level_of(instance.get_character_sheet(uid)) for uid in instance.players),
            default=0,
        )

    @staticmethod
    def _party_has_item(instance: Any, item_id: str) -> bool:
        wanted = str(item_id or "").strip().casefold()
        if not wanted:
            return False
        for uid in instance.players:
            sheet = instance.get_character_sheet(uid) or {}
            rows: list[Any] = []
            for key in ("inventory", "equipment", "key_items"):
                value = sheet.get(key)
                if isinstance(value, list):
                    rows.extend(value)
            for row in rows:
                if not isinstance(row, dict):
                    continue
                for key in ("id", "name", "item_id"):
                    if str(row.get(key) or "").strip().casefold() == wanted:
                        return True
        return False

    @staticmethod
    def _rules_outcome(instance: Any, outcome_id: str) -> str:
        """One canonical rules outcome id → its current status string."""

        state = ruleset_runtime.read_state(instance)
        state = state if isinstance(state, dict) else {}
        raw_combat = state.get("combat")
        combat: dict[str, Any] = raw_combat if isinstance(raw_combat, dict) else {}
        if str(outcome_id or "") == "combat_ended":
            status = str(combat.get("status") or "none")
            if status == "ended":
                return "ended"
            if status == "active":
                return "active"
            return "pending"
        outcomes = state.get("outcomes")
        if isinstance(outcomes, dict):
            return str(outcomes.get(str(outcome_id or "")) or "")
        return ""

    def adventure_reward_converter(self, instance: Any) -> Any:
        """FIX-04 §6.7/§5.5：adventure item_reward → DNDMOD-03 reward intent。"""

        from src.rulesets.dnd2024.content.rewards import reward_intent_from_ref

        catalog = self.content_catalog(instance)
        default_source = self.adventure_content_source(instance)

        def converter(raw_ref: Any, source: str, recipient: str) -> dict[str, Any]:
            return reward_intent_from_ref(
                catalog,
                raw_ref,
                default_source=str(source or default_source),
                recipient_uid=recipient,
            )

        return converter

    def adventure_milestone_hook(self, instance: Any) -> Any:
        """T08：绑定模组的里程碑升级事件监听器工厂。"""
        import src.rulesets.dnd2024.adventure_advancement as adventure_advancement
        return adventure_advancement.milestone_hook(self, instance)

    def load_adventure(
        self, instance: Any, locale: str = "",
    ) -> LoadedAdventureBundle | None:
        binding = getattr(instance, "adventure_binding", None)
        if not isinstance(binding, dict) or not str(binding.get("adventure_id") or ""):
            return None
        # 来源身份存在时只在该来源内解析（不回退）；旧绑定按"当前唯一"解析，
        # 重名冲突由 resolve_binding 抛 AdventureSourceConflict → 调用方 fail closed。
        resolution = self._adventure_loader.resolve_binding(binding, locale)
        bundle = resolution.bundle
        from src.adventures.compatibility import compatibility_reasons
        reasons = compatibility_reasons(bundle.manifest, self, str(getattr(instance, 'world_id', '') or ''), str(getattr(instance, 'rule_id', '') or ''))
        if reasons:
            raise ValueError("bound adventure package is incompatible with this rules runtime")
        if (
            bundle.manifest.world_policy == "fixed"
            and str(getattr(instance, "world_id", "") or "")
            != bundle.manifest.recommended_world_id
        ):
            raise ValueError("bound adventure package is incompatible with the selected world")
        expected = resolution.binding(str(getattr(instance, "world_id", "") or ""))
        if not binding_matches(binding, expected):
            raise ValueError("bound adventure package is missing or has changed")
        return bundle

    def load_bundle(self, locale: str = "") -> LoadedRulesetBundle:
        cache_key = str(locale or "").replace("_", "-")
        cached = self._bundle_cache.get(cache_key)
        if cached is not None:
            return cached
        bundle = self._loader.load("dnd2024_srd", locale)
        if bundle.manifest.runtime_id != self.runtime_id:
            raise ValueError(f"bundle runtime {bundle.manifest.runtime_id} does not match {self.runtime_id}")
        from .character.species import validate_species_declarations
        from .items.activation import validate_item_declarations
        from .maps.tactical_map import validate_tactical_maps
        from .spells.descriptions import validate_spell_descriptions
        from .treasure import validate_treasure_tables

        validate_item_declarations(bundle)
        validate_tactical_maps(bundle)
        validate_spell_descriptions(bundle)
        validate_treasure_tables(bundle)
        validate_species_declarations(bundle)
        _validate_class_feature_effects(bundle)
        self._bundle_cache[cache_key] = bundle
        return bundle

    def set_spell_bundle_provider(self, provider: Any) -> None:
        """Adopt optional composed spell bundle provider (two-tier fallback)."""
        self._spell_bundle_provider = provider

    def _adventure_local_catalog_source(
        self, instance: Any, locale: str = "",
    ) -> tuple[str, dict[str, dict[str, Any]]] | None:
        if instance is None:
            return None
        eff_locale = str(locale or getattr(instance, "language", "") or "")
        adventure = self._bound_adventure_or_none(instance, eff_locale)
        if adventure is None:
            return None
        label = f"adventure:{adventure.manifest.adventure_id}"
        records = adventure_local_records(adventure.entities, source_label=label)
        if not records:
            return None
        return label, records

    def _content_bundle(self, locale: str = "", instance: Any = None) -> LoadedRulesetBundle:
        provider = getattr(self, "_spell_bundle_provider", None)
        if provider is None:
            return self.load_bundle(locale)
        return provider(locale, instance, self.load_bundle, self._adventure_local_catalog_source)

    def narrative_advancement_prompt(self, instance: Any, locale: str) -> str:
        """Expose D&D advancement instructions through the generic runtime boundary."""

        return advancement_access.prompt_instruction(instance, locale)

    def apply_narrative_advancement_rewards(
        self, instance: Any, update: dict[str, Any],
    ) -> list[str]:
        """Apply AI-authored advancement tags under the configured authority policy."""

        return advancement_access.apply_ai_rewards(instance, update)

    def game_detail_projection(self, instance: Any) -> dict[str, Any]:
        """Contribute D&D-only detail fields through the generic read boundary."""

        return {
            "advancement": advancement_access.project(instance),
            "companions": project_party_companions(instance),
        }

    def project_intent_result(
        self, instance: Any, result: dict[str, Any], viewer_id: str, viewer_is_gm: bool,
    ) -> dict[str, Any]:
        """Strip monster stat blocks from intent/automation payloads for non-GMs."""

        is_preview = bool(result.get("preview"))
        projected = result if viewer_is_gm else combat_visibility.public_intent_result(
            result, viewer_id=viewer_id, viewer_is_gm=False,
        )
        if is_preview:
            # 预览回显的名单。**在投影之后**算：它读的就是这位观看者拿到的批次，
            # 于是"圈里有东西"不会比事件本身多说一个字——反过来（先算名单再投影）
            # 会把被摘掉的那些事件里的人名带出来，和 S1 是同一种漏。
            projected = {**projected, "affected": combat_view.preview_affected(projected)}
        return projected

    def configure_live_advancement(
        self, instance: Any, mode: str, authority: str,
    ) -> dict[str, Any]:
        return advancement_access.configure(instance, mode, authority)

    def live_advancement_policy(self, instance: Any) -> dict[str, Any]:
        return advancement_access.project(instance)

    def live_advancement_status(self, instance: Any) -> dict[str, Any]:
        return advancement_access.view(instance)

    def validate_live_advancement(
        self, instance: Any, user_id: str, target_level: int,
    ) -> None:
        advancement_access.require_entitlement(instance, user_id, target_level)

    def snapshot_live_advancement(self, instance: Any) -> Any:
        return advancement_access.snapshot(instance)

    def consume_live_advancement(
        self, instance: Any, user_id: str, target_level: int,
    ) -> None:
        advancement_access.consume(instance, user_id, target_level)

    def reconcile_live_advancement(self, instance: Any, user_id: str) -> None:
        advancement_access.reconcile_after_level_up(instance, user_id)

    def restore_live_advancement(self, instance: Any, snapshot: Any) -> None:
        advancement_access.restore(instance, snapshot)

    def apply_live_advancement_control(
        self, instance: Any, command: dict[str, Any],
    ) -> dict[str, Any]:
        return advancement_access.control(instance, command)

    def migrate_adventure_binding(
        self, instance: Any, expected: dict[str, Any],
    ) -> bool | None:
        """Apply D&D-owned compatibility for known unreleased adventure digests."""

        return apply_unreleased_adventure_binding_migration(instance, expected)

    def is_public_story_milestone(self, batch: dict[str, Any]) -> bool:
        return is_public_story_milestone(batch)

    def public_timeline_projection(self, batch: dict[str, Any], locale: str) -> dict[str, str]:
        return public_timeline_projection(batch, locale)

    def combat_narrative_projection(self, instance: Any, batch: dict[str, Any], locale: str) -> dict[str, Any] | None:
        return combat_narrative_projection(self, instance, batch, locale)

    def _campaign_engine(
        self, instance: Any, locale: str = "",
    ) -> Dnd2024CampaignEngine:
        adventure = self.load_adventure(instance, locale)
        return Dnd2024CampaignEngine(
            self._content_bundle(locale, instance), adventure.adventure if adventure is not None else None,
        )

    def _exploration_engine(
        self, locale: str = "", travel: Any = None, *, instance: Any = None,
    ) -> Dnd2024ExplorationEngine:
        bundle = self._content_bundle(locale, instance)
        return Dnd2024ExplorationEngine(
            bundle, locale=locale, bundle_validated=True, travel=travel,
            content=journey_content(self, instance) if instance is not None else None,
            locale_loader=lambda loc: self._content_bundle(loc, instance),
            supported_locales=tuple(bundle.manifest.supported_locales),
        )

    def travel_options(
        self, instance: Any, travel: Any, *, transport: str = "foot", pace: str = "normal",
    ) -> dict[str, Any]:
        """Cost every reachable node without rolling or writing.

        Read-only by construction; the generic web layer reaches this through
        ``getattr``, the way it asks ``rest_duration_minutes``.
        """

        return exploration_travel_options(instance, travel, transport=transport, pace=pace)

    def _combat_engine(
        self,
        instance: Any,
        access: Any = None,
        locale: str = "",
    ) -> Dnd2024CombatEngine:
        adventure = self.load_adventure(instance, locale)
        use_adventure_catalog = (
            adventure is not None
            and isinstance(access, EncounterAccess)
            and access.mode == "story"
        )
        catalogs = (
            adventure.list("encounter_catalog")
            if use_adventure_catalog and adventure is not None
            else []
        )
        if len(catalogs) > 1:
            raise ValueError("adventure package contains multiple encounter catalogs")
        catalog = catalogs[0] if catalogs else None
        # FIX-03 §5.3：把运行时内容目录交给战斗引擎，模块 encounter_profile /
        # ContentRef enemy 才能解析成 canonical 敌人实例。
        content_catalog = self.content_catalog(instance)
        content_source = f"adventure:{adventure.manifest.adventure_id}" if adventure else ""
        bundle = self._content_bundle(locale, instance)
        locale_loader = lambda loc: self._content_bundle(loc, instance)
        if access is None:
            return Dnd2024FieldEngine(
                bundle, encounter_catalog=catalog,
                content_catalog=content_catalog, content_source=content_source,
                bundle_validated=True, locale_loader=locale_loader,
                supported_locales=tuple(bundle.manifest.supported_locales),
            )
        return Dnd2024FieldEngine(
            bundle, access, catalog,
            content_catalog=content_catalog, content_source=content_source,
            bundle_validated=True, locale_loader=locale_loader,
            supported_locales=tuple(bundle.manifest.supported_locales),
        )

    def _encounter_access(
        self,
        instance: Any, campaign: dict[str, Any], intent: dict[str, Any] | None = None,
    ) -> EncounterAccess:
        """Resolve the authoritative encounter mode for one call.

        Story binding wins. Without one, a loaded but inactive adventure leaves
        free play available. An active adventure that does not grant a canonical
        encounter never falls back to the generic training catalog: it reports
        ``unprepared`` unless the GM explicitly declares a sandbox encounter.
        """

        if str(adventure_runtime_state.play_mode(instance) or "").casefold() == "free":
            return EncounterAccess.sandbox()
        # FIX-04 §6.9：绑定的是 Adventure v2 → 遭遇由**v2 进度**（active 节点的
        # encounter_ref）决定，不再走 v1 tutorial step；v1 路径原样保留。
        v2 = self._v2_encounter_access(instance)
        if v2 is not None:
            if v2.mode == "story":
                if v2.status == "pending" and not v2.encounter_preset_id:
                    return EncounterAccess.unbound_story(
                        adventure_id=v2.adventure_id,
                        origin_step_id=v2.origin_step_id,
                    )
                return v2
            if str((intent or {}).get("mode") or "") == "sandbox":
                return EncounterAccess.sandbox()
            if v2.unprepared:
                return v2
            return EncounterAccess.sandbox() if v2.status == "resolved" else v2
        story = resolve_story_encounter_access(instance, campaign)
        if story.mode == "story":
            # 剧情步骤声明了战斗，却没有可用的 canonical preset：这同样是
            # “尚未准备遭遇”，不能拿通用目录里的预设顶上。
            if story.status == "pending" and not story.encounter_preset_id:
                return EncounterAccess.unbound_story(
                    adventure_id=story.adventure_id,
                    origin_step_id=story.origin_step_id,
                )
            return story
        tutorial = campaign.get("tutorial") if isinstance(campaign, dict) else None
        tutorial = tutorial if isinstance(tutorial, dict) else {}
        if str(tutorial.get("status") or "") == "active":
            # 只有 GM 在提交里显式声明 sandbox 时才离开冒险包；这是刻意的
            # "准备自由遭遇"操作，而不是缺绑定时的隐式回退。
            if str((intent or {}).get("mode") or "") == "sandbox":
                return EncounterAccess.sandbox()
            step = tutorial.get("current_step")
            step = step if isinstance(step, dict) else {}
            return EncounterAccess.unbound_story(
                adventure_id=str(tutorial.get("adventure_id") or ""),
                origin_step_id=str(step.get("id") or ""),
            )
        return EncounterAccess.sandbox()

    def _v2_encounter_access(self, instance: Any) -> EncounterAccess | None:
        """§6.9：v2 绑定时的剧情遭遇访问权；非 v2 返回 ``None``（走 v1 路径）。"""

        progress = adventure_runtime_state.progress(instance)
        if not isinstance(progress, dict) or not progress:
            return None
        try:
            locale = str(getattr(instance, "language", "") or "")
            bundle = self.load_adventure(instance, locale)
        except Exception:  # noqa: BLE001 - 绑定不可解析时交给既有路径 fail closed
            return None
        if bundle is None or str(bundle.manifest.format) != ADVENTURE_GRAPH_FORMAT_V2:
            return None
        try:
            adventure = validate_graph_v2(bundle.adventure)
        except AdventureGraphV2Error:
            return None
        return resolve_v2_encounter_access(instance, adventure, progress, bundle=bundle)

    def _builder(self, draft: dict[str, Any], instance: Any = None) -> Dnd2024CharacterBuilder:
        # C01: an explicit per-game context (instance) scopes the composed
        # bundle; None keeps the shared global view (legacy behavior).
        return Dnd2024CharacterBuilder(self._content_bundle(str(draft.get("locale") or ""), instance))

    @staticmethod
    def _class_uses_spells(bundle: LoadedRulesetBundle, class_ref: str) -> bool:
        class_entity = bundle.get("class", class_ref.removeprefix("class:")) or {}
        return bool(class_entity.get("spellcasting_ability"))

    def _configure_class_spells(
        self, bundle: LoadedRulesetBundle, character: dict[str, Any], choices: Any,
    ) -> dict[str, Any]:
        class_levels = character.get("build", {}).get("class_levels") or []
        class_ref = str(class_levels[0].get("class_ref") or "") if class_levels else ""
        if not self._class_uses_spells(bundle, class_ref):
            return character
        return Dnd2024SpellSelection(bundle).configure(character, choices)

    @staticmethod
    def _sync_class_resources(
        bundle: LoadedRulesetBundle, character: dict[str, Any],
    ) -> dict[str, Any]:
        if (
            bundle.get("progression_catalog", "srd_classes") is None
            or bundle.get("rest_catalog", "srd_recovery") is None
        ):
            return character
        return Dnd2024RestEngine(bundle).sync_resources(character)

    def game_binding(self, rule: Any, locale: str) -> dict[str, Any]:
        del rule
        return rule_binding(self._content_bundle(locale))

    def describe_experience(self, rule: Any, locale: str) -> dict[str, Any]:
        del rule
        bundle = self._content_bundle(locale)
        return {
            "profile": "dnd2024",
            "builder_mode": "professional",
            "modes": ["quick", "guided", "expert"],
            "content_version": bundle.manifest.content_version,
            "locale": bundle.locale,
        }

    def builder_choices(self, rule: Any, draft: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        del rule
        choices = self._builder(draft, instance).choices(draft)
        class_ref = str(draft.get("class_ref") or "")
        if class_ref == "class:druid":
            level = int(draft.get("level") or 1)
            count = known_form_count(level)
            # 1 级还没有 Wild Shape，不要在建卡页面摆出一堆选不了的形态。
            if count:
                bundle = self._content_bundle(str(draft.get("locale") or ""), instance)
                entries = [
                    entry for catalog in bundle.list("monster_catalog")
                    for entry in catalog.get("entries") or []
                ]
                choices["known_forms"] = {
                    "count": count,
                    "cr_cap": cr_cap(level),
                    "options": eligible_forms(entries, level),
                    "selected": list(draft.get("known_form_refs") or []),
                }
        if class_ref:
            try:
                choices["class_spells"] = Dnd2024SpellSelection(
                    self._content_bundle(str(draft.get("locale") or ""), instance)
                ).options(class_ref, 1, character=self._draft_spell_proxy(draft, class_ref))
            except (ProgressionCatalogError, SpellCatalogError):
                choices["class_spells"] = {}
        else:
            choices["class_spells"] = {}
        return choices

    @staticmethod
    def _draft_spell_proxy(draft: Mapping[str, Any], class_ref: str) -> dict[str, Any]:
        level = int(draft.get("level", 1) or 1)
        features_block: dict[str, Any] = {}
        raw_features = draft.get("features")
        if isinstance(raw_features, Mapping) and raw_features.get("subclass_ref"):
            features_block["subclass_ref"] = str(raw_features["subclass_ref"])
        raw_choices = draft.get("feature_choices")
        if isinstance(raw_choices, list):
            features_block["feature_choices"] = [
                dict(row) for row in raw_choices if isinstance(row, Mapping)
            ]
        return {
            "build": {
                "level": level,
                "class_levels": [{"class_ref": class_ref, "level": level}],
            },
            "features": features_block,
        }

    def validate_character(self, rule: Any, draft: dict[str, Any], *, instance: Any = None) -> list[str]:
        del rule
        errors = self._builder(draft, instance).validate(draft)
        if errors:
            return errors
        class_ref = str(draft.get("class_ref") or "")
        bundle = self._content_bundle(str(draft.get("locale") or ""), instance)
        if not self._class_uses_spells(bundle, class_ref):
            return errors
        _parsed, spell_errors = Dnd2024SpellSelection(
            bundle
        ).validate(
            class_ref, 1, draft.get("class_spell_choices"),
            character=self._draft_spell_proxy(draft, class_ref),
        )
        form_errors: list[str] = []
        if class_ref == "class:druid":
            entries = [
                entry for catalog in bundle.list("monster_catalog")
                for entry in catalog.get("entries") or []
            ]
            form_errors = validate_selection(
                draft.get("known_form_refs") or [], int(draft.get("level") or 1), entries,
            )
        return [*errors, *spell_errors, *form_errors]

    def derive_character(self, rule: Any, draft: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        del rule
        errors = self.validate_character(None, draft, instance=instance)
        if errors:
            raise ValueError("; ".join(errors))
        bundle = self._content_bundle(str(draft.get("locale") or ""), instance)
        character = Dnd2024CharacterBuilder(bundle).derive(draft)
        character = self._configure_class_spells(
            bundle, character, draft.get("class_spell_choices")
        )
        return self._sync_class_resources(bundle, character)

    def finalize_character(self, rule: Any, draft: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        del rule
        canonical = self.derive_character(None, draft, instance=instance)
        return {
            **self._builder(draft, instance).project_legacy(canonical),
            "rule_binding": deepcopy(canonical["rule_binding"]),
            "ruleset_character": canonical,
        }

    def normalize_character_submission(
        self, rule: Any, character: dict[str, Any], locale: str = "", *, instance: Any = None,
    ) -> dict[str, Any]:
        del rule
        from src.rulesets.dnd2024.character.authoring.roll import preserve_ability_roll
        canonical = character.get("ruleset_character")
        canonical_locale = (
            str(canonical.get("locale") or "") if isinstance(canonical, dict) else ""
        )
        bundle = self._content_bundle(canonical_locale or locale, instance=instance)
        builder = Dnd2024CharacterBuilder(bundle)
        if not isinstance(canonical, dict):
            return builder.normalize_submission(character)
        build = canonical.get("build")
        raw_level = build.get("level", 1) if isinstance(build, dict) else 1
        if isinstance(raw_level, bool):
            raise ValueError("professional character level is invalid")
        try:
            level = int(raw_level)
        except (TypeError, ValueError) as exc:
            raise ValueError("professional character level is invalid") from exc
        if level <= 1:
            rebuilt = builder.normalize_submission(character, keep_pool_records=True)["ruleset_character"]
            # 永久修正是建卡选择之外的事实，须在法术 DC/派生缓存按属性算之前贴回。
            rebuilt = preserve_permanent_modifiers(bundle, canonical, rebuilt)
            spell_choices = build.get("class_spell_choices") if isinstance(build, dict) else None
            try:
                rebuilt = self._configure_class_spells(bundle, rebuilt, spell_choices)
                rebuilt = self._sync_class_resources(bundle, rebuilt)
            except SpellCatalogError as exc:
                raise ValueError(f"professional character spell choices are invalid: {exc}") from exc
            carry_species_cantrips(canonical, rebuilt, bundle)
            preserved_roll = preserve_ability_roll(canonical.get("ability_roll"))
            if preserved_roll is not None:
                rebuilt["ability_roll"] = preserved_roll
            return {
                **builder.project_legacy(rebuilt),
                "rule_binding": deepcopy(rebuilt["rule_binding"]),
                "ruleset_character": rebuilt,
            }

        progression = canonical.get("progression")
        history = progression.get("history") if isinstance(progression, dict) else None
        if not isinstance(history, list) or len(history) != level - 1:
            raise ValueError("professional character advancement history is incomplete")
        creation_submission = deepcopy(character)
        creation_canonical = creation_submission["ruleset_character"]
        creation_build = creation_canonical.get("build")
        class_levels = creation_build.get("class_levels") if isinstance(creation_build, dict) else None
        if not isinstance(class_levels, list) or len(class_levels) != 1:
            raise ValueError("professional character must contain one class choice")
        creation_build["level"] = 1
        class_levels[0]["level"] = 1
        creation_canonical.pop("progression", None)
        rebuilt = builder.normalize_submission(creation_submission)["ruleset_character"]
        try:
            rebuilt = self._configure_class_spells(
                bundle, rebuilt, creation_build.get("class_spell_choices"),
            )
        except SpellCatalogError as exc:
            raise ValueError(f"professional character spell choices are invalid: {exc}") from exc
        engine = Dnd2024AdvancementEngine(bundle)
        for expected_level, entry in enumerate(history, start=2):
            if not isinstance(entry, dict) or entry.get("to_level") != expected_level:
                raise ValueError("professional character advancement history is not sequential")
            choices = entry.get("choices")
            if not isinstance(choices, dict):
                raise ValueError("professional character advancement choices are invalid")
            try:
                # 老卡是逐级重放出来的：这一路径允许"本切片之前没有池记录"
                # 的卡跳过必填槽，否则任何 2 级以上的旧魔契师卡都打不开。
                rebuilt = engine.apply_next_level(rebuilt, choices, allow_legacy_pool=True)
            except ProgressionCatalogError as exc:
                raise ValueError(f"professional character advancement is invalid: {exc}") from exc
        # 升级重放从建卡属性起步；重放后再贴回，ASI 仍按未加成属性校验。
        rebuilt = preserve_permanent_modifiers(bundle, canonical, rebuilt)
        rebuilt = self._sync_class_resources(bundle, rebuilt)
        carry_species_cantrips(canonical, rebuilt, bundle)
        preserved_roll = preserve_ability_roll(canonical.get("ability_roll"))
        if preserved_roll is not None:
            rebuilt["ability_roll"] = preserved_roll
        projected = builder.project_legacy(rebuilt)
        return {
            **projected,
            "rule_binding": deepcopy(rebuilt["rule_binding"]),
            "ruleset_character": rebuilt,
        }

    def progression_table(
        self, rule: Any, class_ref: str, start_level: int = 1, end_level: int = 20,
        locale: str = "", *, instance: Any = None,
    ) -> list[dict[str, Any]]:
        del rule
        return Dnd2024ProgressionCatalog.from_bundle(
            self._content_bundle(locale, instance)
        ).range(class_ref, start_level, end_level)

    def preview_advancement(
        self, rule: Any, character: dict[str, Any], choices: dict[str, Any] | None = None, *, instance: Any = None,
    ) -> dict[str, Any]:
        del rule
        canonical = character.get("ruleset_character")
        locale = str(canonical.get("locale") or "") if isinstance(canonical, dict) else ""
        return Dnd2024AdvancementEngine(self._content_bundle(locale, instance)).preview_next_level(character, choices)

    def apply_advancement(
        self, rule: Any, character: dict[str, Any], choices: dict[str, Any] | None = None, *, instance: Any = None,
    ) -> dict[str, Any]:
        del rule
        canonical = character.get("ruleset_character")
        locale = str(canonical.get("locale") or "") if isinstance(canonical, dict) else ""
        bundle = self._content_bundle(locale, instance)
        advanced = Dnd2024AdvancementEngine(bundle).apply_next_level(character, choices)
        advanced = self._sync_class_resources(bundle, advanced)
        return self._live_projection(character, advanced, bundle, instance=instance)

    def apply_permanent_modifier(self, rule: Any, character: dict[str, Any], request: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        """Apply one held item's permanent effect; returns the live projection."""
        del rule
        canonical = character.get("ruleset_character") if isinstance(character, dict) else None
        locale = str(canonical.get("locale") or "") if isinstance(canonical, dict) else ""
        bundle = self._content_bundle(locale, instance)
        updated = apply_item_permanent_effect(character, bundle, request)
        return self._live_projection(character, updated, bundle, instance=instance)

    def missing_advancement_choices(
        self, rule: Any, character: dict[str, Any], *, instance: Any = None,
    ) -> list[dict[str, Any]]:
        """Choices this character still owes, in level order."""

        del rule
        canonical = character.get("ruleset_character")
        locale = str(canonical.get("locale") or "") if isinstance(canonical, dict) else ""
        return Dnd2024AdvancementEngine(
            self._content_bundle(locale, instance)
        ).missing_choices(character)

    def repair_advancement(
        self,
        rule: Any,
        character: dict[str, Any],
        repairs: dict[str, Any] | None = None, *, instance: Any = None,
    ) -> dict[str, Any]:
        """Fill a character's outstanding choices without moving its level."""

        del rule
        canonical = character.get("ruleset_character")
        locale = str(canonical.get("locale") or "") if isinstance(canonical, dict) else ""
        bundle = self._content_bundle(locale, instance)
        repaired = Dnd2024AdvancementEngine(bundle).repair_choices(character, repairs)
        repaired = self._sync_class_resources(bundle, repaired)
        return self._live_projection(character, repaired, bundle, instance=instance)

    def prepared_spell_options(
        self, rule: Any, character: dict[str, Any], *, instance: Any = None,
    ) -> dict[str, Any]:
        """Read-only: what this character may prepare right now."""

        del rule
        canonical = character.get("ruleset_character")
        if not isinstance(canonical, dict):
            canonical = character
        locale = str(canonical.get("locale") or "")
        bundle = self._content_bundle(locale, instance)
        return Dnd2024SpellSelection(bundle).preparation_options(canonical)

    def complete_rest(
        self, rule: Any, character: dict[str, Any], rest: str,
        hit_die_rolls: dict[str, list[int]] | None = None,
        attunement: dict[str, Any] | None = None,
        prepared_spells: dict[str, Any] | None = None,
        land_terrain: str | None = None,
        free_cast: dict[str, Any] | None = None,
        recovery: dict[str, Any] | None = None,
        hunter_options: dict[str, Any] | None = None,
        wild_shape_forms: dict[str, Any] | None = None,
        book_of_shadows: dict[str, Any] | None = None,
        species_cantrips: dict[str, Any] | None = None,
        now_minute: int | None = None,
        *,
        instance: Any = None,
    ) -> dict[str, Any]:
        del rule
        canonical = character.get("ruleset_character")
        locale = str(canonical.get("locale") or "") if isinstance(canonical, dict) else ""
        bundle = self._content_bundle(locale, instance)
        if attunement is not None and not isinstance(attunement, dict):
            # 同调 payload 是明确的窄契约：非对象直接拒绝，不做猜测式解构。
            raise ValueError("attunement must be an object")
        if land_terrain is not None and not isinstance(land_terrain, str):
            raise ValueError("land_terrain must be a string")
        if free_cast is not None and not isinstance(free_cast, dict):
            raise ValueError("free_cast must be an object keyed by slot id")
        if recovery is not None and not isinstance(recovery, dict):
            raise ValueError("recovery must be an object keyed by feature id")
        if hunter_options is not None and not isinstance(hunter_options, dict):
            raise ValueError("hunter_options must be an object keyed by feature id")
        if book_of_shadows is not None and not isinstance(book_of_shadows, dict):
            raise ValueError("book_of_shadows must be an object")
        validate_species_cantrip_request(rest, species_cantrips)
        engine = Dnd2024RestEngine(bundle)
        if rest == "short":
            if land_terrain is not None:
                raise ValueError("land_terrain is only valid for a long rest")
            if free_cast is not None:
                raise ValueError("free_cast is only valid for a long rest")
            if wild_shape_forms is not None:
                raise ValueError("wild shape forms are only replaced on a long rest")
            # 短休换准备与长休共用 `prepared_spells`：能不能换由特性预算决定
            # （Memorize Spell），所以不在这里按休息种类拒绝，交给引擎判断。
            change = (
                engine.parse_prepared_spells(character, prepared_spells, "short_rest")
                if prepared_spells is not None
                else None
            )
            result = engine.complete_short_rest(
                character, hit_die_rolls, attunement=attunement, recovery=recovery,
                hunter_options=hunter_options, prepared_spells=change,
                book_of_shadows=book_of_shadows,
            )
        elif rest == "long":
            if hit_die_rolls:
                raise ValueError("hit_die_rolls are only valid for a short rest")
            if attunement is not None:
                raise ValueError("attunement changes are only valid during a short rest")
            if recovery is not None:
                raise ValueError("recovery is only valid for a short rest")
            change = (
                engine.parse_prepared_spells(character, prepared_spells, "long_rest")
                if prepared_spells is not None
                else None
            )
            result = engine.complete_long_rest(
                character, land_terrain=land_terrain, prepared_spells=change,
                free_cast=free_cast, hunter_options=hunter_options,
                wild_shape_forms=wild_shape_forms, book_of_shadows=book_of_shadows,
                species_cantrips=species_cantrips, now_minute=now_minute,
            )
        else:
            raise ValueError("rest must be short or long")
        result["character"] = self._live_projection(
            character, result["character"], bundle, instance=instance,
        )
        return result

    def register_long_rest_heroic_inspiration_transfer(
        self, instance: Any, user_id: str, character_before: dict[str, Any], rest: str, operation_id: str,
    ) -> dict[str, Any] | None:
        from .resting.heroic_transfer import register_long_rest_transfer

        return register_long_rest_transfer(self, instance, user_id, character_before, rest, operation_id)

    # SRD 5.2.1 Resting 给的是下界（Short Rest 至少 1 小时、Long Rest 至少 8 小时）。
    # 这里只声明下界对应的分钟数：世界时钟推进由通用休息服务按这个值执行，
    # 「这一夜过了十小时」这类裁量交给 DM 在裁决时另行推进，不写进规则数据。
    REST_DURATION_MINUTES = {"short": 60, "long": 480}

    def rest_duration_minutes(self, rest: str, character: dict[str, Any] | None = None, *, instance: Any = None) -> int:
        """Logical minutes one character's rest consumes; the only clock-advance source."""

        minutes = self.REST_DURATION_MINUTES.get(rest)
        if minutes is None:
            raise ValueError("rest must be short or long")
        return species_rest_duration_minutes(lambda loc: self._content_bundle(loc, instance), character, rest, minutes)

    def complete_ritual(
        self, rule: Any, character: dict[str, Any], resource_id: str | None = None,
        *, instance: Any = None,
    ) -> dict[str, Any]:
        """Finish a timed ritual (Magical Cunning) on this character.

        Returns the minutes the rite took along with the restored slots: the
        caller must move the world clock by that much in the same authoritative
        write, which is what makes the 1 minute real instead of decorative.
        """

        del rule
        canonical = character.get("ruleset_character")
        locale = str(canonical.get("locale") or "") if isinstance(canonical, dict) else ""
        bundle = self._content_bundle(locale, instance)
        if resource_id is not None and not isinstance(resource_id, str):
            raise ValueError("resource_id must be a string")
        result = Dnd2024RestEngine(bundle).complete_ritual(character, resource_id)
        result["character"] = self._live_projection(
            character, result["character"], bundle, instance=instance,
        )
        return result

    def ritual_options(self, rule: Any, character: dict[str, Any], *, instance: Any = None) -> list[dict[str, Any]]:
        """Read-only description of the rituals this character could perform."""

        del rule
        canonical = character.get("ruleset_character")
        payload = canonical if isinstance(canonical, dict) else character
        locale = str(payload.get("locale") or "") if isinstance(payload, dict) else ""
        bundle = self._content_bundle(locale, instance)
        return Dnd2024RestEngine(bundle).ritual_options(payload)

    def rest_options(self, rule: Any, character: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        """What a Long Rest requires or may change for one character.

        Read-only by contract: it neither mutates the sheet nor opens a rest
        session.  The client uses it to draw the terrain and study pickers, so
        the option lists it renders and the checks the engine commits from are
        the same tables.
        """

        del rule
        canonical = character.get("ruleset_character")
        payload = canonical if isinstance(canonical, dict) else character
        locale = str(payload.get("locale") or "") if isinstance(payload, dict) else ""
        bundle = self._content_bundle(locale, instance)
        return Dnd2024RestEngine(bundle).rest_options(payload)

    def validate_rest_options(
        self, instance: Any, actor_id: str, rest: str,
        options: dict[str, Any] | None,
    ) -> None:
        """Early, non-mutating validation of capability-rest payloads.

        The generic rest service only forwards options the runtime declares, so
        this stays a D&D capability rather than a branch in the generic path.
        """

        if not isinstance(options, dict) or not options:
            return
        # 每个声明项自己校验时机，新增选项不需要再改这个控制流。
        check_rest_option_timing(rest, options)
        checked = self.rest_option_names & set(options)
        if not checked:
            return
        uid = str(actor_id).removeprefix("player:")
        if uid not in instance.players:
            return
        character = instance.get_character_sheet(uid)
        canonical = character.get("ruleset_character")
        if not isinstance(canonical, dict):
            raise ValueError("character is missing ruleset_character")
        locale = str(canonical.get("locale") or "")
        bundle = self._content_bundle(locale, instance)
        engine = Dnd2024RestEngine(bundle)
        if "attunement" in checked:
            engine.validate_attunement(
                canonical, character, options["attunement"],
            )
        if "prepared_spells" in checked:
            # 存入队伍会话之前就拒绝非法值，避免把坏 payload 带到结算阶段。
            engine.parse_prepared_spells(
                canonical, options["prepared_spells"], f"{rest}_rest",
            )
        if "land_terrain" in checked:
            engine.validate_land_terrain(canonical, options["land_terrain"])
        if "free_cast" in checked:
            engine.validate_free_cast(canonical, options["free_cast"])
        if "recovery" in checked:
            engine.validate_short_recovery(canonical, options["recovery"])
        if "book_of_shadows" in checked:
            engine.validate_book_of_shadows(canonical, options["book_of_shadows"])
        if "species_cantrips" in checked:
            engine.validate_species_cantrips(canonical, options["species_cantrips"])

    @staticmethod
    def validate_rest_context(instance: Any, actor_id: str, rest: str) -> None:
        del actor_id, rest
        state = ruleset_runtime.read_state(instance)
        combat = state.get("combat") if isinstance(state, dict) else None
        if isinstance(combat, dict) and combat.get("active"):
            raise ValueError("战斗进行中不能休息；请先在“权威战斗”中结束战斗")

    def resolve_ability_check(
        self, instance: Any, uid: str, check: dict[str, Any], rng: Any = None,
    ) -> dict[str, Any]:
        """Settle one ability or skill check (G4), including conditions and penalty."""

        sheet = instance.get_character_sheet(uid)
        canonical = sheet.get("ruleset_character") if isinstance(sheet, dict) else None
        if not isinstance(canonical, dict):
            raise ValueError("character is missing ruleset_character")
        bundle = self._content_bundle(str(getattr(instance, "language", "") or ""), instance)
        effects = projections.combat_catalog(bundle, validated=True).conditions
        return settle_ability_check(
            canonical, check, rng if rng is not None else server_rng(),
            condition_effects=effects, bundle=bundle,
        )

    def ability_check_options(self, instance: Any, uid: str) -> dict[str, list[str]]:
        """GM 可以点名的检定类型（G4）。

        技能的合法集合直接取角色卡已派生的 ``proficiencies.skill_values`` 的键——
        那正是 :meth:`resolve_ability_check` 查的表，所以两边不会漂移。返回空表
        会被调用方读成"能检定，但没有技能"，所以没建卡的角色一律抛错。
        """

        sheet = instance.get_character_sheet(uid)
        canonical = sheet.get("ruleset_character") if isinstance(sheet, dict) else None
        if not isinstance(canonical, dict):
            raise ValueError("character is missing ruleset_character")
        skills = sorted((canonical.get("proficiencies") or {}).get("skill_values") or {})
        return {"abilities": list(ABILITY_IDS), "skills": skills}

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        locale = str(getattr(instance, "language", "") or "")
        bundle = self._content_bundle(locale, instance)
        campaign_engine = self._campaign_engine(instance, locale)
        campaign = campaign_engine.gameplay_view(
            instance,
            actor_id,
            actor_id == str(getattr(instance, "gm_uid", "") or ""),
        )
        access = self._encounter_access(instance, campaign)
        combat_engine = self._combat_engine(instance, access, locale)
        exploration_engine = self._exploration_engine(locale, instance=instance)
        return [
            *campaign_engine.available_intents(instance, actor_id),
            # 探索态施法只在非战斗时暴露，且不与 combat 同名 action 重复。
            *(
                exploration_engine.available_intents(instance, actor_id)
                if combat_engine.read_state(instance)["combat"].get("status") != "active"
                else []
            ),
            *combat_engine.available_intents(instance, actor_id),
        ]

    def prepare_intent_submission(
        self, intent: dict[str, Any], requester_id: str, requester_is_gm: bool,
        instance: Any = None,
    ) -> dict[str, Any]:
        prepared = deepcopy(intent)
        intent_type = str(prepared.get("type") or "")
        if intent_type in {
            "encounter.ready", "encounter.unready", "encounter.dismiss",
            "world_effect.set", "world_effect.clear", "character.death_time.set",
            "combat.start", "combat.end", "combat.message", "decision.resolve",
        }:
            prepared.pop("actor_id", None)
        elif not requester_is_gm:
            prepared["actor_id"] = f"player:{requester_id}"
        return prepared

    def next_automatic_intent(self, instance: Any) -> dict[str, Any] | None:
        locale = str(getattr(instance, "language", "") or "")
        intent = self._combat_engine(instance, locale=locale).next_automatic_intent(instance)
        combat = ruleset_runtime.read_state(instance).get("combat") or {}
        return combat_spatial.guard_automatic_intent(intent, combat)

    def check_mode_policy(self, instance: Any, rule: Any, uid: str) -> dict[str, Any]:
        from src.rulesets.dnd2024.combat.check_modes import policy

        return policy(self._combat_engine(instance, locale=instance.language), instance, uid)

    def hosted_intent_choices(self, instance: Any, seat_uid: str) -> list[dict[str, Any]]:
        from src.rulesets.dnd2024.combat.hosted_choices import hosted_intent_choices

        locale = str(getattr(instance, "language", "") or "")
        return hosted_intent_choices(self._combat_engine(instance, locale=locale), instance, seat_uid)

    def hosted_intent_context(self, instance: Any, seat_uid: str) -> dict[str, Any]:
        from src.rulesets.dnd2024.combat.hosted_choices import hosted_intent_context

        locale = str(getattr(instance, "language", "") or "")
        return hosted_intent_context(self._combat_engine(instance, locale=locale), instance, seat_uid)

    def on_player_join(self, instance: Any, user_id: str) -> None:
        """Enroll a late-joining character in an already active encounter."""

        result = self._combat_engine(
            instance, locale=str(getattr(instance, "language", "") or ""),
        ).add_player_to_active_combat(instance, user_id)
        if not result.get("ok"):
            raise ValueError(str(result.get("error") or "unable to join active combat"))

    def on_character_revived(self, instance: Any, user_id: str) -> None:
        """Synchronize generic revival with D&D canonical combat state."""

        sheet = instance.get_character_sheet(str(user_id))
        try:
            hp = int(sheet.get("hp", 1) or 1)
        except (TypeError, ValueError):
            hp = 1
        result = self._combat_engine(
            instance, locale=str(getattr(instance, "language", "") or ""),
        ).revive_player(instance, str(user_id), hp)
        if not result.get("ok"):
            raise ValueError(str(result.get("error") or "unable to revive character"))

        if result.get("applied"):
            updated = deepcopy(instance.get_character_sheet(str(user_id)))
            revision = int(updated.get("ruleset_revision", 0) or 0) + 1
            operation_log = updated.get("ruleset_operation_log")
            operation_log = deepcopy(operation_log) if isinstance(operation_log, list) else []
            operation_log.append({
                "operation_id": str(
                    (result.get("event_batch") or {}).get("batch_id") or ""
                ),
                "kind": "event_batch",
                "intent_type": "character.revive",
                "revision": revision,
            })
            updated["ruleset_revision"] = revision
            updated["ruleset_operation_log"] = operation_log[-32:]
            instance.set_character_sheet(str(user_id), updated)

    def character_needs_revival(self, instance: Any, user_id: str) -> bool:
        """Read the canonical death condition for generic GM health commands."""

        sheet = instance.get_character_sheet(str(user_id))
        canonical = sheet.get("ruleset_character") if isinstance(sheet, dict) else None
        conditions = canonical.get("conditions") if isinstance(canonical, dict) else None
        return isinstance(conditions, dict) and "dead" in conditions

    @staticmethod
    def preflight_narrative_health(instance: Any) -> None:
        ruleset_runtime.require_writable(instance)

    def apply_narrative_hp_delta(self, instance: Any, user_id: str, delta: int) -> int:
        from .narrative_health import settle_narrative_hp
        bundle = self._content_bundle(str(instance.language or "en"), instance)
        # 叙事伤害会走到同一个 apply_batch，致死时也要重算角色状态。少了语言包
        # 索引，非英文装备行在该路径上解析不出身份，会被移出 canonical 并落盘。
        engine = Dnd2024CombatEngine(
            bundle, bundle_validated=True,
            locale_loader=lambda loc: self._content_bundle(loc, instance),
            supported_locales=tuple(bundle.manifest.supported_locales),
        )
        return settle_narrative_hp(engine, instance, user_id, delta)

    @staticmethod
    def memory_deltas_from_event_batch(
        batch: dict[str, Any], instance: Any,
    ) -> list[dict[str, Any]]:
        del instance
        return [
            deepcopy(event["memory"])
            for event in batch.get("events", [])
            if (
                isinstance(event, dict)
                and event.get("type") == "dnd2024.chapter.summarized"
                and isinstance(event.get("memory"), dict)
            )
        ]

    def validate_intent(
        self, instance: Any, intent: dict[str, Any], *, travel: Any = None,
    ) -> dict[str, Any]:
        locale = str(getattr(instance, "language", "") or "")
        bundle = self._content_bundle(locale, instance)
        if str(intent.get("type") or "") in CAMPAIGN_INTENT_TYPES:
            return self._campaign_engine(instance, locale).validate_intent(instance, intent)
        if str(intent.get("type") or "") in EXPLORATION_INTENT_TYPES:
            engine = self._exploration_engine(locale, travel, instance=instance)
            return engine.validate_intent(instance, intent)
        campaign_engine = self._campaign_engine(instance, locale)
        campaign = campaign_engine.gameplay_view(instance)
        access = self._encounter_access(instance, campaign, intent)
        return self._combat_engine(instance, access, locale).validate_intent(instance, intent)

    def preview_encounter_start(
        self, instance: Any, intent: dict[str, Any], requester_id: str,
        requester_is_gm: bool = False,
    ) -> dict[str, Any]:
        """Dry-run ``combat.start``. The logic, and why it is not here, live in
        ``encounters.preview``."""
        return encounter_preview.preview_encounter_start(
            self, instance, intent, requester_id, requester_is_gm=requester_is_gm,
        )

    def resolve_intent(
        self, instance: Any, intent: dict[str, Any], rng: Any, *, travel: Any = None,
    ) -> dict[str, Any]:
        locale = str(getattr(instance, "language", "") or "")
        bundle = self._content_bundle(locale, instance)
        if str(intent.get("type") or "") in CAMPAIGN_INTENT_TYPES:
            return self._campaign_engine(instance, locale).resolve_intent(instance, intent, rng)
        if str(intent.get("type") or "") in EXPLORATION_INTENT_TYPES:
            engine = self._exploration_engine(locale, travel, instance=instance)
            return engine.resolve_intent(instance, intent, rng)
        campaign_engine = self._campaign_engine(instance, locale)
        campaign = campaign_engine.gameplay_view(instance)
        access = self._encounter_access(instance, campaign, intent)
        return self._combat_engine(instance, access, locale).resolve_intent(instance, intent, rng)

    def resolve_scene_revision(self, instance: Any, action: str, request: Mapping[str, Any], rng: Any, *, travel: Any = None) -> dict[str, Any]:
        locale = str(getattr(instance, "language", "") or "")
        return resolve_revision(self._exploration_engine(locale, travel, instance=instance), instance, action, request, rng)

    def apply_event_batch(
        self, instance: Any, batch: dict[str, Any],
    ) -> dict[str, Any]:
        # Campaign steps write the scene after the batch commits; reject an
        # unsupported notes slot before loading content or changing ruleset state.
        module_hooks.preflight(instance, module_hooks.NARRATIVE_VIEW)
        locale = str(getattr(instance, "language", "") or "")
        bundle = self._content_bundle(locale, instance)
        if batch_starts_combat(batch):
            # The legacy armor repair is part of the combat.start transaction.
            # Stage it before resolving the combat batch so a stale or malformed
            # batch cannot leave character revisions/log entries behind.
            staged = fork_domain_state(instance)
            self._reconcile_party_before_combat(staged, bundle)
            result = self._apply_event_batch_in_place(staged, batch, locale)
            if result.get("applied"):
                instance.replace_persisted_state_from(staged)
            return result
        result = self._apply_event_batch_in_place(instance, batch, locale)
        return result

    def _apply_event_batch_in_place(
        self, instance: Any, batch: dict[str, Any], locale: str,
    ) -> dict[str, Any]:
        """Apply one batch to an already selected aggregate transaction."""

        before_characters = {
            uid: deepcopy(instance.get_character_sheet(uid).get("ruleset_character"))
            for uid in getattr(instance, "players", {})
        }
        if str(batch.get("intent_type") or "") in EXPLORATION_INTENT_TYPES | SCENE_REVISION_INTENT_TYPES:
            result = self._exploration_engine(locale, instance=instance).apply_batch(instance, batch)
        elif str(batch.get("intent_type") or "") in CAMPAIGN_INTENT_TYPES:
            campaign_engine = self._campaign_engine(instance, locale)
            result = campaign_engine.apply_batch(instance, batch)
            if result.get("applied"):
                campaign_view = campaign_engine.gameplay_view(instance)
                step = (campaign_view.get("tutorial") or {}).get("current_step")
                if isinstance(step, dict):
                    scene_name = str(step.get("title") or "").strip()
                    scene_ref = str(step.get("scene_ref") or "")
                    adventure = self.load_adventure(instance, locale)
                    if adventure is not None and scene_ref.count(":") == 1:
                        kind, entity_id = scene_ref.split(":", 1)
                        entity = adventure.get(kind, entity_id) or {}
                        scene_name = str(entity.get("name") or scene_name).strip()
                    if scene_name:
                        instance.set_scene(scene_name)
        else:
            result = self._combat_engine(instance, locale=locale).apply_batch(instance, batch)
            if result.get("applied") and batch_starts_combat(batch):
                ruleset_runtime.state(instance).pop("encounter_request", None)
        revisions: dict[str, int] = {}
        if result.get("applied"):
            for uid in getattr(instance, "players", {}):
                sheet = deepcopy(instance.get_character_sheet(uid))
                canonical = sheet.get("ruleset_character")
                if not isinstance(canonical, dict) or canonical == before_characters.get(uid):
                    continue
                revision = int(sheet.get("ruleset_revision", 0) or 0) + 1
                raw_log = sheet.get("ruleset_operation_log")
                operation_log = deepcopy(raw_log) if isinstance(raw_log, list) else []
                operation_log.append({
                    "operation_id": str(batch.get("batch_id") or ""),
                    "kind": "event_batch",
                    "intent_type": str(batch.get("intent_type") or ""),
                    "revision": revision,
                })
                sheet["ruleset_revision"] = revision
                sheet["ruleset_operation_log"] = operation_log[-32:]
                instance.set_character_sheet(uid, sheet)
                revisions[str(uid)] = revision
        result["character_revisions"] = revisions
        return result

    def gameplay_view(
        self, instance: Any, viewer_id: str = "", viewer_is_gm: bool = False,
    ) -> dict[str, Any]:
        locale = str(getattr(instance, "language", "") or "")
        bundle = self._content_bundle(locale, instance)
        campaign_engine = self._campaign_engine(instance, locale)
        campaign = campaign_engine.gameplay_view(instance, viewer_id, viewer_is_gm)
        access = self._encounter_access(instance, campaign)
        combat_engine = self._combat_engine(instance, access, locale)
        view = combat_engine.gameplay_view(instance, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm)
        state = ruleset_runtime.read_state(instance)
        request = state.get("encounter_request")
        view["scene"] = scene_card(state, instance=instance, bundle=bundle, is_gm=viewer_is_gm)
        attach_gameplay_views(view, state, bundle, combat_engine.spells, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm, instance=instance)
        if isinstance(request, dict):
            projected_request = deepcopy(request)
            required_ids = required_encounter_player_ids(instance)
            ready_ids = {
                str(item) for item in request.get("ready_player_ids") or [] if str(item)
            }
            ready_ids.intersection_update(required_ids)
            projected_request["readiness"] = {
                "ready_player_ids": sorted(ready_ids),
                "required_player_ids": required_ids,
                "ready_count": sum(uid in ready_ids for uid in required_ids),
                "required_count": len(required_ids),
                "all_ready": all(uid in ready_ids for uid in required_ids),
                "players": [
                    {
                        "player_id": uid,
                        "name": str(
                            (instance.players.get(uid) or {}).get("character_name") or uid
                        ),
                        "ready": uid in ready_ids,
                    }
                    for uid in required_ids
                ],
            }
            view["encounter_request"] = projected_request
        else:
            view["encounter_request"] = None
        view["recent_combat_events"] = self._recent_combat_events(instance)
        view["campaign"] = campaign
        tutorial = campaign.get("tutorial") if isinstance(campaign, dict) else None
        step = tutorial.get("current_step") if isinstance(tutorial, dict) else None
        view["encounter_preview"] = combat_visibility.encounter_preview(
            view.get("encounter_presets") or [],
            [
                str(step.get("encounter_preset_id") or "") if isinstance(step, dict) else "",
                str(request.get("encounter_preset_id") or "") if isinstance(request, dict) else "",
            ],
        )
        if not viewer_is_gm:
            # The preset catalog carries full monster stat blocks: GM tooling only.
            view.pop("encounter_presets", None)
            # 阵容是 stat block；身份 ``wilderness:12:2`` 是元信息（掷表来的、第 2 个选项）。
            if isinstance(view.get("encounter_request"), dict):
                for key in ("enemies", "roster", "difficulty", "encounter_instance_id"):
                    view["encounter_request"].pop(key, None)
        director = self.director_proposal(instance, campaign)
        # Gameplay clients need the recommendation, not the Director's
        # bounded copy of every player action. Full context stays LLM-only.
        view["director"] = {"proposal": deepcopy(director.get("proposal") or {})}
        return view

    @staticmethod
    def _recent_combat_events(instance: Any) -> list[dict[str, Any]]:
        """Project a bounded, presentation-safe public combat event feed."""

        ledger = list(ruleset_runtime.read_event_ledger(instance) or [])
        start_index = 0
        for index in range(len(ledger) - 1, -1, -1):
            if batch_starts_combat(ledger[index] or {}):
                start_index = index
                break
        meaningful = {
            "dnd2024.combat.started", "dnd2024.combat.ended",
            "dnd2024.combat.message", "dnd2024.turn.advanced",
            "dnd2024.position.changed", "dnd2024.spell.cast",
            "check.resolved", "resource.changed", "condition.applied",
            "condition.removed", "dnd2024.death_save.resolved",
            "dnd2024.character.revived", "attune_item", "unattune_item",
            "dnd2024.heroic_inspiration.changed",
            "dnd2024.heroic_inspiration.spent",
            # 猎手印记的目标是公共事实：战报要说"这一发 1d6 打在谁身上"、
            # "标记转给了谁"，否则同一份 feed 里 Force 伤害凭空出现（S0-F18）。
            "dnd2024.concentration.started", "dnd2024.concentration.retargeted",
        }
        allowed_fields = {
            "type", "kind", "actor_id", "target_id", "text", "natural", "modifier", "ability",
            "total", "target", "success", "critical", "delta", "amount", "damage_type", "resisted", "resistance",
            "healing",
            "rolls", "advantage_mode", "advantage_sources", "check_bonus",
            "death_save_crit_threshold",
            "check_bonus_rolls",
            "aura_bonus", "aura_sources", "blocked_condition", "blocked_by_aura",
            "blocked_by_feature",
            "distance", "round", "turn_index", "previous_actor_id", "condition", "reason",
            "spell_ref", "resource", "roll", "successes", "failures", "stable", "dead", "hp",
            "item_ref", "instance_id", "granted", "feature_id",
            "source", "window_id", "from_actor_id",
            "rerolled_from", "rerolled_rolls", "rerolled_die_index",
            "rerolled_window_id", "rerolled_natural", "rerolled_total",
            # 目标列表与标记对象：``spell.cast`` 只带 ``target_ids``（复数），
            # 转移只带 ``target_id``；两者都是"打的是谁"这一事实的写法。
            "target_ids", "mark_target_id", "mark_expires_hours",
            # 引导神力的效果名、治疗的最大化标记与固定预算的分配额：公共 feed
            # 需要能讲清"这一条事件是哪个效果、分给谁多少"，但不能带出目标
            # 之外的私有信息（Divine Sense 的位置只走私有投影）。
            "channel_effect", "maximized", "rider", "rider_target_id",
            "pool_total", "allocated_amount", "slot_level", "source_spell_ref",
            "turn_effect_preserved",
            # 圣洁武器的绑定对象与攻击加值、以及它"只报事实不参与判定"的
            # 光照字段；掩蔽加值与来源同理。
            "weapon_ref", "sacred_weapon_bonus", "bright_light_radius",
            "dim_light_beyond", "light_automation",
            "cover_bonus", "cover_sources", "cover_ignored", "cover_ignored_by", "ability_check_bonus",
            # 不屈勇武只改写总值：公开 feed 需要能说明"这个 18 来自属性而非骰面"，
            # 所以三个审计数字与原天然骰并存，任何一方都不覆盖另一方。
            "ordinary_total", "replacement_score", "total_replaced",
        }
        combat = ruleset_runtime.read_state(instance).get("combat") or {}
        enemies = combat.get("enemies") if isinstance(combat, dict) else {}
        enemies = enemies if isinstance(enemies, dict) else {}

        def actor_name(actor_id: str) -> str:
            if actor_id.startswith("player:"):
                uid = actor_id.removeprefix("player:")
                return str((instance.players.get(uid) or {}).get("character_name") or uid)
            if actor_id.startswith("enemy:"):
                enemy_id = actor_id.removeprefix("enemy:")
                return str((enemies.get(enemy_id) or {}).get("name") or enemy_id)
            return actor_id

        result: list[dict[str, Any]] = []
        current_round = 0
        current_turn_index = 0
        for batch in ledger[start_index:]:
            if not isinstance(batch, dict):
                continue
            raw_events = batch.get("events") or []
            batch_actor_id = next((
                str(raw.get("actor_id") or "")
                for raw in raw_events
                if isinstance(raw, dict) and raw.get("type") == "intent.submitted"
            ), "")
            for event_index, raw in enumerate(raw_events):
                if not isinstance(raw, dict) or str(raw.get("type") or "") not in meaningful:
                    continue
                event = {
                    key: deepcopy(value)
                    for key, value in _normalize_legacy_check_bonus(raw).items()
                    if key in allowed_fields
                }
                if event.get("round") is not None:
                    current_round = int(event.get("round", 0) or 0)
                if event.get("turn_index") is not None:
                    current_turn_index = int(event.get("turn_index", 0) or 0)
                event.setdefault("round", current_round)
                event.setdefault("turn_index", current_turn_index)
                if not event.get("actor_id") and batch_actor_id:
                    event["actor_id"] = batch_actor_id
                event.update({
                    "event_id": f"{batch.get('batch_id', '')}:{event_index}",
                    "batch_id": str(batch.get("batch_id") or ""),
                    "intent_type": str(batch.get("intent_type") or ""),
                    "state_version": int(batch.get("result_version", 0) or 0),
                })
                actor_id = str(event.get("actor_id") or "")
                target_id = str(event.get("target_id") or "")
                previous_id = str(event.get("previous_actor_id") or "")
                if actor_id:
                    event["actor_name"] = actor_name(actor_id)
                if target_id:
                    event["target_name"] = actor_name(target_id)
                if previous_id:
                    event["previous_actor_name"] = actor_name(previous_id)
                result.append(event)
        return result[-80:]

    def apply_narrative_combat_signal(
        self,
        instance: Any,
        signal: str,
        proposal: dict[str, Any] | None = None,
    ) -> bool:
        """Persist an advisory request that wakes the authoritative combat tool."""

        if str(signal or "").strip().casefold() not in {"start", "begin"}:
            return False
        try:
            ruleset_runtime.require_binding(instance, self.runtime_id)
        except ruleset_runtime.RulesetBindingError as exc:
            logger.warning("%s: %s (game_key=%s)", exc.code, exc, instance.game_key)
            return False
        state = self._combat_engine(
            instance, locale=str(getattr(instance, "language", "") or ""),
        ).initialize_state(instance)
        if (state.get("combat") or {}).get("status") == "active":
            return False
        current = state.get("encounter_request")
        if isinstance(current, dict) and current.get("status") == "pending":
            return False
        request = {
            "status": "pending",
            "source": "narrative",
            "round": progression.current_round(instance),
            "ready_player_ids": [],
        }
        preset_id = str((proposal or {}).get("encounter_preset_id") or "")
        if preset_id:
            locale = str(getattr(instance, "language", "") or "")
            campaign = self._campaign_engine(instance, locale).gameplay_view(instance)
            access = self._encounter_access(instance, campaign)
            # 剧情未绑定遭遇（unprepared）时不得把通用目录里的预设写进请求：
            # 那等于用叙事文本静默替换 canonical 敌情。
            story_bound = (
                access.mode != "story" or preset_id == access.encounter_preset_id
            )
            if access.mode != "blocked" and story_bound:
                preset = next(
                    (
                        item
                        for item in self._combat_engine(instance, access, locale).encounter_presets()
                        if item.get("id") == preset_id
                    ),
                    None,
                )
                if preset is not None:
                    request["encounter_preset_id"] = preset_id
                    try:
                        confidence = float((proposal or {}).get("confidence", 0) or 0)
                    except (TypeError, ValueError):
                        confidence = 0.0
                    request["confidence"] = max(0.0, min(1.0, confidence))
        # 野外遭遇没有 preset：携带服务端已校验的阵容，GM 确认后才能开打。
        request.update(request_enemies(proposal, preset_id))
        state["encounter_request"] = request
        # 不再从 journey 里抹掉停点。停点是一个开放场景，只有显式的
        # ``travel.resume`` 能结束它：拒绝开打、打完、或什么也没打，队伍都还
        # 站在那个场景里。抹掉它等于让叙事动作偷偷"结算"了场景，而那条路
        # 现在归 resume 管，不归这里。
        return True

    def deferred_narrative_check_action_ids(self, instance: Any) -> list[str]:
        """Keep opening attacks out of the generic check pipeline until initiative exists."""

        proposal = self.director_proposal(instance).get("proposal") or {}
        if (
            proposal.get("kind") != "combat"
            or float(proposal.get("confidence", 0) or 0) < 0.85
        ):
            return []
        return [str(item) for item in proposal.get("action_ids") or [] if str(item)]

    def build_llm_view(self, instance: Any) -> dict[str, Any]:
        state = project_legacy_game_context(instance)
        bundle = self._content_bundle(str(getattr(instance, "language", "") or ""), instance)
        project_llm_character_sheets(state.get("players", {}), instance, bundle)
        gameplay = self.gameplay_view(
            instance, str(getattr(instance, "gm_uid", "") or ""), True,
        )
        director = self.director_proposal(instance, gameplay.get("campaign"))
        from src.rulesets.dnd2024.play.llm_projection import project_ruleset_authority

        state["ruleset_authority"] = project_ruleset_authority(instance, self.runtime_id, gameplay, director)
        return state

    def character_narrative_profile(
        self, character: dict[str, Any],
    ) -> dict[str, str]:
        """The bounded narrator excerpt of one character (opening prompt hook)."""

        return narrative_profile_excerpt(character)

    def director_proposal(
        self, instance: Any, campaign: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Return a read-only next-step proposal for the AI GM context/UI."""

        if campaign is None:
            campaign = self._campaign_engine(
                instance, str(getattr(instance, "language", "") or ""),
            ).gameplay_view(instance)
        state = ruleset_runtime.read_state(instance)
        persisted_campaign = state.get("campaign") if isinstance(state, dict) else None
        automation = campaign.get("automation") if isinstance(campaign, dict) else None
        if not isinstance(automation, dict) and isinstance(persisted_campaign, dict):
            automation = persisted_campaign.get("automation")
        configured_mode = automation.get("mode") if isinstance(automation, dict) else None
        if configured_mode in {"auto", "assist", "manual"} and configured_mode != self._director.mode:
            return Dnd2024Director(configured_mode).propose_dict(instance, campaign)
        return self._director.propose_dict(instance, campaign)

    def director_automatic_intent(
        self, instance: Any, proposal: dict[str, Any],
    ) -> dict[str, Any] | list[dict[str, Any]] | None:
        """Start only a server-catalogued encounter in auto mode."""

        if not isinstance(proposal, dict) or proposal.get("mode") != "auto":
            return None
        version = int(ruleset_runtime.read_state(instance).get("version", 0) or 0)
        if proposal.get("kind") == "adventure_choice":
            choice_id = str(proposal.get("choice_id") or "")
            if not choice_id:
                return None
            return {
                "intent_id": f"director:adventure:{version}:{choice_id}",
                "type": "tutorial.choose",
                "expected_version": version,
                "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
                "choice_id": choice_id,
            }
        if proposal.get("kind") == "party_decision":
            selections = proposal.get("selections")
            if not isinstance(selections, list) or not selections:
                return None
            current = self._campaign_engine(
                instance, str(getattr(instance, "language", "") or ""),
            ).gameplay_view(instance)
            party = current.get("party_decision") or {}
            # The gameplay projection intentionally omits an unopened party
            # decision. Treat that absence as the authoritative ``none`` state.
            if str(party.get("status") or "none") not in {"none", "open"}:
                return None
            versioned: list[dict[str, Any]] = []
            for index, selection in enumerate(selections):
                if not isinstance(selection, dict):
                    return None
                choice_id = str(selection.get("choice_id") or "")
                if not choice_id:
                    return None
                versioned.append({
                    "intent_id": f"director:party:{version}:{index}:{choice_id}",
                    "type": "party_decision.submit",
                    "expected_version": version + index,
                    "submitted_by": str(selection.get("player_id") or ""),
                    "choice_id": choice_id,
                })
            versioned.append({
                "intent_id": f"director:party:{version}:resolve",
                "type": "party_decision.resolve",
                "expected_version": version + len(versioned),
                "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
            })
            return versioned
        if proposal.get("kind") != "combat":
            return None
        preset_id = str(proposal.get("encounter_preset_id") or "")
        if not preset_id:
            return None
        locale = str(getattr(instance, "language", "") or "")
        campaign = self._campaign_engine(instance, locale).gameplay_view(instance)
        access = self._encounter_access(instance, campaign)
        if access.status != "pending":
            return None
        if access.mode == "story" and access.encounter_preset_id != preset_id:
            return None
        if access.mode == "sandbox":
            available = {
                str(item.get("id") or "")
                for item in self._combat_engine(instance, access, locale).encounter_presets()
            }
            if preset_id not in available:
                return None
        return {
            "intent_id": (
                f"director:combat:{version}:{access.encounter_instance_id}"
                if access.encounter_instance_id
                else f"director:combat:{version}:{preset_id}"
            ),
            "type": "combat.start",
            "expected_version": version,
            "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
            "encounter_preset_id": preset_id,
        }

    async def plan_director_turn(
        self, instance: Any, llm_client: Any,
    ) -> dict[str, Any] | None:
        """Ask the model only for canonical adventure choices or encounter presets."""

        campaign = self._campaign_engine(
            instance, str(getattr(instance, "language", "") or ""),
        ).gameplay_view(instance)
        choice = await plan_adventure_choice(instance, campaign, llm_client)
        if choice is not None:
            return choice
        state = ruleset_runtime.read_state(instance)
        return await plan_director_fallback(self, instance, campaign, llm_client, state)

    async def plan_temporary_encounter(
        self, instance: Any, llm_client: Any,
    ) -> dict[str, Any] | None:
        """AI 临时遭遇提案：只读生成，不落任何权威状态。

        GM 确认后提交现有 ``combat.start``（mode=sandbox），服务端权威校验
        仍然完整生效。剧情已绑定正式遭遇时不提供这条兜底路径。
        """

        campaign = self._campaign_engine(
            instance, str(getattr(instance, "language", "") or ""),
        ).gameplay_view(instance)
        bundle = self._content_bundle(str(getattr(instance, "language", "") or ""), instance)
        return await plan_temporary_encounter(
            instance, campaign, llm_client,
            EncounterPricing.for_instance(instance, bundle),
        )

    async def plan_wilderness_encounter(
        self, instance: Any, llm_client: Any, environment: str, tier: str,
        *, table_id: str = "", rng: Any = None,
    ) -> dict[str, Any] | None:
        """Retired: the road rolls once, in ``roll_leg``, and the roll is the row.

        Kept as a named refusal rather than silently returning ``None`` so a
        stale caller learns the truth instead of believing the road was clear.
        """

        raise NotImplementedError(
            "wilderness encounters are rolled by the travel leg; "
            "read the open scene from the journey halt instead"
        )

    def filter_narrative_state_update(
        self, instance: Any, update: dict[str, Any],
    ) -> dict[str, Any]:
        """Keep an active adventure step authoritative over narrative scene tags."""

        filtered = deepcopy(update)
        campaign = self._campaign_engine(
            instance, str(getattr(instance, "language", "") or ""),
        ).gameplay_view(instance)
        tutorial = campaign.get("tutorial") if isinstance(campaign, dict) else None
        if (
            isinstance(tutorial, dict)
            and tutorial.get("status") == "active"
            and isinstance(tutorial.get("current_step"), dict)
        ):
            filtered["scene_change"] = ""
        return filtered

    def _reconciler(self, bundle: Any, *, instance: Any = None) -> Dnd2024CharacterStateReconciler:
        return Dnd2024CharacterStateReconciler(
            bundle,
            locale_bundles=[
                self._content_bundle(supported, instance)
                for supported in bundle.manifest.supported_locales
            ],
        )

    def _live_projection(
        self, current: dict[str, Any], canonical: dict[str, Any], bundle: Any,
        *, instance: Any = None,
    ) -> dict[str, Any]:
        """Project a played character forward without rolling live state back.

        Used by the lifecycle operations that rebuild a character (rest,
        advancement).  Creation and import keep the plain ``project_legacy``
        path, where the packages legitimately are the source of truth.
        """

        derived = canonical.get("derived")
        derived = derived if isinstance(derived, Mapping) else {}
        raw_slots = derived.get("attunement_slots", 3)
        try:
            capacity = int(raw_slots) if raw_slots is not None else 3
        except (TypeError, ValueError):
            capacity = 3
        # 同调镜像必须随投影一起前进，否则重复投影会因缺段而多记一次 reconcile。
        # refs 一律走 owning module 的唯一读取入口，畸形段降级为空集而不是抛错。
        attunement = attunement_state_for_projection(canonical, capacity)
        pending = derived.get("attunement_pending")
        attunement["pending"] = sorted(str(ref) for ref in pending) if isinstance(pending, list) else []
        projected = {
            **Dnd2024CharacterBuilder(bundle).project_legacy(canonical),
            "rule_binding": deepcopy(canonical["rule_binding"]),
            "ruleset_character": canonical,
            "attunement": attunement,
        }
        merged = merge_live_character_projection(current, projected)
        resources = current.get("resources")
        if isinstance(resources, dict):
            merged["resources"] = deepcopy(resources)
            if "hp" in merged["resources"] and not isinstance(merged["resources"]["hp"], dict):
                merged["resources"].pop("hp", None)
        # 带上既有的 revision / operation log，让随后的 reconcile 是在真实历史上
        # 继续推进，而不是从零重新计数。
        for field in ("ruleset_revision", "ruleset_operation_log"):
            if field in current:
                merged[field] = deepcopy(current[field])
        # §35/§36：canonical 更新 -> live merge -> 按当前装备重算规则状态，
        # 否则长休/升级之后 AC 会掉回开卡时的数值。
        self._reconciler(bundle, instance=instance).reconcile(
            merged, frozenset({"equipment", "inventory"}),
        )
        sync_health_display(merged, canonical)
        return merged

    def _reconcile_party_before_combat(self, instance: Any, bundle: Any) -> None:
        """Repair pre-Armor-Training party records before combat becomes active.

        Idempotent: a current record derives the same values and is not
        rewritten, so repeated load/combat.start never adds revisions or log
        entries twice.  A player without a live equipment list is derived from
        canonical refs instead: projecting an empty list would erase them.
        """

        reconciler = self._reconciler(bundle, instance=instance)
        for uid in sorted(getattr(instance, "players", {}) or {}):
            sheet = instance.get_character_sheet(uid)
            if not isinstance(sheet, dict) or not isinstance(sheet.get("ruleset_character"), dict):
                continue
            if isinstance(sheet.get("equipment"), list):
                changed = reconciler.reconcile(sheet, frozenset({"equipment"}))
            else:
                changed = reconciler.reconcile_canonical(sheet["ruleset_character"])
            if changed is not None:
                instance.set_character_sheet(uid, sheet)

        state = ruleset_runtime.state(instance)
        party = state.get("party") if isinstance(state, dict) else None
        companions = party.get("companions") if isinstance(party, dict) else None
        if not isinstance(companions, dict):
            return
        for companion in companions.values():
            if not isinstance(companion, dict) or not companion.get("active", True):
                continue
            canonical = companion.get("ruleset_character")
            if isinstance(canonical, dict):
                reconciler.reconcile_canonical(canonical)

    def _professional_sheet_bundle(self, instance: Any, user_id: str) -> tuple[dict[str, Any], Any] | None:
        sheet = instance.get_character_sheet(user_id)
        if not isinstance(sheet, dict) or not isinstance(sheet.get("ruleset_character"), dict):
            return None
        locale = str(sheet["ruleset_character"].get("locale") or getattr(instance, "language", "") or "")
        return sheet, self._content_bundle(locale, instance)

    def reconcile_character_state(
        self, instance: Any, user_id: str, changed_domains: frozenset[str],
    ) -> dict[str, Any] | None:
        """Re-derive canonical mechanics after generic live state changed."""

        loaded = self._professional_sheet_bundle(instance, user_id)
        if loaded is None:
            return None
        sheet, bundle = loaded
        result = self._reconciler(bundle, instance=instance).reconcile(sheet, changed_domains)
        if result is not None:
            instance.set_character_sheet(user_id, sheet)
        return result

    def prepare_owned_items(self, instance: Any, user_id: str, item_names: frozenset[str]) -> None:
        """Canonicalize owned rows before the generic layer equips them."""

        loaded = self._professional_sheet_bundle(instance, user_id)
        if loaded is None:
            return
        sheet, bundle = loaded
        reconciler = self._reconciler(bundle, instance=instance)
        if reconciler.prepare_owned_rows(sheet, item_names):
            instance.set_character_sheet(user_id, sheet)

    def project_legacy_character(self, character: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        locale = str(character.get("locale") or "")
        sheet = Dnd2024CharacterBuilder(self._content_bundle(locale, instance)).project_legacy(character)
        sync_health_display(sheet, character)
        return sheet

    def migrate_state(self, payload: dict[str, Any], from_version: int) -> dict[str, Any]:
        if from_version != 1:
            raise ValueError(f"unsupported D&D 2024 state schema version: {from_version}")
        return deepcopy(payload)


def project_combat_view(instance: Any) -> dict[str, Any] | None:
    """Kept as a module-level name for callers that import it from here."""

    return combat_view.project_combat_view(instance)


# Registered where the runtime is defined: any code path that can hold this
# runtime also gets its combat view, with no dependency from src/engine.
legacy_combat.register_combat_projector(Dnd2024Runtime.runtime_id, project_combat_view)
legacy_combat.register_combat_roster_projector(Dnd2024Runtime.runtime_id, combat_view.project_combat_roster)
