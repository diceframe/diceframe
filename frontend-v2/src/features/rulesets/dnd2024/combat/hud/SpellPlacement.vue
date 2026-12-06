<script setup lang="ts">
import { computed } from 'vue'
import { useLocale } from '@/composables/useLocale'
import { combatCopy } from '../combatCopy'
import type { GridPoint } from './battleView'

/**
 * "Pick where the area lands" row for a spell card (S0-GEO4 step 2), plus the
 * dry-run's answer (step 3).
 *
 * Only the row: the point itself is taken from the board (`pickCell` →
 * `useGridCombat.chooseOrigin`), and whether the entry exists at all is the
 * panel's call (`canPlace` needs a board, my turn and an un-turned shape). Kept
 * as a component so the combat panel stops growing: it is already at the size
 * ratchet.
 *
 * The summary names the creatures the server said would be hit. It shows no
 * damage or save numbers on purpose: a preview rolls seeded dice, so those
 * numbers are not what the real cast will roll (§7.1).
 */
const props = defineProps<{
  canPlace: boolean
  placing: boolean
  origin: GridPoint | null
  /** The click picks a facing, not a landing point (cone, line, face cube). */
  aimMode: boolean
  /** The spell could be placed, but the fight is one-dimensional (G4-6). */
  theater: boolean
  /** `subject: chosen` — the area still names its victims (Sleep). */
  needsChosen: boolean
  /**
   * Name of the creature the area will center on **without** a picked point
   * (G4-4's fallback), or `''` when that fallback does not apply (the server
   * says so with `area_anchor`, the card does not guess from the shape).
   */
  anchorName: string
  /** Display names of the creatures the dry-run named, in server order. */
  affectedNames: string[]
  /** A dry-run is in flight; don't say "nobody" while we don't know yet. */
  previewPending: boolean
  /** The placement would be rejected (range, off board); the server's words. */
  previewError: string
}>()
const emit = defineEmits<{ toggle: []; clear: [] }>()

const { locale } = useLocale()
const copy = computed(() => combatCopy(locale.value))
const affectedText = computed(() => props.affectedNames.join(copy.value.placeListSep))
const anchorText = computed(() => copy.value.placeAnchor.replace('{name}', props.anchorName))
// 没有落点也可能有一次施放可看：回落把区域放在第一个被选者身上时，预览同样
// 在问"会罩住谁"。判据与面板一致——有落点，或有锚点。
const hasCast = computed(() => Boolean(props.origin || props.anchorName))
</script>

<template>
  <div v-if="canPlace" class="place-row">
    <button
      type="button"
      class="place-toggle"
      :class="{ active: placing }"
      data-testid="combat-spell-place"
      @click="emit('toggle')"
    >
      {{ placing ? copy.cancel : (aimMode ? copy.placeAim : copy.placeSpell) }}
    </button>
    <template v-if="origin">
      <span class="place-origin" data-testid="combat-spell-origin">
        {{ aimMode ? copy.placeAimAt : copy.placeAt }} ({{ origin.x }}, {{ origin.y }})
      </span>
      <button
        type="button"
        class="place-toggle"
        data-testid="combat-spell-place-clear"
        @click="emit('clear')"
      >
        {{ copy.placeClear }}
      </button>
    </template>
  </div>
  <p v-if="placing" class="dock-hint" data-testid="combat-spell-place-hint">{{ aimMode ? copy.placeAimHint : copy.placeHint }}</p>
  <p v-else-if="theater" class="dock-hint" data-testid="combat-spell-place-theater">{{ copy.placeTheater }}</p>
  <p v-else-if="anchorName" class="dock-hint" data-testid="combat-spell-anchor">{{ anchorText }}</p>
  <p v-else-if="origin && needsChosen" class="dock-hint">{{ copy.placeNeedsChosen }}</p>
  <template v-if="hasCast && !placing">
    <p v-if="previewError" class="dock-hint place-warn" data-testid="combat-spell-preview-error">
      {{ previewError }}
    </p>
    <template v-else-if="affectedNames.length">
      <p class="place-summary" data-testid="combat-spell-preview">
        {{ copy.placePreview }}：{{ affectedText }}
      </p>
      <p class="dock-hint" data-testid="combat-spell-preview-note">{{ copy.placePreviewNote }}</p>
    </template>
    <p
      v-else-if="!previewPending"
      class="dock-hint"
      data-testid="combat-spell-preview-none"
    >{{ copy.placePreviewNone }}</p>
  </template>
</template>

<style scoped>
/* 一行：进入落点、读回落点、清除落点。棋盘上的点击是唯一的设点方式。 */
.place-row {
  grid-column: 1 / -1;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.place-toggle {
  min-height: 30px;
  padding: 0 10px;
  border: 1px solid #4a5560;
  border-radius: 8px;
  background: rgb(15 24 35 / 90%);
  color: #c9d6de;
  font-size: 12px;
  cursor: pointer;
}
.place-toggle:hover { border-color: #e4b75e; color: #ffe5a8; }
.place-toggle.active { border-color: #e4b75e; background: rgb(60 44 16 / 70%); color: #ffe5a8; }
.place-origin { color: #e4b75e; font-size: 12px; font-variant-numeric: tabular-nums; }
.place-summary { grid-column: 1 / -1; margin: 0; color: #ffe5a8; font-size: 12px; line-height: 1.5; }
.place-warn { color: #ff9a8a; }
.dock-hint { grid-column: 1 / -1; margin: 0; color: #8fa0ac; font-size: 12px; line-height: 1.5; }
</style>
