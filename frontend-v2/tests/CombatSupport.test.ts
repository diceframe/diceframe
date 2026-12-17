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
