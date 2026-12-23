import { computed, ref } from 'vue'
import { describe, expect, it } from 'vitest'
import { buildCastPayload } from '../spellPayload'
import type { RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'
import { useTeleportCast } from '../useTeleportCast'

const ALLY = 'player:ally'
const BARD = 'player:bard'
const CELLS = ['1,1', '2,2', '3,3', '4,4']

function makeSpell(overrides: Partial<RulesetCombatSpell> = {}): RulesetCombatSpell {
  return {
    spell_ref: 'spell:dimension_door',
    name: 'Dimension Door',
    level: 4,
    mode: 'teleport',
    available_slot_levels: [4],
    range: 500,
    range_base: 500,
    range_scope: { kind: 'cells', cells: CELLS },
    companions: { max: 1, within_ft: 5, arrival_ft: 5 },
    failed_arrival: { damage: '4d6', damage_type: 'force' },
    teleport_companions: [ALLY],
    ...overrides,
  }
}

function setup(initial: RulesetCombatSpell = makeSpell(), grid = true) {
  const spell = ref<RulesetCombatSpell>(initial)
  const gridRef = ref(grid)
  const teleport = useTeleportCast({
    spell,
    grid: gridRef,
    rangeBase: computed(() => Number(spell.value?.range_base ?? spell.value?.range ?? 0)),
  })
  return { spell, gridRef, teleport }
}

function payloadOf(teleport: ReturnType<typeof useTeleportCast>, spell: RulesetCombatSpell, grid: boolean) {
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
      teleport.setDistance(value)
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
      range_scope: { kind: 'cells', cells: ['1,1'] },
      teleport_companions: [BARD],
    })
    expect(teleport.usableCell).toBeNull()
    expect(teleport.valid).toBe(false)
    expect(payloadOf(teleport, spell.value, true)).toBeNull()

    // 仍合法时刷新后保留选择。
    spell.value = makeSpell({
      range_scope: { kind: 'cells', cells: ['1,1', '4,4'] },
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

  it('gates the landing scope by the borrowed cast origin when one is chosen', () => {
    const spell = ref<RulesetCombatSpell>(makeSpell({
      range_scope: { kind: 'cells', cells: ['1,1'] },
      origin_range_scopes: { 'ally:1': { kind: 'cells', cells: ['4,4'] } },
    }))
    const origin = ref('')
    const teleport = useTeleportCast({
      spell,
      grid: ref(true),
      rangeBase: computed(() => 500),
      originActorId: origin,
    })

    expect(teleport.rangeCells?.has('1,1')).toBe(true)
    expect(teleport.pick({ x: 4, y: 4 })).toBe(true)
    expect(teleport.usableCell).toBeNull()

    origin.value = 'ally:1'
    expect(teleport.rangeCells?.has('4,4')).toBe(true)
    expect(teleport.pick({ x: 4, y: 4 })).toBe(true)
    expect(teleport.usableCell).toEqual({ x: 4, y: 4 })
    teleport.pick({ x: 1, y: 1 })
    expect(teleport.usableCell).toEqual({ x: 4, y: 4 })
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
    expect(firstPayload!.teleport_distance).toBeUndefined()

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

  it('sends a signed distance in theater and omits passengers when nobody rides along', () => {
    const { teleport, spell } = setup(makeSpell(), false)
    teleport.setDistance(-30)
    const payload = payloadOf(teleport, spell.value, false)
    expect(payload).toMatchObject({ teleport_distance: -30 })
    expect(payload!.target_cell).toBeUndefined()
    expect(payload!.teleport_passengers).toBeUndefined()

    teleport.addPassenger(ALLY)
    const withAlly = payloadOf(teleport, spell.value, false)
    expect(withAlly!.teleport_passengers).toEqual([{ actor_id: ALLY }])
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

  it('reuses the grid picker and distance state for construct placement', () => {
    const construct = makeSpell({
      spell_ref: 'spell:spiritual_weapon',
      mode: 'construct',
      range: 60,
      range_base: 60,
      range_scope: { kind: 'cells', cells: ['2,2'] },
      companions: undefined,
      teleport_companions: undefined,
    })
    const { teleport, gridRef, spell } = setup(construct)
    expect(teleport.isConstruct).toBe(true)
    expect(teleport.isTeleport).toBe(false)
    expect(teleport.isSummon).toBe(false)
    expect(teleport.valid).toBe(false)

    // 棋盘：只有服务端投影的格可落点（range_scope）。
    expect(teleport.pick({ x: 3, y: 3 })).toBe(true)
    expect(teleport.usableCell).toBeNull()
    expect(teleport.pick({ x: 2, y: 2 })).toBe(true)
    expect(teleport.usableCell).toEqual({ x: 2, y: 2 })
    expect(teleport.valid).toBe(true)

    gridRef.value = false
    teleport.setDistance(0)
    expect(teleport.valid).toBe(false)
    teleport.setDistance(65)
    expect(teleport.valid).toBe(false)
    teleport.setDistance(-20)
    expect(teleport.valid).toBe(true)
    const payload = buildCastPayload({
      actorId: 'player:gm',
      spell: spell.value,
      slotLevel: 2,
      targets: ['enemy:g1'],
      origin: null,
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      constructDistance: teleport.distance,
      spendLuck: false,
      overchannel: false,
    })
    expect(payload).toMatchObject({ construct_distance: -20, target_id: 'enemy:g1' })
    expect(payload?.summon_distance).toBeUndefined()
  })

  it('reuses the grid picker and distance state for summon placement', () => {
    const summon = makeSpell({
      spell_ref: 'spell:giant_insect',
      mode: 'summon',
      range: 60,
      range_base: 60,
      summon_kind: 'template',
      summon_forms: [{ id: 'spider', name: 'Giant Spider' }],
    })
    const { teleport, gridRef, spell } = setup(summon)
    expect(teleport.isTeleport).toBe(false)
    expect(teleport.isSummon).toBe(true)
    expect(teleport.pick({ x: 2, y: 2 })).toBe(true)
    expect(teleport.usableCell).toEqual({ x: 2, y: 2 })
    expect(teleport.valid).toBe(true)

    gridRef.value = false
    teleport.setDistance(30)
    expect(teleport.valid).toBe(true)
    const payload = buildCastPayload({
      actorId: 'player:gm',
      spell: spell.value,
      slotLevel: 4,
      targets: ['player:gm'],
      origin: null,
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      summonDistance: teleport.distance,
      summonForm: 'spider',
      spendLuck: false,
      overchannel: false,
    })
    expect(payload).toMatchObject({ summon_form: 'spider', summon_distance: 30 })
  })
})
