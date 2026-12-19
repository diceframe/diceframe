import { describe, expect, it } from 'vitest'

import {
  explorationItemPayload, friendlyCombatError, itemTargetReady, itemTargetsFor, itemTakesTarget,
} from '../src/features/rulesets/dnd2024/combat/combatSupport'

/**
 * 服务端错误文案是跨层契约：这里按正则匹配它。改动任何一条服务端 message，
 * 都要回来改这里（以及 `combatSupport.ts` 的对应正则）。
 */
describe('friendlyCombatError', () => {
  it('translates an area origin beyond the spell range', () => {
    const text = friendlyCombatError(
      new Error('area_origin is 14 ft away; the spell reaches 12 ft'), 'zh-CN',
    )
    expect(text).toContain('14')
    expect(text).toContain('12')
    expect(text).toMatch(/落点/)
  })

  it('translates an area origin that is off the board', () => {
    const text = friendlyCombatError(
      new Error('area_origin (40, 3) is outside the board'), 'zh-CN',
    )
    expect(text).toMatch(/棋盘/)
  })

  it('leaves the message alone for non-Chinese locales', () => {
    const raw = 'area_origin is 14 ft away; the spell reaches 12 ft'
    expect(friendlyCombatError(new Error(raw), 'en')).toBe(raw)
  })

  it('translates every teleport refusal and refills its parameters (S0-MV S3-FE)', () => {
    const cases: Array<[string, string[]]> = [
      ['grid move needs target_cell', ['棋盘', '落点']],
      ['teleport target is the current cell', ['当前']],
      ['teleport target is 35 feet away, range is 30', ['35', '30', '射程']],
      ['another creature occupies that cell', ['格子', '占据']],
      ['teleport distance must be a non-zero integer', ['非零整数']],
      ['teleport distance exceeds the spell range', ['射程']],
      ['teleport passenger must be within 5 feet of the caster', ['5', '施法者']],
      ['teleport passenger must arrive within range of the destination', ['目的地']],
      ['this teleport carries at most 1 creature(s)', ['1', '最多']],
      ['only a willing allied creature can travel with a teleport', ['盟友']],
      ['a dead creature cannot travel as a passenger', ['死亡']],
      ['the caster cannot travel as a passenger', ['施法者']],
      ['teleport passengers must be a list', ['同行者']],
      ['teleport passenger must be an object', ['同行者']],
      ['teleport passenger needs an actor_id', ['同行者']],
      ['a grid teleport passenger needs a target_cell', ['落点']],
      ['a teleport passenger is listed twice', ['重复']],
      ['teleport passenger has unknown field', ['字段']],
      ['a teleport passenger target_cell is grid only', ['棋盘']],
      ['this teleport does not carry passengers', ['不能携带']],
      ['teleport passengers is not valid for this spell', ['不能携带']],
      ['teleport distance is not valid for this spell', ['距离']],
    ]
    for (const [raw, keywords] of cases) {
      const text = friendlyCombatError(new Error(raw), 'zh-CN')
      expect(text, raw).not.toBe(raw)
      expect(text.length, raw).toBeGreaterThan(0)
      for (const word of keywords) expect(text, raw).toContain(word)
      // 英文 locale 保持原文，行为不变。
      expect(friendlyCombatError(new Error(raw), 'en')).toBe(raw)
    }
    expect(friendlyCombatError(new Error('teleport passenger is weird'), 'zh-CN')).toBe('这次施法的传送参数无效。')
    expect(friendlyCombatError(new Error('unrelated refusal'), 'zh-CN')).toBe('unrelated refusal')
  })
})


describe('item target helpers', () => {
  const item = (target: string) => ({
    item_ref: 'item:test', name: 'Test Item', cost: 'action', target,
  })
  const party = { actor_id: 'player:gm', side: 'party' }
  const ally = { actor_id: 'player:ally', side: 'party' }
  const enemy = { actor_id: 'enemy:goblin-1', side: 'enemy' }

  it('treats both ally and creature items as taking a target', () => {
    expect(itemTakesTarget(item('ally'))).toBe(true)
    expect(itemTakesTarget(item('creature'))).toBe(true)
    expect(itemTakesTarget(item('self'))).toBe(false)
    expect(itemTakesTarget(null)).toBe(false)
  })

  it('offers every creature to a creature item and only the party to an ally item', () => {
    expect(itemTargetsFor([party, ally, enemy], item('creature'))).toEqual([party, ally, enemy])
    expect(itemTargetsFor([party, ally, enemy], item('ally'))).toEqual([party, ally])
    expect(itemTargetsFor([party, ally, enemy], item('self'))).toEqual([party, ally])
    expect(itemTargetsFor(null, item('creature'))).toEqual([])
  })

  it('refuses to stage a creature item without a chosen target', () => {
    expect(itemTargetReady(item('creature'), '')).toBe(false)
    expect(itemTargetReady(item('creature'), 'enemy:goblin-1')).toBe(true)
    expect(itemTargetReady(item('ally'), '')).toBe(false)
    expect(itemTargetReady(item('self'), '')).toBe(true)
  })

  it('drops the payload entirely when a creature item has no target yet', () => {
    expect(explorationItemPayload(item('creature'), 'gm', 'item:wand', '')).toBeNull()
    expect(explorationItemPayload(
      item('creature'), 'gm', 'item:wand', 'enemy:goblin-1',
    )).toEqual({
      type: 'exploration.activate_item', actor_id: 'gm', item_ref: 'item:wand',
      target_id: 'enemy:goblin-1',
    })
    expect(explorationItemPayload(item('self'), 'gm', 'item:potion', '')).toEqual({
      type: 'exploration.activate_item', actor_id: 'gm', item_ref: 'item:potion',
    })
  })
})
