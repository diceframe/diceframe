import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import GridFogLayer from '../GridFogLayer.vue'
import type { RulesetGridBoard } from '@/features/rulesets/contracts/playContract'

describe('GridFogLayer', () => {
  it('shrouds every cell the server did not mark visible', () => {
    const board: RulesetGridBoard = {
      width: 2, height: 1, cell_size: 5, visible_cells: ['0,0'],
    }
    const wrapper = mount(GridFogLayer, { props: { board, cellSize: 40, enabled: true } })
    const rects = wrapper.findAll('[data-testid="grid-fog-layer"] rect')
    expect(rects).toHaveLength(1)
    expect(rects[0]!.attributes('x')).toBe('40')
  })

  it('renders nothing when every cell is visible', () => {
    const board: RulesetGridBoard = {
      width: 1, height: 1, cell_size: 5, visible_cells: ['0,0'],
    }
    const wrapper = mount(GridFogLayer, { props: { board, cellSize: 40, enabled: true } })
    expect(wrapper.find('[data-testid="grid-fog-layer"]').exists()).toBe(false)
  })
})
