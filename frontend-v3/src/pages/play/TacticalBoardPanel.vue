<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Compass,
  Eye,
  Flame,
  FolderPlus,
  Grid3x3,
  Layers,
  Map as MapIcon,
  Minus,
  Pencil,
  Plus,
  Redo2,
  RotateCcw,
  Ruler,
  SlidersHorizontal,
  Swords,
  Trash2,
  Undo2,
  Upload,
  UserPlus,
  Zap,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { catalogApi } from '@/api/modules/catalog'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import type { TacticalSceneProjection } from '@/api/types'
import CreateSceneDialog from '@/features/tactical-scene/CreateSceneDialog.vue'
import TacticalAiBackdropButton from '@/features/tactical-scene/TacticalAiBackdropButton.vue'
import TacticalImportModal from '@/features/tactical-scene/TacticalImportModal.vue'
import TacticalPlaceableInspector, { type SelectedPlaceableKind } from '@/features/tactical-scene/TacticalPlaceableInspector.vue'
import TokenBindDialog from '@/features/tactical-scene/TokenBindDialog.vue'
import TacticalTurnTracker from '@/features/tactical-scene/TacticalTurnTracker.vue'
import TacticalSceneProposalButton from '@/features/tactical-scene/TacticalSceneProposalButton.vue'
import { canMoveTurnToken } from '@/features/tactical-scene/tacticalTurn'
import { defaultBattlemapForRule } from '@/features/rulesets/dnd2024/combat/battlemapAssets'
import {
  WALL_BLOCKS_RESTRICTION,
  mergeLightPatch,
  mergeWallPatch,
  nextDoorToggleState,
} from '@/features/tactical-scene/tacticalDocument'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  scene: TacticalSceneProjection | null
  scenes?: TacticalSceneProjection[]
  gameKey?: string
  ruleId?: string
  sceneName?: string
  revision?: number
  loading?: boolean
  creating?: boolean
  canUndo?: boolean
  canRedo?: boolean
  managedByParent?: boolean
  isGm?: boolean; showManualTurn?: boolean; showEncounterCr?: boolean; activeUserId?: string
}>(), {
  scenes: () => [],
  gameKey: '',
  revision: undefined,
  loading: false,
  creating: false,
  canUndo: false,
  canRedo: false,
  managedByParent: false,
  isGm: false, showManualTurn: false, showEncounterCr: false, activeUserId: '',
})

const emit = defineEmits<{
  'quick-battle': []
  'select-scene': [sceneId: string]
  'import-scene': [file: File]
  'delete-scene': [sceneId: string]
  'move-token': [tokenId: string, x: number, y: number]
  'update-token': [tokenId: string, patch: Record<string, unknown>]
  'add-token': [payload: { name: string; disposition: 'friendly' | 'neutral' | 'hostile' }]
  'delete-token': [tokenId: string]
  'add-wall': [payload: {
    endpoints: { x0: number; y0: number; x1: number; y1: number }
    door?: number
    door_state?: number
    restrictions?: { move: number; sight: number; sound: number; light: number }
  }]
  'update-wall': [wallId: string, patch: Record<string, unknown>]
  'delete-wall': [wallId: string]
  'toggle-door': [wallId: string]
  'add-light': [payload: { position: { x: number; y: number }; radius: { dim: number; bright: number }; color: string }]
  'update-light': [lightId: string, patch: Record<string, unknown>]
  'delete-light': [lightId: string]
  'update-scene': [patch: Record<string, unknown>]
  'add-encounter': [payload: { name: string; count: number; challenge_rating?: string }]
  'set-turn': [tracker: { active: boolean; order: string[]; current: number; round: number; acted: string[] }]
  'convert-map': []
  'scene-created': [sceneId: string]
  'scene-imported': []
  undo: []
  redo: []
  close: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const showGrid = ref(true)
const showLights = ref(true)
const showWalls = ref(true)
const showLabels = ref(true)
const rulerActive = ref(false)
const editMode = ref(false)
const editTool = ref<'select' | 'wall' | 'door' | 'light'>('select')
const wallDraft = ref<{ x0: number; y0: number; x1: number; y1: number } | null>(null)

const selectedKind = ref<SelectedPlaceableKind | null>(null)
const selectedId = ref('')
const inspectorOpen = ref(false)

const addTokenOpen = ref(false)
const newTokenName = ref('')
const newTokenDisp = ref<'friendly' | 'neutral' | 'hostile'>('hostile')
const encounterOpen = ref(false)
const encName = ref('')
const encCount = ref(2)
const encCr = ref('1/2')

const importModalOpen = ref(false)
const createSceneOpen = ref(false)
const bindDialogOpen = ref(false)
const bindTargetToken = ref<Record<string, unknown> | null>(null)
const convertingMap = ref(false)

const selectedItemRaw = computed<Record<string, unknown> | null>(() => {
  if (!selectedKind.value || !selectedId.value || !props.scene) return null
  if (selectedKind.value === 'token') return (props.scene.placeables?.tokens?.[selectedId.value] as unknown as Record<string, unknown>) || null
  if (selectedKind.value === 'wall') return (props.scene.placeables?.walls?.[selectedId.value] as unknown as Record<string, unknown>) || null
  return (props.scene.placeables?.lights?.[selectedId.value] as unknown as Record<string, unknown>) || null
})

function selectPlaceable(kind: SelectedPlaceableKind, id: string, openInspector = true) {
  selectedKind.value = kind
  selectedId.value = id
  if (openInspector) inspectorOpen.value = true
}

function clearSelection() {
  selectedKind.value = null
  selectedId.value = ''
  inspectorOpen.value = false
}

function updateDarkness(val: number) {
  emit('update-scene', { environment: { ...(props.scene?.environment || {}), darkness: val, global_illumination: val <= 0 } })
}

async function handleWallUpdate(wallId: string, patch: Record<string, unknown>) {
  if (props.managedByParent) {
    emit('update-wall', wallId, patch)
    return
  }
  if (!props.gameKey || !props.scene) return
  const existing = props.scene.placeables?.walls?.[wallId] as unknown as Record<string, unknown> | undefined
  if (!existing) return
  try {
    await catalogApi.updateTacticalPlaceable(
      props.gameKey,
      props.scene.canonical_id,
      'walls',
      wallId,
      mergeWallPatch(existing, patch),
      props.revision,
    )
    emit('select-scene', props.scene.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleWallDelete(wallId: string) {
  clearSelection()
  if (props.managedByParent) {
    emit('delete-wall', wallId)
    return
  }
  if (!props.gameKey || !props.scene) return
  try {
    await catalogApi.deleteTacticalPlaceable(props.gameKey, props.scene.canonical_id, 'walls', wallId, props.revision)
    emit('select-scene', props.scene.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleDoorToggle(wallId: string, currentDoorState: number) {
  if (props.managedByParent) {
    emit('toggle-door', wallId)
    return
  }
  await handleWallUpdate(wallId, { door_state: nextDoorToggleState(currentDoorState) })
}

async function handleLightUpdate(lightId: string, patch: Record<string, unknown>) {
  if (props.managedByParent) {
    emit('update-light', lightId, patch)
    return
  }
  if (!props.gameKey || !props.scene) return
  const existing = props.scene.placeables?.lights?.[lightId] as unknown as Record<string, unknown> | undefined
  if (!existing) return
  try {
    await catalogApi.updateTacticalPlaceable(
      props.gameKey,
      props.scene.canonical_id,
      'lights',
      lightId,
      mergeLightPatch(existing, patch),
      props.revision,
    )
    emit('select-scene', props.scene.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleLightDelete(lightId: string) {
  clearSelection()
  if (props.managedByParent) {
    emit('delete-light', lightId)
    return
  }
  if (!props.gameKey || !props.scene) return
  try {
    await catalogApi.deleteTacticalPlaceable(props.gameKey, props.scene.canonical_id, 'lights', lightId, props.revision)
    emit('select-scene', props.scene.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleConvertMap() {
  if (props.managedByParent) {
    emit('convert-map')
    return
  }
  if (!props.gameKey || convertingMap.value) return
  convertingMap.value = true
  try {
    const res = await catalogApi.convertMapBackgroundToTacticalScene(props.gameKey)
    toast.success(t('tacticalMapConverted'))
    const id = res.scene_id || res.scene?.canonical_id
    if (id) emit('select-scene', id)
  } catch (err) { toast.error(errorMessage(err)) } finally { convertingMap.value = false }
}

function onSceneCreated(sceneId: string) {
  if (props.managedByParent) emit('scene-created', sceneId)
  else emit('select-scene', sceneId)
}

function onSceneImported() {
  if (props.managedByParent) emit('scene-imported')
  else if (props.scene) emit('select-scene', props.scene.canonical_id)
}

function openBindDialog(token: Record<string, unknown>) {
  bindTargetToken.value = token
  bindDialogOpen.value = true
}

function onTokenBound() {
  if (props.scene) emit('select-scene', props.scene.canonical_id)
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

const draggingTokenId = ref('')
const dragOffset = ref({ x: 0, y: 0 })
const localTokenPos = ref<Record<string, { x: number; y: number }>>({})
const tokenPortraits = ref<Record<string, string>>({})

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
    if (!bg) { resolvedBgUrl.value = ''; return }
    if (bg.asset_id && props.gameKey) {
      try {
        resolvedBgUrl.value = await resolveAuthBlobUrl(`/games/${encodeURIComponent(props.gameKey)}/generated-images/${encodeURIComponent(bg.asset_id)}`)
        return
      } catch { /* fallback below */ }
    }
    if (bg.source_path?.startsWith('/api/')) {
      try { resolvedBgUrl.value = await resolveAuthBlobUrl(bg.source_path.slice(4)); return } catch { /* fallback */ }
    }
    resolvedBgUrl.value = bg.source_path || ''
  },
  { immediate: true },
)

watch(
  () => [props.scene?.placeables?.tokens, props.gameKey],
  async () => {
    const map = props.scene?.placeables?.tokens || {}
    const next: Record<string, string> = {}
    for (const tok of Object.values(map)) {
      const tex = (tok as unknown as Record<string, unknown>).texture as Record<string, unknown> | null | undefined
      if (!tex || typeof tex !== 'object') continue
      const assetId = String(tex.asset_id || '')
      const sourcePath = String(tex.source_path || '')
      if (assetId && props.gameKey) {
        try {
          next[tok.canonical_id] = await resolveAuthBlobUrl(`/games/${encodeURIComponent(props.gameKey)}/generated-images/${encodeURIComponent(assetId)}`)
          continue
        } catch { /* fallback */ }
      }
      if (sourcePath.startsWith('http') || sourcePath.startsWith('/')) next[tok.canonical_id] = sourcePath
    }
    tokenPortraits.value = next
  },
  { immediate: true },
)

const tokens = computed(() => {
  const map = props.scene?.placeables?.tokens || {}
  return Object.values(map)
    .filter(tok => !tok.hidden)
    .map((tok) => {
      const pos = localTokenPos.value[tok.canonical_id] || tok.position
      const w = Math.max(0.5, tok.size?.width || 1) * cellSize.value
      const h = Math.max(0.5, tok.size?.height || 1) * cellSize.value
      const r = Math.min(w, h) * 0.42
      const extName = ((tok as unknown as Record<string, unknown>).extensions as Record<string, unknown> | undefined)?.name
      const name = String(tok.display?.name || extName || tok.name || tok.canonical_id)
      const short = name.length > 12 ? `${name.slice(0, 11)}…` : name
      let units = 0
      for (const ch of short) units += /[\u2e80-\uffff]/.test(ch) ? 1.85 : 1
      const fontSize = Math.max(11, Math.min(16, r * 0.3))
      const plateW = Math.max(r * 1.15, units * fontSize * 0.6 + 16)
      const plateH = Math.max(19, fontSize * 1.55)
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
        portrait: tokenPortraits.value[tok.canonical_id] || '',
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
  selectPlaceable('token', tok.id, false)
  if (!canMoveTurnToken(props.scene, tok.id, Boolean(props.isGm), props.activeUserId)) return
  const pt = toWorld(e.clientX, e.clientY)
  draggingTokenId.value = tok.id
  dragOffset.value = { x: pt.x - tok.x, y: pt.y - tok.y }
}
function onPointerDown(e: PointerEvent) {
  const pt = toWorld(e.clientX, e.clientY)
  if (editMode.value && editTool.value === 'light') {
    emit('add-light', { position: { x: Math.round(pt.x), y: Math.round(pt.y) }, radius: { dim: 30, bright: 15 }, color: '#ffd27f' })
    return
  }
  if (editMode.value && (editTool.value === 'wall' || editTool.value === 'door')) {
    dragging = true
    wallDraft.value = { x0: Math.round(pt.x), y0: Math.round(pt.y), x1: Math.round(pt.x), y1: Math.round(pt.y) }
    return
  }
  dragging = true
  lastX = e.clientX
  lastY = e.clientY
  if (rulerActive.value) ruler.value = { x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y }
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
  if (editMode.value && (editTool.value === 'wall' || editTool.value === 'door') && wallDraft.value) {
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
    const isDoor = editTool.value === 'door'
    wallDraft.value = null
    dragging = false
    if (Math.hypot(w.x1 - w.x0, w.y1 - w.y0) > 12) {
      emit('add-wall', {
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
  emit('add-encounter', { name: encName.value.trim(), count: Math.max(1, Number(encCount.value) || 1), ...(props.showEncounterCr ? { challenge_rating: encCr.value.trim() || '1/2' } : {}) })
  encName.value = ''; encounterOpen.value = false
}
watch(() => props.scene?.canonical_id, () => { ruler.value = null; localTokenPos.value = {}; clearSelection(); scheduleTimer(fitView, 30) })
watch(() => props.scene?.placeables?.tokens, () => { if (!draggingTokenId.value) localTokenPos.value = {} })
watch(svgEl, (el, prev) => { prev?.removeEventListener('wheel', onWheel); el?.addEventListener('wheel', onWheel, { passive: false }) })
onMounted(fitView)
onBeforeUnmount(() => { svgEl.value?.removeEventListener('wheel', onWheel); for (const id of pendingTimers) window.clearTimeout(id); pendingTimers.clear() })
</script>

<template>
  <section class="df-hero-frame flex flex-col h-full w-full min-h-0 rounded-2xl bg-[var(--bg-surface-1)] overflow-hidden">
    <!-- Toolbar -->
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
        <button v-if="managedByParent" type="button" :disabled="!canUndo" class="h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] disabled:opacity-40 cursor-pointer" :title="t('tacticalUndo')" @click="emit('undo')"><Undo2 class="h-3.5 w-3.5" /></button>
        <button v-if="managedByParent" type="button" :disabled="!canRedo" class="h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] disabled:opacity-40 cursor-pointer" :title="t('tacticalRedo')" @click="emit('redo')"><Redo2 class="h-3.5 w-3.5" /></button>
        <button v-if="gameKey" type="button" class="h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t('tacticalCreateSceneTitle')" @click="createSceneOpen = true"><FolderPlus class="h-3.5 w-3.5" /></button>
        <button v-if="gameKey" type="button" :disabled="convertingMap" class="h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t('tacticalConvertFromMap')" @click="handleConvertMap"><MapIcon class="h-3.5 w-3.5" /></button>
        <TacticalAiBackdropButton v-if="scene" :scene-title="sceneName || scene.display_name" :rule-id="ruleId" @applied="emit('update-scene', $event)" />
        <TacticalSceneProposalButton v-if="isGm && gameKey" :game-key="gameKey" :disabled="creating" @applied="onSceneCreated" />
        <button v-if="scene" type="button" class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t('addToken')" @click="addTokenOpen = true"><UserPlus class="h-3.5 w-3.5" /><span class="hidden xl:inline">{{ t('addToken') }}</span></button>
        <button type="button" class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t(showEncounterCr ? 'addEncounter' : 'addEnemyTokens')" @click="encounterOpen = true"><Swords class="h-3.5 w-3.5" /><span class="hidden xl:inline">{{ t(showEncounterCr ? 'addEncounter' : 'addEnemyTokens') }}</span></button>
        <button type="button" class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t('importScene')" @click="importModalOpen = true"><Upload class="h-3.5 w-3.5" /><span class="hidden 2xl:inline">{{ t('importScene') }}</span></button>
        <button v-if="scene" type="button" class="h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" :title="t('delete')" @click="emit('delete-scene', scene.canonical_id)"><Trash2 class="h-3.5 w-3.5" /></button>
        <button v-if="selectedId" type="button" class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] cursor-pointer" :title="t('tacticalInspector')" @click="inspectorOpen = !inspectorOpen"><SlidersHorizontal class="h-3.5 w-3.5" /></button>
        <button v-if="scene" type="button" class="h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border cursor-pointer" :class="editMode ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'" :title="t('tacticalEditMode')" @click="editMode = !editMode; editTool = 'select'"><Pencil class="h-3.5 w-3.5" /></button>

        <div class="w-px h-4 bg-[var(--border-subtle)] mx-0.5" />
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showGrid ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="showGrid = !showGrid"><Grid3x3 class="h-3.5 w-3.5" /></button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showLights ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="showLights = !showLights"><Flame class="h-3.5 w-3.5" /></button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showWalls ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="showWalls = !showWalls"><Layers class="h-3.5 w-3.5" /></button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showLabels ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="showLabels = !showLabels"><Eye class="h-3.5 w-3.5" /></button>
        <button type="button" class="h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="rulerActive ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" @click="rulerActive = !rulerActive; if (!rulerActive) ruler = null"><Ruler class="h-3.5 w-3.5" /></button>
        <button type="button" class="h-7 px-2.5 rounded-md text-[11.5px] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer ml-1" @click="emit('close')">{{ t('backToStory') }}</button>
      </div>
    </header>

    <TacticalTurnTracker v-if="showManualTurn && scene" :scene="scene" :is-gm="isGm" @set-turn="emit('set-turn', $event)" />

    <!-- Empty No-Scene Prompt -->
    <div v-if="!scene" class="flex-1 grid place-items-center p-8 text-center">
      <div class="space-y-3.5 max-w-md">
        <p class="df-display text-base font-bold text-[var(--text-primary)]">{{ t('noTacticalSceneYet') }}</p>
        <div class="flex flex-wrap items-center justify-center gap-2">
          <button type="button" :disabled="creating" class="inline-flex items-center gap-1.5 h-9 px-4 rounded-xl bg-[var(--accent)] text-[var(--accent-fg)] text-xs font-semibold cursor-pointer hover:brightness-110 disabled:opacity-50" @click="emit('quick-battle')"><Zap class="h-3.5 w-3.5" /><span>{{ t(showEncounterCr ? 'quickBattleScene' : 'quickBoardScene') }}</span></button>
          <button v-if="gameKey" type="button" class="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer" @click="createSceneOpen = true"><FolderPlus class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('tacticalCreateSceneTitle') }}</span></button>
          <button v-if="gameKey" type="button" :disabled="convertingMap" class="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer" @click="handleConvertMap"><MapIcon class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('tacticalConvertFromMap') }}</span></button>
          <button type="button" class="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer" @click="importModalOpen = true"><Upload class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('importScene') }}</span></button>
        </div>
      </div>
    </div>

    <!-- Interactive VTT Canvas -->
    <div v-else class="df-on-media relative flex-1 min-h-0 overflow-hidden bg-[#070b12]">
      <svg
        ref="svgEl"
        :viewBox="viewBox"
        class="block w-full h-full select-none touch-none"
        :class="rulerActive || (editMode && editTool !== 'select') ? 'cursor-crosshair' : 'cursor-grab active:cursor-grabbing'"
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
          <clipPath v-for="tok in tokens" :key="`clip-${tok.id}`" :id="`v3-tok-clip-${tok.id}`">
            <circle :cx="tok.cx" :cy="tok.cy" :r="tok.r - 2" />
          </clipPath>
        </defs>

        <rect :x="sceneRect.x" :y="sceneRect.y" :width="sceneRect.width" :height="sceneRect.height" fill="url(#v3-mat-glow)" stroke="rgba(223,160,72,0.45)" stroke-width="2" vector-effect="non-scaling-stroke" />
        <image :href="resolvedBgUrl || defaultBattlemapForRule(ruleId)" :x="sceneRect.x" :y="sceneRect.y" :width="sceneRect.width" :height="sceneRect.height" :preserveAspectRatio="resolvedBgUrl ? 'none' : 'xMidYMid slice'" />
        <rect v-if="darknessOpacity > 0" :x="sceneRect.x" :y="sceneRect.y" :width="sceneRect.width" :height="sceneRect.height" fill="#03060c" :fill-opacity="darknessOpacity" pointer-events="none" />

        <g v-if="showGrid && scene.grid?.type !== 'gridless'" pointer-events="none">
          <line v-for="(line, i) in gridLines" :key="i" :x1="line.x1" :y1="line.y1" :x2="line.x2" :y2="line.y2" :stroke="line.major ? 'rgba(223,160,72,0.3)' : (scene.grid?.color || 'rgba(148,163,184,0.18)')" :stroke-opacity="line.major ? 0.5 : (scene.grid?.alpha ?? 0.25)" :stroke-width="line.major ? 1.4 : 1" vector-effect="non-scaling-stroke" />
          <text v-for="col in coordHeaders.cols" :key="`c-${col.label}`" :x="col.x" :y="sceneRect.y + 14" text-anchor="middle" fill="rgba(226,232,240,0.45)" font-size="11" font-family="monospace">{{ col.label }}</text>
          <text v-for="row in coordHeaders.rows" :key="`r-${row.label}`" :x="sceneRect.x + 12" :y="row.y" text-anchor="middle" dominant-baseline="central" fill="rgba(226,232,240,0.45)" font-size="11" font-family="monospace">{{ row.label }}</text>
        </g>

        <!-- Click-selectable Lights -->
        <g v-if="showLights">
          <g v-for="l in lights" :key="l.id">
            <circle :cx="l.x" :cy="l.y" :r="l.dimR" :fill="l.color" fill-opacity="0.12" pointer-events="none" />
            <circle v-if="l.brightR > 0" :cx="l.x" :cy="l.y" :r="l.brightR" :fill="l.color" fill-opacity="0.22" pointer-events="none" />
            <circle
              :cx="l.x"
              :cy="l.y"
              :r="selectedKind === 'light' && selectedId === l.id ? 9 : 6"
              :fill="l.color"
              fill-opacity="0.95"
              :stroke="selectedKind === 'light' && selectedId === l.id ? '#ffffff' : '#0f172a'"
              stroke-width="2"
              class="cursor-pointer"
              vector-effect="non-scaling-stroke"
              @pointerdown.stop="selectPlaceable('light', l.id, true)"
            />
          </g>
        </g>

        <!-- Click-selectable Walls & Interactive Doors -->
        <g v-if="showWalls">
          <g v-for="w in walls" :key="w.id">
            <!-- Hit-area line for easy selection -->
            <line
              :x1="w.x0"
              :y1="w.y0"
              :x2="w.x1"
              :y2="w.y1"
              stroke="transparent"
              stroke-width="14"
              class="cursor-pointer"
              vector-effect="non-scaling-stroke"
              @pointerdown.stop="selectPlaceable('wall', w.id, true)"
            />
            <line
              :x1="w.x0"
              :y1="w.y0"
              :x2="w.x1"
              :y2="w.y1"
              :stroke="selectedKind === 'wall' && selectedId === w.id ? '#ffffff' : w.door === 2 ? '#c084fc' : w.door === 1 ? '#60a5fa' : '#f6c471'"
              :stroke-dasharray="w.doorState === 1 ? '6 6' : undefined"
              :stroke-width="selectedKind === 'wall' && selectedId === w.id ? 4.5 : 3"
              stroke-linecap="round"
              pointer-events="none"
              vector-effect="non-scaling-stroke"
            />
            <!-- Door handle: click directly to toggle open/close -->
            <circle
              v-if="w.door > 0"
              :cx="w.mx"
              :cy="w.my"
              r="8"
              :fill="w.doorState === 1 ? '#10b981' : w.doorState === 2 ? '#7f1d1d' : '#0f172a'"
              :stroke="w.doorState === 2 ? '#f87171' : '#60a5fa'"
              stroke-width="2"
              class="cursor-pointer"
              vector-effect="non-scaling-stroke"
              @pointerdown.stop="handleDoorToggle(w.id, w.doorState)"
            />
          </g>
        </g>

        <!-- Draggable Tokens with Portrait Support -->
        <g>
          <g v-for="tok in tokens" :key="tok.id" :transform="`translate(${tok.x}, ${tok.y})`" :opacity="tok.alpha" class="cursor-move" @pointerdown="onTokenPointerDown($event, tok)" @dblclick.stop="selectPlaceable('token', tok.id, true)">
            <circle v-if="selectedKind === 'token' && selectedId === tok.id" :cx="tok.cx" :cy="tok.cy" :r="tok.r + 7" fill="none" stroke="#f6c471" stroke-width="2.5" stroke-dasharray="6 4" vector-effect="non-scaling-stroke" />
            <circle :cx="tok.cx" :cy="tok.cy + 4" :r="tok.r" fill="rgba(0,0,0,0.48)" />
            <circle :cx="tok.cx" :cy="tok.cy" :r="tok.r" :fill="tok.fill" :stroke="tok.rim" stroke-width="3" vector-effect="non-scaling-stroke" />
            <image v-if="tok.portrait" :href="tok.portrait" :x="tok.cx - tok.r" :y="tok.cy - tok.r" :width="tok.r * 2" :height="tok.r * 2" preserveAspectRatio="xMidYMid slice" :clip-path="`url(#v3-tok-clip-${tok.id})`" pointer-events="none" />
            <text v-else :x="tok.cx" :y="tok.cy" text-anchor="middle" dominant-baseline="central" fill="#f8fafc" font-weight="700" :font-size="Math.max(12, tok.r * 0.65)">{{ tok.initials }}</text>
            <g v-if="tok.rotation" :transform="`rotate(${tok.rotation}, ${tok.cx}, ${tok.cy})`">
              <polygon :points="`${tok.cx},${tok.cy - tok.r - 6} ${tok.cx - 5},${tok.cy - tok.r + 2} ${tok.cx + 5},${tok.cy - tok.r + 2}`" :fill="tok.rim" />
            </g>
            <g v-if="tok.barPct !== null" pointer-events="none">
              <rect :x="tok.cx - tok.r * 0.85" :y="tok.cy + tok.r - 4" :width="tok.r * 1.7" height="6" rx="3" fill="rgba(0,0,0,0.75)" />
              <rect :x="tok.cx - tok.r * 0.85" :y="tok.cy + tok.r - 4" :width="tok.r * 1.7 * tok.barPct" height="6" rx="3" :fill="tok.barPct <= 0.25 ? '#f87171' : tok.barPct <= 0.55 ? '#fbbf24' : '#34d399'" />
            </g>
            <g v-if="showLabels" :transform="`translate(${tok.cx}, ${tok.cy + tok.r + 16})`" pointer-events="none">
              <rect :x="-tok.plateW / 2" :y="-tok.plateH / 2" :width="tok.plateW" :height="tok.plateH" rx="6" fill="rgba(9,13,21,0.9)" stroke="rgba(223,160,72,0.45)" stroke-width="1" />
              <text text-anchor="middle" dominant-baseline="central" fill="#f1f5f9" font-weight="600" :font-size="tok.fontSize">{{ tok.short }}</text>
            </g>
          </g>
        </g>

        <g v-for="p in pings" :key="p.id" :transform="`translate(${p.x}, ${p.y})`" pointer-events="none">
          <circle :r="24 / zoom" fill="none" stroke="#f6c471" stroke-width="2.2" class="animate-ping" vector-effect="non-scaling-stroke" />
          <circle :r="4 / zoom" fill="#f6c471" />
        </g>
        <g v-if="ruler && rulerText" pointer-events="none">
          <line :x1="ruler.x0" :y1="ruler.y0" :x2="ruler.x1" :y2="ruler.y1" stroke="#f6c471" stroke-width="2.5" stroke-dasharray="7 5" vector-effect="non-scaling-stroke" />
          <g :transform="`translate(${(ruler.x0 + ruler.x1) / 2}, ${(ruler.y0 + ruler.y1) / 2})`">
            <rect :x="-38 / zoom" :y="-12 / zoom" :width="76 / zoom" :height="24 / zoom" :rx="12 / zoom" fill="rgba(9,13,21,0.92)" stroke="#f6c471" stroke-width="1.4" vector-effect="non-scaling-stroke" />
            <text text-anchor="middle" dominant-baseline="central" fill="#f6c471" font-weight="700" :font-size="11.5 / zoom">{{ rulerText }}</text>
          </g>
        </g>
        <line v-if="wallDraft" :x1="wallDraft.x0" :y1="wallDraft.y0" :x2="wallDraft.x1" :y2="wallDraft.y1" :stroke="editTool === 'door' ? '#60a5fa' : '#f6c471'" stroke-width="3" stroke-dasharray="5 4" vector-effect="non-scaling-stroke" />
      </svg>

      <!-- Inline Scene Editor Toolbar Overlay -->
      <div v-if="editMode" class="df-liquid-pill absolute top-3 left-3.5 flex flex-wrap items-center gap-1.5 px-3 py-1.5 rounded-2xl text-xs">
        <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'select' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'select'">{{ t('tacticalSelectTool') }}</button>
        <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'wall' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'wall'">{{ t('tacticalDrawWall') }}</button>
        <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'door' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'door'">{{ t('tacticalAddDoor') }}</button>
        <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'light' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'light'">{{ t('tacticalPlaceLight') }}</button>
        <label class="inline-flex items-center gap-1.5 text-[11px] text-slate-300 pl-2 border-l border-white/15">
          <span>{{ t('tacticalDarkness') }}</span>
          <input type="range" min="0" max="1" step="0.1" :value="Number(scene?.environment?.darkness || 0)" class="w-16 accent-[var(--accent)]" @change="updateDarkness(Number(($event.target as HTMLInputElement).value))" />
        </label>
      </div>

      <!-- Unified Placeable Inspector (Tokens, Walls/Doors, Lights) -->
      <TacticalPlaceableInspector
        v-if="inspectorOpen && selectedKind && selectedItemRaw"
        :kind="selectedKind"
        :item="selectedItemRaw"
        :game-key="gameKey"
        @close="inspectorOpen = false"
        @update-token="(tid, p) => { emit('update-token', tid, p); inspectorOpen = false }"
        @delete-token="(tid) => { emit('delete-token', tid); clearSelection() }"
        @bind-token="openBindDialog"
        @update-wall="(wid, p) => { void handleWallUpdate(wid, p); inspectorOpen = false }"
        @delete-wall="handleWallDelete"
        @update-light="(lid, p) => { void handleLightUpdate(lid, p); inspectorOpen = false }"
        @delete-light="handleLightDelete"
      />

      <div v-if="hoverCoord" class="df-liquid-pill pointer-events-none absolute left-3.5 bottom-3.5 inline-flex items-center gap-1.5 h-8 px-3 rounded-full text-[12px] font-mono text-[var(--accent-strong)]">
        <Compass class="h-3.5 w-3.5" /><span>{{ hoverCoord }}</span>
      </div>

      <div class="df-liquid-pill absolute right-3.5 bottom-3.5 inline-flex items-center gap-1 p-1 rounded-2xl">
        <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-slate-200 hover:bg-white/10 cursor-pointer" @click="zoom = Math.max(0.15, zoom * 0.8)"><Minus class="h-3.5 w-3.5" /></button>
        <span class="min-w-[42px] text-center text-[11px] font-mono text-slate-300 tabular-nums">{{ Math.round(zoom * 100) }}%</span>
        <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-slate-200 hover:bg-white/10 cursor-pointer" @click="zoom = Math.min(4, zoom * 1.25)"><Plus class="h-3.5 w-3.5" /></button>
        <button type="button" class="h-7 px-2 rounded-lg text-[11px] text-slate-200 hover:bg-white/10 inline-flex items-center gap-1 cursor-pointer" @click="fitView"><RotateCcw class="h-3 w-3" /></button>
      </div>
    </div>

    <!-- Add Token Modal -->
    <DfModal :open="addTokenOpen" :title="t('addToken')" width="max-w-sm" @close="addTokenOpen = false">
      <div class="space-y-3">
        <div class="space-y-1"><label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterName') }}</label><DfInput v-model="newTokenName" :placeholder="t('tokenNamePlaceholder')" /></div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('tokenDisposition') }}</label>
          <div class="grid grid-cols-3 gap-1.5">
            <button v-for="d in (['friendly', 'neutral', 'hostile'] as const)" :key="d" type="button" class="h-8 rounded-lg border text-xs font-medium cursor-pointer" :class="newTokenDisp === d ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'" @click="newTokenDisp = d">{{ t(d) }}</button>
          </div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="addTokenOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :disabled="!newTokenName.trim()" @click="submitAddToken">{{ t('confirm') }}</DfButton>
      </template>
    </DfModal>

    <!-- Quick Temporary Encounter Modal -->
    <DfModal :open="encounterOpen" :title="t(showEncounterCr ? 'addEncounter' : 'addEnemyTokens')" width="max-w-sm" @close="encounterOpen = false">
      <div class="space-y-3">
        <div class="space-y-1"><label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterName') }}</label><DfInput v-model="encName" :placeholder="t('tokenNamePlaceholder')" /></div>
        <div class="grid gap-3" :class="showEncounterCr ? 'grid-cols-2' : 'grid-cols-1'">
          <div class="space-y-1"><label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('tacticalCount') }}</label><input v-model.number="encCount" type="number" min="1" max="12" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none" /></div>
          <div v-if="showEncounterCr" class="space-y-1"><label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('challengeRating') }}</label><DfInput v-model="encCr" placeholder="1/2" /></div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="encounterOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :disabled="!encName.trim()" @click="submitEncounter">{{ t('confirm') }}</DfButton>
      </template>
    </DfModal>

    <!-- Modals: Import Wizard, Create Scene, Grouped Token Binding -->
    <TacticalImportModal :open="importModalOpen" :game-key="gameKey" @close="importModalOpen = false" @imported="onSceneImported" />
    <CreateSceneDialog :open="createSceneOpen" :game-key="gameKey" @close="createSceneOpen = false" @created="onSceneCreated" />
    <TokenBindDialog v-if="scene" :open="bindDialogOpen" :game-key="gameKey" :scene-id="scene.canonical_id" :token="bindTargetToken" :revision="revision" @close="bindDialogOpen = false" @bound="onTokenBound" />
  </section>
</template>
