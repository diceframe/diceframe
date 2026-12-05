import { describe, expect, it } from 'vitest'

import {
  areaOverlay, battleDistance, battlefieldLayoutFor, buildBattleTokens, lineExtent, lineSlots,
  UNTURNED_AREA_SHAPES,
} from '../src/features/rulesets/dnd2024/combat/hud/battleView'
import type { RulesetCombatTarget } from '../src/api/types'

function actor(id: string, position: number, extra: Partial<RulesetCombatTarget> = {}): RulesetCombatTarget {
  return {
    actor_id: id, kind: id.startsWith('enemy:') ? 'enemy' : 'player', name: id,
    hp: 10, max_hp: 10, position, ...extra,
  }
}

describe('combat HUD battle view', () => {
  it('maps actors to tokens with side, own and current flags', () => {
    const tokens = buildBattleTokens([
      actor('player:gm', 0), actor('enemy:goblin-1', 5, { hp: 0, conditions: { dodging: {} } }),
    ], 'player:gm', 'gm')

    expect(tokens[0]).toMatchObject({ side: 'ally', isOwn: true, isCurrent: true, coord: { x: 0 } })
    expect(tokens[1]).toMatchObject({
      side: 'enemy', isOwn: false, isCurrent: false, isDefeated: true, hpRatio: 0, conditions: ['dodging'],
    })
  })

  it('carries the zones that really affect a token, and nothing else', () => {
    const [inside, outside] = buildBattleTokens([
      actor('player:a', 0, { zones: ['fog:1'] }),
      actor('enemy:b', 5),
    ], '', 'a')

    expect(inside!.zoneIds).toEqual(['fog:1'])
    expect(outside!.zoneIds).toEqual([])
  })

  it('tells a downed party member apart from a defeated enemy or a dead ally', () => {
    const [dying, enemy, dead] = buildBattleTokens([
      actor('player:a', 0, { hp: 0, conditions: { unconscious: {}, death_saves: {} } }),
      actor('enemy:b', 5, { hp: 0 }),
      actor('player:c', 0, { hp: 0, conditions: { dead: {} } }),
    ], '', 'a')
    expect(dying).toMatchObject({ isDying: true, isDefeated: false })
    expect(enemy).toMatchObject({ isDying: false, isDefeated: true })
    expect(dead).toMatchObject({ isDying: false, isDefeated: true })
  })

  it('clamps the HP ratio and survives a zero max HP', () => {
    const [over, none] = buildBattleTokens([
      actor('player:a', 0, { hp: 30, max_hp: 10 }), actor('player:b', 0, { hp: 0, max_hp: 0 }),
    ], '', 'a')
    expect(over!.hpRatio).toBe(1)
    expect(none!.hpRatio).toBe(0)
  })

  it('routes theater to the line layout and unknown modes to the roster', () => {
    expect(battlefieldLayoutFor('theater')).toBe('line')
    expect(battlefieldLayoutFor(undefined)).toBe('line')
    expect(battlefieldLayoutFor('hex_grid')).toBe('list')
  })

  it('measures distance through coordinates', () => {
    expect(battleDistance({ x: 5 }, { x: 25 })).toBe(20)
  })

  it('pads the line by one full move and keeps a 30 ft stage', () => {
    const extent = lineExtent(buildBattleTokens([actor('player:a', 0), actor('enemy:b', 5)], '', 'a'), 30)
    expect(extent.min).toBe(-30)
    expect(extent.max).toBe(60)
    expect(extent.ticks[0]).toBe(-30)
    expect(extent.ticks.at(-1)).toBe(60)
  })

  it('stacks units that would overlap and keeps distant ones on one row', () => {
    const tokens = buildBattleTokens([
      actor('player:a', 0), actor('player:b', 0), actor('enemy:c', 5), actor('enemy:d', 40),
    ], '', 'a')
    const slots = lineSlots(tokens, lineExtent(tokens, 0))

    expect(slots.get('player:a')!.lane).toBe(0)
    expect(slots.get('player:b')!.lane).toBe(1)
    expect(slots.get('enemy:c')!.lane).toBe(1 + 1) // neighbours of both rows
    expect(slots.get('enemy:d')!.lane).toBe(0)
  })

  it('attaches the portrait a caller resolves for the actor', () => {
    const portrait = { kind: 'upload', id: 'npc-face' } as never
    const tokens = buildBattleTokens(
      [actor('player:gm', 0), actor('enemy:goblin-1', 5)],
      'player:gm',
      'gm',
      candidate => (candidate.actor_id === 'enemy:goblin-1' ? portrait : null),
    )
    expect(tokens[0].portrait).toBeNull()
    expect(tokens[1].portrait).toBe(portrait)
    // 没有解析函数时保持 null，HUD 继续用首字母块
    expect(buildBattleTokens([actor('enemy:goblin-1', 5)], '', 'gm')[0].portrait).toBeNull()
  })
  it('draws an area template at the span the engine judges', () => {
    // 2024 里球的 `size_ft` 是半径、立方是边长，引擎两者都以源点为中心
    // （spatial.area_intersects_position），所以都只是 `size_ft / cell_size`。
    expect(areaOverlay('sphere', 20, { x: 4.5, y: 4.5 }, 5))
      .toEqual({ kind: 'circle', cx: 4.5, cy: 4.5, r: 4 })
    expect(areaOverlay('cube', 10, { x: 3, y: 3 }, 5))
      .toEqual({ kind: 'rect', x: 2, y: 2, w: 2, h: 2 })
    // 半格不吸附：G4-3 允许任意浮点，`.5` 与 `.0` 都要能画出来。
    expect(areaOverlay('sphere', 10, { x: 2, y: 2 }, 5))
      .toEqual({ kind: 'circle', cx: 2, cy: 2, r: 2 })
    // 没有尺寸就没有模板（不猜一个默认半径）。
    expect(areaOverlay('sphere', 0, { x: 1, y: 1 }, 5)).toBeNull()
  })

  it('only offers placement for shapes whose template does not turn', () => {
    // 锥与线要朝向，贴面立方的源点在施法者身上——三者都不该出现在落点入口。
    expect([...UNTURNED_AREA_SHAPES].sort()).toEqual(['cube', 'cylinder', 'emanation', 'sphere'])
    // 入口没有，模板也不能有：给锥画一个圆就是画了一件放不下的东西。
    expect(areaOverlay('cone', 15, { x: 1, y: 1 }, 5)).toBeNull()
    expect(areaOverlay('line', 30, { x: 1, y: 1 }, 5)).toBeNull()
  })
})