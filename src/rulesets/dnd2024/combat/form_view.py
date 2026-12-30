"""Shape-shift projection: overlay the active form onto an actor view.

Split out of ``view.py`` so the S0-MV S4 extension (source actor / source spell
/ the temporary-HP end flag) does not grow a file close to the size ratchet.
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from ..character.derivation import derive_armor_class_parts
from ..character.item_targets import canonical_equipment_items
from ..forms import (
    FormState, FormStateError, StatPanel, assume_form, inactive_refs_for,
    merged_refs_for, panel_from_view, restrictions,
)
from ..items.worn import merge_worn_speed_base, refresh_worn_after_shape
from .primitives import CombatIntentError


class CombatFormViewMixin:
    """Apply an active shape-shift to the actor view."""

    __slots__ = ()

    if TYPE_CHECKING:
        bundle: Any

        def _statblock_by_ref(self, form_ref: str) -> dict[str, Any] | None: ...


    def _shaped_view(
        self, view: dict[str, Any], character: dict[str, Any],
    ) -> dict[str, Any]:
        """Apply an active shape-shift to the actor view.

        The composition lives in ``forms.panel`` so this method only does the two
        things combat owns: find the stat block by ref, and put the result back
        into the view's existing keys.  Nothing here decides *which* slots a form
        replaces -- that is the effect's policy table.
        """

        forms = character.get("forms")
        active = forms.get("active") if isinstance(forms, dict) else None
        if not isinstance(active, dict):
            return view
        entry = self._statblock_by_ref(str(active.get("form_ref") or ""))
        if entry is None:
            # 找不到形态不能静默回退：那样"变形中"的角色会拿着人类面板继续打，
            # 而所有消费者都以为他在野兽形态里。抛出来让人看见。
            raise CombatIntentError(
                f"active form is missing from the catalogue: {active.get('form_ref')!r}"
            )
        try:
            state = FormState.from_payload(active)
        except FormStateError as exc:
            raise CombatIntentError(f"active form state is invalid: {exc}") from exc
        equipment = character.get("equipment") or {}
        item_refs = equipment.get("item_refs") or []
        merged_refs = merged_refs_for(state, item_refs)
        inactive_refs = inactive_refs_for(state, item_refs)
        character_panel = panel_from_view(view)
        if inactive_refs:
            # merged / dropped 装备在形态内都没有穿戴效果，所以"你自己的 AC"要按
            # **去掉它们**重算，而不是把一个含护甲加值的数拿去和形态 AC 比高。
            unshaped_parts = self._armor_class_parts_without(character, inactive_refs)
            character_panel = StatPanel(
                **{
                    **character_panel.__dict__,
                    "armor_class": unshaped_parts["total"],
                }
            )
        else:
            unshaped_parts = None
        merged = assume_form(character_panel, entry, state)
        limits = restrictions(state)
        view = {
            **view,
            "abilities": dict(merged.abilities),
            "armor_class": merged.armor_class,
            "unarmored_ac_bonus": (
                0 if merged.sources.get("armor_class") == "form"
                else (
                    unshaped_parts["unarmored_ac_bonus"]
                    if unshaped_parts is not None
                    else int(view.get("unarmored_ac_bonus", 0) or 0)
                )
            ),
            "speed": int(merged.speeds.get("walk", view.get("speed", 0)) or 0),
            "saving_throws": dict(merged.saving_throws),
            "skill_values": dict(merged.skills),
            "attacks": list(merged.attacks),
            "max_hp": merged.hp,
            "hit_dice": merged.hit_dice,
            "size": merged.size,
            "creature_type": merged.creature_type,
            "form_ref": state.form_ref,
            # 形态的特质是 stat block 的一部分：消费者（抗魔、集群战术、飞行掠击…）
            # 读的是同一个 traits 列表，不另开一份。
            "traits": deepcopy(entry.get("traits") or []),
            "form_assumed_at_minute": int(state.assumed_at_minute),
            "form_duration_hours": int(state.duration_hours),
            "form_source_actor_id": state.source_actor_id,
            "form_source_spell_ref": state.source_spell_ref,
            "form_ends_on_temp_hp": bool(state.ends_on_temp_hp),
            "form_sources": dict(merged.sources),
            "spellcasting_allowed": bool(limits["spellcasting"]),
            # merged 的装备在形态内**没有效果**：把 ref 投影出去，让 AC/攻击/
            # 熟练的消费者排除它们，而不是从一个已含加值的数里减。
            "merged_item_refs": merged_refs,
        }
        # 逐件过滤形态内不再穿戴的装备（merge 与 drop 均不可用）：混合模式下
        # 不能只看全局布尔，否则 merge/drop 的装备仍会残留在 equipment_refs 与
        # hands 中。
        inactive_set = set(inactive_refs)
        if not limits["equipment_effects"]:
            view["equipment_refs"] = []
            view["equipment_items"] = []
            view["hands"] = {"left": None, "right": None}
        elif inactive_set:
            view["equipment_refs"] = [
                ref for ref in (view.get("equipment_refs") or [])
                if str(ref) not in inactive_set
            ]
            view["equipment_items"] = [
                entry for entry in (view.get("equipment_items") or [])
                if str(entry.get("item_ref") or "") not in inactive_set
            ]
            raw_hands = view.get("hands")
            if isinstance(raw_hands, dict):
                view["hands"] = {
                    side: (
                        held if held is not None
                        and str(held).split("@", 1)[0] not in inactive_set
                        else None
                    )
                    for side, held in raw_hands.items()
                }
        if not limits["spellcasting"]:
            view["spell_refs"] = []
            view["class_spell_refs"] = []
            view["spell_grants"] = []
            view["free_cast_slots"] = []
            view["slots"] = {}
        view = merge_worn_speed_base(
            view,
            swim=merged.speeds.get("swim", 0),
            fly=merged.speeds.get("fly", 0),
        )
        return refresh_worn_after_shape(view, character, self.bundle)

    def _armor_class_parts_without(
        self, character: dict[str, Any], merged_refs: list[str],
    ) -> dict[str, int]:
        """AC 重算：只排除 merged 装备，其余输入与角色派生一致。

        无甲防御（武僧/野蛮人）的额外能力加值这里没有传：druid 没有它，而漏传
        只会**低估**自己的 AC，绝不会让形态凭空变强（取高时更保守）。
        """

        # 装备实例条目保留通用附魔层的 base_item_ref；旧的 item_refs 回退见
        # ``canonical_equipment_items``。
        equipped = [
            entry for entry in canonical_equipment_items(character)
            if str(entry.get("item_ref") or "") not in merged_refs
        ]
        proficiencies = character.get("proficiencies") or {}
        return derive_armor_class_parts(
            character.get("abilities") or {}, equipped, self.bundle,
            armor_category_refs=proficiencies.get("armor_category_refs") or [],
        )

    def _armor_class_without(
        self, character: dict[str, Any], merged_refs: list[str],
    ) -> int:
        return self._armor_class_parts_without(character, merged_refs)["total"]
