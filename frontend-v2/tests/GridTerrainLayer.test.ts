import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import GridTerrainLayer from '../src/features/rulesets/dnd2024/combat/hud/GridTerrainLayer.vue'

const CELL = 40

function board(terrain: Record<string, unknown> | undefined) {
  return {
    id: 'scene:fog', width: 20, height: 20, cell_size: 5,
    distance_metric: 'dnd2024', walls: [],
    ...(terrain ? { terrain } : {}),
  }
}

function render(terrain: Record<string, unknown> | undefined) {
  return mount(GridTerrainLayer, {
    props: { board: board(terrain) as never, cellSize: CELL },
  })
}

describe('GridTerrainLayer', () => {
  it('draws nothing for a board that marks no ground', () => {
    expect(render(undefined).find('g.grid-terrain').exists()).toBe(false)
  })

  it('draws a marked cell at its own place on the grid', () => {
    const wrapper = render({ difficult: [[3, 4]] })

    const cell = wrapper.find('rect.grid-cell-difficult')
    expect(cell.exists()).toBe(true)
    expect(cell.attributes('x')).toBe(String(3 * CELL + 2))
    expect(cell.attributes('y')).toBe(String(4 * CELL + 2))
  })

  it('shows heavy obscurement so a player can see why the archer has disadvantage', () => {
    const wrapper = render({ obscured: { heavily: [[5, 6]] } })

    const fog = wrapper.findAll('rect.grid-cell-obscured')
    expect(fog).toHaveLength(1)
    expect(fog[0].attributes('x')).toBe(String(5 * CELL + 1))
    expect(wrapper.findAll('rect.grid-cell-difficult')).toHaveLength(0)
  })

  it('leaves light obscurement unmarked, because a tint over half the map teaches players to ignore it', () => {
    const wrapper = render({ obscured: { lightly: [[1, 1], [2, 1]] } })

    expect(wrapper.find('g.grid-terrain').exists()).toBe(false)
  })

  it('keeps the fog under the bog when one cell is both', () => {
    const wrapper = render({ difficult: [[2, 2]], obscured: { heavily: [[2, 2]] } })

    const rects = wrapper.findAll('g.grid-terrain rect')
    expect(rects.map((rect) => rect.classes()[0]))
      .toEqual(['grid-cell-obscured', 'grid-cell-difficult'])
  })

  it('draws deep water so a walker sees the pond before paying double', () => {
    const wrapper = render({ deep_water: [[4, 7]] })

    const pond = wrapper.findAll('rect.grid-cell-deep-water')
    expect(pond).toHaveLength(1)
    expect(pond[0].attributes('x')).toBe(String(4 * CELL + 1))
    expect(pond[0].attributes('y')).toBe(String(7 * CELL + 1))
    // The board itself is unchanged: only the server decides what it costs.
    expect(wrapper.findAll('rect.grid-cell-difficult')).toHaveLength(0)
  })

  it('keeps the pond under the ground drawn on top of it', () => {
    const wrapper = render({
      deep_water: [[2, 2]], difficult: [[2, 2]], obscured: { heavily: [[2, 2]] },
    })

    const rects = wrapper.findAll('g.grid-terrain rect')
    expect(rects.map((rect) => rect.classes()[0]))
      .toEqual(['grid-cell-deep-water', 'grid-cell-obscured', 'grid-cell-difficult'])
  })

  it('never swallows a click meant for the grid beneath it', () => {
    const wrapper = render({ obscured: { heavily: [[5, 6]] } })

    expect(wrapper.find('g.grid-terrain').attributes('pointer-events')).toBe('none')
  })
})
