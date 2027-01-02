"""Pure contracts shared by generic and first-party ruleset runtimes."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal, Protocol, runtime_checkable


@runtime_checkable
class RunFinaleRuntime(Protocol):
    """Optional final settlement boundary; never creates implicit rewards."""

    def finale_preflight(self, instance: Any) -> list[str]: ...

    def settle_finale(self, instance: Any, receipt_id: str) -> dict[str, Any]: ...


@runtime_checkable
class CurrentSceneRuntime(Protocol):
    """Read-only current story view for formats owned by the rule runtime."""

    def scene_objective_context(self, instance: Any, *, viewer_is_gm: bool) -> dict[str, Any]: ...

from src.engine.combat_scheduler import SCHEDULER_KINDS


CharacterBuilderMode = Literal["legacy", "guided", "professional"]
CharacterLifecycleMode = Literal["legacy", "rules_aware"]


@runtime_checkable
class CheckModePolicyRuntime(Protocol):
    """Runtime owns supported dice modes, their lifetime and public previews."""

    def check_mode_policy(self, instance: Any, rule: Any, uid: str) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class RulesetCapabilities:
    """Feature switches exposed to API clients without leaking runtime classes."""

    experience_profile: str = "generic"
    character_builder: CharacterBuilderMode = "legacy"
    character_lifecycle: CharacterLifecycleMode = "legacy"
    authoritative_intents: bool = False
    # Opt-in for the optional ``project_intent_result`` RPC on remote runtimes.
    # Undeclared runtimes never expose raw intent/automation payloads to
    # non-GM viewers; the host returns only a minimal safe envelope instead.
    intent_result_projection: bool = False
    deterministic_combat: bool = False
    versioned_state: bool = False
    session_zero: bool = False
    tutorial_coach: bool = False
    narrative_turns: bool = False
    # 只有 runtime 显式声明时，宿主才会把自由叙事里规划出的检定交给它结算
    # （见 NarrativeCheckResolverRuntime）。声明与实现必须同时具备：宿主按
    # 这个位来调用，不靠 isinstance 猜。
    narrative_checks: bool = False
    adventure_formats: tuple[str, ...] = ()
    # 外部运行时要对「当前节点」做规则判断（遭遇开场、节点战利品、抉择门槛），
    # 就必须拿到宿主已解析、已校验的冒险图投影。声明这个位表示"请在实例 DTO
    # 里带上只读投影"；进度仍然归宿主，运行时不写图。
    adventure_projection: bool = False
    # 通用战斗扩展（Issue 212）：只有规则 runtime 显式声明才会启用；
    # 前端据此展示动作/资源条/行动条，不自行推断。
    combat_action_effects: bool = False
    combat_resource_pools: bool = False
    combat_scheduler: str = ""  # "" | round_robin | initiative | threshold
    # R05 / SK-01：只有规则 runtime 显式声明，宿主才会接受同一行动中的
    # 顺序多检定或组合技能计划。两者是独立能力，不自动互相推导。
    sequential_checks: bool = False
    composite_action: bool = False
    # Remote adapters must opt in before sending the optional automatic-intent
    # RPC; authoritative intents or deterministic combat alone do not imply it.
    automatic_intents: bool = False
    # Remote adapters must opt in before the optional world-clock expiry RPC
    # is sent.  The host asks the runtime for due field-effect event batches
    # and applies them through the normal event-batch bridge; undeclared
    # runtimes have no field expiry to sweep.
    world_clock_expiry: bool = False

    # Character workbench protocol (plan/evaluate/commit/sheet).  Only runtimes
    # that declare this bit receive those calls; undeclared runtimes keep the
    # legacy builder surface.
    character_workbench: bool = False

    def __post_init__(self) -> None:
        if self.combat_scheduler and self.combat_scheduler not in SCHEDULER_KINDS:
            raise ValueError(f"unknown combat scheduler kind: {self.combat_scheduler!r}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RulesetBinding:
    """A rule template's explicit request for a runtime implementation."""

    runtime_id: str = "core:legacy"
    minimum_version: int = 1


@dataclass(frozen=True, slots=True)
class RulesetRuntimeMetadata:
    """JSON-safe description of the runtime selected for a rule template."""

    runtime_id: str
    runtime_version: int
    requested_minimum_version: int
    capabilities: RulesetCapabilities

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.runtime_id,
            "version": self.runtime_version,
            "requested_minimum_version": self.requested_minimum_version,
            "capabilities": self.capabilities.to_dict(),
        }


@runtime_checkable
class RulesetRuntime(Protocol):
    """Boundary implemented by legacy and professional ruleset runtimes.

    Web-specific request objects and UI component details must never cross this
    contract. Methods intentionally exchange plain, JSON-compatible data.
    """

    runtime_id: str
    runtime_version: int
    capabilities: RulesetCapabilities

    def describe_experience(self, rule: Any, locale: str) -> dict[str, Any]: ...

    def builder_choices(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]: ...

    def validate_character(self, rule: Any, draft: dict[str, Any]) -> list[str]: ...

    def derive_character(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]: ...

    def finalize_character(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]: ...

    def normalize_character_submission(
        self, rule: Any, character: dict[str, Any], locale: str = "",
    ) -> dict[str, Any]: ...

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]: ...

    def validate_intent(self, instance: Any, intent: dict[str, Any]) -> dict[str, Any]: ...

    def resolve_intent(self, instance: Any, intent: dict[str, Any], rng: Any) -> dict[str, Any]: ...

    def apply_event_batch(self, instance: Any, batch: dict[str, Any]) -> dict[str, Any]: ...

    def gameplay_view(
        self, instance: Any, viewer_id: str = "", viewer_is_gm: bool = False,
    ) -> dict[str, Any]: ...

    def build_llm_view(self, instance: Any) -> dict[str, Any]: ...

    def project_legacy_character(self, character: dict[str, Any]) -> dict[str, Any]: ...

    def migrate_state(self, payload: dict[str, Any], from_version: int) -> dict[str, Any]: ...


@runtime_checkable
class VersionedStateRuntime(Protocol):
    """Required when capabilities.versioned_state is true.

    Return the character rule_binding shape: rule_id, runtime_id,
    runtime_version, content_version, and state_schema_version. New games bind
    this identity before any ruleset state is written.
    """

    def game_binding(self, rule: Any, locale: str) -> dict[str, Any]: ...


@runtime_checkable
class AuthoritativeIntentHooks(Protocol):
    """Runtime-owned request and projection hooks for authoritative intents."""

    def prepare_intent_submission(
        self, intent: dict[str, Any], requester_id: str, requester_is_gm: bool,
        instance: Any,
    ) -> dict[str, Any]: ...

    def memory_deltas_from_event_batch(
        self, batch: dict[str, Any], instance: Any,
    ) -> list[dict[str, Any]]: ...


@runtime_checkable
class SequentialActionRuntime(Protocol):
    """Optional owner for R05 multi-step action plans.

    The host owns plan shape, dependency ordering, staged publication and
    replay identity.  A ruleset owns the semantic preflight for resources,
    cooldowns, action economy and phases, then resolves each step into its
    normal EventBatch contract.  A failed check is a successful resolution
    with ``success=False``; a rejected step must return ``ok=False`` and never
    publish a partial plan.
    """

    def validate_sequential_plan(
        self, instance: Any, plan: dict[str, Any],
        requester_id: str, requester_is_gm: bool,
    ) -> dict[str, Any]: ...

    def resolve_sequential_step(
        self, instance: Any, step: dict[str, Any], rng: Any, plan_id: str = "",
    ) -> dict[str, Any]: ...

    def apply_event_batch(
        self, instance: Any, batch: dict[str, Any],
    ) -> dict[str, Any]: ...


@runtime_checkable
class NarrativeHealthRuntime(Protocol):
    """Optional owner for HP changes proposed through generic narration.

    Preflight runs before generic player mutations. Settlement receives the
    bounded net HP delta, then repairs the legacy projection from authoritative
    state and returns the delta actually accepted by the ruleset.
    """

    def preflight_narrative_health(self, instance: Any) -> None: ...

    def apply_narrative_hp_delta(self, instance: Any, user_id: str, delta: int) -> int: ...


@runtime_checkable
class NarrativeStatePolicyRuntime(Protocol):
    """Optional adapter for filtering generic LLM state before it is applied."""

    def filter_narrative_state_update(
        self, instance: Any, update: dict[str, Any],
    ) -> dict[str, Any]: ...


@runtime_checkable
class NarrativeCombatSignalRuntime(Protocol):
    """Optional bridge from a resolved narrative turn to structured combat UI."""

    def apply_narrative_combat_signal(
        self, instance: Any, signal: str, proposal: dict[str, Any] | None = None,
    ) -> bool: ...


@runtime_checkable
class NarrativeCheckPolicyRuntime(Protocol):
    """Optional policy for actions whose checks belong to a structured runtime."""

    def deferred_narrative_check_action_ids(self, instance: Any) -> list[str]: ...


@runtime_checkable
class NarrativeCheckResolverRuntime(Protocol):
    """Optional resolver for free-text checks the core cannot roll itself.

    The core only knows d20 and d100.  A ruleset whose checks use another shape
    (attribute dice added together, dice pools, draws) declares
    ``RulesetCapabilities.narrative_checks`` and answers this call instead, so
    the dice stay inside the ruleset rather than being special-cased in the
    engine.  ``requests`` are the planner's accepted CheckRequests; results
    must come back in the same order, one per request.
    """

    def resolve_narrative_checks(
        self,
        instance: Any,
        requests: list[dict[str, Any]],
        rng: Any = None,
    ) -> list[dict[str, Any]]: ...


@runtime_checkable
class NarrativeAdvancementRuntime(Protocol):
    """Optional bridge for ruleset-owned narrative advancement policy."""

    def narrative_advancement_prompt(self, instance: Any, locale: str) -> str: ...

    def apply_narrative_advancement_rewards(
        self, instance: Any, update: dict[str, Any],
    ) -> list[str]: ...


@runtime_checkable
class NarrativeDirectorRuntime(Protocol):
    """Optional read-only director projection for a ruleset runtime."""

    def director_proposal(
        self, instance: Any, campaign: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


@runtime_checkable
class GameDetailProjectionRuntime(Protocol):
    """Optional read-only fields contributed to the generic game detail view."""

    def game_detail_projection(self, instance: Any) -> dict[str, Any]: ...


@runtime_checkable
class NarrativeProfileRuntime(Protocol):
    """Optional narrative excerpt a ruleset exposes to the narrator.

    The player-authored profile bag lives inside the ruleset's own canonical
    character, so only the writing ruleset can say which fields are narrator
    material and how tightly to bound them.  The generic opening prompt reads
    this hook; the per-round context gets the same excerpt through
    ``build_llm_view``.  Returning presentation text, never mechanics.
    """

    def character_narrative_profile(
        self, character: dict[str, Any],
    ) -> dict[str, str]: ...


@runtime_checkable
class IntentResultProjectionRuntime(Protocol):
    """Optional viewer projection of an authoritative intent/automation payload.

    Raw ``apply_event_batch`` results may carry GM-only state (for example full
    stat blocks); the runtime decides what a non-GM viewer may receive.
    """

    def project_intent_result(
        self, instance: Any, result: dict[str, Any], viewer_id: str, viewer_is_gm: bool,
    ) -> dict[str, Any]: ...


@runtime_checkable
class PlayerJoinRuntime(Protocol):
    """Optional hook for rulesets that must enroll a new player in live state."""

    def on_player_join(self, instance: Any, user_id: str) -> None: ...


@runtime_checkable
class CharacterRevivalRuntime(Protocol):
    """Optional hook for rulesets that own canonical revival state."""

    def on_character_revived(self, instance: Any, user_id: str) -> None: ...


@runtime_checkable
class CharacterDeathStateRuntime(Protocol):
    """Optional read capability for canonical death state checks."""

    def character_needs_revival(self, instance: Any, user_id: str) -> bool: ...


@runtime_checkable
class LiveAdvancementPolicyRuntime(Protocol):
    """Optional lifecycle hooks for a ruleset-owned live advancement policy."""

    def configure_live_advancement(
        self, instance: Any, mode: str, authority: str,
    ) -> dict[str, Any]: ...

    def live_advancement_policy(self, instance: Any) -> dict[str, Any]: ...


@runtime_checkable
class LiveAdvancementTransactionRuntime(Protocol):
    """Optional ruleset-owned entitlement and control policy for live advancement."""

    def live_advancement_status(self, instance: Any) -> dict[str, Any]: ...

    def validate_live_advancement(
        self, instance: Any, user_id: str, target_level: int,
    ) -> None: ...

    def snapshot_live_advancement(self, instance: Any) -> Any: ...

    def consume_live_advancement(
        self, instance: Any, user_id: str, target_level: int,
    ) -> None: ...

    def reconcile_live_advancement(self, instance: Any, user_id: str) -> None: ...

    def restore_live_advancement(self, instance: Any, snapshot: Any) -> None: ...

    def apply_live_advancement_control(
        self, instance: Any, command: dict[str, Any],
    ) -> dict[str, Any]: ...


@runtime_checkable
class NarrativeDirectorAutomationRuntime(Protocol):
    """Optional conversion from a Director proposal to an authoritative intent."""

    def director_automatic_intent(
        self, instance: Any, proposal: dict[str, Any],
    ) -> dict[str, Any] | list[dict[str, Any]] | None: ...


@runtime_checkable
class NarrativeDirectorPlanningRuntime(Protocol):
    """Optional semantic planning step owned by a ruleset runtime."""

    async def plan_director_turn(
        self, instance: Any, llm_client: Any,
    ) -> dict[str, Any] | None: ...


@runtime_checkable
class TemporaryEncounterPlannerRuntime(Protocol):
    """Optional read-only AI proposal for a temporary free encounter.

    The proposal never touches persisted state; the GM confirms and the
    authoritative combat.start validation still applies.
    """

    async def plan_temporary_encounter(
        self, instance: Any, llm_client: Any,
    ) -> dict[str, Any] | None: ...


@runtime_checkable
class AutomaticIntentRuntime(Protocol):
    """Optional server-owned turn automation for non-player actors."""

    def next_automatic_intent(self, instance: Any) -> dict[str, Any] | None: ...


@runtime_checkable
class HostedIntentChoiceRuntime(Protocol):
    """Ruleset-owned finite, validated operations for a hosted player seat."""

    def hosted_intent_choices(self, instance: Any, seat_uid: str) -> list[dict[str, Any]]: ...

    def hosted_intent_context(self, instance: Any, seat_uid: str) -> dict[str, Any]: ...


@runtime_checkable
class AdventureBindingMigrationRuntime(Protocol):
    """Optional compatibility boundary for persisted adventure bindings."""

    def migrate_adventure_binding(
        self, instance: Any, expected: dict[str, Any],
    ) -> bool | None: ...


@runtime_checkable
class RunLifecycleRuntime(Protocol):
    """Optional ruleset-owned initialization for a fresh playable run."""

    def initialize_new_run(
        self, instance: Any, *, preserve_characters: bool,
    ) -> None: ...


@runtime_checkable
class PublicTimelineProjectionRuntime(Protocol):
    """Optional ruleset-owned projection into the shared public story feed."""

    def is_public_story_milestone(self, batch: dict[str, Any]) -> bool: ...

    def public_timeline_projection(
        self, batch: dict[str, Any], locale: str,
    ) -> dict[str, str]: ...


@runtime_checkable
class CombatNarrativeRuntime(Protocol):
    """Optional ruleset-owned, deterministic narration facts for battle batches.

    Returned dicts may carry generic optional keys consumed by the core
    projector: ``transcript_reset``, ``transcript_lines``, ``transcript_clear``
    (the in-combat narrative transcript) and ``beat`` (one bounded, localized
    key-beat fact block for post-commit GM narration).
    """

    def combat_narrative_projection(
        self, instance: Any, batch: dict[str, Any], locale: str,
    ) -> dict[str, Any] | None: ...


# 只描述"哪一类角色事实动过"，不描述动成了什么。Ruleset 收到提示后自行重读
# 当前权威角色状态，因此 live state 始终是唯一 authority，projection 不会退化
# 成第二份业务事实。第一版只有 equipment / inventory 会被实际发出。
CHARACTER_MUTATION_DOMAINS: frozenset[str] = frozenset({
    "equipment", "inventory", "resources",
})


@runtime_checkable
class CharacterStateReconciliationRuntime(Protocol):
    """Optional hook: re-derive ruleset-owned projections from live character state.

    ``changed_domains`` is a hint drawn from :data:`CHARACTER_MUTATION_DOMAINS`,
    never a payload.  It names the kind of live fact that moved and nothing
    else; the runtime re-reads the authoritative character sheet itself.  That
    keeps the generic layer free of rule knowledge and stops the projection
    from becoming a second, separately maintained source of truth.

    Implementations must be idempotent: reconciling twice without an
    intervening live mutation must not rewrite canonical state, bump a
    revision, or append an operation log entry.  Return ``None`` when the
    projection was already current.
    """

    def reconcile_character_state(
        self,
        instance: Any,
        user_id: str,
        changed_domains: frozenset[str],
    ) -> dict[str, Any] | None: ...


@runtime_checkable
class CharacterAdjustmentRefreshRuntime(Protocol):
    """Optional hook: refresh ruleset-owned derived fields after a GM adjustment.

    The generic layer owns the adjustment patch vocabulary (hit points, gold,
    abilities) but cannot know which ruleset-derived projections depend on
    those numbers.  After mutating the canonical character it hands both the
    canonical character and the live sheet payload to the runtime, which
    recomputes its own derived fields in place.  Implementations must be
    idempotent: re-running with unchanged inputs leaves canonical state
    byte-for-byte alone.
    """

    def refresh_adjusted_character(
        self,
        canonical: dict[str, Any],
        sheet: dict[str, Any],
    ) -> None: ...


@runtime_checkable
class CharacterItemReferenceRuntime(Protocol):
    """Optional hook: validate a canonical item reference for a generic grant.

    ``item_ref`` is a canonical ``item:<id>`` string a generic layer is about
    to write on a character row.  The runtime validates it against its own
    item catalog and returns the display name to record, or ``None`` when the
    reference is unknown.  ``locale`` is a locale hint (empty uses the
    runtime's own default); the generic layer never learns item mechanics.
    """

    def resolve_item_reference(self, item_ref: str, locale: str = "") -> str | None: ...


@runtime_checkable
class CharacterItemConditionRuntime(Protocol):
    """Optional hook: a ruleset-owned broken condition on owned instances.

    A broken item stays on the sheet but cannot be equipped until repaired.
    ``sheet`` is the live character sheet; the runtime records the canonical
    state and mirrors the generic ``broken`` flag onto the matching live row
    so generic equipment entry points can refuse it without reading ruleset
    internals.  Returns whether anything changed; malformed state is refused
    (``False``) rather than guessed.
    """

    def mark_item_broken(
        self, sheet: dict[str, Any], instance_id: str, reason: str = "",
    ) -> bool: ...

    def repair_item(self, sheet: dict[str, Any], instance_id: str) -> bool: ...


@runtime_checkable
class CharacterWorkbenchRuntime(Protocol):
    """Optional character workbench protocol declared by a ruleset runtime.

    The host only calls these methods when ``RulesetCapabilities`` declares
    ``character_workbench``.  Requests and results are plain JSON-compatible
    dicts so the generic web layer never imports ruleset models.
    """

    def workbench_plan(
        self, rule: Any, request: dict[str, Any], *,
        target_character: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def workbench_evaluate(
        self, rule: Any, request: dict[str, Any], *,
        target_character: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def workbench_sheet(self, rule: Any, request: dict[str, Any]) -> dict[str, Any]: ...

    def workbench_roll(self, rule: Any, request: dict[str, Any]) -> dict[str, Any]: ...

    def workbench_commit(
        self, rule: Any, request: dict[str, Any], *,
        target_character: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


@runtime_checkable
class CharacterItemPreparationRuntime(Protocol):
    """Optional hook: canonicalize owned item rows *before* a generic mutation.

    Reconciliation runs after the mutation and can only describe the result.  A
    generic equip, however, decides which slot to replace from the row it is
    given; an old save whose rows carry no ruleset metadata therefore lands in
    the wrong slot and evicts equipment that the later reconciliation cannot put
    back.  This hook exists so the ruleset can establish canonical identity and
    placement first, while the generic layer still knows nothing about any
    specific rule.

    ``item_names`` are the display names this mutation is about to equip; the
    runtime re-reads the authoritative character sheet itself.  Implementations
    must be safe to call with names that are absent, already canonical, or
    unresolvable -- unresolvable rows are left exactly as they are.
    """

    def prepare_owned_items(
        self,
        instance: Any,
        user_id: str,
        item_names: frozenset[str],
    ) -> None: ...


# ---------------------------------------------------------------------------
# Decision-control capability contracts (A05 freeze; all optional)
#
# The generic layer owns modes, controller epochs, session lifecycle, fences,
# atomic transitions and audit.  A ruleset opts into these small capabilities
# only when it can provide them; a missing capability degrades explicitly
# (no legal-choice capability -> no ``ai_assist``/``ai_auto``; no fallback
# policy -> AI failure waits for a human).  None of them mention initiative,
# action economy, spell slots, conditions or actor-id prefixes.
# ---------------------------------------------------------------------------


@runtime_checkable
class DecisionPointRuntime(Protocol):
    """Optional: report the current stable atomic decision point."""

    def decision_point(self, instance: Any) -> dict[str, Any] | None: ...


@runtime_checkable
class DecisionChoiceRuntime(Protocol):
    """Optional: server-built, really validated legal choices for a decision."""

    def decision_choices(
        self, instance: Any, decision_ref: str,
    ) -> dict[str, Any]: ...

    def decision_choice_intent(
        self, instance: Any, decision_ref: str, choice_id: str,
    ) -> dict[str, Any] | None: ...


@runtime_checkable
class DecisionContextRuntime(Protocol):
    """Optional: knowledge-limited context bundle for one decision/viewer."""

    def decision_context(
        self, instance: Any, decision_ref: str, viewer_ref: str,
        *, authoritative: bool = False,
    ) -> dict[str, Any]: ...


@runtime_checkable
class DecisionOutcomeRuntime(Protocol):
    """Optional: derive a receipt from the events a decision really emitted."""

    def decision_outcome(
        self, instance: Any, decision_ref: str, batch: dict[str, Any],
    ) -> dict[str, Any]: ...


@runtime_checkable
class DecisionTurnControlRuntime(Protocol):
    """Optional: server-authoritative manual/automatic turn-control bridge."""

    def turn_control_context(
        self, instance: Any, viewer_id: str, viewer_is_gm: bool,
    ) -> dict[str, Any]: ...

    def apply_turn_control_action(
        self, instance: Any, action: str, payload: dict[str, Any],
    ) -> dict[str, Any]: ...

    def should_route_turn_intent(
        self, instance: Any, intent: dict[str, Any], requester_is_gm: bool,
    ) -> bool: ...

    def turn_decision_preparer(self, instance: Any) -> Any: ...


@runtime_checkable
class DecisionRoutingRuntime(Protocol):
    """Optional: zero-model demand facts and tier eligibility for routing."""

    def decision_demand(
        self, instance: Any, decision_ref: str,
    ) -> dict[str, Any]: ...


@runtime_checkable
class EncounterObjectiveRuntime(Protocol):
    """Optional: encounter objective state and non-annihilation closure."""

    def encounter_objective(self, instance: Any) -> dict[str, Any] | None: ...


@runtime_checkable
class DecisionFallbackPolicy(Protocol):
    """Optional deterministic fallback choice used when an AI plan fails."""

    def fallback_choice(
        self, instance: Any, decision_ref: str,
    ) -> dict[str, Any] | None: ...
