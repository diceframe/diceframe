<script setup lang="ts">
import { computed } from 'vue'
import type { RulesetGridBoard } from '@/api/types'

const props = defineProps<{ board: RulesetGridBoard; cellSize: number }>()

/**
 * The ground the map itself marks, drawn under everything else.
 *
 * Display only: the price of crossing a bog is settled by the engine, and this
 * list is the server's board projection, never a client guess. What drawing it
 * buys is a player who can see the swamp before stepping into it — unmarked,
 * those cells look like lawn and the extra five feet per step reads as a bug.
 *
 * Heavy obscurement is drawn for the opposite reason: nothing about the board
 * changes when you stand in fog, and a player who cannot see the fog behind a
 * token has no way to guess why the archer suddenly has disadvantage. Light
 * obscurement is deliberately not drawn — it costs one disadvantage on sight
 * Perception and would put a tint over half the outdoor maps, teaching players
 * to ignore the tint that matters.
 *
 * It is a component of its own because `GridBoard` sits at the size hotspot
 * line: a layer added there would have to pay for itself with an extraction
 * anyway, and terrain is the first thing that will grow (deep water, lights).
 */
const cellsOf = (raw?: Array<[number, number]>) => (raw || []).map(
  ([x, y]) => ({ x, y, key: `${x},${y}` }),
)

const fog = computed(() => cellsOf(props.board.terrain?.obscured?.heavily))
const bog = computed(() => cellsOf(props.board.terrain?.difficult))
const pond = computed(() => cellsOf(props.board.terrain?.deep_water))
</script>

<template>
  <g
    v-if="fog.length || bog.length || pond.length"
    class="grid-terrain"
    pointer-events="none"
  >
    <!-- Drawn first so it sits under the bog and the fog: water is ground, and
         a cell can be both wet and overgrown. -->
    <rect
      v-for="cell in pond"
      :key="`pond-${cell.key}`"
      class="grid-cell-deep-water"
      :x="cell.x * cellSize + 1"
      :y="cell.y * cellSize + 1"
      :width="cellSize - 2"
      :height="cellSize - 2"
      rx="3"
    />
    <rect
      v-for="cell in fog"
      :key="`fog-${cell.key}`"
      class="grid-cell-obscured"
      :x="cell.x * cellSize + 1"
      :y="cell.y * cellSize + 1"
      :width="cellSize - 2"
      :height="cellSize - 2"
      rx="4"
    />
    <rect
      v-for="cell in bog"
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
/* Cold and flat: fog is something you look *through*, so it must not read as
   an object standing on the ground the way the warm bog outline does. */
.grid-cell-obscured {
  fill: rgb(176 192 208 / 30%);
  stroke: rgb(120 140 160 / 35%);
  stroke-width: 1;
}

/* Deep water is the one mark that costs nothing to some movers: a swimmer
   crosses it at full speed. It is drawn anyway, because a walker who cannot see
   the pond pays double for a step that looked like lawn -- the same reason the
   bog is drawn, with the price decided by the server either way. */
.grid-cell-deep-water {
  fill: rgb(58 118 158 / 46%);
  stroke: rgb(96 164 204 / 60%);
  stroke-width: 1;
}

.grid-cell-difficult {
  fill: rgb(96 74 42 / 42%);
  stroke: rgb(158 124 70 / 55%);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
</style>
