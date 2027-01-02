<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { Crosshair, Eye, EyeOff, Maximize2, Minus, Plus } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'
import BoardCellLayer from './BoardCellLayer.vue'
import GridBoardFxLayer from './GridBoardFxLayer.vue'
import GridBoardTokenLayer from './GridBoardTokenLayer.vue'
import GridFogLayer from './GridFogLayer.vue'
import GridTerrainLayer from './GridTerrainLayer.vue'
import GridZoneLayer from './GridZoneLayer.vue'
import GridTeleportLayer from './GridTeleportLayer.vue'
import { buildMoveFootprints } from './fogOfWar'
import { defaultBattlemapForRule } from './battlemapAssets'
import { useGridBoardCamera, useGridBoardLighting } from './useGridBoardView'
import {
  battleDistance,
  columnLabel,
  gridCellKey,
  movePriceFt,
  shortName,
  tokenHue,
  tokenInitials,
  type BattleToken,
  type DiagonalRule,
  type GridCell,
  type PlacementState,
} from './battleView'
import { localizeCombatTerm } from './combatSupport'
import type { CombatFxItem } from './combatFx'
import type { Floater } from './feedback'
import { useTokenPortraitUrls } from './useTokenPortraitUrls'
import type { RulesetGridBoard, RulesetGridZone } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  gameKey?: string; ruleId?: string; fullscreen?: boolean; isGm?: boolean
  board: RulesetGridBoard
  zones?: RulesetGridZone[]
  tokens: BattleToken[]
  floaters?: Floater[]
  fxItems?: CombatFxItem[]
  movementRemaining: number
  targetId: string
  selectableIds: string[]
  selectedCell: GridCell | null
  reachable: Set<string>
  canMove: boolean
  placement?: PlacementState | null
  previewAffected?: string[]
  rangeCells?: Set<string> | null
  rangeGates?: boolean
  diagonal?: DiagonalRule
  /** Teleport destination/companion marks and click picker (S0-MV S3-FE). */
  teleportCells?: {
    caster?: GridCell | null
    companions?: Array<{ actorId: string; cell: GridCell | null }>
  } | null
}>()

const emit = defineEmits<{
  selectToken: [id: string]
  chooseCell: [cell: GridCell]
  pickCell: [cell: GridCell, atIntersection: boolean]
}>()

const uid = useId()
const { t } = useAppLocale()
const svgEl = ref<SVGSVGElement | null>(null)

const CELL = 40
const width = computed(() => props.board.width * CELL)
const height = computed(() => props.board.height * CELL)

const { mappedLights, darknessOpacity, sceneBackdropUrl, disposeLighting } = useGridBoardLighting(
  () => props.gameKey || '',
  () => props.board.id || '',
  width,
  height,
  uid,
  () => props.ruleId,
)
const backdropFailed = ref(false)
watch(sceneBackdropUrl, () => { backdropFailed.value = false })
const effectiveBackdropUrl = computed(() => (
  sceneBackdropUrl.value && !backdropFailed.value
    ? sceneBackdropUrl.value
    : defaultBattlemapForRule(props.ruleId)
))
const { zoom, panX, panY, clampCamera, resetCamera, zoomBy, meetMetrics, clientToSvg, createPinchHandler, viewBox, zoomPercent, onWheel } = useGridBoardCamera(
  width,
  height,
  svgEl,
)

const currentToken = computed(() => props.tokens.find(tok => tok.isCurrent) || null)

function tokenBox(token: BattleToken) {
  const w = (token.footprint?.w ?? 1) * CELL
  const h = (token.footprint?.h ?? 1) * CELL
  const x = token.coord.x * CELL
  const y = (token.coord.y ?? 0) * CELL
  return { x, y, w, h, cx: x + w / 2, cy: y + h / 2, r: Math.min(w, h) * 0.39 }
}

function centerOnCurrent(): void {
  const acting = currentToken.value
  if (!acting) {
    resetCamera()
    return
  }
  const box = tokenBox(acting)
  const targetZoom = Math.max(zoom.value, Math.min(2.2, Math.max(1.4, Math.max(props.board.width, props.board.height) / 10)))
  clampCamera(targetZoom, box.cx - width.value / targetZoom / 2, box.cy - height.value / targetZoom / 2)
}

const frameStyle = computed(() => (
  props.fullscreen ? {} : { aspectRatio: `${width.value} / ${height.value}` }
))
watch(() => `${props.board.id}:${props.board.width}x${props.board.height}`, () => resetCamera())

const minorGridPath = computed(() => {
  const parts: string[] = []
  for (let x = 0; x <= props.board.width; x += 1) {
    if (x % 5 !== 0) parts.push(`M${x * CELL} 0V${height.value}`)
  }
  for (let y = 0; y <= props.board.height; y += 1) {
    if (y % 5 !== 0) parts.push(`M0 ${y * CELL}H${width.value}`)
  }
  return parts.join('')
})

const majorGridPath = computed(() => {
  const parts: string[] = []
  for (let x = 0; x <= props.board.width; x += 5) parts.push(`M${x * CELL} 0V${height.value}`)
  for (let y = 0; y <= props.board.height; y += 5) parts.push(`M0 ${y * CELL}H${width.value}`)
  return parts.join('')
})

const coordCols = computed(() => {
  const stride = props.board.width > 24 ? 2 : 1
  const out: Array<{ x: number; label: string }> = []
  for (let c = 0; c < props.board.width; c += stride) {
    out.push({ x: (c + 0.5) * CELL, label: columnLabel(c) })
  }
  return out
})

const coordRows = computed(() => {
  const stride = props.board.height > 24 ? 2 : 1
  const out: Array<{ y: number; label: string }> = []
  for (let r = 0; r < props.board.height; r += stride) {
    out.push({ y: (r + 0.5) * CELL, label: String(r + 1) })
  }
  return out
})

const walls = computed(() => props.board.walls || [])
const fogEnabled = ref(Array.isArray(props.board.visible_cells))
const effectiveFogEnabled = computed(() => (props.isGm ? fogEnabled.value : Array.isArray(props.board.visible_cells)))
watch(() => props.board.id, () => { fogEnabled.value = Array.isArray(props.board.visible_cells) })
const previewIds = computed(() => new Set(props.previewAffected || []))

const { urlFor } = useTokenPortraitUrls(() => props.tokens, () => props.gameKey || '')
const floatersFor = (id: string): Floater[] => (props.floaters || []).filter(item => item.targetId === id)
const tokenItems = computed(() => props.tokens.map(token => ({
  token,
  box: tokenBox(token),
  hue: tokenHue(token),
  initials: tokenInitials(token.name),
  shortName: shortName(token.name),
  portraitUrl: urlFor(token.id),
  floaters: floatersFor(token.id),
})))

const hoveredCell = ref<GridCell | null>(null)
const hoveredTokenId = ref('')
const hoveredToken = computed(() => props.tokens.find(tok => tok.id === hoveredTokenId.value) || null)

const drag = ref<{ tokenId: string; startX: number; startY: number; draggable: boolean; active: boolean; cell: GridCell | null } | null>(null)
let panDrag: { startX: number; startY: number; originPanX: number; originPanY: number; moved: boolean } | null = null
let lastDragEnd = 0
const pinch = createPinchHandler(() => { panDrag = null; drag.value = null; lastDragEnd = Date.now() })

function cellFromEvent(e: { clientX: number; clientY: number }): GridCell | null {
  const pt = clientToSvg(e.clientX, e.clientY)
  if (!pt) return null
  const x = Math.floor(pt.x / CELL)
  const y = Math.floor(pt.y / CELL)
  if (x < 0 || y < 0 || x >= props.board.width || y >= props.board.height) return null
  return { x, y }
}

function onBoardPointerDown(e: PointerEvent): void {
  if (e.pointerType !== 'mouse') {
    try { svgEl.value?.setPointerCapture(e.pointerId) } catch { /* synthetic */ }
    if (pinch.trackDown(e)) return
  }
  if (zoom.value <= 1 && e.button !== 1) return
  panDrag = { startX: e.clientX, startY: e.clientY, originPanX: panX.value, originPanY: panY.value, moved: false }
  try { svgEl.value?.setPointerCapture(e.pointerId) } catch { /* synthetic */ }
}

function onTokenPointerDown(e: PointerEvent, token: BattleToken): void {
  if (e.pointerType !== 'mouse' && pinch.activeCount() >= 1) return
  e.stopPropagation()
  if (e.pointerType !== 'mouse') {
    try { svgEl.value?.setPointerCapture(e.pointerId) } catch { /* synthetic */ }
    if (pinch.trackDown(e)) return
  }
  drag.value = { tokenId: token.id, startX: e.clientX, startY: e.clientY, draggable: props.canMove && token.isCurrent, active: false, cell: null }
  try { svgEl.value?.setPointerCapture(e.pointerId) } catch { /* synthetic */ }
}

function onPointerMove(e: PointerEvent): void {
  if (pinch.trackMove(e)) return
  if (panDrag) {
    const m = meetMetrics()
    const dx = e.clientX - panDrag.startX
    const dy = e.clientY - panDrag.startY
    if (!panDrag.moved && Math.hypot(dx, dy) > 4) panDrag.moved = true
    if (panDrag.moved && m) {
      clampCamera(zoom.value, panDrag.originPanX - dx / m.scale, panDrag.originPanY - dy / m.scale)
    }
    return
  }
  const state = drag.value
  if (!state || !state.draggable) return
  const moved = Math.hypot(e.clientX - state.startX, e.clientY - state.startY) > 6
  drag.value = { ...state, active: state.active || moved, cell: cellFromEvent(e) }
}

function releaseBoardCapture(e?: PointerEvent): void {
  if (!e) return
  try {
    if (svgEl.value?.hasPointerCapture?.(e.pointerId)) svgEl.value.releasePointerCapture(e.pointerId)
  } catch { /* synthetic */ }
}

function onPointerCancel(e?: PointerEvent): void {
  pinch.trackUp(e)
  releaseBoardCapture(e)
  panDrag = null
  drag.value = null
}

function onPointerUp(e?: PointerEvent): void {
  const wasPinching = pinch.isPinching()
  const stillPinching = pinch.trackUp(e)
  releaseBoardCapture(e)
  if (wasPinching || stillPinching || pinch.activeCount() > 0) {
    panDrag = null; drag.value = null; lastDragEnd = Date.now()
    return
  }
  if (panDrag) {
    if (panDrag.moved) lastDragEnd = Date.now()
    panDrag = null
    return
  }
  const state = drag.value
  if (!state) return
  drag.value = null
  if (state.active && state.draggable) {
    lastDragEnd = Date.now()
    if (state.cell && props.reachable.has(gridCellKey(state.cell.x, state.cell.y))) {
      emit('chooseCell', state.cell)
      return
    }
  }
  emit('selectToken', state.tokenId)
}

function onCellClick(cell: GridCell): void {
  if (Date.now() - lastDragEnd < 250) return
  if (!props.canMove || !props.reachable.has(gridCellKey(cell.x, cell.y))) return
  emit('chooseCell', { x: cell.x, y: cell.y })
}

function onPickCell(cell: GridCell, atIntersection: boolean): void {
  if (Date.now() - lastDragEnd < 250) return
  emit('pickCell', { x: cell.x, y: cell.y }, atIntersection)
}

onMounted(() => { svgEl.value?.addEventListener('wheel', onWheel, { passive: false }) })
onBeforeUnmount(() => {
  pinch.reset()
  disposeLighting()
  svgEl.value?.removeEventListener('wheel', onWheel)
})

const ghost = computed(() => {
  const state = drag.value
  if (!state?.active || !state.cell) return null
  const mover = props.tokens.find(token => token.id === state.tokenId)
  if (!mover) return null
  const box = tokenBox({ ...mover, coord: { x: state.cell.x, y: state.cell.y } })
  const valid = props.reachable.has(gridCellKey(state.cell.x, state.cell.y))
  return { ...box, hue: tokenHue(mover), initials: tokenInitials(mover.name), valid }
})

const movePreview = computed(() => {
  if (!props.canMove || !currentToken.value) return null
  let dest: GridCell | null = null
  if (drag.value?.active && drag.value.cell && props.reachable.has(gridCellKey(drag.value.cell.x, drag.value.cell.y))) {
    dest = drag.value.cell
  } else if (hoveredCell.value && props.reachable.has(gridCellKey(hoveredCell.value.x, hoveredCell.value.y))) {
    dest = hoveredCell.value
  } else if (props.selectedCell && props.reachable.has(gridCellKey(props.selectedCell.x, props.selectedCell.y))) {
    dest = props.selectedCell
  }
  if (!dest) return null
  const from = tokenBox(currentToken.value)
  const to = tokenBox({ ...currentToken.value, coord: { x: dest.x, y: dest.y } })
  if (Math.hypot(to.cx - from.cx, to.cy - from.cy) < 2) return null
  const dist = movePriceFt(currentToken.value.coord, dest, props.board.cell_size || 5, props.diagonal || {})
  const footprints = buildMoveFootprints({ x: currentToken.value.coord.x, y: currentToken.value.coord.y ?? 0 }, dest).map(c => ({ cx: (c.x + 0.5) * CELL, cy: (c.y + 0.5) * CELL }))
  return { x1: from.cx, y1: from.cy, x2: to.cx, y2: to.cy, mx: (from.cx + to.cx) / 2, my: (from.cy + to.cy) / 2, footprints, label: `${dist} ${t('combatFeetUnit')}` }
})
const targetLine = computed(() => {
  const fromTok = currentToken.value
  const toTok = props.tokens.find(tok => tok.id === props.targetId && tok.id !== fromTok?.id)
  if (!fromTok || !toTok) return null
  const from = tokenBox(fromTok)
  const to = tokenBox(toTok)
  if (Math.hypot(to.cx - from.cx, to.cy - from.cy) < 4) return null
  const dist = battleDistance(fromTok.coord, toTok.coord, props.board.cell_size || 5)
  return {
    x1: from.cx,
    y1: from.cy,
    x2: to.cx,
    y2: to.cy,
    mx: (from.cx + to.cx) / 2,
    my: (from.cy + to.cy) / 2,
    label: `${dist} ${t('combatFeetUnit')}`,
  }
})
</script>

<template>
  <div class="grid-board" :class="{ 'is-fullscreen': fullscreen }" data-testid="grid-board">
    <!-- Full-bleed backdrop stays behind the dock; only the interactive viewport shrinks. -->
    <div v-if="fullscreen" class="grid-fullbleed-backdrop" :style="effectiveBackdropUrl ? { backgroundImage: `url('${effectiveBackdropUrl}')` } : undefined" aria-hidden="true" />
    <div class="grid-board-frame" :class="{ 'is-fullscreen': fullscreen }" :style="frameStyle">
      <svg
        ref="svgEl"
        :viewBox="viewBox"
        class="grid-board-svg"
        :class="{ 'is-pannable': zoom > 1 }"
        role="img"
        :aria-label="t('combatGridBoardLabel')"
        preserveAspectRatio="xMidYMid meet"
        data-testid="grid-board-svg"
        @pointerdown="onBoardPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="onPointerCancel"
      >
        <defs>
          <radialGradient :id="`gb-vig-${uid}`" cx="50%" cy="48%" r="72%">
            <stop offset="52%" stop-color="#000000" stop-opacity="0" />
            <stop offset="100%" stop-color="#04070d" stop-opacity="0.56" />
          </radialGradient>
          <radialGradient :id="`gb-dim-${uid}`" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#ffffff" stop-opacity="1" />
            <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
          </radialGradient>
          <mask :id="`gb-dim-m-${uid}`" maskContentUnits="objectBoundingBox">
            <rect x="0" y="0" width="1" height="1" :fill="`url(#gb-dim-${uid})`" />
          </mask>
          <mask v-if="darknessOpacity > 0" :id="`gb-dark-m-${uid}`">
            <rect :width="width" :height="height" fill="#ffffff" />
            <g v-for="light in mappedLights" :key="`cut-${light.id}`" :clip-path="light.isCone ? `url(#${light.clipId})` : undefined">
              <circle :cx="light.cx" :cy="light.cy" :r="light.maxR" fill="#000000" fill-opacity="0.82" />
            </g>
          </mask>
          <clipPath v-for="light in mappedLights.filter(l => l.isCone)" :key="`lc-${light.id}`" :id="light.clipId">
            <path :d="light.conePath" />
          </clipPath>
        </defs>

        <rect class="grid-bg" :width="width" :height="height" />
        <image v-if="effectiveBackdropUrl" :href="effectiveBackdropUrl" x="0" y="0" :width="width" :height="height" preserveAspectRatio="xMidYMid slice" data-testid="grid-board-backdrop" @error="backdropFailed = true" />

        <rect v-if="darknessOpacity > 0" :width="width" :height="height" fill="#050810" :opacity="darknessOpacity" :mask="`url(#gb-dark-m-${uid})`" pointer-events="none" />
        <g v-if="mappedLights.length" pointer-events="none">
          <g v-for="light in mappedLights" :key="light.id" :clip-path="light.isCone ? `url(#${light.clipId})` : undefined">
            <circle v-if="light.rDim > 0" :cx="light.cx" :cy="light.cy" :r="light.rDim" :fill="light.color" :opacity="light.dimOpacity" :mask="`url(#gb-dim-m-${uid})`" />
            <circle v-if="light.rBright > 0" :cx="light.cx" :cy="light.cy" :r="light.rBright" :fill="light.color" :opacity="light.brightOpacity" :mask="`url(#gb-dim-m-${uid})`" />
          </g>
        </g>

        <rect :width="width" :height="height" :fill="`url(#gb-vig-${uid})`" pointer-events="none" />
        <path class="grid-lines" :d="minorGridPath" vector-effect="non-scaling-stroke" />
        <path class="grid-lines-major" :d="majorGridPath" vector-effect="non-scaling-stroke" />
        <GridTerrainLayer :board="board" :cell-size="CELL" />
        <GridZoneLayer :zones="zones" :cell-size="CELL" />

        <g class="grid-coords" pointer-events="none">
          <text v-for="col in coordCols" :key="`gc-${col.label}`" :x="col.x" y="9" text-anchor="middle">{{ col.label }}</text>
          <text v-for="row in coordRows" :key="`gr-${row.label}`" x="7" :y="row.y + 3" text-anchor="middle">{{ row.label }}</text>
        </g>

        <BoardCellLayer kind="move" :cell-size="CELL" :cols="board.width" :rows="board.height" :keys="reachable" :selected="selectedCell" :interactive="canMove" @select="onCellClick" @hover="hoveredCell = $event" />
        <BoardCellLayer v-if="rangeCells?.size" kind="range" :cell-size="CELL" :cols="board.width" :rows="board.height" :keys="rangeCells" />

        <line v-for="(wall, idx) in walls" :key="`wc-${idx}`" class="grid-wall-casing" :x1="wall.x0 * CELL" :y1="wall.y0 * CELL" :x2="wall.x1 * CELL" :y2="wall.y1 * CELL" />
        <line v-for="(wall, idx) in walls" :key="`w-${idx}`" class="grid-wall" :x1="wall.x0 * CELL" :y1="wall.y0 * CELL" :x2="wall.x1 * CELL" :y2="wall.y1 * CELL" />

        <g v-if="movePreview" pointer-events="none" data-testid="grid-move-preview">
          <line :x1="movePreview.x1" :y1="movePreview.y1" :x2="movePreview.x2" :y2="movePreview.y2" class="grid-move-line" />
          <circle v-for="(fp, i) in movePreview.footprints" :key="i" :cx="fp.cx" :cy="fp.cy" :r="i === movePreview.footprints.length - 1 ? 4.5 : 2.6" fill="#f5d896" :opacity="i === movePreview.footprints.length - 1 ? 0.95 : 0.72" />
          <g :transform="`translate(${movePreview.mx}, ${movePreview.my})`">
            <rect x="-22" y="-8.5" width="44" height="17" rx="8.5" class="grid-move-badge-bg" />
            <text text-anchor="middle" dominant-baseline="central" class="grid-move-badge-text">{{ movePreview.label }}</text>
          </g>
        </g>

        <g v-if="targetLine && !movePreview" pointer-events="none" data-testid="grid-target-line">
          <line :x1="targetLine.x1" :y1="targetLine.y1" :x2="targetLine.x2" :y2="targetLine.y2" class="grid-target-line" />
          <g :transform="`translate(${targetLine.mx}, ${targetLine.my})`">
            <rect x="-21" y="-8" width="42" height="16" rx="8" class="grid-target-badge-bg" />
            <text text-anchor="middle" dominant-baseline="central" class="grid-target-badge-text">{{ targetLine.label }}</text>
          </g>
        </g>

        <GridBoardTokenLayer
          :token-items="tokenItems" :ghost="ghost" :target-id="targetId" :selectable-ids="selectableIds"
          :preview-ids="previewIds" :rule-id="ruleId" :uid="uid"
          @token-pointer-down="onTokenPointerDown" @hover-token="hoveredTokenId = $event" @select-token="emit('selectToken', $event)"
        />
        <GridBoardFxLayer
          v-if="fxItems?.length"
          :items="fxItems"
          :centers="tokenItems.map(item => ({ id: item.token.id, cx: item.box.cx, cy: item.box.cy, r: item.box.r }))"
        />

        <GridFogLayer :board="board" :cell-size="CELL" :enabled="effectiveFogEnabled" :is-gm="isGm" />
        <GridTeleportLayer v-if="teleportCells" :cell-size="CELL" :cols="board.width" :rows="board.height" :cells="teleportCells" @pick="onPickCell" />
        <BoardCellLayer v-if="placement" kind="place" :cell-size="CELL" :cols="board.width" :rows="board.height" :placement="placement" :allowed="rangeGates ? (rangeCells ?? null) : null" @pick="onPickCell" />
      </svg>

      <!-- Camera Controls -->
      <div class="grid-board-cam">
        <button type="button" :title="t('combatGridZoomOut')" data-testid="grid-zoom-out" @click="zoomBy(0.8)"><Minus class="h-3.5 w-3.5" /></button>
        <span class="text-[11px] font-mono px-1">{{ zoomPercent }}</span>
        <button type="button" :title="t('combatGridZoomIn')" data-testid="grid-zoom-in" @click="zoomBy(1.25)"><Plus class="h-3.5 w-3.5" /></button>
        <button v-if="isGm" type="button" :title="t('combatFogToggle')" :class="fogEnabled ? 'text-amber-300' : 'opacity-65'" data-testid="grid-toggle-fog" @click="fogEnabled = !fogEnabled"><EyeOff v-if="fogEnabled" class="h-3.5 w-3.5" /><Eye v-else class="h-3.5 w-3.5" /></button>
        <button v-if="currentToken" type="button" :title="t('combatGridCenterActive')" data-testid="grid-center-active" @click="centerOnCurrent"><Crosshair class="h-3.5 w-3.5" /></button>
        <button v-if="zoom !== 1" type="button" :title="t('combatGridResetView')" data-testid="grid-reset-view" @click="resetCamera"><Maximize2 class="h-3.5 w-3.5" /></button>
      </div>

      <!-- Hover Tactical Card -->
      <div v-if="hoveredToken" class="grid-hover-card">
        <div class="flex items-center justify-between gap-2 text-xs">
          <strong>{{ hoveredToken.name }}</strong>
          <span v-if="hoveredToken.armorClass !== undefined" class="font-mono text-[10px] opacity-80">AC {{ hoveredToken.armorClass }}</span>
        </div>
        <div class="text-[11px] font-mono opacity-90">
          HP {{ hoveredToken.hp }}/{{ hoveredToken.maxHp }}
          <template v-if="hoveredToken.tempHp"> (+{{ hoveredToken.tempHp }})</template>
        </div>
        <div v-if="hoveredToken.conditions.length" class="flex flex-wrap gap-1 pt-0.5">
          <span v-for="cond in hoveredToken.conditions" :key="cond" class="px-1.5 py-0.5 rounded bg-red-500/20 text-[10px]">
            {{ localizeCombatTerm(cond, t) }}
          </span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.grid-board { position: relative; border-radius: 14px; border: 1px solid var(--border-subtle); overflow: hidden; background: radial-gradient(circle at 50% 35%, #162230, #0a1017 78%); }
.grid-board.is-fullscreen { border-radius: 0; border: 0; width: 100%; height: 100%; }
.grid-fullbleed-backdrop { position: absolute; inset: 0; z-index: 0; background-size: cover; background-position: center; filter: blur(18px) brightness(0.38) saturate(0.85); transform: scale(1.08); pointer-events: none; }
.grid-board-frame { position: relative; z-index: 1; width: 100%; max-height: 62vh; overflow: hidden; }
/* --combat-dock-safe-bottom = occupied dock strip (dock height + gap), set on the fullscreen stage root. */
.grid-board-frame.is-fullscreen { max-height: none; height: calc(100% - var(--combat-dock-safe-bottom, 0px)); padding-top: calc(74px + env(safe-area-inset-top)); box-sizing: border-box; box-shadow: 0 12px 32px rgb(4 7 13 / 78%); border-bottom: 1px solid rgb(255 255 255 / 10%); }
.grid-board-svg { display: block; width: 100%; height: 100%; user-select: none; touch-action: none; }
.grid-board-svg.is-pannable { cursor: grab; }
.grid-bg { fill: #101924; }
.grid-lines { stroke: rgb(255 255 255 / 12%); stroke-width: 1; fill: none; }
.grid-lines-major { stroke: rgb(240 202 128 / 22%); stroke-width: 1.2; fill: none; }
.grid-coords text { fill: rgb(232 240 250 / 58%); font-size: 7.5px; font-family: monospace; text-shadow: 0 1px 2px rgba(0, 0, 0, 0.85); }
.grid-wall-casing { stroke: #070b10; stroke-width: 6; stroke-linecap: round; }
.grid-wall { stroke: #d7c09a; stroke-width: 2.8; stroke-linecap: round; }
.grid-move-line { stroke: #f5d896; stroke-width: 2; stroke-dasharray: 5 4; }
.grid-move-badge-bg { fill: rgb(12 20 30 / 92%); stroke: #e4b75e; stroke-width: 1; }
.grid-move-badge-text { fill: #ffe6aa; font-size: 8.5px; font-weight: 700; font-family: monospace; }
.grid-target-line { stroke: rgb(248 113 113 / 78%); stroke-width: 1.8; stroke-dasharray: 5 4; }
.grid-target-badge-bg { fill: rgb(28 10 14 / 88%); stroke: rgb(248 113 113 / 75%); stroke-width: 1; }
.grid-target-badge-text { fill: #fecaca; font-size: 8px; font-weight: 700; font-family: monospace; }
.grid-board-cam { position: absolute; right: 12px; top: 12px; display: inline-flex; align-items: center; gap: 3px; padding: 4px 6px; border-radius: 10px; background: rgb(10 16 24 / 82%); border: 1px solid rgb(224 192 128 / 28%); color: #eef3f8; backdrop-filter: blur(8px); }
.grid-board.is-fullscreen .grid-board-cam { top: calc(82px + env(safe-area-inset-top)); right: 12px; }
.grid-board-cam button { display: inline-grid; place-items: center; width: 24px; height: 24px; border-radius: 7px; background: transparent; color: inherit; cursor: pointer; }
@media (max-width: 767px) { .grid-board-cam button { width: 34px; height: 34px; } }
.grid-board-cam button:hover { background: rgb(255 255 255 / 12%); }
.grid-hover-card { position: absolute; left: 10px; bottom: 10px; max-width: 220px; padding: 8px 10px; border-radius: 10px; background: rgb(10 16 24 / 88%); border: 1px solid rgb(224 192 128 / 32%); color: #f0f5fa; backdrop-filter: blur(8px); pointer-events: none; display: grid; gap: 3px; }
.grid-board.is-fullscreen .grid-hover-card { left: 16px; bottom: 16px; }
</style>
