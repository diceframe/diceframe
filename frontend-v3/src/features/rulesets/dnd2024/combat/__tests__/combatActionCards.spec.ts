import { describe, expect, it } from 'vitest'
import {
  buildCombatActionCards,
  computeActorDistanceFt,
  computeWeaponAimPreview,
  formatWeaponDamage,
} from '../combatActionCards'
import type { BattleToken } from '../battleView'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'

const t = (key: string, params?: Record<string, unknown>) => {
  if (!params) return key
  const values = Object.values(params).map(String).join(',')
  return `${key}(${values})`
}

function token(id: string, x: number, y = 0, isCurrent = false): BattleToken {
  return {
    id,
    name: id,
    side: id.startsWith('enemy:') ? 'enemy' : 'ally',
    hp: 10,
    maxHp: 10,
    hpRatio: 1,
    tempHp: 0,
    conditions: [],
    coord: { x, y },
    isCurrent,
    isDefeated: false,
    isDying: false,
    isOwn: false,
    zoneIds: [],
  }
}

describe('combatActionCards', () => {
  it('computes normal, long-range disadvantage, and out-of-range weapon aim previews', () => {
    const longbow = { id: 'longbow', name: 'Longbow', range: 150, long_range: 600 }
    expect(computeWeaponAimPreview(longbow, 90)).toEqual({
      distanceFt: 90,
      normalFt: 150,
      maxFt: 600,
      status: 'in_range',
      usable: true,
      disadvantage: false,
    })
    expect(computeWeaponAimPreview(longbow, 200)).toEqual({
      distanceFt: 200,
      normalFt: 150,
      maxFt: 600,
      status: 'long_range',
      usable: true,
      disadvantage: true,
    })
    expect(computeWeaponAimPreview(longbow, 650)).toEqual({
      distanceFt: 650,
      normalFt: 150,
      maxFt: 600,
      status: 'out_of_range',
      usable: false,
      disadvantage: false,
    })
    expect(computeWeaponAimPreview(null, 10)).toBeNull()
  })

  it('computes Chebyshev distance in feet from tokens', () => {
    const tokens = [token('player:1', 1, 1, true), token('enemy:1', 4, 3)]
    expect(computeActorDistanceFt({ actor_id: 'player:1', name: 'Hero' }, tokens, 'enemy:1', 5)).toBe(15)
    expect(computeActorDistanceFt({ actor_id: 'player:1', name: 'Hero' }, tokens, '', 5)).toBe(0)
  })

  it('formats string, array, and structured damage descriptors', () => {
    expect(formatWeaponDamage('1d8+3', t)).toBe('1d8+3')
    expect(formatWeaponDamage([{ dice: '1d6+3', damage_type: 'piercing' }], t)).toBe('1d6+3 rulesetDmgPiercing')
    expect(formatWeaponDamage(null, t)).toBe('')
  })

  it('pins urgent cards first, unfolds individual weapons, keeps end_turn last, and keeps disabled reasons', () => {
    const actions: RulesetCombatAction[] = [
      { type: 'end_turn', actor_id: 'player:1' },
      { type: 'dash', actor_id: 'player:1' },
      { type: 'dodge', actor_id: 'player:1', available: false, unavailable_reason: 'No action left' },
      {
        type: 'attack',
        actor_id: 'player:1',
        weapons: [
          { weapon_ref: 'w:sword', name: 'Longsword', damage: '1d8+3', damage_two_handed: '1d10+3', attack_bonus: 5, range: 5 },
          { weapon_ref: 'w:bow', name: 'Shortbow', damage: '1d6+3', attack_bonus: 5, range: 80, long_range: 320 },
        ],
      },
      { type: 'move', actor_id: 'player:1', movement_remaining: 30 },
      { type: 'stand_up', actor_id: 'player:1', cost: 'movement', movement_cost: 15 },
    ]

    const cards = buildCombatActionCards({
      actions,
      economy: { action: true, bonus_action: true, movement: 30 },
      currentActor: { actor_id: 'player:1', name: 'Hero' },
      tokens: [],
      distanceToTarget: 5,
      t,
    })

    expect(cards[0]!.id).toContain('urgent:stand_up')
    expect(cards[0]!.urgent).toBe(true)
    expect(cards[0]!.categoryLabel).toBe('combatHandCategoryUrgent')
    expect(cards[1]!.id).toBe('weapon:w:sword')
    expect(cards[1]!.subtitle).toBe('1d8+3')
    expect(cards[1]!.hitBonusText).toBe('combatHandHitBonus(+5)')
    expect(cards[1]!.categoryLabel).toBe('combatHandCategoryAttack')
    expect(cards[2]!.id).toBe('weapon:w:bow')
    expect(cards[2]!.badge).toBe('80/320 combatFeetUnit')
    expect(cards.at(-1)!.kind).toBe('end_turn')
    expect(cards.at(-1)!.categoryLabel).toBe('combatHandCategoryEnd')

    const dodge = cards.find(c => c.id.startsWith('basic:dodge'))!
    expect(dodge.disabled).toBe(true)
    expect(dodge.disabledReason).toBe('No action left')
    expect(dodge.summary).toBe('No action left')
  })

  it('folds spells when >= 3 and folds basic actions when the hand is crowded', () => {
    const actions: RulesetCombatAction[] = [
      {
        type: 'attack',
        actor_id: 'player:1',
        weapons: [
          { weapon_ref: 'w:1', name: 'Sword', range: 5 },
          { weapon_ref: 'w:2', name: 'Dagger', range: 20, long_range: 60 },
        ],
      },
      { type: 'move', actor_id: 'player:1', movement_remaining: 30 },
      {
        type: 'cast_spell',
        actor_id: 'player:1',
        spells: [
          { spell_ref: 's:1', name: 'Fire Bolt', level: 0, available_slot_levels: [0] },
          { spell_ref: 's:2', name: 'Magic Missile', level: 1, available_slot_levels: [1, 2] },
          { spell_ref: 's:3', name: 'Shield', level: 1, available_slot_levels: [1] },
        ],
      },
      { type: 'class_capability', actor_id: 'player:1', capability_id: 'cap:1', label: 'Second Wind' },
      { type: 'activate_item', actor_id: 'player:1', items: [{ item_ref: 'i:1', name: 'Potion' }] },
      { type: 'dash', actor_id: 'player:1' },
      { type: 'dodge', actor_id: 'player:1' },
      { type: 'disengage', actor_id: 'player:1' },
      { type: 'hide', actor_id: 'player:1' },
      { type: 'end_turn', actor_id: 'player:1' },
    ]

    const cards = buildCombatActionCards({
      actions,
      economy: { action: true, bonus_action: true, movement: 30 },
      currentActor: { actor_id: 'player:1', name: 'Hero' },
      tokens: [],
      distanceToTarget: 5,
      t,
    })

    const spellCard = cards.find(c => c.kind === 'group_spells')!
    expect(spellCard.isGroup).toBe(true)
    expect(spellCard.count).toBe(3)
    expect(spellCard.subtitle).toContain('L1/L2')

    const basicGroup = cards.find(c => c.kind === 'group_basic')!
    expect(basicGroup.isGroup).toBe(true)
    expect(basicGroup.groupActions).toHaveLength(4)
  })
})
