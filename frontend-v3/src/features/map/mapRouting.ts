import type { MapBand, MapEdgeStyle, MapRouteGroup, MapRouteTone } from './types'
import { segmentHitsBox, type MapGraphEdge, type StationBox } from './mapStationBoxes'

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

const VALID_TONES = new Set<MapRouteTone>([
  'primary', 'secondary', 'teal', 'olive', 'amber', 'crimson', 'violet', 'muted',
])

const MAX_LANES_PER_AXIS = 16
const EPS = 0.001

export function pairKey(a: string, b: string): string {
  return a < b ? `${a}|${b}` : `${b}|${a}`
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

export function stationSegmentHitsBox(p: RoutePoint, q: RoutePoint, box: StationBox, pad = 0.75): boolean {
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
    if (!result.length || Math.abs(v - result[result.length - 1]) >= minGap) result.push(v)
  }
  return result
}

function capLanes(lanes: number[], maxCount: number): number[] {
  if (lanes.length <= maxCount) return lanes
  const out: number[] = []
  const step = (lanes.length - 1) / (maxCount - 1)
  for (let i = 0; i < maxCount; i += 1) out.push(lanes[Math.round(i * step)])
  return out
}

export function computeDynamicLanes(stations: StationBox[], bands: MapBand[] = []): { xLanes: number[]; yLanes: number[] } {
  if (!stations.length) return { xLanes: [], yLanes: [] }
  const ys = dedupeSortedCoords(stations.map(s => s.node.y), 2.0)
  const xs = dedupeSortedCoords(stations.map(s => s.node.x), 3.0)
  const minY0 = Math.min(...stations.map(s => s.y0))
  const maxY1 = Math.max(...stations.map(s => s.y1))
  const minX0 = Math.min(...stations.map(s => s.x0))
  const maxX1 = Math.max(...stations.map(s => s.x1))

  const rawYLanes: number[] = [minY0 - 2.6, maxY1 + 2.6]
  for (const band of bands) {
    if (typeof band.divider_after === 'number' && Number.isFinite(band.divider_after)) rawYLanes.push(band.divider_after)
  }
  for (let i = 0; i < ys.length - 1; i += 1) {
    rawYLanes.push((ys[i] + ys[i + 1]) / 2)
    if (ys[i + 1] - ys[i] >= 12) {
      rawYLanes.push(ys[i] + (ys[i + 1] - ys[i]) * 0.35)
      rawYLanes.push(ys[i] + (ys[i + 1] - ys[i]) * 0.65)
    }
  }
  const rawXLanes: number[] = [minX0 - 2.6, maxX1 + 2.6]
  for (let i = 0; i < xs.length - 1; i += 1) rawXLanes.push((xs[i] + xs[i + 1]) / 2)

  return {
    xLanes: capLanes(dedupeSortedCoords(rawXLanes, 1.5), MAX_LANES_PER_AXIS),
    yLanes: capLanes(dedupeSortedCoords(rawYLanes, 1.5), MAX_LANES_PER_AXIS),
  }
}

function buildRouteCandidates(a: RoutePoint, b: RoutePoint, xLanes: number[], yLanes: number[]): RoutePoint[][] {
  const raw: RoutePoint[][] = []
  if (Math.abs(a.y - b.y) < EPS || Math.abs(a.x - b.x) < EPS) raw.push([a, b])
  raw.push([a, { x: b.x, y: a.y }, b])
  raw.push([a, { x: a.x, y: b.y }, b])
  for (const laneY of yLanes) raw.push([a, { x: a.x, y: laneY }, { x: b.x, y: laneY }, b])
  for (const laneX of xLanes) raw.push([a, { x: laneX, y: a.y }, { x: laneX, y: b.y }, b])
  return raw.map(simplifyRoute).filter(points => points.length >= 2)
}

export function routeStationEdges(
  stations: StationBox[],
  edges: MapGraphEdge[],
  options: { bands?: MapBand[]; routeGroups?: MapRouteGroup[]; edgeStyles?: MapEdgeStyle[] } = {},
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
    const priority = typeof group.priority === 'number' && Number.isFinite(group.priority) ? group.priority : index
    groupById.set(group.id, { tone, priority })
  })

  const bandGroupById = new Map<string, string>()
  for (const band of bands) {
    if (band.route_group && groupById.has(band.route_group)) bandGroupById.set(band.id, band.route_group)
  }

  const edgeGroupByPair = new Map<string, string>()
  for (const style of edgeStyles) {
    if (!style.group || !groupById.has(style.group)) continue
    const a = tokenToId.get(style.from)
    const b = tokenToId.get(style.to)
    if (!a || !b || a === b) continue
    edgeGroupByPair.set(pairKey(a, b), style.group)
  }

  const resolveStyle = (a: StationBox, b: StationBox) => {
    const explicit = edgeGroupByPair.get(pairKey(a.node.id, b.node.id))
    if (explicit) {
      const g = groupById.get(explicit)!
      return { groupId: explicit, tone: g.tone, priority: g.priority }
    }
    if (a.band && a.band === b.band) {
      const bg = bandGroupById.get(a.band)
      if (bg) {
        const g = groupById.get(bg)!
        return { groupId: bg, tone: g.tone, priority: g.priority }
      }
    }
    return { groupId: '', tone: 'secondary' as MapRouteTone, priority: 1000 }
  }

  const enriched = edges
    .map((edge) => {
      const a = stationById.get(edge.aId)
      const b = stationById.get(edge.bId)
      if (!a || !b) return null
      return {
        edge, a, b, ...resolveStyle(a, b),
        manhattan: Math.abs(a.node.x - b.node.x) + Math.abs(a.node.y - b.node.y),
        key: pairKey(a.node.id, b.node.id),
      }
    })
    .filter((item): item is NonNullable<typeof item> => item !== null)
    .sort((l, r) => l.priority - r.priority || l.manhattan - r.manhattan || l.key.localeCompare(r.key))

  const { xLanes, yLanes } = computeDynamicLanes(stations, bands)
  const routedSegments: Array<{ a: RoutePoint; b: RoutePoint }> = []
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
    for (let i = 0; i < chosen.length - 1; i += 1) routedSegments.push({ a: chosen[i], b: chosen[i + 1] })
    output.push({ aId: item.a.node.id, bId: item.b.node.id, points: chosen, tone: item.tone, groupId: item.groupId })
  }

  return output
}
