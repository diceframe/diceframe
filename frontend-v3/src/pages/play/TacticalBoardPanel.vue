<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Compass, Eye, Flame, Grid3x3, Layers, Minus, Pencil, Plus, RotateCcw, Ruler, SlidersHorizontal, Swords, Trash2, Upload, UserPlus, Zap } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import type { TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  scene: TacticalSceneProjection | null
  scenes?: TacticalSceneProjection[]
  gameKey?: string
  loading?: boolean
  creating?: boolean
}>()

const emit = defineEmits<{
  'quick-battle': []
  'select-scene': [sceneId: string]
  'import-scene': [file: File]
  'delete-scene': [sceneId: string]
  'move-token': [tokenId: string, x: number, y: number]
  'update-token': [tokenId: string, patch: Record<string, unknown>]
  'add-token': [payload: { name: string; disposition: 'friendly' | 'neutral' | 'hostile' }]
  'delete-token': [tokenId: string]
  'add-wall': [payload: { endpoints: { x0: number; y0: number; x1: number; y1: number }; door?: number }]
  'add-light': [payload: { position: { x: number; y: number }; radius: { dim: number; bright: number }; color: string }]
  'update-scene': [patch: Record<string, unknown>]
  'add-encounter': [payload: { name: string; count: number; challenge_rating: string }]
  close: []
}>()

const { t } = useAppLocale()

const showGrid = ref(true)
const showLights = ref(true)
const showWalls = ref(true)
const showLabels = ref(true)
const rulerActive = ref(false)
const editMode = ref(false)
const editTool = ref<'select' | 'wall' | 'light'>('select')
const wallDraft = ref<{ x0: number; y0: number; x1: number; y1: number } | null>(null)
const inspectorOpen = ref(false)
const selectedTokenId = ref('')
const selectedTokenRaw = computed(() => (selectedTokenId.value ? props.scene?.placeables?.tokens?.[selectedTokenId.value] || null : null))
const tokenRotDraft = ref(0)
const tokenAlphaDraft = ref(1)
const tokenLockedDraft = ref(false)
const tokenHiddenDraft = ref(false)

watch(selectedTokenRaw, (tok) => {
  if (!tok) return
  tokenRotDraft.value = Number(tok.rotation || 0)
  tokenAlphaDraft.value = tok.alpha !== undefined ? Number(tok.alpha) : 1
  tokenLockedDraft.value = Boolean(tok.locked)
  tokenHiddenDraft.value = Boolean(tok.hidden)
})

function saveTokenInspector() {
  if (!selectedTokenId.value) return
  emit('update-token', selectedTokenId.value, {
    rotation: tokenRotDraft.value,
    alpha: tokenAlphaDraft.value,
    locked: tokenLockedDraft.value,
    hidden: tokenHiddenDraft.value,
  })
  inspectorOpen.value = false
}

function updateDarkness(val: number) {
  emit('update-scene', { environment: { ...(props.scene?.environment || {}), darkness: val, global_illumination: val <= 0 } })
}
const addTokenOpen = ref(false)
const newTokenName = ref('')
const newTokenDisp = ref<'friendly' | 'neutral' | 'hostile'>('hostile')
const encounterOpen = ref(false)
const encName = ref('')
const encCount = ref(2)
const encCr = ref('1/2')
const sceneImportInput = ref<HTMLInputElement | null>(null)

function onImportSceneFile(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  emit('import-scene', file)
  ;(e.target as HTMLInputElement).value = ''
}

const zoom = ref(1)
const cx = ref(500)
const cy = ref(350)
const svgEl = ref<SVGSVGElement | null>(null)
const hoverCoord = ref('')
const ruler = ref<{ x0: number; y0: number; x1: number; y1: number } | null>(null)
const pings = ref<Array<{ id: number; x: number; y: number }>>([])
let pingId = 0
let dragging = false
let lastX = 0
let lastY = 0

// Interactive Token Dragging State
const draggingTokenId = ref('')
const dragOffset = ref({ x: 0, y: 0 })
const localTokenPos = ref<Record<string, { x: number; y: number }>>({})

const sceneRect = computed(() => {
  const d = props.scene?.dimensions
  if (!d) return { x: 0, y: 0, width: 1200, height: 800 }
  const px = d.width * (d.padding || 0)
  const py = d.height * (d.padding || 0)
  return { x: d.offset_x - px, y: d.offset_y - py, width: d.width + px * 2, height: d.height + py * 2 }
})

const cellSize = computed(() => (props.scene?.grid?.size && props.scene.grid.size > 0 ? props.scene.grid.size : 100))

const gridSummary = computed(() => {
  const s = props.scene
  if (!s) return ''
  const cols = Math.max(1, Math.round(s.dimensions.width / cellSize.value))
  const rows = Math.max(1, Math.round(s.dimensions.height / cellSize.value))
  const dist = s.grid.distance > 0 ? ` · ${s.grid.distance}${s.grid.units ? ` ${s.grid.units}` : ''}` : ''
  return `${cols}×${rows}${dist}`
})

const viewBox = computed(() => {
  const el = svgEl.value
  const vw = el?.clientWidth || 900
  const vh = el?.clientHeight || 580
  const w = vw / zoom.value
  const h = vh / zoom.value
  return `${cx.value - w / 2} ${cy.value - h / 2} ${w} ${h}`
})

const gridLines = computed(() => {
  const r = sceneRect.value
  const c = cellSize.value
  const lines: Array<{ x1: number; y1: number; x2: number; y2: number; major: boolean }> = []
  const ox = props.scene?.dimensions.offset_x || 0
  const oy = props.scene?.dimensions.offset_y || 0
  const maxC = Math.min(80, Math.ceil(r.width / c) + 2)
  const maxR = Math.min(80, Math.ceil(r.height / c) + 2)
  for (let i = 0; i <= maxC; i++) {
    const x = ox + i * c
    if (x >= r.x && x <= r.x + r.width) lines.push({ x1: x, y1: r.y, x2: x, y2: r.y + r.height, major: i % 5 === 0 })
  }
  for (let j = 0; j <= maxR; j++) {
    const y = oy + j * c
    if (y >= r.y && y <= r.y + r.height) lines.push({ x1: r.x, y1: y, x2: r.x + r.width, y2: y, major: j % 5 === 0 })
  }
  return lines
})

const resolvedBgUrl = ref('')

watch(
  () => [props.scene?.background?.asset_id, props.scene?.background?.source_path, props.gameKey],
  async () => {
    const bg = props.scene?.background
    if (!bg) {
      resolvedBgUrl.value = ''
      return
    }
    if (bg.asset_id && props.gameKey) {
      try {
        resolvedBgUrl.value = await resolveAuthBlobUrl(`/games/${encodeURIComponent(props.gameKey)}/tactical-scenes/assets/${encodeURIComponent(bg.asset_id)}`)
        return
      } catch { /* fallback below */ }
    }
    resolvedBgUrl.value = bg.source_path || ''
  },
  { immediate: true },
)

const tokens = computed(() => {
  const map = props.scene?.placeables?.tokens || {}
  return Object.values(map)
    .filter(tok => !tok.hidden)
    .map((tok) => {
      const pos = localTokenPos.value[tok.canonical_id] || tok.position
      const w = Math.max(1, tok.size?.width || 1) * cellSize.value
      const h = Math.max(1, tok.size?.height || 1) * cellSize.value
      const r = Math.min(w, h) * 0.42
      const name = String(tok.display?.name || tok.name || tok.canonical_id)
      const short = name.length > 12 ? `${name.slice(0, 11)}…` : name
      let units = 0
      for (const ch of short) units += /[\u2e80-\uffff]/.test(ch) ? 1.85 : 1
      const fontSize = Math.max(11, Math.min(16, r * 0.3))
      const plateW = Math.max(r * 1.15, units * fontSize * 0.6 + 16)
      const plateH = Math.max(19, fontSize * 1.55)
      // Support both Foundry numeric dispositions (1=friendly, 0=neutral, -1=hostile, -2=secret) and string fallbacks
      const d = tok.disposition
      const isHostile = d === -1 || d === 'hostile'
      const isFriendly = d === 1 || d === 'friendly'
      const isSecret = d === -2 || d === 'secret'
      const rim = isHostile ? '#f87171' : isFriendly ? '#34d399' : isSecret ? '#c084fc' : '#60a5fa'
      const fill = isHostile ? '#451a1f' : isFriendly ? '#12352c' : isSecret ? '#2c173d' : '#182b47'
      const firstBar = Object.values(tok.bars || {}).find(b => b && typeof b.max === 'number' && b.max > 0)
      const barPct = firstBar && firstBar.max ? Math.max(0, Math.min(1, Number(firstBar.value ?? 0) / firstBar.max)) : null
      return {
        id: tok.canonical_id,
        x: pos.x,
        y: pos.y,
        w,
        h,
        cx: w / 2,
        cy: h / 2,
        r,
        rotation: Number(tok.rotation || 0),
        alpha: tok.alpha !== undefined ? Number(tok.alpha) : 1,
        barPct,
        name,
        short,
        initials: name.slice(0, 2).toUpperCase(),
        fontSize,
        plateW,
        plateH,
        rim,
        fill,
      }
    })
})

const walls = computed(() =>
  Object.values(props.scene?.placeables?.walls || {}).map((w) => {
    const ep = w.endpoints
    const x0 = ep ? ep.x0 : (w.coords?.[0] || 0)
    const y0 = ep ? ep.y0 : (w.coords?.[1] || 0)
    const x1 = ep ? ep.x1 : (w.coords?.[2] || 0)
    const y1 = ep ? ep.y1 : (w.coords?.[3] || 0)
    return {
      id: w.canonical_id,
      x0,
      y0,
      x1,
      y1,
      mx: (x0 + x1) / 2,
      my: (y0 + y1) / 2,
      door: Number(w.door || 0),
      doorState: Number(w.door_state ?? w.ds ?? 0),
    }
  }),
)

const lights = computed(() =>
  Object.values(props.scene?.placeables?.lights || {})
    .filter(l => !l.hidden)
    .map((l) => {
      const dim = typeof l.radius === 'number' ? l.radius : Number(l.radius?.dim || 0)
      const bright = typeof l.radius === 'number' ? l.radius * 0.55 : Number(l.radius?.bright || 0)
      const pxPerUnit = props.scene?.grid?.distance ? cellSize.value / props.scene.grid.distance : 1
      return {
        id: l.canonical_id,
        x: l.position?.x || 0,
        y: l.position?.y || 0,
        dimR: Math.max(20, dim * pxPerUnit),
        brightR: Math.max(0, bright * pxPerUnit),
        color: l.color || '#f6c471',
      }
    }),
)

const darknessOpacity = computed(() => {
  const env = props.scene?.environment
  if (!env || env.global_illumination) return 0
  return Math.max(0, Math.min(0.78, Number(env.darkness || 0) * 0.78))
})

const coordHeaders = computed(() => {
  const s = props.scene
  if (!s) return { cols: [] as Array<{ x: number; label: string }>, rows: [] as Array<{ y: number; label: string }> }
  const c = cellSize.value
  const ox = s.dimensions.offset_x || 0
  const oy = s.dimensions.offset_y || 0
  const maxC = Math.min(40, Math.ceil(s.dimensions.width / c))
  const maxR = Math.min(40, Math.ceil(s.dimensions.height / c))
  const cols = Array.from({ length: maxC }, (_, i) => ({ x: ox + i * c + c / 2, label: colLetter(i) }))
  const rows = Array.from({ length: maxR }, (_, j) => ({ y: oy + j * c + c / 2, label: String(j + 1) }))
  return { cols, rows }
})

const rulerText = computed(() => {
  if (!ruler.value) return ''
  const distPx = Math.hypot(ruler.value.x1 - ruler.value.x0, ruler.value.y1 - ruler.value.y0)
  if (distPx < 6) return ''
  const cells = distPx / cellSize.value
  const d = props.scene?.grid?.distance ? cells * props.scene.grid.distance : cells
  const u = props.scene?.grid?.units || 'sq'
  return `${d >= 10 ? Math.round(d) : d.toFixed(1)} ${u}`
})

function fitView() {
  const r = sceneRect.value
  const el = svgEl.value
  const vw = el?.clientWidth || 880
  const vh = el?.clientHeight || 540
  zoom.value = Math.max(0.15, Math.min(3, Math.min(vw / (r.width * 1.06), vh / (r.height * 1.06))))
  cx.value = r.x + r.width / 2
  cy.value = r.y + r.height / 2
}

function toWorld(clientX: number, clientY: number) {
  const rect = svgEl.value?.getBoundingClientRect()
  if (!rect) return { x: cx.value, y: cy.value }
  return {
    x: cx.value + (clientX - rect.left - rect.width / 2) / zoom.value,
    y: cy.value + (clientY - rect.top - rect.height / 2) / zoom.value,
  }
}

function colLetter(idx: number): string {
  let n = idx + 1
  let out = ''
  while (n > 0) {
    const rem = (n - 1) % 26
    out = String.fromCharCode(65 + rem) + out
    n = Math.floor((n - 1) / 26)
  }
  return out
}

function onTokenPointerDown(e: PointerEvent, tok: { id: string; x: number; y: number }) {
  if (rulerActive.value) return
  e.stopPropagation()
  selectedTokenId.value = tok.id
  const pt = toWorld(e.clientX, e.clientY)
  draggingTokenId.value = tok.id
  dragOffset.value = { x: pt.x - tok.x, y: pt.y - tok.y }
}

function onPointerDown(e: PointerEvent) {
  const pt = toWorld(e.clientX, e.clientY)
  if (editMode.value && editTool.value === 'light') {
    emit('add-light', { position: { x: Math.round(pt.x), y: Math.round(pt.y) }, radius: { dim: 30, bright: 15 }, color: '#f6c471' })
    return
  }
  if (editMode.value && editTool.value === 'wall') {
    dragging = true
    wallDraft.value = { x0: Math.round(pt.x), y0: Math.round(pt.y), x1: Math.round(pt.x), y1: Math.round(pt.y) }
    return
  }
  dragging = true
  lastX = e.clientX
  lastY = e.clientY
  if (rulerActive.value) {
    ruler.value = { x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y }
  }
}

function onPointerMove(e: PointerEvent) {
  const pt = toWorld(e.clientX, e.clientY)
  const ox = props.scene?.dimensions.offset_x || 0
  const oy = props.scene?.dimensions.offset_y || 0
  const c = Math.floor((pt.x - ox) / cellSize.value)
  const r = Math.floor((pt.y - oy) / cellSize.value)
  hoverCoord.value = c >= 0 && r >= 0 ? `${colLetter(c)}${r + 1}` : ''

  if (draggingTokenId.value) {
    localTokenPos.value = {
      ...localTokenPos.value,
      [draggingTokenId.value]: { x: pt.x - dragOffset.value.x, y: pt.y - dragOffset.value.y },
    }
    return
  }

  if (!dragging) return
  if (editMode.value && editTool.value === 'wall' && wallDraft.value) {
    wallDraft.value = { ...wallDraft.value, x1: Math.round(pt.x), y1: Math.round(pt.y) }
    return
  }
  if (rulerActive.value && ruler.value) {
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

function onPointerUp() {
  if (wallDraft.value) {
    const w = wallDraft.value
    wallDraft.value = null
    dragging = false
    if (Math.hypot(w.x1 - w.x0, w.y1 - w.y0) > 12) {
      emit('add-wall', { endpoints: w, door: 0 })
    }
    return
  }
  if (draggingTokenId.value) {
    const id = draggingTokenId.value
    const raw = localTokenPos.value[id]
    draggingTokenId.value = ''
    if (raw) {
      const ox = props.scene?.dimensions.offset_x || 0
      const oy = props.scene?.dimensions.offset_y || 0
      const snappedX = ox + Math.round((raw.x - ox) / cellSize.value) * cellSize.value
      const snappedY = oy + Math.round((raw.y - oy) / cellSize.value) * cellSize.value
      localTokenPos.value = { ...localTokenPos.value, [id]: { x: snappedX, y: snappedY } }
      emit('move-token', id, snappedX, snappedY)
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
  if (rulerActive.value) return
  const pt = toWorld(e.clientX, e.clientY); const id = ++pingId
  pings.value = [...pings.value.slice(-3), { id, x: pt.x, y: pt.y }]
  scheduleTimer(() => { pings.value = pings.value.filter(p => p.id !== id) }, 1500)
}
function submitAddToken() {
  if (!newTokenName.value.trim()) return
  emit('add-token', { name: newTokenName.value.trim(), disposition: newTokenDisp.value })
  newTokenName.value = ''; addTokenOpen.value = false
}
function submitEncounter() {
  if (!encName.value.trim()) return
  emit('add-encounter', { name: encName.value.trim(), count: Math.max(1, Number(encCount.value) || 1), challenge_rating: encCr.value.trim() || '1/2' })
  encName.value = ''; encounterOpen.value = false
}
watch(() => props.scene?.canonical_id, () => { ruler.value = null; localTokenPos.value = {}; selectedTokenId.value = ''; scheduleTimer(fitView, 30) })
watch(() => props.scene?.placeables?.tokens, () => { if (!draggingTokenId.value) localTokenPos.value = {} })
watch(svgEl, (el, prev) => { prev?.removeEventListener('wheel', onWheel); el?.addEventListener('wheel', onWheel, { passive: false }) })
onMounted(fitView)
onBeforeUnmount(() => { svgEl.value?.removeEventListener('wheel', onWheel); for (const id of pendingTimers) window.clearTimeout(id); pendingTimers.clear() })
</script>

<template>
  <section class="df-hero-frame flex flex-col h-full w-full min-h-0 rounded-2xl bg-[var(--bg-surface-1)] overflow-hidden">
    <input ref="sceneImportInput" type="file" accept=".json,.dd2vtt,.uvtt,.zip,application/json,application/zip" class="hidden" @change="onImportSceneFile" />
    <!-- Responsive Multi-Row Safe Toolbar (never clips on split-view or mobile) -->
    <header class="min-h-11 shrink-0 px-3 py-1.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0 max-w-full">
        <select
          v-if="(scenes?.length || 0) > 1 && scene"
          :value="scene.canonical_id"
          class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs font-semibold text-[var(--text-primary)] outline-none max-w-[180px]"
          @change="emit('select-scene', ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="s in scenes" :key="s.canonical_id" :value="s.canonical_id">{{ s.display_name }}</option>
        </select>
        <strong v-else class="df-display text-[13.5px] font-bold text-[var(--text-primary)] truncate max-w-[180px]">
          {{ scene?.display_name || t('tacticalBoard') }}
        </strong>
        <span v-if="gridSummary" class="hidden sm:inline-block px-2 py-0.5 rounded-full bg-[var(--bg-canvas)]/70 border border-[var(--border-subtle)] text-[10.5px] font-mono text-[var(--text-muted)] shrink-0">
          {{ gridSummary }}
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-1 min-w-0">
        <button
          v-if="scene"
          type="button"
          class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer"
          :title="t('addToken')"
          @click="addTokenOpen = true"
        >
          <UserPlus class="h-3.5 w-3.5" />
          <span class="hidden xl:inline">{{ t('addToken') }}</span>
        </button>
        <button
          type="button"
          class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer"
          :title="t('addEncounter')"
          @click="encounterOpen = true"
        >
          <Swords class="h-3.5 w-3.5" />
          <span class="hidden xl:inline">{{ t('addEncounter') }}</span>
        </button>
        <button
          type="button"
          class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer"
          :title="t('importScene')"
          @click="sceneImportInput?.click()"
        >
          <Upload class="h-3.5 w-3.5" />
          <span class="hidden 2xl:inline">{{ t('importScene') }}</span>
        </button>
        <button
          v-if="scene"
          type="button"
          class="h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)] hover:border-[color-mix(in_srgb,var(--danger)_35%,transparent)] hover:text-[var(--danger)] cursor-pointer"
          :title="t('delete')"
          @click="emit('delete-scene', scene.canonical_id)"
        >
          <Trash2 class="h-3.5 w-3.5" />
        </button>
        <button
          v-if="selectedTokenId"
          type="button"
          class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] cursor-pointer"
          :title="t('tacticalInspector')"
          @click="inspectorOpen = !inspectorOpen"
        >
          <SlidersHorizontal class="h-3.5 w-3.5" />
        </button>
        <button
          v-if="selectedTokenId"
          type="button"
          class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] text-[var(--danger)] cursor-pointer"
          @click="emit('delete-token', selectedTokenId); selectedTokenId = ''; inspectorOpen = false"
        >
          <Trash2 class="h-3.5 w-3.5" />
        </button>
        <button
          v-if="scene"
          type="button"
          class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border cursor-pointer"
          :class="editMode ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          :title="t('tacticalEditMode')"
          @click="editMode = !editMode; editTool = 'select'"
        >
          <Pencil class="h-3.5 w-3.5" />
        </button>

        <div class="w-px h-4 bg-[var(--border-subtle)] mx-0.5" />

        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showGrid ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="showGrid = !showGrid">
          <Grid3x3 class="h-3.5 w-3.5" />
        </button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showLights ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="showLights = !showLights">
          <Flame class="h-3.5 w-3.5" />
        </button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showWalls ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="showWalls = !showWalls">
          <Layers class="h-3.5 w-3.5" />
        </button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showLabels ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="showLabels = !showLabels">
          <Eye class="h-3.5 w-3.5" />
        </button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="rulerActive ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="rulerActive = !rulerActive; if (!rulerActive) ruler = null">
          <Ruler class="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          class="h-7 px-2.5 rounded-md text-[11.5px] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer ml-1"
          @click="emit('close')"
        >
          {{ t('backToStory') }}
        </button>
      </div>
    </header>

    <!-- Empty No-Scene Prompt -->
    <div v-if="!scene" class="flex-1 grid place-items-center p-8 text-center">
      <div class="space-y-3.5 max-w-sm">
        <p class="df-display text-base font-bold text-[var(--text-primary)]">{{ t('noTacticalSceneYet') }}</p>
        <div class="flex flex-wrap items-center justify-center gap-2">
          <button
            type="button"
            :disabled="creating"
            class="inline-flex items-center gap-1.5 h-9 px-4 rounded-xl bg-[var(--accent)] text-[var(--accent-fg)] text-xs font-semibold cursor-pointer hover:brightness-110 disabled:opacity-50"
            @click="emit('quick-battle')"
          >
            <Zap class="h-3.5 w-3.5" />
            <span>{{ t('quickBattleScene') }}</span>
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer"
            @click="sceneImportInput?.click()"
          >
            <Upload class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('importScene') }}</span>
          </button>
        </div>
      </div>
    </div>

    <!-- Interactive VTT Canvas -->
    <div v-else class="df-on-media relative flex-1 min-h-0 overflow-hidden bg-[#070b12]">
      <svg
        ref="svgEl"
        :viewBox="viewBox"
        class="block w-full h-full select-none touch-none"
        :class="rulerActive ? 'cursor-crosshair' : 'cursor-grab active:cursor-grabbing'"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointerleave="onPointerUp"
        @dblclick="onDblClick"
      >
        <defs>
          <radialGradient id="v3-mat-glow" cx="50%" cy="46%" r="65%">
            <stop offset="0%" stop-color="#192438" />
            <stop offset="100%" stop-color="#0b1019" />
          </radialGradient>
        </defs>

        <rect
          :x="sceneRect.x"
          :y="sceneRect.y"
          :width="sceneRect.width"
          :height="sceneRect.height"
          fill="url(#v3-mat-glow)"
          stroke="rgba(223,160,72,0.45)"
          stroke-width="2"
          vector-effect="non-scaling-stroke"
        />

        <image
          v-if="resolvedBgUrl"
          :href="resolvedBgUrl"
          :x="sceneRect.x"
          :y="sceneRect.y"
          :width="sceneRect.width"
          :height="sceneRect.height"
          preserveAspectRatio="none"
        />

        <!-- Environment Darkness Overlay -->
        <rect
          v-if="darknessOpacity > 0"
          :x="sceneRect.x"
          :y="sceneRect.y"
          :width="sceneRect.width"
          :height="sceneRect.height"
          fill="#03060c"
          :fill-opacity="darknessOpacity"
          pointer-events="none"
        />

        <g v-if="showGrid && scene.grid?.type !== 'gridless'" pointer-events="none">
          <line
            v-for="(line, i) in gridLines"
            :key="i"
            :x1="line.x1"
            :y1="line.y1"
            :x2="line.x2"
            :y2="line.y2"
            :stroke="line.major ? 'rgba(223,160,72,0.3)' : (scene.grid?.color || 'rgba(148,163,184,0.18)')"
            :stroke-opacity="line.major ? 0.5 : (scene.grid?.alpha ?? 0.25)"
            :stroke-width="line.major ? 1.4 : 1"
            vector-effect="non-scaling-stroke"
          />
          <!-- Grid Edge Coordinates A/B/C & 1/2/3 -->
          <text
            v-for="col in coordHeaders.cols"
            :key="`c-${col.label}`"
            :x="col.x"
            :y="sceneRect.y + 14"
            text-anchor="middle"
            fill="rgba(226,232,240,0.45)"
            font-size="11"
            font-family="monospace"
          >{{ col.label }}</text>
          <text
            v-for="row in coordHeaders.rows"
            :key="`r-${row.label}`"
            :x="sceneRect.x + 12"
            :y="row.y"
            text-anchor="middle"
            dominant-baseline="central"
            fill="rgba(226,232,240,0.45)"
            font-size="11"
            font-family="monospace"
          >{{ row.label }}</text>
        </g>

        <g v-if="showLights" pointer-events="none">
          <g v-for="l in lights" :key="l.id">
            <circle :cx="l.x" :cy="l.y" :r="l.dimR" :fill="l.color" fill-opacity="0.12" />
            <circle v-if="l.brightR > 0" :cx="l.x" :cy="l.y" :r="l.brightR" :fill="l.color" fill-opacity="0.22" />
            <circle :cx="l.x" :cy="l.y" r="4" :fill="l.color" fill-opacity="0.85" />
          </g>
        </g>

        <g v-if="showWalls" pointer-events="none">
          <g v-for="w in walls" :key="w.id">
            <line
              :x1="w.x0"
              :y1="w.y0"
              :x2="w.x1"
              :y2="w.y1"
              :stroke="w.door === 2 ? '#c084fc' : w.door === 1 ? '#60a5fa' : '#f6c471'"
              :stroke-dasharray="w.doorState === 1 ? '6 6' : undefined"
              stroke-width="3"
              stroke-linecap="round"
              vector-effect="non-scaling-stroke"
            />
            <circle v-if="w.door > 0" :cx="w.mx" :cy="w.my" r="6" fill="#0f172a" :stroke="w.doorState === 2 ? '#f87171' : '#60a5fa'" stroke-width="2" vector-effect="non-scaling-stroke" />
          </g>
        </g>

        <!-- Draggable Tokens with Facing Arrow & HP Bar -->
        <g>
          <g
            v-for="tok in tokens"
            :key="tok.id"
            :transform="`translate(${tok.x}, ${tok.y})`"
            :opacity="tok.alpha"
            class="cursor-move"
            @pointerdown="onTokenPointerDown($event, tok)"
          >
            <circle
              v-if="selectedTokenId === tok.id"
              :cx="tok.cx"
              :cy="tok.cy"
              :r="tok.r + 7"
              fill="none"
              stroke="#f6c471"
              stroke-width="2.5"
              stroke-dasharray="6 4"
              vector-effect="non-scaling-stroke"
            />
            <circle :cx="tok.cx" :cy="tok.cy + 4" :r="tok.r" fill="rgba(0,0,0,0.48)" />
            <circle :cx="tok.cx" :cy="tok.cy" :r="tok.r" :fill="tok.fill" :stroke="tok.rim" stroke-width="3" vector-effect="non-scaling-stroke" />
            <!-- Facing indicator when rotated -->
            <g v-if="tok.rotation" :transform="`rotate(${tok.rotation}, ${tok.cx}, ${tok.cy})`">
              <polygon :points="`${tok.cx},${tok.cy - tok.r - 6} ${tok.cx - 5},${tok.cy - tok.r + 2} ${tok.cx + 5},${tok.cy - tok.r + 2}`" :fill="tok.rim" />
            </g>
            <text
              :x="tok.cx"
              :y="tok.cy"
              text-anchor="middle"
              dominant-baseline="central"
              fill="#f8fafc"
              font-weight="700"
              :font-size="Math.max(12, tok.r * 0.65)"
            >{{ tok.initials }}</text>
            <!-- Resource / HP Bar -->
            <g v-if="tok.barPct !== null" pointer-events="none">
              <rect :x="tok.cx - tok.r * 0.85" :y="tok.cy + tok.r - 4" :width="tok.r * 1.7" height="6" rx="3" fill="rgba(0,0,0,0.75)" />
              <rect :x="tok.cx - tok.r * 0.85" :y="tok.cy + tok.r - 4" :width="tok.r * 1.7 * tok.barPct" height="6" rx="3" :fill="tok.barPct <= 0.25 ? '#f87171' : tok.barPct <= 0.55 ? '#fbbf24' : '#34d399'" />
            </g>
            <g v-if="showLabels" :transform="`translate(${tok.cx}, ${tok.cy + tok.r + 16})`" pointer-events="none">
              <rect
                :x="-tok.plateW / 2"
                :y="-tok.plateH / 2"
                :width="tok.plateW"
                :height="tok.plateH"
                rx="6"
                fill="rgba(9,13,21,0.9)"
                stroke="rgba(223,160,72,0.45)"
                stroke-width="1"
              />
              <text text-anchor="middle" dominant-baseline="central" fill="#f1f5f9" font-weight="600" :font-size="tok.fontSize">{{ tok.short }}</text>
            </g>
          </g>
        </g>

        <!-- Ping Ripples -->
        <g v-for="p in pings" :key="p.id" :transform="`translate(${p.x}, ${p.y})`" pointer-events="none">
          <circle :r="24 / zoom" fill="none" stroke="#f6c471" stroke-width="2.2" class="animate-ping" vector-effect="non-scaling-stroke" />
          <circle :r="4 / zoom" fill="#f6c471" />
        </g>

        <!-- Ruler -->
        <g v-if="ruler && rulerText" pointer-events="none">
          <line :x1="ruler.x0" :y1="ruler.y0" :x2="ruler.x1" :y2="ruler.y1" stroke="#f6c471" stroke-width="2.5" stroke-dasharray="7 5" vector-effect="non-scaling-stroke" />
          <g :transform="`translate(${(ruler.x0 + ruler.x1) / 2}, ${(ruler.y0 + ruler.y1) / 2})`">
            <rect :x="-38 / zoom" :y="-12 / zoom" :width="76 / zoom" :height="24 / zoom" :rx="12 / zoom" fill="rgba(9,13,21,0.92)" stroke="#f6c471" stroke-width="1.4" vector-effect="non-scaling-stroke" />
            <text text-anchor="middle" dominant-baseline="central" fill="#f6c471" font-weight="700" :font-size="11.5 / zoom">{{ rulerText }}</text>
          </g>
        </g>
        <!-- Wall Drawing Preview -->
        <line
          v-if="wallDraft"
          :x1="wallDraft.x0"
          :y1="wallDraft.y0"
          :x2="wallDraft.x1"
          :y2="wallDraft.y1"
          stroke="#f6c471"
          stroke-width="3"
          stroke-dasharray="5 4"
          vector-effect="non-scaling-stroke"
        />
      </svg>

      <!-- Inline Scene Editor Toolbar Overlay -->
      <div
        v-if="editMode"
        class="df-liquid-pill absolute top-3 left-3.5 flex flex-wrap items-center gap-2 px-3 py-1.5 rounded-2xl text-xs"
      >
        <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'select' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'select'">{{ t('tacticalSelectTool') }}</button>
        <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'wall' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'wall'">{{ t('tacticalDrawWall') }}</button>
        <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'light' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'light'">{{ t('tacticalPlaceLight') }}</button>
        <label class="inline-flex items-center gap-1.5 text-[11px] text-slate-300 pl-2 border-l border-white/15">
          <span>{{ t('tacticalDarkness') }}</span>
          <input type="range" min="0" max="1" step="0.1" :value="Number(scene?.environment?.darkness || 0)" class="w-16 accent-[var(--accent)]" @change="updateDarkness(Number(($event.target as HTMLInputElement).value))" />
        </label>
      </div>

      <!-- Token Inspector Popover -->
      <div
        v-if="inspectorOpen && selectedTokenRaw"
        class="df-on-media absolute top-3 right-3.5 z-20 w-60 rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface-1)]/95 p-3.5 shadow-2xl space-y-2.5 text-xs text-[var(--text-primary)]"
      >
        <div class="flex items-center justify-between">
          <strong class="text-[var(--accent-strong)] truncate">{{ selectedTokenRaw.display?.name || selectedTokenRaw.name || selectedTokenId }}</strong>
          <button type="button" class="text-[var(--text-muted)] cursor-pointer" @click="inspectorOpen = false">×</button>
        </div>
        <div class="space-y-1">
          <label class="flex justify-between text-[11px] text-[var(--text-muted)]"><span>{{ t('tacticalRotation') }}</span><span>{{ tokenRotDraft }}°</span></label>
          <input v-model.number="tokenRotDraft" type="range" min="0" max="360" step="15" class="w-full accent-[var(--accent)]" />
        </div>
        <div class="space-y-1">
          <label class="flex justify-between text-[11px] text-[var(--text-muted)]"><span>{{ t('tacticalOpacity') }}</span><span>{{ Math.round(tokenAlphaDraft * 100) }}%</span></label>
          <input v-model.number="tokenAlphaDraft" type="range" min="0.2" max="1" step="0.1" class="w-full accent-[var(--accent)]" />
        </div>
        <div class="flex items-center gap-3">
          <label class="inline-flex items-center gap-1.5"><input v-model="tokenLockedDraft" type="checkbox" class="accent-[var(--accent)]" />{{ t('tacticalLocked') }}</label>
          <label class="inline-flex items-center gap-1.5"><input v-model="tokenHiddenDraft" type="checkbox" class="accent-[var(--accent)]" />{{ t('tacticalHidden') }}</label>
        </div>
        <DfButton size="xs" variant="primary" class="w-full" @click="saveTokenInspector">{{ t('saveAction') }}</DfButton>
      </div>

      <!-- Floating Liquid Glass Coordinate HUD -->
      <div
        v-if="hoverCoord"
        class="df-liquid-pill pointer-events-none absolute left-3.5 bottom-3.5 inline-flex items-center gap-1.5 h-8 px-3 rounded-full text-[12px] font-mono text-[var(--accent-strong)]"
      >
        <Compass class="h-3.5 w-3.5" />
        <span>{{ hoverCoord }}</span>
      </div>

      <!-- Floating Liquid Glass Zoom Pill -->
      <div class="df-liquid-pill absolute right-3.5 bottom-3.5 inline-flex items-center gap-1 p-1 rounded-2xl">
        <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-slate-200 hover:bg-white/10 cursor-pointer" @click="zoom = Math.max(0.15, zoom * 0.8)">
          <Minus class="h-3.5 w-3.5" />
        </button>
        <span class="min-w-[42px] text-center text-[11px] font-mono text-slate-300 tabular-nums">{{ Math.round(zoom * 100) }}%</span>
        <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-slate-200 hover:bg-white/10 cursor-pointer" @click="zoom = Math.min(4, zoom * 1.25)">
          <Plus class="h-3.5 w-3.5" />
        </button>
        <button type="button" class="h-7 px-2 rounded-lg text-[11px] text-slate-200 hover:bg-white/10 inline-flex items-center gap-1 cursor-pointer" @click="fitView">
          <RotateCcw class="h-3 w-3" />
        </button>
      </div>
    </div>

    <!-- Add Token Modal -->
    <DfModal :open="addTokenOpen" :title="t('addToken')" width="max-w-sm" @close="addTokenOpen = false">
      <div class="space-y-3">
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterName') }}</label>
          <DfInput v-model="newTokenName" :placeholder="t('tokenNamePlaceholder')" />
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('tokenDisposition') }}</label>
          <div class="grid grid-cols-3 gap-1.5">
            <button
              v-for="d in (['friendly', 'neutral', 'hostile'] as const)"
              :key="d"
              type="button"
              class="h-8 rounded-lg border text-xs font-medium cursor-pointer"
              :class="newTokenDisp === d ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
              @click="newTokenDisp = d"
            >
              {{ t(d) }}
            </button>
          </div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="addTokenOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :disabled="!newTokenName.trim()" @click="submitAddToken">{{ t('confirm') }}</DfButton>
      </template>
    </DfModal>

    <!-- Quick Temporary Encounter Modal (includes required Challenge Rating!) -->
    <DfModal :open="encounterOpen" :title="t('addEncounter')" width="max-w-sm" @close="encounterOpen = false">
      <div class="space-y-3">
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterName') }}</label>
          <DfInput v-model="encName" :placeholder="t('tokenNamePlaceholder')" />
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('tacticalCount') }}</label>
            <input v-model.number="encCount" type="number" min="1" max="12" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none" />
          </div>
          <div class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('challengeRating') }}</label>
            <DfInput v-model="encCr" placeholder="1/2" />
          </div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="encounterOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :disabled="!encName.trim()" @click="submitEncounter">{{ t('confirm') }}</DfButton>
      </template>
    </DfModal>
  </section>
</template>
