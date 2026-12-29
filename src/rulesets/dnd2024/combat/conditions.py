"""Condition projection, immunity, and expiry for combatants."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from src.engine.modules import ruleset_runtime
from src.rulesets.events import EventBatchError
from ..abilities.resolver import passive_facts
from ..timeunits import ROUNDS_PER_MINUTE, rounds_to_minutes_ceil
from .check_modes import condition_flags
from .primitives import (
    PERSISTENT_RAGE_DURATION,
    RAGE_MAX_ROUNDS,
    SUPERIOR_DEFENSE_CONDITION,
    TURNS_SCOPED_DURATIONS,
    UNTIL_GRAPPLE_ENDS_DURATION,
    WORLD_CLOCK_DURATIONS,
    CombatIntentError,
    actor_kind as _actor_kind,
    canonical as _canonical,
    companion_actor as _companion_actor,
    enemy_actor as _enemy_actor,
    linked_grapple_condition_codes,
    player_actor as _player_actor,
    summon_actor as _summon_actor,
)
from ..character.attunement import item_requires_attunement
from ..character.item_targets import worn_item_refs
from ..items.weapon_riders import weapon_states_shed
from ..character.species_rules import SpeciesTraitResolver

if TYPE_CHECKING:
    from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
    from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog


#: 已经有专属到期处理器的状态码，通用世界时钟扫描必须跳过它们。
_OWN_EXPIRY_HANDLERS = WORLD_CLOCK_DURATIONS | {SUPERIOR_DEFENSE_CONDITION}


def world_clock_expired_codes(conditions: Any, now: int) -> set[str]:
    """The world-clock states that have run out, as of ``now``.

    到期判定只写这一处：战斗的每次意图清扫（``_world_clock_expired_conditions``）
    与脱战的意图清扫（``exploration.engine``）都调它，所以"什么时候算过期"
    不会在两个引擎里各说各话。三条口径：

    * 只认 ``int`` 的 ``expires_at_minute``——``bool`` 会被读成 1 分钟；
    * ``now >= expires_at_minute`` 即到期（恰好等于到期分钟就失效）；
    * 有专属处理器的码不归这里管（``_OWN_EXPIRY_HANDLERS``）：它们各自到期，
      两处都删同一份就是重复记账。
    """

    if not isinstance(conditions, dict):
        return set()
    return {
        str(code)
        for code, meta in conditions.items()
        if (
            isinstance(meta, dict)
            and code not in _OWN_EXPIRY_HANDLERS
            and isinstance(meta.get("expires_at_minute"), int)
            and not isinstance(meta.get("expires_at_minute"), bool)
            and now >= meta["expires_at_minute"]
        )
    }


def realign_turn_deadlines(conditions: Any, now_minute: int) -> dict[str, int]:
    """Turn counters that must be shortened to match the world-clock deadline.

    A save-action effect carries both a turn counter (for combat) and an
    absolute ``expires_at_minute`` (for the world clock).  Combat rounds do not
    advance the world clock, so time spent between two fights only shows on the
    deadline.  When the next fight starts, the counter has to be clamped to the
    minutes still left instead of waiting out the whole printed duration.
    Returns ``{condition_id: turns_remaining}`` for entries needing a rewrite.
    """

    if not isinstance(conditions, dict):
        return {}
    aligned: dict[str, int] = {}
    for code, meta in conditions.items():
        if not isinstance(meta, dict):
            continue
        if meta.get("source_rider") != "save_action":
            continue
        deadline = meta.get("expires_at_minute")
        turns = meta.get("turns_remaining")
        if isinstance(deadline, bool) or not isinstance(deadline, int):
            continue
        if isinstance(turns, bool) or not isinstance(turns, int) or turns <= 0:
            continue
        remaining_minutes = deadline - now_minute
        if remaining_minutes <= 0:
            # Already due: the world-clock sweep removes it before this runs.
            continue
        capped = remaining_minutes * ROUNDS_PER_MINUTE
        if capped < turns:
            aligned[str(code)] = capped
    return aligned


def worn_item_expired_codes(
    conditions: Any, worn_refs: frozenset[str], *,
    attuned_refs: frozenset[str] = frozenset(), bundle: Any = None,
) -> dict[str, str]:
    """Conditions that ended because their worn item is no longer worn/bound.

    ``while_worn`` conditions carry the source ``item_ref`` on their meta; a
    condition whose item is no longer in the equipped list has lost its
    precondition.  A magic item that requires attunement also stops granting
    its effect when attunement is lost -- death clears every binding without
    touching the equipment list, so "still equipped" alone is not enough.
    A missing ``item_ref`` cannot be proven still worn, so it expires too
    (fail closed) instead of lingering forever.  The returned map carries the
    reason per code so the removal event does not call a lost binding
    "item no longer worn".
    """

    if not isinstance(conditions, dict):
        return {}
    expired: dict[str, str] = {}
    for code, meta in conditions.items():
        if not isinstance(meta, dict) or meta.get("while_worn") is not True:
            continue
        base = str(meta.get("item_ref") or "").split("@", 1)[0]
        if not base or base not in worn_refs:
            expired[str(code)] = "item no longer worn"
            continue
        if (
            bundle is not None
            and item_requires_attunement(bundle, base)
            and base not in attuned_refs
        ):
            expired[str(code)] = "item attunement lost"
    return expired


class CombatConditionsMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        # Supplied by the combat engine and its other mixins; no runtime state.
        def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]: ...
        def _combat_actor_ids(
            self, instance: Any, combat: dict[str, Any],
        ) -> list[str]: ...
        def _distance(self, combat: dict[str, Any], first: str, second: str) -> int: ...
        @staticmethod
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        def _logical_minutes(self, instance: Any) -> int: ...
        def _projected_auras(
            self, instance: Any, combat: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        bundle: Any
        catalog: Dnd2024CombatCatalog
        features: Dnd2024ClassFeatureResolver

    def _linked_grapple_removal_events(
        self, target: dict[str, Any], anchor: Any,
    ) -> list[dict[str, Any]]:
        """``condition.removed`` events for a grapple's dependent conditions."""

        codes = linked_grapple_condition_codes(
            target.get("conditions") or {}, anchor,
        )
        target_id = str(target.get("actor_id") or "")
        return [
            {"type": "condition.removed", "target_id": target_id, "condition": code}
            for code in codes
        ]

    def _statblock_immunity_events(
        self, combat: dict[str, Any], events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Turn an immune ``condition.applied`` into an auditable block.

        The check sits at the end of one intent rather than at each of the five
        places that apply conditions: immunity is a property of the *target*,
        so every producer gets the same answer for free.  The block is a
        separate, state-free event -- dropping the event silently would leave
        the ledger claiming a condition the state never took.
        """

        immunities: dict[str, set[str]] = {}
        for enemy_id, enemy in (combat.get("enemies") or {}).items():
            if not isinstance(enemy, dict):
                continue
            codes = list(enemy.get("condition_immunities") or ())
            codes.extend(passive_facts(enemy)["condition_immunities"])
            if codes:
                immunities[f"enemy:{enemy_id}"] = {str(code) for code in codes}
        if not immunities:
            return events
        filtered: list[dict[str, Any]] = []
        blocked_grapples: set[tuple[str, str]] = set()
        for event in events:
            if event.get("type") == "condition.applied":
                target_id = str(event.get("target_id") or "")
                source = str(event.get("source_actor_id") or "")
                blocked = immunities.get(target_id)
                if blocked and str(event.get("condition") or "") in blocked:
                    filtered.append({
                        "type": "condition.blocked",
                        "target_id": str(event["target_id"]),
                        "condition": str(event["condition"]),
                        "reason": "immune",
                        "source_actor_id": source,
                    })
                    if str(event.get("condition") or "") == "grappled":
                        blocked_grapples.add((target_id, source))
                    continue
                if (
                    str(event.get("duration") or "") == UNTIL_GRAPPLE_ENDS_DURATION
                    and (target_id, source) in blocked_grapples
                ):
                    # 擒抱本身被免疫挡下，依附在它上面的条件根本不该出现。
                    continue
            filtered.append(event)
        return filtered

    def _feature_immunity_events(
        self, instance: Any, combat: dict[str, Any], events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Turn an immune ``condition.applied`` into a block, for party actors too.

        ``_statblock_immunity_events`` covers enemies because their immunity is
        data.  A player's immunity is a *feature* (Nature's Ward, Mindless Rage),
        and those producers are many -- spells, riders, terrain.  Checking here,
        once per intent, is the same trade the statblock branch already made:
        immunity belongs to the target, so every producer inherits the answer.
        """

        if not any(
            isinstance(event, dict) and event.get("type") == "condition.applied"
            for event in events
        ):
            return events
        filtered: list[dict[str, Any]] = []
        blocked_grapples: set[tuple[str, str]] = set()
        for event in events:
            if event.get("type") == "condition.applied":
                target_id = str(event.get("target_id") or "")
                source = str(event.get("source_actor_id") or "")
                kind, raw_id = _actor_kind(target_id)
                if kind in {"player", "companion"}:
                    try:
                        target = self._actor_view(instance, combat, target_id)
                    except CombatIntentError:  # pragma: no cover - left the fight
                        target = None
                    if target is not None:
                        blocker = None
                        if event.get("magic_sleep") is True:
                            blocker = self._magic_sleep_immunity_blocker(target)
                        if blocker is None:
                            blocker = self._condition_immunity_blocker(
                                instance, combat, target,
                                str(event.get("condition") or ""),
                            )
                        if blocker is not None:
                            filtered.append({
                                "type": "condition.blocked",
                                "target_id": target_id,
                                "condition": str(event.get("condition") or ""),
                                "reason": "immune",
                                "blocked_by": str(blocker.get("feature_id") or ""),
                                "source_actor_id": source,
                            })
                            if str(event.get("condition") or "") == "grappled":
                                blocked_grapples.add((target_id, source))
                            continue
                if (
                    str(event.get("duration") or "") == UNTIL_GRAPPLE_ENDS_DURATION
                    and (target_id, source) in blocked_grapples
                ):
                    continue
            filtered.append(event)
        return self._grapple_anchor_events(instance, combat, filtered)

    def _grapple_anchor_events(
        self, instance: Any, combat: dict[str, Any], events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Drop an ``until_grapple_ends`` application with no grappled anchor.

        The duration is a link, not a timer: a size gate, immunity or ordering
        slip that stopped the grapple must not leave the dependent Restrained
        hanging forever.  The landing exit checks the merged batch (a same
        target grappled already active or applied by this batch), so no
        producer path can bypass it; the refusal is an auditable
        ``condition.blocked`` receipt instead of a silent drop.
        """

        if not any(
            isinstance(event, dict)
            and event.get("type") == "condition.applied"
            and str(event.get("duration") or "") == UNTIL_GRAPPLE_ENDS_DURATION
            for event in events
        ):
            return events
        anchored: set[str] = {
            str(event.get("target_id") or "")
            for event in events
            if isinstance(event, dict)
            and event.get("type") == "condition.applied"
            and str(event.get("condition") or "") == "grappled"
        }
        blocked: list[dict[str, Any]] = []
        for event in events:
            if (
                isinstance(event, dict)
                and event.get("type") == "condition.applied"
                and str(event.get("duration") or "") == UNTIL_GRAPPLE_ENDS_DURATION
            ):
                target_id = str(event.get("target_id") or "")
                if target_id not in anchored:
                    try:
                        target = self._actor_view(instance, combat, target_id)
                    except CombatIntentError:
                        target = {}
                    if "grappled" in (target.get("conditions") or {}):
                        anchored.add(target_id)
                if target_id not in anchored:
                    blocked.append({
                        "type": "condition.blocked",
                        "target_id": target_id,
                        "condition": str(event.get("condition") or ""),
                        "reason": "no_grapple_anchor",
                        "source_actor_id": str(event.get("source_actor_id") or ""),
                    })
                    continue
            blocked.append(event)
        return blocked

    def _magic_sleep_immunity_blocker(
        self, target: dict[str, Any],
    ) -> dict[str, str] | None:
        """Species that make magic sleep impossible (Elf Trance).

        The marker lives on the effect item's condition meta
        (``magic_sleep: true``), never on the condition code or a spell id, so
        any sleep-inducing spell or ability that tags its conditions is blocked
        the same way while ordinary unconsciousness still lands.
        """

        character = self._feature_character(target)
        if not character:
            return None
        source = SpeciesTraitResolver(self.bundle).magic_sleep_immunity_source(
            character,
        )
        if not source:
            return None
        return {
            "feature_id": source,
            "owner": "species",
            "source_actor_id": str(target.get("actor_id") or ""),
        }

    def _incapacitation_cleanup_events(
        self, instance: Any, combat: dict[str, Any], events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """End effects whose own text says the Incapacitated condition ends them.

        Superior Defense lasts "1 minute or until you have the Incapacitated
        condition", and the condition can arrive from a Stunning Strike, a spell
        or the environment.  Resolving it where the condition is *gained* would
        mean a branch per source; resolving it once per batch from the merged
        condition set means a new source needs no change here at all.

        The metadata flag is on the effect, not on the class, so nothing in this
        method names a feature.
        """

        applied: dict[str, set[str]] = {}
        for event in events:
            if event.get("type") != "condition.applied":
                continue
            target_id = str(event.get("target_id") or "")
            if target_id:
                applied.setdefault(target_id, set()).add(
                    str(event.get("condition") or "")
                )
        cleanup: list[dict[str, Any]] = []
        for actor_id, gained in applied.items():
            try:
                view = self._actor_view(instance, combat, actor_id)
            except CombatIntentError:  # pragma: no cover - target came from an event
                continue
            conditions = dict(view.get("conditions") or {})
            # 本批的新条件还没落地，必须并进来才看得到"刚刚被失能"这件事。
            for condition_id in gained:
                conditions.setdefault(condition_id, {})
            if not condition_flags(self.catalog.conditions, conditions)["incapacitated"]:
                continue
            # 失能即断专注（2024：Concentration ends if you have the Incapacitated
            # condition）。这条规则属于"获得失能"这件事，不属于某条法术路径：
            # 写在这里才同时覆盖施法、区域结算、rider 与 GM 裁定。reducer 会级联
            # 清掉该目标名下的专注状态。
            if view.get("concentration") or any(
                isinstance(meta, dict)
                and str(meta.get("concentration_owner") or "") == actor_id
                for meta in (view.get("conditions") or {}).values()
            ):
                cleanup.append({
                    "type": "dnd2024.concentration.ended", "actor_id": actor_id,
                    "reason": "incapacitated",
                })
            for condition_id, meta in (view.get("conditions") or {}).items():
                if condition_id in gained:
                    continue
                if not isinstance(meta, dict) or not meta.get("ends_on_incapacitated"):
                    continue
                cleanup.append({
                    "type": "condition.removed", "target_id": actor_id,
                    "condition": condition_id, "reason": "incapacitated",
                })
            # 长时效果也可以声明“失能即结束”（龙族飞翼）：与条件同一条
            # 获得失能的清理路径，不按来源分支。companion 没有 long_effects
            # reducer（只允许 player 持有），故只对 player 发移除。
            if view.get("kind") == "player":
                for effect_id, effect in (view.get("long_effects") or {}).items():
                    detail = effect.get("detail") if isinstance(effect, dict) else None
                    ends_on = detail.get("ends_on") if isinstance(detail, dict) else None
                    if not isinstance(ends_on, list) or "incapacitated" not in ends_on:
                        continue
                    cleanup.append({
                        "type": "dnd2024.long_effect.ended", "actor_id": actor_id,
                        "effect_id": str(effect_id), "reason": "incapacitated",
                    })
        return cleanup

    def _source_incapacitation_events(
        self, instance: Any, combat: dict[str, Any], events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Effects that end when their *source* becomes Incapacitated or dies.

        Turn Undead is written that way: "This effect ends early on the
        creature if it takes any damage, if you have the Incapacitated
        condition, or if you die".  The ender is therefore not the bearer's
        own state but the caster's, and the bearer may be any actor on the
        table -- so the sweep runs once per batch over every condition that
        names a source, instead of a branch inside the caster's damage path.
        """

        lost: set[str] = set()
        for event in events:
            if event.get("type") != "condition.applied":
                continue
            target_id = str(event.get("target_id") or "")
            if target_id:
                lost.add(target_id)
        cleanup: list[dict[str, Any]] = []
        for source_id in lost:
            try:
                view = self._actor_view(instance, combat, source_id)
            except CombatIntentError:  # pragma: no cover - source came from an event
                continue
            conditions = dict(view.get("conditions") or {})
            for event in events:
                if (
                    event.get("type") == "condition.applied"
                    and str(event.get("target_id") or "") == source_id
                ):
                    conditions.setdefault(str(event.get("condition") or ""), {})
            flags = condition_flags(self.catalog.conditions, conditions)
            if not (flags["incapacitated"] or "dead" in conditions):
                continue
            for other_id in self._combat_actor_ids(instance, combat):
                if other_id == source_id:
                    continue
                try:
                    other = self._actor_view(instance, combat, other_id)
                except CombatIntentError:  # pragma: no cover - actor came from combat
                    continue
                for condition_id, meta in (other.get("conditions") or {}).items():
                    if not isinstance(meta, dict):
                        continue
                    if not meta.get("ends_on_source_incapacitated"):
                        continue
                    if str(meta.get("source_actor_id") or "") != source_id:
                        continue
                    cleanup.append({
                        "type": "condition.removed", "target_id": other_id,
                        "condition": condition_id, "reason": "source incapacitated",
                    })
        return cleanup

    def _condition_implies_incapacitated(self, condition_id: str) -> bool:
        row = (self.catalog.conditions or {}).get(condition_id) or {}
        return bool(row.get("implies_incapacitated"))

    def _world_clock_expired_conditions(
        self, instance: Any, combat: dict[str, Any],
    ) -> dict[str, dict[str, str]]:
        """Expired world-clock / no-longer-worn states, keyed by actor then code.

        One sweep answers two questions, so the two answers can never disagree:
        which ``condition.removed`` events to emit, and which conditions the
        *resolution of this intent* must no longer see. The caller stages the
        second half on its working copy; the event batch is the first half.
        Each code carries the reason it ended so the event does not call an
        unequipped item's state "duration expired".
        """

        now = self._logical_minutes(instance)
        expired: dict[str, dict[str, str]] = {}
        for actor_id in self._combat_actor_ids(instance, combat):
            identifier = str(actor_id)
            try:
                view = self._actor_view(instance, combat, identifier)
            except CombatIntentError:
                continue
            conditions = view.get("conditions")
            rows = {
                code: "duration expired"
                for code in world_clock_expired_codes(conditions, now)
            }
            worn_refs = worn_item_refs(view.get("equipment_items"))
            attuned_refs = frozenset(
                str(ref).split("@", 1)[0]
                for ref in (view.get("attuned_refs") or ())
            )
            for code, reason in worn_item_expired_codes(
                conditions, worn_refs,
                attuned_refs=attuned_refs, bundle=self.bundle,
            ).items():
                rows.setdefault(code, reason)
            for code, reason in weapon_states_shed(
                conditions, view.get("equipment_items"),
            ).items():
                rows.setdefault(code, reason)
            if rows:
                expired[identifier] = rows
        return expired

    def _condition_realignment_events(self, instance: Any) -> list[dict[str, Any]]:
        """Shorten save-action turn counters to the remaining world-clock time.

        Called when a fight starts: conditions that survived the previous fight
        kept their printed counter, while the clock kept moving between fights.
        The events narrow ``turns_remaining`` to ``(deadline - now)`` worth of
        rounds; the deadline itself stays untouched.
        """

        now = self._logical_minutes(instance)
        actors: list[tuple[str, dict[str, Any]]] = []
        for uid in sorted(getattr(instance, "players", {}) or {}):
            actors.append((
                _player_actor(str(uid)),
                _canonical(instance.get_character_sheet(str(uid))),
            ))
        state = ruleset_runtime.read_state(instance) or {}
        party = state.get("party") if isinstance(state, dict) else None
        companions = party.get("companions") if isinstance(party, dict) else None
        if isinstance(companions, dict):
            for companion_id, companion in sorted(companions.items()):
                if not isinstance(companion, dict) or not companion.get("active", True):
                    continue
                actors.append((
                    _companion_actor(str(companion_id)),
                    companion.get("ruleset_character") or {},
                ))
        summons = party.get("summons") if isinstance(party, dict) else None
        if isinstance(summons, dict):
            for summon_id, record in sorted(summons.items()):
                if isinstance(record, dict):
                    actors.append((_summon_actor(str(summon_id)), record))
        events: list[dict[str, Any]] = []
        for actor_id, character in actors:
            conditions = (
                character.get("conditions") if isinstance(character, dict) else None
            )
            for code, turns in sorted(realign_turn_deadlines(conditions, now).items()):
                events.append({
                    "type": "dnd2024.condition.realigned",
                    "target_id": actor_id,
                    "condition": code,
                    "turns_remaining": turns,
                })
        return events

    def _timed_condition_expiry_events(
        self, instance: Any, combat: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """End effects that run on the world clock rather than on turns.

        Divine Sense and the Sacred Weapon bond both run for ten minutes and
        are not tied to a fight; a combat that ends before the clock passes
        must leave them in place, and a clock that passes outside combat must
        still end them.  Every intent sweeps the same limit, so no second timer
        exists to disagree with the ledger.
        """

        now = self._logical_minutes(instance)
        events: list[dict[str, Any]] = []
        for actor_id in self._combat_actor_ids(instance, combat):
            try:
                view = self._actor_view(instance, combat, actor_id)
            except CombatIntentError:  # pragma: no cover - actor came from combat
                continue
            for condition_id, meta in (view.get("conditions") or {}).items():
                if not isinstance(meta, dict):
                    continue
                if meta.get("duration") not in WORLD_CLOCK_DURATIONS:
                    continue
                expires_at = meta.get("expires_at_minute")
                if isinstance(expires_at, bool) or not isinstance(expires_at, int):
                    continue
                if now >= expires_at:
                    events.append({
                        "type": "condition.removed", "target_id": actor_id,
                        "condition": condition_id, "reason": "ten minutes passed",
                    })
        return events

    def _passive_condition_immunity(
        self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
        condition_id: str,
    ) -> dict[str, str] | None:
        """The feature the target owns that makes ``condition_id`` a no-op.

        Unlike an aura this needs no projection and no distance: the feature is
        on the target, so the only question is whether its gate is met.  The
        gate is a condition id (Mindless Rage is only on while Rage is on), and
        it is read from the *effective* condition set -- a condition that an
        aura already suppressed cannot switch a second immunity on.
        """

        wanted = str(condition_id or "")
        target_id = str(target.get("actor_id") or "")
        if not wanted or not target_id or str(target.get("side") or "") != "party":
            return None
        # IT-2：穿戴物品的免疫先于特性解析。物品是"带着就生效"的静态事实，
        # 不需要一张解析得到的角色卡；把它排在特性之后就等于要求"必须先有
        # 职业特性，物品才管用"。``feature_id`` 落值本身就是 ``item:<id>``
        # （``worn`` 载荷的键就是 canonical ref），``owner`` 标明来源类型。
        worn = target.get("worn")
        granted = (worn if isinstance(worn, dict) else {}).get("condition_immunity")
        item_ref = granted.get(wanted) if isinstance(granted, dict) else None
        if item_ref:
            return {
                "feature_id": str(item_ref),
                "owner": "item",
                "source_actor_id": target_id,
            }
        # 携带中的状态自己声明的免疫（Heroism 的 "immune to the Frightened
        # condition"）：与物品同属"这条状态带着就生效"，不需要解析角色卡，
        # 所以排在职业特性之前。声明的消费方在目录，读法只有一个——看携带者
        # 的条件集合里有没有哪条目录条目把 `wanted` 写进 `immune_conditions`。
        for code, meta in (target.get("conditions") or {}).items():
            entry = self.catalog.conditions.get(str(code)) or {}
            declared = entry.get("immune_conditions")
            if not isinstance(declared, list) or wanted not in declared:
                continue
            granted_by = (
                str(meta.get("source_actor_id") or "")
                if isinstance(meta, dict) else ""
            )
            return {
                "feature_id": str(code),
                "owner": "condition",
                "source_actor_id": granted_by or target_id,
            }
        character = self._feature_character(target)
        if not character:
            return None
        conditions = self._effective_conditions(instance, combat, target)
        for definition in self.features.active_features_for(character):
            declared = definition.parameters.get("immune_conditions")
            if not isinstance(declared, list) or wanted not in declared:
                continue
            gate = definition.parameters.get("immune_while_condition")
            if isinstance(gate, str) and gate and gate not in conditions:
                continue
            return {
                "feature_id": definition.id,
                "owner": definition.owner,
                "source_actor_id": target_id,
            }
        return None

    def _condition_immunity_blocker(
        self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
        condition_id: str,
    ) -> dict[str, str] | None:
        """Why ``condition_id`` cannot affect the target at all right now.

        One question, two shapes of answer: an emanation the target stands in,
        or a feature the target carries.  Both are reported as the same record
        so the settlement path has exactly one branch, and ``scope`` says which
        kind it was -- an interception whose reason cannot be read is not an
        audit trail.
        """

        aura = self._aura_condition_immunity_source(
            instance, combat, target, condition_id,
        )
        if aura is not None:
            return {**aura, "scope": "aura"}
        passive = self._passive_condition_immunity(
            instance, combat, target, condition_id,
        )
        if passive is not None:
            return {**passive, "scope": "feature"}
        return None

    def _suppressed_condition_codes(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    ) -> frozenset[str]:
        """Conditions the actor still carries but that have no effect now.

        Two sources, each keeping its own side constraint:

        * **Effect-driven** (S0-SP9): a condition the actor carries declares
          that another one stops working -- Shining Smite's "can't benefit
          from Invisible".  This is not tied to ``side``: a spell can land on
          anyone, and the declaration is the only thing that decides.
        * **Aura immunity** (the Aura of Devotion work): still party-only,
          because an emanation that protects allies is not a fact about
          enemies.  Asking the aura machinery about a condition nothing can
          intercept would cost a projection per condition for an answer that
          is always "no".

        Both are merged before intersecting with what the actor actually
        carries: a condition nobody carries is not "suppressed", it is absent,
        and the canonical map must keep every entry either way.

        Evaluated **once, from what is carried**: a suppression whose host is
        itself suppressed still suppresses (no iteration to a fixed point),
        and a cycle A-suppresses-B / B-suppresses-A simply makes both inert.
        Neither pattern is in the data; saying so here is cheaper than a
        resolver nobody needs, and a single pass is what makes the answer
        independent of dictionary order.
        """

        carried = actor.get("conditions") or {}
        if not carried:
            return frozenset()
        inert = {
            code
            for host in carried
            for code in (
                (self.catalog.conditions.get(host) or {}).get("suppresses_conditions")
                or ()
            )
            if isinstance(code, str)
        }
        if str(actor.get("side") or "") == "party":
            declared = {
                code
                for definition in self.features.catalog.features_by_key.values()
                for code in (definition.parameters.get("aura_condition_immunities") or [])
                if isinstance(code, str)
            }
            present = declared & set(carried.keys())
            if present:
                inert |= {
                    code for code in present
                    if self._aura_condition_immunity_source(
                        instance, combat, actor, code,
                    ) is not None
                }
        return frozenset(inert & carried.keys())

    def _effective_conditions(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    ) -> dict[str, Any]:
        """The condition set the mechanics should read.

        Canonical state keeps every entry, its source and its duration: an aura
        does not delete a condition, it makes it inert while the creature
        stands inside.  This view is the other half of that sentence, and it is
        what ``condition_flags``, attack modes, speed and intent validation
        must consult so that "suppressed" means the same thing everywhere.
        """

        conditions = actor.get("conditions") or {}
        suppressed = self._suppressed_condition_codes(instance, combat, actor)
        if not suppressed:
            return conditions
        return {
            code: value for code, value in conditions.items() if code not in suppressed
        }

    def _effective_target(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    ) -> dict[str, Any]:
        """A shallow copy of ``actor`` whose ``conditions`` are the effective set.

        Pure helpers such as ``attack_sources`` take a view and read
        ``conditions`` from it; giving them this copy is cheaper and less
        invasive than threading a second condition argument through every call.
        """

        suppressed = self._suppressed_condition_codes(instance, combat, actor)
        if not suppressed:
            return actor
        return {**actor, "conditions": self._effective_conditions(instance, combat, actor)}

    def _aura_condition_immunity_source(
        self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
        condition_id: str,
    ) -> dict[str, str] | None:
        """The aura that makes ``condition_id`` a no-op for the target now.

        A condition immunity rides on a base aura named by
        ``aura_source_feature_id``, so it uses that aura's range and dies with
        it when the holder is Incapacitated.  It is not an independent
        emanation, which is exactly why the old free-standing ``aura_range``
        declaration is gone.

        The catalog is consulted first: if no declaration lists ``condition_id``
        anywhere, nothing can intercept it and projecting the auras would be
        wasted work.  That early exit is what makes it affordable to ask this
        question on every condition-applying path rather than only on saves.

        The first qualifying source in catalog order is reported.  Two Devotion
        paladins therefore produce one interception with one stable source
        rather than two stacked settlements.
        """

        wanted = str(condition_id or "")
        target_id = str(target.get("actor_id") or "")
        if not wanted or not target_id or str(target.get("side") or "") != "party":
            return None
        declared = {
            code
            for definition in self.features.catalog.features_by_key.values()
            for code in (definition.parameters.get("aura_condition_immunities") or [])
            if isinstance(code, str)
        }
        if wanted not in declared:
            return None
        for row in self._projected_auras(instance, combat):
            if self._distance(combat, row["holder_id"], target_id) > row["range_ft"]:
                continue
            for extension in row["owned"]:
                if extension.parameters.get("aura_source_feature_id") != row["definition"].id:
                    continue
                immune = extension.parameters.get("aura_condition_immunities")
                if not isinstance(immune, list) or wanted not in immune:
                    continue
                return {
                    "feature_id": extension.id,
                    "owner": extension.owner,
                    "source_actor_id": row["holder_id"],
                }
        return None

    def _remove_concentration_conditions(
        self, snapshot: dict[str, Any], combat: dict[str, Any], owner: str,
    ) -> None:
        from .reducer_common import remove_concentration_conditions

        remove_concentration_conditions(snapshot, combat, owner)

    def _expire_attack_marks(
        self, combat: dict[str, Any], actor_id: str,
    ) -> None:
        """Age the accepting actor's own attack marks at the start of their turn.

        Studied Attacks lasts "before the end of your next turn", which is one
        turn longer than a turn-start expiry: the mark must survive the whole
        of the attacker's next turn.  A ``turns_remaining`` counter therefore
        counts *turn starts still to come* -- created at 1, it drops to 0 as
        that turn begins (and stays usable), and is removed when the following
        turn begins.
        """

        marks = combat.get("attack_marks")
        if not isinstance(marks, dict):
            return
        for per_kind in marks.values():
            if not isinstance(per_kind, dict):
                continue
            per_actor = per_kind.get(str(actor_id))
            if not isinstance(per_actor, dict):
                continue
            for target_id in list(per_actor):
                row = per_actor[target_id]
                remaining = int(row.get("turns_remaining", 0) or 0) if isinstance(
                    row, dict
                ) else 0
                if remaining > 0:
                    row["turns_remaining"] = remaining - 1
                else:
                    per_actor.pop(target_id, None)

    def _expire_conditions(
        self, snapshot: dict[str, Any], combat: dict[str, Any], actor_id: str,
        previous_actor_id: str,
    ) -> None:
        self._expire_attack_marks(combat, actor_id)
        conditions = self._conditions(snapshot, combat, actor_id)
        for condition_id in [
            key for key, value in conditions.items()
            if isinstance(value, dict) and value.get("duration") in {
                "actor_turn_start", "target_turn_start",
            }
        ]:
            conditions.pop(condition_id, None)
        all_actor_ids = [
            *(_player_actor(uid) for uid in snapshot["characters"]),
            *(
                _companion_actor(companion_id)
                for companion_id in (snapshot["ruleset_state"].get("party", {}) or {}).get(
                    "companions", {},
                )
            ),
            *(
                f"summon:{summon_id}"
                for summon_id in (
                    (snapshot["ruleset_state"].get("party", {}) or {}).get(
                        "summons", {},
                    ) or {}
                )
            ),
            *(_enemy_actor(enemy_id) for enemy_id in combat.get("enemies", {})),
        ]
        for target_id in all_actor_ids:
            target_conditions = self._conditions(snapshot, combat, target_id)
            for condition_id, value in list(target_conditions.items()):
                if not isinstance(value, dict):
                    continue
                if (
                    value.get("duration") == "attacker_next_turn_end"
                    and value.get("source_actor_id") == previous_actor_id
                ):
                    # "Until the end of <来源>的 **next** turn"：若这条是在来源
                    # 自己回合内挂上的，那么"这一回合结束"还不是"下个回合"，
                    # 要像 target_turn_end 一样多撑一轮。缺了这一步会提前整整
                    # 一轮过期（审核抓到的 bug）。
                    remaining_turns = int(value.get("expires_after", 1) or 1)
                    if remaining_turns > 1:
                        value["expires_after"] = remaining_turns - 1
                        continue
                    target_conditions.pop(condition_id, None)
                    continue
                if (
                    value.get("duration") == "attacker_next_turn_start"
                    and value.get("source_actor_id") == actor_id
                ):
                    # "Until the start of your next turn": the source actor's
                    # turn has just begun, so this instance expires now.
                    target_conditions.pop(condition_id, None)
                    continue
                if value.get("duration") == "target_turn_end" and (
                    target_id == previous_actor_id
                ):
                    # "Until the end of its next turn"（怪物命中后的 Poisoned
                    # 等 rider）：到期时刻是**目标自己**这一回合结束，
                    # 因此读 previous_actor_id，与来源是谁无关。记录里
                    # ``expires_after`` > 1 表示它是在目标自己的回合里挂上的，
                    # 那一次回合结束还不是"下个回合"。
                    remaining_turns = int(value.get("expires_after", 1) or 1)
                    if remaining_turns > 1:
                        value["expires_after"] = remaining_turns - 1
                        continue
                    target_conditions.pop(condition_id, None)
                    continue
                if value.get("duration") in TURNS_SCOPED_DURATIONS:
                    # 1 分钟在回合制里就是十个自己的回合：每到自己回合结束
                    # 减一，归零移除。计数放在条件上，所以中断、存档、重放
                    # 都读同一份事实，不需要外部计时器。计时属于**持有着**
                    # 的回合，而不是施法者的回合，因此这一支在下面的
                    # ``source_actor_id`` 过滤之前。
                    if target_id != previous_actor_id:
                        continue
                    # S0-MM14：在本人回合末才升级出来的状态（睡眠/麻痹的第二次
                    # 失败）带 `expires_after: 2`，这一回合末先不算时长。
                    settle_after = int(value.get("expires_after", 1) or 1)
                    if settle_after > 1:
                        value["expires_after"] = settle_after - 1
                        continue
                    previous = int(value.get("turns_remaining", 0) or 0)
                    remaining = previous - 1
                    deadline = value.get("expires_at_minute")
                    if value.get("source_rider") == "save_action" and isinstance(deadline, int):
                        # Combat turns do not advance the world clock.
                        value["expires_at_minute"] = (
                            deadline - rounds_to_minutes_ceil(previous)
                            + rounds_to_minutes_ceil(remaining)
                        )
                    if remaining <= 0:
                        target_conditions.pop(condition_id, None)
                    else:
                        value["turns_remaining"] = remaining
                    continue
                if value.get("source_actor_id") != previous_actor_id:
                    continue
                duration = value.get("duration")
                if duration == "caster_turn_end":
                    target_conditions.pop(condition_id, None)
                elif duration == "caster_next_turn_end":
                    remaining = int(value.get("turns_remaining", 2) or 2)
                    if remaining <= 1:
                        target_conditions.pop(condition_id, None)
                    else:
                        value["turns_remaining"] = remaining - 1
        if previous_actor_id:
            # Rage 的回合级生命周期。规则保证狂暴"持续至你的下个回合结束"：
            # 进入回合结束时只把状态标记为已确立（第一轮无条件存续，本回合
            # 是否攻击或延长都不影响）；从下个回合结束起，未续期即结束，
            # 续期则消耗剩余轮数，归零即结束。昏迷则无条件结束。
            previous_conditions = self._conditions(snapshot, combat, previous_actor_id)
            rage = previous_conditions.get("rage")
            if isinstance(rage, dict) and rage.get("duration") == PERSISTENT_RAGE_DURATION:
                # 持久狂暴：不靠攻击或附赠动作续期，单纯 Incapacitated /
                # Stunned / Paralyzed 也不结束；只有 Unconscious 或真的穿上
                # 重甲结束。剩余轮数每轮照常递减，没有旧 Rage 那条"进入的那个
                # 回合免费"的豁免——10 分钟是从进入那一刻起算的 100 轮。
                if (
                    "unconscious" in previous_conditions
                    or self._wears_heavy_armor(snapshot, previous_actor_id)
                ):
                    previous_conditions.pop("rage", None)
                else:
                    remaining = int(
                        rage.get("turns_remaining", RAGE_MAX_ROUNDS) or RAGE_MAX_ROUNDS
                    ) - 1
                    if remaining <= 0:
                        previous_conditions.pop("rage", None)
                    else:
                        rage["turns_remaining"] = remaining
                        rage["sustained_this_turn"] = False
            elif isinstance(rage, dict):
                # 失能即结束狂暴：unconscious / incapacitated 以及所有
                # 蕴含失能的条件（paralyzed / stunned / petrified）。
                if any(
                    condition in previous_conditions
                    for condition in (
                        "unconscious", "incapacitated", "paralyzed", "stunned", "petrified",
                    )
                ):
                    previous_conditions.pop("rage", None)
                elif not rage.get("established"):
                    rage["established"] = True
                    rage["sustained_this_turn"] = False
                elif rage.get("sustained_this_turn"):
                    remaining = int(
                        rage.get("turns_remaining", RAGE_MAX_ROUNDS) or RAGE_MAX_ROUNDS
                    ) - 1
                    if remaining <= 0:
                        previous_conditions.pop("rage", None)
                    else:
                        rage["turns_remaining"] = remaining
                        rage["sustained_this_turn"] = False
                else:
                    previous_conditions.pop("rage", None)

    @staticmethod
    def _conditions(
        snapshot: dict[str, Any], combat: dict[str, Any], actor_id: str,
    ) -> dict[str, Any]:
        kind, raw_id = _actor_kind(actor_id)
        if kind == "player":
            return snapshot["characters"][raw_id].setdefault("conditions", {})
        if kind == "companion":
            companions = snapshot["ruleset_state"].setdefault("party", {}).setdefault("companions", {})
            companion = companions[raw_id]["ruleset_character"]
            return companion.setdefault("conditions", {})
        if kind == "enemy":
            return combat["enemies"][raw_id].setdefault("conditions", {})
        if kind == "summon":
            summons = snapshot["ruleset_state"].setdefault("party", {}).setdefault("summons", {})
            return summons[raw_id].setdefault("conditions", {})
        raise EventBatchError("condition target actor is invalid")

    def _wears_heavy_armor(self, snapshot: dict[str, Any], actor_id: str) -> bool:
        """Whether this actor's canonical equipment includes Heavy armor.

        Read through the equipment catalogue instead of a client flag, so a
        stale sheet cannot keep Persistent Rage alive by claiming light armor.
        """

        kind, raw_id = _actor_kind(actor_id)
        if kind == "player":
            character = snapshot["characters"].get(raw_id) or {}
        elif kind == "companion":
            companions = snapshot["ruleset_state"].get("party", {}).get("companions", {})
            character = (companions.get(raw_id) or {}).get("ruleset_character") or {}
        else:
            return False
        equipment = self.features.equipment
        return any(
            equipment.armor_category(ref, base) == "heavy"
            for ref, base in equipment.equipped_entries(character)
        )
