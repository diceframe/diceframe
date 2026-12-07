<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import type { MapData, MapLocation } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import { forceLayout, type MapNode } from '@/utils/mapLayout'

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

const nodes = computed<MapNode[]>(() =>
  forceLayout(locations.value, {
    anchorId: String(props.map?.current_location_id || props.currentScene || '') || undefined,
  }),
)
const currentNode = computed(() => nodes.value.find(node => node.current))

const edges = computed(() => {
  const out: { aId: string; bId: string; x1: number; y1: number; x2: number; y2: number }[] = []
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
      if (bi === undefined) continue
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

// ---- 地铁式站牌（仅 workspace 弹层）----
// 地点不再用“圆点 + 浮动标签”，而是把名字收进站牌；连线只走横竖，
// 站牌画在线之上，所以字永远不会被线穿过。
const isWorkspace = computed(() => props.variant === 'workspace')
const isPreview = computed(() => props.variant === 'preview')
const isStation = computed(() => isWorkspace.value || isPreview.value)

const SHORT_NAMES: Record<string, string> = {
  咩木镇外站台: '镇外站台',
  三楼子爵卧室: '子爵卧室',
  二楼画像走廊: '画像走廊',
  二楼管家房间: '管家房',
  二楼展览室: '展览室',
  一楼佣人房: '佣人房',
  一楼后厨: '后厨',
  一楼大厅: '大厅',
  古堡门口: '古堡门',
}
const GLYPHS: Record<string, string> = {
  咩木镇外站台: '站', 警察局: '警', 镇广场: '广', 餐馆: '餐', 红房子: '红', 车马行: '马',
  花田: '花', 后花园: '园', 马栏: '栏',
  一楼佣人房: '佣', 一楼后厨: '厨', 一楼大厅: '厅', 古堡门口: '门',
  二楼客房: '客', 二楼画像走廊: '画', 二楼管家房间: '管', 二楼展览室: '展',
  三楼天台: '台', 三楼子爵卧室: '卧', 三楼书房: '书',
}
const HUB_NAMES = new Set(['镇广场', '一楼大厅', '二楼画像走廊', '后花园', '三楼子爵卧室', '古堡门口'])

interface StationBox {
  node: MapNode
  label: string
  glyph: string
  hub: boolean
  w: number
  h: number
  x0: number
  y0: number
  x1: number
  y1: number
}

const stations = computed<StationBox[]>(() => nodes.value.map((node) => {
  const label = SHORT_NAMES[node.name] || node.name
  const w = isPreview.value ? Math.max(8, label.length * 3.2 + 3.4) : Math.max(9, label.length * 2.2 + 6.8)
  const h = isPreview.value ? 6.2 : 5.6
  return {
    node,
    label,
    glyph: GLYPHS[node.name] || label.slice(0, 1),
    hub: HUB_NAMES.has(node.name),
    w,
    h,
    x0: node.x - w / 2,
    y0: node.y - h / 2,
    x1: node.x + w / 2,
    y1: node.y + h / 2,
  }
}))

const stationById = computed(() => new Map(stations.value.map(s => [s.node.id, s])))

// 场景面板的预览和 workspace 弹层会同时挂载在一张页面上，裁剪 id 不能只带序号：
// 两边各有一个 `#map-station-icon-0`，后出现的图标会被先出现的那份圆裁掉。
const clipScope = useId()
function stationClipId(index: number) {
  return `map-station-icon-${clipScope}-${index}`
}

const BAND_CENTERS = [-38, -23, -7, 9, 27]
const BAND_LABELS = [
  { y: -37.5, label: '3F' },
  { y: -22.5, label: '2F' },
  { y: -6.5, label: '1F' },
  { y: 10, label: '院' },
  { y: 21.3, label: '镇' },
]
function bandOf(y: number) {
  let best = BAND_CENTERS[0]
  for (const v of BAND_CENTERS) if (Math.abs(y - v) < Math.abs(y - best)) best = v
  return best
}

interface RoutePoint { x: number; y: number }
interface EdgeRoute { points: RoutePoint[]; tone: 'main' | 'castle' | 'yard' | 'town' }

const ROUTE_LANES = [-34.5, -31, -28, -25.2, -18.8, -15.5, -12.5, 1, 18, 22, 31.8, 34.2]

function simplifyRoute(points: RoutePoint[]): RoutePoint[] {
  const out: RoutePoint[] = []
  for (const p of points) {
    const last = out[out.length - 1]
    if (last && Math.abs(last.x - p.x) < 0.001 && Math.abs(last.y - p.y) < 0.001) continue
    out.push(p)
  }
  for (let i = 1; i < out.length - 1;) {
    const a = out[i - 1], b = out[i], c = out[i + 1]
    const sameX = Math.abs(a.x - b.x) < 0.001 && Math.abs(b.x - c.x) < 0.001
    const sameY = Math.abs(a.y - b.y) < 0.001 && Math.abs(b.y - c.y) < 0.001
    if (sameX || sameY) out.splice(i, 1)
    else i += 1
  }
  return out
}

function stationSegmentHitsBox(p: RoutePoint, q: RoutePoint, box: StationBox, pad = 0.75) {
  const l = box.x0 - pad, r = box.x1 + pad, t = box.y0 - pad, b = box.y1 + pad
  if (Math.abs(p.y - q.y) < 0.001) {
    if (p.y <= t || p.y >= b) return false
    return Math.max(Math.min(p.x, q.x), l) < Math.min(Math.max(p.x, q.x), r)
  }
  if (Math.abs(p.x - q.x) < 0.001) {
    if (p.x <= l || p.x >= r) return false
    return Math.max(Math.min(p.y, q.y), t) < Math.min(Math.max(p.y, q.y), b)
  }
  return false
}

function routeHitsStation(points: RoutePoint[], box: StationBox) {
  for (let i = 0; i < points.length - 1; i += 1) {
    if (stationSegmentHitsBox(points[i], points[i + 1], box)) return true
  }
  return false
}

function segmentsOverlap(a: RoutePoint, b: RoutePoint, c: RoutePoint, d: RoutePoint) {
  const eps = 0.3
  const aH = Math.abs(a.y - b.y) < 0.001
  const cH = Math.abs(c.y - d.y) < 0.001
  if (aH && cH && Math.abs(a.y - c.y) < eps) {
    return Math.min(Math.max(a.x, b.x), Math.max(c.x, d.x)) - Math.max(Math.min(a.x, b.x), Math.min(c.x, d.x)) > 0.4
  }
  if (!aH && !cH && Math.abs(a.x - c.x) < eps) {
    return Math.min(Math.max(a.y, b.y), Math.max(c.y, d.y)) - Math.max(Math.min(a.y, b.y), Math.min(c.y, d.y)) > 0.4
  }
  return false
}

function segmentsCross(a: RoutePoint, b: RoutePoint, c: RoutePoint, d: RoutePoint) {
  const aH = Math.abs(a.y - b.y) < 0.001
  const cH = Math.abs(c.y - d.y) < 0.001
  if (aH === cH) return false
  const h1 = aH ? a : c, h2 = aH ? b : d
  const v1 = aH ? c : a, v2 = aH ? d : b
  const hx0 = Math.min(h1.x, h2.x), hx1 = Math.max(h1.x, h2.x)
  const vy0 = Math.min(v1.y, v2.y), vy1 = Math.max(v1.y, v2.y)
  return v1.x > hx0 + 0.05 && v1.x < hx1 - 0.05 && h1.y > vy0 + 0.05 && h1.y < vy1 - 0.05
}

function routeCandidates(a: RoutePoint, b: RoutePoint): RoutePoint[][] {
  const list: RoutePoint[][] = []
  if (Math.abs(a.y - b.y) < 0.001 || Math.abs(a.x - b.x) < 0.001) list.push([a, b])
  list.push([a, { x: b.x, y: a.y }, b])
  list.push([a, { x: a.x, y: b.y }, b])
  for (const lane of ROUTE_LANES) {
    list.push([a, { x: a.x, y: lane }, { x: b.x, y: lane }, b])
    list.push([a, { x: lane, y: a.y }, { x: lane, y: b.y }, b])
  }
  return list.map(simplifyRoute).filter(points => points.length >= 2)
}

function pairKey(a: string, b: string) {
  return [a, b].sort().join('|')
}
const MAIN_PAIRS = new Set([
  pairKey('三楼子爵卧室', '二楼画像走廊'),
  pairKey('二楼画像走廊', '一楼大厅'),
  pairKey('一楼大厅', '后花园'),
  pairKey('古堡门口', '车马行'),
  pairKey('一楼大厅', '古堡门口'),
])

function routeTone(a: StationBox, b: StationBox): EdgeRoute['tone'] {
  if (MAIN_PAIRS.has(pairKey(a.node.name, b.node.name))) return 'main'
  const ba = bandOf(a.node.y), bb = bandOf(b.node.y)
  if (ba === 27 && bb === 27) return 'town'
  if (ba === 9 && bb === 9) return 'yard'
  return 'castle'
}

const edgeRoutes = computed<EdgeRoute[]>(() => {
  const routed: { a: RoutePoint; b: RoutePoint }[] = []
  const routes: { route: EdgeRoute; length: number }[] = []
  const sorted = [...edges.value].sort((e1, e2) => {
    const a1 = stationById.value.get(e1.aId), b1 = stationById.value.get(e1.bId)
    const a2 = stationById.value.get(e2.aId), b2 = stationById.value.get(e2.bId)
    const m1 = a1 && b1 && MAIN_PAIRS.has(pairKey(a1.node.name, b1.node.name)) ? 0 : 1
    const m2 = a2 && b2 && MAIN_PAIRS.has(pairKey(a2.node.name, b2.node.name)) ? 0 : 1
    return m1 - m2
  })
  for (const edge of sorted) {
    const a = stationById.value.get(edge.aId)
    const b = stationById.value.get(edge.bId)
    if (!a || !b) continue
    const pa = { x: a.node.x, y: a.node.y }
    const pb = { x: b.node.x, y: b.node.y }
    let best: RoutePoint[] | null = null
    let bestScore = Infinity
    for (const candidate of routeCandidates(pa, pb)) {
      let blocked = false
      for (const station of stations.value) {
        if (station.node.id === a.node.id || station.node.id === b.node.id) continue
        if (routeHitsStation(candidate, station)) { blocked = true; break }
      }
      if (blocked) continue
      let length = 0
      let crossings = 0
      let overlaps = 0
      for (let i = 0; i < candidate.length - 1; i += 1) {
        const p = candidate[i], q = candidate[i + 1]
        length += Math.abs(p.x - q.x) + Math.abs(p.y - q.y)
        for (const seg of routed) {
          if (segmentsCross(p, q, seg.a, seg.b)) crossings += 1
          if (segmentsOverlap(p, q, seg.a, seg.b)) overlaps += 1
        }
      }
      const stationEdge = (a.node.name + '|' + b.node.name).includes('咩木镇外站台')
      const usesBelow = candidate.some(p => p.y > 30)
      const score = length + (candidate.length - 2) * 1.8 + crossings * 4 + overlaps * 9 + (stationEdge && usesBelow ? 3 : 0)
      if (score < bestScore) { bestScore = score; best = candidate }
    }
    if (!best) best = simplifyRoute([pa, pb])
    for (let i = 0; i < best.length - 1; i += 1) routed.push({ a: best[i], b: best[i + 1] })
    routes.push({ route: { points: best, tone: routeTone(a, b) }, length: bestScore })
  }
  return routes.map(item => item.route)
})

function routePoints(route: EdgeRoute) {
  return route.points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ')
}

// ---- 标签避让 ----
// 地名默认贴在图标正下方，但纵向连线会从字上穿过。这里给每个节点在
// 上/下/左/右/四角里挑一个“不压线、不压别的图标、不压已放置标签”的位置。
const LABEL_FONT = 3.4
const LABEL_CANDIDATES: { dx: number; dy: number; anchor: 'start' | 'middle' | 'end'; pref: number }[] = [
  { dx: 4.8, dy: 4.6, anchor: 'start', pref: 0 },
  { dx: -4.8, dy: 4.6, anchor: 'end', pref: 0.4 },
  { dx: 0, dy: 8.6, anchor: 'middle', pref: 0.8 },
  { dx: 0, dy: -5.6, anchor: 'middle', pref: 0.9 },
  { dx: 4.8, dy: -3, anchor: 'start', pref: 1.2 },
  { dx: -4.8, dy: -3, anchor: 'end', pref: 1.2 },
  { dx: 4.8, dy: 8, anchor: 'start', pref: 1.4 },
  { dx: -4.8, dy: 8, anchor: 'end', pref: 1.4 },
]

interface LabelBox { l: number; r: number; t: number; b: number }

function labelBox(node: MapNode, cand: (typeof LABEL_CANDIDATES)[number]): LabelBox {
  const width = Math.max(LABEL_FONT, node.name.length * LABEL_FONT)
  const x = node.x + cand.dx
  const l = cand.anchor === 'start' ? x : cand.anchor === 'end' ? x - width : x - width / 2
  return { l, r: l + width, t: node.y + cand.dy - 2.9, b: node.y + cand.dy + 0.9 }
}

function segmentHitsBox(x1: number, y1: number, x2: number, y2: number, box: LabelBox, pad = 0.4): boolean {
  const l = box.l - pad
  const r = box.r + pad
  const t = box.t - pad
  const b = box.b + pad
  const dx = x2 - x1
  const dy = y2 - y1
  let t0 = 0
  let t1 = 1
  const checks: [number, number][] = [
    [-dx, x1 - l],
    [dx, r - x1],
    [-dy, y1 - t],
    [dy, b - y1],
  ]
  for (const [p, q] of checks) {
    if (Math.abs(p) < 1e-9) {
      if (q < 0) return false
      continue
    }
    const u = q / p
    if (p < 0) t0 = Math.max(t0, u)
    else t1 = Math.min(t1, u)
    if (t0 > t1) return false
  }
  return true
}

function pointBoxDistance(x: number, y: number, box: LabelBox): number {
  const dx = Math.max(box.l - x, 0, x - box.r)
  const dy = Math.max(box.t - y, 0, y - box.b)
  return Math.hypot(dx, dy)
}

const labelPlacements = computed(() => {
  const result = new Map<string, (typeof LABEL_CANDIDATES)[number]>()
  const placed: LabelBox[] = []
  const degree = new Map<string, number>()
  for (const e of edges.value) {
    for (const n of nodes.value) {
      if ((e.x1 === n.x && e.y1 === n.y) || (e.x2 === n.x && e.y2 === n.y)) {
        degree.set(n.id, (degree.get(n.id) || 0) + 1)
      }
    }
  }
  const ordered = [...nodes.value].sort((a, b) => (degree.get(b.id) || 0) - (degree.get(a.id) || 0))
  for (const node of ordered) {
    let best = LABEL_CANDIDATES[0]
    let bestScore = Infinity
    for (const cand of LABEL_CANDIDATES) {
      const box = labelBox(node, cand)
      let score = cand.pref
      for (const e of edges.value) {
        if (segmentHitsBox(e.x1, e.y1, e.x2, e.y2, box)) score += 14
      }
      for (const other of nodes.value) {
        if (other.id === node.id) continue
        if (pointBoxDistance(other.x, other.y, box) < 3.6) score += 40
      }
      for (const prev of placed) {
        const overlap = Math.min(box.r, prev.r) - Math.max(box.l, prev.l)
        const vOverlap = Math.min(box.b, prev.b) - Math.max(box.t, prev.t)
        if (overlap > -1 && vOverlap > -0.6) score += 220
      }
      if (box.l < -49 || box.r > 49 || box.t < -49 || box.b > 49) score += 400
      if (node.current && pointBoxDistance(node.x, node.y - 6.2, box) < 2) score += 12
      if (score < bestScore) { bestScore = score; best = cand }
    }
    result.set(node.id, best)
    placed.push(labelBox(node, best))
  }
  return result
})

function labelFor(node: MapNode) {
  return labelPlacements.value.get(node.id) || LABEL_CANDIDATES[2]
}

// 力导向输出落在 [-50, 50]，viewBox 基线 0 0 100 100

// ---- 视图状态：zoom + 视图中心的世界坐标（centerX/Y 即视野正中所指的世界点） ----
// 力导向把当前场景★锚定在世界原点 (0,0)，故 resetView 让视图中心对准 (0,0)，★ 在正中。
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

// 预览既不平移也不缩放，视野要把每块站牌都装进来。写死的框只装得下一张地图：
// 站牌落在框外的地点，在小图上直接不见。
const PREVIEW_PAD = 3
// 视野的最小边长：只有两三个地点的地图，不该被放大到一块站牌占半个面板。
const PREVIEW_MIN_EXTENT = 60
const previewViewBox = computed(() => {
  let x0 = Infinity
  let y0 = Infinity
  let x1 = -Infinity
  let y1 = -Infinity
  for (const station of stations.value) {
    x0 = Math.min(x0, station.x0)
    y0 = Math.min(y0, station.y0)
    x1 = Math.max(x1, station.x1)
    y1 = Math.max(y1, station.y1)
  }
  if (!Number.isFinite(x0)) return '-50 -50 100 100'
  const cx = (x0 + x1) / 2
  const cy = (y0 + y1) / 2
  const w = Math.max(x1 - x0 + PREVIEW_PAD * 2, PREVIEW_MIN_EXTENT)
  const h = Math.max(y1 - y0 + PREVIEW_PAD * 2, PREVIEW_MIN_EXTENT)
  return `${cx - w / 2} ${cy - h / 2} ${w} ${h}`
})

const viewBox = computed(() => {
  if (isPreview.value) return previewViewBox.value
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

// 打开地图先给“全图”：按地图声明的 default_view 居中，不跟着当前场景偏到一角。
function resetToDefault(animate = false) {
  if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
  const target = defaultTarget()
  if (!animate) { zoom.value = target.zoom; centerX.value = target.centerX; centerY.value = target.centerY; return }
  animateTo(target)
}

// “回到当前场景”才把视角移到 ★ 上。
function resetView(animate = false) {
  if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
  const target = defaultTarget()
  if (currentNode.value) {
    target.centerX = currentNode.value.x
    target.centerY = currentNode.value.y
  }
  if (!animate) { zoom.value = target.zoom; centerX.value = target.centerX; centerY.value = target.centerY; return }
  animateTo(target)
}

// 地图首次加载或地点数据变化时回到全图；场景/当前地点变化不抢用户视角。
watch(
  () => `${props.map?.active_map?.id || ''}:${props.map?.locations?.length || 0}`,
  () => { resetToDefault() },
  { immediate: true },
)

// ---- 缩放：滚轮以光标为锚点 ----
function onWheel(e: WheelEvent) {
  e.preventDefault()
  const factor = Math.exp(-e.deltaY * 0.002)
  const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom.value * factor))
  if (next === zoom.value) return
  // 以光标位置为缩放锚点：把光标下的世界坐标固定在光标下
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
  // 拖拽阈值：超过才视为拖拽（否则是点击），但首次超阈值的位移也应用
  if (!moved) {
    if (Math.abs(dx) + Math.abs(dy) <= 2) return
    moved = true
  }
  // 屏幕像素 → 世界坐标：viewBox 宽 100/zoom 映射到元素渲染宽度
  // centerX -= dx：viewBox x 减小 → 显示更左的世界 → 屏幕内容右移 → 跟手
  // （viewBox x 增大 = 看更右的世界 = 内容在屏幕上左移，所以方向取反）
  const worldPerPixel = 1 / viewportScale()
  centerX.value -= dx * worldPerPixel
  centerY.value -= dy * worldPerPixel
}

function onPointerUp() {
  dragging = false
}

function onNodeClick(id: string, name: string) {
  if (moved) return // 拖拽过就不再触发节点点击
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
          <clipPath v-for="(s, i) in stations" :key="'clip' + s.node.id" :id="stationClipId(i)">
            <circle :cx="s.x0 + 3.15" :cy="s.node.y" r="1.7" />
          </clipPath>
        </defs>
        <g class="map-band-guides" aria-hidden="true">
          <line v-for="y in [-31, -15.5, 1, 18]" :key="'band' + y" x1="-49.5" :y1="y" x2="49.5" :y2="y" class="map-band-line" />
          <text v-for="b in BAND_LABELS" :key="b.label" :x="isPreview ? -49.5 : -47.5" :y="b.y" dominant-baseline="middle" class="map-band-label">{{ b.label }}</text>
        </g>
        <g class="map-routes">
          <g v-for="(r, i) in edgeRoutes" :key="'route' + i">
            <polyline :points="routePoints(r)" class="map-route map-route-underlay" />
            <polyline :points="routePoints(r)" :class="['map-route', `map-route-${r.tone}`]" />
          </g>
        </g>
        <g
          v-for="(s, i) in stations"
          :key="'station' + s.node.id"
          :class="['map-station', { current: s.node.current, selected: selectedLocationId === s.node.id, hub: s.hub }]"
          role="button"
          tabindex="0"
          :aria-label="s.node.current ? t('mapCurrentLocationLabel', { name: s.node.name }) : s.node.name"
          @click="onNodeClick(s.node.id, s.node.name)"
          @keydown.enter.prevent="onNodeClick(s.node.id, s.node.name)"
          @keydown.space.prevent="onNodeClick(s.node.id, s.node.name)"
        >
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
              :clip-path="`url(#${stationClipId(i)})`"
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
        <line v-for="(e, i) in edges" :key="'e' + i" :x1="e.x1" :y1="e.y1" :x2="e.x2" :y2="e.y2" class="map-edge" />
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
      <div v-if="isWorkspace" class="map-legend" aria-hidden="true">
        <div class="map-legend-title">图例</div>
        <div class="map-legend-row"><span class="map-legend-line main" />古堡主线</div>
        <div class="map-legend-row"><span class="map-legend-line castle" />堡内支线</div>
        <div class="map-legend-row"><span class="map-legend-line yard" />庭院</div>
        <div class="map-legend-row"><span class="map-legend-line town" />镇内</div>
        <div class="map-legend-row"><span class="map-legend-star">★</span>当前位置</div>
        <div class="map-legend-foot">20 个地点 · 五带</div>
      </div>
    </div>
    <p v-else class="muted">{{ visibilityHint || t('noMapData') }}</p>
    <p v-if="nodes.length && visibilityHint" class="map-visibility-hint muted">{{ visibilityHint }}</p>
    <p v-if="assetCount && variant === 'compact'" class="map-asset-note muted">{{ t('mapAssetsLoaded', { count: assetCount }) }}</p>
  </section>
</template>
