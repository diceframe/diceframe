"""S0-MM3d / S0-MM11A：敌人特质行的契约。

闭集 id、每个 id 只许自己的参数；S0-MM11A 起还允许携带印刷名与原文，并要求
`settles` 与 `PASSIVE_TRAITS` 一致——两处各写一遍必然漂移，所以用校验铐住。
"""

from __future__ import annotations

from typing import Any

from .primitives import (
    LEGENDARY_RESISTANCE_DEFAULT_PER_DAY,
    PASSIVE_TRAITS,
    TRAIT_IDS,
    TRAIT_PARAMS,
    CombatIntentError,
    validate_statblock_text,
)


def validate_trait_rows(raw: Any, label: str) -> None:
    """S0-MM3d: closed trait ids, each with only its own parameters."""

    if raw is None:
        return
    if not isinstance(raw, list) or not 0 <= len(raw) <= 20:
        raise CombatIntentError(f"{label} traits must list 0 to 20 entries")
    seen: set[str] = set()
    for row in raw:
        if not isinstance(row, dict):
            raise CombatIntentError(f"{label} trait must be an object")
        # S0-MM11A：特质行可以带印刷名与原文——它们是事实，不是判定。
        # `settles` 只允许出现在被动特质上，且必须与闭集一致：两处各写一遍
        # 必然漂移，所以用校验把它们铐住。
        if set(row) - {"id", "params", "name", "text", "settles"}:
            raise CombatIntentError(f"{label} trait has unknown field(s)")
        trait_id = str(row.get("id") or "")
        if trait_id not in TRAIT_IDS:
            raise CombatIntentError(f"{label} trait id is not supported: {trait_id!r}")
        settles = row.get("settles")
        if settles is not None and not isinstance(settles, bool):
            raise CombatIntentError(f"{label} trait settles must be a boolean")
        # 被动特质**必须**显式写 false：漏写会让"只声明不结算"变成隐含行为，
        # 读者无从分辨它是忘了写还是会生效。
        if trait_id in PASSIVE_TRAITS:
            if settles is not False:
                raise CombatIntentError(
                    f"{label} passive trait {trait_id} must declare settles: false"
                )
        elif settles is not None:
            raise CombatIntentError(
                f"{label} trait {trait_id} settles disagrees with the closed set"
            )
        for field in ("name", "text"):
            if field in row:
                validate_statblock_text(row[field], f"{label} trait {field}")
        if trait_id in seen:
            raise CombatIntentError(f"{label} repeats trait {trait_id}")
        seen.add(trait_id)
        params = row.get("params")
        if params is not None and not isinstance(params, dict):
            raise CombatIntentError(f"{label} trait {trait_id} params must be an object")
        params = params if isinstance(params, dict) else {}
        extra = set(params) - TRAIT_PARAMS[trait_id]
        if extra:
            raise CombatIntentError(
                f"{label} trait {trait_id} has unknown parameter(s): "
                f"{', '.join(sorted(extra))}"
            )
        if trait_id == "hold_breath" and "minutes" in params:
            minutes = params.get("minutes")
            # 憋气时长是分钟内可读的事实：一天以内，且不能是 bool（True 是 int）。
            if (
                isinstance(minutes, bool) or not isinstance(minutes, int)
                or not 1 <= minutes <= 1440
            ):
                raise CombatIntentError(f"{label} hold breath minutes is invalid")
        if trait_id == "legendary_resistance":
            per_day = params.get("per_day", LEGENDARY_RESISTANCE_DEFAULT_PER_DAY)
            if isinstance(per_day, bool) or not isinstance(per_day, int) or not 1 <= per_day <= 6:
                raise CombatIntentError(
                    f"{label} legendary resistance per_day is invalid"
                )
            lair = params.get("lair_per_day")
            if lair is not None and (
                isinstance(lair, bool) or not isinstance(lair, int)
                or not per_day <= lair <= 6
            ):
                raise CombatIntentError(
                    f"{label} legendary resistance lair_per_day is invalid"
                )


