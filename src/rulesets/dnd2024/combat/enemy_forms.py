"""S0-MM9B：敌人的形态切换。

SRD 的 ``Shape-Shift`` 与 Wild Shape 是**同一个概念的两种所有者**：

- Wild Shape 挂在角色上（``character["forms"]["active"]``），因为角色对象跨遭遇
  存在、变形持续等级/2 小时、还有一张"已知形态"表；
- 敌人没有持久对象，它唯一的容器是 ``combat["enemies"][id]``。``combat.started``
  会整份重建，所以形态跟着这一场战斗生灭；``combat.ended`` 并不清 ``enemies``，
  因此边界是"下一次 combat.start"，不是"战斗结束"。

实现形状两者一致：都是 actor 状态里放一份 form payload，差别只在容器。这段注释
留着是为了防止下一个人照抄 Wild Shape 的落点，把敌人形态写成角色级状态。

7/8 只怪的原文明说 "other than its size, its game statistics are the same"，
所以形态只带尺寸（必填）与速度覆盖（可选）。
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from .primitives import CombatIntentError


class CombatEnemyFormMixin:
    if TYPE_CHECKING:  # pragma: no cover - typing only
        _actor_view: Any
        _declared_action: Any
        _spend_action_resource: Any

    def _form_change_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """One Shape-Shift: charge the pool, then say what the creature is now."""

        actor_id = str(intent["actor_id"])
        actor = self._actor_view(instance, combat, actor_id)
        action = self._declared_action(actor, intent)
        if action is None:  # pragma: no cover - validation guards this
            raise CombatIntentError("form profile is not available to the actor")
        action_id = str(action.get("id") or "")
        form_id = intent.get("form_id")
        events: list[dict[str, Any]] = [
            {
                "type": "dnd2024.action.spent", "actor_id": actor_id,
                "resource": self._spend_action_resource(
                    combat, str(action.get("cost") or "action"),
                ), "amount": 1,
            },
            {
                "type": "dnd2024.action.used", "actor_id": actor_id,
                "action_id": action_id,
                "usage_limits": deepcopy(action.get("usage_limits")),
            },
        ]
        payload = None
        if form_id is not None:
            form = next(
                (
                    row for row in action.get("forms") or []
                    if isinstance(row, dict) and str(row.get("id") or "") == form_id
                ),
                None,
            )
            if form is None:  # pragma: no cover - validation guards this
                raise CombatIntentError("form id is not declared by this action")
            payload = {
                "form_id": str(form["id"]),
                "size": str(form["size"]),
                **({"speeds": dict(form["speeds"])} if form.get("speeds") else {}),
            }
        events.append({
            "type": "dnd2024.form.changed", "actor_id": actor_id,
            "action_id": action_id, "form": payload,
        })
        return events
