import { describe, expect, it } from 'vitest'

import { buildCastPayload, castRangeScope, fallbackAnchorName } from '../src/features/rulesets/dnd2024/combat/hud/spellPayload'

/**
 * One builder for both the staged intent and the dry-run (S0-GEO4 step 3).
 *
 * The preview is only meaningful if it previews *the cast the player can send*.
 * These cases pin the two places where a second builder would quietly differ:
 * the area origin replacing the anchor target, and the face-anchored cube which
 * still needs a direction instead of a point.
 */
const FIREBALL = {
  spell_ref: 'spell:fireball', mode: 'area', origin_mode: 'center', chosen_subject: false,
}
const SLEEP = {
  spell_ref: 'spell:sleep', mode: 'area', origin_mode: 'center', chosen_subject: true,
}
const THUNDERWAVE = {
  spell_ref: 'spell:thunderwave', mode: 'area', origin_mode: 'face', area_aim: 'angle', chosen_subject: false,
} as const
const MAGIC_MISSILE = { spell_ref: 'spell:magic_missile', mode: 'single_target' }

function base(overrides: Partial<Parameters<typeof buildCastPayload>[0]> = {}) {
  return {
    actorId: 'player:gm',
    spell: FIREBALL,
    slotLevel: 3,
    targets: [],
    origin: { x: 4.5, y: 4.5 },
    degrees: null,
    resistType: '',
    teleportDistance: '',
    spendLuck: false,
    overchannel: false,
    ...overrides,
  }
}

describe('cast payload', () => {
  it('sends the point and no anchor target for an area that is not "chosen"', () => {
    const payload = buildCastPayload(base({
      spell: FIREBALL,
      targets: ['enemy:goblin-1'],
      // 点中的那只怪只是玩家操作时的鼠标位置：球不该被挪到它脚下。
    }))

    expect(payload).toMatchObject({ type: 'cast_spell', area_origin: { x: 4.5, y: 4.5 } })
    expect(payload!.target_id).toBeUndefined()
    expect(payload!.target_ids).toBeUndefined()
  })

  it('keeps naming the victims an area says it still chooses', () => {
    const payload = buildCastPayload(base({ spell: SLEEP, targets: ['enemy:goblin-1'] }))

    expect(payload).toMatchObject({
      area_origin: { x: 4.5, y: 4.5 }, target_id: 'enemy:goblin-1',
    })
  })

  it('aims a face-anchored cube instead of placing a point', () => {
    const payload = buildCastPayload(base({ spell: THUNDERWAVE, degrees: 90 }))

    expect(payload).toMatchObject({ direction_deg: 90 })
    expect(payload!.area_origin).toBeUndefined()
  })

  it('refuses to build a face-anchored cast with no angle', () => {
    // 没有朝向就没法表达这次施放：宁可 stage 不出来，也不发一个服务器必然拒绝的意图。
    expect(buildCastPayload(base({ spell: THUNDERWAVE, degrees: null }))).toBeNull()
  })

  it('refuses a turned area that still names its victims', () => {
    // "角度 + 点名" 今天没有表达面（S0-GEO5 §8.5）。发出去的载荷会悄悄丢掉
    // `target_ids`，把"只烧这几个人"变成"烧整个锥里的人"——宁可拒绝。
    const spell = { ...THUNDERWAVE, chosen_subject: true }
    const payload = buildCastPayload(base({
      spell, degrees: 90, targets: ['enemy:goblin-1'],
    }))
    expect(payload).toBeNull()
  })

  it('falls back to the anchor target when no point was picked', () => {
    const payload = buildCastPayload(base({ origin: null, targets: ['enemy:goblin-1'] }))

    // G4-4：没落点时保持旧写法（点中的那只怪所在格当锚点）。
    expect(payload!.target_id).toBe('enemy:goblin-1')
    expect(payload!.area_origin).toBeUndefined()
  })

  it('carries the declarations that change what the cast does', () => {
    const payload = buildCastPayload(base({
      spell: { ...MAGIC_MISSILE, resist_choice: ['fire', 'cold'] },
      targets: ['enemy:a', 'enemy:b'],
      resistType: 'fire',
      spendLuck: true,
      overchannel: true,
    }))

    expect(payload).toMatchObject({
      target_ids: ['enemy:a', 'enemy:b'], resist_type: 'fire',
      spend_luck: true, overchannel: true,
    })
    expect(payload!.target_id).toBeUndefined()
  })

  // ---- S0-F42: casting from a borrowed origin ------------------------------

  it('sends origin_actor_id only when a borrowed origin was picked', () => {
    const borrowed = buildCastPayload(base({
      spell: MAGIC_MISSILE, targets: ['enemy:goblin-1'], originActorId: 'player:ally',
    }))
    expect(borrowed).toMatchObject({
      type: 'cast_spell', actor_id: 'player:gm', origin_actor_id: 'player:ally',
    })

    // 自己施法不发这个键：服务端把它当"借位置施法"的门禁，历史载荷形状不变。
    const own = buildCastPayload(base({
      spell: MAGIC_MISSILE, targets: ['enemy:goblin-1'], originActorId: '',
    }))
    expect(Object.hasOwn(own!, 'origin_actor_id')).toBe(false)
    const absent = buildCastPayload(base({
      spell: MAGIC_MISSILE, targets: ['enemy:goblin-1'],
    }))
    expect(Object.hasOwn(absent!, 'origin_actor_id')).toBe(false)
  })
})

describe('the range scope of a borrowed origin (S0-F42)', () => {
  const OWN = { kind: 'cells' as const, cells: ['0,0'], reach_ft: 120, long_reach_ft: 0 }
  const BORROWED = { kind: 'cells' as const, cells: ['8,8', '9,9'], reach_ft: 120, long_reach_ft: 0 }
  const SCALED = {
    ...MAGIC_MISSILE,
    range_scope: OWN,
    origin_range_scopes: { 'player:ally': BORROWED },
  }

  it('uses the borrowed origin scope the server projected for that origin', () => {
    expect(castRangeScope(SCALED, 'player:ally')).toEqual(BORROWED)
  })

  it('keeps the caster scope when no origin was picked', () => {
    expect(castRangeScope(SCALED, '')).toEqual(OWN)
  })

  it('falls back to the caster scope when the server projected none for it', () => {
    // 服务端只投影存在的 origin；用户态里残留一个没有投影的 id 不能变成"全板可点"
    // （null 会关掉 rangeGates），而是照旧用自身范围兜底。
    expect(castRangeScope(SCALED, 'player:other')).toEqual(OWN)
  })

  it('returns null when nothing can be placed', () => {
    expect(castRangeScope(null, 'player:ally')).toBeNull()
    expect(castRangeScope({ spell_ref: 'spell:x' }, 'player:ally')).toBeNull()
  })
})

/**
 * G4-4: without a point, the area centers on the first creature the player
 * named — but only for the shapes whose source is not the caster. Which is
 * which is the server's `area_anchor`; the card must not re-derive it.
 */
const nameOf = (id: string) => ({ 'enemy:goblin-1': 'Goblin', 'enemy:wolf-1': 'Wolf' }[id] ?? id)

describe('the creature a point-less cast centers on', () => {
  it('names the first target when the server says the area anchors there', () => {
    const spell = { ...FIREBALL, area_anchor: 'target' }
    const name = fallbackAnchorName(spell, ['enemy:wolf-1', 'enemy:goblin-1'], null, true, nameOf)

    // "第一个被选者"是按点名顺序，不是按 id 排序：卡片说的就是球落的那只。
    expect(name).toBe('Wolf')
  })

  it('says nothing once the player picked a point', () => {
    const spell = { ...FIREBALL, area_anchor: 'target' }
    expect(fallbackAnchorName(spell, ['enemy:goblin-1'], { x: 4.5, y: 4.5 }, true, nameOf)).toBe('')
  })

  it('says nothing for a shape that starts on the caster', () => {
    const spell = { ...THUNDERWAVE, area_anchor: 'self' }
    expect(fallbackAnchorName(spell, ['enemy:goblin-1'], null, true, nameOf)).toBe('')
  })

  it('says nothing off the board or off the player turn', () => {
    const spell = { ...FIREBALL, area_anchor: 'target' }
    // 一维战场没有可放的区域，棋盘外的回合也没有可发的意图。
    expect(fallbackAnchorName(spell, ['enemy:goblin-1'], null, false, nameOf)).toBe('')
  })

  it('says nothing when no creature was named', () => {
    const spell = { ...FIREBALL, area_anchor: 'target' }
    expect(fallbackAnchorName(spell, [''], null, true, nameOf)).toBe('')
  })
})

/**
 * S0-MV S3-FE: a teleport cast carries either a grid cell or a signed distance,
 * never both, and `teleport_passengers` exists only when someone rides along.
 */
describe('teleport payloads', () => {
  const ALLY = 'player:ally'
  const BARD = 'player:bard'
  const DOOR = {
    spell_ref: 'spell:dimension_door', mode: 'teleport',
    companions: { max: 1, within_ft: 5, arrival_ft: 5 },
    teleport_companions: [ALLY],
  }
  const STEP = { spell_ref: 'spell:misty_step', mode: 'teleport' }

  it('sends target_cell and passenger cells on a grid and never teleport_distance', () => {
    const payload = buildCastPayload(base({
      spell: DOOR, targets: ['player:gm'], grid: true,
      teleportCell: { x: 6, y: 5 },
      teleportPassengers: [{ actorId: ALLY, cell: { x: 7, y: 5 } }],
    }))

    expect(payload).toMatchObject({
      type: 'cast_spell',
      target_cell: { x: 6, y: 5 },
      teleport_passengers: [{ actor_id: ALLY, target_cell: { x: 7, y: 5 } }],
    })
    expect(Object.hasOwn(payload!, 'teleport_distance')).toBe(false)
  })

  it('omits teleport_passengers entirely for a grid teleport with no companions', () => {
    const payload = buildCastPayload(base({
      spell: STEP, targets: ['player:gm'], grid: true, teleportCell: { x: 2, y: 3 },
    }))

    expect(payload).toMatchObject({ target_cell: { x: 2, y: 3 } })
    // 空数组也会被服务端当"声明了同行者"拒绝，键本身就不该出现。
    expect(Object.hasOwn(payload!, 'teleport_passengers')).toBe(false)
    expect(Object.hasOwn(payload!, 'teleport_distance')).toBe(false)
  })

  it('refuses a grid teleport without a destination cell or a companion cell', () => {
    expect(buildCastPayload(base({
      spell: STEP, targets: ['player:gm'], grid: true, teleportCell: null,
    }))).toBeNull()
    expect(buildCastPayload(base({
      spell: DOOR, targets: ['player:gm'], grid: true,
      teleportCell: { x: 6, y: 5 },
      teleportPassengers: [{ actorId: ALLY, cell: null }],
    }))).toBeNull()
  })

  it('keeps the signed distance and bare passenger ids in theater', () => {
    const payload = buildCastPayload(base({
      spell: DOOR, targets: ['player:gm'], teleportDistance: -30,
      teleportPassengers: [{ actorId: ALLY, cell: null }],
    }))

    expect(payload).toMatchObject({
      teleport_distance: -30,
      teleport_passengers: [{ actor_id: ALLY }],
    })
    expect(Object.hasOwn(payload!, 'target_cell')).toBe(false)
    const entry = (payload!.teleport_passengers as Array<Record<string, unknown>>)[0]!
    expect(Object.hasOwn(entry, 'target_cell')).toBe(false)
  })

  it('omits teleport_passengers in theater when nobody rides along', () => {
    const payload = buildCastPayload(base({
      spell: STEP, targets: ['player:gm'], teleportDistance: 25,
    }))

    expect(payload).toMatchObject({ teleport_distance: 25 })
    expect(Object.hasOwn(payload!, 'teleport_passengers')).toBe(false)
  })

  it('refuses companions the server did not project, duplicates and overflow', () => {
    // 名单外的 id
    expect(buildCastPayload(base({
      spell: DOOR, targets: ['player:gm'],
      teleportPassengers: [{ actorId: 'enemy:goblin-1', cell: null }],
    }))).toBeNull()
    // 重复条目
    expect(buildCastPayload(base({
      spell: { ...DOOR, companions: { max: 2, within_ft: 5, arrival_ft: 5 }, teleport_companions: [ALLY] },
      targets: ['player:gm'],
      teleportPassengers: [{ actorId: ALLY, cell: null }, { actorId: ALLY, cell: null }],
    }))).toBeNull()
    // 超出 companions.max
    expect(buildCastPayload(base({
      spell: { ...DOOR, teleport_companions: [ALLY, BARD] },
      targets: ['player:gm'],
      teleportPassengers: [{ actorId: ALLY, cell: null }, { actorId: BARD, cell: null }],
    }))).toBeNull()
    // 法术没有声明同行者（即使给了空名单/单一条目）
    expect(buildCastPayload(base({
      spell: STEP, targets: ['player:gm'],
      teleportPassengers: [{ actorId: ALLY, cell: null }],
    }))).toBeNull()
    expect(buildCastPayload(base({
      spell: { ...DOOR, companions: undefined, teleport_companions: [] },
      targets: ['player:gm'], teleportPassengers: [{ actorId: ALLY, cell: null }],
    }))).toBeNull()
  })

  it('keeps the order the player added companions (max 2) and the bare id', () => {
    const payload = buildCastPayload(base({
      spell: { ...DOOR, companions: { max: 2, within_ft: 5, arrival_ft: 5 }, teleport_companions: [ALLY, BARD] },
      targets: ['player:gm'], grid: true, teleportCell: { x: 4, y: 4 },
      teleportPassengers: [
        { actorId: BARD, cell: { x: 5, y: 4 } },
        { actorId: ALLY, cell: { x: 3, y: 4 } },
      ],
    }))

    expect(payload!.teleport_passengers).toEqual([
      { actor_id: BARD, target_cell: { x: 5, y: 4 } },
      { actor_id: ALLY, target_cell: { x: 3, y: 4 } },
    ])
  })
})
