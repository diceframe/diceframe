<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import './tactical-scene.css'
import { CompassOutline, EyeOutline, FlameOutline, GridOutline, LayersOutline, ResizeOutline } from '@vicons/ionicons5'
import { NIcon } from 'naive-ui'
import type { TacticalSceneProjection } from '@/api/tacticalScene'
import { useLocale } from '@/composables/useLocale'
import { tacticalSceneCopy } from './copy'
import { columnLabel } from './boardVisuals'
import { isGmSceneDocument } from './useSceneEditor'
import { useSceneAssetUrl } from './useSceneAssetUrl'
import BoardBackground from './BoardBackground.vue'
import BoardGrid from './BoardGrid.vue'
import BoardLights from './BoardLights.vue'
import BoardTokens from './BoardTokens.vue'
import BoardWalls from './BoardWalls.vue'

const props = withDefaults(defineProps<{
  scene: TacticalSceneProjection
  gameKey?: string
  selectedTokenId?: string | null
  isGm?: boolean
}>(), {
  isGm: false,
})

const emit = defineEmits<{
  'select-token': [id: string]
}>()

const { locale } = useLocale()
const copy = computed(() => tacticalSceneCopy(locale.value))

const sceneName = computed(() => props.scene.display_name || props.scene.canonical_id)
const grid = computed(() => props.scene.grid)

// Renderer-layer geometry (workplan §0 decision 4): stored coordinates are
// canvas pixels. The core rect sits at (offset_x, offset_y) with width×height;
// padding extends it proportionally on every side and the background covers
// that padded rect. Grid lines stay aligned to the core rect origin.
const coreRect = computed(() => ({
  x: props.scene.dimensions.offset_x,
  y: props.scene.dimensions.offset_y,
  width: props.scene.dimensions.width,
  height: props.scene.dimensions.height,
}))
const sceneRect = computed(() => {
  const d = props.scene.dimensions
  const padX = d.width * d.padding
  const padY = d.height * d.padding
  return {
    x: d.offset_x - padX,
    y: d.offset_y - padY,
    width: d.width + padX * 2,
    height: d.height + padY * 2,
  }
})
const gridOrigin = computed(() => ({ x: props.scene.dimensions.offset_x, y: props.scene.dimensions.offset_y }))

// Optional foreground overlay (roofs / canopies)
const foregroundPath = computed(() => props.scene.foreground?.source_path || '')
const { resolvedUrl: foregroundUrl, failed: foregroundFailed, markFailed: markForegroundFailed } = useSceneAssetUrl(
  foregroundPath,
  () => props.gameKey,
)

// GM-only notes (seat projections do not include notes)
const notes = computed(() => (isGmSceneDocument(props.scene) ? Object.values(props.scene.placeables.notes || {}) : []))

// Display-only nominal cell for scenes that declare no grid size (gridless
// with size 0); token sizes are stored in cells, so they need some pixel size.
const FALLBACK_CELL_SIZE = 100
const cellSize = computed(() => (grid.value.size > 0 ? grid.value.size : FALLBACK_CELL_SIZE))

const gridSummary = computed(() => {
  const d = props.scene.dimensions
  const cell = grid.value.size
  const parts: string[] = []
  if (d.width > 0 && d.height > 0 && cell > 0) {
    parts.push(`${Math.round(d.width / cell)}×${Math.round(d.height / cell)}`)
  }
  if (grid.value.distance > 0) {
    parts.push(`${grid.value.distance}${grid.value.units ? ` ${grid.value.units}` : ''}`)
  }
  return parts.join(' · ')
})

// ---- display-only layer toggles & tactical ruler ----
const showGrid = ref(true)
const showLights = ref(true)
const showWalls = ref(true)
const showLabels = ref(true)
const rulerActive = ref(false)
const ruler = ref<{ x0: number; y0: number; x1: number; y1: number } | null>(null)
const hoverCoord = ref<string>('')

const rulerReadout = computed(() => {
  const r = ruler.value
  if (!r) return null
  const dx = r.x1 - r.x0
  const dy = r.y1 - r.y0
  const px = Math.hypot(dx, dy)
  if (px < 4) return null
  const cells = px / cellSize.value
  const dist = grid.value.distance > 0 ? cells * grid.value.distance : cells
  const rounded = dist >= 10 ? Math.round(dist) : Number(dist.toFixed(1))
  const unit = grid.value.distance > 0 && grid.value.units ? ` ${grid.value.units}` : ` ${copy.value.cellsUnit}`
  return {
    mx: (r.x0 + r.x1) / 2,
    my: (r.y0 + r.y1) / 2,
    text: `${rounded}${unit}`,
  }
})

// ---- view state: zoom is screen pixels per world pixel; center is the world
// point at the viewport middle (same viewBox approach as MapGraph.vue) ----
const MIN_ZOOM = 0.01
const MAX_ZOOM = 16
const zoom = ref(1)
const centerX = ref(0)
const centerY = ref(0)
const svgEl = ref<SVGSVGElement | null>(null)
const viewport = ref({ width: 0, height: 0 })

// getBoundingClientRect forces layout; hover/pan handlers run per pointer event
// but the SVG box only changes on resize/scroll, so cache it and refresh on a
// short throttle (or explicitly at gesture start).
const RECT_MAX_AGE_MS = 120
let svgRect: DOMRect | null = null
let svgRectReadAt = 0

function readSvgRect(force = false): DOMRect | null {
  const now = Date.now()
  if (force || !svgRect || now - svgRectReadAt > RECT_MAX_AGE_MS) {
    svgRect = svgEl.value?.getBoundingClientRect() ?? null
    svgRectReadAt = now
  }
  return svgRect
}

function clampZoom(value: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, value))
}

function measure() {
  const rect = readSvgRect(true)
  if (rect?.width && rect.height) viewport.value = { width: rect.width, height: rect.height }
}

const viewBox = computed(() => {
  const r = sceneRect.value
  const width = viewport.value.width || r.width || 1000
  const height = viewport.value.height || r.height || 700
  const w = width / zoom.value
  const h = height / zoom.value
  return `${centerX.value - w / 2} ${centerY.value - h / 2} ${w} ${h}`
})

const zoomPercent = computed(() => `${Math.round(zoom.value * 100)}%`)

function toWorld(clientX: number, clientY: number): { x: number; y: number } {
  const rect = readSvgRect()
  if (!rect?.width || !rect.height) return { x: centerX.value, y: centerY.value }
  return {
    x: centerX.value + (clientX - rect.left - rect.width / 2) / zoom.value,
    y: centerY.value + (clientY - rect.top - rect.height / 2) / zoom.value,
  }
}

function fitView() {
  const r = sceneRect.value
  if (!(r.width > 0) || !(r.height > 0)) {
    zoom.value = 1
    centerX.value = 0
    centerY.value = 0
    return
  }
  const width = viewport.value.width || r.width
  const height = viewport.value.height || r.height
  zoom.value = clampZoom(Math.min(width / (r.width * 1.04), height / (r.height * 1.04)))
  centerX.value = r.x + r.width / 2
  centerY.value = r.y + r.height / 2
}

// Keep the world point under the given screen position fixed while zooming.
function zoomAt(clientX: number, clientY: number, factor: number) {
  const next = clampZoom(zoom.value * factor)
  if (next === zoom.value) return
  const rect = readSvgRect()
  if (!rect?.width || !rect.height) { zoom.value = next; return }
  const localX = clientX - rect.left - rect.width / 2
  const localY = clientY - rect.top - rect.height / 2
  const worldX = centerX.value + localX / zoom.value
  const worldY = centerY.value + localY / zoom.value
  zoom.value = next
  centerX.value = worldX - localX / next
  centerY.value = worldY - localY / next
}

function zoomBy(factor: number) {
  const rect = readSvgRect()
  if (rect?.width && rect.height) zoomAt(rect.left + rect.width / 2, rect.top + rect.height / 2, factor)
  else zoom.value = clampZoom(zoom.value * factor)
}

function onWheel(e: WheelEvent) {
  e.preventDefault()
  readSvgRect(true)
  zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY * 0.002))
}

// ---- pan / pinch / ruler via pointer events ----
const pointers = new Map<number, { x: number; y: number }>()
let pinchDistance = 0
let measuring = false

function pointerDistance(): number {
  const [a, b] = [...pointers.values()]
  return a && b ? Math.hypot(a.x - b.x, a.y - b.y) : 0
}

function onPointerDown(e: PointerEvent) {
  readSvgRect(true)
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  try {
    ;(e.currentTarget as SVGSVGElement).setPointerCapture(e.pointerId)
  } catch {
    // Synthetic events or missing pointer capture: panning still works.
  }
  if (pointers.size === 2) {
    pinchDistance = pointerDistance()
    measuring = false
    ruler.value = null
    return
  }
  if (rulerActive.value) {
    const pt = toWorld(e.clientX, e.clientY)
    measuring = true
    ruler.value = { x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y }
  }
}

function updateHoverCoord(e: PointerEvent) {
  if (grid.value.type !== 'square' || !(grid.value.size > 0)) {
    hoverCoord.value = ''
    return
  }
  const rect = readSvgRect()
  if (!rect?.width || !rect.height) return
  const pt = toWorld(e.clientX, e.clientY)
  const col = Math.floor((pt.x - gridOrigin.value.x) / grid.value.size)
  const row = Math.floor((pt.y - gridOrigin.value.y) / grid.value.size)
  // Coordinates only exist inside the playable core rect, not the padded
  // background margin.
  const core = coreRect.value
  if (col >= 0 && row >= 0 && pt.x >= core.x && pt.x <= core.x + core.width && pt.y >= core.y && pt.y <= core.y + core.height) {
    hoverCoord.value = `${columnLabel(col)}${row + 1}`
  } else {
    hoverCoord.value = ''
  }
}

function onPointerMove(e: PointerEvent) {
  updateHoverCoord(e)
  const prev = pointers.get(e.pointerId)
  if (!prev) return
  const dx = e.clientX - prev.x
  const dy = e.clientY - prev.y
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (pointers.size === 1) {
    if (measuring && ruler.value) {
      const pt = toWorld(e.clientX, e.clientY)
      ruler.value = { ...ruler.value, x1: pt.x, y1: pt.y }
      return
    }
    centerX.value -= dx / zoom.value
    centerY.value -= dy / zoom.value
    return
  }
  if (pointers.size === 2) {
    const nextDistance = pointerDistance()
    if (!(pinchDistance > 0) || !(nextDistance > 0)) { pinchDistance = nextDistance; return }
    const factor = nextDistance / pinchDistance
    pinchDistance = nextDistance
    const [a, b] = [...pointers.values()]
    if (a && b) zoomAt((a.x + b.x) / 2, (a.y + b.y) / 2, factor)
  }
}

function onPointerUp(e: PointerEvent) {
  pointers.delete(e.pointerId)
  pinchDistance = pointers.size === 2 ? pointerDistance() : 0
  if (measuring && pointers.size === 0) {
    measuring = false
  }
}

function onPointerLeave() {
  hoverCoord.value = ''
}

function toggleRuler() {
  rulerActive.value = !rulerActive.value
  if (!rulerActive.value) {
    measuring = false
    ruler.value = null
  }
}

watch(() => props.scene.canonical_id, () => {
  ruler.value = null
  fitView()
})

let resizeObserver: ResizeObserver | null = null

onMounted(() => {
  measure()
  fitView()
  svgEl.value?.addEventListener('wheel', onWheel, { passive: false })
  window.addEventListener('resize', measure)
  if (typeof ResizeObserver !== 'undefined' && svgEl.value) {
    resizeObserver = new ResizeObserver(() => measure())
    resizeObserver.observe(svgEl.value)
  }
})
onBeforeUnmount(() => {
  svgEl.value?.removeEventListener('wheel', onWheel)
  window.removeEventListener('resize', measure)
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<template>
  <section class="tactical-board" data-testid="tactical-board">
    <header class="tactical-board-toolbar">
      <div class="tactical-board-title-group">
        <h2>{{ sceneName }}</h2>
        <span v-if="gridSummary" class="tactical-board-meta">{{ gridSummary }}</span>
        <span v-if="grid.type === 'hex'" class="tactical-board-hint" data-testid="board-hex-hint">{{ copy.hexHint }}</span>
      </div>

      <div class="tactical-board-layers" role="group" :aria-label="copy.boardLabel">
        <button
          type="button"
          class="tactical-chip-btn"
          :class="{ active: showGrid }"
          :aria-pressed="showGrid"
          :title="copy.toggleGrid"
          @click="showGrid = !showGrid"
        >
          <NIcon :component="GridOutline" />
          <span>{{ copy.toggleGrid }}</span>
        </button>
        <button
          type="button"
          class="tactical-chip-btn"
          :class="{ active: showLights }"
          :aria-pressed="showLights"
          :title="copy.toggleLights"
          @click="showLights = !showLights"
        >
          <NIcon :component="FlameOutline" />
          <span>{{ copy.toggleLights }}</span>
        </button>
        <button
          type="button"
          class="tactical-chip-btn"
          :class="{ active: showWalls }"
          :aria-pressed="showWalls"
          :title="copy.toggleWalls"
          @click="showWalls = !showWalls"
        >
          <NIcon :component="LayersOutline" />
          <span>{{ copy.toggleWalls }}</span>
        </button>
        <button
          type="button"
          class="tactical-chip-btn"
          :class="{ active: showLabels }"
          :aria-pressed="showLabels"
          :title="copy.toggleLabels"
          @click="showLabels = !showLabels"
        >
          <NIcon :component="EyeOutline" />
          <span>{{ copy.toggleLabels }}</span>
        </button>
        <button
          type="button"
          class="tactical-chip-btn"
          :class="{ active: rulerActive }"
          :aria-pressed="rulerActive"
          :title="copy.rulerHint"
          data-testid="board-ruler-toggle"
          @click="toggleRuler"
        >
          <NIcon :component="ResizeOutline" />
          <span>{{ copy.toolRuler }}</span>
        </button>
      </div>
    </header>

    <div class="tactical-board-viewport">
      <svg
        ref="svgEl"
        :viewBox="viewBox"
        class="tactical-board-svg"
        :class="{ 'is-ruler': rulerActive }"
        role="img"
        :aria-label="`${copy.boardLabel}: ${sceneName}`"
        preserveAspectRatio="xMidYMid meet"
        data-testid="tactical-board-svg"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="onPointerUp"
        @pointerleave="onPointerLeave"
      >
        <BoardBackground :background="scene.background" :rect="sceneRect" :core-rect="coreRect" :game-key="gameKey" />
        <BoardGrid v-if="showGrid" :grid="grid" :rect="sceneRect" :origin="gridOrigin" />
        <BoardLights v-if="showLights" :lights="scene.placeables.lights" :environment="scene.environment" :rect="sceneRect" />
        <BoardWalls v-if="showWalls" :walls="scene.placeables.walls" :is-gm="isGm" :zoom="zoom" />
        <BoardTokens
          :tokens="scene.placeables.tokens"
          :cell-size="cellSize"
          :selected-id="selectedTokenId"
          :show-labels="showLabels"
          @select="emit('select-token', $event)"
        />

        <!-- Optional foreground overlay (roofs, canopies) -->
        <image
          v-if="foregroundUrl && !foregroundFailed"
          :href="foregroundUrl"
          :x="sceneRect.x"
          :y="sceneRect.y"
          :width="sceneRect.width"
          :height="sceneRect.height"
          preserveAspectRatio="none"
          class="board-foreground-image"
          pointer-events="none"
          @error="markForegroundFailed"
        />

        <!-- GM map pin notes -->
        <g v-if="notes.length" class="board-notes" pointer-events="none">
          <g
            v-for="note in notes"
            :key="note.canonical_id"
            :transform="`translate(${note.position.x},${note.position.y})`"
            class="board-note-pin"
          >
            <path d="M0 0 C-10 -10 -12 -22 0 -28 C12 -22 10 -10 0 0 Z" class="board-note-pin-body" vector-effect="non-scaling-stroke" />
            <ellipse cx="0" cy="-16" rx="4" ry="4" class="board-note-pin-dot" />
            <text v-if="note.text && showLabels" y="14" text-anchor="middle" class="board-note-pin-label">{{ note.text }}</text>
          </g>
        </g>

        <!-- Interactive tactical ruler overlay -->
        <g v-if="ruler && rulerReadout" class="board-ruler" pointer-events="none" data-testid="board-ruler-overlay">
          <line
            :x1="ruler.x0"
            :y1="ruler.y0"
            :x2="ruler.x1"
            :y2="ruler.y1"
            class="board-ruler-shadow"
            vector-effect="non-scaling-stroke"
          />
          <line
            :x1="ruler.x0"
            :y1="ruler.y0"
            :x2="ruler.x1"
            :y2="ruler.y1"
            class="board-ruler-line"
            vector-effect="non-scaling-stroke"
          />
          <ellipse :cx="ruler.x0" :cy="ruler.y0" :rx="5 / zoom" :ry="5 / zoom" class="board-ruler-node" />
          <ellipse :cx="ruler.x1" :cy="ruler.y1" :rx="5 / zoom" :ry="5 / zoom" class="board-ruler-node" />
          <g :transform="`translate(${rulerReadout.mx},${rulerReadout.my})`">
            <rect
              :x="-36 / zoom"
              :y="-13 / zoom"
              :width="72 / zoom"
              :height="26 / zoom"
              :rx="13 / zoom"
              class="board-ruler-pill"
              vector-effect="non-scaling-stroke"
            />
            <text
              text-anchor="middle"
              dominant-baseline="central"
              :font-size="12 / zoom"
              class="board-ruler-text"
            >{{ rulerReadout.text }}</text>
          </g>
        </g>
      </svg>

      <!-- Floating coordinate badge -->
      <div v-if="hoverCoord" class="tactical-board-coord-hud" aria-hidden="true">
        <NIcon :component="CompassOutline" />
        <span>{{ hoverCoord }}</span>
      </div>

      <!-- Floating glass zoom controls -->
      <div class="tactical-board-controls tactical-board-controls-floating">
        <button type="button" :aria-label="copy.zoomOut" :title="copy.zoomOut" data-testid="board-zoom-out" @click="zoomBy(0.8)">−</button>
        <span class="tactical-board-zoom-readout">{{ zoomPercent }}</span>
        <button type="button" :aria-label="copy.zoomIn" :title="copy.zoomIn" data-testid="board-zoom-in" @click="zoomBy(1.25)">+</button>
        <button type="button" data-testid="board-reset-view" @click="fitView()">{{ copy.resetView }}</button>
      </div>
    </div>
  </section>
</template>
