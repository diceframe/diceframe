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
    "frontend-v2/src/features/lorebook/LorebookView.vue": 1778,
    "frontend-v2/src/features/rulesets/dnd2024/combat/Dnd2024CombatPanel.vue": 1770,
    "src/engine/economy.py": 1639,
    # Recorded at its current size when the window-owner dice routing landed
    # (+3 lines: the routing call and its comment, next to the dice-entropy
    # refactor). Zero headroom left on purpose: the next change here pays with
    # an extraction, not with another drift.
    "src/rulesets/dnd2024/combat/check_windows.py": 1956,
    # Crossed 1500 with the S0-GEO4 AI placement rung (targeting.py was extracted
    # out of it first, and the remaining growth is the ladder hook). Extraction of
    # the automatic ladder into its own module is tracked: the next feature that
    # needs room here pays with that extraction, not with the 100-line drift.
    # Left at 1608 by S0-SP10 on purpose: the state-granted verb projection was
    # pulled out into granted_actions.py instead of growing this file, and the
    # 7-line call site still fits under the slack. (The file was already 1669
    # before that slice -- 61 lines of the drift this comment forbids; re-recording
    # it as 1676 would have bought a fresh 100.)
    "src/rulesets/dnd2024/combat/availability.py": 1608,
    "src/rulesets/dnd2024/combat/resolution.py": 1862,
    # Crossed 1500 when the dnd2024 area/spell batch and the dice-entropy
    # refactor merged together (#1053 + #1059, each under the slack on its
    # own); extraction is tracked.
    "src/rulesets/dnd2024/combat/engine.py": 1506,
    # Split into validation_multiattack.py: the stat-block Multiattack /
    # save-action grammar no longer lives in the generic intent validator.
    "src/rulesets/dnd2024/combat/validation.py": 1619,
    "src/rulesets/dnd2024/features/resolver.py": 1958,
    # Crossed 1500 when the feat chain (#902 + #922) merged; extraction is tracked.
    "src/rulesets/dnd2024/progression/advancement.py": 1577,
    "src/rulesets/dnd2024/runtime.py": 2070,
    # Decomposed __init__ into domain assembly modules (API-01/API-02);
    # further extraction is tracked, the entry may not grow past this.
    "src/webui/api.py": 3538,
    # Grown past 1500 by #937 (feat kind and pool); the druid migration adds ~110.
    "src/rulesets/dnd2024/features/models.py": 1617,
    "src/rulesets/dnd2024/combat/spell_resolution.py": 1508,
    "src/webui/services/characters.py": 1961,
    # DiceFrame Worlds (/town) phase 1: the independent runtime UI landed as
    # large single-purpose modules (store / wizard / HUD / copy). Extraction is
    # tracked; these entries may not grow further.
    "frontend-v2/src/features/town/store.ts": 2545,
    "frontend-v2/src/features/town/copy.ts": 3302,
    "frontend-v2/src/features/town/components/TownHud.vue": 2749,
    "frontend-v2/src/features/town/components/NewTownWizardModal.vue": 3177,
}
