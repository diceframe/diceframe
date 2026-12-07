import { describe, expect, it } from 'vitest'
import type { MapBand, MapEdgeStyle, MapLocation, MapRouteGroup } from '../src/api/types'
import type { MapNode } from '../src/utils/mapLayout'
import {
  buildStationBoxes,
  computeLabelPlacements,
  computePreviewViewBox,
  formatStationLabel,
  routeStationEdges,
  stationSegmentHitsBox,
  visualUnits,
  type MapGraphEdge,
} from '../src/utils/mapRouting'

describe('mapRouting', () => {
  it('measures CJK vs ASCII visual widths and truncates long English and Chinese labels', () => {
    expect(visualUnits('Tavern')).toBeLessThan(visualUnits('冒险者公会酒馆'))
    const truncatedEn = formatStationLabel('The Grand Arcane Observatory Hall', 8)
    expect(truncatedEn.endsWith('…')).toBe(true)
    expect(visualUnits(truncatedEn)).toBeLessThanOrEqual(8.5)

    const truncatedZh = formatStationLabel('三楼子爵卧室西侧暗门密室', 7.5)
    expect(truncatedZh.endsWith('…')).toBe(true)
    expect(visualUnits(truncatedZh)).toBeLessThanOrEqual(8)
  })

  it('separates overlapping automatic force-layout stations while keeping author-pinned coordinates', () => {
    const autoNodes: MapNode[] = [
      { id: 'a', name: 'North Gate', x: 0, y: 0, current: true },
      { id: 'b', name: 'Market Square', x: 1, y: 0.5, current: false },
      { id: 'c', name: 'South Bridge', x: -1, y: -0.5, current: false },
    ]
    const autoLocs = new Map<string, MapLocation>(
      autoNodes.map(n => [n.id, { id: n.id, name: n.name }]),
    )
    const autoBoxes = buildStationBoxes(autoNodes, [], autoLocs)
    for (let i = 0; i < autoBoxes.length; i += 1) {
      for (let j = i + 1; j < autoBoxes.length; j += 1) {
        const a = autoBoxes[i]
        const b = autoBoxes[j]
        const separated = a.x1 <= b.x0 || b.x1 <= a.x0 || a.y1 <= b.y0 || b.y1 <= a.y0
        expect(separated).toBe(true)
      }
    }

    const pinnedNodes: MapNode[] = [
      { id: 'p1', name: 'Floor 2', x: -20, y: -25, current: false },
      { id: 'p2', name: 'Floor 1', x: 20, y: 15, current: true },
    ]
    const pinnedLocs = new Map<string, MapLocation>([
      ['p1', { id: 'p1', name: 'Floor 2', x: -20, y: -25, short_name: 'F2', glyph: '2', hub: true, band: 'upper' }],
      ['p2', { id: 'p2', name: 'Floor 1', x: 20, y: 15 }],
    ])
    const pinnedBoxes = buildStationBoxes(pinnedNodes, [], pinnedLocs)
    expect(pinnedBoxes[0].node.x).toBe(-20)
    expect(pinnedBoxes[0].node.y).toBe(-25)
    expect(pinnedBoxes[0].label).toBe('F2')
    expect(pinnedBoxes[0].glyph).toBe('2')
    expect(pinnedBoxes[0].hub).toBe(true)
    expect(pinnedBoxes[0].band).toBe('upper')
  })

  it('routes orthogonal edges around blocking third-party stations using dynamic lanes', () => {
    const nodes: MapNode[] = [
      { id: 'left', name: 'West', x: -30, y: 0, current: false },
      { id: 'mid', name: 'Blocker', x: 0, y: 0, current: false },
      { id: 'right', name: 'East', x: 30, y: 0, current: true },
    ]
    const locs = new Map<string, MapLocation>(
      nodes.map(n => [n.id, { id: n.id, name: n.name, x: n.x, y: n.y }]),
    )
    const edges: MapGraphEdge[] = [
      { aId: 'left', bId: 'right', x1: -30, y1: 0, x2: 30, y2: 0 },
    ]
    const stations = buildStationBoxes(nodes, edges, locs)
    const routes = routeStationEdges(stations, edges)
    expect(routes).toHaveLength(1)
    const route = routes[0]
    expect(route.points.length).toBeGreaterThan(2)
    const blocker = stations.find(s => s.node.id === 'mid')!
    for (let i = 0; i < route.points.length - 1; i += 1) {
      expect(stationSegmentHitsBox(route.points[i], route.points[i + 1], blocker)).toBe(false)
    }
  })

  it('applies declared edge groups over band defaults and falls back to secondary', () => {
    const nodes: MapNode[] = [
      { id: 'a', name: 'Hall', x: -20, y: -20, current: true },
      { id: 'b', name: 'Gallery', x: 20, y: -20, current: false },
      { id: 'c', name: 'Yard', x: 0, y: 20, current: false },
    ]
    const locs = new Map<string, MapLocation>([
      ['a', { id: 'a', name: 'Hall', x: -20, y: -20, band: 'upper' }],
      ['b', { id: 'b', name: 'Gallery', x: 20, y: -20, band: 'upper' }],
      ['c', { id: 'c', name: 'Yard', x: 0, y: 20, band: 'lower' }],
    ])
    const bands: MapBand[] = [
      { id: 'upper', label: '2F', y: -20, divider_after: 0, route_group: 'wing' },
      { id: 'lower', label: '1F', y: 20 },
    ]
    const routeGroups: MapRouteGroup[] = [
      { id: 'main', label: 'Main', tone: 'primary', priority: 0 },
      { id: 'wing', label: 'Wing', tone: 'teal', priority: 1 },
    ]
    const edgeStyles: MapEdgeStyle[] = [
      { from: 'a', to: 'c', group: 'main' },
    ]
    const edges: MapGraphEdge[] = [
      { aId: 'a', bId: 'b', x1: -20, y1: -20, x2: 20, y2: -20 },
      { aId: 'a', bId: 'c', x1: -20, y1: -20, x2: 0, y2: 20 },
      { aId: 'b', bId: 'c', x1: 20, y1: -20, x2: 0, y2: 20 },
    ]
    const stations = buildStationBoxes(nodes, edges, locs)
    const routes = routeStationEdges(stations, edges, { bands, routeGroups, edgeStyles })
    const toneOf = (u: string, v: string) =>
      routes.find(r => (r.aId === u && r.bId === v) || (r.aId === v && r.bId === u))?.tone

    expect(toneOf('a', 'c')).toBe('primary')
    expect(toneOf('a', 'b')).toBe('teal')
    expect(toneOf('b', 'c')).toBe('secondary')
    // Primary route (priority 0) is routed first.
    expect(routes[0].tone).toBe('primary')
  })

  it('computes a dynamic preview viewBox that encloses extreme node coordinates without clipping', () => {
    const nodes: MapNode[] = [
      { id: 'top', name: 'North Peak', x: 0, y: -48, current: false },
      { id: 'bottom', name: 'South Harbor', x: 0, y: 48, current: true },
    ]
    const locs = new Map<string, MapLocation>(
      nodes.map(n => [n.id, { id: n.id, name: n.name, x: n.x, y: n.y }]),
    )
    const stations = buildStationBoxes(nodes, [], locs, { preview: true })
    const vb = computePreviewViewBox(stations, [])
    const [x, y, w, h] = vb.split(' ').map(Number)
    for (const s of stations) {
      expect(s.x0).toBeGreaterThanOrEqual(x)
      expect(s.x1).toBeLessThanOrEqual(x + w)
      expect(s.y0).toBeGreaterThanOrEqual(y)
      expect(s.y1).toBeLessThanOrEqual(y + h)
    }
  })

  it('places compact dot labels away from vertical edges', () => {
    const nodes: MapNode[] = [
      { id: 'top', name: 'Upper Hall', x: 0, y: -20, current: false },
      { id: 'bottom', name: 'Lower Hall', x: 0, y: 20, current: true },
    ]
    const edges: MapGraphEdge[] = [
      { aId: 'top', bId: 'bottom', x1: 0, y1: -20, x2: 0, y2: 20 },
    ]
    const placements = computeLabelPlacements(nodes, edges)
    // Vertical edge runs down x=0, so top node should not place its label centered below (dx=0, dy=8.6).
    expect(placements.get('top')?.dx).not.toBe(0)
  })
})
