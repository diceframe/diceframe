"""Minor availability helpers extracted from ``availability.py`` (size ratchet)."""

from __future__ import annotations

from typing import Any

from src.rulesets.dnd2024.features import CombatCapabilityView
from src.rulesets.dnd2024.forms import bootstrap_known_forms
from src.rulesets.dnd2024.spells.font_of_magic import declaring_class_level
from .targeting import spell_slot_for


class CombatAvailabilityMinorMixin:
    def _wild_shape_form_options(
        self, instance: Any, actor: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Every beast this actor may choose right now, in display order."""

        character = self._capability_character(instance, actor)
        forms = character.get("forms")
        forms = forms if isinstance(forms, dict) else {}
        known = forms.get("known")
        known = known.get("wild_shape") if isinstance(known, dict) else known
        if not isinstance(known, list) or not known:
            entries = [
                entry
                for catalog in self.bundle.list("monster_catalog")
                for entry in catalog.get("entries") or []
            ]
            level = declaring_class_level(character, "druid")
            known = bootstrap_known_forms(entries, int(level))
        options: list[dict[str, Any]] = []
        for form_ref in known:
            entry = self._statblock_by_ref(str(form_ref))
            if entry is None:
                continue
            options.append({
                "ref": str(entry.get("id") or ""),
                "name": str(entry.get("name") or entry.get("id") or ""),
                "cr": str(entry.get("cr") or "0"),
            })
        return options

    def _capability_targets(
        self, capability: CombatCapabilityView, instance: Any,
        combat: dict[str, Any], actor_id: str, *, include_self: bool = False,
    ) -> list[dict[str, Any]]:
        """The candidate list a capability row's own target question implies.

        "Needs a hostile target" and "needs a target" are two questions, and
        the panel answers only the second one: it sends ``target_id`` when the
        row says a target is needed, picking from the ``targets`` handed to it.
        A row that asks for a target but gets no list is a button that cannot be
        pressed, so the two flags must reach two different candidate sets.

        Reach is not filtered here -- the commit check is authoritative, and
        saying so once keeps this from guessing at a second boundary.
        """

        if capability.requires_hostile_target:
            return self._hostile_targets(instance, combat, actor_id)
        if not capability.requires_target:
            return []
        return [
            target for target in self._all_targets(instance, combat)
            if (include_self or target["actor_id"] != actor_id)
            and not target.get("is_dead")
        ]

    def _ai_player_automatic_intent(
        self, instance: Any, combat: dict[str, Any], base: dict[str, Any],
    ) -> dict[str, Any]:
        """AI 托管玩家席位的确定性战斗回合（不接 LLM，读自己的角色卡）。

        与 companion 共用同一条 ``_allied_automatic_intent`` 阶梯；唯一真实差异是
        0 HP 的处理：companion 不做死亡豁免，玩家角色必须做，否则战斗会卡在这个
        席位上。阶梯逐档过真实校验，某档不合法就继续下一档，保证托管席位的回合
        一定会结束，而不是一档失败就整回合挂机。
        """
        actor = self._actor_view(instance, combat, base["actor_id"])
        conditions = actor["conditions"]
        if "dead" in conditions or (actor["hp"] <= 0 and "stable" in conditions):
            return {**base, "intent_id": f"{base['intent_id']}:end", "type": "end_turn"}
        if actor["hp"] <= 0:
            return {
                **base,
                "intent_id": f"{base['intent_id']}:death_save",
                "type": "death_save",
            }
        return self._allied_automatic_intent(instance, combat, base, validated=True)

    def _companion_healing_options(self, actor: dict[str, Any]) -> list[tuple[str, int]]:
        """companion 当前可用的确定性治疗法术（spell_ref, slot_level）。"""
        options: list[tuple[str, int]] = []
        for spell_ref in actor.get("spell_refs") or []:
            spell = self.spells.get(spell_ref)
            effect = self.catalog.spell_effects.get(str(spell_ref).removeprefix("spell:"))
            if spell is None or effect is None or str(effect.get("mode")) != "healing":
                continue
            level = int(spell.get("level") or 0)
            if level == 0:
                # 这条阶梯一直只拿法术位治疗。`spell_slot_for` 把戏法记作 0 环，
                # 共用它之后不该顺带把治疗戏法也纳入自动施放。
                continue
            slot_level = spell_slot_for(actor, level)
            if slot_level is not None:
                options.append((str(spell_ref), slot_level))
        return options

