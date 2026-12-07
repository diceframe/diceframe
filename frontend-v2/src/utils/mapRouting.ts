import type {
  MapBand,
  MapEdgeStyle,
  MapLocation,
  MapRouteGroup,
  MapRouteTone,
} from '@/api/types'
import type { MapNode } from '@/utils/mapLayout'

export interface MapGraphEdge {
  aId: string
  bId: string
  x1: number
  y1: number
  x2: number
  y2: number
}

export interface StationBox {
  node: MapNode
  label: string
  glyph: string
  hub: boolean
  band: string
  w: number
  h: number
  x0: number
  y0: number
  x1: number
  y1: number
}

export interface RoutePoint {
  x: number
  y: number
}

export interface EdgeRoute {
  aId: string
  bId: string
  points: RoutePoint[]
  tone: MapRouteTone
  groupId: string
}

export interface LabelCandidate {
  dx: number
  dy: number
  anchor: 'start' | 'middle' | 'end'
  pref: number
}

export interface LabelBox {
  l: number
  r: number
  t: number
  b: number
}

const VALID_TONES = new Set<MapRouteTone>([
  'primary',
  'secondary',
  'teal',
  'olive',
  'amber',
  'crimson',
  'violet',
  'muted',
])

const MAX_LANES_PER_AXIS = 16
const EPS = 0.001

export function visualUnits(text: string): number {
  let units = 0
  for (const ch of text) {
    const code = ch.codePointAt(0) ?? 0
    if (code <= 0x20) units += 0.38
    else if (code < 0x7f) units += /[il1.,;:'|!]/.test(ch) ? 0.36 : 0.58
    else if (
      (code >= 0x1100 && code <= 0x11ff)
      || (code >= 0x2e80 && code <= 0xa4cf)
      || (code >= 0xac00 && code <= 0xd7af)
      || (code >= 0xf900 && code <= 0xfaff)
      || (code >= 0xfe10 && code <= 0xfe6f)
      || (code >= 0xff00 && code <= 0xff60)
    ) {
      units += 1
    } else {
      units += 0.72
    }
  }
  return units
}

export function formatStationLabel(raw: string, maxUnits: number): string {
  const trimmed = raw.trim()
  if (!trimmed || visualUnits(trimmed) <= maxUnits) return trimmed
  let out = ''
  let used = 0
  const budget = Math.max(1.5, maxUnits - 0.8)
  for (const ch of trimmed) {
    const w = visualUnits(ch)
    if (used + w > budget) break
    out += ch
    used += w
  }
  return `${out.trimEnd() || trimmed.slice(0, 1)}…`
}

export function firstGlyph(text: string): string {
  const trimmed = text.trim()
  if (!trimmed) return '•'
  const first = Array.from(trimmed)[0]
  return first ? first.toUpperCase() : '•'
}

export function hasExplicitCoords(location: MapLocation | undefined): boolean {
  if (!location) return false
  const x = Number(location.x)
  const y = Number(location.y)
  return Number.isFinite(x) && Number.isFinite(y) && x >= -50 && x <= 50 && y >= -50 && y <= 50
}

export function pairKey(a: string, b: string): string {
  return a < b ? `${a}|${b}` : `${b}|${a}`
}

export function buildStationBoxes(
  nodes: MapNode[],
  edges: MapGraphEdge[],
  locationIndex: Map<string, MapLocation>,
  options: { preview?: boolean } = {},
): StationBox[] {
  const preview = Boolean(options.preview)
  const degree = computeNodeDegrees(edges)
  const autoHubAllowed = nodes.length >= 6

  const boxes: StationBox[] = nodes.map((node) => {
    const location = locationIndex.get(node.id)
    const rawShort = typeof location?.short_name === 'string' ? location.short_name.trim() : ''
    const baseLabel = rawShort || node.name
    const label = formatStationLabel(baseLabel, preview ? 7.5 : 9.5)
    const units = visualUnits(label)
    const w = preview
      ? Math.max(8.5, Math.min(24, units * 3.1 + 3.6))
      : Math.max(9.5, Math.min(28, units * 2.2 + 6.8))
    const h = preview ? 6.2 : 5.6
    const explicitGlyph = typeof location?.glyph === 'string' ? location.glyph.trim() : ''
    const explicitHub = typeof location?.hub === 'boolean' ? location.hub : undefined
    const hub = explicitHub ?? (autoHubAllowed && (degree.get(node.id) || 0) >= 3)
    const band = typeof location?.band === 'string' ? location.band.trim() : ''
    return {
      node: { ...node },
      label,
      glyph: explicitGlyph || firstGlyph(label),
      hub,
      band,
      w,
      h,
      x0: node.x - w / 2,
      y0: node.y - h / 2,
      x1: node.x + w / 2,
      y1: node.y + h / 2,
    }
  })

  // Only separate stations whose coordinates came from automatic force layout;
  // author-placed coordinates stay pinned where the map definition put them.
  const pinned = boxes.map(box => hasExplicitCoords(locationIndex.get(box.node.id)))
  if (pinned.some(isPinned => !isPinned) && boxes.length > 1) {
    separateStationBoxes(boxes, pinned)
  }
  return boxes
}

function separateStationBoxes(boxes: StationBox[], pinned: boolean[]): void {
  const padX = 1.6
  const padY = 1.6
  const limit = 48
  for (let iter = 0; iter < 24; iter += 1) {
    let moved = false
    for (let i = 0; i < boxes.length; i += 1) {
      for (let j = i + 1; j < boxes.length; j += 1) {
        if (pinned[i] && pinned[j]) continue
        const a = boxes[i]
        const b = boxes[j]
        const dx = b.node.x - a.node.x
        const dy = b.node.y - a.node.y
        const needX = (a.w + b.w) / 2 + padX
        const needY = (a.h + b.h) / 2 + padY
        const overlapX = needX - Math.abs(dx)
        const overlapY = needY - Math.abs(dy)
        if (overlapX <= 0 || overlapY <= 0) continue

        moved = true
        const pushHorizontally = overlapX < overlapY
        if (pushHorizontally) {
          const dir = dx === 0 ? (i % 2 === 0 ? 1 : -1) : Math.sign(dx)
          const shift = overlapX * 0.55
          if (pinned[i]) b.node.x += dir * shift * 1.8
          else if (pinned[j]) a.node.x -= dir * shift * 1.8
          else {
            a.node.x -= dir * shift
            b.node.x += dir * shift
          }
        } else {
          const dir = dy === 0 ? (i % 2 === 0 ? 1 : -1) : Math.sign(dy)
          const shift = overlapY * 0.55
          if (pinned[i]) b.node.y += dir * shift * 1.8
          else if (pinned[j]) a.node.y -= dir * shift * 1.8
          else {
            a.node.y -= dir * shift
            b.node.y += dir * shift
          }
        }
      }
    }
    for (let i = 0; i < boxes.length; i += 1) {
      const box = boxes[i]
      if (!pinned[i]) {
        const halfW = Math.min(box.w / 2, 16)
        const halfH = box.h / 2
        box.node.x = Math.max(-limit + halfW, Math.min(limit - halfW, box.node.x))
        box.node.y = Math.max(-limit + halfH, Math.min(limit - halfH, box.node.y))
      }
      box.x0 = box.node.x - box.w / 2
      box.y0 = box.node.y - box.h / 2
      box.x1 = box.node.x + box.w / 2
      box.y1 = box.node.y + box.h / 2
    }
    if (!moved) break
  }
}

export function simplifyRoute(points: RoutePoint[]): RoutePoint[] {
  const out: RoutePoint[] = []
  for (const p of points) {
    const last = out[out.length - 1]
    if (last && Math.abs(last.x - p.x) < EPS && Math.abs(last.y - p.y) < EPS) continue
    out.push(p)
  }
  for (let i = 1; i < out.length - 1;) {
    const a = out[i - 1]
    const b = out[i]
    const c = out[i + 1]
    const sameX = Math.abs(a.x - b.x) < EPS && Math.abs(b.x - c.x) < EPS
    const sameY = Math.abs(a.y - b.y) < EPS && Math.abs(b.y - c.y) < EPS
    if (sameX || sameY) out.splice(i, 1)
    else i += 1
  }
  return out
}

export function stationSegmentHitsBox(
  p: RoutePoint,
  q: RoutePoint,
  box: StationBox,
  pad = 0.75,
): boolean {
  const l = box.x0 - pad
  const r = box.x1 + pad
  const t = box.y0 - pad
  const b = box.y1 + pad
  if (Math.abs(p.y - q.y) < EPS) {
    if (p.y <= t || p.y >= b) return false
    return Math.max(Math.min(p.x, q.x), l) < Math.min(Math.max(p.x, q.x), r)
  }
  if (Math.abs(p.x - q.x) < EPS) {
    if (p.x <= l || p.x >= r) return false
    return Math.max(Math.min(p.y, q.y), t) < Math.min(Math.max(p.y, q.y), b)
  }
  return segmentHitsBox(p.x, p.y, q.x, q.y, { l, r, t, b }, 0)
}

function routeHitCount(points: RoutePoint[], stations: StationBox[], aId: string, bId: string): number {
  let hits = 0
  for (const station of stations) {
    if (station.node.id === aId || station.node.id === bId) continue
    for (let i = 0; i < points.length - 1; i += 1) {
      if (stationSegmentHitsBox(points[i], points[i + 1], station)) {
        hits += 1
        break
      }
    }
  }
  return hits
}

function segmentsOverlap(a: RoutePoint, b: RoutePoint, c: RoutePoint, d: RoutePoint): boolean {
  const eps = 0.3
  const aH = Math.abs(a.y - b.y) < EPS
  const cH = Math.abs(c.y - d.y) < EPS
  if (aH && cH && Math.abs(a.y - c.y) < eps) {
    return Math.min(Math.max(a.x, b.x), Math.max(c.x, d.x)) - Math.max(Math.min(a.x, b.x), Math.min(c.x, d.x)) > 0.4
  }
  if (!aH && !cH && Math.abs(a.x - c.x) < eps) {
    return Math.min(Math.max(a.y, b.y), Math.max(c.y, d.y)) - Math.max(Math.min(a.y, b.y), Math.min(c.y, d.y)) > 0.4
  }
  return false
}

function segmentsCross(a: RoutePoint, b: RoutePoint, c: RoutePoint, d: RoutePoint): boolean {
  const aH = Math.abs(a.y - b.y) < EPS
  const cH = Math.abs(c.y - d.y) < EPS
  if (aH === cH) return false
  const h1 = aH ? a : c
  const h2 = aH ? b : d
  const v1 = aH ? c : a
  const v2 = aH ? d : b
  const hx0 = Math.min(h1.x, h2.x)
  const hx1 = Math.max(h1.x, h2.x)
  const vy0 = Math.min(v1.y, v2.y)
  const vy1 = Math.max(v1.y, v2.y)
  return v1.x > hx0 + 0.05 && v1.x < hx1 - 0.05 && h1.y > vy0 + 0.05 && h1.y < vy1 - 0.05
}

function dedupeSortedCoords(values: number[], minGap = 1.4): number[] {
  const sorted = [...values].filter(Number.isFinite).sort((a, b) => a - b)
  const result: number[] = []
  for (const v of sorted) {
    if (!result.length || Math.abs(v - result[result.length - 1]) >= minGap) {
      result.push(v)
    }
  }
  return result
}

function capLanes(lanes: number[], maxCount: number): number[] {
  if (lanes.length <= maxCount) return lanes
  const out: number[] = []
  const step = (lanes.length - 1) / (maxCount - 1)
  for (let i = 0; i < maxCount; i += 1) {
    out.push(lanes[Math.round(i * step)])
  }
  return out
}

export function computeDynamicLanes(
  stations: StationBox[],
  bands: MapBand[] = [],
): { xLanes: number[]; yLanes: number[] } {
  if (!stations.length) return { xLanes: [], yLanes: [] }
  const ys = dedupeSortedCoords(stations.map(s => s.node.y), 2.0)
  const xs = dedupeSortedCoords(stations.map(s => s.node.x), 3.0)

  const minY0 = Math.min(...stations.map(s => s.y0))
  const maxY1 = Math.max(...stations.map(s => s.y1))
  const minX0 = Math.min(...stations.map(s => s.x0))
  const maxX1 = Math.max(...stations.map(s => s.x1))

  const rawYLanes: number[] = [minY0 - 2.6, maxY1 + 2.6]
  for (const band of bands) {
    if (typeof band.divider_after === 'number' && Number.isFinite(band.divider_after)) {
      rawYLanes.push(band.divider_after)
    }
  }
  for (let i = 0; i < ys.length - 1; i += 1) {
    const mid = (ys[i] + ys[i + 1]) / 2
    rawYLanes.push(mid)
    if (ys[i + 1] - ys[i] >= 12) {
      rawYLanes.push(ys[i] + (ys[i + 1] - ys[i]) * 0.35)
      rawYLanes.push(ys[i] + (ys[i + 1] - ys[i]) * 0.65)
    }
  }

  const rawXLanes: number[] = [minX0 - 2.6, maxX1 + 2.6]
  for (let i = 0; i < xs.length - 1; i += 1) {
    rawXLanes.push((xs[i] + xs[i + 1]) / 2)
  }

  return {
    xLanes: capLanes(dedupeSortedCoords(rawXLanes, 1.5), MAX_LANES_PER_AXIS),
    yLanes: capLanes(dedupeSortedCoords(rawYLanes, 1.5), MAX_LANES_PER_AXIS),
  }
}

function buildRouteCandidates(
  a: RoutePoint,
  b: RoutePoint,
  xLanes: number[],
  yLanes: number[],
): RoutePoint[][] {
  const raw: RoutePoint[][] = []
  if (Math.abs(a.y - b.y) < EPS || Math.abs(a.x - b.x) < EPS) {
    raw.push([a, b])
  }
  raw.push([a, { x: b.x, y: a.y }, b])
  raw.push([a, { x: a.x, y: b.y }, b])
  for (const laneY of yLanes) {
    raw.push([a, { x: a.x, y: laneY }, { x: b.x, y: laneY }, b])
  }
  for (const laneX of xLanes) {
    raw.push([a, { x: laneX, y: a.y }, { x: laneX, y: b.y }, b])
  }
  return raw.map(simplifyRoute).filter(points => points.length >= 2)
}

export function routeStationEdges(
  stations: StationBox[],
  edges: MapGraphEdge[],
  options: {
    bands?: MapBand[]
    routeGroups?: MapRouteGroup[]
    edgeStyles?: MapEdgeStyle[]
  } = {},
): EdgeRoute[] {
  const bands = options.bands || []
  const routeGroups = options.routeGroups || []
  const edgeStyles = options.edgeStyles || []

  const stationById = new Map(stations.map(s => [s.node.id, s]))
  const tokenToId = new Map<string, string>()
  for (const s of stations) {
    tokenToId.set(s.node.id, s.node.id)
    tokenToId.set(s.node.name, s.node.id)
  }

  const groupById = new Map<string, { tone: MapRouteTone; priority: number }>()
  routeGroups.forEach((group, index) => {
    const tone: MapRouteTone = VALID_TONES.has(group.tone) ? group.tone : 'secondary'
    const priority = typeof group.priority === 'number' && Number.isFinite(group.priority)
      ? group.priority
      : index
    groupById.set(group.id, { tone, priority })
  })

  const bandGroupById = new Map<string, string>()
  for (const band of bands) {
    if (band.route_group && groupById.has(band.route_group)) {
      bandGroupById.set(band.id, band.route_group)
    }
  }

  const edgeGroupByPair = new Map<string, string>()
  for (const style of edgeStyles) {
    if (!style.group || !groupById.has(style.group)) continue
    const a = tokenToId.get(style.from)
    const b = tokenToId.get(style.to)
    if (!a || !b || a === b) continue
    edgeGroupByPair.set(pairKey(a, b), style.group)
  }

  function resolveEdgeStyle(a: StationBox, b: StationBox): {
    groupId: string
    tone: MapRouteTone
    priority: number
  } {
    const explicit = edgeGroupByPair.get(pairKey(a.node.id, b.node.id))
    if (explicit) {
      const group = groupById.get(explicit)!
      return { groupId: explicit, tone: group.tone, priority: group.priority }
    }
    if (a.band && a.band === b.band) {
      const bandGroup = bandGroupById.get(a.band)
      if (bandGroup) {
        const group = groupById.get(bandGroup)!
        return { groupId: bandGroup, tone: group.tone, priority: group.priority }
      }
    }
    return { groupId: '', tone: 'secondary', priority: 1000 }
  }

  const enriched = edges
    .map((edge) => {
      const a = stationById.get(edge.aId)
      const b = stationById.get(edge.bId)
      if (!a || !b) return null
      const style = resolveEdgeStyle(a, b)
      const manhattan = Math.abs(a.node.x - b.node.x) + Math.abs(a.node.y - b.node.y)
      return {
        edge,
        a,
        b,
        ...style,
        manhattan,
        key: pairKey(a.node.id, b.node.id),
      }
    })
    .filter((item): item is NonNullable<typeof item> => item !== null)
    .sort((left, right) => (
      left.priority - right.priority
      || left.manhattan - right.manhattan
      || left.key.localeCompare(right.key)
    ))

  const { xLanes, yLanes } = computeDynamicLanes(stations, bands)
  const routedSegments: { a: RoutePoint; b: RoutePoint }[] = []
  const output: EdgeRoute[] = []

  for (const item of enriched) {
    const pa = { x: item.a.node.x, y: item.a.node.y }
    const pb = { x: item.b.node.x, y: item.b.node.y }
    const candidates = buildRouteCandidates(pa, pb, xLanes, yLanes)

    let best: RoutePoint[] | null = null
    let bestHits = Infinity
    let bestScore = Infinity

    for (const candidate of candidates) {
      const hits = routeHitCount(candidate, stations, item.a.node.id, item.b.node.id)
      if (hits > bestHits) continue
      let length = 0
      let crossings = 0
      let overlaps = 0
      for (let i = 0; i < candidate.length - 1; i += 1) {
        const p = candidate[i]
        const q = candidate[i + 1]
        length += Math.abs(p.x - q.x) + Math.abs(p.y - q.y)
        for (const seg of routedSegments) {
          if (segmentsCross(p, q, seg.a, seg.b)) crossings += 1
          if (segmentsOverlap(p, q, seg.a, seg.b)) overlaps += 1
        }
      }
      const score = length + (candidate.length - 2) * 1.8 + crossings * 4 + overlaps * 9
      if (hits < bestHits || score < bestScore) {
        bestHits = hits
        bestScore = score
        best = candidate
      }
    }

    const chosen = best || simplifyRoute([pa, { x: pb.x, y: pa.y }, pb])
    for (let i = 0; i < chosen.length - 1; i += 1) {
      routedSegments.push({ a: chosen[i], b: chosen[i + 1] })
    }
    output.push({
      aId: item.a.node.id,
      bId: item.b.node.id,
      points: chosen,
      tone: item.tone,
      groupId: item.groupId,
    })
  }

  return output
}

export function computePreviewViewBox(
  stations: StationBox[],
  routes: EdgeRoute[],
  bands: MapBand[] = [],
): string {
  if (!stations.length) return '-50 -50 100 100'
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity

  for (const s of stations) {
    minX = Math.min(minX, s.x0)
    maxX = Math.max(maxX, s.x1)
    minY = Math.min(minY, s.y0 - (s.node.current ? 1.8 : 0))
    maxY = Math.max(maxY, s.y1)
  }
  for (const r of routes) {
    for (const p of r.points) {
      minX = Math.min(minX, p.x)
      maxX = Math.max(maxX, p.x)
      minY = Math.min(minY, p.y)
      maxY = Math.max(maxY, p.y)
    }
  }
  for (const b of bands) {
    minY = Math.min(minY, b.y - 2)
    maxY = Math.max(maxY, b.y + 2)
  }

  const leftPad = bands.length ? 7.5 : 4
  const rightPad = 4
  const topPad = 4
  const bottomPad = 4
  minX -= leftPad
  maxX += rightPad
  minY -= topPad
  maxY += bottomPad

  let width = maxX - minX
  let height = maxY - minY
  if (width < 44) {
    const extra = (44 - width) / 2
    minX -= extra
    width = 44
  }
  if (height < 34) {
    const extra = (34 - height) / 2
    minY -= extra
    height = 34
  }

  return `${minX.toFixed(2)} ${minY.toFixed(2)} ${width.toFixed(2)} ${height.toFixed(2)}`
}

export const LABEL_FONT = 3.4
export const LABEL_CANDIDATES: LabelCandidate[] = [
  { dx: 4.8, dy: 4.6, anchor: 'start', pref: 0 },
  { dx: -4.8, dy: 4.6, anchor: 'end', pref: 0.4 },
  { dx: 0, dy: 8.6, anchor: 'middle', pref: 0.8 },
  { dx: 0, dy: -5.6, anchor: 'middle', pref: 0.9 },
  { dx: 4.8, dy: -3, anchor: 'start', pref: 1.2 },
  { dx: -4.8, dy: -3, anchor: 'end', pref: 1.2 },
  { dx: 4.8, dy: 8, anchor: 'start', pref: 1.4 },
  { dx: -4.8, dy: 8, anchor: 'end', pref: 1.4 },
]

export function labelBox(node: MapNode, cand: LabelCandidate): LabelBox {
  const width = Math.max(LABEL_FONT, visualUnits(node.name) * LABEL_FONT)
  const x = node.x + cand.dx
  const l = cand.anchor === 'start' ? x : cand.anchor === 'end' ? x - width : x - width / 2
  return { l, r: l + width, t: node.y + cand.dy - 2.9, b: node.y + cand.dy + 0.9 }
}

export function segmentHitsBox(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  box: LabelBox,
  pad = 0.4,
): boolean {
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

export function computeNodeDegrees(edges: MapGraphEdge[]): Map<string, number> {
  const degree = new Map<string, number>()
  for (const e of edges) {
    degree.set(e.aId, (degree.get(e.aId) || 0) + 1)
    degree.set(e.bId, (degree.get(e.bId) || 0) + 1)
  }
  return degree
}

export function computeLabelPlacements(
  nodes: MapNode[],
  edges: MapGraphEdge[],
): Map<string, LabelCandidate> {
  const result = new Map<string, LabelCandidate>()
  const placed: LabelBox[] = []
  const degree = computeNodeDegrees(edges)
  const ordered = [...nodes].sort((a, b) => (degree.get(b.id) || 0) - (degree.get(a.id) || 0))
  for (const node of ordered) {
    let best = LABEL_CANDIDATES[0]
    let bestScore = Infinity
    for (const cand of LABEL_CANDIDATES) {
      const box = labelBox(node, cand)
      let score = cand.pref
      for (const e of edges) {
        if (segmentHitsBox(e.x1, e.y1, e.x2, e.y2, box)) score += 14
      }
      for (const other of nodes) {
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
      if (score < bestScore) {
        bestScore = score
        best = cand
      }
    }
    result.set(node.id, best)
    placed.push(labelBox(node, best))
  }
  return result
}
