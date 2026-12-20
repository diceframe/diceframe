import { flushPromises, mount } from '@vue/test-utils'
import { nextTick, ref } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../src/composables/useLocale', () => ({
  useLocale: () => ({
    locale: ref('en'),
    t: (key: string, params?: Record<string, unknown>) => (params ? `${key}:${JSON.stringify(params)}` : key),
  }),
}))

vi.mock('../src/api/generatedImages', () => ({
  generatedImageUrl: vi.fn(),
}))

import GridBoard from '../src/features/rulesets/dnd2024/combat/hud/GridBoard.vue'
import { generatedImageUrl } from '../src/api/generatedImages'
import type { BattleToken } from '../src/features/rulesets/dnd2024/combat/hud/battleView'
import type { RulesetGridBoard } from '../src/api/types'
import type { BattlefieldLabels } from '../src/features/rulesets/dnd2024/combat/hud/labels'

function token(id: string, x: number, y: number, extra: Partial<BattleToken> = {}): BattleToken {
  return {
    id, name: id, side: id.startsWith('enemy:') ? 'enemy' : 'ally',
    hp: 10, maxHp: 10, hpRatio: 1, tempHp: 0, conditions: [],
    coord: { x, y }, footprint: { w: 1, h: 1 }, zoneIds: [],
    isCurrent: false, isDefeated: false, isDying: false, isOwn: false,
    ...extra,
  }
}

const labels: BattlefieldLabels = {
  hp: 'HP', feet: 'ft', position: 'Pos', condition: key => key, selectTarget: name => `Select ${name}`,
}

function board(overrides: Partial<RulesetGridBoard> = {}): RulesetGridBoard {
  return { id: 'scene:test', width: 10, height: 10, cell_size: 5, distance_metric: 'dnd2024', walls: [], ...overrides }
}

function mountBoard(props: Partial<InstanceType<typeof GridBoard>['$props']> = {}) {
  const wrapper = mount(GridBoard, {
    props: {
      board: board(),
      tokens: [token('player:a', 0, 0, { isCurrent: true, isOwn: true }), token('enemy:b', 5, 5)],
      movementRemaining: 30,
      targetId: '',
      selectableIds: ['player:a', 'enemy:b'],
      selectedCell: null,
      reachable: new Set(['1,0', '2,0']),
      canMove: true,
      labels,
      ...props,
    },
  })
  // jsdom has no layout; pin the svg box so pointer coords map to cells.
  const svg = wrapper.get('svg').element as SVGSVGElement
  svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 400, height: 400, right: 400, bottom: 400, x: 0, y: 0, toJSON: () => ({}) })
  return wrapper
}

afterEach(() => {
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('GridBoard', () => {
  it('turns the whole board into a point picker while an area is being placed', async () => {
    const wrapper = mountBoard({ placement: { armed: true, origin: null, overlay: null } })

    // 落点可以在空地：可落点的格子是整块板，不是"走得到的那几格"。
    expect(wrapper.findAll('[data-place-cell]')).toHaveLength(100)
    expect(wrapper.find('[data-place-cell="9,9"]').exists()).toBe(true)

    await wrapper.get('[data-place-cell="4,3"]').trigger('click')
    // Shift 要的是格交点（`.0`），普通点击是格心（`.5`）；偏移由 hook 施加，
    // 棋盘只负责"哪一格"。
    await wrapper.get('[data-place-cell="4,3"]').trigger('click', { shiftKey: true })

    expect(wrapper.emitted('pickCell')).toEqual([
      [{ x: 4, y: 3 }, false],
      [{ x: 4, y: 3 }, true],
    ])
    wrapper.unmount()
  })

  it('draws the template at the span the cells give it', () => {
    // 半径 4 格；一格多少 px 从格子本身读，不写死常量——`CELL` 变了这条仍然
    // 验证"按格换算"，而与 engine 的 `size_ft / cell_size` 同一口径。
    const wrapper = mountBoard({
      placement: { armed: true, origin: { x: 4.5, y: 4.5 }, overlay: { kind: 'circle', cx: 4.5, cy: 4.5, r: 4 } },
    })
    const cellWidth = Number(wrapper.get('[data-place-cell="0,0"]').attributes('width'))
    expect(cellWidth).toBeGreaterThan(0)
    expect(Number(wrapper.get('.grid-placement-area circle').attributes('r'))).toBe(cellWidth * 4)
    // 落点十字画在格心（`.5` × 格宽），不是格角。
    expect(wrapper.get('.grid-placement-origin circle').attributes('cx')).toBe(String(cellWidth * 4.5))
    wrapper.unmount()
  })

  it('keeps the template on screen after the picker closes', () => {
    const wrapper = mountBoard({
      placement: { armed: false, origin: { x: 4.5, y: 4.5 }, overlay: { kind: 'circle', cx: 4.5, cy: 4.5, r: 4 } },
    })
    // 落点已选、选择器已关闭时，格子层不再拦截点击（token 仍可点）。
    expect(wrapper.findAll('[data-place-cell]')).toHaveLength(0)
    expect(wrapper.find('.grid-placement-area circle').exists()).toBe(true)
    wrapper.unmount()
  })

  it('draws a turned template as a polygon in cells', () => {
    // 锥是三角形（S0-GEO5）：三个点、按格换算，和 circle/rect 走同一套坐标。
    const wrapper = mountBoard({
      placement: {
        armed: true,
        origin: { x: 2.5, y: 2.5 },
        overlay: {
          kind: 'polygon',
          points: [{ x: 2, y: 2 }, { x: 5, y: 2.5 }, { x: 2.5, y: 5 }],
        },
      },
    })
    const cellWidth = Number(wrapper.get('[data-place-cell="0,0"]').attributes('width'))
    const points = wrapper.get('.grid-placement-area polygon').attributes('points')
    expect(points).toBe(`${cellWidth * 2},${cellWidth * 2} ${cellWidth * 5},${cellWidth * 2.5} ${cellWidth * 2.5},${cellWidth * 5}`)
    wrapper.unmount()
  })

  it('ignores the click a board drag leaves behind', async () => {
    // 放大后平移棋盘：松手会带一个 click 落在那一格上。对移动格已经有一段
    // 时间窗吞掉它，落点不能是例外——否则拖一下棋盘就把球挪走了。
    const wrapper = mountBoard({ placement: { armed: true, origin: null, overlay: null } })
    // jsdom 没有 PointerEvent，且 `button` / `clientX` 是只读的：直接构造
    // MouseEvent 但用指针事件的类型名，监听器按 type 字符串收得到。
    const svg = wrapper.get('svg').element
    svg.dispatchEvent(new MouseEvent('pointerdown', { button: 1, clientX: 10, clientY: 10, bubbles: true }))
    svg.dispatchEvent(new MouseEvent('pointermove', { clientX: 60, clientY: 60, bubbles: true }))
    svg.dispatchEvent(new MouseEvent('pointerup', { bubbles: true }))
    await wrapper.vm.$nextTick()

    await wrapper.get('[data-place-cell="4,3"]').trigger('click')
    expect(wrapper.emitted('pickCell')).toBeUndefined()
    wrapper.unmount()
  })

  it('renders the board, walls and one group per token', () => {
    const wrapper = mountBoard({
      board: board({ walls: [{ x0: 2.5, y0: 0, x1: 2.5, y1: 3 }] }),
    })
    expect(wrapper.get('svg').attributes('viewBox')).toBe('0 0 400 400')
    expect(wrapper.findAll('.grid-wall')).toHaveLength(1)
    expect(wrapper.findAll('.grid-token')).toHaveLength(2)
    expect(wrapper.get('[data-token="player:a"]').classes()).toContain('current')
  })

  it('rings only the tokens a zone really affects', () => {
    const wrapper = mountBoard({
      tokens: [
        token('player:a', 0, 0, { isCurrent: true, isOwn: true, zoneIds: ['fog:1'] }),
        token('enemy:b', 5, 5),
      ],
    })
    const affected = wrapper.get('[data-token="player:a"]')
    expect(affected.classes()).toContain('zone-affected')
    expect(affected.find('.grid-token-zone-ring').exists()).toBe(true)
    const untouched = wrapper.get('[data-token="enemy:b"]')
    expect(untouched.classes()).not.toContain('zone-affected')
    expect(untouched.find('.grid-token-zone-ring').exists()).toBe(false)
  })

  it('marks the targeted token and the selected cell', () => {
    const wrapper = mountBoard({ targetId: 'enemy:b', selectedCell: { x: 2, y: 0 } })
    expect(wrapper.get('[data-token="enemy:b"]').classes()).toContain('targeted')
    expect(wrapper.find('.grid-cell-selected').exists()).toBe(true)
    expect(wrapper.get('[data-cell="2,0"]').classes()).toContain('selected')
  })

  it('emits chooseCell when a reachable cell is clicked on your turn', async () => {
    const wrapper = mountBoard()
    await wrapper.get('[data-cell="2,0"]').trigger('click')
    expect(wrapper.emitted('chooseCell')).toEqual([[{ x: 2, y: 0 }]])
  })

  it('does not emit chooseCell when it is not your turn', async () => {
    const wrapper = mountBoard({ canMove: false })
    await wrapper.get('[data-cell="2,0"]').trigger('click')
    expect(wrapper.emitted('chooseCell')).toBeUndefined()
  })

  it('selects a target when a token is tapped without dragging', async () => {
    const wrapper = mountBoard()
    const enemy = wrapper.get('[data-token="enemy:b"]').element
    const svg = wrapper.get('svg').element
    enemy.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, clientX: 220, clientY: 220 }))
    svg.dispatchEvent(new MouseEvent('pointerup', { bubbles: true }))
    await nextTick()
    expect(wrapper.emitted('selectToken')).toEqual([['enemy:b']])
    expect(wrapper.emitted('chooseCell')).toBeUndefined()
  })

  it('emits a move target cell when the acting token is dragged to a reachable cell', async () => {
    const wrapper = mountBoard()
    const mover = wrapper.get('[data-token="player:a"]').element
    const svg = wrapper.get('svg').element
    mover.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, clientX: 20, clientY: 20 }))
    svg.dispatchEvent(new MouseEvent('pointermove', { bubbles: true, clientX: 100, clientY: 20 }))
    svg.dispatchEvent(new MouseEvent('pointerup', { bubbles: true }))
    await nextTick()
    expect(wrapper.emitted('chooseCell')).toEqual([[{ x: 2, y: 0 }]])
  })

  it('falls back to selecting the token when dragged to an unreachable cell', async () => {
    const wrapper = mountBoard()
    const mover = wrapper.get('[data-token="player:a"]').element
    const svg = wrapper.get('svg').element
    mover.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, clientX: 20, clientY: 20 }))
    svg.dispatchEvent(new MouseEvent('pointermove', { bubbles: true, clientX: 300, clientY: 300 }))
    svg.dispatchEvent(new MouseEvent('pointerup', { bubbles: true }))
    await nextTick()
    expect(wrapper.emitted('chooseCell')).toBeUndefined()
    expect(wrapper.emitted('selectToken')).toEqual([['player:a']])
  })

  it('revokes a portrait blob URL once a refresh supersedes it', async () => {
    const generated = vi.mocked(generatedImageUrl)
    generated.mockResolvedValueOnce('blob:old').mockResolvedValueOnce('blob:new')
    const revokeObjectURL = vi.fn()
    class MockURL extends URL {}
    MockURL.createObjectURL = vi.fn(() => 'blob:unused')
    MockURL.revokeObjectURL = revokeObjectURL
    vi.stubGlobal('URL', MockURL)

    const wrapper = mountBoard({
      tokens: [token('player:a', 0, 0, { portrait: { kind: 'generated', asset_id: 'a1' } })],
    })
    await flushPromises()
    expect(wrapper.get('[data-token="player:a"] image').attributes('href')).toBe('blob:old')

    await wrapper.setProps({
      tokens: [token('player:a', 0, 0, { portrait: { kind: 'generated', asset_id: 'a2' } })],
    })
    await flushPromises()
    expect(wrapper.get('[data-token="player:a"] image').attributes('href')).toBe('blob:new')
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:old')
  })

  it('rings only the tokens the dry-run named', () => {
    const wrapper = mountBoard({ previewAffected: ['enemy:b'] })

    // 名单是服务端给的 id：这里只查表画环，不判断谁在几何范围内。
    expect(wrapper.find('[data-token="enemy:b"] .grid-token-preview-ring').exists()).toBe(true)
    expect(wrapper.find('[data-token="player:a"] .grid-token-preview-ring').exists()).toBe(false)
  })

  it('keeps the preview ring distinct from the settled zone ring', () => {
    const wrapper = mountBoard({
      tokens: [
        token('player:a', 0, 0, { zoneIds: ['zone:cloud'] }),
        token('enemy:b', 5, 5),
      ],
      previewAffected: ['enemy:b'],
    })

    // "已在区域内"（实线蓝）与"预览会命中"（虚线金）是两件事，不能共用一个圈。
    expect(wrapper.find('[data-token="player:a"] .grid-token-zone-ring').exists()).toBe(true)
    expect(wrapper.find('[data-token="player:a"] .grid-token-preview-ring').exists()).toBe(false)
    expect(wrapper.find('[data-token="enemy:b"] .grid-token-preview-ring').exists()).toBe(true)
    expect(wrapper.find('[data-token="enemy:b"] .grid-token-zone-ring').exists()).toBe(false)
  })

  it('paints the declared range and refuses clicks outside it while placing', async () => {
    const wrapper = mountBoard({
      placement: { armed: true, origin: null, overlay: null },
      rangeCells: new Set(['4,4', '0,0']),
      rangeGates: true,
    })

    // 射程格只是提示层：照着服务端给的格子画，自己不是一个可点层。
    const rings = wrapper.findAll('[data-range-cell]')
    expect(rings.map(ring => ring.attributes('data-range-cell')).sort()).toEqual(['0,0', '4,4'])
    expect(rings[0]!.attributes('pointer-events')).toBe('none')

    // 射程外：灰掉并且点了不 emit（只灰不禁会放过点击）。
    const far = wrapper.get('[data-place-cell="9,9"]')
    expect(far.classes()).toContain('grid-placement-cell-disabled')
    expect(far.attributes('role')).toBeUndefined()
    expect(far.attributes('tabindex')).toBeUndefined()
    await far.trigger('click')
    expect(wrapper.emitted('pickCell')).toBeUndefined()

    // 射程内：照常点击照常 emit。
    await wrapper.get('[data-place-cell="4,4"]').trigger('click')
    expect(wrapper.emitted('pickCell')).toEqual([[{ x: 4, y: 4 }, false]])
    wrapper.unmount()
  })

  it('leaves the whole board clickable when gating is on but no range is declared', async () => {
    const wrapper = mountBoard({
      placement: { armed: true, origin: null, overlay: null },
      rangeGates: true,
    })

    // 没有 rangeCells 就不该编造一个空射程把整块板锁死。
    expect(wrapper.findAll('.grid-placement-cell-disabled')).toHaveLength(0)
    await wrapper.get('[data-place-cell="9,9"]').trigger('click')
    expect(wrapper.emitted('pickCell')).toEqual([[{ x: 9, y: 9 }, false]])
    wrapper.unmount()
  })

  it('draws the teleport picker and only the chosen teleport marks when asked', async () => {
    const wrapper = mountBoard({
      teleportCells: {
        caster: { x: 6, y: 5 },
        companions: [
          { actorId: 'player:ally', cell: { x: 7, y: 5 } },
          { actorId: 'player:bard', cell: null },
        ],
      },
    })

    expect(wrapper.find('.grid-cell-layer-teleport').exists()).toBe(true)
    expect(wrapper.findAll('[data-teleport-pick-cell]')).toHaveLength(100)
    await wrapper.get('[data-teleport-pick-cell="3,2"]').trigger('click')
    expect(wrapper.emitted('pickCell')).toEqual([[{ x: 3, y: 2 }, false]])

    expect(wrapper.get('[data-teleport-cell="caster"]').attributes('x')).toBe(String(6 * 40 + 3))
    expect(wrapper.get('[data-teleport-cell="player:ally"]').attributes('x')).toBe(String(7 * 40 + 3))
    // A companion without a chosen cell gets no mark yet.
    expect(wrapper.find('[data-teleport-cell="player:bard"]').exists()).toBe(false)
    expect(wrapper.get('.grid-teleport-marks').attributes('pointer-events')).toBe('none')
    wrapper.unmount()

    const plain = mountBoard()
    expect(plain.find('[data-teleport-pick-cell]').exists()).toBe(false)
    expect(plain.find('[data-teleport-cell]').exists()).toBe(false)
    plain.unmount()
  })
})