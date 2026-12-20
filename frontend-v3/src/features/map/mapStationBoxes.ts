import type { MapBand, MapLocation } from './types'
import type { MapNode } from './mapLayout'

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

export function computeNodeDegrees(edges: MapGraphEdge[]): Map<string, number> {
  const degree = new Map<string, number>()
  for (const e of edges) {
    degree.set(e.aId, (degree.get(e.aId) || 0) + 1)
    degree.set(e.bId, (degree.get(e.bId) || 0) + 1)
  }
  return degree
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
        const overlapX = (a.w + b.w) / 2 + padX - Math.abs(dx)
        const overlapY = (a.h + b.h) / 2 + padY - Math.abs(dy)
        if (overlapX <= 0 || overlapY <= 0) continue

        moved = true
        if (overlapX < overlapY) {
          const dir = dx === 0 ? (i % 2 === 0 ? 1 : -1) : Math.sign(dx)
          const shift = overlapX * 0.55
          if (pinned[i]) b.node.x += dir * shift * 1.8
          else if (pinned[j]) a.node.x -= dir * shift * 1.8
          else { a.node.x -= dir * shift; b.node.x += dir * shift }
        } else {
          const dir = dy === 0 ? (i % 2 === 0 ? 1 : -1) : Math.sign(dy)
          const shift = overlapY * 0.55
          if (pinned[i]) b.node.y += dir * shift * 1.8
          else if (pinned[j]) a.node.y -= dir * shift * 1.8
          else { a.node.y -= dir * shift; b.node.y += dir * shift }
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

  const pinned = boxes.map(box => hasExplicitCoords(locationIndex.get(box.node.id)))
  if (pinned.some(isPinned => !isPinned) && boxes.length > 1) {
    separateStationBoxes(boxes, pinned)
  }
  return boxes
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

export function segmentHitsBox(x1: number, y1: number, x2: number, y2: number, box: LabelBox, pad = 0.4): boolean {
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

export function computeLabelPlacements(nodes: MapNode[], edges: MapGraphEdge[]): Map<string, LabelCandidate> {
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
        if (other.id !== node.id && pointBoxDistance(other.x, other.y, box) < 3.6) score += 40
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
}

export function computePreviewViewBox(
  stations: StationBox[],
  routes: Array<{ points: Array<{ x: number; y: number }> }>,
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

  minX -= bands.length ? 7.5 : 4
  maxX += 4
  minY -= 4
  maxY += 4
  let width = maxX - minX
  let height = maxY - minY
  if (width < 44) { minX -= (44 - width) / 2; width = 44 }
  if (height < 34) { minY -= (34 - height) / 2; height = 34 }
  return `${minX.toFixed(2)} ${minY.toFixed(2)} ${width.toFixed(2)} ${height.toFixed(2)}`
}
