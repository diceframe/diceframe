<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import type {
  TacticalSceneDocument,
  TacticalSceneTokenDocument,
  TacticalSceneWallEndpoints,
} from '@/api/tacticalScene'
import { useLocale } from '@/composables/useLocale'
import { tacticalSceneCopy } from './copy'
import { samePlaceableRef, type EditorTool, type PlaceableRef } from './useSceneEditor'
import { dispositionPalette, lightConePath, tokenInitials } from './boardVisuals'
import { tokenDisplayName } from './tokenDisplay'
import BoardBackground from './BoardBackground.vue'
import BoardGrid from './BoardGrid.vue'

const props = withDefaults(defineProps<{
  scene: TacticalSceneDocument
  gameKey?: string
  tool: EditorTool
  selection: PlaceableRef[]
  snapToGrid?: boolean
}>(), {
  snapToGrid: false,
})

const emit = defineEmits<{
  select: [ref: PlaceableRef, additive: boolean]
  'select-many': [refs: PlaceableRef[], additive: boolean]
  'clear-selection': []
  'place-token': [point: { x: number; y: number }]
  'place-light': [point: { x: number; y: number }]
  'draw-wall': [endpoints: TacticalSceneWallEndpoints, kind: 'wall' | 'door']
  'gesture-begin': []
  'gesture-move': [refs: PlaceableRef[], dx: number, dy: number]
  'gesture-resize': [ref: PlaceableRef, width: number, height: number]
  'gesture-rotate': [ref: PlaceableRef, rotation: number]
  'gesture-end': []
}>()

const uid = useId()
const { locale } = useLocale()
const copy = computed(() => tacticalSceneCopy(locale.value))
const FALLBACK_CELL_SIZE = 100
const cellSize = computed(() => (props.scene.grid.size > 0 ? props.scene.grid.size : FALLBACK_CELL_SIZE))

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
  return { x: d.offset_x - padX, y: d.offset_y - padY, width: d.width + padX * 2, height: d.height + padY * 2 }
})
const gridOrigin = computed(() => ({ x: props.scene.dimensions.offset_x, y: props.scene.dimensions.offset_y }))

function snapPoint(pt: { x: number; y: number }, mode: 'corner' | 'center' = 'corner'): { x: number; y: number } {
  if (!props.snapToGrid || props.scene.grid.type !== 'square' || !(props.scene.grid.size > 0)) return pt
  const cell = props.scene.grid.size
  const ox = gridOrigin.value.x
  const oy = gridOrigin.value.y
  if (mode === 'center') {
    return {
      x: ox + (Math.floor((pt.x - ox) / cell) + 0.5) * cell,
      y: oy + (Math.floor((pt.y - oy) / cell) + 0.5) * cell,
    }
  }
  return {
    x: ox + Math.round((pt.x - ox) / cell) * cell,
    y: oy + Math.round((pt.y - oy) / cell) * cell,
  }
}

// ---- view state (same viewBox approach as Board.vue / MapGraph.vue) --------
const MIN_ZOOM = 0.01
const MAX_ZOOM = 16
const zoom = ref(1)
const centerX = ref(0)
const centerY = ref(0)
const svgEl = ref<SVGSVGElement | null>(null)
const viewport = ref({ width: 0, height: 0 })
const spacePressed = ref(false)

function clampZoom(value: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, value))
}

function measure() {
  const rect = svgEl.value?.getBoundingClientRect()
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

function toWorld(clientX: number, clientY: number): { x: number; y: number } {
  const rect = svgEl.value?.getBoundingClientRect()
  if (!rect?.width || !rect.height) return { x: centerX.value, y: centerY.value }
  return {
    x: centerX.value + (clientX - rect.left - rect.width / 2) / zoom.value,
    y: centerY.value + (clientY - rect.top - rect.height / 2) / zoom.value,
  }
}

function zoomAt(clientX: number, clientY: number, factor: number) {
  const next = clampZoom(zoom.value * factor)
  if (next === zoom.value) return
  const rect = svgEl.value?.getBoundingClientRect()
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
  const rect = svgEl.value?.getBoundingClientRect()
  if (rect?.width && rect.height) zoomAt(rect.left + rect.width / 2, rect.top + rect.height / 2, factor)
  else zoom.value = clampZoom(zoom.value * factor)
}

function onWheel(e: WheelEvent) {
  e.preventDefault()
  zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY * 0.002))
}

// ---- pointer gestures ------------------------------------------------------
type Drag =
  | { kind: 'pan'; lastX: number; lastY: number }
  | {
      kind: 'move'
      refs: PlaceableRef[]
      startClientX: number
      startClientY: number
      baseX: number
      baseY: number
      appliedDx: number
      appliedDy: number
      started: boolean
    }
  | { kind: 'marquee'; startX: number; startY: number; currentX: number; currentY: number; additive: boolean }
  | { kind: 'wall'; startX: number; startY: number; currentX: number; currentY: number }
  | { kind: 'token'; startX: number; startY: number; moved: boolean }
  | { kind: 'light'; startX: number; startY: number; moved: boolean }
  | { kind: 'resize'; ref: PlaceableRef; started: boolean }
  | { kind: 'rotate'; ref: PlaceableRef; started: boolean }

const pointers = new Map<number, { x: number; y: number }>()
let pinchDistance = 0
let drag: Drag | null = null
const marquee = ref<{ x: number; y: number; width: number; height: number } | null>(null)
const wallPreview = ref<TacticalSceneWallEndpoints | null>(null)
const DRAG_THRESHOLD_PX = 3
const MIN_WALL_LENGTH = 2

const wallPreviewLabel = computed(() => {
  const p = wallPreview.value
  if (!p) return null
  const len = Math.hypot(p.x1 - p.x0, p.y1 - p.y0)
  if (len < 6) return null
  const cells = len / cellSize.value
  const dist = props.scene.grid.distance > 0 ? cells * props.scene.grid.distance : cells
  const rounded = dist >= 10 ? Math.round(dist) : Number(dist.toFixed(1))
  const unit = props.scene.grid.distance > 0 && props.scene.grid.units ? ` ${props.scene.grid.units}` : ` ${copy.value.cellsUnit}`
  return {
    mx: (p.x0 + p.x1) / 2,
    my: (p.y0 + p.y1) / 2,
    text: `${rounded}${unit}`,
  }
})

function pointerDistance(): number {
  const [a, b] = [...pointers.values()]
  return a && b ? Math.hypot(a.x - b.x, a.y - b.y) : 0
}

function registerPointer(e: PointerEvent) {
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  try {
    svgEl.value?.setPointerCapture(e.pointerId)
  } catch {
    // Synthetic events or missing pointer capture: gestures still work.
  }
  if (pointers.size === 2) {
    pinchDistance = pointerDistance()
    drag = null
    marquee.value = null
    wallPreview.value = null
  }
}

function isSelected(ref: PlaceableRef): boolean {
  return props.selection.some(item => samePlaceableRef(item, ref))
}

function tokenAt(ref: PlaceableRef): TacticalSceneTokenDocument | null {
  if (ref.collection !== 'tokens') return null
  return props.scene.placeables.tokens[ref.id] ?? null
}

// Anchor used to snap a dragged selection: the first placeable's own origin.
function anchorOf(ref: PlaceableRef | undefined): { x: number; y: number } | null {
  if (!ref) return null
  if (ref.collection === 'tokens') {
    const token = props.scene.placeables.tokens[ref.id]
    return token ? { x: token.position.x, y: token.position.y } : null
  }
  if (ref.collection === 'walls') {
    const wall = props.scene.placeables.walls[ref.id]
    return wall ? { x: wall.endpoints.x0, y: wall.endpoints.y0 } : null
  }
  if (ref.collection === 'lights') {
    const light = props.scene.placeables.lights[ref.id]
    return light ? { x: light.position.x, y: light.position.y } : null
  }
  if (ref.collection === 'notes') {
    const note = props.scene.placeables.notes[ref.id]
    return note ? { x: note.position.x, y: note.position.y } : null
  }
  return null
}

function onItemPointerDown(ref: PlaceableRef, e: PointerEvent) {
  if (props.tool !== 'select' || spacePressed.value) return
  e.stopPropagation()
  registerPointer(e)
  if (pointers.size > 1) return
  if (e.shiftKey) {
    emit('select', ref, true)
    return
  }
  const refs = isSelected(ref) ? props.selection : [ref]
  if (!isSelected(ref)) emit('select', ref, false)
  const movable = refs.some(item => {
    const token = tokenAt(item)
    return !(item.collection === 'tokens' && token?.locked)
  })
  if (!movable) return
  const anchor = anchorOf(refs[0])
  drag = {
    kind: 'move',
    refs,
    startClientX: e.clientX,
    startClientY: e.clientY,
    baseX: anchor?.x ?? 0,
    baseY: anchor?.y ?? 0,
    appliedDx: 0,
    appliedDy: 0,
    started: false,
  }
}

function onHandlePointerDown(kind: 'resize' | 'rotate', ref: PlaceableRef, e: PointerEvent) {
  e.stopPropagation()
  registerPointer(e)
  if (pointers.size > 1) return
  drag = { kind, ref, started: false }
}

function onPointerDown(e: PointerEvent) {
  registerPointer(e)
  if (pointers.size > 1) return
  const world = toWorld(e.clientX, e.clientY)
  if (spacePressed.value || e.button === 1 || props.tool === 'pan') {
    drag = { kind: 'pan', lastX: e.clientX, lastY: e.clientY }
  } else if (props.tool === 'select') {
    drag = { kind: 'marquee', startX: world.x, startY: world.y, currentX: world.x, currentY: world.y, additive: e.shiftKey }
    marquee.value = { x: world.x, y: world.y, width: 0, height: 0 }
  } else if (props.tool === 'token') {
    drag = { kind: 'token', startX: e.clientX, startY: e.clientY, moved: false }
  } else if (props.tool === 'light') {
    drag = { kind: 'light', startX: e.clientX, startY: e.clientY, moved: false }
  } else if (props.tool === 'wall' || props.tool === 'door') {
    // Same gesture, same geometry: a door is a wall segment that knows it is a
    // door, so only the emitted kind differs.
    const start = snapPoint(world, 'corner')
    drag = { kind: 'wall', startX: start.x, startY: start.y, currentX: start.x, currentY: start.y }
    wallPreview.value = { x0: start.x, y0: start.y, x1: start.x, y1: start.y }
  }
}

function onPointerMove(e: PointerEvent) {
  const prev = pointers.get(e.pointerId)
  if (!prev) return
  const dxScreen = e.clientX - prev.x
  const dyScreen = e.clientY - prev.y
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
  if (pointers.size === 2) {
    const nextDistance = pointerDistance()
    if (!(pinchDistance > 0) || !(nextDistance > 0)) { pinchDistance = nextDistance; return }
    const factor = nextDistance / pinchDistance
    pinchDistance = nextDistance
    const [a, b] = [...pointers.values()]
    if (a && b) zoomAt((a.x + b.x) / 2, (a.y + b.y) / 2, factor)
    return
  }
  if (!drag) return
  const world = toWorld(e.clientX, e.clientY)
  if (drag.kind === 'pan') {
    centerX.value -= dxScreen / zoom.value
    centerY.value -= dyScreen / zoom.value
    drag.lastX = e.clientX
    drag.lastY = e.clientY
    return
  }
  if (drag.kind === 'move') {
    if (!drag.started) {
      if (Math.hypot(e.clientX - drag.startClientX, e.clientY - drag.startClientY) < DRAG_THRESHOLD_PX) return
      drag.started = true
      emit('gesture-begin')
    }
    // Work from the drag origin so snapping can align the selection's anchor
    // to the grid regardless of pointer speed or sub-pixel deltas.
    let nextDx = (e.clientX - drag.startClientX) / zoom.value
    let nextDy = (e.clientY - drag.startClientY) / zoom.value
    if (props.snapToGrid && props.scene.grid.type === 'square' && props.scene.grid.size > 0) {
      const snapped = snapPoint({ x: drag.baseX + nextDx, y: drag.baseY + nextDy }, 'corner')
      nextDx = snapped.x - drag.baseX
      nextDy = snapped.y - drag.baseY
    }
    const dx = nextDx - drag.appliedDx
    const dy = nextDy - drag.appliedDy
    drag.appliedDx = nextDx
    drag.appliedDy = nextDy
    if (dx !== 0 || dy !== 0) emit('gesture-move', drag.refs, dx, dy)
    return
  }
  if (drag.kind === 'marquee') {
    drag.currentX = world.x
    drag.currentY = world.y
    marquee.value = {
      x: Math.min(drag.startX, world.x),
      y: Math.min(drag.startY, world.y),
      width: Math.abs(world.x - drag.startX),
      height: Math.abs(world.y - drag.startY),
    }
    return
  }
  if (drag.kind === 'wall') {
    const end = snapPoint(world, 'corner')
    drag.currentX = end.x
    drag.currentY = end.y
    wallPreview.value = { x0: drag.startX, y0: drag.startY, x1: end.x, y1: end.y }
    return
  }
  if (drag.kind === 'token' || drag.kind === 'light') {
    if (!drag.moved && Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY) >= DRAG_THRESHOLD_PX) {
      drag.moved = true
    }
    if (drag.moved) {
      centerX.value -= dxScreen / zoom.value
      centerY.value -= dyScreen / zoom.value
    }
    return
  }
  const token = tokenAt(drag.ref)
  if (!token) return
  if (!drag.started) {
    drag.started = true
    emit('gesture-begin')
  }
  if (drag.kind === 'resize') {
    const width = Math.max(0.25, (world.x - token.position.x) / cellSize.value)
    const height = Math.max(0.25, (world.y - token.position.y) / cellSize.value)
    emit('gesture-resize', drag.ref, width, height)
    return
  }
  const cx = token.position.x + token.size.width * cellSize.value / 2
  const cy = token.position.y + token.size.height * cellSize.value / 2
  const angle = Math.atan2(world.y - cy, world.x - cx) * 180 / Math.PI + 90
  emit('gesture-rotate', drag.ref, ((angle % 360) + 360) % 360)
}

function boundsOf(ref: PlaceableRef): { x: number; y: number; width: number; height: number } | null {
  if (ref.collection === 'tokens') {
    const token = props.scene.placeables.tokens[ref.id]
    if (!token) return null
    return { x: token.position.x, y: token.position.y, width: token.size.width * cellSize.value, height: token.size.height * cellSize.value }
  }
  if (ref.collection === 'walls') {
    const wall = props.scene.placeables.walls[ref.id]
    if (!wall) return null
    const e = wall.endpoints
    return { x: Math.min(e.x0, e.x1), y: Math.min(e.y0, e.y1), width: Math.abs(e.x1 - e.x0), height: Math.abs(e.y1 - e.y0) }
  }
  if (ref.collection === 'lights') {
    const light = props.scene.placeables.lights[ref.id]
    if (!light) return null
    const r = Math.max(light.radius.dim, 12)
    return { x: light.position.x - r, y: light.position.y - r, width: r * 2, height: r * 2 }
  }
  if (ref.collection === 'notes') {
    const note = props.scene.placeables.notes[ref.id]
    if (!note) return null
    return { x: note.position.x - 12, y: note.position.y - 12, width: 24, height: 24 }
  }
  return null
}

function onPointerUp(e: PointerEvent) {
  pointers.delete(e.pointerId)
  pinchDistance = pointers.size === 2 ? pointerDistance() : 0
  const current = drag
  drag = null
  if (!current || pointers.size > 0) {
    marquee.value = null
    wallPreview.value = null
    return
  }
  if (current.kind === 'move' && current.started) emit('gesture-end')
  if ((current.kind === 'resize' || current.kind === 'rotate') && current.started) emit('gesture-end')
  if (current.kind === 'marquee') {
    const rect = marquee.value
    marquee.value = null
    if (!rect || (rect.width < 2 && rect.height < 2)) {
      if (!current.additive) emit('clear-selection')
      return
    }
    const refs: PlaceableRef[] = []
    for (const collection of ['tokens', 'walls', 'lights', 'notes'] as const) {
      for (const id of Object.keys(props.scene.placeables[collection])) {
        const ref = { collection, id }
        const bounds = boundsOf(ref)
        if (bounds
          && bounds.x < rect.x + rect.width && bounds.x + bounds.width > rect.x
          && bounds.y < rect.y + rect.height && bounds.y + bounds.height > rect.y) {
          refs.push(ref)
        }
      }
    }
    emit('select-many', refs, current.additive)
    return
  }
  if (current.kind === 'wall') {
    const preview = wallPreview.value
    wallPreview.value = null
    if (preview && Math.hypot(preview.x1 - preview.x0, preview.y1 - preview.y0) >= MIN_WALL_LENGTH) {
      emit('draw-wall', preview, props.tool === 'door' ? 'door' : 'wall')
    }
    return
  }
  if (current.kind === 'token' && !current.moved) {
    emit('place-token', snapPoint(toWorld(e.clientX, e.clientY), 'center'))
    return
  }
  if (current.kind === 'light' && !current.moved) {
    emit('place-light', snapPoint(toWorld(e.clientX, e.clientY), 'center'))
  }
}

// ---- rendered items --------------------------------------------------------
const dimMaskId = computed(() => `ed-light-dim-${uid}`)
const brightMaskId = computed(() => `ed-light-bright-${uid}`)
const dimGradId = computed(() => `ed-light-dim-g-${uid}`)
const brightGradId = computed(() => `ed-light-bright-g-${uid}`)
const darknessMaskId = computed(() => `ed-darkness-mask-${uid}`)
const darknessCutGradId = computed(() => `ed-darkness-cut-${uid}`)
const glossGradId = computed(() => `ed-tok-gloss-${uid}`)

const tokens = computed(() => Object.values(props.scene.placeables.tokens).map((token, index) => {
  const width = Math.max(0, token.size.width) * cellSize.value
  const height = Math.max(0, token.size.height) * cellSize.value
  const cx = width / 2
  const cy = height / 2
  const radius = Math.min(width, height) * 0.43
  const label = tokenDisplayName(token)
  return {
    token,
    width,
    height,
    cx,
    cy,
    radius,
    url: token.texture?.source_path || '',
    palette: dispositionPalette(token.disposition),
    label,
    shortLabel: label.length > 16 ? `${label.slice(0, 15)}…` : label,
    initials: tokenInitials(label),
    clipId: `ed-tok-clip-${uid}-${index}`,
    selected: isSelected({ collection: 'tokens', id: token.canonical_id }),
  }
}))

const failed = ref(new Set<string>())
function failedKey(id: string, url: string): string { return `${id}|${url}` }
function onImageError(id: string, url: string) { failed.value.add(failedKey(id, url)) }

const walls = computed(() => Object.values(props.scene.placeables.walls).map(wall => {
  const { x0, y0, x1, y1 } = wall.endpoints
  return {
    wall,
    mx: (x0 + x1) / 2,
    my: (y0 + y1) / 2,
    isDoor: wall.door > 0,
    isSecret: wall.door === 2,
    isOpen: wall.door > 0 && wall.door_state === 1,
    isLocked: wall.door > 0 && wall.door_state === 2,
    selected: isSelected({ collection: 'walls', id: wall.canonical_id }),
  }
}))

const lights = computed(() => Object.values(props.scene.placeables.lights).map((light, index) => {
  const maxRadius = Math.max(light.radius.dim, light.radius.bright, 12)
  const isCone = light.angle > 0 && light.angle < 360
  return {
    light,
    color: light.color || '#ffd27f',
    maxRadius,
    hitRadius: Math.max(light.radius.dim, 16),
    isCone,
    coneClipId: `ed-light-cone-${uid}-${index}`,
    conePath: isCone ? lightConePath(light.position.x, light.position.y, maxRadius * 1.05, light.rotation, light.angle) : '',
    selected: isSelected({ collection: 'lights', id: light.canonical_id }),
  }
}))

const darknessOpacity = computed(() => {
  const env = props.scene.environment
  if (!env || env.global_illumination) return 0
  return Math.min(1, Math.max(0, env.darkness)) * 0.65
})

const notes = computed(() => Object.values(props.scene.placeables.notes).map(note => ({
  note,
  selected: isSelected({ collection: 'notes', id: note.canonical_id }),
})))

const handleToken = computed(() => {
  if (props.selection.length !== 1) return null
  const ref = props.selection[0]!
  if (ref.collection !== 'tokens') return null
  const token = tokenAt(ref)
  if (!token || token.locked) return null
  return {
    ref,
    token,
    width: token.size.width * cellSize.value,
    height: token.size.height * cellSize.value,
    size: 12 / zoom.value,
    rotationOffset: 26 / zoom.value,
  }
})

function isEditableTarget(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null
  if (!element) return false
  if (element.isContentEditable) return true
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(element.tagName)) return true
  return Boolean(element.closest?.('[contenteditable="true"]'))
}

function onKeyDown(e: KeyboardEvent) {
  if (e.code !== 'Space' || isEditableTarget(e.target)) return
  // Holding Space is a pan modifier; stop the page from scrolling instead.
  e.preventDefault()
  spacePressed.value = true
}
function onKeyUp(e: KeyboardEvent) {
  if (e.code === 'Space') spacePressed.value = false
}
function onWindowBlur() {
  spacePressed.value = false
}

watch(() => props.scene.canonical_id, () => { fitView() })

onMounted(() => {
  measure()
  fitView()
  svgEl.value?.addEventListener('wheel', onWheel, { passive: false })
  window.addEventListener('resize', measure)
  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('keyup', onKeyUp)
  window.addEventListener('blur', onWindowBlur)
})
onBeforeUnmount(() => {
  svgEl.value?.removeEventListener('wheel', onWheel)
  window.removeEventListener('resize', measure)
  window.removeEventListener('keydown', onKeyDown)
  window.removeEventListener('keyup', onKeyUp)
  window.removeEventListener('blur', onWindowBlur)
})
</script>

<template>
  <div class="tactical-board-viewport editor-board-viewport">
    <svg
      ref="svgEl"
      :viewBox="viewBox"
      class="tactical-board-svg editor-board-svg"
      :class="[spacePressed ? 'editor-tool-pan' : `editor-tool-${tool}`]"
      role="application"
      :aria-label="`Scene editor canvas: ${scene.display_name || scene.canonical_id}`"
      preserveAspectRatio="xMidYMid meet"
      data-testid="editor-board-svg"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="onPointerUp"
    >
      <defs>
        <radialGradient :id="dimGradId" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="1" />
          <stop offset="50%" stop-color="#ffffff" stop-opacity="0.6" />
          <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
        </radialGradient>
        <radialGradient :id="brightGradId" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="1" />
          <stop offset="58%" stop-color="#ffffff" stop-opacity="0.8" />
          <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
        </radialGradient>
        <mask :id="dimMaskId" maskContentUnits="objectBoundingBox">
          <rect x="0" y="0" width="1" height="1" :fill="`url(#${dimGradId})`" />
        </mask>
        <mask :id="brightMaskId" maskContentUnits="objectBoundingBox">
          <rect x="0" y="0" width="1" height="1" :fill="`url(#${brightGradId})`" />
        </mask>
        <radialGradient :id="darknessCutGradId" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#000000" stop-opacity="0.96" />
          <stop offset="55%" stop-color="#000000" stop-opacity="0.7" />
          <stop offset="100%" stop-color="#000000" stop-opacity="0" />
        </radialGradient>
        <mask v-if="darknessOpacity > 0" :id="darknessMaskId">
          <rect :x="sceneRect.x" :y="sceneRect.y" :width="sceneRect.width" :height="sceneRect.height" fill="#ffffff" />
          <g v-for="item in lights.filter(l => !l.light.hidden)" :key="`ed-cut-${item.light.canonical_id}`" :clip-path="item.isCone ? `url(#${item.coneClipId})` : undefined">
            <ellipse :cx="item.light.position.x" :cy="item.light.position.y" :rx="item.maxRadius" :ry="item.maxRadius" :fill="`url(#${darknessCutGradId})`" />
          </g>
        </mask>
        <clipPath v-for="item in lights.filter(i => i.isCone)" :key="`ed-clip-${item.light.canonical_id}`" :id="item.coneClipId">
          <path :d="item.conePath" />
        </clipPath>
        <radialGradient :id="glossGradId" cx="32%" cy="26%" r="70%">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="0.32" />
          <stop offset="55%" stop-color="#ffffff" stop-opacity="0.04" />
          <stop offset="100%" stop-color="#000000" stop-opacity="0.36" />
        </radialGradient>
        <clipPath v-for="item in tokens" :key="`ed-tok-clip-${item.token.canonical_id}`" :id="item.clipId">
          <ellipse :cx="item.cx" :cy="item.cy" :rx="item.radius" :ry="item.radius" />
        </clipPath>
      </defs>

      <BoardBackground :background="scene.background" :rect="sceneRect" :core-rect="coreRect" :game-key="gameKey" />
      <BoardGrid :grid="scene.grid" :rect="sceneRect" :origin="gridOrigin" />

      <rect
        v-if="darknessOpacity > 0 && sceneRect.width > 0 && sceneRect.height > 0"
        :x="sceneRect.x"
        :y="sceneRect.y"
        :width="sceneRect.width"
        :height="sceneRect.height"
        class="board-darkness-overlay"
        :opacity="darknessOpacity"
        :mask="`url(#${darknessMaskId})`"
        pointer-events="none"
      />

      <g data-testid="editor-lights" class="board-lights-glow-layer">
        <g
          v-for="item in lights"
          :key="item.light.canonical_id"
          :opacity="item.light.hidden ? 0.42 : 1"
          data-testid="editor-light"
          :data-id="item.light.canonical_id"
          @pointerdown="onItemPointerDown({ collection: 'lights', id: item.light.canonical_id }, $event)"
        >
          <g :clip-path="item.isCone ? `url(#${item.coneClipId})` : undefined">
            <circle
              v-if="item.light.radius.dim > 0"
              :cx="item.light.position.x"
              :cy="item.light.position.y"
              :r="item.light.radius.dim"
              :fill="item.color"
              :opacity="0.18 * item.light.intensity"
              :mask="`url(#${dimMaskId})`"
            />
            <circle
              v-if="item.light.radius.bright > 0"
              :cx="item.light.position.x"
              :cy="item.light.position.y"
              :r="item.light.radius.bright"
              :fill="item.color"
              :opacity="0.34 * item.light.intensity"
              :mask="`url(#${brightMaskId})`"
            />
          </g>
          <ellipse
            :cx="item.light.position.x"
            :cy="item.light.position.y"
            :rx="8 / zoom"
            :ry="8 / zoom"
            :fill="item.color"
            class="editor-light-anchor"
            vector-effect="non-scaling-stroke"
          />
          <circle
            :cx="item.light.position.x"
            :cy="item.light.position.y"
            :r="item.hitRadius"
            class="editor-hit"
            :class="{ 'editor-selected-ring': item.selected }"
          />
        </g>
      </g>

      <g data-testid="editor-walls">
        <g
          v-for="item in walls"
          :key="item.wall.canonical_id"
          data-testid="editor-wall"
          :data-id="item.wall.canonical_id"
          @pointerdown="onItemPointerDown({ collection: 'walls', id: item.wall.canonical_id }, $event)"
        >
          <line
            :x1="item.wall.endpoints.x0"
            :y1="item.wall.endpoints.y0"
            :x2="item.wall.endpoints.x1"
            :y2="item.wall.endpoints.y1"
            class="editor-hit-line"
          />
          <line
            :x1="item.wall.endpoints.x0"
            :y1="item.wall.endpoints.y0"
            :x2="item.wall.endpoints.x1"
            :y2="item.wall.endpoints.y1"
            :class="['board-wall-casing', { 'board-wall-open': item.isOpen }]"
            vector-effect="non-scaling-stroke"
          />
          <line
            :x1="item.wall.endpoints.x0"
            :y1="item.wall.endpoints.y0"
            :x2="item.wall.endpoints.x1"
            :y2="item.wall.endpoints.y1"
            :class="[
              'board-wall',
              {
                'board-wall-door': item.isDoor,
                'board-wall-secret': item.isSecret,
                'board-wall-open': item.isOpen,
                'board-wall-locked': item.isLocked,
                'editor-selected-line': item.selected,
              },
            ]"
            vector-effect="non-scaling-stroke"
          />
          <ellipse :cx="item.wall.endpoints.x0" :cy="item.wall.endpoints.y0" :rx="3.5 / zoom" :ry="3.5 / zoom" class="editor-wall-joint" />
          <ellipse :cx="item.wall.endpoints.x1" :cy="item.wall.endpoints.y1" :rx="3.5 / zoom" :ry="3.5 / zoom" class="editor-wall-joint" />
          <g v-if="item.isDoor" :transform="`translate(${item.mx},${item.my})`" class="board-door-badge" :class="{ 'is-open': item.isOpen, 'is-locked': item.isLocked, 'is-secret': item.isSecret }">
            <rect x="-10" y="-10" width="20" height="20" rx="5" class="board-door-badge-bg" vector-effect="non-scaling-stroke" />
            <path v-if="item.isLocked" d="M-3.5 0h7v5.5h-7zM-2 0v-2a2 2 0 0 1 4 0V0" class="board-door-badge-icon" fill="none" vector-effect="non-scaling-stroke" />
            <path v-else-if="item.isSecret" d="M0 -4.5L4.5 0L0 4.5L-4.5 0Z" class="board-door-badge-icon" fill="none" vector-effect="non-scaling-stroke" />
            <path v-else-if="item.isOpen" d="M-4 3.5V-4.5H3.5M-4 -4.5L2.5 2.5" class="board-door-badge-icon" fill="none" vector-effect="non-scaling-stroke" />
            <path v-else d="M-3.5 -4.5h7v9h-7z" class="board-door-badge-icon" fill="none" vector-effect="non-scaling-stroke" />
          </g>
        </g>
      </g>

      <g data-testid="editor-notes">
        <g
          v-for="item in notes"
          :key="item.note.canonical_id"
          :transform="`translate(${item.note.position.x},${item.note.position.y})`"
          data-testid="editor-note"
          :data-id="item.note.canonical_id"
          @pointerdown="onItemPointerDown({ collection: 'notes', id: item.note.canonical_id }, $event)"
        >
          <path d="M0 0 C-10 -10 -12 -22 0 -28 C12 -22 10 -10 0 0 Z" class="editor-note-marker" :class="{ 'editor-selected-ring': item.selected }" vector-effect="non-scaling-stroke" />
          <ellipse cx="0" cy="-16" rx="4" ry="4" class="board-note-pin-dot" />
          <text y="16" text-anchor="middle" class="editor-note-text">{{ item.note.text || item.note.canonical_id }}</text>
        </g>
      </g>

      <g data-testid="editor-tokens">
        <g
          v-for="item in tokens"
          :key="item.token.canonical_id"
          :transform="`translate(${item.token.position.x},${item.token.position.y})`"
          :opacity="(item.token.hidden ? 0.45 : 1) * item.token.alpha"
          data-testid="editor-token"
          :data-id="item.token.canonical_id"
          @pointerdown="onItemPointerDown({ collection: 'tokens', id: item.token.canonical_id }, $event)"
        >
          <ellipse class="board-token-shadow" :cx="item.cx" :cy="item.cy + item.radius * 0.12" :rx="item.radius * 0.96" :ry="item.radius * 0.88" />
          <g :transform="`rotate(${item.token.rotation} ${item.cx} ${item.cy})`">
            <path
              v-if="item.radius > 6"
              class="board-token-facing"
              :fill="item.palette.rim"
              :d="`M${item.cx} ${(item.cy + item.radius + Math.max(4, item.radius * 0.22)).toFixed(1)}`
                + `L${(item.cx - Math.max(4, item.radius * 0.16)).toFixed(1)} ${(item.cy + item.radius - 1).toFixed(1)}`
                + `L${(item.cx + Math.max(4, item.radius * 0.16)).toFixed(1)} ${(item.cy + item.radius - 1).toFixed(1)}Z`"
            />
            <image
              v-if="item.url && !failed.has(failedKey(item.token.canonical_id, item.url))"
              :href="item.url"
              :x="item.cx - item.radius"
              :y="item.cy - item.radius"
              :width="item.radius * 2"
              :height="item.radius * 2"
              :clip-path="`url(#${item.clipId})`"
              preserveAspectRatio="xMidYMid slice"
              @error="onImageError(item.token.canonical_id, item.url)"
            />
            <circle
              v-else
              :cx="item.cx"
              :cy="item.cy"
              :r="item.radius"
              :fill="item.palette.core"
              class="board-token-fallback"
              vector-effect="non-scaling-stroke"
            />
            <ellipse :cx="item.cx" :cy="item.cy" :rx="item.radius" :ry="item.radius" :fill="`url(#${glossGradId})`" pointer-events="none" />
            <ellipse :cx="item.cx" :cy="item.cy" :rx="item.radius" :ry="item.radius" fill="none" :stroke="item.palette.rim" class="board-token-ring-outer" vector-effect="non-scaling-stroke" />
            <rect
              v-if="item.selected"
              :width="item.width"
              :height="item.height"
              class="editor-selection-box"
              vector-effect="non-scaling-stroke"
            />
          </g>
          <text
            v-if="!item.url || failed.has(failedKey(item.token.canonical_id, item.url))"
            :x="item.cx"
            :y="item.cy"
            :font-size="Math.max(11, item.radius * 0.72)"
            text-anchor="middle"
            dominant-baseline="central"
            class="board-token-initials"
            pointer-events="none"
          >{{ item.initials }}</text>
          <g
            v-if="item.label"
            class="board-token-nameplate"
            pointer-events="none"
            :transform="`translate(${item.cx}, ${item.cy + item.radius + Math.max(13, item.radius * 0.34)})`"
          >
            <rect
              :x="-Math.max(item.radius * 0.95, item.shortLabel.length * Math.max(5, item.radius * 0.16) + 12) / 2"
              :y="-Math.max(8, item.radius * 0.22)"
              :width="Math.max(item.radius * 0.95, item.shortLabel.length * Math.max(5, item.radius * 0.16) + 12)"
              :height="Math.max(16, item.radius * 0.44)"
              rx="5"
              class="board-token-nameplate-bg"
            />
            <text text-anchor="middle" dominant-baseline="central" :font-size="Math.max(10, Math.min(18, item.radius * 0.29))" class="board-token-nameplate-text">{{ item.shortLabel }}</text>
          </g>
        </g>
      </g>

      <g v-if="handleToken" data-testid="editor-handles">
        <line
          :x1="handleToken.token.position.x + handleToken.width / 2"
          :y1="handleToken.token.position.y"
          :x2="handleToken.token.position.x + handleToken.width / 2"
          :y2="handleToken.token.position.y - handleToken.rotationOffset"
          class="editor-handle-stem"
          vector-effect="non-scaling-stroke"
        />
        <circle
          :cx="handleToken.token.position.x + handleToken.width / 2"
          :cy="handleToken.token.position.y - handleToken.rotationOffset"
          :r="handleToken.size / 2"
          class="editor-handle"
          data-testid="editor-rotate-handle"
          @pointerdown="onHandlePointerDown('rotate', handleToken.ref, $event)"
        />
        <rect
          :x="handleToken.token.position.x + handleToken.width - handleToken.size / 2"
          :y="handleToken.token.position.y + handleToken.height - handleToken.size / 2"
          :width="handleToken.size"
          :height="handleToken.size"
          class="editor-handle"
          data-testid="editor-resize-handle"
          @pointerdown="onHandlePointerDown('resize', handleToken.ref, $event)"
        />
      </g>

      <g v-if="wallPreview">
        <line
          :x1="wallPreview.x0"
          :y1="wallPreview.y0"
          :x2="wallPreview.x1"
          :y2="wallPreview.y1"
          class="editor-wall-preview"
          vector-effect="non-scaling-stroke"
          data-testid="editor-wall-preview"
        />
        <g v-if="wallPreviewLabel" :transform="`translate(${wallPreviewLabel.mx},${wallPreviewLabel.my})`" pointer-events="none">
          <rect :x="-34 / zoom" :y="-12 / zoom" :width="68 / zoom" :height="24 / zoom" :rx="12 / zoom" class="board-ruler-pill" vector-effect="non-scaling-stroke" />
          <text text-anchor="middle" dominant-baseline="central" :font-size="11 / zoom" class="board-ruler-text">{{ wallPreviewLabel.text }}</text>
        </g>
      </g>
      <rect
        v-if="marquee"
        :x="marquee.x"
        :y="marquee.y"
        :width="marquee.width"
        :height="marquee.height"
        class="editor-marquee"
        vector-effect="non-scaling-stroke"
        data-testid="editor-marquee"
      />
    </svg>
    <div class="editor-board-zoom tactical-board-controls-floating">
      <button type="button" :aria-label="copy.zoomOut" :title="copy.zoomOut" data-testid="editor-zoom-out" @click="zoomBy(0.8)">−</button>
      <span class="tactical-board-zoom-readout">{{ zoomPercent }}</span>
      <button type="button" :aria-label="copy.zoomIn" :title="copy.zoomIn" data-testid="editor-zoom-in" @click="zoomBy(1.25)">+</button>
      <button type="button" :title="copy.resetView" data-testid="editor-reset-view" @click="fitView()">⤢</button>
    </div>
  </div>
</template>
