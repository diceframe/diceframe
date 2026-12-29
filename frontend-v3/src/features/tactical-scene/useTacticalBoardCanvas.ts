import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { TacticalSceneProjection } from '@/api/types'
import { usePinchPanGesture } from '@/composables/usePinchPanGesture'
import {
  boardLightsOf,
  boardTokensOf,
  boardWallsOf,
  cellSizeOf,
  coordHeadersOf,
  darknessOpacityOf,
  fitViewOf,
  gridLinesOf,
  hoverCoordOf,
  rulerTextOf,
  sceneRectOf,
  snapTokenPosition,
  type BoardRuler,
} from './tacticalBoardGeometry'
import type { SelectedPlaceableKind } from './TacticalPlaceableInspector.vue'
import { WALL_BLOCKS_RESTRICTION } from './tacticalDocument'
import { canMoveTurnToken } from './tacticalTurn'

export interface TacticalBoardCanvasOptions {
  scene: () => TacticalSceneProjection | null
  tokenPortraits: () => Record<string, string>
  isGm: () => boolean
  activeUserId: () => string
  rulerActive: () => boolean
  editMode: () => boolean
  editTool: () => 'select' | 'wall' | 'door' | 'light'
  onSelectPlaceable: (kind: SelectedPlaceableKind, id: string, openInspector: boolean) => void
  onAddWall: (payload: {
    endpoints: { x0: number; y0: number; x1: number; y1: number }
    door?: number
    door_state?: number
    restrictions?: { move: number; sight: number; sound: number; light: number }
  }) => void
  onAddLight: (payload: { position: { x: number; y: number }; radius: { dim: number; bright: number }; color: string }) => void
  onMoveToken: (tokenId: string, x: number, y: number) => void
  onUpdateScene: (patch: Record<string, unknown>) => void
  onDoorToggle: (wallId: string, currentDoorState: number) => void
  onSceneReset: () => void
}

export function useTacticalBoardCanvas(options: TacticalBoardCanvasOptions) {
  const zoom = ref(1)
  const cx = ref(500)
  const cy = ref(350)
  const svgEl = ref<SVGSVGElement | null>(null)
  const hoverCoord = ref('')
  const ruler = ref<BoardRuler | null>(null)
  const pings = ref<Array<{ id: number; x: number; y: number }>>([])
  let pingId = 0
  let dragging = false
  let lastX = 0
  let lastY = 0

  const draggingTokenId = ref('')
  const dragOffset = ref({ x: 0, y: 0 })
  const localTokenPos = ref<Record<string, { x: number; y: number }>>({})

  const sceneRect = computed(() => sceneRectOf(options.scene()))
  const cellSize = computed(() => cellSizeOf(options.scene()))
  const viewBox = computed(() => {
    const el = svgEl.value
    const vw = el?.clientWidth || 900
    const vh = el?.clientHeight || 580
    const w = vw / zoom.value
    const h = vh / zoom.value
    return `${cx.value - w / 2} ${cy.value - h / 2} ${w} ${h}`
  })
  const gridLines = computed(() => gridLinesOf(options.scene(), sceneRect.value, cellSize.value))
  const tokens = computed(() => boardTokensOf(options.scene(), cellSize.value, localTokenPos.value, options.tokenPortraits()))
  const walls = computed(() => boardWallsOf(options.scene()))
  const lights = computed(() => boardLightsOf(options.scene(), cellSize.value))
  const darknessOpacity = computed(() => darknessOpacityOf(options.scene()))
  const coordHeaders = computed(() => coordHeadersOf(options.scene(), cellSize.value))
  const rulerText = computed(() => rulerTextOf(ruler.value, options.scene(), cellSize.value))

  function fitView() {
    const r = sceneRect.value
    const el = svgEl.value
    const vw = el?.clientWidth || 880
    const vh = el?.clientHeight || 540
    const next = fitViewOf(r, vw, vh)
    zoom.value = next.zoom
    cx.value = next.cx
    cy.value = next.cy
  }

  function toWorld(clientX: number, clientY: number) {
    const rect = svgEl.value?.getBoundingClientRect()
    if (!rect) return { x: cx.value, y: cy.value }
    return {
      x: cx.value + (clientX - rect.left - rect.width / 2) / zoom.value,
      y: cy.value + (clientY - rect.top - rect.height / 2) / zoom.value,
    }
  }

  const pinch = usePinchPanGesture({
    onPinchStart: () => {
      dragging = false
      draggingTokenId.value = ''
      wallDraft.value = null
      ruler.value = null
    },
    onPinch: ({ scale, centerX, centerY, dx, dy }) => {
      const nextZoom = Math.max(0.15, Math.min(4, zoom.value * scale))
      const rect = svgEl.value?.getBoundingClientRect()
      if (rect?.width && rect.height && nextZoom !== zoom.value) {
        const localX = centerX - rect.left - rect.width / 2
        const localY = centerY - rect.top - rect.height / 2
        const wx = cx.value + localX / zoom.value
        const wy = cy.value + localY / zoom.value
        zoom.value = nextZoom
        cx.value = wx - localX / nextZoom
        cy.value = wy - localY / nextZoom
      } else {
        zoom.value = nextZoom
      }
      if (dx || dy) {
        cx.value -= dx / zoom.value
        cy.value -= dy / zoom.value
      }
    },
  })

  function onTokenPointerDown(e: PointerEvent, tok: { id: string }) {
    if (options.rulerActive()) return
    if (e.pointerType !== 'mouse' && pinch.activeCount() >= 1) return
    e.stopPropagation()
    if (e.pointerType !== 'mouse') {
      try { svgEl.value?.setPointerCapture(e.pointerId) } catch { /* ignore unsupported pointer capture */ }
      if (pinch.trackDown(e)) return
    }
    options.onSelectPlaceable('token', tok.id, false)
    if (!canMoveToken(tok.id)) return
    const pt = toWorld(e.clientX, e.clientY)
    const raw = localTokenPos.value[tok.id] || findTokenPos(tok.id)
    draggingTokenId.value = tok.id
    dragOffset.value = { x: pt.x - raw.x, y: pt.y - raw.y }
    try { svgEl.value?.setPointerCapture(e.pointerId) } catch { /* ignore unsupported pointer capture */ }
  }

  function findTokenPos(tokenId: string): { x: number; y: number } {
    const map = options.scene()?.placeables?.tokens || {}
    const tok = map[tokenId]
    return tok?.position ? { x: tok.position.x, y: tok.position.y } : { x: 0, y: 0 }
  }

  function canMoveToken(tokenId: string): boolean {
    return canMoveTurnToken(options.scene(), tokenId, Boolean(options.isGm()), options.activeUserId())
  }

  function onPointerDown(e: PointerEvent) {
    try { svgEl.value?.setPointerCapture(e.pointerId) } catch { /* ignore unsupported pointer capture */ }
    if (e.pointerType !== 'mouse' && pinch.trackDown(e)) return
    const pt = toWorld(e.clientX, e.clientY)
    if (options.editMode() && options.editTool() === 'light') {
      options.onAddLight({ position: { x: Math.round(pt.x), y: Math.round(pt.y) }, radius: { dim: 30, bright: 15 }, color: '#ffd27f' })
      return
    }
    if (options.editMode() && (options.editTool() === 'wall' || options.editTool() === 'door')) {
      dragging = true
      wallDraft.value = { x0: Math.round(pt.x), y0: Math.round(pt.y), x1: Math.round(pt.x), y1: Math.round(pt.y) }
      return
    }
    dragging = true
    lastX = e.clientX
    lastY = e.clientY
    if (options.rulerActive()) ruler.value = { x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y }
  }

  const wallDraft = ref<{ x0: number; y0: number; x1: number; y1: number } | null>(null)

  function onPointerMove(e: PointerEvent) {
    if (pinch.trackMove(e)) return
    const pt = toWorld(e.clientX, e.clientY)
    hoverCoord.value = hoverCoordOf(pt, options.scene(), cellSize.value)

    if (draggingTokenId.value) {
      localTokenPos.value = {
        ...localTokenPos.value,
        [draggingTokenId.value]: { x: pt.x - dragOffset.value.x, y: pt.y - dragOffset.value.y },
      }
      return
    }

    if (!dragging) return
    if (options.editMode() && (options.editTool() === 'wall' || options.editTool() === 'door') && wallDraft.value) {
      wallDraft.value = { ...wallDraft.value, x1: Math.round(pt.x), y1: Math.round(pt.y) }
      return
    }
    if (options.rulerActive() && ruler.value) {
      ruler.value = { ...ruler.value, x1: pt.x, y1: pt.y }
      return
    }
    const dx = e.clientX - lastX
    const dy = e.clientY - lastY
    lastX = e.clientX
    lastY = e.clientY
    cx.value -= dx / zoom.value
    cy.value -= dy / zoom.value
  }

  function onPointerUp(e?: PointerEvent) {
    const wasPinching = pinch.isPinching()
    const stillPinching = pinch.trackUp(e)
    if (e) {
      try {
        if (svgEl.value?.hasPointerCapture?.(e.pointerId)) svgEl.value.releasePointerCapture(e.pointerId)
      } catch { /* ignore */ }
    }
    if (wasPinching || stillPinching || pinch.activeCount() > 0) {
      dragging = false
      wallDraft.value = null
      draggingTokenId.value = ''
      return
    }
    if (wallDraft.value) {
      const w = wallDraft.value
      const isDoor = options.editTool() === 'door'
      wallDraft.value = null
      dragging = false
      if (Math.hypot(w.x1 - w.x0, w.y1 - w.y0) > 12) {
        options.onAddWall({
          endpoints: w,
          door: isDoor ? 1 : 0,
          door_state: 0,
          restrictions: { move: WALL_BLOCKS_RESTRICTION, sight: WALL_BLOCKS_RESTRICTION, sound: 0, light: 0 },
        })
      }
      return
    }
    if (draggingTokenId.value) {
      const id = draggingTokenId.value
      const raw = localTokenPos.value[id]
      draggingTokenId.value = ''
      if (raw) {
        const snapped = snapTokenPosition(raw, options.scene(), cellSize.value)
        localTokenPos.value = { ...localTokenPos.value, [id]: snapped }
        options.onMoveToken(id, snapped.x, snapped.y)
      }
    }
    dragging = false
  }

  function onWheel(e: WheelEvent) {
    e.preventDefault()
    const factor = Math.exp(-e.deltaY * 0.0018)
    zoom.value = Math.max(0.15, Math.min(4, zoom.value * factor))
  }

  const pendingTimers = new Set<number>()
  function scheduleTimer(fn: () => void, ms: number) {
    const id = window.setTimeout(() => { pendingTimers.delete(id); fn() }, ms)
    pendingTimers.add(id)
  }
  function onDblClick(e: MouseEvent) {
    if (options.rulerActive()) return
    const pt = toWorld(e.clientX, e.clientY)
    const id = ++pingId
    pings.value = [...pings.value.slice(-3), { id, x: pt.x, y: pt.y }]
    scheduleTimer(() => { pings.value = pings.value.filter(p => p.id !== id) }, 1500)
  }

  function updateDarkness(val: number) {
    options.onUpdateScene({ environment: { ...(options.scene()?.environment || {}), darkness: val, global_illumination: val <= 0 } })
  }

  function zoomBy(multiplier: number, min: number, max: number) {
    zoom.value = Math.max(min, Math.min(max, zoom.value * multiplier))
  }

  watch(options.rulerActive, (active) => { if (!active) ruler.value = null }, { flush: 'sync' })
  watch(() => options.scene()?.canonical_id, () => {
    ruler.value = null
    localTokenPos.value = {}
    options.onSceneReset()
    scheduleTimer(fitView, 30)
  })
  watch(() => options.scene()?.placeables?.tokens, () => {
    if (!draggingTokenId.value) localTokenPos.value = {}
  })
  watch(svgEl, (el, prev) => {
    prev?.removeEventListener('wheel', onWheel)
    el?.addEventListener('wheel', onWheel, { passive: false })
  })
  onMounted(fitView)
  onBeforeUnmount(() => {
    pinch.reset()
    svgEl.value?.removeEventListener('wheel', onWheel)
    for (const id of pendingTimers) window.clearTimeout(id)
    pendingTimers.clear()
  })

  return {
    zoom,
    cx,
    cy,
    svgEl,
    hoverCoord,
    ruler,
    pings,
    wallDraft,
    draggingTokenId,
    localTokenPos,
    sceneRect,
    cellSize,
    viewBox,
    gridLines,
    tokens,
    walls,
    lights,
    darknessOpacity,
    coordHeaders,
    rulerText,
    fitView,
    toWorld,
    onTokenPointerDown,
    onPointerDown,
    onPointerMove,
    onPointerUp,
    onDblClick,
    updateDarkness,
    zoomBy,
  }
}
