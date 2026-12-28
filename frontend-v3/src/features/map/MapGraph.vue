<script setup lang="ts">
import { computed, ref } from 'vue'
import { Layers, LocateFixed, Minus, Plus } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { MapBand, MapData, MapEdgeStyle, MapLocation, MapRouteGroup } from './types'
import { forceLayout, type MapNode } from './mapLayout'
import {
  buildStationBoxes,
  computeLabelPlacements,
  computePreviewViewBox,
  LABEL_CANDIDATES,
  type MapGraphEdge,
  type StationBox,
} from './mapStationBoxes'
import { routeStationEdges, type EdgeRoute } from './mapRouting'
import { useMapViewport } from './useMapViewport'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  map?: MapData | null
  currentScene?: string
  variant?: 'compact' | 'workspace' | 'preview'
  selectedLocationId?: string
  highlightedIds?: Set<string> | null
  showHeader?: boolean
}>(), {
  map: null,
  currentScene: '',
  variant: 'compact',
  selectedLocationId: '',
  highlightedIds: null,
  showHeader: false,
})

const emit = defineEmits<{
  'location-select': [location: MapLocation]
}>()

const { t } = useAppLocale()
const clipPrefix = `v3-map-station-${Math.random().toString(36).slice(2, 9)}`
const svgEl = ref<SVGSVGElement | null>(null)

const locations = computed<MapLocation[]>(() => props.map?.locations || [])
const assetCount = computed(() => {
  const assets = props.map?.assets || {}
  return (assets.icons?.length || 0) + (assets.scenes?.length || 0)
})
const backgroundUrl = computed(() => props.map?.active_map?.background?.url || '')
const mapName = computed(() => props.map?.active_map?.name || t('mapTitle'))
const visibilityHint = computed(() => {
  const hint = props.map?.visibility_hint
  if (hint === 'no_visible_locations') return t('mapNoVisibleLocations')
  if (hint === 'players_see_no_locations') return t('mapPlayersSeeNoLocations')
  return ''
})
const locationIndex = computed(() => new Map(
  locations.value.map(loc => [String(loc.id ?? loc.name ?? ''), loc]),
))

const isWorkspace = computed(() => props.variant === 'workspace')
const isPreview = computed(() => props.variant === 'preview')
const layoutStyle = computed(() => props.map?.active_map?.layout_style || 'auto')
const stationDeclared = computed(() => {
  const active = props.map?.active_map
  if (!active) return false
  return (active.bands?.length ?? 0) > 0 || (active.route_groups?.length ?? 0) > 0
})
const isStation = computed(() => (
  layoutStyle.value === 'station'
  || (layoutStyle.value !== 'dot' && (stationDeclared.value || isWorkspace.value) && locations.value.length > 0)
))

const bands = computed<MapBand[]>(() => props.map?.active_map?.bands || [])
const routeGroups = computed<MapRouteGroup[]>(() => props.map?.active_map?.route_groups || [])
const declaredEdges = computed<MapEdgeStyle[]>(() => props.map?.active_map?.edges || [])

const nodes = computed<MapNode[]>(() =>
  forceLayout(locations.value, {
    anchorId: String(props.map?.current_location_id || props.currentScene || '') || undefined,
  }),
)
const currentNode = computed(() => nodes.value.find(node => node.current))

const edges = computed<MapGraphEdge[]>(() => {
  const out: MapGraphEdge[] = []
  const idx = new Map<string, number>()
  const nameIdx = new Map<string, number>()
  nodes.value.forEach((n, i) => {
    idx.set(n.id, i)
    nameIdx.set(n.name, i)
    nameIdx.set(n.id, i)
  })
  const seen = new Set<string>()
  for (const loc of locations.value) {
    const ai = idx.get(String(loc.id ?? loc.name ?? ''))
    if (ai === undefined) continue
    for (const target of loc.connected_to || []) {
      const bi = nameIdx.get(String(target))
      if (bi === undefined || bi === ai) continue
      const key = ai < bi ? `${ai}-${bi}` : `${bi}-${ai}`
      if (seen.has(key)) continue
      seen.add(key)
      const a = nodes.value[ai]
      const b = nodes.value[bi]
      out.push({ aId: a.id, bId: b.id, x1: a.x, y1: a.y, x2: b.x, y2: b.y })
    }
  }
  return out
})

const stations = computed<StationBox[]>(() => (
  isStation.value
    ? buildStationBoxes(nodes.value, edges.value, locationIndex.value, { preview: isPreview.value })
    : []
))

const edgeRoutes = computed<EdgeRoute[]>(() => (
  isStation.value
    ? routeStationEdges(stations.value, edges.value, {
        bands: bands.value,
        routeGroups: routeGroups.value,
        edgeStyles: declaredEdges.value,
      })
    : []
))

const bandDividers = computed<number[]>(() =>
  bands.value
    .map(b => b.divider_after)
    .filter((v): v is number => typeof v === 'number' && Number.isFinite(v)),
)

const showLegend = computed(() => isWorkspace.value && isStation.value && routeGroups.value.length > 0)
const legendOpenMobile = ref(false)
const legendSummary = computed(() => (
  bands.value.length
    ? t('mapLegendPlacesAndBands', { count: stations.value.length, bands: bands.value.length })
    : t('mapLegendPlaces', { count: stations.value.length })
))

const labelPlacements = computed(() => (
  isStation.value ? new Map() : computeLabelPlacements(nodes.value, edges.value)
))

const previewViewBox = computed(() => computePreviewViewBox(stations.value, edgeRoutes.value, bands.value))
const previewBounds = computed(() => {
  const [x, , w] = previewViewBox.value.split(' ').map(Number)
  return { x1: x + 0.5, x2: x + w - 0.5, labelX: x + 1.2 }
})

const focusPoint = computed(() => {
  const curStation = isStation.value ? stations.value.find(s => s.node.current)?.node : undefined
  return curStation || currentNode.value
})

const {
  zoom,
  centerX,
  centerY,
  resetToDefault,
  resetView,
  zoomBy,
  onPointerDown,
  onPointerMove,
  onPointerUp,
  wasDragged,
} = useMapViewport({
  map: computed(() => props.map),
  isStaticPreview: computed(() => isPreview.value && isStation.value),
  focusPoint,
  svgEl,
})

const viewBox = computed(() => {
  if (isPreview.value && isStation.value) return previewViewBox.value
  const w = 100 / zoom.value
  const h = 100 / zoom.value
  return `${centerX.value - w / 2} ${centerY.value - h / 2} ${w} ${h}`
})

defineExpose({ resetView, resetToDefault })

function labelFor(node: MapNode) {
  return labelPlacements.value.get(node.id) || LABEL_CANDIDATES[2]
}

function routePoints(route: EdgeRoute): string {
  return route.points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ')
}

function isDimmed(id: string): boolean {
  return Boolean(props.highlightedIds && !props.highlightedIds.has(id))
}

function iconUrl(id: string): string {
  return String(locationIndex.value.get(id)?.icon_url || '')
}

function onNodeClick(id: string, name: string) {
  if (wasDragged()) return
  const loc = locationIndex.value.get(id) || locations.value.find(item => item.name === name)
  if (loc) emit('location-select', loc)
}
</script>

<template>
  <section class="map-graph" :class="[`map-graph-${variant}`, { 'has-background': Boolean(backgroundUrl) }]">
    <div v-if="showHeader" class="flex items-center justify-between gap-2 mb-2">
      <h3 class="text-xs font-semibold text-[var(--text-primary)] truncate">{{ mapName }}</h3>
      <button
        v-if="nodes.length"
        type="button"
        class="inline-flex items-center gap-1 h-7 px-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer"
        :title="t('mapRecenterTitle')"
        @click="resetView(true)"
      >
        <LocateFixed class="h-3.5 w-3.5" />
        <span>{{ t('mapRecenter') }}</span>
      </button>
    </div>

    <div
      v-if="nodes.length"
      class="map-viewport relative rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/90 overflow-hidden select-none"
      :class="variant === 'compact' ? 'h-[240px]' : variant === 'preview' ? 'h-[210px]' : 'h-[52dvh] min-h-[280px] sm:h-[480px]'"
    >
      <img v-if="backgroundUrl" :src="backgroundUrl" alt="" class="map-bg-img">
      <span v-if="backgroundUrl" class="map-bg-shade" aria-hidden="true" />
      <svg
        ref="svgEl"
        :viewBox="viewBox"
        class="map-svg"
        role="img"
        :aria-label="mapName"
        preserveAspectRatio="xMidYMid meet"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="onPointerUp"
      >
        <template v-if="isStation">
          <defs>
            <clipPath v-for="(s, i) in stations" :key="`clip-${s.node.id}`" :id="`${clipPrefix}-${i}`">
              <circle :cx="s.x0 + 3.15" :cy="s.node.y" r="1.7" />
            </clipPath>
          </defs>
          <g v-if="bands.length" aria-hidden="true">
            <line
              v-for="(y, idx) in bandDividers"
              :key="`band-div-${idx}-${y}`"
              :x1="isPreview ? previewBounds.x1 : -49.5"
              :y1="y"
              :x2="isPreview ? previewBounds.x2 : 49.5"
              :y2="y"
              class="map-band-line"
            />
            <text
              v-for="band in bands"
              :key="`band-label-${band.id}`"
              :x="isPreview ? previewBounds.labelX : -47.5"
              :y="band.y"
              dominant-baseline="middle"
              class="map-band-label"
            >{{ band.label }}</text>
          </g>
          <g>
            <g v-for="(r, i) in edgeRoutes" :key="`route-${r.aId}-${r.bId}-${i}`">
              <polyline :points="routePoints(r)" class="map-route map-route-underlay" />
              <polyline :points="routePoints(r)" :class="['map-route', `map-route-tone-${r.tone}`]" />
            </g>
          </g>
          <g
            v-for="(s, i) in stations"
            :key="`station-${s.node.id}`"
            :class="['map-station', { current: s.node.current, selected: selectedLocationId === s.node.id, hub: s.hub, dimmed: isDimmed(s.node.id) }]"
            role="button"
            tabindex="0"
            :aria-label="s.node.current ? t('mapCurrentLocationLabel', { name: s.node.name }) : s.node.name"
            @click="onNodeClick(s.node.id, s.node.name)"
            @keydown.enter.prevent="onNodeClick(s.node.id, s.node.name)"
            @keydown.space.prevent="onNodeClick(s.node.id, s.node.name)"
          >
            <title>{{ s.node.name }}</title>
            <rect :x="s.x0 + 0.25" :y="s.y0 + 0.38" :width="s.w" :height="s.h" rx="1.4" class="map-station-shadow" />
            <rect :x="s.x0" :y="s.y0" :width="s.w" :height="s.h" rx="1.4" class="map-station-plate" />
            <rect v-if="s.hub" :x="s.x0 + 0.5" :y="s.y0 + 0.5" :width="s.w - 1" :height="s.h - 1" rx="1.05" class="map-station-inner" />
            <template v-if="!isPreview">
              <circle :cx="s.x0 + 3.15" :cy="s.node.y" r="1.7" class="map-station-icon-bg" />
              <image
                v-if="iconUrl(s.node.id)"
                :href="iconUrl(s.node.id)"
                :x="s.x0 + 1.45"
                :y="s.node.y - 1.7"
                width="3.4"
                height="3.4"
                preserveAspectRatio="xMidYMid slice"
                :clip-path="`url(#${clipPrefix}-${i})`"
              />
              <text v-else :x="s.x0 + 3.15" :y="s.node.y + 0.72" text-anchor="middle" class="map-station-glyph">{{ s.glyph }}</text>
              <text :x="s.x0 + 5.6" :y="s.node.y + 0.76" class="map-station-name">{{ s.label }}</text>
            </template>
            <text v-else :x="s.node.x" :y="s.node.y + 1.1" text-anchor="middle" class="map-station-name preview">{{ s.label }}</text>
            <text v-if="s.node.current" :x="s.x1 - 0.8" :y="s.y0 - 0.35" text-anchor="middle" class="map-station-star">★</text>
          </g>
        </template>
        <template v-else>
          <line v-for="(e, i) in edges" :key="`e-${i}`" :x1="e.x1" :y1="e.y1" :x2="e.x2" :y2="e.y2" class="map-edge" />
          <g
            v-for="n in nodes"
            :key="n.id"
            :class="['map-node', { current: n.current, selected: selectedLocationId === n.id, dimmed: isDimmed(n.id) }]"
            :transform="`translate(${n.x},${n.y})`"
            role="button"
            tabindex="0"
            :aria-label="n.current ? t('mapCurrentLocationLabel', { name: n.name }) : n.name"
            @click="onNodeClick(n.id, n.name)"
            @keydown.enter.prevent="onNodeClick(n.id, n.name)"
            @keydown.space.prevent="onNodeClick(n.id, n.name)"
          >
            <circle r="4.6" class="map-node-target" />
            <image v-if="iconUrl(n.id)" :href="iconUrl(n.id)" x="-3.2" y="-3.2" width="6.4" height="6.4" preserveAspectRatio="xMidYMid meet" />
            <circle v-else r="3.2" class="map-node-dot" />
            <text class="map-node-label" :x="labelFor(n).dx" :y="labelFor(n).dy" :text-anchor="labelFor(n).anchor">{{ n.name }}</text>
            <text v-if="n.current" y="-6.2" text-anchor="middle" class="map-station-star">★</text>
          </g>
        </template>
      </svg>

      <div v-if="!(isPreview && isStation)" class="absolute left-2.5 bottom-2.5 z-10 flex flex-col gap-1">
        <DfButton
          size="icon"
          variant="outline"
          class="!bg-[var(--bg-surface-1)]/90 backdrop-blur"
          :title="t('mobileZoomIn')"
          :aria-label="t('mobileZoomIn')"
          data-testid="map-zoom-in"
          @click="zoomBy(1.25)"
        >
          <Plus class="h-4 w-4" />
        </DfButton>
        <DfButton
          size="icon"
          variant="outline"
          class="!bg-[var(--bg-surface-1)]/90 backdrop-blur"
          :title="t('mobileZoomOut')"
          :aria-label="t('mobileZoomOut')"
          data-testid="map-zoom-out"
          @click="zoomBy(0.8)"
        >
          <Minus class="h-4 w-4" />
        </DfButton>
      </div>

      <div v-if="showLegend" class="sm:hidden absolute right-2.5 bottom-2.5 z-10">
        <DfButton
          size="xs"
          variant="outline"
          class="!bg-[var(--bg-surface-1)]/90 backdrop-blur"
          :aria-expanded="legendOpenMobile"
          data-testid="map-legend-toggle"
          @click="legendOpenMobile = !legendOpenMobile"
        >
          <Layers class="h-3.5 w-3.5" />
          <span>{{ t('mobileToggleLegend') }}</span>
        </DfButton>
      </div>

      <div
        v-if="showLegend"
        class="map-legend"
        :class="legendOpenMobile ? 'block bottom-12 sm:bottom-3' : 'hidden sm:block'"
        aria-hidden="true"
      >
        <div class="font-semibold text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">{{ t('mapLegendTitle') }}</div>
        <div v-for="group in routeGroups" :key="group.id" class="flex items-center gap-1.5 text-[10.5px] text-[var(--text-secondary)]">
          <span :class="['map-legend-line', `tone-${group.tone}`]" />
          <span>{{ group.label }}</span>
        </div>
        <div class="flex items-center gap-1.5 text-[10.5px] text-[var(--text-secondary)]">
          <span class="text-[var(--accent-strong)]">★</span>
          <span>{{ t('mapCurrentLocation') }}</span>
        </div>
        <div class="text-[10px] text-[var(--text-muted)] mt-1 pt-1 border-t border-[var(--border-subtle)]">{{ legendSummary }}</div>
      </div>
    </div>

    <p v-else class="rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 px-4 py-8 text-center text-xs text-[var(--text-muted)]">
      {{ visibilityHint || t('noMapData') }}
    </p>
    <p v-if="nodes.length && visibilityHint" class="text-[11px] text-[var(--text-muted)] mt-1.5">{{ visibilityHint }}</p>
    <p v-if="assetCount && variant === 'compact'" class="text-[11px] text-[var(--text-muted)] mt-1">{{ t('mapAssetsLoaded', { count: assetCount }) }}</p>
  </section>
</template>

<style scoped>
.map-bg-img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; pointer-events: none; opacity: 0.72; }
.map-bg-shade { position: absolute; inset: 0; background: linear-gradient(180deg, rgba(10, 14, 22, 0.32), rgba(10, 14, 22, 0.56)); pointer-events: none; }
.map-svg { position: relative; z-index: 1; display: block; width: 100%; height: 100%; cursor: grab; touch-action: none; }
.map-svg:active { cursor: grabbing; }
.map-band-line { stroke: var(--border-default); stroke-width: 0.35; stroke-dasharray: 1.5 1.5; opacity: 0.65; }
.map-band-label { fill: var(--text-muted); font-size: 2.3px; font-weight: 600; opacity: 0.85; }
.map-route { fill: none; stroke-linecap: round; stroke-linejoin: round; }
.map-route-underlay { stroke: rgba(9, 13, 21, 0.65); stroke-width: 1.45; }
.map-route-tone-primary { stroke: var(--accent-strong); stroke-width: 0.85; }
.map-route-tone-secondary { stroke: #7dd3fc; stroke-width: 0.75; }
.map-route-tone-teal { stroke: #2dd4bf; stroke-width: 0.8; }
.map-route-tone-olive { stroke: #a3e635; stroke-width: 0.8; }
.map-route-tone-amber { stroke: #fbbf24; stroke-width: 0.8; }
.map-route-tone-crimson { stroke: #f87171; stroke-width: 0.8; }
.map-route-tone-violet { stroke: #c084fc; stroke-width: 0.8; }
.map-route-tone-muted { stroke: var(--text-muted); stroke-width: 0.65; stroke-dasharray: 1.4 1.1; }
.map-station { cursor: pointer; transition: opacity 0.16s ease; }
.map-station.dimmed, .map-node.dimmed { opacity: 0.24; }
.map-station-shadow { fill: rgba(0, 0, 0, 0.34); }
.map-station-plate { fill: var(--bg-surface-1); stroke: var(--border-default); stroke-width: 0.45; }
.map-station.selected .map-station-plate { stroke: var(--accent-strong); stroke-width: 0.8; }
.map-station.current .map-station-plate { fill: var(--bg-surface-2); stroke: var(--accent-strong); stroke-width: 0.85; }
.map-station-inner { fill: none; stroke: var(--accent-border); stroke-width: 0.28; opacity: 0.85; }
.map-station-icon-bg { fill: var(--accent-soft); stroke: var(--accent-border); stroke-width: 0.25; }
.map-station-glyph { fill: var(--accent-strong); font-size: 2.1px; font-weight: 700; }
.map-station-name { fill: var(--text-primary); font-size: 2.25px; font-weight: 600; }
.map-station-name.preview { font-size: 2.65px; }
.map-station-star { fill: var(--accent-strong); font-size: 3.6px; font-weight: 700; }
.map-edge { stroke: var(--accent-border); stroke-width: 0.55; stroke-dasharray: 1.4 1; opacity: 0.72; }
.map-node { cursor: pointer; }
.map-node-target { fill: transparent; }
.map-node-dot { fill: var(--bg-surface-2); stroke: var(--border-default); stroke-width: 0.6; }
.map-node.selected .map-node-dot { fill: var(--accent); stroke: var(--accent-strong); }
.map-node.current .map-node-dot { fill: var(--accent-strong); stroke: var(--accent-strong); }
.map-node-label { fill: var(--text-primary); font-size: 3.1px; font-weight: 600; paint-order: stroke; stroke: var(--bg-canvas); stroke-width: 0.6px; }
.map-legend { position: absolute; right: 0.75rem; bottom: 0.75rem; z-index: 2; border-radius: 0.75rem; border: 1px solid var(--border-subtle); background: color-mix(in srgb, var(--bg-surface-1) 90%, transparent); backdrop-filter: blur(8px); padding: 0.5rem 0.65rem; min-width: 120px; }
@media (max-width: 639px) { .map-legend { bottom: 3.25rem; } }
.map-legend-line { display: inline-block; width: 14px; height: 2.5px; border-radius: 2px; background: var(--accent-strong); }
.map-legend-line.tone-secondary { background: #7dd3fc; }
.map-legend-line.tone-teal { background: #2dd4bf; }
.map-legend-line.tone-olive { background: #a3e635; }
.map-legend-line.tone-amber { background: #fbbf24; }
.map-legend-line.tone-crimson { background: #f87171; }
.map-legend-line.tone-violet { background: #c084fc; }
.map-legend-line.tone-muted { background: var(--text-muted); }
</style>
