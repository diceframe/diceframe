import { describe, expect, it } from 'vitest'

import { buildCastPayload, fallbackAnchorName } from '../src/features/rulesets/dnd2024/combat/hud/spellPayload'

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
