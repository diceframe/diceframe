<script setup lang="ts">
import { useId } from 'vue'
import { Compass, Minus, Plus, RotateCcw, SlidersHorizontal } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { TacticalSceneProjection } from '@/api/types'
import type { SelectedPlaceableKind } from './TacticalPlaceableInspector.vue'
import { useAppLocale } from '@/lib/i18n'
import { useTacticalBoardCanvas } from './useTacticalBoardCanvas'

const props = defineProps<{
  scene: TacticalSceneProjection | null
  resolvedBgUrl: string
  defaultBattlemapUrl: string
  tokenPortraits: Record<string, string>
  showGrid: boolean
  showLights: boolean
  showWalls: boolean
  showLabels: boolean
  rulerActive: boolean
  editMode: boolean
  selectedKind: SelectedPlaceableKind | null
  selectedId: string
  isGm: boolean
  activeUserId: string
}>()

const editTool = defineModel<'select' | 'wall' | 'door' | 'light'>('editTool', { required: true })

const emit = defineEmits<{
  'select-placeable': [kind: SelectedPlaceableKind, id: string, openInspector: boolean]
  'add-wall': [payload: {
    endpoints: { x0: number; y0: number; x1: number; y1: number }
    door?: number
    door_state?: number
    restrictions?: { move: number; sight: number; sound: number; light: number }
  }]
  'add-light': [payload: { position: { x: number; y: number }; radius: { dim: number; bright: number }; color: string }]
  'move-token': [tokenId: string, x: number, y: number]
  'update-scene': [patch: Record<string, unknown>]
  'door-toggle': [wallId: string, currentDoorState: number]
  'scene-reset': []
}>()

const { t } = useAppLocale()
const uid = useId()

const {
  zoom,
  svgEl,
  hoverCoord,
  ruler,
  pings,
  wallDraft,
  sceneRect,
  viewBox,
  gridLines,
  tokens,
  walls,
  lights,
  darknessOpacity,
  coordHeaders,
  rulerText,
  fitView,
  onTokenPointerDown,
  onPointerDown,
  onPointerMove,
  onPointerUp,
  onDblClick,
  updateDarkness,
  zoomBy,
} = useTacticalBoardCanvas({
  scene: () => props.scene,
  tokenPortraits: () => props.tokenPortraits,
  isGm: () => props.isGm,
  activeUserId: () => props.activeUserId,
  rulerActive: () => props.rulerActive,
  editMode: () => props.editMode,
  editTool: () => editTool.value,
  onSelectPlaceable: (kind, id, openInspector) => emit('select-placeable', kind, id, openInspector),
  onAddWall: payload => emit('add-wall', payload),
  onAddLight: payload => emit('add-light', payload),
  onMoveToken: (id, x, y) => emit('move-token', id, x, y),
  onUpdateScene: patch => emit('update-scene', patch),
  onDoorToggle: (wallId, state) => emit('door-toggle', wallId, state),
  onSceneReset: () => emit('scene-reset'),
})
</script>

<template>
  <div class="df-on-media relative flex-1 min-h-0 overflow-hidden bg-[#070b12]">
    <svg
      ref="svgEl"
      :viewBox="viewBox"
      class="block w-full h-full select-none touch-none"
      :class="rulerActive || (editMode && editTool !== 'select') ? 'cursor-crosshair' : 'cursor-grab active:cursor-grabbing'"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="onPointerUp"
      @dblclick="onDblClick"
    >
      <defs>
        <radialGradient :id="`v3-mat-glow-${uid}`" cx="50%" cy="46%" r="65%">
          <stop offset="0%" stop-color="#192438" />
          <stop offset="100%" stop-color="#0b1019" />
        </radialGradient>
        <radialGradient :id="`v3-light-falloff-${uid}`" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="1" />
          <stop offset="52%" stop-color="#ffffff" stop-opacity="0.48" />
          <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
        </radialGradient>
        <mask :id="`v3-light-mask-${uid}`" maskContentUnits="objectBoundingBox">
          <rect x="0" y="0" width="1" height="1" :fill="`url(#v3-light-falloff-${uid})`" />
        </mask>
        <clipPath :id="`v3-scene-clip-${uid}`">
          <rect :x="sceneRect.x" :y="sceneRect.y" :width="sceneRect.width" :height="sceneRect.height" />
        </clipPath>
        <mask v-if="darknessOpacity > 0" :id="`v3-dark-mask-${uid}`">
          <rect :x="sceneRect.x" :y="sceneRect.y" :width="sceneRect.width" :height="sceneRect.height" fill="#ffffff" />
          <circle
            v-for="l in (showLights ? lights : [])"
            :key="`dk-${l.id}`"
            :cx="l.x"
            :cy="l.y"
            :r="Math.max(l.dimR, l.brightR, 1)"
            fill="#000000"
            fill-opacity="0.82"
          />
        </mask>
        <clipPath v-for="tok in tokens" :key="`clip-${tok.id}`" :id="`v3-tok-clip-${tok.id}`">
          <circle :cx="tok.cx" :cy="tok.cy" :r="tok.r - 2" />
        </clipPath>
      </defs>

      <rect :x="sceneRect.x" :y="sceneRect.y" :width="sceneRect.width" :height="sceneRect.height" :fill="`url(#v3-mat-glow-${uid})`" stroke="rgba(223,160,72,0.45)" stroke-width="2" vector-effect="non-scaling-stroke" />
      <image :href="resolvedBgUrl || defaultBattlemapUrl" :x="sceneRect.x" :y="sceneRect.y" :width="sceneRect.width" :height="sceneRect.height" :preserveAspectRatio="resolvedBgUrl ? 'none' : 'xMidYMid slice'" />
      <rect
        v-if="darknessOpacity > 0"
        :x="sceneRect.x"
        :y="sceneRect.y"
        :width="sceneRect.width"
        :height="sceneRect.height"
        fill="#03060c"
        :fill-opacity="darknessOpacity"
        :mask="`url(#v3-dark-mask-${uid})`"
        pointer-events="none"
      />

      <g v-if="showGrid && scene?.grid?.type !== 'gridless'" pointer-events="none">
        <line v-for="(line, i) in gridLines" :key="i" :x1="line.x1" :y1="line.y1" :x2="line.x2" :y2="line.y2" :stroke="line.major ? 'rgba(223,160,72,0.3)' : (scene?.grid?.color || 'rgba(148,163,184,0.18)')" :stroke-opacity="line.major ? 0.5 : (scene?.grid?.alpha ?? 0.25)" :stroke-width="line.major ? 1.4 : 1" vector-effect="non-scaling-stroke" />
        <text v-for="col in coordHeaders.cols" :key="`c-${col.label}`" :x="col.x" :y="sceneRect.y + 14" text-anchor="middle" fill="rgba(226,232,240,0.45)" font-size="11" font-family="monospace">{{ col.label }}</text>
        <text v-for="row in coordHeaders.rows" :key="`r-${row.label}`" :x="sceneRect.x + 12" :y="row.y" text-anchor="middle" dominant-baseline="central" fill="rgba(226,232,240,0.45)" font-size="11" font-family="monospace">{{ row.label }}</text>
      </g>

      <!-- Click-selectable Lights (feathered glow clipped strictly inside scene bounds) -->
      <g v-if="showLights" :clip-path="`url(#v3-scene-clip-${uid})`">
        <g v-for="l in lights" :key="l.id">
          <circle :cx="l.x" :cy="l.y" :r="l.dimR" :fill="l.color" fill-opacity="0.18" :mask="`url(#v3-light-mask-${uid})`" pointer-events="none" />
          <circle v-if="l.brightR > 0" :cx="l.x" :cy="l.y" :r="l.brightR" :fill="l.color" fill-opacity="0.28" :mask="`url(#v3-light-mask-${uid})`" pointer-events="none" />
          <template v-if="editMode || (selectedKind === 'light' && selectedId === l.id)">
            <circle :cx="l.x" :cy="l.y" :r="l.dimR" fill="none" :stroke="l.color" stroke-opacity="0.4" stroke-width="1.2" stroke-dasharray="6 5" vector-effect="non-scaling-stroke" pointer-events="none" />
            <circle v-if="l.brightR > 0" :cx="l.x" :cy="l.y" :r="l.brightR" fill="none" :stroke="l.color" stroke-opacity="0.65" stroke-width="1.4" stroke-dasharray="3 3" vector-effect="non-scaling-stroke" pointer-events="none" />
          </template>
          <circle
            :cx="l.x"
            :cy="l.y"
            :r="selectedKind === 'light' && selectedId === l.id ? 8 : editMode ? 6 : 4.5"
            :fill="l.color"
            fill-opacity="0.92"
            :stroke="selectedKind === 'light' && selectedId === l.id ? '#ffffff' : 'rgba(15,23,42,0.75)'"
            stroke-width="1.6"
            class="cursor-pointer"
            vector-effect="non-scaling-stroke"
            @pointerdown.stop="emit('select-placeable', 'light', l.id, true)"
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
            @pointerdown.stop="emit('select-placeable', 'wall', w.id, true)"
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
          <!-- Door handle: click directly to toggle open/close (GM only) -->
          <circle
            v-if="w.door > 0"
            :cx="w.mx"
            :cy="w.my"
            r="8"
            :fill="w.doorState === 1 ? '#10b981' : w.doorState === 2 ? '#7f1d1d' : '#0f172a'"
            :stroke="w.doorState === 2 ? '#f87171' : '#60a5fa'"
            stroke-width="2"
            :class="isGm ? 'cursor-pointer' : 'pointer-events-none'"
            vector-effect="non-scaling-stroke"
            @pointerdown.stop="isGm && emit('door-toggle', w.id, w.doorState)"
          />
        </g>
      </g>

      <!-- Draggable Tokens with Portrait Support -->
      <g>
        <g v-for="tok in tokens" :key="tok.id" :transform="`translate(${tok.x}, ${tok.y})`" :opacity="tok.alpha" class="cursor-move" @pointerdown="onTokenPointerDown($event, tok)" @dblclick.stop="emit('select-placeable', 'token', tok.id, true)">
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
    <div v-if="isGm && editMode" class="df-liquid-pill absolute top-3 left-3.5 flex flex-wrap items-center gap-1.5 px-3 py-1.5 rounded-2xl text-xs">
      <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'select' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'select'">{{ t('tacticalSelectTool') }}</button>
      <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'wall' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'wall'">{{ t('tacticalDrawWall') }}</button>
      <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'door' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'door'">{{ t('tacticalAddDoor') }}</button>
      <button type="button" class="px-2 py-0.5 rounded-md cursor-pointer" :class="editTool === 'light' ? 'bg-[var(--accent)] text-[var(--accent-fg)] font-semibold' : 'text-slate-200'" @click="editTool = 'light'">{{ t('tacticalPlaceLight') }}</button>
      <label class="inline-flex items-center gap-1.5 text-[11px] text-slate-300 pl-2 border-l border-white/15">
        <span>{{ t('tacticalDarkness') }}</span>
        <input type="range" min="0" max="1" step="0.1" :value="Number(scene?.environment?.darkness || 0)" class="w-16 accent-[var(--accent)]" @change="updateDarkness(Number(($event.target as HTMLInputElement).value))" />
      </label>
    </div>

    <slot />

    <div v-if="isGm && selectedKind === 'token' && selectedId" class="md:hidden absolute left-3.5 bottom-3.5 z-10">
      <DfButton size="xs" variant="primary" data-testid="tactical-inspect-token-btn" @click="emit('select-placeable', 'token', selectedId, true)">
        <SlidersHorizontal class="h-3.5 w-3.5" />
        <span>{{ t('mobileInspectToken') }}</span>
      </DfButton>
    </div>

    <div v-if="hoverCoord" class="df-liquid-pill pointer-events-none hidden sm:inline-flex absolute left-3.5 bottom-3.5 items-center gap-1.5 h-8 px-3 rounded-full text-[12px] font-mono text-[var(--accent-strong)]">
      <Compass class="h-3.5 w-3.5" /><span>{{ hoverCoord }}</span>
    </div>

    <div class="df-liquid-pill absolute right-3.5 bottom-3.5 inline-flex items-center gap-1 p-1 rounded-2xl">
      <button type="button" class="h-8 w-8 sm:h-7 sm:w-7 rounded-lg grid place-items-center text-slate-200 hover:bg-white/10 cursor-pointer" :aria-label="t('combatGridZoomOut')" @click="zoomBy(0.8, 0.15, 4)"><Minus class="h-3.5 w-3.5" /></button>
      <span class="min-w-[42px] text-center text-[11px] font-mono text-slate-300 tabular-nums">{{ Math.round(zoom * 100) }}%</span>
      <button type="button" class="h-8 w-8 sm:h-7 sm:w-7 rounded-lg grid place-items-center text-slate-200 hover:bg-white/10 cursor-pointer" :aria-label="t('combatGridZoomIn')" @click="zoomBy(1.25, 0.15, 4)"><Plus class="h-3.5 w-3.5" /></button>
      <button type="button" class="h-8 sm:h-7 px-2 rounded-lg text-[11px] text-slate-200 hover:bg-white/10 inline-flex items-center gap-1 cursor-pointer" :aria-label="t('combatGridResetView')" @click="fitView"><RotateCcw class="h-3 w-3" /></button>
    </div>
  </div>
</template>
