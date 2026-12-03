"""S0-MM9B：敌人 ``form_change`` 动作的契约校验。

抽成独立模块，理由与 ``validation_multiattack`` 相同：``validation.py`` 站在体积
棘轮上（1500 行 + 100 缓冲），而形态的校验只依赖尺寸闭集与速度种类，不需要
stat block 的其它字段。
"""

from __future__ import annotations

import re
from typing import Any

from .primitives import ACTION_COSTS, SIZE_CODES, CombatIntentError, validate_statblock_text

#: 速度种类。形态可以覆盖其中任意几项，没写的继承 stat block。
SPEED_KINDS = ("walk", "fly", "swim", "climb", "burrow")


def validate_form_change(action: dict[str, Any], label: str) -> None:
    """一个"变形"动作，列的是它能变成的样子。

    SRD 里 7/8 只的写法是 "other than its size, its game statistics are the
    same"，所以形态只带 ``size``（必填）与 ``speeds``（可选的覆盖）。
    """

    allowed = {"id", "name", "kind", "description", "forms", "cost"}
    for field in ("name", "description"):
        if field in action:
            validate_statblock_text(action[field], f"{label} {field}")
    if set(action) - allowed:
        raise CombatIntentError(f"{label} form change has unknown field(s)")
    cost = action.get("cost")
    if cost is not None and cost not in ACTION_COSTS:
        raise CombatIntentError(f"{label} form change cost is invalid")
    forms = action.get("forms")
    if not isinstance(forms, list) or not 2 <= len(forms) <= 3:
        raise CombatIntentError(f"{label} form change must list 2 to 3 forms")
    seen: set[str] = set()
    for form in forms:
        if not isinstance(form, dict) or set(form) - {"id", "size", "speeds"}:
            raise CombatIntentError(f"{label} form entry is invalid")
        form_id = str(form.get("id") or "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", form_id) or form_id in seen:
            raise CombatIntentError(f"{label} form id is invalid or duplicated")
        seen.add(form_id)
        if str(form.get("size") or "") not in SIZE_CODES:
            raise CombatIntentError(f"{label} form size is invalid")
        speeds = form.get("speeds")
        if speeds is not None:
            if not isinstance(speeds, dict) or set(speeds) - set(SPEED_KINDS):
                raise CombatIntentError(f"{label} form speeds are invalid")
            for kind, feet in speeds.items():
                if isinstance(feet, bool) or not isinstance(feet, int) or not 0 <= feet <= 1000:
                    raise CombatIntentError(f"{label} form speed {kind} is invalid")
