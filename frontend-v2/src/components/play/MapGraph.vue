<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { MapBand, MapData, MapEdgeStyle, MapLocation, MapRouteGroup } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import { forceLayout, type MapNode } from '@/utils/mapLayout'
import {
  buildStationBoxes,
  computeLabelPlacements,
  computePreviewViewBox,
  LABEL_CANDIDATES,
  routeStationEdges,
  type EdgeRoute,
  type MapGraphEdge,
  type StationBox,
} from '@/utils/mapRouting'

const props = withDefaults(defineProps<{
  map?: MapData | null
  currentScene?: string
  variant?: 'compact' | 'workspace' | 'preview'
  selectedLocationId?: string
  showHeader?: boolean
}>(), {
  variant: 'compact',
  selectedLocationId: '',
  showHeader: true,
})
const emit = defineEmits<{
  'lore-click': [name: string]
  'location-select': [location: MapLocation]
}>()
const { t } = useLocale()

const clipPrefix = `map-station-icon-${Math.random().toString(36).slice(2, 9)}`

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
  locations.value.map(location => [String(location.id ?? location.name ?? ''), location]),
))

const isWorkspace = computed(() => props.variant === 'workspace')
const isPreview = computed(() => props.variant === 'preview')
const layoutStyle = computed(() => props.map?.active_map?.layout_style || 'auto')
// Compatibility: maps that never declared a station presentation keep the
// classic dot layout in every surface. Station signboards are opt-in, either
// explicitly (layout_style) or through declared bands / route groups.
const stationDeclared = computed(() => {
  const active = props.map?.active_map
  if (!active) return false
  return (active.bands?.length ?? 0) > 0 || (active.route_groups?.length ?? 0) > 0
})
const isStation = computed(() => (
  layoutStyle.value === 'station'
  || (layoutStyle.value !== 'dot' && stationDeclared.value && (isWorkspace.value || isPreview.value))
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
  const idx: Record<string, number> = {}
  nodes.value.forEach((n, i) => { idx[n.id] = i })
  const nameIdx: Record<string, number> = {}
  nodes.value.forEach((n, i) => { nameIdx[n.name] = i; nameIdx[n.id] = i })
  const seen = new Set<string>()
  for (const loc of locations.value) {
    const ai = idx[String(loc.id ?? loc.name ?? '')]
    if (ai === undefined) continue
    for (const b of loc.connected_to || []) {
      const bi = nameIdx[String(b)]
      if (bi === undefined || bi === ai) continue
      const key = ai < bi ? `${ai}-${bi}` : `${bi}-${ai}`
      if (seen.has(key)) continue
      seen.add(key)
      const a = nodes.value[ai]
      const other = nodes.value[bi]
      out.push({ aId: a.id, bId: other.id, x1: a.x, y1: a.y, x2: other.x, y2: other.y })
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

const bandDividers = computed<number[]>(() => (
  bands.value
    .map(band => band.divider_after)
    .filter((value): value is number => typeof value === 'number' && Number.isFinite(value))
))

const showLegend = computed(() => isWorkspace.value && isStation.value && routeGroups.value.length > 0)
const legendSummary = computed(() => (
  bands.value.length
    ? t('mapLegendPlacesAndBands', { count: stations.value.length, bands: bands.value.length })
    : t('mapLegendPlaces', { count: stations.value.length })
))

function routePoints(route: EdgeRoute): string {
  return route.points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ')
}

const labelPlacements = computed(() => (
  isStation.value ? new Map() : computeLabelPlacements(nodes.value, edges.value)
))

function labelFor(node: MapNode) {
  return labelPlacements.value.get(node.id) || LABEL_CANDIDATES[2]
}

// 力导向输出落在 [-50, 50]，viewBox 基线 0 0 100 100

// ---- 视图状态：zoom + 视图中心的世界坐标（centerX/Y 即视野正中所指的世界点） ----
const zoom = ref(1)
const centerX = ref(0)
const centerY = ref(0)
const svgEl = ref<SVGSVGElement | null>(null)

const MIN_ZOOM = 0.25
const MAX_ZOOM = 8

function viewportScale(targetZoom = zoom.value) {
  const nominalSize = 100 / targetZoom
  const rect = svgEl.value?.getBoundingClientRect()
  if (!rect?.width || !rect.height) {
    return 100 / nominalSize
  }
  return Math.min(rect.width / nominalSize, rect.height / nominalSize)
}

const previewViewBox = computed(() => computePreviewViewBox(stations.value, edgeRoutes.value, bands.value))
const previewBounds = computed(() => {
  const [x, , w] = previewViewBox.value.split(' ').map(Number)
  return { x1: x + 0.5, x2: x + w - 0.5, labelX: x + 1.2 }
})

const viewBox = computed(() => {
  if (isPreview.value && isStation.value) return previewViewBox.value
  const w = 100 / zoom.value
  const h = 100 / zoom.value
  return `${centerX.value - w / 2} ${centerY.value - h / 2} ${w} ${h}`
})

let resetAnim = 0

function animateTo(target: { zoom: number; centerX: number; centerY: number }) {
  const start = { zoom: zoom.value, centerX: centerX.value, centerY: centerY.value }
  const startTime = performance.now()
  const duration = 260
  const step = (now: number) => {
    const p = Math.min(1, (now - startTime) / duration)
    const ease = 1 - Math.pow(1 - p, 3)
    zoom.value = start.zoom + (target.zoom - start.zoom) * ease
    centerX.value = start.centerX + (target.centerX - start.centerX) * ease
    centerY.value = start.centerY + (target.centerY - start.centerY) * ease
    if (p < 1) { resetAnim = requestAnimationFrame(step) } else { resetAnim = 0 }
  }
  resetAnim = requestAnimationFrame(step)
}

function defaultTarget() {
  const defaultZoom = Number(props.map?.active_map?.default_view?.zoom)
  const defaultX = Number(props.map?.active_map?.default_view?.x)
  const defaultY = Number(props.map?.active_map?.default_view?.y)
  return {
    zoom: Number.isFinite(defaultZoom) ? Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, defaultZoom)) : 1,
    centerX: Number.isFinite(defaultX) ? defaultX : 0,
    centerY: Number.isFinite(defaultY) ? defaultY : 0,
  }
}

// 打开地图先按 default_view 居中展示全图，不因当前场景偏到角落。
function resetToDefault(animate = false) {
  if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
  const target = defaultTarget()
  if (!animate) { zoom.value = target.zoom; centerX.value = target.centerX; centerY.value = target.centerY; return }
  animateTo(target)
}

// 点击「回到当前场景」时把视角移到当前地点 ★ 上。
function resetView(animate = false) {
  if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
  const target = defaultTarget()
  const currentStation = isStation.value ? stations.value.find(s => s.node.current)?.node : undefined
  const focus = currentStation || currentNode.value
  if (focus) {
    target.centerX = focus.x
    target.centerY = focus.y
  }
  if (!animate) { zoom.value = target.zoom; centerX.value = target.centerX; centerY.value = target.centerY; return }
  animateTo(target)
}

// 地图首次加载或地点数量变化时回到默认视角；当前地点切换不抢用户视角。
watch(
  () => `${props.map?.active_map?.id || ''}:${props.map?.locations?.length || 0}`,
  () => { resetToDefault() },
  { immediate: true },
)

// ---- 缩放：滚轮以光标为锚点 ----
function onWheel(e: WheelEvent) {
  if (isPreview.value && isStation.value) return
  e.preventDefault()
  const factor = Math.exp(-e.deltaY * 0.002)
  const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom.value * factor))
  if (next === zoom.value) return
  const rect = (e.currentTarget as SVGSVGElement).getBoundingClientRect()
  if (!rect.width || !rect.height) { zoom.value = next; return }
  const localX = e.clientX - rect.left - rect.width / 2
  const localY = e.clientY - rect.top - rect.height / 2
  const scale = viewportScale()
  const mx = centerX.value + localX / scale
  const my = centerY.value + localY / scale
  zoom.value = next
  const nextScale = viewportScale(next)
  centerX.value = mx - localX / nextScale
  centerY.value = my - localY / nextScale
}

// ---- 平移：pointer 拖拽，区分点击（触发 lore-click）与拖拽 ----
let dragging = false
let moved = false
let lastX = 0, lastY = 0

function onPointerDown(e: PointerEvent) {
  if (isPreview.value && isStation.value) return
  dragging = true
  moved = false
  lastX = e.clientX
  lastY = e.clientY
  try {
    ;(e.currentTarget as SVGSVGElement).setPointerCapture(e.pointerId)
  } catch {
    // 合成事件或浏览器不支持时忽略：指针捕获是优化，缺失仍可拖拽
  }
}

function onPointerMove(e: PointerEvent) {
  if (!dragging) return
  const dx = e.clientX - lastX
  const dy = e.clientY - lastY
  lastX = e.clientX
  lastY = e.clientY
  if (!moved) {
    if (Math.abs(dx) + Math.abs(dy) <= 2) return
    moved = true
  }
  const worldPerPixel = 1 / viewportScale()
  centerX.value -= dx * worldPerPixel
  centerY.value -= dy * worldPerPixel
}

function onPointerUp() {
  dragging = false
}

function onNodeClick(id: string, name: string) {
  if (moved) return
  const location = locationIndex.value.get(id)
    || locations.value.find(item => item.name === name)
  if (location) emit('location-select', location)
  emit('lore-click', name)
}

function iconUrl(id: string): string {
  return String(locationIndex.value.get(id)?.icon_url || '')
}

const handleWheel = (e: WheelEvent) => onWheel(e)

onMounted(() => {
  const el = svgEl.value
  if (el) {
    el.addEventListener('wheel', handleWheel, { passive: false })
  }
})
onBeforeUnmount(() => {
  if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
  const el = svgEl.value
  if (el) {
    el.removeEventListener('wheel', handleWheel)
  }
})
</script>

<template>
  <section :class="['map-graph', `map-graph-${variant}`, { 'has-background': backgroundUrl }]">
    <div v-if="showHeader" class="map-head">
      <div><span class="map-kicker">MAP</span><h2>{{ mapName }}</h2></div>
      <button v-if="nodes.length" class="map-recenter" :title="t('mapRecenterTitle')" @click="resetView(true)">
        {{ t('mapRecenter') }}
      </button>
    </div>
    <div v-if="nodes.length" class="map-viewport">
      <img v-if="backgroundUrl" :src="backgroundUrl" alt="" class="map-background-image">
      <span v-if="backgroundUrl" class="map-background-shade" aria-hidden="true" />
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
            <clipPath
              v-for="(s, i) in stations"
              :key="`clip-${s.node.id}`"
              :id="`${clipPrefix}-${i}`"
            >
              <circle :cx="s.x0 + 3.15" :cy="s.node.y" r="1.7" />
            </clipPath>
          </defs>
          <g v-if="bands.length" class="map-band-guides" aria-hidden="true">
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
          <g class="map-routes">
            <g v-for="(r, i) in edgeRoutes" :key="`route-${r.aId}-${r.bId}-${i}`">
              <polyline :points="routePoints(r)" class="map-route map-route-underlay" />
              <polyline :points="routePoints(r)" :class="['map-route', `map-route-tone-${r.tone}`]" />
            </g>
          </g>
          <g
            v-for="(s, i) in stations"
            :key="`station-${s.node.id}`"
            :class="['map-station', { current: s.node.current, selected: selectedLocationId === s.node.id, hub: s.hub }]"
            role="button"
            tabindex="0"
            :aria-label="s.node.current ? t('mapCurrentLocationLabel', { name: s.node.name }) : s.node.name"
            @click="onNodeClick(s.node.id, s.node.name)"
            @keydown.enter.prevent="onNodeClick(s.node.id, s.node.name)"
            @keydown.space.prevent="onNodeClick(s.node.id, s.node.name)"
          >
            <title>{{ s.node.name }}</title>
            <rect :x="s.x0 + 0.25" :y="s.y0 + 0.38" :width="s.w" :height="s.h" rx="1.4" class="map-station-shadow" />
            <rect :x="s.x0" :y="s.y0" :width="s.w" :height="s.h" rx="1.4" class="map-station-frame" />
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
                class="map-station-icon"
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
            :class="['map-node', { current: n.current, selected: selectedLocationId === n.id }]"
            :transform="`translate(${n.x},${n.y})`"
            role="button"
            tabindex="0"
            :aria-label="n.current ? t('mapCurrentLocationLabel', { name: n.name }) : n.name"
            @click="onNodeClick(n.id, n.name)"
            @keydown.enter.prevent="onNodeClick(n.id, n.name)"
            @keydown.space.prevent="onNodeClick(n.id, n.name)"
          >
            <circle r="4.6" class="map-node-target" />
            <image v-if="iconUrl(n.id)" :href="iconUrl(n.id)" x="-3.2" y="-3.2" width="6.4" height="6.4" preserveAspectRatio="xMidYMid meet" class="map-node-icon" />
            <circle v-else r="3.2" class="map-node-dot" />
            <text
              class="map-node-label"
              :x="labelFor(n).dx"
              :y="labelFor(n).dy"
              :text-anchor="labelFor(n).anchor"
            >{{ n.name }}</text>
            <text v-if="n.current" y="-6.2" text-anchor="middle" class="map-star">★</text>
          </g>
        </template>
      </svg>
      <div v-if="showLegend" class="map-legend" aria-hidden="true">
        <div class="map-legend-title">{{ t('mapLegendTitle') }}</div>
        <div v-for="group in routeGroups" :key="group.id" class="map-legend-row">
          <span :class="['map-legend-line', `tone-${group.tone}`]" />{{ group.label }}
        </div>
        <div class="map-legend-row"><span class="map-legend-star">★</span>{{ t('mapCurrentLocation') }}</div>
        <div class="map-legend-foot">{{ legendSummary }}</div>
      </div>
    </div>
    <p v-else class="muted">{{ visibilityHint || t('noMapData') }}</p>
    <p v-if="nodes.length && visibilityHint" class="map-visibility-hint muted">{{ visibilityHint }}</p>
    <p v-if="assetCount && variant === 'compact'" class="map-asset-note muted">{{ t('mapAssetsLoaded', { count: assetCount }) }}</p>
  </section>
</template>
