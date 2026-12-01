"""Size ratchet for active-logic source files that are already hotspots.

ENGINEERING_RULES §21.5.1 treats more than 1500 lines in an active-logic file
as a review signal, not as a failure, and files inside the ordinary range are
not tracked here at all.  This baseline only keeps the known hotspots from
getting worse while they are being split.

Each entry records the file's current line count.  A hotspot may drift by at
most 100 lines around it: growing further has to be paid for with an
extraction, and a split that removes more has to lower the entry in the same
change.  That is how the baseline ratchets down.
"""

from __future__ import annotations

#: One entry per hotspot, ``path -> line count``.
SIZE_BASELINE: dict[str, int] = {
    "frontend-v2/src/features/admin/SettingsView.vue": 2308,
    "frontend-v2/src/features/creator/CreatorAssistantPanel.vue": 1740,
    "frontend-v2/src/features/lorebook/LorebookView.vue": 1778,
    "frontend-v2/src/features/play/PlayView.vue": 2124,
    "frontend-v2/src/features/rulesets/dnd2024/combat/Dnd2024CombatPanel.vue": 1889,
    "src/engine/economy.py": 1639,
    "src/rulesets/dnd2024/combat/check_windows.py": 1854,
    "src/rulesets/dnd2024/combat/resolution.py": 1862,
    # Split into validation_multiattack.py: the stat-block Multiattack /
    # save-action grammar no longer lives in the generic intent validator.
    "src/rulesets/dnd2024/combat/validation.py": 1619,
    "src/rulesets/dnd2024/features/resolver.py": 1958,
    # Crossed 1500 when the feat chain (#902 + #922) merged; extraction is tracked.
    "src/rulesets/dnd2024/progression/advancement.py": 1577,
    "src/rulesets/dnd2024/runtime.py": 2070,
    # Grown by the 2026-11-30 merge batch (creator, MCP, GM tools, checks);
    # extraction is tracked, the entry may not grow past this.
    "src/webui/api.py": 4265,
    # Grown past 1500 by #937 (feat kind and pool); the druid migration adds ~110.
    "src/rulesets/dnd2024/features/models.py": 1617,
    "src/rulesets/dnd2024/combat/spell_resolution.py": 1508,
    "src/webui/services/characters.py": 1961,
}
