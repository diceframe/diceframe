import { describe, expect, it } from 'vitest'
import { buildProposalSceneDocument, type TacticalSceneProposal } from '../tacticalSceneProposal'

describe('tactical scene proposal builder', () => {
  it('converts proposal cells into a valid scene document with tokens, walls and lights', () => {
    const proposal: TacticalSceneProposal = {
      title: 'Warehouse Ambush',
      description: 'guard post',
      background_prompt: 'top-down warehouse battlemap',
      grid: { columns: 10, rows: 8, cell_size: 100, distance: 5, units: 'ft', type: 'square' },
      tokens: [
        { name: 'Hero', side: 'player', col: 1, row: 2, size: 1 },
        { name: 'Thug', side: 'enemy', col: 8, row: 5, size: 2 },
        { name: 'Civilian', side: 'neutral', col: 3, row: 3, size: 1 },
      ],
      walls: [{ x1: 0, y1: 0, x2: 10, y2: 0, door: true }],
      lights: [{ col: 4, row: 4, bright: 2, dim: 5, color: '#ffd27f' }],
    }
    const doc = buildProposalSceneDocument(proposal, {
      asset_id: 'abc', digest: 'abc', source_path: '/api/generated-images/abc', mime: 'image/webp',
    })
    expect(doc.display_name).toBe('Warehouse Ambush')
    expect(doc.dimensions).toMatchObject({ width: 1000, height: 800, initial_view: { x: 500, y: 400, zoom: 1 } })
    expect(doc.grid).toMatchObject({ type: 'square', size: 100, distance: 5, units: 'ft' })
    expect(doc.background).toMatchObject({ asset_id: 'abc' })
    const placeables = doc.placeables as Record<string, Record<string, Record<string, unknown>>>
    const tokens = Object.values(placeables.tokens!)
    expect(tokens).toHaveLength(3)
    expect(tokens[0]).toMatchObject({ display: { name: 'Hero' }, disposition: 1, position: { x: 100, y: 200 } })
    expect(tokens[1]).toMatchObject({ display: { name: 'Thug' }, disposition: -1, position: { x: 800, y: 500 }, size: { width: 2, height: 2 } })
    expect(tokens[2]).toMatchObject({ disposition: 0 })
    const walls = Object.values(placeables.walls!)
    expect(walls[0]).toMatchObject({ endpoints: { x0: 0, y0: 0, x1: 1000, y1: 0 }, door: 1 })
    const lights = Object.values(placeables.lights!)
    expect(lights[0]).toMatchObject({ position: { x: 450, y: 450 }, radius: { dim: 25, bright: 10 }, color: '#ffd27f' })
  })
})
