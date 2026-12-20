"""Ending an active shape: death, incapacitation, expiry, empty temp HP, lost concentration."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from src.engine.modules import ruleset_runtime

from .primitives import CombatIntentError, actor_kind as _actor_kind, canonical as _canonical


class CombatFormExitMixin:
    """The per-intent sweep that ends shapes and the concentration behind them."""

    __slots__ = ()

    if TYPE_CHECKING:
        def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]: ...
        def _combat_actor_ids(self, instance: Any, combat: dict[str, Any]) -> list[str]: ...
        def _condition_implies_incapacitated(self, condition_id: str) -> bool: ...
        def _logical_minutes(self, instance: Any) -> int: ...

    #: 结束形状的非主动原因。
    _SHAPE_EXIT_REASONS = (
        "death", "incapacitated", "expired", "unavailable",
        "temp_hp_zero", "concentration_ended",
    )

    def _active_form_payload(self, instance: Any, actor_id: str) -> dict[str, Any] | None:
        """The stored active shape of one party actor, read without composing a panel."""

        kind, raw_id = _actor_kind(str(actor_id or ""))
        if kind == "player":
            if raw_id not in (getattr(instance, "players", {}) or {}):
                return None
            character = _canonical(instance.get_character_sheet(raw_id))
        elif kind == "companion":
            state = ruleset_runtime.read_state(instance)
            party = state.get("party") if isinstance(state, dict) else None
            companions = party.get("companions") if isinstance(party, dict) else None
            companion = companions.get(raw_id) if isinstance(companions, dict) else None
            if not isinstance(companion, dict):
                return None
            character = companion.get("ruleset_character") or {}
        else:
            return None
        forms = character.get("forms")
        active = forms.get("active") if isinstance(forms, dict) else None
        return active if isinstance(active, dict) else None

    def _caster_keeps_spell(
        self, instance: Any, combat: dict[str, Any], caster_id: str,
        spell_ref: str, pending_events: list[dict[str, Any]],
    ) -> bool:
        """Whether the caster still concentrates on *spell_ref* after this batch."""

        if not spell_ref:
            return False
        try:
            caster = self._actor_view(instance, combat, caster_id)
        except CombatIntentError:
            return False
        concentration = caster.get("concentration")
        current = (
            str(concentration.get("spell_ref") or "")
            if isinstance(concentration, dict) else ""
        )
        for event in pending_events:
            if str(event.get("actor_id") or "") != caster_id:
                continue
            event_type = str(event.get("type") or "")
            if event_type == "dnd2024.concentration.ended":
                current = ""
            elif event_type == "dnd2024.concentration.started":
                current = str(event.get("spell_ref") or "")
        return current == spell_ref

    def _shape_exit_events(
        self, instance: Any, combat: dict[str, Any],
        pending_events: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """变形在失能、死亡、到期、临时 HP 归零或专注结束时结束。

        五个判定都可达：失能与死亡是 `condition.applied` 的结果，到期是逻辑时钟
        的差，临时 HP 归零是伤害吸收的结果，专注结束是施法者侧的事实。这里挂在
        **每条意图的公共收尾**上，所以不必等到回合末——SRD 明确说失能/死亡立即
        结束，`end_turn` 才处理就晚了。
        """

        events: list[dict[str, Any]] = []
        pending_events = pending_events or []
        already_reverted = {
            str(event.get("actor_id") or "")
            for event in pending_events
            if event.get("type") == "dnd2024.form.reverted"
        }
        now = self._logical_minutes(instance)
        ended_sources = {
            str(event.get("actor_id") or "")
            for event in pending_events
            if event.get("type") == "dnd2024.concentration.ended"
        }
        for actor_id in self._combat_actor_ids(instance, combat):
            if actor_id in already_reverted:
                continue
            try:
                view = self._actor_view(instance, combat, actor_id)
            except CombatIntentError:
                if self._active_form_payload(instance, actor_id) is not None:
                    # 存档里的形态引用已经读不出 stat block（目录改名、内容包停用）。
                    # 视图层按约定拒绝猜一份面板，但留着这条记录，这个角色就做不了
                    # 任何意图——包括变回原形——轮到他时整桌都走不下去。这里结束它。
                    events.append({
                        "type": "dnd2024.form.reverted", "actor_id": actor_id,
                        "reason": "unavailable",
                    })
                continue
            form = view.get("form_ref")
            if not form:
                continue
            conditions = deepcopy(view.get("conditions") or {})
            hp = int(view.get("hp", 0) or 0)
            temp_hp = int(view.get("temp_hp", 0) or 0)
            for event in pending_events:
                if str(event.get("target_id") or "") != actor_id:
                    continue
                event_type = str(event.get("type") or "")
                if event_type == "condition.applied":
                    conditions[str(event.get("condition") or "")] = {}
                elif event_type == "condition.removed":
                    conditions.pop(str(event.get("condition") or ""), None)
                elif event_type == "resource.changed":
                    resource = str(event.get("resource") or "hp")
                    if resource == "temp_hp":
                        temp_hp = max(temp_hp, int(event.get("amount", 0) or 0))
                        continue
                    delta = int(event.get("delta", 0) or 0)
                    if delta < 0 and temp_hp > 0 and not event.get("healing"):
                        absorbed = min(temp_hp, -delta)
                        temp_hp -= absorbed
                        delta += absorbed
                    next_hp = max(0, min(int(view.get("max_hp", hp) or hp), hp + delta))
                    if (
                        next_hp <= 0
                        and hp > 0
                        and isinstance(event.get("relentless"), dict)
                        and not event.get("relentless_deferred")
                    ):
                        # 与 reducer 一致：不屈狂暴把这次致命伤挂在决策上，HP 不动。
                        # 预演若把它当成已经落地，形态会在 HP 根本没降时被结束。
                        continue
                    hp = next_hp
                    if hp <= 0:
                        conditions["unconscious"] = {}
                    elif delta > 0:
                        conditions.pop("unconscious", None)
                        conditions.pop("stable", None)
                elif event_type == "dnd2024.death_save.resolved":
                    if event.get("dead"):
                        conditions["dead"] = {}
                    elif event.get("stable"):
                        conditions["stable"] = {}
            source_actor_id = str(view.get("form_source_actor_id") or "")
            source_spell_ref = str(view.get("form_source_spell_ref") or "")
            caster_holds = bool(source_actor_id) and self._caster_keeps_spell(
                instance, combat, source_actor_id, source_spell_ref, pending_events,
            )
            if "dead" in conditions:
                reason = "death"
            elif any(
                self._condition_implies_incapacitated(str(condition_id))
                for condition_id in conditions
            ):
                reason = "incapacitated"
            elif bool(view.get("form_ends_on_temp_hp")) and temp_hp <= 0:
                reason = "temp_hp_zero"
            elif source_actor_id and not caster_holds:
                reason = "concentration_ended"
            else:
                assumed = int(view.get("form_assumed_at_minute", 0) or 0)
                hours = int(view.get("form_duration_hours", 0) or 0)
                if hours <= 0 or now < assumed + hours * 60:
                    continue
                reason = "expired"
            events.append({
                "type": "dnd2024.form.reverted", "actor_id": actor_id,
                "reason": reason,
            })
            if (
                source_actor_id
                and caster_holds
                and reason in {"death", "incapacitated", "temp_hp_zero", "expired"}
                and source_actor_id not in ended_sources
            ):
                # 形态提前结束，施法者仍在专注这条法术 → 专注同批结束（SRD：
                # Polymorph 在目标临时 HP 归零时提前结束）。已因别的来源结束
                # 的专注不重复发。
                events.append({
                    "type": "dnd2024.concentration.ended",
                    "actor_id": source_actor_id, "reason": "form_ended",
                })
                ended_sources.add(source_actor_id)
        return events
