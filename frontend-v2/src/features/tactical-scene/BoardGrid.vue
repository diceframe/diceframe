<script setup lang="ts">
import { computed } from 'vue'
import type { TacticalSceneGrid } from '@/api/tacticalScene'
import { columnLabel, hexGridPath } from './boardVisuals'

const props = withDefaults(defineProps<{
  grid: TacticalSceneGrid
  rect: { x: number; y: number; width: number; height: number }
  origin: { x: number; y: number }
  showCoordinates?: boolean
}>(), {
  showCoordinates: true,
})

// Safety cap for extreme scenes: keep an aligned subset of the true grid lines
// instead of mounting tens of thousands of SVG nodes.
const MAX_LINES_PER_AXIS = 800

interface GridLine { x1: number; y1: number; x2: number; y2: number; major: boolean }
interface CoordTick { x: number; y: number; text: string }

const squareData = computed(() => {
  const cell = props.grid.size
  if (props.grid.type !== 'square' || !(cell > 0)) {
    return { lines: [] as GridLine[], cols: [] as CoordTick[], rows: [] as CoordTick[] }
  }
  const { x, y, width, height } = props.rect
  if (!(width > 0) || !(height > 0)) {
    return { lines: [] as GridLine[], cols: [] as CoordTick[], rows: [] as CoordTick[] }
  }
  const lines: GridLine[] = []
  const span = (lo: number, hi: number, origin: number) => {
    const first = Math.floor((lo - origin) / cell)
    const last = Math.ceil((hi - origin) / cell)
    const step = Math.max(1, Math.ceil((last - first + 1) / MAX_LINES_PER_AXIS))
    const marks: Array<{ k: number; pos: number }> = []
    for (let k = first; k <= last; k += step) marks.push({ k, pos: origin + k * cell })
    return { marks, first, last, step }
  }
  const xs = span(x, x + width, props.origin.x)
  const ys = span(y, y + height, props.origin.y)
  for (const { k, pos } of xs.marks) {
    lines.push({ x1: pos, y1: y, x2: pos, y2: y + height, major: k % 5 === 0 })
  }
  for (const { k, pos } of ys.marks) {
    lines.push({ x1: x, y1: pos, x2: x + width, y2: pos, major: k % 5 === 0 })
  }

  const cols: CoordTick[] = []
  const rows: CoordTick[] = []
  if (props.showCoordinates && xs.step === 1 && ys.step === 1) {
    const colCount = xs.last - xs.first
    const rowCount = ys.last - ys.first
    const colStride = colCount > 40 ? 5 : colCount > 24 ? 2 : 1
    const rowStride = rowCount > 40 ? 5 : rowCount > 24 ? 2 : 1
    for (let k = xs.first; k < xs.last; k += colStride) {
      const cx = props.origin.x + (k + 0.5) * cell
      if (cx > x && cx < x + width && k >= 0) {
        cols.push({ x: cx, y: y + Math.max(12, cell * 0.22), text: columnLabel(k) })
      }
    }
    for (let k = ys.first; k < ys.last; k += rowStride) {
      const cy = props.origin.y + (k + 0.5) * cell
      if (cy > y && cy < y + height && k >= 0) {
        rows.push({ x: x + Math.max(12, cell * 0.22), y: cy, text: String(k + 1) })
      }
    }
  }
  return { lines, cols, rows }
})

// Hex grid uses a single <path> so square-line contracts stay exact while hex
// scenes still gain a clean honeycomb overlay for visual inspection.
const hexPath = computed(() => {
  if (props.grid.type !== 'hex') return ''
  return hexGridPath(props.rect, props.origin, props.grid.size)
})

const stroke = computed(() => props.grid.color || 'var(--df-accent)')
// alpha 0 hides lines in the source; the read-only board still shows a faint
// square grid so the cell layout stays perceivable.
const opacity = computed(() => (props.grid.alpha > 0 ? props.grid.alpha : 0.18))
const majorOpacity = computed(() => Math.min(0.85, opacity.value * 1.9))
const coordFontSize = computed(() => {
  const cell = props.grid.size > 0 ? props.grid.size : 100
  return Math.max(10, Math.min(22, cell * 0.18))
})
</script>

<template>
  <g data-testid="board-grid" class="board-grid" :stroke="stroke" :stroke-opacity="opacity" pointer-events="none">
    <line
      v-for="(line, index) in squareData.lines"
      :key="index"
      :x1="line.x1"
      :y1="line.y1"
      :x2="line.x2"
      :y2="line.y2"
      :class="{ 'board-grid-major': line.major }"
      :stroke-opacity="line.major ? majorOpacity : undefined"
      vector-effect="non-scaling-stroke"
    />
    <path
      v-if="hexPath"
      :d="hexPath"
      class="board-grid-hex"
      fill="none"
      vector-effect="non-scaling-stroke"
    />
    <g
      v-if="squareData.cols.length || squareData.rows.length"
      class="board-grid-coords"
      stroke="none"
      :font-size="coordFontSize"
    >
      <text
        v-for="tick in squareData.cols"
        :key="`c-${tick.text}`"
        :x="tick.x"
        :y="tick.y"
        text-anchor="middle"
        dominant-baseline="middle"
      >{{ tick.text }}</text>
      <text
        v-for="tick in squareData.rows"
        :key="`r-${tick.text}`"
        :x="tick.x"
        :y="tick.y"
        text-anchor="middle"
        dominant-baseline="middle"
      >{{ tick.text }}</text>
    </g>
  </g>
</template>
