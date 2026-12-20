import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../src/composables/useLocale', () => ({
  useLocale: () => ({
    locale: ref('en'),
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key}:${JSON.stringify(params)}` : key),
  }),
}))

import BoardCellLayer from '../src/features/rulesets/dnd2024/combat/hud/BoardCellLayer.vue'

const CELL = 40

function mountLayer(props: Record<string, unknown>) {
  return mount(BoardCellLayer, {
    props: { kind: 'move', cellSize: CELL, cols: 10, rows: 10, ...props },
  })
}

afterEach(() => {
  vi.clearAllMocks()
})

describe('BoardCellLayer', () => {
  it('draws move cells with their geometry, selection and keyboard/click plumbing', async () => {
    const wrapper = mountLayer({
      kind: 'move',
      keys: new Set(['1,0', '2,0']),
      selected: { x: 2, y: 0 },
      interactive: true,
    })

    const cells = wrapper.findAll('.grid-cell-reachable')
    expect(cells).toHaveLength(2)
    const first = wrapper.get('[data-cell="1,0"]')
    expect(first.classes()).toContain('grid-cell-reachable')
    expect(first.attributes('x')).toBe(String(1 * CELL + 2))
    expect(first.attributes('y')).toBe(String(0 * CELL + 2))
    expect(first.attributes('width')).toBe(String(CELL - 4))
    expect(first.attributes('role')).toBe('button')
    expect(first.attributes('tabindex')).toBe('0')
    expect(first.attributes('data-cell')).toBe('1,0')

    const selected = wrapper.get('.grid-cell-selected')
    expect(wrapper.find('.grid-cell-selected').exists()).toBe(true)
    expect(selected.attributes('x')).toBe(String(2 * CELL + 1.5))
    expect(wrapper.get('[data-cell="2,0"]').classes()).toContain('selected')

    await first.trigger('click')
    await first.trigger('pointerenter')
    await first.trigger('pointerleave')
    expect(wrapper.emitted('select')).toEqual([[{ x: 1, y: 0 }]])
    expect(wrapper.emitted('hover')).toEqual([
      [{ x: 1, y: 0 }],
      [null],
    ])
    wrapper.unmount()
  })

  it('keeps move cells inert when interactive is false', async () => {
    const wrapper = mountLayer({
      kind: 'move',
      keys: new Set(['1,0']),
      interactive: false,
    })
    const cell = wrapper.get('[data-cell="1,0"]')
    expect(cell.attributes('role')).toBeUndefined()
    expect(cell.attributes('tabindex')).toBeUndefined()
    await cell.trigger('click')
    expect(wrapper.emitted('select')).toBeUndefined()
    wrapper.unmount()
  })

  it('enumerates the board for place, scales its template and emits shift intersections', async () => {
    const wrapper = mountLayer({
      kind: 'place',
      placement: {
        armed: true,
        origin: { x: 4.5, y: 4.5 },
        overlay: { kind: 'circle', cx: 4.5, cy: 4.5, r: 4 },
      },
    })

    expect(wrapper.findAll('[data-place-cell]')).toHaveLength(100)
    expect(wrapper.find('[data-testid="grid-placement-layer"]').exists()).toBe(true)
    expect(Number(wrapper.get('.grid-placement-area circle').attributes('r'))).toBe(CELL * 4)
    expect(wrapper.get('.grid-placement-origin circle').attributes('cx')).toBe(String(CELL * 4.5))

    const cell = wrapper.get('[data-place-cell="4,3"]')
    await cell.trigger('click')
    await cell.trigger('click', { shiftKey: true })
    expect(wrapper.emitted('pick')).toEqual([
      [{ x: 4, y: 3 }, false],
      [{ x: 4, y: 3 }, true],
    ])
    wrapper.unmount()
  })

  it('keeps the template after the picker closes and scales polygons', () => {
    const wrapper = mountLayer({
      kind: 'place',
      placement: {
        armed: false,
        origin: { x: 2.5, y: 2.5 },
        overlay: {
          kind: 'polygon',
          points: [{ x: 2, y: 2 }, { x: 5, y: 2.5 }, { x: 2.5, y: 5 }],
        },
      },
    })

    expect(wrapper.findAll('[data-place-cell]')).toHaveLength(0)
    expect(wrapper.get('.grid-placement-area polygon').attributes('points'))
      .toBe(`${CELL * 2},${CELL * 2} ${CELL * 5},${CELL * 2.5} ${CELL * 2.5},${CELL * 5}`)
    wrapper.unmount()
  })

  it('renders range cells inert and greys out cells outside the allowed set', async () => {
    const range = mountLayer({ kind: 'range', keys: new Set(['0,0', '4,4']) })
    expect(range.findAll('.grid-range-cell')).toHaveLength(2)
    const rangeCell = range.get('[data-range-cell="4,4"]')
    expect(rangeCell.attributes('x')).toBe(String(4 * CELL + 2))
    expect(rangeCell.attributes('pointer-events')).toBe('none')
    expect(range.get('.grid-cell-layer-range').attributes('pointer-events')).toBe('none')
    expect(range.find('[data-cell]').exists()).toBe(false)
    range.unmount()

    const place = mountLayer({
      kind: 'place',
      placement: { armed: true, origin: null, overlay: null },
      allowed: new Set(['4,4']),
    })
    const disabled = place.get('[data-place-cell="9,9"]')
    expect(disabled.classes()).toContain('grid-placement-cell-disabled')
    expect(disabled.attributes('role')).toBeUndefined()
    expect(disabled.attributes('tabindex')).toBeUndefined()
    await disabled.trigger('click')
    expect(place.emitted('pick')).toBeUndefined()

    const allowed = place.get('[data-place-cell="4,4"]')
    expect(allowed.classes()).not.toContain('grid-placement-cell-disabled')
    expect(allowed.attributes('role')).toBe('button')
    expect(allowed.attributes('tabindex')).toBe('0')
    await allowed.trigger('click')
    expect(place.emitted('pick')).toEqual([[{ x: 4, y: 4 }, false]])
    place.unmount()
  })

  it('makes the whole board a teleport picker without an armed placement', async () => {
    const wrapper = mountLayer({ kind: 'teleport' })

    // Teleport destination/companion clicks are accepted on every cell, even
    // with no placement state; the panel gates the click by the range scope.
    const cells = wrapper.findAll('[data-teleport-pick-cell]')
    expect(cells).toHaveLength(100)
    expect(wrapper.find('[data-place-cell]').exists()).toBe(false)
    const cell = wrapper.get('[data-teleport-pick-cell="6,5"]')
    expect(cell.attributes('x')).toBe(String(6 * CELL))
    expect(cell.attributes('y')).toBe(String(5 * CELL))
    expect(cell.attributes('width')).toBe(String(CELL))
    expect(cell.attributes('role')).toBe('button')
    expect(cell.attributes('tabindex')).toBe('0')
    await cell.trigger('click')
    await cell.trigger('keydown.enter')
    expect(wrapper.emitted('pick')).toEqual([
      [{ x: 6, y: 5 }, false],
      [{ x: 6, y: 5 }, false],
    ])
    wrapper.unmount()
  })
})
