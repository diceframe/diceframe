import { computed, onBeforeUnmount, onMounted, ref, type CSSProperties, type Ref } from 'vue'
import type { RouteLocationNormalizedLoaded } from 'vue-router'
import type { AgentContextPayload } from './api'

const WINDOW_KEY = 'diceframe_assistant_window'
const LAUNCHER_KEY = 'diceframe_assistant_launcher_position'
const RESET_EVENT = 'diceframe-assistant-launcher-reset'

export type ResizeEdge = 'n' | 's' | 'e' | 'w' | 'ne' | 'nw' | 'se' | 'sw'
interface Rect { x: number; y: number; width: number; height: number }
interface Point { x: number; y: number }

const MIN_W = 360
const MIN_H = 440
const WIDE_BP = 760
const COMPACT_BP = 640
const MARGIN = 10
const DRAG_THRESHOLD = 6

function vp() {
  return { width: window.innerWidth || 1280, height: window.innerHeight || 800 }
}

function defaultRect(): Rect {
  const view = vp()
  const width = Math.min(460, view.width - MARGIN * 2)
  const height = Math.min(660, view.height - 110)
  return { x: view.width - width - 22, y: Math.max(MARGIN, view.height - height - 88), width, height }
}

function clampRect(r: Rect): Rect {
  const view = vp()
  const width = Math.min(Math.max(r.width, MIN_W), view.width - MARGIN * 2)
  const height = Math.min(Math.max(r.height, MIN_H), view.height - MARGIN * 2)
  return {
    width,
    height,
    x: Math.min(Math.max(r.x, MARGIN), view.width - width - MARGIN),
    y: Math.min(Math.max(r.y, MARGIN), view.height - height - MARGIN),
  }
}

function readRect(): Rect | null {
  try {
    const v = JSON.parse(localStorage.getItem(WINDOW_KEY) || 'null') as Partial<Rect> | null
    if (!v || ![v.x, v.y, v.width, v.height].every(Number.isFinite)) return null
    return v as Rect
  } catch { return null }
}

function readLauncher(): Point | null {
  try {
    const v = JSON.parse(localStorage.getItem(LAUNCHER_KEY) || 'null') as Partial<Point> | null
    if (!v || !Number.isFinite(v.x) || !Number.isFinite(v.y)) return null
    return { x: v.x as number, y: v.y as number }
  } catch { return null }
}

export function resetAssistantGeometry(): void {
  try {
    localStorage.removeItem(WINDOW_KEY)
    localStorage.removeItem(LAUNCHER_KEY)
  } catch { /* ignore */ }
  window.dispatchEvent(new Event(RESET_EVENT))
}

const KNOWN_AGENT_ROUTES = new Set([
  'overview', 'create', 'play', 'characters', 'library', 'creator', 'map', 'tactical-scene',
  'lorebook', 'worlds', 'adventures', 'modules', 'memory', 'logs', 'rules', 'settings', 'plugins',
])

export function buildAgentContext(route: RouteLocationNormalizedLoaded, activeGameKey = ''): AgentContextPayload {
  const seg = String(route.path || '').replace(/^\/+/, '').split('/')[0] || ''
  const ctx: AgentContextPayload = { route: KNOWN_AGENT_ROUTES.has(seg) ? seg : 'overview' }
  const q = route.query
  const p = route.params
  const gk = String(q.game || activeGameKey || '').trim()
  if (gk) ctx.game_key = gk
  const wid = String(q.world || q.world_id || '').trim()
  if (wid) ctx.world_id = wid
  const bid = String(q.book || q.book_id || '').trim()
  if (bid) ctx.book_id = bid
  const aid = String(q.adventure || q.adventure_id || '').trim()
  if (aid) ctx.adventure_id = aid
  const pid = String(p.projectId || q.project_id || '').trim()
  if (pid) ctx.project_id = pid
  return ctx
}

function clampLauncher(p: Point): Point {
  const view = vp()
  const size = view.width <= COMPACT_BP ? 48 : 60
  return {
    x: Math.min(Math.max(8, p.x), Math.max(8, view.width - size)),
    y: Math.min(Math.max(8, p.y), Math.max(8, view.height - size)),
  }
}

export function useAssistantGeometry(elevatedBottom?: Ref<boolean>) {
  const rect = ref<Rect>(clampRect(readRect() || defaultRect()))
  const compact = ref(vp().width <= COMPACT_BP)
  const interacting = ref<'' | 'move' | 'resize'>('')
  let winStart: { px: number; py: number; rect: Rect; edge?: ResizeEdge } | null = null

  const wide = computed(() => !compact.value && rect.value.width >= WIDE_BP)
  const windowStyle = computed<CSSProperties>(() =>
    compact.value
      ? {}
      : {
          left: `${rect.value.x}px`,
          top: `${rect.value.y}px`,
          width: `${rect.value.width}px`,
          height: `${rect.value.height}px`,
        },
  )

  function onWinMove(e: PointerEvent) {
    if (!winStart) return
    const dx = e.clientX - winStart.px
    const dy = e.clientY - winStart.py
    const b = winStart.rect
    if (interacting.value === 'move') {
      rect.value = clampRect({ ...b, x: b.x + dx, y: b.y + dy })
      return
    }
    const edge = winStart.edge || 'se'
    const next = { ...b }
    if (edge.includes('e')) next.width = b.width + dx
    if (edge.includes('s')) next.height = b.height + dy
    if (edge.includes('w')) { next.width = b.width - dx; next.x = b.x + dx }
    if (edge.includes('n')) { next.height = b.height - dy; next.y = b.y + dy }
    if (next.width < MIN_W) { if (edge.includes('w')) next.x = b.x + b.width - MIN_W; next.width = MIN_W }
    if (next.height < MIN_H) { if (edge.includes('n')) next.y = b.y + b.height - MIN_H; next.height = MIN_H }
    rect.value = clampRect(next)
  }

  function finishWin() {
    if (!winStart) return
    winStart = null
    interacting.value = ''
    try { localStorage.setItem(WINDOW_KEY, JSON.stringify(rect.value)) } catch { /* ignore */ }
    window.removeEventListener('pointermove', onWinMove)
    window.removeEventListener('pointerup', finishWin)
    window.removeEventListener('pointercancel', finishWin)
  }

  function startMove(e: PointerEvent) {
    if (compact.value || e.button !== 0) return
    const target = e.target as HTMLElement | null
    if (target?.closest('button, a, input, textarea, select, [role="button"]')) return
    e.preventDefault()
    winStart = { px: e.clientX, py: e.clientY, rect: { ...rect.value } }
    interacting.value = 'move'
    window.addEventListener('pointermove', onWinMove)
    window.addEventListener('pointerup', finishWin)
    window.addEventListener('pointercancel', finishWin)
  }

  function startResize(e: PointerEvent, edge: ResizeEdge) {
    if (compact.value || e.button !== 0) return
    e.preventDefault()
    e.stopPropagation()
    winStart = { px: e.clientX, py: e.clientY, rect: { ...rect.value }, edge }
    interacting.value = 'resize'
    window.addEventListener('pointermove', onWinMove)
    window.addEventListener('pointerup', finishWin)
    window.addEventListener('pointercancel', finishWin)
  }

  function toggleWidePreset() {
    const view = vp()
    if (wide.value) {
      rect.value = clampRect({ ...rect.value, width: Math.min(460, view.width - MARGIN * 2) })
    } else {
      const targetW = Math.min(860, view.width - MARGIN * 2)
      const targetH = Math.min(720, view.height - 80)
      rect.value = clampRect({ x: Math.max(MARGIN, view.width - targetW - 22), y: Math.max(MARGIN, view.height - targetH - 48), width: targetW, height: targetH })
    }
    try { localStorage.setItem(WINDOW_KEY, JSON.stringify(rect.value)) } catch { /* ignore */ }
  }

  // Draggable Floating Launcher
  const initialLauncher = readLauncher()
  const launcherPos = ref<Point | null>(initialLauncher ? clampLauncher(initialLauncher) : null)
  const launcherDragging = ref(false)
  let lpId: number | null = null
  let lpStart = { px: 0, py: 0, x: 0, y: 0 }
  let lpMoved = false
  let lpSuppressClick = false

  const launcherStyle = computed<CSSProperties>(() => {
    if (launcherPos.value) {
      return { left: `${launcherPos.value.x}px`, top: `${launcherPos.value.y}px`, right: 'auto', bottom: 'auto' }
    }
    if (compact.value) {
      return {
        right: '10px',
        bottom: elevatedBottom?.value
          ? 'calc(148px + env(safe-area-inset-bottom))'
          : 'calc(76px + env(safe-area-inset-bottom))',
      }
    }
    return { right: '20px', bottom: elevatedBottom?.value ? '132px' : '22px' }
  })

  function onLauncherDown(e: PointerEvent) {
    if (lpId !== null || (e.button !== 0 && e.pointerType === 'mouse')) return
    const el = e.currentTarget as HTMLElement
    const box = el.getBoundingClientRect()
    lpId = e.pointerId
    lpStart = { px: e.clientX, py: e.clientY, x: launcherPos.value?.x ?? box.left, y: launcherPos.value?.y ?? box.top }
    lpMoved = false
    lpSuppressClick = false
    launcherDragging.value = false
    el.setPointerCapture?.(e.pointerId)
  }

  function onLauncherMove(e: PointerEvent) {
    if (lpId !== e.pointerId) return
    const dx = e.clientX - lpStart.px
    const dy = e.clientY - lpStart.py
    if (!lpMoved && Math.hypot(dx, dy) < DRAG_THRESHOLD) return
    lpMoved = true
    launcherDragging.value = true
    const next = clampLauncher({ x: lpStart.x + dx, y: lpStart.y + dy })
    launcherPos.value = next
    try { localStorage.setItem(LAUNCHER_KEY, JSON.stringify(next)) } catch { /* ignore */ }
    e.preventDefault()
  }

  function onLauncherUp(e: PointerEvent): boolean {
    if (lpId !== e.pointerId) return false
    const el = e.currentTarget as HTMLElement
    lpId = null
    launcherDragging.value = false
    lpSuppressClick = true
    if (el.hasPointerCapture?.(e.pointerId)) el.releasePointerCapture(e.pointerId)
    return !lpMoved
  }

  function onLauncherCancel(e: PointerEvent) {
    if (lpId !== e.pointerId) return
    const el = e.currentTarget as HTMLElement
    lpId = null
    launcherDragging.value = false
    lpMoved = false
    if (el.hasPointerCapture?.(e.pointerId)) el.releasePointerCapture(e.pointerId)
  }

  function consumeLauncherClick(e: MouseEvent): boolean {
    return e.detail !== 0 && lpSuppressClick
  }

  function handleReset() {
    rect.value = clampRect(defaultRect())
    launcherPos.value = null
  }

  function handleResize() {
    compact.value = vp().width <= COMPACT_BP
    rect.value = clampRect(rect.value)
    if (launcherPos.value) {
      launcherPos.value = clampLauncher(launcherPos.value)
    }
  }

  onMounted(() => {
    window.addEventListener('resize', handleResize)
    window.addEventListener(RESET_EVENT, handleReset)
  })
  onBeforeUnmount(() => {
    finishWin()
    window.removeEventListener('resize', handleResize)
    window.removeEventListener(RESET_EVENT, handleReset)
  })

  return {
    rect,
    compact,
    wide,
    interacting,
    windowStyle,
    startMove,
    startResize,
    toggleWidePreset,
    launcherStyle,
    launcherDragging,
    onLauncherDown,
    onLauncherMove,
    onLauncherUp,
    onLauncherCancel,
    consumeLauncherClick,
  }
}
