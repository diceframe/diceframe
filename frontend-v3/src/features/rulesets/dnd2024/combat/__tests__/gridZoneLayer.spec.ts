import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import GridCombatBoard from '../GridCombatBoard.vue'
import GridZoneLayer from '../GridZoneLayer.vue'
import type { RulesetGridZone } from '@/features/rulesets/contracts/playContract'

function zone(overrides: Partial<RulesetGridZone> = {}): RulesetGridZone {
  return {
    id: 'zone:1',
    shape: 'cube',
    level: 'none',
    difficult_terrain: false,
    magical: false,
    darkness: false,
    cells: [],
    ...overrides,
  }
}

describe('GridZoneLayer', () => {
  it('renders one rect per zone cell with the most prominent tone class', () => {
    const wrapper = mount(GridZoneLayer, {
      props: {
        cellSize: 40,
        zones: [
          zone({ id: 'zone:heavy', level: 'heavily', difficult_terrain: true, cells: ['3,3'] }),
          zone({ id: 'zone:light', level: 'lightly', difficult_terrain: true, cells: ['1,1'] }),
          zone({ id: 'zone:difficult', difficult_terrain: true, cells: ['2,2'] }),
          zone({ id: 'zone:area', cells: ['4,4'] }),
        ],
      },
    })
    const rects = wrapper.findAll('rect')
    expect(rects).toHaveLength(4)

    const byId = (id: string) => wrapper.find(`rect[data-zone-id="${id}"]`)
    const heavy = byId('zone:heavy')
    expect(heavy.classes()).toEqual(['grid-zone-heavy'])
    expect(heavy.attributes('data-zone-level')).toBe('heavily')
    expect(heavy.attributes('x')).toBe(String(3 * 40 + 1))
    expect(heavy.attributes('y')).toBe(String(3 * 40 + 1))
    expect(heavy.attributes('width')).toBe('38')
    expect(heavy.attributes('height')).toBe('38')
    expect(heavy.attributes('rx')).toBe('3')

    expect(byId('zone:light').classes()).toEqual(['grid-zone-light'])
    expect(byId('zone:light').attributes('data-zone-level')).toBe('lightly')
    expect(byId('zone:difficult').classes()).toEqual(['grid-zone-difficult'])
    expect(byId('zone:area').classes()).toEqual(['grid-zone-area'])
    expect(wrapper.text()).toBe('')
  })

  it('renders wall-shaped zones as a casing and line in cell-size coordinates', () => {
    const wall = {
      x0: 3,
      y0: 0,
      x1: 3,
      y1: 4,
      blocks_movement: true,
      blocks_sight: false,
      blocks_light: true,
    }
    const wrapper = mount(GridZoneLayer, {
      props: {
        cellSize: 40,
        zones: [zone({ id: 'zone:wall', shape: 'wall', cells: ['2,1', '4,1'], wall })],
      },
    })
    const casing = wrapper.find('.grid-zone-wall-casing')
    const line = wrapper.find('.grid-zone-wall')
    expect(casing.exists()).toBe(true)
    expect(line.exists()).toBe(true)
    for (const el of [casing, line]) {
      expect(el.attributes('x1')).toBe('120')
      expect(el.attributes('y1')).toBe('0')
      expect(el.attributes('x2')).toBe('120')
      expect(el.attributes('y2')).toBe('160')
      expect(el.attributes('data-zone-id')).toBe('zone:wall')
    }
    expect(line.attributes('data-blocks-movement')).toBe('true')
    expect(line.attributes('data-blocks-sight')).toBe('false')
    expect(line.attributes('data-blocks-light')).toBe('true')
    expect(wrapper.findAll('rect')).toHaveLength(2)
  })

  it('renders nothing without zones or cells', () => {
    expect(mount(GridZoneLayer, { props: { cellSize: 40 } }).find('[data-testid="grid-zone-layer"]').exists()).toBe(false)
    expect(mount(GridZoneLayer, { props: { cellSize: 40, zones: null } }).find('[data-testid="grid-zone-layer"]').exists()).toBe(false)
    expect(mount(GridZoneLayer, { props: { cellSize: 40, zones: [zone({ cells: [] })] } }).find('[data-testid="grid-zone-layer"]').exists()).toBe(false)
  })

  it('mounts the zone layer inside the combat board when zones are projected', () => {
    const baseProps = {
      gameKey: '',
      ruleId: '',
      board: { id: 'b1', width: 4, height: 4, walls: [] },
      tokens: [],
      movementRemaining: 0,
      targetId: '',
      selectableIds: [],
      selectedCell: null,
      reachable: new Set<string>(),
      canMove: false,
    }
    const withZones = mount(GridCombatBoard, {
      global: { plugins: [i18n] },
      props: {
        ...baseProps,
        zones: [zone({ id: 'zone:wall', shape: 'wall', cells: ['1,1'], wall: { x0: 1, y0: 0, x1: 1, y1: 2, blocks_movement: true, blocks_sight: true, blocks_light: true } })],
      },
    })
    expect(withZones.find('[data-testid="grid-zone-layer"]').exists()).toBe(true)
    expect(withZones.find('.grid-zone-wall').exists()).toBe(true)
    withZones.unmount()

    const withoutZones = mount(GridCombatBoard, { global: { plugins: [i18n] }, props: baseProps })
    expect(withoutZones.find('[data-testid="grid-zone-layer"]').exists()).toBe(false)
    withoutZones.unmount()
  })
})
