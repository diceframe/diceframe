<script setup lang="ts">
import { computed } from 'vue'
import type { RulesetGridBoard } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  board: RulesetGridBoard
  cellSize: number
}>()

const cellsOf = (raw?: Array<[number, number]>) => (raw || []).map(
  ([x, y]) => ({ x, y, key: `${x},${y}` }),
)

const fog = computed(() => cellsOf(props.board.terrain?.obscured?.heavily))
const bog = computed(() => cellsOf(props.board.terrain?.difficult))
const pond = computed(() => cellsOf(props.board.terrain?.deep_water))
</script>

<template>
  <g v-if="fog.length || bog.length || pond.length" class="grid-terrain" pointer-events="none">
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
.grid-cell-obscured {
  fill: rgb(176 192 208 / 30%);
  stroke: rgb(120 140 160 / 38%);
  stroke-width: 1;
}
.grid-cell-deep-water {
  fill: rgb(58 118 158 / 46%);
  stroke: rgb(96 164 204 / 62%);
  stroke-width: 1;
}
.grid-cell-difficult {
  fill: rgb(96 74 42 / 42%);
  stroke: rgb(158 124 70 / 58%);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
</style>
