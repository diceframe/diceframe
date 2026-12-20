import type { MapLocation } from './types'

export interface MapNode {
  id: string
  name: string
  x: number
  y: number
  current: boolean
}

export interface MapLayoutOptions {
  iterations?: number
  size?: number
  anchorId?: string
}

const EPS = 1e-6

/**
 * Deterministic force-directed layout based on `connected_to` edges.
 * Keeps explicit author coordinates within [-50, 50] intact while spreading
 * auto-placed nodes around the anchored current location.
 */
export function forceLayout(locations: MapLocation[], options: MapLayoutOptions = {}): MapNode[] {
  const n = locations.length
  if (n === 0) return []
  const { size = 42, anchorId } = options
  const iterations = options.iterations ?? (n > 300 ? 120 : n > 120 ? 180 : 260)

  const ids = locations.map(l => String(l.id ?? l.name ?? ''))
  const nodes: MapNode[] = locations.map((l, i) => {
    const angle = (i / Math.max(1, n)) * 2 * Math.PI - Math.PI / 2
    return {
      id: ids[i],
      name: l.name || l.id || `#${i}`,
      x: size * 0.35 * Math.cos(angle),
      y: size * 0.35 * Math.sin(angle),
      current: false,
    }
  })

  let anchorIndex = -1
  if (anchorId) {
    const norm = anchorId.toLowerCase()
    anchorIndex = nodes.findIndex(node => node.id === anchorId || node.name === anchorId || node.id.toLowerCase() === norm || node.name.toLowerCase() === norm)
  }
  const hasCurrentAnchor = anchorIndex >= 0
  if (anchorIndex < 0) {
    anchorIndex = nodes.reduce((best, node, i) => (node.name.length > nodes[best].name.length ? i : best), 0)
  }

  const nameToIndex = new Map<string, number>()
  nodes.forEach((node, i) => {
    nameToIndex.set(node.name, i)
    nameToIndex.set(node.id, i)
  })
  const adjacency: number[][] = Array.from({ length: n }, () => [])
  const edgeKey = new Set<string>()
  locations.forEach((loc, i) => {
    for (const target of loc.connected_to || []) {
      const j = nameToIndex.get(String(target))
      if (j === undefined || j === i) continue
      const key = i < j ? `${i}-${j}` : `${j}-${i}`
      if (edgeKey.has(key)) continue
      edgeKey.add(key)
      adjacency[i].push(j)
      adjacency[j].push(i)
    }
  })

  const K = size * 0.85
  const dt = 0.08
  for (let iter = 0; iter < iterations; iter++) {
    const fx = new Float64Array(n)
    const fy = new Float64Array(n)
    if (n <= 400 || iter % 2 === 0) {
      for (let i = 0; i < n; i++) {
        for (let j = i + 1; j < n; j++) {
          const dx = nodes[i].x - nodes[j].x
          const dy = nodes[i].y - nodes[j].y
          const dist = Math.hypot(dx, dy) + EPS
          const force = ((K * K) / (dist * dist)) * 0.5
          const ux = dx / dist
          const uy = dy / dist
          fx[i] += ux * force
          fy[i] += uy * force
          fx[j] -= ux * force
          fy[j] -= uy * force
        }
      }
    }
    for (let i = 0; i < n; i++) {
      for (const j of adjacency[i]) {
        if (j <= i) continue
        const dx = nodes[j].x - nodes[i].x
        const dy = nodes[j].y - nodes[i].y
        const dist = Math.hypot(dx, dy) + EPS
        const force = (dist - K) * 0.04
        const ux = dx / dist
        const uy = dy / dist
        fx[i] += ux * force
        fy[i] += uy * force
        fx[j] -= ux * force
        fy[j] -= uy * force
      }
    }
    for (let i = 0; i < n; i++) {
      if (i === anchorIndex) continue
      nodes[i].x += fx[i] * dt
      nodes[i].y += fy[i] * dt
    }
  }

  const anchorX = nodes[anchorIndex].x
  const anchorY = nodes[anchorIndex].y
  let maxR = 0
  for (const node of nodes) {
    const r = Math.hypot(node.x - anchorX, node.y - anchorY)
    if (r > maxR) maxR = r
  }
  const scale = maxR > EPS ? size / maxR : 1
  for (const node of nodes) {
    node.x = (node.x - anchorX) * scale
    node.y = (node.y - anchorY) * scale
  }
  locations.forEach((location, index) => {
    const x = Number(location.x)
    const y = Number(location.y)
    if (Number.isFinite(x) && Number.isFinite(y) && x >= -50 && x <= 50 && y >= -50 && y <= 50) {
      nodes[index].x = x
      nodes[index].y = y
    }
  })
  if (hasCurrentAnchor) nodes[anchorIndex].current = true
  return nodes
}
