"""Load-time checks for the character-level cantrip scaling keys (S0-SP-MB).

``target_count_by_level`` and ``cantrip_damage_scaling`` only make sense on a
0-level ``spell_attack`` (the shape table already locks the keys to that mode).
These checks are kept beside the shape table instead of in ``catalog.py`` so
the catalog stays under the size ratchet; the catalog owns the error type and
turns a returned message into ``CombatCatalogError``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

#: Canonical decimal level thresholds, 2 through 20. A regex instead of
#: ``str.isdigit`` so non-ASCII digits ("²") and huge digit strings are
#: refused as `CombatCatalogError`, not raised as a bare `ValueError`.
_LEVEL_THRESHOLD_RE = re.compile(r"(?:[2-9]|1[0-9]|20)")


def spell_scaling_error(
    effect: Mapping[str, Any], spell_id: str, spell_entries: Sequence[Mapping[str, Any]],
) -> str | None:
    """Return the refusal message for ``effect``'s scaling keys, or ``None``."""

    if "target_count_by_level" not in effect and "cantrip_damage_scaling" not in effect:
        return None
    spell_level = next(
        (
            int(item.get("level", 0) or 0) for item in spell_entries
            if str(item.get("id") or "") == spell_id
        ),
        0,
    )
    upcast_targets = effect.get("upcast_target_count")
    if "target_count_by_level" in effect:
        tiers = effect["target_count_by_level"]
        base_targets = effect.get("target_count", 1)
        # 戏法没有槽位，两套缩放不能叠；基线 target_count 必须真的低于
        # 第一档，否则最低一档永远轮不到。
        if (
            spell_level != 0
            or not isinstance(tiers, dict)
            or not tiers
            or upcast_targets is not None
            or bool(effect.get("upcast_target_bonus"))
            or isinstance(base_targets, bool)
            or not isinstance(base_targets, int)
            or base_targets < 1
        ):
            return f"combat spell target count by level is invalid: {spell_id}"
        parsed_tiers: list[tuple[int, int]] = []
        for threshold, count in tiers.items():
            if (
                not isinstance(threshold, str)
                or _LEVEL_THRESHOLD_RE.fullmatch(threshold) is None
                or isinstance(count, bool)
                or not isinstance(count, int)
                or not 1 <= count <= 10
            ):
                return f"combat spell target count by level is invalid: {spell_id}"
            parsed_tiers.append((int(threshold), count))
        parsed_tiers.sort()
        counts = [count for _threshold, count in parsed_tiers]
        if (
            any(
                counts[index] <= counts[index - 1]
                for index in range(1, len(counts))
            )
            or counts[0] <= base_targets
        ):
            return f"combat spell target count by level is invalid: {spell_id}"
    if "cantrip_damage_scaling" in effect and (
        not isinstance(effect["cantrip_damage_scaling"], bool)
        or spell_level != 0
    ):
        return f"combat spell cantrip damage scaling is invalid: {spell_id}"
    return None
