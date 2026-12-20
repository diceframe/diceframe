<script setup lang="ts">
import { computed } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import { gridCellKey, type GridCell, type PlacementState } from './battleView'

type LayerKind = 'move' | 'place' | 'range' | 'teleport'

const props = defineProps<{
  kind: LayerKind
  cellSize: number
  cols: number
  rows: number
  keys?: Iterable<string> | null
  selected?: GridCell | null
  interactive?: boolean
  placement?: PlacementState | null
  allowed?: Set<string> | null
}>()

const emit = defineEmits<{
  select: [cell: GridCell]
  pick: [cell: GridCell, atIntersection: boolean]
  hover: [cell: GridCell | null]
}>()

const { t } = useAppLocale()

interface LayerCell {
  key: string
  x: number
  y: number
}

const keyCells = computed<LayerCell[]>(() => {
  const cells: LayerCell[] = []
  for (const raw of props.keys ?? []) {
    const key = String(raw)
    const [x, y] = key.split(',').map(Number)
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue
    cells.push({ key, x: x!, y: y! })
  }
  return cells
})

const boardCells = computed<LayerCell[]>(() => {
  const cells: LayerCell[] = []
  for (let y = 0; y < props.rows; y += 1) {
    for (let x = 0; x < props.cols; x += 1) {
      cells.push({ key: gridCellKey(x, y), x, y })
    }
  }
  return cells
})

const placementCells = computed<LayerCell[]>(() => (props.placement?.armed ? boardCells.value : []))

const areaCircle = computed(() => {
  const overlay = props.placement?.overlay
  return overlay?.kind === 'circle' ? overlay : null
})
const areaRect = computed(() => {
  const overlay = props.placement?.overlay
  return overlay?.kind === 'rect' ? overlay : null
})
const areaPolygon = computed(() => {
  const overlay = props.placement?.overlay
  if (overlay?.kind !== 'polygon') return null
  return overlay.points.map(point => `${point.x * props.cellSize},${point.y * props.cellSize}`).join(' ')
})
const originMark = computed(() => {
  const point = props.placement?.origin
  return point ? { x: point.x * props.cellSize, y: point.y * props.cellSize } : null
})

function cellLabel(cell: LayerCell): string {
  return t('combatGridCellCoord', { x: cell.x, y: cell.y })
}

function isDisabled(key: string): boolean {
  return props.allowed != null && !props.allowed.has(key)
}

function onMoveSelect(cell: LayerCell): void {
  if (!props.interactive) return
  emit('select', { x: cell.x, y: cell.y })
}

function onPlacePick(event: MouseEvent | KeyboardEvent, cell: LayerCell): void {
  if (isDisabled(cell.key)) return
  emit('pick', { x: cell.x, y: cell.y }, event.shiftKey)
}
</script>

<template>
  <g v-if="kind === 'move'" class="grid-cell-layer-move">
    <rect
      v-for="cell in keyCells"
      :key="`reach-${cell.key}`"
      class="grid-cell-reachable"
      :class="{ selected: Boolean(selected && selected.x === cell.x && selected.y === cell.y) }"
      :x="cell.x * cellSize + 2"
      :y="cell.y * cellSize + 2"
      :width="cellSize - 4"
      :height="cellSize - 4"
      rx="5"
      :data-cell="cell.key"
      :role="interactive ? 'button' : undefined"
      :tabindex="interactive ? 0 : undefined"
      :aria-label="cellLabel(cell)"
      @click="onMoveSelect(cell)"
      @keydown.enter="onMoveSelect(cell)"
      @pointerenter="emit('hover', { x: cell.x, y: cell.y })"
      @pointerleave="emit('hover', null)"
    />
    <rect
      v-if="selected"
      class="grid-cell-selected"
      :x="selected.x * cellSize + 1.5"
      :y="selected.y * cellSize + 1.5"
      :width="cellSize - 3"
      :height="cellSize - 3"
      rx="6"
    />
  </g>

  <g v-else-if="kind === 'range'" class="grid-cell-layer-range" pointer-events="none">
    <rect
      v-for="cell in keyCells"
      :key="`range-${cell.key}`"
      class="grid-range-cell"
      :data-range-cell="cell.key"
      :x="cell.x * cellSize + 2"
      :y="cell.y * cellSize + 2"
      :width="cellSize - 4"
      :height="cellSize - 4"
      rx="5"
      pointer-events="none"
    />
  </g>

  <g v-else-if="kind === 'teleport'" class="grid-cell-layer-teleport">
    <rect
      v-for="cell in boardCells"
      :key="`teleport-${cell.key}`"
      class="grid-teleport-pick"
      :data-teleport-pick-cell="cell.key"
      :x="cell.x * cellSize"
      :y="cell.y * cellSize"
      :width="cellSize"
      :height="cellSize"
      role="button"
      tabindex="0"
      :aria-label="cellLabel(cell)"
      @click="onPlacePick($event, cell)"
      @keydown.enter="onPlacePick($event, cell)"
    />
  </g>

  <g v-else-if="kind === 'place' && placement" class="grid-placement" data-testid="grid-placement-layer">
    <rect
      v-for="cell in placementCells"
      :key="`place-${cell.key}`"
      class="grid-placement-cell"
      :class="{ 'grid-placement-cell-disabled': isDisabled(cell.key) }"
      :x="cell.x * cellSize"
      :y="cell.y * cellSize"
      :width="cellSize"
      :height="cellSize"
      :data-place-cell="cell.key"
      :aria-label="cellLabel(cell)"
      :role="isDisabled(cell.key) ? undefined : 'button'"
      :tabindex="isDisabled(cell.key) ? undefined : 0"
      @click="onPlacePick($event, cell)"
      @keydown.enter="onPlacePick($event, cell)"
    />
    <g class="grid-placement-area" pointer-events="none">
      <circle
        v-if="areaCircle"
        :cx="areaCircle.cx * cellSize"
        :cy="areaCircle.cy * cellSize"
        :r="areaCircle.r * cellSize"
      />
      <rect
        v-else-if="areaRect"
        :x="areaRect.x * cellSize"
        :y="areaRect.y * cellSize"
        :width="areaRect.w * cellSize"
        :height="areaRect.h * cellSize"
      />
      <polygon v-else-if="areaPolygon" :points="areaPolygon" />
    </g>
    <g v-if="originMark" class="grid-placement-origin" pointer-events="none">
      <circle :cx="originMark.x" :cy="originMark.y" r="5" />
      <path
        :d="`M${originMark.x - 9} ${originMark.y}H${originMark.x + 9}`
          + ` M${originMark.x} ${originMark.y - 9}V${originMark.y + 9}`"
      />
    </g>
  </g>
</template>

<style scoped>
.grid-cell-reachable {
  fill: rgb(228 183 94 / 18%);
  stroke: rgb(240 216 160 / 45%);
  stroke-width: 1;
  cursor: pointer;
  transition: fill 0.14s ease, stroke 0.14s ease;
}
.grid-cell-reachable:hover {
  fill: rgb(228 183 94 / 36%);
  stroke: rgb(245 222 168 / 85%);
}
.grid-cell-reachable.selected {
  fill: rgb(228 183 94 / 46%);
  stroke: #f5d896;
}
.grid-cell-selected {
  fill: none;
  stroke: #f5d896;
  stroke-width: 2.2;
  pointer-events: none;
}
.grid-range-cell {
  fill: rgb(143 208 255 / 18%);
  stroke: rgb(143 208 255 / 52%);
  stroke-width: 1;
  pointer-events: none;
}
.grid-teleport-pick {
  fill: transparent;
  cursor: crosshair;
}
.grid-teleport-pick:hover {
  fill: rgb(143 208 255 / 10%);
}
.grid-placement-cell {
  fill: transparent;
  cursor: crosshair;
}
.grid-placement-cell:not(.grid-placement-cell-disabled):hover {
  fill: rgb(228 183 94 / 16%);
}
.grid-placement-cell-disabled {
  fill: rgb(110 120 130 / 12%);
  cursor: not-allowed;
}
.grid-placement-area circle,
.grid-placement-area rect,
.grid-placement-area polygon {
  fill: rgb(238 142 52 / 20%);
  stroke: #f0b45e;
  stroke-width: 2;
  stroke-dasharray: 7 5;
}
.grid-placement-origin circle {
  fill: #f5d896;
  stroke: #201406;
  stroke-width: 2;
}
.grid-placement-origin path {
  stroke: #f5d896;
  stroke-width: 1.6;
  stroke-linecap: round;
}
</style>
