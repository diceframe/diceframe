<script setup lang="ts">
import { computed } from 'vue'
import BoardCellLayer from './BoardCellLayer.vue'
import type { GridCell } from './battleView'

/**
 * Teleport picker + read-only marks (S0-MV S3-FE). The panel narrows the
 * selections against the current server row; this only lays out the
 * full-board click layer and the chosen destination/companion cells.
 */
const props = defineProps<{
  cellSize: number
  cols: number
  rows: number
  cells: {
    caster?: GridCell | null
    companions?: Array<{ actorId: string; cell: GridCell | null }>
  } | null
}>()

const emit = defineEmits<{
  pick: [cell: GridCell, atIntersection: boolean]
}>()

const marks = computed(() => {
  const out: Array<{ key: string; cell: GridCell }> = []
  if (props.cells?.caster) out.push({ key: 'caster', cell: props.cells.caster })
  for (const item of props.cells?.companions || []) {
    if (item.cell) out.push({ key: item.actorId, cell: item.cell })
  }
  return out
})
</script>

<template>
  <template v-if="cells">
    <BoardCellLayer
      kind="teleport"
      :cell-size="cellSize"
      :cols="cols"
      :rows="rows"
      @pick="(cell, atIntersection) => emit('pick', cell, atIntersection)"
    />
    <g v-if="marks.length" class="grid-teleport-marks" pointer-events="none">
      <rect
        v-for="mark in marks"
        :key="`teleport-mark-${mark.key}`"
        class="grid-teleport-mark"
        :class="{ caster: mark.key === 'caster' }"
        :data-teleport-cell="mark.key"
        :x="mark.cell.x * cellSize + 3"
        :y="mark.cell.y * cellSize + 3"
        :width="cellSize - 6"
        :height="cellSize - 6"
        rx="6"
      />
    </g>
  </template>
</template>

<style scoped>
.grid-teleport-mark {
  fill: rgb(143 208 255 / 16%);
  stroke: #8fd0ff;
  stroke-width: 2;
  stroke-dasharray: 6 4;
  pointer-events: none;
}
.grid-teleport-mark.caster {
  fill: rgb(228 183 94 / 18%);
  stroke: #e4b75e;
}
</style>
