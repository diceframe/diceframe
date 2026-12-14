<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import type { CharacterPortrait, RulesetGridBoard } from '@/api/types'
import { apiBlob } from '@/api/client'
import { uploadedAvatarUrl } from '@/api/avatars'
import { generatedImageUrl } from '@/api/generatedImages'
import { fetchTacticalScene, type TacticalSceneEnvironment, type TacticalSceneLightProjection } from '@/api/tacticalScene'
import { useSceneAssetUrl } from '@/features/tactical-scene/useSceneAssetUrl'
import { columnLabel, hpBarColor, lightConePath, tokenInitials } from '@/features/tactical-scene/boardVisuals'
import { builtinPortraits, resolveBuiltinPortrait } from '@/utils/portraits'
import { useLocale } from '@/composables/useLocale'
import GridTerrainLayer from './GridTerrainLayer.vue'
import {
  gridCellKey, movePriceFt,
  type BattleToken, type DiagonalRule, type GridCell, type PlacementState,
} from './battleView'
import type { Floater } from './feedback'
import type { BattlefieldLabels } from './labels'

/**
 * Square-grid battlefield (workplan §6.14 / ROAD PR-5). Renders the server's
 * board snapshot and combat-owned cells; drag/click only emit a move intent
 * target cell — the server re-checks budget, occupancy and walls. The client
 * never writes coordinates and never merges scene projections.
 */
const props = defineProps<{
  gameKey?: string
  board: RulesetGridBoard
  tokens: BattleToken[]
  movementRemaining: number
  targetId: string
  selectableIds: string[]
  selectedCell: GridCell | null
  reachable: Set<string>
  canMove: boolean
  labels: BattlefieldLabels
  floaters?: Floater[]
  /**
   * Area placement (S0-GEO4 step 2). `armed` means the next click picks the
   * point; a chosen point keeps the template on screen after the picker closes.
   */
  placement?: PlacementState | null
  /**
   * Who the dry-run says this cast would touch (step 3), server-named. The ring
   * is drawn dashed on purpose: it is a prediction, not a settled fact.
   */
  previewAffected?: string[]
  /** The table's diagonal rule: the path label shows what the move costs. */
  diagonal?: DiagonalRule
}>()
const emit = defineEmits<{
  selectToken: [id: string]
  chooseCell: [cell: GridCell]
  pickCell: [cell: GridCell, atIntersection: boolean]
}>()

const uid = useId()
const { t } = useLocale()

// Optional display-only backdrop & lighting atmosphere from the bound tactical
// scene. Never affects coordinates or rules; falls back silently if unavailable.
const backdropPath = ref('')
// GM documents still carry `hidden`; seat projections omit hidden lights
// server-side and have no such field, hence the optional marker.
const sceneLights = ref<Array<TacticalSceneLightProjection & { hidden?: boolean }>>([])
const sceneEnvironment = ref<TacticalSceneEnvironment | null>(null)
const sceneDimensions = ref<{ width: number; height: number; offsetX: number; offsetY: number } | null>(null)
let backdropSeq = 0

watch(
  () => [props.gameKey || '', props.board.id || ''] as const,
  async ([key, sceneId]) => {
    const seq = ++backdropSeq
    backdropPath.value = ''
    sceneLights.value = []
    sceneEnvironment.value = null
    sceneDimensions.value = null
    if (!key || !sceneId) return
    try {
      const response = await fetchTacticalScene(key, sceneId)
      if (seq !== backdropSeq) return
      const scene = response?.scene
      backdropPath.value = scene?.background?.source_path || ''
      const lights = Object.values(scene?.placeables?.lights || {}) as Array<
        TacticalSceneLightProjection & { hidden?: boolean }
      >
      sceneLights.value = lights.filter(light => light.hidden !== true)
      sceneEnvironment.value = scene?.environment || null
      if (scene?.dimensions && scene.dimensions.width > 0 && scene.dimensions.height > 0) {
        sceneDimensions.value = {
          width: scene.dimensions.width,
          height: scene.dimensions.height,
          offsetX: scene.dimensions.offset_x || 0,
          offsetY: scene.dimensions.offset_y || 0,
        }
      }
    } catch {
      if (seq === backdropSeq) {
        backdropPath.value = ''
        sceneLights.value = []
        sceneEnvironment.value = null
        sceneDimensions.value = null
      }
    }
  },
  { immediate: true },
)
const { resolvedUrl: backdropUrl, failed: backdropFailed, markFailed: markBackdropFailed } = useSceneAssetUrl(
  backdropPath,
  () => props.gameKey,
)

const CELL = 40
const width = computed(() => props.board.width * CELL)
const height = computed(() => props.board.height * CELL)

// ---- viewport zoom / pan (default 1x, 0 pan keeps exact "0 0 W H" viewBox) ----
const MIN_ZOOM = 1
const MAX_ZOOM = 3.5
const zoom = ref(1)
const panX = ref(0)
const panY = ref(0)

function clampCamera(nextZoom: number, nextX: number, nextY: number) {
  const z = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, nextZoom))
  const vw = width.value / z
  const vh = height.value / z
  const maxX = Math.max(0, width.value - vw)
  const maxY = Math.max(0, height.value - vh)
  zoom.value = z
  panX.value = Math.min(maxX, Math.max(0, nextX))
  panY.value = Math.min(maxY, Math.max(0, nextY))
}

function resetCamera() {
  zoom.value = 1
  panX.value = 0
  panY.value = 0
}

function zoomBy(factor: number) {
  const vw = width.value / zoom.value
  const vh = height.value / zoom.value
  const cx = panX.value + vw / 2
  const cy = panY.value + vh / 2
  const nextZ = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom.value * factor))
  const nextVw = width.value / nextZ
  const nextVh = height.value / nextZ
  clampCamera(nextZ, cx - nextVw / 2, cy - nextVh / 2)
}

function centerOnCurrent() {
  const acting = currentToken.value
  if (!acting) {
    resetCamera()
    return
  }
  const box = tokenBox(acting)
  const targetZoom = Math.max(zoom.value, Math.min(2.2, Math.max(1.4, Math.max(props.board.width, props.board.height) / 10)))
  const vw = width.value / targetZoom
  const vh = height.value / targetZoom
  clampCamera(targetZoom, box.cx - vw / 2, box.cy - vh / 2)
}

const currentViewBox = computed(() => {
  const vw = width.value / zoom.value
  const vh = height.value / zoom.value
  return { x: panX.value, y: panY.value, w: vw, h: vh }
})

const viewBox = computed(() => {
  if (zoom.value === 1 && panX.value === 0 && panY.value === 0) {
    return `0 0 ${width.value} ${height.value}`
  }
  const vb = currentViewBox.value
  return `${vb.x.toFixed(2)} ${vb.y.toFixed(2)} ${vb.w.toFixed(2)} ${vb.h.toFixed(2)}`
})

const frameStyle = computed(() => ({ aspectRatio: `${width.value} / ${height.value}` }))
const zoomPercent = computed(() => `${Math.round(zoom.value * 100)}%`)

watch(() => `${props.board.id}:${props.board.width}x${props.board.height}`, () => {
  resetCamera()
})

// ---- grid lines & coordinate ticks ----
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

// ---- mapped scene atmosphere lights (display only) ----
const mappedLights = computed(() => {
  const dim = sceneDimensions.value
  if (!dim || !sceneLights.value.length) return []
  const sx = width.value / dim.width
  const sy = height.value / dim.height
  const sr = (sx + sy) / 2
  return sceneLights.value
    .filter(light => light.radius.dim > 0 || light.radius.bright > 0)
    .map((light, index) => {
      const cx = (light.position.x - dim.offsetX) * sx
      const cy = (light.position.y - dim.offsetY) * sy
      const rDim = light.radius.dim * sr
      const rBright = light.radius.bright * sr
      const maxR = Math.max(rDim, rBright, 1)
      const isCone = light.angle > 0 && light.angle < 360
      return {
        id: light.canonical_id,
        cx,
        cy,
        rDim,
        rBright,
        maxR,
        color: light.color || '#ffd27f',
        dimOpacity: 0.16 * Math.min(1, Math.max(0, light.intensity)),
        brightOpacity: 0.32 * Math.min(1, Math.max(0, light.intensity)),
        isCone,
        clipId: `gb-light-cone-${uid}-${index}`,
        conePath: isCone ? lightConePath(cx, cy, maxR * 1.05, light.rotation, light.angle) : '',
      }
    })
})

const darknessOpacity = computed(() => {
  const env = sceneEnvironment.value
  if (!env || env.global_illumination) return 0
  return Math.min(1, Math.max(0, env.darkness)) * 0.55
})

// ---- portrait URL resolution for combat tokens (display only) ----
const portraitUrls = ref<Record<string, string>>({})
const portraitFailed = ref(new Set<string>())
const ownedBlobUrls = new Set<string>()
let portraitLoadSeq = 0

function builtinPortraitUrl(portrait?: CharacterPortrait | null): string {
  if (!portrait || portrait.kind !== 'builtin' || !portrait.id) return ''
  const [storedRule, rawIndex] = String(portrait.id).split(':')
  const options = builtinPortraits(storedRule)
  const index = Number(rawIndex)
  if (!Number.isInteger(index) || index < 0 || index >= options.length) return ''
  return resolveBuiltinPortrait(portrait).image
}

// Revoke object URLs that the next portrait set no longer references. Without
// this, every combat refresh (new generated portrait, token change, …) leaks a
// blob until the whole HUD unmounts.
function commitPortraitUrls(next: Record<string, string>, seq: number) {
  if (seq !== portraitLoadSeq) return
  portraitUrls.value = { ...next }
  const referenced = new Set<string>()
  for (const url of Object.values(next)) {
    if (url.startsWith('blob:')) {
      ownedBlobUrls.add(url)
      referenced.add(url)
    }
  }
  for (const url of [...ownedBlobUrls]) {
    if (!referenced.has(url)) {
      URL.revokeObjectURL(url)
      ownedBlobUrls.delete(url)
    }
  }
}

async function resolvePortraitUrls(tokens: BattleToken[]) {
  const seq = ++portraitLoadSeq
  const next: Record<string, string> = {}
  const asyncLoads: Array<Promise<void>> = []

  for (const token of tokens) {
    const p = token.portrait
    if (!p?.kind) continue
    if (p.kind === 'builtin') {
      const url = builtinPortraitUrl(p)
      if (url) next[token.id] = url
      continue
    }
    if (p.kind === 'upload' && p.asset_id) {
      asyncLoads.push(
        uploadedAvatarUrl(p.asset_id)
          .then(url => {
            // A stale upload URL comes from the shared avatar cache; another
            // live consumer may still own it, so just drop it here.
            if (seq === portraitLoadSeq && url) next[token.id] = url
          })
          .catch(() => {}),
      )
    } else if (p.kind === 'generated' && p.asset_id) {
      asyncLoads.push(
        generatedImageUrl(p.asset_id)
          .then(url => {
            if (seq !== portraitLoadSeq) {
              if (url.startsWith('blob:')) URL.revokeObjectURL(url)
              return
            }
            if (url) next[token.id] = url
          })
          .catch(() => {}),
      )
    } else if (p.kind === 'plugin' && p.plugin_id && p.path) {
      const path = p.path.split('/').filter(Boolean).map(encodeURIComponent).join('/')
      asyncLoads.push(
        apiBlob(`/plugins/assets/${encodeURIComponent(p.plugin_id)}/${path}`)
          .then(async res => {
            const url = URL.createObjectURL(await res.blob())
            if (seq !== portraitLoadSeq) {
              URL.revokeObjectURL(url)
              return
            }
            next[token.id] = url
          })
          .catch(() => {}),
      )
    }
  }

  // Keep the synchronous (builtin) portraits visible while async loads run,
  // but only prune once the final set is authoritative.
  portraitUrls.value = { ...next }
  if (!asyncLoads.length) {
    commitPortraitUrls(next, seq)
    return
  }
  await Promise.all(asyncLoads)
  commitPortraitUrls(next, seq)
}

watch(
  () => props.tokens.map(tok => `${tok.id}:${tok.portrait?.kind || ''}:${tok.portrait?.id || tok.portrait?.asset_id || tok.portrait?.path || ''}`).join('|'),
  () => { void resolvePortraitUrls(props.tokens) },
  { immediate: true },
)

onBeforeUnmount(() => {
  portraitLoadSeq += 1
  for (const url of ownedBlobUrls) URL.revokeObjectURL(url)
  ownedBlobUrls.clear()
})

function tokenPortrait(tokenId: string): string {
  const url = portraitUrls.value[tokenId] || ''
  if (!url || portraitFailed.value.has(`${tokenId}|${url}`)) return ''
  return url
}

function markPortraitFailed(tokenId: string, url: string) {
  portraitFailed.value.add(`${tokenId}|${url}`)
}

const reachableCells = computed(() => Array.from(props.reachable).map((key) => {
  const [x, y] = key.split(',').map(Number)
  return { key, x: x!, y: y! }
}))

// ---- area placement layer (S0-GEO4 step 2) -------------------------------
//
// Every cell is a target, not just the reachable ones: a fireball may land on
// empty floor. Cells carry `data-place-cell` rather than `data-cell` so the move
// picker and this one can never be confused for each other in tests or by a
// stray selector.
const placementCells = computed(() => {
  if (!props.placement?.armed) return []
  const cells: Array<{ key: string; x: number; y: number }> = []
  for (let y = 0; y < props.board.height; y += 1) {
    for (let x = 0; x < props.board.width; x += 1) {
      cells.push({ key: gridCellKey(x, y), x, y })
    }
  }
  return cells
})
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
  // `polygon` takes "x,y x,y ..." in the same user units as the other shapes,
  // which here means cells scaled by CELL.
  return overlay.points.map(point => `${point.x * CELL},${point.y * CELL}`).join(' ')
})
const originMark = computed(() => {
  const point = props.placement?.origin
  return point ? { x: point.x * CELL, y: point.y * CELL } : null
})

function onPlaceClick(e: MouseEvent, cell: GridCell): void {
  // 平移棋盘后松手会带一个 click（与移动格同一个坑）：那一下是"拖动结束"，
  // 不是"把球放这儿"。`onCellClick` 用同一段时间窗吞掉它。
  if (Date.now() - lastDragEnd < 250) return
  // Shift asks for the grid intersection (`.0`); plain click the cell centre
  // (`.5`). Which is a placement rule, so the hook applies the offset.
  emit('pickCell', { x: cell.x, y: cell.y }, e.shiftKey)
}

function onPlaceEnter(e: KeyboardEvent, cell: GridCell): void {
  // 与移动格一样可按：Enter 取格心，Shift+Enter 取交点。
  emit('pickCell', { x: cell.x, y: cell.y }, e.shiftKey)
}

const walls = computed(() => props.board.walls || [])
const currentToken = computed(() => props.tokens.find(tok => tok.isCurrent) || null)

function tokenHue(token: BattleToken): number {
  let hash = 0
  for (const char of token.name) hash = (hash * 31 + char.codePointAt(0)!) % 360
  const hue = token.side === 'enemy' ? 352 + (hash % 20) - 10 : 196 + (hash % 64)
  return ((hue % 360) + 360) % 360
}

function tokenBox(token: BattleToken) {
  const w = (token.footprint?.w ?? 1) * CELL
  const h = (token.footprint?.h ?? 1) * CELL
  const x = token.coord.x * CELL
  const y = (token.coord.y ?? 0) * CELL
  return { x, y, w, h, cx: x + w / 2, cy: y + h / 2, r: Math.min(w, h) * 0.39 }
}

function initials(name: string): string {
  return tokenInitials(name)
}

function shortName(name: string): string {
  const trimmed = name.trim()
  return trimmed.length > 10 ? `${trimmed.slice(0, 9)}…` : trimmed
}

function floatersFor(id: string): Floater[] {
  return (props.floaters || []).filter(item => item.targetId === id)
}

// 预览名单是服务端给的 id，这里只做"画不画环"的查表，不判断谁该在里面。
const previewIds = computed(() => new Set(props.previewAffected || []))

// Precompute per-token geometry, sanitised clip ids and derived labels once per
// render instead of re-running tokenBox()/replace() dozens of times per token
// inside the template.
const tokenItems = computed(() => props.tokens.map(token => {
  const box = tokenBox(token)
  return {
    token,
    box,
    clipId: `gb-tok-clip-${uid}-${token.id.replace(/[^a-zA-Z0-9_-]/g, '_')}`,
    hue: tokenHue(token),
    initials: initials(token.name),
    shortName: shortName(token.name),
    portraitUrl: tokenPortrait(token.id),
    floaters: floatersFor(token.id),
  }
}))

function cellLabel(cell: GridCell): string {
  return t('dndGridCell', { x: cell.x, y: cell.y })
}

// ---- hover state for tactical preview & token info card ----
const hoveredCell = ref<GridCell | null>(null)
const hoveredTokenId = ref<string>('')
const hoveredToken = computed(() => props.tokens.find(tok => tok.id === hoveredTokenId.value) || null)

// ---- pointer interaction: tap selects a target, drag moves acting token, pan when zoomed ----
const svgEl = ref<SVGSVGElement | null>(null)
interface DragState {
  tokenId: string
  startX: number
  startY: number
  draggable: boolean
  active: boolean
  cell: GridCell | null
}
interface PanState {
  startX: number
  startY: number
  originPanX: number
  originPanY: number
  moved: boolean
}
const drag = ref<DragState | null>(null)
let panDrag: PanState | null = null
let lastDragEnd = 0

function cellFromEvent(e: { clientX: number; clientY: number }): GridCell | null {
  const svg = svgEl.value
  if (!svg) return null
  const rect = svg.getBoundingClientRect()
  if (!rect.width || !rect.height) return null
  const vb = currentViewBox.value
  const worldX = vb.x + ((e.clientX - rect.left) / rect.width) * vb.w
  const worldY = vb.y + ((e.clientY - rect.top) / rect.height) * vb.h
  const x = Math.floor(worldX / CELL)
  const y = Math.floor(worldY / CELL)
  if (x < 0 || y < 0 || x >= props.board.width || y >= props.board.height) return null
  return { x, y }
}

function onBoardPointerDown(e: PointerEvent): void {
  if (zoom.value <= 1 && e.button !== 1) return
  panDrag = {
    startX: e.clientX,
    startY: e.clientY,
    originPanX: panX.value,
    originPanY: panY.value,
    moved: false,
  }
  try {
    svgEl.value?.setPointerCapture(e.pointerId)
  } catch {
    // Synthetic events may not support capture.
  }
}

function onTokenPointerDown(e: PointerEvent, token: BattleToken): void {
  e.stopPropagation()
  drag.value = {
    tokenId: token.id,
    startX: e.clientX,
    startY: e.clientY,
    draggable: props.canMove && token.isCurrent,
    active: false,
    cell: null,
  }
  try {
    svgEl.value?.setPointerCapture(e.pointerId)
  } catch {
    // Synthetic events may not support capture; tap/drag still resolve on up.
  }
}

function onPointerMove(e: PointerEvent): void {
  if (panDrag) {
    const svg = svgEl.value
    const rect = svg?.getBoundingClientRect()
    const dx = e.clientX - panDrag.startX
    const dy = e.clientY - panDrag.startY
    if (!panDrag.moved && Math.hypot(dx, dy) > 4) panDrag.moved = true
    if (panDrag.moved && rect?.width && rect.height) {
      const vb = currentViewBox.value
      clampCamera(
        zoom.value,
        panDrag.originPanX - (dx / rect.width) * vb.w,
        panDrag.originPanY - (dy / rect.height) * vb.h,
      )
    }
    return
  }
  const state = drag.value
  if (!state || !state.draggable) return
  const moved = Math.hypot(e.clientX - state.startX, e.clientY - state.startY) > 6
  drag.value = { ...state, active: state.active || moved, cell: cellFromEvent(e) }
}

function onPointerUp(): void {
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
  // A drag that ended over a cell already emitted; swallow the trailing click.
  if (Date.now() - lastDragEnd < 250) return
  if (!props.canMove || !props.reachable.has(gridCellKey(cell.x, cell.y))) return
  emit('chooseCell', { x: cell.x, y: cell.y })
}

function onWheel(e: WheelEvent): void {
  const svg = svgEl.value
  const rect = svg?.getBoundingClientRect()
  const factor = Math.exp(-e.deltaY * 0.002)
  const nextZ = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom.value * factor))
  // At a zoom boundary the page keeps its native scroll; only swallow the
  // wheel event when the view actually zooms.
  if (nextZ === zoom.value) return
  e.preventDefault()
  if (!rect?.width || !rect.height) {
    clampCamera(nextZ, panX.value, panY.value)
    return
  }
  const rx = (e.clientX - rect.left) / rect.width
  const ry = (e.clientY - rect.top) / rect.height
  const vb = currentViewBox.value
  const worldX = vb.x + rx * vb.w
  const worldY = vb.y + ry * vb.h
  const nextW = width.value / nextZ
  const nextH = height.value / nextZ
  clampCamera(nextZ, worldX - rx * nextW, worldY - ry * nextH)
}

onMounted(() => {
  svgEl.value?.addEventListener('wheel', onWheel, { passive: false })
})
onBeforeUnmount(() => {
  svgEl.value?.removeEventListener('wheel', onWheel)
})

const ghost = computed(() => {
  const state = drag.value
  if (!state?.active || !state.cell) return null
  const mover = props.tokens.find(token => token.id === state.tokenId)
  if (!mover) return null
  const box = tokenBox({ ...mover, coord: { x: state.cell.x, y: state.cell.y } })
  const valid = props.reachable.has(gridCellKey(state.cell.x, state.cell.y))
  return { ...box, hue: tokenHue(mover), name: mover.name, valid }
})

// Move path preview from the acting token to the dragged / hovered / selected reachable cell.
const movePreview = computed(() => {
  if (!props.canMove) return null
  const acting = currentToken.value
  if (!acting) return null
  let dest: GridCell | null = null
  if (drag.value?.active && drag.value.cell && props.reachable.has(gridCellKey(drag.value.cell.x, drag.value.cell.y))) {
    dest = drag.value.cell
  } else if (hoveredCell.value && props.reachable.has(gridCellKey(hoveredCell.value.x, hoveredCell.value.y))) {
    dest = hoveredCell.value
  } else if (props.selectedCell && props.reachable.has(gridCellKey(props.selectedCell.x, props.selectedCell.y))) {
    dest = props.selectedCell
  }
  if (!dest) return null
  const from = tokenBox(acting)
  const to = tokenBox({ ...acting, coord: { x: dest.x, y: dest.y } })
  if (Math.hypot(to.cx - from.cx, to.cy - from.cy) < 2) return null
  const dist = movePriceFt(acting.coord, dest, props.board.cell_size || 5, props.diagonal || {})
  return {
    x1: from.cx,
    y1: from.cy,
    x2: to.cx,
    y2: to.cy,
    mx: (from.cx + to.cx) / 2,
    my: (from.cy + to.cy) / 2,
    label: `${dist} ${props.labels.feet}`,
  }
})

// Unique SVG defs IDs
const bgPatternId = computed(() => `gb-tex-${uid}`)
const vignetteId = computed(() => `gb-vig-${uid}`)
const glossId = computed(() => `gb-gloss-${uid}`)
const dimMaskId = computed(() => `gb-dim-m-${uid}`)
const brightMaskId = computed(() => `gb-bright-m-${uid}`)
const dimGradId = computed(() => `gb-dim-g-${uid}`)
const brightGradId = computed(() => `gb-bright-g-${uid}`)
const darkMaskId = computed(() => `gb-dark-m-${uid}`)
const darkCutGradId = computed(() => `gb-dark-cut-${uid}`)
</script>

<template>
  <div class="grid-board" data-testid="grid-board">
    <div class="grid-board-frame" :style="frameStyle">
      <svg
        ref="svgEl"
        :viewBox="viewBox"
        class="grid-board-svg"
        :class="{ 'is-pannable': zoom > 1 }"
        role="img"
        :aria-label="t('dndGridBoard')"
        preserveAspectRatio="xMidYMid meet"
        data-testid="grid-board-svg"
        @pointerdown="onBoardPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="onPointerUp"
      >
        <defs>
          <pattern :id="bgPatternId" width="40" height="40" patternUnits="userSpaceOnUse">
            <rect width="40" height="40" fill="none" />
            <circle cx="20" cy="20" r="0.9" fill="#c7a362" fill-opacity="0.1" />
          </pattern>
          <radialGradient :id="vignetteId" cx="50%" cy="48%" r="68%">
            <stop offset="56%" stop-color="#000000" stop-opacity="0" />
            <stop offset="100%" stop-color="#000000" stop-opacity="0.46" />
          </radialGradient>
          <radialGradient :id="glossId" cx="32%" cy="24%" r="72%">
            <stop offset="0%" stop-color="#ffffff" stop-opacity="0.34" />
            <stop offset="52%" stop-color="#ffffff" stop-opacity="0.04" />
            <stop offset="100%" stop-color="#000000" stop-opacity="0.38" />
          </radialGradient>
          <radialGradient :id="dimGradId" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#ffffff" stop-opacity="1" />
            <stop offset="55%" stop-color="#ffffff" stop-opacity="0.55" />
            <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
          </radialGradient>
          <radialGradient :id="brightGradId" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#ffffff" stop-opacity="1" />
            <stop offset="60%" stop-color="#ffffff" stop-opacity="0.8" />
            <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
          </radialGradient>
          <mask :id="dimMaskId" maskContentUnits="objectBoundingBox">
            <rect x="0" y="0" width="1" height="1" :fill="`url(#${dimGradId})`" />
          </mask>
          <mask :id="brightMaskId" maskContentUnits="objectBoundingBox">
            <rect x="0" y="0" width="1" height="1" :fill="`url(#${brightGradId})`" />
          </mask>
          <radialGradient :id="darkCutGradId" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#000000" stop-opacity="0.95" />
            <stop offset="60%" stop-color="#000000" stop-opacity="0.6" />
            <stop offset="100%" stop-color="#000000" stop-opacity="0" />
          </radialGradient>
          <mask v-if="darknessOpacity > 0" :id="darkMaskId">
            <rect :width="width" :height="height" fill="#ffffff" />
            <g v-for="light in mappedLights" :key="`cut-${light.id}`" :clip-path="light.isCone ? `url(#${light.clipId})` : undefined">
              <circle :cx="light.cx" :cy="light.cy" :r="light.maxR" :fill="`url(#${darkCutGradId})`" />
            </g>
          </mask>
          <clipPath v-for="light in mappedLights.filter(l => l.isCone)" :key="`lc-${light.id}`" :id="light.clipId">
            <path :d="light.conePath" />
          </clipPath>
          <clipPath v-for="item in tokenItems" :key="`tc-${item.token.id}`" :id="item.clipId">
            <circle :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r" />
          </clipPath>
        </defs>

        <!-- Tabletop slate base + subtle texture -->
        <rect class="grid-bg" :width="width" :height="height" />
        <rect :width="width" :height="height" :fill="`url(#${bgPatternId})`" pointer-events="none" />

        <image
          v-if="backdropUrl && !backdropFailed"
          class="grid-backdrop"
          :href="backdropUrl"
          x="0"
          y="0"
          :width="width"
          :height="height"
          preserveAspectRatio="none"
          data-testid="grid-board-backdrop"
          @error="markBackdropFailed"
        />

        <!-- Scene atmosphere: darkness + feathered light pools -->
        <rect
          v-if="darknessOpacity > 0"
          :width="width"
          :height="height"
          fill="#050810"
          :opacity="darknessOpacity"
          :mask="`url(#${darkMaskId})`"
          pointer-events="none"
        />
        <g v-if="mappedLights.length" class="grid-lights" pointer-events="none">
          <g
            v-for="light in mappedLights"
            :key="light.id"
            :clip-path="light.isCone ? `url(#${light.clipId})` : undefined"
          >
            <circle v-if="light.rDim > 0" :cx="light.cx" :cy="light.cy" :r="light.rDim" :fill="light.color" :opacity="light.dimOpacity" :mask="`url(#${dimMaskId})`" />
            <circle v-if="light.rBright > 0" :cx="light.cx" :cy="light.cy" :r="light.rBright" :fill="light.color" :opacity="light.brightOpacity" :mask="`url(#${brightMaskId})`" />
          </g>
        </g>

        <!-- Vignette framing -->
        <rect :width="width" :height="height" :fill="`url(#${vignetteId})`" pointer-events="none" />

        <!-- Two-tier tactical grid lines + edge coordinates -->
        <path class="grid-lines" :d="minorGridPath" vector-effect="non-scaling-stroke" />
        <path class="grid-lines-major" :d="majorGridPath" vector-effect="non-scaling-stroke" />
        <GridTerrainLayer :board="board" :cell-size="CELL" />
        <g class="grid-coords" pointer-events="none">
          <text v-for="col in coordCols" :key="`gc-${col.label}`" :x="col.x" y="9" text-anchor="middle">{{ col.label }}</text>
          <text v-for="row in coordRows" :key="`gr-${row.label}`" x="7" :y="row.y + 3" text-anchor="middle">{{ row.label }}</text>
        </g>

        <!-- Reachable movement tiles -->
        <rect
          v-for="cell in reachableCells"
          :key="`reach-${cell.key}`"
          class="grid-cell-reachable"
          :class="{ selected: selectedCell && selectedCell.x === cell.x && selectedCell.y === cell.y }"
          :x="cell.x * CELL + 2"
          :y="cell.y * CELL + 2"
          :width="CELL - 4"
          :height="CELL - 4"
          rx="5"
          :data-cell="cell.key"
          :role="canMove ? 'button' : undefined"
          :tabindex="canMove ? 0 : undefined"
          :aria-label="cellLabel(cell)"
          @click="onCellClick(cell)"
          @keydown.enter="onCellClick(cell)"
          @pointerenter="hoveredCell = { x: cell.x, y: cell.y }"
          @pointerleave="hoveredCell = null"
        />

        <rect
          v-if="selectedCell"
          class="grid-cell-selected"
          :x="selectedCell.x * CELL + 1.5"
          :y="selectedCell.y * CELL + 1.5"
          :width="CELL - 3"
          :height="CELL - 3"
          rx="6"
        />

        <!-- Dual-stroke architectural walls -->
        <line
          v-for="(wall, index) in walls"
          :key="`wall-casing-${index}`"
          class="grid-wall-casing"
          :x1="wall.x0 * CELL"
          :y1="wall.y0 * CELL"
          :x2="wall.x1 * CELL"
          :y2="wall.y1 * CELL"
        />
        <line
          v-for="(wall, index) in walls"
          :key="`wall-${index}`"
          class="grid-wall"
          :x1="wall.x0 * CELL"
          :y1="wall.y0 * CELL"
          :x2="wall.x1 * CELL"
          :y2="wall.y1 * CELL"
        />
        <g class="grid-wall-joints" pointer-events="none">
          <template v-for="(wall, index) in walls" :key="`wj-${index}`">
            <circle :cx="wall.x0 * CELL" :cy="wall.y0 * CELL" r="2.2" />
            <circle :cx="wall.x1 * CELL" :cy="wall.y1 * CELL" r="2.2" />
          </template>
        </g>

        <!-- Dashed tactical move path + distance badge -->
        <g v-if="movePreview" class="grid-move-preview" pointer-events="none" data-testid="grid-move-preview">
          <line :x1="movePreview.x1" :y1="movePreview.y1" :x2="movePreview.x2" :y2="movePreview.y2" class="grid-move-line-shadow" />
          <line :x1="movePreview.x1" :y1="movePreview.y1" :x2="movePreview.x2" :y2="movePreview.y2" class="grid-move-line" />
          <circle :cx="movePreview.x2" :cy="movePreview.y2" r="3.5" class="grid-move-end" />
          <g :transform="`translate(${movePreview.mx}, ${movePreview.my})`">
            <rect x="-22" y="-8.5" width="44" height="17" rx="8.5" class="grid-move-badge-bg" />
            <text text-anchor="middle" dominant-baseline="central" class="grid-move-badge-text">{{ movePreview.label }}</text>
          </g>
        </g>

        <!-- Drag ghost preview -->
        <g v-if="ghost" class="grid-ghost" :class="{ invalid: !ghost.valid }" :style="{ '--ghost-hue': ghost.hue }">
          <circle :cx="ghost.cx" :cy="ghost.cy" :r="ghost.r" />
          <text :x="ghost.cx" :y="ghost.cy">{{ initials(ghost.name) }}</text>
        </g>

        <!-- VTT Combat Tokens -->
        <g
          v-for="item in tokenItems"
          :key="item.token.id"
          class="grid-token"
          :class="{ current: item.token.isCurrent, targeted: item.token.id === targetId, defeated: item.token.isDefeated, dying: item.token.isDying, own: item.token.isOwn, enemy: item.token.side === 'enemy', 'zone-affected': item.token.zoneIds.length > 0 }"
          :style="{ '--token-hue': item.hue }"
          :data-token="item.token.id"
          role="button"
          :tabindex="selectableIds.includes(item.token.id) ? 0 : -1"
          :aria-label="labels.selectTarget(item.token.name)"
          @pointerdown="onTokenPointerDown($event, item.token)"
          @pointerenter="hoveredTokenId = item.token.id"
          @pointerleave="hoveredTokenId === item.token.id && (hoveredTokenId = '')"
          @keydown.enter="emit('selectToken', item.token.id)"
        >
          <title>{{ item.token.name }} · {{ labels.hp }} {{ item.token.hp }}/{{ item.token.maxHp }}</title>

          <!-- S0-GEO2: 真实受区域影响的单位（服务器按单位级判定算好，不是"在模板内"） -->
          <circle
            v-if="item.token.zoneIds.length"
            class="grid-token-zone-ring"
            :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 7"
          />

          <!-- S0-GEO4 step 3: 预览会罩住谁。虚线，因为它是预测而不是结算事实。 -->
          <circle
            v-if="previewIds.has(item.token.id)"
            class="grid-token-preview-ring"
            :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 10"
          />

          <!-- Current turn aura + rotating ring -->
          <circle v-if="item.token.isCurrent" class="grid-token-current-aura" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 6" />
          <circle v-if="item.token.isCurrent" class="grid-token-current-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 4" />

          <!-- Targeted reticle ring with 4 cardinal ticks -->
          <g v-if="item.token.id === targetId" class="grid-token-target-group" pointer-events="none">
            <circle class="grid-token-target-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r + 3.5" />
            <path
              class="grid-token-target-ticks"
              :d="`M${item.box.cx} ${item.box.cy - item.box.r - 6}V${item.box.cy - item.box.r - 1.5}`
                + ` M${item.box.cx} ${item.box.cy + item.box.r + 1.5}V${item.box.cy + item.box.r + 6}`
                + ` M${item.box.cx - item.box.r - 6} ${item.box.cy}H${item.box.cx - item.box.r - 1.5}`
                + ` M${item.box.cx + item.box.r + 1.5} ${item.box.cy}H${item.box.cx + item.box.r + 6}`"
            />
          </g>

          <!-- Grounded contact shadow -->
          <ellipse
            class="grid-token-shadow"
            :cx="item.box.cx"
            :cy="item.box.cy + 2"
            :rx="item.box.r * 0.96"
            :ry="item.box.r * 0.88"
          />

          <!-- Portrait artwork or spherical medallion -->
          <template v-if="item.portraitUrl">
            <image
              :href="item.portraitUrl"
              :x="item.box.cx - item.box.r"
              :y="item.box.cy - item.box.r"
              :width="item.box.r * 2"
              :height="item.box.r * 2"
              :clip-path="`url(#${item.clipId})`"
              preserveAspectRatio="xMidYMid slice"
              @error="markPortraitFailed(item.token.id, item.portraitUrl)"
            />
            <circle class="grid-token-portrait-ring" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r" />
          </template>
          <template v-else>
            <circle class="grid-token-body" :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r" />
            <circle :cx="item.box.cx" :cy="item.box.cy" :r="item.box.r" :fill="`url(#${glossId})`" pointer-events="none" />
            <text class="grid-token-initial" :x="item.box.cx" :y="item.box.cy">{{ item.initials }}</text>
          </template>

          <!-- Inner rim sheen -->
          <circle class="grid-token-inner-rim" :cx="item.box.cx" :cy="item.box.cy" :r="Math.max(2, item.box.r - 1.5)" />

          <!-- Condition count pill (top-right corner) -->
          <g v-if="item.token.conditions.length && !item.token.isDefeated" class="grid-token-cond" pointer-events="none">
            <circle :cx="item.box.cx + item.box.r * 0.72" :cy="item.box.cy - item.box.r * 0.72" r="5.5" class="grid-token-cond-bg" />
            <text :x="item.box.cx + item.box.r * 0.72" :y="item.box.cy - item.box.r * 0.72" text-anchor="middle" dominant-baseline="central" class="grid-token-cond-text">{{ item.token.conditions.length }}</text>
          </g>

          <!-- HP bar with dark track & threshold color -->
          <rect
            class="grid-token-hp-track"
            :x="item.box.cx - item.box.r"
            :y="item.box.cy + item.box.r + 1.5"
            :width="item.box.r * 2"
            :height="4"
            rx="2"
          />
          <rect
            class="grid-token-hp"
            :x="item.box.cx - item.box.r + 0.5"
            :y="item.box.cy + item.box.r + 2"
            :width="Math.max(0, (item.box.r * 2 - 1) * item.token.hpRatio)"
            :height="3"
            rx="1.5"
            :style="{ fill: hpBarColor(item.token.hpRatio) }"
          />

          <!-- Crisp compact nameplate -->
          <g class="grid-token-label" pointer-events="none" :transform="`translate(${item.box.cx}, ${item.box.cy + item.box.r + 11.5})`">
            <rect
              :x="-Math.max(16, item.shortName.length * 3.4 + 6)"
              y="-5"
              :width="Math.max(32, item.shortName.length * 6.8 + 12)"
              height="10"
              rx="3.5"
              class="grid-token-label-bg"
            />
            <text text-anchor="middle" dominant-baseline="central" class="grid-token-label-text">{{ item.shortName }}</text>
          </g>

          <!-- Animated combat floaters -->
          <text
            v-for="floater in item.floaters"
            :key="floater.key"
            class="grid-floater"
            :class="`kind-${floater.kind}`"
            :x="item.box.cx"
            :y="item.box.cy - item.box.r - 5 - floater.slot * 12"
          >{{ floater.text }}</text>
        </g>

        <!-- Area placement: pick a point, then keep the template on screen.
             Above the tokens so a cast may land on a creature's cell; the tile
             fill is translucent so the tokens under it stay readable. -->
        <g v-if="placement" class="grid-placement" data-testid="grid-placement-layer">
          <rect
            v-for="cell in placementCells"
            :key="`place-${cell.key}`"
            class="grid-placement-cell"
            :x="cell.x * CELL"
            :y="cell.y * CELL"
            :width="CELL"
            :height="CELL"
            :data-place-cell="cell.key"
            :aria-label="cellLabel(cell)"
            role="button"
            tabindex="0"
            @click="onPlaceClick($event, cell)"
            @keydown.enter="onPlaceEnter($event, cell)"
          />
          <g class="grid-placement-area" pointer-events="none">
            <circle
              v-if="areaCircle"
              :cx="areaCircle.cx * CELL"
              :cy="areaCircle.cy * CELL"
              :r="areaCircle.r * CELL"
            />
            <rect
              v-else-if="areaRect"
              :x="areaRect.x * CELL"
              :y="areaRect.y * CELL"
              :width="areaRect.w * CELL"
              :height="areaRect.h * CELL"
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
      </svg>

      <!-- Floating glass camera toolbar -->
      <div class="grid-board-cam-controls" :aria-label="t('dndGridBoard')">
        <button type="button" :title="t('dndGridZoomOut')" data-testid="grid-zoom-out" @click="zoomBy(0.8)">−</button>
        <span class="grid-board-cam-readout">{{ zoomPercent }}</span>
        <button type="button" :title="t('dndGridZoomIn')" data-testid="grid-zoom-in" @click="zoomBy(1.25)">+</button>
        <button v-if="currentToken" type="button" :title="t('dndGridCenterActive')" data-testid="grid-center-active" @click="centerOnCurrent">◎</button>
        <button v-if="zoom > 1" type="button" :title="t('dndGridResetView')" data-testid="grid-reset-view" @click="resetCamera">⤢</button>
      </div>

      <!-- Hover tactical stat card -->
      <div v-if="hoveredToken" class="grid-hover-card" :class="hoveredToken.side">
        <div class="grid-hover-head">
          <strong>{{ hoveredToken.name }}</strong>
          <span v-if="hoveredToken.armorClass !== undefined" class="grid-hover-ac">AC {{ hoveredToken.armorClass }}</span>
        </div>
        <div class="grid-hover-hp-row">
          <span>{{ labels.hp }} {{ hoveredToken.hp }}/{{ hoveredToken.maxHp }}</span>
          <span class="grid-hover-hp-bar">
            <i :style="{ width: `${Math.round(hoveredToken.hpRatio * 100)}%`, background: hpBarColor(hoveredToken.hpRatio) }" />
          </span>
        </div>
        <div v-if="hoveredToken.conditions.length" class="grid-hover-conds">
          <span v-for="cond in hoveredToken.conditions" :key="cond">{{ labels.condition(cond) }}</span>
        </div>
      </div>
    </div>
    <p class="grid-board-hint">{{ t('dndGridMoveHint') }}</p>
  </div>
</template>

<style scoped>
.grid-board {
  position: relative;
  border-radius: 16px;
  border: 1px solid color-mix(in srgb, var(--df-border, #806b46) 62%, rgba(210, 178, 112, .24));
  overflow: hidden;
  background: radial-gradient(circle at 50% 35%, #162230, #0a1017 78%);
  box-shadow: inset 0 0 64px rgba(0, 0, 0, .62), 0 14px 36px rgba(0, 0, 0, .42);
}
.grid-board-frame {
  position: relative;
  width: 100%;
  max-height: 64vh;
  overflow: hidden;
}
.grid-board-svg {
  display: block;
  width: 100%;
  height: 100%;
  touch-action: none;
  user-select: none;
  -webkit-user-select: none;
}
.grid-board-svg text {
  user-select: none;
  -webkit-user-select: none;
}
.grid-board-svg.is-pannable { cursor: grab; }
.grid-board-svg.is-pannable:active { cursor: grabbing; }

.grid-bg { fill: #0e1620; }
.grid-backdrop { opacity: .82; pointer-events: none; }
.grid-lights { mix-blend-mode: screen; }
.grid-lines { stroke: rgba(240, 216, 160, .14); stroke-width: 1; fill: none; }
.grid-lines-major { stroke: rgba(240, 216, 160, .28); stroke-width: 1.4; fill: none; }
.grid-coords text {
  fill: rgba(240, 216, 160, .48);
  font-size: 7px;
  font-family: var(--df-font-mono, monospace);
  font-weight: 700;
  paint-order: stroke;
  stroke: rgba(8, 12, 18, .85);
  stroke-width: 2px;
}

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

/* Area placement (S0-GEO4 step 2): the tile under the pointer is where the
   template would sit, so the whole board is a target while the picker is armed. */
.grid-placement-cell {
  fill: transparent;
  cursor: crosshair;
}
.grid-placement-cell:hover {
  fill: rgba(228, 183, 94, .16);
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


.grid-wall-casing {
  stroke: rgba(4, 7, 12, .85);
  stroke-width: 6.5;
  stroke-linecap: round;
  pointer-events: none;
}
.grid-wall {
  stroke: #e2bd6e;
  stroke-width: 3;
  stroke-linecap: round;
}
.grid-wall-joints circle {
  fill: #f0d8a0;
  stroke: rgba(6, 10, 16, .85);
  stroke-width: 0.8;
}

.grid-move-line-shadow {
  stroke: rgba(0, 0, 0, .7);
  stroke-width: 5;
  stroke-linecap: round;
}
.grid-move-line {
  stroke: #f4d284;
  stroke-width: 2;
  stroke-dasharray: 5 4;
  stroke-linecap: round;
}
.grid-move-end {
  fill: #f4d284;
  stroke: #0c121b;
  stroke-width: 1.2;
}
.grid-move-badge-bg {
  fill: rgba(9, 14, 22, .92);
  stroke: rgba(244, 210, 132, .85);
  stroke-width: 1;
}
.grid-move-badge-text {
  fill: #f8e5b4;
  font-size: 8.5px;
  font-family: var(--df-font-mono, monospace);
  font-weight: 700;
}

.grid-token { cursor: pointer; outline: none; }
.grid-token:focus { outline: none; }
.grid-token:focus-visible .grid-token-body,
.grid-token:focus-visible .grid-token-portrait-ring {
  stroke: #f5d896;
  stroke-width: 3;
}
.grid-token-shadow { fill: rgba(0, 0, 0, .5); pointer-events: none; }
.grid-token-body {
  fill: hsl(var(--token-hue) 46% 32%);
  stroke: hsl(var(--token-hue) 62% 66%);
  stroke-width: 2;
}
.grid-token-portrait-ring {
  fill: none;
  stroke: hsl(var(--token-hue) 62% 66%);
  stroke-width: 2.2;
  pointer-events: none;
}
.grid-token.own .grid-token-body,
.grid-token.own .grid-token-portrait-ring {
  stroke: #f0d8a0;
  stroke-width: 2.6;
}
.grid-token.enemy .grid-token-body,
.grid-token.enemy .grid-token-portrait-ring {
  stroke: #e87a6b;
}
.grid-token-inner-rim {
  fill: none;
  stroke: rgba(255, 255, 255, .28);
  stroke-width: 0.8;
  pointer-events: none;
}
.grid-token-initial {
  fill: #faf7ef;
  font-size: 12px;
  font-family: var(--df-font-title, serif);
  font-weight: 800;
  text-anchor: middle;
  dominant-baseline: central;
  paint-order: stroke;
  stroke: rgba(6, 10, 16, .72);
  stroke-width: 2px;
  pointer-events: none;
}
.grid-token-hp-track {
  fill: rgba(7, 11, 17, .88);
  stroke: rgba(255, 255, 255, .22);
  stroke-width: 0.6;
}
.grid-token-hp { transition: width .22s ease, fill .22s ease; }

.grid-token-label-bg {
  fill: rgba(7, 11, 17, .82);
  stroke: rgba(210, 178, 112, .32);
  stroke-width: 0.6;
}
.grid-token-label-text {
  fill: #f0eee5;
  font-size: 6.8px;
  font-weight: 600;
}
.grid-token-cond-bg {
  fill: #c77d2b;
  stroke: #0c121b;
  stroke-width: 1;
}
.grid-token-cond-text {
  fill: #fff8eb;
  font-size: 6.5px;
  font-weight: 800;
}

.grid-token.defeated { opacity: .38; filter: grayscale(0.7); }
.grid-token.dying .grid-token-body,
.grid-token.dying .grid-token-portrait-ring { stroke: #ff6b6b; stroke-dasharray: 3 2; }

.grid-token-current-aura {
  fill: none;
  stroke: #f0d8a0;
  stroke-width: 4;
  stroke-opacity: .26;
  animation: gridTurnPulse 2s ease-in-out infinite;
}
.grid-token-current-ring {
  fill: none;
  stroke: #f2cf7e;
  stroke-width: 1.8;
  stroke-dasharray: 4 3;
}
.grid-token-target-ring {
  fill: none;
  stroke: #ff7f7a;
  stroke-width: 1.8;
}
.grid-token-target-ticks {
  stroke: #ff9c96;
  stroke-width: 1.8;
  stroke-linecap: round;
}

.grid-ghost { opacity: .62; pointer-events: none; }
.grid-ghost.invalid { opacity: .32; }
.grid-ghost circle {
  fill: hsl(var(--ghost-hue) 46% 34%);
  stroke: #f0d8a0;
  stroke-width: 2;
  stroke-dasharray: 4 2;
}
.grid-ghost.invalid circle { stroke: #e66b5e; }
.grid-ghost text {
  fill: #faf7ef;
  font-size: 12px;
  font-weight: 800;
  text-anchor: middle;
  dominant-baseline: central;
}

.grid-floater {
  font-size: 11px;
  font-weight: 800;
  text-anchor: middle;
  fill: #ffd2cc;
  paint-order: stroke;
  stroke: rgba(8, 12, 18, .9);
  stroke-width: 2.5px;
  pointer-events: none;
  animation: gridFloaterRise .95s ease-out forwards;
}
.grid-floater.kind-heal { fill: #8ceea0; }
.grid-floater.kind-miss { fill: #a9bece; }

.grid-board-cam-controls {
  position: absolute;
  right: 10px;
  top: 10px;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border: 1px solid rgba(210, 178, 112, .28);
  border-radius: 9px;
  background: rgba(12, 19, 28, .82);
  backdrop-filter: blur(8px);
  box-shadow: 0 6px 18px rgba(0, 0, 0, .4);
}
.grid-board-cam-controls button {
  min-width: 24px;
  height: 24px;
  padding: 0 6px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: #e9e4d7;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}
.grid-board-cam-controls button:hover {
  border-color: rgba(240, 216, 160, .45);
  background: rgba(255, 255, 255, .08);
  color: #f0d8a0;
}
.grid-board-cam-readout {
  min-width: 36px;
  text-align: center;
  color: #b4bec6;
  font-size: 10.5px;
  font-family: var(--df-font-mono, monospace);
  font-weight: 600;
  user-select: none;
}

.grid-hover-card {
  position: absolute;
  left: 10px;
  bottom: 10px;
  min-width: 158px;
  max-width: 230px;
  padding: 8px 10px;
  border: 1px solid rgba(210, 178, 112, .35);
  border-left: 3px solid #75bee6;
  border-radius: 10px;
  background: rgba(11, 18, 27, .9);
  backdrop-filter: blur(10px);
  box-shadow: 0 8px 22px rgba(0, 0, 0, .48);
  pointer-events: none;
  color: #f0eee5;
}
.grid-hover-card.enemy { border-left-color: #e67668; }
.grid-hover-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 12px;
}
.grid-hover-head strong { font-family: var(--df-font-title, serif); color: #f6ead0; }
.grid-hover-ac {
  padding: 1px 6px;
  border: 1px solid rgba(240, 216, 160, .35);
  border-radius: 999px;
  color: #f0d8a0;
  font-size: 10px;
  font-family: var(--df-font-mono, monospace);
  font-weight: 700;
}
.grid-hover-hp-row {
  display: grid;
  gap: 4px;
  font-size: 11px;
  color: #c8d0d6;
}
.grid-hover-hp-bar {
  display: block;
  height: 5px;
  border-radius: 999px;
  background: rgba(255, 255, 255, .12);
  overflow: hidden;
}
.grid-hover-hp-bar i { display: block; height: 100%; border-radius: 999px; }
.grid-hover-conds {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 5px;
}
.grid-hover-conds span {
  padding: 1px 6px;
  border-radius: 999px;
  background: rgba(211, 155, 77, .22);
  border: 1px solid rgba(211, 155, 77, .45);
  color: #f3d194;
  font-size: 10px;
}

.grid-board-hint {
  margin: 0;
  padding: 7px 12px;
  color: #9ba8b3;
  font-size: 11px;
  border-top: 1px solid rgba(255, 255, 255, .08);
  background: rgba(8, 13, 20, .55);
}

@keyframes gridTurnPulse {
  0%, 100% { stroke-opacity: .16; }
  50% { stroke-opacity: .5; }
}
@keyframes gridFloaterRise {
  0% { opacity: 0; transform: translateY(4px); }
  18% { opacity: 1; transform: translateY(0); }
  100% { opacity: .95; transform: translateY(-6px); }
}

@media (prefers-reduced-motion: reduce) {
  .grid-token, .grid-cell-reachable, .grid-token-hp { transition: none; }
  .grid-token-current-aura, .grid-floater { animation: none; }
}
/* S0-GEO2：真实受区域影响的单位（服务器按单位层判定算好）。 */
.grid-token-zone-ring { fill: none; stroke: #8fd0ff; stroke-width: 2; opacity: .9; pointer-events: none; }
/* 预览环用金色虚线，与"已经在区域内"的蓝实线区分：一个是会发生，一个是已发生。 */
.grid-token-preview-ring { fill: none; stroke: #e4b75e; stroke-width: 2; stroke-dasharray: 5 4; opacity: .95; pointer-events: none; }
</style>
