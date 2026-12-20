import { computed, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ locale: 'zh-CN' }))

vi.mock('../src/composables/useLocale', () => ({
  useLocale: () => ({
    locale: ref(mocks.locale),
    t: (key: string, params?: Record<string, unknown>) => (
      params ? `${key}:${JSON.stringify(params)}` : key
    ),
  }),
}))

import TeleportControls from '../src/features/rulesets/dnd2024/combat/hud/TeleportControls.vue'
import { useTeleportCast } from '../src/features/rulesets/dnd2024/combat/hud/useTeleportCast'
import { buildCastPayload } from '../src/features/rulesets/dnd2024/combat/hud/spellPayload'

const ALLY = 'player:ally'
const BARD = 'player:bard'
const CELLS = ['1,1', '2,2', '3,3', '4,4']

function makeSpell(overrides: Record<string, unknown> = {}): any {
  return {
    spell_ref: 'spell:dimension_door', name: 'Dimension Door', level: 4, mode: 'teleport',
    range: 500, range_base: 500,
    range_scope: { kind: 'cells', cells: CELLS, reach_ft: 500, long_reach_ft: 0 },
    companions: { max: 1, within_ft: 5, arrival_ft: 5 },
    failed_arrival: { damage: '4d6', damage_type: 'force' },
    teleport_companions: [ALLY],
    ...overrides,
  }
}

const TARGETS = [
  { actor_id: 'player:gm', name: 'Guardian', kind: 'player', side: 'party' },
  { actor_id: ALLY, name: 'Ally', kind: 'player', side: 'party' },
  { actor_id: BARD, name: 'Bard', kind: 'player', side: 'party' },
  { actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', side: 'enemy' },
]

function setup(initial: any = makeSpell(), grid = true) {
  const spell = ref<any>(initial)
  const gridRef = ref(grid)
  const teleport = useTeleportCast({
    spell,
    grid: gridRef,
    rangeBase: computed(() => Number(spell.value?.range_base ?? spell.value?.range ?? 0)),
  })
  return { spell, gridRef, teleport }
}

function payloadOf(teleport: ReturnType<typeof useTeleportCast>, spell: any, grid: boolean) {
  return buildCastPayload({
    actorId: 'player:gm',
    spell,
    slotLevel: 4,
    targets: ['player:gm'],
    origin: null,
    degrees: null,
    resistType: '',
    teleportDistance: teleport.distance,
    grid,
    teleportCell: teleport.usableCell,
    teleportPassengers: teleport.usablePassengers,
    spendLuck: false,
    overchannel: false,
  })
}

beforeEach(() => {
  mocks.locale = 'zh-CN'
})

describe('useTeleportCast', () => {
  it('consumes board clicks for a teleport and leaves state untouched outside the range', () => {
    const { teleport, gridRef, spell } = setup()

    expect(teleport.isTeleport).toBe(true)
    expect(teleport.armed).toBe('caster')
    expect(teleport.cell).toBeNull()
    expect(teleport.usableCell).toBeNull()
    expect(teleport.valid).toBe(false)

    // 选中传送卡后直接点合法格即设目的地（无需先点按钮），armed 仍是 caster。
    expect(teleport.pick({ x: 2, y: 2 })).toBe(true)
    expect(teleport.cell).toEqual({ x: 2, y: 2 })
    expect(teleport.armed).toBe('caster')
    expect(teleport.usableCell).toEqual({ x: 2, y: 2 })
    expect(teleport.valid).toBe(true)

    // 射程外：消费点击、不改、保持 caster。
    expect(teleport.pick({ x: 9, y: 9 })).toBe(true)
    expect(teleport.cell).toEqual({ x: 2, y: 2 })
    expect(teleport.armed).toBe('caster')

    // 非 grid 不消费；非传送法术也不消费（点击要落回原来的路径）。
    gridRef.value = false
    expect(teleport.pick({ x: 1, y: 1 })).toBe(false)
    gridRef.value = true
    spell.value = makeSpell({ mode: 'single_target' })
    expect(teleport.pick({ x: 1, y: 1 })).toBe(false)
  })

  it('arms a companion, writes only that companion cell and returns to destination picking', () => {
    const { teleport } = setup()

    teleport.addPassenger(ALLY)
    expect(teleport.passengers).toEqual([{ actorId: ALLY, cell: null }])
    expect(teleport.usablePassengers).toEqual([{ actorId: ALLY, cell: null }])
    expect(teleport.valid).toBe(false)

    teleport.pick({ x: 1, y: 1 })
    expect(teleport.usableCell).toEqual({ x: 1, y: 1 })
    expect(teleport.valid).toBe(false)

    teleport.armPassenger(ALLY)
    expect(teleport.armed).toBe(ALLY)
    // 同伴落点不做 rangeCells 门禁（到达距离由服务端判、预览展示）。
    expect(teleport.pick({ x: 9, y: 9 })).toBe(true)
    expect(teleport.usablePassengers).toEqual([{ actorId: ALLY, cell: { x: 9, y: 9 } }])
    expect(teleport.armed).toBe('caster')
    expect(teleport.valid).toBe(true)

    // 再点棋盘改的是目的地，不重写同伴落点。
    teleport.pick({ x: 2, y: 2 })
    expect(teleport.cell).toEqual({ x: 2, y: 2 })
    expect(teleport.usablePassengers).toEqual([{ actorId: ALLY, cell: { x: 9, y: 9 } }])

    // 单独改同伴落点也不动目的地。
    teleport.armPassenger(ALLY)
    teleport.pick({ x: 4, y: 4 })
    expect(teleport.cell).toEqual({ x: 2, y: 2 })
    expect(teleport.usablePassengers[0]!.cell).toEqual({ x: 4, y: 4 })
    expect(teleport.armed).toBe('caster')

    // clearCell 只清目的地，同行者及其格保留。
    teleport.clearCell()
    expect(teleport.cell).toBeNull()
    expect(teleport.armed).toBe('caster')
    expect(teleport.usablePassengers).toEqual([{ actorId: ALLY, cell: { x: 4, y: 4 } }])
  })

  it('rejects companions the projection did not offer, duplicates and overflow, keeping order', () => {
    const { teleport, spell } = setup(makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [ALLY, BARD],
    }))

    teleport.addPassenger('enemy:goblin-1')
    teleport.addPassenger('')
    expect(teleport.passengers).toEqual([])

    teleport.addPassenger(BARD)
    teleport.addPassenger(ALLY)
    teleport.addPassenger(ALLY)
    teleport.addPassenger('player:other')
    expect(teleport.usablePassengers.map(item => item.actorId)).toEqual([BARD, ALLY])

    // 达到 max 后不再接受新的同伴。
    spell.value = makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [ALLY, BARD, 'player:cleric'],
    })
    teleport.addPassenger('player:cleric')
    expect(teleport.usablePassengers.map(item => item.actorId)).toEqual([BARD, ALLY])

    // 只有已在名单里的同伴能被 arm。
    teleport.armPassenger('player:cleric')
    expect(teleport.armed).toBe('caster')
    teleport.armPassenger(ALLY)
    expect(teleport.armed).toBe(ALLY)
    teleport.removePassenger(ALLY)
    expect(teleport.armed).toBe('caster')
    expect(teleport.usablePassengers.map(item => item.actorId)).toEqual([BARD])

    // 删除中间项不重排。
    teleport.addPassenger(ALLY)
    teleport.removePassenger(BARD)
    expect(teleport.usablePassengers.map(item => item.actorId)).toEqual([ALLY])
  })

  it('validates theater distance as a non-zero integer inside range and never picks', () => {
    const { teleport } = setup(makeSpell({ range: 60, range_base: 30 }), false)

    expect(teleport.isTeleport).toBe(true)
    expect(teleport.rangeCells).not.toBeNull()
    expect(teleport.pick({ x: 1, y: 1 })).toBe(false)
    teleport.armPassenger(ALLY)
    expect(teleport.armed).toBe('caster')
    expect(teleport.valid).toBe(false)

    // range_base 优先于 range：45 在 60 内但超出 30。
    const cases: Array<[number | string, boolean]> = [
      ['', false], [0, false], ['0', false], [1.5, false], ['abc', false],
      [45, false], [-45, false], [30, true], [-30, true], [25, true],
    ]
    for (const [value, expected] of cases) {
      teleport.distance = value
      expect(teleport.valid, String(value)).toBe(expected)
    }
  })

  it('sanitizes raw selections against the current server row', () => {
    const { teleport, spell } = setup(makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [ALLY, BARD],
    }))

    teleport.addPassenger(ALLY)
    teleport.addPassenger(BARD)
    teleport.pick({ x: 4, y: 4 })
    teleport.armPassenger(ALLY)
    teleport.pick({ x: 2, y: 2 })
    teleport.armPassenger(BARD)
    teleport.pick({ x: 3, y: 3 })
    expect(teleport.usablePassengers.map(item => item.actorId)).toEqual([ALLY, BARD])

    // 刷新：ally 不再在候选里 —— 读侧立即收敛，payload 里没有它。
    spell.value = makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [BARD],
    })
    expect(teleport.usablePassengers.map(item => item.actorId)).toEqual([BARD])
    expect(teleport.passengers.map(item => item.actorId)).toEqual([ALLY, BARD])
    expect(payloadOf(teleport, spell.value, true)!.teleport_passengers).toEqual([
      { actor_id: BARD, target_cell: { x: 3, y: 3 } },
    ])

    // max 缩到 0：全部截掉。
    spell.value = makeSpell({
      companions: { max: 0, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [ALLY, BARD],
    })
    expect(teleport.usablePassengers).toEqual([])

    // 原始列表有重复：去重保序。
    spell.value = makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [ALLY, BARD],
    })
    teleport.passengers = [
      { actorId: BARD, cell: { x: 3, y: 3 } },
      { actorId: BARD, cell: { x: 4, y: 4 } },
    ]
    expect(teleport.usablePassengers).toEqual([{ actorId: BARD, cell: { x: 3, y: 3 } }])

    // 射程格刷新把旧目的地挤出去：usableCell 立刻为 null，payload 变 null。
    spell.value = makeSpell({
      range_scope: { kind: 'cells', cells: ['1,1'], reach_ft: 30, long_reach_ft: 0 },
      teleport_companions: [BARD],
    })
    expect(teleport.usableCell).toBeNull()
    expect(teleport.valid).toBe(false)
    expect(payloadOf(teleport, spell.value, true)).toBeNull()

    // 仍合法时刷新后保留选择。
    spell.value = makeSpell({
      range_scope: { kind: 'cells', cells: ['1,1', '4,4'], reach_ft: 30, long_reach_ft: 0 },
      teleport_companions: [BARD],
    })
    expect(teleport.usableCell).toEqual({ x: 4, y: 4 })
    expect(teleport.valid).toBe(true)
  })

  it('treats a missing or malformed range scope as ungated', () => {
    const { teleport, spell } = setup(makeSpell({ range_scope: null }))

    expect(teleport.rangeCells).toBeNull()
    expect(teleport.pick({ x: 9, y: 9 })).toBe(true)
    expect(teleport.usableCell).toEqual({ x: 9, y: 9 })

    spell.value = makeSpell({ range_scope: { kind: 'cells', cells: ['1,1', 2] } })
    expect(teleport.rangeCells).toBeNull()
    expect(teleport.usableCell).toEqual({ x: 9, y: 9 })

    spell.value = makeSpell({ range_scope: { kind: 'feet', cells: ['1,1'] } })
    expect(teleport.rangeCells).toBeNull()
  })

  it('keeps passenger order stable, independent of pick order, and arming never touches the payload', () => {
    const spell = makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [ALLY, BARD],
    })

    // 先选目的地 → 加同伴（先 B 后 A）→ 选同伴落点
    const first = setup(spell)
    first.teleport.pick({ x: 1, y: 1 })
    first.teleport.addPassenger(BARD)
    first.teleport.addPassenger(ALLY)
    first.teleport.armPassenger(BARD)
    first.teleport.pick({ x: 3, y: 3 })
    first.teleport.armPassenger(ALLY)
    first.teleport.pick({ x: 2, y: 2 })
    const firstPayload = payloadOf(first.teleport, spell, true)

    // 先加同伴 → 先选同伴落点 → 最后选目的地
    const second = setup(spell)
    second.teleport.addPassenger(BARD)
    second.teleport.armPassenger(BARD)
    second.teleport.pick({ x: 3, y: 3 })
    second.teleport.addPassenger(ALLY)
    second.teleport.armPassenger(ALLY)
    second.teleport.pick({ x: 2, y: 2 })
    second.teleport.pick({ x: 1, y: 1 })
    const secondPayload = payloadOf(second.teleport, spell, true)

    expect(secondPayload).toEqual(firstPayload)
    expect(firstPayload!.teleport_passengers).toEqual([
      { actor_id: BARD, target_cell: { x: 3, y: 3 } },
      { actor_id: ALLY, target_cell: { x: 2, y: 2 } },
    ])
    expect(firstPayload!.target_cell).toEqual({ x: 1, y: 1 })

    // 切换 arming 不改变 payload。
    const before = JSON.parse(JSON.stringify(firstPayload))
    first.teleport.armPassenger(BARD)
    expect(payloadOf(first.teleport, spell, true)).toEqual(before)
    first.teleport.armCaster()
    expect(payloadOf(first.teleport, spell, true)).toEqual(before)

    // 删 B 后只剩 [A]，顺序不变。
    first.teleport.removePassenger(BARD)
    expect(first.teleport.usablePassengers.map(item => item.actorId)).toEqual([ALLY])
  })

  it('reset clears destination, distance, passengers and arming', () => {
    const { teleport, gridRef } = setup()

    teleport.addPassenger(ALLY)
    teleport.armPassenger(ALLY)
    teleport.pick({ x: 2, y: 2 })
    teleport.distance = 30
    teleport.reset()
    expect(teleport.armed).toBe('caster')
    expect(teleport.cell).toBeNull()
    expect(teleport.distance).toBe('')
    expect(teleport.passengers).toEqual([])
    expect(teleport.usablePassengers).toEqual([])
    expect(teleport.valid).toBe(false)

    // grid → theater：旧的格选择不再参与 theater 的有效性。
    teleport.distance = 30
    gridRef.value = false
    expect(teleport.valid).toBe(true)
    teleport.reset()
    expect(teleport.valid).toBe(false)
  })
})

describe('TeleportControls', () => {
  function mountControls(options: {
    spell?: any
    grid?: boolean
    targets?: any[]
    previewError?: string
    previewPending?: boolean
  } = {}) {
    const state = setup(options.spell ?? makeSpell(), options.grid ?? true)
    const wrapper = mount(TeleportControls, {
      props: {
        spell: state.spell.value,
        grid: state.gridRef.value,
        teleport: state.teleport,
        targets: options.targets ?? TARGETS,
        previewError: options.previewError,
        previewPending: options.previewPending,
      },
    })
    return { ...state, wrapper }
  }

  it('renders nothing outside a teleport card', () => {
    const { wrapper } = mountControls({ spell: { spell_ref: 'spell:shield', mode: 'buff' } })
    expect(wrapper.find('[data-testid="combat-teleport-controls"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows the destination hint, the chosen cell, clear and the companion arming banner', async () => {
    const { wrapper, teleport } = mountControls()

    expect(wrapper.get('[data-testid="teleport-destination-row"]').text())
      .toContain('在棋盘上点一格作为落点')
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)

    teleport.pick({ x: 2, y: 2 })
    await nextTick()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('2, 2')

    await wrapper.get('[data-testid="teleport-clear"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    expect(teleport.cell).toBeNull()

    teleport.addPassenger(ALLY)
    await nextTick()
    await wrapper.get('[data-testid="teleport-pick-passenger-cell"]').trigger('click')
    await nextTick()
    expect(wrapper.get('[data-testid="teleport-arm-hint"]').text()).toContain('正在为 Ally 选落点')
    expect(teleport.armed).toBe(ALLY)

    await wrapper.get('[data-testid="teleport-arm-cancel"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-arm-hint"]').exists()).toBe(false)
    expect(teleport.armed).toBe('caster')
    wrapper.unmount()
  })

  it('lists only projected companions, gates the add button and stops at max', async () => {
    const { wrapper, teleport } = mountControls()

    const select = () => wrapper.get('[data-testid="teleport-companion-select"]')
    expect(select().findAll('option').map(option => option.attributes('value'))).toEqual(['', ALLY])
    expect(select().findAll('option').map(option => option.text())).toEqual(['选择同行者', 'Ally'])
    expect(wrapper.get('[data-testid="teleport-add-companion"]').attributes('disabled')).toBeDefined()

    await select().setValue(ALLY)
    expect(wrapper.get('[data-testid="teleport-add-companion"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('[data-testid="teleport-add-companion"]').trigger('click')
    await nextTick()

    const row = wrapper.get('[data-testid="teleport-passenger"]')
    expect(row.attributes('data-passenger')).toBe(ALLY)
    expect(wrapper.get('[data-testid="teleport-passenger-pending"]').text()).toBe('待选落点')
    expect(wrapper.find('[data-testid="teleport-pick-passenger-cell"]').exists()).toBe(true)
    // 已满员（max 1）：不再给下拉，也不显示"没有同伴"。
    expect(wrapper.find('[data-testid="teleport-companion-select"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-no-companion"]').exists()).toBe(false)

    await wrapper.get('[data-testid="teleport-remove-passenger"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(false)
    expect(teleport.usablePassengers).toEqual([])
    expect(wrapper.find('[data-testid="teleport-companion-select"]').exists()).toBe(true)
    wrapper.unmount()

    const empty = mountControls({ spell: makeSpell({ teleport_companions: [] }) })
    expect(empty.wrapper.get('[data-testid="teleport-no-companion"]').text()).toBe('附近没有可带的同伴')
    expect(empty.wrapper.find('[data-testid="teleport-companion-select"]').exists()).toBe(false)
    empty.wrapper.unmount()
  })

  it('keeps the theater distance input, hides the grid warning, and drops cell controls', async () => {
    const { wrapper, teleport } = mountControls({ grid: false })

    expect(wrapper.find('[data-testid="teleport-distance-input"]').exists()).toBe(true)
    expect(wrapper.get('.teleport-hint').text()).toContain('±500')
    expect(wrapper.find('[data-testid="teleport-failed-arrival"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-companions"]').exists()).toBe(true)

    teleport.addPassenger(ALLY)
    await nextTick()
    expect(wrapper.get('[data-testid="teleport-passenger"]').attributes('data-passenger')).toBe(ALLY)
    expect(wrapper.find('[data-testid="teleport-pick-passenger-cell"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-passenger-pending"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-destination-row"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('warns about a blocked arrival on grid with the localized damage type', () => {
    const { wrapper } = mountControls({ grid: true })
    const warning = wrapper.get('[data-testid="teleport-failed-arrival"]')
    expect(warning.text()).toContain('4d6')
    expect(warning.text()).toContain('力场')
    expect(warning.text()).not.toContain('force')
    wrapper.unmount()
  })

  it('shows the pending marker and the mapped preview error', async () => {
    const mapped = '这个格子已被其他生物占据，无法在那里落地。'
    const { wrapper } = mountControls({ previewPending: true, previewError: mapped })

    expect(wrapper.find('[data-testid="teleport-preview-error"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="teleport-preview-error"]').attributes('role')).toBe('alert')
    expect(wrapper.get('[data-testid="teleport-preview-error"]').text()).toBe(mapped)
    expect(wrapper.get('[role="status"]').text()).toBe('…')

    await wrapper.setProps({ previewPending: false, previewError: '' })
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-preview-error"]').exists()).toBe(false)
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('sanitizes the passenger rows when the spell row refreshes', async () => {
    const { wrapper, spell, teleport } = mountControls({
      spell: makeSpell({
        companions: { max: 2, within_ft: 5, arrival_ft: 5 },
        teleport_companions: [ALLY, BARD],
      }),
    })

    teleport.addPassenger(ALLY)
    teleport.addPassenger(BARD)
    await nextTick()
    expect(wrapper.findAll('[data-testid="teleport-passenger"]').map(row => row.attributes('data-passenger')))
      .toEqual([ALLY, BARD])

    const next = makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [BARD],
    })
    spell.value = next
    await wrapper.setProps({ spell: next })
    await nextTick()
    expect(teleport.usablePassengers.map(item => item.actorId)).toEqual([BARD])
    expect(wrapper.findAll('[data-testid="teleport-passenger"]').map(row => row.attributes('data-passenger')))
      .toEqual([BARD])

    const none = makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [],
    })
    spell.value = none
    await wrapper.setProps({ spell: none })
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-no-companion"]').exists()).toBe(true)
    wrapper.unmount()
  })
})
