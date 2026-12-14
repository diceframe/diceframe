<script setup lang="ts">
import { computed } from 'vue'
import type { RulesetGridBoard } from '@/api/types'

const props = defineProps<{ board: RulesetGridBoard; cellSize: number }>()

/**
 * The map's own difficult ground, drawn under everything else.
 *
 * Display only: the price of crossing a bog is settled by the engine, and this
 * list is the server's board projection, never a client guess. What drawing it
 * buys is a player who can see the swamp before stepping into it — unmarked,
 * those cells look like lawn and the extra five feet per step reads as a bug.
 *
 * It is a component of its own because `GridBoard` sits at the size hotspot
 * line: a layer added there would have to pay for itself with an extraction
 * anyway, and terrain is the first thing that will grow (water, deep water).
 */
const cells = computed(() => (props.board.terrain?.difficult || []).map(
  ([x, y]) => ({ x, y, key: `${x},${y}` }),
))
</script>

<template>
  <g v-if="cells.length" class="grid-terrain" pointer-events="none">
    <rect
      v-for="cell in cells"
      :key="`bog-${cell.key}`"
      class="grid-cell-difficult"
      :x="cell.x * cellSize + 2"
      :y="cell.y * cellSize + 2"
      :width="cellSize - 4"
      :height="cellSize - 4"
      rx="5"
    />
  </g>
</template>

<style scoped>
.grid-cell-difficult {
  fill: rgb(96 74 42 / 42%);
  stroke: rgb(158 124 70 / 55%);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
</style>
