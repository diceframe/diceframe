import { describe, expect, it } from 'vitest'

import { friendlyCombatError } from '../src/features/rulesets/dnd2024/combat/combatSupport'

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
})
