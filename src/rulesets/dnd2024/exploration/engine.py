"""Out-of-combat (exploration) spellcasting for D&D 2024.

Exploration casting deliberately does NOT reuse the combat action economy:
no action/bonus-action/movement accounting, no turn order. What it must
uphold is the same resource authority as combat — spell slots, concentration,
and HP changes are applied to the same canonical character state, and every
cast is recorded as an event with ``context = "exploration"``.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from json import dumps
from typing import Any, Mapping

from src.engine.modules import ruleset_runtime
from src.engine.player_control import is_ai_controlled
from src.engine.staged_transaction import fork_domain_state
from src.localization.messages import t
from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.character.attunement import (
    AttunementError,
    attuned_refs,
    canonical_item_ref,
)
from src.rulesets.dnd2024.character.item_targets import (
    ItemTargetError,
    apply_live_item_events,
    canonical_equipment_items,
    item_definition_id,
    owned_item_instances,
    remove_destroyed_from_canonical,
    resolve_owned_item_target,
    split_target,
    target_for_instance,
    worn_item_refs,
)
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.health_display import sync_health_display
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat.action_adapter import (
    heal_ability_modifier_node,
    roll_damage_node,
    spell_formula_node,
    spell_target_limit,
)
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.check_modes import condition_flags
from src.rulesets.dnd2024.combat.disintegrate import (
    DISINTEGRATED_EVENT, is_disintegrated, reduce_disintegrated, revival_forbidden_refusal,
    strip_nonmagical_items,
)
from src.rulesets.dnd2024.combat.revive_window import revive_remains_refusal, revive_window_refusal
from src.rulesets.dnd2024.combat.conditions import (
    worn_item_expired_codes,
    world_clock_expired_codes,
)
from src.rulesets.dnd2024.items.weapon_riders import weapon_states_shed
from src.rulesets.dnd2024.combat.invocation_effects import cast_route_refusal, exploration_spell_available, free_cast_offered, spell_slot_route
from src.rulesets.dnd2024.combat.ongoing_effects import (
    drop_world_clock_conditions,
    stamp_persistent_effect,
)
from src.rulesets.dnd2024.field.eligibility import field_action_eligible
from src.rulesets.dnd2024.combat.primitives import (
    CombatIntentError,
    prefer_condition_meta,
    roll,
    world_minutes,
)
from src.rulesets.dnd2024.items.charges import (
    ChargesError,
    spend_charges,
    validate_charges_declaration,
)
from src.rulesets.dnd2024.exploration.character_events import apply_character_state
from src.rulesets.dnd2024.items.worn import ability_overlay_key, spell_numbers_of
from src.rulesets.dnd2024.exploration.event_tables import (
    JourneyContent,
    roll_leg_for_instance,
)
from src.rulesets.dnd2024.exploration.scene_lifecycle import (
    TRAVEL_RESUME_INTENT_TYPE, apply_travel_resumed, ensure_not_halted, resume_travel, validate_resume)
from src.rulesets.dnd2024.exploration.scene_revision import (
    SCENE_REVISION_EVENT_TYPES, apply_scene_revision_event)
from src.rulesets.dnd2024.exploration.journey import (
    TRAVEL_INTENT_TYPE,
    LegRoll,
    TravelPlan,
    TravelRefusal,
    resolve_travel,
    travel_context,
    travel_journey_record,
)
from src.rulesets.dnd2024.exploration.errors import ExplorationIntentError
from src.rulesets.dnd2024.exploration.item_actions import (
    available_activation_items,
    canonical_actor_id,
    item_activation_events,
    validate_item_activation,
)
from src.rulesets.dnd2024.exploration.revive_effects import (
    UNSUPPORTED_MESSAGE,
    is_fully_implemented,
    revive_definition,
    revive_events,
)
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.spells.casting import (
    apply_free_cast_cost, free_cast_resource, spell_caster, spell_cost_events,
    spellcasting_projection,
)
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.rulesets.dnd2024.spells.font_of_magic import font_slots
from src.rulesets.dnd2024.spells.removal import remove_condition_choices_of, remove_condition_refusal
from src.rulesets.dnd2024.spells.feat_spells import concentration_holder
from src.rulesets.dnd2024.spells.ritual import ritual_capable_refs, spellbook_refs
from src.rulesets.dnd2024.treasure import (
    Dnd2024TreasureCatalog,
    TreasureTableError,
    canonical_table_ref,
)
import src.rulesets.dnd2024.projections as projections
from src.rulesets.events import EventBatchError, apply_event_batch, stable_batch_id

EXPLORATION_INTENT_TYPES = frozenset({
    "exploration.cast_spell", "exploration.activate_item", "exploration.roll_treasure",
    TRAVEL_INTENT_TYPE, TRAVEL_RESUME_INTENT_TYPE,
})

_ITEM_EVENT_FIELDS = {
    "dnd2024.item.consumed": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "amount",
    }),
    "dnd2024.item.activated": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "target_id", "cost",
    }),
    "dnd2024.item.charge_spent": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "amount",
    }),
    "dnd2024.item.charge_roll": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "declared", "roll",
        "threshold", "waived",
    }),
    "dnd2024.item.destroy_check": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "roll", "threshold", "destroyed",
    }),
    "dnd2024.item.destroyed": frozenset({"type", "actor_id", "item_ref", "instance_id"}),
}

# 探索态没有敌方 actor；伤害/豁免/法术攻击模式的确定性结算需要敌对目标，
# 第一阶段不支持——已知但非确定的法术走 narrative 分支（§32）。
_SUPPORTED_EFFECT_MODES = frozenset({"healing", "buff"})

def _ritual_flag(intent: Any) -> bool:
    """``ritual`` must be a real boolean, not a truthy string.

    The flag decides whether a cast spends a slot, so ``{"ritual": "false"}``
    must not read as ``True`` -- a mistyped payload would otherwise cast for
    free. Unknown values fail closed instead of being coerced.
    """

    value = intent.get("ritual", False) if isinstance(intent, dict) else False
    if not isinstance(value, bool):
        raise ExplorationIntentError("ritual must be a boolean")
    return value


@dataclass(slots=True)
class Dnd2024ExplorationEngine:
    bundle: LoadedRulesetBundle
    locale: str = ""
    bundle_validated: bool = False
    #: The topology, the party's position and the clock -- injected by the
    #: composition root rather than read here: topology lives in plugin content
    #: and the position lives in the world.  A plain mapping rather than the
    #: dataclass because ``src.webui`` must not import a concrete ruleset
    #: (the fitness baseline for that boundary is empty, by design).
    travel: Mapping[str, Any] | None = None
    #: The runtime's content chain, reached lazily: a cast must not pay for a
    #: catalog it never reads.  ``None`` means "no module content here", and a
    #: map that claims a module table then gets a refusal instead of the SRD's.
    #: Only the intent paths pass ``instance``; ``apply_batch`` deliberately does
    #: not, because it applies events ``resolve_intent`` already chose.
    content: JourneyContent | None = None
    #: 全 locale 物品名称索引的加载入口：与战斗/field 引擎同一契约，由 runtime
    #: 注入。探索批次在限时属性设定变化后会重算装备派生；没有它时旧存档里只写
    #: 本地化显示名的装备会在重算时丢失身份。
    locale_loader: Any | None = None
    supported_locales: tuple[str, ...] = ()
    catalog: Dnd2024CombatCatalog = field(init=False)
    spells: Dnd2024SpellCatalog = field(init=False)
    features: Dnd2024ClassFeatureResolver = field(init=False)
    treasure: Dnd2024TreasureCatalog = field(init=False)
    #: Field settlement engine for delegated ``exploration.cast_spell``.
    #: Built lazily so engine construction stays read-only and catalog-cheap.
    _field_engine: Any = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        # 与战斗引擎共用内容快照上的只读投影（见
        # `src/rulesets/dnd2024/projections.py`）。
        self.catalog = projections.combat_catalog(
            self.bundle, validated=bool(self.bundle_validated),
        )
        self.spells = projections.spell_catalog(self.bundle)
        self.features = projections.class_features(self.bundle)
        self.treasure = projections.treasure_catalog(self.bundle)

    # ------------------------------------------------------------------
    # state helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _state(instance: Any) -> dict[str, Any]:
        # ``read_state`` already returns a detached copy.  ModuleStateError is a
        # runtime-level fail-closed signal and must not be downgraded to an
        # intent error: callers use intent errors as ordinary business refusals.
        raw_state = ruleset_runtime.read_state(instance)
        if not isinstance(raw_state, dict):
            raise ExplorationIntentError("ruleset_state must be an object")
        schema_version = raw_state.get("state_schema_version")
        if schema_version is not None and (
            isinstance(schema_version, bool) or schema_version != 1
        ):
            raise ExplorationIntentError("unsupported D&D 2024 exploration state schema")
        state = raw_state
        state.setdefault("state_schema_version", 1)
        state.setdefault("version", 0)
        state.setdefault("party", {"companions": {}})
        if isinstance(state.get("party"), dict):
            state["party"].setdefault("companions", {})
        else:
            state["party"] = {"companions": {}}
        state.setdefault("combat", {"status": "none"})
        return state

    @staticmethod
    def _canonical_of(instance: Any, actor_id: str) -> dict[str, Any]:
        kind, raw_id = actor_id.split(":", 1) if ":" in actor_id else ("", actor_id)
        if kind == "player":
            if raw_id not in instance.players:
                raise ExplorationIntentError("spellcasting actor does not exist")
            sheet = instance.get_character_sheet(raw_id)
            if not isinstance(sheet, dict):
                return {}
            canonical = sheet.get("ruleset_character")
            return canonical if isinstance(canonical, dict) else {}
        party = ruleset_runtime.read_state(instance).get("party", {})
        companion = (party.get("companions", {}) or {}).get(raw_id)
        if not isinstance(companion, dict) or not companion.get("active", True):
            raise ExplorationIntentError("spellcasting target does not exist")
        canonical = companion.get("ruleset_character")
        return canonical if isinstance(canonical, dict) else {}

    @staticmethod
    def _effect_target(canonical: dict[str, Any]) -> dict[str, Any]:
        """Flatten a canonical character into the shape `activation_effect_events` reads.

        Combat hands that factory an actor view, where `hp` / `max_hp` /
        `conditions` sit at the top level; explorations' canonical character
        nests the first two under `resources`. One small adapter here beats
        teaching the factory two shapes -- and beats letting each engine build
        the effect event on its own, which is how the two paths drifted apart.
        """

        resources = canonical.get("resources") or {}
        return {
            "hp": resources.get("hp", 0),
            "max_hp": resources.get("max_hp", 0),
            "conditions": canonical.get("conditions") or {},
        }

    def _party_targets(self, instance: Any) -> list[dict[str, Any]]:
        targets = []
        for uid in instance.players:
            canonical = self._canonical_of(instance, f"player:{uid}")
            resources = canonical.get("resources", {})
            targets.append({
                "actor_id": f"player:{uid}", "side": "party",
                "hp": int(resources.get("hp", 0) or 0),
                "max_hp": int(resources.get("max_hp", 0) or 0),
                "temp_hp": int(resources.get("temp_hp", 0) or 0),
                "name": str(instance.players[uid].get("character_name") or uid),
            })
        for companion_id, companion in sorted(
            (ruleset_runtime.read_state(instance).get("party", {}).get("companions", {}) or {}).items(),
        ):
            if not isinstance(companion, dict) or not companion.get("active", True):
                continue
            canonical = companion.get("ruleset_character", {})
            resources = canonical.get("resources", {})
            targets.append({
                "actor_id": f"companion:{companion_id}", "side": "party",
                "hp": int(resources.get("hp", 0) or 0),
                "max_hp": int(resources.get("max_hp", 0) or 0),
                "temp_hp": int(resources.get("temp_hp", 0) or 0),
                "name": str(companion.get("name") or companion_id),
            })
        return targets

    def _expired_party_conditions(self, instance: Any) -> dict[str, dict[str, str]]:
        """World-clock and no-longer-worn states that have run out for the party.

        脱战没有回合，只有世界时钟：``expires_at_minute`` 是绝对分钟，
        ``world_minutes`` 是唯一读法，判定本身在 ``world_clock_expired_codes``
        （与战斗共用）。``while_worn`` 状态还要看物品是否仍在装备表里——摘下
        斗篷/戒指即失去条件，判定在 ``worn_item_expired_codes``，同样与战斗
        共用。敌人不在枚举里——探索态没有敌人槽，进战斗后由战斗侧自己的清扫
        负责。每条码带自己的结束原因，事件里不把摘装备写成"时长到期"。
        """

        now = world_minutes(instance)
        expired: dict[str, dict[str, str]] = {}
        for target in self._party_targets(instance):
            actor_id = str(target["actor_id"])
            try:
                canonical = self._canonical_of(instance, actor_id)
            except ExplorationIntentError:  # pragma: no cover - came from the party
                continue
            conditions = canonical.get("conditions")
            rows = {
                code: "duration expired"
                for code in world_clock_expired_codes(conditions, now)
            }
            worn_refs = worn_item_refs(canonical_equipment_items(canonical))
            for code, reason in worn_item_expired_codes(
                conditions, worn_refs,
                attuned_refs=attuned_refs(canonical), bundle=self.bundle,
            ).items():
                rows.setdefault(code, reason)
            for code, reason in weapon_states_shed(
                conditions, canonical_equipment_items(canonical),
            ).items():
                rows.setdefault(code, reason)
            if rows:
                expired[actor_id] = rows
        return expired

    def _reconciler(self) -> Dnd2024CharacterStateReconciler:
        """The character reconciler with every supported locale's name index."""

        locale_bundles = (
            [self.locale_loader(name) for name in self.supported_locales]
            if self.locale_loader is not None and self.supported_locales
            else []
        )
        return Dnd2024CharacterStateReconciler(
            self.bundle, locale_bundles=locale_bundles,
        )

    def _spell_refs(self, canonical: dict[str, Any]) -> list[str]:
        return spellcasting_projection(canonical, self.features)["spell_refs"]

    def _ritual_spell_refs(self, canonical: dict[str, Any]) -> list[str]:
        """Every spell this caster may cast as a Ritual right now.

        A prepared spell with the Ritual tag, plus -- for a Ritual Adept -- the
        Ritual-tagged spells written in the class spellbook.  One predicate for
        the dock and for validation (``spells.ritual``).
        """

        casting = spellcasting_projection(canonical, self.features)
        return sorted(ritual_capable_refs(
            prepared_refs=casting["spell_refs"],
            spellbook_refs=spellbook_refs(canonical),
            spells=self.spells,
            ritual_adept=self.features.has_feature(canonical, "ritual_adept"),
        ))

    def _validate_ritual(
        self, canonical: dict[str, Any], spell_ref: str, spell: dict[str, Any],
        intent: dict[str, Any],
    ) -> None:
        """Ritual: prepared + Ritual tag (or Ritual Adept's book), no slot.

        时间与组件在本层没有可推进的时钟，所以这里只保证"不花槽、法术带
        Ritual 标签且已准备（或法师靠 Ritual Adept 读法术书）"；施法时间留给
        叙事层，事件里写明是仪式而非普通施法。
        """

        if not spell.get("ritual"):
            raise ExplorationIntentError("this spell has no Ritual tag")
        if spell_ref not in self._ritual_spell_refs(canonical):
            raise ExplorationIntentError(
                "ritual casting requires the spell prepared, or Ritual Adept "
                "with the spell in your spellbook"
            )
        # 先定类型再比较：`int("abc")` 抛的是裸 ValueError，会绕过
        # ExplorationIntentError 的调用方，客户端拿到的不是一条规则错误。
        requested = intent.get("slot_level", 0)
        if isinstance(requested, bool) or not isinstance(requested, int):
            raise ExplorationIntentError("slot_level must be an integer")
        if requested != 0:
            raise ExplorationIntentError("a ritual cast spends no spell slot")

    def _casting_eligible(self, canonical: dict[str, Any]) -> bool:
        """探索施法的公共资格：与 field 动作共用同一条资格判据。

        ``available_intents`` 与 ``_validate`` 共用同一判定，避免出现“入口不
        提供、但提交仍可结算”的裂缝。``reaction_blocked`` 只关反应，不禁止
        普通施法，因此不在此列。
        """

        return field_action_eligible(self.catalog.conditions, canonical)

    # ------------------------------------------------------------------
    # intents
    # ------------------------------------------------------------------

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        state = self._state(instance)
        if state["combat"].get("status") == "active":
            return []
        uid = actor_id.removeprefix("player:")
        actions: list[dict[str, Any]] = []
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        # The gameplay response boundary passes a bare uid, while older callers
        # use the actor form.  Accept both here; never widen the intent's own
        # actor_id contract.
        if gm_uid and uid == gm_uid:
            tables = self.treasure.list_tables()
            if tables:
                actions.append({
                    "type": "exploration.roll_treasure",
                    "label": "Roll a treasure table",
                    "expected_version": int(state.get("version", 0) or 0),
                    "actor_id": actor_id, "tables": tables,
                })
        if not uid or uid not in instance.players:
            return actions
        canonical = self._canonical_of(instance, f"player:{uid}")
        if not self._casting_eligible(canonical):
            return actions
        class_magic = canonical.get("spellcasting", {}).get("class")
        class_magic = class_magic if isinstance(class_magic, dict) else {}
        spells = []
        casting = spellcasting_projection(canonical, self.features)
        spell_sources = casting["spell_sources"]
        # 已准备的仪式法术也是仪式法术：能不能省槽不取决于它有没有被准备，
        # 所以这一行同时保留"普通施法可用"与"可作仪式"两个事实。
        ritual_refs = set(self._ritual_spell_refs(canonical))
        for spell_ref in casting["spell_refs"]:
            source = spell_sources.get(spell_ref, "")
            spell = self.spells.get(spell_ref, source=source)
            if spell is None or not exploration_spell_available(
                self.catalog.spell_effect(spell_ref, source=source)
            ):
                continue
            ritual = spell_ref in ritual_refs
            available_slots = (
                [
                    int(level) for level, count in sorted(
                        (class_magic.get("slots_current") or {}).items(),
                        key=lambda item: int(item[0]),
                    )
                    if int(count) > 0 and int(level) >= int(spell["level"])
                ]
                if int(spell["level"]) > 0 else [0]
            )
            slot_route = spell_slot_route(casting, spell_ref)
            if int(spell["level"]) > 0 and not slot_route:
                available_slots = []
            if int(spell["level"]) > 0 and slot_route:
                # Font of Magic 造的临时槽在普通槽表之外，但施法时是真槽。
                for level, count in casting["font_slots"].items():
                    if int(count) > 0 and int(level) >= int(spell["level"]):
                        available_slots.append(int(level))
            if int(spell["level"]) > 0:
                available_slots = sorted(set(available_slots))
                # 探索态没有框架光档事实（light_tier=None），带光照前置的
                # 免槽行因此不列出候选；提交侧同样 fail closed。
                if free_cast_offered(
                    self.features, canonical, casting, spell_ref,
                    int(spell["level"]), None,
                ):
                    available_slots.insert(0, 0)
            if int(spell["level"]) > 0 and not available_slots and not ritual:
                # 没槽又不是仪式：这一条现在不可用，投影里不再出现。
                continue
            row: dict[str, Any] = {
                "spell_ref": spell_ref, "name": spell["name"], "level": spell["level"],
                "casting_time": spell["casting_time"], "available_slot_levels": available_slots,
            }
            if ritual:
                row["ritual"] = True
            spells.append(row)
        # 未准备的书内仪式法术单列一条：它没有普通施法入口，只有仪式。
        prepared = set(casting["spell_refs"])
        for spell_ref in self._ritual_spell_refs(canonical):
            spell = self.spells.get(spell_ref, source=spell_sources.get(spell_ref, ""))
            if spell is None or spell_ref in prepared:
                continue
            spells.append({
                "spell_ref": spell_ref, "name": spell["name"], "level": spell["level"],
                "casting_time": spell["casting_time"], "available_slot_levels": [0],
                "ritual": True,
            })
        if spells:
            actions.append({
                "type": "exploration.cast_spell", "label": "Cast a spell",
                "expected_version": int(state.get("version", 0) or 0),
                "actor_id": actor_id, "spells": spells,
                "targets": self._party_targets(instance),
            })
        items = available_activation_items(self, instance, actor_id, canonical)
        if items:
            actions.append({
                "type": "exploration.activate_item", "label": "Use an item",
                "expected_version": int(state.get("version", 0) or 0),
                "actor_id": actor_id, "items": items,
                # 与法术那条同形：目标列表是前端的选人数据源。物品若声明
                # ``target: "ally"``，没有它就连"给谁"都无从选起。
                "targets": self._party_targets(instance),
            })
        return actions

    def validate_intent(self, instance: Any, intent: dict[str, Any]) -> dict[str, Any]:
        try:
            self._validate(instance, intent)
        except ExplorationIntentError as exc:
            return {
                "ok": False,
                "code": getattr(exc, "code", "") or "INVALID_INTENT",
                "error": str(exc),
            }
        return {"ok": True}

    def _validate(self, instance: Any, intent: dict[str, Any]) -> None:
        if not isinstance(intent, dict):
            raise ExplorationIntentError("intent must be an object")
        if str(intent.get("type") or "") not in EXPLORATION_INTENT_TYPES:
            raise ExplorationIntentError("intent type is not supported")
        try:
            # Batch identity hashes the canonical JSON payload.  Validate that
            # nothing non-serializable slipped in *before* any computation, so
            # the caller gets a structured rejection instead of a leaked
            # ``TypeError`` from ``stable_batch_id``.
            dumps(intent, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            raise ExplorationIntentError("intent must be JSON serializable") from None
        state = self._state(instance)
        expected = intent.get("expected_version")
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise ExplorationIntentError("expected_version must be an integer")
        if expected != int(state.get("version", 0) or 0):
            raise ExplorationIntentError(
                f"state version conflict: expected {expected}, current {state.get('version')}"
            )
        if state["combat"].get("status") == "active":
            action = {
                "exploration.roll_treasure": "treasure rolling", TRAVEL_INTENT_TYPE: "travel",
                TRAVEL_RESUME_INTENT_TYPE: "resuming a journey"}.get(str(intent.get("type") or ""), "exploration casting")
            raise ExplorationIntentError(f"{action} requires no active combat")
        if str(intent.get("type") or "") == "exploration.roll_treasure":
            self._validate_roll_treasure(instance, intent)
            return
        if str(intent.get("type") or "") == TRAVEL_RESUME_INTENT_TYPE:
            if problem := validate_resume(instance, intent, travel_context(self.travel)):
                raise ExplorationIntentError(problem)
            return
        travelling = str(intent.get("type") or "") == TRAVEL_INTENT_TYPE
        actor_id = str(intent.get("actor_id") or "")
        uid = actor_id.removeprefix("player:")
        if not uid or uid not in instance.players:
            raise ExplorationIntentError(
                "travel is player-only in this phase" if travelling
                else "exploration casting is player-only in this phase"
            )
        submitted_by = str(intent.get("submitted_by") or "")
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        if travelling and submitted_by == gm_uid:
            # GM 替某个座位走是批准，不是越权：GM 本来就决定谁在什么位置。
            self._validate_travel(instance, intent)
            return
        if submitted_by != uid and not (
            submitted_by == gm_uid and is_ai_controlled(instance, uid)
        ):
            # 真人只能替自己；AI 托管席位没有人类玩家，由 GM/server automation
            # authority 代为提交（与战斗侧同一权威模型）。
            raise ExplorationIntentError(
                "a player can only travel for their own character" if travelling
                else "a player can only cast for their own character"
            )
        if travelling:
            self._validate_travel(instance, intent)
            return
        actor_id = f"player:{uid}"
        canonical = self._canonical_of(instance, actor_id)
        if not self._casting_eligible(canonical):
            raise ExplorationIntentError(
                "the spellcaster cannot cast while dead, at 0 HP, or incapacitated"
            )
        if str(intent.get("type") or "") == "exploration.activate_item":
            # 物品激活不全是施法（治疗药水照常能用）：阻断施法只约束法术动作。
            validate_item_activation(self, instance, intent, actor_id, uid, canonical)
            return
        if condition_flags(
            self.catalog.conditions, canonical.get("conditions") or {},
        )["blocks_spellcasting"]:
            raise ExplorationIntentError(
                "you cannot cast spells until you finish a long rest"
            )
        from ..spells.sources import character_spell_sources

        spell_ref = str(intent.get("spell_ref") or "")
        spell_source = character_spell_sources(canonical).get(spell_ref, "")
        spell = self.spells.get(spell_ref, source=spell_source)
        if spell is None:
            if spell_source:
                raise ExplorationIntentError(
                    f"spell source is unavailable: {spell_ref} ({spell_source})"
                )
            raise ExplorationIntentError("spell does not exist in the ruleset")
        ritual = _ritual_flag(intent)
        if ritual:
            self._validate_ritual(canonical, spell_ref, spell, intent)
        elif spell_ref not in self._spell_refs(canonical):
            raise ExplorationIntentError("spell is not prepared or known by the actor")
        slot_level = intent.get("slot_level", 0 if ritual else spell["level"])
        if isinstance(slot_level, bool) or not isinstance(slot_level, int):
            raise ExplorationIntentError("slot_level must be an integer")
        class_magic = canonical.get("spellcasting", {}).get("class")
        class_magic = class_magic if isinstance(class_magic, dict) else {}
        slots = class_magic.get("slots_current") or {}
        casting = spellcasting_projection(canonical, self.features)
        paid = None
        if ritual:
            # 仪式不花槽，也就没有"槽够不够"这一问；`_validate_ritual` 已经
            # 确认了它与免费施法资源无关。
            pass
        elif spell["level"] == 0:
            if slot_level != 0:
                raise ExplorationIntentError("a cantrip does not use a spell slot")
        elif slot_level == 0:
            paid = free_cast_resource(casting, spell_ref, int(spell["level"]))
            if paid is None:
                raise ExplorationIntentError("the free spell cast is not available")
        else:
            if slot_level < spell["level"]:
                raise ExplorationIntentError("slot_level is lower than the spell level")
            if int(slots.get(str(slot_level), 0) or 0) < 1 \
                    and int(font_slots(canonical).get(str(slot_level), 0) or 0) < 1:
                raise ExplorationIntentError("the selected spell slot is not available")
        effect = self.catalog.spell_effect(spell_ref, source=spell_source)
        target_values = intent.get("target_ids")
        targets = [str(item) for item in (target_values or []) if str(item)]
        refusal = cast_route_refusal(
            self.features, canonical, casting, slot_level, spell_ref, paid, targets, actor_id)
        if refusal:
            raise ExplorationIntentError(refusal)
        revive = revive_definition(spell_ref)
        if revive is not None:
            # 复活家族：语义表存在即走 revive 管线；任何未实现语义整体拒绝，
            # 绝不静默降级为部分生效。拒绝发生在事件构造之前，因此不扣法术位。
            if not is_fully_implemented(revive):
                raise ExplorationIntentError(UNSUPPORTED_MESSAGE)
            spell_name = spell_ref.removeprefix("spell:")
            if len(targets) != 1:
                raise ExplorationIntentError(f"{spell_name} requires a dead ally")
            target_id = targets[0]
            if (
                not target_id.startswith("player:")
                or target_id.removeprefix("player:") not in instance.players
            ):
                raise ExplorationIntentError(f"{spell_name} requires a dead ally")
            conditions = self._canonical_of(instance, target_id).get("conditions") or {}
            if "dead" not in conditions:
                raise ExplorationIntentError(f"{spell_name} requires a dead ally")
            remains_refusal = revive_remains_refusal(state.get("combat") or {}, target_id)
            if remains_refusal:
                raise ExplorationIntentError(remains_refusal[1], code=remains_refusal[0])
            dust_refusal = revival_forbidden_refusal(
                self._canonical_of(instance, target_id), spell_ref,
            )
            if dust_refusal:
                raise ExplorationIntentError(dust_refusal[1], code=dust_refusal[0])
            max_dead = effect.get("max_dead_minutes") if isinstance(effect, dict) else None
            if max_dead is None:
                max_dead = revive.get("max_dead_minutes")
            if isinstance(max_dead, int) and not isinstance(max_dead, bool):
                refusal = revive_window_refusal(
                    conditions.get("dead") or {},
                    combat=state.get("combat") or {}, actor_id=target_id,
                    now_minute=world_minutes(instance), max_dead_minutes=max_dead,
                )
                if refusal:
                    raise ExplorationIntentError(refusal[1], code=refusal[0])
        elif (
            effect is not None
            and not remove_condition_choices_of(effect)
            and str(effect.get("mode")) not in _SUPPORTED_EFFECT_MODES
        ):
            # 伤害/豁免类确定性效果需要敌对目标，探索态不存在；这类请求拒绝，
            # 而不是让叙事层自行决定数值。
            raise ExplorationIntentError(
                "this spell has no exploration-safe deterministic effect"
            )
        required_count = spell_target_limit(
            effect or {}, spell, slot_level,
            character_level=int((canonical.get("build") or {}).get("level", 1) or 1),
        )
        if effect is not None and (
            effect.get("mode") in _SUPPORTED_EFFECT_MODES
            or remove_condition_choices_of(effect)
        ):
            if not targets or len(targets) > required_count or len(set(targets)) != len(targets):
                raise ExplorationIntentError(
                    f"spell requires 1 to {required_count} unique targets"
                )
            party_ids = {target["actor_id"] for target in self._party_targets(instance)}
            for target_id in targets:
                if target_id not in party_ids:
                    raise ExplorationIntentError("spell target must be a party member")
                target_conditions = self._canonical_of(instance, target_id).get("conditions") or {}
                if revive is None and "dead" in target_conditions:
                    raise ExplorationIntentError("dead targets require a resurrection effect")
                removal_refusal = remove_condition_refusal(effect, intent, target_conditions)
                if removal_refusal is not None:
                    raise ExplorationIntentError(removal_refusal[1], code=removal_refusal[0])
            if effect.get("target_scope") == "self" and targets != [actor_id]:
                raise ExplorationIntentError("this spell can only target the caster")

    def _validate_travel(self, instance: Any, intent: dict[str, Any]) -> None:
        """A walk is validated by costing it: there is no cheaper proof.

        The same call runs again in ``resolve_intent``.  Costing twice is
        deliberate -- a validation that answers a weaker question than the
        resolver is how a map passes validation and fails at the table.
        """

        try:
            ensure_not_halted(instance)
            resolve_travel(instance, intent, travel_context(self.travel))
        except TravelRefusal as exc:
            raise ExplorationIntentError(str(exc)) from None

    def _roll_leg(self, instance: Any, plan: TravelPlan, rng: Any) -> LegRoll:
        """Ask the encounter gate once per segment, before anything is written.

        The party's pulse is read at departure and reused for the whole walk,
        which is atomic; the same selector picks the table a preview uses.
        """

        return roll_leg_for_instance(instance, plan, rng, bundle=self.bundle, content=self.content, travel=self.travel)

    def _validate_roll_treasure(self, instance: Any, intent: dict[str, Any]) -> None:
        """Rolling a treasure table is a GM settlement action, never a combat intent."""

        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        if not gm_uid or str(intent.get("submitted_by") or "") != gm_uid:
            raise ExplorationIntentError("only the game master can roll a treasure table")
        try:
            table_ref = canonical_table_ref(intent.get("table_ref"))
        except TreasureTableError as exc:
            raise ExplorationIntentError(str(exc)) from None
        if self.treasure.get(table_ref) is None:
            raise ExplorationIntentError(f"treasure table is not defined: {table_ref}")

    def _project_treasure_result(self, result: dict[str, Any]) -> dict[str, Any]:
        """N4: add server-projected display labels without changing identity.

        ``item_ref`` stays the canonical identity; ``label`` is the localized
        display name when the bundle provides one, and is simply omitted
        otherwise. Currency gains a structured ``amount``/``unit`` pair so the
        client never parses a display string into a rules identity.
        """

        projected = deepcopy(result)
        items = projected.get("items")
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                try:
                    item_ref = canonical_item_ref(item.get("item_ref"))
                except AttunementError:
                    continue
                definition = self.bundle.get("item", item_ref.removeprefix("item:"))
                label = definition.get("name") if isinstance(definition, dict) else None
                if isinstance(label, str) and label.strip():
                    item["label"] = label
        coins = projected.get("coins_gp")
        if isinstance(coins, int) and not isinstance(coins, bool):
            projected["coins"] = {"amount": coins, "unit": "gp"}
        return projected

    def _roll_treasure(
        self, table_ref: str, rng: Any,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Roll one die per nested table and return the auditable path + final result."""

        path: list[dict[str, Any]] = []
        current = canonical_table_ref(table_ref)
        seen: set[str] = set()
        for _ in range(8):
            if current in seen:
                raise ExplorationIntentError(f"treasure table nesting cycle: {current}")
            seen.add(current)
            table = self.treasure.get(current)
            if table is None:  # pragma: no cover - validation guards this
                raise ExplorationIntentError(f"treasure table is not defined: {current}")
            try:
                # 复用通用单骰原语：宝藏表只允许单骰、无修正，装载时已校验；
                # 这里不新增修正骰，也不改变骰位或嵌套顺序。
                value, _rolls = roll(table.roll, rng)
            except CombatIntentError as exc:  # pragma: no cover - load validation guards this
                raise ExplorationIntentError(str(exc)) from None
            entry = table.entry_for(value)
            path.append({
                "table_ref": current, "roll": value,
                "from": entry.from_value, "to": entry.to_value,
            })
            result = entry.result
            nested = result.get("table_ref")
            if not nested:
                return path, deepcopy(result)
            current = canonical_table_ref(nested)
        raise ExplorationIntentError("treasure table nesting exceeds 8 levels")

    def resolve_intent(
        self, instance: Any, intent: dict[str, Any], rng: Any,
    ) -> dict[str, Any]:
        """Resolve one exploration intent: replay, settle expiry, then the branch.

        三步的顺序是契约（见 ``_settle_expiry_then_resolve``）：重放先于一切，
        清扫先于校验。
        """

        # Replay before validation: a genuine retry of an applied intent must
        # return the original receipt (no RNG, no stale-version error), while
        # a reused intent_id with any different content is a hard conflict.
        # ``read_event_ledger`` is a pure read: a rejected intent or a read-only
        # query must not materialize the ruleset_runtime slot (#971).
        replay_id = (
            str(intent.get("intent_id") or "").strip()
            if isinstance(intent, dict) else ""
        )
        prior = next(
            (item for item in ruleset_runtime.read_event_ledger(instance) if item.get("intent_id") == replay_id),
            None,
        ) if replay_id else None
        if prior is not None:
            replay_expected = intent.get("expected_version")
            if isinstance(replay_expected, bool) or not isinstance(replay_expected, int):
                return {
                    "ok": False,
                    "code": "INTENT_ID_CONFLICT",
                    "error": t("rulesets.dnd2024.exploration.engine.intent_id_conflict"),
                }
            try:
                replay_batch_id = stable_batch_id(intent, replay_expected)
            except (TypeError, ValueError):
                # The ledger only ever stores JSON receipts, so an intent
                # carrying a non-serializable value can never match one.
                # Reject it structurally instead of leaking json's TypeError.
                return {
                    "ok": False,
                    "code": "INVALID_INTENT",
                    "error": t("rulesets.dnd2024.exploration.engine.intent_not_serializable"),
                }
            if str(prior.get("batch_id") or "") != replay_batch_id:
                return {
                    "ok": False,
                    "code": "INTENT_ID_CONFLICT",
                    "error": t("rulesets.dnd2024.exploration.engine.intent_id_conflict"),
                }
            return {
                "ok": True,
                "events": deepcopy(prior.get("events") or []),
                "event_batch": deepcopy(prior),
                "replayed": True,
            }
        return self._settle_expiry_then_resolve(instance, intent, rng)

    def _settle_expiry_then_resolve(
        self, instance: Any, intent: dict[str, Any], rng: Any,
    ) -> dict[str, Any]:
        """Settle world-clock expiry, then validate and resolve.

        The order is the contract: sweep after replay (a retry of an applied
        intent must not emit ``condition.removed`` a second time) and before
        validation or any branch (what expired and what this intent can see
        must be one state, not two). The sweep only edits a fork; the removal
        lands through the ``condition.removed`` events below, which is the same
        split combat makes with ``events[1:1] = expiry_events``.
        """

        sweep: list[dict[str, Any]] = []
        expired = self._expired_party_conditions(instance)
        working = instance
        if expired:
            sweep = [
                {
                    "type": "condition.removed", "target_id": actor_id,
                    "condition": code, "reason": reason,
                }
                for actor_id, codes in sorted(expired.items())
                for code, reason in sorted(codes.items())
            ]
            working = fork_domain_state(instance)
            drop_world_clock_conditions(working, expired)
        result = self._resolve_validated(working, intent, rng)
        if sweep and result.get("ok"):
            events = list(result.get("events") or [])
            # 紧跟 ``intent.submitted``：与战斗侧 ``events[1:1]`` 逐字同口径。
            events[1:1] = sweep
            result["events"] = events
            batch = result.get("event_batch")
            if isinstance(batch, dict):
                batch["events"] = list(events)
        return result

    def _resolve_validated(
        self, instance: Any, intent: dict[str, Any], rng: Any,
    ) -> dict[str, Any]:
        try:
            self._validate(instance, intent)
        except ExplorationIntentError as exc:
            return {
                "ok": False,
                "code": getattr(exc, "code", "") or "INVALID_INTENT",
                "error": str(exc),
            }
        if str(intent.get("type") or "") == "exploration.roll_treasure":
            expected = int(intent["expected_version"])
            intent_id = str(intent.get("intent_id") or "")
            gm_actor = f"player:{str(getattr(instance, 'gm_uid', '') or '')}"
            events: list[dict[str, Any]] = [{
                "type": "intent.submitted", "intent_type": "exploration.roll_treasure",
                "actor_id": gm_actor,
                "submitted_by": str(intent.get("submitted_by") or ""),
            }]
            path, result = self._roll_treasure(
                canonical_table_ref(intent.get("table_ref")), rng,
            )
            events.append({
                "type": "dnd2024.treasure.rolled",
                "table_ref": canonical_table_ref(intent.get("table_ref")),
                "path": path, "result": self._project_treasure_result(result),
            })
            return {
                "ok": True, "events": events,
                "event_batch": self._batch(
                    intent, intent_id, expected, events, "exploration.roll_treasure",
                ),
            }
        if str(intent.get("type") or "") == TRAVEL_RESUME_INTENT_TYPE:
            return resume_travel(instance, intent, travel_context(self.travel), rng, self._roll_leg, self._batch)
        actor_id = canonical_actor_id(intent["actor_id"])
        if str(intent.get("type") or "") == TRAVEL_INTENT_TYPE:
            expected = int(intent["expected_version"])
            intent_id = str(intent.get("intent_id") or "")
            try:
                plan = resolve_travel(instance, intent, travel_context(self.travel))
                # 选表失败（地图指的表不存在 / 环境对不上）也是"这一程走不了"，
                # 不该让面板收到 500：它和"没有路"是同一类拒绝。
                leg = self._roll_leg(instance, plan, rng)
            except TravelRefusal as exc:
                return {"ok": False, "code": "INVALID_INTENT", "error": str(exc)}
            halt = dict(leg.halt) if isinstance(leg.halt, Mapping) else None
            if halt is not None:
                edge = plan.edge_at(int(halt.get("at", 0) or 0))
                if edge is not None:
                    halt["edge"] = edge
            events: list[dict[str, Any]] = [{
                "type": "intent.submitted", "intent_type": TRAVEL_INTENT_TYPE,
                "actor_id": plan.actor_id,
                "submitted_by": str(intent.get("submitted_by") or ""),
            }, plan.event(
                rolled=leg.rolled, triggered=leg.triggered, halt=halt,
                scene_minutes=leg.scene_minutes, world_ops=leg.world_ops,
                trigger=leg.trigger,
            )]
            return {
                "ok": True, "events": events,
                "event_batch": self._batch(
                    intent, intent_id, expected, events, TRAVEL_INTENT_TYPE,
                ),
                # 给组合根的摘要：它据此推进时钟与位置，而不必认识
                # ``dnd2024.travel.completed`` 这个具体规则集事件名。
                # ``world_ops`` 是事件已经声明好的世界写，组合根只负责应用。
                "travel": {
                    "from_ref": plan.origin,
                    "to_ref": plan.destination,
                    # The places the walk actually visited, in order: the
                    # composition root remembers each leg as one known road,
                    # and only the plan knows which roads those were.
                    "route": list(plan.route),
                    "minutes": int(halt["at"]) if halt is not None else plan.minutes,
                    "segments": plan.segments,
                    "destination_marker": plan.marker,
                    "rolled": leg.rolled,
                    "triggered": leg.triggered,
                    "halt": halt,
                    # 场景的代价与事实写入跟着回执走，不塞进 ``halt.scene``：
                    # 停点只是一个队伍站在里面的地方。
                    "scene_minutes": int(leg.scene_minutes),
                    "world_ops": [dict(op) for op in leg.world_ops],
                    "trigger": dict(leg.trigger) if leg.trigger is not None else None,
                    # 营地窗口（旅程分钟）：组合据此把「走完了哪个营地」换成
                    # 一次长休，而它不必认识 ``CAMP_MINUTES`` 或长休的规则。
                    "camps": [list(span) for span in plan.camps],
                },
            }
        if str(intent.get("type") or "") == "exploration.activate_item":
            expected = int(intent["expected_version"])
            intent_id = str(intent.get("intent_id") or "")
            events = [{
                "type": "intent.submitted", "intent_type": "exploration.activate_item",
                "actor_id": actor_id, "submitted_by": str(intent.get("submitted_by") or ""),
            }]
            events.extend(item_activation_events(self, instance, intent, rng))
            return {
                "ok": True, "events": events,
                "event_batch": self._batch(
                    intent, intent_id, expected, events, "exploration.activate_item",
                ),
            }
        return self._resolve_cast_via_field(instance, intent, actor_id, rng)

    def _field_cast_engine(self) -> Any:
        """The field engine that owns out-of-combat cast settlement."""

        if self._field_engine is None:
            from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine

            self._field_engine = Dnd2024FieldEngine(
                self.bundle,
                bundle_validated=bool(self.bundle_validated),
                supported_locales=tuple(self.bundle.manifest.supported_locales),
            )
        return self._field_engine

    def _resolve_cast_via_field(
        self, instance: Any, intent: dict[str, Any], actor_id: str, rng: Any,
    ) -> dict[str, Any]:
        """Delegate one exploration cast to the field settlement engine.

        The exploration entry keeps its intent name and audit context, but the
        rules (cost, concentration, duration, world-clock sweep, revive) settle
        through the single field implementation.  Only the batch envelope is
        rewritten back to the exploration identity for compatibility with
        existing receipts and clients.
        """

        translated = {
            key: value for key, value in intent.items() if key != "type"
        }
        translated["type"] = "cast_spell"
        translated["actor_id"] = actor_id
        result = self._field_cast_engine().resolve_intent(instance, translated, rng)
        if not result.get("ok"):
            return result
        batch = deepcopy(result["event_batch"])
        expected = intent.get("expected_version")
        intent_id = str(intent.get("intent_id") or "")
        batch["batch_id"] = stable_batch_id(intent, expected)
        batch["intent_type"] = "exploration.cast_spell"
        batch["intent_id"] = intent_id
        events = batch.get("events") or []
        for event in events:
            if not isinstance(event, dict):
                continue
            if event.get("type") == "intent.submitted":
                event["intent_type"] = "exploration.cast_spell"
            if event.get("type") in {"intent.submitted", "dnd2024.spell.cast"}:
                event["context"] = "exploration"
        return {
            "ok": True,
            "events": events,
            "event_batch": batch,
            "time_cost_seconds": int(result.get("time_cost_seconds") or 0),
        }

    @staticmethod
    def _batch(
        intent: dict[str, Any], intent_id: str, expected: int, events: list[dict[str, Any]],
        intent_type: str = "exploration.cast_spell",
    ) -> dict[str, Any]:
        return {
            "batch_id": stable_batch_id(intent, expected),
            "intent_id": intent_id,
            "intent_type": intent_type,
            "expected_version": expected,
            "result_version": expected + 1,
            "events": events,
            "source_ref": "srd-5.2.1:p24-p27:playing-the-game",
        }

    def _actor_view(self, instance: Any, actor_id: str) -> dict[str, Any]:
        """探索态施法者的最小施法视图（spell_formula_node 需要的形状）。"""
        canonical = self._canonical_of(instance, actor_id)
        class_magic = canonical.get("spellcasting", {}).get("class")
        class_magic = class_magic if isinstance(class_magic, dict) else {}
        return {
            "actor_id": actor_id,
            **spellcasting_projection(canonical, self.features),
            **spell_numbers_of(canonical, self.bundle),
            "spell_ability": str(class_magic.get("ability") or ""),
            "abilities": deepcopy(canonical.get("abilities") or {}),
        }

    # ------------------------------------------------------------------
    # apply
    # ------------------------------------------------------------------

    def apply_batch(self, instance: Any, batch: dict[str, Any]) -> dict[str, Any]:
        if str(batch.get("intent_type") or "") == "exploration.cast_spell":
            # Cast batches are produced by the field engine; apply them with
            # its reducer so the settled state matches the settled events.
            return self._field_cast_engine().apply_batch(instance, batch)
        ruleset_runtime.require_writable(instance)
        ruleset_runtime.require_binding(instance, self.bundle.manifest.runtime_id)
        # Writes own the materialization of default keys: use the normalized
        # projection so an out-of-combat batch persists ``version``, ``party``
        # and ``combat`` instead of leaving live state incomplete.
        state = self._state(instance)
        snapshot = {
            "version": int(state.get("version", 0) or 0),
            "ruleset_state": state,
            "characters": {
                uid: deepcopy(instance.get_character_sheet(uid).get("ruleset_character", {}))
                for uid in instance.players
            },
        }
        # 限时属性设定（力量药水）也经由属性间接影响派生：记录应用前的条件
        # 属性覆盖，施用或到期后只在真的变了时重算一次角色派生。
        before_ability_conditions = {
            uid: ability_overlay_key(canonical.get("conditions"), self.catalog.conditions)
            for uid, canonical in snapshot["characters"].items()
        }
        updated, ledger, duplicate = apply_event_batch(
            snapshot, ruleset_runtime.event_ledger(instance), batch, self._reduce_event,
        )
        if not duplicate:
            ruleset_state = updated["ruleset_state"]
            ruleset_state["version"] = updated["version"]
            updated_sheets: dict[str, dict[str, Any]] = {}
            dust_actor_ids = {
                str(entry.get("actor_id"))
                for entry in (batch.get("events") or [])
                if isinstance(entry, dict) and entry.get("type") == DISINTEGRATED_EVENT
            }
            for uid, canonical in updated["characters"].items():
                if uid not in instance.players:
                    continue
                sheet = deepcopy(instance.get_character_sheet(uid))
                sheet["ruleset_character"] = deepcopy(canonical)
                apply_live_item_events(
                    sheet, batch.get("events") or [], f"player:{uid}",
                )
                if f"player:{uid}" in dust_actor_ids and is_disintegrated(canonical):
                    strip_nonmagical_items(sheet, self.bundle)
                    self._reconciler().reconcile(sheet, frozenset({"equipment"}))
                sync_health_display(sheet, canonical)
                if before_ability_conditions.get(uid) != ability_overlay_key(
                    canonical.get("conditions"), self.catalog.conditions
                ):
                    self._reconciler().reconcile(
                        sheet, frozenset({"equipment"}),
                    )
                updated_sheets[uid] = sheet
            ruleset_runtime.replace_state(instance, ruleset_state)
            for uid, sheet in updated_sheets.items():
                instance.set_character_sheet(uid, sheet)
            ruleset_runtime.replace_event_ledger(instance, ledger)
        return {
            "ok": True,
            "applied": not duplicate,
            "duplicate": duplicate,
            "state_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
            "event_batch": deepcopy(batch),
        }

    def _reduce_event(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None:
        event_type = str(event["type"])
        if event_type in {"intent.submitted", "dnd2024.spell.cast", "dnd2024.spell.narrative"}:
            return
        if event_type == "dnd2024.travel.resumed":
            apply_travel_resumed(snapshot, event)
            return
        if event_type in SCENE_REVISION_EVENT_TYPES:
            apply_scene_revision_event(snapshot, event)
            return
        if event_type == "dnd2024.travel.completed":
            self._apply_travel(snapshot, event)
            return
        if event_type == DISINTEGRATED_EVENT:
            reduce_disintegrated(snapshot, event)
            return
        if event_type == "dnd2024.character.revived":
            # 探索态没有 combat state，但 P9 的状态语义仍然适用：仅 player、
            # hp 至少 1 且不超上限、清 dead/unconscious/stable/death_saves。
            # 语义唯一，实现也唯一——所以抽成了模块函数，不在 orchestrator 里
            # 再长一段。
            apply_character_state(snapshot, event)
            return
        if event_type in {"dnd2024.free_cast.spent", "dnd2024.feat_spell.free_cast_spent", "dnd2024.class_resource.spent"}:
            kind, raw_id = str(event["actor_id"]).split(":", 1)
            if kind != "player" or raw_id not in snapshot["characters"]:
                raise EventBatchError("exploration casting is player-only")
            try:
                apply_free_cast_cost(snapshot["characters"][raw_id], event)
            except ValueError as exc:
                raise EventBatchError(str(exc)) from exc
            return
        if event_type == "dnd2024.spell.slot_spent":
            kind, raw_id = str(event["actor_id"]).split(":", 1)
            if kind != "player":
                raise EventBatchError("exploration casting is player-only")
            canonical = snapshot["characters"][raw_id]
            slots = canonical["spellcasting"]["class"]["slots_current"]
            level = str(event["slot_level"])
            if int(slots.get(level, 0) or 0) < 1:
                raise EventBatchError("spell slot is already spent")
            slots[level] -= 1
            return
        if event_type == "dnd2024.spell.font_slot_spent":
            kind, raw_id = str(event["actor_id"]).split(":", 1)
            if kind != "player":
                raise EventBatchError("exploration casting is player-only")
            stored = snapshot["characters"][raw_id]["spellcasting"]["class"].get(
                "font_slots"
            )
            if not isinstance(stored, dict):
                raise EventBatchError("font slots are not initialized")
            level = str(event["slot_level"])
            remaining = stored.get(level)
            if not isinstance(remaining, int) or isinstance(remaining, bool) or remaining < 1:
                raise EventBatchError("temporary spell slot is already spent")
            if remaining == 1:
                stored.pop(level)
            else:
                stored[level] = remaining - 1
            return
        if event_type == "dnd2024.concentration.started":
            kind, raw_id = str(event["actor_id"]).split(":", 1)
            canonical = (
                snapshot["characters"][raw_id] if kind == "player"
                else self._companion_canonical(snapshot, raw_id)
            )
            concentration_holder(canonical)["concentration"] = {
                "spell_ref": event["spell_ref"], "target_ids": deepcopy(event["target_ids"]),
            }
            return
        if event_type == "dnd2024.concentration.ended":
            kind, raw_id = str(event["actor_id"]).split(":", 1)
            if kind == "player":
                canonical = snapshot["characters"][raw_id]
            else:
                canonical = self._companion_canonical(snapshot, raw_id)
            concentration_holder(canonical)["concentration"] = None
            self._remove_concentration_conditions(snapshot, str(event["actor_id"]))
            return
        if event_type == "dnd2024.treasure.rolled":
            # Audit-only: the rolled result must still go through the reward
            # proposal / GM gate, so this reducer never writes inventory or coins.
            unknown = sorted(set(event) - {"type", "table_ref", "path", "result"})
            if unknown:
                raise EventBatchError(f"unknown dnd2024.treasure.rolled field: {unknown[0]}")
            path = event.get("path")
            if not isinstance(path, list) or not path:
                raise EventBatchError("treasure roll path must be a non-empty array")
            if len(path) > 8:
                raise EventBatchError("treasure roll path exceeds 8 levels")
            for layer in path:
                if not isinstance(layer, dict) or set(layer) != {
                    "table_ref", "roll", "from", "to",
                }:
                    raise EventBatchError("treasure roll path layer is invalid")
                try:
                    table_ref = canonical_table_ref(layer["table_ref"])
                except TreasureTableError as exc:
                    raise EventBatchError(str(exc)) from None
                if self.treasure.get(table_ref) is None:
                    raise EventBatchError(f"treasure table is not defined: {table_ref}")
                for key in ("roll", "from", "to"):
                    if isinstance(layer[key], bool) or not isinstance(layer[key], int):
                        raise EventBatchError("treasure roll path integers are invalid")
                if not 1 <= layer["from"] <= layer["to"]:
                    raise EventBatchError("treasure roll path interval is invalid")
            result = event.get("result")
            if (
                not isinstance(result, dict) or len(result) == 0
                or set(result) - {"table_ref", "items", "coins_gp", "coins"}
            ):
                raise EventBatchError("treasure roll result shape is invalid")
            if "coins" in result:
                coins = result["coins"]
                if (
                    not isinstance(coins, dict)
                    or set(coins) != {"amount", "unit"}
                    or isinstance(coins["amount"], bool)
                    or not isinstance(coins["amount"], int)
                    or coins["amount"] < 0
                    or not isinstance(coins["unit"], str)
                    or not coins["unit"]
                ):
                    raise EventBatchError("treasure roll coins shape is invalid")
                if coins["amount"] != result.get("coins_gp"):
                    raise EventBatchError("treasure roll coins disagree with coins_gp")
            items = result.get("items")
            if items is not None:
                if not isinstance(items, list):
                    raise EventBatchError("treasure roll items shape is invalid")
                for item in items:
                    if (
                        not isinstance(item, dict)
                        or set(item) - {"item_ref", "qty", "label"}
                        or isinstance(item.get("qty"), bool)
                        or not isinstance(item.get("qty"), int)
                        or "label" in item and not isinstance(item["label"], str)
                    ):
                        raise EventBatchError("treasure roll item shape is invalid")
            return
        if event_type in _ITEM_EVENT_FIELDS:
            unknown = sorted(set(event) - _ITEM_EVENT_FIELDS[event_type])
            if unknown:
                raise EventBatchError(f"unknown {event_type} field: {unknown[0]}")
            if event_type == "dnd2024.item.destroyed":
                # 与战斗侧同一落账：按实例移除物品，并清掉充能状态与同调绑定。
                # 不落账的话，探索里耗尽最后一格的物品会"事件说毁了、物品还在"。
                kind, raw_id = str(event["actor_id"]).split(":", 1)
                if kind != "player":
                    raise EventBatchError("exploration item destruction is player-only")
                try:
                    remove_destroyed_from_canonical(
                        snapshot["characters"][raw_id], event["item_ref"],
                        event.get("instance_id"),
                    )
                except ItemTargetError as exc:
                    raise EventBatchError(str(exc)) from None
                return
            if event_type != "dnd2024.item.charge_spent":
                # 数量扣减由 apply_batch 通过 live backpack 权威接口落账。
                return
            kind, raw_id = str(event["actor_id"]).split(":", 1)
            if kind != "player":
                raise EventBatchError("exploration item use is player-only")
            canonical = snapshot["characters"][raw_id]
            try:
                item_ref = canonical_item_ref(event["item_ref"])
                item = self.bundle.get("item", item_ref.removeprefix("item:"))
                maximum = validate_charges_declaration(item)
            except (AttunementError, ChargesError) as exc:
                raise EventBatchError(str(exc)) from None
            if maximum is None:
                raise EventBatchError("item has no charges")
            state = (canonical.get("equipment") or {}).get("item_state")
            instance_id = str(event.get("instance_id") or "")
            if not instance_id and isinstance(state, dict) and item_ref in state:
                instance_id = item_ref  # legacy ref-keyed state
            charges = state.get(instance_id) if isinstance(state, dict) else None
            entry = charges.get("charges") if isinstance(charges, dict) else None
            current = entry.get("current") if isinstance(entry, dict) else None
            try:
                new_current = spend_charges(current, event["amount"], maximum)
            except ChargesError as exc:
                raise EventBatchError(str(exc)) from None
            entry["current"] = new_current
            return
        if event_type == "resource.changed":
            self._apply_hp_change(snapshot, event)
            return
        if event_type == "condition.applied":
            conditions = self._conditions(snapshot, str(event["target_id"]))
            code = str(event["condition"])
            incoming = {
                key: deepcopy(value) for key, value in event.items()
                if key not in {"type", "target_id", "condition"}
            }
            conditions[code] = prefer_condition_meta(conditions.get(code), incoming)
            return
        if event_type == "condition.removed":
            self._conditions(snapshot, str(event["target_id"])).pop(str(event["condition"]), None)
            return
        raise EventBatchError(f"unsupported exploration event type: {event_type}")

    def _apply_travel(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None:
        """Write the leg the resolver costed.  Never recompute it here.

        The record builder lives in ``journey.travel_journey_record``: it
        validates the halt and carries ``seen`` forward across legs without
        re-sampling, keeping this reducer a thin hand-off.
        """

        snapshot["ruleset_state"]["journey"] = travel_journey_record(
            event, snapshot["ruleset_state"].get("journey"),
        )

    def _companion_canonical(self, snapshot: dict[str, Any], companion_id: str) -> dict[str, Any]:
        companions = snapshot["ruleset_state"].setdefault("party", {}).setdefault("companions", {})
        companion = companions.get(companion_id)
        if not isinstance(companion, dict) or not isinstance(
            companion.get("ruleset_character"), dict,
        ):
            raise EventBatchError("companion canonical character is missing")
        return companion["ruleset_character"]

    def _conditions(self, snapshot: dict[str, Any], actor_id: str) -> dict[str, Any]:
        kind, raw_id = actor_id.split(":", 1)
        if kind == "player":
            return snapshot["characters"][raw_id].setdefault("conditions", {})
        return self._companion_canonical(snapshot, raw_id).setdefault("conditions", {})

    def _apply_hp_change(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None:
        target_id = str(event["target_id"])
        kind, raw_id = target_id.split(":", 1)
        if kind == "player":
            character = snapshot["characters"][raw_id]
        else:
            character = self._companion_canonical(snapshot, raw_id)
        resources = character["resources"]
        if str(event.get("resource") or "hp") == "temp_hp":
            # 与 ``combat/reducer_health.py`` 同口径：临时生命值是"血条前面的一层
            # 缓冲"，不是生命值本身——不碰 hp，也**不碰** unconscious / stable /
            # death_saves（下面那段会让倒地的角色站起来）。
            #
            # 分派是必须的，不是优化：``temp_hp`` 事件同时带 ``delta`` 与
            # ``amount``（战斗侧两个消费方各读一个键），不分派的话 ``delta`` 会
            # 被当成回血直接加进 hp——不报错、静默记错账。
            #
            # 保留较高者：规则书写"保留原值或新值"，确定性引擎下取低值永远是
            # 非理性选择，所以把选择权裁决掉。
            resources["temp_hp"] = max(
                int(resources.get("temp_hp", 0) or 0), int(event["amount"])
            )
            return
        before = int(resources.get("hp", 0) or 0)
        maximum = int(resources.get("max_hp", 0) or 0)
        resources["hp"] = max(0, min(maximum, before + int(event["delta"])))
        if resources["hp"] > 0:
            conditions = character.setdefault("conditions", {})
            conditions.pop("unconscious", None)
            conditions.pop("stable", None)
            conditions["death_saves"] = {"successes": 0, "failures": 0}

    def _remove_concentration_conditions(self, snapshot: dict[str, Any], owner: str) -> None:
        party = snapshot["ruleset_state"].get("party", {}) or {}
        actor_ids = [
            *(f"player:{uid}" for uid in snapshot["characters"]),
            *(f"companion:{companion_id}" for companion_id in party.get("companions", {})),
        ]
        for actor_id in actor_ids:
            conditions = self._conditions(snapshot, actor_id)
            for condition_id in [
                key for key, value in conditions.items()
                if isinstance(value, dict) and value.get("concentration_owner") == owner
            ]:
                conditions.pop(condition_id, None)
