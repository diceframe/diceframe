"""探索态的角色状态事件：复活（revived）。

它原本内联在 `exploration/engine.py` 的 `_reduce_event` 里，是一段 17 行的
单事件分支。抽出来不是为了复用，而是为了让那个 orchestrator 不再继续长——
「活过来」的状态语义只有这一份，放在自己的模块里比放在分派表中间清楚。
"""

from __future__ import annotations

from typing import Any

from src.rulesets.events import EventBatchError

from ..combat.revive_penalty import apply_revive_penalty


def apply_character_state(snapshot: dict[str, Any], event: dict[str, Any]) -> None:
    """把「活过来」写进 canonical 角色：HP 至少 1，死亡类条件全清。

    上限钳制沿用既有语义：``max_hp`` 为 0 的卡（未投影完整）不钳制，否则会把
    一个本来就合法的 HP 压成 0，再触发一次「零血倒地」。
    """

    kind, raw_id = str(event["actor_id"]).split(":", 1)
    if kind != "player" or raw_id not in snapshot["characters"]:
        raise EventBatchError("revived actor must be an existing player")
    character = snapshot["characters"][raw_id]
    resources = character.setdefault("resources", {})
    maximum = int(resources.get("max_hp", 0) or 0)
    hp = max(1, int(event.get("hp", 1) or 1))
    if maximum > 0:
        hp = min(maximum, hp)
    resources["hp"] = hp
    conditions = character.setdefault("conditions", {})
    for condition in ("dead", "unconscious", "stable", "death_saves"):
        conditions.pop(condition, None)
    character.pop("revival_forbidden", None)
    apply_revive_penalty(character, event)


__all__ = ["apply_character_state"]
