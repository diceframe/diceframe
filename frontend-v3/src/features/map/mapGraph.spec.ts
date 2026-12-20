import { describe, expect, it } from 'vitest'
import { forceLayout } from './mapLayout'
import { routeStationEdges, simplifyRoute, stationSegmentHitsBox } from './mapRouting'
import { buildStationBoxes, computePreviewViewBox, formatStationLabel } from './mapStationBoxes'
import type { MapLocation } from './types'

describe('map layout & station routing', () => {
  it('forceLayout preserves explicit author coordinates within [-50, 50] and marks current anchor', () => {
    const locations: MapLocation[] = [
      { id: 'loc-a', name: 'Harbor', x: -20, y: 0, connected_to: ['loc-b'] },
      { id: 'loc-b', name: 'Citadel', x: 20, y: 0, connected_to: ['loc-a', 'loc-c'] },
      { id: 'loc-c', name: 'Watchtower', connected_to: ['loc-b'] },
    ]
    const nodes = forceLayout(locations, { anchorId: 'loc-b' })
    expect(nodes).toHaveLength(3)
    const a = nodes.find(n => n.id === 'loc-a')!
    const b = nodes.find(n => n.id === 'loc-b')!
    expect(a.x).toBe(-20)
    expect(a.y).toBe(0)
    expect(b.x).toBe(20)
    expect(b.y).toBe(0)
    expect(b.current).toBe(true)
    expect(a.current).toBe(false)
  })

  it('buildStationBoxes separates overlapping unpinned station nameplates and truncates long labels', () => {
    const locations: MapLocation[] = [
      { id: 'a', name: 'A Very Long Station Nameplate Beyond Budget' },
      { id: 'b', name: 'Second Place' },
    ]
    const nodes = [
      { id: 'a', name: locations[0].name, x: 0, y: 0, current: true },
      { id: 'b', name: locations[1].name, x: 0.5, y: 0.5, current: false },
    ]
    const index = new Map(locations.map(l => [l.id!, l]))
    const boxes = buildStationBoxes(nodes, [], index)

    expect(boxes[0].label.endsWith('…')).toBe(true)
    expect(formatStationLabel('Short', 8)).toBe('Short')
    // Unpinned boxes should have been pushed apart so they do not overlap
    const overlapX = Math.min(boxes[0].x1, boxes[1].x1) - Math.max(boxes[0].x0, boxes[1].x0)
    const overlapY = Math.min(boxes[0].y1, boxes[1].y1) - Math.max(boxes[0].y0, boxes[1].y0)
    expect(overlapX <= 0 || overlapY <= 0).toBe(true)
  })

  it('routeStationEdges routes orthogonally around an intermediate blocking station box', () => {
    const locations: MapLocation[] = [
      { id: 'left', name: 'West Gate', x: -30, y: 0, band: 'road' },
      { id: 'mid', name: 'Market Square', x: 0, y: 0, band: 'road' },
      { id: 'right', name: 'East Gate', x: 30, y: 0, band: 'road' },
    ]
    const nodes = forceLayout(locations, { anchorId: 'mid' })
    const edges = [{ aId: 'left', bId: 'right', x1: -30, y1: 0, x2: 30, y2: 0 }]
    const index = new Map(locations.map(l => [l.id!, l]))
    const boxes = buildStationBoxes(nodes, edges, index)
    const routes = routeStationEdges(boxes, edges, {
      bands: [{ id: 'road', label: 'King Road', y: 0, route_group: 'main' }],
      routeGroups: [{ id: 'main', label: 'Main Line', tone: 'teal', priority: 1 }],
    })

    expect(routes).toHaveLength(1)
    const route = routes[0]
    expect(route.tone).toBe('teal')
    expect(route.points.length).toBeGreaterThanOrEqual(4) // routed via horizontal lane to avoid mid box

    const midBox = boxes.find(b => b.node.id === 'mid')!
    for (let i = 0; i < route.points.length - 1; i += 1) {
      expect(stationSegmentHitsBox(route.points[i], route.points[i + 1], midBox)).toBe(false)
    }

    const viewBox = computePreviewViewBox(boxes, routes)
    expect(viewBox.split(' ')).toHaveLength(4)
  })

  it('simplifyRoute collapses duplicate and collinear intermediate points', () => {
    const simplified = simplifyRoute([
      { x: 0, y: 0 },
      { x: 0, y: 0 },
      { x: 5, y: 0 },
      { x: 10, y: 0 },
      { x: 10, y: 8 },
    ])
    expect(simplified).toEqual([
      { x: 0, y: 0 },
      { x: 10, y: 0 },
      { x: 10, y: 8 },
    ])
  })
})
