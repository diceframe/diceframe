import { describe, expect, it } from 'vitest'
import { combatFxFromEvents, combatFxLifetimeMs, normalizeDamageTone } from '../combatFx'

describe('combatFx', () => {
  it('maps English and Chinese damage types to elemental tones', () => {
    expect(normalizeDamageTone('fire')).toBe('fire')
    expect(normalizeDamageTone('火焰')).toBe('fire')
    expect(normalizeDamageTone('necrotic')).toBe('necrotic')
    expect(normalizeDamageTone('酸液')).toBe('acid')
    expect(normalizeDamageTone('slashing')).toBe('physical')
  })

  it('builds projectile + crit burst + heal bloom cues from resolved combat events', () => {
    const fx = combatFxFromEvents(
      [
        { type: 'check.resolved', kind: 'spell_attack', actor_id: 'player:1', target_id: 'enemy:1', success: true, damage_type: 'fire' },
        { type: 'resource.changed', resource: 'hp', target_id: 'enemy:1', delta: -14, critical: true, damage_type: 'fire' },
        { type: 'resource.changed', resource: 'hp', target_id: 'player:1', delta: 8 },
      ],
      'player:1',
      1,
    )

    expect(fx.map(item => item.kind)).toEqual(['projectile', 'crit', 'heal'])
    expect(fx[0]).toMatchObject({ sourceId: 'player:1', targetId: 'enemy:1', tone: 'fire' })
    expect(fx[1]).toMatchObject({ targetId: 'enemy:1', tone: 'fire' })
    expect(fx[2]).toMatchObject({ targetId: 'player:1', kind: 'heal' })
    expect(combatFxLifetimeMs(fx)).toBeGreaterThanOrEqual(1050)
  })

  it('builds miss glint when an attack misses', () => {
    const fx = combatFxFromEvents(
      [{ type: 'check.resolved', kind: 'attack', actor_id: 'enemy:1', target_id: 'player:1', success: false }],
      'enemy:1',
      2,
    )
    expect(fx.map(item => item.kind)).toEqual(['projectile', 'miss'])
  })
})
