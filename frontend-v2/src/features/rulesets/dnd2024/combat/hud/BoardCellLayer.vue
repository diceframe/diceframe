<script setup lang="ts">
import { computed } from 'vue'
import { useLocale } from '@/composables/useLocale'
import { gridCellKey, type GridCell, type PlacementState } from './battleView'

/**
 * The board's cell overlays, one layer component (S0-GEO14 D4).
 *
 * `move` draws the server's reachable cells and the selected destination;
 * `place` enumerates the whole board while the area picker is armed and draws
 * the template; `range` lights the cells the selected action can reach (the
 * server's `range_scope`). Keeping them one component is what lets the third
 * overlay exist without growing `GridBoard.vue` past its size hotspot.
 */
type LayerKind = 'move' | 'place' | 'range' | 'teleport'

const props = defineProps<{
  kind: LayerKind
  cellSize: number
  cols: number
  rows: number
  /** move / range: the cell keys to draw. `place` enumerates the board itself. */
  keys?: Iterable<string> | null
  /** move: the selected destination outline. */
  selected?: GridCell | null
  /** move: whether the cells are clickable (`GridBoard.canMove`). */
  interactive?: boolean
  /** place: armed flag, chosen origin and template overlay. */
  placement?: PlacementState | null
  /** place: cells outside the set are disabled (grey, inert). */
  allowed?: Set<string> | null
}>()
const emit = defineEmits<{
  select: [cell: GridCell]
  pick: [cell: GridCell, atIntersection: boolean]
  hover: [cell: GridCell | null]
}>()

const { t } = useLocale()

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

// Every cell is a target while the area picker is armed: a fireball may land
// on empty floor. Cells carry `data-place-cell` rather than `data-cell` so the
// move picker and this one can never be confused for each other.
const boardCells = computed<LayerCell[]>(() => {
  const cells: LayerCell[] = []
  for (let y = 0; y < props.rows; y += 1) {
    for (let x = 0; x < props.cols; x += 1) {
      cells.push({ key: gridCellKey(x, y), x, y })
    }
  }
  return cells
})
const placementCells = computed<LayerCell[]>(() => (
  props.placement?.armed ? boardCells.value : []
))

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
  return t('dndGridCell', { x: cell.x, y: cell.y })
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
  // Shift asks for the grid intersection (`.0`); plain click the cell centre
  // (`.5`). Which is a placement rule, so the hook applies the offset.
  emit('pick', { x: cell.x, y: cell.y }, event.shiftKey)
}
</script>

<template>
  <g v-if="kind === 'move'" class="grid-cell-layer grid-cell-layer-move">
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

  <g
    v-else-if="kind === 'range'"
    class="grid-cell-layer grid-cell-layer-range"
    pointer-events="none"
  >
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

  <g v-else-if="kind === 'teleport'" class="grid-cell-layer grid-cell-layer-teleport">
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

  <g
    v-else-if="kind === 'place' && placement"
    class="grid-placement"
    data-testid="grid-placement-layer"
  >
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
  fill: rgba(228, 183, 94, .18);
  stroke: rgba(240, 216, 160, .44);
  stroke-width: 1;
  cursor: pointer;
  transition: fill .14s ease, stroke .14s ease;
}
.grid-cell-reachable:hover {
  fill: rgba(228, 183, 94, .36);
  stroke: rgba(245, 222, 168, .85);
}
.grid-cell-reachable.selected {
  fill: rgba(228, 183, 94, .46);
  stroke: #f5d896;
}
.grid-cell-selected {
  fill: none;
  stroke: #f5d896;
  stroke-width: 2.2;
  pointer-events: none;
}

/* Range preview (S0-GEO14): cells the selected action can reach. Drawn under
   the tokens and inert so the click still lands on the placement layer below. */
.grid-range-cell {
  fill: rgba(143, 208, 255, .18);
  stroke: rgba(143, 208, 255, .52);
  stroke-width: 1;
  pointer-events: none;
}

/* Area placement (S0-GEO4 step 2): the tile under the pointer is where the
   template would sit, so the whole board is a target while the picker is armed. */
.grid-placement-cell {
  fill: transparent;
  cursor: crosshair;
}
.grid-placement-cell:not(.grid-placement-cell-disabled):hover {
  fill: rgba(228, 183, 94, .16);
}
.grid-placement-cell-disabled {
  fill: rgba(110, 120, 130, .1);
  cursor: not-allowed;
}
/* 三种覆盖形状共用一套样式：漏掉 polygon 时它按 SVG 默认渲染成不透明纯黑，
   并且压在棋子上面（会转的区域——锥、线、贴面立方——画的就是 polygon）。 */
.grid-placement-area circle,
.grid-placement-area rect,
.grid-placement-area polygon {
  fill: rgba(238, 142, 52, .2);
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

/* Teleport picker (S0-MV S3-FE): the whole board is clickable while a
   teleport card is open; the destination may be an occupied cell. */
.grid-teleport-pick {
  fill: transparent;
  cursor: crosshair;
}
.grid-teleport-pick:hover {
  fill: rgba(143, 208, 255, .14);
}

@media (prefers-reduced-motion: reduce) {
  .grid-cell-reachable { transition: none; }
}
</style>
